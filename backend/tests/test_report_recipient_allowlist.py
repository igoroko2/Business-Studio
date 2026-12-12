"""#242 decision: report snapshots are e-mailed only to deployment-approved recipients.

The deployment administrator keeps groups of addresses in a private host file; a
schedule owner picks only groups granted to the owner's role. The backend checks
the choice on create and on every edit, re-checks it at completion and right before
the SMTP call, and audits changes and queued deliveries. READ access alone (a
schedule without groups) never sends anything. Only the local synthetic SMTP sink.
"""

from __future__ import annotations

import datetime as dt
import json
import os
from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core.integrations import IntegrationRegistry
from runtime.api import RuntimeConfig, create_runtime_router
from runtime.permissions import RuntimePrincipal
from runtime.report_recipients import (
    RecipientNotAllowed,
    ReportRecipientAllowlist,
    load_report_recipients,
)
from runtime.schema import apply_schema
from tests import test_report_snapshot_delivery as delivery
from tests.test_report_snapshot_delivery import (
    GROUP,
    OWNER,
    RECIPIENT,
    _blueprint,
    _mail_workflow,
    _Setup,
)
from tests.test_smtp_integrations import smtp_manifest

engine = delivery.engine
no_external_network = delivery.no_external_network
starttls_sink = delivery.starttls_sink
tls_files = delivery.tls_files

ADMIN = RuntimePrincipal(role="admin", user_id="u-admin")
OTHER_ANALYST = RuntimePrincipal(role="analyst", user_id="u-other")
SECOND = "zarzad2@example.test"


def _bp():
    return _blueprint(IntegrationRegistry(manifests=[smtp_manifest()]))


def _document(**overrides) -> dict:
    group = {
        "id": GROUP,
        "label": "Zarząd",
        "addresses": [RECIPIENT],
        "roles": ["analyst"],
        **overrides,
    }
    return {"version": 1, "groups": [group]}


# --- the deployment's list ---------------------------------------------------------


def test_allowlist_grants_groups_by_role_only():
    allowlist = ReportRecipientAllowlist.from_document(_document(), _bp())
    assert [group.id for group in allowlist.groups_for_role("analyst")] == [GROUP]
    assert allowlist.groups_for_role("reader") == []
    assert allowlist.resolve([GROUP], "analyst") == [(GROUP, RECIPIENT)]
    for group_ids, role in (([GROUP], "reader"), (["unknown"], "analyst")):
        with pytest.raises(RecipientNotAllowed):
            allowlist.resolve(group_ids, role)


@pytest.mark.parametrize(
    "document",
    [
        {"version": 2, "groups": []},
        {"version": "1", "groups": []},
        {"version": 1, "groups": [], "extra": True},
        {"version": 1},
        _document(addresses=["zarzad@example.test\r\nRCPT TO:<x@example.test>"]),
        _document(addresses=["Zarząd <zarzad@example.test>"]),
        _document(addresses=["zarzad@localhost"]),
        _document(addresses=["a..b@example.test"]),
        _document(addresses=[]),
        _document(addresses=[f"u{index}@example.test" for index in range(51)]),
        _document(addresses=[RECIPIENT, RECIPIENT.upper()]),
        _document(roles=[]),
        _document(roles=["ghost"]),
        _document(id="bad id"),
        _document(label=" "),
        {"version": 1, "groups": [_document()["groups"][0]] * 2},
    ],
)
def test_invalid_or_empty_group_configuration_is_rejected(document):
    with pytest.raises(ValueError) as error:
        ReportRecipientAllowlist.from_document(document, _bp())
    assert "example.test" not in str(error.value)


def _private(path) -> None:
    path.chmod(0o640)
    if os.name != "nt" and os.geteuid() == 0:
        os.chown(path, -1, 1)  # the loader requires a private, non-root group


def test_loader_is_fail_closed_and_never_echoes_addresses(tmp_path):
    assert load_report_recipients(None, _bp()) is None  # no file: delivery is off
    path = tmp_path / "report-recipients.json"
    path.write_text(json.dumps({"version": 1, "groups": []}), encoding="utf-8")
    _private(path)
    empty = load_report_recipients(path, _bp(), config_root=tmp_path)
    assert empty is not None and empty.groups_for_role("analyst") == []

    path.write_text(json.dumps(_document(addresses=["zly adres@example.test"])), "utf-8")
    _private(path)
    with pytest.raises(RuntimeError, match="bezpiecznie odczytać") as error:
        load_report_recipients(path, _bp(), config_root=tmp_path)
    assert "example.test" not in f"{error.value} {error.value.__cause__}"

    if os.name != "nt":
        path.write_text(json.dumps(_document()), encoding="utf-8")
        _private(path)
        link = tmp_path / "link.json"
        link.symlink_to(path)
        with pytest.raises(RuntimeError):
            load_report_recipients(link, _bp(), config_root=tmp_path)
        path.chmod(0o644)
        with pytest.raises(RuntimeError):
            load_report_recipients(path, _bp(), config_root=tmp_path)


