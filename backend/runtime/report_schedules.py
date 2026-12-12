"""Durable, permission-scoped schedules and snapshots for Runtime reports."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, ValidationError, field_validator
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
    and_,
    delete,
    func,
    insert,
    or_,
    select,
    true,
    update,
)
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from core.blueprint import (
    IDENTIFIER,
    Action,
    Blueprint,
    Entity,
    FieldType,
    Page,
    StrictModel,
    ViewNode,
)
from runtime.permissions import PermissionDenied, RuntimePrincipal, authorize, can_access_page
from runtime.records import (
    MAX_ANALYTICS_GROUPS,
    AnalyticsFilter,
    RecordNotFound,
    RecordStore,
    RecordValidationError,
)
from runtime.report_recipients import (
    RecipientNotAllowed,
    ReportRecipientAllowlist,
    validate_schedule_recipient_groups,
)
from runtime.workflows import _latest_daily_run, _next_daily_run

SCHEDULE_TABLE = "business_studio_report_schedules"
RUN_TABLE = "business_studio_report_runs"
REPORT_RUN_MAX_ATTEMPTS = 5
REPORT_RUN_LEASE_SECONDS = 120
REPORT_RUN_RETRY_BASE_SECONDS = 30
REPORT_RUN_RETRY_MAX_SECONDS = 1800
REPORT_RUN_RETENTION_DAYS = 90
REPORT_RUN_MAX_RESULT_BYTES = 1_000_000
MAX_REPORT_SCHEDULES = 100
ReportDatePeriod = Literal[
    "today", "yesterday", "last_7_days", "last_30_days", "this_month", "previous_month"
]
REPORT_DATE_PERIOD_LABELS = {
    "today": "Dzisiaj",
    "yesterday": "Wczoraj",
    "last_7_days": "Ostatnie 7 dni (z dziś)",
    "last_30_days": "Ostatnie 30 dni (z dziś)",
    "this_month": "Bieżący miesiąc (do dnia wykonania)",
    "previous_month": "Poprzedni miesiąc",
}

_metadata = MetaData()
_schedules = Table(
    SCHEDULE_TABLE,
    _metadata,
    Column("id", String(36), primary_key=True),
    Column("report_id", String(64), nullable=False, index=True),
    Column("page_id", String(63), nullable=False),
    Column("report_config", Text, nullable=False),
    Column("owner_role", String(128), nullable=False),
    Column("owner_user_id", String(255), nullable=True),
    Column("daily_time", String(5), nullable=False),
    Column("timezone", String(64), nullable=False),
    Column("next_run_at", DateTime(timezone=True), nullable=False, index=True),
    Column("enabled", Boolean, nullable=False, default=True, server_default=true()),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)
_runs = Table(
    RUN_TABLE,
    _metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("schedule_id", String(36), nullable=False, index=True),
    Column("report_id", String(64), nullable=False),
    Column("scheduled_for", DateTime(timezone=True), nullable=False),
    Column("status", String(16), nullable=False),
    Column("attempts", Integer, nullable=False, default=0, server_default="0"),
    Column("available_at", DateTime(timezone=True), nullable=False),
    Column("lease_owner", String(64), nullable=True),
    Column("lease_until", DateTime(timezone=True), nullable=True),
    Column("result", Text, nullable=True),
    Column("last_error", String(500), nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("finished_at", DateTime(timezone=True), nullable=True),
    CheckConstraint(
        "status IN ('pending', 'running', 'completed', 'failed')",
        name="ck_report_run_status",
    ),
    CheckConstraint("attempts >= 0 AND attempts <= 5", name="ck_report_run_attempts"),
    CheckConstraint(
        "(status = 'running' AND lease_owner IS NOT NULL AND lease_until IS NOT NULL) "
        "OR (status != 'running' AND lease_owner IS NULL AND lease_until IS NULL)",
        name="ck_report_run_lease",
    ),
    # One occurrence can be queued only once, even if multiple workers poll it.
    UniqueConstraint("schedule_id", "scheduled_for", name="uq_report_schedule_occurrence"),
)


DELIVERY_AUDIT_TABLE = "business_studio_report_delivery_audit"
DELIVERY_AUDIT_EVENTS = (
    "recipients_set",
    "recipients_changed",
    "schedule_disabled",
    "delivery_queued",
    "delivery_skipped",
)
_delivery_audit = Table(
    DELIVERY_AUDIT_TABLE,
    _metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("event", String(32), nullable=False),
    Column("schedule_id", String(36), nullable=False, index=True),
    Column("run_id", Integer, nullable=True),
    Column("job_id", Integer, nullable=True),
    Column("actor_role", String(128), nullable=True),
    Column("actor_user_id", String(255), nullable=True),
    Column("recipient_groups", Text, nullable=True),
    Column("recipient", String(254), nullable=True),
    Column("detail", String(500), nullable=True),
)
MAX_DELIVERY_AUDIT_ROWS = 500


def ensure_report_schedule_tables(engine: Engine) -> None:
    """Create the additive Runtime tables for scheduled report snapshots."""
    _metadata.create_all(
        engine, tables=[_schedules, _runs, _delivery_audit], checkfirst=True
    )


def schedule_recipient_groups(schedule: dict[str, Any]) -> list[str]:
    """Recipient groups pinned on a schedule (none for schedules created before #242)."""
    try:
        pinned = json.loads(schedule["report_config"])
    except (json.JSONDecodeError, TypeError, KeyError):
        return []
    groups = pinned.get("scheduled_recipient_groups") if isinstance(pinned, dict) else None
    return [item for item in groups if isinstance(item, str)] if isinstance(groups, list) else []


def blueprint_has_reports(blueprint: Blueprint) -> bool:
    """Whether the deployed Blueprint contains any report to schedule."""
    for page in blueprint.pages:
        pending = [page.root]
        while pending:
            node = pending.pop()
            if node.type == "report":
                return True
            pending.extend(node.children)
    return False


def find_report(blueprint: Blueprint, page_id: str, report_id: str) -> tuple[Page, ViewNode] | None:
    page = next((item for item in blueprint.pages if item.id == page_id), None)
    if page is None:
        return None
    pending = [page.root]
    while pending:
        node = pending.pop()
        if node.id == report_id and node.type == "report":
            return page, node
        pending.extend(reversed(node.children))
    return None


def report_for_schedule(blueprint: Blueprint, schedule: dict[str, Any]) -> tuple[Page, ViewNode]:
    found = find_report(blueprint, schedule["page_id"], schedule["report_id"])
    if found is None:
        raise RecordValidationError("Raport przypisany do harmonogramu już nie istnieje.")
    return found


def report_global_select_filter_config(
    blueprint: Blueprint, page: Page, report: ViewNode
) -> dict[str, Any] | None:
    """Resolve the report's linked page selector from its validated Blueprint."""
    filter_id = report.props.get("global_filter_id")
    if not isinstance(filter_id, str):
        return None
    pending = [page.root]
    while pending:
        node = pending.pop()
        if node.id == filter_id and node.type == "global_select_filter":
            entity_name = node.props.get("entity")
            field_name = node.props.get("field")
            if entity_name != report.props.get("entity"):
                return None
            entity = blueprint.entity(entity_name) if isinstance(entity_name, str) else None
            field = next(
                (item for item in entity.fields if item.name == field_name),
                None,
            ) if entity is not None and isinstance(field_name, str) else None
            if field is None:
                return None
            if field.type is FieldType.ENUM:
                options = field.options
                if (
                    not isinstance(options, list)
                    or not options
                    or any(not isinstance(option, str) for option in options)
                ):
                    return None
                return {
                    "id": node.id,
                    "entity": entity.name,
                    "field": field.name,
                    "options": list(options),
                }
            if field.type is FieldType.BOOLEAN:
                return {
                    "id": node.id,
                    "entity": entity.name,
                    "field": field.name,
                    "kind": "boolean",
                }
            if field.type is FieldType.RELATION and field.target:
                target = blueprint.entity(field.target)
                if target is None:
                    return None
                display_field = target.display_field or next(
                    (item.name for item in target.fields if item.type is not FieldType.RELATION),
                    None,
                )
                if display_field is None:
                    return None
                return {
                    "id": node.id,
                    "entity": entity.name,
                    "field": field.name,
                    "kind": "relation",
                    "target_entity": target.name,
                    "target_display_field": display_field,
                }
            return None
        pending.extend(reversed(node.children))
    return None


def report_global_select_filter(
    blueprint: Blueprint, page: Page, report: ViewNode
) -> dict[str, Any] | None:
    """Resolve the validated configuration for a report's linked page filter."""
    config = report_global_select_filter_config(blueprint, page, report)
    return config


def report_snapshot(
    blueprint: Blueprint,
    store: RecordStore,
    page: Page,
    report: ViewNode,
    principal: RuntimePrincipal,
    *,
    global_select_value: str | None = None,
    global_date_range: tuple[str, str] | None = None,
    global_text_value: str | None = None,
    global_number_range: tuple[str | None, str | None] | None = None,
    generated_at: datetime | None = None,
) -> dict[str, Any]:
    """Execute a Blueprint report through the same READ/own analytics path as Runtime."""
    if report.type != "report":
        raise RecordValidationError("Wskazany komponent nie jest raportem.")
    props = report.props
    entity_name = props.get("entity")
    entity = blueprint.entity(entity_name) if isinstance(entity_name, str) else None
    if entity is None:
        raise RecordValidationError("Raport wskazuje nieznaną encję.")
    scope = authorize(blueprint, principal, entity.name, Action.READ)
    raw_filters = props.get("analytics_filters", [])
    if not isinstance(raw_filters, list) or len(raw_filters) > 12:
        raise RecordValidationError("Filtry raportu są nieprawidłowe.")
    try:
        filters = [AnalyticsFilter.model_validate(value) for value in raw_filters]
    except ValidationError as error:
        raise RecordValidationError("Filtry raportu są nieprawidłowe.") from error
    global_filter_id = props.get("global_filter_id")
    global_filter = report_global_select_filter(blueprint, page, report)
    if isinstance(global_filter_id, str) and global_filter is None:
        raise RecordValidationError("Globalny filtr wyboru raportu jest nieprawidłowy.")
    if global_select_value is not None:
        if global_filter is None:
            raise RecordValidationError("Raport nie ma globalnego filtra wyboru.")
        # Enum schedules predate the `kind` key; preserve their pinned configs
        # and interpret a missing kind as the original enum selector.
        filter_kind = global_filter.get("kind", "enum")
        if filter_kind == "enum":
            options = global_filter.get("options")
            if not isinstance(options, list) or global_select_value not in options:
                raise RecordValidationError("Wybrana wartość globalnego filtra nie jest dostępna.")
        elif filter_kind == "boolean":
            if global_select_value not in {"true", "false"}:
                raise RecordValidationError("Wybrana wartość globalnego filtra nie jest dostępna.")
        elif filter_kind == "relation":
            if re.fullmatch(r"[1-9][0-9]{0,15}", global_select_value) is None:
                raise RecordValidationError("Wybrana wartość globalnego filtra nie jest dostępna.")
            related_id = int(global_select_value)
            if related_id > 9_007_199_254_740_991:
                raise RecordValidationError("Wybrana wartość globalnego filtra nie jest dostępna.")
            target_name = global_filter.get("target_entity")
            if not isinstance(target_name, str):
                raise RecordValidationError("Globalny filtr relacji jest nieprawidłowy.")
            target_scope = authorize(blueprint, principal, target_name, Action.READ)
            try:
                store.get(target_name, related_id, principal, target_scope)
            except RecordNotFound as error:
                raise RecordValidationError(
                    "Wybrana wartość globalnego filtra nie jest dostępna."
                ) from error
        else:
            raise RecordValidationError("Globalny filtr wyboru raportu jest nieprawidłowy.")
        try:
            filters.append(
                AnalyticsFilter.model_validate(
                    {
                        "field": global_filter["field"],
                        "operator": "equals",
                        "value": global_select_value,
                    }
                )
            )
        except ValidationError as error:
            raise RecordValidationError(
                "Wybrana wartość globalnego filtra jest nieprawidłowa."
            ) from error
    global_date_field = props.get("global_date_field")
    if global_date_field:
        date_definition = next(
            (field for field in entity.fields if field.name == global_date_field), None
        )
        if date_definition is None or date_definition.type is not FieldType.DATE:
            raise RecordValidationError("Globalny filtr raportu musi wskazywać pole typu date.")
        if global_date_range is None:
            raise RecordValidationError("Harmonogram wymaga względnego okresu dla filtra daty.")
        try:
            start_date = date.fromisoformat(global_date_range[0])
            end_date = date.fromisoformat(global_date_range[1])
        except (TypeError, ValueError) as error:
            raise RecordValidationError("Zakres dat harmonogramu jest nieprawidłowy.") from error
        if start_date > end_date:
            raise RecordValidationError("Początek zakresu dat jest późniejszy niż koniec.")
        filters.extend(
            [
                AnalyticsFilter.model_validate(
                    {
                        "field": date_definition.name,
                        "operator": "gte",
                        "value": start_date.isoformat(),
                    }
                ),
                AnalyticsFilter.model_validate(
                    {
                        "field": date_definition.name,
                        "operator": "lte",
                        "value": end_date.isoformat(),
                    }
                ),
            ]
        )
    elif global_date_range is not None:
        raise RecordValidationError("Raport nie ma globalnego filtra daty.")
    filters.extend(
        report_reader_filters(entity, props, global_text_value, global_number_range)
    )
    if len(filters) > 12:
        raise RecordValidationError("Filtry raportu przekraczają limit 12 warunków.")
    group_interval = report_group_interval(report)
    result = store.aggregate(
        entity.name,
        principal,
        scope,
        aggregate=props.get("aggregate", "count"),
        value_field=props.get("value_field"),
        group_by=props.get("group_by"),
        series_field=props.get("series_field"),
        sort_by=props.get("sort_by", "group"),
        sort_direction=props.get("sort_direction", "asc"),
        include_total=props.get("show_total", False),
        limit=MAX_ANALYTICS_GROUPS,
        filters=filters,
        group_interval=group_interval,
    )
    group_by = props.get("group_by")
    series_field = props.get("series_field")
    group = next(
        (field for field in entity.fields if isinstance(group_by, str) and field.name == group_by),
        None,
    )
    series = next(
        (
            field
            for field in entity.fields
            if isinstance(series_field, str) and field.name == series_field
        ),
        None,
    )
    aggregate_labels = {
        "count": "Liczba rekordów",
        "sum": "Suma",
        "avg": "Średnia",
        "min": "Minimum",
        "max": "Maksimum",
    }
    aggregate_name = props.get("aggregate", "count")
    return {
        "report_id": report.id,
        "page_id": page.id,
        "title": str(props.get("title") or report.id)[:120],
        "entity": entity.name,
        "group_label": interval_group_label(
            group.label if group is not None else "Grupa", group_interval
        ),
        "series_label": series.label if series is not None else None,
        "aggregate_label": aggregate_labels.get(aggregate_name, "Wartość"),
        "generated_at": (generated_at or datetime.now(UTC)).isoformat(),
        **result,
    }


REPORT_TEXT_MAX_CHARS = 32_000


def report_snapshot_text(snapshot: dict[str, Any]) -> str:
    """Plain-text rendering of a stored snapshot, bounded for an e-mail body."""
    lines = [
        str(snapshot.get("title") or "Raport"),
        f"Wygenerowano: {snapshot.get('generated_at', '')}",
        "",
        f"{snapshot.get('group_label', 'Grupa')} — {snapshot.get('aggregate_label', 'Wartość')}",
    ]
    for group in snapshot.get("groups") or []:
        if not isinstance(group, dict):
            continue
        label = str(group.get("key"))
        # Two-level reports keep the second grouping under series_key (RecordStore).
        if snapshot.get("series_label") and "series_key" in group:
            label = f"{label} / {group.get('series_key')}"
        lines.append(f"- {label}: {group.get('value')}")
    if snapshot.get("total") is not None:
        lines.append(f"Razem: {snapshot['total']}")
    # The snapshot keeps at most MAX_ANALYTICS_GROUPS groups; say so, like the
    # Runtime views do, so an incomplete list never looks complete.
    truncated_note = (
        f"Uwaga: raport ma więcej grup; pokazano pierwsze {MAX_ANALYTICS_GROUPS}."
        if snapshot.get("truncated")
        else None
    )
    note_space = len(truncated_note) + 2 if truncated_note else 0
    text = "\n".join(lines)
    limit = REPORT_TEXT_MAX_CHARS - note_space
    if len(text) > limit:
        text = text[: limit - 40].rstrip() + "\n… (raport skrócony)"
    if truncated_note:
        text = f"{text}\n\n{truncated_note}"
    return text


def report_completed_params(run: dict[str, Any], snapshot: dict[str, Any]) -> dict[str, str]:
    """trigger.params for report.completed, built only from the stored snapshot."""
    scheduled_for = run.get("scheduled_for")
    return {
        "report_title": str(snapshot.get("title") or "Raport")[:120],
        "report_text": report_snapshot_text(snapshot),
        "run_id": str(run["id"]),
        "scheduled_for": (
            _utc(scheduled_for).isoformat()
            if isinstance(scheduled_for, datetime)
            else str(scheduled_for or "")
        ),
        "generated_at": str(snapshot.get("generated_at") or ""),
    }


REPORT_TEXT_FILTER_MAX_LENGTH = 200
_REPORT_TEXT_FILTER_TYPES = frozenset(
    {FieldType.TEXT, FieldType.LONG_TEXT, FieldType.EMAIL, FieldType.PHONE}
)
_INTEGER_BOUND = re.compile(r"[+-]?[0-9]{1,15}")
# Numeric(18, 4): at most 14 digits before and 4 after the decimal point.
_DECIMAL_BOUND = re.compile(r"[+-]?[0-9]{1,14}(?:\.[0-9]{1,4})?")


def report_reader_filters(
    entity: Entity,
    props: dict[str, Any],
    text_value: str | None,
    number_range: tuple[str | None, str | None] | None,
) -> list[AnalyticsFilter]:
    """#240: typed text (contains) and number-range (gte/lte) filters chosen by a reader.

    Only fields the Blueprint declares on the report are accepted; values are bounded
    and become ordinary parameterized analytics filters on the same READ/own path.
    """
    fields = {field.name: field for field in entity.fields}
    result: list[AnalyticsFilter] = []
    if text_value is not None:
        field = fields.get(props.get("global_text_field") or "")
        if field is None or field.type not in _REPORT_TEXT_FILTER_TYPES:
            raise RecordValidationError("Raport nie ma globalnego filtra tekstu.")
        value = text_value.strip()
        if not value or len(value) > REPORT_TEXT_FILTER_MAX_LENGTH or not value.isprintable():
            raise RecordValidationError(
                "Tekst filtra musi mieć od 1 do "
                f"{REPORT_TEXT_FILTER_MAX_LENGTH} drukowalnych znaków."
            )
        result.append(AnalyticsFilter(field=field.name, operator="contains", value=value))
    if number_range is not None:
        field = fields.get(props.get("global_number_field") or "")
        if field is None or field.type not in {FieldType.INTEGER, FieldType.DECIMAL}:
            raise RecordValidationError("Raport nie ma globalnego zakresu liczb.")
        pattern = _INTEGER_BOUND if field.type is FieldType.INTEGER else _DECIMAL_BOUND
        bounds: list[Decimal | None] = []
        for raw in number_range:
            if raw is None:
                bounds.append(None)
                continue
            if not isinstance(raw, str) or pattern.fullmatch(raw.strip()) is None:
                raise RecordValidationError(
                    "Granica zakresu musi być liczbą zgodną z typem pola."
                )
            bounds.append(Decimal(raw.strip()))
        low, high = bounds
        if low is None and high is None:
            raise RecordValidationError("Zakres liczb wymaga co najmniej jednej granicy.")
        if low is not None and high is not None and low > high:
            raise RecordValidationError("Dolna granica zakresu jest większa niż górna.")
        for operator, bound in (("gte", low), ("lte", high)):
            if bound is not None:
                result.append(
                    AnalyticsFilter(field=field.name, operator=operator, value=format(bound, "f"))
                )
    return result


def report_group_interval(report: ViewNode) -> str:
    """Date bucket of a report; validation allows it only for an entity date group field."""
    interval = report.props.get("group_interval", "day")
    return interval if interval in {"month", "quarter", "year"} else "day"


def interval_group_label(label: str, group_interval: str) -> str:
    """Match the Runtime export label, e.g. "Data (kwartał)"."""
    suffix = {"month": "miesiąc", "quarter": "kwartał", "year": "rok"}.get(group_interval)
    return f"{label} ({suffix})" if suffix else label


def report_query_config(blueprint: Blueprint, page: Page, report: ViewNode) -> dict[str, Any]:
    """Return only the data/query settings pinned by a scheduled report."""
    keys = (
        "title",
        "entity",
        "group_by",
        "series_field",
        "aggregate",
        "value_field",
        "analytics_filters",
        "sort_by",
        "sort_direction",
        "show_total",
        "global_filter_id",
        "global_date_field",
        "global_text_field",
        "global_number_field",
    )
    config = {key: report.props[key] for key in keys if key in report.props}
    # Only a real bucket is pinned, so schedules created before this option stay valid.
    if report_group_interval(report) != "day":
        config["group_interval"] = report_group_interval(report)
    if isinstance(report.props.get("global_filter_id"), str):
        config["global_select_filter"] = report_global_select_filter_config(
            blueprint, page, report
        )
    return config


class DailyReportScheduleCreate(StrictModel):
    """Request body for a daily, timezone-aware Runtime report schedule."""

    report_id: str = Field(min_length=1, max_length=64)
    page_id: str = Field(pattern=IDENTIFIER)
    daily_time: str = Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    timezone: str = Field(min_length=1, max_length=64)
    global_select_value: str | None = Field(default=None, max_length=1000)
    global_date_period: ReportDatePeriod | None = None
    global_text_value: str | None = Field(default=None, max_length=REPORT_TEXT_FILTER_MAX_LENGTH)
    global_number_min: str | None = Field(default=None, max_length=40)
    global_number_max: str | None = Field(default=None, max_length=40)
    # #242: groups from the deployment's approved-recipient list (empty = no e-mail).
    recipient_groups: list[str] = Field(default_factory=list, max_length=5)

    def global_number_range(self) -> tuple[str | None, str | None] | None:
        if self.global_number_min is None and self.global_number_max is None:
            return None
        return self.global_number_min, self.global_number_max

    @field_validator("timezone")
    @classmethod
    def timezone_must_exist(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as error:
            raise ValueError("Nieznana strefa czasowa IANA.") from error
        return value


class ReportScheduleRecipients(StrictModel):
    """Request body that replaces a schedule's approved recipient groups."""

    recipient_groups: list[str] = Field(default_factory=list, max_length=5)


class ReportScheduleLimitError(ValueError):
    """The Runtime has reached its bounded number of daily report schedules."""


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def scheduled_report_date_range(
    period: ReportDatePeriod | None,
    scheduled_for: datetime,
    timezone: str,
) -> tuple[str, str] | None:
    """Resolve a supported relative period using the schedule's local calendar date."""
    if period is None:
        return None
    if period not in REPORT_DATE_PERIOD_LABELS:
        raise RecordValidationError("Względny okres harmonogramu jest nieobsługiwany.")
    try:
        local_today = _utc(scheduled_for).astimezone(ZoneInfo(timezone)).date()
    except (ZoneInfoNotFoundError, ValueError) as error:
        raise RecordValidationError("Strefa czasowa harmonogramu jest nieprawidłowa.") from error
    if period == "today":
        start = end = local_today
    elif period == "yesterday":
        start = end = local_today - timedelta(days=1)
    elif period == "last_7_days":
        start, end = local_today - timedelta(days=6), local_today
    elif period == "last_30_days":
        start, end = local_today - timedelta(days=29), local_today
    elif period == "this_month":
        start, end = local_today.replace(day=1), local_today
    else:  # previous_month (validated by the request model and pinned config)
        end = local_today.replace(day=1) - timedelta(days=1)
        start = end.replace(day=1)
    return start.isoformat(), end.isoformat()


def _dialect_insert(connection: Any, table: Table) -> Any:
    if connection.dialect.name == "postgresql":
        return postgres_insert(table)
    if connection.dialect.name == "sqlite":
        return sqlite_insert(table)
    raise RuntimeError(f"Nieobsługiwana baza danych: {connection.dialect.name}")


class ReportScheduleManager:
    """Owns daily report schedules, durable run history, and bounded retries."""

    def __init__(
        self,
        blueprint: Blueprint,
        engine: Engine,
        principal_loader: Callable[[str, str | None], RuntimePrincipal | None] | None = None,
        workflow_enqueuer: Any | None = None,
        recipient_allowlist: ReportRecipientAllowlist | None = None,
    ) -> None:
        self.blueprint = blueprint
        self.engine = engine
        self.principal_loader = principal_loader
        # Deployment-owned approved recipients; None means e-mail delivery is off.
        self.recipient_allowlist = recipient_allowlist
        # #242: a WorkflowExecutor; report.completed workflows (e.g. SMTP delivery) are
        # queued in the same transaction that stores the finished run.
        self.workflow_enqueuer = workflow_enqueuer
        self.store = RecordStore(blueprint, engine)
        self.worker_id = str(uuid4())
        self._last_prune: datetime | None = None
        ensure_report_schedule_tables(engine)

    def create(
        self,
        *,
        report_id: str,
        page_id: str,
        report_config: dict[str, Any],
        principal: RuntimePrincipal,
        daily_time: str,
        timezone: str,
        now: datetime | None = None,
        recipient_groups: list[str] | None = None,
    ) -> dict[str, Any]:
        current = _utc(now or datetime.now(UTC))
        next_run = _next_daily_run(current, daily_time, timezone)
        schedule_id = str(uuid4())
        if recipient_groups:
            self.check_recipient_groups(recipient_groups, principal.role)
            report_config = {**report_config, "scheduled_recipient_groups": recipient_groups}
        schedule = {
            "id": schedule_id,
            "report_id": report_id,
            "page_id": page_id,
            "report_config": json.dumps(
                report_config, ensure_ascii=False, separators=(",", ":")
            ),
            "owner_role": principal.role,
            "owner_user_id": principal.user_id,
            "daily_time": daily_time,
            "timezone": timezone,
            "next_run_at": next_run,
            "enabled": True,
            "created_at": current,
            "updated_at": current,
        }
        with self.engine.begin() as connection:
            active_count = connection.execute(
                select(func.count())
                .select_from(_schedules)
                .where(_schedules.c.enabled.is_(True))
            ).scalar_one()
            if active_count >= MAX_REPORT_SCHEDULES:
                raise ReportScheduleLimitError(
                    f"Runtime obsługuje maksymalnie {MAX_REPORT_SCHEDULES} aktywnych harmonogramów."
                )
            connection.execute(insert(_schedules).values(**schedule))
            if recipient_groups:
                self._audit(
                    connection,
                    "recipients_set",
                    schedule_id,
                    actor=principal,
                    recipient_groups=recipient_groups,
                    now=current,
                )
        # Return the values committed by this transaction directly. A second
        # read is unnecessary and can make the create response depend on a
        # separate read-after-write path.
        return schedule

    def get(self, schedule_id: str) -> dict[str, Any] | None:
        with self.engine.connect() as connection:
            row = connection.execute(
                select(_schedules).where(_schedules.c.id == schedule_id)
            ).mappings().first()
        return dict(row) if row is not None else None

    def list(self, principal: RuntimePrincipal, *, is_admin: bool) -> list[dict[str, Any]]:
        statement = select(_schedules).order_by(_schedules.c.created_at.desc())
        if not is_admin:
            statement = statement.where(_schedules.c.owner_user_id == principal.user_id)
            if not principal.account_backed:
                statement = statement.where(_schedules.c.owner_role == principal.role)
        with self.engine.connect() as connection:
            rows = connection.execute(statement).mappings().all()
        return [dict(row) for row in rows]

    def disable(
        self,
        schedule_id: str,
        *,
        now: datetime | None = None,
        actor: RuntimePrincipal | None = None,
    ) -> bool:
        current = _utc(now or datetime.now(UTC))
        with self.engine.begin() as connection:
            result = connection.execute(
                update(_schedules)
                .where(_schedules.c.id == schedule_id, _schedules.c.enabled.is_(True))
                .values(enabled=False, updated_at=current)
            )
            if result.rowcount == 1:
                self._audit(connection, "schedule_disabled", schedule_id, actor=actor, now=current)
        return result.rowcount == 1

    # --- e-mail recipients (#242) -------------------------------------------------

    def check_recipient_groups(self, recipient_groups: list[str], owner_role: str) -> None:
        """Refuse groups unless the deployment allowlist grants them to the owner's role."""
        validate_schedule_recipient_groups(recipient_groups)
        if not recipient_groups:
            return
        if self.recipient_allowlist is None:
            raise RecipientNotAllowed(
                "Wysyłka migawek e-mailem nie jest skonfigurowana przez administratora wdrożenia."
            )
        self.recipient_allowlist.resolve(recipient_groups, owner_role)

    def set_recipient_groups(
        self,
        schedule_id: str,
        recipient_groups: list[str],
        *,
        actor: RuntimePrincipal,
        now: datetime | None = None,
    ) -> dict[str, Any] | None:
        """Replace a schedule's recipient groups; the owner's role decides what is allowed."""
        current = _utc(now or datetime.now(UTC))
        with self.engine.begin() as connection:
            row = connection.execute(
                select(_schedules)
                .where(_schedules.c.id == schedule_id, _schedules.c.enabled.is_(True))
                .with_for_update()
            ).mappings().first()
            if row is None:
                return None
            schedule = dict(row)
            # Deliveries run as the owner's current account, so edits are judged by
            # the same role (an account's role can change after the schedule exists).
            owner = (
                self.principal_loader(schedule["owner_role"], schedule["owner_user_id"])
                if self.principal_loader is not None
                else RuntimePrincipal(
                    role=schedule["owner_role"], user_id=schedule["owner_user_id"]
                )
            )
            if owner is None and recipient_groups:
                # Removing recipients is always allowed; adding needs an active owner.
                raise RecipientNotAllowed("Konto właściciela harmonogramu jest nieaktywne.")
            if owner is not None:
                self.check_recipient_groups(recipient_groups, owner.role)
            pinned = json.loads(schedule["report_config"])
            previous = schedule_recipient_groups(schedule)
            if recipient_groups:
                pinned["scheduled_recipient_groups"] = recipient_groups
            else:
                pinned.pop("scheduled_recipient_groups", None)
            schedule["report_config"] = json.dumps(
                pinned, ensure_ascii=False, separators=(",", ":")
            )
            schedule["updated_at"] = current
            connection.execute(
                update(_schedules)
                .where(_schedules.c.id == schedule_id)
                .values(report_config=schedule["report_config"], updated_at=current)
            )
            self._audit(
                connection,
                "recipients_changed",
                schedule_id,
                actor=actor,
                recipient_groups=recipient_groups,
                detail=f"poprzednio: {', '.join(previous) or '—'}",
                now=current,
            )
        return schedule

    def _audit(
        self,
        connection: Any,
        event: str,
        schedule_id: str,
        *,
        actor: RuntimePrincipal | None = None,
        run_id: int | None = None,
        job_id: int | None = None,
        recipient_groups: list[str] | None = None,
        recipient: str | None = None,
        detail: str | None = None,
        now: datetime | None = None,
    ) -> None:
        connection.execute(
            insert(_delivery_audit).values(
                created_at=_utc(now or datetime.now(UTC)),
                event=event,
                schedule_id=schedule_id,
                run_id=run_id,
                job_id=job_id,
                actor_role=actor.role if actor is not None else None,
                actor_user_id=actor.user_id if actor is not None else None,
                recipient_groups=(
                    json.dumps(recipient_groups) if recipient_groups is not None else None
                ),
                recipient=recipient,
                detail=detail[:500] if detail else None,
            )
        )

    def delivery_audit(
        self, *, schedule_id: str | None = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        statement = select(_delivery_audit).order_by(_delivery_audit.c.id.desc()).limit(
            max(1, min(limit, MAX_DELIVERY_AUDIT_ROWS))
        )
        if schedule_id is not None:
            statement = statement.where(_delivery_audit.c.schedule_id == schedule_id)
        with self.engine.connect() as connection:
            rows = connection.execute(statement).mappings().all()
        results = []
        for row in rows:
            item = dict(row)
            item["recipient_groups"] = (
                json.loads(item["recipient_groups"]) if item["recipient_groups"] else None
            )
            results.append(item)
        return results

    def _queue_deliveries(
        self,
        connection: Any,
        *,
        schedule: dict[str, Any],
        run: dict[str, Any],
        page_id: str,
        report_id: str,
        principal: RuntimePrincipal,
        params: dict[str, Any],
        recipient_groups: list[str],
        now: datetime,
    ) -> None:
        """One durable job per approved address, in the transaction that stores the run."""
        run_id = int(run["id"])
        try:
            if self.recipient_allowlist is None:
                raise RecipientNotAllowed("Wysyłka migawek e-mailem nie jest skonfigurowana.")
            pairs = self.recipient_allowlist.resolve(recipient_groups, principal.role)
        except RecipientNotAllowed as error:
            # The run itself succeeded; delivery is refused and recorded, never widened.
            self._audit(
                connection,
                "delivery_skipped",
                schedule["id"],
                actor=principal,
                run_id=run_id,
                recipient_groups=recipient_groups,
                detail=str(error),
                now=now,
            )
            return
        for group_id, address in pairs:
            job_id = self.workflow_enqueuer.enqueue_report_completed(
                connection,
                page_id=page_id,
                report_id=report_id,
                run_id=run_id,
                principal=principal,
                params={**params, "recipient": address, "recipient_group": group_id},
            )
            if job_id is not None:
                self._audit(
                    connection,
                    "delivery_queued",
                    schedule["id"],
                    actor=principal,
                    run_id=run_id,
                    job_id=job_id,
                    recipient_groups=[group_id],
                    recipient=address,
                    now=now,
                )

    def enqueue_due(self, *, now: datetime | None = None) -> list[int]:
        current = _utc(now or datetime.now(UTC))
        run_ids: list[int] = []
        with self.engine.begin() as connection:
            due_rows = (
                connection.execute(
                    select(_schedules)
                    .where(_schedules.c.enabled.is_(True), _schedules.c.next_run_at <= current)
                    .order_by(_schedules.c.next_run_at)
                    .with_for_update(skip_locked=True)
                )
                .mappings()
                .all()
            )
            for schedule in due_rows:
                latest_due = _latest_daily_run(
                    current, schedule["daily_time"], schedule["timezone"]
                )
                if latest_due is None:
                    continue
                next_run = _next_daily_run(
                    latest_due, schedule["daily_time"], schedule["timezone"]
                )
                updated = connection.execute(
                    update(_schedules)
                    .where(
                        _schedules.c.id == schedule["id"],
                        _schedules.c.enabled.is_(True),
                        _schedules.c.next_run_at == schedule["next_run_at"],
                    )
                    .values(next_run_at=next_run, updated_at=current)
                )
                if updated.rowcount != 1:
                    continue
                values = {
                    "schedule_id": schedule["id"],
                    "report_id": schedule["report_id"],
                    "scheduled_for": latest_due,
                    "status": "pending",
                    "attempts": 0,
                    "available_at": current,
                    "created_at": current,
                }
                statement = (
                    _dialect_insert(connection, _runs)
                    .values(**values)
                    .on_conflict_do_nothing(
                        index_elements=[_runs.c.schedule_id, _runs.c.scheduled_for]
                    )
                    .returning(_runs.c.id)
                )
                inserted_id = connection.execute(statement).scalar_one_or_none()
                if inserted_id is not None:
                    run_ids.append(int(inserted_id))
        self._prune_if_due(current)
        return run_ids

    def run_next(self, *, now: datetime | None = None) -> dict[str, Any] | None:
        current = _utc(now or datetime.now(UTC))
        run = self._claim(current)
        if run is None:
            self._prune_if_due(current)
            return None
        try:
            schedule = self.get(run["schedule_id"])
            if schedule is None or not schedule["enabled"]:
                raise RecordValidationError("Harmonogram został wyłączony.")
            principal = (
                self.principal_loader(schedule["owner_role"], schedule["owner_user_id"])
                if self.principal_loader is not None
                else RuntimePrincipal(
                    role=schedule["owner_role"], user_id=schedule["owner_user_id"]
                )
            )
            if principal is None:
                raise RecordValidationError(
                    "Konto właściciela jest nieaktywne; wyłącz harmonogram."
                )
            found = report_for_schedule(self.blueprint, schedule)
            page, report = found
            pinned_report_config = json.loads(schedule["report_config"])
            global_select_value = pinned_report_config.pop("scheduled_global_select_value", None)
            global_date_period = pinned_report_config.pop("scheduled_global_date_period", None)
            global_text_value = pinned_report_config.pop("scheduled_global_text_value", None)
            pinned_range = pinned_report_config.pop("scheduled_global_number_range", None)
            recipient_groups = pinned_report_config.pop("scheduled_recipient_groups", None) or []
            global_number_range = (
                (pinned_range[0], pinned_range[1])
                if isinstance(pinned_range, list) and len(pinned_range) == 2
                else None
            )
            if report_query_config(self.blueprint, page, report) != pinned_report_config:
                raise RecordValidationError(
                    "Konfiguracja raportu zmieniła się; utwórz harmonogram ponownie."
                )
            if not can_access_page(self.blueprint, principal, page.id):
                raise RecordValidationError("Rola nie ma już dostępu do strony raportu.")
            snapshot = report_snapshot(
                self.blueprint,
                self.store,
                page,
                report,
                principal,
                global_select_value=global_select_value,
                global_date_range=scheduled_report_date_range(
                    global_date_period, run["scheduled_for"], schedule["timezone"]
                ),
                global_text_value=global_text_value,
                global_number_range=global_number_range,
                generated_at=current,
            )
            encoded = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":"))
            if len(encoded.encode("utf-8")) > REPORT_RUN_MAX_RESULT_BYTES:
                raise RecordValidationError("Wynik raportu przekracza limit przechowywania 1 MiB.")
        except Exception as error:
            retryable = not isinstance(error, PermissionDenied) and isinstance(
                error, (SQLAlchemyError, TimeoutError, ConnectionError, OSError)
            )
            message = (
                str(error)
                if isinstance(error, RecordValidationError)
                else "Błąd Runtime podczas generowania raportu."
            )
            status = self._fail(run, message, retryable=retryable, now=current)
            return {"run_id": run["id"], "status": status}
        with self.engine.begin() as connection:
            completed = connection.execute(
                update(_runs)
                .where(
                    _runs.c.id == run["id"],
                    _runs.c.status == "running",
                    _runs.c.lease_owner == self.worker_id,
                )
                .values(
                    status="completed",
                    result=encoded,
                    last_error=None,
                    lease_owner=None,
                    lease_until=None,
                    finished_at=current,
                )
            )
            # #242: e-mail only to approved recipients the schedule picked; READ alone
            # (a schedule without recipient groups) never queues a delivery.
            if (
                completed.rowcount == 1
                and self.workflow_enqueuer is not None
                and recipient_groups
            ):
                self._queue_deliveries(
                    connection,
                    schedule=schedule,
                    run=run,
                    page_id=page.id,
                    report_id=report.id,
                    principal=principal,
                    params=report_completed_params(run, snapshot),
                    recipient_groups=recipient_groups,
                    now=current,
                )
        status = "completed" if completed.rowcount == 1 else "lost_lease"
        return {"run_id": run["id"], "status": status}

    def history(self, schedule_id: str, *, limit: int = 50) -> list[dict[str, Any]]:
        with self.engine.connect() as connection:
            rows = connection.execute(
                select(_runs)
                .where(_runs.c.schedule_id == schedule_id)
                .order_by(_runs.c.scheduled_for.desc(), _runs.c.id.desc())
                .limit(limit)
            ).mappings().all()
        results = []
        for row in rows:
            item = dict(row)
            item["result"] = json.loads(item["result"]) if item["result"] else None
            results.append(item)
        return results

    def get_run(self, schedule_id: str, run_id: int) -> dict[str, Any] | None:
        """Fetch one saved run, always binding it to its owning schedule."""
        with self.engine.connect() as connection:
            row = connection.execute(
                select(_runs).where(
                    _runs.c.id == run_id,
                    _runs.c.schedule_id == schedule_id,
                )
            ).mappings().first()
        if row is None:
            return None
        item = dict(row)
        try:
            item["result"] = json.loads(item["result"]) if item["result"] else None
        except (json.JSONDecodeError, TypeError):
            item["result"] = None
        return item

    def _claim(self, now: datetime) -> dict[str, Any] | None:
        eligible = or_(
            and_(_runs.c.status == "pending", _runs.c.available_at <= now),
            and_(_runs.c.status == "running", _runs.c.lease_until <= now),
        )
        with self.engine.begin() as connection:
            candidate = connection.execute(
                select(_runs.c.id)
                .where(eligible, _runs.c.attempts < REPORT_RUN_MAX_ATTEMPTS)
                .order_by(_runs.c.available_at, _runs.c.id)
                .limit(1)
                .with_for_update(skip_locked=True)
            ).scalar_one_or_none()
            if candidate is None:
                connection.execute(
                    update(_runs)
                    .where(
                        _runs.c.status == "running",
                        _runs.c.lease_until <= now,
                        _runs.c.attempts >= REPORT_RUN_MAX_ATTEMPTS,
                    )
                    .values(
                        status="failed",
                        lease_owner=None,
                        lease_until=None,
                        last_error="Worker utracił dzierżawę po wykorzystaniu limitu prób.",
                        finished_at=now,
                    )
                )
                return None
            result = connection.execute(
                update(_runs)
                .where(_runs.c.id == candidate, eligible)
                .values(
                    status="running",
                    attempts=_runs.c.attempts + 1,
                    lease_owner=self.worker_id,
                    lease_until=now + timedelta(seconds=REPORT_RUN_LEASE_SECONDS),
                )
            )
            if result.rowcount != 1:
                return None
            row = connection.execute(select(_runs).where(_runs.c.id == candidate)).mappings().one()
            return dict(row)

    def _fail(
        self,
        run: dict[str, Any],
        error: str,
        *,
        retryable: bool,
        now: datetime,
    ) -> str:
        attempts = int(run["attempts"])
        retry = retryable and attempts < REPORT_RUN_MAX_ATTEMPTS
        delay = min(
            REPORT_RUN_RETRY_MAX_SECONDS,
            REPORT_RUN_RETRY_BASE_SECONDS * 2 ** (attempts - 1),
        )
        message = (
            "Nie udało się wygenerować raportu z powodu błędu bazy danych."
            if retryable
            else str(error)
        )
        with self.engine.begin() as connection:
            result = connection.execute(
                update(_runs)
                .where(
                    _runs.c.id == run["id"],
                    _runs.c.status == "running",
                    _runs.c.lease_owner == self.worker_id,
                )
                .values(
                    status="pending" if retry else "failed",
                    available_at=now + timedelta(seconds=delay) if retry else now,
                    lease_owner=None,
                    lease_until=None,
                    last_error=message[:500],
                    finished_at=None if retry else now,
                )
            )
        if result.rowcount != 1:
            # Another worker owns the run now; its outcome is not ours to report.
            return "lost_lease"
        return "pending" if retry else "failed"

    def _prune_if_due(self, now: datetime) -> None:
        if self._last_prune is not None and (now - self._last_prune).total_seconds() < 3600:
            return
        cutoff = now - timedelta(days=REPORT_RUN_RETENTION_DAYS)
        with self.engine.begin() as connection:
            connection.execute(
                delete(_runs).where(
                    _runs.c.created_at < cutoff,
                    _runs.c.status.in_(["completed", "failed"]),
                )
            )
        self._last_prune = now
