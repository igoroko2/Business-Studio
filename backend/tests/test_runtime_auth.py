"""Per-user Runtime authentication and legacy role-token transition tests."""

from __future__ import annotations

import hashlib
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.engine import Engine
from sqlalchemy.pool import StaticPool
from starlette.requests import Request

from core.loader import load_document
from runtime.api import RuntimeConfig
from runtime.auth import (
    CSRF_COOKIE,
    LEGACY_TOKEN_MIGRATION_LIFETIME,
    LEGACY_TOKENS,
    LOGIN_FAILURE_LIMIT,
    LOGIN_LIMITS,
    SECURITY_EVENTS,
    SESSION_COOKIE,
    SESSIONS,
    LegacyCredential,
    RuntimeAuthManager,
)
from studio.app import create_app

EXAMPLE = Path(__file__).resolve().parents[2] / "blueprint" / "examples" / "mini-crm.json"
LEGACY_ADMIN_TOKEN = "legacy-admin-token-for-runtime-auth-tests"
ADMIN_PASSWORD = "Initial-password-for-test-2026"


@pytest.fixture
def auth_app() -> tuple[Engine, RuntimeAuthManager, object]:
    database = create_engine(
        "sqlite+pysqlite:///:memory:",
        future=True,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(database, "connect")
    def enable_foreign_keys(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    loaded = load_document(json.loads(EXAMPLE.read_text(encoding="utf-8")))
    assert loaded.ok and loaded.blueprint is not None
    legacy = LegacyCredential(
        token_sha256=hashlib.sha256(LEGACY_ADMIN_TOKEN.encode()).hexdigest(),
        role="admin",
        user_id="legacy-admin-user",
    )
    auth = RuntimeAuthManager(database, loaded.blueprint, [legacy], secure_cookies=False)
    app = create_app(
        RuntimeConfig(
            blueprint=loaded.blueprint,
            engine=database,
            principal_dependency=auth.principal_from_request,
            auth_manager=auth,
        ),
        serve_builder_ui=False,
        include_builder_api=False,
    )
    try:
        yield database, auth, app
    finally:
        database.dispose()


def _bootstrap(client: TestClient) -> dict:
    response = client.post(
        "/api/runtime/auth/bootstrap",
        headers={"Authorization": f"Bearer {LEGACY_ADMIN_TOKEN}"},
        json={
            "email": "admin@example.test",
            "display_name": "Administrator",
            "password": ADMIN_PASSWORD,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["user"]


def _csrf(client: TestClient) -> dict[str, str]:
    token = client.cookies.get(CSRF_COOKIE)
    assert token
    return {"X-CSRF-Token": token}


def test_legacy_token_transition_expiry_is_set_once(auth_app):
    engine, auth, _ = auth_app
    before = datetime.now(UTC)
    auth.ensure_schema()
    with engine.connect() as connection:
        first = connection.execute(select(LEGACY_TOKENS.c.expires_at)).scalar_one()
    auth.ensure_schema()
    with engine.connect() as connection:
        second = connection.execute(select(LEGACY_TOKENS.c.expires_at)).scalar_one()

    if first.tzinfo is None:
        first = first.replace(tzinfo=UTC)
    if second.tzinfo is None:
        second = second.replace(tzinfo=UTC)
    assert first == second
    assert (
        timedelta(days=89)
        < first - before
        <= (LEGACY_TOKEN_MIGRATION_LIFETIME + timedelta(seconds=1))
    )


def test_bootstrap_creates_unique_account_and_enforces_csrf(auth_app):
    _, _, app = auth_app
    with TestClient(app) as client:
        assert client.get("/api/runtime/auth/status").json() == {"configured": False}
        user = _bootstrap(client)
        assert user["role"] == "admin"
        assert len(user["id"]) == 36
        assert client.get("/api/runtime/auth/status").json() == {"configured": True}

        session_cookie = next(item for item in client.cookies.jar if item.name == SESSION_COOKIE)
        assert session_cookie.has_nonstandard_attr("HttpOnly")
        assert client.get("/api/runtime/auth/me").json()["id"] == user["id"]
        assert client.get("/api/runtime/blueprint").status_code == 200

        blocked = client.post("/api/runtime/klient", json={"nazwa": "Bez CSRF"})
        assert blocked.status_code == 403
        created = client.post(
            "/api/runtime/klient",
            json={"nazwa": "Klient testowy"},
            headers=_csrf(client),
        )
        assert created.status_code == 201, created.text
        assert created.json()["created_by"] == user["id"]

        repeated = client.post(
            "/api/runtime/auth/bootstrap",
            headers={"Authorization": f"Bearer {LEGACY_ADMIN_TOKEN}"},
            json={
                "email": "other@example.test",
                "display_name": "Drugi",
                "password": ADMIN_PASSWORD,
            },
        )
        assert repeated.status_code == 409


def test_invited_same_role_users_have_distinct_own_data(auth_app):
    _, _, app = auth_app
    with TestClient(app) as admin:
        _bootstrap(admin)
        invitations = []
        for email, name in (("owner1@example.test", "Owner 1"), ("owner2@example.test", "Owner 2")):
            response = admin.post(
                "/api/runtime/auth/invites",
                headers=_csrf(admin),
                json={"email": email, "display_name": name, "role": "handlowiec"},
            )
            assert response.status_code == 201, response.text
            invitations.append(response.json()["token"])

    users = []
    for token in invitations:
        client = TestClient(app)
        accepted = client.post(
            "/api/runtime/auth/accept-invite",
            json={"token": token, "password": "User-password-strong-2026"},
        )
        assert accepted.status_code == 201, accepted.text
        users.append((client, accepted.json()["user"]))

    assert users[0][1]["id"] != users[1][1]["id"]
    created = users[0][0].post(
        "/api/runtime/zadanie",
        json={"tytul": "Moje zadanie"},
        headers=_csrf(users[0][0]),
    )
    assert created.status_code == 201, created.text
    assert created.json()["created_by"] == users[0][1]["id"]
    assert [row["tytul"] for row in users[0][0].get("/api/runtime/zadanie").json()] == [
        "Moje zadanie"
    ]
    assert users[1][0].get("/api/runtime/zadanie").json() == []
    for client, _ in users:
        client.close()


def test_login_rotates_session_and_legacy_token_can_be_revoked(auth_app):
    engine, _, app = auth_app
    with TestClient(app) as admin:
        user = _bootstrap(admin)
        old_session = admin.cookies.get(SESSION_COOKIE)
        assert old_session

        login = TestClient(app)
        authenticated = login.post(
            "/api/runtime/auth/login",
            json={"email": "ADMIN@example.test", "password": ADMIN_PASSWORD},
        )
        assert authenticated.status_code == 200, authenticated.text
        assert authenticated.json()["user"]["id"] == user["id"]
        assert login.get("/api/runtime/auth/me").status_code == 200

        rotated = admin.post("/api/runtime/auth/rotate", headers=_csrf(admin))
        assert rotated.status_code == 200, rotated.text
        with engine.connect() as connection:
            old_hash = hashlib.sha256(old_session.encode()).hexdigest()
            old_row = (
                connection.execute(select(SESSIONS).where(SESSIONS.c.token_sha256 == old_hash))
                .mappings()
                .one()
            )
            assert old_row["revoked_at"] is not None

        legacy = admin.get("/api/runtime/auth/legacy-tokens")
        assert legacy.status_code == 200
        assert len(legacy.json()) == 1
        assert legacy.json()[0]["revoked"] is False
        token_id = legacy.json()[0]["id"]
        revoked = admin.delete(f"/api/runtime/auth/legacy-tokens/{token_id}", headers=_csrf(admin))
        assert revoked.status_code == 204
        old_client = TestClient(app)
        legacy_request = old_client.get(
            "/api/runtime/blueprint",
            headers={"Authorization": f"Bearer {LEGACY_ADMIN_TOKEN}"},
        )
        assert legacy_request.status_code == 401
        old_client.close()
        login.close()

        with engine.connect() as connection:
            assert connection.execute(select(LEGACY_TOKENS.c.revoked_at)).scalar_one() is not None
            events = connection.execute(select(SECURITY_EVENTS.c.event)).scalars().all()
        assert "bootstrap_completed" in events
        assert "login_succeeded" in events
        assert "session_rotated" in events
        assert "legacy_token_revoked" in events


def test_legacy_admin_can_issue_one_time_password_recovery(auth_app):
    _, _, app = auth_app
    with TestClient(app) as admin:
        user = _bootstrap(admin)
        issued = admin.post(
            "/api/runtime/auth/legacy/password-reset",
            headers={"Authorization": f"Bearer {LEGACY_ADMIN_TOKEN}"},
            json={"email": "ADMIN@example.test"},
        )
        assert issued.status_code == 201, issued.text
        assert issued.json()["user_id"] == user["id"]

        recovery_token = issued.json()["token"]
        reset = admin.post(
            "/api/runtime/auth/password-reset",
            json={"token": recovery_token, "password": "Recovered-password-2026"},
        )
        assert reset.status_code == 200, reset.text
        assert reset.json()["user"]["id"] == user["id"]
        assert admin.get("/api/runtime/auth/me").status_code == 401
        replayed = admin.post(
            "/api/runtime/auth/password-reset",
            json={"token": recovery_token, "password": "Replayed-password-2026"},
        )
        assert replayed.status_code == 400

        login = TestClient(app)
        response = login.post(
            "/api/runtime/auth/login",
            json={"email": "admin@example.test", "password": "Recovered-password-2026"},
        )
        assert response.status_code == 200, response.text
        assert response.json()["user"]["id"] == user["id"]
        login.close()


def test_last_admin_is_protected_and_disabling_user_revokes_sessions(auth_app):
    _, _, app = auth_app
    with TestClient(app) as admin:
        admin_user = _bootstrap(admin)
        last_admin = admin.patch(
            f"/api/runtime/auth/users/{admin_user['id']}",
            headers=_csrf(admin),
            json={"role": "handlowiec"},
        )
        assert last_admin.status_code == 409

        invitation = admin.post(
            "/api/runtime/auth/invites",
            headers=_csrf(admin),
            json={
                "email": "employee@example.test",
                "display_name": "Employee",
                "role": "handlowiec",
            },
        )
        assert invitation.status_code == 201, invitation.text
        with TestClient(app) as employee:
            accepted = employee.post(
                "/api/runtime/auth/accept-invite",
                json={"token": invitation.json()["token"], "password": "Employee-password-2026"},
            )
            assert accepted.status_code == 201, accepted.text
            assert employee.get("/api/runtime/auth/me").status_code == 200

            disabled = admin.patch(
                f"/api/runtime/auth/users/{accepted.json()['user']['id']}",
                headers=_csrf(admin),
                json={"active": False},
            )
            assert disabled.status_code == 200, disabled.text
            assert employee.get("/api/runtime/auth/me").status_code == 401


def test_login_rate_limit_and_audit_do_not_store_email_or_password(auth_app):
    engine, _, app = auth_app
    with TestClient(app) as admin:
        _bootstrap(admin)

    attacker = TestClient(app)
    for _ in range(8):
        response = attacker.post(
            "/api/runtime/auth/login",
            json={"email": "admin@example.test", "password": "Wrong-password-2026"},
        )
        assert response.status_code == 401

    blocked = attacker.post(
        "/api/runtime/auth/login",
        json={"email": "admin@example.test", "password": ADMIN_PASSWORD},
    )
    assert blocked.status_code == 429
    with engine.connect() as connection:
        limits = connection.execute(select(LOGIN_LIMITS)).mappings().all()
        events = connection.execute(select(SECURITY_EVENTS.c.details)).all()
    assert len(limits) == 2
    serialized_events = json.dumps([row[0] for row in events])
    assert "admin@example.test" not in serialized_events
    assert "Wrong-password-2026" not in serialized_events
    attacker.close()


def test_concurrent_login_burst_is_bounded_before_password_verification(auth_app, monkeypatch):
    _, auth, app = auth_app
    with TestClient(app) as admin:
        _bootstrap(admin)

    active = 0
    maximum_active = 0
    verification_count = 0
    lock = threading.Lock()

    def fake_verify_password(_password: str, _stored: str) -> bool:
        nonlocal active, maximum_active, verification_count
        with lock:
            active += 1
            verification_count += 1
            maximum_active = max(maximum_active, active)
        time.sleep(0.005)
        with lock:
            active -= 1
        return False

    monkeypatch.setattr("runtime.auth._verify_password", fake_verify_password)
    attacker = TestClient(app)
    barrier = threading.Barrier(16)

    def attempt_login():
        barrier.wait(timeout=5)
        return attacker.post(
            "/api/runtime/auth/login",
            json={"email": "admin@example.test", "password": "Wrong-password-2026"},
        )

    try:
        with ThreadPoolExecutor(max_workers=16) as pool:
            responses = list(pool.map(lambda _: attempt_login(), range(16)))
    finally:
        attacker.close()

    assert maximum_active == 1
    assert verification_count == LOGIN_FAILURE_LIMIT
    assert sum(response.status_code == 401 for response in responses) == LOGIN_FAILURE_LIMIT
    assert sum(response.status_code == 429 for response in responses) == (
        len(responses) - LOGIN_FAILURE_LIMIT
    )

    class BusyLoginSlot:
        def acquire(self, *, timeout: int) -> bool:
            assert timeout > 0
            return False

        def release(self) -> None:
            raise AssertionError("Odrzucone logowanie nie powinno zwalniać niepozyskanej blokady.")

    monkeypatch.setattr(auth, "_login_hash_slot", BusyLoginSlot())
    with TestClient(app) as overloaded:
        response = overloaded.post(
            "/api/runtime/auth/login",
            json={"email": "other@example.test", "password": "Wrong-password-2026"},
        )
    assert response.status_code == 429
    assert response.headers["retry-after"] == "2"
    assert verification_count == LOGIN_FAILURE_LIMIT


def test_login_rate_limit_identifiers_are_keyed_per_installation(auth_app):
    _, auth, _ = auth_app
    request = Request({"type": "http", "client": ("192.0.2.10", 443)})
    original = auth._login_rate_keys(request, "private@example.test")
    same_key = RuntimeAuthManager(
        auth.engine,
        auth.blueprint,
        [],
        secure_cookies=False,
        rate_limit_key=auth.rate_limit_key,
    )
    different_key = RuntimeAuthManager(
        auth.engine,
        auth.blueprint,
        [],
        secure_cookies=False,
        rate_limit_key=b"different-installation-key-123456",
    )

    assert same_key._login_rate_keys(request, "private@example.test") == original
    assert different_key._login_rate_keys(request, "private@example.test") != original
    assert all("private@example.test" not in item and "192.0.2.10" not in item for item in original)
