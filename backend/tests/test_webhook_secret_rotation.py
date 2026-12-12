"""#247: controlled rotation of inbound webhook secrets.

The versioned (format_version 2) host file can name a previous secret that stays
valid only until an explicit, short expiry. The original format keeps working.
Only synthetic secrets are used.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import time
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from runtime.api import RuntimeConfig, create_runtime_router
from runtime.permissions import RuntimePrincipal
from runtime.webhooks import (
    MAX_WEBHOOK_SECRET_OVERLAP,
    load_inbound_webhook_configs,
    parse_inbound_webhook_configs,
)
from tests import test_webhooks as webhook_tests
from tests.test_webhooks import SECRET, WEBHOOK_ID, webhook_app

engine = webhook_tests.engine
webhook_blueprint = webhook_tests.webhook_blueprint

NEW_SECRET = "local-test-webhook-secret-NEW-9876543210"
BODY = b'{"customer_name":"Syntetyczna firma"}'


def _headers(secret: str, *, key: str, timestamp: int | None = None) -> dict[str, str]:
    stamp = int(time.time()) if timestamp is None else timestamp
    signed = f"{stamp}.{key}.".encode("ascii") + BODY
    signature = hmac.new(secret.encode(), signed, hashlib.sha256).hexdigest()
    return {
        "content-type": "application/json",
        "x-business-studio-timestamp": str(stamp),
        "x-business-studio-signature": f"sha256={signature}",
        "idempotency-key": key,
    }


def _rotation(expires_at: datetime | str, **extra) -> dict:
    expires = expires_at if isinstance(expires_at, str) else expires_at.isoformat()
    return {
        "format_version": 2,
        "webhooks": {
            WEBHOOK_ID: {
                "secret": NEW_SECRET,
                "previous_secret": SECRET,
                "previous_secret_expires_at": expires,
                **extra,
            }
        },
    }


def _post(blueprint, database, document: dict, secret: str, key: str, **kwargs) -> int:
    config = parse_inbound_webhook_configs(
        document, now=datetime.now(UTC) - timedelta(minutes=1)
    )[WEBHOOK_ID]
    with TestClient(webhook_app(blueprint, database, config)) as client:
        return client.post(
            f"/api/runtime/webhooks/{WEBHOOK_ID}",
            content=BODY,
            headers=_headers(secret, key=key, **kwargs),
        ).status_code


def test_old_and_new_secret_are_accepted_during_the_overlap(engine, webhook_blueprint):
    document = _rotation(datetime.now(UTC) + timedelta(hours=1))
    assert _post(webhook_blueprint, engine, document, SECRET, "old-1") == 202
    assert _post(webhook_blueprint, engine, document, NEW_SECRET, "new-1") == 202


def test_previous_secret_is_refused_after_the_overlap(engine, webhook_blueprint):
    document = _rotation(datetime.now(UTC) - timedelta(seconds=1))
    assert _post(webhook_blueprint, engine, document, SECRET, "old-2") == 401
    assert _post(webhook_blueprint, engine, document, NEW_SECRET, "new-2") == 202


def test_bad_signature_stale_timestamp_and_missing_secret_are_refused(
    engine, webhook_blueprint, caplog
):
    caplog.set_level(logging.DEBUG)
    document = _rotation(datetime.now(UTC) + timedelta(hours=1))
    wrong = "local-test-webhook-secret-WRONG-000000000"
    assert _post(webhook_blueprint, engine, document, wrong, "bad-1") == 401
    stale = int(time.time()) - 3600
    assert _post(webhook_blueprint, engine, document, SECRET, "stale-1", timestamp=stale) == 401

    # A webhook whose secret is missing from the file is not served at all.
    assert parse_inbound_webhook_configs({"format_version": 2, "webhooks": {}}) == {}
    app = FastAPI()
    app.include_router(
        create_runtime_router(
            RuntimeConfig(
                blueprint=webhook_blueprint,
                engine=engine,
                migrate_on_startup=False,
                principal_dependency=lambda: RuntimePrincipal(role="admin", user_id="a"),
                inbound_webhooks={},
            )
        )
    )
    with TestClient(app) as client:
        missing = client.post(
            f"/api/runtime/webhooks/{WEBHOOK_ID}",
            content=BODY,
            headers=_headers(NEW_SECRET, key="missing-1"),
        )
    assert missing.status_code == 404
    for secret in (SECRET, NEW_SECRET, wrong):
        assert secret not in caplog.text


@pytest.mark.parametrize(
    "document",
    [
        {"format_version": 3, "webhooks": {}},
        {"format_version": "2", "webhooks": {}},
        {"format_version": 2, "webhooks": {}, "extra": 1},
        {"format_version": 2, "webhooks": []},
        _rotation(datetime.now(UTC) + MAX_WEBHOOK_SECRET_OVERLAP + timedelta(hours=1)),
        _rotation("2026-12-12T10:00:00"),  # no time zone
        _rotation("not-a-date"),
        _rotation(datetime.now(UTC) + timedelta(hours=1), previous_secret=NEW_SECRET),
        _rotation(datetime.now(UTC) + timedelta(hours=1), previous_secret="too-short"),
        _rotation(datetime.now(UTC) + timedelta(hours=1), unknown=True),
        {"format_version": 2, "webhooks": {WEBHOOK_ID: {"secret": NEW_SECRET,
                                                         "previous_secret": SECRET}}},
        # The original format cannot carry rotation fields.
        {WEBHOOK_ID: {"secret": NEW_SECRET, "previous_secret": SECRET,
                      "previous_secret_expires_at": "2026-12-12T10:00:00+00:00"}},
    ],
)
def test_parser_rejects_unknown_or_unbounded_configuration(document):
    with pytest.raises(ValueError) as error:
        parse_inbound_webhook_configs(document)
    assert SECRET not in str(error.value) and NEW_SECRET not in str(error.value)


def test_original_format_is_still_accepted():
    configs = parse_inbound_webhook_configs({WEBHOOK_ID: {"secret": SECRET}})
    assert configs[WEBHOOK_ID].secret.get_secret_value() == SECRET
    assert configs[WEBHOOK_ID].previous_secret is None

    # A legacy webhook whose id happens to be "format_version" keeps working.
    legacy = parse_inbound_webhook_configs(
        {"format_version": {"secret": SECRET}, WEBHOOK_ID: {"secret": NEW_SECRET}}
    )
    assert legacy["format_version"].secret.get_secret_value() == SECRET
    assert set(legacy) == {"format_version", WEBHOOK_ID}


def _private(path) -> None:
    path.chmod(0o640)
    if os.name != "nt" and os.geteuid() == 0:
        os.chown(path, -1, 1)  # the loader requires a private, non-root group


def test_loader_reads_the_versioned_file_and_hides_secrets_in_errors(tmp_path):
    path = tmp_path / "webhook-secrets.json"
    path.write_text(
        json.dumps(_rotation(datetime.now(UTC) + timedelta(hours=1))), encoding="utf-8"
    )
    _private(path)
    config = load_inbound_webhook_configs(path, config_root=tmp_path)[WEBHOOK_ID]
    assert config.previous_secret is not None
    assert SECRET not in repr(config) and NEW_SECRET not in repr(config)

    path.write_text(
        json.dumps(_rotation(datetime.now(UTC) + timedelta(days=30))), encoding="utf-8"
    )
    _private(path)
    with pytest.raises(RuntimeError, match="bezpiecznie odczytać") as error:
        load_inbound_webhook_configs(path, config_root=tmp_path)
    chain = f"{error.value} {error.value.__cause__}"
    assert SECRET not in chain and NEW_SECRET not in chain

    if os.name != "nt":
        link = tmp_path / "link.json"
        link.symlink_to(path)
        with pytest.raises(RuntimeError, match="bezpiecznie odczytać"):
            load_inbound_webhook_configs(link, config_root=tmp_path)
        path.chmod(0o644)
        with pytest.raises(RuntimeError, match="bezpiecznie odczytać"):
            load_inbound_webhook_configs(path, config_root=tmp_path)
