"""#242: deliver a stored report snapshot through the existing SMTP provider.

A finished scheduled run queues report.completed workflows in the same transaction,
keyed by the run, and the workflow's SMTP step reuses the durable effect semantics:
retry before any content left, no automatic retry after an unknown outcome. Every
message goes to the local synthetic sink from test_smtp_integrations.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import os
from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.pool import StaticPool

from core.blueprint import (
    Action,
    Blueprint,
    BlueprintMeta,
    Entity,
    EntityField,
    FieldType,
    Page,
    Permission,
    Role,
    Scope,
    ViewNode,
    Workflow,
    WorkflowTrigger,
)
from core.integrations import IntegrationRegistry
from core.loader import load_document
from core.validation import errors
from runtime.permissions import RuntimePrincipal
from runtime.records import RecordStore
from runtime.report_schedules import ReportScheduleManager, report_query_config
from runtime.schema import apply_schema
from runtime.workflows import WorkflowExecutor
from tests import test_smtp_integrations as smtp_tests
from tests.test_smtp_integrations import (
    CREDENTIALS,
    _sender,
    smtp_manifest,
)

# Reuse the local synthetic SMTP sink fixtures (loopback only, throwaway TLS).
no_external_network = smtp_tests.no_external_network
starttls_sink = smtp_tests.starttls_sink
tls_files = smtp_tests.tls_files

OWNER = RuntimePrincipal(role="analyst", user_id="u-analyst")
RECIPIENT = "zarzad@example.test"


@pytest.fixture
def engine(request: pytest.FixtureRequest) -> Iterator[Engine]:
    if os.environ.get("TEST_DATABASE_URL"):
        yield request.getfixturevalue("postgres_engine")
        return
    database = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    try:
        yield database
    finally:
        database.dispose()


def _blueprint(registry: IntegrationRegistry) -> Blueprint:
    manifest = smtp_manifest()
    return Blueprint(
        meta=BlueprintMeta(name="Raporty e-mail"),
        entities=[
            Entity(
                name="deal",
                label="Szansa",
                fields=[
                    EntityField(name="name", label="Nazwa", type=FieldType.TEXT, required=True),
                    EntityField(
                        name="stage",
                        label="Etap",
                        type=FieldType.ENUM,
                        options=["nowa", "wygrana"],
                    ),
                ],
            )
        ],
        roles=[
            Role(name="admin", label="Administrator", admin=True),
            Role(
                name="analyst",
                label="Analityk",
                permissions=[Permission(entity="deal", actions=[Action.READ], scope=Scope.ALL)],
            ),
            Role(name="reader", label="Czytelnik", permissions=[]),
        ],
        pages=[
            Page(
                id="dashboard",
                title="Raporty",
                path="/",
                root=ViewNode(
                    id="root",
                    type="container",
                    children=[
                        ViewNode(
                            id="deals-report",
                            type="report",
                            props={
                                "title": "Szanse wg etapu",
                                "entity": "deal",
                                "group_by": "stage",
                                "aggregate": "count",
                                "show_total": True,
                            },
                        )
                    ],
                ),
            )
        ],
        workflows=[
            Workflow(
                id="mail_deals_report",
                name="Wyślij raport szans",
                trigger=WorkflowTrigger(event="report.completed", report_id="deals-report"),
                steps=[
                    {
                        "type": "integration_call",
                        "integration": manifest.id,
                        "integration_version": manifest.version,
                        "integration_sha256": registry.fingerprint(manifest),
                        "action": "send_message",
                        "connection_name": "office",
                        "payload": {
                            "recipient": RECIPIENT,
                            "subject": {"ref": "trigger.params.report_title"},
                            "text_body": {"ref": "trigger.params.report_text"},
                        },
                    }
                ],
            )
        ],
    )


def _later() -> dt.datetime:
    """Past any retry backoff of a job queued with the real clock."""
    return dt.datetime.now(dt.UTC) + dt.timedelta(hours=3)


class _Setup:
    def __init__(self, engine: Engine, endpoint, tls_files) -> None:
        manifest = smtp_manifest()
        self.registry = IntegrationRegistry(manifests=[manifest])
        self.blueprint = _blueprint(self.registry)
        apply_schema(engine, self.blueprint)
        self.engine = engine
        self.executor = WorkflowExecutor(
            self.blueprint,
            engine,
            integration_actions={
                f"{manifest.id}@{manifest.version}:send_message": _sender(endpoint, tls_files)
            },
            integration_registry=self.registry,
        )
        self.reports = ReportScheduleManager(
            self.blueprint, engine, workflow_enqueuer=self.executor
        )
        store = RecordStore(self.blueprint, engine)
        admin = RuntimePrincipal(role="admin", user_id="u-admin")
        for name, stage in (("A", "nowa"), ("B", "nowa"), ("C", "wygrana")):
            store.create("deal", {"name": name, "stage": stage}, admin)

    def complete_run(self, principal: RuntimePrincipal = OWNER) -> dict:
        page = self.blueprint.pages[0]
        report = page.root.children[0]
        now = dt.datetime(2026, 12, 11, 7, 0, tzinfo=dt.UTC)
        schedule = self.reports.create(
            report_id=report.id,
            page_id=page.id,
            report_config=report_query_config(self.blueprint, page, report),
            principal=principal,
            daily_time="09:00",
            timezone="Europe/Warsaw",
            now=now,
        )
        due = schedule["next_run_at"] + dt.timedelta(seconds=1)
        [run_id] = self.reports.enqueue_due(now=due)
        result = self.reports.run_next(now=due + dt.timedelta(seconds=1))
        return {"run_id": run_id, "status": result["status"], "now": due}

    def jobs(self) -> list[dict]:
        return self.executor.queue.list_jobs()


def test_completed_run_mails_the_stored_snapshot_once(
    engine, starttls_sink, tls_files, caplog
):
    endpoint, state = starttls_sink
    setup = _Setup(engine, endpoint, tls_files)
    caplog.set_level(logging.DEBUG)

    run = setup.complete_run()
    assert run["status"] == "completed"
    [job] = setup.jobs()
    assert job["event"] == "report.completed" and job["status"] == "pending"

    # New records after the run must not change the delivered snapshot.
    RecordStore(setup.blueprint, engine).create(
        "deal", {"name": "D", "stage": "wygrana"}, RuntimePrincipal(role="admin", user_id="u-admin")
    )
    result = setup.executor.run_next_job()
    assert result["status"] == "completed", json.dumps(result, default=str)
    assert len(state.messages) == 1
    assert state.envelopes == [(CREDENTIALS["from_address"], RECIPIENT)]
    body = state.messages[0].decode("utf-8", "replace")
    assert "Szanse wg etapu" in body
    assert "nowa: 2" in body and "wygrana: 1" in body and "Razem: 3" in body

    # A second completion signal for the same run reuses the job; nothing is re-sent.
    with engine.begin() as connection:
        again = setup.executor.enqueue_report_completed(
            connection,
            report_id="deals-report",
            run_id=run["run_id"],
            principal=OWNER,
            params={"report_title": "x", "report_text": "y"},
        )
    assert again == job["id"]
    setup.executor.run_next_job(now=_later())
    assert len(state.messages) == 1

    logged = caplog.text + json.dumps(result, default=str)
    assert "nowa: 2" not in logged
    assert CREDENTIALS["password"] not in logged


def test_unknown_outcome_after_content_is_not_retried(engine, starttls_sink, tls_files):
    endpoint, state = starttls_sink
    state.behaviour = "drop_after_data"
    setup = _Setup(engine, endpoint, tls_files)
    assert setup.complete_run()["status"] == "completed"

    assert setup.executor.run_next_job()["status"] == "failed"
    state.behaviour = "accept"
    assert setup.executor.run_next_job(now=_later()) is None
    [job] = setup.jobs()
    assert job["unknown_effects"] == 1
    assert len(state.messages) == 1  # received once, never sent again automatically


def test_temporary_refusal_before_content_is_retried(engine, starttls_sink, tls_files):
    endpoint, state = starttls_sink
    state.behaviour = "temp_reject_recipient"
    setup = _Setup(engine, endpoint, tls_files)
    assert setup.complete_run()["status"] == "completed"

    assert setup.executor.run_next_job()["status"] == "pending"
    assert state.messages == []
    state.behaviour = "accept"
    assert setup.executor.run_next_job(now=_later())["status"] == "completed"
    assert len(state.messages) == 1
    [job] = setup.jobs()
    assert not job["unknown_effects"]


def test_owner_without_read_or_failed_run_sends_nothing(engine, starttls_sink, tls_files):
    endpoint, state = starttls_sink
    setup = _Setup(engine, endpoint, tls_files)

    # A run the owner cannot read fails before any snapshot exists: no job at all.
    run = setup.complete_run(RuntimePrincipal(role="reader", user_id="u-reader"))
    assert run["status"] == "failed"
    assert setup.jobs() == []

    # READ revoked between the run and the delivery: the job fails, nothing is sent.
    with engine.begin() as connection:
        setup.executor.enqueue_report_completed(
            connection,
            report_id="deals-report",
            run_id=999,
            principal=RuntimePrincipal(role="reader", user_id="u-reader"),
            params={"report_title": "Szanse", "report_text": "tajne"},
        )
    result = setup.executor.run_next_job()
    assert result["status"] == "failed"
    assert state.messages == [] and state.envelopes == []


# --- Blueprint contract ------------------------------------------------------------


def _document() -> dict:
    registry = IntegrationRegistry(manifests=[smtp_manifest()])
    return _blueprint(registry).model_dump(mode="json", exclude_none=True)


def _messages(document: dict) -> list[str]:
    return [problem.message for problem in errors(load_document(document).problems)]


def test_report_completed_trigger_contract():
    document = _document()
    assert _messages(document) == []

    trigger = document["workflows"][0]["trigger"]
    trigger["report_id"] = "missing-report"
    assert any("istniejący raport" in item for item in _messages(document))
    trigger["report_id"] = "deals-report"

    document["workflows"][0]["run_as_role"] = "admin"
    assert any("run_as_role" in item for item in _messages(document))
    del document["workflows"][0]["run_as_role"]

    trigger["entity"] = "deal"
    assert any("report.completed nie może" in item for item in _messages(document))
    del trigger["entity"]

    payload = document["workflows"][0]["steps"][0]["payload"]
    payload["subject"] = {"ref": "trigger.params.secret"}
    assert any("'secret' nie jest zadeklarowany" in item for item in _messages(document))
    payload["subject"] = {"ref": "trigger.params.report_title"}

    document["workflows"].append(
        {
            "id": "manual_flow",
            "name": "Ręczny",
            "trigger": {"event": "manual", "report_id": "deals-report"},
            "steps": [{"type": "set_variable", "name": "x", "value": 1}],
        }
    )
    assert any("report_id jest dozwolone tylko" in item for item in _messages(document))
