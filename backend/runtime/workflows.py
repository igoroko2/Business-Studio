"""Bounded interpreter for declarative Blueprint workflows.

Workflow documents are data, never Python or SQL. Every data operation is
validated by RecordStore and checked against the active Blueprint role.
"""

from __future__ import annotations

import hashlib
import inspect
import json
import logging
import math
import re
import time
from collections import deque
from collections.abc import Callable, Mapping
from datetime import UTC, date, datetime, timedelta
from datetime import time as wall_time
from decimal import Decimal
from threading import Event, Thread
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import (
    Column,
    DateTime,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    delete,
    insert,
    select,
    update,
)
from sqlalchemy import (
    inspect as sa_inspect,
)
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from core.blueprint import (
    Action,
    Blueprint,
    BranchStep,
    CreateRecordStep,
    DeleteRecordStep,
    ForEachStep,
    IntegrationCallStep,
    QueryRecordsStep,
    Scope,
    SetVariableStep,
    TryCatchStep,
    UpdateRecordStep,
    Workflow,
    WorkflowCondition,
    WorkflowStep,
    WorkflowValueReference,
)
from core.integrations import IntegrationRegistry, integration_action_permissions
from runtime.permissions import (
    PermissionDenied,
    RuntimePrincipal,
    authorize,
    authorize_integration,
    can_access_page,
)
from runtime.records import (
    AnalyticsFilter,
    RecordNotFound,
    RecordStore,
    RecordValidationError,
    RelationTargetUnavailable,
)
from runtime.report_recipients import ReportRecipientAllowlist
from runtime.schema import blueprint_fingerprint
from runtime.workflow_queue import (
    MAX_JOB_EVENT_DEPTH,
    WorkflowJobQueue,
    abandon_external_workflow_effect,
    begin_external_workflow_effect,
    complete_workflow_effect,
    encode_json,
    ensure_workflow_queue_tables,
    load_recorded_workflow_effect,
)

LOG_TABLE_NAME = "business_studio_workflow_runs"
SCHEDULE_TABLE_NAME = "business_studio_workflow_schedules"
MAX_QUEUED_EVENTS = 100
MAX_EXECUTED_STEPS = 500
MAX_BRANCH_DEPTH = 8
LOG_RETENTION_DAYS = 30
LOG_MAX_ROWS = 10_000
LOG_PRUNE_INTERVAL_SECONDS = 3600
MAX_WORKFLOW_OUTPUT_STRING_CHARS = 5_000
MAX_WORKFLOW_OUTPUT_CELL_CHARS = 1_000
MAX_WORKFLOW_OUTPUT_RECORDS = 100
MAX_WORKFLOW_OUTPUT_RESPONSE_BYTES = 1_000_000
MAX_WORKFLOW_RUNTIME_SECONDS = 300

logger = logging.getLogger(__name__)

_logs_meta = MetaData()
_workflow_runs = Table(
    LOG_TABLE_NAME,
    _logs_meta,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("workflow_id", String(63), nullable=False, index=True),
    Column("event", String(32), nullable=False),
    Column("entity", String(63), nullable=True),
    Column("status", String(16), nullable=False),
    Column("started_at", DateTime(timezone=True), nullable=False),
    Column("finished_at", DateTime(timezone=True), nullable=False),
    Column("detail", Text, nullable=False, default="{}"),
)
_workflow_schedules = Table(
    SCHEDULE_TABLE_NAME,
    _logs_meta,
    Column("workflow_id", String(63), primary_key=True),
    Column("interval_seconds", Integer, nullable=False),
    Column("daily_time", String(5), nullable=True),
    Column("timezone", String(64), nullable=True),
    Column("next_run_at", DateTime(timezone=True), nullable=False, index=True),
)


UNKNOWN_EFFECT_MESSAGE = (
    "Wynik wcześniejszego wywołania integracji jest nieznany (mogło zostać wykonane). "
    "Sprawdź skutek u dostawcy; ponowienie wymaga potwierdzenia administratora."
)


class WorkflowExecutionError(RuntimeError):
    """The workflow configuration or one of its bounded actions failed."""


class UnknownExternalEffectError(WorkflowExecutionError):
    """An external call may have been performed; only an operator may resolve it.

    Never handled by ``try_catch``: catch steps (e.g. compensation) assume the
    operation did not happen, and a successful catch would hide the unresolved
    effect by completing the job.
    """


def ensure_workflow_log_table(engine: Engine) -> None:
    """Create the workflow run log and scheduler tables when Runtime is prepared."""
    _logs_meta.create_all(engine, tables=[_workflow_runs, _workflow_schedules], checkfirst=True)
    _ensure_schedule_columns(engine)
    ensure_workflow_queue_tables(engine)


def _ensure_schedule_columns(engine: Engine) -> None:
    """Add calendar-schedule fields to Runtime databases created by earlier releases."""
    existing = {column["name"] for column in sa_inspect(engine).get_columns(SCHEDULE_TABLE_NAME)}
    missing = (("daily_time", 5), ("timezone", 64))
    add_if_missing = engine.dialect.name == "postgresql"
    with engine.begin() as connection:
        for column_name, length in missing:
            if column_name in existing:
                continue
            optional = " IF NOT EXISTS" if add_if_missing else ""
            connection.exec_driver_sql(
                f"ALTER TABLE {SCHEDULE_TABLE_NAME} ADD COLUMN{optional} "
                f"{column_name} VARCHAR({length}) NULL"
            )


def _daily_instant(local_date: date, schedule_time: wall_time, zone: ZoneInfo) -> datetime | None:
    """Resolve one local wall-clock occurrence; skip nonexistent DST times and choose fold 0."""
    naive = datetime.combine(local_date, schedule_time)
    candidates: list[datetime] = []
    for fold in (0, 1):
        local = naive.replace(tzinfo=zone, fold=fold)
        round_trip = local.astimezone(UTC).astimezone(zone).replace(tzinfo=None)
        if round_trip == naive:
            instant = local.astimezone(UTC)
            if instant not in candidates:
                candidates.append(instant)
    return min(candidates) if candidates else None


def _next_daily_run(after: datetime, daily_time: str, timezone: str) -> datetime:
    """Find the next valid daily wall-clock occurrence strictly after an instant."""
    current = after.replace(tzinfo=UTC) if after.tzinfo is None else after.astimezone(UTC)
    zone = ZoneInfo(timezone)
    schedule_time = wall_time.fromisoformat(daily_time)
    first_date = current.astimezone(zone).date()
    for offset in range(0, 371):
        instant = _daily_instant(first_date + timedelta(days=offset), schedule_time, zone)
        if instant is not None and instant > current:
            return instant
    raise ValueError("Nie znaleziono następnego uruchomienia harmonogramu daily.")


