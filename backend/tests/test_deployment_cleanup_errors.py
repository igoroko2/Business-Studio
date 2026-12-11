"""QUAL-02: a failed deploy/rollback must report a Runtime it could not stop.

Before the fix the cleanup of the failed Runtime swallowed every exception, so the
operator saw only the original error while the failed container could still be
running with its workflows active.
"""

from __future__ import annotations

import pytest

from studio.deployments import DeploymentError
from tests import test_deployments as base
from tests.test_deployments import make_app, signed_license

deployment_manager = base.deployment_manager


def _project(args):
    return args[args.index("-p") + 1] if "-p" in args else None


def _publish_second_version(manager, document, app_id):
    updated = dict(document)
    updated["meta"] = {**document["meta"], "description": "Second version"}
    manager.create_version(app_id, updated, "Second version")
    manager.publish(app_id, 2)


class _TestBackups:
    def create(self, *_args):
        return {"file": "verified.age", "sha256": "test"}

    def restore(self, *_args):
        return None


def _wrap_runner(manager, should_fail):
    original = manager._command_runner

    def runner(args, *, cwd, timeout):
        original(args, cwd=cwd, timeout=timeout)
        if should_fail(args):
            raise RuntimeError("synthetic cleanup failure")

    manager._command_runner = runner


def _deploy_with_failing_health(manager, document, private_key, payload):
    app_id, created = make_app(manager, document)
    payload["installation_id"] = created["installation_id"]
    payload["app_id"] = app_id
    first = manager.deploy(app_id, 1, signed_license(private_key, payload))
    _publish_second_version(manager, document, app_id)
    manager.backups = _TestBackups()
    health_checks = iter([False, True])
    manager._health_check = lambda *_args, **_kwargs: next(health_checks, True)
    return app_id, first


def test_failed_deploy_reports_runtime_that_could_not_be_stopped(deployment_manager):
    manager, document, private_key, payload, commands = deployment_manager
    app_id, first = _deploy_with_failing_health(manager, document, private_key, payload)
    _wrap_runner(
        manager,
        lambda args: _project(args) != first["project_name"]
        and ("down" in args or ("exec" in args and "rm" in args)),
    )

    with pytest.raises(DeploymentError) as raised:
        manager.deploy(app_id, 2, signed_license(private_key, payload))

    message = str(raised.value)
    assert "kontroli zdrowia" in message
    assert "Nieudanego Runtime nie udało się zatrzymać (synthetic cleanup failure)" in message
    assert "nie udało się też wyłączyć jego workflow" in message
    assert "Sprawdź i zatrzymaj go ręcznie" in message
    active = manager.store.active_deployment(app_id)
    assert active is not None
    assert active["deployment_id"] == first["deployment_id"]


def test_failed_deploy_without_stop_failure_keeps_original_message(deployment_manager):
    manager, document, private_key, payload, _commands = deployment_manager
    app_id, first = _deploy_with_failing_health(manager, document, private_key, payload)
    # Deactivation fails (e.g. the container never started), but Compose removes it.
    _wrap_runner(
        manager,
        lambda args: _project(args) != first["project_name"] and "exec" in args and "rm" in args,
    )

    with pytest.raises(DeploymentError) as raised:
        manager.deploy(app_id, 2, signed_license(private_key, payload))

    assert str(raised.value) == "Nowy Runtime nie przeszedł kontroli zdrowia."


def test_failed_rollback_reports_runtime_that_could_not_be_stopped(deployment_manager):
    manager, document, private_key, payload, commands = deployment_manager
    app_id, created = make_app(manager, document)
    payload["installation_id"] = created["installation_id"]
    payload["app_id"] = app_id
    first = manager.deploy(app_id, 1, signed_license(private_key, payload))
    _publish_second_version(manager, document, app_id)

    manager.backups = _TestBackups()
    current = manager.deploy(app_id, 2, signed_license(private_key, payload))
    health_checks = iter([False, True])
    manager._health_check = lambda *_args, **_kwargs: next(health_checks, True)
    _wrap_runner(
        manager,
        lambda args: _project(args) == first["project_name"] and "stop" in args,
    )

    with pytest.raises(DeploymentError) as raised:
        manager.rollback_deployment(app_id, 1)

    message = str(raised.value)
    assert "kontroli zdrowia" in message
    assert "Nieudanego Runtime nie udało się zatrzymać (synthetic cleanup failure)" in message
    active = manager.store.active_deployment(app_id)
    assert active is not None
    assert active["deployment_id"] == current["deployment_id"]
    assert active["status"] == "active"
