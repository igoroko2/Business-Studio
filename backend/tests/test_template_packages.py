"""Export/import tests for bounded, privacy-checked portable template packages."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from core.blueprint import Blueprint, BlueprintMeta, BlueprintModule
from core.module_registry import ModuleRegistry
from core.template_packages import (
    MAX_TEMPLATE_PACKAGE_BYTES,
    MAX_TEMPLATE_REQUEST_BYTES,
    PortableTemplatePackage,
    TemplatePackageError,
    build_template_package,
    validate_template_package,
)
from studio.app import create_app
from studio.projects import ProjectStore

ROOT = Path(__file__).resolve().parents[2]
MODULE_ROOT = ROOT / "backend" / "studio" / "module_manifests"


def crm_blueprint(*, name: str = "Projekt firmy testowej") -> Blueprint:
    registry = ModuleRegistry(root=MODULE_ROOT, runtime_version="0.2.0")
    manifest = registry.get("business.crm", "1.0.0")
    assert manifest is not None
    return Blueprint(
        meta=BlueprintMeta(name=name, description="Dane testowe"),
        entities=manifest.exports.entities,
        pages=manifest.exports.pages,
        roles=manifest.exports.roles,
        workflows=manifest.exports.workflows,
        modules=[
            BlueprintModule(
                id=manifest.id,
                version=manifest.version,
                manifest_sha256=registry.fingerprint(manifest),
                configuration={},
            )
        ],
        theme={"logo_text": "Firma testowa"},
    )


def test_export_replaces_identifying_metadata_and_removes_defaults():
    blueprint = crm_blueprint(name="Klient Przykładowy sp. z o.o.")
    document = blueprint.model_dump(mode="json")
    document["entities"][0]["fields"][0]["default"] = "wartość testowa"
    document["entities"][0]["fields"][1]["default"] = 42
    source = Blueprint.model_validate(document)

    package, redactions = build_template_package(
        source,
        name="CRM dla firmy usługowej",
        description="Konfigurowalny szablon CRM",
    )

    assert package.blueprint.meta.name == "CRM dla firmy usługowej"
    assert package.blueprint.meta.description == "Konfigurowalny szablon CRM"
    assert package.blueprint.theme.logo_text == ""
    assert all(
        field.default is None for entity in package.blueprint.entities for field in entity.fields
    )
    assert redactions[0] == "theme.logo_text"
    assert "entities[0].fields[0].default" in redactions
    assert "entities[0].fields[1].default" in redactions
    assert all(path.endswith(".default") or path == "theme.logo_text" for path in redactions)


def test_export_scans_template_name_and_description_for_personal_data():
    with pytest.raises(TemplatePackageError, match="Usuń wartości"):
        build_template_package(
            crm_blueprint(),
            name="CRM dla kontaktu crm-test@example.invalid",
            description="",
        )
    with pytest.raises(TemplatePackageError, match="Usuń wartości"):
        build_template_package(
            crm_blueprint(),
            name="CRM dla firmy usługowej",
            description="Kontakt crm-test@example.invalid",
        )


def test_export_rejects_package_over_size_limit(tmp_path):
    store = ProjectStore(tmp_path / "projects.sqlite3")
    document = crm_blueprint().model_dump(mode="json")
    document["pages"][0]["root"]["props"]["title"] = "x" * (MAX_TEMPLATE_PACKAGE_BYTES + 1)
    project = store.create(document, "Large synthetic Blueprint")

    with TestClient(create_app(project_store=store, serve_builder_ui=False)) as client:
        response = client.post(
            f"/api/projects/{project['project']['id']}/template-package/export",
            json={"name": "Large template", "description": "", "confirm_review": True},
        )
        assert response.status_code == 413
        assert response.json()["detail"] == "Pakiet szablonu przekracza limit 2 MiB."


@pytest.mark.parametrize(
    "props",
    [
        {"caption": "Kontakt: crm-test@example.invalid"},
        {"target": "https://192.168.1.44:8445/live"},
        {"record_rows": [{"company": "Synthetic"}]},
        {"license_key": "production-license-example"},
        {"headers": {"Authorization": "Bearer example-token-value-123456"}},
        {"source": "https://user:password123@example.com/data"},
    ],
)
def test_export_rejects_personal_secrets_private_addresses_and_embedded_records(props):
    blueprint = crm_blueprint()
    document = blueprint.model_dump(mode="json")
    document["pages"][0]["root"]["props"].update(props)
    unsafe = Blueprint.model_validate(document)

    with pytest.raises(TemplatePackageError, match="Usuń wartości"):
        build_template_package(unsafe, name="Bezpieczny szablon", description="")


def test_import_requires_exact_available_module_and_safe_values():
    registry = ModuleRegistry(root=MODULE_ROOT, runtime_version="0.2.0")
    blueprint = crm_blueprint()
    package, _ = build_template_package(blueprint, name="CRM", description="")

    validated = validate_template_package(package, registry)
    assert validated.modules == blueprint.modules

    source = package.model_dump(mode="json")
    source["blueprint"]["modules"][0]["manifest_sha256"] = "0" * 64
    tampered = PortableTemplatePackage.model_validate(source)
    with pytest.raises(TemplatePackageError, match="uległ zmianie"):
        validate_template_package(tampered, registry)


def test_api_exports_reviewed_package_and_imports_it_as_a_new_project(tmp_path):
    store = ProjectStore(tmp_path / "projects.sqlite3")
    source_blueprint = crm_blueprint(name="Dane syntetyczne CRM")
    source = store.create(source_blueprint.model_dump(mode="json"), "Test")

    with TestClient(create_app(project_store=store, serve_builder_ui=False)) as client:
        exported = client.post(
            f"/api/projects/{source['project']['id']}/template-package/export",
            json={"name": "CRM — usługi", "description": "Punkt startowy", "confirm_review": True},
        )
        assert exported.status_code == 200, exported.text
        response = exported.json()
        assert response["package"]["format"] == "business-studio.template"
        assert response["package"]["name"] == "CRM — usługi"
        assert response["package"]["blueprint"]["meta"]["name"] == "CRM — usługi"
        assert "Dane syntetyczne CRM" not in json.dumps(response)
        assert "theme.logo_text" in response["redactions"]

        imported = client.post(
            "/api/projects/from-template-package",
            json={
                "project_name": "CRM odbiorcy",
                "package": response["package"],
                "confirm_review": True,
            },
        )
        assert imported.status_code == 201, imported.text
        created = imported.json()
        assert created["project"]["id"] != source["project"]["id"]
        assert created["project"]["revision"] == 1
        assert created["project"]["name"] == "CRM odbiorcy"
        assert created["blueprint"]["modules"][0]["version"] == "1.0.0"

        rejected = client.post(
            f"/api/projects/{source['project']['id']}/template-package/export",
            json={"name": "Bez potwierdzenia", "description": "", "confirm_review": False},
        )
        assert rejected.status_code == 422


def test_api_rejects_invalid_package_without_creating_a_project(tmp_path):
    store = ProjectStore(tmp_path / "projects.sqlite3")
    package, _ = build_template_package(crm_blueprint(), name="CRM", description="")
    document = package.model_dump(mode="json")
    document["blueprint"]["pages"][0]["root"]["props"]["caption"] = "crm-test@example.invalid"

    with TestClient(create_app(project_store=store, serve_builder_ui=False)) as client:
        response = client.post(
            "/api/projects/from-template-package",
            json={"project_name": "Nie tworzyć", "package": document, "confirm_review": True},
        )
        assert response.status_code == 422
        assert "crm-test@example.invalid" not in response.text
        assert store.list() == []


def test_import_body_is_bounded_and_duplicate_json_keys_are_rejected(tmp_path):
    store = ProjectStore(tmp_path / "projects.sqlite3")
    with TestClient(create_app(project_store=store, serve_builder_ui=False)) as client:
        too_large = client.post(
            "/api/projects/from-template-package",
            content=b" " * (MAX_TEMPLATE_REQUEST_BYTES + 1),
            headers={"Content-Type": "application/json"},
        )
        assert too_large.status_code == 413

        duplicate = client.post(
            "/api/projects/from-template-package",
            content=b'{"project_name":"A","project_name":"B","package":{}}',
            headers={"Content-Type": "application/json"},
        )
        assert duplicate.status_code == 422
        assert store.list() == []


def test_import_rejects_package_over_limit_even_when_request_envelope_fits(tmp_path):
    store = ProjectStore(tmp_path / "projects.sqlite3")
    package, _ = build_template_package(crm_blueprint(), name="CRM", description="")
    document = package.model_dump(mode="json")
    props = document["blueprint"]["pages"][0]["root"]["props"]
    base_size = len(json.dumps(document, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    props["template_note"] = "x" * (MAX_TEMPLATE_PACKAGE_BYTES - base_size + 1)
    request_payload = {
        "project_name": "CRM importowany",
        "package": document,
        "confirm_review": True,
    }
    body = json.dumps(request_payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    assert len(body) <= MAX_TEMPLATE_REQUEST_BYTES

    with TestClient(create_app(project_store=store, serve_builder_ui=False)) as client:
        response = client.post(
            "/api/projects/from-template-package",
            content=body,
            headers={"Content-Type": "application/json"},
        )
        assert response.status_code == 413
        assert store.list() == []
