"""Declarative Business Studio module manifests and dependency resolution.

Manifests describe Blueprint contributions. This module never imports Python code,
executes scripts, downloads packages, or runs SQL from a module.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Iterable, Mapping
from datetime import date
from functools import cmp_to_key
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, model_validator

from core.blueprint import (
    Action,
    Blueprint,
    BlueprintMeta,
    BlueprintModuleContributions,
    Entity,
    Page,
    Role,
    StrictModel,
    Workflow,
)
from core.components import load_catalog
from core.validation import errors, validate

MODULE_ID = r"^[a-z][a-z0-9]*(?:[.-][a-z0-9]+)*$"
IDENTIFIER = r"^[a-z][a-z0-9_]{0,62}$"
_NUMERIC_IDENTIFIER = r"(?:0|[1-9][0-9]*)"
_PRERELEASE_IDENTIFIER = r"(?:0|[1-9][0-9]*|[0-9A-Za-z-]*[A-Za-z-][0-9A-Za-z-]*)"
SEMVER = (
    rf"^{_NUMERIC_IDENTIFIER}\.{_NUMERIC_IDENTIFIER}\.{_NUMERIC_IDENTIFIER}"
    rf"(?:-({_PRERELEASE_IDENTIFIER}(?:\.{_PRERELEASE_IDENTIFIER})*))?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$"
)
SemVer = Annotated[str, Field(pattern=SEMVER, max_length=128)]
MAX_MANIFESTS = 256
MAX_MANIFEST_BYTES = 1_048_576
SENSITIVE_CONFIG_PARTS = (
    "secret",
    "password",
    "passwd",
    "token",
    "credential",
    "apikey",
    "privatekey",
)

ConfigValue = str | int | float | bool | None
ConfigOption = Annotated[str, Field(min_length=1, max_length=120)]


class ModuleDependency(StrictModel):
    """An exact immutable dependency pin; version ranges are deliberately unsupported."""

    id: str = Field(pattern=MODULE_ID, max_length=128)
    version: SemVer


class RuntimeCompatibility(StrictModel):
    min_version: SemVer
    max_version: SemVer | None = None

    @model_validator(mode="after")
    def check_range(self) -> RuntimeCompatibility:
        if self.max_version and _compare_versions(self.max_version, self.min_version) < 0:
            raise ValueError("max_version nie może być niższa od min_version.")
        return self


class ModuleConfigField(StrictModel):
    """A non-secret scalar configuration field that can later be edited in Builder."""

    type: Literal["text", "integer", "decimal", "boolean", "enum", "date"]
    label: str = Field(min_length=1, max_length=120)
    required: bool = False
    default: ConfigValue = None
    options: list[ConfigOption] = Field(default_factory=list, max_length=100)
    min: float | None = None
    max: float | None = None
    max_length: int | None = Field(default=None, ge=1, le=10_000)

    @model_validator(mode="after")
    def check_definition(self) -> ModuleConfigField:
        if self.type == "enum":
            if not self.options or any(not option for option in self.options):
                raise ValueError("Pole enum musi mieć niepuste opcje.")
            if len(set(self.options)) != len(self.options):
                raise ValueError("Opcje pola enum muszą być unikalne.")
        elif self.options:
            raise ValueError("Opcje są dostępne tylko dla pola enum.")
        if self.type not in {"integer", "decimal"} and (
            self.min is not None or self.max is not None
        ):
            raise ValueError("Zakres min/max jest dostępny tylko dla pól liczbowych.")
        if self.type == "integer" and any(
            value is not None and not value.is_integer() for value in (self.min, self.max)
        ):
            raise ValueError("Zakres pola integer musi używać liczb całkowitych.")
        if self.type != "text" and self.max_length is not None:
            raise ValueError("max_length jest dostępne tylko dla pola text.")
        for value in (self.min, self.max):
            if value is not None and not math.isfinite(value):
                raise ValueError("min i max muszą być liczbami skończonymi.")
        if self.min is not None and self.max is not None and self.min > self.max:
            raise ValueError("min nie może być większe od max.")
        if self.default is not None:
            _validate_config_value("default", self, self.default)
        return self


ConfigName = Annotated[str, Field(pattern=IDENTIFIER)]


class ModuleConfigBinding(StrictModel):
    """A closed, declarative mapping from one setting to one exported component prop."""

    page_id: str = Field(pattern=IDENTIFIER)
    component_id: str = Field(min_length=1, max_length=64)
    prop: str = Field(pattern=IDENTIFIER)


def _find_nodes(root: object, component_id: str) -> list[dict[str, object]]:
    if not isinstance(root, dict):
        return []
    found = [root] if root.get("id") == component_id else []
    children = root.get("children", [])
    if isinstance(children, list):
        for child in children:
            found.extend(_find_nodes(child, component_id))
    return found


class ModuleApiResource(StrictModel):
    """A CRUD resource exposed by an exported entity through the Runtime API."""

    entity: str = Field(pattern=IDENTIFIER)
    actions: list[Action] = Field(min_length=1, max_length=4)

    @model_validator(mode="after")
    def check_actions(self) -> ModuleApiResource:
        if len(set(self.actions)) != len(self.actions):
            raise ValueError("Akcje zasobu API nie mogą się powtarzać.")
        return self


class ModuleExports(StrictModel):
    """Blueprint data understood by the existing Builder and Runtime interpreters."""

    entities: list[Entity] = Field(default_factory=list, max_length=100)
    pages: list[Page] = Field(default_factory=list, max_length=100)
    roles: list[Role] = Field(default_factory=list, max_length=50)
    workflows: list[Workflow] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def check_unique_ids(self) -> ModuleExports:
        for label, names in (
            ("encje", [item.name for item in self.entities]),
            ("strony", [item.id for item in self.pages]),
            ("role", [item.name for item in self.roles]),
            ("workflow", [item.id for item in self.workflows]),
        ):
            if len(names) != len(set(names)):
                raise ValueError(f"Eksport modułu zawiera powtórzone identyfikatory: {label}.")
        return self


class ModuleManifest(StrictModel):
    """Versioned declarative module manifest. No user-provided executable entrypoint."""

    manifest_version: Literal[1] = 1
    id: str = Field(pattern=MODULE_ID, max_length=128)
    version: SemVer
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2000)
    category: str = Field(pattern=r"^[a-z][a-z0-9-]{0,62}$")
    icon: str = Field(default="box", pattern=r"^[a-z][a-z0-9-]{0,31}$")
    compatibility: RuntimeCompatibility
    dependencies: list[ModuleDependency] = Field(default_factory=list, max_length=50)
    configuration: dict[ConfigName, ModuleConfigField] = Field(default_factory=dict, max_length=100)
    configuration_bindings: dict[ConfigName, ModuleConfigBinding] = Field(
        default_factory=dict, max_length=100
    )
    api_resources: list[ModuleApiResource] = Field(default_factory=list, max_length=100)
    required_capabilities: list[str] = Field(default_factory=list, max_length=50)
    exports: ModuleExports = Field(default_factory=ModuleExports)

    @model_validator(mode="after")
    def check_manifest(self) -> ModuleManifest:
        dependency_ids = [dependency.id for dependency in self.dependencies]
        if self.id in dependency_ids:
            raise ValueError("Moduł nie może zależeć od samego siebie.")
        if len(dependency_ids) != len(set(dependency_ids)):
            raise ValueError("Każdy moduł może występować na liście zależności tylko raz.")
        if len(self.required_capabilities) != len(set(self.required_capabilities)):
            raise ValueError("Wymagane capabilities nie mogą się powtarzać.")
        if any(
            not re.fullmatch(IDENTIFIER, capability)
            for capability in self.required_capabilities
        ):
            raise ValueError("Niepoprawny identyfikator wymaganej możliwości Runtime.")
        for key in self.configuration:
            normalized = re.sub(r"[^a-z0-9]", "", key.lower())
            if any(part in normalized for part in SENSITIVE_CONFIG_PARTS):
                raise ValueError("Manifest nie może deklarować pól na sekrety ani poświadczenia.")
        if not set(self.configuration_bindings) <= set(self.configuration):
            raise ValueError("Powiązanie wskazuje nieznane pole konfiguracji modułu.")
        targets: set[tuple[str, str, str]] = set()
        component_catalog = load_catalog()
        for config_name, binding in self.configuration_bindings.items():
            target = (binding.page_id, binding.component_id, binding.prop)
            if target in targets:
                raise ValueError("Dwa pola konfiguracji nie mogą nadpisywać tej samej właściwości.")
            targets.add(target)
            config_field = self.configuration[config_name]
            page = next((item for item in self.exports.pages if item.id == binding.page_id), None)
            if page is None:
                raise ValueError(
                    f"Powiązanie konfiguracji {config_name!r} wskazuje nieeksportowaną stronę."
                )
            component_matches = _find_nodes(
                page.root.model_dump(mode="json"), binding.component_id
            )
            if len(component_matches) != 1:
                raise ValueError(
                    f"Powiązanie konfiguracji {config_name!r} musi wskazywać "
                    "jeden komponent strony."
                )
            component = component_catalog.get(str(component_matches[0].get("type", "")))
            prop_definition = component.props.get(binding.prop) if component else None
            if prop_definition is None:
                raise ValueError(
                    f"Powiązanie konfiguracji {config_name!r} wskazuje nieznaną właściwość."
                )
            if prop_definition.group not in {"Ogólne", "Wygląd", "Układ"}:
                raise ValueError(
                    f"Powiązanie konfiguracji {config_name!r} może zmieniać tylko właściwości "
                    "ogólne, wyglądu lub układu."
                )
            expected_prop_types = {
                "text": {"string"},
                "integer": {"number"},
                "decimal": {"number"},
                "boolean": {"boolean"},
                "enum": {"enum", "string"},
                "date": {"string"},
            }
            if prop_definition.type not in expected_prop_types[config_field.type]:
                raise ValueError(
                    f"Pole konfiguracji {config_name!r} nie pasuje do typu właściwości "
                    f"{binding.prop!r}."
                )
            if config_field.type == "enum" and prop_definition.type == "enum":
                if not set(config_field.options) <= set(prop_definition.options):
                    raise ValueError(
                        f"Opcje pola konfiguracji {config_name!r} wykraczają poza opcje "
                        f"właściwości {binding.prop!r}."
                    )
        entity_ids = {entity.name for entity in self.exports.entities}
        api_entity_ids = [resource.entity for resource in self.api_resources]
        if len(api_entity_ids) != len(set(api_entity_ids)):
            raise ValueError("Zasoby API nie mogą powtarzać encji.")
        if not set(api_entity_ids) <= entity_ids:
            raise ValueError("Zasoby API muszą wskazywać encje eksportowane przez moduł.")
        return self

    def blueprint_contributions(self) -> BlueprintModuleContributions:
        """Return the exact identifiers this immutable manifest contributes."""
        return BlueprintModuleContributions(
            entities=[item.name for item in self.exports.entities],
            pages=[item.id for item in self.exports.pages],
            roles=[item.name for item in self.exports.roles],
            workflows=[item.id for item in self.exports.workflows],
        )

    def configured_exports(self, values: Mapping[str, ConfigValue]) -> ModuleExports:
        """Materialize validated settings into ordinary Blueprint component properties."""
        document = self.exports.model_dump(mode="json")
        for config_name, binding in self.configuration_bindings.items():
            value = values.get(config_name, self.configuration[config_name].default)
            if value is None:
                continue
            page = next(item for item in document["pages"] if item["id"] == binding.page_id)
            nodes = _find_nodes(page["root"], binding.component_id)
            if len(nodes) != 1:
                raise ModuleRegistryError(
                    f"Nie można zmaterializować konfiguracji {config_name!r} w Blueprint."
                )
            props = nodes[0].setdefault("props", {})
            if not isinstance(props, dict):
                raise ModuleRegistryError("Właściwości komponentu nie są obiektem JSON.")
            props[binding.prop] = value
        return ModuleExports.model_validate(document)


class ModuleRegistryError(ValueError):
    """An invalid catalog, missing dependency, or dependency cycle."""


class ModuleRegistry:
    """Loads trusted, bundled JSON manifests and resolves exact dependency graphs."""

    def __init__(
        self,
        root: Path | None = None,
        *,
        manifests: Iterable[ModuleManifest] | None = None,
        runtime_version: str = "0.0.0",
        supported_capabilities: Iterable[str] = ("postgresql", "workflow_engine"),
    ) -> None:
        if len(runtime_version) > 128 or not re.fullmatch(SEMVER, runtime_version):
            raise ValueError("Niepoprawna wersja Runtime przekazana do rejestru modułów.")
        self.runtime_version = runtime_version
        self.supported_capabilities = frozenset(supported_capabilities)
        loaded = list(manifests) if manifests is not None else self._load(root)
        self._manifests: dict[tuple[str, str], ModuleManifest] = {}
        for manifest in loaded:
            key = (manifest.id, manifest.version)
            if key in self._manifests:
                raise ModuleRegistryError(
                    f"Powtórzony manifest modułu {manifest.id}@{manifest.version}."
                )
            self._manifests[key] = manifest

    @staticmethod
    def _load(root: Path | None) -> list[ModuleManifest]:
        if root is None:
            return []
        if root.is_symlink():
            raise ModuleRegistryError(
                "Katalog manifestów modułów nie może być dowiązaniem symbolicznym."
            )
        if not root.exists():
            return []
        if not root.is_dir():
            raise ModuleRegistryError("Katalog manifestów modułów musi być zwykłym katalogiem.")
        paths = sorted(root.glob("*.json"), key=lambda item: item.name)
        if len(paths) > MAX_MANIFESTS:
            raise ModuleRegistryError(
                f"Katalog może zawierać maksymalnie {MAX_MANIFESTS} manifestów."
            )
        manifests: list[ModuleManifest] = []
        for path in paths:
            if path.is_symlink() or not path.is_file():
                raise ModuleRegistryError("Manifest modułu nie może być dowiązaniem symbolicznym.")
            try:
                if path.stat().st_size > MAX_MANIFEST_BYTES:
                    raise ModuleRegistryError("Manifest przekracza limit 1 MiB.")
                document = json.loads(
                    path.read_text(encoding="utf-8"), object_pairs_hook=_reject_duplicate_keys
                )
                manifests.append(ModuleManifest.model_validate(document))
            except ModuleRegistryError:
                raise
            except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as error:
                raise ModuleRegistryError(f"Nieprawidłowy manifest modułu: {path.name}.") from error
        return manifests

    def list(self) -> list[ModuleManifest]:
        def compare(left: ModuleManifest, right: ModuleManifest) -> int:
            left_info = (left.category, left.name.casefold(), left.id)
            right_info = (right.category, right.name.casefold(), right.id)
            if left_info != right_info:
                return (left_info > right_info) - (left_info < right_info)
            # Show stable/newer releases before older prereleases in the catalog.
            return _compare_versions(right.version, left.version)

        return sorted(
            self._manifests.values(),
            key=cmp_to_key(compare),
        )

    def get(self, module_id: str, version: str) -> ModuleManifest | None:
        return self._manifests.get((module_id, version))

    @staticmethod
    def fingerprint(manifest: ModuleManifest) -> str:
        """Return a stable digest for the exact trusted manifest content."""
        document = manifest.model_dump(mode="json")
        # Keep every pre-binding manifest pin valid. Empty bindings were not part of
        # the original schema, so omit only that new defaulted field from the digest.
        if not manifest.configuration_bindings:
            document.pop("configuration_bindings", None)
        encoded = json.dumps(
            document,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def compatibility_error(self, manifest: ModuleManifest) -> str | None:
        runtime = self.runtime_version
        minimum = manifest.compatibility.min_version
        maximum = manifest.compatibility.max_version
        if _compare_versions(runtime, minimum) < 0 or (
            maximum is not None and _compare_versions(runtime, maximum) > 0
        ):
            upper_bound = f"–{maximum}" if maximum else " lub nowszego"
            return f"Moduł wymaga Runtime w zakresie {minimum}{upper_bound}."
        missing = sorted(set(manifest.required_capabilities) - self.supported_capabilities)
        if missing:
            return "Brak wymaganych możliwości Runtime: " + ", ".join(missing) + "."
        return None

    @staticmethod
    def is_newer_version(candidate: str, current: str) -> bool:
        """Compare two validated SemVer releases using the registry's ordering rules."""
        if not re.fullmatch(SEMVER, candidate) or not re.fullmatch(SEMVER, current):
            raise ValueError("Niepoprawna wersja SemVer modułu.")
        return _compare_versions(candidate, current) > 0

    def dependency_plan(self, module_id: str, version: str) -> list[ModuleManifest]:
        """Return dependencies in install order, followed by the requested module."""
        order: list[ModuleManifest] = []
        visiting: set[tuple[str, str]] = set()
        visited: set[tuple[str, str]] = set()
        selected_versions: dict[str, str] = {}

        def visit(current_id: str, current_version: str) -> None:
            key = (current_id, current_version)
            if key in visiting:
                raise ModuleRegistryError("Zależności modułów zawierają cykl.")
            if key in visited:
                return
            previous_version = selected_versions.get(current_id)
            if previous_version is not None and previous_version != current_version:
                raise ModuleRegistryError(
                    f"Zależności wymagają dwóch wersji modułu {current_id}."
                )
            manifest = self.get(current_id, current_version)
            if manifest is None:
                raise ModuleRegistryError(f"Brakuje modułu {current_id}@{current_version}.")
            incompatibility = self.compatibility_error(manifest)
            if incompatibility:
                raise ModuleRegistryError(f"{current_id}@{current_version}: {incompatibility}")
            selected_versions[current_id] = current_version
            visiting.add(key)
            for dependency in sorted(manifest.dependencies, key=lambda item: item.id):
                visit(dependency.id, dependency.version)
            visiting.remove(key)
            visited.add(key)
            order.append(manifest)

        visit(module_id, version)
        self._validate_exports(order)
        return order

    @staticmethod
    def _validate_exports(manifests: list[ModuleManifest]) -> None:
        """Validate the combined contributions with the same rules as app Blueprints."""
        blueprint = Blueprint(
            meta=BlueprintMeta(name="Moduły Business Studio"),
            entities=[item for manifest in manifests for item in manifest.exports.entities],
            pages=[item for manifest in manifests for item in manifest.exports.pages],
            roles=[item for manifest in manifests for item in manifest.exports.roles],
            workflows=[item for manifest in manifests for item in manifest.exports.workflows],
        )
        problems = errors(validate(blueprint))
        if problems:
            problem = problems[0]
            raise ModuleRegistryError(
                f"Nieprawidłowy wkład Blueprint modułów ({problem.where}): {problem.message}"
            )

    def validate_configuration(self, manifest: ModuleManifest, values: dict[str, object]) -> None:
        unknown = set(values) - set(manifest.configuration)
        if unknown:
            raise ModuleRegistryError("Konfiguracja zawiera nieznane pola.")
        for name, field in manifest.configuration.items():
            if name not in values:
                if field.required and field.default is None:
                    raise ModuleRegistryError(f"Brak wymaganej konfiguracji: {name}.")
                continue
            _validate_config_value(name, field, values[name])


