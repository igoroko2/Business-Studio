"""Tests for stage 4: generated SQL schema, record validation, and RBAC."""

from __future__ import annotations

import asyncio
import io
import json
import os
from collections.abc import Iterator
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import MetaData, Table, create_engine, event, inspect, select, text, update
from sqlalchemy.engine import Engine
from sqlalchemy.pool import StaticPool

from core.blueprint import (
    Action,
    Blueprint,
    BlueprintMeta,
    BlueprintModule,
    BlueprintModuleContributions,
    Entity,
    EntityField,
    FieldType,
    OnDelete,
    Page,
    Permission,
    Role,
    Scope,
    ViewNode,
    Workflow,
    WorkflowCondition,
    WorkflowTrigger,
)
from core.loader import load_document
from runtime.api import RuntimeConfig, prepare_runtime
from runtime.auth import RuntimeAuthManager
from runtime.modules import active_runtime_blueprint
from runtime.permissions import PermissionDenied, RuntimePermissionOverride, RuntimePrincipal
from runtime.records import RecordStore, RecordValidationError
from runtime.report_schedules import ReportScheduleManager
from runtime.schema import (
    ANALYTICS_GENERATION_TABLE_NAME,
    MIGRATION_TABLE,
    RECORD_AUDIT_TABLE,
    RECORD_AUDIT_TABLE_NAME,
    SchemaMigrationError,
    apply_schema,
    blueprint_fingerprint,
    build_metadata,
    plan_schema,
)
from runtime.workflows import WorkflowExecutor
from studio.app import create_app


@pytest.fixture
def engine(request: pytest.FixtureRequest) -> Iterator[Engine]:
    # The dedicated PostgreSQL workflow reuses the full runtime suite against PG 16.
    if os.environ.get("TEST_DATABASE_URL"):
        yield request.getfixturevalue("postgres_engine")
        return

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

    try:
        yield database
    finally:
        database.dispose()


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
    assert set(inspect(engine).get_table_names()) == {
        "customer",
        "task",
        MIGRATION_TABLE,
        RECORD_AUDIT_TABLE_NAME,
        "business_studio_import_idempotency",
        "business_studio_import_idempotency_guard",
        "business_studio_import_workflow_jobs",
        ANALYTICS_GENERATION_TABLE_NAME,
    }

    ledger = Table(MIGRATION_TABLE, MetaData(), autoload_with=engine)
    with engine.connect() as connection:
        hashes = connection.execute(select(ledger.c.blueprint_hash)).scalars().all()
    assert hashes == [blueprint_fingerprint(blueprint)]



def test_analytics_generation_tracks_cascade_and_set_null_mutations(blueprint, engine):
    task = blueprint.entity("task")
    assert task is not None
    # This test covers generation invalidation, not the separate own-scope cascade guard.
    owner_role = next(role for role in blueprint.roles if role.name == "owner")
    owner_role.permissions[0].scope = Scope.ALL
    customer_relation = next(field for field in task.fields if field.name == "customer_id")
    customer_relation.on_delete = OnDelete.CASCADE
    blueprint.entities.append(
        Entity(
            name="note",
            label="Notatka",
            fields=[
                EntityField(name="title", label="Tytuł", type=FieldType.TEXT, required=True),
                EntityField(
                    name="task_id",
                    label="Zadanie",
                    type=FieldType.RELATION,
                    target="task",
                    on_delete="set_null",
                ),
            ],
        )
    )
    apply_schema(engine, blueprint)
    store = RecordStore(blueprint, engine)
    principal = RuntimePrincipal("admin", "analytics-generation-test")

    customer = store.create(
        "customer", {"name": "Klient", "email": "k@example.test"}, principal
    )
    task_record = store.create(
        "task", {"title": "Zadanie", "customer_id": customer["id"]}, principal
    )
    note = store.create("note", {"title": "Notatka", "task_id": task_record["id"]}, principal)
    assert [
        store.analytics_data_version(entity_name)
        for entity_name in ("customer", "task", "note")
    ] == [1, 1, 1]

    store.delete("customer", customer["id"], principal, Scope.ALL)

    assert [
        store.analytics_data_version(entity_name)
        for entity_name in ("customer", "task", "note")
    ] == [2, 2, 2]
    assert store.get("note", note["id"], principal, Scope.ALL)["task_id"] is None



def test_disabled_module_hides_runtime_api_and_preserves_existing_entity_data(engine):
    blueprint = Blueprint(
        meta=BlueprintMeta(name="Moduł z danymi"),
        entities=[
            Entity(
                name="contact",
                label="Kontakt",
                fields=[EntityField(name="name", label="Nazwa", type=FieldType.TEXT)],
            )
        ],
        roles=[Role(name="admin", label="Administrator", admin=True)],
        modules=[
            BlueprintModule(
                id="business.contacts",
                version="1.0.0",
                manifest_sha256="a" * 64,
                enabled=False,
                contributions=BlueprintModuleContributions(entities=["contact"]),
            )
        ],
    )
    principal = RuntimePrincipal(role="admin", user_id="tester")
    apply_schema(engine, blueprint)
    RecordStore(blueprint, engine).create("contact", {"name": "Zachować"}, principal)

    effective = active_runtime_blueprint(blueprint)
    assert effective.entities == []
    assert effective.modules == []
    config = RuntimeConfig(
        blueprint=blueprint,
        engine=engine,
        principal_dependency=lambda: principal,
        migrate_on_startup=False,
    )
    prepare_runtime(config)
    contact_table = Table("contact", MetaData(), autoload_with=engine)
    with engine.connect() as connection:
        assert connection.execute(select(contact_table.c.name)).scalar_one() == "Zachować"

    with TestClient(create_app(config, serve_builder_ui=False)) as client:
        assert client.get("/api/runtime/contact").status_code == 404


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


def test_tags_field_normalizes_values_and_rejects_invalid_lists():
    from runtime.records import RecordValidationError, validate_record

    entity = Entity(
        name="contact",
        label="Kontakt",
        fields=[EntityField(name="tags", label="Tagi", type=FieldType.TAGS)],
    )
    assert validate_record(entity, {"tags": [" VIP ", "Nowy"]}) == {
        "tags": ["VIP", "Nowy"]
    }
    assert validate_record(entity, {"tags": []}) == {"tags": []}
    required_entity = entity.model_copy(deep=True)
    required_entity.fields[0].required = True
    with pytest.raises(RecordValidationError, match="co najmniej jednego tagu"):
        validate_record(required_entity, {"tags": []})

    invalid_values = [
        "VIP",
        [1],
        [""],
        [" VIP ", "vip"],
        ["x" * 65],
        ["a\x00b"],
        [f"tag-{index}" for index in range(51)],
    ]
    for value in invalid_values:
        with pytest.raises(RecordValidationError):
            validate_record(entity, {"tags": value})


def test_tags_are_additive_json_columns_audited_and_filterable(blueprint, engine):
    apply_schema(engine, blueprint)
    admin = RuntimePrincipal(role="admin", user_id="u-admin")
    initial_store = RecordStore(blueprint, engine)
    old_record = initial_store.create("customer", {"name": "Przed migracją"}, admin)

    updated = blueprint.model_copy(deep=True)
    updated.entity("customer").fields.append(
        EntityField(name="tags", label="Tagi", type=FieldType.TAGS)
    )
    migration = apply_schema(engine, updated)
    assert migration.add_columns == (("customer", "tags"),)

    store = RecordStore(updated, engine)
    created = store.create("customer", {"name": "Ala", "tags": [" VIP ", "Nowy"]}, admin)
    assert created["tags"] == ["VIP", "Nowy"]
    assert store.get("customer", old_record["id"], admin, Scope.ALL)["tags"] is None

    similar = store.create("customer", {"name": "Ala Partner", "tags": ["VIP Partner"]}, admin)
    no_match = store.create("customer", {"name": "Basia", "tags": ["Nowy"]}, admin)
    matches, total = store.query(
        "customer", admin, Scope.ALL, filter_field="tags", filter_value=" vip "
    )
    assert [row["id"] for row in matches] == [created["id"]]
    assert total == 1
    assert similar["id"] not in [row["id"] for row in matches]
    assert no_match["id"] not in [row["id"] for row in matches]
    partial, partial_total = store.query(
        "customer", admin, Scope.ALL, filter_field="tags", filter_value="VIP Part"
    )
    assert partial == []
    assert partial_total == 0

    changed = store.update("customer", created["id"], {"tags": ["Aktywny"]}, admin, Scope.ALL)
    assert changed["tags"] == ["Aktywny"]
    history, total = store.history("customer", created["id"], admin, Scope.ALL)
    assert total == 2
    assert history[0]["after_values"] == {"tags": ["Aktywny"]}
    assert history[0]["before_values"] == {"tags": ["VIP", "Nowy"]}

    with pytest.raises(RecordValidationError, match="wymaga warunku"):
        store.query(
            "customer",
            admin,
            Scope.ALL,
            filter_field="tags",
            filter_operator="equals",
            filter_value="VIP",
        )
    with pytest.raises(RecordValidationError, match="niedozwolone pole"):
        store.query("customer", admin, Scope.ALL, sort_field="tags")


def test_tag_membership_filter_compiles_for_sqlite_and_postgres():
    from sqlalchemy import Column, MetaData, String, Table, select
    from sqlalchemy.dialects import postgresql, sqlite

    from runtime.records import _tag_membership_condition

    table = Table("customer", MetaData(), Column("tags", String))
    for dialect, expected_function in (
        (sqlite.dialect(), "json_each"),
        (postgresql.dialect(), "jsonb_array_elements_text"),
    ):
        statement = select(table.c.tags).where(
            _tag_membership_condition(table.c.tags, "VIP", dialect.name)
        )
        compiled = statement.compile(dialect=dialect)

        assert expected_function in str(compiled)
        assert "lower" in str(compiled).lower()
        assert "vip" in compiled.params.values()


def test_record_validation_matches_database_column_limits():
    from runtime.records import RecordValidationError, validate_record

    entity = Entity(
        name="item",
        label="Pozycja",
        fields=[
            EntityField(name="title", label="Tytuł", type=FieldType.TEXT),
            EntityField(name="notes", label="Notatki", type=FieldType.LONG_TEXT),
            EntityField(name="qty", label="Ilość", type=FieldType.INTEGER),
            EntityField(name="price", label="Cena", type=FieldType.DECIMAL),
        ],
    )

    # text bez max_length ma kolumne String(255)
    assert validate_record(entity, {"title": "a" * 255})["title"] == "a" * 255
    with pytest.raises(RecordValidationError, match="maksymalną długość 255"):
        validate_record(entity, {"title": "a" * 256})
    with pytest.raises(RecordValidationError, match="NUL"):
        validate_record(entity, {"title": "a\x00b"})
    # long_text bez max_length: domyslnie 10 000 znakow (jak maksimum w Blueprincie)
    assert len(validate_record(entity, {"notes": "a" * 10_000})["notes"]) == 10_000
    with pytest.raises(RecordValidationError, match="maksymalną długość 10000"):
        validate_record(entity, {"notes": "a" * 10_001})

    # integer to 32-bitowy INTEGER w bazie
    assert validate_record(entity, {"qty": 2**31 - 1})["qty"] == 2**31 - 1
    with pytest.raises(RecordValidationError, match="poza zakresem"):
        validate_record(entity, {"qty": 2**31})
    with pytest.raises(RecordValidationError, match="poza zakresem"):
        validate_record(entity, {"qty": -(2**31) - 1})

    # decimal to Numeric(18, 4): do 14 cyfr przed przecinkiem
    validate_record(entity, {"price": "99999999999999.9999"})
    with pytest.raises(RecordValidationError, match="poza zakresem"):
        validate_record(entity, {"price": "100000000000000"})


def test_pattern_is_not_run_on_very_long_text():
    from runtime.records import RecordValidationError, validate_record

    entity = Entity(
        name="item",
        label="Pozycja",
        fields=[
            EntityField(name="notes", label="Notatki", type=FieldType.LONG_TEXT, pattern=r"a*"),
        ],
    )

    assert validate_record(entity, {"notes": "a" * 1000})["notes"] == "a" * 1000
    with pytest.raises(RecordValidationError, match="zbyt długie"):
        validate_record(entity, {"notes": "a" * 1001})


def test_legacy_redos_pattern_times_out_without_creating_record(blueprint, engine):
    unsafe_blueprint = blueprint.model_copy(deep=True)
    customer = unsafe_blueprint.entity("customer")
    assert customer is not None
    name_field = customer.fields[0].model_copy(
        update={"max_length": 1000, "pattern": r"(a|aa)+$"}
    )
    unsafe_blueprint.entities[0] = customer.model_copy(
        update={"fields": [name_field, *customer.fields[1:]]}
    )

    admin = RuntimePrincipal(role="admin", user_id="u-admin")
    document = unsafe_blueprint.model_dump(mode="json")
    assert not load_document(document).ok
    loaded = load_document(document, allow_legacy_runtime_patterns=True)
    assert loaded.ok and loaded.blueprint is not None
    assert any(problem.severity == "warning" for problem in loaded.problems)

    config = RuntimeConfig(
        blueprint=loaded.blueprint,
        engine=engine,
        principal_dependency=lambda: admin,
        auth_manager=RuntimeAuthManager(engine, loaded.blueprint, [], secure_cookies=False),
        allow_legacy_runtime_patterns=True,
    )
    with pytest.raises(ValueError, match="wyłącznie w uwierzytelnionym"):
        create_app(config, serve_builder_ui=False)

    client = TestClient(create_app(config, serve_builder_ui=False, include_builder_api=False))

    with client:
        response = client.post("/api/runtime/customer", json={"name": "a" * 999 + "!"})
        assert response.status_code == 422
        assert "limit czasu" in response.json()["detail"]
        assert client.get("/api/runtime/customer").json() == []


def _indexed_columns(engine, table_name):
    return {tuple(item["column_names"]) for item in inspect(engine).get_indexes(table_name)}


def test_apply_schema_indexes_created_by_and_relation_columns(blueprint, engine):
    apply_schema(engine, blueprint)

    for entity in blueprint.entities:
        indexed = _indexed_columns(engine, entity.name)
        assert ("created_by",) in indexed
        for field in entity.fields:
            if field.type is FieldType.RELATION and not field.unique:
                assert (field.name,) in indexed


def test_apply_schema_adds_missing_indexes_to_existing_tables(blueprint, engine):
    apply_schema(engine, blueprint)
    table_name = blueprint.entities[0].name
    with engine.begin() as connection:
        for item in inspect(connection).get_indexes(table_name):
            if item["name"].startswith("ix_"):
                connection.exec_driver_sql(f'DROP INDEX "{item["name"]}"')
    assert ("created_by",) not in _indexed_columns(engine, table_name)

    apply_schema(engine, blueprint)

    assert ("created_by",) in _indexed_columns(engine, table_name)


def test_apply_schema_adds_record_audit_indexes_to_existing_table(blueprint, engine):
    apply_schema(engine, blueprint)
    expected = {index.name for index in RECORD_AUDIT_TABLE.indexes}
    with engine.begin() as connection:
        for index in RECORD_AUDIT_TABLE.indexes:
            index.drop(connection, checkfirst=True)
    assert not expected.intersection(
        item["name"] for item in inspect(engine).get_indexes(RECORD_AUDIT_TABLE_NAME)
    )

    apply_schema(engine, blueprint)

    actual = {item["name"] for item in inspect(engine).get_indexes(RECORD_AUDIT_TABLE_NAME)}
    assert expected <= actual


def test_apply_schema_adds_opt_in_analytics_index_to_existing_table(blueprint, engine):
    indexed_blueprint = blueprint.model_copy(deep=True)
    entity = indexed_blueprint.entity("customer")
    field = next(
        field
        for field in entity.fields
        if field.type in {FieldType.TEXT, FieldType.EMAIL, FieldType.PHONE}
        and not field.unique
        and (field.max_length or 255) <= 500
    )
    apply_schema(engine, indexed_blueprint)
    assert (field.name,) not in _indexed_columns(engine, entity.name)

    field.indexed = True
    apply_schema(engine, indexed_blueprint)
    apply_schema(engine, indexed_blueprint)

    indexes = [
        item for item in inspect(engine).get_indexes(entity.name)
        if tuple(item.get("column_names") or ()) == (field.name,)
    ]
    assert len(indexes) == 1


def _insert_run_log(engine, finished_at):
    from sqlalchemy import insert

    from runtime.workflows import _workflow_runs

    with engine.begin() as connection:
        connection.execute(
            insert(_workflow_runs).values(
                workflow_id="old_check",
                event="manual",
                entity=None,
                status="success",
                started_at=finished_at,
                finished_at=finished_at,
                detail="{}",
            )
        )


def test_prune_runs_removes_entries_older_than_retention(blueprint, engine):
    from datetime import UTC, datetime, timedelta

    blueprint.workflows = []
    apply_schema(engine, blueprint)
    executor = WorkflowExecutor(blueprint, engine)
    now = datetime.now(UTC)
    _insert_run_log(engine, now - timedelta(days=45))
    _insert_run_log(engine, now - timedelta(days=29))
    _insert_run_log(engine, now)

    assert executor.prune_runs(now=now) == 1
    assert len(executor.list_runs()) == 2


def test_prune_runs_keeps_only_newest_rows_within_limit(blueprint, engine):
    from datetime import UTC, datetime

    blueprint.workflows = []
    apply_schema(engine, blueprint)
    executor = WorkflowExecutor(blueprint, engine)
    now = datetime.now(UTC)
    for _ in range(5):
        _insert_run_log(engine, now)
    newest_ids = [row["id"] for row in executor.list_runs()][:3]

    assert executor.prune_runs(now=now, max_rows=3) == 2
    assert [row["id"] for row in executor.list_runs()] == newest_ids


def test_scheduler_prunes_old_run_log_once_per_interval(blueprint, engine):
    from datetime import UTC, datetime, timedelta

    from runtime.workflows import LOG_PRUNE_INTERVAL_SECONDS

    blueprint.workflows = []
    apply_schema(engine, blueprint)
    executor = WorkflowExecutor(blueprint, engine)
    now = datetime.now(UTC)
    old = now - timedelta(days=60)
    _insert_run_log(engine, old)

    assert executor.run_due_schedules(now=now) == []
    assert executor.list_runs() == []

    _insert_run_log(engine, old)
    assert executor.run_due_schedules(now=now) == []
    assert len(executor.list_runs()) == 1

    later = now + timedelta(seconds=LOG_PRUNE_INTERVAL_SECONDS)
    assert executor.run_due_schedules(now=later) == []
    assert executor.list_runs() == []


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


def test_legacy_own_records_are_preserved_but_not_assigned_to_new_users(blueprint, engine):
    apply_schema(engine, blueprint)
    store = RecordStore(blueprint, engine)
    legacy = RuntimePrincipal(role="owner", user_id="legacy-role-owner")
    new_user = RuntimePrincipal(role="owner", user_id="new-account-uuid")
    admin = RuntimePrincipal(role="admin", user_id="admin-account-uuid")

    legacy_record = store.create("task", {"title": "History requiring review"}, legacy)

    # Preserve the recorded legacy identity. Do not guess which individual now
    # owns role-shared historical data during account creation or migration.
    with engine.connect() as connection:
        persisted_owner = connection.execute(
            select(store.metadata.tables["task"].c.created_by).where(
                store.metadata.tables["task"].c.id == legacy_record["id"]
            )
        ).scalar_one()

    assert persisted_owner == legacy.user_id
    assert store.list("task", legacy, Scope.OWN) == [legacy_record]
    assert store.list("task", new_user, Scope.OWN) == []
    assert [row["id"] for row in store.list("task", admin, Scope.ALL)] == [legacy_record["id"]]


def test_runtime_query_paginates_beyond_default_limit_and_returns_total(blueprint, engine):
    apply_schema(engine, blueprint)
    admin = RuntimePrincipal(role="admin", user_id="u-admin")
    store = RecordStore(blueprint, engine)
    for index in range(105):
        store.create("customer", {"name": f"Klient {index + 1:03d}"}, admin)
    client = TestClient(
        create_app(
            RuntimeConfig(
                blueprint,
                engine,
                principal_dependency=lambda: admin,
                migrate_on_startup=False,
            )
        )
    )

    response = client.get("/api/runtime/customer?limit=10&offset=100")

    assert response.status_code == 200
    assert response.headers["X-Total-Count"] == "105"
    assert [row["name"] for row in response.json()] == [
        "Klient 101",
        "Klient 102",
        "Klient 103",
        "Klient 104",
        "Klient 105",
    ]


