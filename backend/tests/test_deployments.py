"""Release history and staged deployment behavior."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from core.integrations import IntegrationManifest, IntegrationRegistry
from runtime.licensing import (
    FORMAT_VERSION,
    PRODUCT_ID,
    SCOPE_RUNTIME,
    TrustedKey,
    TrustStore,
    signing_input,
)
from studio.app import create_app
from studio.deployments import (
    POSTGRES_IMAGE,
    BackupManager,
    DeploymentError,
    DeploymentManager,
    ReleaseStore,
)

EXAMPLE = Path(__file__).resolve().parents[2] / "blueprint" / "examples" / "mini-crm.json"
LICENSE_KEY_ID = "bs-test-a"


def rest_integration_manifest():
    return IntegrationManifest.model_validate(
        {
            "id": "example.api",
            "version": "1.0.0",
            "name": "Test API",
            "category": "testing",
            "type": "rest",
            "compatibility": {"min_version": "0.2.0"},
            "auth_methods": ["api_key"],
            "credential_fields": [{"id": "token", "label": "Token"}],
            "rest_auth": {"method": "bearer", "api_key_field": "token"},
            "actions": [
                {
                    "id": "get_item",
                    "name": "Pobierz element",
                    "rest": {"method": "GET", "path": "/items"},
                }
            ],
        }
    )


def blueprint_with_rest_call(manager, document):
    result = json.loads(json.dumps(document))
    manifest = manager.integration_registry.get("example.api", "1.0.0")
    assert manifest is not None
    result["workflows"] = [
        {
            "id": "call_api",
            "name": "Call API",
            "trigger": {"event": "manual"},
            "steps": [
                {
                    "type": "integration_call",
                    "integration": manifest.id,
                    "integration_version": manifest.version,
                    "integration_sha256": manager.integration_registry.fingerprint(manifest),
                    "action": "get_item",
                    "connection_name": "crm-api",
                    "payload": {},
                }
            ],
        }
    ]
    return result


@pytest.fixture
def deployment_manager(tmp_path):
    private_key = Ed25519PrivateKey.generate()
    public_key = private_key.public_key().public_bytes_raw()
    commands = []

    def command_runner(args, *, cwd, timeout):
        commands.append((args, cwd, timeout))

    manager = DeploymentManager(
        tmp_path,
        "management-key-that-is-at-least-32-characters",
        TrustStore([TrustedKey(LICENSE_KEY_ID, public_key, "active")]),
        command_runner=command_runner,
        health_check=lambda _url, timeout=90: True,
        integration_registry=IntegrationRegistry(manifests=[rest_integration_manifest()]),
    )
    document = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    now = datetime.now(UTC)
    payload = {
        "format_version": FORMAT_VERSION,
        "product": PRODUCT_ID,
        "key_id": LICENSE_KEY_ID,
        "license_id": "license-test",
        "customer_id": "customer-test",
        "app_id": "",
        "installation_id": "",
        "issued_at": (now - timedelta(days=1)).isoformat(),
        "activated_at": (now - timedelta(days=1)).isoformat(),
        "expires_at": (now + timedelta(days=365)).isoformat(),
        "scope": SCOPE_RUNTIME,
        "modules": [],
    }
    yield manager, document, private_key, payload, commands


def signed_license(private_key, payload):
    payload = dict(payload)
    signature = private_key.sign(signing_input(payload))
    return {"payload": payload, "signature": base64.b64encode(signature).decode("ascii")}


def make_app(manager, document):
    created = manager.create_app(document, "Initial draft")
    app_id = created["app_id"]
    manager.publish(app_id, 1)
    return app_id, created


def test_release_versions_are_immutable_and_rollback_creates_new_draft(
    deployment_manager,
):
    manager, document, _private_key, _payload, _commands = deployment_manager
    pinned_document = json.loads(json.dumps(document))
    pinned_document["modules"] = [
        {
            "id": "business.crm",
            "version": "1.0.0",
            "manifest_sha256": "a" * 64,
            "configuration": {},
            "enabled": True,
            "contributions": {"entities": [], "pages": [], "roles": [], "workflows": []},
        }
    ]
    app_id, created = make_app(manager, pinned_document)

    first = manager.store.get_version(app_id, 1)
    assert first["status"] == "published"
    assert first["source_version"] is None
    assert first["published_at"]
    assert first["blueprint"]["blueprint_version"] == 1
    assert first["blueprint"]["app_version"] == "0.1.0"
    assert first["blueprint"]["modules"][0]["version"] == "1.0.0"
    assert (
        first["sha256"]
        == hashlib.sha256(
            json.dumps(
                first["blueprint"], sort_keys=True, separators=(",", ":"), ensure_ascii=False
            ).encode("utf-8")
        ).hexdigest()
    )
    assert first["component_versions"]
    assert created["installation_id"]

    with pytest.raises(DeploymentError, match="niezmienna"):
        manager.publish(app_id, 1)

    updated = json.loads(json.dumps(pinned_document))
    updated["meta"] = {**pinned_document["meta"], "description": "Nowy opis"}
    updated["modules"][0]["version"] = "1.1.0"
    updated["modules"][0]["manifest_sha256"] = "b" * 64
    second = manager.create_version(app_id, updated, "Updated description")
    manager.publish(app_id, second["version"])
    assert second["blueprint"]["modules"][0]["version"] == "1.1.0"
    assert manager.store.get_version(app_id, 1)["blueprint"]["modules"][0]["version"] == "1.0.0"
    rolled_back = manager.rollback_version(app_id, 1, "Restore published v1")

    assert rolled_back["status"] == "draft"
    assert rolled_back["change_type"] == "rollback"
    assert rolled_back["source_version"] == 1
    assert rolled_back["blueprint"]["blueprint_version"] == 3
    assert rolled_back["blueprint"]["app_version"] == "0.1.2"
    assert [item["version"] for item in manager.store.list_versions(app_id)] == [3, 2, 1]


def test_rollback_source_must_be_published_and_belong_to_the_same_app(deployment_manager):
    manager, document, _private_key, _payload, _commands = deployment_manager
    source = manager.create_app(document, "Source app")
    source_app_id = source["app_id"]
    manager.publish(source_app_id, 1)
    source_v2 = manager.create_version(source_app_id, document, "Published source v2")
    manager.publish(source_app_id, source_v2["version"])

    other = manager.create_app(document, "Other app")
    other_app_id = other["app_id"]

    with pytest.raises(DeploymentError, match="opublikowanej wersji źródłowej"):
        manager.store.add_version(
            other_app_id, document, "Cross-app rollback", "rollback", source_version=2
        )
    with pytest.raises(DeploymentError, match="opublikowanej wersji źródłowej"):
        manager.store.add_version(
            other_app_id, document, "Draft rollback", "rollback", source_version=1
        )
    with pytest.raises(DeploymentError, match="musi wskazywać"):
        manager.store.add_version(other_app_id, document, "Missing source", "rollback")


def test_release_creation_rejects_unregistered_pinned_integration(deployment_manager):
    manager, document, _private_key, _payload, _commands = deployment_manager
    document["workflows"] = [{
        "id": "send_mail",
        "name": "Wyślij wiadomość",
        "enabled": True,
        "trigger": {"event": "manual"},
        "steps": [{
            "type": "integration_call",
            "integration": "example.mail",
            "integration_version": "1.2.0",
            "integration_sha256": "a" * 64,
            "action": "send_message",
            "payload": {},
        }],
    }]

    with pytest.raises(DeploymentError, match="piny integracji"):
        manager.create_app(document, "Invalid integration pin")


def test_release_rejects_unsupported_component_version(deployment_manager):
    manager, document, _private_key, _payload, _commands = deployment_manager
    unsupported = json.loads(json.dumps(document))
    unsupported["pages"][0]["root"]["component_version"] = 2

    with pytest.raises(DeploymentError, match="walidacji"):
        manager.create_app(unsupported)


def test_deployment_mounts_production_integration_secrets_outside_immutable_release(
    deployment_manager,
):
    manager, document, private_key, payload, _commands = deployment_manager
    with_integration = blueprint_with_rest_call(manager, document)
    with_integration["workflows"].append(
        {
            "id": "receive_hook",
            "name": "Przyjmij webhook",
            "enabled": True,
            "trigger": {
                "event": "webhook",
                "webhook_id": "incoming",
                "parameters": [{"name": "nazwa", "label": "Nazwa", "type": "text"}],
            },
            "run_as_role": "admin",
            "steps": [
                {
                    "type": "create_record",
                    "entity": "klient",
                    "values": {"nazwa": {"ref": "trigger.params.nazwa"}},
                }
            ],
        }
    )
    app_id, created = make_app(manager, with_integration)
    payload["installation_id"] = created["installation_id"]
    payload["app_id"] = app_id
    secret = "production-credential-must-not-leak"

    deployment = manager.deploy(
        app_id,
        1,
        signed_license(private_key, payload),
        {
            "credentials_by_connection": {"example.api@1.0.0:crm-api": {"token": secret}},
            "manifests": [
                manager.integration_registry.get("example.api", "1.0.0").model_dump(
                    mode="json"
                )
            ],
            "origins": {"example.api@1.0.0": "https://api.example.test"},
        },
    )

    secrets_file = (
        manager.root
        / "apps"
        / app_id
        / "runtime-secrets"
        / f"integrations-{deployment['deployment_id']}.json"
    )
    assert json.loads(secrets_file.read_text(encoding="utf-8")) == {
        "example.api@1.0.0:crm-api": {"token": secret}
    }
    if os.name != "nt":
        assert secrets_file.stat().st_mode & 0o777 == 0o640
    compose = Path(deployment["compose_path"]).read_text(encoding="utf-8")
    runtime_configs = list(Path(deployment["compose_path"]).parent.glob("runtime-*.json"))
    assert len(runtime_configs) == 1
    runtime_config = json.loads(runtime_configs[0].read_text(encoding="utf-8"))
    assert runtime_config["integration_manifests"] == [
        manager.integration_registry.get("example.api", "1.0.0").model_dump(mode="json")
    ]
    assert runtime_config["integration_origins"] == {
        "example.api@1.0.0": "https://api.example.test"
    }
    assert "BUSINESS_STUDIO_INTEGRATION_SECRETS_FILE: /config/integration-secrets.json" in compose
    assert "/config/integration-secrets.json:ro" in compose
    assert "/config/webhook-secrets.json:ro" in compose
    assert "BUSINESS_STUDIO_REPORT_RECIPIENTS_FILE: /config/report-recipients.json" in compose
    assert "/config/report-recipients.json:ro" in compose
    assert secret not in compose
    assert secret not in runtime_configs[0].read_text(encoding="utf-8")
    assert secret not in json.dumps(deployment)
    if os.name != "nt":
        webhook_secrets = manager.root / "apps" / app_id / "webhook-secrets.json"
        assert webhook_secrets.stat().st_mode & 0o777 == 0o640
        assert f"      - {secrets_file.stat().st_gid}" in compose
        assert f"      - {webhook_secrets.stat().st_gid}" in compose
        recipients = manager.root / "apps" / app_id / "report-recipients.json"
        assert recipients.stat().st_mode & 0o777 == 0o640
        assert json.loads(recipients.read_text(encoding="utf-8")) == {"version": 1, "groups": []}


def test_deployment_refuses_integration_blueprint_without_runtime_connections(
    deployment_manager,
):
    manager, document, private_key, payload, _commands = deployment_manager
    with_integration = blueprint_with_rest_call(manager, document)
    app_id, created = make_app(manager, with_integration)
    payload["installation_id"] = created["installation_id"]
    payload["app_id"] = app_id

    with pytest.raises(DeploymentError, match="wymaga przygotowania połączeń"):
        manager.deploy(app_id, 1, signed_license(private_key, payload))

    with pytest.raises(DeploymentError, match="kompletnej konfiguracji Runtime"):
        manager.deploy(
            app_id,
            1,
            signed_license(private_key, payload),
            {"credentials_by_connection": {}, "manifests": [], "origins": {}},
        )


def test_deployment_stages_candidate_and_leaves_old_runtime_active_on_failed_health(
    deployment_manager,
):
    manager, document, private_key, payload, commands = deployment_manager
    app_id, created = make_app(manager, document)
    payload["installation_id"] = created["installation_id"]
    payload["app_id"] = app_id
    first = manager.deploy(app_id, 1, signed_license(private_key, payload))

    assert first["health"] == "healthy"
    assert first["runtime_version"] == "0.2.0"
    assert first["credentials_returned_once"] is True
    assert "admin" in first["login_urls"]
    runtime_token = first["login_urls"]["admin"].split("runtime_token=", 1)[1]
    auth_file = Path(first["compose_path"]).parent / "auth.json"
    auth = json.loads(auth_file.read_text(encoding="utf-8"))
    assert (
        auth["tokens"][0]["token_sha256"]
        == hashlib.sha256(runtime_token.encode("utf-8")).hexdigest()
    )
    assert isinstance(auth["rate_limit_key"], str)
    assert len(auth["rate_limit_key"].encode("utf-8")) >= 32
    assert runtime_token not in auth_file.read_text(encoding="utf-8")
    assert Path(first["compose_path"]).is_file()
    compose = Path(first["compose_path"]).read_text(encoding="utf-8")
    assert f"image: {POSTGRES_IMAGE}" in compose
    assert "deploy/Dockerfile.runtime" in compose
    assert (
        "BUSINESS_STUDIO_AUTH_COOKIE_SECURE: ${BUSINESS_STUDIO_AUTH_COOKIE_SECURE:-true}"
        in compose
    )
    assert "BUSINESS_STUDIO_WEBHOOK_SECRETS_FILE: /config/webhook-secrets.json" in compose
    assert ":/config/webhook-secrets.json:ro" in compose
    if os.name != "nt":
        webhook_secrets = Path(first["compose_path"]).parents[2] / "webhook-secrets.json"
        assert webhook_secrets.stat().st_mode & 0o777 == 0o640
        assert "group_add:" in compose
        assert f"      - {webhook_secrets.stat().st_gid}" in compose
    assert f"business-studio-{first['project_name']}-postgres" in compose
    runtime_configs = list(Path(first["compose_path"]).parent.glob("runtime-*.json"))
    assert len(runtime_configs) == 1
    assert (
        json.loads(runtime_configs[0].read_text(encoding="utf-8"))["workflow_activation_file"]
        == first["activation_marker"]
    )

    updated = dict(document)
    updated["meta"] = {**document["meta"], "description": "Candidate version"}
    manager.create_version(app_id, updated, "candidate")
    manager.publish(app_id, 2)

    previous = manager.store.active_deployment(app_id)

    class TestBackups:
        def create(self, *_args):
            previous_commands = [
                args
                for args, _cwd, _timeout in commands
                if "-p" in args and args[args.index("-p") + 1] == previous["project_name"]
            ]
            assert previous_commands[-2][previous_commands[-2].index("exec") :] == [
                "exec",
                "-T",
                previous["service_name"],
                "rm",
                "-f",
                previous["activation_marker"],
            ]
            assert previous_commands[-1][-2:] == ["stop", previous["service_name"]]
            assert not any(args[-1] == "stop" for args in previous_commands)
            return {"file": "verified.age", "sha256": "test"}

        def restore(self, *_args):
            return None

    manager.backups = TestBackups()
    manager._health_check = lambda url, timeout=90: url == first["url"]

    with pytest.raises(DeploymentError, match="kontroli zdrowia"):
        manager.deploy(app_id, 2, signed_license(private_key, payload))

    active = manager.store.active_deployment(app_id)
    assert active["version"] == 1
    cleaned_projects = [
        args[args.index("-p") + 1] for args, _cwd, _timeout in commands if "down" in args
    ]
    assert active["project_name"] not in cleaned_projects
    failed = next(
        item for item in manager.store.list_deployments(app_id) if item["status"] == "failed"
    )
    assert cleaned_projects == [failed["project_name"]]
    restored_commands = [
        args
        for args, _cwd, _timeout in commands
        if "-p" in args and args[args.index("-p") + 1] == active["project_name"]
    ]
    assert restored_commands[-2][-3:] == ["up", "-d", active["service_name"]]
    assert restored_commands[-1][-5:-2] == ["exec", "-T", active["service_name"]]
    assert restored_commands[-1][-2] == "touch"


def _rewrite_deployment_compose_path(manager, deployment, path: Path) -> None:
    with manager.store._session() as connection:
        connection.execute(
            "UPDATE release_deployments SET compose_path=? WHERE deployment_id=?",
            (str(path), deployment["deployment_id"]),
        )


def _restart_deployment_manager(manager, commands: list) -> DeploymentManager:
    def command_runner(args, *, cwd, timeout):
        commands.append((args, cwd, timeout))

    return DeploymentManager(
        manager.root,
        manager.access_key,
        manager.license_trust_store,
        command_runner=command_runner,
        health_check=lambda _url, timeout=90: True,
        integration_registry=manager.integration_registry,
    )


def _deployed_release(deployment_manager):
    manager, document, private_key, payload, _commands = deployment_manager
    app_id, created = make_app(manager, document)
    payload["installation_id"] = created["installation_id"]
    payload["app_id"] = app_id
    deployment = manager.deploy(app_id, 1, signed_license(private_key, payload))
    return manager, deployment


def test_deployment_manager_rejects_registry_path_with_parent_traversal(deployment_manager):
    manager, deployment = _deployed_release(deployment_manager)
    foreign_path = manager.root / ".." / "foreign-compose.yml"
    assert foreign_path.is_relative_to(manager.root)
    assert not foreign_path.resolve().is_relative_to(manager.root)
    _rewrite_deployment_compose_path(manager, deployment, foreign_path)

    commands: list = []
    with pytest.raises(ValueError, match="poza BUSINESS_STUDIO_DATA_ROOT"):
        _restart_deployment_manager(manager, commands)
    assert commands == []


def test_deployment_manager_rejects_registry_path_through_external_symlink(
    deployment_manager, tmp_path_factory
):
    manager, deployment = _deployed_release(deployment_manager)
    external_directory = tmp_path_factory.mktemp("external-deployment-files")
    escape_link = manager.root / "external-link"
    try:
        escape_link.symlink_to(external_directory, target_is_directory=True)
    except OSError as error:
        if os.environ.get("CI"):
            pytest.fail(f"CI must support directory symlinks for this security test: {error}")
        pytest.skip(f"Directory symlinks are unavailable in this local environment: {error}")

    escaped_path = escape_link / "compose.yml"
    assert escaped_path.is_relative_to(manager.root)
    assert not escaped_path.resolve().is_relative_to(manager.root)
    _rewrite_deployment_compose_path(manager, deployment, escaped_path)

    commands: list = []
    with pytest.raises(ValueError, match="poza BUSINESS_STUDIO_DATA_ROOT"):
        _restart_deployment_manager(manager, commands)
    assert commands == []

def test_runtime_rate_limit_secret_persists_in_private_token_registry(
    deployment_manager, tmp_path
):
    manager, *_ = deployment_manager
    app_root = tmp_path / "app"
    app_root.mkdir()
    registry_path = app_root / "runtime-token-registry.json"

    _, first_auth, registry = manager._prepare_auth(app_root, [{"name": "admin"}])
    manager._write_private(registry_path, json.dumps(registry))
    _, next_auth, _ = manager._prepare_auth(app_root, [{"name": "admin"}])

    assert first_auth["rate_limit_key"] == next_auth["rate_limit_key"]
    assert first_auth["rate_limit_key"] == registry["rate_limit_key"]


def test_rollback_database_readiness_retries_transient_failures(deployment_manager, monkeypatch):
    manager, *_ = deployment_manager
    calls = 0

    def command_runner(*_args, **_kwargs):
        nonlocal calls
        calls += 1
        if calls < 3:
            raise OSError("database is still starting")

    manager._command_runner = command_runner
    monkeypatch.setattr("studio.deployments.time.sleep", lambda _delay: None)
    manager._wait_for_database(
        {"env_path": "env", "project_name": "rollback", "compose_path": "compose"},
        timeout=1,
    )

    assert calls == 3


def test_rollback_database_readiness_fails_when_deadline_is_expired(deployment_manager):
    manager, *_ = deployment_manager
    manager._command_runner = lambda *_args, **_kwargs: pytest.fail(
        "readiness check must not run after its deadline"
    )

    with pytest.raises(DeploymentError, match="nie osiągnęła gotowości"):
        manager._wait_for_database(
            {"env_path": "env", "project_name": "rollback", "compose_path": "compose"},
            timeout=0,
        )


def test_deployment_rollback_restarts_previous_isolated_database(deployment_manager):
    manager, document, private_key, payload, commands = deployment_manager
    app_id, created = make_app(manager, document)
    payload["installation_id"] = created["installation_id"]
    payload["app_id"] = app_id
    first = manager.deploy(app_id, 1, signed_license(private_key, payload))
    restored_targets = []

    updated = dict(document)
    updated["meta"] = {**document["meta"], "description": "New version"}
    manager.create_version(app_id, updated, "Second release")
    manager.publish(app_id, 2)

    class TestBackups:
        def __init__(self):
            self.create_calls = 0

        def create(self, deployment, *_args):
            self.create_calls += 1
            assert deployment["status"] == "active"
            if self.create_calls == 2:
                assert commands[-1][0][-4:] == ["stop", "--timeout", "120", "runtime"]
                assert any(
                    args[-4:] == ["stop", "--timeout", "120", "runtime"]
                    for args, *_ in commands
                )
            return {"file": "verified.age", "sha256": "test"}

        def restore(self, manifest, directory, target):
            if target["project_name"] == first["project_name"]:
                assert commands[-2][0][-3:] == ["up", "-d", "db"]
                assert commands[-1][0][-5:] == [
                    "pg_isready",
                    "-U",
                    "studio",
                    "-d",
                    "business_studio",
                ]
            restored_targets.append((manifest["file"], target["project_name"]))

    manager.backups = TestBackups()
    second = manager.deploy(app_id, 2, signed_license(private_key, payload))
    rolled_back = manager.rollback_deployment(app_id, 1)

    assert rolled_back["version"] == 1
    assert rolled_back["project_name"] == first["project_name"]
    assert rolled_back["deployment_id"] != first["deployment_id"]
    assert rolled_back["port"] != first["port"]
    assert manager.store.active_deployment(app_id)["version"] == 1
    assert second["project_name"] in [
        args[args.index("-p") + 1] for args, _cwd, _timeout in commands if "stop" in args
    ]
    assert restored_targets == [
        ("verified.age", second["project_name"]),
        ("verified.age", first["project_name"]),
    ]


@pytest.mark.parametrize("failure_point", ["backup", "database", "restore", "health"])
def test_deployment_rollback_failure_keeps_current_runtime_active(
    deployment_manager, failure_point
):
    manager, document, private_key, payload, commands = deployment_manager
    app_id, created = make_app(manager, document)
    payload["installation_id"] = created["installation_id"]
    payload["app_id"] = app_id
    manager.deploy(app_id, 1, signed_license(private_key, payload))

    updated = dict(document)
    updated["meta"] = {**document["meta"], "description": "Current version"}
    manager.create_version(app_id, updated, "Current version")
    manager.publish(app_id, 2)

    class TestBackups:
        def __init__(self):
            self.create_calls = 0
            self.restore_calls = 0

        def create(self, *_args):
            self.create_calls += 1
            if self.create_calls == 2 and failure_point == "backup":
                raise RuntimeError("synthetic backup failure")
            return {"file": "verified.age", "sha256": "test"}

        def restore(self, *_args):
            self.restore_calls += 1
            if self.restore_calls == 2 and failure_point == "restore":
                raise RuntimeError("synthetic restore failure")

    backups = TestBackups()
    manager.backups = backups
    if failure_point == "database":
        def fail_database_readiness(*_args, **_kwargs):
            raise DeploymentError("synthetic database readiness failure")

        manager._wait_for_database = fail_database_readiness
    current = manager.deploy(app_id, 2, signed_license(private_key, payload))
    if failure_point == "health":
        health_checks = iter([False, True])
        manager._health_check = lambda *_args, **_kwargs: next(health_checks, True)

    error_match = {
        "health": "kontroli zdrowia",
        "database": "synthetic database readiness failure",
    }.get(failure_point, "(?i)rollback wdrożenia nie powiódł się")
    with pytest.raises(DeploymentError, match=error_match):
        manager.rollback_deployment(app_id, 1)

    active = manager.store.active_deployment(app_id)
    assert active is not None
    assert active["deployment_id"] == current["deployment_id"]
    assert active["status"] == "active"
    assert any(
        "-p" in args and args[args.index("-p") + 1] == current["project_name"] and "stop" in args
        for args, *_ in commands
    )
    resumed_runtime = [
        args
        for args, *_ in commands
        if "-p" in args and args[args.index("-p") + 1] == current["project_name"] and "up" in args
    ]
    assert len(resumed_runtime) >= 2
    assert resumed_runtime[-1][-3:] == ["up", "-d", "runtime"]


def test_backup_listing_checks_encrypted_file_checksum(tmp_path):
    directory = tmp_path / "backups"
    directory.mkdir()
    archive = directory / "snapshot.dump.age"
    archive.write_bytes(b"encrypted snapshot")
    manifest = {
        "file": archive.name,
        "sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
    }
    (directory / "snapshot.json").write_text(json.dumps(manifest), encoding="utf-8")
    backups = BackupManager(None, None).list_verified(directory)
    assert backups == [manifest]

    archive.write_bytes(b"modified")
    assert BackupManager.list_verified(directory) == []


def test_release_store_adds_project_link_to_existing_registry(tmp_path):
    database = tmp_path / "deployment-registry.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.execute(
            "CREATE TABLE release_apps ("
            "app_id TEXT PRIMARY KEY, name TEXT NOT NULL, "
            "installation_id TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL)"
        )
        connection.execute(
            "INSERT INTO release_apps VALUES ('legacy-app', 'Legacy', 'install-1', '2025-01-01')"
        )

    store = ReleaseStore(database)
    assert store.get_app_by_project_id("project-1") is None
    store.create_app("new-app", "New app", "install-2", "project-1")
    assert store.get_app_by_project_id("project-1")["app_id"] == "new-app"
    assert store.get_app("legacy-app")["source_project_id"] is None

    with pytest.raises(DeploymentError, match="już przypisany"):
        store.create_app("duplicate-app", "Duplicate", "install-3", "project-1")


def test_deployment_api_returns_rollback_source_version(deployment_manager):
    manager, document, _private_key, _payload, _commands = deployment_manager
    client = TestClient(create_app(deployment_manager=manager))
    headers = {"X-Deployment-Key": manager.access_key}

    created = client.post(
        "/api/deployment/apps",
        headers=headers,
        json={"blueprint": document, "change_note": "Initial", "project_id": "project-rollback"},
    )
    assert created.status_code == 201
    app_id = created.json()["app_id"]

    published = client.post(f"/api/deployment/apps/{app_id}/versions/1/publish", headers=headers)
    assert published.status_code == 200
    rollback = client.post(
        f"/api/deployment/apps/{app_id}/rollback/1?note=Restore+v1",
        headers=headers,
    )
    assert rollback.status_code == 201
    assert rollback.json()["source_version"] == 1

    listed = client.get(f"/api/deployment/apps/{app_id}/versions", headers=headers)
    assert listed.status_code == 200
    assert listed.json()[0]["source_version"] == 1
    assert listed.json()[1]["source_version"] is None
    assert "blueprint" not in listed.json()[0]


def test_release_store_migrates_legacy_rollback_with_unknown_source(tmp_path):
    database = tmp_path / "legacy-releases.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.execute(
            "CREATE TABLE release_apps ("
            "app_id TEXT PRIMARY KEY, name TEXT NOT NULL, "
            "installation_id TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL)"
        )
        connection.execute(
            "INSERT INTO release_apps VALUES (?, ?, ?, ?)",
            ("legacy-app", "Legacy", "install-legacy", "2025-01-01T00:00:00+00:00"),
        )
        connection.execute(
            "CREATE TABLE release_versions ("
            "app_id TEXT NOT NULL REFERENCES release_apps(app_id), "
            "version INTEGER NOT NULL, blueprint_version INTEGER NOT NULL, "
            "app_version TEXT NOT NULL, status TEXT NOT NULL, change_type TEXT NOT NULL, "
            "change_note TEXT NOT NULL, component_versions_json TEXT NOT NULL, "
            "blueprint_json TEXT NOT NULL, sha256 TEXT NOT NULL, created_at TEXT NOT NULL, "
            "published_at TEXT, PRIMARY KEY(app_id, version))"
        )
        connection.execute(
            "INSERT INTO release_versions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "legacy-app",
                1,
                1,
                "0.1.0",
                "draft",
                "rollback",
                "Rollback do wersji 1",
                "[]",
                "{}",
                "a" * 64,
                "2025-01-01T00:01:00+00:00",
                None,
            ),
        )

    store = ReleaseStore(database)
    old_rollback = store.get_version("legacy-app", 1)
    assert old_rollback is not None
    assert old_rollback["change_type"] == "rollback"
    assert old_rollback["source_version"] is None


def test_deployment_api_requires_management_key(deployment_manager):
    manager, document, _private_key, _payload, _commands = deployment_manager
    client = TestClient(create_app(deployment_manager=manager))

    denied = client.post("/api/deployment/apps", json={"blueprint": document})
    assert denied.status_code == 401

    created = client.post(
        "/api/deployment/apps",
        headers={"X-Deployment-Key": manager.access_key},
        json={"blueprint": document, "change_note": "First version", "project_id": "project-1"},
    )
    assert created.status_code == 201
    assert created.json()["version"]["status"] == "draft"

    linked = client.get(
        "/api/deployment/projects/project-1/app",
        headers={"X-Deployment-Key": manager.access_key},
    )
    assert linked.status_code == 200
    assert linked.json() == {
        "app_id": created.json()["app_id"],
        "name": document["meta"]["name"],
        "created_at": linked.json()["created_at"],
        "source_project_id": "project-1",
    }
    assert "installation_id" not in linked.json()

    missing = client.get(
        "/api/deployment/projects/unregistered/app",
        headers={"X-Deployment-Key": manager.access_key},
    )
    assert missing.status_code == 404
