"""Validated CRUD operations over Blueprint-generated SQLAlchemy tables."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import String, cast, delete, func, insert, or_, select, update
from sqlalchemy.engine import Engine

from core.blueprint import Action, Blueprint, Entity, EntityField, FieldType, Scope
from runtime.permissions import (
    PermissionDenied,
    RuntimePrincipal,
    assert_record_owner,
    authorize,
)
from runtime.schema import build_metadata


class RecordValidationError(ValueError):
    """Record payload does not match the entity definition."""


class RelationTargetUnavailable(RecordValidationError):
    """Relation points to a record that is missing or outside the caller's scope."""


class RecordNotFound(LookupError):
    """Record does not exist in the caller's visible scope."""


# Limity kolumn w bazie (muszą zgadzać się z runtime/schema.py).
DEFAULT_TEXT_LENGTH = 255
INTEGER_MIN = -(2**31)
INTEGER_MAX = 2**31 - 1
DECIMAL_MAX_ABS = Decimal(10) ** 14  # Numeric(18, 4): 14 cyfr przed przecinkiem

PATTERN_MATCH_MAX_LENGTH = 1000


def _validate_value(field: EntityField, value: Any) -> Any:
    if value is None:
        if field.required:
            raise RecordValidationError(f"Pole {field.name!r} jest wymagane.")
        return None

    match field.type:
        case FieldType.TEXT | FieldType.LONG_TEXT | FieldType.EMAIL | FieldType.PHONE:
            if not isinstance(value, str):
                raise RecordValidationError(f"Pole {field.name!r} musi być tekstem.")
            if field.max_length is not None:
                limit: int | None = field.max_length
            elif field.type is FieldType.LONG_TEXT:
                limit = None
            else:
                limit = DEFAULT_TEXT_LENGTH
            if limit is not None and len(value) > limit:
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
                if re.fullmatch(field.pattern, value) is None:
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

    def __init__(self, blueprint: Blueprint, engine: Engine) -> None:
        self.blueprint = blueprint
        self.engine = engine
        self.metadata = build_metadata(blueprint)

    def _entity(self, entity_name: str) -> Entity:
        entity = self.blueprint.entity(entity_name)
        if entity is None:
            raise KeyError(entity_name)
        return entity

    def _relation_target_visible(
        self, target: str, record_id: int, principal: RuntimePrincipal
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
        with self.engine.connect() as connection:
            return connection.execute(statement).first() is not None

    def assert_relation_targets(
        self,
        entity_name: str,
        payload: dict[str, Any],
        principal: RuntimePrincipal,
        *,
        partial: bool = False,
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
            if not self._relation_target_visible(field.target, value, principal):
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
        conditions = []

        if scope is Scope.OWN:
            assert_record_owner(principal, scope, principal.user_id)
            conditions.append(table.c.created_by == principal.user_id)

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
            if filter_operator == "contains":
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
                    value = validate_record(
                        entity, {filter_field: filter_value.strip()}, partial=True
                    )[filter_field]
                if value is not None:
                    conditions.append(column == value)
            else:
                raise RecordValidationError("Niedozwolony operator filtra.")

        if sort_order not in {"asc", "desc"}:
            raise RecordValidationError("Niedozwolony kierunek sortowania.")
        if sort_field is not None and sort_field not in fields:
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
    ) -> dict[str, Any]:
        values = self.assert_relation_targets(entity_name, payload, principal)
        now = datetime.now(UTC)
        values.update(created_at=now, updated_at=now, created_by=principal.user_id)
        table = self.metadata.tables[entity_name]
        with self.engine.begin() as connection:
            result = connection.execute(insert(table).values(**values))
            record_id = result.inserted_primary_key[0]
            row = connection.execute(select(table).where(table.c.id == record_id)).mappings().one()
        return dict(row)

    def update(
        self,
        entity_name: str,
        record_id: int,
        payload: dict[str, Any],
        principal: RuntimePrincipal,
        scope: Scope,
    ) -> dict[str, Any]:
        values = self.assert_relation_targets(entity_name, payload, principal, partial=True)
        if not values:
            return self.get(entity_name, record_id, principal, scope)
        table = self.metadata.tables[entity_name]
        statement = update(table).where(table.c.id == record_id)
        if scope is Scope.OWN:
            assert_record_owner(principal, scope, principal.user_id)
            statement = statement.where(table.c.created_by == principal.user_id)
        values["updated_at"] = datetime.now(UTC)
        with self.engine.begin() as connection:
            result = connection.execute(statement.values(**values))
            if result.rowcount == 0:
                raise RecordNotFound(record_id)
            row = connection.execute(select(table).where(table.c.id == record_id)).mappings().one()
        return dict(row)

    def delete(
        self,
        entity_name: str,
        record_id: int,
        principal: RuntimePrincipal,
        scope: Scope,
    ) -> None:
        self._entity(entity_name)
        table = self.metadata.tables[entity_name]
        statement = delete(table).where(table.c.id == record_id)
        if scope is Scope.OWN:
            assert_record_owner(principal, scope, principal.user_id)
            statement = statement.where(table.c.created_by == principal.user_id)
        with self.engine.begin() as connection:
            result = connection.execute(statement)
        if result.rowcount == 0:
            raise RecordNotFound(record_id)


def _like_pattern(value: str) -> str:
    """Escape SQL LIKE metacharacters so search input is treated literally."""
    escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"
