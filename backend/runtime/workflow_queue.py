"""Small durable Runtime queue for declarative workflow jobs.

The queue lives in the same database as the customer Runtime. It deliberately
uses SQLAlchemy and does not require a separate broker or paid service.
"""

from __future__ import annotations

import json
import random
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    and_,
    delete,
    func,
    insert,
    inspect,
    or_,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import Connection, Engine

from runtime.import_idempotency import (
    IMPORT_IDEMPOTENCY_RETENTION_SECONDS,
    IMPORT_IDEMPOTENCY_TABLE,
    IMPORT_WORKFLOW_JOBS_TABLE,
)

JOB_TABLE_NAME = "business_studio_workflow_jobs"
EFFECT_TABLE_NAME = "business_studio_workflow_effects"
JOB_MAX_ATTEMPTS = 5
JOB_LEASE_SECONDS = 120
JOB_RETRY_BASE_SECONDS = 5
JOB_RETRY_MAX_SECONDS = 3600
JOB_TERMINAL_RETENTION_DAYS = 30
JOB_TERMINAL_MAX_ROWS = 10_000
JOB_PRUNE_BATCH_SIZE = 500
MAX_JOB_PAYLOAD_BYTES = 1_048_576
MAX_JOB_EVENT_DEPTH = 100
JOB_STATUSES = frozenset({"pending", "running", "completed", "failed"})

