"""Etap 11: metryki wyliczane (formuły) liczone po stronie serwera.

``GET /api/runtime/analytics/{entity}/formula`` łączy dwa agregaty tej samej
encji operatorem z zamkniętej listy. Oba argumenty używają zakresu uprawnień
wywołującego i tych samych filtrów analitycznych. Dane są syntetyczne.
"""

from __future__ import annotations

import json
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event

from core.blueprint import Action, EntityField, FieldType, Permission, Scope
from runtime.analytics import AnalyticsWindowError, formula_value
from runtime.api import RuntimeConfig
from runtime.permissions import RuntimePrincipal
from runtime.records import RecordStore
from runtime.schema import apply_schema
from studio.app import create_app
from tests.test_runtime import blueprint, engine  # noqa: F401 - fixtures

URL = "/api/runtime/analytics/customer/formula"


@pytest.mark.parametrize(
    ("operator", "left", "right", "scale", "expected"),
    [
        ("add", "10.50", 2, 2, ("12.50", None)),
        ("subtract", 2, "10.50", 2, ("-8.50", None)),
        ("multiply", "1.5", "2.25", 2, ("3.375", None)),
        ("divide", 1, 3, 4, ("0.3333", None)),
        ("divide", 2, 3, 0, ("1", None)),
        ("percent", 1, 8, 2, ("12.50", None)),
        ("divide", 5, 0, 2, (None, "division_by_zero")),
        ("percent", "5.0", "0.000", 2, (None, "division_by_zero")),
        ("add", "9007199254740993", 1, 2, ("9007199254740994", None)),
    ],
)
def test_formula_value_is_exact_and_rounds_half_up(operator, left, right, scale, expected):
    assert formula_value(operator, left, right, scale=scale) == expected


@pytest.mark.parametrize(
    ("operator", "left", "right", "scale"),
    [
        ("power", 1, 1, 2),
        ("add", "NaN", 1, 2),
        ("add", "abc", 1, 2),
        ("divide", 1, 2, 11),
        ("divide", 1, 2, True),
        # 61 significant digits: an "exact" sum would have to be rounded.
        ("add", "1" + "0" * 60, 1, 2),
        ("multiply", "1" + "0" * 40 + "1", "1" + "0" * 40 + "1", 2),
        # Quantizing to 10 places needs more than 60 digits.
        ("divide", "1" + "0" * 55, 1, 10),
    ],
)
def test_formula_value_rejects_unknown_operator_and_bad_numbers(operator, left, right, scale):
    with pytest.raises(AnalyticsWindowError):
        formula_value(operator, left, right, scale=scale)


def _client(blueprint, engine, principal):  # noqa: F811
    return TestClient(
        create_app(
            RuntimeConfig(
                blueprint,
                engine,
                principal_dependency=lambda: principal,
                migrate_on_startup=False,
            )
        )
    )


@pytest.fixture
def seeded(blueprint, engine):  # noqa: F811
    owner_role = next(role for role in blueprint.roles if role.name == "owner")
    owner_role.permissions.append(
        Permission(entity="customer", actions=[Action.READ, Action.CREATE], scope=Scope.OWN)
    )
    customer = next(entity for entity in blueprint.entities if entity.name == "customer")
    customer.fields.extend(
        [
            EntityField(name="revenue", label="Przychód", type=FieldType.DECIMAL),
            EntityField(name="cost", label="Koszt", type=FieldType.DECIMAL),
            EntityField(
                name="segment",
                label="Segment",
                type=FieldType.ENUM,
                options=["a", "b"],
            ),
        ]
    )
    apply_schema(engine, blueprint)
    store = RecordStore(blueprint, engine)
    owner = RuntimePrincipal(role="owner", user_id="u-owner")
    admin = RuntimePrincipal(role="admin", user_id="u-admin")
    store.create(
        "customer", {"name": "A1", "revenue": "100.00", "cost": "40.00", "segment": "a"}, owner
    )
    store.create(
        "customer", {"name": "A2", "revenue": "50.00", "cost": "35.00", "segment": "b"}, owner
    )
    store.create(
        "customer", {"name": "Obcy", "revenue": "999.00", "cost": "1.00", "segment": "a"}, admin
    )
    return owner, admin


