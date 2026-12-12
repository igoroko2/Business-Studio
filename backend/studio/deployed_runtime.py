"""Entrypoint used by immutable Docker Runtime deployments."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy import create_engine

from core.integrations import IntegrationRegistry
from core.loader import load_document
from runtime.api import RuntimeConfig, runtime_route_path
from runtime.auth import LegacyCredential, RuntimeAuthManager
from runtime.licensing import LicenseManager, TrustStore
from runtime.report_recipients import load_report_recipients
from runtime.rest_config import load_rest_integration_actions
from runtime.webhooks import is_public_webhook_request, load_inbound_webhook_configs
from studio.app import create_app
from studio.runtime_ui import RuntimeUIFiles


def create_deployed_runtime():
    config_path = Path(os.environ.get("BUSINESS_STUDIO_RUNTIME_CONFIG", "")).resolve()
    config_root = config_path.parent
    try:
        config: dict[str, Any] = json.loads(config_path.read_text(encoding="utf-8"))
        document = json.loads((config_root / "blueprint.json").read_text(encoding="utf-8"))
        auth = json.loads((config_root / "auth.json").read_text(encoding="utf-8"))
        initial_license = json.loads(
            (config_root / "initial-license.json").read_text(encoding="utf-8")
        )
        installation_id = config["installation_id"]
        workflow_activation_file = Path(config["workflow_activation_file"])
        database_url = os.environ["BUSINESS_STUDIO_DB_URL"]
        app_id = config.get("app_id")
        integration_secrets_file = os.environ.get("BUSINESS_STUDIO_INTEGRATION_SECRETS_FILE")
        trust_store = TrustStore.load(
            Path(os.environ["BUSINESS_STUDIO_LICENSE_TRUST_STORE"]),
            expected_sha256=os.environ.get("BUSINESS_STUDIO_LICENSE_TRUST_STORE_SHA256"),
        )
        license_state = Path(os.environ["BUSINESS_STUDIO_LICENSE_STATE"])
        webhook_secrets_file = os.environ.get("BUSINESS_STUDIO_WEBHOOK_SECRETS_FILE")
        report_recipients_file = os.environ.get("BUSINESS_STUDIO_REPORT_RECIPIENTS_FILE")
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise RuntimeError("Brakuje lub jest niepoprawna konfiguracja Runtime.") from error

    loaded = load_document(document, allow_legacy_runtime_patterns=True)
    if not loaded.ok or loaded.blueprint is None:
        raise RuntimeError("Blueprint wdrożenia nie przeszedł walidacji.")
    blueprint = loaded.blueprint
    try:
        integration_actions = load_rest_integration_actions(
            config.get("integration_manifests", []),
            config.get("integration_origins", {}),
            Path(integration_secrets_file) if integration_secrets_file else None,
            config_root=config_root,
        )
    except (OSError, TypeError, ValueError) as error:
        raise RuntimeError("Konfiguracja integracji Runtime jest niepoprawna.") from error
    # #242: approved report recipients; an invalid file stops the start (fail closed).
    report_recipients = load_report_recipients(
        Path(report_recipients_file) if report_recipients_file else None,
        blueprint,
        config_root=config_root,
    )
    users = auth.get("tokens")
    if not isinstance(users, list) or not users:
        raise RuntimeError("Brakuje tokenów logowania Runtime.")
    rate_limit_key = auth.get("rate_limit_key")
    if rate_limit_key is not None and (
        not isinstance(rate_limit_key, str) or len(rate_limit_key.encode("utf-8")) < 32
    ):
        raise RuntimeError("Klucz limitowania logowania Runtime jest niepoprawny.")
    legacy_credentials: list[LegacyCredential] = []
    for user in users:
        try:
            token_hash = user["token_sha256"]
            role = user["role"]
            user_id = user["user_id"]
            if not isinstance(token_hash, str) or len(token_hash) != 64:
                raise ValueError("Niepoprawny skrót tokenu.")
            if not any(item.name == role for item in blueprint.roles):
                raise ValueError("Token wskazuje nieznaną rolę.")
            legacy_credentials.append(
                LegacyCredential(token_sha256=token_hash, role=role, user_id=user_id)
            )
        except (KeyError, TypeError, ValueError) as error:
            raise RuntimeError("Lista tokenów logowania jest niepoprawna.") from error

    secure_cookie_setting = os.environ.get("BUSINESS_STUDIO_AUTH_COOKIE_SECURE", "true").casefold()
    if secure_cookie_setting not in {"true", "false"}:
        raise RuntimeError("BUSINESS_STUDIO_AUTH_COOKIE_SECURE musi mieć wartość true lub false.")
    engine = create_engine(database_url, future=True, pool_pre_ping=True)
    auth_manager = RuntimeAuthManager(
        engine,
        blueprint,
        legacy_credentials,
        secure_cookies=secure_cookie_setting == "true",
        rate_limit_key=rate_limit_key,
    )

    license_manager = LicenseManager(
        trust_store, installation_id, storage_path=license_state, app_id=app_id
    )
    if not license_state.exists():
        license_manager.install(initial_license)
    app = create_app(
        RuntimeConfig(
            blueprint=blueprint,
            engine=engine,
            principal_dependency=auth_manager.principal_from_request,
            auth_manager=auth_manager,
            allow_legacy_runtime_patterns=True,
            migrate_on_startup=True,
            license_manager=license_manager,
            workflow_activation_file=workflow_activation_file,
            integration_registry=IntegrationRegistry(
                root=Path(__file__).resolve().parent / "integration_manifests"
            ),
            integration_actions=integration_actions,
            inbound_webhooks=load_inbound_webhook_configs(
                Path(webhook_secrets_file) if webhook_secrets_file else None,
                config_root=config_root,
            ),
            report_recipients=report_recipients,
        ),
        serve_builder_ui=False,
        include_builder_api=False,
    )

    @app.middleware("http")
    async def require_runtime_token(request: Request, call_next):
        path = runtime_route_path(request)
        public_webhook = is_public_webhook_request(request.method, path)
        public_auth = auth_manager.allows_anonymous_auth(request.method, path)
        if path.startswith("/api/runtime") and not public_webhook and not public_auth:
            try:
                auth_manager.principal_from_request(request)
            except HTTPException as error:
                return JSONResponse(status_code=error.status_code, content={"detail": error.detail})
        return await call_next(request)

    ui_path = Path(os.environ.get("BUSINESS_STUDIO_RUNTIME_UI_DIR", "/app/runtime-ui"))
    if not (ui_path / "index.html").is_file():
        raise RuntimeError("Obraz Runtime nie zawiera zbudowanego interfejsu.")
    app.mount("/", RuntimeUIFiles(directory=ui_path, html=True), name="runtime-ui")
    return app


app = create_deployed_runtime()
