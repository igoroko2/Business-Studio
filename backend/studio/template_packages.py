"""Bounded HTTP API for exporting and importing safe Blueprint template packages."""

from __future__ import annotations

import hashlib
import hmac
import json
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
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
from studio.projects import (
    ImportedTemplateCatalogFull,
    InvalidProjectBlueprint,
    ProjectNotFound,
    ProjectStore,
)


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


TEMPLATE_CATALOG_CATEGORIES = ("CRM", "Sprzedaż", "Serwis", "Magazyn", "Projekty", "Inne")


class TemplateCatalogImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    package: PortableTemplatePackage
    category: str = Field(min_length=1, max_length=64)
    confirm_review: bool

    @model_validator(mode="after")
    def validate_review_and_category(self) -> TemplateCatalogImportRequest:
        if not self.confirm_review:
            raise ValueError("Przed zapisaniem potwierdź przegląd pakietu.")
        if self.category not in TEMPLATE_CATALOG_CATEGORIES:
            raise ValueError("Wybierz kategorię z dostępnej listy.")
        return self


class ProjectFromCatalogRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    project_name: str = Field(min_length=1, max_length=120)

    @model_validator(mode="after")
    def reject_blank_name(self) -> ProjectFromCatalogRequest:
        if not self.project_name.strip():
            raise ValueError("Nazwa projektu nie może być pusta.")
        return self


def _stored_package(record: dict[str, Any]) -> PortableTemplatePackage:
    encoded = record["package_json"]
    digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
    if not hmac.compare_digest(digest, record["package_sha256"]):
        raise TemplatePackageError("Zapisany pakiet szablonu nie przeszedł kontroli integralności.")
    raw = json.loads(encoded, object_pairs_hook=_reject_duplicate_keys)
    return PortableTemplatePackage.model_validate(raw)


def _imported_template_summary(
    record: dict[str, Any],
    module_registry: ModuleRegistry,
) -> dict[str, Any]:
    summary: dict[str, Any] = {
        "id": record["id"],
        "name": record["name"],
        "category": record["category"],
        "version": f"Pakiet v{record['format_version']}",
        "format_version": record["format_version"],
        "created_at": record["created_at"],
        "description": "",
        "compatible": False,
        "unavailable_reason": "Pakiet wymaga ponownej walidacji lub zgodnej wersji modułów.",
        "module_versions": [],
        "entity_count": 0,
        "page_count": 0,
        "role_count": 0,
        "workflow_count": 0,
        "changes_data": False,
    }
    try:
        package = _stored_package(record)
        blueprint = validate_template_package(package, module_registry)
    except (ValueError, ValidationError, RecursionError):
        return summary
    summary.update(
        {
            "description": package.description,
            "compatible": True,
            "unavailable_reason": None,
            "module_versions": [
                {"id": module.id, "version": module.version}
                for module in blueprint.modules
            ],
            "entity_count": len(blueprint.entities),
            "page_count": len(blueprint.pages),
            "role_count": len(blueprint.roles),
            "workflow_count": len(blueprint.workflows),
        }
    )
    return summary


def create_template_packages_router(
    projects: ProjectStore,
    module_registry: ModuleRegistry,
) -> APIRouter:
    router = APIRouter(tags=["Portable project templates"])

    @router.get("/api/template-catalog/imported")
    def list_imported_templates() -> dict[str, object]:
        return {
            "templates": [
                _imported_template_summary(record, module_registry)
                for record in projects.imported_templates()
            ]
        }

    @router.post("/api/template-catalog/imported", status_code=201)
    async def save_imported_template(request: Request) -> dict[str, object]:
        body = await _bounded_body(request)
        try:
            raw: object = json.loads(body, object_pairs_hook=_reject_duplicate_keys)
            query_category = request.query_params.get("category")
            query_confirm = request.query_params.get("confirm_review")
            if query_category is not None or query_confirm is not None:
                if query_category is None or query_confirm != "true":
                    raise ValueError(
                        "Przed zapisaniem potwierdź przegląd pakietu i wybierz kategorię."
                    )
                raw = {
                    "package": raw,
                    "category": query_category,
                    "confirm_review": True,
                }
            parsed = TemplateCatalogImportRequest.model_validate(raw)
        except (
            json.JSONDecodeError,
            UnicodeDecodeError,
            ValueError,
            ValidationError,
            RecursionError,
        ) as error:
            raise HTTPException(
                status_code=422,
                detail="Pakiet lub dane katalogu nie są poprawne.",
            ) from error
        package_size = len(parsed.package.model_dump_json().encode("utf-8"))
        if package_size > MAX_TEMPLATE_PACKAGE_BYTES:
            raise HTTPException(status_code=413, detail="Pakiet szablonu przekracza limit 2 MiB.")
        try:
            validate_template_package(parsed.package, module_registry)
            record = projects.add_imported_template(
                name=parsed.package.name,
                category=parsed.category,
                package=parsed.package.model_dump(mode="json"),
            )
        except TemplatePackageError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        except ImportedTemplateCatalogFull as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        return _imported_template_summary(record, module_registry)

    @router.post("/api/template-catalog/imported/{template_id}/projects", status_code=201)
    def create_project_from_imported_template(
        template_id: str,
        request: ProjectFromCatalogRequest,
    ) -> dict[str, Any]:
        record = projects.imported_template(template_id)
        if record is None:
            raise HTTPException(status_code=404, detail="Nie znaleziono szablonu w katalogu.")
        try:
            package = _stored_package(record)
            blueprint = validate_template_package(package, module_registry)
            document = blueprint.model_dump(mode="json")
            document["meta"]["name"] = request.project_name.strip()
            created = projects.create(
                document, f"Utworzenie projektu z katalogu szablonów {template_id}"
            )
        except (ValueError, RecursionError) as error:
            raise HTTPException(
                status_code=409, detail="Zapisany szablon nie jest już kompatybilny."
            ) from error
        except InvalidProjectBlueprint as error:
            raise HTTPException(
                status_code=422, detail="Blueprint szablonu nie jest poprawny."
            ) from error
        return {
            **created,
            "template": {"catalog_id": template_id, "format_version": package.format_version},
        }

    @router.delete("/api/template-catalog/imported/{template_id}", status_code=204)
    def delete_imported_template(template_id: str) -> Response:
        if not projects.delete_imported_template(template_id):
            raise HTTPException(status_code=404, detail="Nie znaleziono szablonu w katalogu.")
        return Response(status_code=204)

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
