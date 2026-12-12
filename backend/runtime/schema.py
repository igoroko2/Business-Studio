"""Dynamiczny schemat SQL i bezpieczne migracje modelu danych Blueprintu.

Runtime tworzy prawdziwe tabele PostgreSQL (ADR-0002). Automatycznie
obsługujemy nowe tabele i nowe pola opcjonalne. Usuwanie pól, zmiana typów,
zaostrzenie nullability i nowe ograniczenia wymagają jawnej migracji.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    Numeric,
    String,
    Table,
    Text,
    create_engine,
    func,
    inspect,
    select,
)
from sqlalchemy import (
    Enum as SqlEnum,
)
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.schema import CreateColumn

from core.blueprint import Blueprint, EntityField, FieldType
from core.validation import errors, validate
from runtime.import_idempotency import (
    IMPORT_IDEMPOTENCY_GUARD_TABLE,
    IMPORT_IDEMPOTENCY_TABLE,
    IMPORT_WORKFLOW_JOBS_TABLE,
)

MIGRATION_TABLE = "business_studio_schema_migrations"
RECORD_AUDIT_TABLE_NAME = "business_studio_record_audit"
ANALYTICS_GENERATION_TABLE_NAME = "business_studio_analytics_generation"
_ON_DELETE = {"restrict": "RESTRICT", "set_null": "SET NULL", "cascade": "CASCADE"}


def _record_audit_table(metadata: MetaData) -> Table:
    """Returns the Runtime-owned audit table, separate from customer Blueprint data."""
    table = Table(
        RECORD_AUDIT_TABLE_NAME,
        metadata,
        Column("id", Integer, primary_key=True, autoincrement=True),
        Column("entity_name", String(63), nullable=False),
        Column("record_id", Integer, nullable=False),
        Column("event", String(16), nullable=False),
        Column("actor_user_id", String(255), nullable=True),
        Column("actor_role", String(128), nullable=False),
        Column("record_owner_id", String(255), nullable=True),
        Column("occurred_at", DateTime(timezone=True), nullable=False),
        Column("changed_fields", JSON, nullable=False),
        Column("before_values", JSON, nullable=True),
        Column("after_values", JSON, nullable=True),
        Column("snapshot_complete", Boolean, nullable=False),
    )
    Index(
        "ix_business_studio_record_audit_record",
        table.c.entity_name,
        table.c.record_id,
        table.c.occurred_at,
        table.c.id,
    )
    Index(
        "ix_business_studio_record_audit_owner",
        table.c.entity_name,
        table.c.record_owner_id,
        table.c.occurred_at,
        table.c.id,
    )
    Index("ix_business_studio_record_audit_timeline", table.c.occurred_at, table.c.id)
    Index(
        "ix_business_studio_record_audit_entity_timeline",
        table.c.entity_name,
        table.c.occurred_at,
        table.c.id,
    )
    Index(
        "ix_business_studio_record_audit_actor",
        table.c.actor_user_id,
        table.c.occurred_at,
        table.c.id,
    )
    return table


RECORD_AUDIT_TABLE = _record_audit_table(MetaData())


def _analytics_generation_table(metadata: MetaData) -> Table:
    return Table(
        ANALYTICS_GENERATION_TABLE_NAME,
        metadata,
        Column("entity_name", String(63), primary_key=True),
        Column("generation", BigInteger, nullable=False, server_default="0"),
        CheckConstraint(
            "generation >= 0",
            name="ck_business_studio_analytics_generation_nonnegative",
        ),
    )


ANALYTICS_GENERATION_TABLE = _analytics_generation_table(MetaData())


class SchemaMigrationError(RuntimeError):
    """Zmiana modelu wymaga ręcznej, jawnej migracji danych."""


@dataclass(frozen=True)
class SchemaPlan:
    create_tables: tuple[str, ...]
    add_columns: tuple[tuple[str, str], ...]
    blocked_changes: tuple[str, ...]

    @property
    def safe(self) -> bool:
        return not self.blocked_changes


def _column_type(field: EntityField) -> Any:
    match field.type:
        case FieldType.TEXT | FieldType.EMAIL | FieldType.PHONE:
            return String(field.max_length or 255)
        case FieldType.LONG_TEXT:
            return Text()
        case FieldType.INTEGER | FieldType.RELATION:
            return Integer()
        case FieldType.DECIMAL:
            return Numeric(18, 4)
        case FieldType.BOOLEAN:
            return Boolean()
        case FieldType.DATE:
            return Date()
        case FieldType.DATETIME:
            return DateTime(timezone=True)
        case FieldType.ENUM:
            options = field.options or []
            return SqlEnum(
                *options,
                name=f"enum_{field.name}",
                native_enum=False,
                create_constraint=True,
                validate_strings=True,
            )
        case FieldType.TAGS:
            return JSON()


def _index_name(table_name: str, column_name: str) -> str:
    """Stabilna nazwa indeksu (maks. 53 znaki, limit PostgreSQL to 63).

    Skrót z pełnej pary tabela.kolumna chroni przed kolizją nazw, bo nazwy
    indeksów są unikalne w całym schemacie.
    """
    digest = hashlib.sha256(f"{table_name}.{column_name}".encode()).hexdigest()[:8]
    return f"ix_{table_name[:20]}_{column_name[:20]}_{digest}"


def build_metadata(blueprint: Blueprint) -> MetaData:
    """Buduje SQLAlchemy MetaData z modelu encji.

    Nazwy są wcześniej ograniczane przez model Blueprintu do bezpiecznego
    formatu SQL. Wszystkie wartości rekordów są przekazywane osobno jako bindy.
    """
    metadata = MetaData()
    for entity in blueprint.entities:
        columns: list[Column[Any]] = [
            Column("id", Integer, primary_key=True, autoincrement=True),
            Column("created_at", DateTime(timezone=True), nullable=False),
            Column("updated_at", DateTime(timezone=True), nullable=False),
            Column("created_by", String(255), nullable=True),
        ]
        for field in entity.fields:
            foreign_keys = []
            if field.type is FieldType.RELATION and field.target:
                on_delete = _ON_DELETE[field.on_delete.value]
                if on_delete == "SET NULL" and field.required:
                    raise ValueError(
                        f"Pole relacji {entity.name}.{field.name} nie może być wymagane "
                        "przy on_delete=set_null."
                    )
                foreign_keys.append(ForeignKey(f"{field.target}.id", ondelete=on_delete))
            columns.append(
                Column(
                    field.name,
                    _column_type(field),
                    *foreign_keys,
                    nullable=not field.required,
                    unique=field.unique,
                )
            )
        table = Table(entity.name, metadata, *columns)
        # PostgreSQL nie indeksuje kluczy obcych automatycznie. Indeksy przyspieszają
        # zakres "own" (created_by), listy relacji i kaskadowe usuwanie.
        Index(_index_name(entity.name, "created_by"), table.c.created_by)
        for field in entity.fields:
            if field.type is FieldType.RELATION and field.target and not field.unique:
                Index(_index_name(entity.name, field.name), table.c[field.name])
            elif field.indexed and not field.unique:
                Index(_index_name(entity.name, field.name), table.c[field.name])
    return metadata


def blueprint_fingerprint(blueprint: Blueprint) -> str:
    payload = blueprint.model_dump(mode="json")
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _type_signature(sql_type: Any, dialect: Any) -> str:
    return str(sql_type.compile(dialect=dialect)).upper()


def _expected_unique(table: Table) -> set[tuple[str, ...]]:
    return {(column.name,) for column in table.columns if column.unique}


def _existing_unique(connection: Connection, table_name: str) -> set[tuple[str, ...]]:
    inspector = inspect(connection)
    constraints = inspector.get_unique_constraints(table_name)
    indexes = inspector.get_indexes(table_name)
    result = {tuple(item.get("column_names") or ()) for item in constraints}
    result.update(tuple(item.get("column_names") or ()) for item in indexes if item.get("unique"))
    return result


def _expected_foreign_keys(table: Table) -> set[tuple[str, str, str, str | None]]:
    result: set[tuple[str, str, str, str | None]] = set()
    for column in table.columns:
        for foreign_key in column.foreign_keys:
            target = foreign_key.target_fullname.split(".", maxsplit=1)
            result.add((column.name, target[0], target[1], foreign_key.ondelete))
    return result


def _existing_foreign_keys(
    connection: Connection, table_name: str
) -> set[tuple[str, str, str, str | None]]:
    result: set[tuple[str, str, str, str | None]] = set()
    for item in inspect(connection).get_foreign_keys(table_name):
        constrained = item.get("constrained_columns") or []
        referred = item.get("referred_columns") or []
        if len(constrained) == len(referred) == 1:
            result.add(
                (
                    constrained[0],
                    item.get("referred_table", ""),
                    referred[0],
                    (item.get("options") or {}).get("ondelete"),
                )
            )
    return result


def plan_schema(connection: Connection, blueprint: Blueprint) -> SchemaPlan:
    """Plans only safe additive operations; reports all incompatible changes."""
    metadata = build_metadata(blueprint)
    inspector = inspect(connection)
    existing_tables = set(inspector.get_table_names())
    create_tables: list[str] = []
    add_columns: list[tuple[str, str]] = []
    blocked: list[str] = []

    for table in metadata.sorted_tables:
        if table.name not in existing_tables:
            create_tables.append(table.name)
            continue

        actual_columns = {item["name"]: item for item in inspector.get_columns(table.name)}
        expected_columns = {column.name: column for column in table.columns}
        for name in sorted(actual_columns.keys() - expected_columns.keys()):
            blocked.append(f"{table.name}.{name}: usunięcie kolumny wymaga jawnej migracji")
        for name in sorted(expected_columns.keys() - actual_columns.keys()):
            column = expected_columns[name]
            if (
                not column.nullable
                or column.foreign_keys
                or column.unique
                or isinstance(column.type, SqlEnum)
            ):
                blocked.append(
                    f"{table.name}.{name}: nowa kolumna z wymaganiem/relacją/unikalnością "
                    "wymaga jawnej migracji"
                )
            else:
                add_columns.append((table.name, name))
        for name in sorted(actual_columns.keys() & expected_columns.keys()):
            actual = actual_columns[name]
            expected = expected_columns[name]
            actual_type = _type_signature(actual["type"], connection.dialect)
            expected_type = _type_signature(expected.type, connection.dialect)
            if actual_type != expected_type:
                blocked.append(
                    f"{table.name}.{name}: zmiana typu {actual_type} → {expected_type} "
                    "wymaga jawnej migracji"
                )
            if bool(actual["nullable"]) != bool(expected.nullable):
                blocked.append(f"{table.name}.{name}: zmiana nullability wymaga jawnej migracji")

        missing_unique = _expected_unique(table) - _existing_unique(connection, table.name)
        for columns in sorted(missing_unique):
            blocked.append(
                f"{table.name}.{columns[0]}: dodanie ograniczenia unique wymaga jawnej migracji"
            )
        missing_foreign_keys = _expected_foreign_keys(table) - _existing_foreign_keys(
            connection, table.name
        )
        for column, target_table, target_column, _ in sorted(missing_foreign_keys):
            blocked.append(
                f"{table.name}.{column}: dodanie relacji do {target_table}.{target_column} "
                "wymaga jawnej migracji"
            )
        enum_columns = {column.name for column in table.columns if isinstance(column.type, SqlEnum)}
        expected_checks = {
            _check_constraint_signature(
                constraint.sqltext.compile(
                    dialect=connection.dialect,
                    compile_kwargs={"literal_binds": True, "render_postcompile": True},
                ),
                enum_columns,
            )
            for constraint in table.constraints
            if isinstance(constraint, CheckConstraint)
        }
        actual_checks = {
            _check_constraint_signature(item.get("sqltext") or "", enum_columns)
            for item in inspector.get_check_constraints(table.name)
        }
        if expected_checks != actual_checks:
            blocked.append(f"{table.name}: zmiana ograniczenia check wymaga jawnej migracji")

    return SchemaPlan(tuple(create_tables), tuple(add_columns), tuple(blocked))


def _normalize_sql(expression: Any) -> str:
    return re.sub(r'[\s"`\[\]]+', "", str(expression)).lower()


def _check_constraint_signature(expression: Any, enum_columns: set[str]) -> tuple[Any, ...]:
    """Normalize SQLAlchemy enum checks across SQLite and PostgreSQL dialects.

    PostgreSQL rewrites ``column IN (...)`` to ``column = ANY (ARRAY[...])``
    when reflecting a CHECK constraint. Compare the constrained column and its
    allowed values so an unchanged schema is not mistaken for a migration.
    Other check expressions retain their normalized SQL representation.
    """
    sql = str(expression)
    normalized = _normalize_sql(sql)
    without_literals = re.sub(r"'(?:''|[^'])*'", "", sql)
    tokens = [
        token.strip('"').lower()
        for token in re.findall(r'"?[A-Za-z_][A-Za-z0-9_]*"?', without_literals)
    ]
    column = next((token for token in tokens if token in enum_columns), None)
    values = tuple(
        sorted(value.replace("''", "'") for value in re.findall(r"'((?:''|[^'])*)'", sql))
    )
    is_in = re.search(r"(?<!not)in\(", normalized) is not None
    is_any = re.search(r"(?<![<>!])=any\(", normalized) is not None
    if column and values and (is_in or is_any):
        return ("enum", column, values)
    return ("sql", normalized)


def _migration_table(metadata: MetaData) -> Table:
    return Table(
        MIGRATION_TABLE,
        metadata,
        Column("id", Integer, primary_key=True, autoincrement=True),
        Column("blueprint_hash", String(64), nullable=False, unique=True),
        Column("applied_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    )


def _apply_add_column(connection: Connection, table: Table, column: Column[Any]) -> None:
    table_name = connection.dialect.identifier_preparer.quote(table.name)
    column_sql = str(CreateColumn(column).compile(dialect=connection.dialect))
    connection.exec_driver_sql(f"ALTER TABLE {table_name} ADD COLUMN {column_sql}")


def apply_schema(
    engine: Engine, blueprint: Blueprint, *, allow_legacy_runtime_patterns: bool = False
) -> SchemaPlan:
    """Validates and applies safe migrations, recording the Blueprint hash.

    This function never drops columns or changes a type in place. Such changes
    raise SchemaMigrationError and leave the existing database intact.
    """
    problems = errors(
        validate(blueprint, allow_legacy_runtime_patterns=allow_legacy_runtime_patterns)
    )
    if problems:
        details = "; ".join(f"{item.where}: {item.message}" for item in problems)
        raise ValueError(f"Niepoprawny Blueprint: {details}")

    metadata = build_metadata(blueprint)
    with engine.begin() as connection:
        RECORD_AUDIT_TABLE.create(connection, checkfirst=True)
        # Audit indexes must also be applied to installations where the table already exists.
        for index in sorted(RECORD_AUDIT_TABLE.indexes, key=lambda item: str(item.name)):
            index.create(connection, checkfirst=True)
        ANALYTICS_GENERATION_TABLE.create(connection, checkfirst=True)
        if connection.dialect.name == "postgresql":
            from sqlalchemy.dialects.postgresql import insert as dialect_insert
        elif connection.dialect.name == "sqlite":
            from sqlalchemy.dialects.sqlite import insert as dialect_insert
        else:
            raise RuntimeError(f"Nieobsługiwana baza danych: {connection.dialect.name}")
        generation_rows = [
            {"entity_name": entity.name, "generation": 0} for entity in blueprint.entities
        ]
        if generation_rows:
            connection.execute(
                dialect_insert(ANALYTICS_GENERATION_TABLE)
                .values(generation_rows)
                .on_conflict_do_nothing(
                    index_elements=[ANALYTICS_GENERATION_TABLE.c.entity_name]
                )
            )
        ledger = _migration_table(MetaData())
        ledger.create(connection, checkfirst=True)
        IMPORT_IDEMPOTENCY_TABLE.create(connection, checkfirst=True)
        IMPORT_IDEMPOTENCY_GUARD_TABLE.create(connection, checkfirst=True)
        IMPORT_WORKFLOW_JOBS_TABLE.create(connection, checkfirst=True)
        guard_present = connection.execute(
            select(IMPORT_IDEMPOTENCY_GUARD_TABLE.c.id).where(
                IMPORT_IDEMPOTENCY_GUARD_TABLE.c.id == 1
            )
        ).first()
        if guard_present is None:
            connection.execute(
                IMPORT_IDEMPOTENCY_GUARD_TABLE.insert().values(id=1, touched_at=0)
            )
        plan = plan_schema(connection, blueprint)
        if plan.blocked_changes:
            raise SchemaMigrationError("; ".join(plan.blocked_changes))

        if plan.create_tables:
            metadata.create_all(
                connection,
                tables=[metadata.tables[name] for name in plan.create_tables],
                checkfirst=True,
            )
        for table_name, column_name in plan.add_columns:
            _apply_add_column(
                connection,
                metadata.tables[table_name],
                metadata.tables[table_name].c[column_name],
            )
        # Indeksy są bezpieczne i addytywne: dodajemy brakujące także do istniejących tabel.
        for table in metadata.sorted_tables:
            for index in sorted(table.indexes, key=lambda item: str(item.name)):
                index.create(connection, checkfirst=True)

        fingerprint = blueprint_fingerprint(blueprint)
        present = connection.execute(
            select(ledger.c.id).where(ledger.c.blueprint_hash == fingerprint)
        ).first()
        if present is None:
            connection.execute(ledger.insert().values(blueprint_hash=fingerprint))
    return plan


def create_database_engine(url: str, **kwargs: Any) -> Engine:
    """Creates an engine; kept here to centralize Runtime connection setup."""
    return create_engine(url, future=True, pool_pre_ping=True, **kwargs)

