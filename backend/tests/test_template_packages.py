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
from studio.projects import (
    MAX_IMPORTED_TEMPLATE_COUNT,
    ImportedTemplateCatalogFull,
    ProjectStore,
)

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
                contributions=manifest.blueprint_contributions(),
            )
        ],
        theme={"logo_text": "Firma testowa"},
    )


def crm_package_document() -> dict:
    package, _ = build_template_package(crm_blueprint(), name="CRM", description="")
    return package.model_dump(mode="json")


def disabled_crm_package_document(*, extra_roles: list[dict]) -> dict:
    document = crm_package_document()
    document["blueprint"]["roles"].extend(extra_roles)
    document["blueprint"]["modules"][0]["enabled"] = False
    return document


ADMIN_ROLE = {"name": "admin", "label": "Administrator", "admin": True}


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


def test_import_rejects_forged_contributions_claiming_foreign_resources():
    registry = ModuleRegistry(root=MODULE_ROOT, runtime_version="0.2.0")
    document = crm_package_document()
    document["blueprint"]["roles"].append(
        {"name": "project_auditor", "label": "Audytor projektu", "admin": False}
    )
    contributions = document["blueprint"]["modules"][0]["contributions"]
    # A forged inventory claiming a project-owned role would let a later disable hide it.
    contributions["roles"].append("project_auditor")
    forged = PortableTemplatePackage.model_validate(document)

    with pytest.raises(TemplatePackageError, match="Spis wkładów"):
        validate_template_package(forged, registry)


def test_import_rejects_contributions_that_omit_manifest_resources():
    registry = ModuleRegistry(root=MODULE_ROOT, runtime_version="0.2.0")
    document = crm_package_document()
    document["blueprint"]["modules"][0]["contributions"]["pages"].pop()
    truncated = PortableTemplatePackage.model_validate(document)

    with pytest.raises(TemplatePackageError, match="Spis wkładów"):
        validate_template_package(truncated, registry)


@pytest.mark.parametrize("missing", ["null", "absent"])
def test_import_rejects_pins_without_contribution_inventory(missing):
    registry = ModuleRegistry(root=MODULE_ROOT, runtime_version="0.2.0")
    document = crm_package_document()
    if missing == "null":
        document["blueprint"]["modules"][0]["contributions"] = None
    else:
        document["blueprint"]["modules"][0].pop("contributions")
    legacy = PortableTemplatePackage.model_validate(document)

    with pytest.raises(TemplatePackageError, match="Spis wkładów"):
        validate_template_package(legacy, registry)


def test_import_rejects_disabled_pin_that_leaves_invalid_active_runtime():
    registry = ModuleRegistry(root=MODULE_ROOT, runtime_version="0.2.0")
    document = disabled_crm_package_document(
        extra_roles=[
            ADMIN_ROLE,
            {
                "name": "project_auditor",
                "label": "Audytor projektu",
                "permissions": [{"entity": "crm_company", "actions": ["read"], "scope": "all"}],
            },
        ]
    )
    package = PortableTemplatePackage.model_validate(document)
    # The full stored Blueprint is valid; only the active Runtime view is broken.
    assert package.blueprint.modules[0].enabled is False

    with pytest.raises(TemplatePackageError, match="Aktywny Runtime Blueprint"):
        validate_template_package(package, registry)


def test_import_accepts_valid_package_with_disabled_module():
    registry = ModuleRegistry(root=MODULE_ROOT, runtime_version="0.2.0")
    document = disabled_crm_package_document(extra_roles=[ADMIN_ROLE])
    package = PortableTemplatePackage.model_validate(document)

    validated = validate_template_package(package, registry)

    assert validated.modules[0].enabled is False
    assert (
        validated.modules[0].contributions
        == registry.get("business.crm", "1.0.0").blueprint_contributions()
    )
    # Schema remains stored even though Runtime hides the disabled contributions.
    assert {entity.name for entity in validated.entities} >= {"crm_company", "crm_contact"}


def test_api_rejects_forged_contributions_without_creating_a_project(tmp_path):
    store = ProjectStore(tmp_path / "projects.sqlite3")
    document = crm_package_document()
    document["blueprint"]["roles"].append(
        {"name": "project_auditor", "label": "Audytor projektu", "admin": False}
    )
    document["blueprint"]["modules"][0]["contributions"]["roles"].append("project_auditor")

    with TestClient(create_app(project_store=store, serve_builder_ui=False)) as client:
        response = client.post(
            "/api/projects/from-template-package",
            json={"project_name": "Nie tworzyć", "package": document, "confirm_review": True},
        )
        assert response.status_code == 422
        assert "Spis wkładów" in response.json()["detail"]
        assert store.list() == []


def test_api_rejects_disabled_pin_with_invalid_runtime_without_creating_a_project(tmp_path):
    store = ProjectStore(tmp_path / "projects.sqlite3")
    document = disabled_crm_package_document(
        extra_roles=[
            ADMIN_ROLE,
            {
                "name": "project_auditor",
                "label": "Audytor projektu",
                "permissions": [{"entity": "crm_company", "actions": ["read"], "scope": "all"}],
            },
        ]
    )

    with TestClient(create_app(project_store=store, serve_builder_ui=False)) as client:
        response = client.post(
            "/api/projects/from-template-package",
            json={"project_name": "Nie tworzyć", "package": document, "confirm_review": True},
        )
        assert response.status_code == 422
        assert store.list() == []


