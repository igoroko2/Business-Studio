"""Server-side PDF for grouped reports and report schedule snapshots (Stage 11).

The document is drawn with ReportLab's low-level canvas only: every value is placed
as plain text with ``drawString``. No markup parser (Paragraph, HTML, XML) is used,
so report data can never inject formatting, links, scripts or external resources.

Input is bounded before rendering (row count, cell and label lengths, page count),
the font is a bundled, unmodified DejaVu Sans (Polish and other Latin, Greek and
Cyrillic glyphs), and output is built in memory with a hard size ceiling. The PDF
is generated offline; no external service or network access is involved.
"""

from __future__ import annotations

import threading
import unicodedata
from collections.abc import Iterable, Mapping
from io import BytesIO
from pathlib import Path
from typing import Any

from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

FONT_NAME = "BusinessStudioDejaVuSans"
FONT_PATH = Path(__file__).resolve().parent / "fonts" / "DejaVuSans.ttf"
MAX_PDF_ROWS = 1_000
MAX_PDF_PAGES = 50
MAX_PDF_BYTES = 5 * 1024 * 1024
MAX_PDF_LABEL_CHARS = 200
MAX_PDF_CELL_CHARS = 1_000
MARGIN = 40.0
ROW_HEIGHT = 16.0
BODY_SIZE = 9.0
TITLE_SIZE = 14.0
ELLIPSIS = "…"

_font_lock = threading.Lock()
_font_registered = False


class ReportPdfError(ValueError):
    """The report cannot be rendered within the PDF bounds."""


def _ensure_font() -> None:
    global _font_registered
    with _font_lock:
        if not _font_registered:
            pdfmetrics.registerFont(TTFont(FONT_NAME, str(FONT_PATH)))
            _font_registered = True


def _plain(value: object, limit: int) -> str:
    """Flatten a value to one printable line of bounded length."""
    if value is None:
        text = ""
    elif isinstance(value, bool):
        text = "Tak" if value else "Nie"
    else:
        text = str(value)
    if len(text) > limit:
        text = text[:limit]
    return "".join(
        " " if unicodedata.category(char) in {"Cc", "Cf", "Zl", "Zp"} else char
        for char in text
    )


def _fit(text: str, width: float, size: float) -> str:
    if pdfmetrics.stringWidth(text, FONT_NAME, size) <= width:
        return text
    low, high = 0, len(text)
    while low < high:
        middle = (low + high + 1) // 2
        candidate = text[:middle] + ELLIPSIS
        if pdfmetrics.stringWidth(candidate, FONT_NAME, size) <= width:
            low = middle
        else:
            high = middle - 1
    return text[:low] + ELLIPSIS


def render_grouped_pdf(
    groups: Iterable[Mapping[str, Any]],
    *,
    group_label: str,
    aggregate_label: str,
    series_label: str | None = None,
    total_value: object = None,
    include_total: bool = False,
    title: str | None = None,
    generated_at: str | None = None,
) -> bytes:
    """Render a bounded grouped-aggregate table as a self-contained PDF."""
    rows: list[list[str]] = []
    for index, group in enumerate(groups):
        if index >= MAX_PDF_ROWS:
            raise ReportPdfError("Raport ma zbyt wiele wierszy do eksportu PDF.")
        rows.append(
            [
                _plain(group.get("key", ""), MAX_PDF_CELL_CHARS),
                *(
                    [_plain(group.get("series_key", "—"), MAX_PDF_CELL_CHARS)]
                    if series_label
                    else []
                ),
                _plain(group.get("value"), MAX_PDF_CELL_CHARS),
            ]
        )
    headers = [
        _plain(group_label, MAX_PDF_LABEL_CHARS),
        *([_plain(series_label, MAX_PDF_LABEL_CHARS)] if series_label else []),
        _plain(aggregate_label, MAX_PDF_LABEL_CHARS),
    ]
    total_row = (
        ["Ogółem", *([""] if series_label else []), _plain(total_value, MAX_PDF_CELL_CHARS)]
        if include_total
        else None
    )

    _ensure_font()
    buffer = BytesIO()
    # invariant=1 drops creation timestamps and random IDs: identical input, identical file.
    canvas = Canvas(buffer, pagesize=A4, invariant=1, pageCompression=1)
    canvas.setAuthor("Business Studio")
    canvas.setCreator("Business Studio")
    canvas.setTitle(_plain(title or "Raport", MAX_PDF_LABEL_CHARS))
    width, height = A4
    usable = width - 2 * MARGIN
    value_width = usable * 0.25
    if series_label:
        column_widths = [usable * 0.45, usable * 0.30, value_width]
    else:
        column_widths = [usable * 0.75, value_width]
    pages = 1

    def draw_row(cells: list[str], y: float, *, bold_rule: bool = False) -> None:
        x = MARGIN
        for column, (cell, column_width) in enumerate(zip(cells, column_widths, strict=True)):
            text = _fit(cell, column_width - 6, BODY_SIZE)
            if column == len(cells) - 1:
                canvas.drawRightString(x + column_width - 3, y, text)
            else:
                canvas.drawString(x + 3, y, text)
            x += column_width
        canvas.setLineWidth(0.8 if bold_rule else 0.3)
        canvas.line(MARGIN, y - 4, width - MARGIN, y - 4)

    def start_page() -> float:
        y = height - MARGIN
        if pages == 1:
            canvas.setFont(FONT_NAME, TITLE_SIZE)
            heading = _fit(_plain(title or "Raport", MAX_PDF_LABEL_CHARS), usable, TITLE_SIZE)
            canvas.drawString(MARGIN, y - TITLE_SIZE, heading)
            y -= TITLE_SIZE + 10
            if generated_at:
                canvas.setFont(FONT_NAME, BODY_SIZE)
                canvas.drawString(
                    MARGIN, y - BODY_SIZE, f"Wygenerowano: {_plain(generated_at, 64)}"
                )
                y -= BODY_SIZE + 8
            y -= 6
        canvas.setFont(FONT_NAME, BODY_SIZE)
        y -= ROW_HEIGHT
        draw_row(headers, y, bold_rule=True)
        return y

    def footer() -> None:
        canvas.setFont(FONT_NAME, 8)
        canvas.drawRightString(width - MARGIN, MARGIN / 2, f"Strona {pages}")

    y = start_page()
    for cells in [*rows, *([total_row] if total_row is not None else [])]:
        if y - ROW_HEIGHT < MARGIN:
            footer()
            canvas.showPage()
            pages += 1
            if pages > MAX_PDF_PAGES:
                raise ReportPdfError("Raport przekracza limit stron eksportu PDF.")
            y = start_page()
        y -= ROW_HEIGHT
        draw_row(cells, y, bold_rule=cells is total_row)
    footer()
    canvas.save()
    content = buffer.getvalue()
    if len(content) > MAX_PDF_BYTES:
        raise ReportPdfError("Plik PDF przekracza limit rozmiaru.")
    return content
