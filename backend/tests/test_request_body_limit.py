"""SEC-04: shared request body limit for Studio and Runtime apps (synthetic data only)."""

from __future__ import annotations

from typing import Annotated

import pytest
from fastapi import Body, FastAPI, Request
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from core.blueprint import Blueprint, BlueprintMeta, Entity, EntityField, FieldType, Role, Scope
from runtime.api import MAX_IMPORT_BYTES, RuntimeConfig
from runtime.permissions import RuntimePrincipal
from runtime.records import RecordStore
from runtime.schema import apply_schema
from studio.app import create_app
from studio.body_limit import MAX_REQUEST_BODY_BYTES, RequestBodyLimitMiddleware

ADMIN = RuntimePrincipal(role="admin", user_id="u-admin")


def _chunks(total: int, size: int = 64 * 1024):
    sent = 0
    while sent < total:
        part = min(size, total - sent)
        sent += part
        yield b"x" * part


@pytest.fixture
def small_app() -> TestClient:
    app = FastAPI()
    app.add_middleware(RequestBodyLimitMiddleware, max_bytes=100)

    @app.post("/json")
    def json_body(document: Annotated[dict, Body()]) -> dict:
        return {"keys": len(document)}

    @app.post("/raw")
    async def raw_body(request: Request) -> dict:
        return {"bytes": len(await request.body())}

    return TestClient(app)


@pytest.mark.parametrize("path", ["/json", "/raw"])
def test_limit_rejects_declared_and_streamed_oversized_bodies(small_app, path):
    oversized = b'{"a":"' + b"x" * 200 + b'"}'
    headers = {"content-type": "application/json"}

    declared = small_app.post(path, content=oversized, headers=headers)
    streamed = small_app.post(path, content=_chunks(500, 50), headers=headers)

    assert declared.status_code == 413
    # Chunked bodies have no Content-Length; the limit applies while the app reads them.
    assert streamed.status_code == 413
    assert streamed.json() == {"detail": "Treść żądania przekracza limit rozmiaru."}
    assert small_app.post(path, json={"a": 1}).status_code == 200


def test_limit_must_be_positive():
    with pytest.raises(ValueError):
        RequestBodyLimitMiddleware(FastAPI(), max_bytes=0)


@pytest.fixture
def runtime_client() -> tuple[TestClient, RecordStore]:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        future=True,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    blueprint = Blueprint(
        meta=BlueprintMeta(name="Body limit"),
        entities=[
            Entity(
                name="customer",
                label="Klient",
                fields=[EntityField(name="name", label="Nazwa", type=FieldType.LONG_TEXT)],
            )
        ],
        roles=[Role(name="admin", label="Administrator", admin=True)],
    )
    apply_schema(engine, blueprint)
    app = create_app(
        RuntimeConfig(
            blueprint=blueprint,
            engine=engine,
            principal_dependency=lambda: ADMIN,
            migrate_on_startup=False,
        ),
        serve_builder_ui=False,
        include_builder_api=False,
    )
    return TestClient(app), RecordStore(blueprint, engine)


def test_runtime_crud_rejects_bodies_over_the_shared_limit_without_writes(runtime_client):
    client, store = runtime_client
    padding = "x" * MAX_REQUEST_BODY_BYTES

    declared = client.post("/api/runtime/customer", json={"name": padding})
    streamed = client.post(
        "/api/runtime/customer",
        content=_chunks(MAX_REQUEST_BODY_BYTES + 1),
        headers={"content-type": "application/json"},
    )

    assert declared.status_code == 413
    assert streamed.status_code == 413
    assert store.list("customer", ADMIN, Scope.ALL) == []
    assert client.post("/api/runtime/customer", json={"name": "Mały"}).status_code == 201


def test_endpoint_specific_import_limit_still_applies_below_the_shared_limit(runtime_client):
    client, store = runtime_client
    body = b"name\n" + b"x" * MAX_IMPORT_BYTES
    assert len(body) < MAX_REQUEST_BODY_BYTES

    response = client.post(
        "/api/runtime/customer/import/preview",
        params={"format": "csv", "mapping": '{"name":"name"}'},
        content=body,
        headers={"content-type": "text/csv"},
    )

    # Answered by the import endpoint itself, not by the shared middleware.
    assert response.status_code == 413
    assert response.json()["detail"] != "Treść żądania przekracza limit rozmiaru."
    assert store.list("customer", ADMIN, Scope.ALL) == []


def test_builder_api_rejects_oversized_project_save(tmp_path, monkeypatch):
    for name in ("BUSINESS_STUDIO_PREVIEW_KEY", "BUSINESS_STUDIO_DEPLOYMENT_KEY"):
        monkeypatch.delenv(name, raising=False)
    from studio.projects import ProjectStore

    app = create_app(
        project_store=ProjectStore(tmp_path / "projects.sqlite3"), serve_builder_ui=False
    )
    with TestClient(app) as client:
        response = client.put(
            "/api/projects/any",
            content=_chunks(MAX_REQUEST_BODY_BYTES + 1),
            headers={"content-type": "application/json"},
        )
    assert response.status_code == 413
