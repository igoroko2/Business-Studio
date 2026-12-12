"""Studio API — backend Buildera.

Etap 2: katalog komponentów, JSON Schema formatu i walidacja Blueprintu.
Projekty, wersje, publikacja i wdrożenia dochodzą w kolejnych etapach.
"""

from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any

from fastapi import Body, FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from starlette.staticfiles import StaticFiles

from core.blueprint import FORMAT_VERSION, blueprint_json_schema
from core.components import load_catalog
from core.integrations import IntegrationRegistry
from core.loader import load_document
from core.module_registry import ModuleRegistry
from core.template_registry import TemplateRegistry
from core.validation import is_publishable
from runtime.api import RuntimeConfig, create_runtime_router, prepare_runtime, runtime_route_path
from runtime.licensing import LicenseManager, load_trust_store_from_env
from runtime.report_schedules import ReportScheduleManager, blueprint_has_reports
from runtime.rest_integrations import RestOriginAllowlist
from runtime.smtp_integrations import SmtpServerAllowlist
from runtime.workflows import WorkflowExecutor
from studio.body_limit import RequestBodyLimitMiddleware
from studio.connections import ConnectionManager, create_connections_router
from studio.deployments import DeploymentError, DeploymentManager, create_deployment_router
from studio.integrations import create_integrations_router
from studio.modules import create_module_install_router, create_modules_router
from studio.previews import PreviewManager, create_preview_router
from studio.projects import ProjectStore, create_projects_router
from studio.runtime_integrations import RuntimeIntegrationConfigError, prepare_runtime_integrations
from studio.template_packages import create_template_packages_router
from studio.templates import create_templates_router

VERSION = "0.2.0"
logger = logging.getLogger(__name__)


