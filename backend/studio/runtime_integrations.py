"""Prepare safe, project-scoped integrations for isolated Runtime instances."""

from __future__ import annotations

from typing import Literal

from core.blueprint import (
    Blueprint,
    BranchStep,
    ForEachStep,
    IntegrationCallStep,
    TryCatchStep,
    WorkflowStep,
)
from core.integrations import IntegrationManifest, IntegrationRegistry
from runtime.email_integrations import EmailIntegrationError
from runtime.rest_integrations import RestOriginAllowlist
from runtime.smtp_integrations import SmtpServerAllowlist, validate_smtp_credentials
from studio.connections import ConnectionErrorBase, ConnectionManager
from studio.projects import ProjectNotFound

RuntimeEnvironment = Literal["test", "production"]


class RuntimeIntegrationConfigError(ValueError):
    """The Blueprint cannot be supplied with a safe, scoped Runtime connection."""


def _integration_steps(steps: list[WorkflowStep]):
    for step in steps:
        if isinstance(step, IntegrationCallStep):
            yield step
        elif isinstance(step, BranchStep):
            yield from _integration_steps(step.then_steps)
            yield from _integration_steps(step.else_steps)
        elif isinstance(step, ForEachStep):
            yield from _integration_steps(step.steps)
        elif isinstance(step, TryCatchStep):
            yield from _integration_steps(step.try_steps)
            yield from _integration_steps(step.catch_steps)


