"""Per-user Runtime authentication and legacy role-token transition tests."""

from __future__ import annotations

import hashlib
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, insert, select, update
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.pool import StaticPool
from starlette.requests import Request

from core.loader import load_document
from runtime.api import RuntimeConfig
from runtime.auth import (
    CSRF_COOKIE,
    INVITES,
    LEGACY_TOKEN_MIGRATION_LIFETIME,
    LEGACY_TOKENS,
    LOGIN_FAILURE_LIMIT,
    LOGIN_LIMITS,
    PASSWORD_RESETS,
    SECURITY_EVENTS,
    SESSION_COOKIE,
    SESSION_IDLE_LIMIT,
    SESSIONS,
    USER_PERMISSION_OVERRIDES,
    LegacyCredential,
    RuntimeAuthManager,
)
from runtime.schema import RECORD_AUDIT_TABLE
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


@pytest.fixture
def postgres_auth_app(postgres_engine: Engine) -> tuple[Engine, RuntimeAuthManager, object]:
    loaded = load_document(json.loads(EXAMPLE.read_text(encoding="utf-8")))
    assert loaded.ok and loaded.blueprint is not None
    legacy = LegacyCredential(
        token_sha256=hashlib.sha256(LEGACY_ADMIN_TOKEN.encode()).hexdigest(),
        role="admin",
        user_id="legacy-admin-user",
    )
    auth = RuntimeAuthManager(postgres_engine, loaded.blueprint, [legacy], secure_cookies=False)
    app = create_app(
        RuntimeConfig(
            blueprint=loaded.blueprint,
            engine=postgres_engine,
            principal_dependency=auth.principal_from_request,
            auth_manager=auth,
        ),
        serve_builder_ui=False,
        include_builder_api=False,
    )
    return postgres_engine, auth, app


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


def test_legacy_token_is_rejected_after_expiry(auth_app):
    engine, _, app = auth_app
    token_hash = hashlib.sha256(LEGACY_ADMIN_TOKEN.encode()).hexdigest()
    with TestClient(app) as client:
        with engine.begin() as connection:
            connection.execute(
                update(LEGACY_TOKENS)
                .where(LEGACY_TOKENS.c.token_sha256 == token_hash)
                .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
            )

        response = client.get(
            "/api/runtime/blueprint",
            headers={"Authorization": f"Bearer {LEGACY_ADMIN_TOKEN}"},
        )

    assert response.status_code == 401


@pytest.mark.parametrize("expired_field", ["expires_at", "last_seen_at"])
def test_expired_sessions_are_revoked_and_audited(auth_app, expired_field):
    engine, _, app = auth_app
    with TestClient(app) as client:
        user = _bootstrap(client)
        token = client.cookies.get(SESSION_COOKIE)
        assert token
        expired_at = datetime.now(UTC) - (
            SESSION_IDLE_LIMIT + timedelta(minutes=1)
            if expired_field == "last_seen_at"
            else timedelta(seconds=1)
        )
        with engine.begin() as connection:
            connection.execute(
                update(SESSIONS)
                .where(SESSIONS.c.token_sha256 == hashlib.sha256(token.encode()).hexdigest())
                .values(**{expired_field: expired_at})
            )

        response = client.get("/api/runtime/auth/me")
        assert response.status_code == 401

        with engine.connect() as connection:
            session = connection.execute(
                select(SESSIONS.c.revoked_at).where(
                    SESSIONS.c.token_sha256 == hashlib.sha256(token.encode()).hexdigest()
                )
            ).scalar_one()
            expired_event = connection.execute(
                select(SECURITY_EVENTS.c.actor_user_id, SECURITY_EVENTS.c.event).where(
                    SECURITY_EVENTS.c.event == "session_expired"
                )
            ).one()

    assert session is not None
    assert expired_event.actor_user_id == user["id"]
    assert expired_event.event == "session_expired"


