"""Per-installation Runtime accounts, sessions, and legacy-token transition."""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import threading
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    case,
    delete,
    insert,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError

from core.blueprint import Blueprint
from runtime.permissions import RuntimePermissionOverride, RuntimePrincipal
from runtime.schema import RECORD_AUDIT_TABLE

SESSION_COOKIE = "business_studio_session"
CSRF_COOKIE = "business_studio_csrf"
SESSION_LIFETIME = timedelta(hours=12)
SESSION_IDLE_LIMIT = timedelta(minutes=30)
INVITE_LIFETIME = timedelta(hours=48)
RESET_LIFETIME = timedelta(hours=1)
LEGACY_TOKEN_MIGRATION_LIFETIME = timedelta(days=90)
LOGIN_WINDOW = timedelta(minutes=15)
LOGIN_FAILURE_LIMIT = 8
LOGIN_ADDRESS_FAILURE_LIMIT = 40
LOGIN_HASH_WAIT_SECONDS = 2
PASSWORD_MIN_LENGTH = 12
PASSWORD_MAX_LENGTH = 128
PASSWORD_HASH_N = 2**14
PASSWORD_HASH_R = 8
PASSWORD_HASH_P = 1
EMAIL_PATTERN = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")

_metadata = MetaData()
USERS = Table(
    "business_studio_runtime_users",
    _metadata,
    Column("id", String(36), primary_key=True),
    Column("email", String(254), nullable=False, unique=True),
    Column("display_name", String(100), nullable=False),
    Column("role", String(128), nullable=False),
    Column("password_hash", String(256), nullable=False),
    Column("active", Boolean, nullable=False, default=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)
USER_PERMISSION_OVERRIDES = Table(
    "business_studio_runtime_user_permission_overrides",
    _metadata,
    Column(
        "user_id", String(36), ForeignKey(f"{USERS.name}.id", ondelete="CASCADE"), primary_key=True
    ),
    Column("resource_type", String(16), primary_key=True),
    Column("resource_name", String(128), primary_key=True),
    Column("action", String(16), primary_key=True),
    Column("effect", String(8), nullable=False),
    Column("scope", String(8), nullable=True),
    CheckConstraint(
        "(resource_type = 'entity' AND action IN ('read', 'create', 'update', 'delete') "
        "AND ((effect = 'allow' AND scope IN ('own', 'all')) OR "
        "(effect = 'deny' AND scope IS NULL))) OR "
        "(resource_type = 'page' AND action = 'access' AND scope IS NULL "
        "AND effect IN ('allow', 'deny'))",
        name="ck_runtime_user_permission_override_shape",
    ),
)
SESSIONS = Table(
    "business_studio_runtime_sessions",
    _metadata,
    Column("id", String(36), primary_key=True),
    Column("token_sha256", String(64), nullable=False, unique=True),
    Column("csrf_sha256", String(64), nullable=False),
    Column(
        "user_id", String(36), ForeignKey(f"{USERS.name}.id", ondelete="CASCADE"), nullable=False
    ),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("last_seen_at", DateTime(timezone=True), nullable=False),
    Column("expires_at", DateTime(timezone=True), nullable=False),
    Column("revoked_at", DateTime(timezone=True), nullable=True),
)
Index("ix_business_studio_runtime_sessions_user", SESSIONS.c.user_id, SESSIONS.c.expires_at)
INVITES = Table(
    "business_studio_runtime_invites",
    _metadata,
    Column("id", String(36), primary_key=True),
    Column("token_sha256", String(64), nullable=False, unique=True),
    Column("email", String(254), nullable=False),
    Column("display_name", String(100), nullable=False),
    Column("role", String(128), nullable=False),
    Column("created_by", String(36), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("expires_at", DateTime(timezone=True), nullable=False),
    Column("used_at", DateTime(timezone=True), nullable=True),
)
Index("ix_business_studio_runtime_invites_email", INVITES.c.email, INVITES.c.expires_at)
PASSWORD_RESETS = Table(
    "business_studio_runtime_password_resets",
    _metadata,
    Column("id", String(36), primary_key=True),
    Column("token_sha256", String(64), nullable=False, unique=True),
    Column(
        "user_id", String(36), ForeignKey(f"{USERS.name}.id", ondelete="CASCADE"), nullable=False
    ),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("expires_at", DateTime(timezone=True), nullable=False),
    Column("used_at", DateTime(timezone=True), nullable=True),
)
LEGACY_TOKENS = Table(
    "business_studio_legacy_role_tokens",
    _metadata,
    Column("id", String(36), primary_key=True),
    Column("token_sha256", String(64), nullable=False, unique=True),
    Column("role", String(128), nullable=False),
    Column("user_id", String(255), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("expires_at", DateTime(timezone=True), nullable=True),
    Column("revoked_at", DateTime(timezone=True), nullable=True),
)
SECURITY_EVENTS = Table(
    "business_studio_security_events",
    _metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("actor_user_id", String(36), nullable=True),
    Column("event", String(64), nullable=False),
    Column("target_id", String(128), nullable=True),
    Column("occurred_at", DateTime(timezone=True), nullable=False),
    Column("details", JSON, nullable=False),
)
Index(
    "ix_business_studio_security_events_time", SECURITY_EVENTS.c.occurred_at, SECURITY_EVENTS.c.id
)
AUTH_STATE = Table(
    "business_studio_auth_state",
    _metadata,
    Column("id", Integer, primary_key=True),
    Column("bootstrap_completed", Boolean, nullable=False, default=False),
)
LOGIN_LIMITS = Table(
    "business_studio_login_limits",
    _metadata,
    Column("key_sha256", String(64), primary_key=True),
    Column("failures", Integer, nullable=False),
    Column("window_started_at", DateTime(timezone=True), nullable=False),
    Column("blocked_until", DateTime(timezone=True), nullable=True),
)
Index("ix_business_studio_login_limits_window", LOGIN_LIMITS.c.window_started_at)


@dataclass(frozen=True)
class LegacyCredential:
    token_sha256: str
    role: str
    user_id: str


class AuthError(Exception):
    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


class AuthInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BootstrapInput(AuthInput):
    email: str = Field(min_length=3, max_length=254, pattern=EMAIL_PATTERN.pattern)
    display_name: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=PASSWORD_MIN_LENGTH, max_length=PASSWORD_MAX_LENGTH)


class LoginInput(AuthInput):
    email: str = Field(min_length=3, max_length=254, pattern=EMAIL_PATTERN.pattern)
    password: str = Field(min_length=1, max_length=PASSWORD_MAX_LENGTH)


class InviteInput(AuthInput):
    email: str = Field(min_length=3, max_length=254, pattern=EMAIL_PATTERN.pattern)
    display_name: str = Field(min_length=1, max_length=100)
    role: str = Field(min_length=1, max_length=128)


class InviteAcceptInput(AuthInput):
    token: str = Field(min_length=32, max_length=128)
    password: str = Field(min_length=PASSWORD_MIN_LENGTH, max_length=PASSWORD_MAX_LENGTH)


class PasswordResetInput(AuthInput):
    token: str = Field(min_length=32, max_length=128)
    password: str = Field(min_length=PASSWORD_MIN_LENGTH, max_length=PASSWORD_MAX_LENGTH)


class LegacyPasswordResetInput(AuthInput):
    email: str = Field(min_length=3, max_length=254, pattern=EMAIL_PATTERN.pattern)


class PasswordChangeInput(AuthInput):
    current_password: str = Field(min_length=1, max_length=PASSWORD_MAX_LENGTH)
    new_password: str = Field(min_length=PASSWORD_MIN_LENGTH, max_length=PASSWORD_MAX_LENGTH)


class UserUpdateInput(AuthInput):
    role: str | None = Field(default=None, min_length=1, max_length=128)
    active: bool | None = None


class UserPermissionOverrideInput(AuthInput):
    resource_type: Literal["entity", "page"]
    resource_name: str = Field(min_length=1, max_length=128)
    action: Literal["read", "create", "update", "delete", "access"]
    effect: Literal["allow", "deny"]
    scope: Literal["own", "all"] | None = None


class UserPermissionOverridesInput(AuthInput):
    overrides: list[UserPermissionOverrideInput] = Field(default_factory=list, max_length=250)


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _dialect_insert(engine: Engine, table: Table):
    if engine.dialect.name == "postgresql":
        return postgresql_insert(table)
    if engine.dialect.name == "sqlite":
        return sqlite_insert(table)
    raise RuntimeError("Runtime Auth obsługuje wyłącznie PostgreSQL i SQLite.")


def _password_hash(password: str) -> str:
    encoded = password.encode("utf-8")
    if not PASSWORD_MIN_LENGTH <= len(password) <= PASSWORD_MAX_LENGTH or len(encoded) > 512:
        raise AuthError(422, "Hasło musi mieć od 12 do 128 znaków.")
    salt = secrets.token_bytes(16)
    derived = hashlib.scrypt(
        encoded,
        salt=salt,
        n=PASSWORD_HASH_N,
        r=PASSWORD_HASH_R,
        p=PASSWORD_HASH_P,
        dklen=64,
        maxmem=64 * 1024 * 1024,
    )
    return "scrypt$16384$8$1$" + salt.hex() + "$" + derived.hex()


def _verify_password(password: str, stored: str) -> bool:
    try:
        algorithm, n, r, p, salt_hex, digest_hex = stored.split("$")
        if (
            algorithm != "scrypt"
            or (int(n), int(r), int(p)) != (PASSWORD_HASH_N, PASSWORD_HASH_R, PASSWORD_HASH_P)
            or len(bytes.fromhex(salt_hex)) != 16
            or len(bytes.fromhex(digest_hex)) != 64
        ):
            return False
        derived = hashlib.scrypt(
            password.encode("utf-8"),
            salt=bytes.fromhex(salt_hex),
            n=int(n),
            r=int(r),
            p=int(p),
            dklen=len(bytes.fromhex(digest_hex)),
            maxmem=64 * 1024 * 1024,
        )
        return hmac.compare_digest(derived.hex(), digest_hex)
    except (ValueError, TypeError, MemoryError):
        return False


_DUMMY_PASSWORD_HASH: str | None = None


def _dummy_password_hash() -> str:
    global _DUMMY_PASSWORD_HASH
    if _DUMMY_PASSWORD_HASH is None:
        _DUMMY_PASSWORD_HASH = _password_hash("dummy-password-never-used")
    return _DUMMY_PASSWORD_HASH


class RuntimeAuthManager:
    """Stores password verifiers, opaque sessions, invites, and legacy hashes locally."""

    def __init__(
        self,
        engine: Engine,
        blueprint: Blueprint,
        legacy_credentials: list[LegacyCredential],
        *,
        secure_cookies: bool = True,
        rate_limit_key: bytes | str | None = None,
    ) -> None:
        self.engine = engine
        self.blueprint = blueprint
        self.legacy_credentials = tuple(legacy_credentials)
        self.secure_cookies = secure_cookies
        # A Runtime normally runs with one worker; serialize scrypt checks per process
        # so a burst cannot run an unbounded number of expensive verifications at once.
        self._login_hash_slot = threading.BoundedSemaphore(value=1)
        if isinstance(rate_limit_key, str):
            rate_limit_key = rate_limit_key.encode("utf-8")
        if rate_limit_key is not None and len(rate_limit_key) < 32:
            raise ValueError("Klucz limitowania logowania musi mieć co najmniej 32 bajty.")
        self.rate_limit_key = rate_limit_key or secrets.token_bytes(32)

    def ensure_schema(self) -> None:
        _metadata.create_all(self.engine)
        with self.engine.begin() as connection:
            connection.execute(
                _dialect_insert(self.engine, AUTH_STATE)
                .values(id=1, bootstrap_completed=False)
                .on_conflict_do_nothing(index_elements=[AUTH_STATE.c.id])
            )
            for credential in self.legacy_credentials:
                connection.execute(
                    _dialect_insert(self.engine, LEGACY_TOKENS)
                    .values(
                        id=str(uuid.uuid4()),
                        token_sha256=credential.token_sha256,
                        role=credential.role,
                        user_id=credential.user_id,
                        created_at=_now(),
                    )
                    .on_conflict_do_nothing(index_elements=[LEGACY_TOKENS.c.token_sha256])
                )
            # Existing role tokens predate user accounts. Give every active, unexpired
            # legacy credential one fixed transition window; the WHERE clause ensures a
            # Runtime restart never extends that deadline.
            connection.execute(
                update(LEGACY_TOKENS)
                .where(
                    LEGACY_TOKENS.c.expires_at.is_(None),
                    LEGACY_TOKENS.c.revoked_at.is_(None),
                )
                .values(expires_at=_now() + LEGACY_TOKEN_MIGRATION_LIFETIME)
            )

    def principal_from_request(self, request: Request) -> RuntimePrincipal:
        cookie_token = request.cookies.get(SESSION_COOKIE)
        if cookie_token:
            user, csrf_hash = self._session_user(cookie_token)
            if request.method.upper() not in {"GET", "HEAD", "OPTIONS"}:
                csrf_cookie = request.cookies.get(CSRF_COOKIE, "")
                csrf_header = request.headers.get("X-CSRF-Token", "")
                if (
                    not csrf_cookie
                    or not csrf_header
                    or not hmac.compare_digest(
                        csrf_cookie.encode("utf-8"), csrf_header.encode("utf-8")
                    )
                    or not hmac.compare_digest(_digest(csrf_header), csrf_hash)
                ):
                    raise HTTPException(status_code=403, detail="Nieprawidłowy token CSRF.")
            return RuntimePrincipal(
                role=user["role"],
                user_id=user["id"],
                permission_overrides=user["permission_overrides"],
                account_backed=True,
            )

        authorization = request.headers.get("Authorization", "")
        scheme, _, supplied = authorization.partition(" ")
        if scheme.lower() == "bearer" and supplied:
            principal = self.authenticate_legacy_token(supplied)
            if principal is not None:
                return principal
        raise HTTPException(status_code=401, detail="Wymagane logowanie.")

    def authenticate_legacy_token(self, token: str) -> RuntimePrincipal | None:
        token_hash = _digest(token)
        now = _now()
        with self.engine.begin() as connection:
            row = (
                connection.execute(
                    select(LEGACY_TOKENS).where(LEGACY_TOKENS.c.token_sha256 == token_hash)
                )
                .mappings()
                .first()
            )
            if (
                row is None
                or row["revoked_at"] is not None
                or (row["expires_at"] is not None and _aware(row["expires_at"]) <= now)
            ):
                return None
        role = next((item for item in self.blueprint.roles if item.name == row["role"]), None)
        if role is None:
            return None
        return RuntimePrincipal(role=role.name, user_id=row["user_id"])

    def allows_anonymous_auth(self, method: str, path: str) -> bool:
        return (method.upper(), path) in {
            ("GET", "/api/runtime/auth/status"),
            ("POST", "/api/runtime/auth/bootstrap"),
            ("POST", "/api/runtime/auth/login"),
            ("POST", "/api/runtime/auth/accept-invite"),
            ("POST", "/api/runtime/auth/password-reset"),
            ("POST", "/api/runtime/auth/legacy/password-reset"),
        }

    def _session_user(self, token: str) -> tuple[dict[str, Any], str]:
        now = _now()
        token_hash = _digest(token)
        failure: tuple[int, str] | None = None
        user: dict[str, Any] | None = None
        csrf_hash = ""
        with self.engine.begin() as connection:
            row = (
                connection.execute(
                    select(
                        SESSIONS.c.id.label("session_id"),
                        SESSIONS.c.csrf_sha256,
                        SESSIONS.c.created_at,
                        SESSIONS.c.last_seen_at,
                        SESSIONS.c.expires_at,
                        SESSIONS.c.revoked_at,
                        USERS.c.id.label("user_id"),
                        USERS.c.email,
                        USERS.c.display_name,
                        USERS.c.role,
                        USERS.c.active,
                    )
                    .join(USERS, USERS.c.id == SESSIONS.c.user_id)
                    .where(SESSIONS.c.token_sha256 == token_hash)
                )
                .mappings()
                .first()
            )
            if row is None or row["revoked_at"] is not None or not row["active"]:
                raise HTTPException(
                    status_code=401, detail="Sesja wygasła lub została unieważniona."
                )
            if (
                _aware(row["expires_at"]) <= now
                or _aware(row["last_seen_at"]) + SESSION_IDLE_LIMIT <= now
            ):
                connection.execute(
                    update(SESSIONS)
                    .where(SESSIONS.c.id == row["session_id"], SESSIONS.c.revoked_at.is_(None))
                    .values(revoked_at=now)
                )
                self._event(connection, "session_expired", row["user_id"], row["session_id"])
                failure = (401, "Sesja wygasła lub została unieważniona.")
            else:
                role = next(
                    (item for item in self.blueprint.roles if item.name == row["role"]), None
                )
                if role is None:
                    connection.execute(
                        update(SESSIONS)
                        .where(SESSIONS.c.id == row["session_id"])
                        .values(revoked_at=now)
                    )
                    failure = (403, "Rola użytkownika nie istnieje.")
                else:
                    if _aware(row["last_seen_at"]) + timedelta(minutes=5) <= now:
                        connection.execute(
                            update(SESSIONS)
                            .where(SESSIONS.c.id == row["session_id"])
                            .values(last_seen_at=now)
                        )
                    user = {
                        "id": row["user_id"],
                        "email": row["email"],
                        "display_name": row["display_name"],
                        "role": role.name,
                        "permission_overrides": self._permission_overrides(
                            connection, row["user_id"]
                        ),
                    }
                    csrf_hash = row["csrf_sha256"]
        if failure is not None:
            raise HTTPException(status_code=failure[0], detail=failure[1])
        assert user is not None
        return user, csrf_hash

    def _new_session(self, connection, user_id: str, request: Request, response: Response) -> None:
        now = _now()
        token = secrets.token_urlsafe(32)
        csrf = secrets.token_urlsafe(32)
        connection.execute(
            insert(SESSIONS).values(
                id=str(uuid.uuid4()),
                token_sha256=_digest(token),
                csrf_sha256=_digest(csrf),
                user_id=user_id,
                created_at=now,
                last_seen_at=now,
                expires_at=now + SESSION_LIFETIME,
            )
        )
        max_age = int(SESSION_LIFETIME.total_seconds())
        response.set_cookie(
            SESSION_COOKIE,
            token,
            max_age=max_age,
            httponly=True,
            secure=self.secure_cookies,
            samesite="lax",
            path="/",
        )
        response.set_cookie(
            CSRF_COOKIE,
            csrf,
            max_age=max_age,
            httponly=False,
            secure=self.secure_cookies,
            samesite="lax",
            path="/",
        )

    def _clear_cookies(self, response: Response) -> None:
        response.delete_cookie(
            SESSION_COOKIE, path="/", secure=self.secure_cookies, httponly=True, samesite="lax"
        )
        response.delete_cookie(
            CSRF_COOKIE, path="/", secure=self.secure_cookies, httponly=False, samesite="lax"
        )

    def _event(
        self, connection, event: str, actor: str | None, target: str | None = None, details=None
    ) -> None:
        connection.execute(
            insert(SECURITY_EVENTS).values(
                actor_user_id=actor,
                event=event,
                target_id=target,
                occurred_at=_now(),
                details=details or {},
            )
        )

    def _user(self, connection, user_id: str) -> dict[str, Any]:
        row = connection.execute(select(USERS).where(USERS.c.id == user_id)).mappings().first()
        if row is None:
            raise HTTPException(status_code=404, detail="Nie znaleziono użytkownika.")
        return dict(row)

    def _permission_overrides(
        self, connection, user_id: str
    ) -> tuple[RuntimePermissionOverride, ...]:
        rows = connection.execute(
            select(USER_PERMISSION_OVERRIDES)
            .where(USER_PERMISSION_OVERRIDES.c.user_id == user_id)
            .order_by(
                USER_PERMISSION_OVERRIDES.c.resource_type,
                USER_PERMISSION_OVERRIDES.c.resource_name,
                USER_PERMISSION_OVERRIDES.c.action,
            )
        ).mappings()
        return tuple(
            RuntimePermissionOverride(
                resource_type=row["resource_type"],
                resource_name=row["resource_name"],
                action=row["action"],
                effect=row["effect"],
                scope=row["scope"],
            )
            for row in rows
        )

    def principal_for_execution(
        self, fallback_role: str, user_id: str | None
    ) -> RuntimePrincipal | None:
        """Resolve queued work against the current account state and permissions.

        Legacy role-token identities have no account row and retain their stored role
        during the transition window. A deactivated individual account is rejected.
        """
        if user_id is None:
            return RuntimePrincipal(role=fallback_role, user_id=None)
        with self.engine.connect() as connection:
            user = (
                connection.execute(select(USERS).where(USERS.c.id == user_id))
                .mappings()
                .first()
            )
            if user is None:
                return RuntimePrincipal(role=fallback_role, user_id=user_id)
            if not user["active"]:
                return None
            return RuntimePrincipal(
                role=user["role"],
                user_id=user["id"],
                permission_overrides=self._permission_overrides(connection, user_id),
                account_backed=True,
            )

    @staticmethod
    def _serialize_permission_override(row) -> dict[str, str | None]:
        return {
            "resource_type": row["resource_type"],
            "resource_name": row["resource_name"],
            "action": row["action"],
            "effect": row["effect"],
            "scope": row["scope"],
        }

    def _require_admin(self, request: Request) -> tuple[RuntimePrincipal, dict[str, Any]]:
        principal = self.principal_from_request(request)
        role = next((item for item in self.blueprint.roles if item.name == principal.role), None)
        if role is None or not role.admin:
            raise HTTPException(status_code=403, detail="Operacja wymaga roli administratora.")
        with self.engine.connect() as connection:
            return principal, self._user(connection, principal.user_id or "")

    def _login_rate_keys(self, request: Request, email: str) -> tuple[str, str]:
        host = request.client.host if request.client else "unknown"
        return (
            hmac.new(
                self.rate_limit_key,
                f"credential\0{email}\0{host}".encode(),
                hashlib.sha256,
            ).hexdigest(),
            hmac.new(
                self.rate_limit_key,
                f"address\0{host}".encode(),
                hashlib.sha256,
            ).hexdigest(),
        )

    def _login_blocked(self, connection, key_hashes: tuple[str, str], now: datetime) -> bool:
        for key_hash, failure_limit in zip(
            key_hashes, (LOGIN_FAILURE_LIMIT, LOGIN_ADDRESS_FAILURE_LIMIT), strict=True
        ):
            row = (
                connection.execute(
                    select(LOGIN_LIMITS).where(LOGIN_LIMITS.c.key_sha256 == key_hash)
                )
                .mappings()
                .first()
            )
            if row and row["blocked_until"] and _aware(row["blocked_until"]) > now:
                return True
            if (
                row
                and row["failures"] >= failure_limit
                and _aware(row["window_started_at"]) + LOGIN_WINDOW > now
            ):
                return True
        return False

    def _record_login_failure(self, key_hashes: tuple[str, str], now: datetime) -> None:
        with self.engine.begin() as connection:
            connection.execute(
                delete(LOGIN_LIMITS).where(
                    LOGIN_LIMITS.c.window_started_at < now - timedelta(days=1)
                )
            )
            for key_hash, failure_limit in zip(
                key_hashes, (LOGIN_FAILURE_LIMIT, LOGIN_ADDRESS_FAILURE_LIMIT), strict=True
            ):
                expired_window = LOGIN_LIMITS.c.window_started_at < now - LOGIN_WINDOW
                failures = case(
                    (expired_window, 1),
                    else_=LOGIN_LIMITS.c.failures + 1,
                )
                connection.execute(
                    _dialect_insert(self.engine, LOGIN_LIMITS)
                    .values(key_sha256=key_hash, failures=1, window_started_at=now)
                    .on_conflict_do_update(
                        index_elements=[LOGIN_LIMITS.c.key_sha256],
                        set_={
                            "failures": failures,
                            "window_started_at": case(
                                (expired_window, now),
                                else_=LOGIN_LIMITS.c.window_started_at,
                            ),
                            "blocked_until": case(
                                (failures >= failure_limit, now + LOGIN_WINDOW),
                                else_=None,
                            ),
                        },
                    )
                )
            self._event(
                connection, "login_failed", None, details={"attempt_key": key_hashes[0][:16]}
            )

    def router(self) -> APIRouter:
        router = APIRouter(prefix="/auth", tags=["Runtime authentication"])

        @router.get("/status")
        def auth_status() -> dict[str, bool]:
            with self.engine.connect() as connection:
                configured = connection.execute(select(USERS.c.id).limit(1)).first() is not None
            return {"configured": configured}

        @router.post("/bootstrap", status_code=201)
        def bootstrap(
            payload: BootstrapInput, request: Request, response: Response
        ) -> dict[str, Any]:
            authorization = request.headers.get("Authorization", "")
            scheme, _, token = authorization.partition(" ")
            legacy_principal = (
                self.authenticate_legacy_token(token) if scheme.lower() == "bearer" else None
            )
            role = next(
                (
                    item
                    for item in self.blueprint.roles
                    if legacy_principal and item.name == legacy_principal.role
                ),
                None,
            )
            if role is None or not role.admin:
                raise HTTPException(
                    status_code=401, detail="Pierwsze konto wymaga tokenu administratora."
                )
            email = payload.email.strip().casefold()
            display_name = payload.display_name.strip()
            if not display_name:
                raise HTTPException(status_code=422, detail="Nazwa użytkownika nie może być pusta.")
            password_hash = _password_hash(payload.password)
            now = _now()
            try:
                with self.engine.begin() as connection:
                    claimed = connection.execute(
                        update(AUTH_STATE)
                        .where(AUTH_STATE.c.id == 1, AUTH_STATE.c.bootstrap_completed.is_(False))
                        .values(bootstrap_completed=True)
                    ).rowcount
                    if claimed != 1:
                        raise HTTPException(
                            status_code=409, detail="Konfiguracja kont została już rozpoczęta."
                        )
                    user_id = str(uuid.uuid4())
                    connection.execute(
                        insert(USERS).values(
                            id=user_id,
                            email=email,
                            display_name=display_name,
                            role=role.name,
                            password_hash=password_hash,
                            active=True,
                            created_at=now,
                            updated_at=now,
                        )
                    )
                    self._event(connection, "bootstrap_completed", user_id, user_id)
                    self._new_session(connection, user_id, request, response)
            except HTTPException:
                raise
            except IntegrityError as error:
                raise HTTPException(
                    status_code=409, detail="Konto o tym adresie już istnieje."
                ) from error
            return {
                "user": {
                    "id": user_id,
                    "email": email,
                    "display_name": display_name,
                    "role": role.name,
                }
            }

        @router.post("/login")
        def login(payload: LoginInput, request: Request, response: Response) -> dict[str, Any]:
            if not self._login_hash_slot.acquire(timeout=LOGIN_HASH_WAIT_SECONDS):
                raise HTTPException(
                    status_code=429,
                    detail="Serwer jest zajęty obsługą logowania. Spróbuj ponownie.",
                    headers={"Retry-After": str(LOGIN_HASH_WAIT_SECONDS)},
                )
            try:
                email = payload.email.strip().casefold()
                rate_keys = self._login_rate_keys(request, email)
                now = _now()
                with self.engine.connect() as connection:
                    blocked = self._login_blocked(connection, rate_keys, now)
                    user = (
                        connection.execute(select(USERS).where(USERS.c.email == email))
                        .mappings()
                        .first()
                    )
                if blocked:
                    raise HTTPException(status_code=429, detail="Logowanie czasowo zablokowane.")
                stored_hash = user["password_hash"] if user else _dummy_password_hash()
                valid = _verify_password(payload.password, stored_hash)
                if user is None or not user["active"] or not valid:
                    self._record_login_failure(rate_keys, now)
                    raise HTTPException(
                        status_code=401, detail="Nieprawidłowy adres e-mail lub hasło."
                    )
                if not any(item.name == user["role"] for item in self.blueprint.roles):
                    raise HTTPException(
                        status_code=403, detail="Rola użytkownika nie istnieje w aplikacji."
                    )
                with self.engine.begin() as connection:
                    connection.execute(
                        delete(LOGIN_LIMITS).where(LOGIN_LIMITS.c.key_sha256.in_(rate_keys))
                    )
                    self._new_session(connection, user["id"], request, response)
                    self._event(connection, "login_succeeded", user["id"], user["id"])
                return {
                    "user": {
                        "id": user["id"],
                        "email": user["email"],
                        "display_name": user["display_name"],
                        "role": user["role"],
                    }
                }
            finally:
                self._login_hash_slot.release()

        @router.post("/accept-invite", status_code=201)
        def accept_invite(
            payload: InviteAcceptInput, request: Request, response: Response
        ) -> dict[str, Any]:
            now = _now()
            token_hash = _digest(payload.token)
            with self.engine.connect() as connection:
                prechecked_invite = (
                    connection.execute(select(INVITES).where(INVITES.c.token_sha256 == token_hash))
                    .mappings()
                    .first()
                )
            if (
                prechecked_invite is None
                or prechecked_invite["used_at"] is not None
                or _aware(prechecked_invite["expires_at"]) <= now
            ):
                raise HTTPException(
                    status_code=400, detail="Zaproszenie jest nieprawidłowe lub wygasło."
                )
            password_hash = _password_hash(payload.password)
            try:
                with self.engine.begin() as connection:
                    invite = (
                        connection.execute(
                            select(INVITES).where(INVITES.c.token_sha256 == token_hash)
                        )
                        .mappings()
                        .first()
                    )
                    if (
                        invite is None
                        or invite["used_at"] is not None
                        or _aware(invite["expires_at"]) <= now
                    ):
                        raise HTTPException(
                            status_code=400, detail="Zaproszenie jest nieprawidłowe lub wygasło."
                        )
                    claimed = connection.execute(
                        update(INVITES)
                        .where(
                            INVITES.c.id == invite["id"],
                            INVITES.c.used_at.is_(None),
                            INVITES.c.expires_at > now,
                        )
                        .values(used_at=now)
                    ).rowcount
                    if claimed != 1:
                        raise HTTPException(
                            status_code=400, detail="Zaproszenie jest nieprawidłowe lub wygasło."
                        )
                    if connection.execute(
                        select(USERS.c.id).where(USERS.c.email == invite["email"])
                    ).first():
                        raise HTTPException(
                            status_code=409, detail="Konto o tym adresie już istnieje."
                        )
                    if not any(item.name == invite["role"] for item in self.blueprint.roles):
                        raise HTTPException(
                            status_code=409, detail="Rola zaproszenia nie istnieje w aplikacji."
                        )
                    user_id = str(uuid.uuid4())
                    connection.execute(
                        insert(USERS).values(
                            id=user_id,
                            email=invite["email"],
                            display_name=invite["display_name"],
                            role=invite["role"],
                            password_hash=password_hash,
                            active=True,
                            created_at=now,
                            updated_at=now,
                        )
                    )
                    self._event(connection, "invite_accepted", user_id, user_id)
                    self._new_session(connection, user_id, request, response)
            except HTTPException:
                raise
            except IntegrityError as error:
                raise HTTPException(
                    status_code=409, detail="Zaproszenie zostało już wykorzystane."
                ) from error
            return {
                "user": {
                    "id": user_id,
                    "email": invite["email"],
                    "display_name": invite["display_name"],
                    "role": invite["role"],
                }
            }

        @router.get("/me")
        def me(request: Request) -> dict[str, Any]:
            principal = self.principal_from_request(request)
            with self.engine.connect() as connection:
                user = self._user(connection, principal.user_id or "")
            return {
                "id": user["id"],
                "email": user["email"],
                "display_name": user["display_name"],
                "role": user["role"],
            }

        @router.post("/logout", status_code=204)
        def logout(request: Request, response: Response) -> Response:
            token = request.cookies.get(SESSION_COOKIE, "")
            if token:
                try:
                    self.principal_from_request(request)
                except HTTPException as error:
                    if error.status_code == 403:
                        raise
                with self.engine.begin() as connection:
                    row = connection.execute(
                        select(SESSIONS.c.id, SESSIONS.c.user_id).where(
                            SESSIONS.c.token_sha256 == _digest(token)
                        )
                    ).first()
                    if row and row[0]:
                        now = _now()
                        connection.execute(
                            update(SESSIONS).where(SESSIONS.c.id == row[0]).values(revoked_at=now)
                        )
                        self._event(connection, "logout", row[1], row[1])
            self._clear_cookies(response)
            return response

        @router.post("/rotate")
        def rotate(request: Request, response: Response) -> dict[str, Any]:
            principal, session_id, user = self._current_session(request)
            now = _now()
            with self.engine.begin() as connection:
                connection.execute(
                    update(SESSIONS).where(SESSIONS.c.id == session_id).values(revoked_at=now)
                )
                self._new_session(connection, user["id"], request, response)
                self._event(connection, "session_rotated", user["id"], session_id)
            return {
                "user": {
                    "id": user["id"],
                    "email": user["email"],
                    "display_name": user["display_name"],
                    "role": principal.role,
                }
            }

        @router.post("/password")
        def change_password(
            payload: PasswordChangeInput, request: Request, response: Response
        ) -> dict[str, str]:
            principal, session_id, user = self._current_session(request)
            if not _verify_password(payload.current_password, user["password_hash"]):
                raise HTTPException(status_code=401, detail="Nieprawidłowe obecne hasło.")
            new_hash = _password_hash(payload.new_password)
            now = _now()
            with self.engine.begin() as connection:
                connection.execute(
                    update(USERS)
                    .where(USERS.c.id == user["id"])
                    .values(password_hash=new_hash, updated_at=now)
                )
                connection.execute(
                    update(SESSIONS)
                    .where(SESSIONS.c.user_id == user["id"], SESSIONS.c.revoked_at.is_(None))
                    .values(revoked_at=now)
                )
                self._new_session(connection, user["id"], request, response)
                self._event(connection, "password_changed", user["id"], user["id"])
            return {"status": "changed"}

        @router.post("/password-reset")
        def complete_password_reset(
            payload: PasswordResetInput, request: Request, response: Response
        ) -> dict[str, Any]:
            now = _now()
            with self.engine.begin() as connection:
                reset = (
                    connection.execute(
                        select(PASSWORD_RESETS).where(
                            PASSWORD_RESETS.c.token_sha256 == _digest(payload.token)
                        )
                    )
                    .mappings()
                    .first()
                )
                if (
                    reset is None
                    or reset["used_at"] is not None
                    or _aware(reset["expires_at"]) <= now
                ):
                    raise HTTPException(
                        status_code=400, detail="Link resetowania jest nieprawidłowy lub wygasł."
                    )
                claimed = connection.execute(
                    update(PASSWORD_RESETS)
                    .where(
                        PASSWORD_RESETS.c.id == reset["id"],
                        PASSWORD_RESETS.c.used_at.is_(None),
                        PASSWORD_RESETS.c.expires_at > now,
                    )
                    .values(used_at=now)
                ).rowcount
                if claimed != 1:
                    raise HTTPException(
                        status_code=400, detail="Link resetowania jest nieprawidłowy lub wygasł."
                    )
                user = self._user(connection, reset["user_id"])
                if not user["active"]:
                    raise HTTPException(status_code=403, detail="Konto jest wyłączone.")
                connection.execute(
                    update(USERS)
                    .where(USERS.c.id == user["id"])
                    .values(password_hash=_password_hash(payload.password), updated_at=now)
                )
                connection.execute(
                    update(SESSIONS)
                    .where(SESSIONS.c.user_id == user["id"], SESSIONS.c.revoked_at.is_(None))
                    .values(revoked_at=now)
                )
                self._event(connection, "password_reset_completed", user["id"], user["id"])
            self._clear_cookies(response)
            return {
                "user": {
                    "id": user["id"],
                    "email": user["email"],
                    "display_name": user["display_name"],
                    "role": user["role"],
                }
            }

        @router.get("/sessions")
        def list_sessions(request: Request) -> list[dict[str, Any]]:
            principal, current_id, _ = self._current_session(request)
            with self.engine.connect() as connection:
                rows = (
                    connection.execute(
                        select(SESSIONS)
                        .where(SESSIONS.c.user_id == principal.user_id)
                        .order_by(SESSIONS.c.created_at.desc())
                    )
                    .mappings()
                    .all()
                )
            return [
                {
                    "id": row["id"],
                    "created_at": _aware(row["created_at"]).isoformat(),
                    "last_seen_at": _aware(row["last_seen_at"]).isoformat(),
                    "expires_at": _aware(row["expires_at"]).isoformat(),
                    "current": row["id"] == current_id,
                    "revoked": row["revoked_at"] is not None,
                }
                for row in rows
            ]

        @router.delete("/sessions/{session_id}", status_code=204)
        def revoke_session(session_id: str, request: Request) -> Response:
            principal, current_id, _ = self._current_session(request)
            if session_id == current_id:
                raise HTTPException(
                    status_code=409, detail="Użyj wylogowania, aby zamknąć bieżącą sesję."
                )
            with self.engine.begin() as connection:
                row = connection.execute(
                    select(SESSIONS.c.user_id).where(SESSIONS.c.id == session_id)
                ).first()
                if row is None:
                    raise HTTPException(status_code=404, detail="Nie znaleziono sesji.")
                role = next(
                    (item for item in self.blueprint.roles if item.name == principal.role), None
                )
                if row[0] != principal.user_id and (role is None or not role.admin):
                    raise HTTPException(status_code=404, detail="Nie znaleziono sesji.")
                connection.execute(
                    update(SESSIONS).where(SESSIONS.c.id == session_id).values(revoked_at=_now())
                )
                self._event(connection, "session_revoked", principal.user_id, session_id)
            return Response(status_code=204)

        @router.get("/users")
        def list_users(request: Request) -> list[dict[str, Any]]:
            self._require_admin(request)
            with self.engine.connect() as connection:
                rows = connection.execute(select(USERS).order_by(USERS.c.email)).mappings().all()
            return [
                {
                    "id": row["id"],
                    "email": row["email"],
                    "display_name": row["display_name"],
                    "role": row["role"],
                    "active": row["active"],
                    "created_at": _aware(row["created_at"]).isoformat(),
                }
                for row in rows
            ]

        @router.get("/users/{user_id}/permissions")
        def get_user_permissions(user_id: str, request: Request) -> dict[str, Any]:
            self._require_admin(request)
            with self.engine.connect() as connection:
                user = self._user(connection, user_id)
                role = next(
                    (item for item in self.blueprint.roles if item.name == user["role"]), None
                )
                if role is None:
                    raise HTTPException(status_code=409, detail="Rola użytkownika nie istnieje.")
                if role.admin:
                    raise HTTPException(
                        status_code=409,
                        detail="Konto administratora ma pełny dostęp i nie przyjmuje wyjątków.",
                    )
                overrides = connection.execute(
                    select(USER_PERMISSION_OVERRIDES)
                    .where(USER_PERMISSION_OVERRIDES.c.user_id == user_id)
                    .order_by(
                        USER_PERMISSION_OVERRIDES.c.resource_type,
                        USER_PERMISSION_OVERRIDES.c.resource_name,
                        USER_PERMISSION_OVERRIDES.c.action,
                    )
                ).mappings()
                return {
                    "user_id": user_id,
                    "role": user["role"],
                    "overrides": [self._serialize_permission_override(row) for row in overrides],
                }

        @router.put("/users/{user_id}/permissions")
        def replace_user_permissions(
            user_id: str, payload: UserPermissionOverridesInput, request: Request
        ) -> dict[str, Any]:
            actor, _ = self._require_admin(request)
            normalized: list[dict[str, str | None]] = []
            seen: set[tuple[str, str, str]] = set()
            entity_names = {entity.name for entity in self.blueprint.entities}
            page_ids = {page.id for page in self.blueprint.pages}
            for item in payload.overrides:
                key = (item.resource_type, item.resource_name, item.action)
                if key in seen:
                    raise HTTPException(status_code=422, detail="Reguła uprawnień jest powtórzona.")
                seen.add(key)
                if item.resource_type == "entity":
                    if item.resource_name not in entity_names or item.action == "access":
                        raise HTTPException(
                            status_code=422, detail="Nieprawidłowa encja lub akcja."
                        )
                    if item.effect == "allow" and item.scope is None:
                        raise HTTPException(
                            status_code=422,
                            detail="Reguła zezwalająca dla encji wymaga zakresu own albo all.",
                        )
                    if item.effect == "deny" and item.scope is not None:
                        raise HTTPException(
                            status_code=422,
                            detail="Reguła blokująca nie może zawierać zakresu danych.",
                        )
                elif (
                    item.resource_name not in page_ids
                    or item.action != "access"
                    or item.scope is not None
                ):
                    raise HTTPException(
                        status_code=422, detail="Nieprawidłowa reguła dostępu do strony."
                    )
                normalized.append(item.model_dump())
            normalized.sort(
                key=lambda item: (
                    item["resource_type"],
                    item["resource_name"],
                    item["action"],
                )
            )

            now = _now()
            with self.engine.begin() as connection:
                user = (
                    connection.execute(
                        select(USERS).where(USERS.c.id == user_id).with_for_update()
                    )
                    .mappings()
                    .first()
                )
                if user is None:
                    raise HTTPException(status_code=404, detail="Nie znaleziono użytkownika.")
                role = next(
                    (item for item in self.blueprint.roles if item.name == user["role"]), None
                )
                if role is None:
                    raise HTTPException(status_code=409, detail="Rola użytkownika nie istnieje.")
                if role.admin:
                    raise HTTPException(
                        status_code=409,
                        detail="Konto administratora ma pełny dostęp i nie przyjmuje wyjątków.",
                    )
                current_rows = connection.execute(
                    select(USER_PERMISSION_OVERRIDES)
                    .where(USER_PERMISSION_OVERRIDES.c.user_id == user_id)
                    .order_by(
                        USER_PERMISSION_OVERRIDES.c.resource_type,
                        USER_PERMISSION_OVERRIDES.c.resource_name,
                        USER_PERMISSION_OVERRIDES.c.action,
                    )
                ).mappings()
                before = [self._serialize_permission_override(row) for row in current_rows]
                if before == normalized:
                    return {
                        "user_id": user_id,
                        "role": user["role"],
                        "overrides": before,
                        "changed": False,
                    }

                connection.execute(
                    delete(USER_PERMISSION_OVERRIDES).where(
                        USER_PERMISSION_OVERRIDES.c.user_id == user_id
                    )
                )
                if normalized:
                    connection.execute(
                        insert(USER_PERMISSION_OVERRIDES),
                        [{"user_id": user_id, **item} for item in normalized],
                    )
                revoked = connection.execute(
                    update(SESSIONS)
                    .where(SESSIONS.c.user_id == user_id, SESSIONS.c.revoked_at.is_(None))
                    .values(revoked_at=now)
                ).rowcount or 0
                self._event(
                    connection,
                    "user_permissions_updated",
                    actor.user_id,
                    user_id,
                    {"before": before, "after": normalized, "sessions_revoked": revoked},
                )
            return {
                "user_id": user_id,
                "role": user["role"],
                "overrides": normalized,
                "changed": True,
                "sessions_revoked": revoked,
            }

        @router.post("/invites", status_code=201)
        def create_invite(payload: InviteInput, request: Request) -> dict[str, Any]:
            actor, _ = self._require_admin(request)
            email = payload.email.strip().casefold()
            display_name = payload.display_name.strip()
            if not display_name:
                raise HTTPException(status_code=422, detail="Nazwa użytkownika nie może być pusta.")
            if not any(item.name == payload.role for item in self.blueprint.roles):
                raise HTTPException(status_code=422, detail="Rola nie istnieje w Blueprincie.")
            raw_token = secrets.token_urlsafe(32)
            now = _now()
            invite_id = str(uuid.uuid4())
            try:
                with self.engine.begin() as connection:
                    if connection.execute(select(USERS.c.id).where(USERS.c.email == email)).first():
                        raise HTTPException(
                            status_code=409, detail="Konto o tym adresie już istnieje."
                        )
                    connection.execute(
                        update(INVITES)
                        .where(INVITES.c.email == email, INVITES.c.used_at.is_(None))
                        .values(used_at=now)
                    )
                    connection.execute(
                        insert(INVITES).values(
                            id=invite_id,
                            token_sha256=_digest(raw_token),
                            email=email,
                            display_name=display_name,
                            role=payload.role,
                            created_by=actor.user_id,
                            created_at=now,
                            expires_at=now + INVITE_LIFETIME,
                        )
                    )
                    self._event(
                        connection,
                        "invite_created",
                        actor.user_id,
                        invite_id,
                        {"role": payload.role},
                    )
            except HTTPException:
                raise
            except IntegrityError as error:
                raise HTTPException(
                    status_code=409, detail="Konto o tym adresie już istnieje."
                ) from error
            return {
                "id": invite_id,
                "email": email,
                "role": payload.role,
                "expires_at": (now + INVITE_LIFETIME).isoformat(),
                "token": raw_token,
            }

        @router.patch("/users/{user_id}")
        def update_user(user_id: str, payload: UserUpdateInput, request: Request) -> dict[str, Any]:
            actor, _ = self._require_admin(request)
            with self.engine.begin() as connection:
                user = self._user(connection, user_id)
                role_name = payload.role if payload.role is not None else user["role"]
                active = payload.active if payload.active is not None else user["active"]
                new_role = next(
                    (item for item in self.blueprint.roles if item.name == role_name), None
                )
                if new_role is None:
                    raise HTTPException(status_code=422, detail="Rola nie istnieje w Blueprincie.")
                old_role = next(
                    (item for item in self.blueprint.roles if item.name == user["role"]), None
                )
                if (
                    user["active"]
                    and old_role
                    and old_role.admin
                    and (not active or not new_role.admin)
                ):
                    admin_roles = tuple(role.name for role in self.blueprint.roles if role.admin)
                    admins = connection.execute(
                        select(USERS.c.id, USERS.c.role)
                        .where(USERS.c.active.is_(True), USERS.c.role.in_(admin_roles))
                        .order_by(USERS.c.id)
                        .with_for_update()
                    ).all()
                    active_admins = len(admins)
                    if active_admins <= 1:
                        raise HTTPException(
                            status_code=409,
                            detail="Nie można wyłączyć ani zdegradować ostatniego administratora.",
                        )
                now = _now()
                connection.execute(
                    update(USERS)
                    .where(USERS.c.id == user_id)
                    .values(role=role_name, active=active, updated_at=now)
                )
                cleared_overrides: list[dict[str, str | None]] = []
                if role_name != user["role"]:
                    rows = connection.execute(
                        select(USER_PERMISSION_OVERRIDES)
                        .where(USER_PERMISSION_OVERRIDES.c.user_id == user_id)
                        .order_by(
                            USER_PERMISSION_OVERRIDES.c.resource_type,
                            USER_PERMISSION_OVERRIDES.c.resource_name,
                            USER_PERMISSION_OVERRIDES.c.action,
                        )
                    ).mappings()
                    cleared_overrides = [
                        self._serialize_permission_override(row) for row in rows
                    ]
                    connection.execute(
                        delete(USER_PERMISSION_OVERRIDES).where(
                            USER_PERMISSION_OVERRIDES.c.user_id == user_id
                        )
                    )
                sessions_revoked = 0
                if role_name != user["role"] or not active:
                    sessions_revoked = connection.execute(
                        update(SESSIONS)
                        .where(SESSIONS.c.user_id == user_id, SESSIONS.c.revoked_at.is_(None))
                        .values(revoked_at=now)
                    ).rowcount or 0
                self._event(
                    connection,
                    "user_updated",
                    actor.user_id,
                    user_id,
                    {
                        "role_before": user["role"],
                        "role_after": role_name,
                        "active_before": user["active"],
                        "active_after": active,
                        "sessions_revoked": sessions_revoked,
                        "permission_overrides_cleared": cleared_overrides,
                    },
                )
            return {
                "id": user_id,
                "email": user["email"],
                "display_name": user["display_name"],
                "role": role_name,
                "active": active,
            }

        @router.post("/users/{user_id}/password-reset", status_code=201)
        def create_password_reset(user_id: str, request: Request) -> dict[str, Any]:
            actor, _ = self._require_admin(request)
            raw_token = secrets.token_urlsafe(32)
            now = _now()
            with self.engine.begin() as connection:
                user = self._user(connection, user_id)
                if not user["active"]:
                    raise HTTPException(
                        status_code=409, detail="Nie można resetować hasła wyłączonego konta."
                    )
                connection.execute(
                    update(PASSWORD_RESETS)
                    .where(
                        PASSWORD_RESETS.c.user_id == user_id, PASSWORD_RESETS.c.used_at.is_(None)
                    )
                    .values(used_at=now)
                )
                connection.execute(
                    insert(PASSWORD_RESETS).values(
                        id=str(uuid.uuid4()),
                        token_sha256=_digest(raw_token),
                        user_id=user_id,
                        created_at=now,
                        expires_at=now + RESET_LIFETIME,
                    )
                )
                self._event(connection, "password_reset_issued", actor.user_id, user_id)
            return {
                "user_id": user_id,
                "expires_at": (now + RESET_LIFETIME).isoformat(),
                "token": raw_token,
            }

        @router.post("/legacy/password-reset", status_code=201)
        def recover_password_with_legacy_admin(
            payload: LegacyPasswordResetInput, request: Request
        ) -> dict[str, Any]:
            authorization = request.headers.get("Authorization", "")
            scheme, _, token = authorization.partition(" ")
            principal = (
                self.authenticate_legacy_token(token) if scheme.lower() == "bearer" else None
            )
            role = next(
                (
                    item
                    for item in self.blueprint.roles
                    if principal and item.name == principal.role
                ),
                None,
            )
            if role is None or not role.admin:
                raise HTTPException(
                    status_code=401, detail="Wymagany jest aktywny token administratora."
                )
            email = payload.email.strip().casefold()
            raw_token = secrets.token_urlsafe(32)
            now = _now()
            with self.engine.begin() as connection:
                user = (
                    connection.execute(select(USERS).where(USERS.c.email == email))
                    .mappings()
                    .first()
                )
                if user is None:
                    raise HTTPException(status_code=404, detail="Nie znaleziono użytkownika.")
                if not user["active"]:
                    raise HTTPException(
                        status_code=409, detail="Nie można resetować hasła wyłączonego konta."
                    )
                connection.execute(
                    update(PASSWORD_RESETS)
                    .where(
                        PASSWORD_RESETS.c.user_id == user["id"],
                        PASSWORD_RESETS.c.used_at.is_(None),
                    )
                    .values(used_at=now)
                )
                connection.execute(
                    insert(PASSWORD_RESETS).values(
                        id=str(uuid.uuid4()),
                        token_sha256=_digest(raw_token),
                        user_id=user["id"],
                        created_at=now,
                        expires_at=now + RESET_LIFETIME,
                    )
                )
                self._event(
                    connection,
                    "password_reset_issued_legacy",
                    None,
                    user["id"],
                    {"credential_role": role.name},
                )
            return {
                "user_id": user["id"],
                "expires_at": (now + RESET_LIFETIME).isoformat(),
                "token": raw_token,
            }

        @router.get("/legacy-tokens")
        def list_legacy_tokens(request: Request) -> list[dict[str, Any]]:
            self._require_admin(request)
            with self.engine.connect() as connection:
                rows = (
                    connection.execute(select(LEGACY_TOKENS).order_by(LEGACY_TOKENS.c.created_at))
                    .mappings()
                    .all()
                )
            return [
                {
                    "id": row["id"],
                    "role": row["role"],
                    "created_at": _aware(row["created_at"]).isoformat(),
                    "expires_at": _aware(row["expires_at"]).isoformat()
                    if row["expires_at"]
                    else None,
                    "revoked": row["revoked_at"] is not None,
                }
                for row in rows
            ]

        @router.delete("/legacy-tokens/{token_id}", status_code=204)
        def revoke_legacy_token(token_id: str, request: Request) -> Response:
            actor, _ = self._require_admin(request)
            with self.engine.begin() as connection:
                changed = connection.execute(
                    update(LEGACY_TOKENS)
                    .where(LEGACY_TOKENS.c.id == token_id, LEGACY_TOKENS.c.revoked_at.is_(None))
                    .values(revoked_at=_now())
                ).rowcount
                if not changed:
                    raise HTTPException(status_code=404, detail="Nie znaleziono aktywnego tokenu.")
                self._event(connection, "legacy_token_revoked", actor.user_id, token_id)
            return Response(status_code=204)

        @router.post("/legacy-tokens/{token_id}/rotate", status_code=201)
        def rotate_legacy_token(token_id: str, request: Request) -> dict[str, Any]:
            actor, _ = self._require_admin(request)
            now = _now()
            raw_token = secrets.token_urlsafe(32)
            new_token_id = str(uuid.uuid4())
            expires_at = now + LEGACY_TOKEN_MIGRATION_LIFETIME
            with self.engine.begin() as connection:
                previous = (
                    connection.execute(
                        select(LEGACY_TOKENS)
                        .where(LEGACY_TOKENS.c.id == token_id)
                        .with_for_update()
                    )
                    .mappings()
                    .first()
                )
                if previous is None or previous["revoked_at"] is not None:
                    raise HTTPException(status_code=404, detail="Nie znaleziono aktywnego tokenu.")
                revoked = connection.execute(
                    update(LEGACY_TOKENS)
                    .where(
                        LEGACY_TOKENS.c.id == token_id,
                        LEGACY_TOKENS.c.revoked_at.is_(None),
                    )
                    .values(revoked_at=now)
                ).rowcount
                if revoked != 1:
                    raise HTTPException(status_code=409, detail="Token został już zmieniony.")
                connection.execute(
                    insert(LEGACY_TOKENS).values(
                        id=new_token_id,
                        token_sha256=_digest(raw_token),
                        role=previous["role"],
                        user_id=previous["user_id"],
                        created_at=now,
                        expires_at=expires_at,
                    )
                )
                self._event(
                    connection,
                    "legacy_token_rotated",
                    actor.user_id,
                    token_id,
                    {"replacement_token_id": new_token_id, "role": previous["role"]},
                )
            return {
                "id": new_token_id,
                "role": previous["role"],
                "created_at": now.isoformat(),
                "expires_at": expires_at.isoformat(),
                "token": raw_token,
            }

        @router.get("/security-events")
        def list_security_events(request: Request, limit: int = 100) -> list[dict[str, Any]]:
            self._require_admin(request)
            if not 1 <= limit <= 200:
                raise HTTPException(status_code=422, detail="Limit musi wynosić od 1 do 200.")
            with self.engine.connect() as connection:
                rows = (
                    connection.execute(
                        select(SECURITY_EVENTS).order_by(SECURITY_EVENTS.c.id.desc()).limit(limit)
                    )
                    .mappings()
                    .all()
                )
            return [
                {
                    "id": row["id"],
                    "actor_user_id": row["actor_user_id"],
                    "event": row["event"],
                    "target_id": row["target_id"],
                    "occurred_at": _aware(row["occurred_at"]).isoformat(),
                    "details": row["details"],
                }
                for row in rows
            ]

        @router.get("/record-audit")
        def list_record_audit(
            request: Request,
            limit: int = 50,
            offset: int = 0,
            actor_user_id: str | None = None,
            entity_name: str | None = None,
            event: str | None = None,
        ) -> dict[str, Any]:
            self._require_admin(request)
            if not 1 <= limit <= 100 or not 0 <= offset <= 5000:
                raise HTTPException(
                    status_code=422,
                    detail="Zakres historii audytu musi wynosić limit 1–100 i offset 0–5000.",
                )
            if actor_user_id is not None and len(actor_user_id) > 255:
                raise HTTPException(
                    status_code=422, detail="Identyfikator użytkownika jest za długi."
                )
            if entity_name is not None and len(entity_name) > 63:
                raise HTTPException(status_code=422, detail="Nazwa encji jest za długa.")
            if event is not None and event not in {"created", "updated", "deleted"}:
                raise HTTPException(status_code=422, detail="Nieznany typ zdarzenia audytu.")

            conditions = []
            if actor_user_id is not None:
                conditions.append(RECORD_AUDIT_TABLE.c.actor_user_id == actor_user_id)
            if entity_name is not None:
                conditions.append(RECORD_AUDIT_TABLE.c.entity_name == entity_name)
            if event is not None:
                conditions.append(RECORD_AUDIT_TABLE.c.event == event)
            query = (
                select(
                    RECORD_AUDIT_TABLE.c.id,
                    RECORD_AUDIT_TABLE.c.entity_name,
                    RECORD_AUDIT_TABLE.c.record_id,
                    RECORD_AUDIT_TABLE.c.event,
                    RECORD_AUDIT_TABLE.c.actor_user_id,
                    RECORD_AUDIT_TABLE.c.actor_role,
                    RECORD_AUDIT_TABLE.c.occurred_at,
                    RECORD_AUDIT_TABLE.c.changed_fields,
                    RECORD_AUDIT_TABLE.c.snapshot_complete,
                    USERS.c.display_name.label("actor_display_name"),
                    USERS.c.email.label("actor_email"),
                )
                .select_from(
                    RECORD_AUDIT_TABLE.outerjoin(
                        USERS, USERS.c.id == RECORD_AUDIT_TABLE.c.actor_user_id
                    )
                )
                .where(*conditions)
                .order_by(RECORD_AUDIT_TABLE.c.occurred_at.desc(), RECORD_AUDIT_TABLE.c.id.desc())
                .limit(limit + 1)
                .offset(offset)
            )
            with self.engine.connect() as connection:
                rows = connection.execute(query).mappings().all()
            has_more = len(rows) > limit
            return {
                "events": [
                    {
                        "id": row["id"],
                        "entity_name": row["entity_name"],
                        "record_id": row["record_id"],
                        "event": row["event"],
                        "actor_user_id": row["actor_user_id"],
                        "actor_display_name": row["actor_display_name"],
                        "actor_email": row["actor_email"],
                        "actor_role": row["actor_role"],
                        "occurred_at": _aware(row["occurred_at"]).isoformat(),
                        "changed_fields": row["changed_fields"],
                        "snapshot_complete": row["snapshot_complete"],
                    }
                    for row in rows[:limit]
                ],
                "has_more": has_more,
            }

        return router

    def _current_session(self, request: Request) -> tuple[RuntimePrincipal, str, dict[str, Any]]:
        token = request.cookies.get(SESSION_COOKIE)
        if not token:
            raise HTTPException(status_code=401, detail="Wymagana sesja użytkownika.")
        principal = self.principal_from_request(request)
        with self.engine.connect() as connection:
            session = connection.execute(
                select(SESSIONS.c.id).where(SESSIONS.c.token_sha256 == _digest(token))
            ).first()
            user = self._user(connection, principal.user_id or "")
        if session is None:
            raise HTTPException(status_code=401, detail="Wymagana sesja użytkownika.")
        return principal, session[0], user