def create_app(
    runtime: RuntimeConfig | None = None,
    preview_manager: PreviewManager | None = None,
    deployment_manager: DeploymentManager | None = None,
    project_store: ProjectStore | None = None,
    builder_ui_dir: Path | None = None,
    serve_builder_ui: bool = True,
    module_registry: ModuleRegistry | None = None,
    integration_registry: IntegrationRegistry | None = None,
    connection_manager: ConnectionManager | None = None,
    include_builder_api: bool = True,
) -> FastAPI:
    """Fabryka aplikacji FastAPI (wzorzec create_app ze Smart Home Registry).

    ``include_builder_api`` (domyślnie ``True``) rejestruje API Studio używane przez
    Builder: projekty, moduły i ich instalację, szablony, pakiety szablonów, katalog
    integracji, połączenia, zarządzanie Live Preview, Deployment Manager oraz
    ``/api/blueprint/schema`` i ``/api/blueprint/validate``. Aplikacje klienta
    (wdrożony Runtime i proces Live Preview) przekazują ``False`` i udostępniają
    wyłącznie Runtime API, ``/healthz``, ``/api/info`` i ``/api/components``.
    Bez API Studio nie jest też serwowany interfejs Buildera ani ``/docs``, ``/redoc``
    i ``/openapi.json``.
    """

    if not include_builder_api and (
        preview_manager is not None
        or deployment_manager is not None
        or project_store is not None
        or connection_manager is not None
    ):
        raise ValueError(
            "Menedżery Studio wymagają include_builder_api=True; aplikacja Runtime ich nie używa."
        )
    if runtime is not None and runtime.allow_legacy_runtime_patterns and (
        include_builder_api or runtime.auth_manager is None
    ):
        raise ValueError(
            "Tryb zgodności wzorców Blueprintu jest dostępny wyłącznie w uwierzytelnionym "
            "wdrożonym Runtime bez API Buildera."
        )

    integration_registry = integration_registry or IntegrationRegistry(
        root=Path(__file__).resolve().parent / "integration_manifests",
    )

    if include_builder_api and preview_manager is None:
        access_key = os.environ.get("BUSINESS_STUDIO_PREVIEW_KEY")
        if access_key:
            preview_port = os.environ.get("BUSINESS_STUDIO_PREVIEW_PORT")
            preview_manager = PreviewManager(
                access_key,
                root=Path(
                    os.environ.get(
                        "BUSINESS_STUDIO_PREVIEW_ROOT",
                        str(Path(os.getenv("TEMP", "/tmp")) / "business-studio-previews"),
                    )
                ),
                bind_host=os.environ.get("BUSINESS_STUDIO_PREVIEW_BIND_HOST", "127.0.0.1"),
                public_host=os.environ.get("BUSINESS_STUDIO_PREVIEW_PUBLIC_HOST"),
                public_url=os.environ.get("BUSINESS_STUDIO_PREVIEW_PUBLIC_URL"),
                preview_port=int(preview_port) if preview_port else None,
                runtime_ui_dir=(
                    Path(os.environ["BUSINESS_STUDIO_RUNTIME_UI_DIR"])
                    if os.environ.get("BUSINESS_STUDIO_RUNTIME_UI_DIR")
                    else None
                ),
            )

    deploy_simulation = os.environ.get("BUSINESS_STUDIO_DEPLOY_SIMULATION") == "1"
    if (
        include_builder_api
        and deploy_simulation
        and deployment_manager is None
        and not os.environ.get("BUSINESS_STUDIO_DEPLOYMENT_KEY")
    ):
        raise RuntimeError(
            "BUSINESS_STUDIO_DEPLOY_SIMULATION wymaga BUSINESS_STUDIO_DEPLOYMENT_KEY."
        )
    if (
        include_builder_api
        and deployment_manager is None
        and os.environ.get("BUSINESS_STUDIO_DEPLOYMENT_KEY")
    ):
        deployment_manager = DeploymentManager(
            root=Path(
                os.environ.get(
                    "BUSINESS_STUDIO_DATA_ROOT",
                    str(Path.home() / ".business-studio"),
                )
            ),
            access_key=os.environ["BUSINESS_STUDIO_DEPLOYMENT_KEY"],
            license_trust_store=load_trust_store_from_env(),
            bind_host=os.environ.get("BUSINESS_STUDIO_DEPLOY_BIND_HOST", "127.0.0.1"),
            public_host=os.environ.get("BUSINESS_STUDIO_DEPLOY_PUBLIC_HOST"),
            integration_registry=integration_registry,
            simulation=deploy_simulation,
        )
    elif deployment_manager is not None:
        deployment_manager.integration_registry = integration_registry

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if runtime is not None and runtime.migrate_on_startup:
            prepare_runtime(runtime)

        scheduler = None
        has_workflows = runtime is not None and any(
            workflow.enabled for workflow in runtime.effective_blueprint.workflows
        )
        has_reports = runtime is not None and blueprint_has_reports(runtime.effective_blueprint)
        if runtime is not None and (has_workflows or has_reports):
            # Background jobs and report runs act as the current account (deactivation,
            # role changes), exactly like the Runtime router's instances.
            principal_loader = (
                runtime.auth_manager.principal_for_execution
                if runtime.auth_manager is not None
                else None
            )
            executor = WorkflowExecutor(
                runtime.effective_blueprint,
                runtime.engine,
                runtime.integrations,
                runtime.integration_actions,
                runtime.integration_registry or integration_registry,
                principal_loader=principal_loader,
                recipient_allowlist=runtime.report_recipients,
            )
            report_scheduler = (
                ReportScheduleManager(
                    runtime.effective_blueprint,
                    runtime.engine,
                    principal_loader=principal_loader,
                    workflow_enqueuer=executor,
                    recipient_allowlist=runtime.report_recipients,
                )
                if has_reports
                else None
            )
            scheduler = asyncio.create_task(
                _workflow_scheduler_loop(
                    executor,
                    runtime.license_manager,
                    runtime.workflow_activation_file,
                    report_scheduler,
                )
            )
            app.state.workflow_scheduler = scheduler
        if deployment_manager is not None:
            # Runs in the background: health checks of restarted Runtimes can take
            # minutes, and deploy requests wait for the manager lock meanwhile.
            app.state.deployment_recovery = asyncio.create_task(
                asyncio.to_thread(_recover_interrupted_deployments, deployment_manager)
            )
        try:
            yield
        finally:
            if scheduler is not None:
                scheduler.cancel()
                try:
                    await scheduler
                except asyncio.CancelledError:
                    pass
            if preview_manager is not None:
                preview_manager.close()

    # Client Runtime apps do not publish interactive docs or the OpenAPI document over HTTP.
    docs_routes: dict[str, Any] = (
        {} if include_builder_api else {"docs_url": None, "redoc_url": None, "openapi_url": None}
    )
    app = FastAPI(title="Business Studio", version=VERSION, lifespan=lifespan, **docs_routes)
    # Innermost of the app's middleware: auth and license gates still answer first.
    app.add_middleware(RequestBodyLimitMiddleware)
    if runtime is not None and runtime.auth_manager is not None:

        @app.middleware("http")
        async def disable_auth_response_caching(request: Request, call_next):
            response = await call_next(request)
            if runtime_route_path(request).startswith("/api/runtime/auth/"):
                response.headers["Cache-Control"] = "no-store"
                response.headers["Pragma"] = "no-cache"
            return response

    if include_builder_api:
        module_registry = module_registry or ModuleRegistry(
            root=Path(__file__).resolve().parent / "module_manifests",
            runtime_version=VERSION,
        )
        template_registry = TemplateRegistry(
            root=Path(__file__).resolve().parent / "template_manifests",
            module_registry=module_registry,
        )
        project_store = project_store or ProjectStore()
        connection_manager = connection_manager or ConnectionManager.from_environment(
            project_store, integration_registry
        )
        app.include_router(create_projects_router(project_store))
        app.include_router(create_modules_router(module_registry))
        app.include_router(create_module_install_router(module_registry, project_store))
        app.include_router(create_templates_router(template_registry, project_store))
        app.include_router(create_integrations_router(integration_registry))
        app.include_router(create_connections_router(connection_manager))
        app.include_router(create_template_packages_router(project_store, module_registry))
        rest_origins = RestOriginAllowlist.from_environment(
            os.environ.get("BUSINESS_STUDIO_REST_ORIGIN_ALLOWLIST")
        )
        smtp_servers = SmtpServerAllowlist.from_environment(
            os.environ.get("BUSINESS_STUDIO_SMTP_SERVER_ALLOWLIST")
        )
        app.include_router(
            create_preview_router(
                preview_manager,
                projects=project_store,
                connections=connection_manager,
                integration_registry=integration_registry,
                rest_origins=rest_origins,
            )
        )
        if deployment_manager is not None:

            def deployment_runtime_integrations(
                project_id: str | None, document: dict[str, Any]
            ) -> dict[str, Any]:
                loaded = load_document(document)
                if not loaded.ok or loaded.blueprint is None:
                    raise DeploymentError("Blueprint wdrożenia nie przeszedł walidacji integracji.")
                try:
                    return prepare_runtime_integrations(
                        loaded.blueprint,
                        project_id,
                        connection_manager,
                        integration_registry,
                        rest_origins,
                        environment="production",
                        smtp_servers=smtp_servers,
                    )
                except RuntimeIntegrationConfigError as error:
                    raise DeploymentError(str(error)) from error

            app.include_router(
                create_deployment_router(
                    deployment_manager,
                    integration_runtime_provider=deployment_runtime_integrations,
                )
            )

    if runtime is not None and runtime.license_manager is not None:

        @app.middleware("http")
        async def enforce_license_read_only(request: Request, call_next):
            path = runtime_route_path(request)
            if (
                path.startswith("/api/runtime")
                and request.method.upper()
                not in {
                    "GET",
                    "HEAD",
                    "OPTIONS",
                }
                and path != "/api/runtime/license"
                and not path.startswith("/api/runtime/auth/")
                and not path.endswith("/import/preview")
            ):
                license_status = runtime.license_manager.current_status()
                if license_status.read_only:
                    return JSONResponse(
                        status_code=423,
                        content={
                            "detail": license_status.message or "Licencja blokuje zapis.",
                            "license": license_status.to_dict(),
                        },
                    )
            return await call_next(request)

    if runtime is not None:
        app.include_router(
            create_runtime_router(runtime, integration_registry=integration_registry)
        )

    @app.get("/healthz", response_model=None)
    def healthz() -> dict[str, str] | JSONResponse:
        # Deploy/rollback, the health-check API and the Compose healthcheck rely on
        # this endpoint, so a Runtime whose database does not answer is not healthy.
        if runtime is not None:
            try:
                with runtime.engine.connect() as connection:
                    connection.execute(text("SELECT 1"))
            except SQLAlchemyError:
                logger.warning("Health check: baza danych Runtime nie odpowiada.")
                return JSONResponse({"status": "unavailable"}, status_code=503)
        return {"status": "ok"}

    @app.get("/api/info")
    def info() -> dict[str, object]:
        return {
            "name": "Business Studio",
            "version": VERSION,
            "blueprint_format_version": FORMAT_VERSION,
        }

    @app.get("/api/components")
    def components() -> dict[str, Any]:
        """Katalog komponentów — Builder buduje z niego paletę i panel właściwości."""
        return load_catalog().to_dict()

    if include_builder_api:

        @app.get("/api/blueprint/schema")
        def schema() -> dict[str, Any]:
            return blueprint_json_schema()

        @app.post("/api/blueprint/validate")
        def validate_blueprint(document: Annotated[dict[str, Any], Body()]) -> dict[str, Any]:
            """Sprawdza Blueprint. Zawsze 200 — wynik jest w treści, nie w kodzie odpowiedzi."""
            result = load_document(document)
            integration_problems = (
                integration_registry.validate_blueprint(result.blueprint)
                if result.blueprint is not None
                else []
            )
            problems = [
                {"severity": p.severity, "where": p.where, "message": p.message}
                for p in result.problems
            ] + integration_problems
            return {
                "valid": result.blueprint is not None
                and not any(item["severity"] == "error" for item in integration_problems),
                "publishable": result.blueprint is not None
                and is_publishable(result.problems)
                and not integration_problems,
                "problems": problems,
            }

    if serve_builder_ui and include_builder_api:
        if builder_ui_dir is None:
            configured_builder_dir = os.environ.get("BUSINESS_STUDIO_BUILDER_UI_DIR")
            builder_ui_dir = (
                Path(configured_builder_dir)
                if configured_builder_dir
                else Path(__file__).resolve().parents[2] / "frontend" / "apps" / "builder" / "dist"
            )
        if (builder_ui_dir / "index.html").is_file():
            app.mount("/", StaticFiles(directory=builder_ui_dir, html=True), name="builder-ui")

    return app


def _recover_interrupted_deployments(manager: DeploymentManager) -> None:
    """Startup recovery of deploys/rollbacks interrupted by a Studio restart."""
    try:
        manager.recover_interrupted_operations()
    except Exception:
        logger.exception("Odzyskiwanie przerwanych wdrożeń nie powiodło się")


async def _workflow_scheduler_loop(
    executor: WorkflowExecutor,
    license_manager: LicenseManager | None = None,
    activation_file: Path | None = None,
    report_scheduler: ReportScheduleManager | None = None,
) -> None:
    """Poll durable workflow/report schedules without blocking ASGI."""
    while True:
        try:
            activated = activation_file is None or activation_file.is_file()
            licensed = license_manager is None or not license_manager.current_status().read_only
            if activated and licensed:
                await asyncio.to_thread(executor.run_due_schedules)
                await asyncio.to_thread(executor.run_next_job)
                if report_scheduler is not None:
                    await asyncio.to_thread(report_scheduler.enqueue_due)
                    await asyncio.to_thread(report_scheduler.run_next)
        except Exception:
            logger.exception("Błąd harmonogramu Runtime.")
        await asyncio.sleep(1)


app = create_app()