def test_expired_invite_and_password_reset_tokens_are_rejected(auth_app):
    engine, _, app = auth_app
    with TestClient(app) as admin:
        user = _bootstrap(admin)
        invitation = admin.post(
            "/api/runtime/auth/invites",
            headers=_csrf(admin),
            json={
                "email": "expired@example.test",
                "display_name": "Expired",
                "role": "handlowiec",
            },
        )
        assert invitation.status_code == 201, invitation.text
        reset = admin.post(
            f"/api/runtime/auth/users/{user['id']}/password-reset",
            headers=_csrf(admin),
        )
        assert reset.status_code == 201, reset.text

        expired_at = datetime.now(UTC) - timedelta(seconds=1)
        with engine.begin() as connection:
            connection.execute(
                update(INVITES)
                .where(INVITES.c.id == invitation.json()["id"])
                .values(expires_at=expired_at)
            )
            connection.execute(
                update(PASSWORD_RESETS)
                .where(PASSWORD_RESETS.c.user_id == user["id"])
                .values(expires_at=expired_at)
            )

        invite_client = TestClient(app)
        accepted = invite_client.post(
            "/api/runtime/auth/accept-invite",
            json={
                "token": invitation.json()["token"],
                "password": "User-password-strong-2026",
            },
        )
        assert accepted.status_code == 400
        invite_client.close()

        reset_client = TestClient(app)
        completed = reset_client.post(
            "/api/runtime/auth/password-reset",
            json={"token": reset.json()["token"], "password": "Recovered-password-2026"},
        )
        assert completed.status_code == 400
        reset_client.close()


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
    engine, _, app = auth_app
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
    with engine.connect() as connection:
        audit = connection.execute(
            select(RECORD_AUDIT_TABLE.c.actor_user_id, RECORD_AUDIT_TABLE.c.record_owner_id).where(
                RECORD_AUDIT_TABLE.c.entity_name == "zadanie",
                RECORD_AUDIT_TABLE.c.record_id == created.json()["id"],
                RECORD_AUDIT_TABLE.c.event == "created",
            )
        ).one()
    assert audit.actor_user_id == users[0][1]["id"]
    assert audit.record_owner_id == users[0][1]["id"]
    assert [row["tytul"] for row in users[0][0].get("/api/runtime/zadanie").json()] == [
        "Moje zadanie"
    ]
    assert users[1][0].get("/api/runtime/zadanie").json() == []
    for client, _ in users:
        client.close()


