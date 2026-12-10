"""Portable, data-free Blueprint packages with conservative privacy checks."""

from __future__ import annotations

import copy
import ipaddress
import re
from collections.abc import Iterator
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import Field, ValidationError, model_validator

from core.blueprint import Blueprint, StrictModel
from core.module_registry import ModuleManifest, ModuleRegistry, ModuleRegistryError
from core.validation import errors, is_publishable, validate

MAX_TEMPLATE_PACKAGE_BYTES = 2 * 1024 * 1024
MAX_TEMPLATE_REQUEST_BYTES = MAX_TEMPLATE_PACKAGE_BYTES + 4096
_EMAIL = re.compile(
    r"(?i)\b[a-z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+\b"
)
_PHONE = re.compile(r"(?<!\w)(?:\+\d{1,3}[\s().-]*)?(?:\d[\s().-]*){9,14}(?!\w)")
_IPV4 = re.compile(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.])")
_BEARER = re.compile(r"(?i)\bbearer\s+[a-z0-9._~+/-]{12,}")
_TOKEN_VALUE = re.compile(
    r"\b(?:ghp_|github_pat_|glpat-|xox[baprs]-)[a-zA-Z0-9_-]{12,}|\bsk-[a-zA-Z0-9_-]{20,}"
)
_CREDENTIAL_URL = re.compile(r"(?i)\b(?:https?|postgres(?:ql)?|mysql|redis)://[^\s/:@]+:[^\s/@]+@")
_URL_SECRET_QUERY = re.compile(
    r"(?i)[?&](?:access_token|token|api_key|apikey|password|secret)=([^&#\s]{4,})"
)
_PRIVATE_KEY_BLOCK = re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")
_SECRET_KEY_PARTS = (
    "secret",
    "password",
    "passwd",
    "token",
    "credential",
    "apikey",
    "authorization",
    "cookie",
    "privatekey",
    "accesskey",
    "license",
)
_RECORD_KEYS = frozenset(
    {
        "records",
        "rows",
        "recordrows",
        "sampledata",
        "seeddata",
        "fixtures",
        "recorddata",
        "clientdata",
        "customerdata",
        "dataset",
        "datarows",
        "initialrecords",
    }
)
_PRIVATE_HOST_SUFFIXES = (".local", ".internal", ".lan", ".home", ".ts.net")


class TemplatePackageError(ValueError):
    """The package contains invalid, private, or unavailable application config."""


class PortableTemplatePackage(StrictModel):
    """A complete Blueprint without persisted records, credentials, or executable code."""

    format: Literal["business-studio.template"]
    format_version: Literal[1]
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=1000)
    blueprint: Blueprint

    @model_validator(mode="after")
    def check_blueprint_name(self) -> PortableTemplatePackage:
        if self.blueprint.meta.name != self.name:
            raise ValueError("Nazwa szablonu musi odpowiadać nazwie Blueprintu.")
        return self


def build_template_package(
    blueprint: Blueprint,
    *,
    name: str,
    description: str,
) -> tuple[PortableTemplatePackage, list[str]]:
    """Replace project-identifying labels and remove all field defaults before export."""
    document = copy.deepcopy(blueprint.model_dump(mode="json"))
    clean_name = name.strip()
    if not clean_name:
        raise TemplatePackageError("Nazwa szablonu nie może być pusta.")
    document["meta"]["name"] = clean_name
    document["meta"]["description"] = description.strip()
    redactions: list[str] = []
    if document.get("theme", {}).get("logo_text"):
        document["theme"]["logo_text"] = ""
        redactions.append("theme.logo_text")
    for entity_index, entity in enumerate(document.get("entities", [])):
        for field_index, field in enumerate(entity.get("fields", [])):
            if field.get("default") is not None:
                field.pop("default", None)
                redactions.append(f"entities[{entity_index}].fields[{field_index}].default")
    try:
        cleaned_blueprint = Blueprint.model_validate(document)
    except ValidationError as error:
        raise TemplatePackageError("Blueprint projektu nie spełnia bieżącego formatu.") from error
    package = PortableTemplatePackage(
        format="business-studio.template",
        format_version=1,
        name=clean_name,
        description=description.strip(),
        blueprint=cleaned_blueprint,
    )
    check_template_safety(package)
    problems = errors(validate(cleaned_blueprint))
    if not is_publishable(problems):
        issue = problems[0]
        raise TemplatePackageError(
            f"Blueprint nie jest gotowy do publikacji ({issue.where}): {issue.message}"
        )
    return package, redactions


