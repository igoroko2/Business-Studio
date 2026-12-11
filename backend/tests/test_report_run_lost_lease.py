"""Etap 11/12: a report worker that lost its lease must not report its own outcome.

``ReportScheduleManager._fail`` updates the run only while this worker still owns
it, but returned ``pending``/``failed`` even when the update matched no row
(another worker had taken the run over). The scheduler then logged a result that
was never stored. ``run_next`` already reports ``lost_lease`` on the success path;
the failure path now does the same. Synthetic data only.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update

from core.blueprint import Page, ViewNode
from runtime.permissions import RuntimePrincipal
from runtime.records import RecordValidationError
from runtime.report_schedules import ReportScheduleManager, _runs
from runtime.schema import apply_schema
from tests.test_runtime import blueprint, engine  # noqa: F401 - fixtures


def _manager(blueprint, engine):  # noqa: F811
    scheduled = blueprint.model_copy(deep=True)
    scheduled.pages = [
        Page(
            id="dashboard",
            title="Raporty",
            path="/",
            root=ViewNode(
                id="root",
                type="container",
                children=[
                    ViewNode(
                        id="customer-report",
                        type="report",
                        props={
                            "title": "Klienci",
                            "entity": "customer",
                            "group_by": "name",
                            "aggregate": "count",
                        },
                    )
                ],
            ),
        )
    ]
    apply_schema(engine, scheduled)
    manager = ReportScheduleManager(scheduled, engine)
    schedule = manager.create(
        report_id="customer-report",
        page_id="dashboard",
        report_config={
            "title": "Klienci",
            "entity": "customer",
            "group_by": "name",
            "aggregate": "count",
        },
        principal=RuntimePrincipal(role="admin", user_id="u-admin"),
        daily_time="09:00",
        timezone="UTC",
        now=datetime(2026, 1, 1, 8, tzinfo=UTC),
    )
    due = schedule["next_run_at"] + timedelta(seconds=1)
    assert len(manager.enqueue_due(now=due)) == 1
    return manager, due


def test_failure_after_lease_takeover_is_reported_as_lost_lease(blueprint, engine):  # noqa: F811
    manager, due = _manager(blueprint, engine)
    original_get = manager.get

    def taken_over_then_invalid(schedule_id):
        original_get(schedule_id)
        with engine.begin() as connection:
            connection.execute(update(_runs).values(lease_owner="other-worker"))
        raise RecordValidationError("Harmonogram został wyłączony.")

    manager.get = taken_over_then_invalid

    result = manager.run_next(now=due + timedelta(seconds=1))

    assert result is not None and result["status"] == "lost_lease"
    with engine.connect() as connection:
        row = connection.execute(select(_runs.c.status, _runs.c.lease_owner)).one()
    assert (row.status, row.lease_owner) == ("running", "other-worker")


def test_failure_while_owning_the_lease_is_still_recorded(blueprint, engine):  # noqa: F811
    manager, due = _manager(blueprint, engine)

    def invalid(_schedule_id):
        raise RecordValidationError("Harmonogram został wyłączony.")

    manager.get = invalid

    result = manager.run_next(now=due + timedelta(seconds=1))

    assert result is not None and result["status"] == "failed"
    with engine.connect() as connection:
        assert connection.execute(select(_runs.c.status)).scalar_one() == "failed"