def test_per_user_permission_overrides_are_enforced_audited_and_revoke_sessions(auth_app):
    engine, auth, app = auth_app
    with ExitStack() as stack:
        admin = stack.enter_context(TestClient(app))
        employee = stack.enter_context(TestClient(app))
        other = stack.enter_context(TestClient(app))
        admin_user = _bootstrap(admin)
        invitation = admin.post(
            "/api/runtime/auth/invites",
            headers=_csrf(admin),
            json={
                "email": "scoped-user@example.test",
                "display_name": "Scoped User",
                "role": "handlowiec",
            },
        )
        assert invitation.status_code == 201, invitation.text
        invitation_token = invitation.json()["token"]

        assert admin.get("/api/runtime/auth/users").status_code == 200
        admin_permissions = admin.get(
            f"/api/runtime/auth/users/{admin_user['id']}/permissions"
        )
        assert admin_permissions.status_code == 409

        invalid = admin.put(
            "/api/runtime/auth/users/not-a-user/permissions",
            headers=_csrf(admin),
            json={"overrides": [{
                "resource_type": "entity",
                "resource_name": "not-in-blueprint",
                "action": "read",
                "effect": "deny",
            }]},
        )
        # Target lookup happens after schema validation; invalid Blueprint resources are rejected.
        assert invalid.status_code == 422

        accepted = employee.post(
            "/api/runtime/auth/accept-invite",
            json={"token": invitation_token, "password": "Employee-password-strong-2026"},
        )
        assert accepted.status_code == 201, accepted.text
        employee_user = accepted.json()["user"]
        assert employee.get("/api/runtime/klient").status_code == 200
        employee_blueprint = employee.get("/api/runtime/blueprint").json()
        assert any(page["id"] == "oferty" for page in employee_blueprint["pages"])

        invite = admin.post(
            "/api/runtime/auth/invites",
            headers=_csrf(admin),
            json={
                "email": "other-user@example.test",
                "display_name": "Other",
                "role": "handlowiec",
            },
        )
        assert invite.status_code == 201, invite.text
        other_accepted = other.post(
            "/api/runtime/auth/accept-invite",
            json={"token": invite.json()["token"], "password": "Employee-password-strong-2026"},
        )
        assert other_accepted.status_code == 201, other_accepted.text
        employee_customer = employee.post(
            "/api/runtime/klient",
            headers=_csrf(employee),
            json={"nazwa": "Klient przypisany pracownikowi"},
        )
        assert employee_customer.status_code == 201, employee_customer.text
        other_customer = other.post(
            "/api/runtime/klient",
            headers=_csrf(other),
            json={"nazwa": "Klient przypisany innej osobie"},
        )
        assert other_customer.status_code == 201, other_customer.text
        created = other.post(
            "/api/runtime/zadanie",
            headers=_csrf(other),
            json={"tytul": "Inny użytkownik"},
        )
        assert created.status_code == 201, created.text

        changes = [
            {
                "resource_type": "entity",
                "resource_name": "klient",
                "action": "read",
                "effect": "deny",
                "scope": None,
            },
            {
                "resource_type": "entity",
                "resource_name": "zadanie",
                "action": "read",
                "effect": "allow",
                "scope": "all",
            },
            {
                "resource_type": "page",
                "resource_name": "oferty",
                "action": "access",
                "effect": "deny",
                "scope": None,
            },
        ]
        saved = admin.put(
            f"/api/runtime/auth/users/{employee_user['id']}/permissions",
            headers=_csrf(admin),
            json={"overrides": changes},
        )
        assert saved.status_code == 200, saved.text
        assert saved.json()["changed"] is True
        assert saved.json()["sessions_revoked"] == 1
        assert employee.get("/api/runtime/auth/me").status_code == 401

        login = employee.post(
            "/api/runtime/auth/login",
            json={"email": "scoped-user@example.test", "password": "Employee-password-strong-2026"},
        )
        assert login.status_code == 200, login.text
        assert employee.get("/api/runtime/klient").status_code == 403
        visible_tasks = employee.get("/api/runtime/zadanie").json()
        assert [row["id"] for row in visible_tasks] == [created.json()["id"]]
        blueprint = employee.get("/api/runtime/blueprint").json()
        assert all(page["id"] != "oferty" for page in blueprint["pages"])

        assert other.get("/api/runtime/klient").status_code == 200
        other_blueprint = other.get("/api/runtime/blueprint").json()
        assert any(page["id"] == "oferty" for page in other_blueprint["pages"])
        assert employee.get("/api/runtime/auth/users").status_code == 403
        assert (
            employee.get(f"/api/runtime/auth/users/{employee_user['id']}/permissions").status_code
            == 403
        )

        readback = admin.get(f"/api/runtime/auth/users/{employee_user['id']}/permissions")
        assert readback.status_code == 200, readback.text
        assert readback.json()["overrides"] == changes
        with engine.connect() as connection:
            rows = connection.execute(
                select(USER_PERMISSION_OVERRIDES).where(
                    USER_PERMISSION_OVERRIDES.c.user_id == employee_user["id"]
                )
            ).mappings().all()
            event_row = connection.execute(
                select(SECURITY_EVENTS)
                .where(SECURITY_EVENTS.c.event == "user_permissions_updated")
                .order_by(SECURITY_EVENTS.c.id.desc())
            ).mappings().first()
        assert len(rows) == 3
        assert event_row is not None
        assert event_row["actor_user_id"] == admin_user["id"]
        assert event_row["target_id"] == employee_user["id"]
        assert event_row["details"]["before"] == []
        assert event_row["details"]["after"] == changes
        assert event_row["details"]["sessions_revoked"] == 1

        own_scope_changes = [
            {
                "resource_type": "entity",
                "resource_name": "klient",
                "action": "read",
                "effect": "allow",
                "scope": "own",
            },
            changes[1],
            changes[2],
        ]
        own_scope_saved = admin.put(
            f"/api/runtime/auth/users/{employee_user['id']}/permissions",
            headers=_csrf(admin),
            json={"overrides": own_scope_changes},
        )
        assert own_scope_saved.status_code == 200, own_scope_saved.text
        assert employee.get("/api/runtime/auth/me").status_code == 401
        employee_login = employee.post(
            "/api/runtime/auth/login",
            json={"email": "scoped-user@example.test", "password": "Employee-password-strong-2026"},
        )
        assert employee_login.status_code == 200, employee_login.text
        employee_customers = employee.get("/api/runtime/klient")
        assert employee_customers.status_code == 200, employee_customers.text
        assert [row["id"] for row in employee_customers.json()] == [employee_customer.json()["id"]]
        assert [row["id"] for row in other.get("/api/runtime/klient").json()] == [
            employee_customer.json()["id"],
            other_customer.json()["id"],
        ]
        execution_principal = auth.principal_for_execution("handlowiec", employee_user["id"])
        assert execution_principal is not None
        assert execution_principal.permission_overrides[0].scope == "own"
        assert execution_principal.account_backed is True

        changed_role = admin.patch(
            f"/api/runtime/auth/users/{employee_user['id']}",
            headers=_csrf(admin),
            json={"role": "podglad"},
        )
        assert changed_role.status_code == 200, changed_role.text
        cleared = admin.get(f"/api/runtime/auth/users/{employee_user['id']}/permissions")
        assert cleared.status_code == 200
        assert cleared.json()["overrides"] == []
        updated_principal = auth.principal_for_execution("handlowiec", employee_user["id"])
        assert updated_principal is not None
        assert updated_principal.role == "podglad"
        assert updated_principal.account_backed is True
        admin.patch(
            f"/api/runtime/auth/users/{employee_user['id']}",
            headers=_csrf(admin),
            json={"active": False},
        )
        assert auth.principal_for_execution("podglad", employee_user["id"]) is None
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


