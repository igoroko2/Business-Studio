"""Stage 10.6: production SMTP provider, tested only against a local in-process sink.

No test sends a real message: the sink listens on 127.0.0.1, every outgoing socket
connection to a non-loopback address fails the test, and the TLS certificate is a
throwaway self-signed one trusted only by the client context built here.
"""

from __future__ import annotations

import base64
import datetime as dt
import ipaddress
import json
import socket
import socketserver
import ssl
import threading
import time
from collections.abc import Iterator
from email import message_from_bytes, policy
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from core.blueprint import Blueprint, BlueprintMeta, Role, Workflow, WorkflowTrigger
from core.integrations import IntegrationManifest, IntegrationRegistry
from runtime.permissions import RuntimePrincipal
from runtime.rest_config import load_rest_integration_actions
from runtime.schema import apply_schema
from runtime.smtp_integrations import (
    SmtpEmailSender,
    SmtpIntegrationError,
    SmtpServer,
    SmtpServerAllowlist,
    SmtpTransientError,
    parse_smtp_server,
    validate_smtp_credentials,
)
from runtime.workflows import WorkflowExecutor

MANIFEST_PATH = (
    Path(__file__).resolve().parents[1]
    / "studio"
    / "integration_manifests"
    / "business-studio.email-smtp.json"
)
ADMIN = RuntimePrincipal(role="admin", user_id="u-admin")
CREDENTIALS = {
    "from_address": "biuro@example.test",
    "username": "synthetic-user",
    "password": "synthetic-SMTP-password-1",
}


def smtp_manifest() -> IntegrationManifest:
    return IntegrationManifest.model_validate(json.loads(MANIFEST_PATH.read_text("utf-8")))


# --- local SMTP sink ------------------------------------------------------------------


