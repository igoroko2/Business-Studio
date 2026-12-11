"""Stage 11: server-side PDF for grouped reports and report schedule snapshots.

PDF output must keep the same authorization, `own` scope and filters as the JSON and
XLSX endpoints, render only plain text (no markup, links or scripts), stay within
input/page/size bounds, and work offline with the bundled font.
"""

from __future__ import annotations

import asyncio
import io
import json
from datetime import datetime, timedelta

import pypdf
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from core.blueprint import (
    Action,
    EntityField,
    FieldType,
    Page,
    Permission,
    Scope,
    ViewNode,
)
from runtime.api import RuntimeConfig
from runtime.permissions import RuntimePrincipal
from runtime.records import RecordStore
from runtime.report_pdf import MAX_PDF_ROWS, ReportPdfError, render_grouped_pdf
from runtime.report_schedules import ReportScheduleManager
from runtime.schema import apply_schema
from studio.app import create_app
from tests import test_runtime as base

blueprint = base.blueprint
engine = base.engine
OWNER = RuntimePrincipal(role="owner", user_id="u-1")
OTHER_OWNER = RuntimePrincipal(role="owner", user_id="u-2")
ADMIN = RuntimePrincipal(role="admin", user_id="u-admin")
UNSAFE_NAMES = (b"/JavaScript", b"/URI", b"/Launch", b"/EmbeddedFile", b"/OpenAction")


def _pages_text(content: bytes) -> list[str]:
    reader = pypdf.PdfReader(io.BytesIO(content))
    return [page.extract_text() for page in reader.pages]


# --- renderer ------------------------------------------------------------------------


def test_pdf_renders_unicode_as_plain_text_without_active_content():
    content = render_grouped_pdf(
        [
            {"key": "Zażółć gęślą jaźń", "value": "12.5000"},
            {"key": '<a href="https://example.invalid">=HYPERLINK("x")</a>', "value": 3},
            {"key": "Line\r\nBreak\x00Null‮RTL", "value": None},
            {"key": "Привет Ελληνικά", "value": True},
        ],
        group_label="Nazwa",
        aggregate_label="Suma",
        total_value="15.5000",
        include_total=True,
        title="<script>alert(1)</script> Raport",
        generated_at="2026-12-11T10:00:00+00:00",
    )

    assert content.startswith(b"%PDF-")
    [page] = _pages_text(content)
    lines = page.splitlines()
    assert lines[0] == "<script>alert(1)</script> Raport"
    assert "Wygenerowano: 2026-12-11T10:00:00+00:00" in lines
    assert "Nazwa Suma" in lines
    assert "Zażółć gęślą jaźń 12.5000" in lines
    assert '<a href="https://example.invalid">=HYPERLINK("x")</a> 3' in lines
    # Control and bidi-override characters are flattened to spaces: one line per row.
    assert any(line.startswith("Line  Break Null RTL") for line in lines)
    assert "Привет Ελληνικά Tak" in lines
    assert "Ogółem 15.5000" in lines
    for marker in UNSAFE_NAMES:
        assert marker not in content
    reader = pypdf.PdfReader(io.BytesIO(content))
    catalog = reader.trailer["/Root"]
    assert not {"/OpenAction", "/AA", "/Names", "/AcroForm"} & set(catalog.keys())
    assert all("/Annots" not in page and "/AA" not in page for page in reader.pages)


def test_pdf_is_deterministic_and_keeps_series_column():
    groups = [
        {"key": "2026-01", "series_key": "open", "value": 2},
        {"key": "2026-01", "series_key": "done", "value": 1},
    ]
    kwargs = {"group_label": "Miesiąc", "series_label": "Status", "aggregate_label": "Liczba"}
    first = render_grouped_pdf(groups, **kwargs)
    assert first == render_grouped_pdf(groups, **kwargs)
    [page] = _pages_text(first)
    assert "Miesiąc Status Liczba" in page.splitlines()
    assert "2026-01 open 2" in page.splitlines()


def test_long_cells_are_truncated_to_the_column():
    content = render_grouped_pdf(
        [{"key": "x" * 5_000, "value": "1"}], group_label="G", aggregate_label="V"
    )
    [page] = _pages_text(content)
    row = next(line for line in page.splitlines() if line.startswith("x"))
    assert row.endswith("… 1")
    assert len(row) < 200


def test_many_rows_paginate_with_repeated_header():
    groups = [{"key": f"Grupa {index}", "value": index} for index in range(120)]
    pages = _pages_text(
        render_grouped_pdf(groups, group_label="Grupa", aggregate_label="Wartość")
    )
    assert len(pages) >= 3
    assert all("Grupa Wartość" in page.splitlines() for page in pages)
    assert pages[-1].splitlines()[-1] == f"Strona {len(pages)}"
    assert "Grupa 119 119" in pages[-1]


def test_input_bounds_are_enforced():
    with pytest.raises(ReportPdfError):
        render_grouped_pdf(
            ({"key": str(index), "value": index} for index in range(MAX_PDF_ROWS + 1)),
            group_label="G",
            aggregate_label="V",
        )


# --- grouped analytics endpoint -------------------------------------------------------


def _analytics_setup(blueprint, engine):
    analytics_blueprint = blueprint.model_copy(deep=True)
    task = next(entity for entity in analytics_blueprint.entities if entity.name == "task")
    task.fields.append(EntityField(name="amount", label="Kwota", type=FieldType.DECIMAL))
    owner_role = next(role for role in analytics_blueprint.roles if role.name == "owner")
    owner_role.permissions.append(
        Permission(entity="task", actions=[Action.READ], scope=Scope.OWN)
    )
    apply_schema(engine, analytics_blueprint)
    store = RecordStore(analytics_blueprint, engine)
    store.create("task", {"title": "Własne otwarte", "status": "open", "amount": "12.5"}, OWNER)
    store.create("task", {"title": "Własne zamknięte", "status": "done", "amount": "3"}, OWNER)
    store.create("task", {"title": "Cudze", "status": "open", "amount": "90"}, ADMIN)
    return analytics_blueprint


