"""Trusted, versioned project templates composed from exact module releases."""

from __future__ import annotations

import json
from collections.abc import Iterable
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, ValidationError, model_validator

from core.blueprint import (
    ApplicationTheme,
    Blueprint,
    BlueprintMeta,
    BlueprintModule,
    Role,
    StrictModel,
)
from core.module_registry import (
    ModuleDependency,
    ModuleManifest,
    ModuleRegistry,
    ModuleRegistryError,
    SemVer,
)
from core.validation import errors, is_publishable, validate

TEMPLATE_ID = r"^[a-z][a-z0-9]*(?:[.-][a-z0-9]+)*$"
TemplateId = Annotated[str, Field(pattern=TEMPLATE_ID, max_length=128)]
MAX_TEMPLATES = 128
MAX_TEMPLATE_BYTES = 1_048_576


class TemplateManifestError(ValueError):
    """Invalid template, unavailable dependency, or incompatible module graph."""


class TemplateManifest(StrictModel):
    """Safe template metadata and exact module pins; contains no records or secrets."""

    template_version: Literal[1] = 1
    id: TemplateId
    version: SemVer
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2000)
    category: str = Field(pattern=r"^[a-z][a-z0-9-]{0,62}$")
    icon: str = Field(default="box", pattern=r"^[a-z][a-z0-9-]{0,31}$")
    project_description: str = Field(default="", max_length=1000)
    modules: list[ModuleDependency] = Field(min_length=1, max_length=50)
    theme: ApplicationTheme = Field(default_factory=ApplicationTheme)

    @model_validator(mode="after")
    def unique_modules(self) -> TemplateManifest:
        module_ids = [module.id for module in self.modules]
        if len(module_ids) != len(set(module_ids)):
            raise ValueError("Szablon nie może przypinać dwóch wersji tego samego modułu.")
        return self