def test_margin_percent_uses_caller_scope(blueprint, engine, seeded):  # noqa: F811
    owner, admin = seeded
    params = {
        "operator": "percent",
        "left_aggregate": "sum",
        "left_field": "cost",
        "right_aggregate": "sum",
        "right_field": "revenue",
    }

    own = _client(blueprint, engine, owner).get(URL, params=params)
    assert own.status_code == 200
    body = own.json()
    assert body["value"] == "50.00"  # 75 / 150 * 100, without the admin's record
    assert body["undefined_reason"] is None
    assert Decimal(body["left"]["value"]) == Decimal("75")
    assert Decimal(body["right"]["value"]) == Decimal("150")
    assert own.headers["cache-control"] == "no-store"

    everyone = _client(blueprint, engine, admin).get(URL, params=params)
    assert everyone.json()["value"] == "6.61"  # 76 / 1149 * 100


def test_formula_applies_filters_to_both_operands(blueprint, engine, seeded):  # noqa: F811
    owner, _admin = seeded
    response = _client(blueprint, engine, owner).get(
        URL,
        params=[
            ("operator", "subtract"),
            ("left_aggregate", "sum"),
            ("left_field", "revenue"),
            ("right_aggregate", "sum"),
            ("right_field", "cost"),
            ("filter", json.dumps({"field": "segment", "operator": "equals", "value": "a"})),
        ],
    )

    assert response.status_code == 200
    assert Decimal(response.json()["value"]) == Decimal("60")
    assert response.json()["filter_count"] == 1


def test_average_per_record_and_zero_denominator(blueprint, engine, seeded):  # noqa: F811
    owner, _admin = seeded
    client = _client(blueprint, engine, owner)

    average = client.get(
        URL,
        params={
            "operator": "divide",
            "left_aggregate": "sum",
            "left_field": "revenue",
            "right_aggregate": "count",
        },
    )
    assert average.json()["value"] == "75.00"

    empty = client.get(
        URL,
        params=[
            ("operator", "divide"),
            ("left_aggregate", "count"),
            ("right_aggregate", "count"),
            ("filter", json.dumps({"field": "name", "operator": "equals", "value": "brak"})),
        ],
    )
    assert empty.status_code == 200
    assert empty.json()["value"] is None
    assert empty.json()["undefined_reason"] == "division_by_zero"


def test_formula_rejects_invalid_input_and_missing_permission(
    blueprint, engine, seeded  # noqa: F811
):
    owner, _admin = seeded
    client = _client(blueprint, engine, owner)

    assert client.get(URL, params={"operator": "power"}).status_code == 422
    assert client.get(URL, params={"operator": "add", "scale": 11}).status_code == 422
    assert (
        client.get(
            URL, params={"operator": "add", "left_aggregate": "sum", "left_field": "name"}
        ).status_code
        == 422
    )
    assert (
        client.get(
            URL, params={"operator": "add", "left_aggregate": "sum", "left_field": "missing"}
        ).status_code
        == 422
    )
    assert client.get(
        "/api/runtime/analytics/nope/formula", params={"operator": "add"}
    ).status_code == 404

    reader = RuntimePrincipal(role="reader", user_id="u-reader")
    denied = _client(blueprint, engine, reader).get(URL, params={"operator": "add"})
    assert denied.status_code == 403


def test_both_operands_come_from_one_sql_statement(blueprint, engine, seeded):  # noqa: F811
    owner, _admin = seeded
    client = _client(blueprint, engine, owner)
    statements: list[str] = []

    def record(_conn, _cursor, statement, *_args):
        if statement.lstrip().upper().startswith("SELECT") and "customer" in statement:
            statements.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        response = client.get(
            URL,
            params={
                "operator": "percent",
                "left_aggregate": "sum",
                "left_field": "cost",
                "right_aggregate": "sum",
                "right_field": "revenue",
            },
        )
    finally:
        event.remove(engine, "before_cursor_execute", record)

    assert response.status_code == 200
    # One snapshot: both aggregates are selected by the same statement.
    assert len(statements) == 1
    assert statements[0].upper().count("SUM(") == 2


def test_formula_precision_overflow_is_a_validation_error(blueprint, engine, seeded):  # noqa: F811
    owner, _admin = seeded
    response = _client(blueprint, engine, owner).get(
        URL,
        params={
            "operator": "divide",
            "left_aggregate": "sum",
            "left_field": "revenue",
            "right_aggregate": "count",
            "scale": 10,
        },
    )
    assert response.status_code == 200  # 150 / 2 fits easily
    assert response.json()["value"] == "75.0000000000"