def _validate_config_value(name: str, field: ModuleConfigField, value: object) -> None:
    if field.type == "text":
        valid = isinstance(value, str)
    elif field.type == "integer":
        valid = type(value) is int
    elif field.type == "decimal":
        valid = type(value) in {int, float} and math.isfinite(value)
    elif field.type == "boolean":
        valid = type(value) is bool
    elif field.type == "enum":
        valid = isinstance(value, str) and value in field.options
    else:
        valid = isinstance(value, str) and _is_date(value)
    if not valid:
        raise ModuleRegistryError(f"Niepoprawna wartość konfiguracji: {name}.")
    if isinstance(value, str):
        max_length = field.max_length
        if field.type == "text" and max_length is None:
            max_length = 4000
        if max_length is not None and len(value) > max_length:
            raise ModuleRegistryError(f"Wartość konfiguracji przekracza limit: {name}.")
    if type(value) in {int, float}:
        if field.min is not None and value < field.min:
            raise ModuleRegistryError(f"Wartość konfiguracji jest za mała: {name}.")
        if field.max is not None and value > field.max:
            raise ModuleRegistryError(f"Wartość konfiguracji jest za duża: {name}.")


def _is_date(value: str) -> bool:
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Manifest JSON zawiera powtórzony klucz: {key}.")
        result[key] = value
    return result


