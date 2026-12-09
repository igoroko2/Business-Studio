"""Runtime data transfer parsing, permissions, and transactional import tests."""

from __future__ import annotations

import csv
import io
import json
import zipfile

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.exc import IntegrityError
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
from runtime.data_transfer import (
    DataTransferError,
    export_csv,
    export_json,
    export_xlsx,
    prepare_import,
    source_columns,
    spreadsheet_safe,
)
from runtime.permissions import RuntimePrincipal
from runtime.records import RecordStore
from runtime.schema import RECORD_AUDIT_TABLE, apply_schema
from studio.app import create_app


@pytest.fixture
def blueprint():
    return Blueprint(
        meta=BlueprintMeta(name="Transfer test"),
        entities=[
            Entity(
                name="customer",
                label="Klient",
                fields=[
                    EntityField(name="name", label="Nazwa", type=FieldType.TEXT, required=True),
                    EntityField(
                        name="email", label="E-mail", type=FieldType.EMAIL, unique=True
                    ),
                ],
            )
        ],
        roles=[
            Role(name="admin", label="Administrator", admin=True),
            Role(
                name="owner",
                label="Właściciel",
                permissions=[
                    Permission(
                        entity="customer",
                        actions=[Action.READ, Action.CREATE],
                        scope=Scope.OWN,
                    )
                ],
                pages=[],
            ),
            Role(name="reader", label="Czytelnik", pages=[]),
        ],
    )


@pytest.fixture
def engine():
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


def test_source_columns_reads_quoted_csv_and_rejects_duplicate_headers():
    headers, rows = source_columns(b'name,notes\r\n"A, Inc.","line 1\nline 2"\r\n', "csv")
    assert headers == ["name", "notes"]
    assert rows == [{"name": "A, Inc.", "notes": "line 1\nline 2"}]
    with pytest.raises(DataTransferError, match="unikalne"):
        source_columns(b"name,name\na,b\n", "csv")


def test_source_columns_rejects_duplicate_json_keys_and_non_record_documents():
    with pytest.raises(DataTransferError, match="powtórzony klucz"):
        source_columns(b'[{"name":"A","name":"B"}]', "json")
    with pytest.raises(DataTransferError, match="listę rekordów"):
        source_columns(b'{"name":"A"}', "json")


def _xlsx_bytes(rows: list[list[object]], *, sheet_title: str = "Dane") -> bytes:
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = sheet_title
    for row in rows:
        worksheet.append(row)
    output = io.BytesIO()
    workbook.save(output)
    workbook.close()
    return output.getvalue()


def _replace_xlsx_part(content: bytes, filename: str, replacement: bytes) -> bytes:
    source = io.BytesIO(content)
    output = io.BytesIO()
    with zipfile.ZipFile(source) as original, zipfile.ZipFile(
        output, "w", compression=zipfile.ZIP_DEFLATED
    ) as modified:
        for item in original.infolist():
            data = replacement if item.filename == filename else original.read(item.filename)
            modified.writestr(item.filename, data)
    return output.getvalue()