def test_runtime_query_filters_searches_and_sorts_before_pagination(blueprint, engine):
    apply_schema(engine, blueprint)
    admin = RuntimePrincipal(role="admin", user_id="u-admin")
    store = RecordStore(blueprint, engine)
    customers = {}
    for name in ["Alpha", "Bravo", "Charlie", "Delta", "Echo"]:
        customers[name] = store.create("customer", {"name": name}, admin)
    store.create("task", {"title": "Zadanie Alpha", "customer_id": customers["Alpha"]["id"]}, admin)
    store.create("task", {"title": "Zadanie Bravo", "customer_id": customers["Bravo"]["id"]}, admin)
    client = TestClient(
        create_app(
            RuntimeConfig(
                blueprint,
                engine,
                principal_dependency=lambda: admin,
                migrate_on_startup=False,
            )
        )
    )

    response = client.get(
        "/api/runtime/customer",
        params=[
            ("limit", "2"),
            ("offset", "1"),
            ("search", "a"),
            ("search_field", "name"),
            ("filter_field", "name"),
            ("filter_operator", "contains"),
            ("filter_value", "a"),
            ("sort_field", "name"),
            ("sort_order", "desc"),
        ],
    )

    assert response.status_code == 200
    assert response.headers["X-Total-Count"] == "4"
    assert [row["name"] for row in response.json()] == ["Charlie", "Bravo"]

    relation_response = client.get(
        "/api/runtime/task",
        params=[
            ("filter_field", "customer_id"),
            ("filter_operator", "equals"),
            ("filter_value", str(customers["Alpha"]["id"])),
        ],
    )

    assert relation_response.status_code == 200
    assert [row["title"] for row in relation_response.json()] == ["Zadanie Alpha"]


def test_runtime_table_query_applies_typed_date_range_and_own_scope(blueprint, engine):
    analytics_blueprint = blueprint.model_copy(deep=True)
    customer = next(entity for entity in analytics_blueprint.entities if entity.name == "customer")
    customer.fields.append(EntityField(name="created_on", label="Utworzono", type=FieldType.DATE))
    _grant_customer_read(analytics_blueprint, Scope.OWN)
    apply_schema(engine, analytics_blueprint)
    admin = RuntimePrincipal(role="admin", user_id="u-admin")
    owner = RuntimePrincipal(role="owner", user_id="u-1")
    store = RecordStore(analytics_blueprint, engine)
    store.create("customer", {"name": "Cudzy w zakresie", "created_on": "2026-03-15"}, admin)
    store.create("customer", {"name": "Mój poza zakresem", "created_on": "2026-04-01"}, owner)
    mine = store.create("customer", {"name": "Mój w zakresie", "created_on": "2026-03-31"}, owner)
    client = _relation_client(analytics_blueprint, engine, owner)

    response = client.get(
        "/api/runtime/customer",
        params=[
            (
                "filter",
                json.dumps({"field": "created_on", "operator": "gte", "value": "2026-03-01"}),
            ),
            (
                "filter",
                json.dumps({"field": "created_on", "operator": "lte", "value": "2026-03-31"}),
            ),
        ],
    )

    assert response.status_code == 200
    assert response.headers["X-Total-Count"] == "1"
    assert [row["id"] for row in response.json()] == [mine["id"]]
    invalid = client.get(
        "/api/runtime/customer",
        params={
            "filter": json.dumps(
                {"field": "missing", "operator": "gte", "value": "2026-03-01"}
            )
        },
    )
    assert invalid.status_code == 422


def test_runtime_query_rejects_fields_outside_entity_definition(blueprint, engine):
    apply_schema(engine, blueprint)
    admin = RuntimePrincipal(role="admin", user_id="u-admin")
    client = TestClient(
        create_app(
            RuntimeConfig(
                blueprint,
                engine,
                principal_dependency=lambda: admin,
                migrate_on_startup=False,
            )
        )
    )

    response = client.get("/api/runtime/customer?search=admin&search_field=created_by")

    assert response.status_code == 422
    assert response.json()["detail"] == "Wyszukiwanie zawiera niedozwolone pole."


def test_runtime_query_count_and_page_respect_own_scope(blueprint, engine):
    _grant_customer_read(blueprint, Scope.OWN)
    apply_schema(engine, blueprint)
    admin = RuntimePrincipal(role="admin", user_id="u-admin")
    owner = RuntimePrincipal(role="owner", user_id="u-1")
    store = RecordStore(blueprint, engine)
    store.create("customer", {"name": "Cudzy rekord"}, admin)
    mine = store.create("customer", {"name": "Mój rekord"}, owner)
    client = TestClient(
        create_app(
            RuntimeConfig(
                blueprint,
                engine,
                principal_dependency=lambda: owner,
                migrate_on_startup=False,
            )
        )
    )

    response = client.get(
        "/api/runtime/customer",
        params=[("limit", "10"), ("record_id", str(mine["id"])), ("record_id", "999999")],
    )

    assert response.status_code == 200
    assert response.headers["X-Total-Count"] == "1"
    assert [row["id"] for row in response.json()] == [mine["id"]]

    too_many_ids = client.get(
        "/api/runtime/customer",
        params=[("record_id", str(record_id)) for record_id in range(1, 202)],
    )
    assert too_many_ids.status_code == 422


def test_runtime_analytics_aggregates_all_rows_and_caps_groups(blueprint, engine):
    analytics_blueprint = blueprint.model_copy(deep=True)
    task = next(entity for entity in analytics_blueprint.entities if entity.name == "task")
    task.fields.append(EntityField(name="amount", label="Kwota", type=FieldType.DECIMAL))
    task.fields.append(EntityField(name="due_on", label="Termin", type=FieldType.DATE))
    apply_schema(engine, analytics_blueprint)
    admin = RuntimePrincipal(role="admin", user_id="u-admin")
    store = RecordStore(analytics_blueprint, engine)
    store.create(
        "task",
        {"title": "Otwarte A", "status": "open", "amount": 10.25, "due_on": "2026-03-01"},
        admin,
    )
    store.create(
        "task",
        {"title": "Otwarte B", "status": "open", "amount": 20.25, "due_on": "2026-06-30"},
        admin,
    )
    store.create(
        "task",
        {"title": "Zamknięte", "status": "done", "amount": 4, "due_on": "2026-07-01"},
        admin,
    )
    for index in range(120):
        store.create("customer", {"name": f"Klient {index}"}, admin)

    client = TestClient(
        create_app(
            RuntimeConfig(
                analytics_blueprint,
                engine,
                principal_dependency=lambda: admin,
                migrate_on_startup=False,
            )
        )
    )

    count = client.get("/api/runtime/analytics/customer")
    assert count.status_code == 200
    assert count.headers["Cache-Control"] == "no-store"
    assert count.json()["value"] == 120

    grouped = client.get(
        "/api/runtime/analytics/task",
        params={
            "aggregate": "sum",
            "value_field": "amount",
            "group_by": "status",
            "include_total": "true",
        },
    )
    assert grouped.status_code == 200
    assert {item["key"]: item["value"] for item in grouped.json()["groups"]} == {
        "done": "4.0000",
        "open": "30.5000",
    }
    assert grouped.json()["total"] == "34.5000"
    value_sorted = client.get(
        "/api/runtime/analytics/task",
        params={
            "aggregate": "sum",
            "value_field": "amount",
            "group_by": "status",
            "sort_by": "value",
            "sort_direction": "desc",
            "limit": 1,
            "include_total": "true",
        },
    )
    assert value_sorted.status_code == 200
    assert value_sorted.json()["sort_by"] == "value"
    assert value_sorted.json()["sort_direction"] == "desc"
    assert [(item["key"], item["value"]) for item in value_sorted.json()["groups"]] == [
        ("open", "30.5000")
    ]
    assert value_sorted.json()["truncated"] is True
    assert value_sorted.json()["total"] == "34.5000"
    average_with_limit = client.get(
        "/api/runtime/analytics/task",
        params={
            "aggregate": "avg",
            "value_field": "amount",
            "group_by": "status",
            "limit": 1,
            "include_total": "true",
        },
    )
    assert average_with_limit.status_code == 200
    assert average_with_limit.json()["truncated"] is True
    # The grand average is weighted over the three records, not the two group averages.
    assert Decimal(average_with_limit.json()["total"]) == Decimal("11.5")
    group_descending = client.get(
        "/api/runtime/analytics/task",
        params={"group_by": "status", "sort_direction": "desc"},
    )
    assert [item["key"] for item in group_descending.json()["groups"]] == ["open", "done"]
    assert client.get(
        "/api/runtime/analytics/task", params={"group_by": "status", "sort_by": "sql"}
    ).status_code == 422
    assert client.get(
        "/api/runtime/analytics/task", params={"group_by": "status", "sort_direction": "sideways"}
    ).status_code == 422
    stacked = client.get(
        "/api/runtime/analytics/task",
        params={
            "aggregate": "sum",
            "value_field": "amount",
            "group_by": "due_on",
            "series_field": "status",
        },
    )
    assert stacked.status_code == 200
    assert [
        (item["key"], item["series_key"], item["value"])
        for item in stacked.json()["groups"]
    ] == [
        ("2026-03-01", "open", "10.2500"),
        ("2026-06-30", "open", "20.2500"),
        ("2026-07-01", "done", "4.0000"),
    ]
    assert stacked.json()["series_field"] == "status"
    assert client.get(
        "/api/runtime/analytics/task",
        params={"series_field": "status"},
    ).status_code == 422
    assert client.get(
        "/api/runtime/analytics/task",
        params={"group_by": "status", "series_field": "status"},
    ).status_code == 422
    assert client.get(
        "/api/runtime/analytics/task",
        params={"group_by": "status", "series_field": "missing"},
    ).status_code == 422
    filtered = client.get(
        "/api/runtime/analytics/task",
        params=[
            ("aggregate", "sum"),
            ("value_field", "amount"),
            ("filter", json.dumps({"field": "status", "operator": "equals", "value": "OPEN"})),
            ("filter", json.dumps({"field": "amount", "operator": "gte", "value": "15.00"})),
            ("filter", json.dumps({"field": "amount", "operator": "lte", "value": "20.25"})),
        ],
    )
    assert filtered.status_code == 200
    assert filtered.json()["filter_count"] == 3
    assert filtered.json()["value"] == "20.2500"
    date_range = client.get(
        "/api/runtime/analytics/task",
        params=[
            ("filter", json.dumps({"field": "status", "operator": "equals", "value": "open"})),
            ("filter", json.dumps({"field": "due_on", "operator": "gte", "value": "2026-03-01"})),
            ("filter", json.dumps({"field": "due_on", "operator": "lte", "value": "2026-06-30"})),
        ],
    )
    assert date_range.status_code == 200
    assert date_range.json()["value"] == 2

    invalid_filters = [
        "not-json",
        json.dumps({"field": "missing", "operator": "equals", "value": "x"}),
        json.dumps({"field": "status", "operator": "gt", "value": "x"}),
        json.dumps({"field": "amount", "operator": "contains", "value": "10"}),
        json.dumps({"field": "status", "operator": "equals", "value": "x", "sql": "DROP TABLE"}),
    ]
    for filter_value in invalid_filters:
        response = client.get(
            "/api/runtime/analytics/task", params={"filter": filter_value}
        )
        assert response.status_code == 422
    too_many_filters = [
        ("filter", json.dumps({"field": "status", "operator": "equals", "value": "open"}))
        for _ in range(13)
    ]
    assert client.get("/api/runtime/analytics/task", params=too_many_filters).status_code == 422
    oversized_filters = [
        (
            "filter",
            json.dumps({"field": "title", "operator": "contains", "value": "x" * 1000}),
        )
        for _ in range(4)
    ]
    assert client.get("/api/runtime/analytics/task", params=oversized_filters).status_code == 422

    for aggregate_name, expected in {
        "avg": "15.25",
        "min": "10.25",
        "max": "20.25",
    }.items():
        response = client.get(
            "/api/runtime/analytics/task",
            params={
                "aggregate": aggregate_name,
                "value_field": "amount",
                "group_by": "status",
            },
        )
        assert response.status_code == 200
        open_group = next(
            item["value"] for item in response.json()["groups"] if item["key"] == "open"
        )
        assert Decimal(open_group) == Decimal(expected)

    capped = client.get(
        "/api/runtime/analytics/customer",
        params={"group_by": "name", "limit": 25},
    )
    assert capped.status_code == 200
    assert len(capped.json()["groups"]) == 25
    assert capped.json()["truncated"] is True
    assert client.get(
        "/api/runtime/analytics/customer", params={"group_by": "created_by"}
    ).status_code == 422
    assert client.get(
        "/api/runtime/analytics/customer", params={"group_by": "name", "limit": 101}
    ).status_code == 422


def test_sqlite_analytics_queries_timeout_and_clear_progress_handler(
    blueprint, tmp_path, monkeypatch
):
    from runtime import records as records_module

    analytics_blueprint = blueprint.model_copy(deep=True)
    customer = next(entity for entity in analytics_blueprint.entities if entity.name == "customer")
    customer.fields.append(EntityField(name="created_on", label="Utworzono", type=FieldType.DATE))
    database = create_engine(f"sqlite+pysqlite:///{tmp_path / 'analytics-timeout.db'}", future=True)
    try:
        apply_schema(database, analytics_blueprint)
        admin = RuntimePrincipal(role="admin", user_id="u-admin")
        client = TestClient(
            create_app(
                RuntimeConfig(
                    analytics_blueprint,
                    database,
                    principal_dependency=lambda: admin,
                    migrate_on_startup=False,
                )
            )
        )

        monkeypatch.setattr(records_module, "ANALYTICS_QUERY_TIMEOUT_MS", 0)
        monkeypatch.setattr(records_module, "ANALYTICS_SQLITE_PROGRESS_OPCODES", 1)
        endpoints = [
            "/api/runtime/analytics/customer",
            "/api/runtime/analytics/customer/export?group_by=name",
            "/api/runtime/analytics/customer/comparison?date_field=created_on",
        ]
        for endpoint in endpoints:
            response = client.get(endpoint)
            assert response.status_code == 504
            assert response.json()["detail"] == "Zapytanie analityczne przekroczyło limit czasu."

            # A timed-out request must not leave the SQLite connection interrupted.
            monkeypatch.setattr(records_module, "ANALYTICS_QUERY_TIMEOUT_MS", 5_000)
            monkeypatch.setattr(records_module, "ANALYTICS_SQLITE_PROGRESS_OPCODES", 1_000)
            recovered = client.get("/api/runtime/analytics/customer")
            assert recovered.status_code == 200
            assert recovered.json()["value"] == 0
            monkeypatch.setattr(records_module, "ANALYTICS_QUERY_TIMEOUT_MS", 0)
            monkeypatch.setattr(records_module, "ANALYTICS_SQLITE_PROGRESS_OPCODES", 1)
    finally:
        database.dispose()


def test_runtime_analytics_enforces_entity_and_field_scope(blueprint, engine):
    _grant_customer_read(blueprint, Scope.OWN)
    apply_schema(engine, blueprint)
    store = RecordStore(blueprint, engine)
    admin = RuntimePrincipal(role="admin", user_id="u-admin")
    owner = RuntimePrincipal(role="owner", user_id="u-1")
    store.create("customer", {"name": "Cudzy"}, admin)
    store.create("customer", {"name": "Mój"}, owner)
    store.create("task", {"title": "Zadanie poza zakresem"}, admin)
    client = TestClient(
        create_app(
            RuntimeConfig(
                blueprint,
                engine,
                principal_dependency=lambda: owner,
                migrate_on_startup=False,
            )
        )
    )

    response = client.get("/api/runtime/analytics/customer")
    assert response.status_code == 200
    assert response.json()["value"] == 1
    owner_filter = client.get(
        "/api/runtime/analytics/customer",
        params={"filter": json.dumps({"field": "name", "operator": "contains", "value": "Mój"})},
    )
    assert owner_filter.status_code == 200
    assert owner_filter.json()["value"] == 1
    hidden_filter = client.get(
        "/api/runtime/analytics/customer",
        params={"filter": json.dumps({"field": "name", "operator": "contains", "value": "Cudzy"})},
    )
    assert hidden_filter.status_code == 200
    assert hidden_filter.json()["value"] == 0
    assert client.get("/api/runtime/analytics/task").json()["value"] == 0
    assert client.get(
        "/api/runtime/analytics/customer", params={"group_by": "created_by"}
    ).status_code == 422
    assert client.get(
        "/api/runtime/analytics/customer", params={"aggregate": "sum", "value_field": "name"}
    ).status_code == 422
    reader_client = TestClient(
        create_app(
            RuntimeConfig(
                blueprint,
                engine,
                principal_dependency=lambda: RuntimePrincipal(role="reader", user_id="u-2"),
                migrate_on_startup=False,
            )
        )
    )
    assert reader_client.get("/api/runtime/analytics/customer").status_code == 403