def test_legacy_token_rotation_revokes_old_token_and_preserves_role_identity(auth_app):
    engine, auth, app = auth_app
    with TestClient(app) as admin:
        admin_user = _bootstrap(admin)
        legacy_tokens = admin.get("/api/runtime/auth/legacy-tokens")
        assert legacy_tokens.status_code == 200
        old_token = legacy_tokens.json()[0]

        rotated = admin.post(
            f"/api/runtime/auth/legacy-tokens/{old_token['id']}/rotate",
            headers=_csrf(admin),
        )
        assert rotated.status_code == 201, rotated.text
        assert "no-store" in rotated.headers.get("cache-control", "").casefold()
        replacement = rotated.json()
        assert replacement["role"] == old_token["role"] == "admin"
        expires_at = datetime.fromisoformat(replacement["expires_at"])
        assert (
            timedelta(days=89) < expires_at - datetime.now(UTC) <= LEGACY_TOKEN_MIGRATION_LIFETIME
        )
        assert replacement["token"]
        assert len(replacement["token"]) >= 40

        listed = admin.get("/api/runtime/auth/legacy-tokens").json()
        old_after_rotation = next(row for row in listed if row["id"] == old_token["id"])
        replacement_after_rotation = next(row for row in listed if row["id"] == replacement["id"])
        assert old_after_rotation["revoked"] is True
        assert replacement_after_rotation["revoked"] is False
        assert "token" not in replacement_after_rotation
        event_payload = json.dumps(admin.get("/api/runtime/auth/security-events").json())
        assert replacement["token"] not in event_payload

        old_client = TestClient(app)
        old_result = old_client.get(
            "/api/runtime/blueprint",
            headers={"Authorization": f"Bearer {LEGACY_ADMIN_TOKEN}"},
        )
        new_result = old_client.get(
            "/api/runtime/blueprint",
            headers={"Authorization": f"Bearer {replacement['token']}"},
        )
        assert old_result.status_code == 401
        assert new_result.status_code == 200
        old_client.close()

        replacement_principal = auth.authenticate_legacy_token(replacement["token"])
        assert replacement_principal is not None
        assert replacement_principal.user_id == "legacy-admin-user"
        assert replacement_principal.user_id != admin_user["id"]

    # Startup re-imports the original deployment token hash; it must not undo revocation.
    auth.ensure_schema()
    assert auth.authenticate_legacy_token(LEGACY_ADMIN_TOKEN) is None
    assert auth.authenticate_legacy_token(replacement["token"]) is not None

    with engine.connect() as connection:
        rotated_event = (
            connection.execute(
                select(SECURITY_EVENTS)
                .where(SECURITY_EVENTS.c.event == "legacy_token_rotated")
                .order_by(SECURITY_EVENTS.c.id.desc())
            )
            .mappings()
            .one()
        )
    assert rotated_event["actor_user_id"] == admin_user["id"]
    assert rotated_event["target_id"] == old_token["id"]
    assert rotated_event["details"]["replacement_token_id"] == replacement["id"]
    assert replacement["token"] not in json.dumps(rotated_event["details"])


