"""ENG-04 / Etap 10: historia workflow wskazuje krok, który zawiódł.

Wcześniej ślad zawierał tylko udane kroki, a błąd był widoczny wyłącznie dla
całego przebiegu. Dane są syntetyczne; baza to SQLite w pamięci.
"""

from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.pool import StaticPool

import runtime.workflows as workflows_module
from core.blueprint import (
    Blueprint,
    BlueprintMeta,
    Entity,
    EntityField,
    FieldType,
    Role,
    Workflow,
    WorkflowTrigger,
)
from runtime.permissions import RuntimePrincipal
from runtime.schema import apply_schema
from runtime.workflows import WorkflowExecutor, _workflow_runs

ADMIN = RuntimePrincipal(role="admin", user_id="u-admin")
# Wymagane pole dostaje wartość nieistniejącej zmiennej, więc zapis rekordu zawodzi.
FAILING_CREATE = {
    "type": "create_record",
    "entity": "customer",
    "values": {"name": {"ref": "variables.missing"}},
}


@pytest.fixture
def engine():
    database = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    try:
        yield database
    finally:
        database.dispose()


def _blueprint(steps: list[dict]) -> Blueprint:
    return Blueprint(
        meta=BlueprintMeta(name="Ślad błędu"),
        entities=[
            Entity(
                name="customer",
                label="Klient",
                fields=[
                    EntityField(name="name", label="Nazwa", type=FieldType.TEXT, required=True)
                ],
            )
        ],
        roles=[Role(name="admin", label="Administrator", admin=True)],
        workflows=[
            Workflow(
                id="manual_flow",
                name="Ręczny przebieg",
                trigger=WorkflowTrigger(event="manual"),
                steps=steps,
            )
        ],
    )


def _stored_steps(engine) -> list[dict]:
    with engine.connect() as connection:
        detail = connection.execute(select(_workflow_runs.c.detail)).scalar_one()
    return json.loads(detail)["steps"]


def test_failed_record_step_is_recorded_after_successful_steps(engine):
    blueprint = _blueprint(
        [
            {"type": "set_variable", "name": "label", "value": "x"},
            FAILING_CREATE,
        ]
    )
    apply_schema(engine, blueprint)
    [run] = WorkflowExecutor(blueprint, engine).dispatch(
        "manual", None, None, ADMIN, workflow_id="manual_flow"
    )

    expected = [
        {"type": "set_variable", "name": "label", "status": "success"},
        {"type": "create_record", "entity": "customer", "status": "failed"},
    ]
    assert run["status"] == "failed" and run["error"]
    assert run["steps"] == expected
    assert _stored_steps(engine) == expected


def test_failed_step_inside_branch_is_recorded_once(engine):
    blueprint = _blueprint(
        [
            {
                "type": "branch",
                "condition": {"ref": "trigger.event", "operator": "eq", "value": "manual"},
                "then_steps": [FAILING_CREATE],
            }
        ]
    )
    apply_schema(engine, blueprint)
    [run] = WorkflowExecutor(blueprint, engine).dispatch(
        "manual", None, None, ADMIN, workflow_id="manual_flow"
    )

    assert run["steps"] == [
        {"type": "branch", "status": "success"},
        {"type": "create_record", "entity": "customer", "status": "failed"},
    ]


def test_failed_integration_step_names_integration_without_payload(engine):
    blueprint = _blueprint(
        [
            {
                "type": "integration_call",
                "integration": "notify",
                "payload": {"secret_value": "syntetyczny-sekret"},
            }
        ]
    )
    apply_schema(engine, blueprint)

    def notify(payload, principal):
        raise RuntimeError("syntetyczny-sekret w błędzie providera")

    [run] = WorkflowExecutor(blueprint, engine, integrations={"notify": notify}).dispatch(
        "manual", None, None, ADMIN, workflow_id="manual_flow"
    )

    assert run["steps"] == [
        {"type": "integration_call", "integration": "notify", "status": "failed"}
    ]
    assert "syntetyczny-sekret" not in json.dumps(_stored_steps(engine))


def test_successful_run_has_no_failed_entry(engine):
    blueprint = _blueprint([{"type": "set_variable", "name": "label", "value": "x"}])
    apply_schema(engine, blueprint)
    [run] = WorkflowExecutor(blueprint, engine).dispatch(
        "manual", None, None, ADMIN, workflow_id="manual_flow"
    )

    assert run["steps"] == [{"type": "set_variable", "name": "label", "status": "success"}]


def test_timeout_before_step_starts_does_not_mark_it_failed(engine, monkeypatch):
    blueprint = _blueprint([{"type": "set_variable", "name": "label", "value": "x"}])
    apply_schema(engine, blueprint)
    monkeypatch.setattr(workflows_module, "MAX_WORKFLOW_RUNTIME_SECONDS", -1)

    [run] = WorkflowExecutor(blueprint, engine).dispatch(
        "manual", None, None, ADMIN, workflow_id="manual_flow"
    )

    assert run["status"] == "failed"
    assert run["steps"] == []
    assert _stored_steps(engine) == []


def test_step_limit_does_not_mark_rejected_step_failed(engine, monkeypatch):
    blueprint = _blueprint([{"type": "set_variable", "name": "label", "value": "x"}])
    apply_schema(engine, blueprint)
    monkeypatch.setattr(workflows_module, "MAX_EXECUTED_STEPS", 0)

    [run] = WorkflowExecutor(blueprint, engine).dispatch(
        "manual", None, None, ADMIN, workflow_id="manual_flow"
    )

    assert run["status"] == "failed"
    assert run["steps"] == []
    assert _stored_steps(engine) == []