class TemplateRegistry:
    """Loads trusted templates and composes their exact pinned module exports."""

    def __init__(
        self,
        root: Path | None,
        module_registry: ModuleRegistry,
        *,
        manifests: Iterable[TemplateManifest] | None = None,
    ) -> None:
        self.module_registry = module_registry
        loaded = list(manifests) if manifests is not None else self._load(root)
        self._templates: dict[tuple[str, str], TemplateManifest] = {}
        for manifest in loaded:
            key = (manifest.id, manifest.version)
            if key in self._templates:
                raise TemplateManifestError(f"Powtórzony szablon {manifest.id}@{manifest.version}.")
            self._templates[key] = manifest

    @staticmethod
    def _load(root: Path | None) -> list[TemplateManifest]:
        if root is None:
            return []
        if root.is_symlink():
            raise TemplateManifestError("Katalog szablonów nie może być dowiązaniem symbolicznym.")
        if not root.exists():
            return []
        if not root.is_dir():
            raise TemplateManifestError("Katalog szablonów musi być zwykłym katalogiem.")
        paths = sorted(root.glob("*.json"), key=lambda item: item.name)
        if len(paths) > MAX_TEMPLATES:
            raise TemplateManifestError(
                f"Katalog może zawierać maksymalnie {MAX_TEMPLATES} szablonów."
            )
        manifests: list[TemplateManifest] = []
        for path in paths:
            if path.is_symlink() or not path.is_file():
                raise TemplateManifestError(
                    "Manifest szablonu nie może być dowiązaniem symbolicznym."
                )
            try:
                if path.stat().st_size > MAX_TEMPLATE_BYTES:
                    raise TemplateManifestError("Manifest szablonu przekracza limit 1 MiB.")
                document = json.loads(
                    path.read_text(encoding="utf-8"), object_pairs_hook=_reject_duplicate_keys
                )
                manifests.append(TemplateManifest.model_validate(document))
            except TemplateManifestError:
                raise
            except (
                OSError,
                UnicodeError,
                json.JSONDecodeError,
                ValidationError,
                ValueError,
            ) as error:
                raise TemplateManifestError(
                    f"Nieprawidłowy manifest szablonu: {path.name}."
                ) from error
        return manifests

    def list(self) -> list[TemplateManifest]:
        return sorted(
            self._templates.values(),
            key=lambda item: (item.category, item.name.casefold(), item.id, item.version),
        )

    def get(self, template_id: str, version: str) -> TemplateManifest | None:
        return self._templates.get((template_id, version))

    def dependency_plan(self, manifest: TemplateManifest) -> list[ModuleManifest]:
        order: list[ModuleManifest] = []
        selected_versions: dict[str, str] = {}
        for dependency in sorted(manifest.modules, key=lambda item: item.id):
            try:
                dependency_order = self.module_registry.dependency_plan(
                    dependency.id, dependency.version
                )
            except ModuleRegistryError as error:
                raise TemplateManifestError(str(error)) from error
            for module in dependency_order:
                previous = selected_versions.get(module.id)
                if previous is not None and previous != module.version:
                    raise TemplateManifestError(
                        f"Zależności szablonu wymagają dwóch wersji modułu {module.id}."
                    )
                if previous is None:
                    selected_versions[module.id] = module.version
                    order.append(module)
        self.blueprint(manifest, plan=order)
        return order

    def blueprint(
        self,
        manifest: TemplateManifest,
        *,
        project_name: str | None = None,
        plan: list[ModuleManifest] | None = None,
    ) -> Blueprint:
        modules = plan if plan is not None else self.dependency_plan(manifest)
        blueprint = Blueprint(
            meta=BlueprintMeta(
                name=(project_name or manifest.name).strip(),
                description=manifest.project_description,
            ),
            entities=[item for module in modules for item in module.exports.entities],
            pages=[item for module in modules for item in module.exports.pages],
            theme=manifest.theme,
            roles=_with_administrator(
                [item for module in modules for item in module.exports.roles]
            ),
            workflows=[item for module in modules for item in module.exports.workflows],
            modules=[
                BlueprintModule(
                    id=module.id,
                    version=module.version,
                    manifest_sha256=self.module_registry.fingerprint(module),
                    configuration={},
                    contributions=module.blueprint_contributions(),
                )
                for module in modules
            ],
        )
        problems = errors(validate(blueprint))
        if not is_publishable(problems):
            issue = problems[0]
            raise TemplateManifestError(
                f"Nieprawidłowy Blueprint szablonu ({issue.where}): {issue.message}"
            )
        return blueprint

    def summary(self, manifest: TemplateManifest) -> dict[str, object]:
        plan = self.dependency_plan(manifest)
        blueprint = self.blueprint(manifest, plan=plan)
        return {
            "manifest": manifest.model_dump(mode="json"),
            "installable": True,
            "unavailable_reason": None,
            "module_count": len(plan),
            "entity_count": len(blueprint.entities),
            "page_count": len(blueprint.pages),
            "role_count": len(blueprint.roles),
            "workflow_count": len(blueprint.workflows),
            "changes_data": False,
        }


TEMPLATE_ADMIN_ROLE = "admin"


def _with_administrator(roles: list[Role]) -> list[Role]:
    """Put an Administrator role first, as in a blank project.

    Module roles list explicit pages, so pages and entities added later would be hidden
    from every module role. The Administrator sees all pages and is the default role of
    Live Preview (the first role). It belongs to the template project, not to a module,
    so deactivating a module keeps it. If a module already exports an administrator,
    nothing is added.
    """
    if any(role.admin for role in roles):
        return roles
    name = TEMPLATE_ADMIN_ROLE
    taken = {role.name for role in roles}
    suffix = 2
    while name in taken:
        name = f"{TEMPLATE_ADMIN_ROLE}_{suffix}"
        suffix += 1
    return [Role(name=name, label="Administrator", admin=True), *roles]


def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Manifest szablonu zawiera powtórzony klucz: {key}.")
        result[key] = value
    return result
