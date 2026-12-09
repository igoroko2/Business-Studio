"""Read-only API for the declarative integration catalog."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from core.integrations import IntegrationRegistry


def create_integrations_router(registry: IntegrationRegistry) -> APIRouter:
    router = APIRouter(prefix="/api/integrations", tags=["integrations"])

    @router.get("")
    def list_integrations() -> dict[str, object]:
        return {
            "integrations": [
                {
                    **item.model_dump(mode="json"),
                    "manifest_sha256": registry.fingerprint(item),
                }
                for item in registry.list()
            ],
            "executable_code_loaded": False,
            "credentials_included": False,
        }

    @router.get("/{integration_id}/{version}")
    def get_integration(integration_id: str, version: str) -> dict[str, object]:
        manifest = registry.get(integration_id, version)
        if manifest is None:
            raise HTTPException(status_code=404, detail="Nie znaleziono wersji integracji.")
        return {
            "manifest": {
                **manifest.model_dump(mode="json"),
                "manifest_sha256": registry.fingerprint(manifest),
            }
        }

    return router
