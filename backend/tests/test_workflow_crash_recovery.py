"""ENG-04: crash and recovery of scheduled workflow jobs on SQLite and PostgreSQL.

A process crash is simulated with ``_WorkerCrash`` (a ``BaseException``), which the
executor does not handle, so the job is left exactly as a killed worker would leave
it: ``running`` with a lease and without ``complete``/``fail_or_retry``. A second
executor (another worker id) then takes over after the lease expires.

Semantics checked here:
- a due schedule is either still due or durably queued; a crash never loses it, and
  re-running the scheduler for the same slot does not queue it twice;
- internal Runtime writes are applied once (idempotency key + effect table);
- external provider calls: a provider that deduplicates by idempotency key is called
  again with the same key after a crash (at-least-once, deduplicated by the provider);
  any other provider is not called again and the job fails as "outcome unknown"
  (at-most-once until an administrator releases it, see
  test_workflow_unknown_effects.py).

Only synthetic data is used. PostgreSQL runs only against ``TEST_DATABASE_URL``.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine, event, update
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
    Workflow,
    WorkflowTrigger,
)
from runtime.permissions import RuntimePermissionOverride, RuntimePrincipal
from runtime.schema import apply_schema
from runtime.workflows import WorkflowExecutor, _workflow_schedules

ADMIN = RuntimePrincipal(role="admin", user_id="u-admin")


class _WorkerCrash(BaseException):
    """Stands in for the worker process dying mid-job."""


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

    @event.listens_for(database, "connect")
    def enable_foreign_keys(dbapi_connection, _record):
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
        meta=BlueprintMeta(name="Crash recovery"),
        entities=[
            Entity(
                name="customer",
                label="Klient",
                fields=[EntityField(name="name", label="Nazwa", type=FieldType.TEXT)],
            )
        ],
        roles=[Role(name="admin", label="Administrator", admin=True)],
        workflows=[
            Workflow(
                id="nightly",
                name="Nocny import",
                trigger=WorkflowTrigger(event="scheduled", interval_seconds=60),
                run_as_role="admin",
                steps=[
                    {
                        "type": "create_record",
                        "entity": "customer",
                        "values": {"name": "Z harmonogramu"},
                    },
                    {
                        "type": "integration_call",
                        "integration": "notify",
                        "payload": {"kind": "synthetic"},
                    },
                ],
            )
        ],
    )


class _Provider:
    """Synthetic external provider; deduplicates idempotency keys only when told so."""

    def __init__(self, *, crash_first_call: bool, deduplicates: bool = False) -> None:
        self.calls: list[str] = []
        self.crash_first_call = crash_first_call
        self.workflow_retry_safe = deduplicates

    def __call__(self, payload, principal, *, idempotency_key, timeout_seconds):
        self.calls.append(idempotency_key)
        if self.crash_first_call and len(self.calls) == 1:
            raise _WorkerCrash("worker killed after the provider accepted the call")
        return {"accepted": True}


def _executor(blueprint: Blueprint, engine: Engine, provider: _Provider) -> WorkflowExecutor:
    return WorkflowExecutor(blueprint, engine, integrations={"notify": provider})


def _due_schedule(engine: Engine, executor: WorkflowExecutor, due: datetime) -> None:
    """Install the schedule and make it due at ``due`` (synthetic time)."""
    executor.run_due_schedules(now=due - timedelta(days=1))
    with engine.begin() as connection:
        connection.execute(update(_workflow_schedules).values(next_run_at=due))


def _customers(executor: WorkflowExecutor) -> list[str]:
    return [row["name"] for row in executor.records.list("customer", ADMIN, Scope.ALL)]


def test_crash_after_scheduling_does_not_lose_or_duplicate_the_run(blueprint, engine):
    apply_schema(engine, blueprint)
    provider = _Provider(crash_first_call=False)
    first_worker = _executor(blueprint, engine, provider)
    due = datetime.now(UTC).replace(microsecond=0)
    _due_schedule(engine, first_worker, due)

    queued = first_worker.run_due_schedules(now=due)
    assert [item["workflow_id"] for item in queued] == ["nightly"]
    # The worker dies here, before running the job. A fresh worker sees it in the queue.
    second_worker = _executor(blueprint, engine, provider)
    assert second_worker.run_due_schedules(now=due) == []
    result = second_worker.run_next_job(now=due)

    assert result is not None and result["status"] == "completed"
    assert _customers(second_worker) == ["Z harmonogramu"]
    assert len(provider.calls) == 1
    assert second_worker.run_next_job(now=due) is None


def test_queued_workflow_rechecks_current_account_permissions(engine):
    blueprint = Blueprint(
        meta=BlueprintMeta(name="Current permission check"),
        entities=[
            Entity(
                name="source",
                label="Źródło",
                fields=[EntityField(name="name", label="Nazwa", type=FieldType.TEXT)],
            ),
            Entity(
                name="target",
                label="Cel",
                fields=[EntityField(name="name", label="Nazwa", type=FieldType.TEXT)],
            ),
        ],
        roles=[
            Role(
                name="worker",
                label="Pracownik",
                permissions=[
                    Permission(entity="source", actions=[Action.CREATE]),
                    Permission(entity="target", actions=[Action.CREATE]),
                ],
            )
        ],
        workflows=[
            Workflow(
                id="create_target",
                name="Utwórz cel",
                trigger=WorkflowTrigger(event="record.created", entity="source"),
                steps=[
                    {"type": "create_record", "entity": "target", "values": {"name": "job"}}
                ],
            )
        ],
    )
    apply_schema(engine, blueprint)
    current_permission = RuntimePermissionOverride(
        resource_type="entity",
        resource_name="target",
        action="create",
        effect="deny",
    )
    executor = WorkflowExecutor(
        blueprint,
        engine,
        principal_loader=lambda role, user_id: RuntimePrincipal(
            role=role,
            user_id=user_id,
            permission_overrides=(current_permission,),
        ),
    )
    executor.records.create(
        "source", {"name": "event"}, RuntimePrincipal(role="worker", user_id="u-1")
    )

    result = executor.run_next_job()

    assert result is not None and result["status"] == "failed"
    assert result["runs"][0]["steps"][0]["status"] == "failed"
    assert executor.records.list("target", ADMIN, Scope.ALL) == []


def test_crash_inside_scheduler_transaction_keeps_the_slot_due(blueprint, engine, monkeypatch):
    apply_schema(engine, blueprint)
    provider = _Provider(crash_first_call=False)
    worker = _executor(blueprint, engine, provider)
    due = datetime.now(UTC).replace(microsecond=0)
    _due_schedule(engine, worker, due)

    def crash(*_args, **_kwargs):
        raise _WorkerCrash("killed while enqueueing")

    with monkeypatch.context() as patch:
        patch.setattr(worker.queue, "enqueue_scheduled", crash)
        with pytest.raises(_WorkerCrash):
            worker.run_due_schedules(now=due)

    # The schedule advance rolled back with the failed enqueue: the slot is still due.
    assert worker.queue.list_jobs() == []
    recovered = _executor(blueprint, engine, provider)
    assert [item["workflow_id"] for item in recovered.run_due_schedules(now=due)] == ["nightly"]
    assert recovered.run_next_job(now=due)["status"] == "completed"
    assert _customers(recovered) == ["Z harmonogramu"]


def test_crash_mid_job_is_recovered_once_for_internal_writes(blueprint, engine):
    apply_schema(engine, blueprint)
    provider = _Provider(crash_first_call=True, deduplicates=True)
    first_worker = _executor(blueprint, engine, provider)
    due = datetime.now(UTC).replace(microsecond=0)
    _due_schedule(engine, first_worker, due)
    first_worker.run_due_schedules(now=due)

    with pytest.raises(_WorkerCrash):
        first_worker.run_next_job(now=due)

    [job] = first_worker.queue.list_jobs()
    assert job["status"] == "running"
    # The record step committed before the crash.
    assert _customers(first_worker) == ["Z harmonogramu"]

    second_worker = _executor(blueprint, engine, provider)
    # Still leased by the dead worker: nobody may take it yet.
    assert second_worker.run_next_job(now=due + timedelta(seconds=1)) is None
    after_lease = due + timedelta(seconds=second_worker.queue.lease_seconds + 1)
    recovered = second_worker.run_next_job(now=after_lease)

    assert recovered is not None and recovered["status"] == "completed"
    [job] = second_worker.queue.list_jobs()
    assert job["status"] == "completed" and job["attempts"] == 2
    # Internal write: exactly once, replayed from the effect table.
    assert _customers(second_worker) == ["Z harmonogramu"]
    # Deduplicating provider: at-least-once, repeated with the same idempotency key.
    assert len(provider.calls) == 2 and provider.calls[0] == provider.calls[1]
    assert provider.calls[0].startswith(f"workflow-job:{job['id']}:nightly:")


def test_crash_mid_job_does_not_repeat_non_deduplicating_call(blueprint, engine):
    apply_schema(engine, blueprint)
    provider = _Provider(crash_first_call=True)
    first_worker = _executor(blueprint, engine, provider)
    due = datetime.now(UTC).replace(microsecond=0)
    _due_schedule(engine, first_worker, due)
    first_worker.run_due_schedules(now=due)
    with pytest.raises(_WorkerCrash):
        first_worker.run_next_job(now=due)

    second_worker = _executor(blueprint, engine, provider)
    after_lease = due + timedelta(seconds=second_worker.queue.lease_seconds + 1)
    recovered = second_worker.run_next_job(now=after_lease)

    # The provider may already have acted: it is not called again, the job stops.
    assert recovered is not None and recovered["status"] == "failed"
    assert len(provider.calls) == 1
    [job] = second_worker.queue.list_jobs()
    assert job["status"] == "failed" and job["unknown_effects"] == 1
    assert "nieznany" in job["last_error"]
    assert _customers(second_worker) == ["Z harmonogramu"]
