"""Wczytywanie App Blueprint: JSON → migracja formatu → model → walidacja."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from core.blueprint import Blueprint
from core.format_migrations import FormatMigrationError, upgrade
from core.validation import Problem, is_publishable, validate


@dataclass
class LoadResult:
    blueprint: Blueprint | None
    problems: list[Problem] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.blueprint is not None and is_publishable(self.problems)


def _pydantic_problems(exc: ValidationError) -> list[Problem]:
    return [
        Problem(
            "error",
            ".".join(str(part) for part in err["loc"]) or "(dokument)",
            err["msg"],
        )
        for err in exc.errors()
    ]


def load_document(
    document: dict[str, Any], *, allow_legacy_runtime_patterns: bool = False
) -> LoadResult:
    """Pełna ścieżka wczytania.

    ``allow_legacy_runtime_patterns`` jest wyłącznie dla niezmiennych wydań Runtime:
    starsze niejednoznaczne wzorce są wtedy ostrzeżeniem, bo ich wykonanie ma timeout.
    Builder, import i publikacja używają wartości domyślnej i nadal je odrzucają.
    """
    try:
        upgraded = upgrade(document)
    except FormatMigrationError as exc:
        return LoadResult(None, [Problem("error", "format_version", str(exc))])

    try:
        blueprint = Blueprint.model_validate(upgraded)
    except ValidationError as exc:
        return LoadResult(None, _pydantic_problems(exc))

    return LoadResult(
        blueprint,
        validate(blueprint, allow_legacy_runtime_patterns=allow_legacy_runtime_patterns),
    )


def load_file(path: Path) -> LoadResult:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return LoadResult(None, [Problem("error", "(plik)", f"Niepoprawny JSON: {exc}")])
    if not isinstance(document, dict):
        return LoadResult(None, [Problem("error", "(plik)", "Blueprint musi być obiektem JSON.")])
    return load_document(document)