def test_runtime_analytics_xlsx_export_keeps_read_scope_filters_and_text_safe(blueprint, engine):
    analytics_blueprint = blueprint.model_copy(deep=True)
    task = next(entity for entity in analytics_blueprint.entities if entity.name == "task")
    task.fields.append(EntityField(name="amount", label="Kwota", type=FieldType.DECIMAL))
    owner_role = next(role for role in analytics_blueprint.roles if role.name == "owner")
    owner_role.permissions.append(
        Permission(entity="task", actions=[Action.READ], scope=Scope.OWN)
    )
    apply_schema(engine, analytics_blueprint)
    store = RecordStore(analytics_blueprint, engine)
    admin = RuntimePrincipal(role="admin", user_id="u-admin")
    owner = RuntimePrincipal(role="owner", user_id="u-1")
    formula_like_title = '=HYPERLINK("https://example.invalid")'
    store.create(
        "task",
        {"title": formula_like_title, "status": "open", "amount": "12.5000"},
        owner,
    )
    store.create("task", {"title": "Tylko obcy", "status": "open", "amount": "90.0000"}, admin)
    store.create("task", {"title": "Zamknięte", "status": "done", "amount": "3.0000"}, owner)
    client = TestClient(
        create_app(
            RuntimeConfig(
                analytics_blueprint,
                engine,
                principal_dependency=lambda: owner,
                migrate_on_startup=False,
            )
        )
    )

    response = client.get(
        "/api/runtime/analytics/task/export",
        params=[
            ("format", "xlsx"),
            ("aggregate", "sum"),
            ("value_field", "amount"),
            ("group_by", "title"),
            ("series_field", "status"),
            ("sort_by", "value"),
            ("sort_direction", "asc"),
            ("include_total", "true"),
        ],
    )

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["Content-Type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    workbook = load_workbook(io.BytesIO(response.content), read_only=True, data_only=False)
    try:
        sheet = workbook["Raport"]
        assert [cell.value for cell in next(sheet.iter_rows())] == ["Tytuł", "Status", "Suma"]
        rows = list(sheet.iter_rows(min_row=2))
        assert len(rows) == 3
        assert rows[0][0].value == "Zamknięte"
        assert rows[0][1].value == "done"
        assert rows[0][2].value == "3.0000"
        assert rows[0][2].data_type == "s"
        assert rows[1][0].value == formula_like_title
        assert rows[1][0].data_type == "s"
        assert rows[1][1].value == "open"
        assert rows[1][1].data_type == "s"
        assert rows[1][2].value == "12.5000"
        assert rows[1][2].data_type == "s"
        assert [cell.value for cell in rows[2]] == ["Ogółem", None, "15.5000"]
        assert rows[2][2].data_type == "s"
    finally:
        workbook.close()

    reader_client = TestClient(
        create_app(
            RuntimeConfig(
                analytics_blueprint,
                engine,
                principal_dependency=lambda: RuntimePrincipal(role="reader", user_id="u-2"),
                migrate_on_startup=False,
            )
        )
    )
    denied = reader_client.get(
        "/api/runtime/analytics/task/export", params={"group_by": "title"}
    )
    assert denied.status_code == 403


def test_runtime_analytics_compares_date_windows_and_reports_exact_changes(
    blueprint, engine, monkeypatch
):
    from datetime import UTC, datetime

    analytics_blueprint = blueprint.model_copy(deep=True)
    task = next(entity for entity in analytics_blueprint.entities if entity.name == "task")
    task.fields.extend(
        [
            EntityField(name="amount", label="Kwota", type=FieldType.DECIMAL),
            EntityField(name="due_on", label="Termin", type=FieldType.DATE),
            EntityField(name="occurred_at", label="Wykonano", type=FieldType.DATETIME),
        ]
    )
    apply_schema(engine, analytics_blueprint)
    admin = RuntimePrincipal(role="admin", user_id="u-admin")
    store = RecordStore(analytics_blueprint, engine)
    fixtures = [
        ("Poprzedni początek", "open", "10.0000", "2026-03-17", "2026-03-16T11:00:00+00:00"),
        ("Poprzedni koniec", "done", "10.0000", "2026-03-23", "2026-03-23T10:59:00+00:00"),
        ("Obecny początek", "open", "20.0000", "2026-03-24", "2026-03-23T11:00:00+00:00"),
        ("Obecny środek", "open", "20.0000", "2026-03-30", "2026-03-30T09:00:00+00:00"),
        ("Poza oknem", "open", "100.0000", "2026-03-31", "2026-03-30T10:00:00+00:00"),
    ]
    for title, status, amount, due_on, occurred_at in fixtures:
        store.create(
            "task",
            {
                "title": title,
                "status": status,
                "amount": amount,
                "due_on": due_on,
                "occurred_at": occurred_at,
            },
            admin,
        )
    monkeypatch.setattr(
        "runtime.api._analytics_now_utc",
        lambda: datetime(2026, 3, 30, 10, 0, tzinfo=UTC),
    )
    client = TestClient(
        create_app(
            RuntimeConfig(
                analytics_blueprint,
                engine,
                principal_dependency=lambda: admin,
                migrate_on_startup=False,
            )
        )
    )

    date_response = client.get(
        "/api/runtime/analytics/task/comparison",
        params={
            "aggregate": "sum",
            "value_field": "amount",
            "date_field": "due_on",
            "window_days": 7,
            "timezone": "Europe/Warsaw",
        },
    )
    assert date_response.status_code == 200
    assert date_response.headers["Cache-Control"] == "no-store"
    assert date_response.json() == {
        "entity": "task",
        "aggregate": "sum",
        "value_field": "amount",
        "date_field": "due_on",
        "window_days": 7,
        "timezone": "Europe/Warsaw",
        "current_period": {"start": "2026-03-24", "end_exclusive": "2026-03-31"},
        "previous_period": {"start": "2026-03-17", "end_exclusive": "2026-03-24"},
        "current": "40.0000",
        "previous": "20.0000",
        "change": "20.0000",
        "change_percent": "100.00",
    }

    datetime_response = client.get(
        "/api/runtime/analytics/task/comparison",
        params={
            "aggregate": "sum",
            "value_field": "amount",
            "date_field": "occurred_at",
            "window_days": 7,
            "timezone": "Europe/Warsaw",
            "filter": json.dumps({"field": "status", "operator": "equals", "value": "open"}),
        },
    )
    assert datetime_response.status_code == 200
    assert datetime_response.json()["current"] == "40.0000"
    assert datetime_response.json()["previous"] == "10.0000"
    assert datetime_response.json()["change_percent"] == "300.00"
    assert datetime_response.json()["current_period"] == {
        "start": "2026-03-23T11:00:00+00:00",
        "end_exclusive": "2026-03-30T10:00:00+00:00",
    }


def test_runtime_analytics_comparison_validates_input_and_own_scope(
    blueprint, engine, monkeypatch
):
    from datetime import UTC, datetime

    _grant_customer_read(blueprint, Scope.OWN)
    owner_role = next(role for role in blueprint.roles if role.name == "owner")
    owner_role.permissions.append(
        Permission(entity="customer", actions=[Action.CREATE], scope=Scope.OWN)
    )
    customer = next(entity for entity in blueprint.entities if entity.name == "customer")
    customer.fields.extend(
        [
            EntityField(name="amount", label="Kwota", type=FieldType.DECIMAL),
            EntityField(name="created_on", label="Utworzono", type=FieldType.DATE),
        ]
    )
    apply_schema(engine, blueprint)
    store = RecordStore(blueprint, engine)
    owner = RuntimePrincipal(role="owner", user_id="u-owner")
    admin = RuntimePrincipal(role="admin", user_id="u-admin")
    store.create(
        "customer",
        {"name": "Mój rekord", "amount": "12.0000", "created_on": "2026-03-30"},
        owner,
    )
    store.create(
        "customer",
        {"name": "Cudzy rekord", "amount": "999.0000", "created_on": "2026-03-30"},
        admin,
    )
    monkeypatch.setattr(
        "runtime.api._analytics_now_utc",
        lambda: datetime(2026, 3, 30, 10, 0, tzinfo=UTC),
    )
    client = TestClient(
        create_app(
            RuntimeConfig(
                blueprint,
                engine,
                principal_dependency=lambda: owner,
                migrate_on_startup=False,
            )
        )
    )
    base_params = {"aggregate": "sum", "value_field": "amount", "date_field": "created_on"}

    own = client.get("/api/runtime/analytics/customer/comparison", params=base_params)
    assert own.status_code == 200
    assert own.json()["current"] == "12.0000"
    assert own.json()["previous"] == 0
    assert own.json()["change_percent"] is None

    assert client.get(
        "/api/runtime/analytics/customer/comparison",
        params={**base_params, "date_field": "name"},
    ).status_code == 422
    assert client.get(
        "/api/runtime/analytics/customer/comparison",
        params={**base_params, "timezone": "Not/A-Timezone"},
    ).status_code == 422
    assert client.get(
        "/api/runtime/analytics/customer/comparison",
        params=[
            *base_params.items(),
            (
                "filter",
                json.dumps(
                    {"field": "created_on", "operator": "gte", "value": "2026-03-01"}
                ),
            ),
        ],
    ).status_code == 422
    too_many_filters = [
        *base_params.items(),
        *[
            (
                "filter",
                json.dumps({"field": "name", "operator": "equals", "value": "Mój rekord"}),
            )
            for _ in range(13)
        ],
    ]
    assert client.get(
        "/api/runtime/analytics/customer/comparison", params=too_many_filters
    ).status_code == 422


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


def test_blueprint_endpoint_promotes_child_when_parent_is_not_allowed(blueprint, engine):
    apply_schema(engine, blueprint)
    document = blueprint.model_copy(deep=True)
    document.pages = [
        Page(
            id="customers",
            title="Klienci",
            path="/customers",
            root=ViewNode(id="customers_root", type="page"),
        ),
        Page(
            id="customer_records",
            title="Rekordy klientów",
            path="/customer-records",
            menu_parent_id="customers",
            root=ViewNode(id="customer_records_root", type="page"),
        ),
    ]
    document.roles = [
        role.model_copy(update={"pages": ["customer_records"]}) if role.name == "owner" else role
        for role in document.roles
    ]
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

    response = client.get("/api/runtime/blueprint")

    assert response.status_code == 200
    pages = response.json()["pages"]
    assert [page["id"] for page in pages] == ["customer_records"]
    assert pages[0]["menu_parent_id"] is None


def test_record_created_workflow_runs_branch_and_updates_record(blueprint, engine):
    from core.blueprint import BranchStep, UpdateRecordStep, WorkflowValueReference

    blueprint.workflows = [
        Workflow(
            id="vip_follow_up",
            name="Oznacz VIP",
            trigger=WorkflowTrigger(event="record.created", entity="customer"),
            steps=[
                BranchStep(
                    type="branch",
                    condition=WorkflowCondition(
                        ref="trigger.record.name", operator="eq", value="VIP"
                    ),
                    then_steps=[
                        UpdateRecordStep(
                            type="update_record",
                            entity="customer",
                            record_id=WorkflowValueReference(ref="trigger.record.id"),
                            values={"name": "VIP obsłużony"},
                        )
                    ],
                )
            ],
        )
    ]
    apply_schema(engine, blueprint)
    principal = RuntimePrincipal(role="admin", user_id="u-admin")
    created = RecordStore(blueprint, engine).create("customer", {"name": "VIP"}, principal)
    result = WorkflowExecutor(blueprint, engine).dispatch(
        "record.created", "customer", created, principal
    )

    assert result[0]["status"] == "success"
    assert RecordStore(blueprint, engine).get("customer", 1, principal, Scope.ALL)["name"] == (
        "VIP obsłużony"
    )
    logs = WorkflowExecutor(blueprint, engine).list_runs()
    assert [run["status"] for run in logs] == ["success"]


def test_workflow_action_enforces_actor_permissions(blueprint, engine):
    from core.blueprint import CreateRecordStep

    blueprint.workflows = [
        Workflow(
            id="create_customer",
            name="Utwórz klienta",
            trigger=WorkflowTrigger(event="manual"),
            steps=[
                CreateRecordStep(type="create_record", entity="customer", values={"name": "Flow"})
            ],
        )
    ]
    apply_schema(engine, blueprint)
    owner = RuntimePrincipal(role="owner", user_id="u-1")
    result = WorkflowExecutor(blueprint, engine).dispatch(
        "manual", None, None, owner, workflow_id="create_customer"
    )

    assert result[0]["status"] == "failed"
    assert "Brak uprawnienia create" in result[0]["error"]
    assert RecordStore(blueprint, engine).list("customer", owner, Scope.ALL) == []


def test_manual_workflow_endpoint_is_admin_only_and_logs_runs(blueprint, engine):
    blueprint.workflows = [
        Workflow(
            id="admin_job",
            name="Zadanie administratora",
            trigger=WorkflowTrigger(event="manual"),
            steps=[{"type": "set_variable", "name": "done", "value": True}],
            outputs=[{"name": "done", "label": "Gotowe", "value_type": "boolean"}],
        )
    ]
    apply_schema(engine, blueprint)
    admin = TestClient(
        create_app(
            RuntimeConfig(
                blueprint,
                engine,
                principal_dependency=lambda: RuntimePrincipal("admin", "u-admin"),
                migrate_on_startup=False,
            )
        )
    )
    result = admin.post("/api/runtime/workflows/admin_job/run").json()
    assert result["status"] == "success"
    assert result["outputs"] == {"done": True}
    assert admin.get("/api/runtime/workflows/runs").json()[0]["workflow_id"] == "admin_job"
    assert '"outputs"' not in admin.get("/api/runtime/workflows/runs").text

    reader = TestClient(
        create_app(
            RuntimeConfig(
                blueprint,
                engine,
                principal_dependency=lambda: RuntimePrincipal("reader", "u-2"),
                migrate_on_startup=False,
            )
        )
    )
    assert reader.post("/api/runtime/workflows/admin_job/run").status_code == 403
    assert reader.get("/api/runtime/workflows/runs").status_code == 403


def test_manual_workflow_endpoint_returns_failed_execution_details(blueprint, engine):
    blueprint.workflows = [
        Workflow(
            id="invalid_customer",
            name="Niepoprawny klient",
            trigger=WorkflowTrigger(event="manual"),
            steps=[
                {
                    "type": "create_record",
                    "entity": "customer",
                    "values": {"name": "Klient testowy", "email": "niepoprawny-email"},
                }
            ],
        )
    ]
    apply_schema(engine, blueprint)
    admin = TestClient(
        create_app(
            RuntimeConfig(
                blueprint,
                engine,
                principal_dependency=lambda: RuntimePrincipal("admin", "u-admin"),
                migrate_on_startup=False,
            )
        )
    )

    response = admin.post("/api/runtime/workflows/invalid_customer/run")

    assert response.status_code == 200
    assert response.json()["status"] == "failed"
    assert response.json()["error"] == "Pole 'email' nie jest poprawnym adresem e-mail."
    assert admin.get("/api/runtime/customer").json() == []


def test_manual_workflow_outputs_are_bounded_and_exclude_structured_values():
    from decimal import Decimal

    from core.blueprint import WorkflowOutput
    from runtime.workflows import WorkflowExecutor

    workflow = Workflow(
        id="scalar_outputs",
        name="Wyniki skalarne",
        trigger=WorkflowTrigger(event="manual"),
        steps=[{"type": "set_variable", "name": "result", "value": "ok"}],
        outputs=[
            WorkflowOutput(name="message", label="Komunikat"),
            WorkflowOutput(name="records", label="Rekordy"),
            WorkflowOutput(name="large", label="Długi tekst"),
            WorkflowOutput(name="count", label="Liczba", value_type="number"),
            WorkflowOutput(name="amount", label="Kwota", value_type="number"),
            WorkflowOutput(name="active", label="Aktywny", value_type="boolean"),
        ],
    )

    result = WorkflowExecutor._safe_manual_outputs(
        workflow,
        {
            "message": "Gotowe",
            "records": [{"id": 1}],
            "large": "x" * 5_001,
            "count": 42,
            "amount": Decimal("1234.50"),
            "active": True,
        },
    )

    assert result == {
        "message": "Gotowe",
        "large": "x" * 5_000,
        "count": 42,
        "amount": 1234.5,
        "active": True,
    }
    mismatch = WorkflowExecutor._safe_manual_outputs(
        workflow,
        {
            "message": "Gotowe",
            "records": [{"id": 1}],
            "large": "Gotowe",
            "count": "42",
            "amount": Decimal("0.12345678901234567"),
            "active": 1,
        },
    )
    assert mismatch == {"message": "Gotowe", "large": "Gotowe"}


def test_manual_workflow_record_outputs_project_fields_and_bound_rows():
    from datetime import date

    from core.blueprint import WorkflowOutput
    from runtime.workflows import WorkflowExecutor

    workflow = Workflow(
        id="record_outputs",
        name="Wyniki rekordów",
        trigger=WorkflowTrigger(event="manual"),
        steps=[{"type": "query_records", "entity": "customer", "variable": "customers"}],
        outputs=[WorkflowOutput(
            name="customers",
            label="Klienci",
            value_type="records",
            entity="customer",
            fields=["name", "started"],
        )],
    )
    source = [
        {
            "id": row_id,
            "name": f"Klient {row_id}",
            "started": date(2026, 1, 1),
            "secret": "nie ujawniaj",
        }
        for row_id in range(1, 102)
    ]
    source[0]["name"] = "x" * 1_001

    result = WorkflowExecutor._safe_manual_outputs(workflow, {"customers": source})

    assert len(result["customers"]["records"]) == 100
    assert result["customers"]["truncated"] is True
    assert result["customers"]["records"][0] == {
        "id": 1,
        "name": "x" * 1_000,
        "started": "2026-01-01",
    }
    assert "secret" not in result["customers"]["records"][0]


def test_manual_workflow_outputs_obey_total_response_size_limit():
    import json

    from core.blueprint import WorkflowOutput
    from runtime.workflows import MAX_WORKFLOW_OUTPUT_RESPONSE_BYTES, WorkflowExecutor

    fields = [f"field_{index}" for index in range(20)]
    workflow = Workflow(
        id="large_record_outputs",
        name="Duży wynik rekordów",
        trigger=WorkflowTrigger(event="manual"),
        steps=[{"type": "query_records", "entity": "customer", "variable": "customers"}],
        outputs=[
            WorkflowOutput(
                name="customers",
                label="Klienci",
                value_type="records",
                entity="customer",
                fields=fields,
            ),
            WorkflowOutput(name="message", label="Komunikat"),
        ],
    )
    source = [
        {"id": row_id, **{field: "x" * 1_000 for field in fields}}
        for row_id in range(1, 101)
    ]

    result = WorkflowExecutor._safe_manual_outputs(
        workflow,
        {"customers": source, "message": "z" * 5_000},
    )

    encoded = json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    assert len(encoded) <= MAX_WORKFLOW_OUTPUT_RESPONSE_BYTES
    assert result["customers"]["truncated"] is True


def test_manual_workflow_date_outputs_require_canonical_iso_dates():
    from core.blueprint import WorkflowOutput
    from runtime.workflows import WorkflowExecutor

    workflow = Workflow(
        id="date_outputs",
        name="Wyniki dat",
        trigger=WorkflowTrigger(event="manual"),
        steps=[{"type": "set_variable", "name": "result", "value": "ok"}],
        outputs=[
            WorkflowOutput(name="valid", label="Poprawna", value_type="date"),
            WorkflowOutput(name="impossible", label="Niepoprawna", value_type="date"),
            WorkflowOutput(name="datetime", label="Data i czas", value_type="date"),
            WorkflowOutput(name="noncanonical", label="Niekanoniczna", value_type="date"),
            WorkflowOutput(name="not_text", label="Nie tekst", value_type="date"),
        ],
    )

    result = WorkflowExecutor._safe_manual_outputs(
        workflow,
        {
            "valid": "2024-02-29",
            "impossible": "2025-02-29",
            "datetime": "2024-02-29T00:00:00Z",
            "noncanonical": "20240229",
            "not_text": 20240229,
        },
    )

    assert result == {"valid": "2024-02-29"}


def test_manual_workflow_datetime_outputs_are_timezone_aware_and_normalized_to_utc():
    from core.blueprint import WorkflowOutput
    from runtime.workflows import WorkflowExecutor

    workflow = Workflow(
        id="datetime_outputs",
        name="Wyniki daty i czasu",
        trigger=WorkflowTrigger(event="manual"),
        steps=[{"type": "set_variable", "name": "result", "value": "ok"}],
        outputs=[
            WorkflowOutput(name="utc", label="UTC", value_type="datetime"),
            WorkflowOutput(name="offset", label="Offset", value_type="datetime"),
            WorkflowOutput(name="naive", label="Bez strefy", value_type="datetime"),
            WorkflowOutput(name="impossible", label="Niepoprawna", value_type="datetime"),
            WorkflowOutput(name="fractional", label="Ułamki sekund", value_type="datetime"),
        ],
    )

    result = WorkflowExecutor._safe_manual_outputs(
        workflow,
        {
            "utc": "2024-02-29T10:15:30Z",
            "offset": "2024-02-29T12:15:30+02:00",
            "naive": "2024-02-29T10:15:30",
            "impossible": "2025-02-29T10:15:30Z",
            "fractional": "2024-02-29T10:15:30.250Z",
            "zero_fraction": "2024-02-29T10:15:30.000Z",
            "space_separator": "2024-02-29 10:15:30Z",
        },
    )

    assert result == {
        "utc": "2024-02-29T10:15:30Z",
        "offset": "2024-02-29T10:15:30Z",
    }


def test_manual_workflow_parameters_are_validated_and_not_written_to_run_logs(blueprint, engine):
    from core.blueprint import (
        CreateRecordStep,
        IntegrationCallStep,
        WorkflowParameter,
        WorkflowValueReference,
    )

    parameters = [
        WorkflowParameter(name="customer_name", label="Nazwa klienta"),
        WorkflowParameter(name="priority", label="Priorytet", type="number"),
        WorkflowParameter(name="active", label="Aktywny", type="boolean"),
        WorkflowParameter(name="start_date", label="Data", type="date"),
    ]
    trigger = WorkflowTrigger(event="manual", parameters=parameters)

    def failing_provider(payload, _principal):
        raise RuntimeError(f"Upstream rejected {payload['label']}")

    blueprint.workflows = [
        Workflow(
            id="parameterized_job",
            name="Zadanie z parametrem",
            trigger=trigger,
            steps=[
                CreateRecordStep(
                    type="create_record",
                    entity="customer",
                    values={"name": WorkflowValueReference(ref="trigger.params.customer_name")},
                )
            ],
        ),
        Workflow(
            id="leaky_provider",
            name="Błąd providera z wejściem",
            trigger=trigger,
            steps=[
                IntegrationCallStep(
                    type="integration_call",
                    integration="test_echo",
                    payload={"label": WorkflowValueReference(ref="trigger.params.customer_name")},
                )
            ],
        ),
    ]
    apply_schema(engine, blueprint)
    admin = TestClient(
        create_app(
            RuntimeConfig(
                blueprint,
                engine,
                principal_dependency=lambda: RuntimePrincipal("admin", "u-admin"),
                migrate_on_startup=False,
                integrations={"test_echo": failing_provider},
            )
        )
    )
    path = "/api/runtime/workflows/parameterized_job/run"

    valid_values = {
        "customer_name": "Test",
        "priority": 2.5,
        "active": False,
        "start_date": "2026-12-08",
    }
    missing = admin.post(path, json={"parameters": {}})
    assert missing.status_code == 422
    unknown = admin.post(path, json={"parameters": {**valid_values, "unexpected": "value"}})
    assert unknown.status_code == 422
    invalid_type = admin.post(path, json={"parameters": {**valid_values, "priority": True}})
    assert invalid_type.status_code == 422
    invalid_date = admin.post(path, json={"parameters": {**valid_values, "start_date": "tomorrow"}})
    assert invalid_date.status_code == 422

    value = "Input secret should not appear in workflow logs"
    executed = admin.post(path, json={"parameters": {**valid_values, "customer_name": value}})
    assert executed.status_code == 200
    assert executed.json()["status"] == "success"
    assert value not in executed.text
    assert admin.get("/api/runtime/customer").json()[0]["name"] == value
    assert value not in admin.get("/api/runtime/workflows/runs").text

    provider_error = admin.post(
        "/api/runtime/workflows/leaky_provider/run",
        json={"parameters": {**valid_values, "customer_name": value}},
    )
    assert provider_error.status_code == 200
    assert provider_error.json()["status"] == "failed"
    assert "[wartość parametru]" in provider_error.text
    assert value not in provider_error.text
    assert value not in admin.get("/api/runtime/workflows/runs").text

    oversized = admin.post(
        path, content=b" " * 32_769, headers={"Content-Type": "application/json"}
    )
    assert oversized.status_code == 413


def test_workflow_validation_accepts_declared_parameters_and_rejects_unknown_ones(blueprint):
    from core.blueprint import (
        BranchStep,
        SetVariableStep,
        WorkflowParameter,
        WorkflowValueReference,
    )
    from core.validation import errors, validate

    parameter = WorkflowParameter(name="customer_name", label="Nazwa klienta")
    blueprint.workflows = [
        Workflow(
            id="parameter_reference",
            name="Odwołanie do parametru",
            trigger=WorkflowTrigger(event="manual", parameters=[parameter]),
            steps=[
                BranchStep(
                    type="branch",
                    condition=WorkflowCondition(
                        ref="trigger.params.customer_name", operator="is_set"
                    ),
                    then_steps=[
                        SetVariableStep(
                            type="set_variable",
                            name="copied_name",
                            value=WorkflowValueReference(ref="trigger.params.customer_name"),
                        )
                    ],
                    else_steps=[],
                )
            ],
        )
    ]
    assert not errors(validate(blueprint))

    blueprint.workflows[0].steps[0].then_steps[0].value = WorkflowValueReference(
        ref="trigger.params.undeclared"
    )
    assert any("nie jest zadeklarowany" in item.message for item in errors(validate(blueprint)))


def test_workflow_event_limit_does_not_turn_saved_record_into_500(blueprint, engine):
    from core.blueprint import CreateRecordStep

    # kazde utworzenie klienta tworzy kolejnego, wiec kolejka zdarzen przekracza limit
    blueprint.workflows = [
        Workflow(
            id="loop",
            name="Petla",
            trigger=WorkflowTrigger(event="record.created", entity="customer"),
            steps=[
                CreateRecordStep(type="create_record", entity="customer", values={"name": "Loop"})
            ],
        )
    ]
    apply_schema(engine, blueprint)
    admin = TestClient(
        create_app(
            RuntimeConfig(
                blueprint,
                engine,
                principal_dependency=lambda: RuntimePrincipal("admin", "u-admin"),
                migrate_on_startup=False,
            )
        )
    )

    response = admin.post("/api/runtime/customer", json={"name": "Start"})

    assert response.status_code == 201
    assert response.json()["name"] == "Start"
    assert admin.get("/api/runtime/customer/1").status_code == 200


def test_workflow_dispatch_reports_event_limit_in_result(blueprint, engine):
    from core.blueprint import CreateRecordStep

    blueprint.workflows = [
        Workflow(
            id="loop",
            name="Petla",
            trigger=WorkflowTrigger(event="record.created", entity="customer"),
            steps=[
                CreateRecordStep(type="create_record", entity="customer", values={"name": "Loop"})
            ],
        )
    ]
    apply_schema(engine, blueprint)
    admin = RuntimePrincipal(role="admin", user_id="u-admin")
    created = RecordStore(blueprint, engine).create("customer", {"name": "Start"}, admin)

    result = WorkflowExecutor(blueprint, engine).dispatch(
        "record.created", "customer", created, admin
    )

    assert result[-1]["status"] == "failed"
    assert "limit zdarzeń" in result[-1]["error"]


def test_workflow_validation_rejects_missing_trigger_field(blueprint):
    from core.blueprint import SetVariableStep
    from core.validation import errors, validate

    blueprint.workflows = [
        Workflow(
            id="bad_reference",
            name="Niepoprawne odwołanie",
            trigger=WorkflowTrigger(event="record.created", entity="customer"),
            steps=[
                SetVariableStep(
                    type="set_variable",
                    name="copy",
                    value={"ref": "trigger.record.does_not_exist"},
                )
            ],
        )
    ]
    assert any(
        "nie istnieje w encji wyzwalacza" in item.message for item in errors(validate(blueprint))
    )


def test_workflow_validation_rejects_excessive_nested_steps(blueprint):
    from core.blueprint import BranchStep, SetVariableStep
    from core.validation import errors, validate

    nested = SetVariableStep(type="set_variable", name="done", value=True)
    for _ in range(10):
        nested = BranchStep(
            type="branch",
            condition=WorkflowCondition(ref="trigger.event", operator="is_set"),
            then_steps=[nested],
        )
    blueprint.workflows = [
        Workflow(
            id="deep_flow",
            name="Zagnieżdżony workflow",
            trigger=WorkflowTrigger(event="manual"),
            steps=[nested],
        )
    ]

    assert any("przekracza limit 8" in item.message for item in errors(validate(blueprint)))


def test_query_loop_and_try_catch_steps_are_bounded_and_executable(blueprint, engine):
    from core.blueprint import ForEachStep, QueryRecordsStep, SetVariableStep, TryCatchStep

    blueprint.workflows = [
        Workflow(
            id="query_loop",
            name="Lista klientów",
            trigger=WorkflowTrigger(event="manual"),
            steps=[
                QueryRecordsStep(type="query_records", entity="customer", variable="customers"),
                ForEachStep(
                    type="for_each",
                    items={"ref": "variables.customers"},
                    item_variable="customer",
                    steps=[
                        SetVariableStep(
                            type="set_variable",
                            name="last_name",
                            value={"ref": "variables.customer.name"},
                        )
                    ],
                ),
                TryCatchStep(
                    type="try_catch",
                    error_variable="failure",
                    try_steps=[{"type": "integration_call", "integration": "not_configured"}],
                    catch_steps=[
                        SetVariableStep(
                            type="set_variable",
                            name="caught",
                            value={"ref": "variables.failure"},
                        )
                    ],
                ),
            ],
        )
    ]
    apply_schema(engine, blueprint)
    principal = RuntimePrincipal(role="admin", user_id="u-admin")
    RecordStore(blueprint, engine).create("customer", {"name": "Ala"}, principal)

    result = WorkflowExecutor(blueprint, engine).dispatch(
        "manual", None, None, principal, workflow_id="query_loop"
    )

    assert result[0]["status"] == "success"
    assert any(step["type"] == "for_each" and step["count"] == 1 for step in result[0]["steps"])
    assert any(step["type"] == "try_catch" for step in result[0]["steps"])


def test_registered_integration_receives_payload_without_blueprint_url(blueprint, engine):
    from core.blueprint import IntegrationCallStep

    received = []

    def notify(payload, principal):
        received.append((payload, principal.role))
        return {"accepted": True}

    blueprint.workflows = [
        Workflow(
            id="notify_admin",
            name="Powiadom administratora",
            trigger=WorkflowTrigger(event="manual"),
            steps=[
                IntegrationCallStep(
                    type="integration_call",
                    integration="notify_admin",
                    payload={"message": "Test"},
                    result_variable="delivery",
                )
            ],
        )
    ]
    apply_schema(engine, blueprint)
    principal = RuntimePrincipal(role="admin", user_id="u-admin")
    result = WorkflowExecutor(blueprint, engine, integrations={"notify_admin": notify}).dispatch(
        "manual", None, None, principal, workflow_id="notify_admin"
    )

    assert result[0]["status"] == "success"
    assert received == [({"message": "Test"}, "admin")]


def test_pinned_integration_action_uses_exact_host_executor_key(blueprint, engine):
    from core.blueprint import IntegrationCallStep
    from core.integrations import IntegrationManifest, IntegrationRegistry

    manifest = IntegrationManifest.model_validate({
        "manifest_version": 1,
        "id": "example.mail",
        "version": "1.2.0",
        "name": "Test mail",
        "category": "communication",
        "type": "email",
        "compatibility": {"min_version": "0.2.0"},
        "actions": [{"id": "send_message", "name": "Send message"}],
    })
    registry = IntegrationRegistry(manifests=[manifest])
    manifest_sha256 = registry.fingerprint(manifest)

    received = []

    def send_message(payload, principal):
        received.append((payload, principal.user_id))
        return {"accepted": True}

    blueprint.workflows = [
        Workflow(
            id="send_mail",
            name="Wyślij wiadomość",
            trigger=WorkflowTrigger(event="manual"),
            steps=[
                IntegrationCallStep(
                    type="integration_call",
                    integration="example.mail",
                    integration_version="1.2.0",
                    integration_sha256=manifest_sha256,
                    action="send_message",
                    payload={"recipient": "test@example.invalid"},
                    result_variable="delivery",
                )
            ],
        )
    ]
    apply_schema(engine, blueprint)
    principal = RuntimePrincipal(role="admin", user_id="u-admin")
    executor = WorkflowExecutor(
        blueprint,
        engine,
        integration_actions={
            "example.mail@1.2.0:send_message": send_message,
        },
        integration_registry=registry,
    )

    result = executor.dispatch("manual", None, None, principal, workflow_id="send_mail")

    assert result[0]["status"] == "success"
    assert received == [({"recipient": "test@example.invalid"}, "u-admin")]
    integration_trace = next(
        step for step in result[0]["steps"] if step["type"] == "integration_call"
    )
    assert integration_trace["version"] == "1.2.0"
    assert integration_trace["action"] == "send_message"


def test_pinned_integration_action_fails_closed_on_manifest_hash_mismatch(blueprint, engine):
    from core.blueprint import IntegrationCallStep
    from core.integrations import IntegrationManifest, IntegrationRegistry

    manifest = IntegrationManifest.model_validate({
        "manifest_version": 1,
        "id": "example.mail",
        "version": "1.2.0",
        "name": "Test mail",
        "category": "communication",
        "type": "email",
        "compatibility": {"min_version": "0.2.0"},
        "actions": [{"id": "send_message", "name": "Send message"}],
    })
    registry = IntegrationRegistry(manifests=[manifest])
    called = []
    blueprint.workflows = [Workflow(
        id="send_mail",
        name="Wyślij wiadomość",
        trigger=WorkflowTrigger(event="manual"),
        steps=[IntegrationCallStep(
            type="integration_call",
            integration="example.mail",
            integration_version="1.2.0",
            integration_sha256="a" * 64,
            action="send_message",
        )],
    )]
    apply_schema(engine, blueprint)
    executor = WorkflowExecutor(
        blueprint,
        engine,
        integration_actions={
            "example.mail@1.2.0:send_message": lambda *_args: called.append(True),
        },
        integration_registry=registry,
    )

    result = executor.dispatch(
        "manual", None, None, RuntimePrincipal(role="admin", user_id="u-admin"),
        workflow_id="send_mail",
    )

    assert result[0]["status"] == "failed"
    assert called == []
    assert "skrót przypiętego manifestu" in result[0]["error"].lower()


def test_scheduled_workflow_claims_due_run_and_records_log(blueprint, engine):
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import update

    from core.blueprint import SetVariableStep
    from runtime.workflows import _workflow_schedules

    blueprint.workflows = [
        Workflow(
            id="hourly_check",
            name="Kontrola cykliczna",
            trigger=WorkflowTrigger(event="scheduled", interval_seconds=60),
            run_as_role="reader",
            steps=[SetVariableStep(type="set_variable", name="checked", value=True)],
        )
    ]
    apply_schema(engine, blueprint)
    executor = WorkflowExecutor(blueprint, engine)
    now = datetime.now(UTC)
    overdue = now - timedelta(seconds=5 * 60 + 1)
    with engine.begin() as connection:
        connection.execute(
            update(_workflow_schedules).values(next_run_at=overdue)
        )

    results = executor.run_due_schedules(now=now)

    assert results[0]["workflow_id"] == "hourly_check"
    assert len(executor.queue.list_jobs()) == 1
    assert executor.list_runs() == []
    execution = executor.run_next_job(now=now)
    assert execution["status"] == "completed"
    assert execution["runs"][0]["workflow_id"] == "hourly_check"
    assert execution["runs"][0]["status"] == "success"
    assert executor.run_due_schedules(now=now) == []


def test_daily_schedule_coalesces_missed_local_runs_across_daylight_saving(blueprint, engine):
    from datetime import UTC, date, datetime, time
    from zoneinfo import ZoneInfo

    from sqlalchemy import select, update

    from core.blueprint import SetVariableStep
    from runtime.workflows import (
        _daily_instant,
        _workflow_schedules,
    )

    blueprint.workflows = [
        Workflow(
            id="daily_check",
            name="Codzienna kontrola",
            trigger=WorkflowTrigger(
                event="scheduled",
                daily_time="09:30",
                timezone="Europe/Warsaw",
            ),
            run_as_role="reader",
            steps=[SetVariableStep(type="set_variable", name="checked", value=True)],
        )
    ]
    apply_schema(engine, blueprint)
    executor = WorkflowExecutor(blueprint, engine)

    # 09:30 CET on March 27 becomes 09:30 CEST on March 30. Missed days
    # are coalesced into one queue job at the latest valid wall-clock time.
    due = datetime(2026, 3, 27, 8, 30, tzinfo=UTC)
    now = datetime(2026, 3, 30, 7, 30, tzinfo=UTC)
    with engine.begin() as connection:
        connection.execute(update(_workflow_schedules).values(next_run_at=due))

    scheduled = executor.run_due_schedules(now=now)

    assert len(scheduled) == 1
    assert scheduled[0]["workflow_id"] == "daily_check"
    assert len(executor.queue.list_jobs()) == 1
    with engine.connect() as connection:
        row = connection.execute(
            select(_workflow_schedules.c.next_run_at).where(
                _workflow_schedules.c.workflow_id == "daily_check"
            )
        ).scalar_one()
    normalized_row = row.replace(tzinfo=UTC) if row.tzinfo is None else row.astimezone(UTC)
    assert normalized_row == datetime(2026, 3, 31, 7, 30, tzinfo=UTC)
    assert executor.run_due_schedules(now=now) == []
    assert len(executor.queue.list_jobs()) == 1

    assert _daily_instant(date(2026, 3, 29), time(2, 30), ZoneInfo("Europe/Warsaw")) is None
    repeated = _daily_instant(date(2026, 10, 25), time(2, 30), ZoneInfo("Europe/Warsaw"))
    assert repeated == datetime(2026, 10, 25, 0, 30, tzinfo=UTC)


def test_workflow_scheduler_migrates_existing_schedule_table(tmp_path):
    from sqlalchemy import create_engine

    from runtime.workflows import ensure_workflow_log_table

    engine = create_engine(f"sqlite:///{tmp_path / 'old-runtime.db'}", future=True)
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "CREATE TABLE business_studio_workflow_schedules ("
                "workflow_id VARCHAR(63) PRIMARY KEY, "
                "interval_seconds INTEGER NOT NULL, "
                "next_run_at DATETIME NOT NULL)"
            )

        ensure_workflow_log_table(engine)

        columns = {column["name"] for column in inspect(engine).get_columns(
            "business_studio_workflow_schedules"
        )}
        assert {"daily_time", "timezone"} <= columns
    finally:
        engine.dispose()


