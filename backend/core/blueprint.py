"""Model App Blueprint — podstawy.

Blueprint to jedyne źródło prawdy o aplikacji klienta (patrz docs/adr/0001).
Na etapie 1 definiujemy tylko szkielet: wersję formatu i metadane.
Pełny model danych, widoki i workflow dochodzą w etapie 2.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

# Wersja formatu Blueprintu. Rośnie, gdy zmienia się struktura dokumentu.
# Migracje między wersjami formatu dojdą w etapie 2.
FORMAT_VERSION = 1


class BlueprintMeta(BaseModel):
    """Metadane aplikacji opisanej Blueprintem."""

    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=1000)


class Blueprint(BaseModel):
    """App Blueprint — szkielet.

    Na etapie 1 zawiera tylko wersję formatu i metadane.
    Kolejne etapy dodadzą: model danych (encje, pola, relacje),
    widoki (strony złożone z komponentów) oraz workflow.
    """

    format_version: int = Field(default=FORMAT_VERSION)
    meta: BlueprintMeta

    def is_supported(self) -> bool:
        """Czy ta wersja formatu jest obsługiwana przez bieżący silnik."""
        return self.format_version == FORMAT_VERSION