def validate_template_package(
    package: PortableTemplatePackage,
    module_registry: ModuleRegistry,
) -> Blueprint:
    blueprint = package.blueprint
    if not blueprint.is_supported():
        raise TemplatePackageError("Wersja Blueprintu nie jest obsługiwana przez tę instalację.")
    if blueprint.theme.logo_text:
        raise TemplatePackageError(
            "Pakiet zawiera logo lub nazwę firmy. Usuń theme.logo_text przed importem."
        )
    if any(field.default is not None for entity in blueprint.entities for field in entity.fields):
        raise TemplatePackageError("Pakiet zawiera wartości domyślne pól. Usuń je przed importem.")
    check_template_safety(package)

    problems = errors(validate(blueprint))
    if not is_publishable(problems):
        issue = problems[0]
        raise TemplatePackageError(
            f"Blueprint nie przechodzi walidacji ({issue.where}): {issue.message}"
        )

    actual = {(item.id, item.version): item for item in blueprint.modules}
    expected: dict[str, str] = {}
    plans: dict[str, list[ModuleManifest]] = {}
    for pin in blueprint.modules:
        manifest = module_registry.get(pin.id, pin.version)
        if manifest is None:
            raise TemplatePackageError(f"Brak wymaganej wersji modułu {pin.id}@{pin.version}.")
        if module_registry.fingerprint(manifest) != pin.manifest_sha256:
            raise TemplatePackageError(f"Manifest modułu {pin.id}@{pin.version} uległ zmianie.")
        # Ownership comes only from the trusted manifest; never accept a package-supplied
        # inventory that differs from it or infer ownership from identifier names.
        if pin.contributions is None or pin.contributions != manifest.blueprint_contributions():
            raise TemplatePackageError(
                f"Spis wkładów modułu {pin.id}@{pin.version} nie odpowiada zaufanemu "
                "manifestowi. Pakiet musi zawierać kompletny, dokładny spis wkładów."
            )
        try:
            module_registry.validate_configuration(manifest, pin.configuration)
            dependencies = module_registry.dependency_plan(pin.id, pin.version)
        except ModuleRegistryError as error:
            raise TemplatePackageError(str(error)) from error
        plans[pin.id] = dependencies
        for dependency in dependencies:
            previous = expected.get(dependency.id)
            if previous is not None and previous != dependency.version:
                raise TemplatePackageError(
                    f"Zależności wymagają dwóch wersji modułu {dependency.id}."
                )
            expected[dependency.id] = dependency.version

    if set(expected.items()) != set(actual):
        raise TemplatePackageError(
            "Piny modułów nie zawierają dokładnego, kompletnego grafu zależności."
        )
    _require_valid_disabled_modules(blueprint, plans)
    return blueprint