def test_workflow_queue_reclaims_expired_lease_and_rejects_old_worker(blueprint, engine):
    from datetime import UTC, datetime, timedelta

    apply_schema(engine, blueprint)
    executor = WorkflowExecutor(blueprint, engine)
    start = datetime(2026, 1, 1, tzinfo=UTC)
    with engine.begin() as connection:
        executor.queue.enqueue(
            connection,
            event="record.created",
            entity="customer",
            record={"name": "Synthetic"},
            role="admin",
            user_id="u-1",
            workflow_ids=["customer_created"],
            blueprint_fingerprint=executor.fingerprint,
            now=start,
        )

    first = executor.queue.claim(worker_id="worker-a", now=start)
    assert first["attempts"] == 1
    second = executor.queue.claim(
        worker_id="worker-b",
        now=start + timedelta(seconds=executor.queue.lease_seconds + 1),
    )

    assert second["id"] == first["id"]
    assert second["attempts"] == 2
    assert second["lease_owner"] == "worker-b"
    assert not executor.queue.heartbeat(first["id"], "worker-a", now=start)
    assert not executor.queue.complete(first["id"], "worker-a", now=start)


def test_workflow_queue_retries_with_backoff_then_moves_to_dead_letter(blueprint, engine):
    from datetime import UTC, datetime, timedelta

    apply_schema(engine, blueprint)
    executor = WorkflowExecutor(blueprint, engine)
    executor.queue.max_attempts = 2
    start = datetime(2026, 1, 1, tzinfo=UTC)
    with engine.begin() as connection:
        executor.queue.enqueue(
            connection,
            event="record.created",
            entity="customer",
            record={"name": "Synthetic"},
            role="admin",
            user_id="u-1",
            workflow_ids=["customer_created"],
            blueprint_fingerprint=executor.fingerprint,
            now=start,
        )

    first = executor.queue.claim(worker_id="worker-a", now=start)
    assert executor.queue.fail_or_retry(
        first, "worker-a", "temporary", retryable=True, now=start, jitter=1.0
    ) == "pending"
    assert executor.queue.claim(
        worker_id="worker-b", now=start + timedelta(seconds=4)
    ) is None
    second = executor.queue.claim(
        worker_id="worker-b", now=start + timedelta(seconds=5)
    )
    assert second["attempts"] == 2
    assert executor.queue.fail_or_retry(
        second, "worker-b", "still failing", retryable=True,
        now=start + timedelta(seconds=5), jitter=1.0
    ) == "failed"
    job = executor.queue.list_jobs()[0]
    assert job["status"] == "failed"
    assert job["dead_lettered_at"] is not None
    assert "record" not in job


def test_workflow_queue_dead_letters_expired_job_after_last_lease(blueprint, engine):
    from datetime import UTC, datetime, timedelta

    apply_schema(engine, blueprint)
    executor = WorkflowExecutor(blueprint, engine)
    executor.queue.max_attempts = 1
    start = datetime(2026, 1, 1, tzinfo=UTC)
    with engine.begin() as connection:
        executor.queue.enqueue(
            connection,
            event="record.created",
            entity="customer",
            record={"name": "Synthetic"},
            role="admin",
            user_id="u-1",
            workflow_ids=["customer_created"],
            blueprint_fingerprint=executor.fingerprint,
            now=start,
        )

    claimed = executor.queue.claim(worker_id="worker-a", now=start)
    assert claimed["attempts"] == 1
    assert executor.queue.claim(
        worker_id="worker-b", now=start + timedelta(seconds=121)
    ) is None
    job = executor.queue.list_jobs()[0]
    assert job["status"] == "failed"
    assert job["attempts"] == 1
    assert job["dead_lettered_at"] is not None
    assert "utracił dzierżawę" in job["last_error"]


def test_workflow_queue_scrubs_completed_payload_and_prunes_terminal_rows(blueprint, engine):
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import select

    from runtime.workflow_queue import _jobs

    apply_schema(engine, blueprint)
    executor = WorkflowExecutor(blueprint, engine)
    queue = executor.queue
    start = datetime(2026, 1, 1, tzinfo=UTC)
    old_ids = []
    for index in range(3):
        with engine.begin() as connection:
            old_ids.append(
                queue.enqueue(
                    connection,
                    event="record.created",
                    entity="customer",
                    record={"name": f"Synthetic {index}"},
                    role="admin",
                    user_id=f"u-{index}",
                    workflow_ids=["customer_created"],
                    blueprint_fingerprint=executor.fingerprint,
                    now=start + timedelta(minutes=index),
                )
            )
        job = queue.claim(worker_id="worker-a", now=start + timedelta(minutes=index))
        assert job is not None
        assert queue.complete(
            job["id"], "worker-a", now=start + timedelta(minutes=index, seconds=1)
        )

    with engine.begin() as connection:
        queue.enqueue(
            connection,
            event="record.created",
            entity="customer",
            record={"name": "Still pending"},
            role="admin",
            user_id="u-pending",
            workflow_ids=["customer_created"],
            blueprint_fingerprint=executor.fingerprint,
            now=start + timedelta(days=100),
        )
        payload = connection.execute(
            select(_jobs.c.record, _jobs.c.trigger_params, _jobs.c.principal_user_id).where(
                _jobs.c.id == old_ids[0]
            )
        ).one()
    assert payload == (None, "{}", None)

    assert queue.prune_terminal_jobs(now=start + timedelta(days=40)) == 3
    assert [job["status"] for job in queue.list_jobs()] == ["pending"]

    recent_ids = []
    current = start + timedelta(days=40)
    for index in range(3):
        with engine.begin() as connection:
            recent_ids.append(
                queue.enqueue(
                    connection,
                    event="record.created",
                    entity="customer",
                    record={"name": f"Recent {index}"},
                    role="admin",
                    user_id=f"recent-{index}",
                    workflow_ids=["customer_created"],
                    blueprint_fingerprint=executor.fingerprint,
                    now=current + timedelta(minutes=index),
                )
            )
        job = queue.claim(worker_id="worker-a", now=current + timedelta(minutes=index))
        assert job is not None
        assert queue.complete(
            job["id"],
            "worker-a",
            now=current + timedelta(minutes=index, seconds=1),
        )

    assert queue.prune_terminal_jobs(now=current + timedelta(minutes=5), max_rows=1) == 2
    remaining = queue.list_jobs()
    assert sum(job["status"] == "completed" for job in remaining) == 1
    assert sum(job["status"] == "pending" for job in remaining) == 1