# --- schedule API -------------------------------------------------------------------


@pytest.fixture
def api(engine) -> Iterator[tuple[TestClient, dict]]:
    blueprint = _bp()
    apply_schema(engine, blueprint)
    active = {"principal": OWNER}
    app = FastAPI()
    app.include_router(
        create_runtime_router(
            RuntimeConfig(
                blueprint=blueprint,
                engine=engine,
                principal_dependency=lambda: active["principal"],
                integration_registry=IntegrationRegistry(manifests=[smtp_manifest()]),
                report_recipients=ReportRecipientAllowlist.from_document(
                    {
                        "version": 1,
                        "groups": [
                            _document()["groups"][0],
                            {
                                "id": "admins",
                                "label": "Administracja",
                                "addresses": ["admin@example.test"],
                                "roles": ["admin"],
                            },
                        ],
                    },
                    blueprint,
                ),
            )
        )
    )
    with TestClient(app) as client:
        yield client, active


def _create(client: TestClient, groups: list[str]):
    return client.post(
        "/api/runtime/reports/schedules",
        json={
            "report_id": "deals-report",
            "page_id": "dashboard",
            "daily_time": "09:00",
            "timezone": "Europe/Warsaw",
            "recipient_groups": groups,
        },
    )


def test_schedule_accepts_only_groups_granted_to_its_role(api):
    client, active = api
    groups = client.get("/api/runtime/reports/recipient-groups").json()
    assert groups == [{"id": GROUP, "label": "Zarząd", "address_count": 1}]  # no addresses

    assert _create(client, ["admins"]).status_code == 403  # READ alone is not enough
    assert _create(client, ["missing"]).status_code == 403
    assert _create(client, [GROUP, GROUP]).status_code == 422
    assert _create(client, ["bad id"]).status_code == 422
    created = _create(client, [GROUP])
    assert created.status_code == 201, created.text
    schedule = created.json()
    assert schedule["recipient_groups"] == [GROUP]

    path = f"/api/runtime/reports/schedules/{schedule['id']}/recipients"
    assert client.put(path, json={"recipient_groups": ["admins"]}).status_code == 403
    assert client.put(path, json={"recipient_groups": []}).json()["recipient_groups"] == []
    assert client.put(path, json={"recipient_groups": [GROUP]}).status_code == 200

    active["principal"] = OTHER_ANALYST  # not the owner
    assert client.put(path, json={"recipient_groups": []}).status_code == 404
    assert client.get("/api/runtime/reports/delivery-audit").status_code == 403

    # The admin edits on the owner's behalf, but only within the owner's groups.
    active["principal"] = ADMIN
    assert client.put(path, json={"recipient_groups": ["admins"]}).status_code == 403
    audit = client.get(
        "/api/runtime/reports/delivery-audit", params={"schedule_id": schedule["id"]}
    ).json()
    assert [row["event"] for row in audit] == [
        "recipients_changed",
        "recipients_changed",
        "recipients_set",
    ]
    assert audit[0]["recipient_groups"] == [GROUP]
    assert audit[0]["actor_user_id"] == OWNER.user_id
    assert audit[-1]["recipient_groups"] == [GROUP]


def test_without_a_deployment_list_no_recipient_can_be_chosen(engine):
    apply_schema(engine, _bp())
    app = FastAPI()
    app.include_router(
        create_runtime_router(
            RuntimeConfig(blueprint=_bp(), engine=engine, principal_dependency=lambda: OWNER)
        )
    )
    with TestClient(app) as client:
        assert client.get("/api/runtime/reports/recipient-groups").json() == []
        refused = _create(client, [GROUP])
        assert refused.status_code == 403
        assert "nie jest skonfigurowana" in refused.json()["detail"]
        assert _create(client, []).status_code == 201


# --- delivery -----------------------------------------------------------------------


def _audit_events(setup: _Setup) -> list[str]:
    return [row["event"] for row in setup.reports.delivery_audit()]