def _client(blueprint, engine, principal: RuntimePrincipal) -> TestClient:
    return TestClient(
        create_app(
            RuntimeConfig(
                blueprint, engine, principal_dependency=lambda: principal, migrate_on_startup=False
            )
        )
    )


def test_grouped_report_pdf_keeps_own_scope_and_filters(blueprint, engine):
    analytics_blueprint = _analytics_setup(blueprint, engine)
    client = _client(analytics_blueprint, engine, OWNER)

    response = client.get(
        "/api/runtime/analytics/task/export",
        params=[
            ("format", "pdf"),
            ("aggregate", "sum"),
            ("value_field", "amount"),
            ("group_by", "title"),
            ("include_total", "true"),
            ("filter", json.dumps({"field": "status", "operator": "equals", "value": "open"})),
        ],
    )

    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["content-disposition"] == 'attachment; filename="raport.pdf"'
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    [page] = _pages_text(response.content)
    lines = page.splitlines()
    assert lines[0] == "Zadanie: Suma"
    assert "Tytuł Suma" in lines
    assert any(line.startswith("Własne otwarte 12.5") for line in lines)
    assert not any("Własne zamknięte" in line for line in lines)  # filtered out
    assert not any("Cudze" in line for line in lines)  # outside own scope
    assert any(line.startswith("Ogółem 12.5") for line in lines)

    # XLSX stays the default format of the same endpoint.
    default = client.get("/api/runtime/analytics/task/export", params={"group_by": "title"})
    assert default.headers["content-type"].startswith("application/vnd.openxmlformats")
    assert default.headers["content-disposition"] == 'attachment; filename="raport.xlsx"'


def test_grouped_report_pdf_is_denied_without_read_permission(blueprint, engine):
    analytics_blueprint = _analytics_setup(blueprint, engine)
    reader = _client(analytics_blueprint, engine, RuntimePrincipal(role="reader", user_id="u-9"))
    denied = reader.get(
        "/api/runtime/analytics/task/export", params={"group_by": "title", "format": "pdf"}
    )
    assert denied.status_code == 403
    unknown_format = _client(analytics_blueprint, engine, OWNER).get(
        "/api/runtime/analytics/task/export", params={"group_by": "title", "format": "html"}
    )
    assert unknown_format.status_code == 422


# --- schedule snapshot endpoint -------------------------------------------------------


def test_schedule_snapshot_pdf_uses_snapshot_and_schedule_access(blueprint, engine, monkeypatch):
    async def idle_scheduler(*_args, **_kwargs):
        await asyncio.Event().wait()

    monkeypatch.setattr("studio.app._workflow_scheduler_loop", idle_scheduler)
    scheduled_blueprint = blueprint.model_copy(deep=True)
    customer = scheduled_blueprint.entity("customer")
    assert customer is not None
    customer.fields.append(EntityField(name="amount", label="Kwota", type=FieldType.DECIMAL))
    owner_role = next(role for role in scheduled_blueprint.roles if role.name == "owner")
    owner_role.pages = ["dashboard"]
    owner_role.permissions.append(
        Permission(entity="customer", actions=[Action.READ, Action.CREATE], scope=Scope.OWN)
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
                            "title": "Klienci – sprzedaż",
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
    store.create("customer", {"name": "Łódzka Spółka", "amount": "12.5000"}, OWNER)
    store.create("customer", {"name": "Klient innej osoby", "amount": "90.0000"}, OTHER_OWNER)
    active = {"principal": OWNER}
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

    manager = ReportScheduleManager(scheduled_blueprint, engine)
    due = datetime.fromisoformat(schedule["next_run_at"]) + timedelta(seconds=1)
    [run_id] = manager.enqueue_due(now=due)
    assert manager.run_next(now=due + timedelta(seconds=1))["status"] == "completed"
    snapshot = manager.history(schedule["id"])[0]["result"]
    # Data added after the snapshot must not appear in its export.
    store.create("customer", {"name": "Dodany po migawce", "amount": "1.0000"}, OWNER)
    export_path = f"/api/runtime/reports/schedules/{schedule['id']}/runs/{run_id}/export"

    with TestClient(create_app(config, serve_builder_ui=False)) as client:
        response = client.get(export_path, params={"format": "pdf"})
        assert response.status_code == 200, response.text
        assert response.headers["content-type"] == "application/pdf"
        assert (
            response.headers["content-disposition"]
            == 'attachment; filename="migawka-raportu.pdf"'
        )
        active["principal"] = OTHER_OWNER
        assert client.get(export_path, params={"format": "pdf"}).status_code == 404

    [page] = _pages_text(response.content)
    lines = page.splitlines()
    assert lines[0] == "Klienci – sprzedaż"
    assert f"Wygenerowano: {snapshot['generated_at']}" in lines
    assert "Łódzka Spółka 12.5000" in lines
    assert "Ogółem 12.5000" in lines
    assert not any("innej osoby" in line or "po migawce" in line for line in lines)

    with engine.begin() as connection:
        connection.execute(
            text("UPDATE business_studio_report_runs SET result = :result WHERE id = :run_id"),
            {"result": json.dumps({"groups": ["malformed"]}), "run_id": run_id},
        )
    active["principal"] = OWNER
    with TestClient(create_app(config, serve_builder_ui=False)) as client:
        assert client.get(export_path, params={"format": "pdf"}).status_code == 409
