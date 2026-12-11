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
