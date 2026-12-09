"""FastAPI routes for a Blueprint-driven Runtime instance."""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError

from core.blueprint import Action, Blueprint, Scope, Workflow
from runtime.licensing import LicenseManager, LicenseVerificationError
from runtime.modules import active_runtime_blueprint
from runtime.permissions import (
    PermissionDenied,
    RuntimePrincipal,
    authorize,
    can_access_page,
)
from runtime.records import RecordNotFound, RecordStore, RecordValidationError
from runtime.schema import apply_schema
from runtime.workflows import WorkflowExecutor, ensure_workflow_log_table

PrincipalDependency = Callable[..., RuntimePrincipal]


def principal_from_request(request: Request) -> RuntimePrincipal:
    """Reads identity installed by the host's authentication middleware.

    Runtime never trusts a role or user identifier supplied directly in a
    request header. The host must authenticate the user and place a
    ``RuntimePrincipal`` on ``request.state.runtime_principal``.
    """
    principal = getattr(request.state, "runtime_principal", None)
    if not isinstance(principal, RuntimePrincipal):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Wymagane logowanie.")
    return principal


@dataclass(frozen=True)
class RuntimeConfig:
    blueprint: Blueprint
    engine: Engine
    principal_dependency: PrincipalDependency = principal_from_request
    migrate_on_startup: bool = True
    integrations: Mapping[str, Callable[[dict[str, Any], RuntimePrincipal], Any]] | None = None
    license_manager: LicenseManager | None = None
    workflow_activation_file: Path | None = None

    @property
    def effective_blueprint(self) -> Blueprint:
        return active_runtime_blueprint(self.blueprint)


def _entity_or_404(blueprint: Blueprint, entity_name: str) -> None:
    if blueprint.entity(entity_name) is None:
        raise HTTPException(status_code=404, detail="Nie znaleziono encji.")


def _scope(blueprint: Blueprint, principal: RuntimePrincipal, entity: str, action: Action) -> Scope:
    try:
        return authorize(blueprint, principal, entity, action)
    except PermissionDenied as error:
        raise HTTPException(status_code=403, detail=str(error)) from error


def _not_found(error: Exception) -> HTTPException:
    return HTTPException(status_code=404, detail="Nie znaleziono rekordu.")


MAX_MANUAL_WORKFLOW_BODY_BYTES = 32_768
MAX_MANUAL_WORKFLOW_TEXT_LENGTH = 5_000


def _manual_workflow_parameters(raw: bytes, workflow: Workflow) -> dict[str, Any]:
    if len(raw) > MAX_MANUAL_WORKFLOW_BODY_BYTES:
        raise HTTPException(status_code=413, detail="Dane wejściowe workflow przekraczają limit.")
    if not raw:
        payload: Any = {}
    else:
        try:
            payload = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise HTTPException(
                status_code=400, detail="Oczekiwano poprawnego dokumentu JSON."
            ) from error
    if not isinstance(payload, dict) or set(payload) - {"parameters"}:
        raise HTTPException(
            status_code=422, detail="Nieprawidłowy format danych wejściowych workflow."
        )
    values = payload.get("parameters", {})
    if not isinstance(values, dict) or len(values) > 25:
        raise HTTPException(status_code=422, detail="Nieprawidłowa lista parametrów workflow.")

    declared = {parameter.name: parameter for parameter in workflow.trigger.parameters}
    unknown = set(values) - declared.keys()
    if unknown:
        raise HTTPException(
            status_code=422, detail="Przekazano niezadeklarowany parametr workflow."
        )
    missing = {
        parameter.name
        for parameter in workflow.trigger.parameters
        if parameter.required and parameter.name not in values
    }
    if missing:
        raise HTTPException(status_code=422, detail="Brakuje wymaganego parametru workflow.")

    for name, value in values.items():
        parameter = declared[name]
        if parameter.type == "text":
            valid = isinstance(value, str) and len(value) <= MAX_MANUAL_WORKFLOW_TEXT_LENGTH
        elif parameter.type == "date":
            if isinstance(value, str):
                try:
                    date.fromisoformat(value)
                    valid = True
                except ValueError:
                    valid = False
            else:
                valid = False
        elif parameter.type == "number":
            try:
                valid = (
                    not isinstance(value, bool)
                    and isinstance(value, int | float)
                    and math.isfinite(value)
                )
            except OverflowError:
                valid = False
        else:
            valid = isinstance(value, bool)
        if not valid:
            raise HTTPException(
                status_code=422,
                detail=f"Wartość parametru {name!r} ma niezgodny typ lub format.",
            )
    return values


