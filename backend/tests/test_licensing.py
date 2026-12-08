"""Tests for signed offline licensing and backend read-only enforcement."""

from __future__ import annotations

import base64
import time
from datetime import UTC, datetime, timedelta

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from core.blueprint import (
    Blueprint,
    BlueprintMeta,
    Role,
    SetVariableStep,
    Workflow,
    WorkflowTrigger,
)
from runtime.api import RuntimeConfig
from runtime.licensing import LicenseManager, LicenseVerificationError, canonical_payload
from runtime.permissions import RuntimePrincipal
from runtime.workflows import WorkflowExecutor
from studio.app import create_app

INSTALLATION = "install-001"
NOW = datetime(2026, 12, 8, 12, tzinfo=UTC)


def signed_license(
    private_key: Ed25519PrivateKey,
    *,
    expires_at: datetime,
    license_id: str = "license-001",
    installation_id: str = INSTALLATION,
) -> dict[str, object]:
    activated_at = min(NOW - timedelta(days=1), expires_at - timedelta(days=30))
    payload = {
        "license_id": license_id,
        "customer_id": "customer-001",
        "installation_id": installation_id,
        "activated_at": activated_at.isoformat(),
        "expires_at": expires_at.isoformat(),
    }
    signature = private_key.sign(canonical_payload(payload))
    return {
        "payload": payload,
        "signature": base64.b64encode(signature).decode("ascii"),
    }


@pytest.fixture
def signing_key() -> tuple[Ed25519PrivateKey, bytes]:
    private_key = Ed25519PrivateKey.generate()
    public_key = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    return private_key, public_key


def test_license_transitions_through_active_grace_and_read_only(signing_key):
    private_key, public_key = signing_key
    expiration = NOW - timedelta(days=1)
    document = signed_license(private_key, expires_at=expiration)

    def clock():
        return NOW

    manager = LicenseManager(public_key, INSTALLATION, document, clock=clock)

    assert manager.current_status().status == "reminder"
    assert manager.current_status().read_only is False
    assert manager.current_status().grace_days_left == 13

    clock_value = NOW + timedelta(days=13, seconds=1)
    manager._clock = lambda: clock_value
    assert manager.current_status().status == "read_only"
    assert manager.current_status().read_only is True


def test_active_license_warns_before_expiration(signing_key):
    private_key, public_key = signing_key
    document = signed_license(private_key, expires_at=NOW + timedelta(days=5))
    manager = LicenseManager(public_key, INSTALLATION, document, clock=lambda: NOW)

    status = manager.current_status()
    assert status.status == "active"
    assert status.read_only is False
    assert status.days_until_expiry == 5
    assert status.message


def test_invalid_signature_and_wrong_installation_fail_closed(signing_key):
    private_key, public_key = signing_key
    document = signed_license(private_key, expires_at=NOW + timedelta(days=30))
    tampered = {**document, "payload": {**document["payload"], "customer_id": "other"}}
    manager = LicenseManager(public_key, INSTALLATION, tampered, clock=lambda: NOW)
    assert manager.current_status().status == "invalid"
    assert manager.current_status().read_only is True

    wrong_installation = signed_license(
        private_key,
        expires_at=NOW + timedelta(days=30),
        installation_id="different-installation",
    )
    with pytest.raises(LicenseVerificationError):
        LicenseManager(public_key, INSTALLATION, wrong_installation).install(wrong_installation)


def test_license_store_keeps_sanitized_history(tmp_path, signing_key):
    private_key, public_key = signing_key
    store = tmp_path / "private" / "license.json"
    manager = LicenseManager(public_key, INSTALLATION, storage_path=store, clock=lambda: NOW)
    document = signed_license(private_key, expires_at=NOW + timedelta(days=30))

    manager.install(document)

    assert store.exists()
    history = manager.history()
    assert len(history) == 1
    assert history[0]["action"] == "installed"
    assert history[0]["license_id"] == "license-001"
    assert "signature" not in history[0]
    restored = LicenseManager(public_key, INSTALLATION, storage_path=store, clock=lambda: NOW)
    assert restored.current_status().status == "active"
    assert restored.history() == history


def test_read_only_enforced_by_api_but_admin_can_renew_license(signing_key, monkeypatch):
    private_key, public_key = signing_key
    expired = signed_license(
        private_key,
        expires_at=NOW - timedelta(days=15, seconds=1),
    )
    manager = LicenseManager(public_key, INSTALLATION, expired, clock=lambda: NOW)
    blueprint = Blueprint(
        meta=BlueprintMeta(name="Test"),
        roles=[Role(name="admin", label="Administrator", admin=True)],
        workflows=[
            Workflow(
                id="scheduled_task",
                name="Scheduled task",
                trigger=WorkflowTrigger(event="scheduled", interval_seconds=60),
                run_as_role="admin",
                steps=[SetVariableStep(type="set_variable", name="tick", value="done")],
            )
        ],
    )
    engine = create_engine("sqlite+pysqlite:///:memory:")
    config = RuntimeConfig(
        blueprint=blueprint,
        engine=engine,
        principal_dependency=lambda: RuntimePrincipal(role="admin", user_id="admin-1"),
        migrate_on_startup=False,
        license_manager=manager,
    )
    scheduled_calls = []

    def run_due_schedules(_executor):
        scheduled_calls.append(True)

    monkeypatch.setattr(WorkflowExecutor, "run_due_schedules", run_due_schedules)

    with TestClient(create_app(config)) as client:
        time.sleep(0.1)
        assert scheduled_calls == []
        status_response = client.get("/api/runtime/license")
        assert status_response.status_code == 200
        assert status_response.json()["read_only"] is True
        assert client.get("/api/runtime/blueprint").status_code == 200
        blocked = client.post("/api/runtime/unknown", json={})
        assert blocked.status_code == 423

        renewed = signed_license(
            private_key,
            expires_at=NOW + timedelta(days=365),
            license_id="license-002",
        )
        response = client.post("/api/runtime/license", json=renewed)
        assert response.status_code == 200
        assert response.json()["status"] == "active"
        history = client.get("/api/runtime/license/history")
        assert history.status_code == 200
        assert history.json()[0]["license_id"] == "license-002"