def test_one_job_per_approved_address_and_audit(engine, starttls_sink, tls_files):
    endpoint, state = starttls_sink
    setup = _Setup(engine, endpoint, tls_files)
    allowlist = ReportRecipientAllowlist.from_document(
        {
            "version": 1,
            "groups": [
                _document(addresses=[RECIPIENT, SECOND])["groups"][0],
                {
                    "id": "copy",
                    "label": "Kopia",
                    "addresses": [SECOND],  # overlaps: delivered once
                    "roles": ["analyst"],
                },
            ],
        },
        setup.blueprint,
    )
    setup.reports.recipient_allowlist = allowlist
    setup.executor.recipient_allowlist = allowlist

    assert setup.complete_run(recipient_groups=[GROUP, "copy"])["status"] == "completed"
    assert len(setup.jobs()) == 2
    for _ in range(2):
        assert setup.executor.run_next_job()["status"] == "completed"
    assert sorted(item[1] for item in state.envelopes) == [SECOND, RECIPIENT]
    queued = [row for row in setup.reports.delivery_audit() if row["event"] == "delivery_queued"]
    assert sorted(row["recipient"] for row in queued) == [SECOND, RECIPIENT]
    assert {row["job_id"] for row in queued} == {job["id"] for job in setup.jobs()}


def test_schedule_without_groups_sends_nothing(engine, starttls_sink, tls_files):
    endpoint, state = starttls_sink
    setup = _Setup(engine, endpoint, tls_files)
    assert setup.complete_run(recipient_groups=[])["status"] == "completed"
    assert setup.jobs() == [] and state.envelopes == []


def test_revoked_group_stops_queued_and_future_deliveries(engine, starttls_sink, tls_files):
    endpoint, state = starttls_sink
    setup = _Setup(engine, endpoint, tls_files)
    assert setup.complete_run()["status"] == "completed"
    [job] = setup.jobs()

    # The administrator moves the group to another role before the job runs.
    revoked = delivery._allowlist(setup.blueprint, roles=["admin"])
    setup.executor.recipient_allowlist = revoked
    setup.reports.recipient_allowlist = revoked
    result = setup.executor.run_next_job()
    assert result["status"] == "failed"
    assert state.envelopes == []
    [failed] = setup.jobs()
    assert failed["id"] == job["id"] and not failed["unknown_effects"]

    # The next run of the same schedule queues nothing and records why.
    schedule_id = setup.reports.delivery_audit()[-1]["schedule_id"]
    later = dt.datetime.now(dt.UTC) + dt.timedelta(days=2)
    [_run_id] = setup.reports.enqueue_due(now=later)
    assert setup.reports.run_next(now=later)["status"] == "completed"
    assert len(setup.jobs()) == 1
    assert _audit_events(setup)[0] == "delivery_skipped"
    assert setup.reports.delivery_audit()[0]["schedule_id"] == schedule_id


def test_workflow_cannot_mail_the_snapshot_elsewhere(engine, starttls_sink, tls_files):
    endpoint, state = starttls_sink
    registry = IntegrationRegistry(manifests=[smtp_manifest()])
    blueprint = _blueprint(registry)
    blueprint.workflows[0] = _mail_workflow(
        registry, "mail_deals_report", "dashboard", "obcy@example.test"
    )
    setup = _Setup(engine, endpoint, tls_files, blueprint=blueprint)
    assert setup.complete_run()["status"] == "completed"
    result = setup.executor.run_next_job()
    assert result["status"] == "failed"
    assert state.envelopes == []


def test_recipient_edits_use_the_owners_current_role(engine, starttls_sink, tls_files):
    endpoint, _state = starttls_sink
    setup = _Setup(engine, endpoint, tls_files)
    setup.complete_run()
    schedule_id = setup.reports.delivery_audit()[-1]["schedule_id"]
    allowlist = ReportRecipientAllowlist.from_document(
        {
            "version": 1,
            "groups": [
                _document()["groups"][0],
                {
                    "id": "admins",
                    "label": "Administracja",
                    "addresses": ["admin@example.test"],
                    "roles": ["admin"],
                },
            ],
        },
        setup.blueprint,
    )
    setup.reports.recipient_allowlist = allowlist
    # The owner's account is now an administrator; edits follow the execution role.
    setup.reports.principal_loader = lambda _role, user_id: RuntimePrincipal(
        role="admin", user_id=user_id
    )
    assert setup.reports.set_recipient_groups(schedule_id, ["admins"], actor=ADMIN)
    with pytest.raises(RecipientNotAllowed):
        setup.reports.set_recipient_groups(schedule_id, [GROUP], actor=ADMIN)
    setup.reports.principal_loader = lambda _role, _user_id: None  # deactivated account
    with pytest.raises(RecipientNotAllowed):
        setup.reports.set_recipient_groups(schedule_id, ["admins"], actor=ADMIN)
    cleared = setup.reports.set_recipient_groups(schedule_id, [], actor=ADMIN)
    assert cleared is not None and "scheduled_recipient_groups" not in cleared["report_config"]
