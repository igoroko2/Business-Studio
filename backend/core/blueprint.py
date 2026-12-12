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

import math
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

FORMAT_VERSION = 1

# Identyfikatory encji, pól i ról trafiają do nazw tabel i kolumn PostgreSQL
# (docs/adr/0002), dlatego są ograniczone do bezpiecznego zestawu znaków.
IDENTIFIER = r"^[a-z][a-z0-9_]{0,62}$"
PAGE_PATH = r"^/([a-z0-9][a-z0-9-]*(/[a-z0-9][a-z0-9-]*)*)?$"
PAGE_RESERVED_PATH_PREFIXES = ("/api", "/healthz", "/docs", "/redoc")

# Prefiks tabel pomocniczych Runtime (log workflow, harmonogram, migracje).
# Encja użytkownika z takim prefiksem zderzyłaby się z tymi tabelami.
RESERVED_ENTITY_PREFIX = "business_studio_"

# Kolumny dodawane automatycznie przez Runtime do każdej tabeli.
RESERVED_FIELD_NAMES = frozenset({"id", "created_at", "updated_at", "created_by"})
MODULE_ID = r"^[a-z][a-z0-9]*(?:[.-][a-z0-9]+)*$"
INTEGRATION_REFERENCE = r"^(?:[a-z][a-z0-9_]{0,62}|[a-z][a-z0-9]*(?:[.-][a-z0-9]+)*)$"
_MODULE_NUMERIC_IDENTIFIER = r"(?:0|[1-9][0-9]*)"
_MODULE_PRERELEASE_IDENTIFIER = r"(?:0|[1-9][0-9]*|[0-9A-Za-z-]*[A-Za-z-][0-9A-Za-z-]*)"
MODULE_VERSION = (
    rf"^{_MODULE_NUMERIC_IDENTIFIER}\.{_MODULE_NUMERIC_IDENTIFIER}\.{_MODULE_NUMERIC_IDENTIFIER}"
    rf"(?:-({_MODULE_PRERELEASE_IDENTIFIER}(?:\.{_MODULE_PRERELEASE_IDENTIFIER})*))?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$"
)
ModuleContributionId = Annotated[str, Field(pattern=IDENTIFIER, max_length=63)]
MODULE_CONFIG_SECRET_PARTS = (
    "secret",
    "password",
    "passwd",
    "token",
    "credential",
    "apikey",
    "privatekey",
)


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
    TAGS = "tags"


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
    indexed: bool = False
    default: str | int | float | bool | list[str] | None = None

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
    component_version: int = Field(default=1, ge=1)
    props: dict[str, Any] = Field(default_factory=dict)
    children: list[ViewNode] = Field(default_factory=list)
    responsive: ResponsiveSettings | None = None


class Page(StrictModel):
    id: str = Field(pattern=IDENTIFIER)
    title: str = Field(min_length=1, max_length=120)
    path: str = Field(pattern=PAGE_PATH)
    in_menu: bool = True
    menu_parent_id: str | None = Field(default=None, pattern=IDENTIFIER)
    menu_icon: (
        Literal["home", "users", "briefcase", "file", "chart", "calendar", "inventory", "settings"]
        | None
    ) = None
    root: ViewNode


class ApplicationTheme(StrictModel):
    """Safe, versioned presentation settings interpreted by the Runtime UI."""

    primary_color: str = Field(default="#4F46E5", pattern=r"^#[0-9A-Fa-f]{6}$")
    appearance: Literal["light", "dark", "system"] = "light"
    navigation: Literal["sidebar", "top"] = "sidebar"
    font_family: Literal["system", "serif", "monospace"] = "system"
    border_radius: Literal["compact", "comfortable", "rounded"] = "comfortable"
    logo_text: str = Field(default="", max_length=80)