_metadata = MetaData()
_jobs = Table(
    JOB_TABLE_NAME,
    _metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("idempotency_key", String(255), nullable=True, unique=True),
    Column("workflow_ids", Text, nullable=False),
    Column("event", String(32), nullable=False),
    Column("entity", String(63), nullable=True),
    Column("record", Text, nullable=True),
    Column("principal_role", String(128), nullable=False),
    Column("principal_user_id", String(255), nullable=True),
    Column("trigger_params", Text, nullable=False),
    Column("blueprint_fingerprint", String(64), nullable=False),
    Column("event_depth", Integer, nullable=False, default=0, server_default="0"),
    Column("status", String(16), nullable=False),
    Column("attempts", Integer, nullable=False),
    Column("max_attempts", Integer, nullable=False),
    Column("available_at", DateTime(timezone=True), nullable=False),
    Column("lease_owner", String(36), nullable=True),
    Column("lease_until", DateTime(timezone=True), nullable=True),
    Column("heartbeat_at", DateTime(timezone=True), nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    Column("completed_at", DateTime(timezone=True), nullable=True),
    Column("dead_lettered_at", DateTime(timezone=True), nullable=True),
    Column("last_error", Text, nullable=True),
    CheckConstraint("status IN ('pending', 'running', 'completed', 'failed')"),
    CheckConstraint("attempts >= 0"),
    CheckConstraint("max_attempts >= 1"),
    CheckConstraint("event_depth >= 0"),
)
Index("ix_business_studio_workflow_jobs_due", _jobs.c.status, _jobs.c.available_at)
Index("ix_business_studio_workflow_jobs_lease", _jobs.c.status, _jobs.c.lease_until)

_effects = Table(
    EFFECT_TABLE_NAME,
    _metadata,
    Column("idempotency_key", String(255), primary_key=True),
    Column("operation", String(32), nullable=False),
    Column("result", Text, nullable=True),
    Column("completed", Boolean, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
)


class WorkflowQueueError(RuntimeError):
    """The workflow queue cannot safely accept or claim a job."""


def _json_default(value: Any) -> Any:
    if isinstance(value, datetime):
        return {"$business_studio_type": "datetime", "value": value.isoformat()}
    if isinstance(value, date):
        return {"$business_studio_type": "date", "value": value.isoformat()}
    if isinstance(value, Decimal):
        return {"$business_studio_type": "decimal", "value": format(value, "f")}
    raise TypeError(f"Nieobsługiwany typ danych kolejki: {type(value).__name__}")


def encode_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=_json_default)


def _json_object_hook(value: dict[str, Any]) -> Any:
    marker = value.get("$business_studio_type")
    raw = value.get("value")
    if marker == "datetime" and isinstance(raw, str):
        return datetime.fromisoformat(raw)
    if marker == "date" and isinstance(raw, str):
        return date.fromisoformat(raw)
    if marker == "decimal" and isinstance(raw, str):
        return Decimal(raw)
    return value


def decode_json(value: str | None, *, default: Any = None) -> Any:
    if value is None:
        return default
    return json.loads(value, object_hook=_json_object_hook)


def ensure_workflow_queue_tables(engine: Engine) -> None:
    """Create Runtime-owned queue tables; no customer Blueprint migration is needed."""
    _metadata.create_all(engine, checkfirst=True)
    # Keep installations with an existing queue schema readable after this addition.
    with engine.begin() as connection:
        columns = {column["name"] for column in inspect(connection).get_columns(JOB_TABLE_NAME)}
        if "event_depth" not in columns:
            connection.exec_driver_sql(
                f"ALTER TABLE {JOB_TABLE_NAME} "
                "ADD COLUMN event_depth INTEGER NOT NULL DEFAULT 0"
            )


def _reconcile_import_receipts_for_job(connection: Connection, job_id: int) -> None:
    """Refresh a committed import receipt after one linked durable job changes state."""
    references = connection.execute(
        select(
            IMPORT_WORKFLOW_JOBS_TABLE.c.principal_hash,
            IMPORT_WORKFLOW_JOBS_TABLE.c.key_hash,
            IMPORT_WORKFLOW_JOBS_TABLE.c.request_hash,
            IMPORT_WORKFLOW_JOBS_TABLE.c.entity_name,
        )
        .where(IMPORT_WORKFLOW_JOBS_TABLE.c.job_id == job_id)
        .distinct()
    ).mappings().all()
    now = datetime.now(UTC)
    for reference in references:
        receipt = connection.execute(
            select(
                IMPORT_IDEMPOTENCY_TABLE.c.created_at,
                IMPORT_IDEMPOTENCY_TABLE.c.response,
            )
            .where(
                IMPORT_IDEMPOTENCY_TABLE.c.principal_hash == reference["principal_hash"],
                IMPORT_IDEMPOTENCY_TABLE.c.key_hash == reference["key_hash"],
                IMPORT_IDEMPOTENCY_TABLE.c.request_hash == reference["request_hash"],
            )
            .with_for_update()
        ).mappings().first()
        if (
            receipt is None
            or receipt["created_at"] < int(now.timestamp()) - IMPORT_IDEMPOTENCY_RETENTION_SECONDS
            or not isinstance(receipt["response"], dict)
            or receipt["response"].get("_entity_name") != reference["entity_name"]
        ):
            continue

        identity = (
            IMPORT_WORKFLOW_JOBS_TABLE.c.principal_hash == reference["principal_hash"],
            IMPORT_WORKFLOW_JOBS_TABLE.c.key_hash == reference["key_hash"],
            IMPORT_WORKFLOW_JOBS_TABLE.c.request_hash == reference["request_hash"],
        )
        linked_ids = connection.execute(
            select(IMPORT_WORKFLOW_JOBS_TABLE.c.job_id).where(*identity)
        ).scalars().all()
        if not linked_ids:
            continue
        states = connection.execute(
            select(_jobs.c.status, _jobs.c.attempts).where(_jobs.c.id.in_(linked_ids))
        ).all()
        missing = max(0, len(linked_ids) - len(states))
        counts = {
            "pending": sum(row.status == "pending" for row in states),
            "running": sum(row.status == "running" for row in states),
            "completed": sum(row.status == "completed" for row in states),
            "failed": sum(row.status == "failed" for row in states) + missing,
        }
        if counts["pending"] or counts["running"]:
            workflow_status = "pending"
        elif counts["failed"]:
            workflow_status = "failed"
        elif any(row.attempts > 1 for row in states):
            workflow_status = "recovered"
        else:
            workflow_status = "completed"

        response = dict(receipt["response"])
        if (
            response.get("workflow_status") == workflow_status
            and response.get("workflow_jobs") == counts
        ):
            continue
        response["workflow_status"] = workflow_status
        response["workflow_jobs"] = counts
        connection.execute(
            update(IMPORT_IDEMPOTENCY_TABLE)
            .where(
                IMPORT_IDEMPOTENCY_TABLE.c.principal_hash == reference["principal_hash"],
                IMPORT_IDEMPOTENCY_TABLE.c.key_hash == reference["key_hash"],
                IMPORT_IDEMPOTENCY_TABLE.c.request_hash == reference["request_hash"],
            )
            .values(response=response, updated_at=int(now.timestamp()))
        )
def _dialect_insert(connection: Connection, table: Table):
    dialect = connection.dialect.name
    if dialect == "postgresql":
        return postgres_insert(table)
    if dialect == "sqlite":
        return sqlite_insert(table)
    raise WorkflowQueueError("Kolejka workflow obsługuje PostgreSQL i SQLite.")


def claim_workflow_effect(
    connection: Connection,
    *,
    idempotency_key: str | None,
    operation: str,
) -> tuple[bool, Any]:
    """Claim an internal DB effect in the same transaction as its mutation.

    A committed effect and its business mutation are atomic. Concurrent replays
    wait on the unique key and read the first committed result.
    """
    if idempotency_key is None:
        return True, None
    if len(idempotency_key) > 255:
        raise WorkflowQueueError("Klucz idempotentności workflow jest zbyt długi.")
    statement = _dialect_insert(connection, _effects).values(
        idempotency_key=idempotency_key,
        operation=operation,
        result=None,
        completed=False,
        created_at=datetime.now(UTC),
    ).on_conflict_do_nothing(index_elements=[_effects.c.idempotency_key])
    # Do not rely on DBAPI ``rowcount`` for INSERT .. ON CONFLICT. Drivers can
    # report it differently for this statement; PostgreSQL may otherwise make
    # a newly inserted, still-uncommitted effect look like a replay below.
    inserted_key = connection.execute(
        statement.returning(_effects.c.idempotency_key)
    ).scalar_one_or_none()
    if inserted_key is not None:
        return True, None
    existing = connection.execute(
        select(_effects).where(_effects.c.idempotency_key == idempotency_key)
    ).mappings().one_or_none()
    if existing is None or not existing["completed"]:
        raise WorkflowQueueError("Nie można bezpiecznie odtworzyć efektu workflow.")
    if existing["operation"] != operation:
        raise WorkflowQueueError("Klucz idempotentności został użyty dla innej operacji.")
    return False, decode_json(existing["result"])


def complete_workflow_effect(
    connection: Connection, *, idempotency_key: str | None, result: Any
) -> bool:
    """Record the result of an in-flight effect; never replace a recorded one.

    Returns ``False`` when the effect was already completed, e.g. by a worker that
    took over an expired lease while this (late) worker's call was still running.
    The caller must then use the recorded result, not its own.
    """
    if idempotency_key is None:
        return True
    updated = connection.execute(
        update(_effects)
        .where(
            _effects.c.idempotency_key == idempotency_key,
            _effects.c.completed.is_(False),
        )
        .values(result=encode_json(result), completed=True)
    )
    return updated.rowcount == 1


def load_recorded_workflow_effect(
    connection: Connection, *, idempotency_key: str, operation: str
) -> tuple[bool, Any]:
    """Return a completed effect recorded by an earlier attempt of the same job step."""
    existing = connection.execute(
        select(_effects).where(_effects.c.idempotency_key == idempotency_key)
    ).mappings().one_or_none()
    if existing is None:
        return False, None
    if existing["operation"] != operation:
        raise WorkflowQueueError("Klucz idempotentności został użyty dla innej operacji.")
    if not existing["completed"]:
        raise WorkflowQueueError("Nie można bezpiecznie odtworzyć efektu workflow.")
    return True, decode_json(existing["result"])


def record_workflow_effect(
    connection: Connection, *, idempotency_key: str, operation: str, result: Any
) -> None:
    """Record the result of an external call that already succeeded.

    The external side effect cannot join the database transaction, so this is
    written after the provider returned. A worker crash between the two still
    repeats the call (at-least-once); a retry after any later failure does not.
    """
    if len(idempotency_key) > 255:
        raise WorkflowQueueError("Klucz idempotentności workflow jest zbyt długi.")
    connection.execute(
        _dialect_insert(connection, _effects)
        .values(
            idempotency_key=idempotency_key,
            operation=operation,
            result=encode_json(result),
            completed=True,
            created_at=datetime.now(UTC),
        )
        .on_conflict_do_nothing(index_elements=[_effects.c.idempotency_key])
    )


def begin_external_workflow_effect(
    connection: Connection, *, idempotency_key: str, operation: str
) -> tuple[str, Any]:
    """Durably mark an external call as started before the provider is called.

    Returns ``("new", None)`` when this attempt owns the call, ``("completed",
    result)`` when an earlier attempt recorded its result, or ``("in_flight",
    None)`` when an earlier attempt started the call and never recorded an
    outcome (for example the worker died after the provider accepted it). The
    caller decides whether an in-flight call may be repeated; only providers
    that deduplicate by ``idempotency_key`` (or have no side effect) may.
    """
    if len(idempotency_key) > 255:
        raise WorkflowQueueError("Klucz idempotentności workflow jest zbyt długi.")
    inserted_key = connection.execute(
        _dialect_insert(connection, _effects)
        .values(
            idempotency_key=idempotency_key,
            operation=operation,
            result=None,
            completed=False,
            created_at=datetime.now(UTC),
        )
        .on_conflict_do_nothing(index_elements=[_effects.c.idempotency_key])
        .returning(_effects.c.idempotency_key)
    ).scalar_one_or_none()
    if inserted_key is not None:
        return "new", None
    existing = connection.execute(
        select(_effects).where(_effects.c.idempotency_key == idempotency_key)
    ).mappings().one_or_none()
    if existing is None:
        raise WorkflowQueueError("Nie można bezpiecznie odtworzyć efektu workflow.")
    if existing["operation"] != operation:
        raise WorkflowQueueError("Klucz idempotentności został użyty dla innej operacji.")
    if existing["completed"]:
        return "completed", decode_json(existing["result"])
    return "in_flight", None


def abandon_external_workflow_effect(connection: Connection, *, idempotency_key: str) -> None:
    """Drop an in-flight marker after the provider reported a definite failure."""
    connection.execute(
        delete(_effects).where(
            _effects.c.idempotency_key == idempotency_key,
            _effects.c.completed.is_(False),
        )
    )


def _job_effect_pattern(job_id: int) -> str:
    return f"workflow-job:{job_id}:%"


class WorkflowJobQueue:
    """Transactional outbox and leased, retryable job queue."""

    def __init__(
        self,
        engine: Engine,
        *,
        max_attempts: int = JOB_MAX_ATTEMPTS,
        lease_seconds: int = JOB_LEASE_SECONDS,
        retry_base_seconds: int = JOB_RETRY_BASE_SECONDS,
        retry_max_seconds: int = JOB_RETRY_MAX_SECONDS,
    ) -> None:
        self.engine = engine
        self.max_attempts = max_attempts
        self.lease_seconds = lease_seconds
        self.retry_base_seconds = retry_base_seconds
        self.retry_max_seconds = retry_max_seconds
        ensure_workflow_queue_tables(engine)

    def enqueue(
        self,
        connection: Connection,
        *,
        event: str,
        entity: str | None,
        record: dict[str, Any] | None,
        role: str,
        user_id: str | None,
        workflow_ids: list[str],
        blueprint_fingerprint: str,
        idempotency_key: str | None = None,
        trigger_params: dict[str, Any] | None = None,
        event_depth: int = 0,
        now: datetime | None = None,
    ) -> int | None:
        """Add an event job in the caller's transaction (the transactional outbox)."""
        if not workflow_ids:
            return None
        if type(event_depth) is not int or not 0 <= event_depth <= MAX_JOB_EVENT_DEPTH:
            raise WorkflowQueueError("Przekroczono limit 100 zdarzeń w łańcuchu workflow.")
        current = now or datetime.now(UTC)
        if current.tzinfo is None:
            current = current.replace(tzinfo=UTC)
        record_json = encode_json(record) if record is not None else None
        params_json = encode_json(trigger_params or {})
        payload_bytes = len((record_json or "").encode("utf-8")) + len(
            params_json.encode("utf-8")
        )
        if payload_bytes > MAX_JOB_PAYLOAD_BYTES:
            raise WorkflowQueueError("Zdarzenie workflow przekracza limit 1 MiB.")
        values = {
            "idempotency_key": idempotency_key,
            "workflow_ids": encode_json(workflow_ids),
            "event": event,
            "entity": entity,
            "record": record_json,
            "principal_role": role,
            "principal_user_id": user_id,
            "trigger_params": params_json,
            "blueprint_fingerprint": blueprint_fingerprint,
            "event_depth": event_depth,
            "status": "pending",
            "attempts": 0,
            "max_attempts": self.max_attempts,
            "available_at": current,
            "created_at": current,
            "updated_at": current,
        }
        if idempotency_key is None:
            result = connection.execute(insert(_jobs).values(**values))
            return int(result.inserted_primary_key[0])
        if len(idempotency_key) > 255:
            raise WorkflowQueueError("Klucz idempotentności kolejki jest zbyt długi.")
        statement = _dialect_insert(connection, _jobs).values(**values).on_conflict_do_nothing(
            index_elements=[_jobs.c.idempotency_key]
        )
        result = connection.execute(statement)
        if result.rowcount == 1:
            return int(result.inserted_primary_key[0])
        existing_id = connection.execute(
            select(_jobs.c.id).where(_jobs.c.idempotency_key == idempotency_key)
        ).scalar_one_or_none()
        if existing_id is None:
            raise WorkflowQueueError("Nie można potwierdzić idempotentnego zadania.")
        return int(existing_id)

    def enqueue_scheduled(
        self,
        connection: Connection,
        *,
        workflow_id: str,
        role: str,
        blueprint_fingerprint: str,
        scheduled_for: datetime,
        now: datetime,
    ) -> int | None:
        if scheduled_for.tzinfo is None:
            scheduled_for = scheduled_for.replace(tzinfo=UTC)
        key = f"schedule:{workflow_id}:{scheduled_for.astimezone(UTC).isoformat()}"
        return self.enqueue(
            connection,
            event="scheduled",
            entity=None,
            record=None,
            role=role,
            user_id=None,
            workflow_ids=[workflow_id],
            blueprint_fingerprint=blueprint_fingerprint,
            idempotency_key=key,
            now=now,
        )

    def claim(self, *, worker_id: str, now: datetime | None = None) -> dict[str, Any] | None:
        current = now or datetime.now(UTC)
        if current.tzinfo is None:
            current = current.replace(tzinfo=UTC)
        owner = str(uuid4()) if worker_id == "auto" else worker_id
        lease_until = current + timedelta(seconds=self.lease_seconds)
        eligible = or_(
            and_(
                _jobs.c.status == "pending",
                _jobs.c.available_at <= current,
                _jobs.c.attempts < _jobs.c.max_attempts,
            ),
            and_(
                _jobs.c.status == "running",
                _jobs.c.lease_until <= current,
                _jobs.c.attempts < _jobs.c.max_attempts,
            ),
        )
        with self.engine.begin() as connection:
            expired_ids = connection.execute(
                select(_jobs.c.id).where(
                    _jobs.c.status == "running",
                    _jobs.c.lease_until <= current,
                    _jobs.c.attempts >= _jobs.c.max_attempts,
                )
            ).scalars().all()
            if expired_ids:
                connection.execute(
                    update(_jobs)
                    .where(
                        _jobs.c.id.in_(expired_ids),
                        _jobs.c.status == "running",
                        _jobs.c.lease_until <= current,
                        _jobs.c.attempts >= _jobs.c.max_attempts,
                    )
                    .values(
                        status="failed",
                        lease_owner=None,
                        lease_until=None,
                        heartbeat_at=None,
                        dead_lettered_at=current,
                        last_error=func.coalesce(
                            _jobs.c.last_error,
                            "Worker utracił dzierżawę po wykorzystaniu limitu prób.",
                        ),
                        updated_at=current,
                    )
                )
                for expired_id in expired_ids:
                    _reconcile_import_receipts_for_job(connection, expired_id)
            candidates = connection.execute(
                select(_jobs.c.id)
                .where(eligible)
                .order_by(_jobs.c.available_at, _jobs.c.created_at, _jobs.c.id)
                .limit(10)
            ).scalars().all()
            for job_id in candidates:
                result = connection.execute(
                    update(_jobs)
                    .where(_jobs.c.id == job_id, eligible)
                    .values(
                        status="running",
                        attempts=_jobs.c.attempts + 1,
                        lease_owner=owner,
                        lease_until=lease_until,
                        heartbeat_at=current,
                        updated_at=current,
                    )
                )
                if result.rowcount != 1:
                    continue
                _reconcile_import_receipts_for_job(connection, job_id)
                row = connection.execute(
                    select(_jobs).where(_jobs.c.id == job_id)
                ).mappings().one()
                return self._decode_job(row)
        return None

    @staticmethod
    def _decode_job(row: Any) -> dict[str, Any]:
        job = dict(row)
        job["workflow_ids"] = decode_json(job["workflow_ids"], default=[])
        job["record"] = decode_json(job["record"])
        job["trigger_params"] = decode_json(job["trigger_params"], default={})
        return job

    def heartbeat(self, job_id: int, worker_id: str, *, now: datetime | None = None) -> bool:
        current = now or datetime.now(UTC)
        if current.tzinfo is None:
            current = current.replace(tzinfo=UTC)
        with self.engine.begin() as connection:
            result = connection.execute(
                update(_jobs)
                .where(
                    _jobs.c.id == job_id,
                    _jobs.c.status == "running",
                    _jobs.c.lease_owner == worker_id,
                )
                .values(
                    heartbeat_at=current,
                    lease_until=current + timedelta(seconds=self.lease_seconds),
                    updated_at=current,
                )
            )
        return result.rowcount == 1

    def holds_lease(self, job_id: int, worker_id: str) -> bool:
        """Whether ``worker_id`` still owns the running job (no other worker took it)."""
        with self.engine.connect() as connection:
            owner = connection.execute(
                select(_jobs.c.lease_owner).where(
                    _jobs.c.id == job_id, _jobs.c.status == "running"
                )
            ).scalar_one_or_none()
        return owner == worker_id

    def complete(self, job_id: int, worker_id: str, *, now: datetime | None = None) -> bool:
        current = now or datetime.now(UTC)
        if current.tzinfo is None:
            current = current.replace(tzinfo=UTC)
        with self.engine.begin() as connection:
            result = connection.execute(
                update(_jobs)
                .where(
                    _jobs.c.id == job_id,
                    _jobs.c.status == "running",
                    _jobs.c.lease_owner == worker_id,
                )
                .values(
                    status="completed",
                    completed_at=current,
                    lease_owner=None,
                    lease_until=None,
                    heartbeat_at=None,
                    last_error=None,
                    record=None,
                    trigger_params="{}",
                    principal_user_id=None,
                    updated_at=current,
                )
            )
            if result.rowcount == 1:
                _reconcile_import_receipts_for_job(connection, job_id)
        return result.rowcount == 1

    def fail_or_retry(
        self,
        job: dict[str, Any],
        worker_id: str,
        error: str,
        *,
        retryable: bool,
        now: datetime | None = None,
        jitter: float | None = None,
    ) -> str:
        current = now or datetime.now(UTC)
        if current.tzinfo is None:
            current = current.replace(tzinfo=UTC)
        attempts = int(job["attempts"])
        retry = retryable and attempts < int(job["max_attempts"])
        if retry:
            delay = min(
                self.retry_max_seconds,
                self.retry_base_seconds * (2 ** max(0, attempts - 1)),
            )
            factor = random.uniform(0.8, 1.2) if jitter is None else jitter
            available_at = current + timedelta(seconds=delay * factor)
            status = "pending"
        else:
            available_at = current
            status = "failed"
        with self.engine.begin() as connection:
            result = connection.execute(
                update(_jobs)
                .where(
                    _jobs.c.id == job["id"],
                    _jobs.c.status == "running",
                    _jobs.c.lease_owner == worker_id,
                )
                .values(
                    status=status,
                    available_at=available_at,
                    lease_owner=None,
                    lease_until=None,
                    heartbeat_at=None,
                    dead_lettered_at=current if status == "failed" else None,
                    last_error=error[:2000],
                    updated_at=current,
                )
            )
            if result.rowcount == 1:
                _reconcile_import_receipts_for_job(connection, int(job["id"]))
        if result.rowcount != 1:
            return "lost_lease"
        return status

    def retry_failed(
        self,
        job_id: int,
        *,
        blueprint_fingerprint: str,
        now: datetime | None = None,
        release_unknown_effects: bool = False,
    ) -> str:
        """Requeue one terminal job only when it belongs to this Blueprint snapshot.

        A job with an external call whose outcome is unknown (started, never
        recorded) is requeued only when the operator explicitly accepts that the
        call may be repeated (``release_unknown_effects``). Calls with a recorded
        result are replayed, never repeated.
        """
        current = now or datetime.now(UTC)
        if current.tzinfo is None:
            current = current.replace(tzinfo=UTC)
        with self.engine.begin() as connection:
            row = connection.execute(
                select(_jobs.c.status, _jobs.c.blueprint_fingerprint)
                .where(_jobs.c.id == job_id)
                .with_for_update()
            ).first()
            if row is None:
                return "not_found"
            if row.blueprint_fingerprint != blueprint_fingerprint:
                return "stale_blueprint"
            if row.status != "failed":
                return "not_failed"
            unknown = _effects.c.idempotency_key.like(_job_effect_pattern(job_id)) & (
                _effects.c.completed.is_(False)
            )
            if not release_unknown_effects:
                pending_unknown = connection.execute(
                    select(_effects.c.idempotency_key).where(unknown).limit(1)
                ).first()
                if pending_unknown is not None:
                    return "unknown_effects"
            else:
                connection.execute(delete(_effects).where(unknown))
            result = connection.execute(
                update(_jobs)
                .where(_jobs.c.id == job_id, _jobs.c.status == "failed")
                .values(
                    status="pending",
                    attempts=0,
                    available_at=current,
                    lease_owner=None,
                    lease_until=None,
                    heartbeat_at=None,
                    completed_at=None,
                    dead_lettered_at=None,
                    last_error=None,
                    updated_at=current,
                )
            )
            if result.rowcount == 1:
                _reconcile_import_receipts_for_job(connection, job_id)
        return "pending" if result.rowcount == 1 else "not_failed"

    def prune_terminal_jobs(
        self,
        *,
        now: datetime | None = None,
        retention_days: int = JOB_TERMINAL_RETENTION_DAYS,
        max_rows: int = JOB_TERMINAL_MAX_ROWS,
        batch_size: int = JOB_PRUNE_BATCH_SIZE,
    ) -> int:
        """Bound terminal job retention and delete their idempotency result snapshots."""
        if retention_days < 1 or max_rows < 1 or batch_size < 1:
            raise ValueError("Nieprawidłowa polityka retencji kolejki workflow.")
        current = now or datetime.now(UTC)
        if current.tzinfo is None:
            current = current.replace(tzinfo=UTC)
        cutoff = current - timedelta(days=retention_days)
        terminal = _jobs.c.status.in_({"completed", "failed"})
        deleted = 0

        with self.engine.begin() as connection:
            while True:
                expired_ids = connection.execute(
                    select(_jobs.c.id)
                    .where(terminal, _jobs.c.updated_at < cutoff)
                    .order_by(_jobs.c.updated_at, _jobs.c.id)
                    .limit(batch_size)
                ).scalars().all()
                if not expired_ids:
                    break
                self._delete_jobs(connection, expired_ids)
                deleted += len(expired_ids)

            while True:
                overflow = connection.execute(
                    select(_jobs.c.updated_at, _jobs.c.id)
                    .where(terminal)
                    .order_by(_jobs.c.updated_at.desc(), _jobs.c.id.desc())
                    .offset(max_rows)
                    .limit(1)
                ).first()
                if overflow is None:
                    break
                older_than_limit = or_(
                    _jobs.c.updated_at < overflow.updated_at,
                    and_(
                        _jobs.c.updated_at == overflow.updated_at,
                        _jobs.c.id <= overflow.id,
                    ),
                )
                overflow_ids = connection.execute(
                    select(_jobs.c.id)
                    .where(terminal, older_than_limit)
                    .order_by(_jobs.c.updated_at, _jobs.c.id)
                    .limit(batch_size)
                ).scalars().all()
                if not overflow_ids:
                    break
                self._delete_jobs(connection, overflow_ids)
                deleted += len(overflow_ids)
        return deleted

    @staticmethod
    def _delete_jobs(connection: Connection, job_ids: list[int]) -> None:
        for job_id in job_ids:
            connection.execute(
                delete(IMPORT_WORKFLOW_JOBS_TABLE).where(
                    IMPORT_WORKFLOW_JOBS_TABLE.c.job_id == job_id
                )
            )
            connection.execute(
                delete(_effects).where(
                    _effects.c.idempotency_key.like(_job_effect_pattern(job_id))
                )
            )
            connection.execute(delete(_jobs).where(_jobs.c.id == job_id))

    def list_jobs_page(
        self,
        *,
        limit: int = 50,
        before_id: int | None = None,
        status: str | None = None,
        created_after: datetime | None = None,
        created_before: datetime | None = None,
    ) -> tuple[list[dict[str, Any]], bool]:
        """Return a bounded keyset page without exposing queued payloads."""
        if not 1 <= limit <= 100:
            raise ValueError("Nieprawidłowy limit kolejki workflow.")
        if before_id is not None and (type(before_id) is not int or before_id < 1):
            raise ValueError("Nieprawidłowy kursor kolejki workflow.")
        if status is not None and status not in JOB_STATUSES:
            raise ValueError("Nieprawidłowy status kolejki workflow.")
        for value in (created_after, created_before):
            if value is not None and (value.tzinfo is None or value.utcoffset() is None):
                raise ValueError("Daty kolejki workflow muszą zawierać strefę czasową.")
        if (
            created_after is not None
            and created_before is not None
            and created_after > created_before
        ):
            raise ValueError("Początek okresu kolejki workflow jest późniejszy niż koniec.")

        filters = []
        if before_id is not None:
            filters.append(_jobs.c.id < before_id)
        if status is not None:
            filters.append(_jobs.c.status == status)
        if created_after is not None:
            filters.append(_jobs.c.created_at >= created_after)
        if created_before is not None:
            filters.append(_jobs.c.created_at <= created_before)

        with self.engine.connect() as connection:
            statement = select(
                _jobs.c.id,
                _jobs.c.workflow_ids,
                _jobs.c.event,
                _jobs.c.entity,
                _jobs.c.event_depth,
                _jobs.c.status,
                _jobs.c.attempts,
                _jobs.c.max_attempts,
                _jobs.c.available_at,
                _jobs.c.heartbeat_at,
                _jobs.c.created_at,
                _jobs.c.completed_at,
                _jobs.c.dead_lettered_at,
                _jobs.c.last_error,
            )
            if filters:
                statement = statement.where(*filters)
            rows = connection.execute(
                statement.order_by(_jobs.c.id.desc()).limit(limit + 1)
            ).mappings().all()
            has_more = len(rows) > limit
            rows = rows[:limit]
            jobs = [
                {
                    **dict(row),
                    "workflow_ids": decode_json(row["workflow_ids"], default=[]),
                    "unknown_effects": 0,
                }
                for row in rows
            ]
            for job in jobs:
                # Only terminal jobs are shown as needing an operator decision;
                # a running job legitimately holds its own in-flight marker.
                if job["status"] != "failed":
                    continue
                job["unknown_effects"] = connection.execute(
                    select(func.count())
                    .select_from(_effects)
                    .where(
                        _effects.c.idempotency_key.like(_job_effect_pattern(job["id"])),
                        _effects.c.completed.is_(False),
                    )
                ).scalar_one()
            return jobs, has_more

    def list_jobs(self, *, limit: int = 50) -> list[dict[str, Any]]:
        """Return the first bounded page for existing internal callers."""
        jobs, _has_more = self.list_jobs_page(limit=limit)
        return jobs

    def job_statuses(self, job_ids: list[int]) -> dict[int, str]:
        """Return only queue state for a bounded set of known job IDs."""
        if len(job_ids) > 100 or any(type(job_id) is not int or job_id < 1 for job_id in job_ids):
            raise ValueError("Nieprawidłowa lista identyfikatorów zadań.")
        if not job_ids:
            return {}
        with self.engine.connect() as connection:
            rows = connection.execute(
                select(_jobs.c.id, _jobs.c.status).where(_jobs.c.id.in_(set(job_ids)))
            ).all()
        return {int(row.id): str(row.status) for row in rows}
