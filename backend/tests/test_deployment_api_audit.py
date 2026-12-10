"""SEC-05: audyt i limit nieudanych prób klucza Deployment API."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from runtime.licensing import TrustedKey, TrustStore
from studio.app import create_app
from studio.deployments import (
    DeploymentManager,
    FailedAuthLimiter,
    ReleaseStore,
    create_deployment_router,
)

EXAMPLE = Path(__file__).resolve().parents[2] / "blueprint" / "examples" / "mini-crm.json"
KEY = "management-key-that-is-at-least-32-characters"
HEADERS = {"X-Deployment-Key": KEY}


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def manager(tmp_path) -> DeploymentManager:
    return DeploymentManager(
        tmp_path,
        KEY,
        TrustStore([TrustedKey("bs-test-a", bytes(32), "active")]),
        command_runner=lambda *_args, **_kwargs: None,
        health_check=lambda _url, timeout=90: True,
    )


@pytest.fixture
def document() -> dict:
    return json.loads(EXAMPLE.read_text(encoding="utf-8"))


def _client(manager: DeploymentManager, limiter: FailedAuthLimiter) -> TestClient:
    app = FastAPI()
    app.include_router(create_deployment_router(manager, auth_limiter=limiter))
    return TestClient(app)


def test_actions_and_failed_keys_are_audited_without_secrets(manager, document):
    client = TestClient(create_app(deployment_manager=manager))

    denied = client.post(
        "/api/deployment/apps",
        headers={"X-Deployment-Key": "wrong-key-value-" + "x" * 20},
        json={"blueprint": document},
    )
    assert denied.status_code == 401

    created = client.post(
        "/api/deployment/apps",
        headers=HEADERS,
        json={"blueprint": document, "change_note": "Pierwsza wersja"},
    )
    assert created.status_code == 201
    app_id = created.json()["app_id"]

    published = client.post(f"/api/deployment/apps/{app_id}/versions/1/publish", headers=HEADERS)
    assert published.status_code == 200

    missing = client.post(f"/api/deployment/apps/{app_id}/versions/99/publish", headers=HEADERS)
    assert missing.status_code == 422

    audit = client.get("/api/deployment/audit", headers=HEADERS)
    assert audit.status_code == 200
    entries = list(reversed(audit.json()))
    summary = [
        (entry["method"], entry["route"], entry["app_id"], entry["version"], entry["outcome"])
        for entry in entries
    ]
    assert summary == [
        ("POST", "/api/deployment/apps", None, None, "denied"),
        ("POST", "/api/deployment/apps", None, None, "ok"),
        ("POST", "/api/deployment/apps/{app_id}/versions/{version}/publish", app_id, 1, "ok"),
        (
            "POST",
            "/api/deployment/apps/{app_id}/versions/{version}/publish",
            app_id,
            99,
            "rejected",
        ),
    ]
    assert [entry["status_code"] for entry in entries] == [401, 201, 200, 422]
    assert all(entry["client_host"] == "testclient" for entry in entries)

    # Klucz, błędny klucz ani treść Blueprintu nie trafiają do audytu.
    raw = json.dumps(manager.store.list_audit(1000), ensure_ascii=False)
    assert KEY not in raw
    assert "wrong-key-value" not in raw
    assert document["meta"]["name"] not in raw

    # Odczyt audytu też jest audytowany i wymaga klucza.
    assert client.get("/api/deployment/audit").status_code == 401
    latest = manager.store.list_audit(2)
    assert [(entry["route"], entry["outcome"]) for entry in latest] == [
        ("/api/deployment/audit", "denied"),
        ("/api/deployment/audit", "ok"),
    ]


def test_repeated_wrong_keys_block_client_until_window_passes(manager, document):
    clock = FakeClock()
    limiter = FailedAuthLimiter(max_failures=3, window_seconds=60, clock=clock)
    client = _client(manager, limiter)
    wrong = {"X-Deployment-Key": "x" * 40}

    for _ in range(3):
        assert client.get("/api/deployment/audit", headers=wrong).status_code == 401

    # Po limicie nawet poprawny klucz dostaje 429, a próba nie jest wykonywana.
    blocked = client.post("/api/deployment/apps", headers=HEADERS, json={"blueprint": document})
    assert blocked.status_code == 429
    with sqlite3.connect(manager.store.path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM release_apps").fetchone()[0] == 0

    clock.now += 61
    allowed = client.post("/api/deployment/apps", headers=HEADERS, json={"blueprint": document})
    assert allowed.status_code == 201

    outcomes = [entry["outcome"] for entry in reversed(manager.store.list_audit(10))]
    assert outcomes == ["denied", "denied", "denied", "rate_limited", "ok"]


def test_successful_requests_do_not_count_as_failures(manager):
    clock = FakeClock()
    limiter = FailedAuthLimiter(max_failures=2, window_seconds=60, clock=clock)
    client = _client(manager, limiter)

    assert (
        client.get("/api/deployment/audit", headers={"X-Deployment-Key": "bad"}).status_code == 401
    )
    for _ in range(5):
        assert client.get("/api/deployment/audit", headers=HEADERS).status_code == 200
    clock.now += 61
    assert (
        client.get("/api/deployment/audit", headers={"X-Deployment-Key": "bad"}).status_code == 401
    )
    assert client.get("/api/deployment/audit", headers=HEADERS).status_code == 200


def test_audit_table_is_added_to_existing_registry(tmp_path):
    database = tmp_path / "deployment-registry.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.execute(
            "CREATE TABLE release_apps (app_id TEXT PRIMARY KEY, name TEXT NOT NULL, "
            "installation_id TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL)"
        )
        connection.execute(
            "INSERT INTO release_apps VALUES ('legacy', 'Legacy', 'install-1', '2026-01-01')"
        )

    store = ReleaseStore(database)
    store.record_audit(
        method="GET",
        route="/api/deployment/apps/{app_id}",
        app_id="legacy",
        version=None,
        outcome="ok",
        status_code=200,
        client_host="127.0.0.1",
    )
    assert store.get_app("legacy")["name"] == "Legacy"
    assert store.list_audit()[0]["app_id"] == "legacy"
