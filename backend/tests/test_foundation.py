"""Testy Studio API: zdrowie usługi, katalog, schemat i walidacja Blueprintu."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from core.blueprint import FORMAT_VERSION, Blueprint, BlueprintMeta
from studio.app import create_app

EXAMPLE = Path(__file__).resolve().parents[2] / "blueprint" / "examples" / "mini-crm.json"


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app())


def test_healthz(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_studio_serves_built_builder_ui(tmp_path):
    (tmp_path / "index.html").write_text("<main>Business Studio Builder</main>", encoding="utf-8")
    (tmp_path / "app.js").write_text("window.studio = true", encoding="utf-8")
    with TestClient(create_app(builder_ui_dir=tmp_path)) as builder_client:
        page = builder_client.get("/")
        asset = builder_client.get("/app.js")

    assert page.status_code == 200
    assert "Business Studio Builder" in page.text
    assert asset.status_code == 200
    assert asset.text == "window.studio = true"


def test_info_reports_blueprint_format_version(client):
    response = client.get("/api/info")
    assert response.status_code == 200
    assert response.json()["blueprint_format_version"] == FORMAT_VERSION


def test_components_endpoint(client):
    data = client.get("/api/components").json()
    assert data["catalog_version"] == 1
    assert "table" in {c["type"] for c in data["components"]}


def test_schema_endpoint(client):
    assert client.get("/api/blueprint/schema").json()["title"].startswith("App Blueprint")


def test_validate_accepts_example(client):
    document = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    data = client.post("/api/blueprint/validate", json=document).json()
    assert data["valid"] and data["publishable"]


def test_validate_reports_problems(client):
    data = client.post("/api/blueprint/validate", json={"meta": {"name": ""}}).json()
    assert not data["valid"]
    assert data["problems"]


def test_blueprint_defaults_to_current_format():
    blueprint = Blueprint(meta=BlueprintMeta(name="Mini CRM"))
    assert blueprint.format_version == FORMAT_VERSION
    assert blueprint.is_supported()


def test_blueprint_rejects_unknown_format():
    blueprint = Blueprint(format_version=999, meta=BlueprintMeta(name="Przyszłość"))
    assert not blueprint.is_supported()


def test_blueprint_requires_name():
    with pytest.raises(ValidationError):
        BlueprintMeta(name="")
