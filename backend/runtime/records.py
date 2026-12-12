"""Validated CRUD operations over Blueprint-generated SQLAlchemy tables."""

from __future__ import annotations

import json
import math
import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from time import monotonic
from typing import Any, Literal, Protocol

import regex as timeout_regex
from pydantic import Field, ValidationError
from sqlalchemy import (
    Integer,
    String,
    case,
    cast,
    delete,
    func,
    insert,
    literal_column,
    or_,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import OperationalError

from core.blueprint import (
    IDENTIFIER,
    Action,
    Blueprint,
    Entity,
    EntityField,
    FieldType,
    Scope,
    StrictModel,
)
from core.tags import normalize_tags
from runtime.permissions import (
    PermissionDenied,
    RuntimePrincipal,
    assert_record_owner,
    authorize,
)
from runtime.schema import ANALYTICS_GENERATION_TABLE, RECORD_AUDIT_TABLE, build_metadata
from runtime.workflow_queue import claim_workflow_effect, complete_workflow_effect


class RecordValidationError(ValueError):
    """Record payload does not match the entity definition."""


class RelationTargetUnavailable(RecordValidationError):
    """Relation points to a record that is missing or outside the caller's scope."""


class RecordNotFound(LookupError):
    """Record does not exist in the caller's visible scope."""


class AnalyticsQueryTimeout(TimeoutError):
    """A bounded analytics query exceeded the Runtime execution limit."""


def _bump_analytics_generation(connection: Connection, entity_name: str) -> None:
    """Advance one entity's transactional generation after a record mutation."""
    result = connection.execute(
        update(ANALYTICS_GENERATION_TABLE)
        .where(ANALYTICS_GENERATION_TABLE.c.entity_name == entity_name)
        .values(generation=ANALYTICS_GENERATION_TABLE.c.generation + 1)
    )
    if result.rowcount != 1:
        raise RuntimeError(f"Brak generacji cache analitycznego dla encji {entity_name!r}.")


@contextmanager
def _analytics_query_scope(connection: Connection) -> Iterator[None]:
    """Apply the same five-second ceiling to analytics on supported SQL engines."""
    if connection.dialect.name == "postgresql":
        with connection.begin():
            connection.exec_driver_sql("SET LOCAL statement_timeout = '5000ms'")
            yield
        return

    if connection.dialect.name != "sqlite":
        yield
        return

    raw_connection = connection.connection.driver_connection
    deadline = monotonic() + ANALYTICS_QUERY_TIMEOUT_MS / 1000
    raw_connection.set_progress_handler(
        lambda: int(monotonic() >= deadline), ANALYTICS_SQLITE_PROGRESS_OPCODES
    )
    try:
        yield
    except OperationalError as error:
        original = error.orig
        if (
            getattr(original, "sqlite_errorcode", None) == sqlite3.SQLITE_INTERRUPT
            or "interrupted" in str(original).casefold()
        ):
            raise AnalyticsQueryTimeout(
                "Zapytanie analityczne przekroczyło limit czasu."
            ) from error
        raise
    finally:
        raw_connection.set_progress_handler(None, 0)


class WorkflowEventEnqueuer(Protocol):
    def enqueue_event(
        self,
        connection: Connection,
        event: str,
        entity: str,
        record: dict[str, Any],
        principal: RuntimePrincipal,
        *,
        idempotency_key: str | None = None,
        event_depth: int = 0,
    ) -> int | None: ...


# Limity kolumn w bazie (muszą zgadzać się z runtime/schema.py).
DEFAULT_TEXT_LENGTH = 255
# Same ceiling as EntityField.max_length in the Blueprint (le=10_000), so an undeclared
# long_text cannot accept more than a declared one.
DEFAULT_LONG_TEXT_LENGTH = 10_000
INTEGER_MIN = -(2**31)
INTEGER_MAX = 2**31 - 1
DECIMAL_MAX_ABS = Decimal(10) ** 14  # Numeric(18, 4): 14 cyfr przed przecinkiem

PATTERN_MATCH_MAX_LENGTH = 1000
PATTERN_MATCH_TIMEOUT_SECONDS = 0.05
MAX_AUDIT_SNAPSHOT_BYTES = 64 * 1024
MAX_ANALYTICS_GROUPS = 100
MAX_ANALYTICS_FILTERS = 12
MAX_ANALYTICS_FILTER_JSON_LENGTH = 1400
MAX_ANALYTICS_FILTERS_TOTAL_LENGTH = 4096
ANALYTICS_QUERY_TIMEOUT_MS = 5_000
ANALYTICS_SQLITE_PROGRESS_OPCODES = 1_000


class AnalyticsFilter(StrictModel):
    """One typed, parameterized filter in a Runtime analytics query."""

    field: str = Field(pattern=IDENTIFIER, max_length=63, strict=True)
    operator: Literal["equals", "contains", "gt", "gte", "lt", "lte"]
    value: str = Field(min_length=1, max_length=1000, strict=True)


def parse_analytics_filters(values: list[str] | None) -> list[AnalyticsFilter]:
    """Parse repeated JSON query parameters into a bounded, strict filter list."""
    if not values:
        return []
    if len(values) > MAX_ANALYTICS_FILTERS:
        raise RecordValidationError(
            f"Zapytanie może zawierać najwyżej {MAX_ANALYTICS_FILTERS} filtrów."
        )
    if sum(map(len, values)) > MAX_ANALYTICS_FILTERS_TOTAL_LENGTH:
        raise RecordValidationError("Łączny rozmiar filtrów analitycznych jest zbyt duży.")
    filters: list[AnalyticsFilter] = []
    for raw in values:
        if len(raw) > MAX_ANALYTICS_FILTER_JSON_LENGTH:
            raise RecordValidationError("Definicja filtra jest zbyt długa.")
        try:
            filters.append(AnalyticsFilter.model_validate_json(raw))
        except ValidationError as error:
            raise RecordValidationError(
                "Definicja filtra analitycznego jest nieprawidłowa."
            ) from error
    return filters

_ANALYTICS_GROUP_TYPES = frozenset(
    {
        FieldType.TEXT,
        FieldType.EMAIL,
        FieldType.PHONE,
        FieldType.ENUM,
        FieldType.BOOLEAN,
        FieldType.DATE,
        FieldType.INTEGER,
    }
)
_ANALYTICS_NUMERIC_TYPES = frozenset({FieldType.INTEGER, FieldType.DECIMAL})
ANALYTICS_GROUP_INTERVALS = ("day", "month", "quarter", "year")


def _date_bucket(column: Any, interval: str, dialect_name: str) -> Any:
    """Return a sortable text bucket (``2026``, ``2026-Q1``, ``2026-03``) for a DATE column.

    Formats are fixed constants rendered inline, so GROUP BY and SELECT use the same
    expression on PostgreSQL; no caller text reaches SQL.
    """
    if dialect_name == "postgresql":
        pattern = {"month": "'YYYY-MM'", "quarter": "'YYYY-\"Q\"Q'", "year": "'YYYY'"}[interval]
        return func.to_char(column, literal_column(pattern))
    year = func.strftime(literal_column("'%Y'"), column)
    if interval == "year":
        return year
    if interval == "month":
        return func.strftime(literal_column("'%Y-%m'"), column)
    month = cast(func.strftime(literal_column("'%m'"), column), Integer)
    quarter = (month + 2) // 3
    return year.op("||")(literal_column("'-Q'")).op("||")(cast(quarter, String))


def _analytics_filter_conditions(
    entity: Entity,
    table: Any,
    principal: RuntimePrincipal,
    scope: Scope,
    filters: list[AnalyticsFilter],
) -> list[Any]:
    """Validate typed analytics filters and translate them to SQLAlchemy predicates."""
    if len(filters) > MAX_ANALYTICS_FILTERS:
        raise RecordValidationError(
            f"Zapytanie może zawierać najwyżej {MAX_ANALYTICS_FILTERS} filtrów."
        )

    fields = {field.name: field for field in entity.fields}
    conditions: list[Any] = []
    if scope is Scope.OWN:
        assert_record_owner(principal, scope, principal.user_id)
        conditions.append(table.c.created_by == principal.user_id)

    text_types = {
        FieldType.TEXT,
        FieldType.LONG_TEXT,
        FieldType.EMAIL,
        FieldType.PHONE,
        FieldType.ENUM,
    }
    comparable_types = {
        FieldType.INTEGER,
        FieldType.DECIMAL,
        FieldType.DATE,
        FieldType.DATETIME,
    }
    for rule in filters:
        definition = fields.get(rule.field)
        if definition is None or definition.type is FieldType.TAGS:
            raise RecordValidationError("Filtr zawiera niedozwolone pole encji.")
        column = table.c[rule.field]
        if rule.operator == "contains":
            if definition.type not in text_types or not rule.value.strip():
                raise RecordValidationError(
                    "Operator contains wymaga niepustej wartości tekstowej "
                    f"i zgodnego pola ({rule.field!r})."
                )
            conditions.append(
                cast(column, String).ilike(_like_pattern(rule.value.strip()), escape="\\")
            )
            continue
        if (
            rule.operator in {"gt", "gte", "lt", "lte"}
            and definition.type not in comparable_types
        ):
            raise RecordValidationError(
                f"Porównanie {rule.operator} nie jest obsługiwane dla pola {rule.field!r}."
            )
        if rule.operator == "equals" and definition.type is FieldType.BOOLEAN:
            normalized = rule.value.strip().lower()
            if normalized not in {"true", "false"}:
                raise RecordValidationError(
                    f"Filtr pola {rule.field!r} musi mieć wartość true albo false."
                )
            value: Any = normalized == "true"
        elif definition.type in text_types:
            if rule.operator != "equals":
                raise RecordValidationError(
                    f"Operator {rule.operator} nie jest obsługiwany dla pola {rule.field!r}."
                )
            conditions.append(func.lower(column) == rule.value.strip().lower())
            continue
        else:
            raw_value: Any = rule.value.strip()
            if definition.type in {FieldType.INTEGER, FieldType.RELATION}:
                if re.fullmatch(r"[+-]?[0-9]+", raw_value) is None:
                    raise RecordValidationError(
                        f"Filtr pola {rule.field!r} wymaga liczby całkowitej."
                    )
                raw_value = int(raw_value)
            value = validate_record(entity, {rule.field: raw_value}, partial=True)[rule.field]
        if rule.operator == "equals":
            conditions.append(column == value)
        elif rule.operator == "gt":
            conditions.append(column > value)
        elif rule.operator == "gte":
            conditions.append(column >= value)
        elif rule.operator == "lt":
            conditions.append(column < value)
        elif rule.operator == "lte":
            conditions.append(column <= value)
    return conditions


def _safe_analytics_value(value: Any) -> int | str:
    if value is None:
        return 0
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        # JSON numbers are parsed as IEEE-754 by Runtime UIs. Preserve 64-bit
        # database integers that JavaScript Number cannot represent exactly.
        return value if abs(value) <= 9_007_199_254_740_991 else str(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise RecordValidationError("Wynik agregacji nie jest skończoną liczbą.")
        return format(Decimal(str(value)), "f")
    raise RecordValidationError("Baza zwróciła nieobsługiwany typ agregacji.")


def _json_default(value: Any) -> str:
    if isinstance(value, date | datetime):
        return value.isoformat()
    if isinstance(value, Decimal):
        return format(value, "f")
    raise TypeError(f"Nieobsługiwany typ wartości audytu: {type(value).__name__}")


def _json_values(values: dict[str, Any]) -> dict[str, Any]:
    return json.loads(json.dumps(values, ensure_ascii=False, default=_json_default))


def _bounded_snapshots(
    before: dict[str, Any], after: dict[str, Any]
) -> tuple[dict[str, Any] | None, dict[str, Any] | None, bool]:
    before_json = json.dumps(before, ensure_ascii=False, separators=(",", ":"))
    after_json = json.dumps(after, ensure_ascii=False, separators=(",", ":"))
    if len((before_json + after_json).encode("utf-8")) > MAX_AUDIT_SNAPSHOT_BYTES:
        return None, None, False
    return before, after, True


def _tag_membership_condition(column: Any, tag: str, dialect_name: str) -> Any:
    """Match one complete tag in a JSON array, using the active database dialect."""
    if dialect_name == "sqlite":
        values = func.json_each(column).table_valued("value").alias("tag_values")
    elif dialect_name == "postgresql":
        values = func.jsonb_array_elements_text(cast(column, JSONB)).table_valued(
            "value"
        ).alias("tag_values")
    else:
        raise RecordValidationError("Filtrowanie pól tagów nie jest obsługiwane przez tę bazę.")

    return (
        select(1)
        .select_from(values)
        .where(func.lower(values.c.value) == tag.lower())
        .correlate(column.table)
        .exists()
    )


def _validate_value(field: EntityField, value: Any) -> Any:
    if value is None:
        if field.required:
            raise RecordValidationError(f"Pole {field.name!r} jest wymagane.")
        return None

    if field.type is FieldType.TAGS:
        try:
            return normalize_tags(value, required=field.required)
        except ValueError as error:
            raise RecordValidationError(f"Pole {field.name!r}: {error}.") from error

    match field.type:
        case FieldType.TEXT | FieldType.LONG_TEXT | FieldType.EMAIL | FieldType.PHONE:
            if not isinstance(value, str):
                raise RecordValidationError(f"Pole {field.name!r} musi być tekstem.")
            if field.max_length is not None:
                limit = field.max_length
            elif field.type is FieldType.LONG_TEXT:
                limit = DEFAULT_LONG_TEXT_LENGTH
            else:
                limit = DEFAULT_TEXT_LENGTH
            if len(value) > limit:
                raise RecordValidationError(
                    f"Pole {field.name!r} przekracza maksymalną długość {limit}."
                )
            if "\x00" in value:
                raise RecordValidationError(
                    f"Pole {field.name!r} zawiera niedozwolony znak NUL."
                )
            if field.type is FieldType.EMAIL and not re.fullmatch(
                r"[^@\s]+@[^@\s]+\.[^@\s]+", value
            ):
                raise RecordValidationError(
                    f"Pole {field.name!r} nie jest poprawnym adresem e-mail."
                )
            if field.pattern:
                # Ochrona przed ReDoS: wzorzec nie jest uruchamiany na bardzo długim tekście.
                if len(value) > PATTERN_MATCH_MAX_LENGTH:
                    raise RecordValidationError(
                        f"Pole {field.name!r} jest zbyt długie, by sprawdzić jego format "
                        f"(maks. {PATTERN_MATCH_MAX_LENGTH} znaków)."
                    )
                try:
                    pattern_matches = timeout_regex.fullmatch(
                        field.pattern,
                        value,
                        timeout=PATTERN_MATCH_TIMEOUT_SECONDS,
                    )
                except TimeoutError as error:
                    raise RecordValidationError(
                        f"Pole {field.name!r} przekracza limit czasu sprawdzania formatu."
                    ) from error
                if pattern_matches is None:
                    raise RecordValidationError(f"Pole {field.name!r} ma niepoprawny format.")
            return value
        case FieldType.INTEGER | FieldType.RELATION:
            if isinstance(value, bool) or not isinstance(value, int):
                raise RecordValidationError(f"Pole {field.name!r} musi być liczbą całkowitą.")
            numeric_value = value
        case FieldType.DECIMAL:
            if isinstance(value, bool) or not isinstance(value, int | float | str | Decimal):
                raise RecordValidationError(f"Pole {field.name!r} musi być liczbą.")
            try:
                numeric_value = Decimal(str(value))
            except InvalidOperation as error:
                raise RecordValidationError(f"Pole {field.name!r} musi być liczbą.") from error
            if not numeric_value.is_finite():
                raise RecordValidationError(f"Pole {field.name!r} musi być skończoną liczbą.")
        case FieldType.BOOLEAN:
            if not isinstance(value, bool):
                raise RecordValidationError(f"Pole {field.name!r} musi być wartością logiczną.")
            return value
        case FieldType.DATE:
            if isinstance(value, datetime):
                raise RecordValidationError(f"Pole {field.name!r} musi być datą bez godziny.")
            if isinstance(value, date):
                return value
            if isinstance(value, str):
                try:
                    return date.fromisoformat(value)
                except ValueError as error:
                    raise RecordValidationError(
                        f"Pole {field.name!r} ma niepoprawną datę."
                    ) from error
            raise RecordValidationError(f"Pole {field.name!r} musi być datą ISO.")
        case FieldType.DATETIME:
            if isinstance(value, str):
                try:
                    value = datetime.fromisoformat(value.replace("Z", "+00:00"))
                except ValueError as error:
                    raise RecordValidationError(
                        f"Pole {field.name!r} ma niepoprawną datę i godzinę."
                    ) from error
            if not isinstance(value, datetime):
                raise RecordValidationError(f"Pole {field.name!r} musi być datą i godziną ISO.")
            return value if value.tzinfo else value.replace(tzinfo=UTC)
        case FieldType.ENUM:
            if not isinstance(value, str) or value not in (field.options or []):
                raise RecordValidationError(f"Pole {field.name!r} ma wartość spoza listy.")
            return value

    if field.min is not None and numeric_value < field.min:
        raise RecordValidationError(f"Pole {field.name!r} jest mniejsze niż {field.min}.")
    if field.max is not None and numeric_value > field.max:
        raise RecordValidationError(f"Pole {field.name!r} jest większe niż {field.max}.")
    if field.type is FieldType.DECIMAL:
        if abs(numeric_value) >= DECIMAL_MAX_ABS:
            raise RecordValidationError(
                f"Pole {field.name!r} jest poza zakresem kolumny (maks. 14 cyfr przed przecinkiem)."
            )
        return numeric_value
    if not INTEGER_MIN <= numeric_value <= INTEGER_MAX:
        raise RecordValidationError(
            f"Pole {field.name!r} jest poza zakresem liczby całkowitej "
            f"({INTEGER_MIN}..{INTEGER_MAX})."
        )
    return numeric_value


def validate_record(
    entity: Entity, payload: dict[str, Any], *, partial: bool = False
) -> dict[str, Any]:
    field_map = {field.name: field for field in entity.fields}
    unknown = payload.keys() - field_map.keys()
    if unknown:
        raise RecordValidationError(f"Nieznane pola: {', '.join(sorted(unknown))}.")

    result: dict[str, Any] = {}
    for field in entity.fields:
        if field.name in payload:
            result[field.name] = _validate_value(field, payload[field.name])
        elif not partial:
            if field.default is not None:
                result[field.name] = _validate_value(field, field.default)
            elif field.required:
                raise RecordValidationError(f"Pole {field.name!r} jest wymagane.")
    return result


class RecordStore:
    """CRUD storage for one immutable Blueprint snapshot and database engine."""

    def __init__(
        self,
        blueprint: Blueprint,
        engine: Engine,
        *,
        workflow_enqueuer: WorkflowEventEnqueuer | None = None,
    ) -> None:
        self.blueprint = blueprint
        self.engine = engine
        self.metadata = build_metadata(blueprint)
        self.workflow_enqueuer = workflow_enqueuer

    def _entity(self, entity_name: str) -> Entity:
        entity = self.blueprint.entity(entity_name)
        if entity is None:
            raise KeyError(entity_name)
        return entity

    def _analytics_generation_targets_for_delete(self, entity_name: str) -> list[str]:
        """Include entities changed by configured FK cascade or set-null deletion."""
        affected = {entity_name}
        pending_cascade = [entity_name]
        processed_cascade: set[str] = set()
        while pending_cascade:
            deleted_entity = pending_cascade.pop()
            if deleted_entity in processed_cascade:
                continue
            processed_cascade.add(deleted_entity)
            for candidate in self.blueprint.entities:
                for field in candidate.fields:
                    if (
                        field.type is not FieldType.RELATION
                        or field.target != deleted_entity
                    ):
                        continue
                    if field.on_delete == "set_null":
                        affected.add(candidate.name)
                    elif field.on_delete == "cascade":
                        affected.add(candidate.name)
                        pending_cascade.append(candidate.name)
        return sorted(affected)

    @staticmethod
    def _audit_values(entity: Entity, row: dict[str, Any]) -> dict[str, Any]:
        return _json_values(
            {field.name: row.get(field.name) for field in entity.fields if field.name in row}
        )

    @staticmethod
    def _write_audit(
        connection: Any,
        *,
        entity_name: str,
        record_id: int,
        event: str,
        principal: RuntimePrincipal,
        record_owner_id: str | None,
        occurred_at: datetime,
        changed_fields: list[str],
        before_values: dict[str, Any],
        after_values: dict[str, Any],
    ) -> None:
        before_snapshot, after_snapshot, complete = _bounded_snapshots(
            before_values, after_values
        )
        connection.execute(
            insert(RECORD_AUDIT_TABLE).values(
                entity_name=entity_name,
                record_id=record_id,
                event=event,
                actor_user_id=principal.user_id,
                actor_role=principal.role,
                record_owner_id=record_owner_id,
                occurred_at=occurred_at,
                changed_fields=changed_fields,
                before_values=before_snapshot,
                after_values=after_snapshot,
                snapshot_complete=complete,
            )
        )

    def _relation_target_visible(
        self,
        target: str,
        record_id: int,
        principal: RuntimePrincipal,
        *,
        connection: Connection | None = None,
    ) -> bool:
        try:
            scope = authorize(self.blueprint, principal, target, Action.READ)
        except PermissionDenied:
            return False
        table = self.metadata.tables[target]
        statement = select(table.c.id).where(table.c.id == record_id)
        if scope is Scope.OWN:
            if principal.user_id is None:
                return False
            statement = statement.where(table.c.created_by == principal.user_id)
        if connection is not None:
            return connection.execute(statement).first() is not None
        with self.engine.connect() as read_connection:
            return read_connection.execute(statement).first() is not None

    def assert_relation_targets(
        self,
        entity_name: str,
        payload: dict[str, Any],
        principal: RuntimePrincipal,
        *,
        partial: bool = False,
        connection: Connection | None = None,
    ) -> dict[str, Any]:
        """Odrzuca relacje do rekordów, których użytkownik nie może odczytać.

        Brak rekordu i rekord poza zakresem użytkownika dają identyczny błąd,
        więc odpowiedź API nie ujawnia istnienia cudzych rekordów (SEC-07).
        """
        entity = self._entity(entity_name)
        values = validate_record(entity, payload, partial=partial)
        for field in entity.fields:
            value = values.get(field.name)
            if field.type is not FieldType.RELATION or not field.target or value is None:
                continue
            if not self._relation_target_visible(
                field.target, value, principal, connection=connection
            ):
                raise RelationTargetUnavailable(
                    f"Pole {field.name!r} wskazuje rekord, który nie istnieje "
                    "lub jest niedostępny."
                )
        return values

    def list(
        self,
        entity_name: str,
        principal: RuntimePrincipal,
        scope: Scope,
        *,
        limit: int = 100,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        self._entity(entity_name)
        table = self.metadata.tables[entity_name]
        statement = select(table).order_by(table.c.id).limit(limit).offset(offset)
        if scope is Scope.OWN:
            assert_record_owner(principal, scope, principal.user_id)
            statement = statement.where(table.c.created_by == principal.user_id)
        with self.engine.connect() as connection:
            rows = connection.execute(statement).mappings().all()
        return [dict(row) for row in rows]

    def query(
        self,
        entity_name: str,
        principal: RuntimePrincipal,
        scope: Scope,
        *,
        limit: int = 100,
        offset: int = 0,
        search: str | None = None,
        search_fields: list[str] | None = None,
        filter_field: str | None = None,
        filter_operator: str = "contains",
        filter_value: str | None = None,
        analytics_filters: list[AnalyticsFilter] | None = None,
        sort_field: str | None = None,
        sort_order: str = "asc",
        record_ids: list[int] | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        """Return a permission-scoped, filtered page and its matching total.

        Field names always come from the entity definition, and filter values
        are bound through SQLAlchemy expressions. No user-provided SQL is run.
        """
        entity = self._entity(entity_name)
        table = self.metadata.tables[entity_name]
        fields = {field.name: field for field in entity.fields}
        conditions = _analytics_filter_conditions(
            entity, table, principal, scope, analytics_filters or []
        )

        if record_ids is not None:
            invalid_ids = len(record_ids) > 200 or any(
                type(record_id) is not int or record_id < 1 for record_id in record_ids
            )
            if invalid_ids:
                raise RecordValidationError("Identyfikatory wyszukiwania są nieprawidłowe.")
            conditions.append(table.c.id.in_(record_ids))

        search_text = (search or "").strip()
        safe_search_fields = list(dict.fromkeys(search_fields or []))
        if len(safe_search_fields) > 30 or any(name not in fields for name in safe_search_fields):
            raise RecordValidationError("Wyszukiwanie zawiera niedozwolone pole.")
        if search_text:
            if not safe_search_fields:
                raise RecordValidationError("Wyszukiwanie wymaga co najmniej jednej kolumny.")
            pattern = _like_pattern(search_text)
            conditions.append(
                or_(
                    *(
                        cast(table.c[name], String).ilike(pattern, escape="\\")
                        for name in safe_search_fields
                    )
                )
            )

        if filter_field and filter_value is not None and filter_value.strip():
            field = fields.get(filter_field)
            if field is None:
                raise RecordValidationError("Filtr zawiera niedozwolone pole.")
            column = table.c[filter_field]
            if field.type is FieldType.TAGS:
                if filter_operator != "contains":
                    raise RecordValidationError(
                        "Filtrowanie tagów wymaga warunku „Zawiera dokładny tag”."
                    )
                try:
                    tag = normalize_tags([filter_value.strip()])[0]
                except ValueError as error:
                    raise RecordValidationError(f"Nieprawidłowy tag filtra: {error}.") from error
                conditions.append(
                    _tag_membership_condition(column, tag, self.engine.dialect.name)
                )
            elif filter_operator == "contains":
                conditions.append(
                    cast(column, String).ilike(_like_pattern(filter_value.strip()), escape="\\")
                )
            elif filter_operator == "equals":
                if field.type is FieldType.BOOLEAN:
                    normalized = filter_value.strip().lower()
                    if normalized not in {"true", "false"}:
                        raise RecordValidationError(
                            f"Filtr pola {filter_field!r} musi mieć wartość true albo false."
                        )
                    value: Any = normalized == "true"
                elif field.type in {
                    FieldType.TEXT,
                    FieldType.LONG_TEXT,
                    FieldType.EMAIL,
                    FieldType.PHONE,
                    FieldType.ENUM,
                }:
                    conditions.append(func.lower(column) == filter_value.strip().lower())
                    value = None
                else:
                    raw_value: Any = filter_value.strip()
                    if field.type in {FieldType.INTEGER, FieldType.RELATION} and re.fullmatch(
                        r"[+-]?[0-9]+", raw_value
                    ):
                        raw_value = int(raw_value)
                    value = validate_record(
                        entity, {filter_field: raw_value}, partial=True
                    )[filter_field]
                if value is not None:
                    conditions.append(column == value)
            else:
                raise RecordValidationError("Niedozwolony operator filtra.")

        if sort_order not in {"asc", "desc"}:
            raise RecordValidationError("Niedozwolony kierunek sortowania.")
        if sort_field is not None and (
            sort_field not in fields or fields[sort_field].type is FieldType.TAGS
        ):
            raise RecordValidationError("Sortowanie zawiera niedozwolone pole.")

        ordering = table.c[sort_field] if sort_field else table.c.id
        sort_expression = ordering.asc() if sort_order == "asc" else ordering.desc()
        statement = select(table).order_by(sort_expression)
        count_statement = select(func.count()).select_from(table)
        if conditions:
            statement = statement.where(*conditions)
            count_statement = count_statement.where(*conditions)
        if sort_field != "id":
            statement = statement.order_by(table.c.id.asc())
        statement = statement.limit(limit).offset(offset)

        with self.engine.connect() as connection:
            total = connection.execute(count_statement).scalar_one()
            rows = connection.execute(statement).mappings().all()
        return [dict(row) for row in rows], total

    def aggregate(
        self,
        entity_name: str,
        principal: RuntimePrincipal,
        scope: Scope,
        *,
        aggregate: str = "count",
        value_field: str | None = None,
        group_by: str | None = None,
        series_field: str | None = None,
        sort_by: str = "group",
        sort_direction: str = "asc",
        include_total: bool = False,
        limit: int = 50,
        filters: list[AnalyticsFilter] | None = None,
        group_interval: str = "day",
    ) -> dict[str, Any]:
        """Return a bounded aggregate without loading source records into the app.

        Entity/field identifiers are selected exclusively from the Blueprint.
        The caller supplies only an enum-like aggregate name, typed field
        filters, and a capped group count; no SQL expression is accepted here.
        """
        if aggregate not in {"count", "sum", "avg", "min", "max"}:
            raise RecordValidationError("Wybrano niedozwoloną agregację.")
        if sort_by not in {"group", "value"} or sort_direction not in {"asc", "desc"}:
            raise RecordValidationError("Wybrano nieprawidłowe sortowanie raportu.")
        if group_interval not in ANALYTICS_GROUP_INTERVALS:
            raise RecordValidationError("Wybrano nieprawidłowy przedział grupowania dat.")
        if type(include_total) is not bool:
            raise RecordValidationError("Ustawienie podsumowania raportu jest nieprawidłowe.")
        if type(limit) is not int or not 1 <= limit <= MAX_ANALYTICS_GROUPS:
            raise RecordValidationError("Limit grup analitycznych jest nieprawidłowy.")
        if filters is None:
            filters = []

        entity = self._entity(entity_name)
        fields = {field.name: field for field in entity.fields}
        table = self.metadata.tables[entity_name]
        conditions = _analytics_filter_conditions(
            entity, table, principal, scope, filters
        )

        if aggregate == "count":
            value_expression = func.count(table.c.id)
        else:
            value_definition = fields.get(value_field or "")
            if value_definition is None or value_definition.type not in _ANALYTICS_NUMERIC_TYPES:
                raise RecordValidationError(
                    "Agregacja liczbowa wymaga liczbowego pola encji."
                )
            value_column = table.c[value_definition.name]
            value_expression = {
                "sum": func.sum,
                "avg": func.avg,
                "min": func.min,
                "max": func.max,
            }[aggregate](value_column)

        group_column = None
        series_column = None
        if group_by is not None:
            group_definition = fields.get(group_by)
            if group_definition is None or group_definition.type not in _ANALYTICS_GROUP_TYPES:
                raise RecordValidationError("Grupowanie zawiera niedozwolone pole encji.")
            group_column = table.c[group_definition.name]
            if group_interval != "day":
                if group_definition.type != FieldType.DATE:
                    raise RecordValidationError(
                        "Przedział grupowania dotyczy tylko pola daty."
                    )
                group_column = _date_bucket(
                    group_column, group_interval, self.engine.dialect.name
                )
        elif group_interval != "day":
            raise RecordValidationError("Przedział grupowania wymaga pola grupowania.")
        if series_field is not None:
            series_definition = fields.get(series_field)
            if (
                group_column is None
                or series_definition is None
                or series_definition.type not in _ANALYTICS_GROUP_TYPES
                or series_field == group_by
            ):
                raise RecordValidationError("Drugie grupowanie zawiera niedozwolone pole encji.")
            series_column = table.c[series_definition.name]

        statement = select(value_expression.label("value")).select_from(table)
        if conditions:
            statement = statement.where(*conditions)
        total_statement = statement
        if group_column is not None:
            group_order = group_column.desc() if sort_direction == "desc" else group_column.asc()
            series_order = (
                series_column.desc() if sort_direction == "desc" else series_column.asc()
            ) if series_column is not None else None
            if sort_by == "value":
                sort_columns = [
                    case((value_expression.is_(None), 1), else_=0).asc(),
                    value_expression.desc() if sort_direction == "desc" else value_expression.asc(),
                    group_column.asc(),
                ]
                if series_column is not None:
                    sort_columns.append(series_column.asc())
            else:
                sort_columns = [group_order]
                if series_order is not None:
                    sort_columns.append(series_order)
            if series_column is not None:
                statement = (
                    select(
                        group_column.label("group_key"),
                        series_column.label("series_key"),
                        value_expression.label("value"),
                    )
                    .select_from(table)
                    .group_by(group_column, series_column)
                    .order_by(*sort_columns)
                    .limit(limit + 1)
                )
            else:
                statement = (
                    select(group_column.label("group_key"), value_expression.label("value"))
                    .select_from(table)
                    .group_by(group_column)
                    .order_by(*sort_columns)
                    .limit(limit + 1)
                )
            if conditions:
                statement = statement.where(*conditions)

        def execute(connection: Connection, query: Any) -> list[Any]:
            return connection.execute(query).all()

        with self.engine.connect() as connection:
            with _analytics_query_scope(connection):
                rows = execute(connection, statement)
                total_value = (
                    execute(connection, total_statement)[0][0]
                    if include_total and group_column is not None
                    else None
                )

        if group_column is None:
            return {
                "value": _safe_analytics_value(rows[0][0] if rows else None),
                "groups": [],
                "truncated": False,
            }

        truncated = len(rows) > limit
        groups = []
        for row in rows[:limit]:
            key = row[0]
            if key is None:
                label = "—"
            elif isinstance(key, bool):
                label = "true" if key else "false"
            elif isinstance(key, date | datetime):
                label = key.isoformat()
            else:
                label = str(key)
            if series_column is None:
                groups.append({"key": label, "value": _safe_analytics_value(row[1])})
            else:
                series_key = row[1]
                if series_key is None:
                    series_label = "—"
                elif isinstance(series_key, bool):
                    series_label = "true" if series_key else "false"
                elif isinstance(series_key, date | datetime):
                    series_label = series_key.isoformat()
                else:
                    series_label = str(series_key)
                groups.append({
                    "key": label,
                    "series_key": series_label,
                    "value": _safe_analytics_value(row[2]),
                })
        result = {"value": None, "groups": groups, "truncated": truncated}
        if include_total:
            result["total"] = _safe_analytics_value(total_value)
        return result

    def analytics_data_version(self, entity_name: str) -> int:
        """Return one entity's transactional generation for analytics invalidation.

        Each generation row is advanced in the same transaction as its record mutation.
        Unlike an audit sequence maximum, this remains correct when concurrent
        transactions commit in a different order than they start. Keeping rows per entity
        avoids serializing unrelated writes across the whole application.
        """
        with self.engine.connect() as connection:
            version = connection.execute(
                select(ANALYTICS_GENERATION_TABLE.c.generation).where(
                    ANALYTICS_GENERATION_TABLE.c.entity_name == entity_name
                )
            ).scalar_one()
        return int(version)

    def aggregate_pair(
        self,
        entity_name: str,
        principal: RuntimePrincipal,
        scope: Scope,
        *,
        left: tuple[str, str | None],
        right: tuple[str, str | None],
        filters: list[AnalyticsFilter] | None = None,
    ) -> tuple[int | str, int | str]:
        """Two ungrouped aggregates of one entity from a single SQL statement.

        Both values come from the same statement, hence the same database
        snapshot, so a computed metric never mixes values from different moments.
        """
        entity = self._entity(entity_name)
        fields = {field.name: field for field in entity.fields}
        table = self.metadata.tables[entity_name]
        conditions = _analytics_filter_conditions(
            entity, table, principal, scope, filters or []
        )
        expressions = []
        for aggregate, value_field in (left, right):
            if aggregate not in {"count", "sum", "avg", "min", "max"}:
                raise RecordValidationError("Wybrano niedozwoloną agregację.")
            if aggregate == "count":
                expressions.append(func.count(table.c.id))
                continue
            value_definition = fields.get(value_field or "")
            if value_definition is None or value_definition.type not in _ANALYTICS_NUMERIC_TYPES:
                raise RecordValidationError("Agregacja liczbowa wymaga liczbowego pola encji.")
            expressions.append(
                {"sum": func.sum, "avg": func.avg, "min": func.min, "max": func.max}[aggregate](
                    table.c[value_definition.name]
                )
            )
        statement = select(
            expressions[0].label("left_value"), expressions[1].label("right_value")
        ).select_from(table)
        if conditions:
            statement = statement.where(*conditions)
        with self.engine.connect() as connection:
            with _analytics_query_scope(connection):
                row = connection.execute(statement).one()
        return _safe_analytics_value(row[0]), _safe_analytics_value(row[1])

    def aggregate_comparison(
        self,
        entity_name: str,
        principal: RuntimePrincipal,
        scope: Scope,
        *,
        aggregate: str,
        value_field: str | None,
        date_field: str,
        current_start: date | datetime,
        current_end: date | datetime,
        previous_start: date | datetime,
        previous_end: date | datetime,
        filters: list[AnalyticsFilter] | None = None,
    ) -> dict[str, int | str]:
        """Aggregate two adjacent periods in one bounded, permission-scoped query."""
        if aggregate not in {"count", "sum", "avg", "min", "max"}:
            raise RecordValidationError("Wybrano niedozwoloną agregację.")
        filters = filters or []
        if len(filters) > MAX_ANALYTICS_FILTERS:
            raise RecordValidationError(
                f"Zapytanie może zawierać najwyżej {MAX_ANALYTICS_FILTERS} filtrów."
            )
        if any(rule.field == date_field for rule in filters):
            raise RecordValidationError(
                "Pole daty porównania nie może być równocześnie filtrem ręcznym."
            )

        entity = self._entity(entity_name)
        fields = {field.name: field for field in entity.fields}
        date_definition = fields.get(date_field)
        if date_definition is None or date_definition.type not in {
            FieldType.DATE,
            FieldType.DATETIME,
        }:
            raise RecordValidationError("Porównanie wymaga pola daty lub daty i czasu.")
        date_only = date_definition.type is FieldType.DATE
        boundaries = (current_start, current_end, previous_start, previous_end)
        invalid_boundaries = (
            any(
                isinstance(boundary, datetime) or not isinstance(boundary, date)
                for boundary in boundaries
            )
            if date_only
            else any(not isinstance(boundary, datetime) for boundary in boundaries)
        )
        if invalid_boundaries:
            raise RecordValidationError("Granice okresu nie pasują do typu pola daty.")

        table = self.metadata.tables[entity_name]
        conditions = _analytics_filter_conditions(
            entity, table, principal, scope, filters
        )
        date_column = table.c[date_field]
        current_window = (date_column >= current_start) & (date_column < current_end)
        previous_window = (date_column >= previous_start) & (date_column < previous_end)
        if aggregate == "count":
            current_value = func.count(case((current_window, table.c.id)))
            previous_value = func.count(case((previous_window, table.c.id)))
        else:
            value_definition = fields.get(value_field or "")
            if value_definition is None or value_definition.type not in _ANALYTICS_NUMERIC_TYPES:
                raise RecordValidationError(
                    "Agregacja liczbowa wymaga liczbowego pola encji."
                )
            value_column = table.c[value_definition.name]
            operation = {"sum": func.sum, "avg": func.avg, "min": func.min, "max": func.max}[
                aggregate
            ]
            current_value = operation(case((current_window, value_column)))
            previous_value = operation(case((previous_window, value_column)))

        statement = (
            select(current_value.label("current"), previous_value.label("previous"))
            .select_from(table)
            .where(*conditions, current_window | previous_window)
        )
        with self.engine.connect() as connection:
            with _analytics_query_scope(connection):
                row = connection.execute(statement).one()
        return {
            "current": _safe_analytics_value(row.current),
            "previous": _safe_analytics_value(row.previous),
        }

    def get(
        self,
        entity_name: str,
        record_id: int,
        principal: RuntimePrincipal,
        scope: Scope,
    ) -> dict[str, Any]:
        self._entity(entity_name)
        table = self.metadata.tables[entity_name]
        statement = select(table).where(table.c.id == record_id)
        if scope is Scope.OWN:
            assert_record_owner(principal, scope, principal.user_id)
            statement = statement.where(table.c.created_by == principal.user_id)
        with self.engine.connect() as connection:
            row = connection.execute(statement).mappings().first()
        if row is None:
            raise RecordNotFound(record_id)
        return dict(row)

    def create(
        self,
        entity_name: str,
        payload: dict[str, Any],
        principal: RuntimePrincipal,
        *,
        idempotency_key: str | None = None,
        enqueue_workflow_events: bool = True,
        event_depth: int = 0,
    ) -> dict[str, Any]:
        now = datetime.now(UTC)
        table = self.metadata.tables[entity_name]
        with self.engine.begin() as connection:
            claimed, cached = claim_workflow_effect(
                connection, idempotency_key=idempotency_key, operation="create"
            )
            if not claimed:
                return cached
            values = self.assert_relation_targets(
                entity_name, payload, principal, connection=connection
            )
            values.update(created_at=now, updated_at=now, created_by=principal.user_id)
            result = connection.execute(insert(table).values(**values))
            record_id = result.inserted_primary_key[0]
            row = connection.execute(select(table).where(table.c.id == record_id)).mappings().one()
            record = dict(row)
            entity = self._entity(entity_name)
            after_values = self._audit_values(entity, record)
            self._write_audit(
                connection,
                entity_name=entity_name,
                record_id=record_id,
                event="created",
                principal=principal,
                record_owner_id=record.get("created_by"),
                occurred_at=now,
                changed_fields=sorted(after_values),
                before_values={},
                after_values=after_values,
            )
            _bump_analytics_generation(connection, entity_name)
            if enqueue_workflow_events and self.workflow_enqueuer is not None:
                self.workflow_enqueuer.enqueue_event(
                    connection,
                    "record.created",
                    entity_name,
                    record,
                    principal,
                    idempotency_key=(
                        f"{idempotency_key}:event" if idempotency_key is not None else None
                    ),
                    event_depth=event_depth,
                )
            complete_workflow_effect(
                connection, idempotency_key=idempotency_key, result=record
            )
        return record

    def create_many(
        self,
        entity_name: str,
        payloads: list[dict[str, Any]],
        principal: RuntimePrincipal,
        *,
        connection: Connection | None = None,
    ) -> list[dict[str, Any]]:
        """Create a bounded batch atomically, including one audit row per record.

        When a caller supplies a connection, both records and audit rows are written
        into that caller's transaction.
        """
        if not payloads or len(payloads) > 500:
            raise RecordValidationError("Import musi zawierać od 1 do 500 rekordów.")
        entity = self._entity(entity_name)
        if connection is None:
            with self.engine.begin() as transaction:
                validated = [
                    self.assert_relation_targets(
                        entity_name, payload, principal, connection=transaction
                    )
                    for payload in payloads
                ]
                return self._create_many_with_connection(
                    entity_name, entity, validated, principal, transaction
                )

        validated = [
            self.assert_relation_targets(
                entity_name, payload, principal, connection=connection
            )
            for payload in payloads
        ]
        return self._create_many_with_connection(
            entity_name, entity, validated, principal, connection
        )

    def _create_many_with_connection(
        self,
        entity_name: str,
        entity: Entity,
        validated: list[dict[str, Any]],
        principal: RuntimePrincipal,
        connection: Connection,
    ) -> list[dict[str, Any]]:
        now = datetime.now(UTC)
        table = self.metadata.tables[entity_name]
        created: list[dict[str, Any]] = []
        for values in validated:
            row_values = dict(values)
            row_values.update(created_at=now, updated_at=now, created_by=principal.user_id)
            result = connection.execute(insert(table).values(**row_values))
            record_id = result.inserted_primary_key[0]
            record = dict(
                connection.execute(select(table).where(table.c.id == record_id))
                .mappings()
                .one()
            )
            after_values = self._audit_values(entity, record)
            self._write_audit(
                connection,
                entity_name=entity_name,
                record_id=record_id,
                event="created",
                principal=principal,
                record_owner_id=record.get("created_by"),
                occurred_at=now,
                changed_fields=sorted(after_values),
                before_values={},
                after_values=after_values,
            )
            created.append(record)
        _bump_analytics_generation(connection, entity_name)
        return created

    def update(
        self,
        entity_name: str,
        record_id: int,
        payload: dict[str, Any],
        principal: RuntimePrincipal,
        scope: Scope,
        *,
        idempotency_key: str | None = None,
        enqueue_workflow_events: bool = True,
        event_depth: int = 0,
    ) -> dict[str, Any]:
        table = self.metadata.tables[entity_name]
        statement = update(table).where(table.c.id == record_id)
        lookup = select(table).where(table.c.id == record_id)
        if scope is Scope.OWN:
            assert_record_owner(principal, scope, principal.user_id)
            statement = statement.where(table.c.created_by == principal.user_id)
            lookup = lookup.where(table.c.created_by == principal.user_id)
        with self.engine.begin() as connection:
            claimed, cached = claim_workflow_effect(
                connection, idempotency_key=idempotency_key, operation="update"
            )
            if not claimed:
                return cached
            old_row = connection.execute(lookup.with_for_update()).mappings().first()
            if old_row is None:
                raise RecordNotFound(record_id)
            values = self.assert_relation_targets(
                entity_name, payload, principal, partial=True, connection=connection
            )
            if values:
                values["updated_at"] = datetime.now(UTC)
                result = connection.execute(statement.values(**values))
                if result.rowcount == 0:
                    raise RecordNotFound(record_id)
                row = connection.execute(
                    select(table).where(table.c.id == record_id)
                ).mappings().one()
                record = dict(row)
            else:
                record = dict(old_row)
            entity = self._entity(entity_name)
            old_values = self._audit_values(entity, dict(old_row))
            new_values = self._audit_values(entity, record)
            changed_fields = sorted(
                field_name
                for field_name in old_values.keys() | new_values.keys()
                if old_values.get(field_name) != new_values.get(field_name)
            )
            if changed_fields:
                self._write_audit(
                    connection,
                    entity_name=entity_name,
                    record_id=record_id,
                    event="updated",
                    principal=principal,
                    record_owner_id=record.get("created_by"),
                    occurred_at=record["updated_at"],
                    changed_fields=changed_fields,
                    before_values={name: old_values.get(name) for name in changed_fields},
                    after_values={name: new_values.get(name) for name in changed_fields},
                )
                _bump_analytics_generation(connection, entity_name)
            if enqueue_workflow_events and self.workflow_enqueuer is not None:
                self.workflow_enqueuer.enqueue_event(
                    connection,
                    "record.updated",
                    entity_name,
                    record,
                    principal,
                    idempotency_key=(
                        f"{idempotency_key}:event" if idempotency_key is not None else None
                    ),
                    event_depth=event_depth,
                )
            complete_workflow_effect(
                connection, idempotency_key=idempotency_key, result=record
            )
        return record

    def delete(
        self,
        entity_name: str,
        record_id: int,
        principal: RuntimePrincipal,
        scope: Scope,
        *,
        idempotency_key: str | None = None,
        enqueue_workflow_events: bool = True,
        event_depth: int = 0,
    ) -> dict[str, Any] | None:
        self._entity(entity_name)
        table = self.metadata.tables[entity_name]
        statement = delete(table).where(table.c.id == record_id)
        lookup = select(table).where(table.c.id == record_id)
        if scope is Scope.OWN:
            assert_record_owner(principal, scope, principal.user_id)
            statement = statement.where(table.c.created_by == principal.user_id)
            lookup = lookup.where(table.c.created_by == principal.user_id)
        with self.engine.begin() as connection:
            claimed, cached = claim_workflow_effect(
                connection, idempotency_key=idempotency_key, operation="delete"
            )
            if not claimed:
                return cached
            row = connection.execute(lookup.with_for_update()).mappings().first()
            if row is None:
                raise RecordNotFound(record_id)
            result = connection.execute(statement)
            if result.rowcount == 0:
                raise RecordNotFound(record_id)
            record = dict(row)
            entity = self._entity(entity_name)
            before_values = self._audit_values(entity, record)
            self._write_audit(
                connection,
                entity_name=entity_name,
                record_id=record_id,
                event="deleted",
                principal=principal,
                record_owner_id=record.get("created_by"),
                occurred_at=datetime.now(UTC),
                changed_fields=sorted(before_values),
                before_values=before_values,
                after_values={},
            )
            for affected_entity in self._analytics_generation_targets_for_delete(entity_name):
                _bump_analytics_generation(connection, affected_entity)
            if enqueue_workflow_events and self.workflow_enqueuer is not None:
                self.workflow_enqueuer.enqueue_event(
                    connection,
                    "record.deleted",
                    entity_name,
                    record,
                    principal,
                    idempotency_key=(
                        f"{idempotency_key}:event" if idempotency_key is not None else None
                    ),
                    event_depth=event_depth,
                )
            complete_workflow_effect(
                connection, idempotency_key=idempotency_key, result=record
            )
        return record

    def history(
        self,
        entity_name: str,
        record_id: int,
        principal: RuntimePrincipal,
        scope: Scope,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[dict[str, Any]], int]:
        """Return the latest record's history, including its deletion."""
        self._entity(entity_name)
        if not 1 <= limit <= 100 or not 0 <= offset <= 5000:
            raise RecordValidationError("Zakres historii zmian jest nieprawidłowy.")
        conditions = [
            RECORD_AUDIT_TABLE.c.entity_name == entity_name,
            RECORD_AUDIT_TABLE.c.record_id == record_id,
        ]
        # SQLite can reuse IDs after deletion. Look up the latest creation before applying
        # the caller's ownership filter so a new record can start a different owner's history.
        latest_creation = (
            select(func.max(RECORD_AUDIT_TABLE.c.id))
            .where(*conditions, RECORD_AUDIT_TABLE.c.event == "created")
            .correlate(None)
            .scalar_subquery()
        )
        conditions.append(RECORD_AUDIT_TABLE.c.id >= func.coalesce(latest_creation, 0))
        if scope is Scope.OWN:
            assert_record_owner(principal, scope, principal.user_id)
            conditions.append(RECORD_AUDIT_TABLE.c.record_owner_id == principal.user_id)
        statement = (
            select(RECORD_AUDIT_TABLE)
            .where(*conditions)
            .order_by(RECORD_AUDIT_TABLE.c.occurred_at.desc(), RECORD_AUDIT_TABLE.c.id.desc())
            .limit(limit)
            .offset(offset)
        )
        count_statement = (
            select(func.count()).select_from(RECORD_AUDIT_TABLE).where(*conditions)
        )
        with self.engine.connect() as connection:
            total = connection.execute(count_statement).scalar_one()
            rows = connection.execute(statement).mappings().all()
        return [
            {key: value for key, value in row.items() if key != "record_owner_id"}
            for row in rows
        ], total


def _like_pattern(value: str) -> str:
    """Escape SQL LIKE metacharacters so search input is treated literally."""
    escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"

