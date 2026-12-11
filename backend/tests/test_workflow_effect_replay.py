"""ENG-04: a retried workflow job must not repeat external calls that already succeeded.

A job is retried as a whole: after a retryable failure (``TimeoutError``,
``ConnectionError``, ``OSError``, ``SQLAlchemyError``) every step runs again with the
same idempotency keys. Internal Runtime writes are replayed from the effect table.
An integration call that already returned successfully must be replayed from the same
table, so a provider that ignores ``Idempotency-Key`` does not receive a duplicate
(e.g. a second e-mail or a second payment).

A worker that dies after the provider accepted the call but before its result was
recorded is covered in test_workflow_unknown_effects.py.

Only synthetic data is used. PostgreSQL runs only against ``TEST_DATABASE_URL``.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.engine import Engine
from sqlalchemy.pool import StaticPool

from core.blueprint import (
    Blueprint,
    BlueprintMeta,
    Entity,
    EntityField,
    FieldType,
    Role,
    Scope,
    Workflow,
    WorkflowTrigger,
)
from runtime.permissions import RuntimePrincipal
from runtime.schema import apply_schema
from runtime.workflow_queue import _effects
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
        meta=BlueprintMeta(name="Effect replay"),
        entities=[
            Entity(
                name="ticket",
                label="Zgłoszenie",
                fields=[EntityField(name="name", label="Nazwa", type=FieldType.TEXT)],
            )
        ],
        roles=[Role(name="admin", label="Administrator", admin=True)],
        workflows=[
            Workflow(
                id="notify_then_sync",
                name="Powiadom i synchronizuj",
                trigger=WorkflowTrigger(event="manual"),
                steps=[
                    {
                        "type": "integration_call",
                        "integration": "mailer",
                        "payload": {"to": "klient@example.test"},
                        "result_variable": "notice",
                    },
                    {
                        "type": "integration_call",
                        "integration": "crm_sync",
                        "payload": {"message_id": {"ref": "variables.notice.message_id"}},
                    },
                    {
                        "type": "create_record",
                        "entity": "ticket",
                        "values": {"name": {"ref": "variables.notice.message_id"}},
                    },
                ],
            )
        ],
    )


class _Mailer:
    """Synthetic provider that ignores the idempotency key: every call is a new e-mail."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def __call__(self, payload, principal, *, idempotency_key, timeout_seconds):
        self.calls.append(idempotency_key)
        return {"message_id": f"msg-{len(self.calls)}"}


class _FlakySync:
    """Synthetic provider whose first call times out (a transient, retryable failure).

    It deduplicates by ``idempotency_key``, so a call with an unknown outcome may be
    repeated with the same key (see test_workflow_unknown_effects.py for the
    non-deduplicating case).
    """

    workflow_retry_safe = True

    def __init__(self) -> None:
        self.payloads: list[dict] = []
        self.keys: list[str] = []

    def __call__(self, payload, principal, *, idempotency_key, timeout_seconds):
        self.payloads.append(dict(payload))
        self.keys.append(idempotency_key)
        if len(self.payloads) == 1:
            raise TimeoutError("synthetic upstream timeout")
        return {"synced": True}


def _enqueue(executor: WorkflowExecutor, engine: Engine, now: datetime) -> int:
    with engine.begin() as connection:
        job_id = executor.queue.enqueue(
            connection,
            event="manual",
            entity=None,
            record=None,
            role=ADMIN.role,
            user_id=ADMIN.user_id,
            workflow_ids=["notify_then_sync"],
            blueprint_fingerprint=executor.fingerprint,
            now=now,
        )
    assert job_id is not None
    return job_id


def _executor(blueprint: Blueprint, engine: Engine, mailer, sync) -> WorkflowExecutor:
    return WorkflowExecutor(
        blueprint, engine, integrations={"mailer": mailer, "crm_sync": sync}
    )


def test_retry_after_later_step_timeout_does_not_repeat_successful_call(blueprint, engine):
    apply_schema(engine, blueprint)
    mailer, sync = _Mailer(), _FlakySync()
    executor = _executor(blueprint, engine, mailer, sync)
    now = datetime.now(UTC).replace(microsecond=0)
    job_id = _enqueue(executor, engine, now)

    first = executor.run_next_job(now=now)
    assert first is not None and first["status"] == "pending"  # retry scheduled
    assert len(mailer.calls) == 1

    retried = executor.run_next_job(now=now + timedelta(hours=2))
    assert retried is not None and retried["status"] == "completed"

    # The e-mail already accepted by the provider is not sent again on retry.
    assert len(mailer.calls) == 1
    # Later steps see the recorded result of the replayed call.
    assert sync.payloads == [{"message_id": "msg-1"}, {"message_id": "msg-1"}]
    names = [row["name"] for row in executor.records.list("ticket", ADMIN, Scope.ALL)]
    assert names == ["msg-1"]
    [job] = executor.queue.list_jobs()
    assert job["id"] == job_id and job["attempts"] == 2


