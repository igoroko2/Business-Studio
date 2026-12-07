"""Backend-side RBAC for Runtime records and page visibility."""

from __future__ import annotations

from dataclasses import dataclass

from core.blueprint import Action, Blueprint, Role, Scope


class PermissionDenied(PermissionError):
    """The active Blueprint role does not allow the requested operation."""


@dataclass(frozen=True)
class RuntimePrincipal:
    """Identity supplied by the host application's authentication layer."""

    role: str
    user_id: str | None


def get_role(blueprint: Blueprint, principal: RuntimePrincipal) -> Role:
    role = next((item for item in blueprint.roles if item.name == principal.role), None)
    if role is None:
        raise PermissionDenied("Rola użytkownika nie istnieje w Blueprincie.")
    return role


def authorize(
    blueprint: Blueprint,
    principal: RuntimePrincipal,
    entity: str,
    action: Action,
) -> Scope:
    """Returns the permitted record scope or raises; admins bypass entity rules."""
    role = get_role(blueprint, principal)
    if role.admin:
        return Scope.ALL

    matches = [
        permission
        for permission in role.permissions
        if permission.entity == entity and action in permission.actions
    ]
    if not matches:
        raise PermissionDenied(f"Brak uprawnienia {action.value} dla encji {entity!r}.")
    if any(permission.scope is Scope.ALL for permission in matches):
        return Scope.ALL
    return Scope.OWN


def assert_record_owner(
    principal: RuntimePrincipal,
    scope: Scope,
    owner_id: str | None,
) -> None:
    if scope is Scope.OWN and (principal.user_id is None or owner_id != principal.user_id):
        raise PermissionDenied("Rekord jest poza zakresem danych użytkownika.")


def can_access_page(blueprint: Blueprint, principal: RuntimePrincipal, page_id: str) -> bool:
    role = get_role(blueprint, principal)
    return role.admin or role.pages is None or page_id in role.pages

