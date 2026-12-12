"""Immutable Blueprint releases, staged Runtime deployments, and verified backups."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import shutil
import socket
import sqlite3
import subprocess
import threading
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field

from core.integrations import IntegrationRegistry
from core.loader import load_document
from runtime.licensing import (
    LicenseManager,
    TrustStore,
    TrustStoreError,
    check_trust_store_transition,
)

logger = logging.getLogger(__name__)

RUNTIME_VERSION = "0.2.0"


class DeploymentError(RuntimeError):
    """A release or deployment cannot safely proceed."""


def _contains_integration_call(value: Any) -> bool:
    if isinstance(value, dict):
        return value.get("type") == "integration_call" or any(
            _contains_integration_call(item) for item in value.values()
        )
    if isinstance(value, list):
        return any(_contains_integration_call(item) for item in value)
    return False


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _slug(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")[:40]
    return slug or "app"


def _component_versions(document: dict[str, Any]) -> list[dict[str, Any]]:
    components: dict[tuple[str, int], int] = {}

    def visit(node: dict[str, Any]) -> None:
        key = (str(node["type"]), int(node.get("component_version", 1)))
        components[key] = components.get(key, 0) + 1
        for child in node.get("children", []):
            visit(child)

    for page in document.get("pages", []):
        visit(page["root"])
    return [
        {"type": component, "version": version, "count": count}
        for (component, version), count in sorted(components.items())
    ]


class ReleaseStore:
    """Small transactional SQLite ledger for apps, immutable releases, and deployments."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        with self._session() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS release_apps (
                    app_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    installation_id TEXT NOT NULL UNIQUE,
                    created_at TEXT NOT NULL,
                    source_project_id TEXT
                );
                CREATE TABLE IF NOT EXISTS release_versions (
                    app_id TEXT NOT NULL REFERENCES release_apps(app_id),
                    version INTEGER NOT NULL,
                    blueprint_version INTEGER NOT NULL,
                    app_version TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('draft','published')),
                    change_type TEXT NOT NULL,
                    change_note TEXT NOT NULL,
                    component_versions_json TEXT NOT NULL,
                    blueprint_json TEXT NOT NULL,
                    sha256 TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    published_at TEXT,
                    source_version INTEGER,
                    PRIMARY KEY(app_id, version)
                );
                CREATE TABLE IF NOT EXISTS release_deployments (
                    deployment_id TEXT PRIMARY KEY,
                    app_id TEXT NOT NULL REFERENCES release_apps(app_id),
                    version INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    health TEXT NOT NULL,
                    license_state TEXT NOT NULL,
                    url TEXT NOT NULL,
                    bind_host TEXT NOT NULL,
                    port INTEGER NOT NULL,
                    service_name TEXT NOT NULL,
                    project_name TEXT NOT NULL,
                    runtime_version TEXT NOT NULL,
                    activation_marker TEXT NOT NULL,
                    compose_path TEXT NOT NULL,
                    env_path TEXT NOT NULL,
                    backup_path TEXT,
                    last_update TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS release_audit (
                    audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    occurred_at TEXT NOT NULL,
                    method TEXT NOT NULL,
                    route TEXT NOT NULL,
                    app_id TEXT,
                    version INTEGER,
                    outcome TEXT NOT NULL,
                    status_code INTEGER NOT NULL,
                    client_host TEXT NOT NULL,
                    detail TEXT NOT NULL
                );
                """
            )
            app_columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(release_apps)")
            }
            if "source_project_id" not in app_columns:
                connection.execute("ALTER TABLE release_apps ADD COLUMN source_project_id TEXT")
            deployment_columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(release_deployments)")
            }
            if "health_checked_at" not in deployment_columns:
                connection.execute(
                    "ALTER TABLE release_deployments ADD COLUMN health_checked_at TEXT"
                )
            version_columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(release_versions)")
            }
            if "source_version" not in version_columns:
                connection.execute("ALTER TABLE release_versions ADD COLUMN source_version INTEGER")
            connection.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_release_apps_source_project "
                "ON release_apps(source_project_id) WHERE source_project_id IS NOT NULL"
            )
        if os.name != "nt":
            try:
                self.path.chmod(0o600)
            except OSError:
                pass

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA journal_mode=WAL")
        return connection

    @contextmanager
    def _session(self) -> Iterator[sqlite3.Connection]:
        connection = self._connect()
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def create_app(
        self,
        app_id: str,
        name: str,
        installation_id: str,
        source_project_id: str | None = None,
    ) -> None:
        with self._lock, self._session() as connection:
            if source_project_id is not None:
                existing = connection.execute(
                    "SELECT app_id FROM release_apps WHERE source_project_id=?",
                    (source_project_id,),
                ).fetchone()
                if existing is not None:
                    raise DeploymentError("Projekt ma już przypisany rejestr wydań.")
            connection.execute(
                "INSERT INTO release_apps "
                "(app_id, name, installation_id, created_at, source_project_id) "
                "VALUES (?, ?, ?, ?, ?)",
                (app_id, name, installation_id, _now(), source_project_id),
            )

    def record_audit(
        self,
        *,
        method: str,
        route: str,
        app_id: str | None,
        version: int | None,
        outcome: str,
        status_code: int,
        client_host: str,
        detail: str = "",
    ) -> None:
        """Dopisuje wpis audytu Deployment API (bez klucza, treści żądań i sekretów)."""
        with self._lock, self._session() as connection:
            connection.execute(
                "INSERT INTO release_audit "
                "(occurred_at, method, route, app_id, version, outcome, status_code, "
                "client_host, detail) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    _now(),
                    method[:16],
                    route[:200],
                    app_id[:128] if app_id else None,
                    version,
                    outcome,
                    status_code,
                    client_host[:255],
                    detail[:500],
                ),
            )

    def list_audit(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._session() as connection:
            rows = connection.execute(
                "SELECT * FROM release_audit ORDER BY audit_id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(row) for row in rows]

    def get_app(self, app_id: str) -> dict[str, Any] | None:
        with self._session() as connection:
            row = connection.execute(
                "SELECT * FROM release_apps WHERE app_id=?", (app_id,)
            ).fetchone()
        return dict(row) if row else None

    def get_app_by_project_id(self, project_id: str) -> dict[str, Any] | None:
        with self._session() as connection:
            row = connection.execute(
                "SELECT * FROM release_apps WHERE source_project_id=?", (project_id,)
            ).fetchone()
        return dict(row) if row else None

    def add_version(
        self,
        app_id: str,
        document: dict[str, Any],
        note: str,
        change_type: str,
        status_value: str = "draft",
        source_version: int | None = None,
    ) -> dict[str, Any]:
        with self._lock, self._session() as connection:
            app = connection.execute(
                "SELECT app_id FROM release_apps WHERE app_id=?", (app_id,)
            ).fetchone()
            if app is None:
                raise DeploymentError("Nie znaleziono aplikacji.")
            if change_type == "rollback" and source_version is None:
                raise DeploymentError("Rollback musi wskazywać opublikowaną wersję źródłową.")
            if change_type != "rollback" and source_version is not None:
                raise DeploymentError("Źródło wersji można przypisać tylko do rollbacku.")
            if source_version is not None:
                source = connection.execute(
                    "SELECT status FROM release_versions WHERE app_id=? AND version=?",
                    (app_id, source_version),
                ).fetchone()
                if source is None or source["status"] != "published":
                    raise DeploymentError(
                        "Nie znaleziono opublikowanej wersji źródłowej tego rollbacku."
                    )
            latest = connection.execute(
                "SELECT version, blueprint_version, app_version FROM release_versions "
                "WHERE app_id=? ORDER BY version DESC LIMIT 1",
                (app_id,),
            ).fetchone()
            version = int(latest["version"]) + 1 if latest else 1
            bp_version = int(latest["blueprint_version"]) + 1 if latest else 1
            if latest:
                version_match = re.fullmatch(
                    r"(\d+)\.(\d+)\.(\d+)(?:-[0-9A-Za-z.-]+)?", latest["app_version"]
                )
                if version_match is None:
                    raise DeploymentError("Poprzednia wersja aplikacji ma niepoprawny SemVer.")
                major, minor, patch = (int(part) for part in version_match.groups())
                app_version = f"{major}.{minor}.{patch + 1}"
            else:
                app_version = str(document.get("app_version", "0.1.0"))
            document = dict(document)
            document["blueprint_version"] = bp_version
            document["app_version"] = app_version
            encoded = _canonical(document)
            digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
            components = _component_versions(document)
            connection.execute(
                "INSERT INTO release_versions "
                "(app_id, version, blueprint_version, app_version, status, change_type, "
                "change_note, component_versions_json, blueprint_json, sha256, created_at, "
                "published_at, source_version) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    app_id,
                    version,
                    bp_version,
                    app_version,
                    status_value,
                    change_type,
                    note[:1000],
                    _canonical(components),
                    encoded,
                    digest,
                    _now(),
                    None,
                    source_version,
                ),
            )
            row = connection.execute(
                "SELECT * FROM release_versions WHERE app_id=? AND version=?",
                (app_id, version),
            ).fetchone()
        return self._version_dict(row)

    @staticmethod
    def _version_dict(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
        result = dict(row)
        result["component_versions"] = json.loads(result.pop("component_versions_json"))
        result["blueprint"] = json.loads(result.pop("blueprint_json"))
        return result

    def get_version(self, app_id: str, version: int) -> dict[str, Any] | None:
        with self._session() as connection:
            row = connection.execute(
                "SELECT * FROM release_versions WHERE app_id=? AND version=?",
                (app_id, version),
            ).fetchone()
        return self._version_dict(row) if row else None

    def list_versions(self, app_id: str) -> list[dict[str, Any]]:
        with self._session() as connection:
            rows = connection.execute(
                "SELECT * FROM release_versions WHERE app_id=? ORDER BY version DESC", (app_id,)
            ).fetchall()
        return [self._version_dict(row) for row in rows]

    def publish(self, app_id: str, version: int) -> dict[str, Any]:
        with self._lock, self._session() as connection:
            row = connection.execute(
                "SELECT * FROM release_versions WHERE app_id=? AND version=?",
                (app_id, version),
            ).fetchone()
            if row is None:
                raise DeploymentError("Nie znaleziono wersji Blueprintu.")
            if row["status"] != "draft":
                raise DeploymentError("Opublikowana wersja jest niezmienna.")
            connection.execute(
                "UPDATE release_versions SET status='published', published_at=? "
                "WHERE app_id=? AND version=?",
                (_now(), app_id, version),
            )
        return self.get_version(app_id, version) or {}

    def active_deployment(self, app_id: str) -> dict[str, Any] | None:
        with self._session() as connection:
            row = connection.execute(
                "SELECT * FROM release_deployments WHERE app_id=? AND status='active' "
                "ORDER BY last_update DESC LIMIT 1",
                (app_id,),
            ).fetchone()
        return dict(row) if row else None

    def list_deployments(self, app_id: str) -> list[dict[str, Any]]:
        with self._session() as connection:
            rows = connection.execute(
                "SELECT * FROM release_deployments WHERE app_id=? ORDER BY last_update DESC",
                (app_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def interrupted_deployments(self) -> list[dict[str, Any]]:
        """Deployments left in ``preparing`` by a Studio process that stopped mid-operation."""
        with self._session() as connection:
            rows = connection.execute(
                "SELECT * FROM release_deployments WHERE status='preparing' "
                "ORDER BY last_update ASC"
            ).fetchall()
        return [dict(row) for row in rows]

    def stored_paths(self) -> list[str]:
        """Absolute file paths recorded for deployments (Compose, env, backup)."""
        with self._session() as connection:
            rows = connection.execute(
                "SELECT compose_path,env_path,backup_path FROM release_deployments"
            ).fetchall()
        return [value for row in rows for value in row if value]

    def previous_deployment(self, app_id: str, version: int) -> dict[str, Any] | None:
        with self._session() as connection:
            row = connection.execute(
                "SELECT * FROM release_deployments WHERE app_id=? AND version=? "
                "AND status='inactive' ORDER BY last_update DESC LIMIT 1",
                (app_id, version),
            ).fetchone()
        return dict(row) if row else None

    def save_deployment(self, value: dict[str, Any]) -> None:
        columns = (
            "deployment_id,app_id,version,status,health,license_state,url,bind_host,port,"
            "service_name,project_name,runtime_version,activation_marker,compose_path,"
            "env_path,backup_path,last_update,health_checked_at"
        )
        with self._lock, self._session() as connection:
            if value["status"] == "active":
                connection.execute(
                    "UPDATE release_deployments SET status='inactive',last_update=? "
                    "WHERE app_id=? AND status='active'",
                    (_now(), value["app_id"]),
                )
            connection.execute(
                f"INSERT OR REPLACE INTO release_deployments ({columns}) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                tuple(value.get(key) for key in columns.split(",")),
            )

    def record_health(self, deployment_id: str, health: str, checked_at: str) -> None:
        with self._lock, self._session() as connection:
            connection.execute(
                "UPDATE release_deployments SET health=?, health_checked_at=? "
                "WHERE deployment_id=?",
                (health, checked_at, deployment_id),
            )

    def get_deployment(self, deployment_id: str) -> dict[str, Any] | None:
        with self._session() as connection:
            row = connection.execute(
                "SELECT * FROM release_deployments WHERE deployment_id=?", (deployment_id,)
            ).fetchone()
        return dict(row) if row else None


class BackupManager:
    """Encrypts PostgreSQL dumps and publishes only checksummed, restorable archives."""

    def __init__(self, identity: Path | None, recipient: str | None, retention_days: int = 90):
        self.identity = identity
        self.recipient = recipient
        self.retention_days = retention_days

    @staticmethod
    def _run(args: list[str], **kwargs: Any) -> subprocess.CompletedProcess:
        return subprocess.run(args, check=True, capture_output=True, timeout=300, **kwargs)

    def create(self, deployment: dict[str, Any], root: Path) -> dict[str, Any]:
        if not self.identity or not self.recipient:
            raise DeploymentError(
                "Kopie wymagają BUSINESS_STUDIO_BACKUP_AGE_IDENTITY i "
                "BUSINESS_STUDIO_BACKUP_AGE_RECIPIENT."
            )
        if shutil.which("age") is None or shutil.which("age-keygen") is None:
            raise DeploymentError("Brakuje poleceń age i age-keygen na serwerze Studio.")
        if not self.identity.is_file():
            raise DeploymentError("Nie znaleziono prywatnego klucza age.")
        if os.name != "nt" and self.identity.stat().st_mode & 0o077:
            raise DeploymentError("Plik klucza age musi mieć uprawnienia 0600.")
        key = self._run(["age-keygen", "-y", str(self.identity)]).stdout.decode().strip()
        if not hmac.compare_digest(key, self.recipient):
            raise DeploymentError("Odbiorca age nie pasuje do prywatnego klucza kopii.")

        directory = root / "backups"
        directory.mkdir(parents=True, exist_ok=True)
        if os.name != "nt":
            directory.chmod(0o700)
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        backup_id = f"{deployment['app_id']}-{stamp}-{secrets.token_hex(4)}"
        final = directory / f"{backup_id}.dump.age"
        partial = directory / f".{backup_id}.partial"
        compose = deployment["compose_path"]
        env_file = deployment["env_path"]
        project = deployment["project_name"]
        dump = subprocess.Popen(
            [
                "docker",
                "compose",
                "--env-file",
                env_file,
                "-p",
                project,
                "-f",
                compose,
                "exec",
                "-T",
                "db",
                "pg_dump",
                "-Fc",
                "-U",
                "studio",
                "business_studio",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        assert dump.stdout is not None
        with partial.open("xb") as stream:
            encrypt = subprocess.Popen(
                ["age", "-r", self.recipient],
                stdin=dump.stdout,
                stdout=stream,
                stderr=subprocess.PIPE,
            )
            dump.stdout.close()
            age_error = encrypt.communicate(timeout=300)[1]
            dump_error = dump.communicate(timeout=300)[1]
        if dump.returncode != 0 or encrypt.returncode != 0:
            partial.unlink(missing_ok=True)
            detail = (age_error or dump_error).decode(errors="replace")[-1000:]
            raise DeploymentError(f"Nie udało się utworzyć zaszyfrowanej kopii: {detail}")

        docker_base = [
            "docker",
            "compose",
            "--env-file",
            env_file,
            "-p",
            project,
            "-f",
            compose,
            "exec",
            "-T",
            "db",
        ]
        try:
            self._restore_drill(partial, docker_base)
            digest = hashlib.sha256(partial.read_bytes()).hexdigest()
            manifest = {
                "backup_id": backup_id,
                "app_id": deployment["app_id"],
                "version": deployment["version"],
                "created_at": _now(),
                "sha256": digest,
                "file": final.name,
                "encrypted": True,
                "restore_test": "passed",
            }
            try:
                os.link(partial, final)  # Atomic no-overwrite publication on the same filesystem.
            except FileExistsError as error:
                raise DeploymentError("Plik kopii już istnieje; nie zostanie nadpisany.") from error
        finally:
            # Never keep an archive that was not proven restorable and published.
            partial.unlink(missing_ok=True)
        if os.name != "nt":
            final.chmod(0o600)
        (directory / f"{backup_id}.json").write_text(
            json.dumps(manifest, indent=2), encoding="utf-8"
        )
        self.prune(directory)
        return manifest

    def _restore_drill(self, archive: Path, docker_base: list[str]) -> None:
        """Decrypt ``archive`` and restore it into a throwaway database, always dropping it."""
        check_database = f"backup_check_{secrets.token_hex(4)}"
        try:
            self._run([*docker_base, "createdb", "-U", "studio", check_database])
        except subprocess.SubprocessError as error:
            raise DeploymentError(
                "Nie udało się utworzyć tymczasowej bazy do próby odtworzenia kopii."
            ) from error
        failure: DeploymentError | None = None
        try:
            decrypt = subprocess.Popen(
                ["age", "-d", "-i", str(self.identity), str(archive)],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            assert decrypt.stdout is not None
            restore = subprocess.Popen(
                [
                    *docker_base,
                    "pg_restore",
                    "--exit-on-error",
                    "--no-owner",
                    "--no-acl",
                    "-U",
                    "studio",
                    "-d",
                    check_database,
                ],
                stdin=decrypt.stdout,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
            )
            decrypt.stdout.close()
            try:
                restore_error = restore.communicate(timeout=300)[1]
                decrypt_error = decrypt.communicate(timeout=300)[1]
            except subprocess.TimeoutExpired as error:
                restore.kill()
                decrypt.kill()
                restore.communicate()
                decrypt.communicate()
                raise DeploymentError(
                    "Próba odtworzenia kopii przekroczyła limit czasu."
                ) from error
            if restore.returncode != 0 or decrypt.returncode != 0:
                detail = (restore_error or decrypt_error).decode(errors="replace")[-1000:]
                raise DeploymentError(f"Kopia nie przeszła próby odtworzenia: {detail}")
        except DeploymentError as error:
            failure = error
        finally:
            try:
                self._run([*docker_base, "dropdb", "--if-exists", "-U", "studio", check_database])
            except subprocess.SubprocessError as error:
                if failure is None:
                    failure = DeploymentError(
                        f"Nie udało się usunąć tymczasowej bazy {check_database} po próbie "
                        "odtworzenia; kopia nie została opublikowana."
                    )
                    failure.__cause__ = error
        if failure is not None:
            raise failure

    def restore(self, manifest: dict[str, Any], directory: Path, target: dict[str, Any]) -> None:
        if not self.identity or not self.recipient:
            raise DeploymentError("Odtwarzanie wymaga skonfigurowanego klucza age.")
        backup_path = directory / manifest["file"]
        try:
            if backup_path.resolve().parent != directory.resolve():
                raise DeploymentError("Ścieżka kopii wykracza poza katalog aplikacji.")
            digest = hashlib.sha256(backup_path.read_bytes()).hexdigest()
        except OSError as error:
            raise DeploymentError("Nie można odczytać kopii do odtworzenia.") from error
        if not hmac.compare_digest(digest, manifest["sha256"]):
            raise DeploymentError("Suma kontrolna kopii nie zgadza się z manifestem.")
        decrypt = subprocess.Popen(
            ["age", "-d", "-i", str(self.identity), str(backup_path)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        assert decrypt.stdout is not None
        restore = subprocess.Popen(
            [
                "docker",
                "compose",
                "--env-file",
                target["env_path"],
                "-p",
                target["project_name"],
                "-f",
                target["compose_path"],
                "exec",
                "-T",
                "db",
                "pg_restore",
                "--clean",
                "--if-exists",
                "--exit-on-error",
                "--no-owner",
                "--no-acl",
                "-U",
                "studio",
                "-d",
                "business_studio",
            ],
            stdin=decrypt.stdout,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        decrypt.stdout.close()
        restore_error = restore.communicate(timeout=900)[1]
        decrypt_error = decrypt.communicate(timeout=900)[1]
        if restore.returncode != 0 or decrypt.returncode != 0:
            detail = (restore_error or decrypt_error).decode(errors="replace")[-1000:]
            raise DeploymentError(f"Nie udało się odtworzyć bazy kandydata: {detail}")

    @staticmethod
    def list_verified(directory: Path) -> list[dict[str, Any]]:
        backups: list[dict[str, Any]] = []
        for manifest_path in sorted(directory.glob("*.json"), reverse=True):
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                backup_path = directory / manifest["file"]
                if backup_path.resolve().parent != directory.resolve():
                    continue
                actual = hashlib.sha256(backup_path.read_bytes()).hexdigest()
                if hmac.compare_digest(actual, manifest["sha256"]):
                    backups.append(manifest)
            except (OSError, ValueError, KeyError, TypeError):
                continue
        return backups

    def prune(self, directory: Path) -> None:
        cutoff = datetime.now(UTC) - timedelta(days=self.retention_days)
        for manifest_path in directory.glob("*.json"):
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                created = datetime.fromisoformat(manifest["created_at"])
                if created < cutoff:
                    backup_path = directory / manifest["file"]
                    # Same containment rule as restore/list_verified: a manifest must
                    # never make retention delete a file outside the backup directory.
                    if backup_path.resolve().parent != directory.resolve():
                        continue
                    backup_path.unlink(missing_ok=True)
                    manifest_path.unlink(missing_ok=True)
            except (OSError, ValueError, KeyError, TypeError):
                continue


class SimulatedBackupManager:
    """Kopie w trybie symulacji: nic nie jest zrzucane ani zapisywane, wynik jest oznaczony."""

    def create(self, deployment: dict[str, Any], root: Path) -> dict[str, Any]:
        return {
            "file": f"simulated-{deployment['deployment_id'][:8]}.dump.age",
            "created_at": _now(),
            "simulated": True,
        }

    def restore(self, manifest: dict[str, Any], directory: Path, target: dict[str, Any]) -> None:
        return None

    @staticmethod
    def list_verified(directory: Path) -> list[dict[str, Any]]:
        return []


class DeploymentNotFound(DeploymentError):
    """Brak zasobu wdrożenia (mapowany na HTTP 404)."""


SIMULATION_UNHEALTHY_MARKER = Path("simulation") / "unhealthy"
HEALTH_UNCONFIRMED_DIR = "health-unconfirmed"
_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}

PUBLIC_DEPLOYMENT_FIELDS = (
    "deployment_id",
    "version",
    "status",
    "health",
    "health_checked_at",
    "license_state",
    "url",
    "runtime_version",
    "last_update",
)


def public_deployment(
    deployment: dict[str, Any] | None, app_versions: dict[int, str] | None = None
) -> dict[str, Any] | None:
    """Widok wdrożenia dla API i UI, bez ścieżek serwera Studio i nazw Compose."""
    if deployment is None:
        return None
    view = {key: deployment.get(key) for key in PUBLIC_DEPLOYMENT_FIELDS}
    if app_versions and deployment.get("version") in app_versions:
        view["app_version"] = app_versions[deployment["version"]]
    view["has_backup"] = bool(deployment.get("backup_path"))
    return view

# SEC-06: ograniczenia kontenerów generowanego Compose. Runtime działa jako
# użytkownik 10001, zapisuje tylko do woluminu /state i plików tymczasowych w /tmp,
# więc może mieć system plików tylko do odczytu i nie potrzebuje żadnych capabilities.
RUNTIME_MEMORY_LIMIT = "768m"
RUNTIME_PIDS_LIMIT = 256
RUNTIME_TMPFS_SIZE = "64m"
DB_PIDS_LIMIT = 512
LOG_MAX_SIZE = "10m"
LOG_MAX_FILES = 5


# Multi-arch index digest (amd64 + arm64) of the official image. Pinning keeps every
# deployment on the exact PostgreSQL build that CI tested; bump the tag and digest
# together (see deploy/README.md).
POSTGRES_IMAGE = (
    "postgres:16@"
    "sha256:ce81150802644ddfac1db4da9e63be6f2a3818aa6ee98a7a28838aeea65dc37a"
)


def _failed_runtime_cleanup_note(
    deactivate_error: Exception | None, stop_error: Exception | None
) -> str:
    """Describe a failed Runtime that may still be running after a failed deploy/rollback.

    A deactivation error alone is expected when the container never started; once
    Compose stopped the service, the Runtime cannot execute workflows. Only a failed
    stop leaves a Runtime that the operator must check by hand.
    """
    if stop_error is None:
        return ""
    note = f" Nieudanego Runtime nie udało się zatrzymać ({stop_error})"
    if deactivate_error is not None:
        note += f"; nie udało się też wyłączyć jego workflow ({deactivate_error})"
    return note + ". Sprawdź i zatrzymaj go ręcznie."


def _logging_lines() -> list[str]:
    return [
        "    logging:",
        "      driver: json-file",
        "      options:",
        f'        max-size: "{LOG_MAX_SIZE}"',
        f'        max-file: "{LOG_MAX_FILES}"',
    ]


# Entrypoint obrazu postgres startuje jako root, poprawia właściciela katalogów
# (CHOWN), wchodzi do istniejącego katalogu danych 0700 należącego do `postgres`
# (DAC_OVERRIDE) i obniża uprawnienia przez gosu (SETUID, SETGID). Zmierzone w
# Dockerze: bez DAC_OVERRIDE restart na istniejącym woluminie kończy się
# „Permission denied”, a FOWNER nie jest potrzebny.
DB_CAPABILITIES = ("CHOWN", "DAC_OVERRIDE", "SETGID", "SETUID")
DB_TMPFS = (
    "/tmp:rw,noexec,nosuid,nodev,size=64m",
    "/var/run/postgresql:rw,noexec,nosuid,nodev,size=8m",
)


def _db_hardening() -> list[str]:
    return [
        "    read_only: true",
        "    tmpfs:",
        *[f"      - {item}" for item in DB_TMPFS],
        "    cap_drop:",
        "      - ALL",
        "    cap_add:",
        *[f"      - {item}" for item in DB_CAPABILITIES],
        "    security_opt:",
        "      - no-new-privileges:true",
        f"    pids_limit: {DB_PIDS_LIMIT}",
        *_logging_lines(),
    ]


def _runtime_hardening() -> list[str]:
    return [
        "    read_only: true",
        "    tmpfs:",
        f"      - /tmp:rw,noexec,nosuid,nodev,size={RUNTIME_TMPFS_SIZE}",
        "    cap_drop:",
        "      - ALL",
        "    security_opt:",
        "      - no-new-privileges:true",
        f"    mem_limit: {RUNTIME_MEMORY_LIMIT}",
        f"    pids_limit: {RUNTIME_PIDS_LIMIT}",
        *_logging_lines(),
    ]


class DeploymentManager:
    """Coordinates immutable releases and side-by-side Runtime cutovers."""

    def __init__(
        self,
        root: Path,
        access_key: str,
        license_trust_store: TrustStore | None,
        *,
        bind_host: str = "127.0.0.1",
        public_host: str | None = None,
        repository_root: Path | None = None,
        command_runner=None,
        health_check=None,
        integration_registry: IntegrationRegistry | None = None,
        simulation: bool = False,
    ) -> None:
        if len(access_key) < 32:
            raise ValueError("BUSINESS_STUDIO_DEPLOYMENT_KEY musi mieć co najmniej 32 znaki.")
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", bind_host):
            raise ValueError("Adres wiązania wdrożeń musi być adresem IP lub nazwą hosta.")
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        if os.name != "nt":
            self.root.chmod(0o700)
        self.access_key = access_key
        self.license_trust_store = license_trust_store
        self.integration_registry = integration_registry or IntegrationRegistry()
        self.bind_host = bind_host
        self.public_host = public_host or "127.0.0.1"
        self.repository_root = repository_root or Path(__file__).resolve().parents[2]
        self.store = ReleaseStore(self.root / "deployment-registry.sqlite3")
        self._require_registry_inside_root()
        self.backups = BackupManager(
            Path(os.environ["BUSINESS_STUDIO_BACKUP_AGE_IDENTITY"])
            if os.environ.get("BUSINESS_STUDIO_BACKUP_AGE_IDENTITY")
            else None,
            os.environ.get("BUSINESS_STUDIO_BACKUP_AGE_RECIPIENT"),
        )
        self._command_runner = command_runner or self._run_command
        self._health_check = health_check or self._check_health
        self.simulation = simulation
        if simulation:
            if bind_host not in _LOOPBACK_HOSTS or self.public_host not in _LOOPBACK_HOSTS:
                raise ValueError(
                    "Tryb symulacji wdrożeń działa tylko z adresami loopback "
                    "(BUSINESS_STUDIO_DEPLOY_BIND_HOST i BUSINESS_STUDIO_DEPLOY_PUBLIC_HOST)."
                )
            self._command_runner = self._simulated_command
            self._health_check = self._simulated_health
            self.backups = SimulatedBackupManager()
        self._lock = threading.RLock()
        self._unconfirmed_health: set[str] = set()

    def _require_registry_inside_root(self) -> None:
        """Refuse a registry whose deployments point into another data directory.

        The registry and generated Compose files store absolute paths. A
        ``BUSINESS_STUDIO_DATA_ROOT`` restored under a different path would
        otherwise stop, rewrite and start the old installation's files.
        """
        root = self.root.resolve(strict=False)
        foreign: list[str] = []
        for path in self.store.stored_paths():
            try:
                candidate = Path(path).resolve(strict=False)
            except (OSError, RuntimeError):
                # Broken symlink chains or symlink loops are invalid registry entries.
                foreign.append(path)
                continue
            if not candidate.is_relative_to(root):
                foreign.append(path)
        if foreign:
            raise ValueError(
                "Rejestr wdrożeń wskazuje pliki poza BUSINESS_STUDIO_DATA_ROOT "
                f"({len(foreign)} ścieżek). Odtwórz kopię katalogu danych pod jego "
                "pierwotną ścieżką."
            )

    def _simulated_command(self, args: list[str], cwd: Path, timeout: int = 300) -> None:
        """Symulacja: zapisuje polecenie do dziennika zamiast je uruchamiać."""
        log = self.root / "simulation" / "commands.jsonl"
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({"at": _now(), "args": args}) + "\n")

    def _simulated_health(self, url: str, timeout: float = 90) -> bool:
        return not (self.root / SIMULATION_UNHEALTHY_MARKER).exists()

    @staticmethod
    def _run_command(args: list[str], cwd: Path, timeout: int = 300) -> None:
        subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True, timeout=timeout)

    @staticmethod
    def _check_health(url: str, timeout: float = 90) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                with urllib.request.urlopen(f"{url}/healthz", timeout=2) as response:
                    if response.status == 200 and json.load(response).get("status") == "ok":
                        return True
            except (OSError, urllib.error.URLError, ValueError):
                time.sleep(1)
        return False

    def _runtime_exec(self, deployment: dict[str, Any], *command: str) -> None:
        self._command_runner(
            [
                "docker",
                "compose",
                "--env-file",
                deployment["env_path"],
                "-p",
                deployment["project_name"],
                "-f",
                deployment["compose_path"],
                "exec",
                "-T",
                deployment["service_name"],
                *command,
            ],
            cwd=self.repository_root,
            timeout=60,
        )

    def _activate_runtime(self, deployment: dict[str, Any]) -> None:
        self._runtime_exec(deployment, "touch", deployment["activation_marker"])

    def _deactivate_runtime(self, deployment: dict[str, Any]) -> None:
        self._runtime_exec(deployment, "rm", "-f", deployment["activation_marker"])
        self._command_runner(
            [
                "docker",
                "compose",
                "--env-file",
                deployment["env_path"],
                "-p",
                deployment["project_name"],
                "-f",
                deployment["compose_path"],
                "stop",
                deployment["service_name"],
            ],
            cwd=self.repository_root,
            timeout=120,
        )

    def _wait_for_database(self, deployment: dict[str, Any], timeout: float = 120) -> None:
        """Wait for a Compose database service to accept connections before restore."""
        deadline = time.monotonic() + timeout
        last_error: Exception | None = None
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise DeploymentError(
                    "Baza danych rollbacku nie osiągnęła gotowości."
                ) from last_error
            try:
                self._command_runner(
                    [
                        "docker",
                        "compose",
                        "--env-file",
                        deployment["env_path"],
                        "-p",
                        deployment["project_name"],
                        "-f",
                        deployment["compose_path"],
                        "exec",
                        "-T",
                        "db",
                        "pg_isready",
                        "-U",
                        "studio",
                        "-d",
                        "business_studio",
                    ],
                    cwd=self.repository_root,
                    timeout=min(10, max(1, int(remaining))),
                )
                return
            except (OSError, subprocess.SubprocessError) as error:
                last_error = error
                time.sleep(min(1, max(0, deadline - time.monotonic())))

    def create_app(
        self,
        document: dict[str, Any],
        note: str = "",
        source_project_id: str | None = None,
    ) -> dict[str, Any]:
        loaded = load_document(document)
        if not loaded.ok or loaded.blueprint is None:
            raise DeploymentError("Blueprint nie przeszedł walidacji publikacyjnej.")
        self._validate_integrations(loaded.blueprint)
        base = _slug(loaded.blueprint.meta.name)
        app_id = f"{base}-{secrets.token_hex(4)}"
        installation_id = str(uuid.uuid4())
        self.store.create_app(
            app_id, loaded.blueprint.meta.name, installation_id, source_project_id
        )
        version = self.store.add_version(
            app_id, loaded.blueprint.model_dump(mode="json"), note, "draft"
        )
        return {"app_id": app_id, "installation_id": installation_id, "version": version}

    def create_version(
        self, app_id: str, document: dict[str, Any], note: str = ""
    ) -> dict[str, Any]:
        loaded = load_document(document)
        if not loaded.ok or loaded.blueprint is None:
            raise DeploymentError("Blueprint nie przeszedł walidacji publikacyjnej.")
        self._validate_integrations(loaded.blueprint)
        return self.store.add_version(
            app_id, loaded.blueprint.model_dump(mode="json"), note, "draft"
        )

    def rollback_version(self, app_id: str, version: int, note: str = "") -> dict[str, Any]:
        source = self.store.get_version(app_id, version)
        if source is None or source["status"] != "published":
            raise DeploymentError("Wycofać można tylko opublikowaną wersję.")
        return self.store.add_version(
            app_id,
            source["blueprint"],
            note or f"Rollback do wersji {version}",
            "rollback",
            source_version=version,
        )

    def publish(self, app_id: str, version: int) -> dict[str, Any]:
        item = self.store.get_version(app_id, version)
        if item is None:
            raise DeploymentError("Nie znaleziono wersji Blueprintu.")
        loaded = load_document(item["blueprint"])
        if not loaded.ok:
            raise DeploymentError("Blueprint nie przeszedł ponownej walidacji publikacyjnej.")
        if loaded.blueprint is None:
            raise DeploymentError("Blueprint nie przeszedł ponownej walidacji publikacyjnej.")
        self._validate_integrations(loaded.blueprint)
        return self.store.publish(app_id, version)

    def _validate_integrations(self, blueprint) -> None:
        problems = self.integration_registry.validate_blueprint(blueprint)
        if problems:
            details = "; ".join(problem["message"] for problem in problems[:3])
            raise DeploymentError(
                f"Blueprint zawiera nieprawidłowe piny integracji: {details}"
            )

    def activate_license(self, app_id: str, document: dict[str, Any]) -> dict[str, Any]:
        app = self.store.get_app(app_id)
        if app is None:
            raise DeploymentError("Nie znaleziono aplikacji.")
        if self.license_trust_store is None:
            raise DeploymentError(
                "Studio nie ma skonfigurowanego magazynu zaufanych kluczy licencji."
            )
        try:
            candidate = LicenseManager(
                self.license_trust_store, app["installation_id"], app_id=app_id
            )
            result = candidate.install(document)
        except (ValueError, TypeError) as error:
            raise DeploymentError("Licencja nie przeszła weryfikacji.") from error
        if result.read_only:
            raise DeploymentError("Licencja jest nieaktywna, nieprawidłowa lub wygasła.")
        manager = LicenseManager(
            self.license_trust_store,
            app["installation_id"],
            storage_path=self.root / "apps" / app_id / "license-store.json",
            app_id=app_id,
        )
        return manager.install(document).to_dict()

    def deploy(
        self,
        app_id: str,
        version: int,
        license_document: dict[str, Any] | None = None,
        integration_runtime: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            app = self.store.get_app(app_id)
            release = self.store.get_version(app_id, version)
            if app is None or release is None:
                raise DeploymentError("Nie znaleziono aplikacji lub wersji Blueprintu.")
            if release["status"] != "published":
                raise DeploymentError("Do wdrożenia Blueprint musi być opublikowany.")
            if _contains_integration_call(release["blueprint"]) and integration_runtime is None:
                raise DeploymentError(
                    "Wdrożenie integracji wymaga przygotowania połączeń projektu."
                )
            integration_runtime = integration_runtime or {}
            if set(integration_runtime) - {"credentials_by_connection", "manifests", "origins"}:
                raise DeploymentError("Konfiguracja integracji Runtime zawiera nieznane pola.")
            integration_credentials = integration_runtime.get("credentials_by_connection", {})
            integration_manifests = integration_runtime.get("manifests", [])
            integration_origins = integration_runtime.get("origins", {})
            if (
                not isinstance(integration_credentials, dict)
                or not isinstance(integration_manifests, list)
                or len(integration_manifests) > 256
                or not isinstance(integration_origins, dict)
                or len(integration_origins) > 256
                or bool(integration_manifests) != bool(integration_credentials)
            ):
                raise DeploymentError("Konfiguracja integracji Runtime jest niepoprawna.")
            blueprint_has_integrations = _contains_integration_call(release["blueprint"])
            if blueprint_has_integrations and not (
                integration_credentials and integration_manifests and integration_origins
            ):
                raise DeploymentError(
                    "Wdrożenie integracji nie zawiera kompletnej konfiguracji Runtime."
                )
            if not blueprint_has_integrations and (
                integration_credentials or integration_manifests or integration_origins
            ):
                raise DeploymentError(
                    "Konfiguracja integracji nie jest używana przez Blueprint wdrożenia."
                )
            if self.license_trust_store is None:
                raise DeploymentError(
                    "Studio nie ma skonfigurowanego magazynu zaufanych kluczy licencji."
                )
            app_root = self.root / "apps" / app_id
            app_root.mkdir(parents=True, exist_ok=True)
            if os.name != "nt":
                app_root.chmod(0o700)
            webhook_secrets = app_root / "webhook-secrets.json"
            if webhook_secrets.is_symlink():
                raise DeploymentError("Prywatny plik sekretów webhooków jest nieprawidłowy.")
            if not webhook_secrets.exists():
                self._write_group_private(webhook_secrets, "{}\n")
            if webhook_secrets.is_symlink() or not webhook_secrets.is_file():
                raise DeploymentError("Prywatny plik sekretów webhooków jest nieprawidłowy.")
            webhook_secret_gid = None
            if os.name != "nt":
                webhook_secrets.chmod(0o640)
                webhook_secret_gid = webhook_secrets.stat().st_gid
                # W symulacji Runtime nie startuje i plik nie jest montowany.
                if webhook_secret_gid == 0 and not self.simulation:
                    raise DeploymentError(
                        "Plik sekretów webhooków musi należeć do prywatnej grupy innej niż root."
                    )
            # #242: approved e-mail recipients of report snapshots. Created empty (no
            # groups = no delivery); the deployment administrator edits it on the host.
            report_recipients = app_root / "report-recipients.json"
            if report_recipients.is_symlink():
                raise DeploymentError("Prywatny plik odbiorców raportów jest nieprawidłowy.")
            if not report_recipients.exists():
                self._write_group_private(report_recipients, '{"version": 1, "groups": []}\n')
            if report_recipients.is_symlink() or not report_recipients.is_file():
                raise DeploymentError("Prywatny plik odbiorców raportów jest nieprawidłowy.")
            report_recipients_gid = None
            if os.name != "nt":
                report_recipients.chmod(0o640)
                report_recipients_gid = report_recipients.stat().st_gid
                if report_recipients_gid == 0 and not self.simulation:
                    raise DeploymentError(
                        "Plik odbiorców raportów musi należeć do prywatnej grupy innej niż root."
                    )
            env_path = app_root / ".env"
            self._ensure_environment(env_path)
            supplied_license = license_document is not None
            if license_document is None:
                try:
                    license_document = json.loads(
                        (app_root / "license-store.json").read_text(encoding="utf-8")
                    )["license"]
                except (OSError, ValueError, KeyError, TypeError) as error:
                    raise DeploymentError("Najpierw aktywuj licencję tej instalacji.") from error
            if supplied_license:
                license_status = self.activate_license(app_id, license_document)
            else:
                stored_license = LicenseManager(
                    self.license_trust_store,
                    app["installation_id"],
                    storage_path=app_root / "license-store.json",
                    app_id=app_id,
                )
                license_status = stored_license.current_status()
                if license_status.read_only:
                    raise DeploymentError("Licencja jest nieaktywna, nieprawidłowa lub wygasła.")
            license_state = (
                license_status["status"]
                if isinstance(license_status, dict)
                else license_status.status
            )

            previous = self.store.active_deployment(app_id)
            backup_manifest = None
            roles = release["blueprint"].get("roles", [])
            if not roles:
                raise DeploymentError("Blueprint musi mieć co najmniej jedną rolę Runtime.")
            version_root = app_root / "releases" / f"v{version}"
            version_root.mkdir(parents=True, exist_ok=True)
            if os.name != "nt":
                version_root.chmod(0o700)
            login_urls, auth_snapshot, token_registry = self._prepare_auth(app_root, roles)
            self._stage_trust_store(app_root, version_root)
            self._write_readonly(version_root / "auth.json", json.dumps(auth_snapshot, indent=2))
            blueprint_path = version_root / "blueprint.json"
            self._write_readonly(blueprint_path, json.dumps(release["blueprint"], indent=2))
            initial_license = version_root / "initial-license.json"
            self._write_readonly(initial_license, json.dumps(license_document, indent=2))
            deployment_id = str(uuid.uuid4())
            integration_secrets_path = None
            integration_secrets_gid = os.getegid() if os.name != "nt" else None
            if integration_credentials:
                integration_secrets_path = (
                    app_root / "runtime-secrets" / f"integrations-{deployment_id}.json"
                )
            activation_marker = f"/state/active-{deployment_id}"
            runtime_config = version_root / f"runtime-{deployment_id[:8]}.json"
            self._write_readonly(
                runtime_config,
                json.dumps(
                    {
                        "installation_id": app["installation_id"],
                        "app_id": app_id,
                        "workflow_activation_file": activation_marker,
                        "integration_manifests": integration_manifests,
                        "integration_origins": integration_origins,
                    },
                    indent=2,
                ),
            )
            project_name = f"{app_id}-d{deployment_id[:8]}"
            service = "runtime"
            compose_path = version_root / f"compose-{deployment_id[:8]}.yml"
            port = self._available_port()
            self._write_compose(
                compose_path,
                app_id,
                project_name,
                service,
                runtime_config,
                version_root,
                app_root,
                port,
                integration_secrets_path,
                integration_secrets_gid,
                webhook_secret_gid,
                report_recipients_gid,
            )
            deployment = {
                "deployment_id": deployment_id,
                "app_id": app_id,
                "version": version,
                "status": "preparing",
                "health": "pending",
                "license_state": license_state,
                "url": f"http://{self.public_host}:{port}",
                "bind_host": self.bind_host,
                "port": port,
                "service_name": service,
                "project_name": project_name,
                "runtime_version": RUNTIME_VERSION,
                "activation_marker": activation_marker,
                "compose_path": str(compose_path),
                "env_path": str(env_path),
                "backup_path": None,
                "last_update": _now(),
                "health_checked_at": None,
            }
            self.store.save_deployment(deployment)
            previous_paused = False
            try:
                if integration_secrets_path is not None:
                    self._write_group_private(
                        integration_secrets_path,
                        json.dumps(
                            integration_credentials,
                            ensure_ascii=False,
                            separators=(",", ":"),
                        ),
                    )
                self._command_runner(
                    ["docker", "volume", "create", f"business-studio-{app_id}-license"],
                    cwd=self.repository_root,
                    timeout=60,
                )
                self._command_runner(
                    [
                        "docker",
                        "compose",
                        "--env-file",
                        str(env_path),
                        "-p",
                        project_name,
                        "-f",
                        str(compose_path),
                        "build",
                        service,
                    ],
                    cwd=self.repository_root,
                    timeout=900,
                )
                if previous is not None:
                    previous_paused = True
                    self._deactivate_runtime(previous)
                    backup_manifest = self.backups.create(previous, app_root)
                    deployment["backup_path"] = str(app_root / "backups" / backup_manifest["file"])
                    self.store.save_deployment(deployment)
                if previous is not None and backup_manifest is not None:
                    self._command_runner(
                        [
                            "docker",
                            "compose",
                            "--env-file",
                            str(env_path),
                            "-p",
                            project_name,
                            "-f",
                            str(compose_path),
                            "up",
                            "-d",
                            "db",
                        ],
                        cwd=self.repository_root,
                        timeout=300,
                    )
                    self.backups.restore(backup_manifest, app_root / "backups", deployment)
                self._command_runner(
                    [
                        "docker",
                        "compose",
                        "--env-file",
                        str(env_path),
                        "-p",
                        project_name,
                        "-f",
                        str(compose_path),
                        "up",
                        "-d",
                        service,
                    ],
                    cwd=self.repository_root,
                    timeout=900,
                )
                if not self._health_check(deployment["url"]):
                    raise DeploymentError("Nowy Runtime nie przeszedł kontroli zdrowia.")
                self._activate_runtime(deployment)
                if not self._health_check(deployment["url"]):
                    raise DeploymentError(
                        "Runtime nie przeszedł kontroli zdrowia po aktywacji workflow."
                    )
            except Exception as error:
                deactivate_error: Exception | None = None
                try:
                    self._deactivate_runtime(deployment)
                except Exception as cleanup_failure:
                    deactivate_error = cleanup_failure
                stop_error: Exception | None = None
                try:
                    self._command_runner(
                        [
                            "docker",
                            "compose",
                            "--env-file",
                            str(env_path),
                            "-p",
                            project_name,
                            "-f",
                            str(compose_path),
                            "down",
                            "-v",
                        ],
                        cwd=self.repository_root,
                        timeout=120,
                    )
                except Exception as cleanup_failure:
                    stop_error = cleanup_failure
                cleanup_note = _failed_runtime_cleanup_note(deactivate_error, stop_error)
                secret_cleanup_error = None
                if integration_secrets_path is not None:
                    try:
                        integration_secrets_path.unlink(missing_ok=True)
                    except OSError as cleanup_error:
                        secret_cleanup_error = cleanup_error
                recovery_error = None
                recovered: dict[str, Any] | None = None
                if previous is not None and previous_paused:
                    try:
                        self._command_runner(
                            [
                                "docker",
                                "compose",
                                "--env-file",
                                previous["env_path"],
                                "-p",
                                previous["project_name"],
                                "-f",
                                previous["compose_path"],
                                "up",
                                "-d",
                                previous["service_name"],
                            ],
                            cwd=self.repository_root,
                            timeout=300,
                        )
                        self._activate_runtime(previous)
                        if not self._health_check(previous["url"]):
                            raise DeploymentError("Poprzedni Runtime nie wrócił do zdrowego stanu.")
                    except Exception as restore_error:
                        recovery_error = restore_error
                    recovered = previous
                deployment.update(
                    status="failed", health="failed", last_update=_now(), health_checked_at=_now()
                )
                self.store.save_deployment(deployment)
                if recovered is not None:
                    # Recorded after the failure so the result is not older than it.
                    self._record_recovery_health(recovered, recovery_error)
                if recovery_error is not None:
                    raise DeploymentError(
                        f"Wdrożenie nie powiodło się ({error}); nie udało się też "
                        f"przywrócić poprzedniego Runtime ({recovery_error}).{cleanup_note}"
                    ) from error
                if secret_cleanup_error is not None:
                    raise DeploymentError(
                        "Wdrożenie nie powiodło się, a prywatnego pliku połączeń "
                        f"nie udało się usunąć z dysku.{cleanup_note}"
                    ) from secret_cleanup_error
                if isinstance(error, DeploymentError) and not cleanup_note:
                    raise
                if isinstance(error, DeploymentError):
                    raise DeploymentError(f"{error}{cleanup_note}") from error
                raise DeploymentError(
                    f"Wdrożenie nie powiodło się: {error}{cleanup_note}"
                ) from error

            deployment.update(
                status="active", health="healthy", last_update=_now(), health_checked_at=_now()
            )
            self.store.save_deployment(deployment)
            self._write_private(
                app_root / "runtime-token-registry.json", json.dumps(token_registry, indent=2)
            )
            stop_warning = None
            if previous is not None:
                try:
                    self._command_runner(
                        [
                            "docker",
                            "compose",
                            "--env-file",
                            previous["env_path"],
                            "-p",
                            previous["project_name"],
                            "-f",
                            previous["compose_path"],
                            "stop",
                        ],
                        cwd=self.repository_root,
                        timeout=120,
                    )
                except Exception as error:
                    stop_warning = f"Nowy Runtime działa, ale poprzedni nie zatrzymał się: {error}"
            return {
                **deployment,
                "backup": backup_manifest,
                "previous_runtime_stop_warning": stop_warning,
                "login_urls": {
                    role: f"{deployment['url']}/#runtime_token={token}"
                    for role, token in login_urls.items()
                },
                "credentials_returned_once": bool(login_urls),
            }

    def _prepare_auth(
        self, app_root: Path, roles: list[dict[str, Any]]
    ) -> tuple[dict[str, str], dict[str, Any], dict[str, Any]]:
        registry_path = app_root / "runtime-token-registry.json"
        try:
            registry = (
                json.loads(registry_path.read_text(encoding="utf-8"))
                if registry_path.exists()
                else {}
            )
        except (OSError, ValueError, TypeError) as error:
            raise DeploymentError("Nie można odczytać rejestru tokenów Runtime.") from error
        login_urls: dict[str, str] = {}
        role_users = dict(registry.get("roles", {}))
        rate_limit_key = registry.get("rate_limit_key")
        if rate_limit_key is None:
            rate_limit_key = secrets.token_urlsafe(32)
        elif not isinstance(rate_limit_key, str) or len(rate_limit_key.encode("utf-8")) < 32:
            raise DeploymentError("Niepoprawny klucz limitowania logowania Runtime.")
        for role in roles:
            role_name = role["name"]
            if role_name not in role_users:
                token = secrets.token_urlsafe(32)
                role_users[role_name] = {
                    "token_sha256": hashlib.sha256(token.encode()).hexdigest(),
                    "user_id": str(uuid.uuid4()),
                }
                login_urls[role_name] = token
        snapshot = {
            "tokens": [{"role": role["name"], **role_users[role["name"]]} for role in roles],
            "rate_limit_key": rate_limit_key,
        }
        return login_urls, snapshot, {"roles": role_users, "rate_limit_key": rate_limit_key}

    def backup(self, app_id: str) -> dict[str, Any]:
        deployment = self.store.active_deployment(app_id)
        if deployment is None:
            raise DeploymentError("Aplikacja nie ma aktywnego wdrożenia.")
        return self.backups.create(deployment, self.root / "apps" / app_id)

    def list_backups(self, app_id: str) -> list[dict[str, Any]]:
        app = self.store.get_app(app_id)
        if app is None:
            raise DeploymentError("Nie znaleziono aplikacji.")
        return self.backups.list_verified(self.root / "apps" / app_id / "backups")

    def rollback_deployment(self, app_id: str, version: int) -> dict[str, Any]:
        with self._lock:
            app = self.store.get_app(app_id)
            active = self.store.active_deployment(app_id)
            previous = self.store.previous_deployment(app_id, version)
            if app is None or active is None or previous is None:
                raise DeploymentError(
                    "Brakuje aktywnego wdrożenia lub zapisanej wersji do rollbacku."
                )
            rollback_id = str(uuid.uuid4())
            rollback_compose = Path(previous["compose_path"]).with_name(
                f"rollback-{rollback_id[:8]}.yml"
            )
            port = self._available_port()
            compose_text = Path(previous["compose_path"]).read_text(encoding="utf-8")
            old_binding = f"{previous['bind_host']}:{previous['port']}:8000"
            if old_binding not in compose_text:
                raise DeploymentError("Nie można przygotować portu dla przywracanej wersji.")
            compose_text = compose_text.replace(
                old_binding, f"{previous['bind_host']}:{port}:8000", 1
            )
            rollback_compose.write_text(compose_text, encoding="utf-8")
            if os.name != "nt":
                rollback_compose.chmod(0o600)
            rollback = {
                **previous,
                "deployment_id": rollback_id,
                "status": "preparing",
                "health": "pending",
                "url": f"http://{self.public_host}:{port}",
                "port": port,
                "compose_path": str(rollback_compose),
                "backup_path": None,
                "last_update": _now(),
                "health_checked_at": None,
            }
            self.store.save_deployment(rollback)
            active_paused = False
            try:
                # Quiesce writes before taking the snapshot. Each release has its own
                # PostgreSQL volume; restoring the current snapshot into the old release
                # preserves data and auth revocations instead of reviving stale state.
                active_paused = True
                self._deactivate_runtime(active)
                self._command_runner(
                    [
                        "docker",
                        "compose",
                        "--env-file",
                        active["env_path"],
                        "-p",
                        active["project_name"],
                        "-f",
                        active["compose_path"],
                        "stop",
                        "--timeout",
                        "120",
                        active["service_name"],
                    ],
                    cwd=self.repository_root,
                    timeout=150,
                )
                backup = self.backups.create(active, self.root / "apps" / app_id)
                rollback["backup_path"] = str(
                    self.root / "apps" / app_id / "backups" / backup["file"]
                )
                self.store.save_deployment(rollback)
                self._command_runner(
                    [
                        "docker",
                        "compose",
                        "--env-file",
                        rollback["env_path"],
                        "-p",
                        rollback["project_name"],
                        "-f",
                        rollback["compose_path"],
                        "up",
                        "-d",
                        "db",
                    ],
                    cwd=self.repository_root,
                    timeout=300,
                )
                self._wait_for_database(rollback)
                self.backups.restore(backup, self.root / "apps" / app_id / "backups", rollback)
                self._command_runner(
                    [
                        "docker",
                        "compose",
                        "--env-file",
                        rollback["env_path"],
                        "-p",
                        rollback["project_name"],
                        "-f",
                        rollback["compose_path"],
                        "up",
                        "-d",
                        rollback["service_name"],
                    ],
                    cwd=self.repository_root,
                    timeout=300,
                )
                if not self._health_check(rollback["url"]):
                    raise DeploymentError("Przywrócona wersja nie przeszła kontroli zdrowia.")
                self._activate_runtime(rollback)
                if not self._health_check(rollback["url"]):
                    raise DeploymentError(
                        "Przywrócona wersja nie przeszła kontroli po aktywacji workflow."
                    )
            except Exception as error:
                deactivate_error: Exception | None = None
                try:
                    self._deactivate_runtime(rollback)
                except Exception as cleanup_failure:
                    deactivate_error = cleanup_failure
                stop_error: Exception | None = None
                try:
                    self._command_runner(
                        [
                            "docker",
                            "compose",
                            "--env-file",
                            rollback["env_path"],
                            "-p",
                            rollback["project_name"],
                            "-f",
                            rollback["compose_path"],
                            "stop",
                            "--timeout",
                            "120",
                        ],
                        cwd=self.repository_root,
                        timeout=150,
                    )
                except Exception as cleanup_failure:
                    stop_error = cleanup_failure
                cleanup_note = _failed_runtime_cleanup_note(deactivate_error, stop_error)
                recovery_error = None
                recovered: dict[str, Any] | None = None
                if active_paused:
                    try:
                        self._command_runner(
                            [
                                "docker",
                                "compose",
                                "--env-file",
                                active["env_path"],
                                "-p",
                                active["project_name"],
                                "-f",
                                active["compose_path"],
                                "up",
                                "-d",
                                active["service_name"],
                            ],
                            cwd=self.repository_root,
                            timeout=300,
                        )
                        self._activate_runtime(active)
                        if not self._health_check(active["url"]):
                            raise DeploymentError(
                                "Dotychczasowy Runtime nie wrócił do zdrowego stanu."
                            )
                    except Exception as restore_error:
                        recovery_error = restore_error
                    recovered = active
                rollback.update(
                    status="failed", health="failed", last_update=_now(), health_checked_at=_now()
                )
                self.store.save_deployment(rollback)
                if recovered is not None:
                    # Recorded after the failure so the result is not older than it.
                    self._record_recovery_health(recovered, recovery_error)
                if recovery_error is not None:
                    raise DeploymentError(
                        f"Rollback nie powiódł się ({error}); nie udało się też "
                        f"przywrócić aktywnego Runtime ({recovery_error}).{cleanup_note}"
                    ) from error
                if isinstance(error, DeploymentError) and not cleanup_note:
                    raise
                if isinstance(error, DeploymentError):
                    raise DeploymentError(f"{error}{cleanup_note}") from error
                raise DeploymentError(
                    f"Rollback wdrożenia nie powiódł się: {error}{cleanup_note}"
                ) from error
            rollback.update(
                status="active", health="healthy", last_update=_now(), health_checked_at=_now()
            )
            self.store.save_deployment(rollback)
            stop_warning = None
            try:
                self._command_runner(
                    [
                        "docker",
                        "compose",
                        "--env-file",
                        active["env_path"],
                        "-p",
                        active["project_name"],
                        "-f",
                        active["compose_path"],
                        "stop",
                    ],
                    cwd=self.repository_root,
                    timeout=120,
                )
            except Exception as error:
                stop_warning = f"Rollback działa, ale poprzedni Runtime nie zatrzymał się: {error}"
            return {
                **rollback,
                "backup": backup,
                "previous_runtime_stop_warning": stop_warning,
            }

    def status(self, app_id: str) -> dict[str, Any]:
        app = self.store.get_app(app_id)
        if app is None:
            raise DeploymentError("Nie znaleziono aplikacji.")
        # Stan zdrowia pochodzi z ostatniej zapisanej kontroli (wdrożenie, rollback albo
        # check_health); odczyt statusu nie blokuje się na zapytaniu do Runtime.
        active = self._present_health(self.store.active_deployment(app_id))
        return {
            "app_id": app_id,
            "name": app["name"],
            "installation_id": app["installation_id"],
            "simulated": self.simulation,
            "active_deployment": active,
            "deployments": [
                self._present_health(item) for item in self.store.list_deployments(app_id)
            ],
            "versions": [
                {key: value for key, value in item.items() if key != "blueprint"}
                for item in self.store.list_versions(app_id)
            ],
        }

    def recover_interrupted_operations(self) -> list[dict[str, Any]]:
        """Finish deploys and rollbacks interrupted by a Studio restart.

        Operations run in this process under ``self._lock``, so a deployment still
        ``preparing`` at startup belongs to a process that stopped mid-operation. Such
        an operation may have paused the active Runtime (workflows deactivated,
        container stopped). For each one this marks the candidate ``failed``, stops its
        Runtime without removing volumes, restarts the active Runtime and records the
        result of its health check. Nothing is deleted.
        """
        report: list[dict[str, Any]] = []
        with self._lock:
            interrupted = self.store.interrupted_deployments()
            for candidate in interrupted:
                report.append(self._recover_interrupted(candidate))
        return report

    def _recover_interrupted(self, candidate: dict[str, Any]) -> dict[str, Any]:
        app_id = candidate["app_id"]
        active = self.store.active_deployment(app_id)
        result: dict[str, Any] = {
            "app_id": app_id,
            "deployment_id": candidate["deployment_id"],
            "version": candidate["version"],
            "active_deployment_id": active["deployment_id"] if active else None,
            "candidate_stopped": False,
            "active_health": None,
            "errors": [],
        }
        shares_project = active is not None and (
            active["project_name"] == candidate["project_name"]
        )
        if not shares_project:
            # Remove the activation marker and stop the container as separate steps, so
            # that a failed marker removal still stops the candidate's workflows.
            deactivated = True
            try:
                self._runtime_exec(candidate, "rm", "-f", candidate["activation_marker"])
            except Exception as error:
                deactivated = False
                result["errors"].append(
                    f"Nie udało się wyłączyć workflow przerwanego Runtime: {error}"
                )
            try:
                self._command_runner(
                    [
                        "docker",
                        "compose",
                        "--env-file",
                        candidate["env_path"],
                        "-p",
                        candidate["project_name"],
                        "-f",
                        candidate["compose_path"],
                        "stop",
                        candidate["service_name"],
                    ],
                    cwd=self.repository_root,
                    timeout=120,
                )
                result["candidate_stopped"] = True
            except Exception as error:
                result["errors"].append(f"Nie udało się zatrzymać przerwanego Runtime: {error}")
            result["candidate_deactivated"] = deactivated
        secrets_file = (
            self.root / "apps" / app_id / "runtime-secrets"
            / f"integrations-{candidate['deployment_id']}.json"
        )
        try:
            secrets_file.unlink(missing_ok=True)
        except OSError as error:
            result["errors"].append(
                f"Nie udało się usunąć prywatnego pliku połączeń: {error.strerror or error}"
            )
        # The candidate stays ``preparing`` until the active Runtime has been restarted:
        # if Studio stops again before that, the next startup repeats this recovery.
        recovery_error: Exception | None = None
        if active is not None:
            try:
                self._command_runner(
                    [
                        "docker",
                        "compose",
                        "--env-file",
                        active["env_path"],
                        "-p",
                        active["project_name"],
                        "-f",
                        active["compose_path"],
                        "up",
                        "-d",
                        active["service_name"],
                    ],
                    cwd=self.repository_root,
                    timeout=300,
                )
                self._activate_runtime(active)
                if not self._health_check(active["url"]):
                    raise DeploymentError("Aktywny Runtime nie wrócił do zdrowego stanu.")
            except Exception as error:
                recovery_error = error
                result["errors"].append(f"Nie udało się przywrócić aktywnego Runtime: {error}")
        failed_at = _now()
        candidate.update(
            status="failed", health="failed", last_update=failed_at, health_checked_at=failed_at
        )
        self.store.save_deployment(candidate)
        if active is not None:
            # Recorded after the failure so the result is not older than it.
            self._record_recovery_health(active, recovery_error)
            result["active_health"] = active["health"]
        if result["errors"]:
            logger.error(
                "Przerwane wdrożenie %s aplikacji %s: %s",
                candidate["deployment_id"],
                app_id,
                "; ".join(result["errors"]),
            )
        else:
            logger.warning(
                "Przerwane wdrożenie %s aplikacji %s oznaczono jako nieudane; "
                "aktywny Runtime działa.",
                candidate["deployment_id"],
                app_id,
            )
        return result

    def _record_recovery_health(
        self, deployment: dict[str, Any], recovery_error: Exception | None
    ) -> None:
        """Zapisuje wynik ponownego uruchomienia Runtime po nieudanej zmianie wersji."""
        health = "healthy" if recovery_error is None else "unhealthy"
        checked_at = _now()
        try:
            self.store.record_health(deployment["deployment_id"], health, checked_at)
        except Exception:
            # The registry write must not hide the original deploy/rollback error, but the
            # stored health is now stale: mark it unconfirmed outside the registry.
            logger.exception("Nie udało się zapisać stanu zdrowia po nieudanej zmianie wersji")
            self._mark_health_unconfirmed(deployment["deployment_id"])
            return
        self._clear_health_unconfirmed(deployment["deployment_id"])
        deployment.update(health=health, health_checked_at=checked_at)

    def _health_marker(self, deployment_id: str) -> Path:
        return self.root / HEALTH_UNCONFIRMED_DIR / deployment_id

    def _mark_health_unconfirmed(self, deployment_id: str) -> None:
        """Remember that the registry's health for this deployment is no longer current.

        Stored as a marker file in the data root so that it survives a Studio restart;
        only if that file cannot be written is it kept in this process's memory.
        ``check_health`` clears it.
        """
        try:
            marker = self._health_marker(deployment_id)
            marker.parent.mkdir(mode=0o700, exist_ok=True)
            marker.write_text(_now(), encoding="utf-8")
        except OSError:
            logger.exception("Nie udało się zapisać znacznika niepotwierdzonego stanu zdrowia")
            self._unconfirmed_health.add(deployment_id)

    def _clear_health_unconfirmed(self, deployment_id: str) -> None:
        self._unconfirmed_health.discard(deployment_id)
        try:
            self._health_marker(deployment_id).unlink(missing_ok=True)
        except OSError:
            logger.exception("Nie udało się usunąć znacznika niepotwierdzonego stanu zdrowia")

    def _health_unconfirmed(self, deployment_id: str) -> bool:
        return deployment_id in self._unconfirmed_health or self._health_marker(
            deployment_id
        ).exists()

    def _present_health(self, deployment: dict[str, Any] | None) -> dict[str, Any] | None:
        """Never present a stale stored health as current."""
        if deployment is None or not self._health_unconfirmed(deployment["deployment_id"]):
            return deployment
        return {
            **deployment,
            "health": "unconfirmed",
            "health_previous": deployment.get("health"),
            "health_note": (
                "Nie udało się zapisać wyniku kontroli po nieudanej operacji. "
                "Uruchom kontrolę zdrowia."
            ),
        }

    def check_health(self, app_id: str, timeout: float = 5) -> dict[str, Any]:
        """Jawna kontrola zdrowia aktywnego wdrożenia; wynik jest zapisywany w rejestrze."""
        if self.store.get_app(app_id) is None:
            raise DeploymentNotFound("Nie znaleziono aplikacji.")
        active = self.store.active_deployment(app_id)
        if active is None:
            raise DeploymentNotFound("Aplikacja nie ma aktywnego wdrożenia.")
        health = "healthy" if self._health_check(active["url"], timeout=timeout) else "unhealthy"
        self.store.record_health(active["deployment_id"], health, _now())
        self._clear_health_unconfirmed(active["deployment_id"])
        return self.store.get_deployment(active["deployment_id"]) or active

    def _write_compose(
        self,
        path: Path,
        app_id: str,
        project_name: str,
        service: str,
        runtime_config: Path,
        version_root: Path,
        app_root: Path,
        port: int,
        integration_secrets_path: Path | None = None,
        integration_secrets_gid: int | None = None,
        webhook_secret_gid: int | None = None,
        report_recipients_gid: int | None = None,
    ) -> None:
        def quote(value: Any) -> str:
            return json.dumps(str(value).replace("\\", "/"))

        def mount(source: Path, name: str) -> str:
            # Cały wpis musi być jednym skalarem YAML; `"ścieżka":/cel:ro` nie jest
            # poprawnym YAML-em i parser Compose go odrzuca.
            return "      - " + quote(f"{source}:/config/{name}:ro")

        trust_store_digest = hashlib.sha256(
            (version_root / "license-trust-store.json").read_bytes()
        ).hexdigest()
        secret_group_ids = list(
            dict.fromkeys(
                gid
                for gid in (integration_secrets_gid, webhook_secret_gid, report_recipients_gid)
                if gid is not None
            )
        )

        path.write_text(
            "\n".join(
                [
                    "services:",
                    "  db:",
                    f"    image: {POSTGRES_IMAGE}",
                    "    environment:",
                    "      POSTGRES_DB: business_studio",
                    "      POSTGRES_USER: studio",
                    "      POSTGRES_PASSWORD: ${DB_PASSWORD}",
                    "    volumes:",
                    "      - postgres-data:/var/lib/postgresql/data",
                    "    healthcheck:",
                    '      test: ["CMD-SHELL", "pg_isready -U studio -d business_studio"]',
                    "      interval: 5s",
                    "      timeout: 3s",
                    "      retries: 20",
                    "    restart: unless-stopped",
                    *_db_hardening(),
                    f"  {service}:",
                    "    image: business-studio-runtime:0.2.0",
                    "    build:",
                    f"      context: {quote(self.repository_root)}",
                    "      dockerfile: deploy/Dockerfile.runtime",
                    "    environment:",
                    "      BUSINESS_STUDIO_RUNTIME_CONFIG: /config/runtime.json",
                    "      BUSINESS_STUDIO_DB_URL: postgresql+psycopg://studio:${DB_PASSWORD}@db:5432/business_studio",
                    "      BUSINESS_STUDIO_AUTH_COOKIE_SECURE: "
                    "${BUSINESS_STUDIO_AUTH_COOKIE_SECURE:-true}",
                    "      BUSINESS_STUDIO_WEBHOOK_SECRETS_FILE: /config/webhook-secrets.json",
                    "      BUSINESS_STUDIO_REPORT_RECIPIENTS_FILE: /config/report-recipients.json",
                    "      BUSINESS_STUDIO_LICENSE_TRUST_STORE: /config/license-trust-store.json",
                    f"      BUSINESS_STUDIO_LICENSE_TRUST_STORE_SHA256: {trust_store_digest}",
                    "      BUSINESS_STUDIO_LICENSE_STATE: /state/license-store.json",
                    "      BUSINESS_STUDIO_INITIAL_LICENSE: /config/initial-license.json",
                    "      BUSINESS_STUDIO_RUNTIME_UI_DIR: /app/runtime-ui",
                    *(
                        [
                            "      BUSINESS_STUDIO_INTEGRATION_SECRETS_FILE: "
                            "/config/integration-secrets.json"
                        ]
                        if integration_secrets_path is not None
                        else []
                    ),
                    "    volumes:",
                    mount(runtime_config, "runtime.json"),
                    mount(version_root / 'blueprint.json', "blueprint.json"),
                    mount(version_root / 'initial-license.json', "initial-license.json"),
                    mount(version_root / 'license-trust-store.json', "license-trust-store.json"),
                    mount(version_root / 'auth.json', "auth.json"),
                    *(
                        [
                            mount(integration_secrets_path, "integration-secrets.json")
                        ]
                        if integration_secrets_path is not None
                        else []
                    ),
                    mount(app_root / 'webhook-secrets.json', "webhook-secrets.json"),
                    mount(app_root / 'report-recipients.json', "report-recipients.json"),
                    "      - license-state:/state",
                    *(
                        ["    group_add:", *[f"      - {gid}" for gid in secret_group_ids]]
                        if secret_group_ids
                        else []
                    ),
                    "    ports:",
                    f'      - "{self.bind_host}:{port}:8000"',
                    "    depends_on:",
                    "      db:",
                    "        condition: service_healthy",
                    "    restart: unless-stopped",
                    *_runtime_hardening(),
                    "    healthcheck:",
                    '      test: ["CMD", "python", "-c", "import urllib.request; urllib.request.urlopen(\'http://127.0.0.1:8000/healthz\')"]',
                    "      interval: 10s",
                    "      timeout: 3s",
                    "      retries: 5",
                    "volumes:",
                    "  postgres-data:",
                    f"    name: business-studio-{project_name}-postgres",
                    "  license-state:",
                    "    external: true",
                    f"    name: business-studio-{app_id}-license",
                    "",
                ]
            ),
            encoding="utf-8",
        )
        if os.name != "nt":
            path.chmod(0o600)

    @staticmethod
    def _write_private(path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
        with temporary.open("x", encoding="utf-8") as handle:
            handle.write(text)
        if os.name != "nt":
            temporary.chmod(0o600)
        os.replace(temporary, path)

    @staticmethod
    def _write_group_private(path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if os.name != "nt":
            path.parent.chmod(0o700)
        temporary = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
        try:
            with temporary.open("x", encoding="utf-8") as handle:
                handle.write(text)
            if os.name != "nt":
                temporary.chmod(0o640)
            os.replace(temporary, path)
        except OSError:
            temporary.unlink(missing_ok=True)
            raise

    def _stage_trust_store(self, app_root: Path, version_root: Path) -> None:
        """Copy the trusted public keys into the release, allowing only controlled rotation.

        The copy mounted into the Runtime is read-only and pinned by SHA-256. The last applied
        store is remembered per application, so a later deployment can add keys or move them
        forward (active -> retired -> distrusted) but never silently swap or re-trust a key.
        """
        assert self.license_trust_store is not None
        applied = app_root / "license-trust-store.json"
        if applied.exists():
            try:
                check_trust_store_transition(TrustStore.load(applied), self.license_trust_store)
            except TrustStoreError as error:
                raise DeploymentError(
                    f"Zmiana magazynu zaufanych kluczy odrzucona: {error}"
                ) from error
        content = self.license_trust_store.serialize()
        self._write_readonly(version_root / "license-trust-store.json", content)
        self._write_readonly(applied, content)

    def _ensure_environment(self, path: Path) -> None:
        values: dict[str, str] = {}
        if path.exists():
            try:
                for line in path.read_text(encoding="utf-8").splitlines():
                    key, separator, value = line.partition("=")
                    if separator and key == "DB_PASSWORD":
                        values[key] = value
            except OSError as error:
                raise DeploymentError("Nie można odczytać sekretów aplikacji.") from error
        password = values.get("DB_PASSWORD", "")
        if password and not re.fullmatch(r"[A-Za-z0-9_-]{32,100}", password):
            raise DeploymentError("Hasło PostgreSQL w konfiguracji jest nieprawidłowe.")
        if not password:
            password = secrets.token_urlsafe(32)
        content = f"DB_PASSWORD={password}\n"
        self._write_private(path, content)

    @staticmethod
    def _write_readonly(path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
        with temporary.open("x", encoding="utf-8") as handle:
            handle.write(text)
        if os.name != "nt":
            temporary.chmod(0o644)
        os.replace(temporary, path)

    @staticmethod
    def _available_port() -> int:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as candidate:
            candidate.bind(("127.0.0.1", 0))
            return int(candidate.getsockname()[1])


class FailedAuthLimiter:
    """Blokuje adres klienta po serii nieudanych prób klucza Deployment API.

    Po ``max_failures`` błędnych kluczach w oknie ``window_seconds`` kolejne
    żądania z tego adresu dostają 429 bez sprawdzania klucza, aż okno minie.
    Stan jest w pamięci procesu (jeden proces Buildera); restart go zeruje.
    """

    def __init__(
        self,
        max_failures: int = 10,
        window_seconds: float = 300.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.max_failures = max_failures
        self.window_seconds = window_seconds
        self._clock = clock
        self._failures: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def _recent(self, client: str, now: float) -> list[float]:
        recent = [
            moment
            for moment in self._failures.get(client, [])
            if now - moment < self.window_seconds
        ]
        if recent:
            self._failures[client] = recent
        else:
            self._failures.pop(client, None)
        return recent

    def is_blocked(self, client: str) -> bool:
        with self._lock:
            return len(self._recent(client, self._clock())) >= self.max_failures

    def record_failure(self, client: str) -> None:
        with self._lock:
            now = self._clock()
            recent = self._recent(client, now)
            recent.append(now)
            self._failures[client] = recent[-self.max_failures :]


_AUDIT_OUTCOMES = {401: "denied", 429: "rate_limited"}


class CreateReleaseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    blueprint: dict[str, Any]
    change_note: str = Field(default="", max_length=1000)
    project_id: str | None = Field(default=None, min_length=1, max_length=128)


class DeployRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    license: dict[str, Any] | None = None


class LicenseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    license: dict[str, Any]


def create_deployment_router(
    manager: DeploymentManager,
    *,
    integration_runtime_provider: Callable[[str | None, dict[str, Any]], dict[str, Any]]
    | None = None,
    auth_limiter: FailedAuthLimiter | None = None,
) -> APIRouter:
    router = APIRouter(prefix="/api/deployment", tags=["Deployment Manager"])
    limiter = auth_limiter or FailedAuthLimiter()

    def client_host(request: Request) -> str:
        # Bez zaufania do X-Forwarded-For: API ma działać w zaufanej sieci,
        # a nagłówek mógłby posłużyć do obejścia blokady.
        return request.client.host if request.client else "unknown"

    def audit(request: Request) -> Iterator[None]:
        client = client_host(request)
        route = request.scope.get("route")
        params = request.path_params
        version = params.get("version") or request.query_params.get("version")
        try:
            version_number = int(version) if version is not None else None
        except ValueError:
            version_number = None

        def record(outcome: str, status_code: int, detail: str = "") -> None:
            manager.store.record_audit(
                method=request.method,
                route=getattr(route, "path", request.url.path),
                app_id=params.get("app_id"),
                version=version_number,
                outcome=outcome,
                status_code=status_code,
                client_host=client,
                detail=detail,
            )

        if limiter.is_blocked(client):
            record("rate_limited", 429)
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Zbyt wiele nieudanych prób klucza API. Spróbuj później.",
            )
        try:
            yield
        except HTTPException as error:
            outcome = _AUDIT_OUTCOMES.get(error.status_code, "rejected")
            record(outcome, error.status_code, str(error.detail))
            raise
        except Exception as error:
            record("error", 500, type(error).__name__)
            raise
        else:
            record("ok", getattr(route, "status_code", None) or 200)

    def authenticate(request: Request, x_deployment_key: str | None = Header(default=None)) -> None:
        if not x_deployment_key or not hmac.compare_digest(manager.access_key, x_deployment_key):
            limiter.record_failure(client_host(request))
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED, detail="Nieprawidłowy klucz API."
            )

    auth = [Depends(audit), Depends(authenticate)]

    def call(function, *args, **kwargs):
        try:
            return function(*args, **kwargs)
        except DeploymentNotFound as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except DeploymentError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error

    def app_versions(app_id: str) -> dict[int, str]:
        return {
            item["version"]: item["app_version"] for item in manager.store.list_versions(app_id)
        }

    def deployment_result(app_id: str, result: dict[str, Any]) -> dict[str, Any]:
        view = public_deployment(result, app_versions(app_id)) or {}
        view["simulated"] = manager.simulation
        view["previous_runtime_stop_warning"] = result.get("previous_runtime_stop_warning")
        if "login_urls" in result:
            view["login_urls"] = result["login_urls"]
            view["credentials_returned_once"] = result.get("credentials_returned_once", False)
        return view

    @router.post("/apps", dependencies=auth, status_code=201)
    def create_app(request: CreateReleaseRequest) -> dict[str, Any]:
        return call(
            manager.create_app,
            request.blueprint,
            request.change_note,
            request.project_id,
        )

    @router.get("/projects/{project_id}/app", dependencies=auth)
    def get_project_app(project_id: str) -> dict[str, Any]:
        app = manager.store.get_app_by_project_id(project_id)
        if app is None:
            raise HTTPException(status_code=404, detail="Projekt nie ma rejestru wydań.")
        return {
            "app_id": app["app_id"],
            "name": app["name"],
            "created_at": app["created_at"],
            "source_project_id": app["source_project_id"],
        }

    @router.get("/apps/{app_id}", dependencies=auth)
    def get_status(app_id: str) -> dict[str, Any]:
        result = call(manager.status, app_id)
        versions = {item["version"]: item["app_version"] for item in result["versions"]}
        result["active_deployment"] = public_deployment(result["active_deployment"], versions)
        result["deployments"] = [
            public_deployment(item, versions) for item in result["deployments"]
        ]
        return result

    @router.post("/apps/{app_id}/health-check", dependencies=auth)
    def health_check(app_id: str) -> dict[str, Any]:
        result = call(manager.check_health, app_id)
        view = public_deployment(result, app_versions(app_id)) or {}
        view["simulated"] = manager.simulation
        return view

    @router.post("/apps/{app_id}/versions", dependencies=auth, status_code=201)
    def create_version(app_id: str, request: CreateReleaseRequest) -> dict[str, Any]:
        return call(manager.create_version, app_id, request.blueprint, request.change_note)

    @router.get("/apps/{app_id}/versions", dependencies=auth)
    def list_versions(app_id: str) -> list[dict[str, Any]]:
        if manager.store.get_app(app_id) is None:
            raise HTTPException(status_code=404, detail="Nie znaleziono aplikacji.")
        return [
            {key: value for key, value in item.items() if key != "blueprint"}
            for item in manager.store.list_versions(app_id)
        ]

    @router.post("/apps/{app_id}/versions/{version}/publish", dependencies=auth)
    def publish(app_id: str, version: int) -> dict[str, Any]:
        return call(manager.publish, app_id, version)

    @router.post("/apps/{app_id}/license", dependencies=auth)
    def activate_license(app_id: str, request: LicenseRequest) -> dict[str, Any]:
        return call(manager.activate_license, app_id, request.license)

    @router.post("/apps/{app_id}/rollback/{version}", dependencies=auth, status_code=201)
    def rollback(app_id: str, version: int, request: Request) -> dict[str, Any]:
        note = request.query_params.get("note", "")
        return call(manager.rollback_version, app_id, version, note)

    @router.post(
        "/apps/{app_id}/deployment-rollback/{version}",
        dependencies=auth,
        status_code=201,
    )
    def rollback_deployment(app_id: str, version: int) -> dict[str, Any]:
        return deployment_result(app_id, call(manager.rollback_deployment, app_id, version))

    @router.post("/apps/{app_id}/deployments", dependencies=auth, status_code=201)
    def deploy(app_id: str, version: int, request: DeployRequest) -> dict[str, Any]:
        app = manager.store.get_app(app_id)
        release = manager.store.get_version(app_id, version)
        if app is None or release is None:
            return call(manager.deploy, app_id, version, request.license)
        integration_runtime = None
        if integration_runtime_provider is not None:
            try:
                integration_runtime = integration_runtime_provider(
                    app.get("source_project_id"), release["blueprint"]
                )
            except DeploymentError as error:
                raise HTTPException(status_code=422, detail=str(error)) from error
        return deployment_result(
            app_id,
            call(
                manager.deploy,
                app_id,
                version,
                request.license,
                integration_runtime,
            ),
        )

    @router.post("/apps/{app_id}/backups", dependencies=auth, status_code=201)
    def backup(app_id: str) -> dict[str, Any]:
        return call(manager.backup, app_id)

    @router.get("/apps/{app_id}/backups", dependencies=auth)
    def list_backups(app_id: str) -> list[dict[str, Any]]:
        return call(manager.list_backups, app_id)

    @router.get("/audit", dependencies=auth)
    def list_audit(limit: int = Query(default=100, ge=1, le=1000)) -> list[dict[str, Any]]:
        return manager.store.list_audit(limit)

    return router