def test_failed_call_is_not_recorded_and_is_retried_with_same_key(blueprint, engine):
    apply_schema(engine, blueprint)
    mailer, sync = _Mailer(), _FlakySync()
    executor = _executor(blueprint, engine, mailer, sync)
    now = datetime.now(UTC).replace(microsecond=0)
    _enqueue(executor, engine, now)

    executor.run_next_job(now=now)
    executor.run_next_job(now=now + timedelta(hours=2))

    # The timed-out call had no recorded result, so it ran again with the same key.
    with engine.connect() as connection:
        rows = connection.execute(
            select(_effects.c.idempotency_key, _effects.c.operation, _effects.c.completed)
        ).all()
    integration_rows = [row for row in rows if re.fullmatch(r"i[a-f0-9]{31}", row.operation)]
    assert len(integration_rows) == 2
    assert all(row.completed for row in integration_rows)
    assert len(sync.payloads) == 2
    assert sync.keys[0] == sync.keys[1]


def test_integration_effect_fingerprint_is_bound_to_principal():
    from core.blueprint import IntegrationCallStep

    step = IntegrationCallStep(
        type="integration_call", integration="crm_sync", payload={"customer_id": "secret"}
    )
    first = WorkflowExecutor._integration_effect_operation(
        step, {"customer_id": "secret"}, RuntimePrincipal(role="admin", user_id="user-a")
    )
    second = WorkflowExecutor._integration_effect_operation(
        step, {"customer_id": "secret"}, RuntimePrincipal(role="admin", user_id="user-b")
    )

    assert first != second
    assert "secret" not in first and "user-a" not in first


def test_retry_fails_closed_when_iteration_input_shifts_to_another_effect_key(blueprint, engine):
    from core.blueprint import (
        ForEachStep,
        IntegrationCallStep,
        QueryRecordsStep,
        WorkflowValueReference,
    )

    blueprint = Blueprint(
        meta=BlueprintMeta(name="Effect replay changed input"),
        entities=blueprint.entities,
        roles=blueprint.roles,
        workflows=[
            Workflow(
                id="notify_then_sync",
                name="Powiadom i synchronizuj",
                trigger=WorkflowTrigger(event="manual"),
                steps=[
                    QueryRecordsStep(
                        type="query_records", entity="ticket", variable="tickets", limit=100
                    ),
                    ForEachStep(
                        type="for_each",
                        items=WorkflowValueReference(ref="variables.tickets"),
                        item_variable="ticket",
                        steps=[
                            IntegrationCallStep(
                                type="integration_call",
                                integration="mailer",
                                payload={
                                    "ticket_name": WorkflowValueReference(
                                        ref="variables.ticket.name"
                                    )
                                },
                                result_variable="notice",
                            )
                        ],
                    ),
                    IntegrationCallStep(
                        type="integration_call",
                        integration="crm_sync",
                        payload={
                            "message_id": WorkflowValueReference(
                                ref="variables.notice.message_id"
                            )
                        },
                    ),
                ],
            )
        ],
    )
    apply_schema(engine, blueprint)

    class DeletingMailer:
        def __init__(self) -> None:
            self.executor: WorkflowExecutor | None = None
            self.first_record_id: int | None = None
            self.calls: list[str] = []

        def __call__(self, payload, principal, *, idempotency_key, timeout_seconds):
            name = payload["ticket_name"]
            self.calls.append(name)
            if name == "Alpha":
                assert self.executor is not None and self.first_record_id is not None
                self.executor.records.delete(
                    "ticket",
                    self.first_record_id,
                    ADMIN,
                    Scope.ALL,
                    idempotency_key=None,
                    enqueue_workflow_events=False,
                )
            return {"message_id": f"message-{name}"}

    mailer, sync = DeletingMailer(), _FlakySync()
    executor = _executor(blueprint, engine, mailer, sync)
    mailer.executor = executor
    first_record = executor.records.create(
        "ticket", {"name": "Alpha"}, ADMIN, enqueue_workflow_events=False
    )
    executor.records.create("ticket", {"name": "Beta"}, ADMIN, enqueue_workflow_events=False)
    mailer.first_record_id = first_record["id"]
    now = datetime.now(UTC).replace(microsecond=0)
    _enqueue(executor, engine, now)

    first = executor.run_next_job(now=now)
    assert first is not None and first["status"] == "pending"
    assert mailer.calls == ["Alpha", "Beta"]
    assert sync.payloads == [{"message_id": "message-Beta"}]

    retried = executor.run_next_job(now=now + timedelta(hours=2))
    assert retried is not None and retried["status"] == "failed"
    # The remaining Beta iteration collides with Alpha's old positional step key.
    # Its different operation fingerprint must stop the job instead of replaying
    # Alpha's result as Beta's and silently skipping the required provider call.
    assert mailer.calls == ["Alpha", "Beta"]
    assert sync.payloads == [{"message_id": "message-Beta"}]


def test_inline_runs_without_queue_do_not_record_integration_results(blueprint, engine):
    apply_schema(engine, blueprint)
    mailer = _Mailer()

    def sync(payload, principal):
        return {"synced": True}

    def mail(payload, principal):
        return mailer(payload, principal, idempotency_key="inline", timeout_seconds=1)

    executor = WorkflowExecutor(blueprint, engine, integrations={"mailer": mail, "crm_sync": sync})
    executor.dispatch("manual", None, None, ADMIN, workflow_id="notify_then_sync")
    executor.dispatch("manual", None, None, ADMIN, workflow_id="notify_then_sync")

    assert len(mailer.calls) == 2
    with engine.connect() as connection:
        operations = connection.execute(select(_effects.c.operation)).scalars().all()
    assert not any(re.fullmatch(r"i[a-f0-9]{31}", operation) for operation in operations)
