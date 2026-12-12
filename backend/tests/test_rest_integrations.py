"""Security and mapping tests for the declarative HTTPS integration executor."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import socket
import time
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from pydantic import ValidationError

from core.blueprint import Blueprint, BlueprintMeta, IntegrationCallStep, Workflow, WorkflowTrigger
from core.integrations import IntegrationManifest, IntegrationRegistry
from runtime.permissions import RuntimePrincipal
from runtime.rest_config import load_rest_integration_actions
from runtime.rest_integrations import (
    RestActionExecutor,
    RestConnectionError,
    RestIntegrationError,
    RestOriginAllowlist,
    RestResponse,
    _RequestRateLimiter,
    create_rest_integration_actions,
    parse_https_origin,
)
from studio.connections import ConnectionCreateRequest, ConnectionManager
from studio.previews import PreviewError, PreviewManager, _preview_rest_runtime
from studio.projects import ProjectStore
from studio.runtime_integrations import (
    RuntimeIntegrationConfigError,
    prepare_runtime_integrations,
)


def rest_manifest(**action_overrides):
    action = {
        "id": "get_item",
        "name": "Pobierz element",
        "inputs": [
            {"id": "item_id", "label": "Identyfikator", "required": True},
            {"id": "state", "label": "Status"},
        ],
        "outputs": [{"id": "title", "label": "Tytuł"}],
        "rest": {
            "method": "GET",
            "path": "/items/{item_id}",
            "query_fields": {"state": "state"},
            "response_fields": {"title": "/data/title"},
        },
    }
    action.update(action_overrides.pop("action", {}))
    document = {
        "manifest_version": 1,
        "id": "example.api",
        "version": "1.0.0",
        "name": "Test API",
        "category": "testing",
        "type": "rest",
        "compatibility": {"min_version": "0.2.0"},
        "limits": {"timeout_seconds": 4, "requests_per_minute": 2},
        "auth_methods": ["api_key"],
        "credential_fields": [{"id": "token", "label": "Token", "required": True}],
        "rest_auth": {
            "method": "bearer",
            "api_key_field": "token",
        },
        "actions": [action],
    }
    document.update(action_overrides)
    return IntegrationManifest.model_validate(document)


def test_rest_manifest_is_static_and_maps_declared_fields_only():
    manifest = rest_manifest()
    action = manifest.actions[0]
    assert action.rest is not None
    assert action.rest.path == "/items/{item_id}"

    with pytest.raises(ValidationError):
        rest_manifest(rest={"method": "GET", "path": "https://evil.example/"})
    with pytest.raises(ValidationError):
        rest_manifest(rest={"method": "GET", "path": "/items/{unknown}"})
    with pytest.raises(ValidationError):
        rest_manifest(rest={"method": "GET", "path": "/../admin"})
    with pytest.raises(ValidationError):
        rest_manifest(
            action={
                "rest": {
                    "method": "GET",
                    "path": "/items",
                    "response_fields": {"title": "/data/~2title"},
                }
            }
        )


def test_optional_hmac_contract_keeps_existing_manifest_fingerprints_stable():
    manifest = rest_manifest()
    legacy_document = manifest.model_dump(mode="json")
    for action in legacy_document["actions"]:
        action.pop("email", None)
        action.pop("preview_only", None)
        rest = action.get("rest")
        if isinstance(rest, dict):
            rest.pop("hmac_signature", None)
            if rest.get("deduplicates_idempotency_key") is False:
                rest.pop("deduplicates_idempotency_key", None)
            if rest.get("not_performed_statuses") == []:
                rest.pop("not_performed_statuses", None)
    canonical = json.dumps(
        legacy_document, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    expected = hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    assert IntegrationRegistry.fingerprint(manifest) == expected


def webhook_manifest(**action_overrides):
    action = {
        "id": "send_event",
        "name": "Wyślij webhook",
        "inputs": [
            {"id": "event_id", "label": "Identyfikator zdarzenia", "required": True},
            {"id": "event_type", "label": "Typ zdarzenia", "required": True},
        ],
        "outputs": [],
        "rest": {
            "method": "POST",
            "path": "/events",
            "body_fields": {"id": "event_id", "type": "event_type"},
            "hmac_signature": {"secret_field": "signing_secret"},
        },
    }
    action.update(action_overrides.pop("action", {}))
    manifest_overrides = {
        "auth_methods": ["none"],
        "credential_fields": [
            {"id": "signing_secret", "label": "Tajny klucz webhooka", "required": True}
        ],
        "rest_auth": {"method": "none"},
        **action_overrides,
    }
    return rest_manifest(action=action, **manifest_overrides)


def test_outgoing_webhook_uses_host_connection_hmac_and_idempotency(monkeypatch):
    manifest = webhook_manifest()
    secret = "synthetic-signing-secret-with-32-bytes"
    captured = {}

    def transport(method, _origin, target, headers, body, _timeout, addresses):
        captured.update(
            method=method, target=target, headers=headers, body=body, addresses=addresses
        )
        return RestResponse(204, b"")

    actions = create_rest_integration_actions(
        [manifest],
        RestOriginAllowlist({"example.api@1.0.0": "https://hooks.example.test"}),
        {"example.api@1.0.0:customer-events": {"signing_secret": secret}},
    )
    executor = actions["example.api@1.0.0:send_event"]
    executor.transport = transport
    executor.address_resolver = lambda _host, _port: ("93.184.216.34",)
    monkeypatch.setattr(time, "time", lambda: 1_700_000_000)

    result = executor(
        {
            "event_id": "evt-123",
            "event_type": "client.created",
            "_connection_name": "customer-events",
        },
        RuntimePrincipal(role="admin", user_id="u-1"),
        idempotency_key="job-17:workflow:send_event",
    )

    signing_input = (
        b"1700000000.job-17:workflow:send_event."
        b'{"id":"evt-123","type":"client.created"}'
    )
    expected = hmac.new(secret.encode(), signing_input, hashlib.sha256).hexdigest()
    assert result == {}
    assert captured["method"] == "POST"
    assert captured["target"] == "/events"
    assert captured["body"] == b'{"id":"evt-123","type":"client.created"}'
    assert captured["headers"]["Idempotency-Key"] == "job-17:workflow:send_event"
    assert captured["headers"]["X-Business-Studio-Timestamp"] == "1700000000"
    assert captured["headers"]["X-Business-Studio-Signature"] == f"sha256={expected}"
    assert captured["addresses"] == ("93.184.216.34",)
    assert executor.workflow_retry_safe is False
    assert secret not in repr(captured["headers"])


@pytest.mark.parametrize("status", [400, 500])
def test_outgoing_webhook_http_errors_keep_unknown_effect(status):
    manifest = webhook_manifest()
    executor = RestActionExecutor(
        manifest,
        manifest.actions[0],
        parse_https_origin("https://hooks.example.test"),
        lambda _name: {"signing_secret": "synthetic-signing-secret-with-32-bytes"},
        transport=lambda *_args: RestResponse(status, b"private response body"),
        address_resolver=lambda _host, _port: ("93.184.216.34",),
    )

    with pytest.raises(RestIntegrationError, match=f"HTTP {status}") as raised:
        executor(
            {
                "event_id": "evt-123",
                "event_type": "client.created",
                "_connection_name": "customer-events",
            },
            RuntimePrincipal(role="admin", user_id="u-1"),
            idempotency_key="job-17:workflow:send_event",
        )

    assert getattr(raised.value, "workflow_effect_not_performed", False) is False
    assert "private response body" not in str(raised.value)
    assert "synthetic-signing-secret" not in str(raised.value)


def test_outgoing_webhook_timeout_distinguishes_known_no_send_from_unknown_send():
    manifest = webhook_manifest()

    def make_executor(transport):
        return RestActionExecutor(
            manifest,
            manifest.actions[0],
            parse_https_origin("https://hooks.example.test"),
            lambda _name: {"signing_secret": "synthetic-signing-secret-with-32-bytes"},
            transport=transport,
            address_resolver=lambda _host, _port: ("93.184.216.34",),
        )

    payload = {
        "event_id": "evt-123",
        "event_type": "client.created",
        "_connection_name": "customer-events",
    }
    principal = RuntimePrincipal(role="admin", user_id="u-1")
    with pytest.raises(RestConnectionError) as before_send:
        make_executor(lambda *_args: (_ for _ in ()).throw(RestConnectionError("connect timeout")))(
            payload, principal, idempotency_key="job-17:workflow:send_event"
        )
    assert before_send.value.workflow_effect_not_performed is True

    with pytest.raises(RestIntegrationError, match="response timeout") as after_send:
        make_executor(
            lambda *_args: (_ for _ in ()).throw(RestIntegrationError("response timeout"))
        )(payload, principal, idempotency_key="job-17:workflow:send_event")
    assert getattr(after_send.value, "workflow_effect_not_performed", False) is False


def test_outgoing_webhook_manifest_rejects_bad_signing_contracts():
    with pytest.raises(ValidationError, match="POST/PUT/PATCH"):
        webhook_manifest(
            action={
                "rest": {
                    "method": "GET",
                    "path": "/events",
                    "hmac_signature": {"secret_field": "signing_secret"},
                }
            }
        )
    with pytest.raises(ValidationError, match="zarezerwowane"):
        webhook_manifest(
            action={
                "rest": {
                    "method": "POST",
                    "path": "/events",
                    "body_fields": {"event": "event_id"},
                    "hmac_signature": {
                        "secret_field": "signing_secret",
                        "signature_header": "Idempotency-Key",
                    },
                }
            }
        )
    with pytest.raises(ValidationError, match="niezadeklarowane albo niewymagane pole sekretu"):
        webhook_manifest(
            action={
                "rest": {
                    "method": "POST",
                    "path": "/events",
                    "body_fields": {"event": "event_id"},
                    "hmac_signature": {"secret_field": "missing_secret"},
                }
            }
        )
    with pytest.raises(ValidationError, match="koliduje z uwierzytelnianiem"):
        webhook_manifest(
            auth_methods=["api_key"],
            credential_fields=[
                {"id": "token", "label": "Token", "required": True},
                {"id": "signing_secret", "label": "Tajny klucz webhooka", "required": True},
            ],
            rest_auth={
                "method": "api_key_header",
                "api_key_field": "token",
                "header_name": "X-Business-Studio-Signature",
            },
        )


def test_outgoing_webhook_requires_idempotency_key_and_strong_connection_secret():
    manifest = webhook_manifest()
    calls = []
    executor = RestActionExecutor(
        manifest,
        manifest.actions[0],
        parse_https_origin("https://hooks.example.test"),
        lambda _name: {"signing_secret": "short"},
        transport=lambda *_args: calls.append("sent"),
        address_resolver=lambda _host, _port: ("93.184.216.34",),
    )
    payload = {
        "event_id": "evt-123",
        "event_type": "client.created",
        "_connection_name": "customer-events",
    }
    principal = RuntimePrincipal(role="admin", user_id="u-1")

    with pytest.raises(RestIntegrationError, match="klucza idempotentności") as missing_key:
        executor(payload, principal)
    assert missing_key.value.workflow_effect_not_performed is True

    with pytest.raises(RestIntegrationError, match="klucza HMAC") as weak_secret:
        executor(payload, principal, idempotency_key="job-17:workflow:send_event")
    assert weak_secret.value.workflow_effect_not_performed is True
    assert calls == []


def test_rest_blueprint_requires_a_logical_connection_alias():
    manifest = rest_manifest()
    registry = IntegrationRegistry(manifests=[manifest])
    step = {
        "type": "integration_call",
        "integration": manifest.id,
        "integration_version": manifest.version,
        "integration_sha256": registry.fingerprint(manifest),
        "action": manifest.actions[0].id,
        "payload": {"item_id": "42"},
    }
    blueprint = Blueprint(
        meta=BlueprintMeta(name="Test REST"),
        workflows=[
            Workflow(
                id="rest_action",
                name="Wywołanie REST",
                trigger=WorkflowTrigger(event="manual"),
                steps=[IntegrationCallStep.model_validate(step)],
            )
        ],
    )
    problems = registry.validate_blueprint(blueprint)
    assert any(problem["where"].endswith("connection_name") for problem in problems)
    assert (
        registry.validate_blueprint(
            blueprint.model_copy(
                update={
                    "workflows": [
                        blueprint.workflows[0].model_copy(
                            update={
                                "steps": [
                                    IntegrationCallStep.model_validate(
                                        {**step, "connection_name": "sandbox"}
                                    )
                                ]
                            }
                        )
                    ]
                }
            )
        )
        == []
    )


@pytest.mark.parametrize(
    "origin",
    [
        "http://api.example.test",
        "https://user:pass@api.example.test",
        "https://api.example.test/v1",
        "https://api.example.test?next=/",
        "https://127.0.0.1",
        "https://[::1]",
        "https://*.example.test",
    ],
)
def test_origin_allowlist_rejects_non_https_or_non_exact_origins(origin):
    with pytest.raises(ValueError):
        parse_https_origin(origin)


def test_origin_allowlist_requires_exact_manifest_key_and_https_origin():
    allowlist = RestOriginAllowlist({"example.api@1.0.0": "https://api.example.test:8443"})
    assert allowlist.get("example.api", "1.0.0").rendered == "https://api.example.test:8443"
    assert allowlist.get("example.api", "2.0.0") is None
    with pytest.raises(ValueError):
        RestOriginAllowlist.from_environment("[]")
    with pytest.raises(ValueError):
        RestOriginAllowlist({"example..api@1.0.0": "https://api.example.test"})


def test_dns_rejects_any_non_global_answer(monkeypatch):
    from runtime import rest_integrations

    monkeypatch.setattr(
        rest_integrations.socket,
        "getaddrinfo",
        lambda *_args, **_kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.5", 443)),
        ],
    )
    with pytest.raises(RestIntegrationError, match="adresu niedozwolonego"):
        rest_integrations._resolve_public_addresses("api.example.test", 443)


def test_rest_executor_encodes_path_and_query_and_filters_response():
    manifest = rest_manifest()
    captured = {}

    def transport(method, origin, target, headers, body, timeout, addresses):
        captured.update(
            {
                "method": method,
                "origin": origin.rendered,
                "target": target,
                "headers": headers,
                "body": body,
                "timeout": timeout,
                "addresses": addresses,
            }
        )
        return RestResponse(200, b'{"data":{"title":"A", "secret":"omit"}}')

    executor = RestActionExecutor(
        manifest,
        manifest.actions[0],
        parse_https_origin("https://api.example.test"),
        lambda _name: {"token": "very-secret"},
        transport=transport,
        address_resolver=lambda _host, _port: ("93.184.216.34",),
    )
    result = executor(
        {"item_id": "a/b?x", "state": "in progress", "_connection_name": "sandbox"},
        RuntimePrincipal(role="admin", user_id="u-1"),
    )
    assert result == {"title": "A"}
    assert captured["method"] == "GET"
    assert captured["target"] == "/items/a%2Fb%3Fx?state=in+progress"
    assert captured["headers"]["Authorization"] == "Bearer very-secret"
    assert captured["body"] is None
    assert captured["timeout"] == 4
    assert captured["addresses"] == ("93.184.216.34",)


def test_rest_executor_enforces_declared_output_types_and_bounds():
    manifest = rest_manifest()

    def transport(*_args):
        return RestResponse(200, b'{"data":{"title":{"unexpected":"object"}}}')

    executor = RestActionExecutor(
        manifest,
        manifest.actions[0],
        parse_https_origin("https://api.example.test"),
        lambda _name: {"token": "secret"},
        transport=transport,
        address_resolver=lambda _host, _port: ("93.184.216.34",),
    )
    with pytest.raises(RestIntegrationError, match="zadeklarowanego typu"):
        executor(
            {"item_id": "42", "_connection_name": "sandbox"},
            RuntimePrincipal(role="admin", user_id="u-1"),
        )


def test_rest_executor_omits_nullable_optional_outputs():
    manifest = rest_manifest()
    executor = RestActionExecutor(
        manifest,
        manifest.actions[0],
        parse_https_origin("https://api.example.test"),
        lambda _name: {"token": "secret"},
        transport=lambda *_args: RestResponse(200, b'{"data":{"title":null}}'),
        address_resolver=lambda _host, _port: ("93.184.216.34",),
    )
    assert (
        executor(
            {"item_id": "42", "_connection_name": "sandbox"},
            RuntimePrincipal(role="admin", user_id="u-1"),
        )
        == {}
    )


def test_rest_executor_rejects_invalid_dates_and_unbounded_text_inputs():
    manifest = rest_manifest(
        action={
            "id": "find_item",
            "name": "Znajdź",
            "inputs": [
                {"id": "item_id", "label": "Identyfikator", "required": True},
                {"id": "created_on", "label": "Data", "type": "date"},
            ],
            "outputs": [],
            "rest": {
                "method": "GET",
                "path": "/items/{item_id}",
            },
        }
    )
    executor = RestActionExecutor(
        manifest,
        manifest.actions[0],
        parse_https_origin("https://api.example.test"),
        lambda _name: {"token": "secret"},
        transport=lambda *_args: RestResponse(204, b""),
        address_resolver=lambda _host, _port: ("93.184.216.34",),
    )
    with pytest.raises(RestIntegrationError, match="niepoprawny typ"):
        executor(
            {"item_id": "42", "created_on": "2026-02-31", "_connection_name": "sandbox"},
            RuntimePrincipal(role="admin", user_id="u-1"),
        )
    with pytest.raises(RestIntegrationError, match="niepoprawny typ"):
        executor(
            {"item_id": "x" * 10_001, "_connection_name": "sandbox"},
            RuntimePrincipal(role="admin", user_id="u-1"),
        )


def test_rest_executor_sends_mapped_json_and_returns_safe_status_errors():
    manifest = rest_manifest(
        action={
            "id": "create_item",
            "name": "Utwórz",
            "inputs": [{"id": "title", "label": "Tytuł", "required": True}],
            "outputs": [{"id": "created_id", "label": "ID"}],
            "rest": {
                "method": "POST",
                "path": "/items",
                "body_fields": {"name": "title"},
                "response_fields": {"created_id": "/id"},
            },
        }
    )
    captured = {}

    def transport(_method, _origin, _target, _headers, body, _timeout, _addresses):
        captured["body"] = body
        return RestResponse(302, b'{"next":"https://elsewhere.invalid"}')

    executor = RestActionExecutor(
        manifest,
        manifest.actions[0],
        parse_https_origin("https://api.example.test"),
        lambda _name: {"token": "secret"},
        transport=transport,
        address_resolver=lambda _host, _port: ("93.184.216.34",),
    )
    with pytest.raises(RestIntegrationError, match="status HTTP 302") as error:
        executor(
            {"title": "New", "_connection_name": "sandbox"},
            RuntimePrincipal(role="admin", user_id="u-1"),
        )
    assert captured["body"] == b'{"name":"New"}'
    assert "elsewhere" not in str(error.value)
    assert "secret" not in str(error.value)


def test_rest_executor_forwards_durable_idempotency_key_and_remaining_timeout():
    manifest = rest_manifest(
        action={
            "id": "create_item",
            "name": "Utwórz",
            "inputs": [{"id": "title", "label": "Tytuł", "required": True}],
            "outputs": [],
            "rest": {
                "method": "POST",
                "path": "/items",
                "body_fields": {"name": "title"},
            },
        }
    )
    captured = {}

    def transport(_method, _origin, _target, headers, _body, timeout, _addresses):
        captured.update(headers=headers, timeout=timeout)
        return RestResponse(200, b"{}")

    executor = RestActionExecutor(
        manifest,
        manifest.actions[0],
        parse_https_origin("https://api.example.test"),
        lambda _name: {"token": "secret"},
        transport=transport,
        address_resolver=lambda _host, _port: ("93.184.216.34",),
    )

    executor(
        {"title": "New", "_connection_name": "sandbox"},
        RuntimePrincipal(role="admin", user_id="u-1"),
        idempotency_key="job-1:workflow:step-1",
        timeout_seconds=1.5,
    )

    assert captured["headers"]["Idempotency-Key"] == "job-1:workflow:step-1"
    assert 1.49 < captured["timeout"] <= 1.5

    with pytest.raises(RestIntegrationError, match="Klucz idempotentności"):
        executor(
            {"title": "New", "_connection_name": "sandbox"},
            RuntimePrincipal(role="admin", user_id="u-1"),
            idempotency_key="injected\r\nHeader: value",
        )


def test_rest_executor_bounds_cursor_pagination_and_combines_declared_items():
    manifest = rest_manifest(
        action={
            "id": "list_items",
            "name": "Lista",
            "inputs": [],
            "outputs": [{"id": "items", "label": "Elementy", "type": "array"}],
            "rest": {
                "method": "GET",
                "path": "/items",
                "response_fields": {"items": "/items"},
                "pagination": {
                    "cursor_parameter": "cursor",
                    "next_cursor_pointer": "/next",
                    "items_pointer": "/items",
                    "max_pages": 4,
                },
            },
        }
    )
    targets = []

    def transport(_method, _origin, target, _headers, _body, _timeout, _addresses):
        targets.append(target)
        if "cursor=c1" in target:
            return RestResponse(200, b'{"items":[{"id":2}],"next":null}')
        return RestResponse(200, b'{"items":[{"id":1}],"next":"c1"}')

    executor = RestActionExecutor(
        manifest,
        manifest.actions[0],
        parse_https_origin("https://api.example.test"),
        lambda _name: {"token": "secret"},
        transport=transport,
        address_resolver=lambda _host, _port: ("93.184.216.34",),
    )
    result = executor(
        {"_connection_name": "sandbox"}, RuntimePrincipal(role="admin", user_id="u-1")
    )
    assert result == {"items": [{"id": 1}, {"id": 2}]}
    assert targets == ["/items", "/items?cursor=c1"]


def test_executor_factory_binds_only_allowlisted_rest_action_and_logical_connection():
    manifest = rest_manifest()
    allowlist = RestOriginAllowlist({"example.api@1.0.0": "https://api.example.test"})
    executors = create_rest_integration_actions(
        [manifest],
        allowlist,
        {"example.api@1.0.0:sandbox": {"token": "local-secret"}},
    )
    assert set(executors) == {"example.api@1.0.0:get_item"}
    executor = executors["example.api@1.0.0:get_item"]
    assert executor.credential_resolver("sandbox") == {"token": "local-secret"}
    with pytest.raises(RestIntegrationError, match="połączenia integracji"):
        executor.credential_resolver("production")


def test_rest_rate_limit_is_shared_between_actions_in_one_manifest():
    manifest = rest_manifest()
    second_action = manifest.actions[0].model_copy(update={"id": "get_other"})
    manifest = manifest.model_copy(update={"actions": [*manifest.actions, second_action]})
    actions = create_rest_integration_actions(
        [manifest],
        RestOriginAllowlist({"example.api@1.0.0": "https://api.example.test"}),
        {},
    )
    first = actions["example.api@1.0.0:get_item"]
    second = actions["example.api@1.0.0:get_other"]
    assert first.rate_limiter is second.rate_limiter
    assert isinstance(first.rate_limiter, _RequestRateLimiter)
    first.rate_limiter.acquire()
    second.rate_limiter.acquire()
    with pytest.raises(RestIntegrationError, match="limit zapytań"):
        first.rate_limiter.acquire()


def test_preview_exports_only_project_scoped_test_connection_credentials(tmp_path):
    manifest = rest_manifest()
    registry = IntegrationRegistry(manifests=[manifest])
    projects = ProjectStore(tmp_path / "projects.sqlite3")
    sample_path = Path(__file__).resolve().parents[2] / "blueprint" / "examples" / "mini-crm.json"
    project_id = projects.create(
        json.loads(sample_path.read_text(encoding="utf-8")), "REST preview test"
    )["project"]["id"]
    other_project_id = projects.create(
        json.loads(sample_path.read_text(encoding="utf-8")), "REST preview scope test"
    )["project"]["id"]
    manager = ConnectionManager(
        tmp_path / "connections.sqlite3",
        "preview-connection-admin-key-long-enough",
        [Fernet.generate_key().decode("ascii")],
        projects,
        registry,
    )
    for environment, token in (("test", "test-only-token"), ("production", "prod-secret")):
        manager.create(
            ConnectionCreateRequest(
                project_id=project_id,
                integration_id=manifest.id,
                integration_version=manifest.version,
                environment=environment,
                name="crm-api",
                credentials={"token": token},
            )
        )
    allowlist = RestOriginAllowlist({"example.api@1.0.0": "https://api.example.test"})
    document = {
        "type": "integration_call",
        "integration": manifest.id,
        "integration_version": manifest.version,
        "integration_sha256": registry.fingerprint(manifest),
        "action": manifest.actions[0].id,
        "connection_name": "crm-api",
        "payload": {"item_id": "42"},
    }
    blueprint = Blueprint(
        meta=BlueprintMeta(name="Test REST"),
        workflows=[
            Workflow(
                id="rest_action",
                name="Wywołanie REST",
                trigger=WorkflowTrigger(event="manual"),
                steps=[IntegrationCallStep.model_validate(document)],
            )
        ],
    )
    config = _preview_rest_runtime(blueprint, project_id, projects, manager, registry, allowlist)
    assert config["credentials_by_connection"] == {
        "example.api@1.0.0:crm-api": {"token": "test-only-token"}
    }
    assert config["origins"] == {"example.api@1.0.0": "https://api.example.test"}

    with pytest.raises(PreviewError, match="połączenia testowego"):
        _preview_rest_runtime(blueprint, other_project_id, projects, manager, registry, allowlist)

    deployed = prepare_runtime_integrations(
        blueprint,
        project_id,
        manager,
        registry,
        allowlist,
        environment="production",
    )
    assert deployed["credentials_by_connection"] == {
        "example.api@1.0.0:crm-api": {"token": "prod-secret"}
    }
    with pytest.raises(RuntimeIntegrationConfigError, match="produkcyjnego"):
        prepare_runtime_integrations(
            blueprint,
            other_project_id,
            manager,
            registry,
            allowlist,
            environment="production",
        )
    with pytest.raises(RuntimeIntegrationConfigError, match="odczytać połączeń projektu"):
        prepare_runtime_integrations(
            blueprint,
            "deleted-project",
            manager,
            registry,
            allowlist,
            environment="production",
        )


def test_runtime_rest_config_loads_only_private_same_directory_secrets(tmp_path):
    manifest = rest_manifest()
    root = tmp_path / "config"
    root.mkdir()
    secrets_path = root / "integration-secrets.json"
    secrets_path.write_text(
        json.dumps({"example.api@1.0.0:crm-api": {"token": "production-only"}}),
        encoding="utf-8",
    )
    # Match the private group-readable mode used by DeploymentManager on Linux.
    secrets_path.chmod(0o640)

    actions = load_rest_integration_actions(
        [manifest.model_dump(mode="json")],
        {"example.api@1.0.0": "https://api.example.test"},
        secrets_path,
        config_root=root,
    )

    assert set(actions) == {"example.api@1.0.0:get_item"}
    assert actions["example.api@1.0.0:get_item"].credential_resolver("crm-api") == {
        "token": "production-only"
    }
    if os.name != "nt":
        secrets_path.chmod(0o644)
        with pytest.raises(ValueError, match="Uprawnienia"):
            load_rest_integration_actions(
                [manifest.model_dump(mode="json")],
                {"example.api@1.0.0": "https://api.example.test"},
                secrets_path,
                config_root=root,
            )
        secrets_path.chmod(0o640)
    with pytest.raises(ValueError, match="katalogu config"):
        load_rest_integration_actions(
            [manifest.model_dump(mode="json")],
            {"example.api@1.0.0": "https://api.example.test"},
            tmp_path / "outside-secrets.json",
            config_root=root,
        )
    with pytest.raises(ValueError, match="Brakuje prywatnego"):
        load_rest_integration_actions(
            [manifest.model_dump(mode="json")],
            {"example.api@1.0.0": "https://api.example.test"},
            None,
            config_root=root,
        )


def test_preview_worker_receives_test_secrets_in_private_file_and_cleans_them(tmp_path):
    manifest = rest_manifest()
    registry = IntegrationRegistry(manifests=[manifest])
    step = IntegrationCallStep(
        type="integration_call",
        integration=manifest.id,
        integration_version=manifest.version,
        integration_sha256=registry.fingerprint(manifest),
        action=manifest.actions[0].id,
        connection_name="preview-only",
        payload={"item_id": "42"},
    )
    document = Blueprint(
        meta=BlueprintMeta(name="Preview REST"),
        workflows=[
            Workflow(
                id="rest_action",
                name="Wywołanie REST",
                trigger=WorkflowTrigger(event="manual"),
                steps=[step],
            )
        ],
    ).model_dump(mode="json")
    manager = PreviewManager(
        "preview-rest-integration-key-long-enough",
        root=tmp_path / "previews",
        runtime_ui_dir=tmp_path / "runtime-ui",
        startup_timeout=15,
    )
    manager.runtime_ui_dir.mkdir()
    (manager.runtime_ui_dir / "index.html").write_text(
        '<!doctype html><html lang="pl"><div id="root"></div></html>',
        encoding="utf-8",
    )
    try:
        preview = manager.create(
            document,
            project_id="project-rest",
            integration_runtime={
                "manifests": [manifest.model_dump(mode="json")],
                "origins": {"example.api@1.0.0": "https://api.example.test"},
                "credentials_by_connection": {
                    "example.api@1.0.0:preview-only": {"token": "test-secret-only"}
                },
            },
        )
        session = manager._sessions[preview["id"]]
        secret_file = session.workdir / "integration-secrets.json"
        config_file = session.workdir / "worker.json"
        assert secret_file.is_file()
        assert "test-secret-only" in secret_file.read_text(encoding="utf-8")
        assert "test-secret-only" not in config_file.read_text(encoding="utf-8")
        assert manager.get(preview["id"])["status"] == "running"
        manager.stop(preview["id"])
        assert not session.workdir.exists()
    finally:
        manager.close()

