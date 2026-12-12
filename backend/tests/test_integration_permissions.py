"""#246: manifest ``required_permissions`` are enforced in the trusted call layer.

The closed capability set maps onto the existing RuntimePrincipal (no new identity);
anything else is refused at publication and again before the provider is called.
"""

from __future__ import annotations

import copy
from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.pool import StaticPool

from core.blueprint import Blueprint, BlueprintMeta, Role, Workflow, WorkflowTrigger
from core.integrations import IntegrationManifest, IntegrationRegistry
from runtime.permissions import PermissionDenied, RuntimePrincipal, authorize_integration
from runtime.schema import apply_schema
from runtime.workflows import WorkflowExecutor
from tests import test_license_write_gates as license_tests
from tests.test_integrations import manifest_document

issuer = license_tests.issuer  # pytest fixture, reused by name

ADMIN = RuntimePrincipal(role="admin", user_id="u-admin", account_backed=True)
CLERK = RuntimePrincipal(role="clerk", user_id="u-clerk", account_backed=True)
SHARED_TOKEN_ADMIN = RuntimePrincipal(role="admin", user_id=None)


def _manifest(action_permissions: list[str], manifest_permissions: list[str] | None = None):
    document = copy.deepcopy(manifest_document())
    document["actions"][0]["required_permissions"] = action_permissions
    document["required_permissions"] = manifest_permissions or []
    return IntegrationManifest.model_validate(document)


def _blueprint(manifest: IntegrationManifest, registry: IntegrationRegistry) -> Blueprint:
    return Blueprint(
        meta=BlueprintMeta(name="Uprawnienia integracji"),
        roles=[
            Role(name="admin", label="Administrator", admin=True),
            Role(name="clerk", label="Pracownik", permissions=[]),
        ],
        workflows=[
            Workflow(
                id="notify",
                name="Powiadom",
                trigger=WorkflowTrigger(event="manual"),
                steps=[
                    {
                        "type": "integration_call",
                        "integration": manifest.id,
                        "integration_version": manifest.version,
                        "integration_sha256": registry.fingerprint(manifest),
                        "action": manifest.actions[0].id,
                        "payload": {"recipient": "zespol@example.test"},
                    }
                ],
            )
        ],
    )


class _Provider:
    def __init__(self) -> None:
        self.calls: list[str | None] = []

    def __call__(self, payload, principal, *, idempotency_key=None, timeout_seconds=None):
        self.calls.append(principal.user_id)
        return {"accepted": True}


@pytest.fixture
def engine() -> Iterator[Engine]:
    database = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    try:
        yield database
    finally:
        database.dispose()


def _executor(engine, action_permissions, manifest_permissions=None, principal_loader=None):
    manifest = _manifest(action_permissions, manifest_permissions)
    registry = IntegrationRegistry(manifests=[manifest])
    blueprint = _blueprint(manifest, registry)
    apply_schema(engine, blueprint)
    provider = _Provider()
    key = f"{manifest.id}@{manifest.version}:{manifest.actions[0].id}"
    executor = WorkflowExecutor(
        blueprint,
        engine,
        integration_actions={key: provider},
        integration_registry=registry,
        principal_loader=principal_loader,
    )
    return executor, provider, registry, blueprint


# --- mapping onto the existing principal ----------------------------------------------


def test_capabilities_map_onto_the_existing_principal(engine):
    _executor_, _provider, _registry, blueprint = _executor(engine, [])
    authorize_integration(blueprint, CLERK, [])
    authorize_integration(blueprint, ADMIN, ["runtime_admin", "individual_account"])
    authorize_integration(blueprint, CLERK, ["individual_account"])
    denied = [
        (CLERK, ["runtime_admin"]),
        (SHARED_TOKEN_ADMIN, ["individual_account"]),  # a shared token is not an account
        (RuntimePrincipal(role="admin", user_id="u", account_backed=False), ["individual_account"]),
        (ADMIN, ["send"]),  # unknown capability: fail-closed even for an administrator
        (ADMIN, ["runtime_admin", "Runtime_Admin"]),
        (RuntimePrincipal(role="ghost", user_id="u", account_backed=True), ["individual_account"]),
    ]
    for principal, required in denied:
        with pytest.raises(PermissionDenied):
            authorize_integration(blueprint, principal, required)