@pytest.fixture(scope="module")
def tls_files(tmp_path_factory) -> tuple[Path, Path]:
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    now = dt.datetime.now(dt.UTC)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=1))
        .add_extension(
            x509.SubjectAlternativeName(
                [x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
            ),
            critical=False,
        )
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    folder = tmp_path_factory.mktemp("smtp-tls")
    cert_path = folder / "cert.pem"
    key_path = folder / "key.pem"
    cert_path.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return cert_path, key_path


class _SinkState:
    def __init__(self, server_context: ssl.SSLContext, *, implicit_tls: bool) -> None:
        self.server_context = server_context
        self.implicit_tls = implicit_tls
        self.offer_starttls = True
        self.behaviour = "accept"
        self.messages: list[bytes] = []
        self.logins: list[tuple[str, str]] = []
        self.envelopes: list[tuple[str, str]] = []
        self.cleartext_commands: list[str] = []
        self.reply_delay = 0.0
        # Extra delay before the first reply line of one phase: "GREETING" or a command.
        self.phase_delays: dict[str, float] = {}
        self.data_commands = 0
        self.content_bytes = 0


class _SinkHandler(socketserver.BaseRequestHandler):
    def handle(self) -> None:  # noqa: C901 - a compact protocol script
        state: _SinkState = self.server.state  # type: ignore[attr-defined]
        sock = self.request
        tls = False
        try:
            if state.implicit_tls:
                sock = state.server_context.wrap_socket(sock, server_side=True)
                tls = True
        except (ssl.SSLError, OSError):
            return
        reader = sock.makefile("rb")

        def send(line: str) -> None:
            if state.reply_delay:
                time.sleep(state.reply_delay)
            sock.sendall(line.encode("ascii") + b"\r\n")

        def pause(phase: str) -> None:
            delay = state.phase_delays.get(phase, 0.0)
            if delay:
                time.sleep(delay)

        pause("GREETING")
        send("220 sink.local ESMTP synthetic")
        sender = ""
        while True:
            try:
                raw = reader.readline(4096)
            except (ssl.SSLError, OSError):
                return
            if not raw:
                return
            line = raw.decode("utf-8", "replace").rstrip("\r\n")
            command = line.split(" ", 1)[0].upper()
            if not tls:
                state.cleartext_commands.append(command)
            pause(command)
            if command in {"EHLO", "HELO"}:
                extensions = ["8BITMIME", "AUTH PLAIN"]
                if not tls and state.offer_starttls and not state.implicit_tls:
                    extensions.append("STARTTLS")
                send("250-sink.local")
                for item in extensions[:-1]:
                    send(f"250-{item}")
                send(f"250 {extensions[-1]}")
            elif command == "STARTTLS":
                send("220 ready")
                try:
                    sock = state.server_context.wrap_socket(sock, server_side=True)
                except (ssl.SSLError, OSError):
                    return
                tls = True
                reader = sock.makefile("rb")
            elif command == "AUTH":
                parts = line.split(" ")
                decoded = base64.b64decode(parts[2]).split(b"\0")
                user, password = decoded[1].decode(), decoded[2].decode()
                state.logins.append((user, password))
                if password == CREDENTIALS["password"]:
                    send("235 ok")
                else:
                    send("535 authentication failed")
            elif command == "MAIL":
                sender = line[10:].strip("<>")
                send("250 ok")
            elif command == "RCPT":
                if state.behaviour == "reject_recipient":
                    send("550 no such user")
                elif state.behaviour == "temp_reject_recipient":
                    send("450 mailbox busy, try later")
                else:
                    state.envelopes.append((sender, line[8:].strip("<>")))
                    send("250 ok")
            elif command == "DATA":
                state.data_commands += 1
                if state.behaviour == "temp_reject_data":
                    send("451 local problem, try later")
                    continue
                if state.behaviour == "reject_data":
                    send("554 transaction failed")
                    continue
                try:
                    send("354 go ahead")
                except OSError:
                    return
                body = b""
                while True:
                    try:
                        chunk = reader.readline(65536)
                    except (ssl.SSLError, OSError):
                        return
                    if not chunk:
                        return  # closed before the final "." — no message was accepted
                    if chunk == b".\r\n":
                        break
                    state.content_bytes += len(chunk)
                    body += chunk
                if state.behaviour == "hang_after_data":
                    # Received, but the final reply comes only after the client gave up.
                    state.messages.append(body)
                    time.sleep(3)
                    return
                if state.behaviour == "drop_after_data":
                    # The message was received, but the reply never reaches the client.
                    state.messages.append(body)
                    sock.close()
                    return
                if state.behaviour == "reject_message":
                    send("554 rejected by policy")
                else:
                    state.messages.append(body)
                    send("250 queued as synthetic")
            elif command == "QUIT":
                send("221 bye")
                return
            else:
                send("250 ok")


class _ThreadedServer(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = True


@pytest.fixture
def no_external_network(monkeypatch):
    original = socket.create_connection

    def loopback_only(address, *args, **kwargs):
        host = address[0]
        if host not in {"127.0.0.1", "localhost"}:
            raise AssertionError(f"Test tried to reach a non-local host: {host}")
        return original(address, *args, **kwargs)

    monkeypatch.setattr(socket, "create_connection", loopback_only)


def _start_sink(tls_files, *, implicit_tls: bool) -> tuple[_ThreadedServer, _SinkState]:
    cert_path, key_path = tls_files
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert_path, key_path)
    state = _SinkState(context, implicit_tls=implicit_tls)
    server = _ThreadedServer(("127.0.0.1", 0), _SinkHandler)
    server.state = state  # type: ignore[attr-defined]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, state


@pytest.fixture
def starttls_sink(tls_files, no_external_network) -> Iterator[tuple[SmtpServer, _SinkState]]:
    server, state = _start_sink(tls_files, implicit_tls=False)
    try:
        yield SmtpServer("127.0.0.1", server.server_address[1], "starttls"), state
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture
def tls_sink(tls_files, no_external_network) -> Iterator[tuple[SmtpServer, _SinkState]]:
    server, state = _start_sink(tls_files, implicit_tls=True)
    try:
        yield SmtpServer("127.0.0.1", server.server_address[1], "tls"), state
    finally:
        server.shutdown()
        server.server_close()


def _sender(endpoint: SmtpServer, tls_files, credentials=None, *, trust=True):
    manifest = smtp_manifest()
    cert_path, _ = tls_files

    def context() -> ssl.SSLContext:
        if trust:
            return ssl.create_default_context(cafile=str(cert_path))
        return ssl.create_default_context()

    values = dict(CREDENTIALS if credentials is None else credentials)
    return SmtpEmailSender(
        manifest,
        manifest.actions[0],
        endpoint,
        lambda name: values if name == "office" else {},
        ssl_context_factory=context,
    )


def _payload(**overrides) -> dict[str, object]:
    return {
        "recipient": "klient@example.test",
        "subject": "Faktura nr 7 — zażółć",
        "text_body": "Dzień dobry,\n.\nlinia z kropką i UTF-8: łódź",
        "_connection_name": "office",
        **overrides,
    }


# --- delivery -----------------------------------------------------------------------


def test_starttls_delivery_with_login(starttls_sink, tls_files):
    endpoint, state = starttls_sink
    sender = _sender(endpoint, tls_files)

    result = sender(_payload(), ADMIN, idempotency_key="workflow-job:1:wf:1", timeout_seconds=5)

    assert result["accepted"] is True and result["delivery_mode"] == "smtp"
    assert state.logins == [(CREDENTIALS["username"], CREDENTIALS["password"])]
    # Nothing but the greeting exchange happened before TLS: AUTH is never in cleartext.
    assert set(state.cleartext_commands) == {"EHLO", "STARTTLS"}
    assert state.envelopes == [("biuro@example.test", "klient@example.test")]
    [raw] = state.messages
    message = message_from_bytes(raw.replace(b"\r\n..", b"\r\n."), policy=policy.default)
    assert message["From"] == "biuro@example.test"
    assert message["To"] == "klient@example.test"
    assert message["Subject"] == "Faktura nr 7 — zażółć"
    assert message["Message-ID"] == result["message_id"]
    # Wire format uses CRLF; the lone "." line was dot-stuffed and survives intact.
    assert message.get_content().replace("\r\n", "\n") == (
        "Dzień dobry,\n.\nlinia z kropką i UTF-8: łódź\n"
    )
    assert sender.workflow_retry_safe is False


def test_message_id_is_stable_per_workflow_step(starttls_sink, tls_files):
    endpoint, _state = starttls_sink
    sender = _sender(endpoint, tls_files)
    first = sender(_payload(), ADMIN, idempotency_key="workflow-job:1:wf:1")
    again = sender(_payload(), ADMIN, idempotency_key="workflow-job:1:wf:1")
    other = sender(_payload(), ADMIN, idempotency_key="workflow-job:2:wf:1")
    assert first["message_id"] == again["message_id"] != other["message_id"]
    assert first["message_id"].endswith("@example.test>")


def test_implicit_tls_delivery_without_login(tls_sink, tls_files):
    endpoint, state = tls_sink
    sender = _sender(endpoint, tls_files, {"from_address": "noreply@example.test"})

    result = sender(_payload(), ADMIN, idempotency_key="k-1")

    assert result["accepted"] is True
    assert state.logins == [] and state.cleartext_commands == []
    assert len(state.messages) == 1


# --- failures: definite (nothing sent) vs unknown --------------------------------------


def _expect_failure(sender, payload=None) -> SmtpIntegrationError:
    with pytest.raises(SmtpIntegrationError) as caught:
        sender(payload or _payload(), ADMIN, idempotency_key="k-1", timeout_seconds=5)
    return caught.value


def test_untrusted_certificate_is_refused_before_any_message(starttls_sink, tls_files):
    endpoint, state = starttls_sink
    error = _expect_failure(_sender(endpoint, tls_files, trust=False))
    assert error.workflow_effect_not_performed is True
    assert state.messages == [] and state.logins == []


def test_server_without_starttls_is_never_used_in_cleartext(starttls_sink, tls_files):
    endpoint, state = starttls_sink
    state.offer_starttls = False
    error = _expect_failure(_sender(endpoint, tls_files))
    assert "STARTTLS" in str(error)
    assert error.workflow_effect_not_performed is True
    assert state.logins == [] and state.messages == []


def test_wrong_password_is_not_performed_and_not_echoed(starttls_sink, tls_files):
    endpoint, state = starttls_sink
    error = _expect_failure(_sender(endpoint, tls_files, {**CREDENTIALS, "password": "bad-pw-9"}))
    assert error.workflow_effect_not_performed is True
    assert "bad-pw-9" not in str(error) and "synthetic-user" not in str(error)
    assert state.messages == []


@pytest.mark.parametrize("behaviour", ["reject_recipient", "reject_message"])
def test_server_refusals_are_definite_failures(starttls_sink, tls_files, behaviour):
    endpoint, state = starttls_sink
    state.behaviour = behaviour
    error = _expect_failure(_sender(endpoint, tls_files))
    assert error.workflow_effect_not_performed is True
    assert "klient@example.test" not in str(error)
    assert state.messages == []


def test_connection_lost_after_data_is_unknown_outcome(starttls_sink, tls_files):
    endpoint, state = starttls_sink
    state.behaviour = "drop_after_data"
    error = _expect_failure(_sender(endpoint, tls_files))
    assert getattr(error, "workflow_effect_not_performed", False) is False
    assert len(state.messages) == 1  # the server did receive it


def test_unreachable_server_is_not_performed(tls_files, no_external_network):
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    listener.close()  # nothing listens on this port now
    error = _expect_failure(_sender(SmtpServer("127.0.0.1", port, "tls"), tls_files))
    assert error.workflow_effect_not_performed is True


@pytest.mark.parametrize(
    "overrides",
    [
        {"recipient": "klient@example.test\r\nBcc: inny@example.test"},
        {"subject": "Temat\r\nBcc: inny@example.test"},
        {"text_body": "x" * 100_001},
        {"cc": "inny@example.test"},
        {"_connection_name": "unknown"},
    ],
)
def test_invalid_input_is_rejected_before_connecting(tls_files, overrides):
    def must_not_connect(*_args, **_kwargs):
        raise AssertionError("SMTP connection attempted")

    manifest = smtp_manifest()
    sender = SmtpEmailSender(
        manifest,
        manifest.actions[0],
        SmtpServer("127.0.0.1", 1, "tls"),
        lambda name: CREDENTIALS if name == "office" else {},
        smtp_factory=must_not_connect,
        smtp_ssl_factory=must_not_connect,
    )
    error = _expect_failure(sender, _payload(**overrides))
    assert error.workflow_effect_not_performed is True


# --- configuration -------------------------------------------------------------------


def test_smtp_server_parsing_requires_tls_and_plain_endpoint():
    assert parse_smtp_server("smtps://mail.example.test") == SmtpServer(
        "mail.example.test", 465, "tls"
    )
    assert parse_smtp_server("smtp+starttls://mail.example.test") == SmtpServer(
        "mail.example.test", 587, "starttls"
    )
    assert parse_smtp_server("smtps://10.0.0.5:2465").rendered == "smtps://10.0.0.5:2465"
    for value in [
        "smtp://mail.example.test",
        "https://mail.example.test",
        "smtps://user:pw@mail.example.test",
        "smtps://mail.example.test/path",
        "smtps://mail.example.test?x=1",
        "smtps://*.example.test",
        "smtps://mail.example.test:99999",
        "",
    ]:
        with pytest.raises(ValueError):
            parse_smtp_server(value)
    with pytest.raises(ValueError):
        SmtpServerAllowlist({"not a key": "smtps://mail.example.test"})
    with pytest.raises(ValueError):
        SmtpServerAllowlist.from_environment("{not json")


@pytest.mark.parametrize(
    "credentials",
    [
        {},
        {"from_address": "not-an-address"},
        {"from_address": "a@example.test\r\nBcc: x@example.test"},
        {"from_address": "a@example.test", "username": "only-user"},
        {"from_address": "a@example.test", "token": "unexpected"},
    ],
)
def test_invalid_connection_credentials_are_refused(credentials):
    with pytest.raises(SmtpIntegrationError):
        validate_smtp_credentials(credentials)


def _write_secrets(root: Path, document: dict) -> Path:
    path = root / "integration-secrets.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    path.chmod(0o600)
    return path


def test_production_loader_builds_sender_only_for_allowlisted_server(tmp_path):
    manifest = smtp_manifest()
    base = f"{manifest.id}@{manifest.version}"
    secrets = _write_secrets(tmp_path, {f"{base}:office": CREDENTIALS})
    actions = load_rest_integration_actions(
        [manifest.model_dump(mode="json")],
        {base: "smtp+starttls://mail.example.test"},
        secrets,
        config_root=tmp_path,
    )
    sender = actions[f"{base}:send_message"]
    assert isinstance(sender, SmtpEmailSender)
    assert sender.server == SmtpServer("mail.example.test", 587, "starttls")

    with pytest.raises(ValueError, match="SMTP"):
        load_rest_integration_actions(
            [manifest.model_dump(mode="json")], {}, secrets, config_root=tmp_path
        )
    with pytest.raises(ValueError):
        load_rest_integration_actions(
            [manifest.model_dump(mode="json")],
            {base: "smtp://mail.example.test"},
            secrets,
            config_root=tmp_path,
        )


def test_live_preview_routes_smtp_action_to_network_free_sink(tmp_path):
    manifest = smtp_manifest()
    base = f"{manifest.id}@{manifest.version}"
    actions = load_rest_integration_actions(
        [manifest.model_dump(mode="json")],
        {},
        None,
        config_root=tmp_path,
        email_test_connections=[f"{base}:office"],
        environment="test",
    )
    sink = actions[f"{base}:send_message"]
    assert not isinstance(sink, SmtpEmailSender)
    result = sink(_payload(), ADMIN, idempotency_key="k", timeout_seconds=1)
    assert result["delivery_mode"] == "test_sink"


# --- durable workflow: at-most-once ----------------------------------------------------


def _workflow_blueprint(manifest: IntegrationManifest) -> Blueprint:
    registry = IntegrationRegistry(manifests=[manifest])
    return Blueprint(
        meta=BlueprintMeta(name="SMTP workflow"),
        roles=[Role(name="admin", label="Administrator", admin=True)],
        workflows=[
            Workflow(
                id="send_invoice",
                name="Wyślij fakturę",
                trigger=WorkflowTrigger(event="manual"),
                steps=[
                    {
                        "type": "integration_call",
                        "integration": manifest.id,
                        "integration_version": manifest.version,
                        "integration_sha256": registry.fingerprint(manifest),
                        "action": "send_message",
                        "connection_name": "office",
                        "payload": {
                            "recipient": "klient@example.test",
                            "subject": "Faktura",
                            "text_body": "BODY_SENTINEL_SMTP",
                        },
                    }
                ],
            )
        ],
    ), registry


@pytest.mark.parametrize(
    ("behaviour", "status", "messages", "unknown"),
    [("accept", "completed", 1, 0), ("drop_after_data", "failed", 1, 1)],
)
def test_durable_workflow_never_sends_twice(
    starttls_sink, tls_files, behaviour, status, messages, unknown
):
    endpoint, state = starttls_sink
    state.behaviour = behaviour
    manifest = smtp_manifest()
    blueprint, registry = _workflow_blueprint(manifest)
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    try:
        apply_schema(engine, blueprint)
        executor = WorkflowExecutor(
            blueprint,
            engine,
            integration_actions={
                f"{manifest.id}@{manifest.version}:send_message": _sender(endpoint, tls_files)
            },
            integration_registry=registry,
        )
        with engine.begin() as connection:
            executor.queue.enqueue(
                connection,
                event="manual",
                entity=None,
                record=None,
                role=ADMIN.role,
                user_id=ADMIN.user_id,
                workflow_ids=["send_invoice"],
                blueprint_fingerprint=executor.fingerprint,
            )
        result = executor.run_next_job()
        assert result["status"] == status
        # A later worker pass never delivers a second copy.
        executor.run_next_job(now=dt.datetime.now(dt.UTC) + dt.timedelta(hours=2))
        assert len(state.messages) == messages
        [job] = executor.queue.list_jobs()
        assert job["unknown_effects"] == unknown
        assert "BODY_SENTINEL_SMTP" not in json.dumps(result, default=str)
        assert CREDENTIALS["password"] not in json.dumps(result, default=str)
    finally:
        engine.dispose()


# --- Studio: deployment preparation ----------------------------------------------------


def test_studio_prepares_smtp_only_for_production_with_allowlisted_server(tmp_path):
    from cryptography.fernet import Fernet

    from runtime.rest_integrations import RestOriginAllowlist
    from studio.connections import ConnectionCreateRequest, ConnectionManager
    from studio.projects import ProjectStore
    from studio.runtime_integrations import (
        RuntimeIntegrationConfigError,
        prepare_runtime_integrations,
    )

    manifest = smtp_manifest()
    blueprint, registry = _workflow_blueprint(manifest)
    source = Path(__file__).resolve().parents[2] / "blueprint" / "examples" / "mini-crm.json"
    projects = ProjectStore(tmp_path / "projects.sqlite3")
    project_id = projects.create(json.loads(source.read_text("utf-8")), "SMTP")["project"]["id"]
    connections = ConnectionManager(
        tmp_path / "connections.sqlite3",
        "smtp-connection-manager-key-long-enough",
        [Fernet.generate_key().decode("ascii")],
        projects,
        registry,
    )
    for environment in ("test", "production"):
        connections.create(
            ConnectionCreateRequest(
                project_id=project_id,
                integration_id=manifest.id,
                integration_version=manifest.version,
                environment=environment,
                name="office",
                credentials=CREDENTIALS,
            )
        )
    base = f"{manifest.id}@{manifest.version}"
    servers = SmtpServerAllowlist({base: "smtps://mail.example.test"})

    prepared = prepare_runtime_integrations(
        blueprint,
        project_id,
        connections,
        registry,
        RestOriginAllowlist(),
        environment="production",
        smtp_servers=servers,
    )
    assert prepared["origins"] == {base: "smtps://mail.example.test:465"}
    assert prepared["credentials_by_connection"] == {f"{base}:office": CREDENTIALS}

    # Live Preview gets the sink and no SMTP credentials at all.
    preview = prepare_runtime_integrations(
        blueprint,
        project_id,
        connections,
        registry,
        RestOriginAllowlist(),
        environment="test",
        smtp_servers=servers,
    )
    assert preview["credentials_by_connection"] == {}
    assert preview["origins"] == {}
    assert preview["email_test_connections"] == [f"{base}:office"]

    with pytest.raises(RuntimeIntegrationConfigError, match="allowliście"):
        prepare_runtime_integrations(
            blueprint,
            project_id,
            connections,
            registry,
            RestOriginAllowlist(),
            environment="production",
        )


# --- #213: transient failures, one deadline, credential encoding ----------------------


def _send(sender, timeout_seconds):
    with pytest.raises(SmtpIntegrationError) as caught:
        sender(_payload(), ADMIN, idempotency_key="k-213", timeout_seconds=timeout_seconds)
    return caught.value


def test_refused_connection_is_retryable_and_not_performed(tls_files, no_external_network):
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    listener.close()
    error = _expect_failure(_sender(SmtpServer("127.0.0.1", port, "starttls"), tls_files))
    assert isinstance(error, SmtpTransientError) and isinstance(error, ConnectionError)
    assert error.workflow_effect_not_performed is True


def test_timeout_before_data_is_retryable_and_not_performed(starttls_sink, tls_files):
    endpoint, state = starttls_sink
    state.reply_delay = 1.5  # the greeting alone exceeds the budget
    error = _send(_sender(endpoint, tls_files), timeout_seconds=1)
    assert isinstance(error, SmtpTransientError)
    assert error.workflow_effect_not_performed is True
    assert state.data_commands == 0 and state.messages == []


def test_one_deadline_covers_the_whole_exchange(starttls_sink, tls_files):
    endpoint, state = starttls_sink
    # Every reply is well within a per-command timeout, but together they exceed it.
    state.reply_delay = 0.25
    started = time.monotonic()
    error = _send(_sender(endpoint, tls_files), timeout_seconds=1.2)
    elapsed = time.monotonic() - started
    assert error.workflow_effect_not_performed is True
    assert isinstance(error, SmtpTransientError)
    assert state.data_commands == 0 and state.messages == []  # DATA never started
    assert elapsed < 2.5


def test_timeout_after_data_started_stays_unknown(starttls_sink, tls_files):
    endpoint, state = starttls_sink
    state.behaviour = "hang_after_data"
    error = _send(_sender(endpoint, tls_files), timeout_seconds=1.5)
    assert getattr(error, "workflow_effect_not_performed", False) is False
    assert not isinstance(error, SmtpTransientError)
    assert len(state.messages) == 1


def test_temporary_recipient_refusal_is_retryable(starttls_sink, tls_files):
    endpoint, state = starttls_sink
    state.behaviour = "temp_reject_recipient"
    error = _expect_failure(_sender(endpoint, tls_files))
    assert isinstance(error, SmtpTransientError)
    assert error.workflow_effect_not_performed is True
    assert state.messages == []


@pytest.mark.parametrize("field", ["username", "password"])
def test_non_ascii_credentials_are_refused_without_revealing_them(field):
    credentials = {**CREDENTIALS, field: "zażółć-sekret"}
    with pytest.raises(SmtpIntegrationError) as caught:
        validate_smtp_credentials(credentials)
    assert "ASCII" in str(caught.value)
    assert "zażółć" not in str(caught.value) and "sekret" not in str(caught.value)


def test_non_ascii_credentials_fail_before_connecting(tls_files):
    def must_not_connect(*_args, **_kwargs):
        raise AssertionError("SMTP connection attempted")

    manifest = smtp_manifest()
    credentials = {**CREDENTIALS, "password": "hasło-ż"}
    sender = SmtpEmailSender(
        manifest,
        manifest.actions[0],
        SmtpServer("127.0.0.1", 1, "tls"),
        lambda name: credentials if name == "office" else {},
        smtp_factory=must_not_connect,
        smtp_ssl_factory=must_not_connect,
    )
    error = _expect_failure(sender)
    assert error.workflow_effect_not_performed is True
    assert not isinstance(error, SmtpTransientError)


# --- #230: one total deadline across every SMTP phase ----------------------------------


@pytest.mark.parametrize("sink", ["starttls_sink", "tls_sink"])
def test_slow_phases_are_bounded_by_one_total_deadline(request, tls_files, sink):
    endpoint, state = request.getfixturevalue(sink)
    # Each phase alone is well within the budget; together they exceed it.
    state.phase_delays = {"GREETING": 0.4, "EHLO": 0.4, "AUTH": 0.4, "MAIL": 0.4}
    started = time.monotonic()
    error = _send(_sender(endpoint, tls_files), timeout_seconds=1.0)
    elapsed = time.monotonic() - started
    assert isinstance(error, SmtpTransientError)
    assert error.workflow_effect_not_performed is True
    assert state.data_commands == 0 and state.messages == []
    assert elapsed < 1.5


@pytest.mark.parametrize("sink", ["starttls_sink", "tls_sink"])
def test_late_go_ahead_after_deadline_sends_no_content(request, tls_files, sink):
    endpoint, state = request.getfixturevalue(sink)
    state.phase_delays = {"DATA": 1.5}  # 354 arrives only after the deadline
    started = time.monotonic()
    error = _send(_sender(endpoint, tls_files), timeout_seconds=0.8)
    elapsed = time.monotonic() - started
    assert isinstance(error, SmtpTransientError)
    assert error.workflow_effect_not_performed is True
    assert elapsed < 1.3
    time.sleep(1.2)  # let the sink send its late 354 and read whatever follows
    assert state.data_commands == 1
    assert state.content_bytes == 0 and state.messages == []


@pytest.mark.parametrize("sink", ["starttls_sink", "tls_sink"])
def test_temporary_refusal_of_data_command_is_retryable(request, tls_files, sink):
    endpoint, state = request.getfixturevalue(sink)
    state.behaviour = "temp_reject_data"
    error = _expect_failure(_sender(endpoint, tls_files))
    assert isinstance(error, SmtpTransientError)
    assert error.workflow_effect_not_performed is True
    assert state.data_commands == 1
    assert state.content_bytes == 0 and state.messages == []


def test_permanent_refusal_of_data_command_is_final_and_not_performed(
    starttls_sink, tls_files
):
    endpoint, state = starttls_sink
    state.behaviour = "reject_data"
    error = _expect_failure(_sender(endpoint, tls_files))
    assert not isinstance(error, SmtpTransientError)
    assert error.workflow_effect_not_performed is True
    assert state.content_bytes == 0 and state.messages == []


def test_slow_name_resolution_counts_against_the_deadline(
    tls_files, no_external_network, monkeypatch
):
    original = socket.getaddrinfo

    def slow_lookup(host, *args, **kwargs):
        if host == "smtp.slow-dns.test":
            time.sleep(3)
            raise socket.gaierror("synthetic lookup failure")
        return original(host, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", slow_lookup)
    started = time.monotonic()
    error = _send(
        _sender(SmtpServer("smtp.slow-dns.test", 465, "tls"), tls_files), timeout_seconds=0.8
    )
    elapsed = time.monotonic() - started
    assert isinstance(error, SmtpTransientError)
    assert error.workflow_effect_not_performed is True
    assert elapsed < 1.3


def test_link_local_ipv6_resolution_keeps_the_interface_scope():
    # Codex review of #274: the scope ID lives only in sockaddr[3]; dropping it makes
    # connect() use scope 0. "lo" exists on every Linux CI runner.
    from runtime.smtp_integrations import _resolve

    [address] = _resolve("fe80::1%lo", 587, 2.0)
    scope = socket.if_nametoindex("lo")
    assert address == f"fe80::1%{scope}"
    # The scoped string resolves back to the same interface for the connect attempt.
    assert socket.getaddrinfo(address, 587, type=socket.SOCK_STREAM)[0][4][3] == scope
    assert _resolve("127.0.0.1", 587, 2.0) == ["127.0.0.1"]
