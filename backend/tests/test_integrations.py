"""Tests for the declarative, non-executable integration registry."""

from __future__ import annotations

import hashlib
import json

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from core.blueprint import (
    Blueprint,
    BlueprintMeta,
    IntegrationCallStep,
    Workflow,
    WorkflowTrigger,
    WorkflowValueReference,
)
from core.integrations import (
    IntegrationManifest,
    IntegrationRegistry,
    IntegrationRegistryError,
)
from studio.app import create_app


def manifest_document(**overrides):
    document = {
        "manifest_version": 1,
        "id": "example.mail",
        "version": "1.2.0",
        "name": "Przykładowa poczta",
        "description": "Deklaratywny kontrakt dostawcy.",
        "category": "communication",
        "type": "email",
        "status": "active",
        "documentation": "",
        "compatibility": {"min_version": "0.2.0"},
        "limits": {"timeout_seconds": 15, "requests_per_minute": 20},
        "auth_methods": ["api_key"],
        "credential_fields": [{"id": "api_key", "label": "Klucz API", "required": True}],
        "actions": [{
            "id": "send_message",
            "name": "Wyślij wiadomość",
            "inputs": [{"id": "recipient", "label": "Odbiorca", "type": "text", "required": True}],
            "outputs": [{"id": "accepted", "label": "Przyjęto", "type": "boolean"}],
            "required_permissions": ["send"],
        }],
        "triggers": [],
        "required_permissions": [],
    }
    document.update(overrides)
    return document


def test_registry_loads_and_returns_only_versioned_contract_metadata(tmp_path):
    path = tmp_path / "mail.json"
    path.write_text(json.dumps(manifest_document()), encoding="utf-8")
    registry = IntegrationRegistry(root=tmp_path)
    app = create_app(serve_builder_ui=False, integration_registry=registry)

    with TestClient(app) as client:
        response = client.get("/api/integrations")
        assert response.status_code == 200
        result = response.json()
        assert result["credentials_included"] is False
        assert result["executable_code_loaded"] is False
        item = result["integrations"][0]
        assert (item["id"], item["version"]) == ("example.mail", "1.2.0")
        assert item["actions"][0]["id"] == "send_message"
        assert len(item["manifest_sha256"]) == 64
        assert "value" not in item["credential_fields"][0]
        detail = client.get("/api/integrations/example.mail/1.2.0")
        assert detail.status_code == 200
        assert detail.json()["manifest"]["manifest_sha256"] == item["manifest_sha256"]
        assert client.get("/api/integrations/example.mail/9.9.9").status_code == 404


def test_registry_rejects_executable_entrypoints_and_duplicate_action_ids():
    with pytest.raises(ValidationError):
        IntegrationManifest.model_validate({**manifest_document(), "entrypoint": "module:run"})

    with pytest.raises(ValidationError, match="unikalne"):
        IntegrationManifest.model_validate(manifest_document(actions=[
            {"id": "send_message", "name": "A"},
            {"id": "send_message", "name": "B"},
        ]))

    with pytest.raises(ValidationError):
        IntegrationManifest.model_validate({
            **manifest_document(), "limits": {"timeout_seconds": 1000}
        })


