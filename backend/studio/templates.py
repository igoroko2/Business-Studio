"""Read-only template catalog and safe creation of new project drafts."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from core.template_registry import TemplateManifestError, TemplateRegistry
from studio.projects import InvalidProjectBlueprint, ProjectStore


class ProjectFromTemplateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    template_id: str = Field(min_length=1, max_length=128)
    template_version: str = Field(min_length=1, max_length=128)
    project_name: str = Field(min_length=1, max_length=120)

    @model_validator(mode="after")
    def reject_blank_name(self) -> ProjectFromTemplateRequest:
        if not self.project_name.strip():
            raise ValueError("Nazwa projektu nie może być pusta.")
        return self


def create_templates_router(registry: TemplateRegistry, projects: ProjectStore) -> APIRouter:
    router = APIRouter(tags=["Project templates"])

    @router.get("/api/templates")
    def list_templates() -> dict[str, object]:
        entries = []
        for manifest in registry.list():
            try:
                entry = registry.summary(manifest)
            except TemplateManifestError as error:
                entry = {
                    "manifest": manifest.model_dump(mode="json"),
                    "installable": False,
                    "unavailable_reason": str(error),
                    "module_count": 0,
                    "entity_count": 0,
                    "page_count": 0,
                    "role_count": 0,
                    "workflow_count": 0,
                    "changes_data": False,
                }
            entries.append(entry)
        return {"templates": entries}

    @router.get("/api/templates/{template_id}/{version}")
    def get_template(template_id: str, version: str) -> dict[str, object]:
        manifest = registry.get(template_id, version)
        if manifest is None:
            raise HTTPException(status_code=404, detail="Nie znaleziono wersji szablonu.")
        try:
            return registry.summary(manifest)
        except TemplateManifestError as error:
            return {
                "manifest": manifest.model_dump(mode="json"),
                "installable": False,
                "unavailable_reason": str(error),
                "module_count": 0,
                "entity_count": 0,
                "page_count": 0,
                "role_count": 0,
                "workflow_count": 0,
                "changes_data": False,
            }

    @router.get("/api/templates/{template_id}/{version}/plan")
    def template_plan(template_id: str, version: str) -> dict[str, object]:
        manifest = registry.get(template_id, version)
        if manifest is None:
            raise HTTPException(status_code=404, detail="Nie znaleziono wersji szablonu.")
        try:
            plan = registry.dependency_plan(manifest)
            blueprint = registry.blueprint(manifest, plan=plan)
        except TemplateManifestError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        return {
            "template_id": manifest.id,
            "template_version": manifest.version,
            "modules": [{"id": module.id, "version": module.version} for module in plan],
            "entities": [entity.name for entity in blueprint.entities],
            "pages": [{"id": page.id, "title": page.title} for page in blueprint.pages],
            "roles": [{"name": role.name, "label": role.label} for role in blueprint.roles],
            "workflow_count": len(blueprint.workflows),
            "changes_data": False,
            "creates_project": True,
        }

    @router.post("/api/projects/from-template", status_code=201)
    def create_project_from_template(request: ProjectFromTemplateRequest) -> dict[str, object]:
        manifest = registry.get(request.template_id, request.template_version)
        if manifest is None:
            raise HTTPException(status_code=404, detail="Nie znaleziono wersji szablonu.")
        try:
            plan = registry.dependency_plan(manifest)
            blueprint = registry.blueprint(
                manifest,
                project_name=request.project_name.strip(),
                plan=plan,
            )
            created = projects.create(
                blueprint.model_dump(mode="json"),
                f"Utworzenie projektu z szablonu {manifest.id}@{manifest.version}",
            )
        except TemplateManifestError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        except InvalidProjectBlueprint as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        return {
            **created,
            "template": {"id": manifest.id, "version": manifest.version},
        }

    return router
