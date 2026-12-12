"""ENG-04: external workflow effects whose outcome is unknown are not repeated silently.

Semantics (never exactly-once):

* Before a durable job calls an integration provider, the step is marked in-flight in
  a committed row of the effect table; the provider result is recorded afterwards.
* A provider that deduplicates by ``idempotency_key`` (``workflow_retry_safe``) is
  called again with the same key when an earlier attempt left no result.
* Any other provider is at-most-once: a crash between provider success and the result
  write, or a failure that may follow acceptance (timeout, broken connection, HTTP
  5xx), fails the job terminally as "outcome unknown". Only an administrator retry with
  ``confirm_unknown_effects=true`` releases the marker and accepts a possible duplicate.
* A failure the provider flags as ``workflow_effect_not_performed`` (nothing was sent,
  HTTP 4xx) drops the marker and keeps the normal retry policy.

Only synthetic data and fake transports are used; nothing leaves the process.
PostgreSQL runs only against ``TEST_DATABASE_URL``.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import create_engine, select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.pool import StaticPool

from core.blueprint import Blueprint, BlueprintMeta, Role, Workflow, WorkflowTrigger
from core.integrations import IntegrationRegistry
from runtime import workflows as workflows_module
from runtime.api import RuntimeConfig
from runtime.permissions import RuntimePrincipal
from runtime.rest_integrations import (
    RestActionExecutor,
    RestConnectionError,
    RestIntegrationError,
    RestResponse,
    parse_https_origin,
)
from runtime.schema import apply_schema
from runtime.workflow_queue import _effects
from runtime.workflows import WorkflowExecutor
from studio.app import create_app
from tests.test_rest_integrations import rest_manifest

ADMIN = RuntimePrincipal(role="admin", user_id="u-admin")


class _WorkerCrash(BaseException):
    """Stands in for the worker process dying (not handled by the executor)."""


@pytest.fixture(params=["sqlite", "postgresql"])
def engine(request) -> Iterator[Engine]:
    if request.param == "postgresql":
        yield request.getfixturevalue("postgres_engine")
        return
    database = create_engine(
        "sqlite+pysqlite:///:memory:",
        future=True,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    try:
        yield database
    finally:
        database.dispose()


@pytest.fixture
def blueprint() -> Blueprint:
    return Blueprint(
        meta=BlueprintMeta(name="Unknown effects"),
        roles=[Role(name="admin", label="Administrator", admin=True)],
        workflows=[
            Workflow(
                id="send_invoice",
                name="Wyślij fakturę",
                trigger=WorkflowTrigger(event="manual"),
                steps=[
                    {
                        "type": "integration_call",
                        "integration": "mailer",
                        "payload": {"to": "klient@example.test"},
                    }
                ],
            )
        ],
    )


class _Mailer:
    """Synthetic provider; each call that returns is one delivered message."""

    def __init__(self, *, deduplicates: bool = False, failures: list[Exception] | None = None):
        self.calls: list[str] = []
        self.workflow_retry_safe = deduplicates
        self.failures = list(failures or [])

    def __call__(self, payload, principal, *, idempotency_key, timeout_seconds):
        self.calls.append(idempotency_key)
        if self.failures:
            raise self.failures.pop(0)
        return {"message_id": f"msg-{len(self.calls)}"}


def _setup(blueprint: Blueprint, engine: Engine, mailer: _Mailer):
    apply_schema(engine, blueprint)
    executor = WorkflowExecutor(blueprint, engine, integrations={"mailer": mailer})
    now = datetime.now(UTC).replace(microsecond=0)
    with engine.begin() as connection:
        job_id = executor.queue.enqueue(
            connection,
            event="manual",
            entity=None,
            record=None,
            role=ADMIN.role,
            user_id=ADMIN.user_id,
            workflow_ids=["send_invoice"],
            blueprint_fingerprint=executor.fingerprint,
            now=now,
        )
    assert job_id is not None
    return executor, job_id, now


def _crash_before_result_is_recorded(monkeypatch) -> None:
    """The provider returned, then the worker died before writing the result."""

    def crash(*_args, **_kwargs):
        raise _WorkerCrash("killed after provider success")

    monkeypatch.setattr(workflows_module, "complete_workflow_effect", crash)


def _effect_rows(engine: Engine) -> list:
    with engine.connect() as connection:
        return connection.execute(
            select(_effects.c.idempotency_key, _effects.c.completed)
        ).all()


def _client(blueprint: Blueprint, engine: Engine) -> TestClient:
    return TestClient(
        create_app(
            RuntimeConfig(
                blueprint,
                engine,
                principal_dependency=lambda: ADMIN,
                migrate_on_startup=False,
            )
        )
    )


def test_crash_after_provider_success_is_not_repeated_and_needs_operator(
    blueprint, engine, monkeypatch
):
    mailer = _Mailer()
    executor, job_id, now = _setup(blueprint, engine, mailer)
    with monkeypatch.context() as patch:
        _crash_before_result_is_recorded(patch)
        with pytest.raises(_WorkerCrash):
            executor.run_next_job(now=now)
    assert len(mailer.calls) == 1
    assert _effect_rows(engine) == [(mailer.calls[0], False)]

    after_lease = now + timedelta(seconds=executor.queue.lease_seconds + 1)
    recovered = WorkflowExecutor(blueprint, engine, integrations={"mailer": mailer})
    result = recovered.run_next_job(now=after_lease)

    # The message may already be delivered: no second call, no automatic retry.
    assert result is not None and result["status"] == "failed"
    assert len(mailer.calls) == 1
    [job] = recovered.queue.list_jobs()
    assert job["id"] == job_id and job["status"] == "failed"
    assert job["unknown_effects"] == 1
    assert "nieznany" in job["last_error"]
    # The terminal job is not picked up again by later worker passes.
    assert recovered.run_next_job(now=after_lease + timedelta(hours=1)) is None


def test_manual_retry_requires_explicit_confirmation_of_unknown_effect(
    blueprint, engine, monkeypatch
):
    mailer = _Mailer()
    executor, job_id, now = _setup(blueprint, engine, mailer)
    with monkeypatch.context() as patch:
        _crash_before_result_is_recorded(patch)
        with pytest.raises(_WorkerCrash):
            executor.run_next_job(now=now)
    after_lease = now + timedelta(seconds=executor.queue.lease_seconds + 1)
    assert executor.run_next_job(now=after_lease)["status"] == "failed"
    client = _client(blueprint, engine)

    refused = client.post(f"/api/runtime/workflows/jobs/{job_id}/retry")
    assert refused.status_code == 409
    assert "confirm_unknown_effects" in refused.json()["detail"]
    assert client.get("/api/runtime/workflows/jobs").json()["items"][0]["status"] == "failed"
    assert len(mailer.calls) == 1

    accepted = client.post(
        f"/api/runtime/workflows/jobs/{job_id}/retry", json={"confirm_unknown_effects": True}
    )
    assert accepted.status_code == 200
    assert accepted.json() == {"job_id": job_id, "status": "pending"}
    assert executor.run_next_job()["status"] == "completed"

    # The operator accepted a possible duplicate: the provider was called once more,
    # with the same key, and the result is now recorded.
    assert len(mailer.calls) == 2 and mailer.calls[0] == mailer.calls[1]
    assert _effect_rows(engine) == [(mailer.calls[0], True)]
    [job] = executor.queue.list_jobs()
    assert job["status"] == "completed" and job["unknown_effects"] == 0


def test_manual_retry_of_recorded_effect_replays_without_confirmation(blueprint, engine):
    """A failed job whose call result was recorded is retried without repeating it."""
    blueprint = blueprint.model_copy(
        update={
            "workflows": [
                Workflow(
                    id="send_invoice",
                    name="Wyślij fakturę",
                    trigger=WorkflowTrigger(event="manual"),
                    steps=[
                        {
                            "type": "integration_call",
                            "integration": "mailer",
                            "payload": {"to": "klient@example.test"},
                        },
                        {"type": "integration_call", "integration": "audit", "payload": {}},
                    ],
                )
            ]
        }
    )
    mailer = _Mailer()
    audit = _Mailer(failures=[RestIntegrationError("synthetic permanent failure")])
    audit.failures[0].workflow_effect_not_performed = True
    apply_schema(engine, blueprint)
    executor = WorkflowExecutor(
        blueprint, engine, integrations={"mailer": mailer, "audit": audit}
    )
    with engine.begin() as connection:
        job_id = executor.queue.enqueue(
            connection,
            event="manual",
            entity=None,
            record=None,
            role=ADMIN.role,
            user_id=ADMIN.user_id,
            workflow_ids=["send_invoice"],
            blueprint_fingerprint=executor.fingerprint,
        )
    assert executor.run_next_job()["status"] == "failed"
    [job] = executor.queue.list_jobs()
    assert job["unknown_effects"] == 0

    response = _client(blueprint, engine).post(f"/api/runtime/workflows/jobs/{job_id}/retry")
    assert response.status_code == 200
    assert executor.run_next_job()["status"] == "completed"
    assert len(mailer.calls) == 1  # replayed from the recorded result
    assert len(audit.calls) == 2


def test_deduplicating_provider_is_retried_with_same_key_after_crash(
    blueprint, engine, monkeypatch
):
    mailer = _Mailer(deduplicates=True)
    executor, _job_id, now = _setup(blueprint, engine, mailer)
    with monkeypatch.context() as patch:
        _crash_before_result_is_recorded(patch)
        with pytest.raises(_WorkerCrash):
            executor.run_next_job(now=now)

    after_lease = now + timedelta(seconds=executor.queue.lease_seconds + 1)
    assert executor.run_next_job(now=after_lease)["status"] == "completed"
    assert len(mailer.calls) == 2 and mailer.calls[0] == mailer.calls[1]
    assert _effect_rows(engine) == [(mailer.calls[0], True)]


def test_timeout_of_non_deduplicating_provider_is_unknown_not_retried(blueprint, engine):
    mailer = _Mailer(failures=[TimeoutError("synthetic read timeout")])
    executor, _job_id, now = _setup(blueprint, engine, mailer)

    result = executor.run_next_job(now=now)

    # Before ENG-04 this was "pending" and the next attempt sent a second message.
    assert result["status"] == "failed"
    assert result["runs"][0]["retryable"] is False
    [job] = executor.queue.list_jobs()
    assert job["unknown_effects"] == 1
    assert "TimeoutError" in job["last_error"]
    assert executor.run_next_job(now=now + timedelta(hours=2)) is None
    assert len(mailer.calls) == 1


def test_timeout_of_deduplicating_provider_keeps_automatic_retry(blueprint, engine):
    mailer = _Mailer(deduplicates=True, failures=[TimeoutError("synthetic read timeout")])
    executor, _job_id, now = _setup(blueprint, engine, mailer)

    assert executor.run_next_job(now=now)["status"] == "pending"
    assert executor.run_next_job(now=now + timedelta(hours=2))["status"] == "completed"
    assert len(mailer.calls) == 2 and mailer.calls[0] == mailer.calls[1]


def test_error_flagged_not_performed_drops_marker_and_retries(blueprint, engine):
    mailer = _Mailer(failures=[RestConnectionError("synthetic connect refused")])
    executor, _job_id, now = _setup(blueprint, engine, mailer)

    assert executor.run_next_job(now=now)["status"] == "pending"
    assert _effect_rows(engine) == []
    assert executor.run_next_job(now=now + timedelta(hours=2))["status"] == "completed"
    assert len(mailer.calls) == 2


def test_lost_result_write_turns_into_unknown_outcome(blueprint, engine, monkeypatch):
    mailer = _Mailer()
    executor, _job_id, now = _setup(blueprint, engine, mailer)

    def database_down(*_args, **_kwargs):
        raise OperationalError("UPDATE effects", {}, Exception("synthetic outage"))

    with monkeypatch.context() as patch:
        patch.setattr(workflows_module, "complete_workflow_effect", database_down)
        # A database error is retryable, so the job is scheduled again ...
        assert executor.run_next_job(now=now)["status"] == "pending"
    # ... but the retry must not send a second message.
    assert executor.run_next_job(now=now + timedelta(hours=2))["status"] == "failed"
    assert len(mailer.calls) == 1
    assert executor.queue.list_jobs()[0]["unknown_effects"] == 1


# --- REST provider declarations -------------------------------------------------------


def _post_manifest(**rest_overrides):
    rest = {"method": "POST", "path": "/orders", "body_fields": {"item": "item_id"}}
    rest.update(rest_overrides)
    return rest_manifest(action={"id": "create_order", "outputs": [], "rest": rest})


def _rest_executor(manifest, status: int = 201) -> RestActionExecutor:
    return RestActionExecutor(
        manifest,
        manifest.actions[0],
        parse_https_origin("https://api.example.test"),
        lambda _name: {"token": "synthetic"},
        transport=lambda *_args: RestResponse(status, b"{}"),
        address_resolver=lambda _host, _port: ("93.184.216.34",),
    )


def test_rest_retry_safety_follows_method_and_manifest_declaration():
    assert _rest_executor(rest_manifest(), 200).workflow_retry_safe is True  # GET
    assert _rest_executor(_post_manifest()).workflow_retry_safe is False
    declared = _post_manifest(deduplicates_idempotency_key=True)
    assert _rest_executor(declared).workflow_retry_safe is True
    with pytest.raises(ValidationError):
        rest_manifest(
            action={
                "rest": {
                    "method": "GET",
                    "path": "/items/{item_id}",
                    "response_fields": {"title": "/data/title"},
                    "deduplicates_idempotency_key": True,
                }
            }
        )


def test_rest_declaration_keeps_existing_manifest_fingerprints():
    plain = _post_manifest()
    explicit_false = _post_manifest(deduplicates_idempotency_key=False)
    declared = _post_manifest(deduplicates_idempotency_key=True)
    assert IntegrationRegistry.fingerprint(plain) == IntegrationRegistry.fingerprint(
        explicit_false
    )
    assert "deduplicates_idempotency_key" not in str(
        plain.model_dump(mode="json", exclude_defaults=True)
    )
    assert IntegrationRegistry.fingerprint(declared) != IntegrationRegistry.fingerprint(plain)


@pytest.mark.parametrize("status", [400, 404, 409, 422, 429, 500, 503])
def test_rest_http_error_after_sending_is_unknown_by_default(status):
    # A response proves the request reached the provider. Without a documented
    # guarantee the provider may have acted before answering, even with 4xx.
    executor = _rest_executor(_post_manifest(), status)
    with pytest.raises(RestIntegrationError) as caught:
        executor({"item_id": "42", "_connection_name": "sandbox"}, ADMIN, idempotency_key="k")
    assert getattr(caught.value, "workflow_effect_not_performed", False) is False


@pytest.mark.parametrize(
    ("status", "not_performed"),
    [(400, True), (422, True), (409, False), (429, False), (500, False)],
)
def test_rest_only_declared_statuses_mean_not_performed(status, not_performed):
    manifest = _post_manifest(not_performed_statuses=[400, 422])
    executor = _rest_executor(manifest, status)
    with pytest.raises(RestIntegrationError) as caught:
        executor({"item_id": "42", "_connection_name": "sandbox"}, ADMIN, idempotency_key="k")
    assert getattr(caught.value, "workflow_effect_not_performed", False) is not_performed


@pytest.mark.parametrize("statuses", [[399], [500], [200], [400, 400], [True]])
def test_rest_not_performed_statuses_accept_only_distinct_4xx(statuses):
    with pytest.raises(ValidationError):
        _post_manifest(not_performed_statuses=statuses)


def test_rest_not_performed_declaration_keeps_existing_fingerprints():
    plain = _post_manifest()
    assert IntegrationRegistry.fingerprint(plain) == IntegrationRegistry.fingerprint(
        _post_manifest(not_performed_statuses=[])
    )
    assert IntegrationRegistry.fingerprint(plain) != IntegrationRegistry.fingerprint(
        _post_manifest(not_performed_statuses=[400])
    )


def _rest_error_for(manifest, status: int) -> RestIntegrationError:
    with pytest.raises(RestIntegrationError) as caught:
        _rest_executor(manifest, status)(
            {"item_id": "42", "_connection_name": "sandbox"}, ADMIN, idempotency_key="k"
        )
    return caught.value


def test_undeclared_rest_4xx_in_workflow_is_unknown_and_not_retried(blueprint, engine):
    mailer = _Mailer(failures=[_rest_error_for(_post_manifest(), 409)])
    executor, _job_id, now = _setup(blueprint, engine, mailer)

    result = executor.run_next_job(now=now)

    assert result["status"] == "failed"
    [job] = executor.queue.list_jobs()
    assert job["unknown_effects"] == 1
    assert executor.run_next_job(now=now + timedelta(hours=2)) is None
    assert len(mailer.calls) == 1


def test_declared_rest_4xx_in_workflow_keeps_normal_failure_handling(blueprint, engine):
    declared = _post_manifest(not_performed_statuses=[409])
    mailer = _Mailer(failures=[_rest_error_for(declared, 409)])
    executor, _job_id, now = _setup(blueprint, engine, mailer)

    executor.run_next_job(now=now)

    # Documented as "nothing was done": no unresolved marker for the operator.
    assert _effect_rows(engine) == []
    [job] = executor.queue.list_jobs()
    assert job.get("unknown_effects", 0) == 0


def test_rest_failure_before_sending_is_flagged_not_performed():
    calls = []

    def transport(*args):
        calls.append(args)
        return RestResponse(201, b"{}")

    manifest = _post_manifest()
    executor = RestActionExecutor(
        manifest,
        manifest.actions[0],
        parse_https_origin("https://api.example.test"),
        lambda _name: {"token": "synthetic"},
        transport=transport,
        address_resolver=lambda _host, _port: ("93.184.216.34",),
    )
    with pytest.raises(RestIntegrationError) as caught:
        executor({"item_id": "42"}, ADMIN, idempotency_key="k")  # no connection alias
    assert calls == []
    assert caught.value.workflow_effect_not_performed is True


def test_rest_transport_failure_after_sending_is_not_flagged():
    def transport(*_args):
        raise OSError("synthetic reset after the request was written")

    manifest = _post_manifest()
    executor = RestActionExecutor(
        manifest,
        manifest.actions[0],
        parse_https_origin("https://api.example.test"),
        lambda _name: {"token": "synthetic"},
        transport=transport,
        address_resolver=lambda _host, _port: ("93.184.216.34",),
    )
    with pytest.raises(RestIntegrationError) as caught:
        executor({"item_id": "42", "_connection_name": "sandbox"}, ADMIN, idempotency_key="k")
    assert getattr(caught.value, "workflow_effect_not_performed", False) is False
