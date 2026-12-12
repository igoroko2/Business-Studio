"""Bounded, durable request idempotency for Runtime data imports.

Only hashed request/principal identifiers and a small response receipt are stored.
The uploaded file and its contents are never persisted by this registry.
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    Column,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    delete,
    func,
    select,
    update,
)
from sqlalchemy.engine import Connection, Engine

from runtime.permissions import RuntimePrincipal

if TYPE_CHECKING:
    from runtime.records import RecordStore

IMPORT_IDEMPOTENCY_TABLE_NAME = "business_studio_import_idempotency"
IMPORT_IDEMPOTENCY_GUARD_TABLE_NAME = "business_studio_import_idempotency_guard"
IMPORT_WORKFLOW_JOBS_TABLE_NAME = "business_studio_import_workflow_jobs"
IMPORT_IDEMPOTENCY_RETENTION_SECONDS = 30 * 24 * 60 * 60
IMPORT_IDEMPOTENCY_MAX_ENTRIES = 10_000
IMPORT_WORKFLOW_JOBS_MAX_ENTRIES = 100_000

_metadata = MetaData()
IMPORT_IDEMPOTENCY_TABLE = Table(
    IMPORT_IDEMPOTENCY_TABLE_NAME,
    _metadata,
    Column("principal_hash", String(64), primary_key=True),
    Column("key_hash", String(64), primary_key=True),
    Column("request_hash", String(64), nullable=False),
    Column("status", String(16), nullable=False),
    Column("response", JSON, nullable=True),
    Column("created_at", BigInteger, nullable=False),
    Column("updated_at", BigInteger, nullable=False),
    CheckConstraint("status IN ('pending', 'completed')", name="ck_bs_import_idempotency_status"),
)
Index("ix_bs_import_idempotency_created", IMPORT_IDEMPOTENCY_TABLE.c.created_at)

IMPORT_IDEMPOTENCY_GUARD_TABLE = Table(
    IMPORT_IDEMPOTENCY_GUARD_TABLE_NAME,
    _metadata,
    Column("id", Integer, primary_key=True),
    Column("touched_at", BigInteger, nullable=False),
)

IMPORT_WORKFLOW_JOBS_TABLE = Table(
    IMPORT_WORKFLOW_JOBS_TABLE_NAME,
    _metadata,
    Column("principal_hash", String(64), primary_key=True),
    Column("key_hash", String(64), primary_key=True),
    Column("job_id", Integer, primary_key=True),
    Column("request_hash", String(64), nullable=False),
    Column("entity_name", String(63), nullable=False),
    Column("created_at", BigInteger, nullable=False),
)
Index("ix_bs_import_workflow_job_id", IMPORT_WORKFLOW_JOBS_TABLE.c.job_id)
Index("ix_bs_import_workflow_job_created", IMPORT_WORKFLOW_JOBS_TABLE.c.created_at)


class ImportIdempotencyConflict(ValueError):
    """The same key was already accepted for a different import request."""


class ImportIdempotencyCapacityError(RuntimeError):
    """The bounded receipt registry is full; no import was accepted."""


class ImportIdempotencyPending(RuntimeError):
    """An incomplete receipt exists and must not be executed a second time."""


class ImportWorkflowOutboxCapacityError(RuntimeError):
    """The bounded workflow association store is full; the import was not accepted."""


@dataclass(frozen=True)
class ImportCommitReceipt:
    response: dict[str, Any]
    replayed: bool
    created_records: list[dict[str, Any]]


def hash_idempotency_key(key: str) -> str:
    return hashlib.sha256(key.encode("ascii")).hexdigest()


def hash_principal(principal: RuntimePrincipal) -> str:
    identity = {
        "account_backed": principal.account_backed,
        "role": principal.role,
        "user_id": principal.user_id,
    }
    serialized = json.dumps(identity, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def hash_import_request(
    *,
    entity: str,
    file_format: str,
    digest: str,
    mapping: dict[str, str],
    trigger_workflows: bool,
) -> str:
    request = {
        "digest": digest,
        "entity": entity,
        "file_format": file_format,
        "mapping": mapping,
        "trigger_workflows": trigger_workflows,
    }
    serialized = json.dumps(request, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _get_receipt(
    connection: Connection,
    *,
    principal_hash: str,
    key_hash: str,
    request_hash: str,
    for_update: bool = False,
) -> dict[str, Any] | None:
    statement = select(IMPORT_IDEMPOTENCY_TABLE).where(
        IMPORT_IDEMPOTENCY_TABLE.c.principal_hash == principal_hash,
        IMPORT_IDEMPOTENCY_TABLE.c.key_hash == key_hash,
    )
    if for_update:
        statement = statement.with_for_update()
    row = connection.execute(statement).mappings().first()
    if row is None:
        return None
    if row["created_at"] < int(time.time()) - IMPORT_IDEMPOTENCY_RETENTION_SECONDS:
        return None
    if row["request_hash"] != request_hash:
        raise ImportIdempotencyConflict(
            "Ten klucz idempotencji został już użyty dla innego żądania importu."
        )
    if row["status"] != "completed" or row["response"] is None:
        raise ImportIdempotencyPending(
            "Import z tym kluczem jest w trakcie zatwierdzania. Ponów to samo żądanie."
        )
    response = row["response"]
    if not isinstance(response, dict):
        raise RuntimeError("Nieprawidłowe potwierdzenie importu w rejestrze.")
    return dict(response)


def lookup_import_receipt(
    engine: Engine,
    *,
    principal_hash: str,
    key_hash: str,
    request_hash: str,
) -> dict[str, Any] | None:
    """Return a previously committed result before duplicate-row preview checks."""
    with engine.connect() as connection:
        return _get_receipt(
            connection,
            principal_hash=principal_hash,
            key_hash=key_hash,
            request_hash=request_hash,
        )


def public_import_response(response: dict[str, Any]) -> dict[str, Any]:
    """Remove receipt-only metadata before returning the import response to clients."""
    return {key: value for key, value in response.items() if not key.startswith("_")}


def lookup_import_workflow_status(
    engine: Engine,
    *,
    principal_hash: str,
    key_hash: str,
    entity: str,
) -> dict[str, Any] | None:
    """Return one caller's sanitized import receipt when it requested workflows."""
    with engine.connect() as connection:
        row = connection.execute(
            select(
                IMPORT_IDEMPOTENCY_TABLE.c.created_at,
                IMPORT_IDEMPOTENCY_TABLE.c.response,
            ).where(
                IMPORT_IDEMPOTENCY_TABLE.c.principal_hash == principal_hash,
                IMPORT_IDEMPOTENCY_TABLE.c.key_hash == key_hash,
            )
        ).mappings().first()
    if row is None or row["created_at"] < int(time.time()) - IMPORT_IDEMPOTENCY_RETENTION_SECONDS:
        return None
    response = row["response"]
    if (
        not isinstance(response, dict)
        or response.get("_entity_name") != entity
        or response.get("workflows_requested") is not True
    ):
        return None
    return public_import_response(dict(response))


