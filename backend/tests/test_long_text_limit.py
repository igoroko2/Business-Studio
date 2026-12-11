"""SEC-03: default length limit for ``long_text`` fields without ``max_length``.

Before this change an undeclared ``long_text`` accepted anything up to the 4 MiB
request body limit, while a declared ``max_length`` cannot exceed 10 000. The default
is now the same 10 000 characters. Existing longer values are not rewritten and a
partial update of other fields keeps working. Data is synthetic.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update

from core.blueprint import EntityField, FieldType, Scope
from runtime.api import RuntimeConfig
from runtime.permissions import RuntimePrincipal
from runtime.records import DEFAULT_LONG_TEXT_LENGTH, RecordStore, RecordValidationError
from runtime.schema import apply_schema, build_metadata
from studio.app import create_app
from tests.test_runtime import blueprint, engine  # noqa: F401 - fixtures

ADMIN = RuntimePrincipal(role="admin", user_id="u-admin")


@pytest.fixture
def notes_blueprint(blueprint, engine):  # noqa: F811
    customer = next(entity for entity in blueprint.entities if entity.name == "customer")
    customer.fields.extend(
        [
            EntityField(name="notes", label="Notatki", type=FieldType.LONG_TEXT),
            EntityField(
                name="summary", label="Streszczenie", type=FieldType.LONG_TEXT, max_length=500
            ),
        ]
    )
    apply_schema(engine, blueprint)
    return blueprint


def _client(blueprint, engine):  # noqa: F811
    return TestClient(
        create_app(
            RuntimeConfig(
                blueprint,
                engine,
                principal_dependency=lambda: ADMIN,
                migrate_on_startup=False,
            )
        )
    )


def test_default_limit_matches_blueprint_maximum():
    assert DEFAULT_LONG_TEXT_LENGTH == 10_000
    assert EntityField.model_fields["max_length"].metadata[-1].le == DEFAULT_LONG_TEXT_LENGTH


def test_api_rejects_long_text_over_default_limit(notes_blueprint, engine):  # noqa: F811
    client = _client(notes_blueprint, engine)

    accepted = client.post("/api/runtime/customer", json={"name": "A", "notes": "x" * 10_000})
    assert accepted.status_code == 201, accepted.text

    rejected = client.post("/api/runtime/customer", json={"name": "B", "notes": "x" * 10_001})
    assert rejected.status_code == 422
    assert "10000" in rejected.text

    record_id = accepted.json()["id"]
    too_long_update = client.patch(
        f"/api/runtime/customer/{record_id}", json={"notes": "y" * 10_001}
    )
    assert too_long_update.status_code == 422


def test_explicit_max_length_still_wins(notes_blueprint, engine):  # noqa: F811
    store = RecordStore(notes_blueprint, engine)
    store.create("customer", {"name": "A", "summary": "s" * 500}, ADMIN)
    with pytest.raises(RecordValidationError, match="maksymalną długość 500"):
        store.create("customer", {"name": "B", "summary": "s" * 501}, ADMIN)


def test_existing_longer_value_survives_partial_update(notes_blueprint, engine):  # noqa: F811
    store = RecordStore(notes_blueprint, engine)
    record = store.create("customer", {"name": "Stary", "notes": "n"}, ADMIN)
    legacy = "L" * 20_000
    table = build_metadata(notes_blueprint).tables["customer"]
    with engine.begin() as connection:
        connection.execute(update(table).where(table.c.id == record["id"]).values(notes=legacy))

    updated = store.update(
        "customer", record["id"], {"name": "Nowa nazwa"}, ADMIN, Scope.ALL
    )

    assert updated["name"] == "Nowa nazwa"
    assert updated["notes"] == legacy
