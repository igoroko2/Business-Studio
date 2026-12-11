"""Health of the kept Runtime after a failed deploy or rollback.

A failed deploy/rollback pauses the active Runtime, tries the new one and then
restarts the old one. The registry must show the outcome of that restart: a fresh
``healthy`` when the old Runtime came back, ``unhealthy`` when it did not. Before
the fix the active record kept its old ``healthy`` and stale timestamp even when the
restart failed, so the operator saw a healthy app that was down.
"""

from __future__ import annotations

import pytest

from studio.deployments import DeploymentError
from tests import test_deployments as base
from tests.test_deployment_cleanup_errors import _publish_second_version, _TestBackups
from tests.test_deployments import make_app, signed_license

deployment_manager = base.deployment_manager

STALE = "2000-01-01T00:00:00+00:00"


def _deploy_first(manager, document, private_key, payload):
    app_id, created = make_app(manager, document)
    payload["installation_id"] = created["installation_id"]
    payload["app_id"] = app_id
    first = manager.deploy(app_id, 1, signed_license(private_key, payload))
    _publish_second_version(manager, document, app_id)
    manager.backups = _TestBackups()
    return app_id, first


def _mark_stale(manager, deployment):
    manager.store.record_health(deployment["deployment_id"], "healthy", STALE)


def _health_sequence(manager, values):
    checks = iter(values)
    manager._health_check = lambda *_args, **_kwargs: next(checks, values[-1])


def _record(manager, deployment):
    return manager.store.get_deployment(deployment["deployment_id"])


def test_failed_deploy_refreshes_health_of_recovered_runtime(deployment_manager):
    manager, document, private_key, payload, _commands = deployment_manager
    app_id, first = _deploy_first(manager, document, private_key, payload)
    _mark_stale(manager, first)
    _health_sequence(manager, [False, True])

    with pytest.raises(DeploymentError):
        manager.deploy(app_id, 2, signed_license(private_key, payload))

    kept = _record(manager, first)
    assert kept["status"] == "active"
    assert kept["health"] == "healthy"
    assert kept["health_checked_at"] != STALE


def test_failed_deploy_marks_unrecovered_runtime_unhealthy(deployment_manager):
    manager, document, private_key, payload, _commands = deployment_manager
    app_id, first = _deploy_first(manager, document, private_key, payload)
    _mark_stale(manager, first)
    _health_sequence(manager, [False])

    with pytest.raises(DeploymentError) as raised:
        manager.deploy(app_id, 2, signed_license(private_key, payload))

    assert "nie udało się też przywrócić poprzedniego Runtime" in str(raised.value)
    kept = _record(manager, first)
    assert kept["status"] == "active"
    assert kept["health"] == "unhealthy"
    assert kept["health_checked_at"] != STALE
    view = manager.status(app_id)["active_deployment"]
    assert view["health"] == "unhealthy"


def test_failed_rollback_refreshes_health_of_recovered_runtime(deployment_manager):
    manager, document, private_key, payload, _commands = deployment_manager
    app_id, _first = _deploy_first(manager, document, private_key, payload)
    current = manager.deploy(app_id, 2, signed_license(private_key, payload))
    _mark_stale(manager, current)
    _health_sequence(manager, [False, True])

    with pytest.raises(DeploymentError):
        manager.rollback_deployment(app_id, 1)

    kept = _record(manager, current)
    assert kept["status"] == "active"
    assert kept["health"] == "healthy"
    assert kept["health_checked_at"] != STALE


def test_failed_rollback_marks_unrecovered_runtime_unhealthy(deployment_manager):
    manager, document, private_key, payload, _commands = deployment_manager
    app_id, _first = _deploy_first(manager, document, private_key, payload)
    current = manager.deploy(app_id, 2, signed_license(private_key, payload))
    _mark_stale(manager, current)
    _health_sequence(manager, [False])

    with pytest.raises(DeploymentError) as raised:
        manager.rollback_deployment(app_id, 1)

    assert "nie udało się też przywrócić aktywnego Runtime" in str(raised.value)
    kept = _record(manager, current)
    assert kept["status"] == "active"
    assert kept["health"] == "unhealthy"
    assert kept["health_checked_at"] != STALE
    assert manager.store.active_deployment(app_id)["health"] == "unhealthy"