class BlueprintModuleContributions(StrictModel):
    """Identifiers copied from one trusted manifest into this Blueprint."""

    entities: list[ModuleContributionId] = Field(default_factory=list, max_length=100)
    pages: list[ModuleContributionId] = Field(default_factory=list, max_length=100)
    roles: list[ModuleContributionId] = Field(default_factory=list, max_length=50)
    workflows: list[ModuleContributionId] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def identifiers_are_unique(self) -> BlueprintModuleContributions:
        for values in (self.entities, self.pages, self.roles, self.workflows):
            if len(values) != len(set(values)):
                raise ValueError("Spis wkładów modułu zawiera powtórzone identyfikatory.")
        return self


class BlueprintModule(StrictModel):
    """Immutable module pin stored in the Blueprint; Runtime does not load module code."""

    id: str = Field(pattern=MODULE_ID, max_length=128)
    version: str = Field(pattern=MODULE_VERSION, max_length=128)
    manifest_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    configuration: dict[str, str | int | float | bool | None] = Field(
        default_factory=dict, max_length=100
    )
    # Disabled contributions are hidden by Runtime, while entity tables/data remain intact.
    enabled: bool = True
    # None denotes a legacy pin whose ownership is unknown. Do not infer it from names.
    contributions: BlueprintModuleContributions | None = None

    @model_validator(mode="after")
    def reject_secret_configuration(self) -> BlueprintModule:
        for key in self.configuration:
            value = self.configuration[key]
            if len(key) > 128 or (isinstance(value, str) and len(value) > 10_000):
                raise ValueError("Konfiguracja modułu przekracza dozwolony rozmiar.")
            if type(value) is float and not math.isfinite(value):
                raise ValueError("Konfiguracja modułu musi zawierać skończone liczby.")
            normalized = "".join(character for character in key.lower() if character.isalnum())
            if any(part in normalized for part in MODULE_CONFIG_SECRET_PARTS):
                raise ValueError("Blueprint modułu nie może przechowywać sekretów ani tokenów.")
        return self


class ResponsiveLayout(StrictModel):
    """Optional bounded layout overrides for tablet/mobile breakpoints."""

    layout: Literal["block", "flex", "grid"] | None = None
    direction: Literal["row", "column"] | None = None
    columns: int | None = Field(default=None, ge=1, le=12)
    gap: int | None = Field(default=None, ge=0, le=64)
    padding: int | None = Field(default=None, ge=0, le=64)
    align: Literal["start", "center", "end", "stretch"] | None = None
    justify: Literal["start", "center", "end", "space_between"] | None = None
    width_percent: float | None = Field(default=None, ge=10, le=100)
    min_height: int | None = Field(default=None, ge=0, le=2000)


class ResponsiveSettings(StrictModel):
    tablet: ResponsiveLayout | None = None
    mobile: ResponsiveLayout | None = None


ViewNode.model_rebuild()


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


# ---------------------------------------------------------------- workflow


class WorkflowParameter(StrictModel):
    name: str = Field(pattern=IDENTIFIER)
    label: str = Field(min_length=1, max_length=120)
    type: Literal["text", "number", "boolean", "date"] = "text"
    required: bool = True


class WorkflowOutput(StrictModel):
    """Explicit, response-only value exposed by an administrator-run workflow."""

    name: str = Field(pattern=IDENTIFIER)
    label: str = Field(min_length=1, max_length=120)
    value_type: Literal["text", "number", "boolean", "date", "datetime", "records"] = "text"
    entity: str | None = Field(default=None, pattern=IDENTIFIER)
    fields: list[str] = Field(default_factory=list, max_length=20)