def test_adding_email_contract_fields_keeps_legacy_manifest_fingerprints_stable():
    manifest = IntegrationManifest.model_validate(manifest_document())
    legacy_document = manifest.model_dump(mode="json")
    for action in legacy_document["actions"]:
        action.pop("email", None)
        action.pop("preview_only", None)
    canonical = json.dumps(
        legacy_document, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    expected = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    assert IntegrationRegistry.fingerprint(manifest) == expected

    with pytest.raises(ValidationError, match="SHA-256 manifestu"):
        IntegrationCallStep(
            type="integration_call",
            integration="example.mail",
            integration_version="1.2.0",
            action="send_message",
        )


def test_registry_rejects_duplicate_provider_version(tmp_path):
    path = tmp_path / "mail.json"
    contents = json.dumps(manifest_document())
    path.write_text(contents, encoding="utf-8")
    (tmp_path / "mail-copy.json").write_text(contents, encoding="utf-8")

    with pytest.raises(IntegrationRegistryError, match="Powtórzony manifest integracji"):
        IntegrationRegistry(root=tmp_path)


def test_registry_rejects_duplicate_json_keys(tmp_path):
    (tmp_path / "bad.json").write_text(
        '{"manifest_version":1,"manifest_version":1}', encoding="utf-8"
    )

    with pytest.raises(IntegrationRegistryError, match="Nieprawidłowy manifest integracji"):
        IntegrationRegistry(root=tmp_path)


def test_registry_validates_pinned_action_inputs_recursively():
    from core.blueprint import BranchStep, WorkflowCondition

    manifest = IntegrationManifest.model_validate(manifest_document())
    registry = IntegrationRegistry(manifests=[manifest])
    manifest_sha256 = registry.fingerprint(manifest)
    blueprint = Blueprint(
        meta=BlueprintMeta(name="Test"),
        workflows=[Workflow(
            id="notify",
            name="Powiadom",
            trigger=WorkflowTrigger(event="manual"),
            steps=[BranchStep(
                type="branch",
                condition=WorkflowCondition(ref="trigger.event", operator="is_set"),
                then_steps=[IntegrationCallStep(
                    type="integration_call",
                    integration="example.mail",
                    integration_version="1.2.0",
                    integration_sha256=manifest_sha256,
                    action="send_message",
                    payload={"unknown": "x"},
                )],
            )],
        )],
    )

    problems = registry.validate_blueprint(blueprint)

    assert len(problems) == 2
    assert {problem["where"] for problem in problems} == {
        "workflows.notify.steps[0].then_steps[0]",
        "workflows.notify.steps[0].then_steps[0].payload.unknown",
    }
    assert all(problem["severity"] == "error" for problem in problems)


def test_registry_accepts_dynamic_reference_for_declared_input():
    manifest = IntegrationManifest.model_validate(manifest_document())
    registry = IntegrationRegistry(manifests=[manifest])
    manifest_sha256 = registry.fingerprint(manifest)
    blueprint = Blueprint(
        meta=BlueprintMeta(name="Test"),
        workflows=[Workflow(
            id="notify",
            name="Powiadom",
            trigger=WorkflowTrigger(event="manual"),
            steps=[IntegrationCallStep(
                type="integration_call",
                integration="example.mail",
                integration_version="1.2.0",
                integration_sha256=manifest_sha256,
                action="send_message",
                payload={"recipient": WorkflowValueReference(ref="trigger.event")},
            )],
        )],
    )

    assert registry.validate_blueprint(blueprint) == []


def test_registry_rejects_manifest_content_changed_without_version_bump():
    original = IntegrationManifest.model_validate(manifest_document())
    original_registry = IntegrationRegistry(manifests=[original])
    blueprint = Blueprint(
        meta=BlueprintMeta(name="Test"),
        workflows=[Workflow(
            id="notify",
            name="Powiadom",
            trigger=WorkflowTrigger(event="manual"),
            steps=[IntegrationCallStep(
                type="integration_call",
                integration="example.mail",
                integration_version="1.2.0",
                integration_sha256=original_registry.fingerprint(original),
                action="send_message",
                payload={"recipient": "test@example.invalid"},
            )],
        )],
    )
    changed = IntegrationManifest.model_validate({
        **manifest_document(), "description": "Inny kontrakt przy tej samej wersji."
    })
    changed_registry = IntegrationRegistry(manifests=[changed])

    problems = changed_registry.validate_blueprint(blueprint)

    assert len(problems) == 1
    assert "zmieniła się bez zmiany jego wersji" in problems[0]["message"]


def test_studio_blueprint_check_blocks_unregistered_pinned_integration():
    blueprint = Blueprint(
        meta=BlueprintMeta(name="Test"),
        workflows=[Workflow(
            id="notify",
            name="Powiadom",
            trigger=WorkflowTrigger(event="manual"),
            steps=[IntegrationCallStep(
                type="integration_call",
                integration="unknown.provider",
                integration_version="2.0.0",
                integration_sha256="a" * 64,
                action="send_message",
            )],
        )],
    )
    app = create_app(serve_builder_ui=False, integration_registry=IntegrationRegistry())

    with TestClient(app) as client:
        response = client.post("/api/blueprint/validate", json=blueprint.model_dump(mode="json"))

    assert response.status_code == 200
    result = response.json()
    assert result["valid"] is False
    assert result["publishable"] is False
    assert any(
        "Nie znaleziono przypiętej integracji" in item["message"]
        for item in result["problems"]
    )