@pytest.mark.parametrize("operation", ["deploy", "rollback"])
@pytest.mark.parametrize("recovered", [True, False])
def test_recovery_health_is_not_older_than_the_failure(
    deployment_manager, operation, recovered
):
    """The Builder treats a check older than a failed operation as stale; the recovery
    check happens after the failure, so its timestamp must not predate the failed record."""
    from datetime import datetime

    manager, document, private_key, payload, _commands = deployment_manager
    app_id, kept = _deploy_first(manager, document, private_key, payload)
    if operation == "rollback":
        kept = manager.deploy(app_id, 2, signed_license(private_key, payload))
    _health_sequence(manager, [False, True] if recovered else [False])

    with pytest.raises(DeploymentError):
        if operation == "deploy":
            manager.deploy(app_id, 2, signed_license(private_key, payload))
        else:
            manager.rollback_deployment(app_id, 1)

    failed = [item for item in manager.store.list_deployments(app_id) if item["status"] == "failed"]
    assert len(failed) == 1
    active = manager.status(app_id)["active_deployment"]
    assert active["deployment_id"] == kept["deployment_id"]
    assert active["health"] == ("healthy" if recovered else "unhealthy")
    checked = datetime.fromisoformat(active["health_checked_at"])
    assert checked >= datetime.fromisoformat(failed[0]["last_update"])


def _failing_record_health(manager):
    def fail(*_args, **_kwargs):
        raise RuntimeError("synthetic registry write failure")

    manager.store.record_health = fail


def test_failed_health_write_is_shown_as_unconfirmed_not_stale_healthy(deployment_manager):
    manager, document, private_key, payload, _commands = deployment_manager
    app_id, _first = _deploy_first(manager, document, private_key, payload)
    current = manager.deploy(app_id, 2, signed_license(private_key, payload))
    _health_sequence(manager, [False])
    real_record_health = manager.store.record_health
    _failing_record_health(manager)

    with pytest.raises(DeploymentError) as raised:
        manager.rollback_deployment(app_id, 1)

    # The original rollback error is kept.
    assert "nie udało się też przywrócić aktywnego Runtime" in str(raised.value)
    # The registry still holds the old value...
    assert _record(manager, current)["health"] == "healthy"
    # ...but the status never presents it as current.
    status = manager.status(app_id)
    active = status["active_deployment"]
    assert active["health"] == "unconfirmed"
    assert active["health_previous"] == "healthy"
    listed = {item["deployment_id"]: item for item in status["deployments"]}
    assert listed[current["deployment_id"]]["health"] == "unconfirmed"

    # The marker survives a Studio restart (new manager on the same data root).
    restarted = base.DeploymentManager(
        manager.root,
        manager.access_key,
        manager.license_trust_store,
        command_runner=lambda *_a, **_k: None,
        health_check=lambda *_a, **_k: True,
        integration_registry=manager.integration_registry,
    )
    assert restarted.status(app_id)["active_deployment"]["health"] == "unconfirmed"

    # An explicit health check records a fresh result and clears the marker.
    restarted.store.record_health = real_record_health
    checked = restarted.check_health(app_id)
    assert checked["health"] == "healthy"
    assert restarted.status(app_id)["active_deployment"]["health"] == "healthy"
    assert manager.status(app_id)["active_deployment"]["health"] == "healthy"


def test_successful_recovery_write_clears_unconfirmed_marker(deployment_manager):
    manager, document, private_key, payload, _commands = deployment_manager
    app_id, first = _deploy_first(manager, document, private_key, payload)
    manager._mark_health_unconfirmed(first["deployment_id"])
    _health_sequence(manager, [False, True])

    with pytest.raises(DeploymentError):
        manager.deploy(app_id, 2, signed_license(private_key, payload))

    assert manager.status(app_id)["active_deployment"]["health"] == "healthy"


def test_unconfirmed_health_is_kept_in_memory_when_marker_cannot_be_written(
    deployment_manager,
):
    manager, document, private_key, payload, _commands = deployment_manager
    app_id, first = _deploy_first(manager, document, private_key, payload)
    (manager.root / "health-unconfirmed").write_text("not a directory", encoding="utf-8")

    manager._mark_health_unconfirmed(first["deployment_id"])

    assert manager.status(app_id)["active_deployment"]["health"] == "unconfirmed"