def test_legacy_token_rotation_requires_authenticated_admin_and_csrf(auth_app):
    _, _, app = auth_app
    with TestClient(app) as admin:
        _bootstrap(admin)
        token_id = admin.get("/api/runtime/auth/legacy-tokens").json()[0]["id"]
        no_csrf = admin.post(f"/api/runtime/auth/legacy-tokens/{token_id}/rotate")
        assert no_csrf.status_code == 403

    with TestClient(app) as anonymous:
        unauthorized = anonymous.post(
            f"/api/runtime/auth/legacy-tokens/{token_id}/rotate",
        )
        assert unauthorized.status_code == 401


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


def test_record_audit_is_admin_only_bounded_and_omits_value_snapshots(auth_app):
    _, _, app = auth_app
    with TestClient(app) as admin:
        admin_user = _bootstrap(admin)
        created = admin.post(
            "/api/runtime/klient",
            json={"nazwa": "Przed zmianą"},
            headers=_csrf(admin),
        )
        assert created.status_code == 201, created.text
        record_id = created.json()["id"]
        updated = admin.patch(
            f"/api/runtime/klient/{record_id}",
            json={"nazwa": "Po zmianie"},
            headers=_csrf(admin),
        )
        assert updated.status_code == 200, updated.text

        audit = admin.get(
            "/api/runtime/auth/record-audit",
            params={
                "actor_user_id": admin_user["id"],
                "entity_name": "klient",
                "event": "updated",
                "limit": 1,
            },
        )
        assert audit.status_code == 200, audit.text
        body = audit.json()
        assert body["has_more"] is False
        assert len(body["events"]) == 1
        item = body["events"][0]
        assert item["actor_user_id"] == admin_user["id"]
        assert item["actor_display_name"] == "Administrator"
        assert item["actor_email"] == "admin@example.test"
        assert item["actor_role"] == "admin"
        assert (item["entity_name"], item["record_id"], item["event"]) == (
            "klient",
            record_id,
            "updated",
        )
        assert "nazwa" in item["changed_fields"]
        assert "before_values" not in item and "after_values" not in item
        assert "record_owner_id" not in item

        assert admin.get("/api/runtime/auth/record-audit", params={"limit": 0}).status_code == 422
        assert (
            admin.get("/api/runtime/auth/record-audit", params={"event": "unknown"}).status_code
            == 422
        )

        invitation = admin.post(
            "/api/runtime/auth/invites",
            headers=_csrf(admin),
            json={
                "email": "audit-reader@example.test",
                "display_name": "Audit Reader",
                "role": "handlowiec",
            },
        )
        assert invitation.status_code == 201, invitation.text
        with TestClient(app) as employee:
            accepted = employee.post(
                "/api/runtime/auth/accept-invite",
                json={
                    "token": invitation.json()["token"],
                    "password": "Employee-password-2026",
                },
            )
            assert accepted.status_code == 201, accepted.text
            assert employee.get("/api/runtime/auth/record-audit").status_code == 403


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


