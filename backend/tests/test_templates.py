"""Tests for exact module-pinned templates and project creation."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from core.module_registry import ModuleRegistry
from core.template_registry import TemplateManifest, TemplateRegistry
from studio.app import create_app
from studio.projects import ProjectStore

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE_ROOT = ROOT / "backend" / "studio" / "template_manifests"
MODULE_ROOT = ROOT / "backend" / "studio" / "module_manifests"


def test_crm_template_is_cataloged_with_its_exact_module_scope(tmp_path):
    store = ProjectStore(tmp_path / "projects.sqlite3")
    with TestClient(create_app(project_store=store, serve_builder_ui=False)) as client:
        catalog = client.get("/api/templates")
        assert catalog.status_code == 200
        assert len(catalog.json()["templates"]) == 1
        template = catalog.json()["templates"][0]
        assert template["manifest"]["id"] == "crm-services"
        assert template["installable"] is True
        assert template["changes_data"] is False
        assert template["module_count"] == 1
        assert template["entity_count"] == 4
        assert template["page_count"] == 5
        assert template["role_count"] == 4

        plan = client.get("/api/templates/crm-services/1.0.0/plan")
        assert plan.status_code == 200
        assert plan.json()["modules"] == [{"id": "business.crm", "version": "1.0.0"}]
        assert plan.json()["entities"] == [
            "crm_company",
            "crm_contact",
            "crm_activity",
            "crm_opportunity",
        ]
        assert plan.json()["creates_project"] is True
        assert plan.json()["changes_data"] is False


def test_template_creation_pins_manifest_and_starts_empty_revision_one(tmp_path):
    store = ProjectStore(tmp_path / "projects.sqlite3")
    modules = ModuleRegistry(root=MODULE_ROOT, runtime_version="0.2.0")
    manifest = modules.get("business.crm", "1.0.0")
    assert manifest is not None
    fingerprint = modules.fingerprint(manifest)

    with TestClient(create_app(project_store=store, serve_builder_ui=False)) as client:
        created = client.post(
            "/api/projects/from-template",
            json={
                "template_id": "crm-services",
                "template_version": "1.0.0",
                "project_name": "CRM — Syntetyczna Firma",
            },
        )
        assert created.status_code == 201, created.text
        result = created.json()
        assert result["template"] == {"id": "crm-services", "version": "1.0.0"}
        assert result["project"]["name"] == "CRM — Syntetyczna Firma"
        assert result["project"]["revision"] == 1
        assert result["blueprint"]["meta"]["name"] == "CRM — Syntetyczna Firma"
        assert result["blueprint"]["theme"]["logo_text"] == "CRM"
        assert result["blueprint"]["modules"] == [
            {
                "id": "business.crm",
                "version": "1.0.0",
                "manifest_sha256": fingerprint,
                    "enabled": True,
                "configuration": {},
                "contributions": {
                    "entities": [
                        "crm_company",
                        "crm_contact",
                        "crm_activity",
                        "crm_opportunity",
                    ],
                    "pages": [
                        "crm_dashboard",
                        "crm_companies",
                        "crm_contacts",
                        "crm_activities",
                        "crm_opportunities",
                    ],
                    "roles": ["crm_manager", "crm_sales", "crm_viewer"],
                    "workflows": [],
                },
            }
        ]
        roles = result["blueprint"]["roles"]
        # Like a blank project: Administrator first (default Preview role), sees all pages.
        assert roles[0]["name"] == "admin"
        assert roles[0]["label"] == "Administrator"
        assert roles[0]["admin"] is True
        assert roles[0].get("pages") is None
        assert [role["name"] for role in roles[1:]] == ["crm_manager", "crm_sales", "crm_viewer"]
        assert result["blueprint"]["entities"]
        assert all("records" not in entity for entity in result["blueprint"]["entities"])

        validation = client.post("/api/blueprint/validate", json=result["blueprint"]).json()
        assert validation["valid"] is True
        assert validation["publishable"] is True
        history = client.get(f"/api/projects/{result['project']['id']}/revisions")
        assert history.status_code == 200
        assert [revision["revision"] for revision in history.json()["revisions"]] == [1]


def test_unavailable_module_makes_template_read_only_and_cannot_create_project(tmp_path):
    store = ProjectStore(tmp_path / "projects.sqlite3")
    empty_registry = ModuleRegistry(manifests=[], runtime_version="0.2.0")
    with TestClient(
        create_app(
            project_store=store,
            module_registry=empty_registry,
            serve_builder_ui=False,
        )
    ) as client:
        template = client.get("/api/templates").json()["templates"][0]
        assert template["installable"] is False
        assert "business.crm" in template["unavailable_reason"]

        response = client.post(
            "/api/projects/from-template",
            json={
                "template_id": "crm-services",
                "template_version": "1.0.0",
                "project_name": "Nieutworzony projekt",
            },
        )
        assert response.status_code == 409
        assert store.list() == []


def test_template_manifest_forbids_records_and_duplicate_module_versions():
    registry = TemplateRegistry(
        TEMPLATE_ROOT,
        ModuleRegistry(root=MODULE_ROOT, runtime_version="0.2.0"),
    )
    source = registry.list()[0].model_dump(mode="json")

    with pytest.raises(ValidationError):
        TemplateManifest.model_validate({**source, "records": [{"customer": "private"}]})

    duplicate_modules = {
        **source,
        "modules": [
            {"id": "business.crm", "version": "1.0.0"},
            {"id": "business.crm", "version": "1.1.0"},
        ],
    }
    with pytest.raises(ValidationError, match="dwóch wersji"):
        TemplateManifest.model_validate(duplicate_modules)


def test_template_administrator_is_added_once_and_does_not_clash_with_module_roles():
    from core.blueprint import Role
    from core.template_registry import _with_administrator

    module_roles = [Role(name="admin", label="Moduł", pages=["crm_dashboard"])]
    roles = _with_administrator(module_roles)
    assert [(role.name, role.admin) for role in roles] == [("admin_2", True), ("admin", False)]
    assert roles[0].pages is None

    existing = [Role(name="owner", label="Właściciel", admin=True)]
    assert _with_administrator(existing) == existing
