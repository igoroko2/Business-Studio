"""Etap 10: transient REST connect failures are retried by the durable queue.

A REST call that could not reach the provider at all (DNS failure, every
TCP/TLS connect refused) sent no request bytes, so retrying the job is safe.
Previously every REST failure was a plain ``RestIntegrationError`` and the queue
marked the job ``failed`` at once, even for a short provider outage. A failure
after the request was sent stays non-retryable: the provider may have executed
it. Synthetic data only; no network is used.
"""

from __future__ import annotations

import socket
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from core.blueprint import Blueprint, BlueprintMeta, Role, Workflow, WorkflowTrigger
from runtime import rest_integrations
from runtime.permissions import RuntimePrincipal
from runtime.rest_integrations import (
    RestConnectionError,
    RestIntegrationError,
    _resolve_public_addresses,
)
from runtime.schema import apply_schema
from runtime.workflows import WorkflowExecutor
from tests.test_rest_transport_failover import _send

ADMIN = RuntimePrincipal(role="admin", user_id="u-admin")


def test_all_connects_failing_is_a_retryable_connection_error(monkeypatch):
    _factory, result = _send(
        monkeypatch, {"203.0.113.10": "connect_fails", "203.0.113.11": "connect_fails"}
    )

    assert isinstance(result, RestConnectionError)
    assert isinstance(result, ConnectionError)


def test_failure_after_request_was_sent_is_not_retryable(monkeypatch):
    _factory, result = _send(monkeypatch, {"203.0.113.10": "response_times_out"})

    assert isinstance(result, RestIntegrationError)
    assert not isinstance(result, ConnectionError)


def test_dns_failure_is_a_retryable_connection_error(monkeypatch):
    def fail(*_args, **_kwargs):
        raise socket.gaierror("synthetic resolver outage")

    monkeypatch.setattr(rest_integrations.socket, "getaddrinfo", fail)

    with pytest.raises(RestConnectionError):
        _resolve_public_addresses("api.example.test", 443)


def test_non_public_dns_answer_is_not_retryable(monkeypatch):
    monkeypatch.setattr(
        rest_integrations.socket,
        "getaddrinfo",
        lambda *_args, **_kwargs: [(None, None, None, "", ("10.0.0.5", 443))],
    )

    with pytest.raises(RestIntegrationError) as caught:
        _resolve_public_addresses("api.example.test", 443)
    assert not isinstance(caught.value, ConnectionError)


@pytest.fixture
def executor_for():
    engines = []

    def build(error: Exception) -> WorkflowExecutor:
        engine = create_engine(
            "sqlite+pysqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        engines.append(engine)
        blueprint = Blueprint(
            meta=BlueprintMeta(name="REST retry"),
            roles=[Role(name="admin", label="Administrator", admin=True)],
            workflows=[
                Workflow(
                    id="call_rest",
                    name="Wywołanie REST",
                    trigger=WorkflowTrigger(event="manual"),
                    steps=[{"type": "integration_call", "integration": "rest", "payload": {}}],
                )
            ],
        )
        apply_schema(engine, blueprint)

        def provider(payload, principal, *, idempotency_key, timeout_seconds):
            raise error

        executor = WorkflowExecutor(blueprint, engine, integrations={"rest": provider})
        with engine.begin() as connection:
            executor.queue.enqueue(
                connection,
                event="manual",
                entity=None,
                record=None,
                role=ADMIN.role,
                user_id=ADMIN.user_id,
                workflow_ids=["call_rest"],
                blueprint_fingerprint=executor.fingerprint,
            )
        return executor

    yield build
    for engine in engines:
        engine.dispose()


def test_queue_retries_job_after_connect_failure(executor_for):
    executor = executor_for(RestConnectionError("Połączenie z integracją nie powiodło się."))

    result = executor.run_next_job(now=datetime.now(UTC) + timedelta(seconds=1))

    assert result is not None and result["status"] == "pending"


def test_queue_fails_job_after_failure_once_request_was_sent(executor_for):
    executor = executor_for(RestIntegrationError("Połączenie zostało przerwane po wysłaniu."))

    result = executor.run_next_job(now=datetime.now(UTC) + timedelta(seconds=1))

    assert result is not None and result["status"] == "failed"