def test_postgres_accounts_scope_audit_and_token_expiry(postgres_auth_app):
    engine, _, app = postgres_auth_app
    with TestClient(app) as admin:
        admin_user = _bootstrap(admin)
        invitations = []
        for email, name in (
            ("postgres-owner@example.test", "Postgres owner"),
            ("postgres-other@example.test", "Postgres other"),
            ("postgres-expired@example.test", "Postgres expired"),
        ):
            invitation = admin.post(
                "/api/runtime/auth/invites",
                headers=_csrf(admin),
                json={"email": email, "display_name": name, "role": "handlowiec"},
            )
            assert invitation.status_code == 201, invitation.text
            invitations.append(invitation.json()["token"])
        reset = admin.post(
            f"/api/runtime/auth/users/{admin_user['id']}/password-reset",
            headers=_csrf(admin),
        )
        assert reset.status_code == 201, reset.text
        legacy_token = admin.get("/api/runtime/auth/legacy-tokens").json()[0]
        rotated = admin.post(
            f"/api/runtime/auth/legacy-tokens/{legacy_token['id']}/rotate",
            headers=_csrf(admin),
        )
        assert rotated.status_code == 201, rotated.text
        replacement_token = rotated.json()["token"]

    expired_at = datetime.now(UTC) - timedelta(seconds=1)
    with engine.begin() as connection:
        connection.execute(
            update(INVITES)
            .where(INVITES.c.email == "postgres-expired@example.test")
            .values(expires_at=expired_at)
        )
        connection.execute(
            update(PASSWORD_RESETS)
            .where(PASSWORD_RESETS.c.user_id == admin_user["id"])
            .values(expires_at=expired_at)
        )

    owner, other = TestClient(app), TestClient(app)
    accepted = owner.post(
        "/api/runtime/auth/accept-invite",
        json={"token": invitations[0], "password": "User-password-strong-2026"},
    )
    assert accepted.status_code == 201, accepted.text
    owner_id = accepted.json()["user"]["id"]
    other_accepted = other.post(
        "/api/runtime/auth/accept-invite",
        json={"token": invitations[1], "password": "Other-password-strong-2026"},
    )
    assert other_accepted.status_code == 201, other_accepted.text
    with TestClient(app) as expired_client:
        expired_invite = expired_client.post(
            "/api/runtime/auth/accept-invite",
            json={"token": invitations[2], "password": "Expired-password-strong-2026"},
        )
    assert expired_invite.status_code == 400
    created = owner.post(
        "/api/runtime/zadanie",
        json={"tytul": "Postgres own record"},
        headers=_csrf(owner),
    )
    assert created.status_code == 201, created.text
    assert created.json()["created_by"] == owner_id
    assert owner.get("/api/runtime/zadanie").json()[0]["tytul"] == "Postgres own record"
    assert other.get("/api/runtime/zadanie").json() == []

    with engine.begin() as connection:
        audit = connection.execute(
            select(RECORD_AUDIT_TABLE.c.actor_user_id, RECORD_AUDIT_TABLE.c.record_owner_id).where(
                RECORD_AUDIT_TABLE.c.entity_name == "zadanie",
                RECORD_AUDIT_TABLE.c.record_id == created.json()["id"],
                RECORD_AUDIT_TABLE.c.event == "created",
            )
        ).one()
        owner_session = connection.execute(
            select(SESSIONS.c.id, SESSIONS.c.token_sha256).where(SESSIONS.c.user_id == owner_id)
        ).one()
        connection.execute(
            update(SESSIONS)
            .where(SESSIONS.c.id == owner_session.id)
            .values(last_seen_at=datetime.now(UTC) - SESSION_IDLE_LIMIT - timedelta(minutes=1))
        )
        connection.execute(
            update(LEGACY_TOKENS)
            .where(
                LEGACY_TOKENS.c.token_sha256
                == hashlib.sha256(LEGACY_ADMIN_TOKEN.encode()).hexdigest()
            )
            .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )

    assert audit.actor_user_id == owner_id
    assert audit.record_owner_id == owner_id

    with TestClient(app) as audit_admin:
        admin_login = audit_admin.post(
            "/api/runtime/auth/login",
            json={"email": "admin@example.test", "password": ADMIN_PASSWORD},
        )
        assert admin_login.status_code == 200, admin_login.text
        audit_response = audit_admin.get(
            "/api/runtime/auth/record-audit",
            params={"actor_user_id": owner_id, "entity_name": "zadanie", "event": "created"},
        )
        assert audit_response.status_code == 200, audit_response.text
        audit_page = audit_response.json()
        assert audit_page["has_more"] is False
        assert len(audit_page["events"]) == 1
        audit_event = audit_page["events"][0]
        assert audit_event["actor_user_id"] == owner_id
        assert audit_event["actor_display_name"] == "Postgres owner"
        assert audit_event["actor_email"] == "postgres-owner@example.test"
        assert audit_event["actor_role"] == "handlowiec"
        assert audit_event["record_id"] == created.json()["id"]
        assert "tytul" in audit_event["changed_fields"]
        assert "before_values" not in audit_event and "after_values" not in audit_event
        assert "record_owner_id" not in audit_event

    assert owner.get("/api/runtime/auth/me").status_code == 401
    with TestClient(app) as reset_client:
        reset_response = reset_client.post(
            "/api/runtime/auth/password-reset",
            json={"token": reset.json()["token"], "password": "New-password-strong-2026"},
        )
    assert reset_response.status_code == 400
    legacy = TestClient(app)
    assert (
        legacy.get(
            "/api/runtime/blueprint",
            headers={"Authorization": f"Bearer {LEGACY_ADMIN_TOKEN}"},
        ).status_code
        == 401
    )
    legacy.close()
    rotated_legacy = TestClient(app)
    replacement_response = rotated_legacy.get(
        "/api/runtime/blueprint",
        headers={"Authorization": f"Bearer {replacement_token}"},
    )
    assert replacement_response.status_code == 200
    rotated_legacy.close()
    owner.close()
    other.close()


