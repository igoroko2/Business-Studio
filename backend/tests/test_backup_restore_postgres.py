"""End-to-end check of ``BackupManager`` against a real PostgreSQL 16 server.

The production code runs ``docker compose ... exec -T db <pg tool>`` against the
deployment's ``db`` service. Here a test-only ``docker`` shim on ``PATH`` accepts exactly
that command shape and runs the same PostgreSQL tool against the disposable test server
(locally, or inside the CI ``postgres:16`` service container). Everything else is the
production path: real ``pg_dump -Fc``, real ``age`` encryption with a fresh key, the
restore drill into a temporary database, checksum manifest, and ``pg_restore --clean``.

Only synthetic data is used. The test drops only the databases it created.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import MetaData, create_engine, select, text
from sqlalchemy.engine import URL, Engine

from core.blueprint import Blueprint, BlueprintMeta, Entity, EntityField, FieldType, Role, Scope
from runtime.permissions import RuntimePrincipal
from runtime.records import RecordStore
from runtime.schema import MIGRATION_TABLE, apply_schema
from studio.deployments import BackupManager, DeploymentError

ADMIN = RuntimePrincipal(role="admin", user_id="backup-drill")

SHIM = r'''#!/usr/bin/env python3
"""Test-only stand-in for ``docker compose ... exec -T db <tool>``."""
import json, os, subprocess, sys

args = sys.argv[1:]
config = json.loads(os.environ["BS_BACKUP_SHIM"])
with open(config["log"], "a", encoding="utf-8") as log:
    log.write(json.dumps(args) + "\n")
try:
    assert args[0] == "compose" and args[1] == "--env-file" and args[3] == "-p"
    assert args[5] == "-f" and args[7:10] == ["exec", "-T", "db"]
except (AssertionError, IndexError):
    sys.exit("shim: unexpected docker command " + json.dumps(args))
project, command = args[4], args[10:]
if command[0] not in {"pg_dump", "pg_restore", "createdb", "dropdb"}:
    sys.exit("shim: tool not allowed " + command[0])
if command[0] == config.get("fail"):
    sys.exit("shim: simulated failure of " + command[0])
database = config["databases"][project]
command = [database if item == "business_studio" else item for item in command]
command = [command[0], *config["connection"], *command[1:]]
if config["container"]:
    command = [config["docker"], "exec", "-i", "-e", "PGPASSWORD", config["container"], *command]
os.execvpe(command[0], command, {**os.environ, "PGPASSWORD": config["password"]})
'''


def _blueprint() -> Blueprint:
    return Blueprint(
        meta=BlueprintMeta(name="Backup drill"),
        entities=[
            Entity(
                name="customer",
                label="Klient",
                fields=[
                    EntityField(name="name", label="Nazwa", type=FieldType.TEXT, required=True),
                    EntityField(name="email", label="E-mail", type=FieldType.EMAIL, unique=True),
                    EntityField(name="balance", label="Saldo", type=FieldType.DECIMAL),
                    EntityField(name="note", label="Notatka", type=FieldType.TEXT),
                ],
            ),
            Entity(
                name="task",
                label="Zadanie",
                fields=[
                    EntityField(name="title", label="Tytuł", type=FieldType.TEXT, required=True),
                    EntityField(
                        name="customer_id",
                        label="Klient",
                        type=FieldType.RELATION,
                        target="customer",
                        required=True,
                        on_delete="restrict",
                    ),
                ],
            ),
        ],
        roles=[Role(name="admin", label="Administrator", admin=True)],
    )


def _table_rows(engine: Engine) -> dict[str, list[tuple]]:
    metadata = MetaData()
    metadata.reflect(engine)
    with engine.connect() as connection:
        return {
            name: sorted((tuple(row) for row in connection.execute(select(table))), key=repr)
            for name, table in sorted(metadata.tables.items())
        }


def _databases(maintenance: Engine) -> set[str]:
    with maintenance.connect() as connection:
        return set(connection.execute(text("SELECT datname FROM pg_database")).scalars())


# Set by the PostgreSQL CI job: there a missing prerequisite must fail the run instead of
# silently skipping the only test that runs BackupManager against a real server.
REQUIRED_ENV = "BS_REQUIRE_BACKUP_DRILL"


def _unavailable(reason: str) -> None:
    if os.environ.get(REQUIRED_ENV) == "1":
        pytest.fail(f"{reason} ({REQUIRED_ENV}=1: the backup drill may not be skipped).")
    pytest.skip(reason)


@pytest.fixture(autouse=True)
def _drill_prerequisites() -> None:
    if not os.environ.get("TEST_DATABASE_URL"):
        _unavailable("TEST_DATABASE_URL is not configured for the PostgreSQL backup drill.")


@pytest.fixture
def age_key(tmp_path) -> tuple[Path, str]:
    if shutil.which("age") is None or shutil.which("age-keygen") is None:
        if os.environ.get("CI"):
            pytest.fail("CI must install age/age-keygen; the backup drill may not be skipped.")
        _unavailable("Install age and age-keygen to run the backup drill.")
    identity = tmp_path / "keys" / "backup.agekey"
    identity.parent.mkdir()
    subprocess.run(["age-keygen", "-o", str(identity)], check=True, capture_output=True)
    identity.chmod(0o600)
    recipient = subprocess.run(
        ["age-keygen", "-y", str(identity)], check=True, capture_output=True, text=True
    ).stdout.strip()
    return identity, recipient


@pytest.fixture
def docker_shim(tmp_path, postgres_url: URL, monkeypatch):
    """Route BackupManager's ``docker compose exec db`` calls to the test server."""
    container = os.environ.get("TEST_POSTGRES_DOCKER_CONTAINER", "")
    if container:
        connection = ["--host=127.0.0.1"]
    else:
        if shutil.which("pg_dump") is None or shutil.which("pg_restore") is None:
            _unavailable("Install pg_dump/pg_restore or set TEST_POSTGRES_DOCKER_CONTAINER.")
        connection = [f"--host={postgres_url.host or 'localhost'}"]
        if postgres_url.port:
            connection.append(f"--port={postgres_url.port}")
    if postgres_url.username:
        connection.append(f"--username={postgres_url.username}")
    bin_dir = tmp_path / "shim-bin"
    bin_dir.mkdir()
    shim = bin_dir / "docker"
    shim.write_text(SHIM.replace("/usr/bin/env python3", sys.executable, 1), encoding="utf-8")
    shim.chmod(shim.stat().st_mode | stat.S_IXUSR)
    log = tmp_path / "docker-calls.jsonl"
    settings = {
        "docker": shutil.which("docker") or "docker",
        "container": container,
        "connection": connection,
        "password": postgres_url.password or "",
        "log": str(log),
        "databases": {},
    }

    def configure(databases: dict[str, str], fail: str | None = None) -> None:
        settings["databases"] = databases
        settings["fail"] = fail
        monkeypatch.setenv("BS_BACKUP_SHIM", json.dumps(settings))

    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    configure({})
    return configure, log


