"""Loopback Runtime with a seeded workflow queue and real account sessions for E2E."""

import hashlib
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi import FastAPI
from sqlalchemy import create_engine
from sqlalchemy.engine import URL

from core.blueprint import Blueprint, BlueprintMeta, Role
from runtime.api import RuntimeConfig, create_runtime_router, prepare_runtime
from runtime.auth import LegacyCredential, RuntimeAuthManager
from runtime.workflow_queue import WorkflowJobQueue, _jobs, claim_workflow_effect
from studio.runtime_ui import RuntimeUIFiles


def create_app() -> FastAPI:
    blueprint = Blueprint(
        meta=BlueprintMeta(name="Kolejka testowa"),
        roles=[
            Role(name="admin", label="Administrator", admin=True),
            Role(name="reader", label="Czytelnik"),
        ],
    )
    database = URL.create("sqlite+pysqlite", database=os.environ["BS_E2E_WORKFLOW_QUEUE_DB"])
    engine = create_engine(database)
    token = os.environ["BS_E2E_WORKFLOW_QUEUE_BOOTSTRAP"]
    auth = RuntimeAuthManager(
        engine,
        blueprint,
        [LegacyCredential(hashlib.sha256(token.encode()).hexdigest(), "admin", "e2e-legacy")],
        secure_cookies=False,
    )
    config = RuntimeConfig(
        blueprint,
        engine,
        principal_dependency=auth.principal_from_request,
        auth_manager=auth,
    )
    prepare_runtime(config)
    queue = WorkflowJobQueue(engine)
    statuses = ["completed"] * 19 + ["pending", "running", "completed", "failed", "failed"]
    with engine.begin() as connection:
        for day, status in enumerate(statuses, 1):
            created = datetime(2026, 1, day, 12, tzinfo=UTC)
            job_id = queue.enqueue(
                connection,
                event="record.created",
                entity="contact",
                record={"id": day, "name": "synthetic-queue-body"},
                role="admin",
                user_id="e2e-worker",
                workflow_ids=["synthetic_workflow"],
                blueprint_fingerprint="e2e-only",
                trigger_params={"note": "synthetic-queue-parameters"},
                now=created,
            )
            after = created + timedelta(minutes=5)
            connection.execute(
                _jobs.update().where(_jobs.c.id == job_id).values(
                    status=status,
                    attempts=2 if status == "failed" else int(status != "pending"),
                    heartbeat_at=after if status == "running" else None,
                    completed_at=after if status == "completed" else None,
                    dead_lettered_at=after if status == "failed" else None,
                    last_error="Authorization: Bearer synthetic-job-token" if day == 24 else None,
                )
            )
            if day == 24:
                claim_workflow_effect(
                    connection,
                    idempotency_key=f"workflow-job:{job_id}:e2e",
                    operation="synthetic-integration",
                )

    app = FastAPI()
    app.include_router(create_runtime_router(config))
    ui = Path(__file__).resolve().parents[2] / "frontend" / "apps" / "runtime-ui" / "dist"
    app.mount("/", RuntimeUIFiles(directory=ui, html=True))
    return app


app = create_app()