def _require_valid_disabled_modules(
    blueprint: Blueprint, plans: dict[str, list[ModuleManifest]]
) -> None:
    """Apply the activation invariants to modules that arrive already disabled."""
    disabled = {pin.id for pin in blueprint.modules if not pin.enabled}
    if not disabled:
        return
    for pin in blueprint.modules:
        if not pin.enabled:
            continue
        for dependency in plans[pin.id]:
            if dependency.id != pin.id and dependency.id in disabled:
                raise TemplatePackageError(
                    f"Aktywny moduł {pin.id} zależy od wyłączonego modułu {dependency.id}."
                )

    # Imported lazily: runtime builds on core, and this is the only package check that
    # needs the effective Runtime view with disabled contributions hidden.
    from runtime.modules import active_runtime_blueprint

    try:
        runtime_blueprint = active_runtime_blueprint(blueprint)
    except (ValueError, TypeError) as error:
        raise TemplatePackageError(
            f"Aktywny Runtime Blueprint pakietu z wyłączonymi modułami jest nieprawidłowy: {error}"
        ) from error
    problems = errors(validate(runtime_blueprint))
    if not is_publishable(problems):
        issue = problems[0]
        raise TemplatePackageError(
            "Aktywny Runtime Blueprint pakietu nie przechodzi walidacji "
            f"({issue.where}): {issue.message}"
        )
    if any(role.admin for role in blueprint.roles) and not any(
        role.admin for role in runtime_blueprint.roles
    ):
        raise TemplatePackageError(
            "Wyłączone moduły pozostawiłyby Runtime bez aktywnej roli administratora."
        )


def check_template_safety(blueprint: Blueprint | PortableTemplatePackage) -> None:
    """Reject probable secrets, PII values, private addresses, and embedded records."""
    document = blueprint.model_dump(mode="json")
    issues: list[str] = []
    for path, value, parent_path in _walk(document):
        if isinstance(value, str):
            if _EMAIL.search(value):
                issues.append(path)
            if _PHONE.search(value):
                issues.append(path)
            if (
                _BEARER.search(value)
                or _TOKEN_VALUE.search(value)
                or _CREDENTIAL_URL.search(value)
                or _URL_SECRET_QUERY.search(value)
                or _PRIVATE_KEY_BLOCK.search(value)
            ):
                issues.append(path)
            if _contains_private_address(value):
                issues.append(path)
        if isinstance(value, dict):
            for key, child in value.items():
                normalized = "".join(character for character in key.lower() if character.isalnum())
                if any(part in normalized for part in _SECRET_KEY_PARTS) and child is not None:
                    issues.append(f"{path}.{key}" if path else key)
                if normalized in _RECORD_KEYS:
                    issues.append(f"{path}.{key}" if path else key)
                if "props" in parent_path and normalized == "data" and child is not None:
                    issues.append(f"{path}.{key}" if path else key)
        if len(issues) >= 20:
            break
    if issues:
        paths = ", ".join(dict.fromkeys(issues[:20]))
        raise TemplatePackageError(
            "Szablon zawiera prawdopodobne dane osobowe, sekret, prywatny adres "
            "lub przykładowe rekordy. "
            f"Usuń wartości w polach: {paths}."
        )


def _walk(value: Any, path: str = "", parent_path: str = "") -> Iterator[tuple[str, Any, str]]:
    yield path, value, parent_path
    if isinstance(value, dict):
        for key, child in value.items():
            child_path = f"{path}.{key}" if path else key
            yield from _walk(child, child_path, path)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _walk(child, f"{path}[{index}]", path)


def _contains_private_address(value: str) -> bool:
    for match in _IPV4.finditer(value):
        try:
            if not ipaddress.ip_address(match.group()).is_global:
                return True
        except ValueError:
            continue
    for candidate in re.findall(r"\[[0-9a-fA-F:]{3,}\]", value):
        try:
            if not ipaddress.ip_address(candidate[1:-1]).is_global:
                return True
        except ValueError:
            continue
    if "://" in value:
        try:
            hostname = (urlsplit(value).hostname or "").lower().rstrip(".")
        except ValueError:
            hostname = ""
        if hostname in {"localhost", "host.docker.internal"} or hostname.endswith(
            _PRIVATE_HOST_SUFFIXES
        ):
            return True
        try:
            if hostname and not ipaddress.ip_address(hostname).is_global:
                return True
        except ValueError:
            pass
    lowered = value.lower()
    return any(
        boundary in lowered
        for boundary in (
            "localhost",
            "host.docker.internal",
            ".local",
            ".internal",
            ".lan",
            ".home",
            ".ts.net",
        )
    )
