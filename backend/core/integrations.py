"""Trusted, declarative integration catalog.

Manifests describe provider contracts only. They never contain credentials,
URLs, executable entrypoints, or user supplied code.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable
from datetime import date
from functools import cmp_to_key
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator

from core.blueprint import (
    Blueprint,
    BranchStep,
    ForEachStep,
    IntegrationCallStep,
    StrictModel,
    TryCatchStep,
    WorkflowStep,
    WorkflowValueReference,
)
from core.module_registry import RuntimeCompatibility, SemVer, _compare_versions

INTEGRATION_ID = r"^[a-z][a-z0-9]*(?:[.-][a-z0-9]+)*$"
INTEGRATION_ACTION_ID = r"^[a-z][a-z0-9_]{0,62}$"
MAX_INTEGRATION_MANIFESTS = 256
MAX_INTEGRATION_MANIFEST_BYTES = 1_048_576


def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Powtórzony klucz w manifeście: {key!r}.")
        result[key] = value
    return result


class IntegrationField(StrictModel):
    """A scalar input or output in an action/trigger contract."""

    id: str = Field(pattern=INTEGRATION_ACTION_ID)
    label: str = Field(min_length=1, max_length=120)
    type: Literal["text", "number", "boolean", "date"] = "text"
    required: bool = False
    description: str = Field(default="", max_length=500)


class IntegrationAction(StrictModel):
    id: str = Field(pattern=INTEGRATION_ACTION_ID)
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=1000)
    inputs: list[IntegrationField] = Field(default_factory=list, max_length=50)
    outputs: list[IntegrationField] = Field(default_factory=list, max_length=50)
    required_permissions: list[str] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def check_fields(self) -> IntegrationAction:
        for label, fields in (("wejścia", self.inputs), ("wyjścia", self.outputs)):
            ids = [field.id for field in fields]
            if len(ids) != len(set(ids)):
                raise ValueError(f"Pola {label} akcji muszą mieć unikalne identyfikatory.")
        if len(set(self.required_permissions)) != len(self.required_permissions):
            raise ValueError("Wymagane uprawnienia akcji nie mogą się powtarzać.")
        if any(not re.fullmatch(INTEGRATION_ACTION_ID, item) for item in self.required_permissions):
            raise ValueError("Niepoprawny identyfikator wymaganego uprawnienia integracji.")
        return self


class IntegrationTrigger(StrictModel):
    id: str = Field(pattern=INTEGRATION_ACTION_ID)
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=1000)
    outputs: list[IntegrationField] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def check_fields(self) -> IntegrationTrigger:
        ids = [field.id for field in self.outputs]
        if len(ids) != len(set(ids)):
            raise ValueError("Pola wyjściowe triggera muszą mieć unikalne identyfikatory.")
        return self


class IntegrationCredentialField(StrictModel):
    """Metadata for future connection forms; this contains no credential value."""

    id: str = Field(pattern=INTEGRATION_ACTION_ID)
    label: str = Field(min_length=1, max_length=120)
    required: bool = False


class IntegrationLimits(StrictModel):
    """Declared operational ceilings for a future host connector."""

    timeout_seconds: int = Field(default=30, ge=1, le=120)
    requests_per_minute: int = Field(default=60, ge=1, le=10_000)


class IntegrationManifest(StrictModel):
    """Versioned provider contract with no executable or secret material."""

    manifest_version: Literal[1] = 1
    id: str = Field(pattern=INTEGRATION_ID, max_length=128)
    version: SemVer
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2000)
    category: str = Field(pattern=r"^[a-z][a-z0-9-]{0,62}$")
    type: Literal["rest", "email", "calendar", "storage", "custom"] = "custom"
    status: Literal["active", "deprecated", "disabled"] = "active"
    documentation: str = Field(default="", max_length=4000)
    compatibility: RuntimeCompatibility
    limits: IntegrationLimits = Field(default_factory=IntegrationLimits)
    auth_methods: list[Literal["none", "api_key", "oauth2", "basic"]] = Field(
        default_factory=list, max_length=8
    )
    credential_fields: list[IntegrationCredentialField] = Field(default_factory=list, max_length=50)
    actions: list[IntegrationAction] = Field(default_factory=list, max_length=100)
    triggers: list[IntegrationTrigger] = Field(default_factory=list, max_length=100)
    required_permissions: list[str] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def check_manifest(self) -> IntegrationManifest:
        action_ids = [item.id for item in self.actions]
        trigger_ids = [item.id for item in self.triggers]
        credential_ids = [item.id for item in self.credential_fields]
        if len(action_ids) != len(set(action_ids)):
            raise ValueError("Identyfikatory akcji integracji muszą być unikalne.")
        if len(trigger_ids) != len(set(trigger_ids)):
            raise ValueError("Identyfikatory triggerów integracji muszą być unikalne.")
        if len(credential_ids) != len(set(credential_ids)):
            raise ValueError("Pola poświadczeń integracji muszą mieć unikalne identyfikatory.")
        if len(set(self.auth_methods)) != len(self.auth_methods):
            raise ValueError("Metody uwierzytelniania integracji nie mogą się powtarzać.")
        if len(set(self.required_permissions)) != len(self.required_permissions):
            raise ValueError("Wymagane uprawnienia integracji nie mogą się powtarzać.")
        if any(not re.fullmatch(INTEGRATION_ACTION_ID, item) for item in self.required_permissions):
            raise ValueError("Niepoprawny identyfikator wymaganego uprawnienia integracji.")
        return self


class IntegrationRegistryError(ValueError):
    """An invalid catalog or duplicate provider version."""


class IntegrationRegistry:
    """Loads a bounded set of trusted JSON contracts; it never loads Python plugins."""

    def __init__(
        self,
        root: Path | None = None,
        *,
        manifests: Iterable[IntegrationManifest] | None = None,
    ) -> None:
        loaded = list(manifests) if manifests is not None else self._load(root)
        self._manifests: dict[tuple[str, str], IntegrationManifest] = {}
        for manifest in loaded:
            key = (manifest.id, manifest.version)
            if key in self._manifests:
                raise IntegrationRegistryError(
                    f"Powtórzony manifest integracji {manifest.id}@{manifest.version}."
                )
            self._manifests[key] = manifest

    @staticmethod
    def _load(root: Path | None) -> list[IntegrationManifest]:
        if root is None:
            return []
        if root.is_symlink():
            raise IntegrationRegistryError("Katalog manifestów integracji nie może być symlinkiem.")
        if not root.exists():
            return []
        if not root.is_dir():
            raise IntegrationRegistryError("Katalog manifestów integracji musi być katalogiem.")
        paths = sorted(root.glob("*.json"), key=lambda item: item.name)
        if len(paths) > MAX_INTEGRATION_MANIFESTS:
            raise IntegrationRegistryError(
                f"Katalog może zawierać maksymalnie {MAX_INTEGRATION_MANIFESTS} manifestów."
            )
        manifests: list[IntegrationManifest] = []
        for path in paths:
            if path.is_symlink() or not path.is_file():
                raise IntegrationRegistryError("Manifest integracji nie może być symlinkiem.")
            try:
                if path.stat().st_size > MAX_INTEGRATION_MANIFEST_BYTES:
                    raise IntegrationRegistryError("Manifest integracji przekracza limit 1 MiB.")
                document = json.loads(
                    path.read_text(encoding="utf-8"), object_pairs_hook=_reject_duplicate_keys
                )
                manifests.append(IntegrationManifest.model_validate(document))
            except IntegrationRegistryError:
                raise
            except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as error:
                raise IntegrationRegistryError(
                    f"Nieprawidłowy manifest integracji: {path.name}."
                ) from error
        return manifests

    def list(self) -> list[IntegrationManifest]:
        def compare(left: IntegrationManifest, right: IntegrationManifest) -> int:
            left_info = (left.category, left.name.casefold(), left.id)
            right_info = (right.category, right.name.casefold(), right.id)
            if left_info != right_info:
                return (left_info > right_info) - (left_info < right_info)
            return -_compare_versions(left.version, right.version)

        return sorted(self._manifests.values(), key=cmp_to_key(compare))

    def get(self, integration_id: str, version: str) -> IntegrationManifest | None:
        return self._manifests.get((integration_id, version))

    @staticmethod
    def fingerprint(manifest: IntegrationManifest) -> str:
        """Hash the normalized exact contract to prevent silent SemVer republishing."""
        serialized = json.dumps(
            manifest.model_dump(mode="json"),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()

    def validate_blueprint(self, blueprint: Blueprint) -> list[dict[str, str]]:
        """Validate version-pinned integration references without resolving secrets."""
        problems: list[dict[str, str]] = []

        def walk(steps: list[WorkflowStep], path: str) -> None:
            for index, step in enumerate(steps):
                location = f"{path}[{index}]"
                if isinstance(step, IntegrationCallStep):
                    # Pre-registry integrations remain loadable for backward compatibility.
                    if (
                        step.action is None
                        or step.integration_version is None
                        or step.integration_sha256 is None
                    ):
                        continue
                    manifest = self.get(step.integration, step.integration_version)
                    if manifest is None:
                        problems.append({
                            "severity": "error",
                            "where": location,
                            "message": (
                                f"Nie znaleziono przypiętej integracji "
                                f"{step.integration}@{step.integration_version}."
                            ),
                        })
                        continue
                    if self.fingerprint(manifest) != step.integration_sha256:
                        problems.append({
                            "severity": "error",
                            "where": location,
                            "message": (
                                "Treść przypiętego manifestu integracji zmieniła się "
                                "bez zmiany jego wersji."
                            ),
                        })
                        continue
                    action = next(
                        (item for item in manifest.actions if item.id == step.action), None
                    )
                    if action is None:
                        problems.append({
                            "severity": "error",
                            "where": location,
                            "message": (
                                f"Integracja {manifest.name} nie zawiera akcji "
                                f"{step.action!r}."
                            ),
                        })
                        continue
                    declared = {item.id: item for item in action.inputs}
                    unknown = set(step.payload) - declared.keys()
                    missing = {
                        item.id for item in action.inputs
                        if item.required and (
                            item.id not in step.payload or step.payload[item.id] == ""
                        )
                    }
                    if unknown:
                        for field_id in sorted(unknown):
                            problems.append({
                                "severity": "error",
                                "where": f"{location}.payload.{field_id}",
                                "message": "Pole nie jest zadeklarowane przez akcję integracji.",
                            })
                    if missing:
                        problems.append({
                            "severity": "error",
                            "where": location,
                            "message": "Brakuje wymaganych pól wejściowych akcji integracji.",
                        })
                    for field_id, value in step.payload.items():
                        field = declared.get(field_id)
                        if field is None or isinstance(value, WorkflowValueReference):
                            continue
                        valid = (
                            isinstance(value, str)
                            if field.type in {"text", "date"}
                            else isinstance(value, bool)
                            if field.type == "boolean"
                            else isinstance(value, int | float) and not isinstance(value, bool)
                        )
                        if valid and field.type == "date" and isinstance(value, str):
                            try:
                                date.fromisoformat(value)
                            except ValueError:
                                valid = False
                        if not valid:
                            problems.append({
                                "severity": "error",
                                "where": f"{location}.payload.{field_id}",
                                "message": "Wartość nie odpowiada typowi z manifestu integracji.",
                            })
                elif isinstance(step, BranchStep):
                    walk(step.then_steps, f"{location}.then_steps")
                    walk(step.else_steps, f"{location}.else_steps")
                elif isinstance(step, ForEachStep):
                    walk(step.steps, f"{location}.steps")
                elif isinstance(step, TryCatchStep):
                    walk(step.try_steps, f"{location}.try_steps")
                    walk(step.catch_steps, f"{location}.catch_steps")

        for workflow in blueprint.workflows:
            walk(workflow.steps, f"workflows.{workflow.id}.steps")
        return problems
