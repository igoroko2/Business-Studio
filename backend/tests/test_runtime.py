"""Tests for stage 4: generated SQL schema, record validation, and RBAC."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import MetaData, Table, create_engine, event, inspect, select
from sqlalchemy.engine import Engine
from sqlalchemy.pool import StaticPool

from core.blueprint import (
    Action,
    Blueprint,
    BlueprintMeta,
    Entity,
    EntityField,
    FieldType,
    Permission,
    Role,
    Scope,
)
from runtime.api import RuntimeConfig
from runtime.permissions import RuntimePrincipal
from runtime.schema import (
    MIGRATION_TABLE,
    SchemaMigrationError,
    apply_schema,
    blueprint_fingerprint,
    build_metadata,
    plan_schema,
)
from studio.app import create_app


@pytest.fixture
def engine() -> Engine:
    # TestClient serves requests on a worker thread. Keep one in-memory SQLite
    # connection so setup and request handlers see the same test database.
    database = create_engine(
        "sqlite+pysqlite:///:memory:",
        future=True,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(database, "connect")
    def enable_foreign_keys(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    return database


@pytest.fixture
def blueprint() -> Blueprint:
    return Blueprint(
        meta=BlueprintMeta(name="Test CRM"),
        entities=[
            Entity(
                name="customer",
                label="Klient",
                fields=[
                    EntityField(name="name", label="Nazwa", type=FieldType.TEXT, required=True),
                    EntityField(name="email", label="E-mail", type=FieldType.EMAIL, unique=True),
                ],
            ),
            Entity(
                name="task",
                label="Zadanie",
                fields=[
                    EntityField(name="title", label="Tytuł", type=FieldType.TEXT, required=True),
                    EntityField(
                        name="status",
                        label="Status",
                        type=FieldType.ENUM,
                        options=["open", "done"],
                        default="open",
                    ),
                    EntityField(
                        name="customer_id",
                        label="Klient",
                        type=FieldType.RELATION,
                        target="customer",
                        on_delete="restrict",
                    ),
                ],
            ),
        ],
        roles=[
            Role(name="admin", label="Administrator", admin=True),
            Role(
                name="owner",
                label="Właściciel",
                permissions=[
                    Permission(
                        entity="task",
                        actions=[Action.READ, Action.CREATE, Action.UPDATE, Action.DELETE],
                        scope=Scope.OWN,
                    )
                ],
                pages=[],
            ),
            Role(name="reader", label="Czytelnik", permissions=[]),
        ],
    )


def test_metadata_maps_fields_and_relations(blueprint):
    metadata = build_metadata(blueprint)
    customer = metadata.tables["customer"]
    task = metadata.tables["task"]

    assert customer.c.name.nullable is False
    assert customer.c.email.unique is True
    assert task.c.status.type.enums == ["open", "done"]
    foreign_key = next(iter(task.c.customer_id.foreign_keys))
    assert foreign_key.target_fullname == "customer.id"
    assert foreign_key.ondelete == "RESTRICT"
    assert {"id", "created_at", "updated_at", "created_by"}.issubset(task.c.keys())


def test_apply_schema_creates_tables_and_records_blueprint_hash(blueprint, engine):
    plan = apply_schema(engine, blueprint)
    assert set(plan.create_tables) == {"customer", "task"}
    assert set(inspect(engine).get_table_names()) == {"customer", "task", MIGRATION_TABLE}

    ledger = Table(MIGRATION_TABLE, MetaData(), autoload_with=engine)
    with engine.connect() as connection:
        hashes = connection.execute(select(ledger.c.blueprint_hash)).scalars().all()
    assert hashes == [blueprint_fingerprint(blueprint)]


def test_apply_schema_is_idempotent(blueprint, engine):
    apply_schema(engine, blueprint)
    plan = apply_schema(engine, blueprint)
    assert plan.create_tables == ()
    assert plan.add_columns == ()
    assert plan.blocked_changes == ()


def test_optional_additive_column_is_planned_and_applied(blueprint, engine):
    apply_schema(engine, blueprint)
    updated = blueprint.model_copy(deep=True)
    updated.entities[0].fields.append(
        EntityField(name="phone", label="Telefon", type=FieldType.PHONE)
    )

    with engine.connect() as connection:
        plan = plan_schema(connection, updated)
    assert plan.add_columns == (("customer", "phone"),)
    assert plan.safe

    applied = apply_schema(engine, updated)
    assert applied.add_columns == (("customer", "phone"),)
    assert "phone" in {column["name"] for column in inspect(engine).get_columns("customer")}


def test_required_additive_column_is_blocked_without_data_loss(blueprint, engine):
    apply_schema(engine, blueprint)
    updated = blueprint.model_copy(deep=True)
    updated.entities[0].fields.append(
        EntityField(name="region", label="Region", type=FieldType.TEXT, required=True)
    )

    with pytest.raises(SchemaMigrationError, match="jawnej migracji"):
        apply_schema(engine, updated)
    assert "region" not in {column["name"] for column in inspect(engine).get_columns("customer")}


@pytest.mark.parametrize("change", ["remove", "type", "nullable", "enum_options"])
def test_destructive_or_incompatible_changes_are_blocked(blueprint, engine, change):
    apply_schema(engine, blueprint)
    updated = blueprint.model_copy(deep=True)
    if change == "remove":
        updated.entities[0].fields = [updated.entities[0].fields[0]]
    elif change == "type":
        updated.entities[0].fields[0].type = FieldType.LONG_TEXT
    elif change == "nullable":
        updated.entities[0].fields[0].required = False
    else:
        updated.entities[1].fields[1].options = ["open", "done", "blocked"]

    with pytest.raises(SchemaMigrationError):
        apply_schema(engine, updated)


def test_record_validation_checks_required_enum_and_email(blueprint):
    from runtime.records import RecordValidationError, validate_record

    customer = blueprint.entity("customer")
    with pytest.raises(RecordValidationError, match="wymagane"):
        validate_record(customer, {"email": "person@example.com"})
    with pytest.raises(RecordValidationError, match="e-mail"):
        validate_record(customer, {"name": "A", "email": "bad"})
    with pytest.raises(RecordValidationError, match="Nieznane"):
        validate_record(customer, {"name": "A", "is_admin": True})

    task = blueprint.entity("task")
    with pytest.raises(RecordValidationError, match="spoza listy"):
        validate_record(task, {"title": "A", "status": "blocked"})


def test_runtime_crud_enforces_own_scope(blueprint, engine):
    apply_schema(engine, blueprint)
    owner = RuntimePrincipal(role="owner", user_id="u-1")

    def provider() -> RuntimePrincipal:
        return owner

    config = RuntimeConfig(
        blueprint,
        engine,
        principal_dependency=provider,
        migrate_on_startup=False,
    )
    client = TestClient(create_app(config))

    created = client.post("/api/runtime/task", json={"title": "Call customer"})
    assert created.status_code == 201
    record = created.json()
    assert record["status"] == "open"
    assert record["created_by"] == "u-1"

    assert client.get("/api/runtime/task").json()[0]["id"] == record["id"]
    updated = client.patch(f"/api/runtime/task/{record['id']}", json={"title": "Follow up"})
    assert updated.status_code == 200
    assert updated.json()["title"] == "Follow up"
    assert client.delete(f"/api/runtime/task/{record['id']}").status_code == 204


def test_runtime_rejects_forbidden_and_out_of_scope_records(blueprint, engine):
    apply_schema(engine, blueprint)
    admin = RuntimePrincipal(role="admin", user_id="u-admin")
    owner = RuntimePrincipal(role="owner", user_id="u-1")

    admin_app = create_app(
        RuntimeConfig(
            blueprint, engine, principal_dependency=lambda: admin, migrate_on_startup=False
        )
    )
    admin_client = TestClient(admin_app)
    created = admin_client.post("/api/runtime/task", json={"title": "Private"}).json()

    other_owner_app = create_app(
        RuntimeConfig(
            blueprint,
            engine,
            principal_dependency=lambda: owner,
            migrate_on_startup=False,
        )
    )
    other_owner_client = TestClient(other_owner_app)
    assert other_owner_client.get(f"/api/runtime/task/{created['id']}").status_code == 404
    assert (
        other_owner_client.patch(
            f"/api/runtime/task/{created['id']}", json={"title": "Hijack"}
        ).status_code
        == 404
    )

    reader_app = create_app(
        RuntimeConfig(
            blueprint,
            engine,
            principal_dependency=lambda: RuntimePrincipal(role="reader", user_id="u-2"),
            migrate_on_startup=False,
        )
    )
    assert TestClient(reader_app).get("/api/runtime/task").status_code == 403


def test_runtime_requires_authenticated_principal(blueprint, engine):
    apply_schema(engine, blueprint)
    client = TestClient(create_app(RuntimeConfig(blueprint, engine, migrate_on_startup=False)))
    assert client.get("/api/runtime/task").status_code == 401


def test_blueprint_endpoint_filters_hidden_pages(blueprint, engine):
    apply_schema(engine, blueprint)
    document = blueprint.model_copy(deep=True)
    document.pages = []
    principal = RuntimePrincipal(role="owner", user_id="u-1")
    client = TestClient(
        create_app(
            RuntimeConfig(
                document,
                engine,
                principal_dependency=lambda: principal,
                migrate_on_startup=False,
            )
        )
    )
    assert client.get("/api/runtime/blueprint").json()["pages"] == []