@pytest.mark.parametrize(
    "corruption",
    [{"contributions": None}, {"version": "9.9.9"}],
    ids=["legacy-pin-without-inventory", "unavailable-manifest"],
)
def test_api_export_refuses_package_that_import_would_reject(tmp_path, corruption):
    store = ProjectStore(tmp_path / "projects.sqlite3")
    document = crm_blueprint().model_dump(mode="json")
    document["modules"][0].update(corruption)
    project = store.create(document, "Projekt z niezweryfikowanym pinem")

    with TestClient(create_app(project_store=store, serve_builder_ui=False)) as client:
        response = client.post(
            f"/api/projects/{project['project']['id']}/template-package/export",
            json={"name": "CRM", "description": "", "confirm_review": True},
        )
        assert response.status_code == 422
        assert "package" not in response.json()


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


def test_imported_template_catalog_survives_store_reopen_and_delete_keeps_created_project(tmp_path):
    database = tmp_path / "projects.sqlite3"
    store = ProjectStore(database)
    package = crm_package_document()

    with TestClient(create_app(project_store=store, serve_builder_ui=False)) as client:
        saved = client.post(
            "/api/template-catalog/imported",
            json={"package": package, "category": "CRM", "confirm_review": True},
        )
        assert saved.status_code == 201, saved.text
        metadata = saved.json()
        assert metadata["name"] == "CRM"
        assert metadata["category"] == "CRM"
        assert metadata["version"] == "Pakiet v1"
        assert metadata["compatible"] is True
        assert metadata["changes_data"] is False
        assert "package_json" not in metadata
        template_id = metadata["id"]

    # A new store instance simulates Builder/Studio restart while retaining the configured DB.
    restarted_app = create_app(project_store=ProjectStore(database), serve_builder_ui=False)
    with TestClient(restarted_app) as restarted:
        listing = restarted.get("/api/template-catalog/imported")
        assert listing.status_code == 200
        assert listing.json()["templates"] == [metadata]

        created = restarted.post(
            f"/api/template-catalog/imported/{template_id}/projects",
            json={"project_name": "CRM z katalogu"},
        )
        assert created.status_code == 201, created.text
        project_id = created.json()["project"]["id"]
        assert created.json()["project"]["name"] == "CRM z katalogu"
        assert created.json()["blueprint"]["meta"]["name"] == "CRM z katalogu"
        assert created.json()["template"] == {"catalog_id": template_id, "format_version": 1}

        deleted = restarted.delete(f"/api/template-catalog/imported/{template_id}")
        assert deleted.status_code == 204
        assert restarted.get("/api/template-catalog/imported").json()["templates"] == []

        still_exists = restarted.get(f"/api/projects/{project_id}")
        assert still_exists.status_code == 200
        assert still_exists.json()["project"]["name"] == "CRM z katalogu"


@pytest.mark.parametrize(
    ("unsafe_props", "sensitive_value"),
    [
        ({"caption": "client@example.invalid"}, "client@example.invalid"),
        (
            {"record_rows": [{"company": "synthetic-record-placeholder"}]},
            "synthetic-record-placeholder",
        ),
        ({"license_key": "synthetic-license-placeholder"}, "synthetic-license-placeholder"),
    ],
)
def test_imported_template_catalog_refuses_unreviewed_or_unsafe_packages(
    tmp_path, unsafe_props, sensitive_value
):
    store = ProjectStore(tmp_path / "projects.sqlite3")
    unsafe = crm_package_document()
    unsafe["blueprint"]["pages"][0]["root"]["props"].update(unsafe_props)

    with TestClient(create_app(project_store=store, serve_builder_ui=False)) as client:
        unreviewed = client.post(
            "/api/template-catalog/imported",
            json={"package": crm_package_document(), "category": "CRM", "confirm_review": False},
        )
        assert unreviewed.status_code == 422

        unsafe_response = client.post(
            "/api/template-catalog/imported",
            json={"package": unsafe, "category": "CRM", "confirm_review": True},
        )
        assert unsafe_response.status_code == 422
        assert sensitive_value not in unsafe_response.text
        assert client.get("/api/template-catalog/imported").json()["templates"] == []


def test_imported_template_catalog_is_bounded(tmp_path):
    store = ProjectStore(tmp_path / "projects.sqlite3")
    package = crm_package_document()
    for _ in range(MAX_IMPORTED_TEMPLATE_COUNT):
        store.add_imported_template(name="CRM", category="CRM", package=package)
    with pytest.raises(ImportedTemplateCatalogFull, match="limit liczby szablonów"):
        store.add_imported_template(name="CRM", category="CRM", package=package)


def test_catalog_import_rejects_duplicate_json_keys(tmp_path):
    store = ProjectStore(tmp_path / "projects.sqlite3")
    package = crm_package_document()
    package_text = json.dumps(package, ensure_ascii=False, separators=(",", ":"))
    duplicate_package_text = package_text.replace(
        '{"format":',
        '{"name":"Podrobiona nazwa","format":',
        1,
    )
    assert duplicate_package_text != package_text

    with TestClient(create_app(project_store=store, serve_builder_ui=False)) as client:
        response = client.post(
            "/api/template-catalog/imported?category=CRM&confirm_review=true",
            content=duplicate_package_text,
            headers={"Content-Type": "application/json"},
        )
        assert response.status_code == 422
        assert client.get("/api/template-catalog/imported").json()["templates"] == []
