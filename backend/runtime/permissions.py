"""Backend-side RBAC for Runtime records and page visibility."""

from __future__ import annotations

from dataclasses import dataclass

from core.blueprint import Action, Blueprint, Role, Scope


class PermissionDenied(PermissionError):
    """The active Blueprint role does not allow the requested operation."""


@dataclass(frozen=True)
class RuntimePermissionOverride:
    """An account-specific permission decision layered over its Blueprint role."""

    resource_type: str
    resource_name: str
    action: str
    effect: str
    scope: str | None = None


@dataclass(frozen=True)
class RuntimePrincipal:
    """Identity supplied by the host application's authentication layer."""

    role: str
    user_id: str | None
    permission_overrides: tuple[RuntimePermissionOverride, ...] = ()
    account_backed: bool = False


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

    override = next(
        (
            item
            for item in principal.permission_overrides
            if item.resource_type == "entity"
            and item.resource_name == entity
            and item.action == action.value
        ),
        None,
    )
    if override is not None:
        if override.effect == "deny":
            raise PermissionDenied(
                f"Brak indywidualnego uprawnienia {action.value} dla encji {entity!r}."
            )
        if override.effect == "allow" and override.scope in {Scope.ALL.value, Scope.OWN.value}:
            return Scope(override.scope)
        # Invalid persisted rules fail closed; API validation and DB constraints should
        # prevent these, but authorization must remain safe if storage is corrupted.
        raise PermissionDenied(f"Nieprawidłowa indywidualna reguła dla encji {entity!r}.")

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
    if role.admin:
        return True
    override = next(
        (
            item
            for item in principal.permission_overrides
            if item.resource_type == "page"
            and item.resource_name == page_id
            and item.action == "access"
        ),
        None,
    )
    if override is not None:
        return override.effect == "allow"
    return role.pages is None or page_id in role.pages


def authorize_integration(
    blueprint: Blueprint, principal: RuntimePrincipal, required: list[str]
) -> None:
    """#246: enforce manifest ``required_permissions`` in the trusted call layer.

    Maps the closed capability set onto the existing principal; an unknown name is
    refused, so a newer manifest cannot widen access on an older Runtime.
    """
    from core.integrations import SUPPORTED_INTEGRATION_PERMISSIONS

    if not required:
        return
    role = get_role(blueprint, principal)
    for permission in required:
        if permission not in SUPPORTED_INTEGRATION_PERMISSIONS:
            raise PermissionDenied(
                f"Runtime nie obsługuje uprawnienia integracji {permission!r}."
            )
        if permission == "runtime_admin" and not role.admin:
            raise PermissionDenied("Akcja integracji wymaga roli administratora.")
        if permission == "individual_account" and not (
            principal.account_backed and principal.user_id
        ):
            raise PermissionDenied("Akcja integracji wymaga indywidualnego konta użytkownika.")