def commit_import_idempotently(
    engine: Engine,
    store: RecordStore,
    *,
    entity: str,
    rows: list[dict[str, Any]],
    principal: RuntimePrincipal,
    principal_hash: str,
    key_hash: str,
    request_hash: str,
    trigger_workflows: bool,
) -> ImportCommitReceipt:
    """Commit records, audit rows, and the idempotency receipt in one transaction."""
    now = int(time.time())
    cutoff = now - IMPORT_IDEMPOTENCY_RETENTION_SECONDS
    with engine.begin() as connection:
        # A short-lived singleton lock makes pruning and the hard global cap safe
        # across processes. Imports are bounded to 500 records and 2 MiB.
        guard_result = connection.execute(
            update(IMPORT_IDEMPOTENCY_GUARD_TABLE)
            .where(IMPORT_IDEMPOTENCY_GUARD_TABLE.c.id == 1)
            .values(touched_at=now)
        )
        if guard_result.rowcount != 1:
            raise RuntimeError("Rejestr idempotencji nie został zainicjalizowany.")
        connection.execute(
            delete(IMPORT_WORKFLOW_JOBS_TABLE).where(
                IMPORT_WORKFLOW_JOBS_TABLE.c.created_at < cutoff
            )
        )
        connection.execute(
            delete(IMPORT_IDEMPOTENCY_TABLE).where(
                IMPORT_IDEMPOTENCY_TABLE.c.created_at < cutoff
            )
        )
        existing = _get_receipt(
            connection,
            principal_hash=principal_hash,
            key_hash=key_hash,
            request_hash=request_hash,
            for_update=True,
        )
        if existing is not None:
            return ImportCommitReceipt(existing, True, [])

        count = connection.execute(
            select(func.count()).select_from(IMPORT_IDEMPOTENCY_TABLE)
        ).scalar_one()
        if count >= IMPORT_IDEMPOTENCY_MAX_ENTRIES:
            raise ImportIdempotencyCapacityError(
                "Rejestr potwierdzeń importu osiągnął limit. Spróbuj ponownie później."
            )

        connection.execute(
            IMPORT_IDEMPOTENCY_TABLE.insert().values(
                principal_hash=principal_hash,
                key_hash=key_hash,
                request_hash=request_hash,
                status="pending",
                response=None,
                created_at=now,
                updated_at=now,
            )
        )
        created = store.create_many(entity, rows, principal, connection=connection)
        queued_jobs: list[tuple[int, int]] = []
        if trigger_workflows:
            enqueuer = store.workflow_enqueuer
            if enqueuer is None:
                raise RuntimeError("Nie skonfigurowano trwałej kolejki workflow importu.")
            for record in created:
                job_id = enqueuer.enqueue_event(
                    connection,
                    "record.created",
                    entity,
                    record,
                    principal,
                    idempotency_key=(
                        f"import:{principal_hash}:{key_hash}:record:{record['id']}:record.created"
                    ),
                )
                if job_id is not None:
                    queued_jobs.append((int(record["id"]), job_id))
            linked_count = connection.execute(
                select(func.count()).select_from(IMPORT_WORKFLOW_JOBS_TABLE)
            ).scalar_one()
            if linked_count + len(queued_jobs) > IMPORT_WORKFLOW_JOBS_MAX_ENTRIES:
                raise ImportWorkflowOutboxCapacityError(
                    "Kolejka powiązań workflow importu osiągnęła limit; nie zapisano importu."
                )
            if queued_jobs:
                connection.execute(
                    IMPORT_WORKFLOW_JOBS_TABLE.insert(),
                    [
                        {
                            "principal_hash": principal_hash,
                            "key_hash": key_hash,
                            "job_id": job_id,
                            "request_hash": request_hash,
                            "entity_name": entity,
                            "created_at": now,
                        }
                        for _record_id, job_id in queued_jobs
                    ],
                )

        response: dict[str, Any] = {
            "created": len(created),
            "workflows_requested": trigger_workflows,
            "workflow_runs": {"success": 0, "failed": 0},
        }
        if trigger_workflows:
            pending_count = len(queued_jobs)
            response["workflow_status"] = "pending" if pending_count else "completed"
            response["workflow_jobs"] = {
                "pending": pending_count,
                "running": 0,
                "completed": 0,
                "failed": 0,
            }
            response["_entity_name"] = entity
        connection.execute(
            update(IMPORT_IDEMPOTENCY_TABLE)
            .where(
                IMPORT_IDEMPOTENCY_TABLE.c.principal_hash == principal_hash,
                IMPORT_IDEMPOTENCY_TABLE.c.key_hash == key_hash,
            )
            .values(status="completed", response=response, updated_at=int(time.time()))
        )
        return ImportCommitReceipt(response, False, created)