def prepare_runtime_integrations(
    blueprint: Blueprint,
    project_id: str | None,
    connections: ConnectionManager | None,
    registry: IntegrationRegistry | None,
    origins: RestOriginAllowlist,
    *,
    environment: RuntimeEnvironment,
    smtp_servers: SmtpServerAllowlist | None = None,
) -> dict[str, object]:
    """Resolve referenced production/test connections without exposing secrets in Blueprint.

    Only explicitly referenced, enabled connections for this project and environment are
    copied into the private Runtime configuration. The returned object is intended for an
    internal process boundary; callers must never return it in an API response or log it.
    """
    steps = [
        step for workflow in blueprint.workflows for step in _integration_steps(workflow.steps)
    ]
    if not steps:
        return {}
    if registry is None:
        raise RuntimeIntegrationConfigError("Rejestr integracji nie jest skonfigurowany.")

    problems = registry.validate_blueprint(blueprint)
    if any(item["severity"] == "error" for item in problems):
        raise RuntimeIntegrationConfigError(
            "Konfiguracja integracji w Blueprincie jest niepoprawna."
        )

    rest_steps: list[tuple[IntegrationCallStep, IntegrationManifest]] = []
    smtp_steps: list[tuple[IntegrationCallStep, IntegrationManifest]] = []
    email_preview_steps: list[tuple[IntegrationCallStep, IntegrationManifest]] = []
    manifests: dict[tuple[str, str], IntegrationManifest] = {}
    for step in steps:
        if step.action is None or step.integration_version is None:
            raise RuntimeIntegrationConfigError(
                "Każda akcja integracji musi wskazywać przypiętą wersję."
            )
        manifest = registry.get(step.integration, step.integration_version)
        action = (
            next((item for item in manifest.actions if item.id == step.action), None)
            if manifest is not None
            else None
        )
        if manifest is None or action is None:
            raise RuntimeIntegrationConfigError("Nie znaleziono przypiętej akcji integracji.")
        if action.preview_only and environment != "test":
            raise RuntimeIntegrationConfigError(
                "Akcja dostępna wyłącznie w Live Preview nie może być wdrożona."
            )
        if action.rest is not None:
            rest_steps.append((step, manifest))
        elif action.email is not None and environment == "test":
            # Live Preview routes every e-mail action, SMTP included, to the test sink.
            email_preview_steps.append((step, manifest))
        elif action.email is not None and environment == "production":
            smtp_steps.append((step, manifest))
        else:
            raise RuntimeIntegrationConfigError(
                "Ta akcja integracji nie ma bezpiecznego adaptera dla tego środowiska."
            )
        manifests[(manifest.id, manifest.version)] = manifest

    if not project_id or connections is None:
        raise RuntimeIntegrationConfigError(
            "Akcje integracji wymagają zapisanego projektu i skonfigurowanych połączeń."
        )

    try:
        available_connections = connections.list(project_id, environment)
    except (ConnectionErrorBase, ProjectNotFound) as error:
        raise RuntimeIntegrationConfigError("Nie można odczytać połączeń projektu.") from error

    credentials_by_connection: dict[str, dict[str, str]] = {}
    origin_map: dict[str, object] = {}
    email_test_connections: set[str] = set()
    for step, manifest in rest_steps:
        if not step.connection_name:
            raise RuntimeIntegrationConfigError("Wybierz połączenie dla każdej akcji integracji.")
        candidate = next(
            (
                item
                for item in available_connections
                if item["integration_id"] == manifest.id
                and item["integration_version"] == manifest.version
                and item["name"] == step.connection_name
                and item["enabled"]
                and item["manifest_status"] == "current"
            ),
            None,
        )
        if candidate is None:
            environment_label = "testowego" if environment == "test" else "produkcyjnego"
            raise RuntimeIntegrationConfigError(
                f"Nie znaleziono aktywnego połączenia {environment_label} dla akcji integracji."
            )
        key = f"{manifest.id}@{manifest.version}:{step.connection_name}"
        origin = origins.get(manifest.id, manifest.version)
        if origin is None:
            raise RuntimeIntegrationConfigError(
                "Origin tej wersji integracji nie znajduje się na allowliście serwera."
            )
        if key not in credentials_by_connection:
            try:
                credentials_by_connection[key] = connections.run_with_credentials(
                    candidate["id"],
                    project_id=project_id,
                    integration_id=manifest.id,
                    integration_version=manifest.version,
                    environment=environment,
                    operation=lambda value: dict(value),
                )
            except ConnectionErrorBase as error:
                raise RuntimeIntegrationConfigError(
                    "Nie można udostępnić połączenia wybranej instancji Runtime."
                ) from error
        origin_map[f"{manifest.id}@{manifest.version}"] = origin.document()

    for step, manifest in smtp_steps:
        if not step.connection_name:
            raise RuntimeIntegrationConfigError("Wybierz połączenie email.")
        candidate = next(
            (
                item
                for item in available_connections
                if item["integration_id"] == manifest.id
                and item["integration_version"] == manifest.version
                and item["name"] == step.connection_name
                and item["enabled"]
                and item["manifest_status"] == "current"
            ),
            None,
        )
        if candidate is None:
            raise RuntimeIntegrationConfigError(
                "Nie znaleziono aktywnego połączenia produkcyjnego dla akcji email."
            )
        server = smtp_servers.get(manifest.id, manifest.version) if smtp_servers else None
        if server is None:
            raise RuntimeIntegrationConfigError(
                "Serwer SMTP tej wersji integracji nie znajduje się na allowliście serwera."
            )
        key = f"{manifest.id}@{manifest.version}:{step.connection_name}"
        if key not in credentials_by_connection:
            try:
                credentials = connections.run_with_credentials(
                    candidate["id"],
                    project_id=project_id,
                    integration_id=manifest.id,
                    integration_version=manifest.version,
                    environment=environment,
                    operation=lambda value: dict(value),
                )
                validate_smtp_credentials(credentials)
            except (ConnectionErrorBase, EmailIntegrationError) as error:
                raise RuntimeIntegrationConfigError(
                    "Połączenie email nie ma poprawnej konfiguracji nadawcy SMTP."
                ) from error
            credentials_by_connection[key] = credentials
        origin_map[f"{manifest.id}@{manifest.version}"] = server.rendered

    for step, manifest in email_preview_steps:
        if not step.connection_name:
            raise RuntimeIntegrationConfigError("Wybierz połączenie testowe email.")
        key = f"{manifest.id}@{manifest.version}:{step.connection_name}"
        candidate = next(
            (
                item
                for item in available_connections
                if item["integration_id"] == manifest.id
                and item["integration_version"] == manifest.version
                and item["name"] == step.connection_name
                and item["enabled"]
                and item["manifest_status"] == "current"
            ),
            None,
        )
        if candidate is None:
            raise RuntimeIntegrationConfigError(
                "Nie znaleziono aktywnego testowego połączenia email."
            )
        email_test_connections.add(key)

    prepared = {
        "credentials_by_connection": credentials_by_connection,
        "manifests": [item.model_dump(mode="json") for item in manifests.values()],
        "origins": origin_map,
    }
    if email_test_connections:
        prepared["email_test_connections"] = sorted(email_test_connections)
    return prepared