def test_workflow_worker_persists_nested_record_events(blueprint, engine):
    from core.blueprint import CreateRecordStep, SetVariableStep, WorkflowValueReference

    blueprint.workflows = [
        Workflow(
            id="customer_created",
            name="Utwórz zadanie",
            trigger=WorkflowTrigger(event="record.created", entity="customer"),
            steps=[
                CreateRecordStep(
                    type="create_record",
                    entity="task",
                    values={
                        "title": "Kontakt",
                        "customer_id": WorkflowValueReference(ref="trigger.record.id"),
                    },
                )
            ],
        ),
        Workflow(
            id="task_created",
            name="Zadanie utworzone",
            trigger=WorkflowTrigger(event="record.created", entity="task"),
            steps=[SetVariableStep(type="set_variable", name="seen", value=True)],
        ),
    ]
    apply_schema(engine, blueprint)
    executor = WorkflowExecutor(blueprint, engine)
    principal = RuntimePrincipal(role="admin", user_id="u-1")
    customer = executor.records.create("customer", {"name": "Synthetic"}, principal)
    first = executor.run_next_job()

    assert first["status"] == "completed"
    jobs = executor.queue.list_jobs()
    assert [job["status"] for job in jobs] == ["pending", "completed"]
    assert jobs[0]["event"] == "record.created"
    assert jobs[0]["entity"] == "task"
    assert executor.records.list("task", principal, Scope.ALL)[0]["customer_id"] == customer["id"]

    second = executor.run_next_job()
    assert second["status"] == "completed"
    assert executor.queue.list_jobs()[0]["status"] == "completed"


def test_record_workflow_effect_is_idempotent_and_outbox_is_atomic(blueprint, engine):
    from core.blueprint import SetVariableStep

    blueprint.workflows = [
        Workflow(
            id="customer_created",
            name="Klient utworzony",
            trigger=WorkflowTrigger(event="record.created", entity="customer"),
            steps=[SetVariableStep(type="set_variable", name="seen", value=True)],
        )
    ]
    apply_schema(engine, blueprint)
    executor = WorkflowExecutor(blueprint, engine)
    principal = RuntimePrincipal(role="admin", user_id="u-1")
    first = executor.records.create(
        "customer", {"name": "Synthetic"}, principal, idempotency_key="job-1:flow:1"
    )
    replay = executor.records.create(
        "customer", {"name": "Synthetic"}, principal, idempotency_key="job-1:flow:1"
    )

    assert first["id"] == replay["id"]
    jobs = executor.queue.list_jobs()
    assert len(jobs) == 1
    assert jobs[0]["event"] == "record.created"


def test_oversized_workflow_outbox_rolls_back_record_and_audit(blueprint, engine):
    from core.blueprint import EntityField
    from runtime.workflow_queue import MAX_JOB_PAYLOAD_BYTES, WorkflowQueueError

    # long_text has a 10 000-character default, so the payload needs many fields of
    # 4-byte characters (30 x 40 000 bytes) to exceed the outbox limit.
    note_fields = [f"notes_{index}" for index in range(30)]
    blueprint.entity("customer").fields.extend(
        EntityField(name=name, label=name, type=FieldType.LONG_TEXT) for name in note_fields
    )
    blueprint.workflows = [
        Workflow(
            id="customer_created",
            name="Klient utworzony",
            trigger=WorkflowTrigger(event="record.created", entity="customer"),
            steps=[{"type": "set_variable", "name": "seen", "value": True}],
        )
    ]
    apply_schema(engine, blueprint)
    executor = WorkflowExecutor(blueprint, engine)
    principal = RuntimePrincipal(role="admin", user_id="u-1")

    with pytest.raises(WorkflowQueueError):
        executor.records.create(
            "customer",
            {"name": "Synthetic", **{name: "\U0001F600" * 10_000 for name in note_fields}},
            principal,
        )
    assert len(note_fields) * 10_000 * 4 > MAX_JOB_PAYLOAD_BYTES

    assert executor.records.list("customer", principal, Scope.ALL) == []
    assert executor.queue.list_jobs() == []


def test_workflow_job_retries_transient_provider_with_stable_idempotency_key(blueprint, engine):
    from datetime import UTC, datetime, timedelta

    from core.blueprint import IntegrationCallStep

    calls = []

    def provider(payload, principal, *, idempotency_key, timeout_seconds):
        calls.append((idempotency_key, timeout_seconds))
        if len(calls) == 1:
            raise TimeoutError("provider timeout")
        return {"accepted": True}

    # The synthetic provider deduplicates by key, so an unknown outcome may be retried.
    provider.workflow_retry_safe = True

    blueprint.workflows = [
        Workflow(
            id="customer_created",
            name="Powiadomienie klienta",
            trigger=WorkflowTrigger(event="record.created", entity="customer"),
            steps=[
                IntegrationCallStep(
                    type="integration_call",
                    integration="notify",
                    payload={"name": "synthetic"},
                )
            ],
        )
    ]
    apply_schema(engine, blueprint)
    executor = WorkflowExecutor(blueprint, engine, integrations={"notify": provider})
    start = datetime(2026, 1, 1, tzinfo=UTC)
    with engine.begin() as connection:
        executor.queue.enqueue(
            connection,
            event="record.created",
            entity="customer",
            record={"name": "Synthetic"},
            role="admin",
            user_id="u-1",
            workflow_ids=["customer_created"],
            blueprint_fingerprint=executor.fingerprint,
            now=start,
        )

    first = executor.run_next_job(now=start)
    assert first["status"] == "pending"
    pending = executor.queue.list_jobs()[0]
    assert pending["status"] == "pending"
    available_at = pending["available_at"]
    if available_at.tzinfo is None:
        available_at = available_at.replace(tzinfo=UTC)
    assert available_at <= start + timedelta(seconds=10)
    second = executor.run_next_job(now=start + timedelta(seconds=10))

    assert second["status"] == "completed"
    assert calls[0][0] == calls[1][0]
    assert calls[0][0].startswith(f"workflow-job:{second['job_id']}:customer_created:")
    assert 0 < calls[0][1] <= 300
    assert 0 < calls[1][1] <= 300


def test_durable_workflow_cycle_stops_at_event_chain_limit(blueprint, engine, monkeypatch):
    import runtime.workflows as workflow_module
    from core.blueprint import CreateRecordStep

    monkeypatch.setattr(workflow_module, "MAX_JOB_EVENT_DEPTH", 2)
    blueprint.workflows = [
        Workflow(
            id="create_cycle",
            name="Test pętli tworzenia",
            trigger=WorkflowTrigger(event="record.created", entity="customer"),
            steps=[
                CreateRecordStep(
                    type="create_record", entity="customer", values={"name": "Loop"}
                )
            ],
        )
    ]
    apply_schema(engine, blueprint)
    executor = WorkflowExecutor(blueprint, engine)
    principal = RuntimePrincipal("admin", "u-admin")
    executor.records.create("customer", {"name": "Initial"}, principal)

    results = [executor.run_next_job() for _ in range(3)]

    assert [item["status"] for item in results] == ["completed", "completed", "failed"]
    jobs = {job["event_depth"]: job for job in executor.queue.list_jobs(limit=10)}
    assert set(jobs) == {0, 1, 2}
    assert "limit 2 zdarzeń" in jobs[2]["last_error"]
    records = executor.records.list("customer", principal, Scope.ALL)
    assert len(records) == 3


def test_runtime_crud_dispatches_matching_workflow(blueprint, engine):
    blueprint.workflows = [
        Workflow(
            id="customer_created",
            name="Klient utworzony",
            trigger=WorkflowTrigger(event="record.created", entity="customer"),
            steps=[{"type": "set_variable", "name": "seen", "value": True}],
        )
    ]
    apply_schema(engine, blueprint)
    executor = WorkflowExecutor(blueprint, engine)
    client = TestClient(
        create_app(
            RuntimeConfig(
                blueprint,
                engine,
                principal_dependency=lambda: RuntimePrincipal("admin", "u-admin"),
                migrate_on_startup=False,
            )
        )
    )

    created = client.post("/api/runtime/customer", json={"name": "Ola"})

    assert created.status_code == 201
    assert client.get("/api/runtime/workflows/runs").json() == []
    jobs = client.get("/api/runtime/workflows/jobs").json()
    assert len(jobs["items"]) == 1
    assert jobs["items"][0]["status"] == "pending"
    assert "record" not in jobs["items"][0]
    assert executor.run_next_job()["status"] == "completed"
    runs = client.get("/api/runtime/workflows/runs").json()
    assert runs[0]["workflow_id"] == "customer_created"
    assert runs[0]["event"] == "record.created"
    assert runs[0]["detail"]["job_id"] == jobs["items"][0]["id"]


def test_admin_workflow_job_list_uses_filtered_keyset_pagination(blueprint, engine):
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import update

    from runtime.workflow_queue import _jobs
    from runtime.workflows import WorkflowExecutor

    apply_schema(engine, blueprint)
    executor = WorkflowExecutor(blueprint, engine)
    job_ids = []
    with engine.begin() as connection:
        for index in range(4):
            job_ids.append(
                executor.queue.enqueue(
                    connection,
                    event="record.created",
                    entity="customer",
                    record={"id": index + 1, "private": "payload-must-not-leak"},
                    role="admin",
                    user_id="u-admin",
                    workflow_ids=["customer_created"],
                    blueprint_fingerprint=executor.fingerprint,
                )
            )
        start = datetime(2026, 1, 1, tzinfo=UTC)
        statuses = ("pending", "running", "completed", "failed")
        for index, (job_id, job_status) in enumerate(zip(job_ids, statuses, strict=True)):
            connection.execute(
                update(_jobs)
                .where(_jobs.c.id == job_id)
                .values(status=job_status, created_at=start + timedelta(days=index))
            )

    client = TestClient(
        create_app(
            RuntimeConfig(
                blueprint,
                engine,
                principal_dependency=lambda: RuntimePrincipal("admin", "u-admin"),
                migrate_on_startup=False,
            )
        )
    )
    first = client.get("/api/runtime/workflows/jobs?limit=2")
    assert first.status_code == 200
    assert first.headers["Cache-Control"] == "no-store"
    first_page = first.json()
    assert [item["id"] for item in first_page["items"]] == job_ids[-2:][::-1]
    assert first_page["next_cursor"]
    assert all(
        "record" not in item and "trigger_params" not in item for item in first_page["items"]
    )
    assert "payload-must-not-leak" not in first.text

    second = client.get(
        "/api/runtime/workflows/jobs?limit=2&cursor=" + first_page["next_cursor"]
    )
    assert second.status_code == 200
    second_page = second.json()
    assert [item["id"] for item in second_page["items"]] == job_ids[:2][::-1]
    assert second_page["next_cursor"] is None

    filtered = client.get(
        "/api/runtime/workflows/jobs?status=failed"
        "&created_after=2026-01-04T00%3A00%3A00Z"
        "&created_before=2026-01-04T00%3A00%3A00Z"
    )
    assert filtered.status_code == 200
    assert [item["id"] for item in filtered.json()["items"]] == [job_ids[-1]]

    assert client.get("/api/runtime/workflows/jobs?cursor=not-a-cursor").status_code == 422
    assert client.get("/api/runtime/workflows/jobs?status=unknown").status_code == 422
    assert client.get("/api/runtime/workflows/jobs?limit=101").status_code == 422
    assert client.get(
        "/api/runtime/workflows/jobs?created_after=2026-01-02T00%3A00%3A00"
    ).status_code == 422
    assert client.get(
        "/api/runtime/workflows/jobs?created_after=2026-01-03T00%3A00%3A00Z"
        "&created_before=2026-01-02T00%3A00%3A00Z"
    ).status_code == 422

    reader_client = TestClient(
        create_app(
            RuntimeConfig(
                blueprint,
                engine,
                principal_dependency=lambda: RuntimePrincipal("reader", "u-reader"),
                migrate_on_startup=False,
            )
        )
    )
    assert reader_client.get("/api/runtime/workflows/jobs").status_code == 403


def test_admin_can_retry_failed_workflow_job_for_current_blueprint(blueprint, engine):
    from runtime.workflows import WorkflowExecutor

    apply_schema(engine, blueprint)
    executor = WorkflowExecutor(blueprint, engine)
    with engine.begin() as connection:
        job_id = executor.queue.enqueue(
            connection,
            event="record.created",
            entity="customer",
            record={"id": 1, "name": "Ola"},
            role="admin",
            user_id="u-admin",
            workflow_ids=["customer_created"],
            blueprint_fingerprint=executor.fingerprint,
        )
    claimed = executor.queue.claim(worker_id="worker-a")
    assert claimed is not None
    assert executor.queue.fail_or_retry(
        claimed, "worker-a", "trwale nieudane", retryable=False
    ) == "failed"

    client = TestClient(
        create_app(
            RuntimeConfig(
                blueprint,
                engine,
                principal_dependency=lambda: RuntimePrincipal("admin", "u-admin"),
                migrate_on_startup=False,
            )
        )
    )
    response = client.post(f"/api/runtime/workflows/jobs/{job_id}/retry")

    assert response.status_code == 200
    assert response.json() == {"job_id": job_id, "status": "pending"}
    retried = executor.queue.list_jobs()[0]
    assert retried["status"] == "pending"
    assert retried["attempts"] == 0
    assert retried["last_error"] is None
    assert retried["dead_lettered_at"] is None
    assert client.post(f"/api/runtime/workflows/jobs/{job_id}/retry").status_code == 409


def test_admin_workflow_job_list_redacts_common_secret_formats(blueprint, engine):
    from runtime.workflows import WorkflowExecutor

    apply_schema(engine, blueprint)
    executor = WorkflowExecutor(blueprint, engine)
    with engine.begin() as connection:
        job_id = executor.queue.enqueue(
            connection,
            event="record.created",
            entity="customer",
            record={"id": 1, "name": "Ola"},
            role="admin",
            user_id="u-admin",
            workflow_ids=["customer_created"],
            blueprint_fingerprint=executor.fingerprint,
        )
    claimed = executor.queue.claim(worker_id="worker-a")
    assert claimed is not None and claimed["id"] == job_id
    sensitive_error = (
        'Authorization: Bearer bearer-secret password="pass-secret" '
        "api_key=key-secret token=plain-token sk-live-test-secret-value "
        "https://user:uri-secret@example.test/path?token=query-secret"
    )
    assert executor.queue.fail_or_retry(
        claimed, "worker-a", sensitive_error, retryable=False
    ) == "failed"
    client = TestClient(
        create_app(
            RuntimeConfig(
                blueprint,
                engine,
                principal_dependency=lambda: RuntimePrincipal("admin", "u-admin"),
                migrate_on_startup=False,
            )
        )
    )

    response = client.get("/api/runtime/workflows/jobs")

    assert response.status_code == 200
    assert response.json()["items"][0]["last_error"] == (
        "Authorization: [ukryto] password=[ukryto] api_key=[ukryto] "
        "token=[ukryto] [ukryto] "
        "https://[ukryto]@example.test/path?token=[ukryto]"
    )
    for secret in (
        "bearer-secret",
        "pass-secret",
        "key-secret",
        "plain-token",
        "sk-live-test-secret-value",
        "uri-secret",
        "query-secret",
    ):
        assert secret not in response.text


def test_non_admin_cannot_retry_workflow_jobs(blueprint, engine):
    from runtime.workflows import WorkflowExecutor

    apply_schema(engine, blueprint)
    executor = WorkflowExecutor(blueprint, engine)
    with engine.begin() as connection:
        job_id = executor.queue.enqueue(
            connection,
            event="record.created",
            entity="customer",
            record={"id": 1, "name": "Ola"},
            role="admin",
            user_id="u-admin",
            workflow_ids=["customer_created"],
            blueprint_fingerprint=executor.fingerprint,
        )
    claimed = executor.queue.claim(worker_id="worker-a")
    assert claimed is not None
    executor.queue.fail_or_retry(claimed, "worker-a", "błąd", retryable=False)
    client = TestClient(
        create_app(
            RuntimeConfig(
                blueprint,
                engine,
                principal_dependency=lambda: RuntimePrincipal("reader", "u-reader"),
                migrate_on_startup=False,
            )
        )
    )

    response = client.post(f"/api/runtime/workflows/jobs/{job_id}/retry")

    assert response.status_code == 403
    assert executor.queue.list_jobs()[0]["status"] == "failed"


def test_admin_cannot_retry_workflow_job_from_another_blueprint(blueprint, engine):
    apply_schema(engine, blueprint)
    executor = WorkflowExecutor(blueprint, engine)
    with engine.begin() as connection:
        job_id = executor.queue.enqueue(
            connection,
            event="record.created",
            entity="customer",
            record={"id": 1, "name": "Ola"},
            role="admin",
            user_id="u-admin",
            workflow_ids=["customer_created"],
            blueprint_fingerprint="0" * 64,
        )
    claimed = executor.queue.claim(worker_id="worker-a")
    assert claimed is not None
    executor.queue.fail_or_retry(claimed, "worker-a", "błąd", retryable=False)
    client = TestClient(
        create_app(
            RuntimeConfig(
                blueprint,
                engine,
                principal_dependency=lambda: RuntimePrincipal("admin", "u-admin"),
                migrate_on_startup=False,
            )
        )
    )

    response = client.post(f"/api/runtime/workflows/jobs/{job_id}/retry")

    assert response.status_code == 409
    assert executor.queue.list_jobs()[0]["status"] == "failed"


def test_scheduled_runtime_starts_and_stops_poller(blueprint, engine):
    blueprint.workflows = [
        Workflow(
            id="poller_check",
            name="Sprawdzenie workera",
            trigger=WorkflowTrigger(event="scheduled", interval_seconds=60),
            run_as_role="reader",
            steps=[{"type": "set_variable", "name": "ok", "value": True}],
        )
    ]
    app = create_app(RuntimeConfig(blueprint, engine))

    with TestClient(app) as client:
        assert client.get("/healthz").status_code == 200
        task = app.state.workflow_scheduler
        assert not task.done()

    assert task.cancelled()


def _relation_client(blueprint, engine, principal):
    config = RuntimeConfig(
        blueprint,
        engine,
        principal_dependency=lambda: principal,
        migrate_on_startup=False,
    )
    return TestClient(create_app(config))


def _grant_customer_read(blueprint, scope):
    owner_role = next(role for role in blueprint.roles if role.name == "owner")
    owner_role.permissions.append(Permission(entity="customer", actions=[Action.READ], scope=scope))


def test_relation_without_read_access_to_target_gives_same_response(blueprint, engine):
    apply_schema(engine, blueprint)
    admin = RuntimePrincipal(role="admin", user_id="u-admin")
    owner = RuntimePrincipal(role="owner", user_id="u-1")
    foreign = RecordStore(blueprint, engine).create("customer", {"name": "Cudzy"}, admin)
    client = _relation_client(blueprint, engine, owner)

    missing = client.post("/api/runtime/task", json={"title": "A", "customer_id": 999})
    existing = client.post("/api/runtime/task", json={"title": "B", "customer_id": foreign["id"]})

    assert missing.status_code == existing.status_code == 422
    assert missing.json() == existing.json()
    assert client.get("/api/runtime/task").json() == []


def test_own_scope_relation_target_must_belong_to_user(blueprint, engine):
    _grant_customer_read(blueprint, Scope.OWN)
    apply_schema(engine, blueprint)
    admin = RuntimePrincipal(role="admin", user_id="u-admin")
    owner = RuntimePrincipal(role="owner", user_id="u-1")
    store = RecordStore(blueprint, engine)
    foreign = store.create("customer", {"name": "Cudzy"}, admin)
    mine = store.create("customer", {"name": "Mój"}, owner)
    client = _relation_client(blueprint, engine, owner)

    created = client.post("/api/runtime/task", json={"title": "A", "customer_id": mine["id"]})
    assert created.status_code == 201
    assert created.json()["customer_id"] == mine["id"]
    assert client.post("/api/runtime/task", json={"title": "Bez relacji"}).status_code == 201

    foreign_response = client.post(
        "/api/runtime/task", json={"title": "B", "customer_id": foreign["id"]}
    )
    missing_response = client.post("/api/runtime/task", json={"title": "C", "customer_id": 999})
    assert foreign_response.status_code == missing_response.status_code == 422
    assert foreign_response.json() == missing_response.json()
    assert len(client.get("/api/runtime/task").json()) == 2


