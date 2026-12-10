"""Email Preview contract and sink must never contact an SMTP server."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.pool import StaticPool

from core.blueprint import Blueprint, BlueprintMeta, IntegrationCallStep, Workflow, WorkflowTrigger
from core.integrations import IntegrationManifest, IntegrationRegistry
from core.loader import load_document
from runtime.email_integrations import EmailIntegrationError, create_email_test_actions
from runtime.permissions import RuntimePrincipal
from runtime.rest_config import load_rest_integration_actions
from runtime.rest_integrations import RestOriginAllowlist
from runtime.schema import apply_schema
from runtime.workflows import WorkflowExecutor, _workflow_runs
from studio.app import create_app
from studio.connections import ConnectionCreateRequest, ConnectionManager
from studio.previews import PreviewManager
from studio.projects import ProjectStore
from studio.runtime_integrations import RuntimeIntegrationConfigError, prepare_runtime_integrations

MANIFEST_PATH = (
    Path(__file__).resolve().parents[1]
    / "studio"
    / "integration_manifests"
    / "business-studio.email-preview.json"
)


def email_manifest() -> IntegrationManifest:
    return IntegrationManifest.model_validate(json.loads(MANIFEST_PATH.read_text(encoding="utf-8")))


def email_blueprint(manifest: IntegrationManifest) -> Blueprint:
    registry = IntegrationRegistry(manifests=[manifest])
    step = IntegrationCallStep.model_validate(
        {
            "type": "integration_call",
            "integration": manifest.id,
            "integration_version": manifest.version,
            "integration_sha256": registry.fingerprint(manifest),
            "action": manifest.actions[0].id,
            "connection_name": "safe-preview",
            "payload": {
                "recipient": "test@example.com",
                "subject": "Test",
                "text_body": "Synthetic message",
            },
        }
    )
    return Blueprint(
        meta=BlueprintMeta(name="Email sink test"),
        workflows=[
            Workflow(
                id="email_test",
                name="Test email",
                trigger=WorkflowTrigger(event="manual"),
                steps=[step],
            )
        ],
    )


def test_email_preview_sink_returns_receipt_without_storing_message_content():
    manifest = email_manifest()
    actions = create_email_test_actions(
        [manifest], [f"{manifest.id}@{manifest.version}:safe-preview"]
    )
    result = actions[f"{manifest.id}@{manifest.version}:send_test_message"](
        {
            "recipient": "test@example.com",
            "subject": "Synthetic only",
            "text_body": "This body is never sent or persisted by the sink.",
            "_connection_name": "safe-preview",
        },
        RuntimePrincipal(role="admin", user_id="preview-user"),
    )
    assert result["accepted"] is True
    assert result["delivery_mode"] == "test_sink"
    assert result["message_id"].startswith("test-")


@pytest.mark.parametrize(
    "payload",
    [
        {
            "recipient": "victim@example.com\r\nBcc: other@example.com",
            "subject": "Hi",
            "text_body": "x",
        },
        {"recipient": "test@example.com", "subject": "bad\r\nBcc: x", "text_body": "x"},
        {"recipient": "test@example.com", "subject": "Hi", "text_body": "x" * 100_001},
    ],
)
def test_email_preview_sink_rejects_header_injection_and_oversized_content(payload):
    manifest = email_manifest()
    actions = create_email_test_actions(
        [manifest], [f"{manifest.id}@{manifest.version}:safe-preview"]
    )
    with pytest.raises(EmailIntegrationError):
        actions[f"{manifest.id}@{manifest.version}:send_test_message"](
            {**payload, "_connection_name": "safe-preview"},
            RuntimePrincipal(role="admin", user_id="preview-user"),
        )


def test_email_preview_sink_requires_a_verified_test_connection():
    manifest = email_manifest()
    actions = create_email_test_actions([manifest], [])
    with pytest.raises(EmailIntegrationError, match="testowego połączenia"):
        actions[f"{manifest.id}@{manifest.version}:send_test_message"](
            {
                "recipient": "test@example.com",
                "subject": "Test",
                "text_body": "Synthetic",
                "_connection_name": "production",
            },
            RuntimePrincipal(role="admin", user_id="preview-user"),
        )


def test_preview_only_email_is_project_scoped_and_blocked_from_deployment(tmp_path):
    manifest = email_manifest()
    registry = IntegrationRegistry(manifests=[manifest])
    source = Path(__file__).resolve().parents[2] / "blueprint" / "examples" / "mini-crm.json"
    document = json.loads(source.read_text(encoding="utf-8"))
    projects = ProjectStore(tmp_path / "projects.sqlite3")
    project_id = projects.create(document, "Email Preview") ["project"]["id"]
    other_project_id = projects.create(document, "Other Project") ["project"]["id"]
    connections = ConnectionManager(
        tmp_path / "connections.sqlite3",
        "preview-email-manager-key-long-enough",
        [Fernet.generate_key().decode("ascii")],
        projects,
        registry,
    )
    connections.create(
        ConnectionCreateRequest(
            project_id=project_id,
            integration_id=manifest.id,
            integration_version=manifest.version,
            environment="test",
            name="safe-preview",
            credentials={},
        )
    )
    blueprint = email_blueprint(manifest)

    prepared = prepare_runtime_integrations(
        blueprint,
        project_id,
        connections,
        registry,
        RestOriginAllowlist(),
        environment="test",
    )
    assert prepared["credentials_by_connection"] == {}
    assert prepared["origins"] == {}
    assert prepared["email_test_connections"] == [
        f"{manifest.id}@{manifest.version}:safe-preview"
    ]
    assert any(item["severity"] == "warning" for item in registry.validate_blueprint(blueprint))

    with pytest.raises(RuntimeIntegrationConfigError, match="innego projektu|testowego"):
        prepare_runtime_integrations(
            blueprint,
            other_project_id,
            connections,
            registry,
            RestOriginAllowlist(),
            environment="test",
        )
    with pytest.raises(RuntimeIntegrationConfigError, match="wyłącznie w Live Preview"):
        prepare_runtime_integrations(
            blueprint,
            project_id,
            connections,
            registry,
            RestOriginAllowlist(),
            environment="production",
        )


def test_runtime_email_loader_only_registers_preview_sink(tmp_path):
    manifest = email_manifest()
    key = f"{manifest.id}@{manifest.version}:safe-preview"
    callbacks = load_rest_integration_actions(
        [manifest.model_dump(mode="json")],
        {},
        None,
        config_root=tmp_path,
        email_test_connections=[key],
        environment="test",
    )
    assert f"{manifest.id}@{manifest.version}:send_test_message" in callbacks
    with pytest.raises(ValueError, match="Runtime produkcyjnym"):
        load_rest_integration_actions(
            [manifest.model_dump(mode="json")],
            {},
            None,
            config_root=tmp_path,
            email_test_connections=[key],
            environment="production",
        )


def test_live_preview_runs_email_sink_without_network_or_message_retention(tmp_path):
    manifest = email_manifest()
    registry = IntegrationRegistry(manifests=[manifest])
    example = Path(__file__).resolve().parents[2] / "blueprint" / "examples" / "mini-crm.json"
    document = json.loads(example.read_text(encoding="utf-8"))
    document["workflows"] = [
        {
            "id": "preview_email_sink",
            "name": "Testowa wiadomość",
            "trigger": {"event": "manual"},
            "steps": [
                {
                    "type": "integration_call",
                    "integration": manifest.id,
                    "integration_version": manifest.version,
                    "integration_sha256": registry.fingerprint(manifest),
                    "action": manifest.actions[0].id,
                    "connection_name": "safe-preview",
                    "payload": {
                        "recipient": "test@example.com",
                        "subject": "Synthetic preview",
                        "text_body": "NO_NETWORK_EMAIL_BODY_SENTINEL",
                    },
                },
            ],
        }
    ]
    loaded = load_document(document)
    assert loaded.ok, loaded.problems
    projects = ProjectStore(tmp_path / "projects.sqlite3")
    project_id = projects.create(document, "Email Preview E2E")["project"]["id"]
    connections = ConnectionManager(
        tmp_path / "connections.sqlite3",
        "preview-email-manager-key-long-enough",
        [Fernet.generate_key().decode("ascii")],
        projects,
        registry,
    )
    connections.create(
        ConnectionCreateRequest(
            project_id=project_id,
            integration_id=manifest.id,
            integration_version=manifest.version,
            environment="test",
            name="safe-preview",
            credentials={},
        )
    )
    runtime_ui = tmp_path / "runtime-ui"
    runtime_ui.mkdir()
    (runtime_ui / "index.html").write_text(
        '<!doctype html><html><div id="root"></div></html>', encoding="utf-8"
    )
    manager = PreviewManager(
        "email-preview-test-key-at-least-thirty-two-chars",
        root=tmp_path / "previews",
        runtime_ui_dir=runtime_ui,
        startup_timeout=15,
    )
    try:
        with TestClient(
            create_app(
                preview_manager=manager,
                project_store=projects,
                integration_registry=registry,
                connection_manager=connections,
            )
        ) as client:
            headers = {"X-Studio-Preview-Key": "email-preview-test-key-at-least-thirty-two-chars"}
            started = client.post(
                "/api/previews",
                params={"project_id": project_id},
                headers=headers,
                json=document,
            )
            assert started.status_code == 200, started.text
            preview_id = started.json()["id"]
            run = client.post(
                f"/api/previews/{preview_id}/workflows/preview_email_sink/run",
                headers=headers,
            )
            assert run.status_code == 200, run.text
            assert run.json()["status"] == "success"
            assert run.json()["steps"][0]["integration"] == manifest.id
            assert run.json()["steps"][0]["status"] == "success"
            assert "NO_NETWORK_EMAIL_BODY_SENTINEL" not in run.text
            history = client.get(
                f"/api/previews/{preview_id}/workflow-runs?limit=20", headers=headers
            )
            assert history.status_code == 200
            assert "NO_NETWORK_EMAIL_BODY_SENTINEL" not in history.text
            stopped = client.delete(f"/api/previews/{preview_id}", headers=headers)
            assert stopped.status_code == 204
    finally:
        manager.close()


def test_email_preview_sink_supports_durable_record_workflows_without_network(tmp_path):
    manifest = email_manifest()
    registry = IntegrationRegistry(manifests=[manifest])
    key = f"{manifest.id}@{manifest.version}:safe-preview"
    callback_map = load_rest_integration_actions(
        [manifest.model_dump(mode="json")],
        {},
        None,
        config_root=tmp_path,
        email_test_connections=[key],
        environment="test",
    )
    example = Path(__file__).resolve().parents[2] / "blueprint" / "examples" / "mini-crm.json"
    document = json.loads(example.read_text(encoding="utf-8"))
    document["workflows"] = [
        {
            "id": "preview_email_on_create",
            "name": "Testowa wiadomość po utworzeniu klienta",
            "trigger": {"event": "record.created", "entity": "klient"},
            "steps": [
                {
                    "type": "integration_call",
                    "integration": manifest.id,
                    "integration_version": manifest.version,
                    "integration_sha256": registry.fingerprint(manifest),
                    "action": manifest.actions[0].id,
                    "connection_name": "safe-preview",
                    "payload": {
                        "recipient": "test@example.com",
                        "subject": "Synthetic record event",
                        "text_body": "NO_NETWORK_DURABLE_EMAIL_SENTINEL",
                    },
                }
            ],
        }
    ]
    loaded = load_document(document)
    assert loaded.ok, loaded.problems
    assert loaded.blueprint is not None

    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        future=True,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    try:
        apply_schema(engine, loaded.blueprint)
        executor = WorkflowExecutor(
            loaded.blueprint,
            engine,
            integration_actions=callback_map,
            integration_registry=registry,
        )
        executor.records.create(
            "klient",
            {"nazwa": "Syntetyczny klient"},
            RuntimePrincipal(role="admin", user_id="preview-user"),
        )

        result = executor.run_next_job()

        assert result is not None
        assert result["status"] == "completed"
        assert result["runs"][0]["status"] == "success"
        assert result["runs"][0]["steps"][0]["status"] == "success"
        assert "NO_NETWORK_DURABLE_EMAIL_SENTINEL" not in json.dumps(result)
        with engine.connect() as connection:
            details = connection.execute(select(_workflow_runs.c.detail)).scalars().all()
        assert all("NO_NETWORK_DURABLE_EMAIL_SENTINEL" not in detail for detail in details)
        assert executor.queue.list_jobs(limit=10)[0]["status"] == "completed"
    finally:
        engine.dispose()


def test_scheduled_filtered_alert_workflow_uses_preview_email_sink_without_network(tmp_path):
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import update

    from runtime.workflows import _workflow_schedules

    manifest = email_manifest()
    registry = IntegrationRegistry(manifests=[manifest])
    action_key = f"{manifest.id}@{manifest.version}:{manifest.actions[0].id}"
    connection_key = f"{manifest.id}@{manifest.version}:safe-preview"
    configured_actions = load_rest_integration_actions(
        [manifest.model_dump(mode="json")],
        {},
        None,
        config_root=tmp_path,
        email_test_connections=[connection_key],
        environment="test",
    )
    submitted_subjects: list[str] = []
    preview_sink = configured_actions[action_key]

    def record_preview_submission(
        payload, principal, *, idempotency_key=None, timeout_seconds=None
    ):
        submitted_subjects.append(payload["subject"])
        return preview_sink(
            payload,
            principal,
            idempotency_key=idempotency_key,
            timeout_seconds=timeout_seconds,
        )

    example = Path(__file__).resolve().parents[2] / "blueprint" / "examples" / "mini-crm.json"
    document = json.loads(example.read_text(encoding="utf-8"))
    document["workflows"] = [
        {
            "id": "daily_sent_offer_alert",
            "name": "Codzienny alert wysłanych ofert",
            "trigger": {
                "event": "scheduled",
                "interval_seconds": 60,
            },
            "run_as_role": "admin",
            "steps": [
                {
                    "type": "query_records",
                    "entity": "oferta",
                    "variable": "alerts",
                    "limit": 100,
                    "filters": [
                        {"field": "stan", "operator": "equals", "value": "wyslana"}
                    ],
                },
                {
                    "type": "for_each",
                    "items": {"ref": "variables.alerts"},
                    "item_variable": "alert",
                    "steps": [
                        {
                            "type": "integration_call",
                            "integration": manifest.id,
                            "integration_version": manifest.version,
                            "integration_sha256": registry.fingerprint(manifest),
                            "action": manifest.actions[0].id,
                            "connection_name": "safe-preview",
                            "payload": {
                                "recipient": "test@example.com",
                                "subject": {"ref": "variables.alert.numer"},
                                "text_body": "Syntetyczny alert testowy.",
                            },
                        }
                    ],
                },
            ],
        }
    ]
    loaded = load_document(document)
    assert loaded.ok, loaded.problems
    assert loaded.blueprint is not None

    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        future=True,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    try:
        apply_schema(engine, loaded.blueprint)
        executor = WorkflowExecutor(
            loaded.blueprint,
            engine,
            integration_actions={action_key: record_preview_submission},
            integration_registry=registry,
        )
        admin = RuntimePrincipal(role="admin", user_id="synthetic-alert-test")
        client = executor.records.create("klient", {"nazwa": "Syntetyczny klient"}, admin)
        executor.records.create(
            "oferta",
            {"numer": "SYN-ALERT-001", "klient": client["id"], "wartosc": 100, "stan": "wyslana"},
            admin,
        )
        executor.records.create(
            "oferta",
            {"numer": "SYN-NO-ALERT-002", "klient": client["id"], "wartosc": 50, "stan": "szkic"},
            admin,
        )

        now = datetime(2026, 12, 10, 9, 0, tzinfo=UTC)
        with engine.begin() as connection:
            connection.execute(
                update(_workflow_schedules).values(next_run_at=now - timedelta(seconds=1))
            )

        scheduled = executor.run_due_schedules(now=now)
        assert len(scheduled) == 1
        assert scheduled[0]["workflow_id"] == "daily_sent_offer_alert"

        result = executor.run_next_job(now=now)

        assert result is not None
        assert result["status"] == "completed", result
        assert result["runs"][0]["status"] == "success"
        assert submitted_subjects == ["SYN-ALERT-001"]
        assert executor.queue.list_jobs(limit=10)[0]["status"] == "completed"
        assert "Syntetyczny alert testowy." not in json.dumps(result)
        with engine.connect() as connection:
            details = connection.execute(select(_workflow_runs.c.detail)).scalars().all()
        assert all("Syntetyczny alert testowy." not in detail for detail in details)
    finally:
        engine.dispose()