# --- publication (Live Preview and deployment share this registry check) -----------


@pytest.mark.parametrize(
    ("action_permissions", "manifest_permissions", "expected_error"),
    [
        ([], [], False),
        (["runtime_admin"], [], False),
        ([], ["individual_account"], False),
        (["send"], [], True),
        ([], ["delete_everything"], True),
    ],
)
def test_registry_refuses_unsupported_permissions_at_publication(
    action_permissions, manifest_permissions, expected_error
):
    manifest = _manifest(action_permissions, manifest_permissions)
    registry = IntegrationRegistry(manifests=[manifest])
    problems = registry.validate_blueprint(_blueprint(manifest, registry))
    errors = [item for item in problems if item["severity"] == "error"]
    assert bool(errors) is expected_error, errors
    if expected_error:
        assert "nie obsługuje" in errors[0]["message"]


# --- trusted call layer ----------------------------------------------------------------


def test_admin_only_action_runs_for_admin_and_is_refused_for_clerk(engine):
    executor, provider, _registry, _blueprint_ = _executor(engine, ["runtime_admin"])

    [allowed] = executor.dispatch("manual", None, None, ADMIN, workflow_id="notify")
    assert allowed["status"] == "success"
    assert provider.calls == ["u-admin"]

    [refused] = executor.dispatch("manual", None, None, CLERK, workflow_id="notify")
    assert refused["status"] == "failed"
    assert "administratora" in refused["error"]
    assert refused.get("retryable") is not True
    assert provider.calls == ["u-admin"]  # the provider was never called for the clerk


def test_unsupported_permission_is_refused_at_runtime_even_if_published(engine):
    # A Blueprint that bypassed publication checks still cannot reach the provider.
    executor, provider, _registry, _blueprint_ = _executor(engine, ["send"])
    [result] = executor.dispatch("manual", None, None, ADMIN, workflow_id="notify")
    assert result["status"] == "failed"
    assert "nie obsługuje" in result["error"]
    assert provider.calls == []


def test_durable_job_refusal_is_final_and_leaves_no_unknown_effect(engine):
    executor, provider, _registry, _blueprint_ = _executor(engine, ["individual_account"])
    with engine.begin() as connection:
        executor.queue.enqueue(
            connection,
            event="manual",
            entity=None,
            record=None,
            role="admin",
            user_id=None,  # e.g. a shared administrator token
            workflow_ids=["notify"],
            blueprint_fingerprint=executor.fingerprint,
        )
    assert executor.run_next_job()["status"] == "failed"
    [job] = executor.queue.list_jobs()
    assert not job["unknown_effects"]
    assert provider.calls == []


def test_missing_principal_never_reaches_the_provider(engine):
    executor, provider, _registry, _blueprint_ = _executor(
        engine, [], principal_loader=lambda _role, _user: None
    )
    with engine.begin() as connection:
        executor.queue.enqueue(
            connection,
            event="manual",
            entity=None,
            record=None,
            role="admin",
            user_id="u-removed",
            workflow_ids=["notify"],
            blueprint_fingerprint=executor.fingerprint,
        )
    assert executor.run_next_job()["status"] == "failed"
    assert provider.calls == []


def test_read_only_license_runs_no_integration_job(engine, issuer):
    executor, provider, _registry, _blueprint_ = _executor(engine, ["runtime_admin"])
    with engine.begin() as connection:
        executor.queue.enqueue(
            connection,
            event="manual",
            entity=None,
            record=None,
            role="admin",
            user_id="u-admin",
            workflow_ids=["notify"],
            blueprint_fingerprint=executor.fingerprint,
        )
    license_tests._run_scheduler_once(executor, license_tests._expired(issuer), None)
    assert provider.calls == []
    assert [job["status"] for job in executor.queue.list_jobs()] == ["pending"]
