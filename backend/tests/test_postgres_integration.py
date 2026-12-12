from __future__ import annotations

import os
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import URL, Engine
from sqlalchemy.exc import IntegrityError

from core.blueprint import Blueprint, BlueprintMeta, Entity, EntityField, FieldType, Role, Scope
from runtime.api import RuntimeConfig
from runtime.permissions import RuntimePrincipal
from runtime.records import RecordStore
from runtime.schema import (
    MIGRATION_TABLE,
    _check_constraint_signature,
    apply_schema,
    build_metadata,
)
from studio.app import create_app


def _blueprint() -> Blueprint:
    return Blueprint(
        meta=BlueprintMeta(name="PostgreSQL CI"),
        entities=[
            Entity(
                name="customer",
                label="Klient",
                fields=[
                    EntityField(name="name", label="Nazwa", type=FieldType.TEXT, required=True),
                    EntityField(
                        name="email",
                        label="E-mail",
                        type=FieldType.EMAIL,
                        required=True,
                        unique=True,
                    ),
                    EntityField(
                        name="quantity", label="Ilość", type=FieldType.INTEGER, required=True
                    ),
                    EntityField(
                        name="balance", label="Saldo", type=FieldType.DECIMAL, required=True
                    ),
                    EntityField(
                        name="status",
                        label="Status",
                        type=FieldType.ENUM,
                        options=["active", "inactive"],
                        default="active",
                    ),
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


def _insert_customer(
    connection, *, name, email, quantity=1, balance=Decimal("1.2345"), status="active"
):
    return connection.execute(
        text(
            "INSERT INTO customer "
            "(name, email, quantity, balance, status, created_at, updated_at, created_by) "
            "VALUES (:name, :email, :quantity, :balance, :status, :created_at, "
            ":updated_at, :created_by)"
        ),
        {
            "name": name,
            "email": email,
            "quantity": quantity,
            "balance": balance,
            "status": status,
            "created_at": datetime.now(UTC),
            "updated_at": datetime.now(UTC),
            "created_by": "postgres-test-user",
        },
    )


def test_enum_check_signature_normalizes_postgresql_reflection() -> None:
    sqlite_check = "customer.status IN ('active', 'inactive')"
    postgres_check = (
        "((status)::text = ANY ((ARRAY['active'::character varying, "
        "'inactive'::character varying])::text[]))"
    )
    changed_options = "status IN ('active', 'inactive', 'pending')"

    assert _check_constraint_signature(sqlite_check, {"status"}) == (
        _check_constraint_signature(postgres_check, {"status"})
    )
    assert _check_constraint_signature(changed_options, {"status"}) != (
        _check_constraint_signature(sqlite_check, {"status"})
    )


def test_postgres_schema_migrations_and_native_constraints(postgres_engine: Engine) -> None:
    blueprint = _blueprint()
    first_plan = apply_schema(postgres_engine, blueprint)
    second_plan = apply_schema(postgres_engine, blueprint)

    assert set(first_plan.create_tables) == {"customer", "task"}
    assert second_plan.create_tables == ()
    assert MIGRATION_TABLE in inspect(postgres_engine).get_table_names()
    assert {"customer", "task"}.issubset(inspect(postgres_engine).get_table_names())

    customer = build_metadata(blueprint).tables["customer"]
    assert customer.c.quantity.type.python_type is int
    assert (customer.c.balance.type.precision, customer.c.balance.type.scale) == (18, 4)
    assert customer.c.email.unique is True
    assert any("status" in str(constraint) for constraint in customer.constraints)

    with postgres_engine.begin() as connection:
        _insert_customer(
            connection,
            name="Granica zakresu",
            email="boundary@example.test",
            quantity=2**31 - 1,
            balance=Decimal("99999999999999.9999"),
        )
    with postgres_engine.connect() as connection:
        row = connection.execute(
            text("SELECT quantity, balance FROM customer WHERE email = :email"),
            {"email": "boundary@example.test"},
        ).one()
    assert row.quantity == 2**31 - 1
    assert row.balance == Decimal("99999999999999.9999")

    with pytest.raises(IntegrityError):
        with postgres_engine.begin() as connection:
            _insert_customer(
                connection,
                name="Duplikat",
                email="boundary@example.test",
            )

    with pytest.raises(IntegrityError):
        with postgres_engine.begin() as connection:
            _insert_customer(
                connection,
                name="Niepoprawny status",
                email="bad-status@example.test",
                status="unknown",
            )

    with pytest.raises(IntegrityError):
        with postgres_engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO task (title, customer_id, created_at, updated_at, created_by) "
                    "VALUES (:title, :customer_id, :created_at, :updated_at, :created_by)"
                ),
                {
                    "title": "Nieistniejący klient",
                    "customer_id": 987654321,
                    "created_at": datetime.now(UTC),
                    "updated_at": datetime.now(UTC),
                    "created_by": "postgres-test-user",
                },
            )


def test_postgres_adds_opt_in_analytics_index_without_rebuilding_records(
    postgres_engine: Engine,
) -> None:
    blueprint = _blueprint()
    apply_schema(postgres_engine, blueprint)
    with postgres_engine.begin() as connection:
        _insert_customer(connection, name="Przed indeksem", email="indexed@example.test")

    status_field = blueprint.entity("customer").fields[-1]
    status_field.indexed = True
    apply_schema(postgres_engine, blueprint)
    apply_schema(postgres_engine, blueprint)

    indexes = [
        item for item in inspect(postgres_engine).get_indexes("customer")
        if tuple(item.get("column_names") or ()) == ("status",)
    ]
    with postgres_engine.connect() as connection:
        row_count = connection.execute(text("SELECT count(*) FROM customer")).scalar_one()
    assert len(indexes) == 1
    assert row_count == 1


def test_postgres_transaction_rolls_back_record_changes(postgres_engine: Engine) -> None:
    apply_schema(postgres_engine, _blueprint())
    with pytest.raises(RuntimeError, match="rollback test"):
        with postgres_engine.begin() as connection:
            _insert_customer(connection, name="Wycofany", email="rollback@example.test")
            raise RuntimeError("rollback test")

    with postgres_engine.connect() as connection:
        count = connection.execute(text("SELECT count(*) FROM customer")).scalar_one()
    assert count == 0


def test_postgres_concurrent_record_creates_keep_unique_ids(postgres_engine: Engine) -> None:
    blueprint = _blueprint()
    apply_schema(postgres_engine, blueprint)
    store = RecordStore(blueprint, postgres_engine)
    principal = RuntimePrincipal(role="admin", user_id="postgres-concurrency-test")

    def create_record(index: int) -> int:
        record = store.create(
            "customer",
            {
                "name": f"Klient {index}",
                "email": f"customer-{index}@example.test",
                "quantity": index,
                "balance": "12.3400",
            },
            principal,
        )
        return record["id"]

    with ThreadPoolExecutor(max_workers=8) as executor:
        ids = list(executor.map(create_record, range(32)))

    assert len(set(ids)) == 32
    assert store.analytics_data_version("customer") == 32
    with postgres_engine.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM customer")).scalar_one() == 32


def test_postgres_analytics_generation_tracks_committed_runtime_writes(
    postgres_engine: Engine,
) -> None:
    blueprint = _blueprint()
    apply_schema(postgres_engine, blueprint)
    principal = RuntimePrincipal(role="admin", user_id="postgres-analytics-test")
    store = RecordStore(blueprint, postgres_engine)
    assert store.analytics_data_version("customer") == 0
    assert store.analytics_data_version("task") == 0

    first = store.create(
        "customer",
        {
            "name": "Pierwszy",
            "email": "first@example.test",
            "quantity": 1,
            "balance": "1.0000",
        },
        principal,
    )
    assert store.analytics_data_version("customer") == 1
    assert store.analytics_data_version("task") == 0

    store.create_many(
        "customer",
        [
            {
                "name": f"Import {index}",
                "email": f"import-{index}@example.test",
                "quantity": index,
                "balance": "2.0000",
            }
            for index in (1, 2)
        ],
        principal,
    )
    assert store.analytics_data_version("customer") == 2

    store.update(
        "customer", first["id"], {"quantity": 3}, principal, Scope.ALL
    )
    assert store.analytics_data_version("customer") == 3
    store.delete("customer", first["id"], principal, Scope.ALL)
    assert store.analytics_data_version("customer") == 4

    class FailingWorkflowEnqueuer:
        def enqueue_event(self, *_args, **_kwargs):
            raise RuntimeError("workflow enqueue failed")

    failing_store = RecordStore(
        blueprint, postgres_engine, workflow_enqueuer=FailingWorkflowEnqueuer()
    )
    with pytest.raises(RuntimeError, match="workflow enqueue failed"):
        failing_store.create(
            "customer",
            {
                "name": "Wycofany",
                "email": "rolled-back@example.test",
                "quantity": 1,
                "balance": "1.0000",
            },
            principal,
        )
    assert store.analytics_data_version("customer") == 4
    with postgres_engine.connect() as connection:
        assert connection.execute(
            text("SELECT count(*) FROM customer WHERE email = 'rolled-back@example.test'")
        ).scalar_one() == 0


def test_postgres_runtime_filter_matches_an_exact_json_tag(postgres_engine: Engine) -> None:
    blueprint = _blueprint()
    blueprint.entity("customer").fields.append(
        EntityField(name="tags", label="Tagi", type=FieldType.TAGS)
    )
    apply_schema(postgres_engine, blueprint)
    store = RecordStore(blueprint, postgres_engine)
    principal = RuntimePrincipal(role="admin", user_id="postgres-tag-filter-test")
    vip = store.create(
        "customer",
        {
            "name": "VIP",
            "email": "vip@example.test",
            "quantity": 1,
            "balance": "1",
            "tags": ["VIP", "Aktywny"],
        },
        principal,
    )
    partner = store.create(
        "customer",
        {
            "name": "Partner",
            "email": "partner@example.test",
            "quantity": 1,
            "balance": "1",
            "tags": ["VIP Partner"],
        },
        principal,
    )

    rows, total = store.query(
        "customer", principal, Scope.ALL, filter_field="tags", filter_value="vip"
    )

    assert [row["id"] for row in rows] == [vip["id"]]
    assert partner["id"] not in [row["id"] for row in rows]
    assert total == 1


def test_postgres_tenant_databases_do_not_share_records(postgres_url: URL) -> None:
    blueprint = _blueprint()
    tenant_names = [f"business_studio_tenant_{uuid4().hex[:12]}_test" for _ in range(2)]
    maintenance_engine = create_engine(
        postgres_url.set(database="postgres"),
        future=True,
        isolation_level="AUTOCOMMIT",
    )
    tenant_engines: list[Engine] = []
    created_databases: list[str] = []
    try:
        with maintenance_engine.connect() as connection:
            for name in tenant_names:
                connection.exec_driver_sql(f'CREATE DATABASE "{name}"')
                created_databases.append(name)

        for name in tenant_names:
            engine = create_engine(postgres_url.set(database=name), future=True, pool_pre_ping=True)
            tenant_engines.append(engine)
            apply_schema(engine, blueprint)

        principal = RuntimePrincipal(role="admin", user_id="tenant-admin")
        clients = [
            TestClient(
                create_app(
                    RuntimeConfig(
                        blueprint,
                        engine,
                        principal_dependency=lambda principal=principal: principal,
                        migrate_on_startup=False,
                    )
                )
            )
            for engine in tenant_engines
        ]
        try:
            with clients[0], clients[1]:
                created = clients[0].post(
                    "/api/runtime/customer",
                    json={
                        "name": "Tylko tenant A",
                        "email": "tenant-a@example.test",
                        "quantity": 1,
                        "balance": "1.0000",
                    },
                )
                assert created.status_code == 201
                assert clients[0].get("/api/runtime/customer").json()[0]["name"] == (
                    "Tylko tenant A"
                )
                assert clients[1].get("/api/runtime/customer").json() == []
        finally:
            for client in clients:
                client.close()
    finally:
        for engine in tenant_engines:
            engine.dispose()
        if created_databases:
            with maintenance_engine.connect() as connection:
                for name in created_databases:
                    connection.exec_driver_sql(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        maintenance_engine.dispose()


def test_postgres_dump_and_restore_preserve_runtime_schema(
    postgres_engine: Engine, postgres_url: URL, tmp_path
) -> None:
    docker_container = os.environ.get("TEST_POSTGRES_DOCKER_CONTAINER")
    pg_dump = shutil.which("pg_dump")
    pg_restore = shutil.which("pg_restore")
    if not docker_container and (not pg_dump or not pg_restore):
        pytest.skip("Install matching pg_dump/pg_restore or set TEST_POSTGRES_DOCKER_CONTAINER.")

    blueprint = _blueprint()
    apply_schema(postgres_engine, blueprint)
    RecordStore(blueprint, postgres_engine).create(
        "customer",
        {
            "name": "Po kopii",
            "email": "backup@example.test",
            "quantity": 7,
            "balance": "89.1234",
        },
        RuntimePrincipal(role="admin", user_id="backup-test"),
    )

    backup_path = tmp_path / "postgres.dump"
    restored_name = f"business_studio_restore_{uuid4().hex[:12]}_test"
    maintenance_engine = create_engine(
        postgres_url.set(database="postgres"),
        future=True,
        isolation_level="AUTOCOMMIT",
    )
    cli_environment = os.environ.copy()
    if postgres_url.password:
        cli_environment["PGPASSWORD"] = postgres_url.password
    connection_options = ["--host", postgres_url.host or "localhost"]
    if postgres_url.port:
        connection_options.extend(["--port", str(postgres_url.port)])
    if postgres_url.username:
        connection_options.extend(["--username", postgres_url.username])

    try:
        if docker_container:
            docker_credentials = (
                ["--env", f"PGPASSWORD={postgres_url.password}"] if postgres_url.password else []
            )
            docker_connection = ["--host=127.0.0.1"]
            if postgres_url.username:
                docker_connection.append(f"--username={postgres_url.username}")
            dump_command = [
                "docker",
                "exec",
                *docker_credentials,
                docker_container,
                "pg_dump",
                "--format=custom",
                *docker_connection,
                f"--dbname={postgres_url.database}",
            ]
            with backup_path.open("wb") as backup_file:
                dump = subprocess.run(
                    dump_command,
                    stdout=backup_file,
                    stderr=subprocess.PIPE,
                    text=True,
                    check=False,
                )
        else:
            dump = subprocess.run(
                [
                    pg_dump,
                    "--format=custom",
                    f"--file={backup_path}",
                    *connection_options,
                    f"--dbname={postgres_url.database}",
                ],
                env=cli_environment,
                capture_output=True,
                text=True,
                check=False,
            )
        assert dump.returncode == 0, dump.stderr

        with maintenance_engine.connect() as connection:
            connection.exec_driver_sql(f'CREATE DATABASE "{restored_name}"')

        if docker_container:
            restore_command = [
                "docker",
                "exec",
                "--interactive",
                *docker_credentials,
                docker_container,
                "pg_restore",
                "--exit-on-error",
                "--no-owner",
                "--no-acl",
                *docker_connection,
                f"--dbname={restored_name}",
            ]
            with backup_path.open("rb") as backup_file:
                restore = subprocess.run(
                    restore_command,
                    stdin=backup_file,
                    capture_output=True,
                    text=True,
                    check=False,
                )
        else:
            restore = subprocess.run(
                [
                    pg_restore,
                    "--exit-on-error",
                    "--no-owner",
                    "--no-acl",
                    *connection_options,
                    f"--dbname={restored_name}",
                    str(backup_path),
                ],
                env=cli_environment,
                capture_output=True,
                text=True,
                check=False,
            )
        assert restore.returncode == 0, restore.stderr

        restored_engine = create_engine(postgres_url.set(database=restored_name), future=True)
        try:
            with restored_engine.connect() as connection:
                assert connection.execute(
                    text("SELECT name FROM customer WHERE email = :email"),
                    {"email": "backup@example.test"},
                ).scalar_one() == "Po kopii"
                assert connection.execute(
                    text(f"SELECT count(*) FROM {MIGRATION_TABLE}")
                ).scalar_one() == 1
        finally:
            restored_engine.dispose()
    finally:
        with maintenance_engine.connect() as connection:
            connection.exec_driver_sql(f'DROP DATABASE IF EXISTS "{restored_name}" WITH (FORCE)')
        maintenance_engine.dispose()

