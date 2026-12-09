"""Read-only Studio API for the trusted declarative module catalog."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from core.blueprint import Blueprint, BlueprintModule
from core.module_registry import (
    ConfigValue,
    ModuleRegistry,
    ModuleRegistryError,
)
from studio.module_lifecycle import (
    ModuleActivationError,
    ModuleConfigurationError,
    ModuleDetachError,
    ModuleUpgradeError,
    prepare_module_activation,
    prepare_module_configuration,
    prepare_module_detach,
    prepare_module_upgrade,
)
from studio.projects import (
    InvalidProjectBlueprint,
    ProjectArchived,
    ProjectConflict,
    ProjectNotFound,
    ProjectStore,
)


class ModuleInstallRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    version: str = Field(min_length=1, max_length=128)
    expected_revision: int = Field(ge=1)
    configuration: dict[str, dict[str, ConfigValue]] = Field(default_factory=dict, max_length=50)

    @model_validator(mode="after")
    def limit_configuration_size(self) -> ModuleInstallRequest:
        if len(json.dumps(self.configuration, ensure_ascii=False).encode("utf-8")) > 65_536:
            raise ValueError("Konfiguracja instalacji modułu przekracza limit 64 KiB.")
        if any(len(values) > 100 for values in self.configuration.values()):
            raise ValueError("Moduł nie może otrzymać więcej niż 100 pól konfiguracji.")
        return self


class ModuleUpgradeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    target_version: str = Field(min_length=1, max_length=128)
    expected_revision: int = Field(ge=1)
    confirm_changes: bool = False


class ModuleConfigurationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    expected_revision: int = Field(ge=1)
    configuration: dict[str, ConfigValue] = Field(default_factory=dict, max_length=100)

    @model_validator(mode="after")
    def limit_configuration_size(self) -> ModuleConfigurationRequest:
        if len(json.dumps(self.configuration, ensure_ascii=False).encode("utf-8")) > 65_536:
            raise ValueError("Konfiguracja modułu przekracza limit 64 KiB.")
        return self


class ModuleActivationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    enabled: bool
    expected_revision: int = Field(ge=1)
    confirm_changes: bool = False


class ModuleDetachRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    expected_revision: int = Field(ge=1)
    confirm_changes: bool = False


def create_modules_router(registry: ModuleRegistry) -> APIRouter:
    router = APIRouter(prefix="/api/modules", tags=["modules"])

    @router.get("")
    def list_modules() -> dict[str, object]:
        modules = []
        for manifest in registry.list():
            error = registry.compatibility_error(manifest)
            if error is None:
                try:
                    registry.dependency_plan(manifest.id, manifest.version)
                except ModuleRegistryError as exception:
                    error = str(exception)
            modules.append(
                {
                    "manifest": manifest.model_dump(mode="json"),
                    "installable": error is None,
                    "unavailable_reason": error,
                }
            )
        return {"runtime_version": registry.runtime_version, "modules": modules}

    @router.get("/{module_id}/{version}")
    def get_module(module_id: str, version: str) -> dict[str, object]:
        manifest = registry.get(module_id, version)
        if manifest is None:
            raise HTTPException(status_code=404, detail="Nie znaleziono wersji modułu.")
        error = registry.compatibility_error(manifest)
        return {
            "manifest": manifest.model_dump(mode="json"),
            "installable": error is None,
            "unavailable_reason": error,
        }

    @router.get("/{module_id}/{version}/install-plan")
    def module_install_plan(module_id: str, version: str) -> dict[str, object]:
        if registry.get(module_id, version) is None:
            raise HTTPException(status_code=404, detail="Nie znaleziono wersji modułu.")
        try:
            plan = registry.dependency_plan(module_id, version)
        except ModuleRegistryError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        return {
            "module_id": module_id,
            "version": version,
            "install_order": [
                {"id": manifest.id, "version": manifest.version} for manifest in plan
            ],
            "changes_data": False,
        }

    return router


def create_module_install_router(registry: ModuleRegistry, projects: ProjectStore) -> APIRouter:
    """Install trusted declarative contributions into one saved Builder draft revision."""
    router = APIRouter(prefix="/api/projects", tags=["Builder modules"])

    @router.post("/{project_id}/modules/{module_id}/install")
    def install_module(
        project_id: str,
        module_id: str,
        request: ModuleInstallRequest,
    ) -> dict[str, Any]:
        manifest = registry.get(module_id, request.version)
        if manifest is None:
            raise HTTPException(status_code=404, detail="Nie znaleziono wersji modułu.")
        try:
            plan = registry.dependency_plan(module_id, request.version)
            current = projects.get(project_id, include_archived=True)
        except ModuleRegistryError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        except ProjectNotFound as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

        project_summary = current["project"]
        if project_summary["archived_at"] is not None:
            raise HTTPException(
                status_code=409,
                detail="Projekt jest zarchiwizowany. Przywróć go przed instalacją modułu.",
            )
        if project_summary["revision"] != request.expected_revision:
            raise HTTPException(
                status_code=409,
                detail={
                    "message": "Projekt zmienił się od ostatniego odczytu.",
                    "current_revision": project_summary["revision"],
                },
            )

        blueprint = Blueprint.model_validate(current["blueprint"])
        existing_by_id = {item.id: item for item in blueprint.modules}
        fingerprints = {item.id: registry.fingerprint(item) for item in plan}
        for item in plan:
            installed = existing_by_id.get(item.id)
            if installed is not None and (
                installed.version != item.version
                or installed.manifest_sha256 != fingerprints[item.id]
            ):
                raise HTTPException(
                    status_code=409,
                    detail=(
                        f"Projekt ma już przypiętą inną wersję lub treść modułu {item.id}. "
                        "Aktualizacja wymaga osobnego, kontrolowanego procesu."
                    ),
                )

        plan_ids = {item.id for item in plan}
        unknown_config_modules = set(request.configuration) - plan_ids
        if unknown_config_modules:
            raise HTTPException(status_code=422, detail="Konfiguracja wskazuje moduł spoza planu.")
        already_configured_modules = set(request.configuration) & set(existing_by_id)
        if already_configured_modules:
            raise HTTPException(
                status_code=409,
                detail="Konfiguracja zainstalowanego modułu wymaga osobnej operacji.",
            )
        new_manifests = [item for item in plan if item.id not in existing_by_id]

        # A retry after a successful install is safe and does not create another revision.
        if not new_manifests:
            return {
                **current,
                "installed": False,
                "install_order": [{"id": item.id, "version": item.version} for item in plan],
            }

        selected_configs: dict[str, dict[str, ConfigValue]] = {}
        for item in new_manifests:
            values = request.configuration.get(item.id, {})
            try:
                registry.validate_configuration(item, values)
            except ModuleRegistryError as error:
                raise HTTPException(status_code=422, detail=str(error)) from error
            selected_configs[item.id] = {
                name: values.get(name, field.default)
                for name, field in item.configuration.items()
                if name in values or field.default is not None
            }

        existing_ids = {
            "encje": {item.name for item in blueprint.entities},
            "strony": {item.id for item in blueprint.pages},
            "role": {item.name for item in blueprint.roles},
            "workflow": {item.id for item in blueprint.workflows},
        }
        for item in new_manifests:
            exports = item.exports
            contributions = (
                ("encje", exports.entities, lambda value: value.name),
                ("strony", exports.pages, lambda value: value.id),
                ("role", exports.roles, lambda value: value.name),
                ("workflow", exports.workflows, lambda value: value.id),
            )
            for kind, values, identify in contributions:
                for value in values:
                    identifier = identify(value)
                    if identifier in existing_ids[kind]:
                        raise HTTPException(
                            status_code=409,
                            detail=(
                                f"Moduł {item.id} wymaga {kind} „{identifier}”, "
                                "która już istnieje w projekcie. Niczego nie nadpisano."
                            ),
                        )
                    existing_ids[kind].add(identifier)

        additions = [
            BlueprintModule(
                id=item.id,
                version=item.version,
                manifest_sha256=fingerprints[item.id],
                configuration=selected_configs[item.id],
                contributions=item.blueprint_contributions(),
            )
            for item in new_manifests
        ]
        configured_exports = {
            item.id: item.configured_exports(selected_configs[item.id])
            for item in new_manifests
        }
        document = blueprint.model_dump(mode="json")
        document["modules"] = [
            *document["modules"],
            *(item.model_dump(mode="json") for item in additions),
        ]
        for item in new_manifests:
            exports = configured_exports[item.id]
            document["entities"].extend(
                value.model_dump(mode="json") for value in exports.entities
            )
            document["pages"].extend(value.model_dump(mode="json") for value in exports.pages)
            document["roles"].extend(value.model_dump(mode="json") for value in exports.roles)
            document["workflows"].extend(
                value.model_dump(mode="json") for value in exports.workflows
            )

        try:
            saved = projects.save(
                project_id,
                document,
                request.expected_revision,
                f"Instalacja modułu {module_id}@{request.version}",
                allow_module_changes=True,
            )
        except ProjectNotFound as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except ProjectArchived as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        except ProjectConflict as error:
            raise HTTPException(
                status_code=409,
                detail={
                    "message": str(error),
                    "current_revision": error.current_revision,
                },
            ) from error
        except InvalidProjectBlueprint as error:
            raise HTTPException(status_code=422, detail=str(error)) from error

        return {
            **saved,
            "installed": True,
            "install_order": [{"id": item.id, "version": item.version} for item in plan],
        }

    @router.get("/{project_id}/modules/{module_id}/upgrade-plan")
    def module_upgrade_plan(
        project_id: str,
        module_id: str,
        target_version: str,
    ) -> dict[str, Any]:
        try:
            current = projects.get(project_id, include_archived=True)
        except ProjectNotFound as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        if current["project"]["archived_at"] is not None:
            raise HTTPException(status_code=409, detail="Projekt jest zarchiwizowany.")
        try:
            _, summary = prepare_module_upgrade(
                Blueprint.model_validate(current["blueprint"]),
                registry,
                module_id,
                target_version,
            )
        except ModuleUpgradeError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        return {"project_revision": current["project"]["revision"], "upgrade": summary}

    @router.post("/{project_id}/modules/{module_id}/upgrade")
    def upgrade_module(
        project_id: str,
        module_id: str,
        request: ModuleUpgradeRequest,
    ) -> dict[str, Any]:
        if not request.confirm_changes:
            raise HTTPException(
                status_code=422,
                detail="Przed aktualizacją potwierdź wyświetlony zakres zmian.",
            )
        try:
            current = projects.get(project_id, include_archived=True)
        except ProjectNotFound as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        project_summary = current["project"]
        if project_summary["archived_at"] is not None:
            raise HTTPException(status_code=409, detail="Projekt jest zarchiwizowany.")
        if project_summary["revision"] != request.expected_revision:
            raise HTTPException(
                status_code=409,
                detail={
                    "message": "Projekt zmienił się od czasu przygotowania planu aktualizacji.",
                    "current_revision": project_summary["revision"],
                },
            )

        try:
            candidate, summary = prepare_module_upgrade(
                Blueprint.model_validate(current["blueprint"]),
                registry,
                module_id,
                request.target_version,
            )
        except ModuleUpgradeError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error

        try:
            saved = projects.save(
                project_id,
                candidate.model_dump(mode="json"),
                request.expected_revision,
                f"Aktualizacja modułu {module_id}@{request.target_version}",
                allow_module_changes=True,
            )
        except ProjectNotFound as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except ProjectArchived as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        except ProjectConflict as error:
            raise HTTPException(
                status_code=409,
                detail={
                    "message": str(error),
                    "current_revision": error.current_revision,
                },
            ) from error
        except InvalidProjectBlueprint as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        return {**saved, "upgraded": True, "upgrade": summary}

    @router.put("/{project_id}/modules/{module_id}/configuration")
    def configure_module(
        project_id: str,
        module_id: str,
        request: ModuleConfigurationRequest,
    ) -> dict[str, Any]:
        try:
            current = projects.get(project_id, include_archived=True)
        except ProjectNotFound as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        project_summary = current["project"]
        if project_summary["archived_at"] is not None:
            raise HTTPException(status_code=409, detail="Projekt jest zarchiwizowany.")
        if project_summary["revision"] != request.expected_revision:
            raise HTTPException(
                status_code=409,
                detail={
                    "message": "Projekt zmienił się od ostatniego odczytu.",
                    "current_revision": project_summary["revision"],
                },
            )

        blueprint = Blueprint.model_validate(current["blueprint"])
        pin_index = next(
            (index for index, pin in enumerate(blueprint.modules) if pin.id == module_id),
            None,
        )
        if pin_index is None:
            raise HTTPException(status_code=404, detail="Moduł nie jest przypięty do projektu.")
        pin = blueprint.modules[pin_index]
        manifest = registry.get(pin.id, pin.version)
        if manifest is None or registry.fingerprint(manifest) != pin.manifest_sha256:
            raise HTTPException(
                status_code=409,
                detail=(
                    "Brakuje dokładnego zaufanego manifestu modułu; "
                    "konfiguracja jest zablokowana."
                ),
            )
        try:
            candidate, configuration = prepare_module_configuration(
                blueprint, registry, module_id, request.configuration
            )
        except ModuleConfigurationError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        except ModuleRegistryError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        if not configuration["changed"]:
            return {**current, "configured": False}
        try:
            saved = projects.save(
                project_id,
                candidate.model_dump(mode="json"),
                request.expected_revision,
                f"Konfiguracja modułu {module_id}",
                allow_module_changes=True,
            )
        except ProjectNotFound as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except ProjectArchived as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        except ProjectConflict as error:
            raise HTTPException(
                status_code=409,
                detail={"message": str(error), "current_revision": error.current_revision},
            ) from error
        except InvalidProjectBlueprint as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        return {**saved, "configured": True, "configuration_update": configuration}

    @router.get("/{project_id}/modules/{module_id}/activation-plan")
    def module_activation_plan(
        project_id: str,
        module_id: str,
        enabled: bool,
    ) -> dict[str, Any]:
        try:
            current = projects.get(project_id, include_archived=True)
        except ProjectNotFound as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        if current["project"]["archived_at"] is not None:
            raise HTTPException(status_code=409, detail="Projekt jest zarchiwizowany.")
        try:
            _, activation = prepare_module_activation(
                Blueprint.model_validate(current["blueprint"]), registry, module_id, enabled
            )
        except ModuleActivationError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        return {"project_revision": current["project"]["revision"], "activation": activation}

    @router.put("/{project_id}/modules/{module_id}/activation")
    def set_module_activation(
        project_id: str,
        module_id: str,
        request: ModuleActivationRequest,
    ) -> dict[str, Any]:
        try:
            current = projects.get(project_id, include_archived=True)
        except ProjectNotFound as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        project_summary = current["project"]
        if project_summary["archived_at"] is not None:
            raise HTTPException(status_code=409, detail="Projekt jest zarchiwizowany.")
        if project_summary["revision"] != request.expected_revision:
            raise HTTPException(
                status_code=409,
                detail={
                    "message": "Projekt zmienił się od przygotowania planu aktywacji.",
                    "current_revision": project_summary["revision"],
                },
            )
        try:
            candidate, activation = prepare_module_activation(
                Blueprint.model_validate(current["blueprint"]),
                registry,
                module_id,
                request.enabled,
            )
        except ModuleActivationError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        if not activation["changed"]:
            return {**current, "activation": activation}
        if not request.confirm_changes:
            raise HTTPException(
                status_code=422,
                detail="Przed zmianą stanu modułu potwierdź wyświetlony zakres.",
            )
        try:
            saved = projects.save(
                project_id,
                candidate.model_dump(mode="json"),
                request.expected_revision,
                f"{'Aktywacja' if request.enabled else 'Dezaktywacja'} modułu {module_id}",
                allow_module_changes=True,
            )
        except ProjectNotFound as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except ProjectArchived as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        except ProjectConflict as error:
            raise HTTPException(
                status_code=409,
                detail={"message": str(error), "current_revision": error.current_revision},
            ) from error
        except InvalidProjectBlueprint as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        return {**saved, "activation": activation}

    @router.get("/{project_id}/modules/{module_id}/detach-plan")
    def module_detach_plan(project_id: str, module_id: str) -> dict[str, Any]:
        try:
            current = projects.get(project_id, include_archived=True)
        except ProjectNotFound as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        if current["project"]["archived_at"] is not None:
            raise HTTPException(status_code=409, detail="Projekt jest zarchiwizowany.")
        try:
            _, detachment = prepare_module_detach(
                Blueprint.model_validate(current["blueprint"]), registry, module_id
            )
        except ModuleDetachError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        return {"project_revision": current["project"]["revision"], "detachment": detachment}

    @router.put("/{project_id}/modules/{module_id}/detach")
    def detach_module(
        project_id: str,
        module_id: str,
        request: ModuleDetachRequest,
    ) -> dict[str, Any]:
        try:
            current = projects.get(project_id, include_archived=True)
        except ProjectNotFound as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        project_summary = current["project"]
        if project_summary["archived_at"] is not None:
            raise HTTPException(status_code=409, detail="Projekt jest zarchiwizowany.")
        if project_summary["revision"] != request.expected_revision:
            raise HTTPException(
                status_code=409,
                detail={
                    "message": "Projekt zmienił się od przygotowania planu odłączenia.",
                    "current_revision": project_summary["revision"],
                },
            )
        try:
            candidate, detachment = prepare_module_detach(
                Blueprint.model_validate(current["blueprint"]), registry, module_id
            )
        except ModuleDetachError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        if not request.confirm_changes:
            raise HTTPException(
                status_code=422,
                detail="Przed odłączeniem potwierdź wyświetlony zakres.",
            )
        try:
            saved = projects.save(
                project_id,
                candidate.model_dump(mode="json"),
                request.expected_revision,
                f"Odłączenie modułu {module_id}; wkłady Blueprintu i dane zachowane",
                allow_module_changes=True,
            )
        except ProjectNotFound as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except ProjectArchived as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        except ProjectConflict as error:
            raise HTTPException(
                status_code=409,
                detail={"message": str(error), "current_revision": error.current_revision},
            ) from error
        except InvalidProjectBlueprint as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        return {**saved, "detachment": detachment}

    return router