def _deployment(project: str, tmp_path: Path) -> dict[str, str]:
    return {
        "app_id": "backup-drill",
        "version": "1.0.0",
        "project_name": project,
        "compose_path": str(tmp_path / f"{project}.compose.yaml"),
        "env_path": str(tmp_path / f"{project}.env"),
    }


def test_backup_manager_round_trip_on_postgres(
    postgres_engine: Engine, postgres_url: URL, tmp_path, age_key, docker_shim
) -> None:
    configure_shim, call_log = docker_shim
    identity, recipient = age_key
    blueprint = _blueprint()
    apply_schema(postgres_engine, blueprint)
    store = RecordStore(blueprint, postgres_engine)
    first = store.create(
        "customer",
        {"name": "Zażółć gęślą jaźń", "email": "a@example.test", "balance": "12.3456"},
        ADMIN,
    )
    store.create("customer", {"name": "Bez e-maila", "note": "linia 1\nlinia 2 'cytat'"}, ADMIN)
    store.create("task", {"title": "Synthetic task", "customer_id": first["id"]}, ADMIN)
    store.update("customer", first["id"], {"balance": "99.0001"}, ADMIN, Scope.ALL)
    source_rows = _table_rows(postgres_engine)
    assert source_rows[MIGRATION_TABLE]
    assert source_rows["business_studio_record_audit"]

    maintenance = create_engine(
        postgres_url.set(database="postgres"), future=True, isolation_level="AUTOCOMMIT"
    )
    target_name = f"business_studio_restore_{uuid4().hex[:12]}_test"
    databases_before = _databases(maintenance)
    try:
        with maintenance.connect() as connection:
            connection.exec_driver_sql(f'CREATE DATABASE "{target_name}"')
        target_engine = create_engine(postgres_url.set(database=target_name), future=True)
        # Stale data in the target must be replaced, not merged (pg_restore --clean).
        apply_schema(target_engine, blueprint)
        RecordStore(blueprint, target_engine).create(
            "customer", {"name": "Stary rekord", "email": "stale@example.test"}, ADMIN
        )
        configure_shim({"source": postgres_url.database, "target": target_name})
        app_root = tmp_path / "app"
        manager = BackupManager(identity, recipient)

        manifest = manager.create(_deployment("source", tmp_path), app_root)

        backups = app_root / "backups"
        archive = backups / manifest["file"]
        assert manifest["restore_test"] == "passed" and manifest["encrypted"] is True
        assert manifest["sha256"] == hashlib.sha256(archive.read_bytes()).hexdigest()
        assert BackupManager.list_verified(backups) == [manifest]
        assert stat.S_IMODE(archive.stat().st_mode) == 0o600
        assert stat.S_IMODE(backups.stat().st_mode) == 0o700
        assert not list(backups.glob(".*.partial"))
        content = archive.read_bytes()
        assert content.startswith(b"age-encryption.org/v1")
        assert b"PGDMP" not in content and "Zażółć".encode() not in content
        # The restore drill database is gone again.
        assert _databases(maintenance) - databases_before == {target_name}

        manager.restore(manifest, backups, _deployment("target", tmp_path))

        assert _table_rows(target_engine) == source_rows
        restored = RecordStore(blueprint, target_engine)
        next_customer = restored.create("customer", {"name": "Po odtworzeniu"}, ADMIN)
        assert next_customer["id"] > max(row[0] for row in source_rows["customer"])
        updated = restored.get("customer", first["id"], ADMIN, Scope.ALL)
        assert Decimal(str(updated["balance"])) == Decimal("99.0001")

        # A tampered archive is rejected before anything touches the target database.
        before_tamper = _table_rows(target_engine)
        archive.chmod(0o600)
        archive.write_bytes(content[:-1] + bytes([content[-1] ^ 0x01]))
        with pytest.raises(DeploymentError, match="Suma kontrolna"):
            manager.restore(manifest, backups, _deployment("target", tmp_path))
        assert _table_rows(target_engine) == before_tamper
        assert BackupManager.list_verified(backups) == []

        tools = [json.loads(line)[10] for line in call_log.read_text().splitlines()]
        assert tools == ["pg_dump", "createdb", "pg_restore", "dropdb", "pg_restore"]
        target_engine.dispose()
    finally:
        with maintenance.connect() as connection:
            for name in _databases(maintenance) - databases_before:
                connection.exec_driver_sql(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        maintenance.dispose()


def test_backup_manager_refuses_a_mismatched_age_recipient(
    postgres_engine: Engine, tmp_path, age_key, docker_shim
) -> None:
    identity, _recipient = age_key
    other = tmp_path / "keys" / "other.agekey"
    subprocess.run(["age-keygen", "-o", str(other)], check=True, capture_output=True)
    other_recipient = subprocess.run(
        ["age-keygen", "-y", str(other)], check=True, capture_output=True, text=True
    ).stdout.strip()
    _configure, call_log = docker_shim

    with pytest.raises(DeploymentError, match="Odbiorca age"):
        BackupManager(identity, other_recipient).create(
            _deployment("source", tmp_path), tmp_path / "app"
        )
    assert not call_log.exists()
    assert not (tmp_path / "app" / "backups").exists()


@pytest.mark.parametrize("failing_tool", ["createdb", "pg_restore", "dropdb"])
def test_failed_restore_drill_publishes_nothing_and_leaves_no_files(
    postgres_engine: Engine, postgres_url: URL, tmp_path, age_key, docker_shim, failing_tool
) -> None:
    """A backup that was not proven restorable must not leave archives or drill databases."""
    configure_shim, _log = docker_shim
    identity, recipient = age_key
    blueprint = _blueprint()
    apply_schema(postgres_engine, blueprint)
    RecordStore(blueprint, postgres_engine).create("customer", {"name": "Synthetic"}, ADMIN)
    maintenance = create_engine(
        postgres_url.set(database="postgres"), future=True, isolation_level="AUTOCOMMIT"
    )
    databases_before = _databases(maintenance)
    configure_shim({"source": postgres_url.database}, fail=failing_tool)
    app_root = tmp_path / "app"
    try:
        with pytest.raises(DeploymentError):
            BackupManager(identity, recipient).create(_deployment("source", tmp_path), app_root)
        assert sorted(path.name for path in (app_root / "backups").iterdir()) == []
        if failing_tool != "dropdb":
            assert _databases(maintenance) == databases_before
    finally:
        with maintenance.connect() as connection:
            for name in _databases(maintenance) - databases_before:
                connection.exec_driver_sql(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        maintenance.dispose()
