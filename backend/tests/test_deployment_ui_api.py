"""API Deployment Managera dla UI Buildera: widok publiczny, kontrola zdrowia, symulacja.

Wszystko działa w trybie BUSINESS_STUDIO_DEPLOY_SIMULATION: bez Dockera, bez sieci i bez
prawdziwych wdrożeń; licencje są podpisywane świeżym kluczem testowym.
"""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from tools.deploy_simulation import cli as simulation_keys

from runtime.licensing import (
    TrustStore,
)
from studio.app import create_app
from studio.deployments import SIMULATION_UNHEALTHY_MARKER, DeploymentManager, ReleaseStore

EXAMPLE = Path(__file__).resolve().parents[2] / "blueprint" / "examples" / "mini-crm.json"
KEY = "management-key-that-is-at-least-32-characters"
HEADERS = {"X-Deployment-Key": KEY}
KEY_ID = "bs-sim-a"
INTERNAL_FIELDS = (
    "compose_path",
    "env_path",
    "backup_path",
    "project_name",
    "service_name",
    "activation_marker",
    "bind_host",
)


@pytest.fixture
def simulated(tmp_path, monkeypatch):
    keys = tmp_path / "sim-keys"
    trust = Path(simulation_keys.init(keys)["trust_store"])
    data_root = tmp_path / "data"
    monkeypatch.setenv("BUSINESS_STUDIO_DATA_ROOT", str(data_root))
    monkeypatch.setenv("BUSINESS_STUDIO_DEPLOYMENT_KEY", KEY)
    monkeypatch.setenv("BUSINESS_STUDIO_DEPLOY_SIMULATION", "1")
    monkeypatch.setenv("BUSINESS_STUDIO_LICENSE_TRUST_STORE", str(trust))
    monkeypatch.delenv("BUSINESS_STUDIO_DEPLOY_PUBLIC_HOST", raising=False)
    monkeypatch.delenv("BUSINESS_STUDIO_DEPLOY_BIND_HOST", raising=False)

    def forbidden(*_args, **_kwargs):
        raise AssertionError("Symulacja nie może uruchamiać procesów.")

    client = TestClient(create_app())
    # Po starcie aplikacji żadne polecenie (docker, age, pg_dump) nie może zostać uruchomione.
    monkeypatch.setattr(subprocess, "run", forbidden)
    monkeypatch.setattr(subprocess, "Popen", forbidden)
    return client, keys, data_root


def _license(keys: Path, app_id: str, installation_id: str) -> dict:
    return simulation_keys.issue(keys, app_id, installation_id)


def _new_app(client) -> tuple[str, dict]:
    document = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    created = client.post(
        "/api/deployment/apps", headers=HEADERS, json={"blueprint": document}
    ).json()
    app_id = created["app_id"]
    published = client.post(f"/api/deployment/apps/{app_id}/versions/1/publish", headers=HEADERS)
    assert published.is_success
    return app_id, document


def _new_version(client, app_id: str, document: dict, note: str) -> int:
    response = client.post(
        f"/api/deployment/apps/{app_id}/versions",
        headers=HEADERS,
        json={"blueprint": document, "change_note": note},
    )
    version = response.json()["version"]
    assert client.post(
        f"/api/deployment/apps/{app_id}/versions/{version}/publish", headers=HEADERS
    ).is_success
    return version


def _deploy(client, app_id: str, version: int, license_document=None):
    return client.post(
        f"/api/deployment/apps/{app_id}/deployments",
        params={"version": version},
        headers=HEADERS,
        json={"license": license_document},
    )


def _status(client, app_id: str) -> dict:
    response = client.get(f"/api/deployment/apps/{app_id}", headers=HEADERS)
    assert response.status_code == 200
    return response.json()


def _assert_public(payload) -> None:
    text = json.dumps(payload)
    for field in INTERNAL_FIELDS:
        assert f'"{field}"' not in text, field


