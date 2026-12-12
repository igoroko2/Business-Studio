"""Etap 11: trendy w przedziałach miesięcy, kwartałów i lat.

``GET /api/runtime/analytics/{entity}?group_by=<pole daty>&group_interval=month``
grupuje rekordy po przedziale daty po stronie serwera. Bez tego wykres trendu
dostaje osobną grupę na każdy dzień i obcina dane po limicie grup. Dane są syntetyczne.
"""

from __future__ import annotations

import io
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from core.blueprint import Action, EntityField, FieldType, Permission, Scope
from runtime.api import RuntimeConfig
from runtime.permissions import RuntimePrincipal
from runtime.records import RecordStore, RecordValidationError
from runtime.schema import apply_schema
from studio.app import create_app
from tests.test_runtime import blueprint, engine  # noqa: F401 - fixtures

URL = "/api/runtime/analytics/customer"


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
            EntityField(name="signed_on", label="Podpisano", type=FieldType.DATE),
            EntityField(name="occurred_at", label="Zdarzenie", type=FieldType.DATETIME),
            EntityField(name="revenue", label="Przychód", type=FieldType.DECIMAL),
            EntityField(
                name="segment", label="Segment", type=FieldType.ENUM, options=["a", "b"]
            ),
        ]
    )
    apply_schema(engine, blueprint)
    store = RecordStore(blueprint, engine)
    owner = RuntimePrincipal(role="owner", user_id="u-owner")
    admin = RuntimePrincipal(role="admin", user_id="u-admin")
    rows = [
        ("Styczeń 1", "2025-01-02", "10.00", "a", owner),
        ("Styczeń 2", "2025-01-31", "20.00", "b", owner),
        ("Marzec", "2025-03-15", "5.50", "a", owner),
        ("Kwiecień", "2025-04-01", "100.00", "a", owner),
        ("Grudzień", "2025-12-31", "1.00", "b", owner),
        ("Nowy rok", "2026-01-01", "7.00", "a", owner),
        ("Obcy", "2025-01-15", "999.00", "a", admin),
    ]
    for name, signed_on, revenue, segment, principal in rows:
        store.create(
            "customer",
            {"name": name, "signed_on": signed_on, "revenue": revenue, "segment": segment},
            principal,
        )
    store.create("customer", {"name": "Bez daty", "revenue": "3.00"}, owner)
    return owner, admin


def _groups(body):
    return [(group["key"], Decimal(group["value"])) for group in body["groups"]]


def test_analytics_cache_isolated_by_principal_and_invalidated_by_record_writes(
    blueprint, engine, seeded, monkeypatch  # noqa: F811
):
    owner, _admin = seeded
    other = RuntimePrincipal(role="owner", user_id="u-other")
    active = {"principal": owner}
    aggregate_calls = 0
    original_aggregate = RecordStore.aggregate

    def count_aggregate(self, *args, **kwargs):
        nonlocal aggregate_calls
        aggregate_calls += 1
        return original_aggregate(self, *args, **kwargs)

    monkeypatch.setattr(RecordStore, "aggregate", count_aggregate)
    client = TestClient(
        create_app(
            RuntimeConfig(
                blueprint,
                engine,
                principal_dependency=lambda: active["principal"],
                migrate_on_startup=False,
            )
        )
    )

    owner_result = client.get(URL, params={"aggregate": "count"})
    assert owner_result.status_code == 200
    assert owner_result.json()["value"] == 7
    assert owner_result.headers["cache-control"] == "no-store"
    assert client.get(URL, params={"aggregate": "count"}).json()["value"] == 7
    assert aggregate_calls == 1

    active["principal"] = other
    assert client.get(URL, params={"aggregate": "count"}).json()["value"] == 0
    assert aggregate_calls == 2
    active["principal"] = owner
    assert client.get(URL, params={"aggregate": "count"}).json()["value"] == 7
    assert aggregate_calls == 2

    store = RecordStore(blueprint, engine)
    record = store.create("customer", {"name": "Inny użytkownik"}, other)
    active["principal"] = other
    assert client.get(URL, params={"aggregate": "count"}).json()["value"] == 1
    assert aggregate_calls == 3

    store.update("customer", record["id"], {"name": "Zmieniony rekord"}, other, Scope.OWN)
    assert client.get(URL, params={"aggregate": "count"}).json()["value"] == 1
    assert aggregate_calls == 4

    store.delete("customer", record["id"], other, Scope.OWN)
    assert client.get(URL, params={"aggregate": "count"}).json()["value"] == 0
    assert aggregate_calls == 5


