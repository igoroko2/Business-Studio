"""Read-only license mode must block every Runtime write path without side effects.

Synthetic data only: an in-memory SQLite database, a freshly generated signing key and
local webhook secrets. For each write path the test compares a snapshot of every database
table before and after the refused request, so a 423 answer that still left a record,
a queued job, a webhook receipt or an audit row behind would fail.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from datetime import timedelta

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient
from sqlalchemy import MetaData, create_engine, select
from sqlalchemy.engine import Engine
from sqlalchemy.pool import StaticPool

from core.blueprint import (
    Blueprint,
    BlueprintMeta,
    Entity,
    EntityField,
    FieldType,
    Role,
    Workflow,
    WorkflowParameter,
    WorkflowTrigger,
)
from runtime.api import RuntimeConfig
from runtime.licensing import LicenseManager, TrustedKey, TrustStore
from runtime.permissions import RuntimePrincipal
from runtime.records import RecordStore
from runtime.schema import apply_schema
from runtime.webhooks import InboundWebhookConfig
from runtime.workflows import WorkflowExecutor
from studio.app import _workflow_scheduler_loop, create_app
from tests.test_licensing import KEY_ID, NOW, Issuer, manager_for, raw_public, sign_license
from tests.test_webhooks import SECRET, signed_headers

WEBHOOK_ID = "customer_hook"
ADMIN = RuntimePrincipal(role="admin", user_id="u-admin")
CSV = b"name\nImport A\nImport B\n"
CSV_PARAMS = {"format": "csv", "mapping": json.dumps({"name": "name"})}


@pytest.fixture
def issuer() -> Issuer:
    private_key = Ed25519PrivateKey.generate()
    return Issuer(private_key, TrustStore([TrustedKey(KEY_ID, raw_public(private_key), "active")]))


@pytest.fixture
def engine() -> Iterator[Engine]:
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
    create_customer = {
        "type": "create_record",
        "entity": "customer",
        "values": {"name": "Z workflow"},
    }
    return Blueprint(
        meta=BlueprintMeta(name="License gates"),
        entities=[
            Entity(
                name="customer",
                label="Klient",
                fields=[EntityField(name="name", label="Nazwa", type=FieldType.TEXT)],
            )
        ],
        roles=[Role(name="admin", label="Administrator", admin=True)],
        workflows=[
            Workflow(
                id="manual_create",
                name="Ręczne utworzenie klienta",
                trigger=WorkflowTrigger(event="manual"),
                steps=[create_customer],
            ),
            Workflow(
                id="hook_create",
                name="Klient z webhooka",
                trigger=WorkflowTrigger(
                    event="webhook",
                    webhook_id=WEBHOOK_ID,
                    parameters=[
                        WorkflowParameter(name="customer_name", label="Nazwa", type="text")
                    ],
                ),
                run_as_role="admin",
                steps=[
                    {
                        "type": "create_record",
                        "entity": "customer",
                        "values": {"name": {"ref": "trigger.params.customer_name"}},
                    }
                ],
            ),
            Workflow(
                id="on_customer_created",
                name="Po utworzeniu klienta",
                trigger=WorkflowTrigger(event="record.created", entity="customer"),
                steps=[{"type": "set_variable", "name": "seen", "value": "yes"}],
            ),
            Workflow(
                id="scheduled_create",
                name="Zaplanowane utworzenie klienta",
                trigger=WorkflowTrigger(event="scheduled", interval_seconds=60),
                run_as_role="admin",
                steps=[create_customer],
            ),
        ],
    )


def _expired(issuer: Issuer) -> LicenseManager:
    manager = manager_for(issuer, sign_license(issuer, expires_at=NOW - timedelta(days=16)))
    assert manager.current_status().read_only is True
    return manager


def _active(issuer: Issuer) -> LicenseManager:
    manager = manager_for(issuer, sign_license(issuer, expires_at=NOW + timedelta(days=365)))
    assert manager.current_status().read_only is False
    return manager


def _snapshot(engine: Engine) -> dict[str, list[tuple]]:
    """Every row of every table; any write would change it."""
    metadata = MetaData()
    metadata.reflect(engine)
    with engine.connect() as connection:
        return {
            name: sorted(
                (tuple(row) for row in connection.execute(select(table))),
                key=repr,
            )
            for name, table in sorted(metadata.tables.items())
        }


def _seed(blueprint: Blueprint, engine: Engine) -> int:
    """One existing record and one failed job, created directly (not through the API)."""
    apply_schema(engine, blueprint)
    executor = WorkflowExecutor(blueprint, engine)
    RecordStore(blueprint, engine).create("customer", {"name": "Istniejący"}, ADMIN)
    with engine.begin() as connection:
        job_id = executor.queue.enqueue(
            connection,
            event="record.created",
            entity="customer",
            record={"id": 1, "name": "Istniejący"},
            role="admin",
            user_id=ADMIN.user_id,
            workflow_ids=["on_customer_created"],
            blueprint_fingerprint=executor.fingerprint,
        )
    claimed = executor.queue.claim(worker_id="seed")
    assert claimed is not None
    assert executor.queue.fail_or_retry(claimed, "seed", "trwale", retryable=False) == "failed"
    return job_id


def _app(blueprint: Blueprint, engine: Engine, manager: LicenseManager):
    return create_app(
        RuntimeConfig(
            blueprint=blueprint,
            engine=engine,
            principal_dependency=lambda: ADMIN,
            migrate_on_startup=False,
            license_manager=manager,
            inbound_webhooks={WEBHOOK_ID: InboundWebhookConfig(secret=SECRET)},
        ),
        serve_builder_ui=False,
    )


def _write_requests(job_id: int, digest: str) -> list[tuple[str, str, dict]]:
    webhook_body = json.dumps({"customer_name": "Z webhooka"}).encode()
    return [
        ("POST", "/api/runtime/customer", {"json": {"name": "Nowy"}}),
        ("PATCH", "/api/runtime/customer/1", {"json": {"name": "Zmieniony"}}),
        ("DELETE", "/api/runtime/customer/1", {}),
        (
            "POST",
            "/api/runtime/customer/import/commit",
            {
                "params": {**CSV_PARAMS, "expected_digest": digest},
                "content": CSV,
                "headers": {"Content-Type": "text/csv"},
            },
        ),
        ("POST", "/api/runtime/workflows/manual_create/run", {}),
        ("POST", f"/api/runtime/workflows/jobs/{job_id}/retry", {}),
        (
            "POST",
            f"/api/runtime/webhooks/{WEBHOOK_ID}",
            {"content": webhook_body, "headers": signed_headers(webhook_body)},
        ),
        (
            "POST",
            "/api/runtime/reports/schedules",
            {"json": {"report_id": "r", "page_id": "p", "daily_time": "09:00"}},
        ),
        ("DELETE", "/api/runtime/reports/schedules/1", {}),
    ]


@pytest.mark.parametrize("root_path", ["", "/prefix"])
def test_read_only_license_refuses_every_write_path_without_side_effects(
    issuer, blueprint, engine, root_path
):
    job_id = _seed(blueprint, engine)
    app = _app(blueprint, engine, _expired(issuer))

    # root_path mimics ``uvicorn --root-path``: routing strips it, so the gate must too.
    with TestClient(app, root_path=root_path) as client:
        preview = client.post(
            f"{root_path}/api/runtime/customer/import/preview",
            params=CSV_PARAMS,
            content=CSV,
            headers={"Content-Type": "text/csv"},
        )
        assert preview.status_code == 200, preview.text
        before = _snapshot(engine)

        for method, path, kwargs in _write_requests(job_id, preview.json()["digest"]):
            response = client.request(method, f"{root_path}{path}", **kwargs)
            assert response.status_code == 423, (method, path, response.status_code)
            assert _snapshot(engine) == before, (method, path)

        # Reads stay available in read-only mode.
        assert client.get(f"{root_path}/api/runtime/customer").status_code == 200
        assert client.get(f"{root_path}/api/runtime/workflows/jobs").status_code == 200


def test_renewed_license_reopens_the_same_write_paths(issuer, blueprint, engine):
    """Control: the requests above are refused by the license gate, not by anything else."""
    job_id = _seed(blueprint, engine)
    app = _app(blueprint, engine, _expired(issuer))
    with TestClient(app) as client:
        assert client.post("/api/runtime/customer", json={"name": "Nowy"}).status_code == 423
        renewed = sign_license(
            issuer, expires_at=NOW + timedelta(days=365), license_id="license-renewed"
        )
        assert client.post("/api/runtime/license", json=renewed).status_code == 200

        assert client.post("/api/runtime/customer", json={"name": "Nowy"}).status_code == 201
        assert client.patch("/api/runtime/customer/1", json={"name": "Zm"}).status_code == 200
        preview = client.post(
            "/api/runtime/customer/import/preview",
            params=CSV_PARAMS,
            content=CSV,
            headers={"Content-Type": "text/csv"},
        ).json()
        commit = client.post(
            "/api/runtime/customer/import/commit",
            params={**CSV_PARAMS, "expected_digest": preview["digest"]},
            content=CSV,
            headers={"Content-Type": "text/csv"},
        )
        assert commit.status_code == 200, commit.text
        assert client.post("/api/runtime/workflows/manual_create/run").status_code == 200
        assert client.post(f"/api/runtime/workflows/jobs/{job_id}/retry").status_code == 200
        body = json.dumps({"customer_name": "Z webhooka"}).encode()
        webhook = client.post(
            f"/api/runtime/webhooks/{WEBHOOK_ID}", content=body, headers=signed_headers(body)
        )
        assert webhook.status_code == 202, webhook.text
        assert client.delete("/api/runtime/customer/1").status_code == 204


class _ReportSchedulerSpy:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def enqueue_due(self) -> None:
        self.calls.append("enqueue_due")

    def run_next(self) -> None:
        self.calls.append("run_next")


def _run_scheduler_once(executor, manager, reports) -> None:
    async def scenario() -> None:
        task = asyncio.create_task(_workflow_scheduler_loop(executor, manager, None, reports))
        await asyncio.sleep(0.3)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(scenario())


def test_read_only_license_stops_scheduler_jobs_and_integrations(issuer, blueprint, engine):
    """Scheduled workflows, queued jobs (where integration actions run) and report runs."""
    apply_schema(engine, blueprint)
    executor = WorkflowExecutor(blueprint, engine)
    with engine.begin() as connection:
        executor.queue.enqueue(
            connection,
            event="record.created",
            entity="customer",
            record={"id": 1, "name": "Synthetic"},
            role="admin",
            user_id=ADMIN.user_id,
            workflow_ids=["on_customer_created"],
            blueprint_fingerprint=executor.fingerprint,
        )
    executor.run_due_schedules = _spy(executor.run_due_schedules, calls := [])
    executor.run_next_job = _spy(executor.run_next_job, calls)
    reports = _ReportSchedulerSpy()
    before = _snapshot(engine)

    _run_scheduler_once(executor, _expired(issuer), reports)

    assert calls == []
    assert reports.calls == []
    assert _snapshot(engine) == before
    assert [job["status"] for job in executor.queue.list_jobs()] == ["pending"]

    # Control: the same loop does run the queue once the license is active.
    _run_scheduler_once(executor, _active(issuer), reports)
    assert calls[:2] == ["run_due_schedules", "run_next_job"]
    assert reports.calls[:2] == ["enqueue_due", "run_next"]
    assert [job["status"] for job in executor.queue.list_jobs()] == ["completed"]


def _spy(method, calls: list[str]):
    def wrapper(*args, **kwargs):
        calls.append(method.__name__)
        return method(*args, **kwargs)

    return wrapper