def test_own_scope_relation_update_rejects_foreign_and_missing_target_alike(blueprint, engine):
    _grant_customer_read(blueprint, Scope.OWN)
    apply_schema(engine, blueprint)
    admin = RuntimePrincipal(role="admin", user_id="u-admin")
    owner = RuntimePrincipal(role="owner", user_id="u-1")
    store = RecordStore(blueprint, engine)
    foreign = store.create("customer", {"name": "Cudzy"}, admin)
    mine = store.create("customer", {"name": "Mój"}, owner)
    client = _relation_client(blueprint, engine, owner)
    task_id = client.post(
        "/api/runtime/task", json={"title": "A", "customer_id": mine["id"]}
    ).json()["id"]
    url = f"/api/runtime/task/{task_id}"

    foreign_response = client.patch(url, json={"customer_id": foreign["id"]})
    missing_response = client.patch(url, json={"customer_id": 999})
    assert foreign_response.status_code == missing_response.status_code == 422
    assert foreign_response.json() == missing_response.json()
    assert client.get(url).json()["customer_id"] == mine["id"]

    assert client.patch(url, json={"title": "Nowy tytuł"}).status_code == 200
    assert client.patch(url, json={"customer_id": mine["id"]}).status_code == 200
    assert client.patch(url, json={"customer_id": None}).json()["customer_id"] is None


def test_admin_can_link_any_existing_record_but_not_missing_one(blueprint, engine):
    apply_schema(engine, blueprint)
    admin = RuntimePrincipal(role="admin", user_id="u-admin")
    owner = RuntimePrincipal(role="owner", user_id="u-1")
    other = RecordStore(blueprint, engine).create("customer", {"name": "Klient"}, owner)
    client = _relation_client(blueprint, engine, admin)

    linked = client.post("/api/runtime/task", json={"title": "A", "customer_id": other["id"]})
    missing = client.post("/api/runtime/task", json={"title": "B", "customer_id": 999})

    assert linked.status_code == 201
    assert linked.json()["customer_id"] == other["id"]
    assert missing.status_code == 422


def test_runtime_history_pages_only_the_latest_record_with_a_reused_id(blueprint, engine):
    apply_schema(engine, blueprint)
    store = RecordStore(blueprint, engine)
    previous_owner = RuntimePrincipal("owner", "previous-owner")
    current_owner = RuntimePrincipal("owner", "current-owner")
    admin = RuntimePrincipal("admin", "test-admin")

    previous_id = store.create("task", {"title": "Poprzednie zadanie"}, previous_owner)["id"]
    store.delete("task", previous_id, previous_owner, Scope.OWN)
    current_id = store.create("task", {"title": "Nowe zadanie"}, current_owner)["id"]
    store.update("task", current_id, {"title": "Zmiana nowego zadania"}, current_owner, Scope.OWN)

    if current_id != previous_id:
        # PostgreSQL uses a sequence. Seed older audit entries with the reused ID.
        with engine.begin() as connection:
            connection.execute(
                RECORD_AUDIT_TABLE.update()
                .where(RECORD_AUDIT_TABLE.c.record_id == previous_id)
                .values(record_id=current_id)
            )

    url = f"/api/runtime/task/{current_id}/history"
    client = _relation_client(blueprint, engine, admin)
    for offset, expected in enumerate((["updated"], ["created"], [])):
        page = client.get(url, params={"limit": 1, "offset": offset})
        assert page.status_code == 200, page.text
        assert page.headers["X-Total-Count"] == "2"
        assert [entry["event"] for entry in page.json()] == expected

    current = _relation_client(blueprint, engine, current_owner).get(url)
    assert current.headers["X-Total-Count"] == "2"
    previous = _relation_client(blueprint, engine, previous_owner).get(url)
    assert previous.headers["X-Total-Count"] == "0"
    assert previous.json() == []
    with engine.connect() as connection:
        rows = connection.execute(
            select(RECORD_AUDIT_TABLE.c.event)
            .where(RECORD_AUDIT_TABLE.c.record_id == current_id)
            .order_by(RECORD_AUDIT_TABLE.c.id)
        ).scalars().all()
    assert rows == ["created", "deleted", "created", "updated"]


def test_runtime_history_preserves_events_without_an_audited_create(blueprint, engine):
    apply_schema(engine, blueprint)
    store = RecordStore(blueprint, engine)
    owner = RuntimePrincipal("owner", "legacy-owner")
    record_id = store.create("task", {"title": "Starsze zadanie"}, owner)["id"]
    with engine.begin() as connection:
        connection.execute(
            RECORD_AUDIT_TABLE.delete().where(
                RECORD_AUDIT_TABLE.c.record_id == record_id,
                RECORD_AUDIT_TABLE.c.event == "created",
            )
        )
    store.update("task", record_id, {"title": "Zmienione starsze zadanie"}, owner, Scope.OWN)
    store.delete("task", record_id, owner, Scope.OWN)

    client = _relation_client(blueprint, engine, owner)
    response = client.get(f"/api/runtime/task/{record_id}/history")
    assert response.status_code == 200, response.text
    assert response.headers["X-Total-Count"] == "2"
    assert [entry["event"] for entry in response.json()] == ["deleted", "updated"]


def test_runtime_history_tracks_crud_and_is_available_after_delete(blueprint, engine):
    apply_schema(engine, blueprint)
    owner = RuntimePrincipal(role="owner", user_id="u-1")
    client = _relation_client(blueprint, engine, owner)

    created = client.post("/api/runtime/task", json={"title": "Pierwotne"})
    updated = client.patch(
        f"/api/runtime/task/{created.json()['id']}", json={"title": "Zmienione"}
    )
    deleted = client.delete(f"/api/runtime/task/{created.json()['id']}")
    history = client.get(f"/api/runtime/task/{created.json()['id']}/history")

    assert created.status_code == 201
    assert updated.status_code == 200
    assert deleted.status_code == 204
    assert history.status_code == 200
    assert history.headers["X-Total-Count"] == "3"
    entries = history.json()
    assert [entry["event"] for entry in entries] == ["deleted", "updated", "created"]
    assert all(entry["actor_user_id"] == "u-1" for entry in entries)
    assert all("record_owner_id" not in entry for entry in entries)
    assert entries[1]["changed_fields"] == ["title"]
    assert entries[1]["before_values"] == {"title": "Pierwotne"}
    assert entries[1]["after_values"] == {"title": "Zmienione"}


def test_runtime_history_own_scope_does_not_expose_another_owner(blueprint, engine):
    apply_schema(engine, blueprint)
    admin = RuntimePrincipal(role="admin", user_id="u-admin")
    store = RecordStore(blueprint, engine)
    foreign = store.create("task", {"title": "Prywatne"}, admin)
    client = _relation_client(
        blueprint, engine, RuntimePrincipal(role="owner", user_id="u-1")
    )

    response = client.get(f"/api/runtime/task/{foreign['id']}/history")

    assert response.status_code == 200
    assert response.json() == []
    assert response.headers["X-Total-Count"] == "0"

    forbidden = _relation_client(
        blueprint, engine, RuntimePrincipal(role="reader", user_id="u-reader")
    ).get(f"/api/runtime/task/{foreign['id']}/history")
    assert forbidden.status_code == 403


def test_record_timeline_merges_sources_with_bounded_cursor(blueprint, engine, monkeypatch):
    blueprint.entity("task").display_field = "title"
    apply_schema(engine, blueprint)
    admin = RuntimePrincipal("admin", "test-operator")
    store = RecordStore(blueprint, engine)
    contact_id = store.create("customer", {"name": "Kontakt"}, admin)["id"]
    first = store.create("task", {"title": "Telefon", "customer_id": contact_id}, admin)
    second = store.create("task", {"title": "Spotkanie", "customer_id": contact_id}, admin)
    store.update("customer", contact_id, {"email": "nowy@example.test"}, admin, Scope.ALL)
    # Give three events the same time so the test cannot pass on timestamp order alone.
    tied = datetime(2020, 1, 2, tzinfo=UTC)
    audit = RECORD_AUDIT_TABLE
    with engine.begin() as connection:
        connection.execute(update(store.metadata.tables["task"]).values(created_at=tied))
        connection.execute(
            update(audit).where(audit.c.entity_name == "customer").values(
                occurred_at=datetime(2020, 1, 1, tzinfo=UTC)
            )
        )
        connection.execute(update(audit).where(audit.c.event == "updated").values(occurred_at=tied))

    client = _relation_client(blueprint, engine, admin)
    url = f"/api/runtime/customer/{contact_id}/timeline"
    params = {"related_entity": "task", "relation_field": "customer_id", "limit": 2}
    response = client.get(url, params=params)
    assert response.status_code == 200, response.text
    page = response.json()
    assert page["entries"] == [
        {
            "id": record["id"],
            "source": "related",
            "label": record["title"],
            "event": None,
            "occurred_at": tied.isoformat(),
        }
        for record in (second, first)
    ]

    store.update("customer", contact_id, {"name": "Późniejszy wpis"}, admin, Scope.ALL)
    following = client.get(url, params={**params, "cursor": page["next_cursor"]}).json()
    assert [entry["event"] for entry in following["entries"]] == ["updated", "created"]
    assert all(
        set(entry) == {"id", "source", "event", "occurred_at", "label"}
        and entry["label"] is None
        and entry["source"] == "history"
        for entry in following["entries"]
    )
    assert following["next_cursor"] is None
    assert client.get(url, params={**params, "cursor": "broken"}).status_code == 422
    assert client.get(url, params={**params, "relation_field": "title"}).status_code == 422
    assert client.get(url, params={**params, "limit": 101}).status_code == 422

    monkeypatch.setattr("runtime.record_timeline.TIMELINE_WINDOW", 3)
    last = client.get(url, params={**params, "cursor": page["next_cursor"]}).json()
    assert last == {"entries": [], "next_cursor": None}


def test_record_timeline_respects_both_read_scopes_and_contact_deletion(blueprint, engine):
    _grant_customer_read(blueprint, Scope.OWN)
    task = blueprint.entity("task")
    task.display_field = "title"
    relation = next(field for field in task.fields if field.name == "customer_id")
    relation.on_delete = OnDelete.SET_NULL
    apply_schema(engine, blueprint)
    store = RecordStore(blueprint, engine)
    owner = RuntimePrincipal("owner", "u-1")
    other = RuntimePrincipal("owner", "u-2")
    operator = RuntimePrincipal("admin", "u-1")
    other_operator = RuntimePrincipal("admin", "u-2")
    contact = store.create("customer", {"name": "Mój kontakt"}, owner)["id"]
    foreign = store.create("customer", {"name": "Cudzy kontakt"}, other)["id"]
    my_activity = store.create("task", {"title": "Mój telefon", "customer_id": contact}, owner)
    store.create("task", {"title": "Cudza aktywność", "customer_id": contact}, other_operator)
    store.create("task", {"title": "Telefon do innego kontaktu", "customer_id": foreign}, operator)

    client = _relation_client(blueprint, engine, owner)
    url = f"/api/runtime/customer/{contact}/timeline"
    params = {"related_entity": "task", "relation_field": "customer_id"}
    response = client.get(url, params=params)
    assert response.status_code == 200, response.text
    assert [entry["label"] for entry in response.json()["entries"]] == ["Mój telefon", None]
    assert client.get(f"/api/runtime/customer/{foreign}/timeline", params=params).json() == {
        "entries": [], "next_cursor": None,
    }

    for denied_entity in ("customer", "task"):
        override = RuntimePermissionOverride("entity", denied_entity, "read", "deny")
        denied = RuntimePrincipal("owner", "u-1", permission_overrides=(override,))
        denied_client = _relation_client(blueprint, engine, denied)
        assert denied_client.get(url, params=params).status_code == 403

    store.delete("customer", contact, operator, Scope.ALL)
    assert store.get("task", my_activity["id"], owner, Scope.OWN)["customer_id"] is None
    assert [entry["event"] for entry in client.get(url, params=params).json()["entries"]] == [
        "deleted", "created",
    ]
    assert _relation_client(blueprint, engine, other).get(url, params=params).json() == {
        "entries": [], "next_cursor": None,
    }


def test_record_timeline_starts_at_the_latest_creation_for_a_reused_id(blueprint, engine):
    apply_schema(engine, blueprint)
    admin = RuntimePrincipal("admin", "test-operator")
    store = RecordStore(blueprint, engine)
    removed = store.create("customer", {"name": "Usunięty kontakt"}, admin)["id"]
    store.delete("customer", removed, admin, Scope.ALL)
    current = store.create("customer", {"name": "Nowy kontakt"}, admin)["id"]
    if current != removed:
        # PostgreSQL uses a sequence. Seed imported history for the same ID there.
        with engine.begin() as connection:
            connection.execute(
                update(RECORD_AUDIT_TABLE)
                .where(RECORD_AUDIT_TABLE.c.record_id == removed)
                .values(record_id=current)
            )

    client = _relation_client(blueprint, engine, admin)
    response = client.get(
        f"/api/runtime/customer/{current}/timeline",
        params={"related_entity": "task", "relation_field": "customer_id"},
    )
    assert response.status_code == 200, response.text
    assert [entry["event"] for entry in response.json()["entries"]] == ["created"]


def test_workflow_record_changes_are_audited(blueprint, engine):
    from core.blueprint import CreateRecordStep

    blueprint.workflows = [
        Workflow(
            id="create_task_for_audit",
            name="Utwórz zadanie",
            trigger=WorkflowTrigger(event="manual"),
            steps=[
                CreateRecordStep(
                    type="create_record", entity="task", values={"title": "Z workflow"}
                )
            ],
        )
    ]
    apply_schema(engine, blueprint)
    admin = RuntimePrincipal(role="admin", user_id="u-admin")

    WorkflowExecutor(blueprint, engine).dispatch(
        "manual", None, None, admin, workflow_id="create_task_for_audit"
    )
    history, total = RecordStore(blueprint, engine).history(
        "task", 1, admin, Scope.ALL
    )

    assert total == 1
    assert history[0]["event"] == "created"
    assert history[0]["actor_user_id"] == "u-admin"


def test_record_and_audit_event_roll_back_together(blueprint, engine, monkeypatch):
    apply_schema(engine, blueprint)
    store = RecordStore(blueprint, engine)

    def fail_audit(*_args, **_kwargs):
        raise RuntimeError("synthetic audit storage failure")

    monkeypatch.setattr(store, "_write_audit", fail_audit)
    with pytest.raises(RuntimeError, match="synthetic audit storage failure"):
        store.create("customer", {"name": "Nie zapisuj"}, RuntimePrincipal("admin", "u-1"))

    with engine.connect() as connection:
        records = connection.execute(select(store.metadata.tables["customer"])).all()
        audit = connection.execute(select(RECORD_AUDIT_TABLE)).all()
    assert records == []
    assert audit == []


def test_large_record_audit_marks_omitted_snapshot_explicitly(engine):
    blueprint = Blueprint(
        meta=BlueprintMeta(name="Duże pole"),
        entities=[
            Entity(
                name="note",
                label="Notatka",
                fields=[
                    EntityField(name="body", label="Treść", type=FieldType.LONG_TEXT),
                    EntityField(name="appendix", label="Załącznik", type=FieldType.LONG_TEXT),
                ],
            )
        ],
        roles=[Role(name="admin", label="Administrator", admin=True)],
    )
    apply_schema(engine, blueprint)
    store = RecordStore(blueprint, engine)

    # Two long_text fields at the 10 000-character default, 4 bytes per character,
    # exceed the 64 KiB audit snapshot limit.
    store.create(
        "note",
        {"body": "\U0001F600" * 10_000, "appendix": "\U0001F600" * 10_000},
        RuntimePrincipal("admin", "u-1"),
    )
    history, total = store.history("note", 1, RuntimePrincipal("admin", "u-1"), Scope.ALL)

    assert total == 1
    assert sorted(history[0]["changed_fields"]) == ["appendix", "body"]
    assert history[0]["before_values"] is None
    assert history[0]["after_values"] is None
    assert history[0]["snapshot_complete"] is False


def test_workflow_create_cannot_link_unreadable_relation_target(blueprint, engine):
    from core.blueprint import CreateRecordStep

    _grant_customer_read(blueprint, Scope.OWN)
    blueprint.workflows = [
        Workflow(
            id="create_task_with_foreign_customer",
            name="Zadanie z cudzym klientem",
            trigger=WorkflowTrigger(event="manual"),
            steps=[
                CreateRecordStep(
                    type="create_record",
                    entity="task",
                    values={"title": "Zadanie", "customer_id": 1},
                )
            ],
        )
    ]
    apply_schema(engine, blueprint)
    admin = RuntimePrincipal(role="admin", user_id="u-admin")
    owner = RuntimePrincipal(role="owner", user_id="u-1")
    RecordStore(blueprint, engine).create("customer", {"name": "Cudzy"}, admin)

    result = WorkflowExecutor(blueprint, engine).dispatch(
        "manual", None, None, owner, workflow_id="create_task_with_foreign_customer"
    )

    assert result[0]["status"] == "failed"
    assert "nie istnieje lub jest niedostępny" in result[0]["error"]
    assert RecordStore(blueprint, engine).list("task", owner, Scope.OWN) == []


def test_workflow_update_cannot_link_unreadable_relation_target(blueprint, engine):
    from core.blueprint import UpdateRecordStep

    _grant_customer_read(blueprint, Scope.OWN)
    blueprint.workflows = [
        Workflow(
            id="update_task_with_foreign_customer",
            name="Zmień klienta zadania",
            trigger=WorkflowTrigger(event="manual"),
            steps=[
                UpdateRecordStep(
                    type="update_record",
                    entity="task",
                    record_id=1,
                    values={"customer_id": 2},
                )
            ],
        )
    ]
    apply_schema(engine, blueprint)
    admin = RuntimePrincipal(role="admin", user_id="u-admin")
    owner = RuntimePrincipal(role="owner", user_id="u-1")
    store = RecordStore(blueprint, engine)
    own_customer = store.create("customer", {"name": "Mój"}, owner)
    task = store.create("task", {"title": "Zadanie", "customer_id": own_customer["id"]}, owner)
    foreign_customer = store.create("customer", {"name": "Cudzy"}, admin)
    assert (task["id"], foreign_customer["id"]) == (1, 2)

    result = WorkflowExecutor(blueprint, engine).dispatch(
        "manual", None, None, owner, workflow_id="update_task_with_foreign_customer"
    )

    assert result[0]["status"] == "failed"
    assert "nie istnieje lub jest niedostępny" in result[0]["error"]
    assert store.get("task", task["id"], owner, Scope.OWN)["customer_id"] == own_customer["id"]


