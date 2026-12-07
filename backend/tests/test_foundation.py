"""Testy fundamentu: Studio API odpowiada, Blueprint ma wersję formatu."""

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from core.blueprint import FORMAT_VERSION, Blueprint, BlueprintMeta
from studio.app import create_app


def test_healthz():
    client = TestClient(create_app())
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_info_reports_blueprint_format_version():
    client = TestClient(create_app())
    response = client.get("/api/info")
    assert response.status_code == 200
    assert response.json()["blueprint_format_version"] == FORMAT_VERSION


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
