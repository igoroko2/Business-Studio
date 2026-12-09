"""Tests for encrypted, project-scoped integration connection management."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from core.integrations import IntegrationManifest, IntegrationRegistry
from studio.app import create_app
from studio.connections import (
    MAX_CONNECTION_REQUEST_BYTES,
    ConnectionCreateRequest,
    ConnectionManager,
    ConnectionUnavailable,
)
from studio.projects import ProjectStore

EXAMPLE_BLUEPRINT = Path(__file__).resolve().parents[2] / "blueprint" / "examples" / "mini-crm.json"
ACCESS_KEY = "local-connection-admin-key-long-enough-for-tests"


def manifest_document(**overrides):
    document = {
        "manifest_version": 1,
        "id": "example.mail",
        "version": "1.2.0",
        "name": "Przykładowa poczta",
        "description": "Deklaratywny kontrakt testowy.",
        "category": "communication",
        "type": "email",
        "status": "active",
        "documentation": "",
        "compatibility": {"min_version": "0.2.0"},
        "limits": {"timeout_seconds": 15, "requests_per_minute": 20},
        "auth_methods": ["api_key"],
        "credential_fields": [
            {"id": "api_key", "label": "Klucz API", "required": True},
        ],
        "actions": [],
        "triggers": [],
        "required_permissions": [],
    }
    document.update(overrides)
    return document


def create_project(store: ProjectStore) -> str:
    blueprint = json.loads(EXAMPLE_BLUEPRINT.read_text(encoding="utf-8"))
    return store.create(blueprint, "Test połączeń")["project"]["id"]


def build_manager(tmp_path, *, manifest=None, test_adapters=None, key=None):
    projects = ProjectStore(tmp_path / "projects.sqlite3")
    project_id = create_project(projects)
    selected_manifest = manifest or IntegrationManifest.model_validate(manifest_document())
    registry = IntegrationRegistry(manifests=[selected_manifest])
    encryption_key = key or Fernet.generate_key().decode("ascii")
    manager = ConnectionManager(
        tmp_path / "connections.sqlite3",
        ACCESS_KEY,
        [encryption_key],
        projects,
        registry,
        test_adapters=test_adapters,
    )
    request = ConnectionCreateRequest(
        project_id=project_id,
        integration_id=selected_manifest.id,
        integration_version=selected_manifest.version,
        environment="test",
        name="Poczta testowa",
        credentials={"api_key": "do-not-return-this-secret"},
    )
    return manager, projects, project_id, registry, request, encryption_key


def test_stores_credentials_encrypted_and_returns_metadata_only(tmp_path):
    manager, _, project_id, _, request, _ = build_manager(tmp_path)

    created = manager.create(request)
    listing = manager.list(project_id)
    wal_path = Path(f"{manager.path}-wal")
    on_disk = manager.path.read_bytes() + (wal_path.read_bytes() if wal_path.exists() else b"")

    assert created["enabled"] is True
    assert created["last_test_status"] == "never"
    assert listing[0]["id"] == created["id"]
    assert "credentials" not in created
    assert b"do-not-return-this-secret" not in on_disk


def test_connections_are_scoped_by_project_and_environment(tmp_path):
    manager, projects, project_id, _, request, _ = build_manager(tmp_path)
    created = manager.create(request)
    another_project_id = create_project(projects)
    production = request.model_copy(update={"environment": "production"})
    manager.create(production)

    assert [item["environment"] for item in manager.list(project_id)] == [
        "production",
        "test",
    ]
    assert manager.list(project_id, "test")[0]["id"] == created["id"]
    assert manager.list(another_project_id) == []
    with pytest.raises(ConnectionUnavailable, match="zakresie"):
        manager.run_with_credentials(
            created["id"],
            project_id=another_project_id,
            integration_id="example.mail",
            integration_version="1.2.0",
            environment="test",
            operation=lambda _: True,
        )


def test_rotation_resets_test_state_and_disabled_connection(tmp_path):
    manager, _, project_id, _, request, _ = build_manager(
        tmp_path,
        test_adapters={("example.mail", "1.2.0"): lambda credentials: True},
    )
    created = manager.create(request)
    assert manager.test(created["id"])["success"] is True
    disabled = manager.set_enabled(created["id"], False)
    assert disabled["enabled"] is False
    with pytest.raises(ConnectionUnavailable, match="wyłączone"):
        manager.test(created["id"])

    rotated = manager.rotate(created["id"], {"api_key": "rotated-secret"})
    assert rotated["enabled"] is False
    assert rotated["last_test_status"] == "never"
    assert rotated["last_test_at"] is None
    assert rotated["rotated_at"] >= created["rotated_at"]
    manager.set_enabled(created["id"], True)
    value = manager.run_with_credentials(
        created["id"],
        project_id=project_id,
        integration_id="example.mail",
        integration_version="1.2.0",
        environment="test",
        operation=lambda credentials: credentials["api_key"],
    )
    assert value == "rotated-secret"


def test_production_credentials_cannot_be_sent_to_test_adapter(tmp_path):
    manager, _, _, _, request, _ = build_manager(
        tmp_path,
        test_adapters={("example.mail", "1.2.0"): lambda credentials: True},
    )
    production = request.model_copy(update={"environment": "production"})
    created = manager.create(production)

    with pytest.raises(ConnectionUnavailable, match="wyłącznie dla środowiska testowego"):
        manager.test(created["id"])

    assert manager.list(production.project_id)[0]["last_test_status"] == "never"


def test_delete_removes_active_connection_and_preserves_metadata_audit(tmp_path):
    manager, _, project_id, _, request, _ = build_manager(tmp_path)
    created = manager.create(request)

    manager.delete(created["id"])

    assert manager.list(project_id) == []
    assert manager.audit_events(project_id)[0]["action"] == "deleted"
    assert manager.audit_events(project_id)[0]["connection_id"] == created["id"]


def test_manifest_drift_marks_connection_stale_and_blocks_use(tmp_path):
    manager, projects, project_id, registry, request, encryption_key = build_manager(tmp_path)
    created = manager.create(request)
    changed = IntegrationManifest.model_validate(
        manifest_document(description="Ta sama wersja ze zmienioną treścią.")
    )
    updated_manager = ConnectionManager(
        manager.path,
        ACCESS_KEY,
        [encryption_key],
        projects,
        IntegrationRegistry(manifests=[changed]),
    )

    assert updated_manager.list(project_id)[0]["manifest_status"] == "changed_or_missing"
    with pytest.raises(ConnectionUnavailable, match="(?i)manifest"):
        updated_manager.run_with_credentials(
            created["id"],
            project_id=project_id,
            integration_id="example.mail",
            integration_version="1.2.0",
            environment="test",
            operation=lambda _: True,
        )


def test_master_encryption_key_rotation_reencrypts_all_connections(tmp_path):
    manager, projects, project_id, registry, request, old_key = build_manager(tmp_path)
    created = manager.create(request)
    new_key = Fernet.generate_key().decode("ascii")
    keyring_manager = ConnectionManager(
        manager.path,
        ACCESS_KEY,
        [new_key, old_key],
        projects,
        registry,
    )

    assert keyring_manager.rotate_encryption_keys() == 1
    new_manager = ConnectionManager(
        manager.path,
        ACCESS_KEY,
        [new_key],
        projects,
        registry,
    )
    assert new_manager.run_with_credentials(
        created["id"],
        project_id=project_id,
        integration_id="example.mail",
        integration_version="1.2.0",
        environment="test",
        operation=lambda credentials: credentials["api_key"],
    ) == "do-not-return-this-secret"
    assert new_manager.audit_events(project_id)[0]["action"] == "encryption_key_rotated"


def test_api_auth_and_invalid_payload_never_echo_provider_secret(tmp_path):
    manager, projects, project_id, registry, request, _ = build_manager(tmp_path)
    app = create_app(
        serve_builder_ui=False,
        project_store=projects,
        integration_registry=registry,
        connection_manager=manager,
    )
    secret = "malformed-secret-must-not-be-echoed"

    with TestClient(app) as client:
        unauthorized = client.get(
            "/api/connections",
            params={"project_id": project_id},
        )
        assert unauthorized.status_code == 401
        headers = {"X-Studio-Connections-Key": ACCESS_KEY}
        invalid = client.post(
            "/api/connections",
            headers=headers,
            json={
                "project_id": project_id,
                "integration_id": "example.mail",
                "integration_version": "1.2.0",
                "environment": "test",
                "name": "Błędna poczta",
                "credentials": {"api_key": secret, "unlisted": "x"},
            },
        )
        assert invalid.status_code == 422
        assert secret not in invalid.text

        response = client.post(
            "/api/connections",
            headers=headers,
            json=request.model_dump(),
        )
        assert response.status_code == 201
        assert "do-not-return-this-secret" not in response.text
        assert "encrypted_credentials" not in response.text
        connection_id = response.json()["connection"]["id"]

        rotated = client.put(
            f"/api/connections/{connection_id}/credentials",
            headers=headers,
            json={"credentials": {"api_key": "rotated-secret-not-returned"}},
        )
        assert rotated.status_code == 200
        assert "rotated-secret-not-returned" not in rotated.text


def test_api_rejects_oversized_connection_request_before_json_parsing(tmp_path):
    manager, projects, project_id, registry, _request, _ = build_manager(tmp_path)
    app = create_app(
        serve_builder_ui=False,
        project_store=projects,
        integration_registry=registry,
        connection_manager=manager,
    )

    with TestClient(app) as client:
        response = client.post(
            "/api/connections",
            headers={"X-Studio-Connections-Key": ACCESS_KEY},
            content=b" " * (MAX_CONNECTION_REQUEST_BYTES + 1),
        )

    assert response.status_code == 413


def test_test_adapter_failure_is_generic_and_never_leaks_exception(tmp_path):
    secret = "credential-leaked-if-exception-is-serialized"

    def failing_tester(credentials):
        raise RuntimeError(f"Provider rejected {credentials['api_key']} / {secret}")

    manager, projects, project_id, registry, request, _ = build_manager(
        tmp_path,
        test_adapters={("example.mail", "1.2.0"): failing_tester},
    )
    created = manager.create(request)
    app = create_app(
        serve_builder_ui=False,
        project_store=projects,
        integration_registry=registry,
        connection_manager=manager,
    )

    with TestClient(app) as client:
        response = client.post(
            f"/api/connections/{created['id']}/test",
            headers={"X-Studio-Connections-Key": ACCESS_KEY},
        )

    assert response.status_code == 200
    assert secret not in response.text
    assert "do-not-return-this-secret" not in response.text
    assert response.json()["success"] is False
    assert manager.list(project_id)[0]["last_test_status"] == "failed"


def test_environment_configuration_requires_both_protection_keys(monkeypatch, tmp_path):
    projects = ProjectStore(tmp_path / "projects.sqlite3")
    registry = IntegrationRegistry()
    monkeypatch.setenv("BUSINESS_STUDIO_CONNECTIONS_ACCESS_KEY", ACCESS_KEY)
    monkeypatch.delenv("BUSINESS_STUDIO_CONNECTIONS_FERNET_KEYS", raising=False)

    with pytest.raises(RuntimeError, match="wymagane są oba ustawienia"):
        ConnectionManager.from_environment(projects, registry)

    monkeypatch.delenv("BUSINESS_STUDIO_CONNECTIONS_ACCESS_KEY")
    assert ConnectionManager.from_environment(projects, registry) is None
