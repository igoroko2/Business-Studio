"""App Blueprint v1 — model formatu.

Blueprint to jedyne źródło prawdy o aplikacji klienta (docs/adr/0001).
Ten moduł opisuje *kształt* dokumentu (typy, wymagane pola, zakresy).
Sprawdzanie powiązań między częściami (np. czy encja z relacji istnieje)
robi `core.validation`.

Zgodność wsteczna: nowe, opcjonalne pola można dodawać bez zmiany
`FORMAT_VERSION`. Zmiana znaczenia lub usunięcie pola wymaga nowej wersji
formatu i migracji w `core.format_migrations`.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

FORMAT_VERSION = 1

# Identyfikatory encji, pól i ról trafiają do nazw tabel i kolumn PostgreSQL
# (docs/adr/0002), dlatego są ograniczone do bezpiecznego zestawu znaków.
IDENTIFIER = r"^[a-z][a-z0-9_]{0,62}$"
PAGE_PATH = r"^/([a-z0-9][a-z0-9-]*(/[a-z0-9][a-z0-9-]*)*)?$"

# Kolumny dodawane automatycznie przez Runtime do każdej tabeli.
RESERVED_FIELD_NAMES = frozenset({"id", "created_at", "updated_at", "created_by"})


class StrictModel(BaseModel):
    """Baza dla wszystkich części Blueprintu: nieznane klucze to błąd."""

    model_config = ConfigDict(extra="forbid")


class BlueprintMeta(StrictModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=1000)


# ---------------------------------------------------------------- model danych


class FieldType(StrEnum):
    TEXT = "text"
    LONG_TEXT = "long_text"
    INTEGER = "integer"
    DECIMAL = "decimal"
    BOOLEAN = "boolean"
    DATE = "date"
    DATETIME = "datetime"
    EMAIL = "email"
    PHONE = "phone"
    ENUM = "enum"
    RELATION = "relation"


class OnDelete(StrEnum):
    """Co się dzieje z rekordem, gdy usunięto rekord, na który wskazuje relacja."""

    RESTRICT = "restrict"
    SET_NULL = "set_null"
    CASCADE = "cascade"


class EntityField(StrictModel):
    name: str = Field(pattern=IDENTIFIER)
    label: str = Field(min_length=1, max_length=120)
    type: FieldType
    required: bool = False
    unique: bool = False
    default: str | int | float | bool | None = None

    # walidacje zależne od typu
    max_length: int | None = Field(default=None, ge=1, le=10_000)
    min: float | None = None
    max: float | None = None
    pattern: str | None = Field(default=None, max_length=500)
    options: list[str] | None = None  # tylko enum

    # relacja wiele-do-jednego (klucz obcy)
    target: str | None = Field(default=None, pattern=IDENTIFIER)
    on_delete: OnDelete = OnDelete.RESTRICT


class Entity(StrictModel):
    name: str = Field(pattern=IDENTIFIER)
    label: str = Field(min_length=1, max_length=120)
    label_plural: str = Field(default="", max_length=120)
    # pole pokazywane jako nazwa rekordu (np. w listach wyboru relacji)
    display_field: str | None = Field(default=None, pattern=IDENTIFIER)
    fields: list[EntityField] = Field(min_length=1)


# ---------------------------------------------------------------- widoki


class ViewNode(StrictModel):
    """Węzeł drzewa widoku: komponent z katalogu, jego właściwości i dzieci."""

    id: str = Field(min_length=1, max_length=64)
    type: str = Field(min_length=1, max_length=64)
    props: dict[str, Any] = Field(default_factory=dict)
    children: list[ViewNode] = Field(default_factory=list)


class Page(StrictModel):
    id: str = Field(pattern=IDENTIFIER)
    title: str = Field(min_length=1, max_length=120)
    path: str = Field(pattern=PAGE_PATH)
    in_menu: bool = True
    root: ViewNode


# ---------------------------------------------------------------- uprawnienia


class Action(StrEnum):
    READ = "read"
    CREATE = "create"
    UPDATE = "update"
    DELETE = "delete"


class Scope(StrEnum):
    """Zakres danych (wzorzec ze smart_home_registry: własność rekordu)."""

    ALL = "all"
    OWN = "own"  # tylko rekordy utworzone przez użytkownika (created_by)


class Permission(StrictModel):
    entity: str = Field(pattern=IDENTIFIER)
    actions: list[Action] = Field(min_length=1)
    scope: Scope = Scope.ALL


class Role(StrictModel):
    name: str = Field(pattern=IDENTIFIER)
    label: str = Field(min_length=1, max_length=120)
    # administrator ma pełny dostęp niezależnie od listy uprawnień
    admin: bool = False
    permissions: list[Permission] = Field(default_factory=list)
    # widoczność stron jest oddzielona od uprawnień: ukrycie strony nie zabezpiecza danych
    pages: list[str] | None = None  # None = wszystkie strony


# ---------------------------------------------------------------- dokument


class Blueprint(StrictModel):
    format_version: int = Field(default=FORMAT_VERSION, ge=1)
    meta: BlueprintMeta
    entities: list[Entity] = Field(default_factory=list)
    pages: list[Page] = Field(default_factory=list)
    roles: list[Role] = Field(default_factory=list)

    def is_supported(self) -> bool:
        """Czy ta wersja formatu jest obsługiwana przez bieżący silnik."""
        return self.format_version == FORMAT_VERSION

    def entity(self, name: str) -> Entity | None:
        return next((e for e in self.entities if e.name == name), None)


def blueprint_json_schema() -> dict[str, Any]:
    """JSON Schema formatu — dla Buildera, edytorów i zewnętrznych narzędzi."""
    schema = Blueprint.model_json_schema()
    schema["$id"] = f"https://business-studio/blueprint/v{FORMAT_VERSION}.schema.json"
    schema["title"] = f"App Blueprint v{FORMAT_VERSION}"
    return schema
