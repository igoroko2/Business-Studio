"""Builder API must not be exposed by client Runtime apps (deployed Runtime, Live Preview)."""

from __future__ import annotations

import base64
import hashlib
import importlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient
from starlette.routing import Mount

from runtime.auth import CSRF_COOKIE, SESSION_COOKIE
from runtime.licensing import (
    FORMAT_VERSION,
    PRODUCT_ID,
    SCOPE_RUNTIME,
    TrustedKey,
    TrustStore,
    signing_input,
)
from studio.app import create_app
from studio.preview_worker import create_preview_app
from studio.projects import ProjectStore

EXAMPLE = Path(__file__).resolve().parents[2] / "blueprint" / "examples" / "mini-crm.json"
PREVIEW_TOKEN = "preview-token-which-is-long-enough-for-this-test"
RUNTIME_TOKEN = "runtime-test-token-not-a-real-secret"
STUDIO_PREFIXES = (
    "/api/projects",
    "/api/modules",
    "/api/templates",
    "/api/integrations",
    "/api/connections",
    "/api/previews",
    "/api/deployment",
    "/api/blueprint",
)
STUDIO_REQUESTS = [
    ("GET", "/api/projects"),
    ("POST", "/api/projects"),
    ("GET", "/api/modules"),
    ("POST", "/api/projects/p1/modules/business.crm/install"),
    ("GET", "/api/templates"),
    ("POST", "/api/projects/from-template"),
    ("POST", "/api/projects/from-template-package"),
    ("POST", "/api/projects/p1/template-package/export"),
    ("GET", "/api/integrations"),
    ("GET", "/api/connections"),
    ("GET", "/api/previews"),
    ("POST", "/api/previews"),
    ("POST", "/api/deployment/apps"),
    ("GET", "/api/blueprint/schema"),
    ("POST", "/api/blueprint/validate"),
]


def _paths(app) -> set[str]:
    # Included routers are nested in app.routes on this FastAPI version; OpenAPI lists all.
    return set(app.openapi()["paths"])


def _assert_not_served_by_studio(client: TestClient, method: str, path: str) -> None:
    response = client.request(method, path, json={})
    # Neither a Studio handler nor the Runtime UI shell: unknown API paths are plain 404.
    assert response.status_code == 404, (method, path, response.status_code)
    assert "<main>runtime</main>" not in response.text


DOCS_PATHS = ("/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json")


def _assert_runtime_ui_still_served(client: TestClient) -> None:
    for path in ("/", "/klienci"):
        response = client.get(path)
        assert response.status_code == 200, path
        assert "<main>runtime</main>" in response.text
    for path in DOCS_PATHS:
        response = client.get(path)
        # Docs routes are not registered; the UI mount must not answer with JSON/Swagger.
        assert "swagger" not in response.text.lower(), path
        assert '"openapi"' not in response.text, path


def _studio_paths(app) -> set[str]:
    return {path for path in _paths(app) if path.startswith(STUDIO_PREFIXES)}


@pytest.fixture
def blueprint_document() -> dict:
    return json.loads(EXAMPLE.read_text(encoding="utf-8"))


@pytest.fixture
def isolated_env(monkeypatch):
    for name in (
        "BUSINESS_STUDIO_PREVIEW_KEY",
        "BUSINESS_STUDIO_DEPLOYMENT_KEY",
        "BUSINESS_STUDIO_CONNECTIONS_ACCESS_KEY",
        "BUSINESS_STUDIO_CONNECTIONS_FERNET_KEYS",
        "BUSINESS_STUDIO_BUILDER_UI_DIR",
    ):
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


@pytest.fixture
def runtime_ui(tmp_path) -> Path:
    ui = tmp_path / "runtime-ui"
    ui.mkdir()
    (ui / "index.html").write_text("<!doctype html><main>runtime</main>", encoding="utf-8")
    return ui


@pytest.fixture
def preview_app(tmp_path, blueprint_document, runtime_ui, isolated_env):
    workdir = tmp_path / "preview"
    workdir.mkdir()
    config_path = workdir / "worker.json"
    config_path.write_text(
        json.dumps(
            {
                "blueprint": blueprint_document,
                "database_path": str(workdir / "preview.sqlite3"),
                "token": PREVIEW_TOKEN,
                "activity_path": str(workdir / "activity"),
            }
        ),
        encoding="utf-8",
    )
    isolated_env.setenv("BUSINESS_STUDIO_PREVIEW_CONFIG", str(config_path))
    isolated_env.setenv("BUSINESS_STUDIO_RUNTIME_UI_DIR", str(runtime_ui))
    return create_preview_app()


