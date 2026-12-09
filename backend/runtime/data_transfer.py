"""Bounded CSV/JSON exchange for permission-scoped Runtime records."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from collections.abc import Iterator, Mapping
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy import select

from core.blueprint import Entity, EntityField, FieldType
from runtime.permissions import RuntimePrincipal
from runtime.records import RecordStore, RecordValidationError

ImportFormat = Literal["csv", "json"]
MAX_IMPORT_ROWS = 500
MAX_IMPORT_ERRORS = 100
EXPORT_PAGE_SIZE = 500
MAX_EXPORT_ROWS = 10_000


class DataTransferError(ValueError):
    """The import document is malformed or cannot be safely mapped."""


class DuplicateJsonKey(ValueError):
    pass


def _unique_json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise DuplicateJsonKey
        result[key] = value
    return result


def source_columns(raw: bytes, file_format: ImportFormat) -> tuple[list[str], list[dict[str, Any]]]:
    """Decode an import document and return its source columns and rows."""
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise DataTransferError("Plik musi być zapisany w UTF-8.") from error

    if file_format == "json":
        try:
            document = json.loads(text, object_pairs_hook=_unique_json_object)
        except DuplicateJsonKey as error:
            raise DataTransferError("JSON zawiera powtórzony klucz.") from error
        except (json.JSONDecodeError, RecursionError) as error:
            raise DataTransferError("Plik nie zawiera poprawnego JSON.") from error
        if not isinstance(document, list) or not document:
            raise DataTransferError("JSON musi zawierać niepustą listę rekordów.")
        if len(document) > MAX_IMPORT_ROWS:
            raise DataTransferError(f"Import może zawierać najwyżej {MAX_IMPORT_ROWS} rekordów.")
        if any(not isinstance(row, dict) for row in document):
            raise DataTransferError("Każdy rekord JSON musi być obiektem.")
        columns = list(dict.fromkeys(key for row in document for key in row))
        if (
            not columns
            or len(columns) > 100
            or any(not isinstance(key, str) or not key for key in columns)
        ):
            raise DataTransferError("Rekordy JSON muszą mieć niepuste nazwy pól.")
        return columns, document

    try:
        reader = csv.reader(io.StringIO(text, newline=""), strict=True)
        headers = next(reader, None)
        if headers is None:
            raise DataTransferError("Plik CSV jest pusty.")
        headers = [item.strip() for item in headers]
        if not headers or any(not item for item in headers) or len(headers) != len(set(headers)):
            raise DataTransferError("Nagłówki CSV muszą być niepuste i unikalne.")
        if len(headers) > 100:
            raise DataTransferError("CSV może zawierać najwyżej 100 kolumn.")
        rows: list[dict[str, Any]] = []
        for values in reader:
            if not values or all(value == "" for value in values):
                continue
            if len(values) != len(headers):
                raise DataTransferError("Wiersz CSV ma inną liczbę kolumn niż nagłówek.")
            rows.append(dict(zip(headers, values, strict=True)))
            if len(rows) > MAX_IMPORT_ROWS:
                raise DataTransferError(
                    f"Import może zawierać najwyżej {MAX_IMPORT_ROWS} rekordów."
                )
    except (csv.Error, StopIteration) as error:
        raise DataTransferError("Plik CSV ma nieprawidłowy format.") from error
    if not rows:
        raise DataTransferError("Plik CSV nie zawiera rekordów.")
    return headers, rows


def _csv_value(value: str, field: EntityField) -> Any:
    if value == "":
        return None
    if field.type in {FieldType.INTEGER, FieldType.RELATION}:
        if not re.fullmatch(r"-?(?:0|[1-9][0-9]*)", value):
            raise RecordValidationError(f"Pole {field.name!r} musi być liczbą całkowitą.")
        return int(value)
    if field.type is FieldType.BOOLEAN:
        if value.lower() not in {"true", "false"}:
            raise RecordValidationError(f"Pole {field.name!r} musi mieć wartość true albo false.")
        return value.lower() == "true"
    if field.type is FieldType.TAGS:
        try:
            decoded = json.loads(value)
        except json.JSONDecodeError as error:
            raise RecordValidationError(
                f"Pole {field.name!r} musi zawierać tablicę tagów w formacie JSON."
            ) from error
        if not isinstance(decoded, list):
            raise RecordValidationError(
                f"Pole {field.name!r} musi zawierać tablicę tagów w formacie JSON."
            )
        return decoded
    return value


def _duplicate_key(value: Any) -> str:
    if isinstance(value, Decimal):
        value = format(value.normalize(), "f")
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str, separators=(",", ":"))


def _existing_unique_values(
    store: RecordStore, entity: Entity, rows: list[dict[str, Any]]
) -> dict[str, set[str]]:
    table = store.metadata.tables[entity.name]
    existing: dict[str, set[str]] = {}
    for field in entity.fields:
        if not field.unique:
            continue
        if field.type is FieldType.TAGS:
            raise DataTransferError("Import nie obsługuje unikalnego pola złożonego.")
        raw_by_key = {
            _duplicate_key(row[field.name]): row[field.name]
            for row in rows
            if row.get(field.name) is not None
        }
        if not raw_by_key:
            existing[field.name] = set()
            continue
        # Compare actual scalar values in the database; never return a matching value
        # to the caller, because a collision may belong to another own-scope user.
        raw_values = list(raw_by_key.values())
        found: set[str] = set()
        column = table.c[field.name]
        for start in range(0, len(raw_values), 200):
            statement = select(column).where(column.in_(raw_values[start : start + 200]))
            with store.engine.connect() as connection:
                found.update(
                    _duplicate_key(item)
                    for item in connection.execute(statement).scalars()
                )
        existing[field.name] = found
    return existing


def prepare_import(
    raw: bytes,
    file_format: ImportFormat,
    mapping: Mapping[str, str],
    entity: Entity,
    store: RecordStore,
    principal: RuntimePrincipal,
) -> dict[str, Any]:
    columns, source_rows = source_columns(raw, file_format)
    if not isinstance(mapping, Mapping) or not mapping:
        raise DataTransferError("Wybierz mapowanie co najmniej jednej kolumny.")
    if any(
        not isinstance(source, str) or not isinstance(target, str)
        for source, target in mapping.items()
    ):
        raise DataTransferError("Mapowanie kolumn jest nieprawidłowe.")
    if set(mapping) - set(columns):
        raise DataTransferError("Mapowanie zawiera kolumnę, której nie ma w pliku.")
    target_fields = {field.name: field for field in entity.fields}
    if len(set(mapping.values())) != len(mapping):
        raise DataTransferError("Dwie kolumny nie mogą być mapowane na to samo pole.")
    if any(target not in target_fields for target in mapping.values()):
        raise DataTransferError("Mapowanie wskazuje niedostępne pole encji.")

    converted_rows: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    row_numbers: list[int] = []
    invalid_row_numbers: set[int] = set()
    for index, source_row in enumerate(source_rows, start=2 if file_format == "csv" else 1):
        payload: dict[str, Any] = {}
        try:
            for source, target in mapping.items():
                value = source_row.get(source)
                field = target_fields[target]
                payload[target] = _csv_value(value, field) if file_format == "csv" else value
            validated = store.assert_relation_targets(entity.name, payload, principal)
        except (RecordValidationError, TypeError, ValueError, OverflowError) as error:
            invalid_row_numbers.add(index)
            if len(errors) < MAX_IMPORT_ERRORS:
                errors.append({"row": index, "message": str(error)[:300]})
            converted_rows.append({})
            row_numbers.append(index)
            continue
        converted_rows.append(validated)
        row_numbers.append(index)

    valid_for_unique = [row for row in converted_rows if row]
    existing = _existing_unique_values(store, entity, valid_for_unique) if valid_for_unique else {}
    seen: dict[str, set[str]] = {field.name: set() for field in entity.fields if field.unique}
    for row, row_number in zip(converted_rows, row_numbers, strict=True):
        if not row or row_number in invalid_row_numbers:
            continue
        duplicate = False
        for field_name, values in seen.items():
            value = row.get(field_name)
            if value is None:
                continue
            key = _duplicate_key(value)
            duplicate |= key in values or key in existing.get(field_name, set())
            values.add(key)
        if duplicate:
            invalid_row_numbers.add(row_number)
            if len(errors) < MAX_IMPORT_ERRORS:
                errors.append(
                    {
                        "row": row_number,
                        "message": "Wartość unikalna jest już używana lub powtórzona w pliku.",
                    }
                )
    invalid_rows = len(invalid_row_numbers)
    digest_payload = json.dumps(
        {"entity": entity.name, "format": file_format, "mapping": dict(mapping)},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    digest = hashlib.sha256(digest_payload + b"\0" + raw).hexdigest()
    sample = [
        {key: _json_value(value) for key, value in row.items()}
        for row in converted_rows[:10]
    ]
    return {
        "columns": columns,
        "total_rows": len(source_rows),
        "valid_rows": len(source_rows) - invalid_rows,
        "invalid_rows": invalid_rows,
        "errors": errors,
        "errors_truncated": invalid_rows > len(errors),
        "sample": sample,
        "digest": digest,
        "rows": converted_rows,
    }


def _json_value(value: Any) -> Any:
    if isinstance(value, date | datetime):
        return value.isoformat()
    if isinstance(value, Decimal):
        return format(value, "f")
    return value


def export_fields(entity: Entity) -> list[str]:
    return ["id", *(field.name for field in entity.fields)]


def export_rows(record_rows: list[dict[str, Any]], entity: Entity) -> list[dict[str, Any]]:
    return [
        {key: _json_value(record[key]) for key in export_fields(entity) if key in record}
        for record in record_rows
    ]


def export_json(records: Iterator[dict[str, Any]], entity: Entity) -> Iterator[bytes]:
    yield b"["
    first = True
    for record in records:
        if not first:
            yield b","
        yield json.dumps(
            {key: _json_value(record[key]) for key in export_fields(entity) if key in record},
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
        first = False
    yield b"]"


def _csv_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, date | datetime):
        return value.isoformat()
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, list | dict):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return str(value)


def spreadsheet_safe(value: str, *, enabled: bool = True) -> str:
    """Prefix formula-like CSV cells, including cells with leading controls/space."""
    if not enabled:
        return value
    probe = value.lstrip(" \t\r\n\v\f\x00\ufeff")
    if probe.startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def export_csv(records: Iterator[dict[str, Any]], entity: Entity) -> Iterator[bytes]:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\r\n")
    fields = {field.name: field for field in entity.fields}
    headers = export_fields(entity)
    writer.writerow(headers)
    yield buffer.getvalue().encode("utf-8")
    for record in records:
        buffer.seek(0)
        buffer.truncate(0)
        values = [
            spreadsheet_safe(
                _csv_text(record.get(key)),
                enabled=(
                    key in fields
                    and fields[key].type
                    in {
                        FieldType.TEXT,
                        FieldType.LONG_TEXT,
                        FieldType.EMAIL,
                        FieldType.PHONE,
                        FieldType.ENUM,
                    }
                ),
            )
            for key in headers
        ]
        writer.writerow(values)
        yield buffer.getvalue().encode("utf-8")
