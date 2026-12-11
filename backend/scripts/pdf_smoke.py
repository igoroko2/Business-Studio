"""Render a report PDF inside a built image (CI smoke for AMD64 and ARM64).

Usage inside a Business Studio image (WORKDIR /app, PYTHONPATH=/app/backend)::

    python backend/scripts/pdf_smoke.py

Checks that ReportLab and its native dependency (Pillow) import on this platform, that
the bundled font is present and embedded, and that the result is a bounded PDF. Uses
synthetic data only and no network.
"""

from __future__ import annotations

import platform
import sys


def main() -> int:
    import PIL
    import reportlab

    from runtime.report_pdf import FONT_PATH, render_grouped_pdf

    content = render_grouped_pdf(
        [{"key": f"Zażółć gęślą jaźń {index}", "value": f"{index}.50"} for index in range(100)],
        group_label="Grupa",
        aggregate_label="Suma",
        total_value="4995.00",
        include_total=True,
        title="Smoke PDF — Łódź",
        generated_at="2026-01-01T00:00:00+00:00",
    )
    assert FONT_PATH.is_file(), FONT_PATH
    assert content.startswith(b"%PDF-") and content.rstrip().endswith(b"%%EOF")
    assert b"/FontFile2" in content, "TrueType font is not embedded"
    pages = content.count(b"/Type /Page") - content.count(b"/Type /Pages")
    assert pages >= 2, f"expected a multi-page document, got {pages}"
    assert len(content) < 1_000_000, len(content)
    print(
        "pdf smoke OK",
        platform.machine(),
        sys.version.split()[0],
        "reportlab",
        reportlab.Version,
        "pillow",
        PIL.__version__,
        "bytes",
        len(content),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