def test_postgres_per_user_permission_overrides_are_persisted_and_constrained(postgres_auth_app):
    engine, _, app = postgres_auth_app
    with TestClient(app) as admin, TestClient(app) as employee:
        _bootstrap(admin)
        invitation = admin.post(
            "/api/runtime/auth/invites",
            headers=_csrf(admin),
            json={
                "email": "postgres-permission@example.test",
                "display_name": "Postgres permission user",
                "role": "handlowiec",
            },
        )
        assert invitation.status_code == 201, invitation.text
        accepted = employee.post(
            "/api/runtime/auth/accept-invite",
            json={
                "token": invitation.json()["token"],
                "password": "Postgres-password-strong-2026",
            },
        )
        assert accepted.status_code == 201, accepted.text
        user_id = accepted.json()["user"]["id"]
        denied = admin.put(
            f"/api/runtime/auth/users/{user_id}/permissions",
            headers=_csrf(admin),
            json={
                "overrides": [
                    {
                        "resource_type": "entity",
                        "resource_name": "klient",
                        "action": "read",
                        "effect": "deny",
                        "scope": None,
                    }
                ]
            },
        )
        assert denied.status_code == 200, denied.text
        assert employee.get("/api/runtime/auth/me").status_code == 401
        login = employee.post(
            "/api/runtime/auth/login",
            json={
                "email": "postgres-permission@example.test",
                "password": "Postgres-password-strong-2026",
            },
        )
        assert login.status_code == 200, login.text
        assert employee.get("/api/runtime/klient").status_code == 403
        with engine.connect() as connection:
            stored = connection.execute(
                select(USER_PERMISSION_OVERRIDES).where(
                    USER_PERMISSION_OVERRIDES.c.user_id == user_id
                )
            ).mappings().one()
        assert stored["resource_type"] == "entity"
        assert stored["resource_name"] == "klient"
        assert stored["action"] == "read"
        assert stored["effect"] == "deny"
        assert stored["scope"] is None

    with pytest.raises(IntegrityError):
        with engine.begin() as connection:
            connection.execute(
                insert(USER_PERMISSION_OVERRIDES).values(
                    user_id=user_id,
                    resource_type="entity",
                    resource_name="klient",
                    action="create",
                    effect="deny",
                    scope="all",
                )
            )
