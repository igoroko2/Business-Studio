"""Read-only Studio API for the trusted declarative module catalog."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from core.module_registry import ModuleRegistry, ModuleRegistryError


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
