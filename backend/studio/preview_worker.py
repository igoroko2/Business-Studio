"""ASGI factory for one isolated Runtime preview instance."""

from __future__ import annotations

import hmac
import json
import os
from pathlib import Path
from typing import Any

from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy import create_engine, event

from core.integrations import IntegrationManifest, IntegrationRegistry
from core.loader import load_document
from runtime.api import RuntimeConfig
from runtime.modules import active_runtime_blueprint
from runtime.permissions import RuntimePrincipal
from runtime.rest_integrations import RestOriginAllowlist, create_rest_integration_actions
from studio.app import create_app
from studio.runtime_ui import RuntimeUIFiles


def create_preview_app():
    """Load only the server-generated config and serve the fixed Runtime Engine."""
    config_path_value = os.environ.get("BUSINESS_STUDIO_PREVIEW_CONFIG")
    if not config_path_value:
        raise RuntimeError("Brakuje konfiguracji procesu Live Preview.")
    config_path = Path(config_path_value).resolve()
    workdir = config_path.parent
    try:
        config: dict[str, Any] = json.loads(config_path.read_text(encoding="utf-8"))
        document = config["blueprint"]
        token = config["token"]
        database_path = Path(config["database_path"]).resolve()
        activity_path = Path(config["activity_path"]).resolve()
        secrets_value = config.get("integration_secrets_path")
        secrets_path = Path(secrets_value).resolve() if secrets_value else None
        manifest_documents = config.get("integration_manifests", [])
        origin_documents = config.get("integration_origins", {})
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise RuntimeError("Nie można odczytać konfiguracji procesu Live Preview.") from error
    if database_path.parent != workdir or activity_path.parent != workdir:
        raise RuntimeError(
            "Pliki Live Preview muszą znajdować się w katalogu izolowanej instancji."
        )
    if secrets_path is not None and (
        secrets_path.parent != workdir or secrets_path.is_symlink() or not secrets_path.is_file()
    ):
        raise RuntimeError(
            "Plik sekretów Live Preview musi pozostać w katalogu izolowanej instancji."
        )
    if not isinstance(token, str) or len(token) < 32 or not isinstance(document, dict):
        raise RuntimeError("Konfiguracja Live Preview jest nieprawidłowa.")

    loaded = load_document(document)
    if not loaded.ok or loaded.blueprint is None:
        raise RuntimeError("Blueprint Preview nie przeszedł walidacji.")
    blueprint = loaded.blueprint
    preview_blueprint = active_runtime_blueprint(blueprint)
    if (
        not isinstance(manifest_documents, list)
        or len(manifest_documents) > 256
        or not isinstance(origin_documents, dict)
    ):
        raise RuntimeError("Konfiguracja REST podglądu jest nieprawidłowa.")
    try:
        integration_manifests = [
            IntegrationManifest.model_validate(item) for item in manifest_documents
        ]
        runtime_origins = RestOriginAllowlist(origin_documents)
        if secrets_path is None:
            credentials_by_connection = {}
        else:
            secrets_document = json.loads(secrets_path.read_text(encoding="utf-8"))
            if (
                not isinstance(secrets_document, dict)
                or len(secrets_document) > 500
                or any(
                    not isinstance(key, str)
                    or not isinstance(values, dict)
                    or len(values) > 50
                    or any(
                        not isinstance(field, str)
                        or not isinstance(value, str)
                        or len(value) > 8192
                        for field, value in values.items()
                    )
                    for key, values in secrets_document.items()
                )
            ):
                raise ValueError("Niepoprawny zapis sekretów.")
            credentials_by_connection = secrets_document
    except (ValueError, OSError, TypeError) as error:
        raise RuntimeError(
            "Nie można odczytać bezpiecznej konfiguracji integracji podglądu."
        ) from error
    integration_actions = create_rest_integration_actions(
        integration_manifests, runtime_origins, credentials_by_connection
    )
    engine = create_engine(
        f"sqlite+pysqlite:///{database_path.as_posix()}",
        future=True,
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(engine, "connect")
    def enable_sqlite_foreign_keys(connection, _record) -> None:
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    def preview_principal(request: Request) -> RuntimePrincipal:
        role_name = request.headers.get("X-Preview-Role") or (
            preview_blueprint.roles[0].name if preview_blueprint.roles else ""
        )
        role = next((item for item in preview_blueprint.roles if item.name == role_name), None)
        if role is None:
            raise HTTPException(status_code=403, detail="Wybierz rolę zdefiniowaną w Blueprincie.")
        return RuntimePrincipal(role=role.name, user_id="preview-user")

    app = create_app(
        RuntimeConfig(
            blueprint=blueprint,
            engine=engine,
            principal_dependency=preview_principal,
            migrate_on_startup=True,
            integration_registry=IntegrationRegistry(
                root=Path(__file__).resolve().parent / "integration_manifests"
            ),
            integration_actions=integration_actions,
        ),
        serve_builder_ui=False,
    )

    @app.middleware("http")
    async def protect_preview(request: Request, call_next):
        try:
            activity_path.touch(exist_ok=True)
        except OSError:
            pass
        if request.url.path.startswith("/api/runtime"):
            supplied = request.headers.get("X-Preview-Token", "")
            if not hmac.compare_digest(token, supplied):
                return JSONResponse(
                    status_code=401,
                    content={"detail": "Dostęp do podglądu wymaga tokenu instancji."},
                )
        return await call_next(request)

    ui_path = Path(os.environ.get("BUSINESS_STUDIO_RUNTIME_UI_DIR", "")).resolve()
    if ui_path.is_dir() and (ui_path / "index.html").is_file():
        app.mount("/", RuntimeUIFiles(directory=ui_path, html=True), name="runtime-ui")
    else:

        @app.get("/", response_class=HTMLResponse)
        def runtime_ui_not_built() -> HTMLResponse:
            return HTMLResponse(
                """<!doctype html><html lang="pl"><meta charset="utf-8">
                <title>Brak zbudowanego Runtime UI</title><body>
                <h1>Podgląd Runtime nie jest gotowy</h1>
                <p>Najpierw zbuduj interfejs poleceniem <code>npm run build</code>,
                a następnie uruchom podgląd ponownie.</p></body></html>""",
                status_code=503,
            )

    return app
