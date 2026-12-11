"""ENG-04: a worker that lost its job lease must not call further external providers.

When the heartbeat cannot renew the lease (e.g. a database outage longer than the
lease), another worker may claim the job after ``lease_until`` and run it again.
The first worker used to continue and call every remaining provider, so both
workers performed the same external operations concurrently. Each durable
integration call now first checks that this worker still owns the running job.

Only synthetic data is used. PostgreSQL runs only against ``TEST_DATABASE_URL``.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine, update
from sqlalchemy.engine import Engine
from sqlalchemy.pool import StaticPool

from core.blueprint import Blueprint, BlueprintMeta, Role, Workflow, WorkflowTrigger
from runtime.permissions import RuntimePrincipal
from runtime.schema import apply_schema
from runtime.workflow_queue import _jobs
from runtime.workflows import WorkflowExecutor

ADMIN = RuntimePrincipal(role="admin", user_id="u-admin")


@pytest.fixture(params=["sqlite", "postgresql"])
def engine(request) -> Iterator[Engine]:
    if request.param == "postgresql":
        yield request.getfixturevalue("postgres_engine")
        return
    database = create_engine(
        "sqlite+pysqlite:///:memory:",
        future=True,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    try:
        yield database
    finally:
        database.dispose()


@pytest.fixture
def blueprint() -> Blueprint:
    return Blueprint(
        meta=BlueprintMeta(name="Lease guard"),
        roles=[Role(name="admin", label="Administrator", admin=True)],
        workflows=[
            Workflow(
                id="two_calls",
                name="Dwa wywołania",
                trigger=WorkflowTrigger(event="manual"),
                steps=[
                    {"type": "integration_call", "integration": "first", "payload": {}},
                    {"type": "integration_call", "integration": "second", "payload": {}},
                ],
            )
        ],
    )


def _enqueue(executor: WorkflowExecutor, engine: Engine) -> int:
    with engine.begin() as connection:
        job_id = executor.queue.enqueue(
            connection,
            event="manual",
            entity=None,
            record=None,
            role=ADMIN.role,
            user_id=ADMIN.user_id,
            workflow_ids=["two_calls"],
            blueprint_fingerprint=executor.fingerprint,
            now=datetime.now(UTC),
        )
    assert job_id is not None
    return job_id


def test_worker_that_lost_its_lease_does_not_call_remaining_providers(blueprint, engine):
    apply_schema(engine, blueprint)
    calls: list[str] = []

    def first(payload, principal, *, idempotency_key, timeout_seconds):
        calls.append("first")
        # Another worker claims the job while this one is still running it.
        with engine.begin() as connection:
            connection.execute(update(_jobs).values(lease_owner="other-worker"))
        return {}

    def second(payload, principal, *, idempotency_key, timeout_seconds):
        calls.append("second")
        return {}

    executor = WorkflowExecutor(
        blueprint, engine, integrations={"first": first, "second": second}
    )
    _enqueue(executor, engine)

    result = executor.run_next_job()

    assert calls == ["first"]
    assert result is not None and result["status"] == "lost_lease"
    [job] = executor.queue.list_jobs()
    assert job["status"] == "running"  # still owned by the other worker


def test_worker_that_keeps_its_lease_runs_every_provider(blueprint, engine):
    apply_schema(engine, blueprint)
    calls: list[str] = []

    def provider(name):
        def call(payload, principal, *, idempotency_key, timeout_seconds):
            calls.append(name)
            return {}

        return call

    executor = WorkflowExecutor(
        blueprint, engine, integrations={"first": provider("first"), "second": provider("second")}
    )
    job_id = _enqueue(executor, engine)

    result = executor.run_next_job()

    assert calls == ["first", "second"]
    assert result is not None and result["status"] == "completed"
    assert executor.queue.job_statuses([job_id]) == {job_id: "completed"}


def test_lease_check_is_not_applied_to_inline_runs(blueprint, engine):
    apply_schema(engine, blueprint)
    calls: list[str] = []

    def call(payload, principal):
        calls.append("call")
        return {}

    executor = WorkflowExecutor(blueprint, engine, integrations={"first": call, "second": call})
    [run] = executor.dispatch("manual", None, None, ADMIN, workflow_id="two_calls")

    assert run["status"] == "success" and calls == ["call", "call"]