class WorkflowTrigger(StrictModel):
    event: Literal[
        "manual",
        "scheduled",
        "webhook",
        "record.created",
        "record.updated",
        "record.deleted",
        "report.completed",
    ]
    entity: str | None = Field(default=None, pattern=IDENTIFIER)
    webhook_id: str | None = Field(default=None, pattern=IDENTIFIER)
    # report.completed: the report component (ViewNode id) whose scheduled run finished.
    # 63 characters, the width of the durable job's entity column. Node ids are unique
    # only within a page, so page_id is required next to it.
    page_id: str | None = Field(default=None, pattern=IDENTIFIER)
    report_id: str | None = Field(default=None, min_length=1, max_length=63)
    interval_seconds: int | None = Field(default=None, ge=60, le=86_400)
    daily_time: str | None = Field(default=None, pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    timezone: str | None = Field(default=None, min_length=1, max_length=64)
    parameters: list[WorkflowParameter] = Field(default_factory=list, max_length=25)


class WorkflowValueReference(StrictModel):
    """Safe data reference; workflow values never contain executable expressions."""

    ref: str = Field(
        pattern=r"^(trigger\.(event|entity|record\.[a-z][a-z0-9_]*|params\.[a-z][a-z0-9_]*)|variables\.[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*)$"
    )


WorkflowValue = str | int | float | bool | None | WorkflowValueReference

# Values a completed scheduled report run passes to a report.completed workflow
# (trigger.params.*). They come from the stored snapshot, never from a new query.
REPORT_COMPLETED_PARAMETERS = (
    "report_title",
    "report_text",
    "run_id",
    "scheduled_for",
    "generated_at",
    # The approved address and its group, one job per recipient (allowlist, #242).
    "recipient",
    "recipient_group",
)


class WorkflowCondition(StrictModel):
    ref: str = Field(
        pattern=r"^(trigger\.(event|entity|record\.[a-z][a-z0-9_]*|params\.[a-z][a-z0-9_]*)|variables\.[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*)$"
    )
    operator: Literal["eq", "ne", "gt", "gte", "lt", "lte", "contains", "is_set"]
    value: WorkflowValue = None


class SetVariableStep(StrictModel):
    type: Literal["set_variable"]
    name: str = Field(pattern=IDENTIFIER)
    value: WorkflowValue


class CreateRecordStep(StrictModel):
    type: Literal["create_record"]
    entity: str = Field(pattern=IDENTIFIER)
    values: dict[str, WorkflowValue] = Field(min_length=1)


class UpdateRecordStep(StrictModel):
    type: Literal["update_record"]
    entity: str = Field(pattern=IDENTIFIER)
    record_id: WorkflowValue
    values: dict[str, WorkflowValue] = Field(min_length=1)


class DeleteRecordStep(StrictModel):
    type: Literal["delete_record"]
    entity: str = Field(pattern=IDENTIFIER)
    record_id: WorkflowValue


class WorkflowQueryFilter(StrictModel):
    field: str = Field(pattern=IDENTIFIER)
    operator: Literal["equals", "contains", "gt", "gte", "lt", "lte"]
    value: str | int | float | bool | WorkflowValueReference

    @model_validator(mode="after")
    def validate_value(self) -> WorkflowQueryFilter:
        if isinstance(self.value, str) and (not self.value.strip() or len(self.value) > 1000):
            raise ValueError("Wartość filtra musi zawierać od 1 do 1000 znaków.")
        if isinstance(self.value, float) and not math.isfinite(self.value):
            raise ValueError("Wartość filtra musi być skończona.")
        return self


class QueryRecordsStep(StrictModel):
    type: Literal["query_records"]
    entity: str = Field(pattern=IDENTIFIER)
    variable: str = Field(pattern=IDENTIFIER)
    limit: int = Field(default=100, ge=1, le=100)
    filters: list[WorkflowQueryFilter] = Field(default_factory=list, max_length=12)


class ForEachStep(StrictModel):
    type: Literal["for_each"]
    items: WorkflowValue
    item_variable: str = Field(pattern=IDENTIFIER)
    steps: list[WorkflowStep] = Field(min_length=1, max_length=50)


class TryCatchStep(StrictModel):
    type: Literal["try_catch"]
    error_variable: str = Field(default="error", pattern=IDENTIFIER)
    try_steps: list[WorkflowStep] = Field(min_length=1, max_length=50)
    catch_steps: list[WorkflowStep] = Field(default_factory=list, max_length=50)


class IntegrationCallStep(StrictModel):
    """Calls a host-registered integration action, never a URL from a Blueprint."""

    type: Literal["integration_call"]
    integration: str = Field(pattern=INTEGRATION_REFERENCE, max_length=128)
    action: str | None = Field(default=None, pattern=IDENTIFIER)
    integration_version: str | None = Field(default=None, pattern=MODULE_VERSION, max_length=128)
    integration_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    # Logical, portable alias. Runtime installations bind this alias to local secrets.
    connection_name: str | None = Field(default=None, min_length=1, max_length=120)
    payload: dict[str, WorkflowValue] = Field(default_factory=dict)
    result_variable: str | None = Field(default=None, pattern=IDENTIFIER)

    @model_validator(mode="after")
    def check_action_pin(self) -> IntegrationCallStep:
        pin_fields = (self.action, self.integration_version, self.integration_sha256)
        any_missing = any(value is None for value in pin_fields)
        any_pinned = any(value is not None for value in pin_fields)
        if any_missing and any_pinned:
            raise ValueError("Akcja integracji wymaga dokładnej wersji i SHA-256 manifestu.")
        if self.connection_name is not None and not self.connection_name.strip():
            raise ValueError("Nazwa połączenia integracji nie może być pusta.")
        return self


class BranchStep(StrictModel):
    type: Literal["branch"]
    condition: WorkflowCondition
    then_steps: list[WorkflowStep] = Field(default_factory=list, max_length=50)
    else_steps: list[WorkflowStep] = Field(default_factory=list, max_length=50)


WorkflowStep = Annotated[
    SetVariableStep
    | CreateRecordStep
    | UpdateRecordStep
    | DeleteRecordStep
    | QueryRecordsStep
    | ForEachStep
    | TryCatchStep
    | IntegrationCallStep
    | BranchStep,
    Field(discriminator="type"),
]
BranchStep.model_rebuild()
ForEachStep.model_rebuild()
TryCatchStep.model_rebuild()


class Workflow(StrictModel):
    id: str = Field(pattern=IDENTIFIER)
    name: str = Field(min_length=1, max_length=120)
    enabled: bool = True
    trigger: WorkflowTrigger
    run_as_role: str | None = Field(default=None, pattern=IDENTIFIER)
    condition: WorkflowCondition | None = None
    steps: list[WorkflowStep] = Field(min_length=1, max_length=100)
    outputs: list[WorkflowOutput] = Field(default_factory=list, max_length=25)


# ---------------------------------------------------------------- dokument


class Blueprint(StrictModel):
    format_version: int = Field(default=FORMAT_VERSION, ge=1)
    blueprint_version: int = Field(default=1, ge=1)
    app_version: str = Field(default="0.1.0", pattern=r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$")
    meta: BlueprintMeta
    entities: list[Entity] = Field(default_factory=list)
    pages: list[Page] = Field(default_factory=list)
    theme: ApplicationTheme = Field(default_factory=ApplicationTheme)
    roles: list[Role] = Field(default_factory=list)
    workflows: list[Workflow] = Field(default_factory=list, max_length=100)
    modules: list[BlueprintModule] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def modules_are_unique(self) -> Blueprint:
        module_ids = [module.id for module in self.modules]
        if len(module_ids) != len(set(module_ids)):
            raise ValueError("Blueprint nie może zawierać dwóch wersji tego samego modułu.")

        owned: dict[str, dict[str, str]] = {
            "entities": {},
            "pages": {},
            "roles": {},
            "workflows": {},
        }
        existing: dict[str, set[str]] = {
            "entities": {item.name for item in self.entities},
            "pages": {item.id for item in self.pages},
            "roles": {item.name for item in self.roles},
            "workflows": {item.id for item in self.workflows},
        }
        for module in self.modules:
            if module.contributions is None:
                continue
            for kind, identifiers in module.contributions.model_dump().items():
                for identifier in identifiers:
                    if identifier not in existing[kind]:
                        raise ValueError(
                            f"Moduł {module.id} wskazuje nieistniejący wkład {kind}: {identifier}."
                        )
                    previous_owner = owned[kind].get(identifier)
                    if previous_owner is not None:
                        raise ValueError(
                            f"Wkład {kind} {identifier} jest przypisany jednocześnie do "
                            f"modułów {previous_owner} i {module.id}."
                        )
                    owned[kind][identifier] = module.id
        return self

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
