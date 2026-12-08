"""Migracje formatu App Blueprint.

Gdy struktura dokumentu się zmienia, `FORMAT_VERSION` rośnie, a tu dochodzi
funkcja przenosząca dokument z wersji N do N+1. Dzięki temu stare Blueprinty
klientów zawsze da się otworzyć w nowym Builderze.

Działa na surowym słowniku (przed walidacją Pydantic), bo stary dokument
może nie pasować już do bieżącego modelu.
"""

from __future__ import annotations

import copy
from collections.abc import Callable
from typing import Any

from core.blueprint import FORMAT_VERSION

RawBlueprint = dict[str, Any]

# MIGRATIONS[n] przenosi dokument z wersji n do n+1.
# Przykład na przyszłość:
#   def _v1_to_v2(doc): doc["pages"] = doc.pop("screens", []); return doc
#   MIGRATIONS[1] = _v1_to_v2
MIGRATIONS: dict[int, Callable[[RawBlueprint], RawBlueprint]] = {}


class FormatMigrationError(ValueError):
    pass


def upgrade(document: RawBlueprint, target: int = FORMAT_VERSION) -> RawBlueprint:
    """Zwraca kopię dokumentu podniesioną do wersji `target`. Oryginał zostaje nietknięty."""
    doc = copy.deepcopy(document)
    version = doc.get("format_version", 1)
    if not isinstance(version, int) or version < 1:
        raise FormatMigrationError(f"Niepoprawna wersja formatu: {version!r}.")
    if version > target:
        raise FormatMigrationError(
            f"Blueprint ma wersję {version}, a ten silnik obsługuje najwyżej {target}. "
            "Zaktualizuj Business Studio."
        )
    while version < target:
        step = MIGRATIONS.get(version)
        if step is None:
            raise FormatMigrationError(f"Brak migracji z wersji {version} do {version + 1}.")
        doc = step(doc)
        version += 1
        doc["format_version"] = version
    return doc
