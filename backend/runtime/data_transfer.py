"""Bounded CSV/JSON exchange for permission-scoped Runtime records."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import posixpath
import re
import zipfile
from collections.abc import Iterator, Mapping
from datetime import UTC, date, datetime, time
from decimal import Decimal
from tempfile import SpooledTemporaryFile
from typing import Any, Literal

from defusedxml import ElementTree as SafeET
from defusedxml.common import DefusedXmlException
from openpyxl import Workbook, load_workbook
from openpyxl.cell import WriteOnlyCell
from sqlalchemy import select

from core.blueprint import Entity, EntityField, FieldType
from runtime.permissions import RuntimePrincipal
from runtime.records import RecordStore, RecordValidationError

ImportFormat = Literal["csv", "json", "xlsx"]
MAX_IMPORT_ROWS = 500
MAX_IMPORT_ERRORS = 100
EXPORT_PAGE_SIZE = 500
MAX_EXPORT_ROWS = 10_000
MAX_IMPORT_COLUMNS = 100
MAX_XLSX_ARCHIVE_ENTRIES = 256
MAX_XLSX_UNCOMPRESSED_BYTES = 32 * 1024 * 1024
MAX_XLSX_ENTRY_BYTES = 16 * 1024 * 1024
MAX_XLSX_COMPRESSION_RATIO = 250
MAX_XLSX_SHARED_STRINGS = 50_000
MAX_XLSX_SHARED_TEXT = 4 * 1024 * 1024
XLSX_MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
XLSX_REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
XLSX_PACKAGE_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"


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


def _column_number(letters: str) -> int:
    result = 0
    for character in letters:
        result = result * 26 + ord(character) - ord("A") + 1
    return result


def _validate_xlsx_archive(raw: bytes) -> str:
    """Check package size, paths, relationships, and the first worksheet before loading it."""
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            items = archive.infolist()
            names = [item.filename for item in items]
            if len(items) > MAX_XLSX_ARCHIVE_ENTRIES or len(names) != len(set(names)):
                raise DataTransferError("Arkusz XLSX ma zbyt wiele lub powtórzone pliki.")

            total_uncompressed = 0
            for item in items:
                name = item.filename
                if (
                    name.startswith("/")
                    or "\\" in name
                    or ".." in name.split("/")
                    or item.flag_bits & 0x1
                ):
                    raise DataTransferError(
                        "Arkusz XLSX zawiera niedozwoloną ścieżkę lub szyfrowanie."
                    )
                if item.compress_type not in {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}:
                    raise DataTransferError("Arkusz XLSX używa nieobsługiwanej kompresji.")
                if item.file_size > MAX_XLSX_ENTRY_BYTES:
                    raise DataTransferError(
                        "Część arkusza XLSX przekracza limit rozpakowanego rozmiaru."
                    )
                part_limit = {
                    "[content_types].xml": 1024 * 1024,
                    "xl/workbook.xml": 1024 * 1024,
                    "xl/_rels/workbook.xml.rels": 1024 * 1024,
                    "xl/styles.xml": 2 * 1024 * 1024,
                    "xl/sharedstrings.xml": 8 * 1024 * 1024,
                }.get(name.lower())
                if part_limit is not None and item.file_size > part_limit:
                    raise DataTransferError("Metadane skoroszytu XLSX przekraczają limit rozmiaru.")
                total_uncompressed += item.file_size
                if total_uncompressed > MAX_XLSX_UNCOMPRESSED_BYTES:
                    raise DataTransferError("Rozpakowany arkusz XLSX przekracza limit 32 MiB.")
                if item.file_size > max(1, item.compress_size) * MAX_XLSX_COMPRESSION_RATIO:
                    raise DataTransferError("Arkusz XLSX ma podejrzany współczynnik kompresji.")
                lowered = name.lower()
                if (
                    "vbaproject.bin" in lowered
                    or "/externallinks/" in lowered
                    or "/embeddings/" in lowered
                ):
                    raise DataTransferError(
                        "Import XLSX nie obsługuje makr, łączy ani osadzonych plików."
                    )

            required_parts = {
                "[Content_Types].xml",
                "xl/workbook.xml",
                "xl/_rels/workbook.xml.rels",
            }
            if not required_parts.issubset(names):
                raise DataTransferError("Plik nie jest poprawnym skoroszytem XLSX.")

            workbook_root = SafeET.fromstring(archive.read("xl/workbook.xml"), forbid_dtd=True)
            sheets = workbook_root.findall(f".//{{{XLSX_MAIN_NS}}}sheet")
            if not sheets:
                raise DataTransferError("Skoroszyt XLSX nie zawiera arkusza.")
            relationship_id = sheets[0].get(f"{{{XLSX_REL_NS}}}id")
            if not relationship_id:
                raise DataTransferError("Nie można odczytać pierwszego arkusza XLSX.")

            relationships_root = SafeET.fromstring(
                archive.read("xl/_rels/workbook.xml.rels"), forbid_dtd=True
            )
            relationship = next(
                (
                    item
                    for item in relationships_root.findall(f"{{{XLSX_PACKAGE_REL_NS}}}Relationship")
                    if item.get("Id") == relationship_id
                ),
                None,
            )
            if relationship is None or not relationship.get("Type", "").endswith("/worksheet"):
                raise DataTransferError("Pierwsza pozycja skoroszytu nie jest arkuszem danych.")
            target = relationship.get("Target", "")
            sheet_path = (
                target.lstrip("/")
                if target.startswith("/")
                else posixpath.normpath(posixpath.join("xl", target))
            )
            if not sheet_path.startswith("xl/worksheets/") or sheet_path not in names:
                raise DataTransferError("Ścieżka pierwszego arkusza XLSX jest nieprawidłowa.")

            shared_strings = "xl/sharedStrings.xml"
            if shared_strings in names:
                if archive.getinfo(shared_strings).file_size > 8 * 1024 * 1024:
                    raise DataTransferError("Tabela tekstów XLSX przekracza limit rozmiaru.")
                shared_count = 0
                shared_text = 0
                with archive.open(shared_strings) as source:
                    for _event, element in SafeET.iterparse(
                        source, events=("end",), forbid_dtd=True
                    ):
                        if element.tag == f"{{{XLSX_MAIN_NS}}}si":
                            shared_count += 1
                            shared_text += sum(
                                len(child.text or "")
                                for child in element.iter()
                                if child.tag == f"{{{XLSX_MAIN_NS}}}t"
                            )
                            if (
                                shared_count > MAX_XLSX_SHARED_STRINGS
                                or shared_text > MAX_XLSX_SHARED_TEXT
                            ):
                                raise DataTransferError(
                                    "Tabela tekstów XLSX przekracza limity importu."
                                )
                            element.clear()

            cell_count = 0
            with archive.open(sheet_path) as source:
                for _event, element in SafeET.iterparse(
                    source, events=("end",), forbid_dtd=True
                ):
                    if element.tag == f"{{{XLSX_MAIN_NS}}}c":
                        cell_count += 1
                        reference = element.get("r", "")
                        match = re.fullmatch(r"([A-Z]+)([1-9][0-9]*)", reference)
                        if not match:
                            raise DataTransferError(
                                "Arkusz XLSX zawiera nieprawidłowy adres komórki."
                            )
                        column = _column_number(match.group(1))
                        row = int(match.group(2))
                        if column > MAX_IMPORT_COLUMNS or row > MAX_IMPORT_ROWS + 1:
                            raise DataTransferError(
                                "Import XLSX może zawierać najwyżej 100 kolumn i 500 rekordów."
                            )
                        if cell_count > MAX_IMPORT_COLUMNS * (MAX_IMPORT_ROWS + 1):
                            raise DataTransferError("Arkusz XLSX zawiera zbyt wiele komórek.")
                        if element.find(f"{{{XLSX_MAIN_NS}}}f") is not None:
                            raise DataTransferError(
                                "Import XLSX nie przyjmuje komórek z formułami."
                            )
                        element.clear()
                    elif element.tag == f"{{{XLSX_MAIN_NS}}}row":
                        row = element.get("r", "")
                        if not row.isdecimal() or int(row) > MAX_IMPORT_ROWS + 1:
                            raise DataTransferError("Arkusz XLSX przekracza limit liczby wierszy.")
                        element.clear()
            return sheet_path
    except DataTransferError:
        raise
    except (OSError, ValueError, KeyError, zipfile.BadZipFile, DefusedXmlException) as error:
        raise DataTransferError("Plik XLSX jest uszkodzony lub niebezpieczny.") from error


def _xlsx_source_columns(raw: bytes) -> tuple[list[str], list[dict[str, Any]]]:
    _validate_xlsx_archive(raw)
    try:
        from openpyxl.xml import DEFUSEDXML

        if not DEFUSEDXML:
            raise DataTransferError("Bezpieczny parser XML XLSX nie jest dostępny.")
        workbook = load_workbook(
            io.BytesIO(raw), read_only=True, data_only=False, keep_links=False
        )
        try:
            if not workbook.worksheets:
                raise DataTransferError("Skoroszyt XLSX nie zawiera arkusza.")
            worksheet = workbook.worksheets[0]
            worksheet.reset_dimensions()
            rows = worksheet.iter_rows(
                min_row=1,
                max_row=MAX_IMPORT_ROWS + 1,
                max_col=MAX_IMPORT_COLUMNS,
                values_only=False,
            )
            header_cells = next(rows, None)
            if header_cells is None:
                raise DataTransferError("Pierwszy arkusz XLSX jest pusty.")
            raw_headers = [cell.value for cell in header_cells]
            while raw_headers and raw_headers[-1] is None:
                raw_headers.pop()
            headers = [
                value.isoformat()
                if isinstance(value, date | datetime)
                else str(value).strip()
                if value is not None
                else ""
                for value in raw_headers
            ]
            if (
                not headers
                or any(not item for item in headers)
                or len(headers) != len(set(headers))
                or len(headers) > MAX_IMPORT_COLUMNS
            ):
                raise DataTransferError(
                    "Nagłówki pierwszego arkusza XLSX muszą być niepuste i unikalne."
                )

            source_rows: list[dict[str, Any]] = []
            for row in rows:
                values = [cell.value for cell in row[: len(headers)]]
                if any(cell.value is not None for cell in row[len(headers) :]):
                    raise DataTransferError("Arkusz XLSX zawiera dane poza kolumnami nagłówka.")
                if all(value is None for value in values):
                    continue
                source_rows.append(dict(zip(headers, values, strict=True)))
                if len(source_rows) > MAX_IMPORT_ROWS:
                    raise DataTransferError(
                        f"Import może zawierać najwyżej {MAX_IMPORT_ROWS} rekordów."
                    )
            if not source_rows:
                raise DataTransferError("Pierwszy arkusz XLSX nie zawiera rekordów.")
            return headers, source_rows
        finally:
            workbook.close()
    except DataTransferError:
        raise
    except Exception as error:  # noqa: BLE001 - malformed workbooks can raise parser-specific exceptions.
        raise DataTransferError("Nie można bezpiecznie odczytać pliku XLSX.") from error


def source_columns(raw: bytes, file_format: ImportFormat) -> tuple[list[str], list[dict[str, Any]]]:
    """Decode an import document and return its source columns and rows."""
    if file_format == "xlsx":
        return _xlsx_source_columns(raw)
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
            or len(columns) > MAX_IMPORT_COLUMNS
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
        if len(headers) > MAX_IMPORT_COLUMNS:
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


def _xlsx_value(value: Any, field: EntityField) -> Any:
    if value is None:
        return None
    if field.type in {FieldType.INTEGER, FieldType.RELATION}:
        if isinstance(value, float) and value.is_integer():
            return int(value)
        if isinstance(value, str):
            return _csv_value(value, field)
        return value
    if field.type is FieldType.BOOLEAN:
        return value if isinstance(value, bool) else _csv_value(str(value), field)
    if field.type is FieldType.TAGS and isinstance(value, str):
        return _csv_value(value, field)
    if field.type is FieldType.DATE and isinstance(value, datetime):
        if value.time() != time.min:
            return value
        return value.date()
    text_fields = {
        FieldType.TEXT,
        FieldType.LONG_TEXT,
        FieldType.EMAIL,
        FieldType.PHONE,
        FieldType.ENUM,
    }
    if field.type in text_fields and not isinstance(value, str):
        if isinstance(value, bool):
            return str(value).lower()
        if isinstance(value, float) and value.is_integer():
            return str(int(value))
        return str(value)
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
                if file_format == "csv":
                    payload[target] = _csv_value(value, field)
                elif file_format == "xlsx":
                    payload[target] = _xlsx_value(value, field)
                else:
                    payload[target] = value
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


def export_xlsx(records: Iterator[dict[str, Any]], entity: Entity) -> Iterator[bytes]:
    workbook = Workbook(write_only=True)
    worksheet = workbook.create_sheet(title="Dane")
    columns = export_fields(entity)
    worksheet.append(columns)
    for record in records:
        row: list[Any] = []
        for key in columns:
            value = record.get(key)
            if isinstance(value, datetime) and value.tzinfo is not None:
                value = value.astimezone(UTC).replace(tzinfo=None)
            if isinstance(value, list | dict):
                value = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
            if isinstance(value, str):
                cell = WriteOnlyCell(worksheet, value=value)
                # Keep formula-like data as a string cell; never serialize it as a formula.
                cell.data_type = "s"
                row.append(cell)
            else:
                row.append(value)
        worksheet.append(row)

    temporary = SpooledTemporaryFile(max_size=1024 * 1024, mode="w+b")
    try:
        workbook.save(temporary)
        temporary.seek(0)
        while chunk := temporary.read(64 * 1024):
            yield chunk
    finally:
        workbook.close()
        temporary.close()


def export_grouped_xlsx(
    groups: Iterator[Mapping[str, Any]] | list[Mapping[str, Any]],
    *,
    group_label: str,
    aggregate_label: str,
    series_label: str | None = None,
    total_value: int | float | str | None = None,
    include_total: bool = False,
    title: str | None = None,
    generated_at: str | None = None,
) -> Iterator[bytes]:
    """Export bounded aggregate rows, preserving decimal text and safe string cells."""
    workbook = Workbook(write_only=True)
    worksheet = workbook.create_sheet(title="Raport")

    if title is not None:
        title_cell = WriteOnlyCell(worksheet, value=title)
        title_cell.data_type = "s"
        worksheet.append([title_cell])
    if generated_at is not None:
        label_cell = WriteOnlyCell(worksheet, value="Wygenerowano")
        label_cell.data_type = "s"
        generated_at_cell = WriteOnlyCell(worksheet, value=generated_at)
        generated_at_cell.data_type = "s"
        worksheet.append([label_cell, generated_at_cell])

    headers = [group_label, *([series_label] if series_label else []), aggregate_label]
    header_cells = []
    for label in headers:
        cell = WriteOnlyCell(worksheet, value=label)
        cell.data_type = "s"
        header_cells.append(cell)
    worksheet.append(header_cells)

    for group in groups:
        group_cell = WriteOnlyCell(worksheet, value=str(group.get("key", "")))
        group_cell.data_type = "s"
        series_cell = None
        if series_label:
            series_cell = WriteOnlyCell(worksheet, value=str(group.get("series_key", "—")))
            series_cell.data_type = "s"
        value = group.get("value")
        if isinstance(value, str):
            value_cell = WriteOnlyCell(worksheet, value=value)
            # Decimal aggregates arrive as strings so spreadsheet precision is preserved.
            value_cell.data_type = "s"
        elif isinstance(value, int | float) and not isinstance(value, bool):
            if isinstance(value, int) and len(str(abs(value))) > 15:
                value_cell = WriteOnlyCell(worksheet, value=str(value))
                value_cell.data_type = "s"
            else:
                value_cell = value
        elif value is None:
            value_cell = None
        else:
            value_cell = WriteOnlyCell(worksheet, value=str(value))
            value_cell.data_type = "s"
        worksheet.append([group_cell, *([series_cell] if series_label else []), value_cell])

    if include_total:
        total_group = WriteOnlyCell(worksheet, value="Ogółem")
        total_group.data_type = "s"
        total_series = WriteOnlyCell(worksheet, value="") if series_label else None
        if total_series is not None:
            total_series.data_type = "s"
        if isinstance(total_value, str):
            total_cell = WriteOnlyCell(worksheet, value=total_value)
            total_cell.data_type = "s"
        elif isinstance(total_value, int | float) and not isinstance(total_value, bool):
            if isinstance(total_value, int) and len(str(abs(total_value))) > 15:
                total_cell = WriteOnlyCell(worksheet, value=str(total_value))
                total_cell.data_type = "s"
            else:
                total_cell = total_value
        elif total_value is None:
            total_cell = None
        else:
            total_cell = WriteOnlyCell(worksheet, value=str(total_value))
            total_cell.data_type = "s"
        worksheet.append([total_group, *([total_series] if series_label else []), total_cell])

    temporary = SpooledTemporaryFile(max_size=1024 * 1024, mode="w+b")
    try:
        workbook.save(temporary)
        temporary.seek(0)
        while chunk := temporary.read(64 * 1024):
            yield chunk
    finally:
        workbook.close()
        temporary.close()