def test_xlsx_reads_first_sheet_and_rejects_formulas_and_zip_bombs():
    content = _xlsx_bytes([["name", "email"], ["Alice", "alice@example.com"]])
    columns, rows = source_columns(content, "xlsx")
    assert columns == ["name", "email"]
    assert rows == [{"name": "Alice", "email": "alice@example.com"}]

    formula = _xlsx_bytes([["name"], ["=1+1"]])
    with pytest.raises(DataTransferError, match="formułami"):
        source_columns(formula, "xlsx")

    hostile_xml = b'<!DOCTYPE workbook [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><workbook/>'
    hostile = _replace_xlsx_part(content, "xl/workbook.xml", hostile_xml)
    with pytest.raises(DataTransferError, match="niebezpieczny"):
        source_columns(hostile, "xlsx")

    bomb = io.BytesIO()
    with zipfile.ZipFile(bomb, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("large.xml", b"A" * 1024 * 1024)
    with pytest.raises(DataTransferError, match="współczynnik kompresji"):
        source_columns(bomb.getvalue(), "xlsx")


def test_prepare_import_detects_existing_and_in_file_unique_conflicts(blueprint, engine):
    apply_schema(engine, blueprint)
    store = RecordStore(blueprint, engine)
    admin = RuntimePrincipal(role="admin", user_id="admin-1")
    store.create("customer", {"name": "Existing", "email": "same@example.com"}, admin)

    result = prepare_import(
        b"full_name,email_address\nFirst,first@example.com\nSecond,same@example.com\nThird,first@example.com\n",
        "csv",
        {"full_name": "name", "email_address": "email"},
        blueprint.entity("customer"),
        store,
        admin,
    )

    assert result["total_rows"] == 3
    assert result["valid_rows"] == 1
    assert result["invalid_rows"] == 2
    assert [item["row"] for item in result["errors"]] == [3, 4]
    assert "same@example.com" not in json.dumps(result["errors"])


def test_prepare_import_requires_explicit_one_to_one_field_mapping(blueprint, engine):
    apply_schema(engine, blueprint)
    store = RecordStore(blueprint, engine)
    admin = RuntimePrincipal(role="admin", user_id="admin-1")
    with pytest.raises(DataTransferError, match="to samo pole"):
        prepare_import(
            b"a,b\nFirst,Second\n",
            "csv",
            {"a": "name", "b": "name"},
            blueprint.entity("customer"),
            store,
            admin,
        )


def test_create_many_rolls_back_all_rows_and_audit_on_constraint_failure(blueprint, engine):
    apply_schema(engine, blueprint)
    store = RecordStore(blueprint, engine)
    admin = RuntimePrincipal(role="admin", user_id="admin-1")
    with pytest.raises(IntegrityError):
        store.create_many(
            "customer",
            [
                {"name": "First", "email": "dup@example.com"},
                {"name": "Second", "email": "dup@example.com"},
            ],
            admin,
        )
    assert store.list("customer", admin, Scope.ALL) == []
    with engine.connect() as connection:
        count = connection.execute(
            select(func.count()).select_from(RECORD_AUDIT_TABLE)
        ).scalar_one()
    assert count == 0


def test_csv_export_escapes_spreadsheet_formulas_and_omits_internal_columns(blueprint):
    records = iter(
        [
            {"id": 12, "name": "\t=1+1", "email": "=HYPERLINK(1)", "created_by": "u-1"},
            {"id": 13, "name": "Negative customer", "email": "-10@example.com"},
        ]
    )
    output = b"".join(export_csv(records, blueprint.entity("customer"))).decode("utf-8")
    parsed = list(csv.reader(io.StringIO(output)))
    assert parsed[0] == ["id", "name", "email"]
    assert parsed[1] == ["12", "'\t=1+1", "'=HYPERLINK(1)"]
    assert "created_by" not in output
    assert spreadsheet_safe("  +cmd") == "'  +cmd"


def test_json_export_is_valid_and_excludes_internal_metadata(blueprint):
    output = b"".join(
        export_json(
            iter([{"id": 1, "name": "Client", "email": None, "created_by": "u-1"}]),
            blueprint.entity("customer"),
        )
    )
    assert json.loads(output) == [{"id": 1, "name": "Client", "email": None}]


def test_xlsx_export_keeps_formula_like_text_as_data(blueprint):
    content = b"".join(
        export_xlsx(
            iter([{"id": 1, "name": "=1+1", "email": "=HYPERLINK(1)"}]),
            blueprint.entity("customer"),
        )
    )
    workbook = load_workbook(io.BytesIO(content), data_only=False, read_only=False)
    worksheet = workbook["Dane"]
    assert worksheet["B2"].value == "=1+1"
    assert worksheet["B2"].data_type == "s"
    assert worksheet["C2"].data_type == "s"
    workbook.close()


def _client(blueprint, engine, principal):
    apply_schema(engine, blueprint)
    config = RuntimeConfig(
        blueprint,
        engine,
        principal_dependency=lambda: principal,
        migrate_on_startup=False,
    )
    return TestClient(create_app(config))


def test_import_preview_then_confirmed_commit_is_atomic_and_audited(blueprint, engine):
    admin = RuntimePrincipal(role="admin", user_id="admin-1")
    client = _client(blueprint, engine, admin)
    content = b"name,email\nAlice,alice@example.com\nBob,bob@example.com\n"
    params = {"format": "csv", "mapping": json.dumps({"name": "name", "email": "email"})}
    preview = client.post(
        "/api/runtime/customer/import/preview",
        params=params,
        content=content,
        headers={"Content-Type": "text/csv"},
    )
    assert preview.status_code == 200, preview.text
    result = preview.json()
    assert result["valid_rows"] == 2
    assert result["invalid_rows"] == 0
    assert client.get("/api/runtime/customer").json() == []

    commit = client.post(
        "/api/runtime/customer/import/commit",
        params={**params, "expected_digest": result["digest"]},
        content=content,
        headers={"Content-Type": "text/csv"},
    )
    assert commit.status_code == 200, commit.text
    assert commit.json()["created"] == 2
    assert [row["name"] for row in client.get("/api/runtime/customer").json()] == ["Alice", "Bob"]
    assert client.get("/api/runtime/customer/1/history").status_code == 200


def test_import_commit_rejects_changed_file_and_duplicate_rows_without_writes(blueprint, engine):
    admin = RuntimePrincipal(role="admin", user_id="admin-1")
    client = _client(blueprint, engine, admin)
    params = {"format": "csv", "mapping": json.dumps({"name": "name", "email": "email"})}
    original = b"name,email\nAlice,alice@example.com\n"
    preview = client.post(
        "/api/runtime/customer/import/preview",
        params=params,
        content=original,
        headers={"Content-Type": "text/csv"},
    ).json()
    changed = client.post(
        "/api/runtime/customer/import/commit",
        params={**params, "expected_digest": preview["digest"]},
        content=b"name,email\nMallory,mallory@example.com\n",
        headers={"Content-Type": "text/csv"},
    )
    assert changed.status_code == 409

    repeated = b"name,email\nAlice,alice@example.com\nAlice 2,alice@example.com\n"
    duplicate_preview = client.post(
        "/api/runtime/customer/import/preview",
        params=params,
        content=repeated,
        headers={"Content-Type": "text/csv"},
    ).json()
    rejected = client.post(
        "/api/runtime/customer/import/commit",
        params={**params, "expected_digest": duplicate_preview["digest"]},
        content=repeated,
        headers={"Content-Type": "text/csv"},
    )
    assert rejected.status_code == 422
    assert client.get("/api/runtime/customer").json() == []


def test_export_respects_read_permission_and_scope(blueprint, engine):
    admin = RuntimePrincipal(role="admin", user_id="admin-1")
    owner = RuntimePrincipal(role="owner", user_id="u-1")
    store = RecordStore(blueprint, engine)
    apply_schema(engine, blueprint)
    store.create("customer", {"name": "Admin record", "email": "admin@example.com"}, admin)
    mine = store.create("customer", {"name": "Own record", "email": "own@example.com"}, owner)
    client = _client(blueprint, engine, owner)
    export = client.get("/api/runtime/customer/export?format=json")
    assert export.status_code == 200
    assert [row["id"] for row in export.json()] == [mine["id"]]
    assert "admin@example.com" not in export.text


def test_import_commit_assigns_new_record_to_own_scope_user(blueprint, engine):
    owner = RuntimePrincipal(role="owner", user_id="u-1")
    client = _client(blueprint, engine, owner)
    content = b"name,email\nOwn record,own-import@example.com\n"
    params = {"format": "csv", "mapping": json.dumps({"name": "name", "email": "email"})}
    preview = client.post(
        "/api/runtime/customer/import/preview",
        params=params,
        content=content,
        headers={"Content-Type": "text/csv"},
    )
    assert preview.status_code == 200, preview.text
    commit = client.post(
        "/api/runtime/customer/import/commit",
        params={**params, "expected_digest": preview.json()["digest"]},
        content=content,
        headers={"Content-Type": "text/csv"},
    )
    assert commit.status_code == 200, commit.text
    assert [row["name"] for row in client.get("/api/runtime/customer").json()] == ["Own record"]


def test_xlsx_columns_import_and_export_endpoints(blueprint, engine):
    admin = RuntimePrincipal(role="admin", user_id="admin-1")
    client = _client(blueprint, engine, admin)
    content = _xlsx_bytes([["name", "email"], ["Excel Client", "excel@example.com"]])
    headers = {"Content-Type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}
    inspected = client.post(
        "/api/runtime/customer/import/columns?format=xlsx", content=content, headers=headers
    )
    assert inspected.status_code == 200, inspected.text
    assert inspected.json()["columns"] == ["name", "email"]

    params = {
        "format": "xlsx",
        "mapping": json.dumps({"name": "name", "email": "email"}),
    }
    preview = client.post(
        "/api/runtime/customer/import/preview", params=params, content=content, headers=headers
    )
    assert preview.status_code == 200, preview.text
    commit = client.post(
        "/api/runtime/customer/import/commit",
        params={**params, "expected_digest": preview.json()["digest"]},
        content=content,
        headers=headers,
    )
    assert commit.status_code == 200, commit.text

    exported = client.get("/api/runtime/customer/export?format=xlsx")
    assert exported.status_code == 200
    workbook = load_workbook(io.BytesIO(exported.content), read_only=True, data_only=True)
    assert list(workbook["Dane"].values)[1][:3] == (1, "Excel Client", "excel@example.com")
    workbook.close()
