"""Etap 12: /healthz Runtime musi zgłaszać niedostępną bazę danych.

Wdrożenie (health check po starcie i rollbacku), ``POST /apps/{id}/health-check``
i healthcheck Docker Compose opierają się na ``/healthz``. Gdy baza Runtime jest
niedostępna, odpowiedź ``ok`` oznaczałaby fałszywie zdrowe wdrożenie.
Dane są syntetyczne; baza to SQLite w pamięci.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.pool import StaticPool

from core.blueprint import Blueprint, BlueprintMeta, Entity, EntityField, FieldType, Role
from runtime.api import RuntimeConfig
from studio.app import create_app


@pytest.fixture
def runtime_app():
    blueprint = Blueprint(
        meta=BlueprintMeta(name="Healthz"),
        entities=[
            Entity(
                name="customer",
                label="Klient",
                fields=[EntityField(name="name", label="Nazwa", type=FieldType.TEXT)],
            )
        ],
        roles=[Role(name="admin", label="Administrator", admin=True)],
    )
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    try:
        yield create_app(RuntimeConfig(blueprint, engine)), engine
    finally:
        engine.dispose()


def test_healthz_is_ok_while_runtime_database_answers(runtime_app):
    app, _engine = runtime_app
    with TestClient(app) as client:
        response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_healthz_reports_unavailable_runtime_database(runtime_app, monkeypatch):
    app, engine = runtime_app
    with TestClient(app) as client:

        def broken_connect(*_args, **_kwargs):
            raise OperationalError("SELECT 1", {}, Exception("synthetic database outage"))

        monkeypatch.setattr(engine, "connect", broken_connect)
        response = client.get("/healthz")

    assert response.status_code == 503
    assert response.json() == {"status": "unavailable"}
    assert "synthetic" not in response.text


def test_builder_healthz_without_runtime_stays_ok():
    with TestClient(create_app()) as client:
        assert client.get("/healthz").json() == {"status": "ok"}
