from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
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
from core.validation import validate
from runtime.api import RuntimeConfig, create_runtime_router
from runtime.permissions import RuntimePrincipal
from runtime.schema import apply_schema
from runtime.webhooks import (
    WEBHOOK_RECEIPT_TABLE,
    InboundWebhookConfig,
    is_public_webhook_request,
    load_inbound_webhook_configs,
)
from runtime.workflow_queue import JOB_TABLE_NAME
from runtime.workflows import WorkflowExecutor

WEBHOOK_ID = "customer_created"
SECRET = "local-test-webhook-secret-0123456789"


@pytest.fixture
def engine() -> Iterator[Engine]:
    database = create_engine(
        "sqlite+pysqlite:///:memory:",
        future=True,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(database, "connect")
    def enable_foreign_keys(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    try:
        yield database
    finally:
        database.dispose()


@pytest.fixture
def webhook_blueprint() -> Blueprint:
    return Blueprint(
        meta=BlueprintMeta(name="Webhook test"),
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
                id="create_customer",
                name="Utwórz klienta z webhooka",
                enabled=True,
                trigger=WorkflowTrigger(
                    event="webhook",
                    webhook_id=WEBHOOK_ID,
                    parameters=[
                        WorkflowParameter(name="customer_name", label="Nazwa klienta", type="text")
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
            )
        ],
    )


def signed_headers(body: bytes, *, delivery_key: str = "delivery-1", timestamp: int | None = None):
    timestamp = int(time.time()) if timestamp is None else timestamp
    signed = str(timestamp).encode("ascii") + b"." + delivery_key.encode("ascii") + b"." + body
    signature = hmac.new(SECRET.encode(), signed, hashlib.sha256).hexdigest()
    return {
        "content-type": "application/json",
        "x-business-studio-timestamp": str(timestamp),
        "x-business-studio-signature": f"sha256={signature}",
        "idempotency-key": delivery_key,
    }


def webhook_app(
    blueprint: Blueprint,
    engine: Engine,
    config: InboundWebhookConfig | None = None,
    *,
    license_manager=None,
    workflow_activation_file: Path | None = None,
) -> FastAPI:
    app = FastAPI()
    app.include_router(
        create_runtime_router(
            RuntimeConfig(
                blueprint=blueprint,
                engine=engine,
                migrate_on_startup=False,
                license_manager=license_manager,
                workflow_activation_file=workflow_activation_file,
                principal_dependency=lambda: RuntimePrincipal(role="admin", user_id="test-admin"),
                inbound_webhooks={WEBHOOK_ID: config or InboundWebhookConfig(secret=SECRET)},
            )
        )
    )
    return app


def test_webhook_is_rejected_when_license_is_read_only_or_workflows_disabled(
    engine, webhook_blueprint, tmp_path
):
    class ReadOnlyLicense:
        def current_status(self):
            return type("Status", (), {"read_only": True})()

    body = b'{"customer_name":"Test"}'
    with TestClient(
        webhook_app(webhook_blueprint, engine, license_manager=ReadOnlyLicense())
    ) as client:
        response = client.post(
            f"/api/runtime/webhooks/{WEBHOOK_ID}", content=body, headers=signed_headers(body)
        )
    assert response.status_code == 423

    activation = tmp_path / "workflows.active"
    with TestClient(
        webhook_app(webhook_blueprint, engine, workflow_activation_file=activation)
    ) as client:
        response = client.post(
            f"/api/runtime/webhooks/{WEBHOOK_ID}", content=body, headers=signed_headers(body)
        )
    assert response.status_code == 423


def test_webhook_blueprint_requires_role_and_unique_webhook_id(webhook_blueprint):
    assert not [item for item in validate(webhook_blueprint) if item.severity == "error"]
    second = webhook_blueprint.workflows[0].model_copy(deep=True)
    second.id = "another_workflow"
    second.name = "Inny workflow"
    webhook_blueprint.workflows.append(second)

    errors = validate(webhook_blueprint)

    assert any("musi być unikalny" in error.message for error in errors)

    webhook_blueprint.workflows[0].run_as_role = None
    errors = validate(webhook_blueprint)
    assert any("wymaga jawnego run_as_role" in error.message for error in errors)


def test_webhook_request_is_signed_validated_and_enqueued_once(engine, webhook_blueprint):
    apply_schema(engine, webhook_blueprint)
    app = webhook_app(webhook_blueprint, engine)
    body = json.dumps({"customer_name": "Syntetyczna firma"}).encode()

    with TestClient(app) as client:
        first = client.post(
            f"/api/runtime/webhooks/{WEBHOOK_ID}",
            content=body,
            headers=signed_headers(body),
        )
        duplicate = client.post(
            f"/api/runtime/webhooks/{WEBHOOK_ID}",
            content=body,
            headers=signed_headers(body),
        )
        history = client.get(f"/api/runtime/webhooks/{WEBHOOK_ID}/deliveries")

    assert first.status_code == 202
    assert duplicate.status_code == 202
    first_json = first.json()
    duplicate_json = duplicate.json()
    assert first_json == {"accepted": True, "job_id": first_json["job_id"], "duplicate": False}
    assert duplicate_json == {
        "accepted": True,
        "job_id": first_json["job_id"],
        "duplicate": True,
    }
    assert history.status_code == 200
    assert history.json()[0]["job_id"] == first_json["job_id"]
    assert history.json()[0]["status"] == "pending"
    assert set(history.json()[0]) == {"job_id", "received_at", "status"}

    with engine.connect() as connection:
        receipt_count = connection.exec_driver_sql(
            f"SELECT COUNT(*) FROM {WEBHOOK_RECEIPT_TABLE}"
        ).scalar_one()
        job_count = connection.exec_driver_sql(
            f"SELECT COUNT(*) FROM {JOB_TABLE_NAME}"
        ).scalar_one()
        assert receipt_count == 1
        assert job_count == 1

    executor = WorkflowExecutor(webhook_blueprint, engine)
    result = executor.run_next_job()
    assert result["status"] == "completed", result
    assert executor.list_runs()[0]["event"] == "webhook"
    assert executor.list_runs()[0]["status"] == "success"


def test_webhook_rejects_bad_signature_stale_timestamp_and_unknown_payload(
    engine, webhook_blueprint
):
    app = webhook_app(webhook_blueprint, engine)
    body = b'{"customer_name":"Test"}'
    with TestClient(app) as client:
        bad_signature = signed_headers(body)
        bad_signature["x-business-studio-signature"] = "sha256=" + "0" * 64
        assert (
            client.post(
                f"/api/runtime/webhooks/{WEBHOOK_ID}", content=body, headers=bad_signature
            ).status_code
            == 401
        )

        changed_delivery_key = signed_headers(body, delivery_key="original-key")
        changed_delivery_key["idempotency-key"] = "replacement-key"
        assert (
            client.post(
                f"/api/runtime/webhooks/{WEBHOOK_ID}",
                content=body,
                headers=changed_delivery_key,
            ).status_code
            == 401
        )

        old_timestamp = int(time.time()) - 3601
        assert (
            client.post(
                f"/api/runtime/webhooks/{WEBHOOK_ID}",
                content=body,
                headers=signed_headers(body, delivery_key="stale", timestamp=old_timestamp),
            ).status_code
            == 401
        )

        unknown = b'{"customer_name":"Test","unexpected":"no"}'
        assert (
            client.post(
                f"/api/runtime/webhooks/{WEBHOOK_ID}",
                content=unknown,
                headers=signed_headers(unknown, delivery_key="unknown"),
            ).status_code
            == 422
        )

    with engine.connect() as connection:
        job_count = connection.exec_driver_sql(
            f"SELECT COUNT(*) FROM {JOB_TABLE_NAME}"
        ).scalar_one()
        assert job_count == 0


def test_webhook_rejects_duplicate_json_keys_and_reused_key_with_different_body(
    engine, webhook_blueprint
):
    app = webhook_app(webhook_blueprint, engine)
    with TestClient(app) as client:
        duplicate_json = b'{"customer_name":"A","customer_name":"B"}'
        response = client.post(
            f"/api/runtime/webhooks/{WEBHOOK_ID}",
            content=duplicate_json,
            headers=signed_headers(duplicate_json),
        )
        assert response.status_code == 400

        first_body = b'{"customer_name":"A"}'
        second_body = b'{"customer_name":"B"}'
        first = client.post(
            f"/api/runtime/webhooks/{WEBHOOK_ID}",
            content=first_body,
            headers=signed_headers(first_body, delivery_key="same-key"),
        )
        replay = client.post(
            f"/api/runtime/webhooks/{WEBHOOK_ID}",
            content=second_body,
            headers=signed_headers(second_body, delivery_key="same-key"),
        )

    assert first.status_code == 202
    assert replay.status_code == 409


def test_webhook_rate_limit_and_public_route_match_are_bounded(engine, webhook_blueprint):
    app = webhook_app(
        webhook_blueprint,
        engine,
        InboundWebhookConfig(secret=SECRET, rate_limit_per_minute=1),
    )
    first_body = b'{"customer_name":"First"}'
    second_body = b'{"customer_name":"Second"}'
    with TestClient(app) as client:
        accepted = client.post(
            f"/api/runtime/webhooks/{WEBHOOK_ID}",
            content=first_body,
            headers=signed_headers(first_body, delivery_key="one"),
        )
        limited = client.post(
            f"/api/runtime/webhooks/{WEBHOOK_ID}",
            content=second_body,
            headers=signed_headers(second_body, delivery_key="two"),
        )

    assert accepted.status_code == 202
    assert limited.status_code == 429
    assert is_public_webhook_request("POST", f"/api/runtime/webhooks/{WEBHOOK_ID}")
    assert not is_public_webhook_request("GET", f"/api/runtime/webhooks/{WEBHOOK_ID}")
    assert not is_public_webhook_request("POST", "/api/runtime/webhooks/invalid-id")
    assert not is_public_webhook_request("POST", "/api/runtime/workflows/run")


def test_webhook_secret_file_requires_private_supported_configuration(tmp_path):
    path = tmp_path / "webhooks.json"
    path.write_text(json.dumps({WEBHOOK_ID: {"secret": SECRET}}), encoding="utf-8")
    path.chmod(0o640)

    config = load_inbound_webhook_configs(path, config_root=tmp_path)

    assert set(config) == {WEBHOOK_ID}
    assert config[WEBHOOK_ID].secret.get_secret_value() == SECRET

    if os.name != "nt":
        path.chmod(0o644)
        with pytest.raises(RuntimeError, match="bezpiecznie odczytać"):
            load_inbound_webhook_configs(path, config_root=tmp_path)

    path.write_text(json.dumps({WEBHOOK_ID: {"secret": "too-short"}}), encoding="utf-8")
    if os.name != "nt":
        path.chmod(0o640)
    with pytest.raises(RuntimeError, match="bezpiecznie odczytać"):
        load_inbound_webhook_configs(path, config_root=tmp_path)


def test_webhook_secret_file_must_remain_inside_runtime_config_directory(tmp_path):
    config_root = tmp_path / "config"
    config_root.mkdir()
    outside = tmp_path / "webhooks.json"
    outside.write_text(json.dumps({WEBHOOK_ID: {"secret": SECRET}}), encoding="utf-8")
    outside.chmod(0o640)

    with pytest.raises(RuntimeError, match="bezpiecznie odczytać"):
        load_inbound_webhook_configs(outside, config_root=config_root)

    if os.name != "nt":
        link = config_root / "webhooks.json"
        link.symlink_to(outside)
        with pytest.raises(RuntimeError, match="bezpiecznie odczytać"):
            load_inbound_webhook_configs(link, config_root=config_root)
