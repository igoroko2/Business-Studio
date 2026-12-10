"""Bounded HTTP API for exporting and importing safe Blueprint template packages."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from core.blueprint import Blueprint
from core.module_registry import ModuleRegistry
from core.template_packages import (
    MAX_TEMPLATE_PACKAGE_BYTES,
    MAX_TEMPLATE_REQUEST_BYTES,
    PortableTemplatePackage,
    TemplatePackageError,
    build_template_package,
    validate_template_package,
)
from studio.projects import InvalidProjectBlueprint, ProjectNotFound, ProjectStore


class TemplateExportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=1000)
    confirm_review: bool

    @model_validator(mode="after")
    def require_review(self) -> TemplateExportRequest:
        if not self.name.strip():
            raise ValueError("Nazwa szablonu nie może być pusta.")
        if not self.confirm_review:
            raise ValueError("Przed eksportem potwierdź przegląd konfiguracji.")
        return self


class ProjectFromPackageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    project_name: str = Field(min_length=1, max_length=120)
    package: PortableTemplatePackage
    confirm_review: bool

    @model_validator(mode="after")
    def reject_blank_name(self) -> ProjectFromPackageRequest:
        if not self.project_name.strip():
            raise ValueError("Nazwa projektu nie może być pusta.")
        if not self.confirm_review:
            raise ValueError("Przed importem potwierdź przegląd pakietu.")
        return self


def create_template_packages_router(
    projects: ProjectStore,
    module_registry: ModuleRegistry,
) -> APIRouter:
    router = APIRouter(tags=["Portable project templates"])

    @router.post("/api/projects/{project_id}/template-package/export")
    def export_project_template(
        project_id: str,
        request: TemplateExportRequest,
    ) -> dict[str, object]:
        try:
            project = projects.get(project_id)
        except ProjectNotFound as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        try:
            blueprint = Blueprint.model_validate(project["blueprint"])
            package, redactions = build_template_package(
                blueprint,
                name=request.name,
                description=request.description,
            )
            # Never hand out a package that import would reject, e.g. a legacy pin without
            # a trusted contribution inventory or a pin whose manifest is unavailable.
            validate_template_package(package, module_registry)
        except (ValidationError, TemplatePackageError, RecursionError) as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        response = {"package": package.model_dump(mode="json"), "redactions": redactions}
        if (
            len(json.dumps(response, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
            > MAX_TEMPLATE_PACKAGE_BYTES
        ):
            raise HTTPException(status_code=413, detail="Pakiet szablonu przekracza limit 2 MiB.")
        return response

    @router.post("/api/projects/from-template-package", status_code=201)
    async def create_project_from_template_package(request: Request) -> dict[str, Any]:
        body = await _bounded_body(request)
        try:
            raw: object = json.loads(body, object_pairs_hook=_reject_duplicate_keys)
            parsed = ProjectFromPackageRequest.model_validate(raw)
        except (
            json.JSONDecodeError,
            UnicodeDecodeError,
            ValueError,
            ValidationError,
            RecursionError,
        ) as error:
            raise HTTPException(
                status_code=422,
                detail="Plik nie jest poprawnym pakietem szablonu Business Studio v1.",
            ) from error
        package_size = len(parsed.package.model_dump_json().encode("utf-8"))
        if package_size > MAX_TEMPLATE_PACKAGE_BYTES:
            raise HTTPException(status_code=413, detail="Pakiet szablonu przekracza limit 2 MiB.")
        try:
            blueprint = validate_template_package(parsed.package, module_registry)
            document = blueprint.model_dump(mode="json")
            document["meta"]["name"] = parsed.project_name.strip()
            imported_blueprint = Blueprint.model_validate(document)
            created = projects.create(
                imported_blueprint.model_dump(mode="json"),
                "Utworzenie projektu z pakietu szablonu v1",
            )
        except TemplatePackageError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        except (InvalidProjectBlueprint, ValidationError, RecursionError) as error:
            raise HTTPException(
                status_code=422, detail="Blueprint pakietu nie jest poprawny."
            ) from error
        return {**created, "template": {"format_version": 1}}

    return router


async def _bounded_body(request: Request) -> bytes:
    declared_length = request.headers.get("content-length")
    if declared_length is not None:
        try:
            if int(declared_length) > MAX_TEMPLATE_REQUEST_BYTES:
                raise HTTPException(
                    status_code=413, detail="Pakiet szablonu przekracza limit 2 MiB."
                )
        except ValueError as error:
            raise HTTPException(status_code=400, detail="Nieprawidłowy Content-Length.") from error
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_TEMPLATE_REQUEST_BYTES:
            raise HTTPException(status_code=413, detail="Pakiet szablonu przekracza limit 2 MiB.")
        chunks.append(chunk)
    return b"".join(chunks)


def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Pakiet szablonu zawiera powtórzony klucz JSON.")
        result[key] = value
    return result