@pytest.mark.parametrize(
    ("interval", "expected"),
    [
        (
            "month",
            [
                ("—", 3),
                ("2025-01", 30),
                ("2025-03", 5.5),
                ("2025-04", 100),
                ("2025-12", 1),
                ("2026-01", 7),
            ],
        ),
        (
            "quarter",
            [("—", 3), ("2025-Q1", 35.5), ("2025-Q2", 100), ("2025-Q4", 1), ("2026-Q1", 7)],
        ),
        ("year", [("—", 3), ("2025", 136.5), ("2026", 7)]),
    ],
)
def test_sum_grouped_by_date_interval_uses_caller_scope(
    blueprint, engine, seeded, interval, expected  # noqa: F811
):
    owner, _admin = seeded
    response = _client(blueprint, engine, owner).get(
        URL,
        params={
            "aggregate": "sum",
            "value_field": "revenue",
            "group_by": "signed_on",
            "group_interval": interval,
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["group_interval"] == interval
    groups = _groups(body)
    # NULL dates sort first on SQLite and last on PostgreSQL; compare them separately.
    assert sorted(groups, key=lambda item: item[0] != "—") == [
        (key, Decimal(str(value))) for key, value in expected
    ]
    assert [key for key, _ in groups if key != "—"] == [
        key for key, _ in expected if key != "—"
    ]


def test_date_interval_supports_series_value_sort_filters_and_total(
    blueprint, engine, seeded  # noqa: F811
):
    owner, admin = seeded
    client = _client(blueprint, engine, admin)
    response = client.get(
        URL,
        params=[
            ("aggregate", "count"),
            ("group_by", "signed_on"),
            ("group_interval", "quarter"),
            ("series_field", "segment"),
            ("filter", '{"field": "signed_on", "operator": "gte", "value": "2025-01-01"}'),
            ("filter", '{"field": "signed_on", "operator": "lte", "value": "2025-06-30"}'),
            ("include_total", "true"),
        ],
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert [(g["key"], g["series_key"], g["value"]) for g in body["groups"]] == [
        ("2025-Q1", "a", 3),
        ("2025-Q1", "b", 1),
        ("2025-Q2", "a", 1),
    ]
    assert body["total"] == 5

    by_value = client.get(
        URL,
        params=[
            ("aggregate", "sum"),
            ("value_field", "revenue"),
            ("group_by", "signed_on"),
            ("group_interval", "year"),
            ("sort_by", "value"),
            ("sort_direction", "desc"),
            ("filter", '{"field": "signed_on", "operator": "gte", "value": "2000-01-01"}'),
        ],
    )
    assert by_value.status_code == 200, by_value.text
    assert _groups(by_value.json()) == [("2025", Decimal("1135.5")), ("2026", Decimal("7"))]


def test_day_interval_keeps_existing_daily_groups(blueprint, engine, seeded):  # noqa: F811
    owner, _admin = seeded
    response = _client(blueprint, engine, owner).get(
        URL,
        params={"group_by": "signed_on", "filter": (
            '{"field": "signed_on", "operator": "lte", "value": "2025-01-31"}'
        )},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["group_interval"] == "day"
    assert [(g["key"], g["value"]) for g in body["groups"]] == [
        ("2025-01-02", 1),
        ("2025-01-31", 1),
    ]


@pytest.mark.parametrize(
    "params",
    [
        {"group_by": "segment", "group_interval": "month"},
        {"group_by": "name", "group_interval": "year"},
        {"group_interval": "month"},
        {"group_by": "signed_on", "group_interval": "week"},
        {"group_by": "signed_on", "group_interval": "%Y"},
    ],
)
def test_date_interval_rejects_non_date_fields_and_unknown_intervals(
    blueprint, engine, seeded, params  # noqa: F811
):
    owner, _admin = seeded
    response = _client(blueprint, engine, owner).get(URL, params=params)
    assert response.status_code == 422


def test_store_rejects_date_interval_without_date_group(blueprint, engine, seeded):  # noqa: F811
    owner, _admin = seeded
    store = RecordStore(blueprint, engine)
    with pytest.raises(RecordValidationError):
        store.aggregate(
            "customer", owner, Scope.OWN, group_by="occurred_at", group_interval="month"
        )
    with pytest.raises(RecordValidationError):
        store.aggregate("customer", owner, Scope.OWN, group_interval="'; DROP TABLE x; --")


def test_xlsx_export_groups_by_date_interval_in_caller_scope(
    blueprint, engine, seeded  # noqa: F811
):
    owner, _admin = seeded
    response = _client(blueprint, engine, owner).get(
        f"{URL}/export",
        params=[
            ("aggregate", "sum"),
            ("value_field", "revenue"),
            ("group_by", "signed_on"),
            ("group_interval", "quarter"),
            ("filter", '{"field": "signed_on", "operator": "gte", "value": "2025-01-01"}'),
            ("include_total", "true"),
        ],
    )
    assert response.status_code == 200, response.text
    sheet = load_workbook(io.BytesIO(response.content), read_only=True)["Raport"]
    rows = [tuple(cell for cell in row) for row in sheet.iter_rows(values_only=True)]
    assert rows[0] == ("Podpisano (kwartał)", "Suma")
    body = [(key, Decimal(str(value))) for key, value in rows[1:-1]]
    assert body == [
        ("2025-Q1", Decimal("35.5")),
        ("2025-Q2", Decimal("100")),
        ("2025-Q4", Decimal("1")),
        ("2026-Q1", Decimal("7")),
    ]
    assert rows[-1][0] == "Ogółem"
    assert Decimal(str(rows[-1][1])) == Decimal("143.5")


@pytest.mark.parametrize(
    "params",
    [
        {"group_by": "segment", "group_interval": "month"},
        {"group_by": "signed_on", "group_interval": "week"},
    ],
)
def test_xlsx_export_rejects_invalid_date_interval(
    blueprint, engine, seeded, params  # noqa: F811
):
    owner, _admin = seeded
    response = _client(blueprint, engine, owner).get(f"{URL}/export", params=params)
    assert response.status_code == 422