def test_daily_report_schedule_stores_permission_scoped_snapshot(blueprint, engine, monkeypatch):
    from datetime import datetime, timedelta

    async def idle_scheduler(*_args, **_kwargs):
        await asyncio.Event().wait()

    # This route test shares a StaticPool SQLite connection across TestClient threads.
    # Keep the application poller idle; durable schedule execution is tested below.
    monkeypatch.setattr("studio.app._workflow_scheduler_loop", idle_scheduler)

    scheduled_blueprint = blueprint.model_copy(deep=True)
    customer_entity = scheduled_blueprint.entity("customer")
    assert customer_entity is not None
    customer_entity.fields.append(EntityField(name="amount", label="Kwota", type=FieldType.DECIMAL))
    owner_role = next(role for role in scheduled_blueprint.roles if role.name == "owner")
    owner_role.pages = ["dashboard"]
    owner_role.permissions.append(
        Permission(
            entity="customer",
            actions=[Action.READ, Action.CREATE],
            scope=Scope.OWN,
        )
    )
    scheduled_blueprint.pages = [
        Page(
            id="dashboard",
            title="Raporty",
            path="/",
            root=ViewNode(
                id="root",
                type="container",
                children=[
                    ViewNode(
                        id="customer-report",
                        type="report",
                        props={
                            "title": "Klienci",
                            "entity": "customer",
                            "group_by": "name",
                            "value_field": "amount",
                            "aggregate": "sum",
                            "show_total": True,
                        },
                    )
                ],
            ),
        )
    ]
    apply_schema(engine, scheduled_blueprint)
    store = RecordStore(scheduled_blueprint, engine)
    owner = RuntimePrincipal(role="owner", user_id="u-1")
    other_owner = RuntimePrincipal(role="owner", user_id="u-2")
    formula_like_name = '=HYPERLINK("https://example.invalid","link")'
    store.create("customer", {"name": formula_like_name, "amount": "12.5000"}, owner)
    store.create("customer", {"name": "Klient innej osoby", "amount": "90.0000"}, other_owner)
    active = {"principal": owner}
    config = RuntimeConfig(
        blueprint=scheduled_blueprint,
        engine=engine,
        principal_dependency=lambda: active["principal"],
        migrate_on_startup=False,
    )

    with TestClient(create_app(config, serve_builder_ui=False)) as client:
        created = client.post(
            "/api/runtime/reports/schedules",
            json={
                "report_id": "customer-report",
                "page_id": "dashboard",
                "daily_time": "09:00",
                "timezone": "Europe/Warsaw",
            },
        )
        assert created.status_code == 201
        schedule = created.json()
        assert schedule["report_id"] == "customer-report"
        assert schedule["enabled"] is True
        assert len(client.get("/api/runtime/reports/schedules").json()) == 1

        active["principal"] = other_owner
        assert client.get(
            f"/api/runtime/reports/schedules/{schedule['id']}/runs"
        ).status_code == 404
        assert client.get(
            f"/api/runtime/reports/schedules/{schedule['id']}/runs/999999/export"
        ).status_code == 404

    manager = ReportScheduleManager(scheduled_blueprint, engine)
    due = datetime.fromisoformat(schedule["next_run_at"]) + timedelta(seconds=1)
    enqueued = manager.enqueue_due(now=due)
    assert len(enqueued) == 1, (
        f"due={due!r}, schedule={manager.get(schedule['id'])!r}, "
        f"history={manager.history(schedule['id'])!r}"
    )
    assert manager.enqueue_due(now=due) == []
    assert manager.run_next(now=due + timedelta(seconds=1)) == {
        "run_id": enqueued[0],
        "status": "completed",
    }
    history = manager.history(schedule["id"])
    assert len(history) == 1
    assert history[0]["status"] == "completed"
    assert history[0]["result"]["groups"] == [{"key": formula_like_name, "value": "12.5000"}]
    assert history[0]["result"]["total"] == "12.5000"
    assert history[0]["result"]["group_label"] == "Nazwa"
    assert history[0]["result"]["series_label"] is None
    assert history[0]["result"]["aggregate_label"] == "Suma"

    # Export must use only the completed snapshot, even after the underlying data changes.
    store.create("customer", {"name": "Dodany po migawce", "amount": "90.0000"}, owner)
    active["principal"] = owner
    with TestClient(create_app(config, serve_builder_ui=False)) as client:
        response = client.get(
            f"/api/runtime/reports/schedules/{schedule['id']}/runs/{enqueued[0]}/export"
        )
        assert response.status_code == 200
        assert response.headers["content-type"].startswith(
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        assert response.headers["cache-control"] == "no-store"
        assert client.get(
            f"/api/runtime/reports/schedules/{schedule['id']}/runs/999999/export"
        ).status_code == 404

    workbook = load_workbook(io.BytesIO(response.content), read_only=False, data_only=False)
    sheet = workbook.active
    assert sheet["A1"].value == "Klienci"
    assert sheet["A2"].value == "Wygenerowano"
    assert sheet["B2"].value == history[0]["result"]["generated_at"]
    assert sheet["A3"].value == "Nazwa"
    assert sheet["B3"].value == "Suma"
    assert sheet["A4"].value == formula_like_name
    assert sheet["A4"].data_type == "s"
    assert sheet["B4"].value == "12.5000"
    assert sheet["B4"].data_type == "s"
    assert sheet["A5"].value == "Ogółem"
    assert sheet["B5"].value == "12.5000"
    assert sheet["B5"].data_type == "s"
    assert sheet.max_row == 5
    workbook.close()

    with engine.begin() as connection:
        connection.execute(
            text("UPDATE business_studio_report_runs SET result = :result WHERE id = :run_id"),
            {"result": json.dumps({"groups": ["malformed"]}), "run_id": enqueued[0]},
        )
    with TestClient(create_app(config, serve_builder_ui=False)) as client:
        assert client.get(
            f"/api/runtime/reports/schedules/{schedule['id']}/runs/{enqueued[0]}/export"
        ).status_code == 409

    with engine.begin() as connection:
        connection.execute(
            text("UPDATE business_studio_report_runs SET result = :result WHERE id = :run_id"),
            {"result": "{invalid json", "run_id": enqueued[0]},
        )
    with TestClient(create_app(config, serve_builder_ui=False)) as client:
        assert client.get(
            f"/api/runtime/reports/schedules/{schedule['id']}/runs/{enqueued[0]}/export"
        ).status_code == 409


def test_daily_report_schedule_pins_global_enum_filter(blueprint, engine, monkeypatch):
    from datetime import datetime, timedelta

    async def idle_scheduler(*_args, **_kwargs):
        await asyncio.Event().wait()

    monkeypatch.setattr("studio.app._workflow_scheduler_loop", idle_scheduler)

    scheduled_blueprint = blueprint.model_copy(deep=True)
    customer_entity = scheduled_blueprint.entity("customer")
    assert customer_entity is not None
    customer_entity.fields.append(
        EntityField(
            name="status",
            label="Status",
            type=FieldType.ENUM,
            options=["active", "inactive"],
        )
    )
    owner_role = next(role for role in scheduled_blueprint.roles if role.name == "owner")
    owner_role.pages = ["dashboard"]
    owner_role.permissions.append(
        Permission(
            entity="customer",
            actions=[Action.READ, Action.CREATE],
            scope=Scope.OWN,
        )
    )
    scheduled_blueprint.pages = [
        Page(
            id="dashboard",
            title="Raporty",
            path="/",
            root=ViewNode(
                id="root",
                type="container",
                children=[
                    ViewNode(
                        id="customer-report",
                        type="report",
                        props={
                            "title": "Klienci według statusu",
                            "entity": "customer",
                            "group_by": "status",
                            "aggregate": "count",
                            "show_total": True,
                            "global_filter_id": "customer-status-filter",
                        },
                        children=[],
                    ),
                    ViewNode(
                        id="customer-status-filter",
                        type="global_select_filter",
                        props={"entity": "customer", "field": "status", "label": "Status"},
                        children=[],
                    ),
                ],
            ),
        )
    ]
    apply_schema(engine, scheduled_blueprint)
    store = RecordStore(scheduled_blueprint, engine)
    owner = RuntimePrincipal(role="owner", user_id="u-1")
    another_owner = RuntimePrincipal(role="owner", user_id="u-2")
    store.create("customer", {"name": "Aktywny", "status": "active"}, owner)
    store.create("customer", {"name": "Nieaktywny", "status": "inactive"}, owner)
    store.create("customer", {"name": "Cudzy aktywny", "status": "active"}, another_owner)
    config = RuntimeConfig(
        blueprint=scheduled_blueprint,
        engine=engine,
        principal_dependency=lambda: owner,
        migrate_on_startup=False,
    )
    schedule_payload = {
        "report_id": "customer-report",
        "page_id": "dashboard",
        "daily_time": "09:00",
        "timezone": "Europe/Warsaw",
    }

    with TestClient(create_app(config, serve_builder_ui=False)) as client:
        invalid = client.post(
            "/api/runtime/reports/schedules",
            json={**schedule_payload, "global_select_value": "unknown"},
        )
        assert invalid.status_code == 422
        created = client.post(
            "/api/runtime/reports/schedules",
            json={**schedule_payload, "global_select_value": "active"},
        )
        assert created.status_code == 201
        schedule = created.json()
        assert schedule["global_select_filter_value"] == "active"
        assert client.get("/api/runtime/reports/schedules").json()[0][
            "global_select_filter_value"
        ] == "active"

    manager = ReportScheduleManager(scheduled_blueprint, engine)
    pinned_config = json.loads(manager.get(schedule["id"])["report_config"])
    assert pinned_config["global_select_filter"] == {
        "id": "customer-status-filter",
        "entity": "customer",
        "field": "status",
        "options": ["active", "inactive"],
    }
    due = datetime.fromisoformat(schedule["next_run_at"]) + timedelta(seconds=1)
    enqueued = manager.enqueue_due(now=due)
    assert len(enqueued) == 1
    assert manager.run_next(now=due + timedelta(seconds=1)) == {
        "run_id": enqueued[0],
        "status": "completed",
    }
    result = manager.history(schedule["id"])[0]["result"]
    assert result["groups"] == [{"key": "active", "value": 1}]
    assert result["total"] == 1


def test_daily_report_schedule_pins_global_yes_no_filter(blueprint, engine, monkeypatch):
    from datetime import datetime, timedelta

    async def idle_scheduler(*_args, **_kwargs):
        await asyncio.Event().wait()

    monkeypatch.setattr("studio.app._workflow_scheduler_loop", idle_scheduler)

    scheduled_blueprint = blueprint.model_copy(deep=True)
    customer_entity = scheduled_blueprint.entity("customer")
    assert customer_entity is not None
    customer_entity.fields.append(
        EntityField(name="vip", label="VIP", type=FieldType.BOOLEAN)
    )
    scheduled_blueprint.pages = [
        Page(
            id="dashboard",
            title="Raporty",
            path="/",
            root=ViewNode(
                id="root",
                type="container",
                children=[
                    ViewNode(
                        id="customer-report",
                        type="report",
                        props={
                            "title": "Klienci VIP",
                            "entity": "customer",
                            "group_by": "name",
                            "aggregate": "count",
                            "show_total": True,
                            "global_filter_id": "customer-vip-filter",
                        },
                        children=[],
                    ),
                    ViewNode(
                        id="customer-vip-filter",
                        type="global_select_filter",
                        props={"entity": "customer", "field": "vip", "label": "VIP"},
                        children=[],
                    ),
                ],
            ),
        )
    ]
    apply_schema(engine, scheduled_blueprint)
    store = RecordStore(scheduled_blueprint, engine)
    admin = RuntimePrincipal(role="admin", user_id="u-admin")
    store.create("customer", {"name": "Alfa", "vip": True}, admin)
    store.create("customer", {"name": "Beta", "vip": False}, admin)
    store.create("customer", {"name": "Gamma", "vip": True}, admin)
    config = RuntimeConfig(
        blueprint=scheduled_blueprint,
        engine=engine,
        principal_dependency=lambda: admin,
        migrate_on_startup=False,
    )
    schedule_payload = {
        "report_id": "customer-report",
        "page_id": "dashboard",
        "daily_time": "09:00",
        "timezone": "Europe/Warsaw",
    }

    with TestClient(create_app(config, serve_builder_ui=False)) as client:
        for invalid_value in ("yes", "True", "1"):
            invalid = client.post(
                "/api/runtime/reports/schedules",
                json={**schedule_payload, "global_select_value": invalid_value},
            )
            assert invalid.status_code == 422, invalid_value
        created = client.post(
            "/api/runtime/reports/schedules",
            json={**schedule_payload, "global_select_value": "true"},
        )
        assert created.status_code == 201
        schedule = created.json()
        assert schedule["global_select_filter_value"] == "true"

    manager = ReportScheduleManager(scheduled_blueprint, engine)
    pinned_config = json.loads(manager.get(schedule["id"])["report_config"])
    assert pinned_config["global_select_filter"] == {
        "id": "customer-vip-filter",
        "entity": "customer",
        "field": "vip",
        "kind": "boolean",
    }
    due = datetime.fromisoformat(schedule["next_run_at"]) + timedelta(seconds=1)
    enqueued = manager.enqueue_due(now=due)
    assert len(enqueued) == 1
    assert manager.run_next(now=due + timedelta(seconds=1))["status"] == "completed"
    result = manager.history(schedule["id"])[0]["result"]
    assert result["groups"] == [{"key": "Alfa", "value": 1}, {"key": "Gamma", "value": 1}]
    assert result["total"] == 2


def test_daily_report_schedule_pins_permission_scoped_global_relation_filter(
    blueprint, engine, monkeypatch
):
    from datetime import datetime, timedelta

    async def idle_scheduler(*_args, **_kwargs):
        await asyncio.Event().wait()

    monkeypatch.setattr("studio.app._workflow_scheduler_loop", idle_scheduler)

    scheduled_blueprint = blueprint.model_copy(deep=True)
    owner_role = next(role for role in scheduled_blueprint.roles if role.name == "owner")
    owner_role.pages = ["dashboard"]
    customer_permission = Permission(
        entity="customer",
        actions=[Action.READ, Action.CREATE],
        scope=Scope.OWN,
    )
    owner_role.permissions.append(customer_permission)
    scheduled_blueprint.pages = [
        Page(
            id="dashboard",
            title="Raporty",
            path="/",
            root=ViewNode(
                id="root",
                type="container",
                children=[
                    ViewNode(
                        id="task-report",
                        type="report",
                        props={
                            "title": "Zadania według statusu",
                            "entity": "task",
                            "group_by": "status",
                            "aggregate": "count",
                            "show_total": True,
                            "global_filter_id": "task-customer-filter",
                        },
                        children=[],
                    ),
                    ViewNode(
                        id="task-customer-filter",
                        type="global_select_filter",
                        props={
                            "entity": "task",
                            "field": "customer_id",
                            "label": "Klient",
                        },
                        children=[],
                    ),
                ],
            ),
        )
    ]
    apply_schema(engine, scheduled_blueprint)
    store = RecordStore(scheduled_blueprint, engine)
    owner = RuntimePrincipal(role="owner", user_id="u-1")
    another_owner = RuntimePrincipal(role="owner", user_id="u-2")
    first_customer = store.create("customer", {"name": "Pierwszy"}, owner)
    second_customer = store.create("customer", {"name": "Drugi"}, owner)
    inaccessible_customer = store.create("customer", {"name": "Cudzy"}, another_owner)
    store.create(
        "task",
        {"title": "Pierwsze zadanie", "status": "open", "customer_id": first_customer["id"]},
        owner,
    )
    store.create(
        "task",
        {"title": "Drugie zadanie", "status": "done", "customer_id": second_customer["id"]},
        owner,
    )
    active = {"principal": owner}
    config = RuntimeConfig(
        blueprint=scheduled_blueprint,
        engine=engine,
        principal_dependency=lambda: active["principal"],
        migrate_on_startup=False,
    )
    schedule_payload = {
        "report_id": "task-report",
        "page_id": "dashboard",
        "daily_time": "09:00",
        "timezone": "Europe/Warsaw",
    }

    with TestClient(create_app(config, serve_builder_ui=False)) as client:
        for invalid_value in ("01", "9007199254740992", str(inaccessible_customer["id"]), "999999"):
            invalid = client.post(
                "/api/runtime/reports/schedules",
                json={**schedule_payload, "global_select_value": invalid_value},
            )
            assert invalid.status_code == 422

    customer_permission.actions = [Action.CREATE]
    with TestClient(create_app(config, serve_builder_ui=False)) as client:
        denied = client.post(
            "/api/runtime/reports/schedules",
            json={**schedule_payload, "global_select_value": str(first_customer["id"])},
        )
        assert denied.status_code == 403

    customer_permission.actions = [Action.READ, Action.CREATE]
    with TestClient(create_app(config, serve_builder_ui=False)) as client:
        created = client.post(
            "/api/runtime/reports/schedules",
            json={**schedule_payload, "global_select_value": str(first_customer["id"])},
        )
        assert created.status_code == 201
        schedule = created.json()
        assert schedule["global_select_filter_value"] == str(first_customer["id"])

    manager = ReportScheduleManager(scheduled_blueprint, engine)
    pinned_config = json.loads(manager.get(schedule["id"])["report_config"])
    assert pinned_config["global_select_filter"] == {
        "id": "task-customer-filter",
        "entity": "task",
        "field": "customer_id",
        "kind": "relation",
        "target_entity": "customer",
        "target_display_field": "name",
    }
    due = datetime.fromisoformat(schedule["next_run_at"]) + timedelta(seconds=1)
    enqueued = manager.enqueue_due(now=due)
    assert len(enqueued) == 1
    assert manager.run_next(now=due + timedelta(seconds=1)) == {
        "run_id": enqueued[0],
        "status": "completed",
    }
    result = manager.history(schedule["id"])[0]["result"]
    assert result["groups"] == [{"key": "open", "value": 1}]
    assert result["total"] == 1


def test_daily_report_schedule_requires_read_access_and_stable_owner_identity(
    blueprint, engine
):
    scheduled_blueprint = blueprint.model_copy(deep=True)
    owner_role = next(role for role in scheduled_blueprint.roles if role.name == "owner")
    owner_role.pages = ["dashboard"]
    scheduled_blueprint.pages = [
        Page(
            id="dashboard",
            title="Raporty",
            path="/",
            root=ViewNode(
                id="root",
                type="container",
                children=[
                    ViewNode(
                        id="customer-report",
                        type="report",
                        props={"entity": "customer", "group_by": "name"},
                    )
                ],
            ),
        )
    ]
    apply_schema(engine, scheduled_blueprint)
    active = {"principal": RuntimePrincipal(role="owner", user_id="u-1")}
    config = RuntimeConfig(
        blueprint=scheduled_blueprint,
        engine=engine,
        principal_dependency=lambda: active["principal"],
        migrate_on_startup=False,
    )
    payload = {
        "report_id": "customer-report",
        "page_id": "dashboard",
        "daily_time": "09:00",
        "timezone": "UTC",
    }
    with TestClient(create_app(config, serve_builder_ui=False)) as client:
        assert client.post("/api/runtime/reports/schedules", json=payload).status_code == 403
        active["principal"] = RuntimePrincipal(role="owner", user_id=None)
        assert client.post("/api/runtime/reports/schedules", json=payload).status_code == 403

    active["principal"] = RuntimePrincipal(role="owner", user_id="u-1")
    owner_role.permissions.append(
        Permission(entity="customer", actions=[Action.READ], scope=Scope.OWN)
    )
    report = scheduled_blueprint.pages[0].root.children[0]
    scheduled_blueprint.entity("customer").fields.append(
        EntityField(name="created_on", label="Utworzono", type=FieldType.DATE)
    )
    scheduled_blueprint.pages[0].root.children.append(
        ViewNode(id="report-date-filter", type="date_filter")
    )
    report.props["global_date_field"] = "created_on"
    with TestClient(create_app(config, serve_builder_ui=False)) as client:
        assert client.post(
            "/api/runtime/reports/schedules",
            json={**payload, "timezone": "Not/A-Timezone"},
        ).status_code == 422
        assert client.post("/api/runtime/reports/schedules", json=payload).status_code == 422


def test_scheduled_report_fails_closed_when_its_blueprint_query_changes(blueprint, engine):
    from datetime import UTC, datetime, timedelta

    scheduled_blueprint = blueprint.model_copy(deep=True)
    scheduled_blueprint.pages = [
        Page(
            id="dashboard",
            title="Raporty",
            path="/",
            root=ViewNode(
                id="root",
                type="container",
                children=[
                    ViewNode(
                        id="customer-report",
                        type="report",
                        props={
                            "title": "Klienci",
                            "entity": "customer",
                            "group_by": "name",
                            "aggregate": "count",
                        },
                    )
                ],
            ),
        )
    ]
    apply_schema(engine, scheduled_blueprint)
    manager = ReportScheduleManager(scheduled_blueprint, engine)
    principal = RuntimePrincipal(role="admin", user_id="u-admin")
    report_config = {
        "title": "Klienci",
        "entity": "customer",
        "group_by": "name",
        "aggregate": "count",
    }
    created_at = datetime(2026, 1, 1, 8, tzinfo=UTC)
    schedule = manager.create(
        report_id="customer-report",
        page_id="dashboard",
        report_config=report_config,
        principal=principal,
        daily_time="09:00",
        timezone="UTC",
        now=created_at,
    )
    due = schedule["next_run_at"] + timedelta(seconds=1)
    enqueued = manager.enqueue_due(now=due)
    assert len(enqueued) == 1, (
        f"due={due!r}, schedule={manager.get(schedule['id'])!r}, "
        f"history={manager.history(schedule['id'])!r}"
    )

    updated = scheduled_blueprint.model_copy(deep=True)
    updated.pages[0].root.children[0].props["group_by"] = "email"
    manager.blueprint = updated
    manager.store = RecordStore(updated, engine)
    result = manager.run_next(now=due + timedelta(seconds=1))

    assert result is not None and result["status"] == "failed"
    history = manager.history(schedule["id"])
    assert history[0]["result"] is None
    assert "Konfiguracja raportu zmieniła się" in history[0]["last_error"]


def test_scheduled_report_snapshot_keeps_the_report_date_interval(blueprint, engine):
    from datetime import UTC, datetime, timedelta

    from runtime.report_schedules import report_query_config

    scheduled_blueprint = blueprint.model_copy(deep=True)
    customer_entity = scheduled_blueprint.entity("customer")
    assert customer_entity is not None
    customer_entity.fields.append(
        EntityField(name="signed", label="Podpisano", type=FieldType.DATE)
    )
    report = ViewNode(
        id="customer-report",
        type="report",
        props={
            "title": "Klienci kwartalnie",
            "entity": "customer",
            "group_by": "signed",
            "group_interval": "quarter",
            "aggregate": "count",
            "show_total": True,
        },
    )
    page = Page(
        id="dashboard",
        title="Raporty",
        path="/",
        root=ViewNode(id="root", type="container", children=[report]),
    )
    scheduled_blueprint.pages = [page]
    apply_schema(engine, scheduled_blueprint)
    store = RecordStore(scheduled_blueprint, engine)
    principal = RuntimePrincipal(role="admin", user_id="u-admin")
    for name, signed in (("A", "2026-01-15"), ("B", "2026-03-31"), ("C", "2026-04-01")):
        store.create("customer", {"name": name, "signed": signed}, principal)

    config = report_query_config(scheduled_blueprint, page, report)
    assert config["group_interval"] == "quarter"
    day_report = report.model_copy(deep=True)
    day_report.props["group_interval"] = "day"
    # A day bucket is the default and is not pinned, so older schedules stay valid.
    assert "group_interval" not in report_query_config(scheduled_blueprint, page, day_report)

    manager = ReportScheduleManager(scheduled_blueprint, engine)
    schedule = manager.create(
        report_id="customer-report",
        page_id="dashboard",
        report_config=config,
        principal=principal,
        daily_time="09:00",
        timezone="UTC",
        now=datetime(2026, 5, 1, 8, tzinfo=UTC),
    )
    due = schedule["next_run_at"] + timedelta(seconds=1)
    assert len(manager.enqueue_due(now=due)) == 1
    assert manager.run_next(now=due + timedelta(seconds=1))["status"] == "completed"
    result = manager.history(schedule["id"])[0]["result"]
    assert [(group["key"], group["value"]) for group in result["groups"]] == [
        ("2026-Q1", 2),
        ("2026-Q2", 1),
    ]
    assert result["total"] == 3
    assert result["group_label"] == "Podpisano (kwartał)"

    # Switching the report back to exact days changes its query, so the schedule fails closed.
    updated = scheduled_blueprint.model_copy(deep=True)
    updated.pages[0].root.children[0].props["group_interval"] = "day"
    manager.blueprint = updated
    manager.store = RecordStore(updated, engine)
    later = due + timedelta(days=1)
    assert len(manager.enqueue_due(now=later)) == 1
    assert manager.run_next(now=later + timedelta(seconds=1))["status"] == "failed"


def test_scheduled_report_date_periods_use_the_schedule_local_calendar_day():
    from datetime import UTC, datetime

    import pytest

    from runtime.records import RecordValidationError
    from runtime.report_schedules import scheduled_report_date_range

    assert scheduled_report_date_range(
        "last_7_days", datetime(2026, 1, 1, 0, 30, tzinfo=UTC), "America/Los_Angeles"
    ) == ("2025-12-25", "2025-12-31")
    assert scheduled_report_date_range(
        "this_month", datetime(2026, 3, 1, 23, 30, tzinfo=UTC), "Europe/Warsaw"
    ) == ("2026-03-01", "2026-03-02")
    assert scheduled_report_date_range(
        "previous_month", datetime(2024, 3, 31, 23, 30, tzinfo=UTC), "Europe/Warsaw"
    ) == ("2024-03-01", "2024-03-31")
    assert scheduled_report_date_range(None, datetime.now(UTC), "Europe/Warsaw") is None
    with pytest.raises(RecordValidationError, match="nieobsługiwany"):
        scheduled_report_date_range("forever", datetime.now(UTC), "Europe/Warsaw")  # type: ignore[arg-type]


def test_daily_report_schedule_uses_a_pinned_relative_date_period(
    blueprint, engine, monkeypatch
):
    from datetime import date, datetime, timedelta

    async def idle_scheduler(*_args, **_kwargs):
        await asyncio.Event().wait()

    monkeypatch.setattr("studio.app._workflow_scheduler_loop", idle_scheduler)

    scheduled_blueprint = blueprint.model_copy(deep=True)
    customer_entity = scheduled_blueprint.entity("customer")
    assert customer_entity is not None
    customer_entity.fields.append(
        EntityField(name="created_on", label="Data utworzenia", type=FieldType.DATE)
    )
    owner_role = next(role for role in scheduled_blueprint.roles if role.name == "owner")
    owner_role.pages = ["dashboard"]
    owner_role.permissions.append(
        Permission(
            entity="customer",
            actions=[Action.READ, Action.CREATE],
            scope=Scope.OWN,
        )
    )
    scheduled_blueprint.pages = [
        Page(
            id="dashboard",
            title="Raporty",
            path="/",
            root=ViewNode(
                id="root",
                type="container",
                children=[
                    ViewNode(id="date-range", type="date_filter"),
                    ViewNode(
                        id="customer-report",
                        type="report",
                        props={
                            "title": "Nowi klienci",
                            "entity": "customer",
                            "group_by": "name",
                            "aggregate": "count",
                            "global_date_field": "created_on",
                        },
                    ),
                ],
            ),
        )
    ]
    apply_schema(engine, scheduled_blueprint)
    store = RecordStore(scheduled_blueprint, engine)
    owner = RuntimePrincipal(role="owner", user_id="u-1")
    other_owner = RuntimePrincipal(role="owner", user_id="u-2")
    config = RuntimeConfig(
        blueprint=scheduled_blueprint,
        engine=engine,
        principal_dependency=lambda: owner,
        migrate_on_startup=False,
    )

    with TestClient(create_app(config, serve_builder_ui=False)) as client:
        missing_period = client.post(
            "/api/runtime/reports/schedules",
            json={
                "report_id": "customer-report",
                "page_id": "dashboard",
                "daily_time": "09:00",
                "timezone": "Europe/Warsaw",
            },
        )
        assert missing_period.status_code == 422
        invalid_period = client.post(
            "/api/runtime/reports/schedules",
            json={
                "report_id": "customer-report",
                "page_id": "dashboard",
                "daily_time": "09:00",
                "timezone": "Europe/Warsaw",
                "global_date_period": "forever",
            },
        )
        assert invalid_period.status_code == 422
        created = client.post(
            "/api/runtime/reports/schedules",
            json={
                "report_id": "customer-report",
                "page_id": "dashboard",
                "daily_time": "09:00",
                "timezone": "Europe/Warsaw",
                "global_date_period": "last_7_days",
            },
        )
        assert created.status_code == 201
        schedule = created.json()
        assert schedule["global_date_period"] == "last_7_days"

    manager = ReportScheduleManager(scheduled_blueprint, engine)
    pinned_config = json.loads(manager.get(schedule["id"])["report_config"])
    assert pinned_config["global_date_field"] == "created_on"
    assert pinned_config["scheduled_global_date_period"] == "last_7_days"

    due = datetime.fromisoformat(schedule["next_run_at"]) + timedelta(seconds=1)
    enqueued = manager.enqueue_due(now=due)
    assert len(enqueued) == 1
    scheduled_for = manager.history(schedule["id"])[0]["scheduled_for"]
    from runtime.report_schedules import scheduled_report_date_range

    start, end = scheduled_report_date_range(
        "last_7_days", scheduled_for, schedule["timezone"]
    )
    assert date.fromisoformat(start) <= date.fromisoformat(end)
    store.create("customer", {"name": "W zakresie", "created_on": start}, owner)
    store.create(
        "customer",
        {
            "name": "Poza zakresem",
            "created_on": (date.fromisoformat(start) - timedelta(days=1)).isoformat(),
        },
        owner,
    )
    store.create("customer", {"name": "Cudzy rekord", "created_on": start}, other_owner)

    assert manager.run_next(now=due + timedelta(seconds=1)) == {
        "run_id": enqueued[0],
        "status": "completed",
    }
    history = manager.history(schedule["id"])
    assert history[0]["result"]["groups"] == [{"key": "W zakresie", "value": 1}]


def test_workflow_query_records_filters_typed_values_and_resolves_variables(blueprint, engine):
    from core.blueprint import WorkflowOutput, WorkflowValueReference

    customer = next(entity for entity in blueprint.entities if entity.name == "customer")
    customer.fields.append(EntityField(name="rating", label="Ocena", type=FieldType.INTEGER))
    blueprint.workflows = [
        Workflow(
            id="high_rated_customers",
            name="Klienci z wysoką oceną",
            trigger=WorkflowTrigger(event="manual"),
            steps=[
                {"type": "set_variable", "name": "minimum_rating", "value": 5},
                {
                    "type": "query_records",
                    "entity": "customer",
                    "variable": "matches",
                    "filters": [
                        {
                            "field": "rating",
                            "operator": "gte",
                            "value": WorkflowValueReference(ref="variables.minimum_rating"),
                        },
                        {"field": "name", "operator": "contains", "value": "Beta"},
                    ],
                },
            ],
            outputs=[WorkflowOutput(
                name="matches",
                label="Dopasowani klienci",
                value_type="records",
                entity="customer",
                fields=["name", "rating"],
            )],
        )
    ]
    apply_schema(engine, blueprint)
    store = RecordStore(blueprint, engine)
    admin = RuntimePrincipal(role="admin", user_id="u-admin")
    store.create("customer", {"name": "Beta Systems", "rating": 8}, admin)
    store.create("customer", {"name": "Beta Labs", "rating": 2}, admin)
    store.create("customer", {"name": "Alpha Group", "rating": 9}, admin)

    result = WorkflowExecutor(blueprint, engine).dispatch(
        "manual", None, None, admin, workflow_id="high_rated_customers"
    )

    assert result[0]["status"] == "success"
    assert [row["name"] for row in result[0]["outputs"]["matches"]["records"]] == [
        "Beta Systems"
    ]


def test_workflow_query_records_filters_obey_own_read_scope(blueprint, engine):
    from core.blueprint import WorkflowOutput

    blueprint.workflows = [
        Workflow(
            id="own_low_stock",
            name="Własne pozycje z niskim stanem",
            trigger=WorkflowTrigger(event="manual"),
            steps=[{
                "type": "query_records",
                "entity": "task",
                "variable": "matches",
                "filters": [{"field": "title", "operator": "contains", "value": "Low stock"}],
            }],
            outputs=[WorkflowOutput(
                name="matches",
                label="Dopasowane zadania",
                value_type="records",
                entity="task",
                fields=["title"],
            )],
        )
    ]
    apply_schema(engine, blueprint)
    store = RecordStore(blueprint, engine)
    owner = RuntimePrincipal(role="owner", user_id="u-owner")
    admin = RuntimePrincipal(role="admin", user_id="u-admin")
    store.create("task", {"title": "Low stock - my item"}, owner)
    store.create("task", {"title": "Low stock - other item"}, admin)

    result = WorkflowExecutor(blueprint, engine).dispatch(
        "manual", None, None, owner, workflow_id="own_low_stock"
    )

    assert result[0]["status"] == "success"
    assert [row["title"] for row in result[0]["outputs"]["matches"]["records"]] == [
        "Low stock - my item"
    ]


def test_filtered_workflow_query_refuses_partial_results_before_later_actions(blueprint, engine):
    from core.blueprint import CreateRecordStep

    blueprint.workflows = [
        Workflow(
            id="bounded_low_stock",
            name="Ograniczone zadanie niskich stanów",
            trigger=WorkflowTrigger(event="manual"),
            steps=[
                {
                    "type": "query_records",
                    "entity": "task",
                    "variable": "matches",
                    "limit": 1,
                    "filters": [{"field": "title", "operator": "contains", "value": "Low stock"}],
                },
                CreateRecordStep(
                    type="create_record",
                    entity="customer",
                    values={"name": "Nie powinien powstać"},
                ),
            ],
        )
    ]
    apply_schema(engine, blueprint)
    store = RecordStore(blueprint, engine)
    admin = RuntimePrincipal(role="admin", user_id="u-admin")
    store.create("task", {"title": "Low stock - first"}, admin)
    store.create("task", {"title": "Low stock - second"}, admin)

    result = WorkflowExecutor(blueprint, engine).dispatch(
        "manual", None, None, admin, workflow_id="bounded_low_stock"
    )

    assert result[0]["status"] == "failed"
    assert "przekracza limit" in result[0]["error"]
    assert store.list("customer", admin, Scope.ALL) == []


# --- #240: reader text and number-range report filters --------------------------------


def _reader_filter_blueprint(blueprint: Blueprint) -> Blueprint:
    scheduled = blueprint.model_copy(deep=True)
    task = scheduled.entity("task")
    assert task is not None
    task.fields.extend(
        [
            EntityField(name="notes", label="Notatki", type=FieldType.LONG_TEXT),
            EntityField(name="hours", label="Godziny", type=FieldType.DECIMAL),
            EntityField(name="priority", label="Priorytet", type=FieldType.INTEGER),
        ]
    )
    scheduled.pages = [
        Page(
            id="dashboard",
            title="Raporty",
            path="/",
            root=ViewNode(
                id="root",
                type="container",
                children=[
                    ViewNode(
                        id="task-report",
                        type="report",
                        props={
                            "title": "Zadania",
                            "entity": "task",
                            "group_by": "status",
                            "aggregate": "count",
                            "show_total": True,
                            "global_text_field": "title",
                            "global_number_field": "hours",
                        },
                        children=[],
                    )
                ],
            ),
        )
    ]
    return scheduled


def _seed_reader_filter_tasks(store: RecordStore) -> None:
    admin = RuntimePrincipal(role="admin", user_id="u-admin")
    owner = RuntimePrincipal(role="owner", user_id="u-owner")
    for title, hours, status_value, who in (
        ("Faktura marzec", "1.5", "open", admin),
        ("faktura kwiecień", "3", "done", admin),
        ("Oferta", "3.5", "open", admin),
        ("Faktura 50%_x", "10", "open", owner),
    ):
        store.create(
            "task", {"title": title, "hours": hours, "status": status_value}, who
        )


def test_report_reader_filters_validate_fields_bounds_and_types(blueprint):
    from runtime.report_schedules import report_reader_filters

    scheduled = _reader_filter_blueprint(blueprint)
    task = scheduled.entity("task")
    props = scheduled.pages[0].root.children[0].props

    def dump(text=None, number=None, report_props=props, entity=task):
        return [
            (rule.field, rule.operator, rule.value)
            for rule in report_reader_filters(entity, report_props, text, number)
        ]

    assert dump("  faktura ") == [("title", "contains", "faktura")]
    assert dump(number=("1.5", "3")) == [("hours", "gte", "1.5"), ("hours", "lte", "3")]
    assert dump(number=(None, "-2.25")) == [("hours", "lte", "-2.25")]
    assert dump(number=("0.0001", "99999999999999.9999")) == [
        ("hours", "gte", "0.0001"),
        ("hours", "lte", "99999999999999.9999"),
    ]
    assert dump(number=("+7", None)) == [("hours", "gte", "7")]
    assert dump(number=("3", "3")) == [("hours", "gte", "3"), ("hours", "lte", "3")]
    assert dump() == []

    integer_props = {**props, "global_number_field": "priority"}
    assert dump(number=("1", "5"), report_props=integer_props) == [
        ("priority", "gte", "1"),
        ("priority", "lte", "5"),
    ]
    invalid_cases = [
        {"text": ""},
        {"text": "   "},
        {"text": "x" * 201},
        {"text": "a\x00b"},
        {"number": (None, None)},
        {"number": ("5", "1")},
        {"number": ("1e3", None)},
        {"number": ("abc", None)},
        {"number": ("1.12345", None)},
        {"number": ("1" * 15, None)},
        {"number": ("1" * 16, None)},
        {"number": ("1.5", None), "report_props": integer_props},
        {"text": "a", "report_props": {**props, "global_text_field": None}},
        {"number": ("1", None), "report_props": {**props, "global_number_field": None}},
        {"text": "a", "report_props": {**props, "global_text_field": "status"}},
        {"number": ("1", None), "report_props": {**props, "global_number_field": "id"}},
        {"number": ("1", None), "report_props": {**props, "global_number_field": "title"}},
    ]
    for case in invalid_cases:
        with pytest.raises(RecordValidationError):
            dump(**case)


def test_report_reader_filters_keep_own_scope_and_escape_like(blueprint, engine):
    from runtime.report_schedules import report_snapshot

    scheduled = _reader_filter_blueprint(blueprint)
    apply_schema(engine, scheduled)
    store = RecordStore(scheduled, engine)
    _seed_reader_filter_tasks(store)
    page = scheduled.pages[0]
    report = page.root.children[0]
    admin = RuntimePrincipal(role="admin", user_id="u-admin")
    owner = RuntimePrincipal(role="owner", user_id="u-owner")

    snapshot = report_snapshot(
        scheduled, store, page, report, admin, global_text_value="FAKTURA"
    )
    assert snapshot["total"] == 3  # case-insensitive contains
    snapshot = report_snapshot(
        scheduled, store, page, report, admin, global_text_value="50%_"
    )
    assert snapshot["total"] == 1  # % and _ are literal characters, not wildcards
    snapshot = report_snapshot(
        scheduled, store, page, report, admin, global_number_range=("1.5", "3")
    )
    assert snapshot["groups"] == [{"key": "done", "value": 1}, {"key": "open", "value": 1}]
    snapshot = report_snapshot(
        scheduled, store, page, report, admin, global_number_range=("3", None)
    )
    assert snapshot["total"] == 3  # inclusive lower bound, no upper bound

    # The own scope still applies on top of the reader filters.
    snapshot = report_snapshot(
        scheduled, store, page, report, owner, global_text_value="faktura"
    )
    assert snapshot["total"] == 1
    reader = RuntimePrincipal(role="reader", user_id="u-reader")
    with pytest.raises(PermissionDenied):
        report_snapshot(scheduled, store, page, report, reader, global_text_value="faktura")


def test_report_reader_filters_respect_the_twelve_condition_limit(blueprint, engine):
    from runtime.report_schedules import report_snapshot

    scheduled = _reader_filter_blueprint(blueprint)
    report = scheduled.pages[0].root.children[0]
    def static_filters(count):
        return [
            {"field": "title", "operator": "contains", "value": f"x{index}"}
            for index in range(count)
        ]

    # The Blueprint reserves 1 + 2 conditions for the reader filters.
    report.props["analytics_filters"] = static_filters(10)
    with pytest.raises(ValueError, match="12"):
        apply_schema(engine, scheduled)
    report.props["analytics_filters"] = static_filters(9)
    apply_schema(engine, scheduled)
    store = RecordStore(scheduled, engine)
    admin = RuntimePrincipal(role="admin", user_id="u-admin")
    page = scheduled.pages[0]
    report_snapshot(
        scheduled, store, page, report, admin,
        global_text_value="a", global_number_range=("1", "2"),
    )
    # The Runtime check still holds if a report reaches it unvalidated.
    report.props["analytics_filters"] = static_filters(10)
    with pytest.raises(RecordValidationError, match="12"):
        report_snapshot(
            scheduled,
            store,
            page,
            report,
            admin,
            global_text_value="a",
            global_number_range=("1", "2"),
        )


def test_daily_report_schedule_pins_reader_text_and_number_filters(
    blueprint, engine, monkeypatch
):
    from datetime import datetime, timedelta

    async def idle_scheduler(*_args, **_kwargs):
        await asyncio.Event().wait()

    monkeypatch.setattr("studio.app._workflow_scheduler_loop", idle_scheduler)
    scheduled = _reader_filter_blueprint(blueprint)
    apply_schema(engine, scheduled)
    store = RecordStore(scheduled, engine)
    _seed_reader_filter_tasks(store)
    admin = RuntimePrincipal(role="admin", user_id="u-admin")
    config = RuntimeConfig(
        blueprint=scheduled,
        engine=engine,
        principal_dependency=lambda: admin,
        migrate_on_startup=False,
    )
    payload = {
        "report_id": "task-report",
        "page_id": "dashboard",
        "daily_time": "09:00",
        "timezone": "Europe/Warsaw",
    }

    with TestClient(create_app(config, serve_builder_ui=False)) as client:
        for invalid in (
            {"global_text_value": "x" * 201},
            {"global_text_value": " "},
            {"global_number_min": "5", "global_number_max": "1"},
            {"global_number_min": "1;DROP"},
            {"global_number_min": "1" * 41},
        ):
            response = client.post("/api/runtime/reports/schedules", json={**payload, **invalid})
            assert response.status_code == 422, invalid
        created = client.post(
            "/api/runtime/reports/schedules",
            json={
                **payload,
                "global_text_value": " faktura ",
                "global_number_min": "2",
            },
        )
        assert created.status_code == 201, created.text
        schedule = created.json()
        assert schedule["global_text_value"] == "faktura"
        assert schedule["global_number_min"] == "2"
        assert schedule["global_number_max"] is None
        plain = client.post("/api/runtime/reports/schedules", json=payload)
        assert plain.status_code == 201
        assert "global_text_value" not in plain.json()

    manager = ReportScheduleManager(scheduled, engine)
    pinned = json.loads(manager.get(plain.json()["id"])["report_config"])
    assert "scheduled_global_text_value" not in pinned
    assert "scheduled_global_number_range" not in pinned
    due = datetime.fromisoformat(schedule["next_run_at"]) + timedelta(seconds=1)
    assert len(manager.enqueue_due(now=due)) == 2
    results = {}
    for _ in range(2):
        run = manager.run_next(now=due + timedelta(seconds=1))
        assert run["status"] == "completed"
    for schedule_id in (schedule["id"], plain.json()["id"]):
        results[schedule_id] = manager.history(schedule_id)[0]["result"]
    # "faktura" and hours >= 2: "faktura kwiecień" (3, done) and "Faktura 50%_x" (10, open).
    assert results[schedule["id"]]["groups"] == [
        {"key": "done", "value": 1},
        {"key": "open", "value": 1},
    ]
    assert results[plain.json()["id"]]["total"] == 4