def create_runtime_router(config: RuntimeConfig) -> APIRouter:
    router = APIRouter(prefix="/api/runtime", tags=["Runtime"])
    blueprint = config.effective_blueprint
    store = RecordStore(blueprint, config.engine)
    workflows = WorkflowExecutor(blueprint, config.engine, config.integrations)
    principal = Depends(config.principal_dependency)

    @router.get("/license")
    def license_status() -> dict[str, Any]:
        if config.license_manager is None:
            return {"status": "not_configured", "read_only": False}
        return config.license_manager.current_status().to_dict()

    @router.get("/license/history")
    def license_history(active: RuntimePrincipal = principal) -> list[dict[str, str]]:
        if config.license_manager is None:
            return []
        role = next((item for item in blueprint.roles if item.name == active.role), None)
        if role is None or not role.admin:
            raise HTTPException(
                status_code=403,
                detail="Historia licencji jest dostępna dla administratora.",
            )
        return config.license_manager.history()

    @router.post("/license")
    def install_license(
        document: Annotated[dict[str, Any], Body()],
        active: RuntimePrincipal = principal,
    ) -> dict[str, Any]:
        if config.license_manager is None:
            raise HTTPException(status_code=404, detail="Moduł licencji nie jest skonfigurowany.")
        role = next((item for item in blueprint.roles if item.name == active.role), None)
        if role is None or not role.admin:
            raise HTTPException(status_code=403, detail="Licencję może aktywować administrator.")
        try:
            return config.license_manager.install(document).to_dict()
        except LicenseVerificationError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error

    @router.get("/blueprint")
    def get_blueprint(active: RuntimePrincipal = principal) -> dict[str, Any]:
        role = next((item for item in blueprint.roles if item.name == active.role), None)
        if role is None:
            raise HTTPException(
                status_code=403,
                detail="Rola użytkownika nie istnieje w Blueprincie.",
            )
        document = blueprint.model_dump(mode="json")
        accessible_pages = [
            page for page in blueprint.pages
            if can_access_page(blueprint, active, page.id)
        ]
        visible_menu_page_ids = {page.id for page in accessible_pages if page.in_menu}
        page_documents = []
        for page in accessible_pages:
            page_document = page.model_dump(mode="json")
            if page_document["menu_parent_id"] not in visible_menu_page_ids:
                page_document["menu_parent_id"] = None
            page_documents.append(page_document)
        document["pages"] = page_documents
        return document

    @router.get("/workflows/runs")
    def workflow_runs(
        active: RuntimePrincipal = principal,
        limit: int = Query(default=50, ge=1, le=100),
    ) -> list[dict[str, Any]]:
        role = next((item for item in blueprint.roles if item.name == active.role), None)
        if role is None or not role.admin:
            raise HTTPException(
                status_code=403, detail="Logi workflow są dostępne dla administratora."
            )
        return workflows.list_runs(limit=limit)

    @router.get("/{entity}")
    def list_records(
        entity: str,
        response: Response,
        active: RuntimePrincipal = principal,
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
        search: str | None = Query(default=None, max_length=200),
        search_field: Annotated[list[str] | None, Query()] = None,
        filter_field: str | None = Query(default=None),
        filter_operator: Literal["contains", "equals"] = Query(default="contains"),
        filter_value: str | None = Query(default=None, max_length=1000),
        sort_field: str | None = Query(default=None),
        sort_order: Literal["asc", "desc"] = Query(default="asc"),
        record_ids: Annotated[list[int] | None, Query(alias="record_id")] = None,
    ) -> list[dict[str, Any]]:
        _entity_or_404(blueprint, entity)
        scope = _scope(blueprint, active, entity, Action.READ)
        if record_ids is not None and len(record_ids) > 200:
            raise HTTPException(status_code=422, detail="Wyszukiwanie rekordów przekracza limit.")
        try:
            records, total = store.query(
                entity,
                active,
                scope,
                limit=limit,
                offset=offset,
                search=search,
                search_fields=search_field,
                filter_field=filter_field,
                filter_operator=filter_operator,
                filter_value=filter_value,
                sort_field=sort_field,
                sort_order=sort_order,
                record_ids=record_ids,
            )
            response.headers["X-Total-Count"] = str(total)
            return records
        except RecordValidationError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        except PermissionDenied as error:
            raise HTTPException(status_code=403, detail=str(error)) from error

    @router.post("/{entity}", status_code=status.HTTP_201_CREATED)
    def create_record(
        entity: str,
        payload: Annotated[dict[str, Any], Body()],
        active: RuntimePrincipal = principal,
    ) -> dict[str, Any]:
        _entity_or_404(blueprint, entity)
        scope = _scope(blueprint, active, entity, Action.CREATE)
        if scope is Scope.OWN and active.user_id is None:
            raise HTTPException(
                status_code=403,
                detail="Uprawnienie own wymaga identyfikatora użytkownika.",
            )
        try:
            record = store.create(entity, payload, active)
            workflows.dispatch("record.created", entity, record, active)
            return record
        except RecordValidationError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        except IntegrityError as error:
            raise HTTPException(
                status_code=409,
                detail="Rekord narusza ograniczenia modelu danych.",
            ) from error

    @router.get("/{entity}/{record_id}")
    def get_record(
        entity: str,
        record_id: int,
        active: RuntimePrincipal = principal,
    ) -> dict[str, Any]:
        _entity_or_404(blueprint, entity)
        scope = _scope(blueprint, active, entity, Action.READ)
        try:
            return store.get(entity, record_id, active, scope)
        except (RecordNotFound, PermissionDenied) as error:
            raise _not_found(error) from error

    @router.get("/{entity}/{record_id}/history")
    def record_history(
        entity: str,
        record_id: int,
        response: Response,
        limit: Annotated[int, Query(ge=1, le=100)] = 50,
        offset: Annotated[int, Query(ge=0, le=5000)] = 0,
        active: RuntimePrincipal = principal,
    ) -> list[dict[str, Any]]:
        _entity_or_404(blueprint, entity)
        scope = _scope(blueprint, active, entity, Action.READ)
        try:
            entries, total = store.history(
                entity, record_id, active, scope, limit=limit, offset=offset
            )
        except (RecordNotFound, PermissionDenied) as error:
            raise _not_found(error) from error
        response.headers["X-Total-Count"] = str(total)
        return entries

    @router.patch("/{entity}/{record_id}")
    def update_record(
        entity: str,
        record_id: int,
        payload: Annotated[dict[str, Any], Body()],
        active: RuntimePrincipal = principal,
    ) -> dict[str, Any]:
        _entity_or_404(blueprint, entity)
        scope = _scope(blueprint, active, entity, Action.UPDATE)
        try:
            record = store.update(entity, record_id, payload, active, scope)
            workflows.dispatch("record.updated", entity, record, active)
            return record
        except RecordValidationError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        except (RecordNotFound, PermissionDenied) as error:
            raise _not_found(error) from error
        except IntegrityError as error:
            raise HTTPException(
                status_code=409,
                detail="Rekord narusza ograniczenia modelu danych.",
            ) from error

    @router.delete("/{entity}/{record_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_record(
        entity: str,
        record_id: int,
        active: RuntimePrincipal = principal,
    ) -> Response:
        _entity_or_404(blueprint, entity)
        scope = _scope(blueprint, active, entity, Action.DELETE)
        try:
            deleted = store.get(entity, record_id, active, scope)
            store.delete(entity, record_id, active, scope)
            workflows.dispatch("record.deleted", entity, deleted, active)
        except (RecordNotFound, PermissionDenied) as error:
            raise _not_found(error) from error
        except IntegrityError as error:
            raise HTTPException(
                status_code=409,
                detail="Rekord jest używany przez inną encję i nie może zostać usunięty.",
            ) from error
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @router.post("/workflows/{workflow_id}/run")
    async def run_workflow(
        workflow_id: str,
        request: Request,
        active: RuntimePrincipal = principal,
    ) -> dict[str, Any]:
        role = next((item for item in blueprint.roles if item.name == active.role), None)
        if role is None or not role.admin:
            raise HTTPException(
                status_code=403, detail="Workflow może ręcznie uruchomić administrator."
            )
        workflow = next(
            (item for item in blueprint.workflows if item.id == workflow_id), None
        )
        if workflow is None or not workflow.enabled or workflow.trigger.event != "manual":
            raise HTTPException(status_code=404, detail="Nie znaleziono aktywnego workflow manual.")
        raw_body = bytearray()
        async for chunk in request.stream():
            raw_body.extend(chunk)
            if len(raw_body) > MAX_MANUAL_WORKFLOW_BODY_BYTES:
                raise HTTPException(
                    status_code=413, detail="Dane wejściowe workflow przekraczają limit."
                )
        if (
            raw_body
            and request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
            != "application/json"
        ):
            raise HTTPException(
                status_code=415, detail="Dane wejściowe workflow muszą być w formacie JSON."
            )
        parameters = _manual_workflow_parameters(bytes(raw_body), workflow)
        result = workflows.dispatch(
            "manual",
            None,
            None,
            active,
            workflow_id=workflow_id,
            trigger_params=parameters,
        )
        return result[0] if result else {"workflow_id": workflow_id, "status": "skipped"}

    return router


def prepare_runtime(config: RuntimeConfig) -> None:
    """Applies Blueprint schema migrations before Runtime starts serving."""
    apply_schema(config.engine, config.effective_blueprint)
    ensure_workflow_log_table(config.engine)
