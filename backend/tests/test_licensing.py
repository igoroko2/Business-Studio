"""Tests for signed offline licensing (format v2), key rotation and read-only enforcement."""

from __future__ import annotations

import base64
import copy
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest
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
from runtime.licensing import (
    FORMAT_VERSION,
    PRODUCT_ID,
    SCOPE_RUNTIME,
    LicenseManager,
    LicenseVerificationError,
    TrustedKey,
    TrustStore,
    TrustStoreError,
    canonical_payload,
    check_trust_store_transition,
    load_trust_store_from_env,
    signing_input,
)
from runtime.permissions import RuntimePrincipal
from runtime.workflows import WorkflowExecutor
from studio.app import create_app

INSTALLATION = "install-001"
APP_ID = "app-001"
KEY_ID = "bs-test-a"
NOW = datetime(2026, 12, 8, 12, tzinfo=UTC)


@dataclass
class Issuer:
    private_key: Ed25519PrivateKey
    trust: TrustStore

    @property
    def public_key(self) -> bytes:
        return self.private_key.public_key().public_bytes_raw()


def raw_public(private_key: Ed25519PrivateKey) -> bytes:
    return private_key.public_key().public_bytes_raw()


def sign_license(
    issuer: Issuer,
    *,
    expires_at: datetime,
    license_id: str = "license-001",
    installation_id: str = INSTALLATION,
    app_id: str = APP_ID,
    key_id: str = KEY_ID,
    issued_at: datetime | None = None,
    modules: tuple[str, ...] = (),
    overrides: dict[str, object] | None = None,
    private_key: Ed25519PrivateKey | None = None,
) -> dict[str, object]:
    activated_at = min(NOW - timedelta(days=1), expires_at - timedelta(days=30))
    payload: dict[str, object] = {
        "format_version": FORMAT_VERSION,
        "product": PRODUCT_ID,
        "key_id": key_id,
        "license_id": license_id,
        "customer_id": "customer-001",
        "app_id": app_id,
        "installation_id": installation_id,
        "issued_at": (issued_at or activated_at).isoformat(),
        "activated_at": activated_at.isoformat(),
        "expires_at": expires_at.isoformat(),
        "scope": SCOPE_RUNTIME,
        "modules": sorted(modules),
    }
    payload.update(overrides or {})
    signature = (private_key or issuer.private_key).sign(signing_input(payload))
    return {"payload": payload, "signature": base64.b64encode(signature).decode("ascii")}


def manager_for(issuer: Issuer, document=None, **kwargs) -> LicenseManager:
    kwargs.setdefault("clock", lambda: NOW)
    kwargs.setdefault("app_id", APP_ID)
    return LicenseManager(issuer.trust, INSTALLATION, document, **kwargs)


@pytest.fixture
def issuer() -> Issuer:
    private_key = Ed25519PrivateKey.generate()
    trust = TrustStore([TrustedKey(KEY_ID, raw_public(private_key), "active")])
    return Issuer(private_key, trust)


# --------------------------------------------------------------------------- lifecycle


def test_license_transitions_through_active_grace_and_read_only(issuer):
    document = sign_license(issuer, expires_at=NOW - timedelta(days=1))
    manager = manager_for(issuer, document)

    assert manager.current_status().status == "reminder"
    assert manager.current_status().read_only is False
    assert manager.current_status().grace_days_left == 13

    later = NOW + timedelta(days=13, seconds=1)
    manager._clock = lambda: later
    assert manager.current_status().status == "read_only"
    assert manager.current_status().read_only is True


def test_active_license_warns_before_expiration(issuer):
    document = sign_license(issuer, expires_at=NOW + timedelta(days=5), modules=("reports",))
    status = manager_for(issuer, document).current_status()

    assert status.status == "active"
    assert status.read_only is False
    assert status.days_until_expiry == 5
    assert status.message
    assert status.key_id == KEY_ID
    assert status.modules == ["reports"]


