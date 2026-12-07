"""FastAPI routes for a Blueprint-driven Runtime instance."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError

from core.blueprint import Action, Blueprint, Scope
from runtime.permissions import (
    PermissionDenied,
    RuntimePrincipal,
    authorize,
    can_access_page,
)
from runtime.records import RecordNotFound, RecordStore, RecordValidationError
from runtime.schema import apply_schema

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


def create_runtime_router(config: RuntimeConfig) -> APIRouter:
    router = APIRouter(prefix="/api/runtime", tags=["Runtime"])
    store = RecordStore(config.blueprint, config.engine)
    principal = Depends(config.principal_dependency)

    @router.get("/blueprint")
    def get_blueprint(active: RuntimePrincipal = principal) -> dict[str, Any]:
        role = next((item for item in config.blueprint.roles if item.name == active.role), None)
        if role is None:
            raise HTTPException(
                status_code=403,
                detail="Rola użytkownika nie istnieje w Blueprincie.",
            )
        document = config.blueprint.model_dump(mode="json")
        document["pages"] = [
            page.model_dump(mode="json")
            for page in config.blueprint.pages
            if can_access_page(config.blueprint, active, page.id)
        ]
        return document

    @router.get("/{entity}")
    def list_records(
        entity: str,
        active: RuntimePrincipal = principal,
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
    ) -> list[dict[str, Any]]:
        _entity_or_404(config.blueprint, entity)
        scope = _scope(config.blueprint, active, entity, Action.READ)
        try:
            return store.list(entity, active, scope, limit=limit, offset=offset)
        except PermissionDenied as error:
            raise HTTPException(status_code=403, detail=str(error)) from error

    @router.post("/{entity}", status_code=status.HTTP_201_CREATED)
    def create_record(
        entity: str,
        payload: Annotated[dict[str, Any], Body()],
        active: RuntimePrincipal = principal,
    ) -> dict[str, Any]:
        _entity_or_404(config.blueprint, entity)
        scope = _scope(config.blueprint, active, entity, Action.CREATE)
        if scope is Scope.OWN and active.user_id is None:
            raise HTTPException(
                status_code=403,
                detail="Uprawnienie own wymaga identyfikatora użytkownika.",
            )
        try:
            return store.create(entity, payload, active)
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
        _entity_or_404(config.blueprint, entity)
        scope = _scope(config.blueprint, active, entity, Action.READ)
        try:
            return store.get(entity, record_id, active, scope)
        except (RecordNotFound, PermissionDenied) as error:
            raise _not_found(error) from error

    @router.patch("/{entity}/{record_id}")
    def update_record(
        entity: str,
        record_id: int,
        payload: Annotated[dict[str, Any], Body()],
        active: RuntimePrincipal = principal,
    ) -> dict[str, Any]:
        _entity_or_404(config.blueprint, entity)
        scope = _scope(config.blueprint, active, entity, Action.UPDATE)
        try:
            return store.update(entity, record_id, payload, active, scope)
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
        _entity_or_404(config.blueprint, entity)
        scope = _scope(config.blueprint, active, entity, Action.DELETE)
        try:
            store.delete(entity, record_id, active, scope)
        except (RecordNotFound, PermissionDenied) as error:
            raise _not_found(error) from error
        except IntegrityError as error:
            raise HTTPException(
                status_code=409,
                detail="Rekord jest używany przez inną encję i nie może zostać usunięty.",
            ) from error
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    return router


def prepare_runtime(config: RuntimeConfig) -> None:
    """Applies Blueprint schema migrations before Runtime starts serving."""
    apply_schema(config.engine, config.blueprint)
