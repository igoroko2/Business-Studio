"""Production e-mail delivery over SMTP for deployed Runtime workflows (Stage 10.6).

Trust boundaries:

* The SMTP server is server-owned: the installation operator allowlists exactly one
  ``smtps://host[:port]`` (implicit TLS) or ``smtp+starttls://host[:port]`` endpoint per
  pinned integration version. Blueprints, Builder users and connections cannot name a
  host. Cleartext SMTP is refused; the server certificate is always verified.
* The sender address and optional SMTP login are connection credentials kept by the
  Connection Manager and delivered to the Runtime in its private secrets file. They are
  never part of the Blueprint, the workflow history, error messages or logs.
* Live Preview and automated tests never use this module to send mail: test Runtimes
  get the network-free sink from ``runtime.email_integrations`` instead, and tests in
  this repository talk only to a local in-process SMTP sink.

Delivery is at-most-once from the workflow's point of view: SMTP has no idempotency
key, so ``workflow_retry_safe`` is false and a failure after the message data was sent
is reported as an unknown outcome (see ENG-04). Failures that certainly sent nothing
(connect, TLS, login, sender/recipient refused, data refused) are flagged
``workflow_effect_not_performed`` so the normal retry policy still applies.
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import math
import re
import smtplib
import ssl
import threading
import time
from collections import deque
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from email.message import EmailMessage
from email.policy import SMTP as SMTP_POLICY
from email.utils import format_datetime
from typing import Literal
from urllib.parse import urlsplit

from core.integrations import INTEGRATION_ID, IntegrationAction, IntegrationManifest
from core.module_registry import SEMVER
from runtime.email_integrations import (
    _MAILBOX,
    MAX_EMAIL_RECIPIENT_LENGTH,
    EmailIntegrationError,
    _validate_text_payload,
)
from runtime.permissions import RuntimePrincipal

SMTP_FROM_FIELD = "from_address"
SMTP_USERNAME_FIELD = "username"
SMTP_PASSWORD_FIELD = "password"
MAX_SMTP_CREDENTIAL_LENGTH = 1024
MAX_SMTP_SERVERS = 256
SmtpSecurity = Literal["tls", "starttls"]


class SmtpIntegrationError(EmailIntegrationError):
    """Safe-to-report SMTP failure: never contains credentials, recipients or content."""


class SmtpTransientError(SmtpIntegrationError, ConnectionError):
    """A transport failure that certainly happened before the message was handed over.

    Being a ``ConnectionError`` makes the durable workflow queue retry the job with
    backoff (as for ``RestConnectionError``). Always flagged not performed.
    """


def _not_performed(error: SmtpIntegrationError) -> SmtpIntegrationError:
    error.workflow_effect_not_performed = True  # type: ignore[attr-defined]
    return error


def _refusal(message: str, code: int) -> SmtpIntegrationError:
    """An explicit SMTP refusal; 4xx replies are temporary and may be retried."""
    if 400 <= code < 500:
        return SmtpTransientError(message)
    return SmtpIntegrationError(message)


def _is_ascii(value: str) -> bool:
    try:
        value.encode("ascii")
    except UnicodeEncodeError:
        return False
    return True


@dataclass(frozen=True)
class SmtpServer:
    host: str
    port: int
    security: SmtpSecurity

    @property
    def rendered(self) -> str:
        scheme = "smtps" if self.security == "tls" else "smtp+starttls"
        host = f"[{self.host}]" if ":" in self.host else self.host
        return f"{scheme}://{host}:{self.port}"


def parse_smtp_server(value: object) -> SmtpServer:
    """Accept one exact TLS-protected SMTP endpoint without credentials or path."""
    if not isinstance(value, str) or not value or any(char.isspace() for char in value):
        raise ValueError("Niepoprawny adres serwera SMTP.")
    parsed = urlsplit(value)
    security: SmtpSecurity
    if parsed.scheme == "smtps":
        security, default_port = "tls", 465
    elif parsed.scheme == "smtp+starttls":
        security, default_port = "starttls", 587
    else:
        raise ValueError("Serwer SMTP musi używać smtps:// albo smtp+starttls://.")
    try:
        port = parsed.port or default_port
    except ValueError as error:
        raise ValueError("Niepoprawny port serwera SMTP.") from error
    host = parsed.hostname
    if (
        not host
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
        or "*" in host
        or not 1 <= port <= 65535
    ):
        raise ValueError("Adres serwera SMTP może zawierać wyłącznie host i port.")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        if len(host) > 253 or not re.fullmatch(
            r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)*[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?",
            host,
        ):
            raise ValueError("Niepoprawna nazwa hosta serwera SMTP.") from None
    return SmtpServer(host=host, port=port, security=security)


class SmtpServerAllowlist:
    """Server-owned SMTP endpoints indexed by pinned ``integration@version``."""

    def __init__(self, servers: Mapping[str, str] | None = None) -> None:
        values = servers or {}
        if len(values) > MAX_SMTP_SERVERS:
            raise ValueError("Allowlista SMTP może zawierać maksymalnie 256 serwerów.")
        integration_pattern = INTEGRATION_ID.removeprefix("^").removesuffix("$")
        version_pattern = SEMVER.removeprefix("^").removesuffix("$")
        self._servers: dict[str, SmtpServer] = {}
        for key, value in values.items():
            if not isinstance(key, str) or not re.fullmatch(
                rf"{integration_pattern}@{version_pattern}", key
            ):
                raise ValueError("Niepoprawny klucz wersji w allowliście SMTP.")
            self._servers[key] = parse_smtp_server(value)

    @classmethod
    def from_environment(cls, value: str | None) -> SmtpServerAllowlist:
        if value is None or value == "":
            return cls()
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError as error:
            raise ValueError(
                "BUSINESS_STUDIO_SMTP_SERVER_ALLOWLIST musi być poprawnym JSON."
            ) from error
        if not isinstance(parsed, dict) or any(
            not isinstance(key, str) or not isinstance(item, str)
            for key, item in parsed.items()
        ):
            raise ValueError("Allowlista SMTP musi być mapą wersji integracji na adresy.")
        return cls(parsed)

    def get(self, integration_id: str, version: str) -> SmtpServer | None:
        return self._servers.get(f"{integration_id}@{version}")


def validate_smtp_credentials(credentials: Mapping[str, str]) -> None:
    """Fail closed on a connection that cannot produce a well-formed message."""
    unknown = set(credentials) - {SMTP_FROM_FIELD, SMTP_USERNAME_FIELD, SMTP_PASSWORD_FIELD}
    sender = credentials.get(SMTP_FROM_FIELD)
    username = credentials.get(SMTP_USERNAME_FIELD, "")
    password = credentials.get(SMTP_PASSWORD_FIELD, "")
    if (
        unknown
        or not isinstance(sender, str)
        or len(sender) > MAX_EMAIL_RECIPIENT_LENGTH
        or not _MAILBOX.fullmatch(sender)
        or not isinstance(username, str)
        or not isinstance(password, str)
        or len(username) > MAX_SMTP_CREDENTIAL_LENGTH
        or len(password) > MAX_SMTP_CREDENTIAL_LENGTH
        or bool(username) != bool(password)
        or any(ord(char) < 32 or ord(char) == 127 for char in username + password)
    ):
        raise SmtpIntegrationError("Połączenie SMTP ma niepoprawną konfigurację.")
    # smtplib encodes AUTH PLAIN/LOGIN as ASCII; refuse other characters up front with
    # a message that names the field, never its value.
    if not _is_ascii(username) or not _is_ascii(password):
        raise SmtpIntegrationError(
            "Login i hasło połączenia SMTP mogą zawierać wyłącznie znaki ASCII."
        )


class _SendLimiter:
    def __init__(self, per_minute: int) -> None:
        self._limit = per_minute
        self._lock = threading.Lock()
        self._times: deque[float] = deque()

    def acquire(self) -> None:
        now = time.monotonic()
        with self._lock:
            while self._times and now - self._times[0] >= 60:
                self._times.popleft()
            if len(self._times) >= self._limit:
                raise _not_performed(SmtpIntegrationError("Osiągnięto limit wysyłki e-mail."))
            self._times.append(now)


def _message_id(idempotency_key: str | None, sender: str) -> str:
    """Stable per workflow step, so a duplicate after an operator retry is detectable."""
    seed = idempotency_key if idempotency_key is not None else f"adhoc:{time.time_ns()}"
    digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()[:40]
    return f"<bs-{digest}@{sender.rsplit('@', 1)[1]}>"


class SmtpEmailSender:
    """Workflow provider that submits one plain-text message to an allowlisted server."""

    # SMTP has no request deduplication: never repeat a call whose outcome is unknown.
    workflow_retry_safe = False

    def __init__(
        self,
        manifest: IntegrationManifest,
        action: IntegrationAction,
        server: SmtpServer,
        credentials: Callable[[str], Mapping[str, str]],
        *,
        ssl_context_factory: Callable[[], ssl.SSLContext] = ssl.create_default_context,
        smtp_factory: Callable[..., smtplib.SMTP] = smtplib.SMTP,
        smtp_ssl_factory: Callable[..., smtplib.SMTP_SSL] = smtplib.SMTP_SSL,
        limiter: _SendLimiter | None = None,
    ) -> None:
        if manifest.type != "email" or action.email is None or action.preview_only:
            raise ValueError("Nadawca SMTP wymaga produkcyjnej akcji email.")
        self.manifest = manifest
        self.action = action
        self.server = server
        self.credential_resolver = credentials
        self.ssl_context_factory = ssl_context_factory
        self.smtp_factory = smtp_factory
        self.smtp_ssl_factory = smtp_ssl_factory
        self.limiter = limiter or _SendLimiter(manifest.limits.requests_per_minute)

    def __call__(
        self,
        payload: dict[str, object],
        _principal: RuntimePrincipal,
        *,
        idempotency_key: str | None = None,
        timeout_seconds: float | None = None,
    ) -> dict[str, object]:
        definition = self.action.email
        assert definition is not None
        try:
            connection_name = payload.get("_connection_name")
            if not isinstance(connection_name, str) or not connection_name:
                raise SmtpIntegrationError("Wybierz połączenie email.")
            allowed_inputs = {
                definition.recipient_field,
                definition.subject_field,
                definition.text_body_field,
                "_connection_name",
            }
            if set(payload) - allowed_inputs:
                raise SmtpIntegrationError("Akcja email zawiera nieznane pola wejściowe.")
            _validate_text_payload(payload, definition)
            if timeout_seconds is not None and (
                isinstance(timeout_seconds, bool)
                or not isinstance(timeout_seconds, int | float)
                or not math.isfinite(timeout_seconds)
                or timeout_seconds <= 0
            ):
                raise SmtpIntegrationError("Limit czasu wysyłki email jest niepoprawny.")
            try:
                credentials = self.credential_resolver(connection_name)
            except SmtpIntegrationError:
                raise
            except Exception as error:
                raise SmtpIntegrationError("Nie znaleziono połączenia email.") from error
            validate_smtp_credentials(credentials)
        except EmailIntegrationError as error:
            if not isinstance(error, SmtpIntegrationError):
                error = SmtpIntegrationError(str(error))
            raise _not_performed(error) from None
        self.limiter.acquire()

        sender = credentials[SMTP_FROM_FIELD]
        recipient = str(payload[definition.recipient_field])
        message = EmailMessage()
        message["From"] = sender
        message["To"] = recipient
        message["Subject"] = str(payload[definition.subject_field])
        message["Date"] = format_datetime(datetime.now(UTC))
        message_id = _message_id(idempotency_key, sender)
        message["Message-ID"] = message_id
        message.set_content(
            str(payload[definition.text_body_field]), charset="utf-8", cte="quoted-printable"
        )

        timeout = float(self.manifest.limits.timeout_seconds)
        if timeout_seconds is not None:
            timeout = min(timeout, float(timeout_seconds))
        self._deliver(message, sender, recipient, credentials, timeout)
        return {
            definition.accepted_output: True,
            definition.message_id_output: message_id,
            definition.delivery_mode_output: "smtp",
        }

    def _deliver(
        self,
        message: EmailMessage,
        sender: str,
        recipient: str,
        credentials: Mapping[str, str],
        timeout: float,
    ) -> None:
        data_started = False
        client: smtplib.SMTP | None = None
        # One absolute deadline for the whole exchange: each command gets only the
        # remaining budget, and DATA is never started once the budget is spent.
        deadline = time.monotonic() + timeout

        def remaining() -> float:
            left = deadline - time.monotonic()
            if left <= 0:
                raise TimeoutError("SMTP deadline exceeded")
            return left

        def budget() -> None:
            left = remaining()
            sock = getattr(client, "sock", None)
            if sock is not None:
                sock.settimeout(left)

        try:
            context = self.ssl_context_factory()
            context.check_hostname = True
            context.verify_mode = ssl.CERT_REQUIRED
            if self.server.security == "tls":
                client = self.smtp_ssl_factory(
                    self.server.host, self.server.port, timeout=remaining(), context=context
                )
            else:
                client = self.smtp_factory(
                    self.server.host, self.server.port, timeout=remaining()
                )
                budget()
                client.ehlo()
                if not client.has_extn("starttls"):
                    raise SmtpIntegrationError("Serwer SMTP nie oferuje STARTTLS.")
                budget()
                client.starttls(context=context)
            budget()
            client.ehlo()
            username = credentials.get(SMTP_USERNAME_FIELD, "")
            if username:
                budget()
                client.login(username, credentials[SMTP_PASSWORD_FIELD])
            budget()
            code, _reply = client.mail(sender)
            if code != 250:
                raise _refusal(f"Serwer SMTP odrzucił nadawcę (kod {code}).", code)
            budget()
            code, _reply = client.rcpt(recipient)
            if code not in {250, 251}:
                raise _refusal(f"Serwer SMTP odrzucił odbiorcę (kod {code}).", code)
            budget()
            # From here on the server may accept the message even if we never see the
            # final reply, so a failure is an unknown outcome, not a definite one.
            data_started = True
            code, _reply = client.data(message.as_bytes(policy=SMTP_POLICY))
            if code != 250:
                data_started = False  # explicit refusal of the message
                raise _refusal(f"Serwer SMTP odrzucił wiadomość (kod {code}).", code)
        except SmtpIntegrationError as error:
            if not data_started:
                _not_performed(error)
            raise
        except smtplib.SMTPDataError as error:
            failure = SmtpIntegrationError(
                f"Serwer SMTP odrzucił wiadomość (kod {error.smtp_code})."
            )
            raise _not_performed(failure) from None
        except smtplib.SMTPAuthenticationError:
            raise _not_performed(
                SmtpIntegrationError("Serwer SMTP odrzucił logowanie.")
            ) from None
        except UnicodeEncodeError:
            # Defensive: credentials are validated as ASCII, but never let this surface
            # as an unknown outcome; it happens before MAIL/DATA.
            raise _not_performed(
                SmtpIntegrationError("Login lub hasło SMTP zawiera nieobsługiwane znaki.")
            ) from None
        except (TimeoutError, smtplib.SMTPException, ssl.SSLError, OSError) as error:
            name = type(error).__name__
            if not data_started:
                # Nothing was handed over yet: a definite, transient failure that the
                # queue may retry with backoff.
                raise _not_performed(
                    SmtpTransientError(f"Wysyłka SMTP nie powiodła się ({name}).")
                ) from None
            raise SmtpIntegrationError(f"Wysyłka SMTP nie powiodła się ({name}).") from None
        finally:
            if client is not None:
                try:
                    client.quit()
                except (smtplib.SMTPException, OSError):
                    client.close()


def create_smtp_email_actions(
    manifests: Iterable[IntegrationManifest],
    servers: SmtpServerAllowlist,
    credentials_by_connection: Mapping[str, Mapping[str, str]],
) -> dict[str, SmtpEmailSender]:
    """Build production senders for allowlisted, non-preview e-mail actions."""
    result: dict[str, SmtpEmailSender] = {}
    for manifest in manifests:
        if manifest.type != "email":
            continue
        server = servers.get(manifest.id, manifest.version)
        if server is None:
            continue
        limiter = _SendLimiter(manifest.limits.requests_per_minute)
        for action in manifest.actions:
            if action.email is None or action.preview_only:
                continue

            def resolve(name: str, *, selected=manifest, available=credentials_by_connection):
                values = available.get(f"{selected.id}@{selected.version}:{name}")
                if values is None:
                    raise SmtpIntegrationError("Nie znaleziono skonfigurowanego połączenia email.")
                return values

            result[f"{manifest.id}@{manifest.version}:{action.id}"] = SmtpEmailSender(
                manifest, action, server, resolve, limiter=limiter
            )
    return result
