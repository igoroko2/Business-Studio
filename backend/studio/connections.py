"""Encrypted, project-scoped integration connection management."""

from __future__ import annotations

import hmac
import json
import os
import sqlite3
import threading
import uuid
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from core.integrations import IntegrationManifest, IntegrationRegistry
from studio.projects import ProjectNotFound, ProjectStore

ConnectionEnvironment = Literal["test", "production"]
MAX_CREDENTIAL_BYTES = 32_768
MAX_CONNECTION_REQUEST_BYTES = 64 * 1024
MAX_CONNECTIONS_PER_PROJECT = 500
MAX_AUDIT_EVENTS = 10_000


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


class ConnectionErrorBase(RuntimeError):
    """Base error that never includes credential values."""


class ConnectionNotFound(ConnectionErrorBase):
    pass


class ConnectionConflict(ConnectionErrorBase):
    pass


class ConnectionUnavailable(ConnectionErrorBase):
    pass


class ConnectionValidationError(ConnectionErrorBase):
    pass


class ConnectionCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    project_id: str = Field(min_length=1, max_length=80)
    integration_id: str = Field(min_length=1, max_length=128)
    integration_version: str = Field(min_length=1, max_length=128)
    environment: ConnectionEnvironment
    name: str = Field(min_length=1, max_length=120)
    credentials: dict[str, str] = Field(max_length=50)


class ConnectionCredentialsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    credentials: dict[str, str] = Field(max_length=50)