def test_license_store_keeps_sanitized_history(tmp_path, issuer):
    store = tmp_path / "private" / "license.json"
    manager = manager_for(issuer, storage_path=store)
    manager.install(sign_license(issuer, expires_at=NOW + timedelta(days=30)))

    assert store.exists()
    history = manager.history()
    assert len(history) == 1
    assert history[0]["action"] == "installed"
    assert history[0]["license_id"] == "license-001"
    assert history[0]["key_id"] == KEY_ID
    assert "signature" not in history[0]
    restored = manager_for(issuer, storage_path=store)
    assert restored.current_status().status == "active"
    assert restored.history() == history


def test_read_only_enforced_by_api_but_admin_can_renew_license(issuer, monkeypatch):
    expired = sign_license(issuer, expires_at=NOW - timedelta(days=15, seconds=1))
    manager = manager_for(issuer, expired)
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
    config = RuntimeConfig(
        blueprint=blueprint,
        engine=create_engine("sqlite+pysqlite:///:memory:"),
        principal_dependency=lambda: RuntimePrincipal(role="admin", user_id="admin-1"),
        migrate_on_startup=False,
        license_manager=manager,
    )
    scheduled_calls = []
    monkeypatch.setattr(
        WorkflowExecutor, "run_due_schedules", lambda _executor: scheduled_calls.append(True)
    )

    with TestClient(create_app(config)) as client:
        time.sleep(0.1)
        assert scheduled_calls == []
        status_response = client.get("/api/runtime/license")
        assert status_response.status_code == 200
        assert status_response.json()["read_only"] is True
        assert client.get("/api/runtime/blueprint").status_code == 200
        assert client.post("/api/runtime/unknown", json={}).status_code == 423

        renewed = sign_license(
            issuer, expires_at=NOW + timedelta(days=365), license_id="license-002"
        )
        response = client.post("/api/runtime/license", json=renewed)
        assert response.status_code == 200
        assert response.json()["status"] == "active"
        history = client.get("/api/runtime/license/history")
        assert history.status_code == 200
        assert history.json()[0]["license_id"] == "license-002"


# --------------------------------------------------------------------------- rejection


def test_wrong_installation_and_wrong_app_are_rejected(issuer):
    other_installation = sign_license(
        issuer, expires_at=NOW + timedelta(days=30), installation_id="different-installation"
    )
    with pytest.raises(LicenseVerificationError):
        manager_for(issuer).install(other_installation)

    other_app = sign_license(issuer, expires_at=NOW + timedelta(days=30), app_id="other-app")
    with pytest.raises(LicenseVerificationError):
        manager_for(issuer).install(other_app)


@pytest.mark.parametrize(
    "change",
    [
        {"customer_id": "other"},
        {"expires_at": (NOW + timedelta(days=9999)).isoformat()},
        {"modules": ["reports"]},
        {"installation_id": "different-installation"},
    ],
)
def test_modified_payload_after_signing_fails_closed(issuer, change):
    document = sign_license(issuer, expires_at=NOW + timedelta(days=30))
    tampered = copy.deepcopy(document)
    tampered["payload"].update(change)

    manager = manager_for(issuer, tampered)
    assert manager.current_status().status == "invalid"
    assert manager.current_status().read_only is True
    with pytest.raises(LicenseVerificationError):
        manager_for(issuer).install(tampered)


def test_corrupted_signature_is_rejected(issuer):
    document = sign_license(issuer, expires_at=NOW + timedelta(days=30))
    raw = bytearray(base64.b64decode(document["signature"]))
    raw[0] ^= 0xFF
    document["signature"] = base64.b64encode(bytes(raw)).decode("ascii")
    with pytest.raises(LicenseVerificationError):
        manager_for(issuer).install(document)

    document["signature"] = "not base64 !!"
    with pytest.raises(LicenseVerificationError):
        manager_for(issuer).install(document)