def test_simulated_deploy_health_check_and_rollback_flow(simulated):
    client, private_key, data_root = simulated
    app_id, document = _new_app(client)
    installation_id = _status(client, app_id)["installation_id"]

    first = _deploy(client, app_id, 1, _license(private_key, app_id, installation_id))
    assert first.status_code == 201, first.text
    body = first.json()
    _assert_public(body)
    assert body["simulated"] is True
    assert body["status"] == "active" and body["health"] == "healthy"
    assert body["health_checked_at"] is not None
    assert body["version"] == 1 and body["app_version"] == "0.1.0"
    assert body["has_backup"] is False
    assert body["credentials_returned_once"] is True
    assert set(body["login_urls"]) == {role["name"] for role in document["roles"]}

    second_version = _new_version(client, app_id, document, "Druga wersja")
    second = _deploy(client, app_id, second_version)
    assert second.status_code == 201, second.text
    assert second.json()["has_backup"] is True

    status = _status(client, app_id)
    _assert_public(status)
    assert status["simulated"] is True
    assert status["active_deployment"]["version"] == second_version
    assert sorted(item["status"] for item in status["deployments"]) == ["active", "inactive"]

    checked = client.post(f"/api/deployment/apps/{app_id}/health-check", headers=HEADERS)
    assert checked.status_code == 200
    assert checked.json()["health"] == "healthy"
    _assert_public(checked.json())

    marker = data_root / SIMULATION_UNHEALTHY_MARKER
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.touch()
    unhealthy = client.post(f"/api/deployment/apps/{app_id}/health-check", headers=HEADERS)
    assert unhealthy.json()["health"] == "unhealthy"
    assert unhealthy.json()["health_checked_at"] >= checked.json()["health_checked_at"]
    # Status zwraca zapisany wynik, bez ponownej kontroli.
    assert _status(client, app_id)["active_deployment"]["health"] == "unhealthy"
    marker.unlink()
    assert _status(client, app_id)["active_deployment"]["health"] == "unhealthy"

    rolled_back = client.post(
        f"/api/deployment/apps/{app_id}/deployment-rollback/1", headers=HEADERS
    )
    assert rolled_back.status_code == 201, rolled_back.text
    _assert_public(rolled_back.json())
    assert rolled_back.json()["version"] == 1
    assert rolled_back.json()["health"] == "healthy"
    assert _status(client, app_id)["active_deployment"]["version"] == 1

    commands = (data_root / "simulation" / "commands.jsonl").read_text(encoding="utf-8")
    assert '"docker"' in commands


def test_failed_simulated_health_check_keeps_previous_runtime_active(simulated):
    client, private_key, data_root = simulated
    app_id, document = _new_app(client)
    installation_id = _status(client, app_id)["installation_id"]
    assert _deploy(client, app_id, 1, _license(private_key, app_id, installation_id)).is_success

    second_version = _new_version(client, app_id, document, "Wersja z błędem")
    marker = data_root / SIMULATION_UNHEALTHY_MARKER
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.touch()
    failed = _deploy(client, app_id, second_version)
    assert failed.status_code == 422
    assert "kontroli zdrowia" in failed.json()["detail"]

    status = _status(client, app_id)
    assert status["active_deployment"]["version"] == 1
    failed_entry = next(item for item in status["deployments"] if item["status"] == "failed")
    assert failed_entry["version"] == second_version
    assert failed_entry["health"] == "failed"
    assert failed_entry["health_checked_at"] is not None


def test_health_check_returns_404_without_active_deployment(simulated):
    client, _private_key, _data_root = simulated
    app_id, _document = _new_app(client)
    missing_deployment = client.post(f"/api/deployment/apps/{app_id}/health-check", headers=HEADERS)
    assert missing_deployment.status_code == 404
    assert missing_deployment.json()["detail"] == "Aplikacja nie ma aktywnego wdrożenia."
    missing_app = client.post("/api/deployment/apps/unknown/health-check", headers=HEADERS)
    assert missing_app.status_code == 404
    assert client.post(f"/api/deployment/apps/{app_id}/health-check").status_code == 401


