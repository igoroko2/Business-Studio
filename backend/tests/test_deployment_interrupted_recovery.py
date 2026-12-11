"""Stage 12: recovery of a deploy/rollback interrupted by a Studio restart.

A deploy or rollback pauses the active Runtime (workflows off, container stopped)
before it starts the candidate. If the Studio process stops at that point, the
candidate stays ``preparing`` forever and the client app stays down. On startup the
manager marks such candidates failed, stops them without removing volumes, restarts
the active Runtime and records its health.
"""

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from studio.app import create_app
from studio.deployments import DeploymentManager
from studio.projects import ProjectStore
from tests import test_deployments as base
from tests.test_deployment_cleanup_errors import _publish_second_version, _TestBackups
from tests.test_deployments import make_app, signed_license

deployment_manager = base.deployment_manager


class _ProcessStopped(BaseException):
    """Stands in for the Studio process dying: not caught by ``except Exception``."""


def _project(args):
    return args[args.index("-p") + 1] if "-p" in args else None


def _crash_when(manager, should_crash):
    original = manager._command_runner

    def runner(args, *, cwd, timeout):
        if should_crash(args):
            raise _ProcessStopped()
        original(args, cwd=cwd, timeout=timeout)

    manager._command_runner = runner


def _restarted(manager, commands, health=lambda *_a, **_k: True):
    """A fresh manager on the same data root, like Studio after a restart."""

    def command_runner(args, *, cwd, timeout):
        commands.append((args, cwd, timeout))

    restarted = DeploymentManager(
        manager.root,
        manager.access_key,
        manager.license_trust_store,
        command_runner=command_runner,
        health_check=health,
        integration_registry=manager.integration_registry,
    )
    restarted.backups = _TestBackups()
    return restarted


def _first_and_crashed_second(manager, document, private_key, payload):
    app_id, created = make_app(manager, document)
    payload["installation_id"] = created["installation_id"]
    payload["app_id"] = app_id
    first = manager.deploy(app_id, 1, signed_license(private_key, payload))
    _publish_second_version(manager, document, app_id)
    manager.backups = _TestBackups()
    # Crash after the active Runtime was paused, while starting the candidate.
    _crash_when(
        manager,
        lambda args: (
            _project(args) not in (None, first["project_name"])
            and "up" in args
            and args[-1] != "db"
        ),
    )
    with pytest.raises(_ProcessStopped):
        manager.deploy(app_id, 2, signed_license(private_key, payload))
    (candidate,) = manager.store.interrupted_deployments()
    return app_id, first, candidate


def _ran(commands, project, *parts):
    return any(
        _project(args) == project and all(part in args for part in parts)
        for args, _cwd, _timeout in commands
    )


def test_interrupted_deploy_is_failed_and_active_runtime_restarted(deployment_manager):
    manager, document, private_key, payload, _commands = deployment_manager
    app_id, first, candidate = _first_and_crashed_second(manager, document, private_key, payload)
    assert manager.store.get_deployment(first["deployment_id"])["status"] == "active"

    commands: list = []
    restarted = _restarted(manager, commands)
    (result,) = restarted.recover_interrupted_operations()

    assert result["deployment_id"] == candidate["deployment_id"]
    assert result["candidate_stopped"] is True
    assert result["active_health"] == "healthy"
    assert result["errors"] == []
    stored = restarted.store.get_deployment(candidate["deployment_id"])
    assert (stored["status"], stored["health"]) == ("failed", "failed")
    assert _ran(commands, candidate["project_name"], "stop", candidate["service_name"])
    assert _ran(commands, first["project_name"], "up", "-d", first["service_name"])
    assert _ran(commands, first["project_name"], "touch", first["activation_marker"])
    assert not any("down" in args or "-v" in args for args, _c, _t in commands)
    active = restarted.store.active_deployment(app_id)
    assert active["deployment_id"] == first["deployment_id"]
    assert active["health"] == "healthy"
    assert restarted.store.interrupted_deployments() == []
    # A second startup finds nothing left to do.
    commands.clear()
    assert restarted.recover_interrupted_operations() == []
    assert commands == []


def test_interrupted_deploy_reports_active_runtime_that_did_not_come_back(deployment_manager):
    manager, document, private_key, payload, _commands = deployment_manager
    app_id, first, _candidate = _first_and_crashed_second(manager, document, private_key, payload)

    restarted = _restarted(manager, [], health=lambda *_a, **_k: False)
    (result,) = restarted.recover_interrupted_operations()

    assert result["active_health"] == "unhealthy"
    assert any("nie wrócił do zdrowego stanu" in error for error in result["errors"])
    active = restarted.store.active_deployment(app_id)
    assert active["deployment_id"] == first["deployment_id"]
    assert active["status"] == "active"
    assert active["health"] == "unhealthy"


def test_interrupted_rollback_is_recovered(deployment_manager):
    manager, document, private_key, payload, _commands = deployment_manager
    app_id, created = make_app(manager, document)
    payload["installation_id"] = created["installation_id"]
    payload["app_id"] = app_id
    manager.deploy(app_id, 1, signed_license(private_key, payload))
    _publish_second_version(manager, document, app_id)
    manager.backups = _TestBackups()
    current = manager.deploy(app_id, 2, signed_license(private_key, payload))
    # Crash after the active Runtime was stopped, while restoring into the rollback DB.
    _crash_when(manager, lambda args: "pg_isready" in args)
    with pytest.raises(_ProcessStopped):
        manager.rollback_deployment(app_id, 1)
    (candidate,) = manager.store.interrupted_deployments()

    commands: list = []
    restarted = _restarted(manager, commands)
    (result,) = restarted.recover_interrupted_operations()

    assert result["active_deployment_id"] == current["deployment_id"]
    assert result["active_health"] == "healthy"
    assert restarted.store.get_deployment(candidate["deployment_id"])["status"] == "failed"
    assert _ran(commands, current["project_name"], "up", "-d", current["service_name"])
    assert restarted.store.active_deployment(app_id)["deployment_id"] == current["deployment_id"]