@pytest.mark.parametrize(
    "overrides",
    [{"product": "ccrm"}, {"product": ""}, {"scope": "studio"}, {"format_version": 1}],
)
def test_other_product_scope_or_format_is_rejected(issuer, overrides):
    document = sign_license(issuer, expires_at=NOW + timedelta(days=30), overrides=overrides)
    with pytest.raises(LicenseVerificationError):
        manager_for(issuer).install(document)


def test_license_without_product_is_rejected(issuer):
    document = sign_license(issuer, expires_at=NOW + timedelta(days=30))
    del document["payload"]["product"]
    document["signature"] = base64.b64encode(
        issuer.private_key.sign(signing_input(document["payload"]))
    ).decode("ascii")
    with pytest.raises(LicenseVerificationError):
        manager_for(issuer).install(document)


def test_legacy_v1_document_is_rejected(issuer):
    payload = {
        "license_id": "license-001",
        "customer_id": "customer-001",
        "installation_id": INSTALLATION,
        "activated_at": (NOW - timedelta(days=1)).isoformat(),
        "expires_at": (NOW + timedelta(days=30)).isoformat(),
    }
    signature = issuer.private_key.sign(canonical_payload(payload))
    document = {"payload": payload, "signature": base64.b64encode(signature).decode("ascii")}
    with pytest.raises(LicenseVerificationError):
        manager_for(issuer).install(document)


def test_signature_without_domain_prefix_is_rejected(issuer):
    document = sign_license(issuer, expires_at=NOW + timedelta(days=30))
    bare = issuer.private_key.sign(canonical_payload(document["payload"]))
    document["signature"] = base64.b64encode(bare).decode("ascii")
    with pytest.raises(LicenseVerificationError):
        manager_for(issuer).install(document)


def test_signature_from_another_key_is_rejected(issuer):
    foreign = Ed25519PrivateKey.generate()
    document = sign_license(issuer, expires_at=NOW + timedelta(days=30), private_key=foreign)
    with pytest.raises(LicenseVerificationError):
        manager_for(issuer).install(document)


def test_unknown_key_id_is_rejected(issuer):
    document = sign_license(issuer, expires_at=NOW + timedelta(days=30), key_id="bs-unknown")
    with pytest.raises(LicenseVerificationError):
        manager_for(issuer).install(document)


# --------------------------------------------------------------------------- rotation


def test_retired_key_keeps_validating_licenses_issued_before_retirement(issuer):
    retired_at = NOW - timedelta(days=10)
    trust = TrustStore([TrustedKey(KEY_ID, issuer.public_key, "retired", retired_at)])
    rotated = Issuer(issuer.private_key, trust)

    old = sign_license(
        rotated, expires_at=NOW + timedelta(days=30), issued_at=NOW - timedelta(days=30)
    )
    assert manager_for(rotated).install(old).status == "active"

    fresh = sign_license(rotated, expires_at=NOW + timedelta(days=30), issued_at=NOW)
    with pytest.raises(LicenseVerificationError):
        manager_for(rotated).install(fresh)


def test_distrusted_key_is_rejected(issuer):
    trust = TrustStore([TrustedKey(KEY_ID, issuer.public_key, "distrusted")])
    distrusted = Issuer(issuer.private_key, trust)
    document = sign_license(distrusted, expires_at=NOW + timedelta(days=30))

    assert manager_for(distrusted, document).current_status().status == "invalid"
    with pytest.raises(LicenseVerificationError):
        manager_for(distrusted).install(document)


def test_new_key_and_retired_old_key_work_side_by_side(issuer):
    new_private = Ed25519PrivateKey.generate()
    trust = TrustStore(
        [
            TrustedKey(KEY_ID, issuer.public_key, "retired", NOW - timedelta(days=1)),
            TrustedKey("bs-test-b", raw_public(new_private), "active"),
        ]
    )
    both = Issuer(issuer.private_key, trust)
    old = sign_license(
        both, expires_at=NOW + timedelta(days=30), issued_at=NOW - timedelta(days=20)
    )
    new = sign_license(
        both, expires_at=NOW + timedelta(days=30), key_id="bs-test-b", private_key=new_private
    )
    assert manager_for(both).install(old).key_id == KEY_ID
    assert manager_for(both).install(new).key_id == "bs-test-b"


