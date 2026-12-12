"""Chronological, permission-scoped record history and related records."""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import String, func, literal, select, tuple_, union_all

from core.blueprint import FieldType, Scope
from runtime.permissions import RuntimePrincipal, assert_record_owner
from runtime.records import RecordStore, RecordValidationError
from runtime.schema import RECORD_AUDIT_TABLE

# The record history panel pages by 20 up to and including offset 5000.
TIMELINE_WINDOW = 5020


def _cursor_key(cursor: str) -> tuple[datetime, str, int]:
    try:
        timestamp, source, raw_id = cursor.split("|")
        instant = datetime.fromisoformat(timestamp)
        row_id = int(raw_id)
        if (
            instant.tzinfo is None
            or source not in {"history", "related"}
            or not 1 <= row_id < 2**31
        ):
            raise ValueError
        return instant.astimezone(UTC), source, row_id
    except (ValueError, OverflowError) as error:
        raise RecordValidationError("Nieprawidłowy kursor osi czasu.") from error


def record_timeline(
    store: RecordStore,
    entity: str,
    record_id: int,
    related_entity: str,
    relation_field: str,
    *,
    principal: RuntimePrincipal,
    parent_scope: Scope,
    related_scope: Scope,
    limit: int,
    cursor: str | None,
) -> dict[str, Any]:
    child_definition = store.blueprint.entity(related_entity)
    if child_definition is None or not any(
        field.name == relation_field and field.type is FieldType.RELATION and field.target == entity
        for field in child_definition.fields
    ):
        raise RecordValidationError("Wybrane pole nie jest relacją do tej encji.")
    before = _cursor_key(cursor) if cursor is not None else None
    parent = store.metadata.tables[entity].alias("timeline_parent")
    child = store.metadata.tables[related_entity]
    audit = RECORD_AUDIT_TABLE.c
    visible_parent = select(parent.c.id).where(parent.c.id == record_id)
    # SQLite can reuse a deleted record ID. Each audited create begins a new history.
    latest_creation = (
        select(func.max(audit.id))
        .where(audit.entity_name == entity, audit.record_id == record_id, audit.event == "created")
        .correlate(None)
        .scalar_subquery()
    )
    history = select(
        audit.occurred_at, literal("history").label("source"), audit.id,
        audit.event, literal(None, String).label("label"),
    ).where(
        audit.entity_name == entity,
        audit.record_id == record_id,
        audit.id >= func.coalesce(latest_creation, 0),
    )
    if parent_scope is Scope.OWN:
        assert_record_owner(principal, parent_scope, principal.user_id)
        visible_parent = visible_parent.where(parent.c.created_by == principal.user_id)
        history = history.where(audit.record_owner_id == principal.user_id)

    display = next(
        (
            field for field in child_definition.fields
            if field.name == child_definition.display_field and field.type is FieldType.TEXT
        ),
        None,
    )
    related = select(
        child.c.created_at.label("occurred_at"), literal("related").label("source"), child.c.id,
        literal(None, String).label("event"),
        (child.c[display.name] if display else literal(None, String)).label("label"),
    ).where(child.c[relation_field] == record_id, visible_parent.exists())
    if related_scope is Scope.OWN:
        assert_record_owner(principal, related_scope, principal.user_id)
        related = related.where(child.c.created_by == principal.user_id)

    combined = union_all(history, related).subquery()
    newest = (
        select(combined)
        .order_by(combined.c.occurred_at.desc(), combined.c.source.desc(), combined.c.id.desc())
        .limit(TIMELINE_WINDOW)
        .subquery()
    )
    keys = (newest.c.occurred_at, newest.c.source, newest.c.id)
    page = select(newest).order_by(*(key.desc() for key in keys)).limit(limit + 1)
    if before is not None:
        page = page.where(tuple_(*keys) < before)
    with store.engine.connect() as connection:
        rows = connection.execute(page).mappings().all()
    entries = []
    for row in rows[:limit]:
        instant = row["occurred_at"]
        # SQLite returns UTC wall time without tzinfo. PostgreSQL returns aware timestamps.
        utc = instant.replace(tzinfo=UTC) if instant.tzinfo is None else instant.astimezone(UTC)
        entries.append({**row, "occurred_at": utc.isoformat()})
    next_cursor = None
    if len(rows) > limit:
        last = entries[-1]
        next_cursor = f"{last['occurred_at']}|{last['source']}|{last['id']}"
    return {"entries": entries, "next_cursor": next_cursor}