@pytest.fixture
def deployed_app(tmp_path, blueprint_document, runtime_ui, isolated_env):
    """Deployed Runtime built from local test-only config files and a fresh signing key."""
    config_root = tmp_path / "config"
    config_root.mkdir()
    private_key = Ed25519PrivateKey.generate()
    trust_store = TrustStore(
        [TrustedKey("bs-test-a", private_key.public_key().public_bytes_raw(), "active")]
    )
    trust_store_path = config_root / "license-trust-store.json"
    trust_store_path.write_text(trust_store.serialize(), encoding="utf-8")
    now = datetime.now(UTC)
    payload = {
        "format_version": FORMAT_VERSION,
        "product": PRODUCT_ID,
        "key_id": "bs-test-a",
        "license_id": "license-test",
        "customer_id": "customer-test",
        "app_id": "app-test",
        "installation_id": "installation-test",
        "issued_at": (now - timedelta(days=1)).isoformat(),
        "activated_at": (now - timedelta(days=1)).isoformat(),
        "expires_at": (now + timedelta(days=365)).isoformat(),
        "scope": SCOPE_RUNTIME,
        "modules": [],
    }
    signature = base64.b64encode(private_key.sign(signing_input(payload))).decode("ascii")
    (config_root / "initial-license.json").write_text(
        json.dumps({"payload": payload, "signature": signature}), encoding="utf-8"
    )
    (config_root / "blueprint.json").write_text(json.dumps(blueprint_document), encoding="utf-8")
    (config_root / "auth.json").write_text(
        json.dumps(
            {
                "tokens": [
                    {
                        "token_sha256": hashlib.sha256(RUNTIME_TOKEN.encode()).hexdigest(),
                        "role": "admin",
                        "user_id": "test-admin",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    state = tmp_path / "state"
    state.mkdir()
    runtime_config = config_root / "runtime.json"
    runtime_config.write_text(
        json.dumps(
            {
                "installation_id": "installation-test",
                "app_id": "app-test",
                "workflow_activation_file": str(state / "active"),
            }
        ),
        encoding="utf-8",
    )
    isolated_env.setenv("BUSINESS_STUDIO_RUNTIME_CONFIG", str(runtime_config))
    isolated_env.setenv(
        "BUSINESS_STUDIO_DB_URL", f"sqlite+pysqlite:///{(state / 'runtime.sqlite3').as_posix()}"
    )
    isolated_env.setenv("BUSINESS_STUDIO_LICENSE_TRUST_STORE", str(trust_store_path))
    isolated_env.delenv("BUSINESS_STUDIO_LICENSE_TRUST_STORE_SHA256", raising=False)
    isolated_env.setenv("BUSINESS_STUDIO_LICENSE_STATE", str(state / "license-store.json"))
    isolated_env.delenv("BUSINESS_STUDIO_WEBHOOK_SECRETS_FILE", raising=False)
    isolated_env.delenv("BUSINESS_STUDIO_INTEGRATION_SECRETS_FILE", raising=False)
    isolated_env.setenv("BUSINESS_STUDIO_RUNTIME_UI_DIR", str(runtime_ui))
    # The module builds ``app`` on import, so import it only after the environment is ready.
    module = importlib.import_module("studio.deployed_runtime")
    return module.create_deployed_runtime()


def test_builder_app_keeps_studio_api_by_default(tmp_path, isolated_env):
    app = create_app(
        project_store=ProjectStore(tmp_path / "projects.sqlite3"), serve_builder_ui=False
    )
    paths = _paths(app)

    for expected in (
        "/api/projects",
        "/api/projects/{project_id}",
        "/api/modules",
        "/api/projects/{project_id}/modules/{module_id}/install",
        "/api/templates",
        "/api/projects/from-template",
        "/api/projects/from-template-package",
        "/api/integrations",
        "/api/connections",
        "/api/previews",
        "/api/blueprint/schema",
        "/api/blueprint/validate",
        "/healthz",
        "/api/info",
        "/api/components",
    ):
        assert expected in paths
    with TestClient(app) as client:
        for path in ("/docs", "/redoc", "/openapi.json"):
            assert client.get(path).status_code == 200, path
        assert client.get("/api/projects").status_code == 200
        assert client.get("/api/modules").status_code == 200
        assert client.get("/api/templates").status_code == 200
        assert client.get("/api/integrations").status_code == 200
        assert client.get("/api/blueprint/schema").status_code == 200


def test_runtime_mode_rejects_studio_managers(tmp_path, isolated_env):
    with pytest.raises(ValueError):
        create_app(
            project_store=ProjectStore(tmp_path / "projects.sqlite3"),
            include_builder_api=False,
        )


def test_runtime_mode_skips_builder_ui(tmp_path, isolated_env):
    builder_ui = tmp_path / "builder-ui"
    builder_ui.mkdir()
    (builder_ui / "index.html").write_text("<!doctype html>builder", encoding="utf-8")

    app = create_app(builder_ui_dir=builder_ui, include_builder_api=False)

    assert not [route for route in app.routes if isinstance(route, Mount)]
    assert _studio_paths(app) == set()
    assert {"/healthz", "/api/info", "/api/components"} <= _paths(app)
    with TestClient(app) as client:
        for path in DOCS_PATHS:
            assert client.get(path).status_code == 404, path
        assert client.get("/api/info").status_code == 200
        assert client.get("/api/components").status_code == 200


def test_runtime_ui_files_never_answer_api_paths_with_the_shell(runtime_ui):
    from fastapi import FastAPI

    from studio.runtime_ui import RuntimeUIFiles

    (runtime_ui / "asset.js").write_text("console.log(1)", encoding="utf-8")
    app = FastAPI()
    app.mount("/", RuntimeUIFiles(directory=runtime_ui, html=True), name="runtime-ui")
    with TestClient(app) as client:
        for method in ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"):
            for path in ("/api", "/api/", "/api/projects", "/api/runtime/unknown/x/y"):
                response = client.request(method, path)
                assert response.status_code == 404, (method, path, response.status_code)
                assert "<main>runtime</main>" not in response.text
        assert client.get("/klienci").status_code == 200
        assert "<main>runtime</main>" in client.get("/klienci/12").text
        assert client.get("/apiary").status_code == 200
        assert client.get("/asset.js").text == "console.log(1)"
        assert client.get("/missing.js").status_code == 404


def test_preview_app_exposes_runtime_but_not_studio_api(preview_app):
    assert _studio_paths(preview_app) == set()
    with TestClient(preview_app) as client:
        for method, path in STUDIO_REQUESTS:
            _assert_not_served_by_studio(client, method, path)
        _assert_runtime_ui_still_served(client)
        assert client.get("/healthz").json() == {"status": "ok"}
        assert client.get("/api/info").status_code == 200
        assert client.get("/api/components").status_code == 200
        assert client.get("/api/runtime/blueprint").status_code == 401
        authorized = client.get(
            "/api/runtime/blueprint", headers={"X-Preview-Token": PREVIEW_TOKEN}
        )
        assert authorized.status_code == 200
        created = client.post(
            "/api/runtime/klient",
            json={"nazwa": "Testowy klient", "status": "aktywny"},
            headers={"X-Preview-Token": PREVIEW_TOKEN},
        )
        assert created.status_code == 201


def test_deployed_runtime_exposes_runtime_but_not_studio_api(deployed_app):
    assert _studio_paths(deployed_app) == set()
    mounts = [route.name for route in deployed_app.routes if isinstance(route, Mount)]
    assert mounts == ["runtime-ui"]
    with TestClient(deployed_app) as client:
        for method, path in STUDIO_REQUESTS:
            _assert_not_served_by_studio(client, method, path)
        _assert_runtime_ui_still_served(client)
        assert client.get("/healthz").json() == {"status": "ok"}
        assert client.get("/api/info").status_code == 200
        assert client.get("/api/components").status_code == 200

        assert client.get("/api/runtime/blueprint").status_code == 401
        wrong = client.get(
            "/api/runtime/blueprint", headers={"Authorization": "Bearer wrong-token"}
        )
        assert wrong.status_code == 401
        headers = {"Authorization": f"Bearer {RUNTIME_TOKEN}"}
        assert client.get("/api/runtime/blueprint", headers=headers).status_code == 200
        assert client.get("/api/runtime/license", headers=headers).status_code == 200
        created = client.post(
            "/api/runtime/klient",
            json={"nazwa": "Testowy klient", "status": "aktywny"},
            headers=headers,
        )
        assert created.status_code == 201
        # Public inbound webhooks keep bypassing the bearer check (HMAC is enforced by the
        # webhook handler itself), so an unknown webhook is rejected but never with 401.
        webhook = client.post("/api/runtime/webhooks/unknown_hook", content=b"{}")
        assert webhook.status_code != 401
        unknown = client.get("/api/runtime/klient/1/unknown/deeper", headers=headers)
        assert unknown.status_code == 404
        assert "<main>runtime</main>" not in unknown.text


def test_deployed_runtime_preserves_account_and_token_state_after_restart(deployed_app):
    """An old immutable auth.json must not reactivate a revoked legacy token."""
    with TestClient(deployed_app, base_url="https://testserver") as first_runtime:
        bootstrapped = first_runtime.post(
            "/api/runtime/auth/bootstrap",
            headers={"Authorization": f"Bearer {RUNTIME_TOKEN}"},
            json={
                "email": "restart-admin@example.test",
                "display_name": "Restart Admin",
                "password": "Runtime-restart-test-password-2026",
            },
        )
        assert bootstrapped.status_code == 201, bootstrapped.text
        user_id = bootstrapped.json()["user"]["id"]
        csrf = first_runtime.cookies.get(CSRF_COOKIE)
        assert csrf

        listed = first_runtime.get("/api/runtime/auth/legacy-tokens")
        assert listed.status_code == 200, listed.text
        legacy_token_id = listed.json()[0]["id"]
        rotated = first_runtime.post(
            f"/api/runtime/auth/legacy-tokens/{legacy_token_id}/rotate",
            headers={"X-CSRF-Token": csrf},
        )
        assert rotated.status_code == 201, rotated.text
        replacement_token = rotated.json()["token"]
        session_cookie = first_runtime.cookies.get(SESSION_COOKIE)
        assert session_cookie

    # Recreate the deployed Runtime with its unchanged release snapshot and the same DB.
    # This models a restart or rollback to the immutable auth.json used before rotation.
    deployed_module = importlib.import_module("studio.deployed_runtime")
    restarted_app = deployed_module.create_deployed_runtime()
    with TestClient(restarted_app, base_url="https://testserver") as restarted_runtime:
        restarted_runtime.cookies.update({SESSION_COOKIE: session_cookie, CSRF_COOKIE: csrf})
        current_user = restarted_runtime.get("/api/runtime/auth/me")
        assert current_user.status_code == 200, current_user.text
        assert current_user.json()["id"] == user_id

        # A session cookie takes precedence over Authorization, so isolate Bearer checks.
        restarted_runtime.cookies.clear()
        old_token = restarted_runtime.get(
            "/api/runtime/blueprint",
            headers={"Authorization": f"Bearer {RUNTIME_TOKEN}"},
        )
        assert old_token.status_code == 401
        replacement = restarted_runtime.get(
            "/api/runtime/blueprint",
            headers={"Authorization": f"Bearer {replacement_token}"},
        )
        assert replacement.status_code == 200, replacement.text

        restarted_runtime.cookies.update({SESSION_COOKIE: session_cookie, CSRF_COOKIE: csrf})
        created = restarted_runtime.post(
            "/api/runtime/klient",
            json={"nazwa": "Dostęp po restarcie"},
            headers={"X-CSRF-Token": csrf},
        )
        assert created.status_code == 201, created.text
        events = restarted_runtime.get("/api/runtime/auth/security-events")
        assert events.status_code == 200, events.text
        assert any(
            event["event"] == "legacy_token_rotated" and event["actor_user_id"] == user_id
            for event in events.json()
        )


@pytest.mark.parametrize("app_fixture", ["deployed_app", "preview_app"])
def test_runtime_token_gate_holds_behind_configured_root_path(request, app_fixture):
    """``uvicorn --root-path`` keeps the prefix in ``request.url.path`` while routing strips it."""
    app = request.getfixturevalue(app_fixture)
    with TestClient(app, root_path="/prefix") as client:
        response = client.get("/prefix/api/runtime/blueprint")
        assert response.status_code == 401, response.text
        created = client.post("/prefix/api/runtime/klient", json={"nazwa": "Bez tokenu"})
        assert created.status_code == 401, created.text