def _latest_daily_run(at: datetime, daily_time: str, timezone: str) -> datetime | None:
    """Find the most recent valid daily wall-clock occurrence at or before an instant."""
    current = at.replace(tzinfo=UTC) if at.tzinfo is None else at.astimezone(UTC)
    zone = ZoneInfo(timezone)
    schedule_time = wall_time.fromisoformat(daily_time)
    last_date = current.astimezone(zone).date()
    for offset in range(0, 371):
        instant = _daily_instant(last_date - timedelta(days=offset), schedule_time, zone)
        if instant is not None and instant <= current:
            return instant
    return None


# Events whose workflows read trigger.params (report.completed: stored snapshot values).
_PARAMETER_EVENTS = frozenset({"manual", "webhook", "report.completed"})


class WorkflowExecutor:
    def __init__(
        self,
        blueprint: Blueprint,
        engine: Engine,
        integrations: Mapping[str, Callable[..., Any]] | None = None,
        integration_actions: Mapping[str, Callable[..., Any]] | None = None,
        integration_registry: IntegrationRegistry | None = None,
        principal_loader: Callable[[str, str | None], RuntimePrincipal | None] | None = None,
        recipient_allowlist: ReportRecipientAllowlist | None = None,
    ) -> None:
        self.blueprint = blueprint
        self.engine = engine
        # #242: report.completed jobs may e-mail only approved recipients.
        self.recipient_allowlist = recipient_allowlist
        self.fingerprint = blueprint_fingerprint(blueprint)
        self.queue = WorkflowJobQueue(engine)
        self.records = RecordStore(blueprint, engine, workflow_enqueuer=self)
        self.integrations = integrations or {}
        self.integration_actions = integration_actions or {}
        self.integration_registry = integration_registry
        self.principal_loader = principal_loader
        self._last_prune: datetime | None = None
        self._worker_id = str(uuid4())
        ensure_workflow_log_table(engine)
        self._synchronize_schedules()

    def enqueue_event(
        self,
        connection: Any,
        event: str,
        entity: str,
        record: dict[str, Any],
        principal: RuntimePrincipal,
        *,
        idempotency_key: str | None = None,
        event_depth: int = 0,
    ) -> int | None:
        """Enqueue matching record workflows in the transaction that changed the record."""
        workflow_ids = [
            workflow.id
            for workflow in self.blueprint.workflows
            if workflow.enabled
            and workflow.trigger.event == event
            and workflow.trigger.entity == entity
        ]
        if not workflow_ids:
            return None
        if event_depth > MAX_JOB_EVENT_DEPTH:
            raise WorkflowExecutionError(
                f"Przekroczono limit {MAX_JOB_EVENT_DEPTH} zdarzeń w łańcuchu workflow."
            )
        return self.queue.enqueue(
            connection,
            event=event,
            entity=entity,
            record=record,
            role=principal.role,
            user_id=principal.user_id,
            workflow_ids=workflow_ids,
            blueprint_fingerprint=self.fingerprint,
            idempotency_key=idempotency_key,
            event_depth=event_depth,
        )

    def dispatch(
        self,
        event: str,
        entity: str | None,
        record: dict[str, Any] | None,
        principal: RuntimePrincipal,
        *,
        workflow_id: str | None = None,
        trigger_params: Mapping[str, Any] | None = None,
        workflow_ids: list[str] | None = None,
        job_id: int | None = None,
        durable: bool = False,
        event_depth: int = 0,
        lease_worker_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Execute matching flows and any record events they generate."""
        if event not in {
            "manual",
            "scheduled",
            "webhook",
            "record.created",
            "record.updated",
            "record.deleted",
            "report.completed",
        }:
            raise WorkflowExecutionError("Nieobsługiwane zdarzenie workflow.")
        if event == "report.completed" and not workflow_ids:
            # Report node ids are unique only per page; the queued job names the
            # workflows whose trigger pins the page and report of the finished run.
            raise WorkflowExecutionError("Zdarzenie report.completed wymaga listy workflow.")
        if event in {"manual", "scheduled"} and workflow_id is None:
            raise WorkflowExecutionError("Uruchomienie workflow wymaga workflow_id.")

        queue = deque([(event, entity, record)])
        results: list[dict[str, Any]] = []
        events_seen = 0
        while queue:
            current_event, current_entity, current_record = queue.popleft()
            events_seen += 1
            if events_seen > MAX_QUEUED_EVENTS:
                # Rekord jest już zapisany przez wywołującego, więc nie rzucamy wyjątku
                # (to dawało 500 po zapisie). Przerywamy kolejkę i zgłaszamy błąd w wyniku.
                queue.clear()
                results.append(
                    {
                        "id": None,
                        "workflow_id": None,
                        "status": "failed",
                        "steps": [],
                        "error": "Przekroczono limit zdarzeń workflow.",
                    }
                )
                break
            for workflow in self.blueprint.workflows:
                if workflow_ids is not None and workflow.id not in workflow_ids:
                    continue
                if (
                    current_event in {"manual", "scheduled"}
                    and workflow_id is not None
                    and workflow.id != workflow_id
                ):
                    continue
                if not workflow.enabled or not self._matches(
                    workflow, current_event, current_entity
                ):
                    continue
                if current_event == "report.completed":
                    # The snapshot is delivered as the schedule owner saw it; re-check
                    # that the owner may still read the report before any step runs.
                    self._authorize_report_delivery(
                        workflow.trigger.page_id, workflow.trigger.report_id, principal
                    )
                results.append(
                    self._run_one(
                        workflow,
                        current_event,
                        current_entity,
                        current_record,
                        principal,
                        queue,
                        job_id=job_id,
                        durable=durable,
                        event_depth=event_depth,
                        lease_worker_id=lease_worker_id,
                        trigger_params=(trigger_params or {})
                        if current_event in _PARAMETER_EVENTS
                        else None,
                    )
                )
        return results

    @staticmethod
    def _matches(workflow: Workflow, event: str, entity: str | None) -> bool:
        if workflow.trigger.event != event:
            return False
        if event == "manual":
            return True
        if event == "webhook":
            return workflow.trigger.webhook_id == entity
        if event == "report.completed":
            return workflow.trigger.report_id == entity
        return workflow.trigger.entity == entity

    def _authorize_report_delivery(
        self, page_id: str | None, report_id: str | None, principal: RuntimePrincipal
    ) -> None:
        for page in self.blueprint.pages:
            if page.id != page_id:
                continue
            pending = [page.root]
            while pending:
                node = pending.pop()
                if node.id == report_id and node.type == "report":
                    entity = node.props.get("entity")
                    if not isinstance(entity, str) or not can_access_page(
                        self.blueprint, principal, page.id
                    ):
                        raise PermissionDenied("Właściciel harmonogramu nie ma dostępu do raportu.")
                    authorize(self.blueprint, principal, entity, Action.READ)
                    return
                pending.extend(node.children)
        raise WorkflowExecutionError("Raport zdarzenia report.completed już nie istnieje.")

    def enqueue_report_completed(
        self,
        connection: Any,
        *,
        page_id: str,
        report_id: str,
        run_id: int,
        principal: RuntimePrincipal,
        params: dict[str, Any],
    ) -> int | None:
        """Queue report.completed workflows in the transaction that stored the run.

        The key binds one job to one report run, so a retried or duplicated completion
        cannot queue a second delivery.
        """
        workflow_ids = [
            workflow.id
            for workflow in self.blueprint.workflows
            if workflow.enabled
            and workflow.trigger.event == "report.completed"
            and workflow.trigger.page_id == page_id
            and workflow.trigger.report_id == report_id
        ]
        if not workflow_ids:
            return None
        recipient = params.get("recipient")
        # One job per approved recipient of the run, so a retried completion reuses it.
        suffix = (
            ":" + hashlib.sha256(recipient.encode("utf-8")).hexdigest()[:32]
            if isinstance(recipient, str)
            else ""
        )
        return self.queue.enqueue(
            connection,
            event="report.completed",
            entity=report_id,
            record=None,
            role=principal.role,
            user_id=principal.user_id,
            workflow_ids=workflow_ids,
            blueprint_fingerprint=self.fingerprint,
            idempotency_key=f"report-run:{run_id}{suffix}",
            trigger_params=params,
        )

    def _run_one(
        self,
        workflow: Workflow,
        event: str,
        entity: str | None,
        record: dict[str, Any] | None,
        principal: RuntimePrincipal,
        queue: deque[tuple[str, str | None, dict[str, Any] | None]],
        *,
        job_id: int | None = None,
        durable: bool = False,
        event_depth: int = 0,
        trigger_params: Mapping[str, Any] | None = None,
        lease_worker_id: str | None = None,
    ) -> dict[str, Any]:
        started = datetime.now(UTC)
        context = {
            "event": event,
            "entity": None if event in {"webhook", "report.completed"} else entity,
            "record": record or {},
            "params": dict(trigger_params or {}) if event in _PARAMETER_EVENTS else {},
        }
        variables: dict[str, Any] = {}
        trace: list[dict[str, Any]] = []
        status = "success"
        error_message: str | None = None
        retryable = False
        deadline = time.monotonic() + MAX_WORKFLOW_RUNTIME_SECONDS
        # [executed step count, step currently running, lease check]; the second
        # item lets the run history name the step that failed, the third stops a
        # worker that lost its job lease before it calls an external provider.
        lease_check = (
            (lambda: self.queue.holds_lease(job_id, lease_worker_id))
            if job_id is not None and lease_worker_id is not None
            else None
        )
        progress: list[Any] = [0, None, lease_check]
        try:
            if workflow.condition and not self._condition(workflow.condition, context, variables):
                status = "skipped"
            else:
                self._run_steps(
                    workflow.steps,
                    context,
                    variables,
                    principal,
                    queue,
                    trace,
                    progress,
                    0,
                    deadline=deadline,
                    idempotency_prefix=(
                        f"workflow-job:{job_id}:{workflow.id}" if job_id is not None else None
                    ),
                    durable=durable,
                    event_depth=event_depth,
                )
        except Exception as error:  # failures are persisted for Builder diagnostics
            status = "failed"
            if progress[1] is not None:
                trace.append(self._failed_step_trace(progress[1]))
            retryable = not isinstance(error, PermissionDenied) and isinstance(
                error, (TimeoutError, ConnectionError, OSError, SQLAlchemyError)
            )
            safe_errors = (
                WorkflowExecutionError,
                PermissionDenied,
                RecordNotFound,
                RecordValidationError,
                RelationTargetUnavailable,
            )
            if isinstance(error, safe_errors):
                message = str(error)
            elif event in _PARAMETER_EVENTS and trigger_params:
                message = self._redact_parameters(str(error), trigger_params)
            else:
                logger.error(
                    "Błąd wykonania workflow %s (typ=%s).",
                    workflow.id,
                    type(error).__name__,
                )
                message = f"Operacja workflow nie powiodła się ({type(error).__name__})."
            error_message = self._redact_parameters(
                message, trigger_params if event in _PARAMETER_EVENTS else None
            )[:1000]
        finished = datetime.now(UTC)
        detail = {"steps": trace, "error": error_message}
        if job_id is not None:
            detail["job_id"] = job_id
        with self.engine.begin() as connection:
            result = connection.execute(
                insert(_workflow_runs).values(
                    workflow_id=workflow.id,
                    event=event,
                    entity=entity,
                    status=status,
                    started_at=started,
                    finished_at=finished,
                    detail=json.dumps(detail, ensure_ascii=False, default=str),
                )
            )
            run_id = result.inserted_primary_key[0]
        response = {
            "id": run_id,
            "workflow_id": workflow.id,
            "status": status,
            "retryable": retryable,
            **detail,
        }
        if event == "manual":
            response["outputs"] = (
                self._safe_manual_outputs(workflow, variables) if status == "success" else {}
            )
        return response

    @staticmethod
    def _failed_step_trace(step: Any) -> dict[str, Any]:
        """Trace entry for the step that raised; same safe fields as a success entry."""
        entry: dict[str, Any] = {"type": step.type}
        if isinstance(step, SetVariableStep):
            entry["name"] = step.name
        elif isinstance(step, IntegrationCallStep):
            entry["integration"] = step.integration
            if step.action is not None:
                entry.update({"action": step.action, "version": step.integration_version})
        elif isinstance(getattr(step, "entity", None), str):
            entry["entity"] = step.entity
        entry["status"] = "failed"
        return entry

    @staticmethod
    def _safe_manual_outputs(workflow: Workflow, variables: Mapping[str, Any]) -> dict[str, Any]:
        """Expose explicitly declared, bounded values; never store them in run detail."""
        outputs: dict[str, Any] = {}
        response_bytes = 0
        for output in workflow.outputs:
            value = variables.get(output.name)
            if output.value_type == "records":
                if not isinstance(value, list):
                    continue
                fields = output.fields
                rows: list[dict[str, Any]] = []
                truncated = len(value) > MAX_WORKFLOW_OUTPUT_RECORDS
                for record in value[:MAX_WORKFLOW_OUTPUT_RECORDS]:
                    if not isinstance(record, Mapping):
                        truncated = True
                        continue
                    record_id = record.get("id")
                    if type(record_id) is not int or record_id < 1:
                        truncated = True
                        continue
                    row: dict[str, Any] = {"id": record_id}
                    valid = True
                    for field_name in fields:
                        cell = record.get(field_name)
                        if cell is None or isinstance(cell, bool):
                            row[field_name] = cell
                        elif isinstance(cell, str):
                            row[field_name] = cell[:MAX_WORKFLOW_OUTPUT_CELL_CHARS]
                            truncated = truncated or len(cell) > MAX_WORKFLOW_OUTPUT_CELL_CHARS
                        elif isinstance(cell, int) and abs(cell) <= 9_007_199_254_740_991:
                            row[field_name] = cell
                        elif isinstance(cell, float) and math.isfinite(cell):
                            row[field_name] = cell
                        elif isinstance(cell, Decimal) and cell.is_finite():
                            numeric = float(cell)
                            if (
                                abs(cell) <= Decimal(9_007_199_254_740_991)
                                and math.isfinite(numeric)
                                and Decimal(str(numeric)) == cell
                            ):
                                row[field_name] = numeric
                            else:
                                valid = False
                                break
                        elif isinstance(cell, date | datetime):
                            row[field_name] = cell.isoformat()
                        else:
                            valid = False
                            break
                    if not valid:
                        truncated = True
                        continue
                    row_bytes = len(
                        json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                    )
                    if response_bytes + row_bytes > MAX_WORKFLOW_OUTPUT_RESPONSE_BYTES:
                        truncated = True
                        break
                    rows.append(row)
                    response_bytes += row_bytes
                outputs[output.name] = {"records": rows, "truncated": truncated}
            elif value is None:
                outputs[output.name] = value
            elif output.value_type == "text" and isinstance(value, str):
                outputs[output.name] = value[:MAX_WORKFLOW_OUTPUT_STRING_CHARS]
            elif output.value_type == "number":
                if isinstance(value, int) and not isinstance(value, bool):
                    if abs(value) <= 9_007_199_254_740_991:
                        outputs[output.name] = value
                elif isinstance(value, float) and math.isfinite(value):
                    outputs[output.name] = value
                elif isinstance(value, Decimal) and value.is_finite():
                    numeric = float(value)
                    if (
                        abs(value) <= Decimal(9_007_199_254_740_991)
                        and math.isfinite(numeric)
                        and Decimal(str(numeric)) == value
                    ):
                        outputs[output.name] = numeric
            elif output.value_type == "boolean" and isinstance(value, bool):
                outputs[output.name] = value
            elif output.value_type == "date" and isinstance(value, str):
                try:
                    parsed_date = date.fromisoformat(value)
                except ValueError:
                    continue
                if parsed_date.isoformat() == value:
                    outputs[output.name] = value
            elif output.value_type == "datetime" and isinstance(value, str):
                if re.fullmatch(
                    r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:Z|[+-]\d{2}:\d{2})",
                    value,
                ) is None:
                    continue
                try:
                    parsed_datetime = datetime.fromisoformat(value.replace("Z", "+00:00"))
                    if parsed_datetime.tzinfo is None or parsed_datetime.utcoffset() is None:
                        continue
                    if parsed_datetime.microsecond:
                        continue
                    normalized = parsed_datetime.astimezone(UTC)
                    outputs[output.name] = (
                        f"{normalized.year:04d}-{normalized.month:02d}-{normalized.day:02d}T"
                        f"{normalized.hour:02d}:{normalized.minute:02d}:{normalized.second:02d}Z"
                    )
                except (ValueError, OverflowError):
                    continue

        def encoded_size() -> int:
            encoded = json.dumps(outputs, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            return len(encoded)

        while encoded_size() > MAX_WORKFLOW_OUTPUT_RESPONSE_BYTES:
            oversized_collection = next(
                (
                    value
                    for value in reversed(list(outputs.values()))
                    if isinstance(value, dict)
                    and isinstance(value.get("records"), list)
                    and value["records"]
                ),
                None,
            )
            if oversized_collection is None:
                break
            oversized_collection["records"].pop()
            oversized_collection["truncated"] = True
        return outputs

    @staticmethod
    def _redact_parameters(message: str, parameters: Mapping[str, Any] | None) -> str:
        """Avoid persisting declared manual inputs echoed by failed providers."""
        for value in (parameters or {}).values():
            if value is None:
                continue
            if isinstance(value, str):
                if not value:
                    continue
                candidates = {value}
                encoded = json.dumps(value, ensure_ascii=False)[1:-1]
                if encoded:
                    candidates.add(encoded)
                for candidate in sorted(candidates, key=len, reverse=True):
                    message = message.replace(candidate, "[wartość parametru]")
                continue

            candidates = {str(value)}
            if isinstance(value, bool):
                candidates.add(str(value).lower())
            for candidate in candidates:
                message = re.sub(
                    rf"(?<![\w.]){re.escape(candidate)}(?![\w.])",
                    "[wartość parametru]",
                    message,
                )
        return message

    def _run_steps(
        self,
        steps: list[WorkflowStep],
        context: dict[str, Any],
        variables: dict[str, Any],
        principal: RuntimePrincipal,
        queue: deque[tuple[str, str | None, dict[str, Any] | None]],
        trace: list[dict[str, Any]],
        count: list[Any],
        depth: int,
        *,
        deadline: float,
        idempotency_prefix: str | None,
        durable: bool,
        event_depth: int,
    ) -> None:
        if depth > MAX_BRANCH_DEPTH:
            raise WorkflowExecutionError("Przekroczono limit zagnieżdżenia gałęzi.")
        for step in steps:
            # A step should be attributed as failed only after its admission
            # checks pass. Timeouts and the execution limit can reject a step
            # before any part of it has started.
            count[1] = None
            if time.monotonic() > deadline:
                raise TimeoutError("Workflow przekroczył limit czasu wykonania.")
            if count[0] >= MAX_EXECUTED_STEPS:
                raise WorkflowExecutionError("Przekroczono limit kroków workflow.")
            count[0] += 1
            count[1] = step
            effect_key = (
                f"{idempotency_prefix}:{count[0]}" if idempotency_prefix is not None else None
            )
            if isinstance(step, SetVariableStep):
                variables[step.name] = self._resolve(step.value, context, variables)
                trace.append({"type": step.type, "name": step.name, "status": "success"})
            elif isinstance(step, CreateRecordStep):
                scope = authorize(self.blueprint, principal, step.entity, Action.CREATE)
                if scope is Scope.OWN and principal.user_id is None:
                    raise WorkflowExecutionError(
                        "Uprawnienie own wymaga identyfikatora użytkownika."
                    )
                values = self._resolve_mapping(step.values, context, variables)
                created = self.records.create(
                    step.entity,
                    values,
                    principal,
                    idempotency_key=effect_key,
                    enqueue_workflow_events=durable,
                    event_depth=event_depth + 1,
                )
                if not durable:
                    queue.append(("record.created", step.entity, created))
                trace.append({"type": step.type, "entity": step.entity, "status": "success"})
            elif isinstance(step, UpdateRecordStep):
                scope = authorize(self.blueprint, principal, step.entity, Action.UPDATE)
                record_id = self._resolve(step.record_id, context, variables)
                if isinstance(record_id, bool) or not isinstance(record_id, int):
                    raise WorkflowExecutionError(
                        "record_id musi rozwiązać się do liczby całkowitej."
                    )
                values = self._resolve_mapping(step.values, context, variables)
                updated = self.records.update(
                    step.entity,
                    record_id,
                    values,
                    principal,
                    scope,
                    idempotency_key=effect_key,
                    enqueue_workflow_events=durable,
                    event_depth=event_depth + 1,
                )
                if not durable:
                    queue.append(("record.updated", step.entity, updated))
                trace.append({"type": step.type, "entity": step.entity, "status": "success"})
            elif isinstance(step, DeleteRecordStep):
                scope = authorize(self.blueprint, principal, step.entity, Action.DELETE)
                record_id = self._resolve(step.record_id, context, variables)
                if isinstance(record_id, bool) or not isinstance(record_id, int):
                    raise WorkflowExecutionError(
                        "record_id musi rozwiązać się do liczby całkowitej."
                    )
                deleted = self.records.delete(
                    step.entity,
                    record_id,
                    principal,
                    scope,
                    idempotency_key=effect_key,
                    enqueue_workflow_events=durable,
                    event_depth=event_depth + 1,
                )
                if not durable:
                    queue.append(("record.deleted", step.entity, deleted))
                trace.append({"type": step.type, "entity": step.entity, "status": "success"})
            elif isinstance(step, QueryRecordsStep):
                scope = authorize(self.blueprint, principal, step.entity, Action.READ)
                if step.filters:
                    filters: list[AnalyticsFilter] = []
                    for rule in step.filters:
                        resolved = self._resolve(rule.value, context, variables)
                        if isinstance(resolved, bool):
                            value = "true" if resolved else "false"
                        elif isinstance(resolved, (str, int, float, Decimal, date, datetime)):
                            value = str(resolved)
                        else:
                            raise WorkflowExecutionError(
                                "Wartość filtra query_records musi rozwiązać się "
                                "do tekstu, liczby albo daty."
                            )
                        if not value.strip():
                            raise WorkflowExecutionError(
                                "Wartość filtra query_records nie może być pusta."
                            )
                        try:
                            filters.append(
                                AnalyticsFilter(
                                    field=rule.field,
                                    operator=rule.operator,
                                    value=value,
                                )
                            )
                        except ValueError as error:
                            raise WorkflowExecutionError(
                                "Wartość filtra query_records jest nieprawidłowa."
                            ) from error
                    records, total = self.records.query(
                        step.entity,
                        principal,
                        scope,
                        limit=step.limit,
                        analytics_filters=filters,
                    )
                    if total > step.limit:
                        raise WorkflowExecutionError(
                            "Filtrowane query_records przekracza limit wyników; "
                            "workflow przerwano bez użycia częściowej listy."
                        )
                else:
                    # Preserve the original bounded read path and its truncated-output
                    # behavior for existing Blueprints without filters.
                    records = self.records.list(
                        step.entity,
                        principal,
                        scope,
                        limit=step.limit,
                    )
                variables[step.variable] = records
                trace.append({"type": step.type, "entity": step.entity, "status": "success"})
            elif isinstance(step, ForEachStep):
                items = self._resolve(step.items, context, variables)
                if not isinstance(items, list):
                    raise WorkflowExecutionError("for_each wymaga listy danych.")
                if len(items) > 100:
                    raise WorkflowExecutionError("for_each przekracza limit 100 elementów.")
                for item in items:
                    variables[step.item_variable] = item
                    self._run_steps(
                        step.steps,
                        context,
                        variables,
                        principal,
                        queue,
                        trace,
                        count,
                        depth + 1,
                        deadline=deadline,
                        idempotency_prefix=idempotency_prefix,
                        durable=durable,
                        event_depth=event_depth,
                    )
                trace.append({"type": step.type, "count": len(items), "status": "success"})
            elif isinstance(step, TryCatchStep):
                try:
                    self._run_steps(
                        step.try_steps,
                        context,
                        variables,
                        principal,
                        queue,
                        trace,
                        count,
                        depth + 1,
                        deadline=deadline,
                        idempotency_prefix=idempotency_prefix,
                        durable=durable,
                        event_depth=event_depth,
                    )
                except UnknownExternalEffectError:
                    # Not a handled failure: the job must stay visibly unresolved.
                    raise
                except Exception as error:
                    variables[step.error_variable] = str(error)[:1000]
                    self._run_steps(
                        step.catch_steps,
                        context,
                        variables,
                        principal,
                        queue,
                        trace,
                        count,
                        depth + 1,
                        deadline=deadline,
                        idempotency_prefix=idempotency_prefix,
                        durable=durable,
                        event_depth=event_depth,
                    )
                trace.append({"type": step.type, "status": "success"})
            elif isinstance(step, IntegrationCallStep):
                if step.action is not None and step.integration_version is not None:
                    required = self._validate_integration_pin(step)
                    # Checked before the provider is resolved or called: no effect marker.
                    authorize_integration(self.blueprint, principal, required)
                    executor_key = (
                        f"{step.integration}@{step.integration_version}:{step.action}"
                    )
                    provider = self.integration_actions.get(executor_key)
                else:
                    provider = self.integrations.get(step.integration)
                if provider is None:
                    raise WorkflowExecutionError(
                        "Wybrana wersja i akcja integracji nie są skonfigurowane przez hosta."
                    )
                payload = self._resolve_mapping(step.payload, context, variables)
                if context["event"] == "report.completed":
                    self._guard_report_delivery(step, payload, context["params"], principal)
                if step.connection_name is not None:
                    payload["_connection_name"] = step.connection_name
                if idempotency_prefix is not None:
                    try:
                        provider_parameters = inspect.signature(provider).parameters
                    except (TypeError, ValueError) as error:
                        raise WorkflowExecutionError(
                            "Nie można zweryfikować obsługi klucza idempotentności integracji."
                        ) from error
                    supports_idempotency_key = any(
                        parameter.name == "idempotency_key"
                        or parameter.kind is inspect.Parameter.VAR_KEYWORD
                        for parameter in provider_parameters.values()
                    )
                    supports_timeout = any(
                        parameter.name == "timeout_seconds"
                        or parameter.kind is inspect.Parameter.VAR_KEYWORD
                        for parameter in provider_parameters.values()
                    )
                    if not supports_idempotency_key or not supports_timeout:
                        raise WorkflowExecutionError(
                            "Provider kolejki musi obsługiwać idempotency_key i timeout_seconds."
                        )
                    if count[2] is not None and not count[2]():
                        raise WorkflowExecutionError(
                            "Zadanie przejął inny worker; integracja nie została wywołana."
                        )
                    operation = self._integration_effect_operation(step, payload, principal)
                    response = self._call_recorded_integration(
                        provider, payload, principal, effect_key, deadline, operation
                    )
                else:
                    response = provider(payload, principal)
                if step.result_variable:
                    variables[step.result_variable] = response
                integration_trace: dict[str, Any] = {
                    "type": step.type,
                    "integration": step.integration,
                    "status": "success",
                }
                if step.action is not None:
                    integration_trace.update(
                        {"action": step.action, "version": step.integration_version}
                    )
                trace.append(integration_trace)
            elif isinstance(step, BranchStep):
                branch = (
                    step.then_steps
                    if self._condition(step.condition, context, variables)
                    else step.else_steps
                )
                trace.append({"type": step.type, "status": "success"})
                self._run_steps(
                    branch,
                    context,
                    variables,
                    principal,
                    queue,
                    trace,
                    count,
                    depth + 1,
                    deadline=deadline,
                    idempotency_prefix=idempotency_prefix,
                    durable=durable,
                    event_depth=event_depth,
                )
            else:  # pragma: no cover - model validation makes this unreachable
                raise WorkflowExecutionError("Nieobsługiwany typ kroku workflow.")

    @staticmethod
    def _integration_effect_operation(
        step: IntegrationCallStep, payload: dict[str, Any], principal: RuntimePrincipal
    ) -> str:
        """Fingerprint the integration contract, resolved input, and caller.

        The effects table has a 32-character operation column. A 124-bit digest
        fits there while keeping credentials, payload values, and user identity
        out of the row.
        """
        contract = {
            "integration": step.integration,
            "version": step.integration_version,
            "manifest_sha256": step.integration_sha256,
            "action": step.action,
            "connection_name": step.connection_name,
            "payload": payload,
            "principal": {"role": principal.role, "user_id": principal.user_id},
        }
        canonical = json.dumps(
            json.loads(encode_json(contract)),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        return f"i{digest[:31]}"

    def _call_recorded_integration(
        self,
        provider: Callable[..., Any],
        payload: dict[str, Any],
        principal: RuntimePrincipal,
        effect_key: str,
        deadline: float,
        operation: str,
    ) -> Any:
        """Call a durable provider at most once per job step unless it deduplicates.

        Semantics (ENG-04, never exactly-once):

        * The step is marked in-flight in a committed row before the provider is
          called and the result is recorded after it returned. A retried job
          replays a recorded result instead of calling again.
        * A provider that is ``workflow_retry_safe`` (it honours
          ``idempotency_key`` or has no side effect) is called again with the same
          key when an earlier attempt left no result: at-least-once, deduplicated
          by the provider.
        * Any other provider is at-most-once. If an earlier attempt started the
          call and never recorded an outcome (worker crash, lost result write) or
          the call failed without the provider flagging the error with
          ``workflow_effect_not_performed`` (timeout, broken connection, HTTP 5xx),
          the job fails terminally as "outcome unknown". Only an administrator
          retry that explicitly releases the marker repeats it.
        """
        retry_safe = getattr(provider, "workflow_retry_safe", False) is True
        with self.engine.begin() as connection:
            state, recorded = begin_external_workflow_effect(
                connection, idempotency_key=effect_key, operation=operation
            )
        if state == "completed":
            return recorded
        if state == "in_flight" and not retry_safe:
            raise UnknownExternalEffectError(UNKNOWN_EFFECT_MESSAGE)
        try:
            response = provider(
                payload,
                principal,
                idempotency_key=effect_key,
                timeout_seconds=max(0.001, deadline - time.monotonic()),
            )
        except Exception as error:
            not_performed = getattr(error, "workflow_effect_not_performed", False) is True
            if not retry_safe and not not_performed:
                # The provider may have executed the call before it failed (timeout,
                # broken connection, 5xx). The marker stays; a retry needs an operator.
                raise UnknownExternalEffectError(
                    f"{UNKNOWN_EFFECT_MESSAGE} ({type(error).__name__})"
                ) from error
            try:
                with self.engine.begin() as connection:
                    abandon_external_workflow_effect(connection, idempotency_key=effect_key)
            except SQLAlchemyError:
                # Fail closed: the marker stays and the next attempt treats it as unknown.
                logger.warning("Nie udało się usunąć znacznika wywołania integracji.")
            raise
        try:
            encoded_ok = True
            encode_json(response)
        except (TypeError, ValueError):
            encoded_ok = False
        if not encoded_ok:
            # The marker stays in-flight: a retry may not replay a result it cannot
            # read, so a non-deduplicating provider is not called a second time.
            logger.warning(
                "Wynik integracji workflow nie jest serializowalny; ponowienie joba "
                "nie odtworzy go z rejestru efektów."
            )
            return response
        with self.engine.begin() as connection:
            if not complete_workflow_effect(
                connection, idempotency_key=effect_key, result=response
            ):
                # A worker that took over our expired lease already recorded a result.
                # Keep it: later steps and replays must all see the same response.
                _found, recorded = load_recorded_workflow_effect(
                    connection, idempotency_key=effect_key, operation=operation
                )
                return recorded
        return response

    def _validate_integration_pin(self, step: IntegrationCallStep) -> list[str]:
        """Fail closed if a versioned action no longer matches its pinned contract.

        Returns the permissions the pinned manifest requires for this action.
        """
        registry = self.integration_registry
        if registry is None:
            raise WorkflowExecutionError(
                "Runtime nie ma skonfigurowanego rejestru przypiętych manifestów integracji."
            )
        manifest = registry.get(step.integration, step.integration_version or "")
        if manifest is None:
            raise WorkflowExecutionError("Nie znaleziono przypiętego manifestu integracji.")
        if registry.fingerprint(manifest) != step.integration_sha256:
            raise WorkflowExecutionError("Skrót przypiętego manifestu integracji jest niezgodny.")
        action = next((item for item in manifest.actions if item.id == step.action), None)
        if action is None:
            raise WorkflowExecutionError("Akcja nie istnieje w przypiętym manifeście integracji.")
        return integration_action_permissions(manifest, action)

    def _guard_report_delivery(
        self,
        step: IntegrationCallStep,
        payload: Mapping[str, Any],
        params: Mapping[str, Any],
        principal: RuntimePrincipal,
    ) -> None:
        """A snapshot leaves the Runtime only by e-mail to its approved recipient.

        Checked right before the call, so a group removed from the deployment list or a
        role no longer granted it stops the delivery even for an already queued job.
        """
        recipient = params.get("recipient")
        group_id = params.get("recipient_group")
        if (
            self.recipient_allowlist is None
            or not isinstance(recipient, str)
            or not isinstance(group_id, str)
            or not self.recipient_allowlist.allows(group_id, recipient, principal.role)
        ):
            raise PermissionDenied("Odbiorca migawki nie jest już zatwierdzony dla tej roli.")
        registry = self.integration_registry
        manifest = (
            registry.get(step.integration, step.integration_version or "")
            if registry is not None and step.action is not None
            else None
        )
        action = (
            next((item for item in manifest.actions if item.id == step.action), None)
            if manifest is not None
            else None
        )
        if action is None or action.email is None:
            raise PermissionDenied(
                "Workflow report.completed może wysłać migawkę tylko akcją e-mail."
            )
        sent_to = payload.get(action.email.recipient_field)
        if not isinstance(sent_to, str) or sent_to.strip().lower() != recipient:
            raise PermissionDenied(
                "Migawkę można wysłać wyłącznie do zatwierdzonego odbiorcy z harmonogramu."
            )

    @classmethod
    def _resolve_mapping(
        cls, values: dict[str, Any], context: dict[str, Any], variables: dict[str, Any]
    ) -> dict[str, Any]:
        return {name: cls._resolve(value, context, variables) for name, value in values.items()}

    @staticmethod
    def _resolve(value: Any, context: dict[str, Any], variables: dict[str, Any]) -> Any:
        if not isinstance(value, WorkflowValueReference):
            return value
        parts = value.ref.split(".")
        root = context if parts[0] == "trigger" else variables
        current: Any = root
        for part in parts[1:] if parts[0] == "trigger" else parts[1:]:
            if not isinstance(current, dict) or part not in current:
                return None
            current = current[part]
        return current

    @classmethod
    def _condition(
        cls, condition: WorkflowCondition, context: dict[str, Any], variables: dict[str, Any]
    ) -> bool:
        left = cls._resolve(WorkflowValueReference(ref=condition.ref), context, variables)
        right = cls._resolve(condition.value, context, variables)
        match condition.operator:
            case "eq":
                return left == right
            case "ne":
                return left != right
            case "is_set":
                return left is not None
            case "contains":
                return isinstance(left, str | list | dict) and right in left
            case "gt":
                return left is not None and right is not None and left > right
            case "gte":
                return left is not None and right is not None and left >= right
            case "lt":
                return left is not None and right is not None and left < right
            case "lte":
                return left is not None and right is not None and left <= right
        raise WorkflowExecutionError("Nieobsługiwany operator warunku.")

    def list_runs(self, *, limit: int = 100) -> list[dict[str, Any]]:
        ensure_workflow_log_table(self.engine)
        with self.engine.connect() as connection:
            rows = connection.execute(
                select(_workflow_runs).order_by(_workflow_runs.c.id.desc()).limit(limit)
            ).mappings()
            result = []
            for row in rows:
                item = dict(row)
                item["detail"] = json.loads(item["detail"])
                result.append(item)
            return result

    def prune_runs(
        self,
        *,
        now: datetime | None = None,
        retention_days: int = LOG_RETENTION_DAYS,
        max_rows: int = LOG_MAX_ROWS,
    ) -> int:
        """Delete run log rows older than the retention window or beyond the row limit."""
        current = now or datetime.now(UTC)
        if current.tzinfo is None:
            current = current.replace(tzinfo=UTC)
        cutoff = current - timedelta(days=retention_days)
        with self.engine.begin() as connection:
            deleted = connection.execute(
                delete(_workflow_runs).where(_workflow_runs.c.finished_at < cutoff)
            ).rowcount
            overflow_id = connection.execute(
                select(_workflow_runs.c.id)
                .order_by(_workflow_runs.c.id.desc())
                .offset(max_rows)
                .limit(1)
            ).scalar()
            if overflow_id is not None:
                deleted += connection.execute(
                    delete(_workflow_runs).where(_workflow_runs.c.id <= overflow_id)
                ).rowcount
        return deleted

    def _prune_if_due(self, current: datetime) -> None:
        """Run log retention at most once per interval; never block the scheduler."""
        interval = timedelta(seconds=LOG_PRUNE_INTERVAL_SECONDS)
        if self._last_prune is not None and current - self._last_prune < interval:
            return
        self._last_prune = current
        try:
            self.prune_runs(now=current)
        except Exception:
            logger.exception("Nie udało się wyczyścić starego logu uruchomień workflow.")
        try:
            self.queue.prune_terminal_jobs(now=current)
        except Exception:
            logger.exception("Nie udało się wyczyścić terminalnych zadań workflow.")

    def _synchronize_schedules(self) -> None:
        configured = {
            workflow.id: workflow
            for workflow in self.blueprint.workflows
            if workflow.trigger.event == "scheduled"
            and (
                workflow.trigger.interval_seconds is not None
                or workflow.trigger.daily_time is not None
            )
        }
        now = datetime.now(UTC)
        with self.engine.begin() as connection:
            existing_rows = connection.execute(select(_workflow_schedules)).mappings().all()
            existing = {row["workflow_id"]: row for row in existing_rows}
            stale = existing.keys() - configured.keys()
            if stale:
                connection.execute(
                    delete(_workflow_schedules).where(_workflow_schedules.c.workflow_id.in_(stale))
                )
            for workflow_id, workflow in configured.items():
                daily_time = workflow.trigger.daily_time
                timezone = workflow.trigger.timezone if daily_time is not None else None
                # The legacy column is NOT NULL; daily_time governs this row when present.
                interval = workflow.trigger.interval_seconds or 86_400
                next_run = (
                    _next_daily_run(now, daily_time, timezone or "UTC")
                    if daily_time is not None
                    else now + timedelta(seconds=interval)
                )
                row = existing.get(workflow_id)
                if row is None:
                    connection.execute(
                        insert(_workflow_schedules).values(
                            workflow_id=workflow_id,
                            interval_seconds=interval,
                            daily_time=daily_time,
                            timezone=timezone,
                            next_run_at=next_run,
                        )
                    )
                elif (
                    row["interval_seconds"] != interval
                    or row["daily_time"] != daily_time
                    or row["timezone"] != timezone
                ):
                    connection.execute(
                        update(_workflow_schedules)
                        .where(_workflow_schedules.c.workflow_id == workflow_id)
                        .values(
                            interval_seconds=interval,
                            daily_time=daily_time,
                            timezone=timezone,
                            next_run_at=next_run,
                        )
                    )

    def run_due_schedules(self, *, now: datetime | None = None) -> list[dict[str, Any]]:
        """Durably enqueue due schedules and coalesce missed intervals to one run."""
        current = now or datetime.now(UTC)
        if current.tzinfo is None:
            current = current.replace(tzinfo=UTC)
        enqueued: list[dict[str, Any]] = []
        with self.engine.begin() as connection:
            due_rows = (
                connection.execute(
                    select(_workflow_schedules)
                    .where(_workflow_schedules.c.next_run_at <= current)
                    .order_by(_workflow_schedules.c.next_run_at)
                    .with_for_update(skip_locked=True)
                )
                .mappings()
                .all()
            )
            for row in due_rows:
                workflow = next(
                    (item for item in self.blueprint.workflows if item.id == row["workflow_id"]),
                    None,
                )
                original_due = row["next_run_at"]
                if original_due.tzinfo is None:
                    original_due = original_due.replace(tzinfo=UTC)
                if row["daily_time"] is not None:
                    timezone = row["timezone"]
                    if not timezone:
                        logger.error(
                            "Harmonogram %s ma godzinę daily bez strefy czasowej.",
                            row["workflow_id"],
                        )
                        connection.execute(
                            update(_workflow_schedules)
                            .where(_workflow_schedules.c.workflow_id == row["workflow_id"])
                            .where(_workflow_schedules.c.next_run_at == row["next_run_at"])
                            .values(next_run_at=current + timedelta(days=1))
                        )
                        continue
                    latest_due = _latest_daily_run(current, row["daily_time"], timezone)
                    if latest_due is None or latest_due < original_due:
                        connection.execute(
                            update(_workflow_schedules)
                            .where(_workflow_schedules.c.workflow_id == row["workflow_id"])
                            .where(_workflow_schedules.c.next_run_at == row["next_run_at"])
                            .values(
                                next_run_at=_next_daily_run(
                                    current, row["daily_time"], timezone
                                )
                            )
                        )
                        continue
                    next_run = _next_daily_run(
                        latest_due, row["daily_time"], timezone
                    )
                else:
                    interval = int(row["interval_seconds"])
                    missed_intervals = max(
                        0, int((current - original_due).total_seconds() // interval)
                    )
                    latest_due = original_due + timedelta(seconds=missed_intervals * interval)
                    next_run = latest_due + timedelta(seconds=interval)
                result = connection.execute(
                    update(_workflow_schedules)
                    .where(_workflow_schedules.c.workflow_id == row["workflow_id"])
                    .where(_workflow_schedules.c.next_run_at == row["next_run_at"])
                    .values(next_run_at=next_run)
                )
                if result.rowcount != 1 or workflow is None or workflow.run_as_role is None:
                    continue
                job_id = self.queue.enqueue_scheduled(
                    connection,
                    workflow_id=workflow.id,
                    role=workflow.run_as_role,
                    blueprint_fingerprint=self.fingerprint,
                    scheduled_for=latest_due,
                    now=current,
                )
                if job_id is not None:
                    enqueued.append({"job_id": job_id, "workflow_id": workflow.id})
        self._prune_if_due(current)
        return enqueued

    def run_next_job(self, *, now: datetime | None = None) -> dict[str, Any] | None:
        """Claim and execute one durable job, recovering expired leases on demand."""
        current = now or datetime.now(UTC)
        if current.tzinfo is None:
            current = current.replace(tzinfo=UTC)
        job = self.queue.claim(worker_id=self._worker_id, now=current)
        if job is None:
            self._prune_if_due(current)
            return None

        if job["blueprint_fingerprint"] != self.fingerprint:
            status = self.queue.fail_or_retry(
                job,
                self._worker_id,
                "Zadanie pochodzi z innej wersji Blueprintu; nie uruchomiono go automatycznie.",
                retryable=False,
                now=current,
            )
            return {"job_id": job["id"], "status": status}

        stop_heartbeat = Event()

        def heartbeat_loop() -> None:
            interval = max(1, self.queue.lease_seconds // 3)
            while not stop_heartbeat.wait(interval):
                try:
                    if not self.queue.heartbeat(job["id"], self._worker_id):
                        logger.warning("Utracono dzierżawę workflow job %s.", job["id"])
                        return
                except Exception:
                    logger.exception("Nie udało się odnowić dzierżawy workflow job %s.", job["id"])

        heartbeat = Thread(
            target=heartbeat_loop,
            name=f"workflow-heartbeat-{job['id']}",
            daemon=True,
        )
        heartbeat.start()
        try:
            principal = (
                self.principal_loader(job["principal_role"], job["principal_user_id"])
                if self.principal_loader is not None
                else RuntimePrincipal(
                    role=job["principal_role"], user_id=job["principal_user_id"]
                )
            )
            if principal is None:
                raise WorkflowExecutionError(
                    "Konto użytkownika jest nieaktywne; zadanie nie zostało wykonane."
                )
            results = self.dispatch(
                job["event"],
                job["entity"],
                job["record"],
                principal,
                workflow_id=(
                    job["workflow_ids"][0]
                    if job["event"] in {"manual", "scheduled"}
                    and job["workflow_ids"]
                    else None
                ),
                workflow_ids=job["workflow_ids"],
                job_id=job["id"],
                trigger_params=job["trigger_params"],
                durable=True,
                event_depth=job["event_depth"],
                lease_worker_id=self._worker_id,
            )
        except Exception as error:
            logger.exception("Nieobsłużony błąd workflow job %s.", job["id"])
            retryable = not isinstance(error, PermissionDenied) and isinstance(
                error, (TimeoutError, ConnectionError, OSError, SQLAlchemyError)
            )
            status = self.queue.fail_or_retry(
                job,
                self._worker_id,
                f"Błąd workera workflow ({type(error).__name__}).",
                retryable=retryable,
                now=current,
            )
            return {"job_id": job["id"], "status": status}
        finally:
            stop_heartbeat.set()
            heartbeat.join(timeout=2)

        failures = [item for item in results if item.get("status") == "failed"]
        if not failures:
            completed = self.queue.complete(job["id"], self._worker_id)
            status = "completed" if completed else "lost_lease"
        else:
            retryable = any(item.get("retryable") for item in failures)
            error = next(
                (str(item.get("error")) for item in failures if item.get("error")),
                "Workflow zakończył się błędem.",
            )
            status = self.queue.fail_or_retry(
                job, self._worker_id, error, retryable=retryable, now=current
            )
        self._prune_if_due(current)
        return {"job_id": job["id"], "status": status, "runs": results}
