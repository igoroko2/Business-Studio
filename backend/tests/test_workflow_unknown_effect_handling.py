"""ENG-04 follow-up (#212): unknown outcomes are never handled by ``try_catch`` and
a late worker never replaces a recorded effect result. SQLite and PostgreSQL 16."""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

import runtime.workflows as workflows_module
from core.blueprint import Blueprint, BlueprintMeta, Role, Workflow, WorkflowTrigger
from runtime.rest_integrations import RestConnectionError
from runtime.schema import apply_schema
from runtime.workflow_queue import (
    _effects,
    begin_external_workflow_effect,
    complete_workflow_effect,
    ensure_workflow_queue_tables,
)
from runtime.workflows import WorkflowExecutor
from tests import test_workflow_unknown_effects as base
from tests.test_workflow_unknown_effects import ADMIN, _Mailer, _WorkerCrash

engine = base.engine


def _blueprint() -> Blueprint:
    return Blueprint(
        meta=BlueprintMeta(name="Unknown effects in try_catch"),
        roles=[Role(name="admin", label="Administrator", admin=True)],
        workflows=[
            Workflow(
                id="charge",
                name="Obciąż kartę",
                trigger=WorkflowTrigger(event="manual"),
                steps=[
                    {
                        "type": "try_catch",
                        "try_steps": [
                            {
                                "type": "integration_call",
                                "integration": "payments",
                                "payload": {"amount": "10.00"},
                            }
                        ],
                        "catch_steps": [
                            {
                                "type": "integration_call",
                                "integration": "compensation",
                                "payload": {"reason": "{{ error }}"},
                            }
                        ],
                    }
                ],
            )
        ],
    )


def _setup(engine, payments, compensation):
    blueprint = _blueprint()
    apply_schema(engine, blueprint)
    integrations = {"payments": payments, "compensation": compensation}
    executor = WorkflowExecutor(blueprint, engine, integrations=integrations)
    now = datetime.now(UTC).replace(microsecond=0)
    with engine.begin() as connection:
        executor.queue.enqueue(
            connection,
            event="manual",
            entity=None,
            record=None,
            role=ADMIN.role,
            user_id=ADMIN.user_id,
            workflow_ids=["charge"],
            blueprint_fingerprint=executor.fingerprint,
            now=now,
        )
    return blueprint, integrations, executor, now


def test_unknown_outcome_inside_try_catch_fails_job_without_compensation(engine):
    payments = _Mailer(failures=[TimeoutError("synthetic read timeout")])
    compensation = _Mailer()
    _blueprint_, _integrations, executor, now = _setup(engine, payments, compensation)

    result = executor.run_next_job(now=now)

    assert result["status"] == "failed"
    [job] = executor.queue.list_jobs()
    assert job["status"] == "failed"
    assert job["unknown_effects"] == 1
    assert compensation.calls == []  # compensation would assume nothing was charged
    assert executor.run_next_job(now=now + timedelta(hours=2)) is None
    assert len(payments.calls) == 1


def test_recovered_in_flight_call_inside_try_catch_stays_unresolved(engine, monkeypatch):
    payments = _Mailer()
    compensation = _Mailer()
    blueprint, integrations, executor, now = _setup(engine, payments, compensation)

    def crash(*_args, **_kwargs):
        raise _WorkerCrash("killed after provider success")

    with monkeypatch.context() as patch:
        patch.setattr(workflows_module, "complete_workflow_effect", crash)
        with pytest.raises(_WorkerCrash):
            executor.run_next_job(now=now)

    after_lease = now + timedelta(seconds=executor.queue.lease_seconds + 1)
    recovered = WorkflowExecutor(blueprint, engine, integrations=integrations)
    result = recovered.run_next_job(now=after_lease)

    assert result["status"] == "failed"
    [job] = recovered.queue.list_jobs()
    assert job["unknown_effects"] == 1
    assert compensation.calls == []
    assert len(payments.calls) == 1


def test_definite_failure_inside_try_catch_is_still_handled(engine):
    payments = _Mailer(failures=[RestConnectionError("synthetic connect refused")])
    compensation = _Mailer()
    _blueprint_, _integrations, executor, now = _setup(engine, payments, compensation)

    result = executor.run_next_job(now=now)

    assert result["status"] == "completed"
    assert len(compensation.calls) == 1
    [job] = executor.queue.list_jobs()
    assert job.get("unknown_effects", 0) == 0


def _effect(engine, key):
    with engine.connect() as connection:
        return connection.execute(
            select(_effects.c.result, _effects.c.completed).where(
                _effects.c.idempotency_key == key
            )
        ).one()


def test_completion_never_replaces_a_recorded_result(engine):
    ensure_workflow_queue_tables(engine)
    with engine.begin() as connection:
        begin_external_workflow_effect(connection, idempotency_key="k", operation="op")
    with engine.begin() as connection:
        assert complete_workflow_effect(connection, idempotency_key="k", result={"v": 2})
    with engine.begin() as connection:
        assert not complete_workflow_effect(connection, idempotency_key="k", result={"v": 1})
    result, completed = _effect(engine, "k")
    assert completed and "2" in result and "1" not in result


def test_late_worker_returns_the_result_recorded_by_its_replacement(engine):
    """Worker A's retry-safe call outlives its lease; worker B repeats and records it."""
    apply_schema(engine, _blueprint())
    executor = WorkflowExecutor(_blueprint(), engine, integrations={})
    key = "workflow-job:1:charge:0"
    responses = []

    class _Provider:
        workflow_retry_safe = True

        def __call__(self, payload, principal, *, idempotency_key, timeout_seconds):
            responses.append(idempotency_key)
            if len(responses) == 1:
                # While A's call is still running, B takes over and completes the step.
                replacement = executor._call_recorded_integration(
                    self, payload, principal, key, deadline, "integration:payments"
                )
                assert replacement == {"response": "from B"}
                return {"response": "from A (late)"}
            return {"response": "from B"}

    deadline = time.monotonic() + 30
    late = executor._call_recorded_integration(
        _Provider(), {}, ADMIN, key, deadline, "integration:payments"
    )

    assert late == {"response": "from B"}
    result, completed = _effect(engine, key)
    assert completed and "from B" in result and "late" not in result