def _compare_versions(left: str, right: str) -> int:
    """Compare SemVer precedence including numeric and textual prerelease parts."""
    left_match = re.fullmatch(SEMVER, left)
    right_match = re.fullmatch(SEMVER, right)
    if left_match is None or right_match is None:
        raise ValueError("Niepoprawna wersja semantyczna.")
    left_core = left.split("+")[0].split("-")[0].split(".")
    right_core = right.split("+")[0].split("-")[0].split(".")
    for left_part, right_part in zip(left_core, right_core, strict=True):
        comparison = _compare_numeric_identifiers(left_part, right_part)
        if comparison:
            return comparison

    left_pre = left_match.group(1)
    right_pre = right_match.group(1)
    if left_pre is None or right_pre is None:
        return (left_pre is None) - (right_pre is None)
    left_ids = left_pre.split(".")
    right_ids = right_pre.split(".")
    for left_id, right_id in zip(left_ids, right_ids, strict=False):
        if left_id == right_id:
            continue
        left_numeric = left_id.isdigit()
        right_numeric = right_id.isdigit()
        if left_numeric and right_numeric:
            return _compare_numeric_identifiers(left_id, right_id)
        if left_numeric != right_numeric:
            return -1 if left_numeric else 1
        return (left_id > right_id) - (left_id < right_id)
    return (len(left_ids) > len(right_ids)) - (len(left_ids) < len(right_ids))


def _compare_numeric_identifiers(left: str, right: str) -> int:
    """Compare arbitrary-length nonnegative SemVer integers without integer parsing."""
    left_normalized = left.lstrip("0") or "0"
    right_normalized = right.lstrip("0") or "0"
    if len(left_normalized) != len(right_normalized):
        return (len(left_normalized) > len(right_normalized)) - (
            len(left_normalized) < len(right_normalized)
        )
    return (left_normalized > right_normalized) - (left_normalized < right_normalized)