def test_blueprint_rollback_creates_publishable_and_deployable_draft(simulated):
    client, private_key, _data_root = simulated
    app_id, document = _new_app(client)
    installation_id = _status(client, app_id)["installation_id"]
    second_version = _new_version(client, app_id, document, "Druga wersja")

    created = client.post(f"/api/deployment/apps/{app_id}/rollback/1", headers=HEADERS)
    assert created.status_code == 201
    restored = created.json()
    assert restored["status"] == "draft"
    assert restored["change_type"] == "rollback"
    assert restored["version"] == second_version + 1

    published = client.post(
        f"/api/deployment/apps/{app_id}/versions/{restored['version']}/publish", headers=HEADERS
    )
    assert published.status_code == 200
    deployed = _deploy(
        client, app_id, restored["version"], _license(private_key, app_id, installation_id)
    )
    assert deployed.status_code == 201, deployed.text


@pytest.mark.parametrize(
    ("bind_host", "public_host"),
    [("0.0.0.0", None), ("127.0.0.1", "10.0.0.5"), ("192.168.1.10", "192.168.1.10")],
)
def test_simulation_refuses_non_loopback_hosts(tmp_path, bind_host, public_host):
    with pytest.raises(ValueError, match="loopback"):
        DeploymentManager(
            tmp_path,
            KEY,
            None,
            bind_host=bind_host,
            public_host=public_host,
            simulation=True,
        )


def test_simulation_requires_deployment_key(tmp_path, monkeypatch):
    monkeypatch.setenv("BUSINESS_STUDIO_DATA_ROOT", str(tmp_path))
    monkeypatch.setenv("BUSINESS_STUDIO_DEPLOY_SIMULATION", "1")
    monkeypatch.delenv("BUSINESS_STUDIO_DEPLOYMENT_KEY", raising=False)
    with pytest.raises(RuntimeError, match="DEPLOYMENT_KEY"):
        create_app()


def test_production_manager_is_not_simulated_by_default(tmp_path):
    manager = DeploymentManager(tmp_path, KEY, None)
    assert manager.simulation is False
    assert manager._command_runner == manager._run_command
    assert manager._health_check == manager._check_health
    assert type(manager.backups).__name__ == "BackupManager"


def test_health_checked_at_column_is_added_to_existing_registry(tmp_path):
    database = tmp_path / "deployment-registry.sqlite3"
    ReleaseStore(database)
    with sqlite3.connect(database) as connection:
        connection.execute("ALTER TABLE release_deployments DROP COLUMN health_checked_at")
        connection.execute(
            "INSERT INTO release_apps (app_id, name, installation_id, created_at) "
            "VALUES ('legacy', 'Legacy', 'install-1', '2026-01-01')"
        )
        connection.execute(
            "INSERT INTO release_deployments (deployment_id, app_id, version, status, health, "
            "license_state, url, bind_host, port, service_name, project_name, runtime_version, "
            "activation_marker, compose_path, env_path, backup_path, last_update) VALUES "
            "('d-1', 'legacy', 1, 'active', 'healthy', 'active', 'http://127.0.0.1:9', "
            "'127.0.0.1', 9, 'runtime', 'p', '1.0.0', '/state/a', '/c', '/e', NULL, "
            "'2026-01-01')"
        )

    store = ReleaseStore(database)
    active = store.active_deployment("legacy")
    assert active["deployment_id"] == "d-1"
    assert active["health_checked_at"] is None
    store.record_health("d-1", "unhealthy", "2026-12-10T00:00:00+00:00")
    assert store.get_deployment("d-1")["health"] == "unhealthy"


def test_simulation_key_tool_cli(tmp_path, capsys):
    keys = tmp_path / "keys"
    assert simulation_keys.main(["init", str(keys)]) == 0
    created = json.loads(capsys.readouterr().out)
    signing_key = keys / "signing-key.pem"
    assert signing_key.is_file()
    if os.name == "posix":
        assert signing_key.stat().st_mode & 0o777 == 0o600
    store = TrustStore.load(Path(created["trust_store"]))
    assert [key.key_id for key in store.keys] == ["bs-e2e-simulation"]
    assert (
        simulation_keys.main(
            ["license", str(keys), "--app-id", "app-1", "--installation-id", "inst-1"]
        )
        == 0
    )
    document = json.loads(capsys.readouterr().out)
    assert document["payload"]["installation_id"] == "inst-1"
    # Ponowne init w istniejącym katalogu nie nadpisuje klucza.
    assert simulation_keys.main(["init", str(keys)]) == 1