def test_recovery_failure_to_stop_candidate_is_reported_and_still_restarts_active(
    deployment_manager,
):
    manager, document, private_key, payload, _commands = deployment_manager
    app_id, first, candidate = _first_and_crashed_second(manager, document, private_key, payload)

    commands: list = []
    restarted = _restarted(manager, commands)
    original = restarted._command_runner

    def runner(args, *, cwd, timeout):
        original(args, cwd=cwd, timeout=timeout)
        if _project(args) == candidate["project_name"]:
            raise RuntimeError("synthetic docker failure")

    restarted._command_runner = runner
    (result,) = restarted.recover_interrupted_operations()

    assert result["candidate_stopped"] is False
    assert any("zatrzymać przerwanego Runtime" in error for error in result["errors"])
    assert result["active_health"] == "healthy"
    assert restarted.store.get_deployment(candidate["deployment_id"])["status"] == "failed"
    assert _ran(commands, first["project_name"], "up", "-d", first["service_name"])


def test_studio_startup_runs_recovery(deployment_manager):
    manager, document, private_key, payload, _commands = deployment_manager
    app_id, first, candidate = _first_and_crashed_second(manager, document, private_key, payload)
    restarted = _restarted(manager, [])

    app = create_app(
        deployment_manager=restarted,
        project_store=ProjectStore(manager.root.parent / "projects.sqlite3"),
    )
    with TestClient(app):
        deadline = time.monotonic() + 5
        while restarted.store.interrupted_deployments() and time.monotonic() < deadline:
            time.sleep(0.01)

    assert restarted.store.get_deployment(candidate["deployment_id"])["status"] == "failed"
    assert restarted.store.active_deployment(app_id)["deployment_id"] == first["deployment_id"]


def test_recovery_removes_connection_secrets_of_the_interrupted_candidate(deployment_manager):
    from datetime import datetime

    manager, document, private_key, payload, _commands = deployment_manager
    app_id, first, candidate = _first_and_crashed_second(manager, document, private_key, payload)
    secrets_file = (
        manager.root / "apps" / app_id / "runtime-secrets"
        / f"integrations-{candidate['deployment_id']}.json"
    )
    secrets_file.parent.mkdir(parents=True, exist_ok=True)
    secrets_file.write_text('{"token": "syntetyczny"}', encoding="utf-8")
    other = secrets_file.with_name(f"integrations-{first['deployment_id']}.json")
    other.write_text('{"token": "aktywny"}', encoding="utf-8")

    restarted = _restarted(manager, [])
    (result,) = restarted.recover_interrupted_operations()

    assert result["errors"] == []
    assert not secrets_file.exists()
    assert other.exists()
    failed = restarted.store.get_deployment(candidate["deployment_id"])
    active = restarted.store.active_deployment(app_id)
    # The active Runtime's health is recorded after the failure, not before it.
    assert datetime.fromisoformat(active["health_checked_at"]) >= datetime.fromisoformat(
        failed["last_update"]
    )


def test_failed_marker_removal_still_stops_the_candidate(deployment_manager):
    manager, document, private_key, payload, _commands = deployment_manager
    _app_id, first, candidate = _first_and_crashed_second(manager, document, private_key, payload)

    commands: list = []
    restarted = _restarted(manager, commands)
    original = restarted._command_runner

    def runner(args, *, cwd, timeout):
        original(args, cwd=cwd, timeout=timeout)
        if _project(args) == candidate["project_name"] and "rm" in args:
            raise RuntimeError("synthetic exec failure")

    restarted._command_runner = runner
    (result,) = restarted.recover_interrupted_operations()

    assert result["candidate_deactivated"] is False
    assert any("wyłączyć workflow" in error for error in result["errors"])
    assert result["candidate_stopped"] is True
    assert _ran(commands, candidate["project_name"], "stop", candidate["service_name"])
    assert _ran(commands, first["project_name"], "up", "-d", first["service_name"])


def test_recovery_interrupted_again_is_repeated_on_next_startup(deployment_manager):
    manager, document, private_key, payload, _commands = deployment_manager
    app_id, first, candidate = _first_and_crashed_second(manager, document, private_key, payload)

    restarted = _restarted(manager, [])
    # Studio stops again while restarting the active Runtime.
    _crash_when(
        restarted,
        lambda args: _project(args) == first["project_name"] and "up" in args,
    )
    with pytest.raises(_ProcessStopped):
        restarted.recover_interrupted_operations()
    (still_pending,) = restarted.store.interrupted_deployments()
    assert still_pending["deployment_id"] == candidate["deployment_id"]

    commands: list = []
    again = _restarted(manager, commands)
    (result,) = again.recover_interrupted_operations()
    assert result["errors"] == []
    assert _ran(commands, first["project_name"], "up", "-d", first["service_name"])
    assert again.store.get_deployment(candidate["deployment_id"])["status"] == "failed"
    assert again.store.active_deployment(app_id)["health"] == "healthy"