class ConnectionManager:
    """Persist provider secrets encrypted and expose metadata-only operations."""

    def __init__(
        self,
        path: Path,
        access_key: str,
        encryption_keys: list[str],
        projects: ProjectStore,
        registry: IntegrationRegistry,
        test_adapters: Mapping[
            tuple[str, str], Callable[[dict[str, str]], bool]
        ] | None = None,
    ) -> None:
        if len(access_key) < 32:
            raise ValueError("Klucz dostępu do połączeń musi mieć co najmniej 32 znaki.")
        if not encryption_keys:
            raise ValueError("Wymagany jest co najmniej jeden klucz szyfrowania Fernet.")
        try:
            fernets = [Fernet(key.encode("ascii")) for key in encryption_keys]
        except (UnicodeError, ValueError) as error:
            raise ValueError("Niepoprawny zestaw kluczy szyfrowania połączeń.") from error

        self.path = path.resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if os.name != "nt":
            self.path.parent.chmod(0o700)
        self.access_key = access_key
        self.fernet = MultiFernet(fernets)
        self.projects = projects
        self.registry = registry
        self.test_adapters = dict(test_adapters or {})
        self._init_lock = threading.Lock()
        self._write_lock = threading.RLock()
        self._initialized = False

    @classmethod
    def from_environment(
        cls, projects: ProjectStore, registry: IntegrationRegistry
    ) -> ConnectionManager | None:
        access_key = os.environ.get("BUSINESS_STUDIO_CONNECTIONS_ACCESS_KEY")
        raw_keys = os.environ.get("BUSINESS_STUDIO_CONNECTIONS_FERNET_KEYS")
        if access_key is None and raw_keys is None:
            return None
        if not access_key or not raw_keys:
            raise RuntimeError(
                "Do zarządzania połączeniami wymagane są oba ustawienia "
                "BUSINESS_STUDIO_CONNECTIONS_ACCESS_KEY i "
                "BUSINESS_STUDIO_CONNECTIONS_FERNET_KEYS."
            )
        keys = [item.strip() for item in raw_keys.split(",") if item.strip()]
        data_root = Path(
            os.environ.get(
                "BUSINESS_STUDIO_DATA_ROOT", str(Path.home() / ".business-studio")
            )
        )
        selected_path = Path(
            os.environ.get(
                "BUSINESS_STUDIO_CONNECTIONS_DB",
                str(data_root / "integration-connections.sqlite3"),
            )
        )
        return cls(selected_path, access_key, keys, projects, registry)

    def authorized(self, supplied_key: str | None) -> bool:
        return bool(supplied_key) and hmac.compare_digest(self.access_key, supplied_key)

    def _ensure_schema(self) -> None:
        if self._initialized:
            return
        with self._init_lock:
            if self._initialized:
                return
            connection = sqlite3.connect(self.path, timeout=15)
            try:
                connection.execute("PRAGMA journal_mode=WAL")
                connection.execute("PRAGMA synchronous=FULL")
                connection.execute("PRAGMA secure_delete=ON")
                connection.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS studio_integration_connections (
                        connection_id TEXT PRIMARY KEY,
                        project_id TEXT NOT NULL,
                        integration_id TEXT NOT NULL,
                        integration_version TEXT NOT NULL,
                        manifest_sha256 TEXT NOT NULL,
                        environment TEXT NOT NULL CHECK(environment IN ('test', 'production')),
                        name TEXT NOT NULL,
                        encrypted_credentials BLOB NOT NULL,
                        enabled INTEGER NOT NULL CHECK(enabled IN (0, 1)),
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        rotated_at TEXT NOT NULL,
                        last_test_at TEXT,
                        last_test_status TEXT NOT NULL DEFAULT 'never'
                            CHECK(last_test_status IN ('never', 'succeeded', 'failed')),
                        UNIQUE(project_id, integration_id, integration_version, environment, name)
                    );
                    CREATE INDEX IF NOT EXISTS idx_studio_connections_project
                        ON studio_integration_connections(project_id, environment, updated_at DESC);
                    CREATE TABLE IF NOT EXISTS studio_integration_connection_audit (
                        event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                        connection_id TEXT,
                        project_id TEXT NOT NULL,
                        action TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        details_json TEXT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_studio_connection_audit_project
                        ON studio_integration_connection_audit(project_id, event_id DESC);
                    """
                )
                connection.commit()
            finally:
                connection.close()
            if os.name != "nt":
                try:
                    self.path.chmod(0o600)
                    Path(f"{self.path}-wal").chmod(0o600)
                    Path(f"{self.path}-shm").chmod(0o600)
                except OSError:
                    pass
            self._initialized = True

    def _connect(self) -> sqlite3.Connection:
        self._ensure_schema()
        connection = sqlite3.connect(self.path, timeout=15)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout=15000")
        connection.execute("PRAGMA secure_delete=ON")
        return connection

    @contextmanager
    def _session(self) -> Iterator[sqlite3.Connection]:
        connection = self._connect()
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def _manifest(
        self, integration_id: str, version: str, *, allow_deprecated: bool = False
    ) -> IntegrationManifest:
        manifest = self.registry.get(integration_id, version)
        if manifest is None or manifest.status == "disabled":
            raise ConnectionUnavailable("Nie znaleziono aktywnej wersji integracji.")
        if manifest.status == "deprecated" and not allow_deprecated:
            raise ConnectionUnavailable("Nie można utworzyć połączenia dla wycofanej wersji.")
        return manifest

    def _validate_credentials(
        self, manifest: IntegrationManifest, credentials: dict[str, str]
    ) -> bytes:
        fields = {item.id: item for item in manifest.credential_fields}
        if set(credentials) - fields.keys():
            raise ConnectionValidationError("Poświadczenia zawierają nieznane pola.")
        if any(not isinstance(value, str) or not value.strip() for value in credentials.values()):
            raise ConnectionValidationError("Wartości poświadczeń muszą być niepustym tekstem.")
        if any(len(value) > 8192 for value in credentials.values()):
            raise ConnectionValidationError("Wartość poświadczenia przekracza dozwolony rozmiar.")
        missing = [
            field.id for field in manifest.credential_fields
            if field.required and not credentials.get(field.id, "").strip()
        ]
        if missing:
            raise ConnectionValidationError("Brakuje wymaganych pól poświadczeń.")
        encoded = json.dumps(
            credentials, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
        if len(encoded) > MAX_CREDENTIAL_BYTES:
            raise ConnectionValidationError("Poświadczenia przekraczają dozwolony rozmiar.")
        return encoded

    def _require_project(self, project_id: str) -> None:
        try:
            self.projects.get(project_id)
        except ProjectNotFound as error:
            raise ConnectionNotFound("Nie znaleziono projektu.") from error

    def _view(self, row: sqlite3.Row, manifest: IntegrationManifest | None) -> dict[str, Any]:
        is_current = bool(
            manifest
            and IntegrationRegistry.fingerprint(manifest) == row["manifest_sha256"]
        )
        return {
            "id": row["connection_id"],
            "project_id": row["project_id"],
            "integration_id": row["integration_id"],
            "integration_version": row["integration_version"],
            "manifest_status": "current" if is_current else "changed_or_missing",
            "environment": row["environment"],
            "name": row["name"],
            "enabled": bool(row["enabled"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "rotated_at": row["rotated_at"],
            "last_test_at": row["last_test_at"],
            "last_test_status": row["last_test_status"],
            "test_available": (
                row["integration_id"], row["integration_version"]
            ) in self.test_adapters,
        }

    def _audit(
        self,
        connection: sqlite3.Connection,
        *,
        connection_id: str | None,
        project_id: str,
        action: str,
        details: dict[str, str] | None = None,
    ) -> None:
        connection.execute(
            "INSERT INTO studio_integration_connection_audit "
            "(connection_id, project_id, action, created_at, details_json) "
            "VALUES (?, ?, ?, ?, ?)",
            (
                connection_id,
                project_id,
                action,
                _now(),
                json.dumps(details or {}, sort_keys=True, separators=(",", ":")),
            ),
        )
        connection.execute(
            "DELETE FROM studio_integration_connection_audit WHERE event_id IN "
            "(SELECT event_id FROM studio_integration_connection_audit "
            "ORDER BY event_id DESC LIMIT -1 OFFSET ?)",
            (MAX_AUDIT_EVENTS,),
        )

    def list(
        self, project_id: str, environment: ConnectionEnvironment | None = None
    ) -> list[dict[str, Any]]:
        self._require_project(project_id)
        query = "SELECT * FROM studio_integration_connections WHERE project_id=?"
        parameters: tuple[Any, ...] = (project_id,)
        if environment is not None:
            query += " AND environment=?"
            parameters += (environment,)
        query += " ORDER BY environment, integration_id, name LIMIT ?"
        parameters += (MAX_CONNECTIONS_PER_PROJECT + 1,)
        with self._session() as connection:
            rows = connection.execute(query, parameters).fetchall()
        return [
            self._view(
                row,
                self.registry.get(row["integration_id"], row["integration_version"]),
            )
            for row in rows[:MAX_CONNECTIONS_PER_PROJECT]
        ]

    def create(self, request: ConnectionCreateRequest) -> dict[str, Any]:
        self._require_project(request.project_id)
        name = request.name.strip()
        if not name:
            raise ConnectionValidationError("Nazwa połączenia jest wymagana.")
        manifest = self._manifest(request.integration_id, request.integration_version)
        credentials = self._validate_credentials(manifest, request.credentials)
        encrypted = self.fernet.encrypt(credentials)
        connection_id = str(uuid.uuid4())
        timestamp = _now()
        try:
            with self._write_lock, self._session() as connection:
                count = connection.execute(
                    "SELECT COUNT(*) FROM studio_integration_connections WHERE project_id=?",
                    (request.project_id,),
                ).fetchone()[0]
                if count >= MAX_CONNECTIONS_PER_PROJECT:
                    raise ConnectionUnavailable("Projekt osiągnął limit połączeń.")
                connection.execute(
                    "INSERT INTO studio_integration_connections "
                    "(connection_id, project_id, integration_id, integration_version, "
                    "manifest_sha256, environment, name, encrypted_credentials, enabled, "
                    "created_at, updated_at, rotated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?)",
                    (
                        connection_id,
                        request.project_id,
                        manifest.id,
                        manifest.version,
                        self.registry.fingerprint(manifest),
                        request.environment,
                        name,
                        encrypted,
                        timestamp,
                        timestamp,
                        timestamp,
                    ),
                )
                self._audit(
                    connection,
                    connection_id=connection_id,
                    project_id=request.project_id,
                    action="created",
                    details={
                        "integration_id": manifest.id,
                        "integration_version": manifest.version,
                        "environment": request.environment,
                    },
                )
                row = connection.execute(
                    "SELECT * FROM studio_integration_connections WHERE connection_id=?",
                    (connection_id,),
                ).fetchone()
        except sqlite3.IntegrityError as error:
            raise ConnectionConflict("Połączenie o tej nazwie już istnieje.") from error
        assert row is not None
        return self._view(row, manifest)

    def rotate(self, connection_id: str, credentials: dict[str, str]) -> dict[str, Any]:
        with self._write_lock, self._session() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT * FROM studio_integration_connections WHERE connection_id=?",
                (connection_id,),
            ).fetchone()
            if row is None:
                raise ConnectionNotFound("Nie znaleziono połączenia.")
            manifest = self._manifest(
                row["integration_id"], row["integration_version"], allow_deprecated=True
            )
            if self.registry.fingerprint(manifest) != row["manifest_sha256"]:
                raise ConnectionUnavailable("Manifest połączenia uległ zmianie.")
            encoded = self._validate_credentials(manifest, credentials)
            timestamp = _now()
            connection.execute(
                "UPDATE studio_integration_connections SET encrypted_credentials=?, "
                "updated_at=?, rotated_at=?, last_test_at=NULL, last_test_status='never' "
                "WHERE connection_id=?",
                (self.fernet.encrypt(encoded), timestamp, timestamp, connection_id),
            )
            self._audit(
                connection,
                connection_id=connection_id,
                project_id=row["project_id"],
                action="rotated",
                details={"environment": row["environment"]},
            )
            updated = connection.execute(
                "SELECT * FROM studio_integration_connections WHERE connection_id=?",
                (connection_id,),
            ).fetchone()
        assert updated is not None
        return self._view(updated, manifest)

    def set_enabled(self, connection_id: str, enabled: bool) -> dict[str, Any]:
        timestamp = _now()
        with self._write_lock, self._session() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT * FROM studio_integration_connections WHERE connection_id=?",
                (connection_id,),
            ).fetchone()
            if row is None:
                raise ConnectionNotFound("Nie znaleziono połączenia.")
            manifest = self.registry.get(row["integration_id"], row["integration_version"])
            if enabled and (
                manifest is None
                or manifest.status == "disabled"
                or self.registry.fingerprint(manifest) != row["manifest_sha256"]
            ):
                raise ConnectionUnavailable("Nie można włączyć niezgodnego połączenia.")
            connection.execute(
                "UPDATE studio_integration_connections SET enabled=?, updated_at=? "
                "WHERE connection_id=?",
                (int(enabled), timestamp, connection_id),
            )
            self._audit(
                connection,
                connection_id=connection_id,
                project_id=row["project_id"],
                action="enabled" if enabled else "disabled",
                details={"environment": row["environment"]},
            )
            updated = connection.execute(
                "SELECT * FROM studio_integration_connections WHERE connection_id=?",
                (connection_id,),
            ).fetchone()
        assert updated is not None
        return self._view(updated, manifest)

    def delete(self, connection_id: str) -> None:
        """Remove a stored connection without claiming remote token revocation."""
        with self._write_lock, self._session() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT project_id, environment FROM studio_integration_connections "
                "WHERE connection_id=?",
                (connection_id,),
            ).fetchone()
            if row is None:
                raise ConnectionNotFound("Nie znaleziono połączenia.")
            self._audit(
                connection,
                connection_id=connection_id,
                project_id=row["project_id"],
                action="deleted",
                details={"environment": row["environment"]},
            )
            connection.execute(
                "DELETE FROM studio_integration_connections WHERE connection_id=?",
                (connection_id,),
            )

    def test(self, connection_id: str) -> dict[str, Any]:
        with self._session() as connection:
            row = connection.execute(
                "SELECT * FROM studio_integration_connections WHERE connection_id=?",
                (connection_id,),
            ).fetchone()
        if row is None:
            raise ConnectionNotFound("Nie znaleziono połączenia.")
        if row["environment"] != "test":
            raise ConnectionUnavailable(
                "Test połączenia jest dozwolony wyłącznie dla środowiska testowego."
            )
        if not row["enabled"]:
            raise ConnectionUnavailable("Połączenie jest wyłączone.")
        manifest = self._manifest(
            row["integration_id"], row["integration_version"], allow_deprecated=True
        )
        if self.registry.fingerprint(manifest) != row["manifest_sha256"]:
            raise ConnectionUnavailable("Manifest połączenia uległ zmianie.")
        tester = self.test_adapters.get((manifest.id, manifest.version))
        if tester is None:
            raise ConnectionUnavailable("Brak testera dla tego połączenia.")
        try:
            plaintext = self.fernet.decrypt(row["encrypted_credentials"])
            credentials = json.loads(plaintext.decode("utf-8"))
            if not isinstance(credentials, dict) or any(
                not isinstance(key, str) or not isinstance(value, str)
                for key, value in credentials.items()
            ):
                raise ValueError("Invalid encrypted data")
            succeeded = bool(tester(credentials))
        except Exception:
            # Provider errors can contain credential material; keep them out of API/logs.
            succeeded = False
        timestamp = _now()
        status_value = "succeeded" if succeeded else "failed"
        with self._write_lock, self._session() as connection:
            connection.execute(
                "UPDATE studio_integration_connections SET last_test_at=?, "
                "last_test_status=?, updated_at=? WHERE connection_id=?",
                (timestamp, status_value, timestamp, connection_id),
            )
            self._audit(
                connection,
                connection_id=connection_id,
                project_id=row["project_id"],
                action="tested",
                details={"result": status_value, "environment": row["environment"]},
            )
        return {
            "success": succeeded,
            "message": (
                "Połączenie działa."
                if succeeded
                else "Nie udało się potwierdzić połączenia."
            ),
            "tested_at": timestamp,
        }

    def run_with_credentials(
        self,
        connection_id: str,
        *,
        project_id: str,
        integration_id: str,
        integration_version: str,
        environment: ConnectionEnvironment,
        operation: Callable[[dict[str, str]], Any],
    ) -> Any:
        """Pass secrets only to a trusted host callback; never return them directly."""
        with self._session() as connection:
            row = connection.execute(
                "SELECT * FROM studio_integration_connections WHERE connection_id=?",
                (connection_id,),
            ).fetchone()
        if row is None:
            raise ConnectionNotFound("Nie znaleziono połączenia.")
        if not row["enabled"] or (
            row["project_id"], row["integration_id"], row["integration_version"],
            row["environment"],
        ) != (project_id, integration_id, integration_version, environment):
            raise ConnectionUnavailable("Połączenie nie jest dostępne w tym zakresie.")
        manifest = self._manifest(integration_id, integration_version, allow_deprecated=True)
        if self.registry.fingerprint(manifest) != row["manifest_sha256"]:
            raise ConnectionUnavailable("Manifest połączenia uległ zmianie.")
        try:
            plaintext = self.fernet.decrypt(row["encrypted_credentials"])
            credentials = json.loads(plaintext.decode("utf-8"))
        except (InvalidToken, UnicodeError, json.JSONDecodeError) as error:
            raise ConnectionUnavailable("Nie można odszyfrować poświadczeń.") from error
        if not isinstance(credentials, dict) or any(
            not isinstance(key, str) or not isinstance(value, str)
            for key, value in credentials.items()
        ):
            raise ConnectionUnavailable("Niepoprawny zapis poświadczeń.")
        return operation(credentials)

    def rotate_encryption_keys(self) -> int:
        """Re-encrypt every stored secret with the primary configured Fernet key."""
        changed = 0
        with self._write_lock, self._session() as connection:
            connection.execute("BEGIN IMMEDIATE")
            rows = connection.execute(
                "SELECT connection_id, project_id, encrypted_credentials "
                "FROM studio_integration_connections"
            ).fetchall()
            for row in rows:
                try:
                    rotated = self.fernet.rotate(row["encrypted_credentials"])
                except InvalidToken as error:
                    raise ConnectionUnavailable(
                        "Nie można odszyfrować jednego z zapisanych poświadczeń."
                    ) from error
                connection.execute(
                    "UPDATE studio_integration_connections SET encrypted_credentials=? "
                    "WHERE connection_id=?",
                    (rotated, row["connection_id"]),
                )
                self._audit(
                    connection,
                    connection_id=row["connection_id"],
                    project_id=row["project_id"],
                    action="encryption_key_rotated",
                )
                changed += 1
        return changed

    def audit_events(self, project_id: str, limit: int = 100) -> list[dict[str, Any]]:
        self._require_project(project_id)
        with self._session() as connection:
            rows = connection.execute(
                "SELECT connection_id, project_id, action, created_at, details_json "
                "FROM studio_integration_connection_audit WHERE project_id=? "
                "ORDER BY event_id DESC LIMIT ?",
                (project_id, min(max(limit, 1), 500)),
            ).fetchall()
        return [
            {
                "connection_id": row["connection_id"],
                "project_id": row["project_id"],
                "action": row["action"],
                "created_at": row["created_at"],
                "details": json.loads(row["details_json"]),
                "actor_user_id": None,
            }
            for row in rows
        ]


def _validated_request(model: type[BaseModel], payload: Any) -> BaseModel:
    try:
        return model.model_validate(payload)
    except ValidationError as error:
        # Never return Pydantic's input payload: it may contain provider secrets.
        raise HTTPException(
            status_code=422, detail="Niepoprawna konfiguracja połączenia."
        ) from error


async def _read_limited_json(request: Request) -> Any:
    raw_length = request.headers.get("content-length")
    if raw_length is not None:
        try:
            content_length = int(raw_length)
        except ValueError as error:
            raise HTTPException(status_code=400, detail="Niepoprawna długość żądania.") from error
        if content_length < 0:
            raise HTTPException(status_code=400, detail="Niepoprawna długość żądania.")
        if content_length > MAX_CONNECTION_REQUEST_BYTES:
            raise HTTPException(status_code=413, detail="Żądanie przekracza dozwolony rozmiar.")

    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_CONNECTION_REQUEST_BYTES:
            raise HTTPException(status_code=413, detail="Żądanie przekracza dozwolony rozmiar.")
        chunks.append(chunk)
    try:
        return json.loads(b"".join(chunks))
    except (ValueError, UnicodeError) as error:
        raise HTTPException(status_code=422, detail="Niepoprawny dokument JSON.") from error


def _connection_error(error: ConnectionErrorBase) -> HTTPException:
    if isinstance(error, ConnectionNotFound):
        status_code = 404
    elif isinstance(error, (ConnectionConflict, ConnectionUnavailable)):
        status_code = 409
    else:
        status_code = 422
    return HTTPException(status_code=status_code, detail=str(error))


def create_connections_router(manager: ConnectionManager | None) -> APIRouter:
    router = APIRouter(prefix="/api/connections", tags=["integration connections"])

    def require_manager(request: Request) -> ConnectionManager:
        if manager is None:
            raise HTTPException(
                status_code=503,
                detail="Menedżer połączeń nie jest skonfigurowany po stronie serwera.",
            )
        if not manager.authorized(request.headers.get("X-Studio-Connections-Key")):
            raise HTTPException(status_code=401, detail="Brak uprawnień do menedżera połączeń.")
        return manager

    @router.get("")
    def list_connections(
        request: Request,
        project_id: str,
        environment: ConnectionEnvironment | None = None,
    ) -> dict[str, Any]:
        active = require_manager(request)
        try:
            return {"connections": active.list(project_id, environment)}
        except ConnectionErrorBase as error:
            raise _connection_error(error) from error
        except ProjectNotFound as error:
            raise HTTPException(status_code=404, detail="Nie znaleziono projektu.") from error

    @router.post("", status_code=201)
    async def create_connection(request: Request) -> dict[str, Any]:
        active = require_manager(request)
        payload = await _read_limited_json(request)
        data = _validated_request(ConnectionCreateRequest, payload)
        try:
            return {"connection": active.create(data)}
        except ConnectionErrorBase as error:
            raise _connection_error(error) from error
        except ProjectNotFound as error:
            raise HTTPException(status_code=404, detail="Nie znaleziono projektu.") from error

    @router.put("/{connection_id}/credentials")
    async def rotate_credentials(connection_id: str, request: Request) -> dict[str, Any]:
        active = require_manager(request)
        payload = await _read_limited_json(request)
        data = _validated_request(ConnectionCredentialsRequest, payload)
        try:
            return {"connection": active.rotate(connection_id, data.credentials)}
        except ConnectionErrorBase as error:
            raise _connection_error(error) from error

    @router.post("/{connection_id}/test")
    def test_connection(connection_id: str, request: Request) -> dict[str, Any]:
        active = require_manager(request)
        try:
            return active.test(connection_id)
        except ConnectionErrorBase as error:
            raise _connection_error(error) from error

    @router.post("/{connection_id}/disable")
    def disable_connection(connection_id: str, request: Request) -> dict[str, Any]:
        active = require_manager(request)
        try:
            return {"connection": active.set_enabled(connection_id, False)}
        except ConnectionErrorBase as error:
            raise _connection_error(error) from error

    @router.post("/{connection_id}/enable")
    def enable_connection(connection_id: str, request: Request) -> dict[str, Any]:
        active = require_manager(request)
        try:
            return {"connection": active.set_enabled(connection_id, True)}
        except ConnectionErrorBase as error:
            raise _connection_error(error) from error

    @router.delete("/{connection_id}", status_code=204)
    def delete_connection(connection_id: str, request: Request) -> None:
        active = require_manager(request)
        try:
            active.delete(connection_id)
        except ConnectionErrorBase as error:
            raise _connection_error(error) from error

    @router.get("/audit")
    def list_audit_events(request: Request, project_id: str, limit: int = 100) -> dict[str, Any]:
        active = require_manager(request)
        try:
            return {"events": active.audit_events(project_id, limit)}
        except ConnectionErrorBase as error:
            raise _connection_error(error) from error
        except ProjectNotFound as error:
            raise HTTPException(status_code=404, detail="Nie znaleziono projektu.") from error

    @router.post("/encryption/rotate")
    def rotate_encryption_key(request: Request) -> dict[str, int]:
        active = require_manager(request)
        try:
            return {"rotated": active.rotate_encryption_keys()}
        except ConnectionErrorBase as error:
            raise _connection_error(error) from error

    return router