# --------------------------------------------------------------------------- trust store


def test_trust_store_document_round_trip_and_validation(issuer):
    document = issuer.trust.to_document()
    again = TrustStore.from_document(document)
    assert again.to_document() == document

    for broken in (
        {**document, "format": "other"},
        {**document, "version": 2},
        {**document, "keys": []},
        {**document, "extra": True},
    ):
        with pytest.raises(TrustStoreError):
            TrustStore.from_document(broken)


def test_trust_store_rejects_duplicates_bad_keys_and_active_with_retirement():
    key = raw_public(Ed25519PrivateKey.generate())
    with pytest.raises(TrustStoreError):
        TrustStore([TrustedKey(KEY_ID, key, "active"), TrustedKey(KEY_ID, key, "retired")])
    with pytest.raises(TrustStoreError):
        TrustStore([TrustedKey(KEY_ID, b"short", "active")])
    with pytest.raises(TrustStoreError):
        TrustStore([])
    broken = {
        "format": "business-studio-trust-store",
        "version": 1,
        "keys": [
            {
                "key_id": KEY_ID,
                "public_key": base64.b64encode(key).decode("ascii"),
                "status": "active",
                "retired_at": NOW.isoformat(),
            }
        ],
    }
    with pytest.raises(TrustStoreError):
        TrustStore.from_document(broken)


def test_trust_store_load_pin_and_environment(tmp_path, issuer, monkeypatch):
    import hashlib

    path = tmp_path / "trust.json"
    path.write_text(issuer.trust.serialize(), encoding="utf-8")
    pin = hashlib.sha256(path.read_bytes()).hexdigest()

    assert TrustStore.load(path, expected_sha256=pin).get(KEY_ID) is not None
    with pytest.raises(TrustStoreError):
        TrustStore.load(path, expected_sha256="0" * 64)
    with pytest.raises(TrustStoreError):
        TrustStore.load(tmp_path / "missing.json")

    assert load_trust_store_from_env({}) is None
    env = {
        "BUSINESS_STUDIO_LICENSE_TRUST_STORE": str(path),
        "BUSINESS_STUDIO_LICENSE_TRUST_STORE_SHA256": pin,
    }
    assert load_trust_store_from_env(env).get(KEY_ID) is not None
    env["BUSINESS_STUDIO_LICENSE_TRUST_STORE_SHA256"] = "1" * 64
    with pytest.raises(TrustStoreError):
        load_trust_store_from_env(env)


def test_trust_store_transitions_only_move_forward(issuer):
    other = raw_public(Ed25519PrivateKey.generate())
    active = issuer.trust
    retired = TrustStore([TrustedKey(KEY_ID, issuer.public_key, "retired", NOW)])
    distrusted = TrustStore([TrustedKey(KEY_ID, issuer.public_key, "distrusted")])
    added = TrustStore([*active.keys, TrustedKey("bs-test-b", other, "active")])

    check_trust_store_transition(active, added)
    check_trust_store_transition(active, retired)
    check_trust_store_transition(retired, distrusted)

    with pytest.raises(TrustStoreError):  # a key cannot be silently removed
        check_trust_store_transition(added, active)
    with pytest.raises(TrustStoreError):  # nor re-trusted
        check_trust_store_transition(retired, active)
    with pytest.raises(TrustStoreError):
        check_trust_store_transition(distrusted, retired)
    with pytest.raises(TrustStoreError):  # nor swapped for other key material
        check_trust_store_transition(active, TrustStore([TrustedKey(KEY_ID, other, "active")]))
