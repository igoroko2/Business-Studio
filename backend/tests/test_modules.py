"""Tests for declarative module manifests, dependency plans and Studio catalog routes."""

import copy
import hashlib
import json

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from core.blueprint import Action
from core.module_registry import (
    ModuleManifest,
    ModuleRegistry,
    ModuleRegistryError,
    _compare_versions,
)
from studio.app import create_app
from studio.projects import ProjectStore


def manifest(
    module_id: str,
    *,
    version: str = "1.0.0",
    dependencies: list[dict[str, str]] | None = None,
    compatibility: dict[str, str] | None = None,
    **overrides,
) -> ModuleManifest:
    document = {
        "id": module_id,
        "version": version,
        "name": module_id,
        "category": "business",
        "compatibility": compatibility or {"min_version": "0.2.0"},
        "dependencies": dependencies or [],
        **overrides,
    }
    return ModuleManifest.model_validate(document)


def test_manifest_accepts_blueprint_contributions_and_api_resources():
    result = manifest(
        "business.crm",
        exports={
            "entities": [
                {
                    "name": "client",
                    "label": "Klient",
                    "fields": [{"name": "name", "label": "Nazwa", "type": "text"}],
                }
            ]
        },
        api_resources=[{"entity": "client", "actions": ["read", "create"]}],
    )

    assert result.exports.entities[0].name == "client"
    assert result.api_resources[0].actions == [Action.READ, Action.CREATE]


def test_empty_new_configuration_bindings_keep_legacy_manifest_fingerprint():
    result = manifest("business.crm")
    legacy_document = result.model_dump(mode="json")
    legacy_document.pop("configuration_bindings")
    expected = hashlib.sha256(
        json.dumps(
            legacy_document,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode("utf-8")
    ).hexdigest()

    assert ModuleRegistry.fingerprint(result) == expected


def test_module_configuration_binding_cannot_target_data_or_action_properties():
    raw = _configurable_module().model_dump(mode="json")
    raw["exports"]["pages"][0]["root"]["children"][0] = {
        "id": "heading",
        "type": "button",
        "props": {"text": "Uruchom", "workflow_id": "save_contact"},
    }
    raw["configuration_bindings"]["section_title"]["prop"] = "workflow_id"

    with pytest.raises(ValidationError, match="tylko właściwości ogólne"):
        ModuleManifest.model_validate(raw)


def test_manifest_rejects_unknown_executable_extension_fields():
    with pytest.raises(ValidationError):
        manifest("business.crm", entrypoint="run_user_code")


@pytest.mark.parametrize("name", ["api_key", "apiKey", "access_token", "client_secret"])
def test_manifest_rejects_secret_configuration_fields(name):
    with pytest.raises(ValidationError):
        manifest(
            "business.crm",
            configuration={name: {"type": "text", "label": "Credential"}},
        )


def test_integer_configuration_requires_integer_bounds():
    with pytest.raises(ValidationError, match="liczb całkowitych"):
        manifest(
            "business.crm",
            configuration={"count": {"type": "integer", "label": "Liczba", "min": 1.5}},
        )


def test_manifest_rejects_api_resource_that_is_not_an_exported_entity():
    with pytest.raises(ValidationError):
        manifest("business.crm", api_resources=[{"entity": "client", "actions": ["read"]}])


def test_dependency_plan_validates_combined_blueprint_contributions():
    invalid = manifest(
        "business.crm",
        exports={
            "entities": [
                {
                    "name": "client",
                    "label": "Klient",
                    "fields": [
                        {
                            "name": "contact_id",
                            "label": "Kontakt",
                            "type": "relation",
                            "target": "missing_contact",
                        }
                    ],
                }
            ]
        },
    )
    registry = ModuleRegistry(manifests=[invalid], runtime_version="0.2.0")

    with pytest.raises(ModuleRegistryError, match="Nieprawidłowy wkład Blueprint"):
        registry.dependency_plan(invalid.id, invalid.version)


def test_semver_comparison_obeys_prerelease_and_build_metadata_precedence():
    assert _compare_versions("1.0.0-rc.2", "1.0.0-rc.10") < 0
    assert _compare_versions("1.0.0-rc.10", "1.0.0") < 0
    assert _compare_versions("1.0.0+build.2", "1.0.0+build.10") == 0
    assert _compare_versions(f"{('9' * 90)}.0.0", f"{('1' + '0' * 90)}.0.0") < 0


def test_registry_loads_json_and_sorts_stable_release_before_prerelease(tmp_path):
    (tmp_path / "crm-rc.json").write_text(
        json.dumps(manifest("business.crm", version="1.0.0-rc.2").model_dump(mode="json")),
        encoding="utf-8",
    )
    (tmp_path / "crm-stable.json").write_text(
        json.dumps(manifest("business.crm", version="1.0.0").model_dump(mode="json")),
        encoding="utf-8",
    )
    registry = ModuleRegistry(tmp_path, runtime_version="0.2.0")

    assert [item.version for item in registry.list()] == ["1.0.0", "1.0.0-rc.2"]


def test_registry_rejects_duplicate_exact_versions():
    with pytest.raises(ModuleRegistryError, match="Powtórzony manifest"):
        ModuleRegistry(manifests=[manifest("business.crm"), manifest("business.crm")])


def test_registry_loader_rejects_duplicate_json_keys_and_oversized_files(tmp_path):
    duplicate = tmp_path / "duplicate.json"
    duplicate.write_text('{"id":"first","id":"last"}', encoding="utf-8")
    with pytest.raises(ModuleRegistryError, match="Nieprawidłowy manifest"):
        ModuleRegistry(tmp_path)

    duplicate.unlink()
    oversized = tmp_path / "oversized.json"
    oversized.write_text(" " * 1_048_577, encoding="utf-8")
    with pytest.raises(ModuleRegistryError, match="przekracza limit"):
        ModuleRegistry(tmp_path)


def test_dependency_plan_orders_exact_dependencies_before_module():
    base = manifest("business.contacts", version="2.1.0")
    crm = manifest(
        "business.crm",
        dependencies=[{"id": "business.contacts", "version": "2.1.0"}],
    )
    registry = ModuleRegistry(manifests=[crm, base], runtime_version="0.2.0")

    assert [item.id for item in registry.dependency_plan(crm.id, crm.version)] == [
        "business.contacts",
        "business.crm",
    ]


def test_dependency_plan_rejects_missing_dependency_and_cycle():
    missing = manifest(
        "business.crm", dependencies=[{"id": "business.contacts", "version": "1.0.0"}]
    )
    registry = ModuleRegistry(manifests=[missing], runtime_version="0.2.0")
    with pytest.raises(ModuleRegistryError, match="Brakuje modułu"):
        registry.dependency_plan(missing.id, missing.version)

    left = manifest("business.left", dependencies=[{"id": "business.right", "version": "1.0.0"}])
    right = manifest("business.right", dependencies=[{"id": "business.left", "version": "1.0.0"}])
    registry = ModuleRegistry(manifests=[left, right], runtime_version="0.2.0")
    with pytest.raises(ModuleRegistryError, match="cykl"):
        registry.dependency_plan(left.id, left.version)


def test_dependency_plan_rejects_two_versions_of_same_dependency():
    base_v1 = manifest("business.base", version="1.0.0")
    base_v2 = manifest("business.base", version="2.0.0")
    left = manifest("business.left", dependencies=[{"id": "business.base", "version": "1.0.0"}])
    right = manifest("business.right", dependencies=[{"id": "business.base", "version": "2.0.0"}])
    root = manifest(
        "business.root",
        dependencies=[
            {"id": "business.left", "version": "1.0.0"},
            {"id": "business.right", "version": "1.0.0"},
        ],
    )
    registry = ModuleRegistry(
        manifests=[base_v1, base_v2, left, right, root], runtime_version="0.2.0"
    )

    with pytest.raises(ModuleRegistryError, match="dwóch wersji"):
        registry.dependency_plan(root.id, root.version)


def test_registry_marks_runtime_incompatibility_and_missing_capabilities():
    too_new = manifest(
        "business.crm", compatibility={"min_version": "1.0.0", "max_version": "2.0.0"}
    )
    missing_capability = manifest("business.inventory", required_capabilities=["barcode_scanner"])
    registry = ModuleRegistry(
        manifests=[too_new, missing_capability],
        runtime_version="0.2.0",
        supported_capabilities=["postgresql"],
    )

    assert registry.compatibility_error(too_new)
    assert "barcode_scanner" in registry.compatibility_error(missing_capability)


def test_module_configuration_checks_required_types_ranges_and_unknown_fields():
    module = manifest(
        "business.crm",
        configuration={
            "region": {
                "type": "enum",
                "label": "Region",
                "required": True,
                "options": ["pl", "eu"],
            },
            "limit": {"type": "integer", "label": "Limit", "min": 1, "max": 20},
            "enabled": {"type": "boolean", "label": "Aktywny", "default": True},
            "start_date": {"type": "date", "label": "Start"},
        },
    )
    registry = ModuleRegistry(manifests=[module])
    registry.validate_configuration(
        module,
        {"region": "pl", "limit": 10, "enabled": False, "start_date": "2026-12-09"},
    )

    with pytest.raises(ModuleRegistryError, match="wymaganej"):
        registry.validate_configuration(module, {"limit": 10})
    with pytest.raises(ModuleRegistryError, match="za duża"):
        registry.validate_configuration(module, {"region": "eu", "limit": 21})
    with pytest.raises(ModuleRegistryError, match="nieznane"):
        registry.validate_configuration(module, {"region": "pl", "surprise": "value"})
    with pytest.raises(ModuleRegistryError, match="Niepoprawna wartość"):
        registry.validate_configuration(module, {"region": "pl", "limit": True})


def test_text_configuration_has_a_default_maximum_size():
    module = manifest(
        "business.crm",
        configuration={"notes": {"type": "text", "label": "Notatka"}},
    )
    registry = ModuleRegistry(manifests=[module])

    with pytest.raises(ModuleRegistryError, match="przekracza limit"):
        registry.validate_configuration(module, {"notes": "x" * 4001})


def test_module_catalog_api_lists_empty_catalog_without_fake_modules():
    with TestClient(create_app(module_registry=ModuleRegistry(runtime_version="0.2.0"))) as client:
        response = client.get("/api/modules")

    assert response.status_code == 200
    assert response.json()["runtime_version"] == "0.2.0"
    assert response.json()["modules"] == []


def test_module_catalog_api_exposes_manifest_and_read_only_install_plan():
    contacts = manifest("business.contacts", version="1.1.0")
    crm = manifest(
        "business.crm",
        dependencies=[{"id": "business.contacts", "version": "1.1.0"}],
    )
    registry = ModuleRegistry(manifests=[contacts, crm], runtime_version="0.2.0")
    with TestClient(create_app(module_registry=registry)) as client:
        listing = client.get("/api/modules")
        detail = client.get("/api/modules/business.crm/1.0.0")
        plan = client.get("/api/modules/business.crm/1.0.0/install-plan")

    assert listing.status_code == 200
    assert len(listing.json()["modules"]) == 2
    assert detail.json()["manifest"]["id"] == "business.crm"
    assert plan.json()["install_order"] == [
        {"id": "business.contacts", "version": "1.1.0"},
        {"id": "business.crm", "version": "1.0.0"},
    ]
    assert plan.json()["changes_data"] is False


def test_module_catalog_api_reports_missing_and_broken_dependency_plans():
    broken = manifest(
        "business.crm", dependencies=[{"id": "business.contacts", "version": "1.0.0"}]
    )
    registry = ModuleRegistry(manifests=[broken], runtime_version="0.2.0")
    with TestClient(create_app(module_registry=registry)) as client:
        missing = client.get("/api/modules/business.missing/1.0.0")
        failed_plan = client.get("/api/modules/business.crm/1.0.0/install-plan")

    assert missing.status_code == 404
    assert failed_plan.status_code == 409


def _draft_blueprint() -> dict:
    return {
        "format_version": 1,
        "meta": {"name": "Projekt testowy", "description": ""},
        "entities": [],
        "pages": [],
        "roles": [{"name": "admin", "label": "Administrator", "admin": True}],
        "workflows": [],
    }


def _installable_module(
    module_id: str = "business.contacts",
    *,
    dependencies: list[dict[str, str]] | None = None,
    entity: str = "contact",
    configuration: dict | None = None,
) -> ModuleManifest:
    return manifest(
        module_id,
        dependencies=dependencies,
        configuration=configuration or {},
        exports={
            "entities": [
                {
                    "name": entity,
                    "label": entity.title(),
                    "fields": [{"name": "name", "label": "Nazwa", "type": "text"}],
                }
            ]
        },
    )


def _configurable_module(version: str = "1.0.0", default_title: str = "Klienci"):
    return manifest(
        "business.configurable",
        version=version,
        configuration={
            "section_title": {
                "type": "text",
                "label": "Tytuł sekcji",
                "default": default_title,
                "max_length": 80,
            }
        },
        configuration_bindings={
            "section_title": {
                "page_id": "dashboard",
                "component_id": "heading",
                "prop": "content",
            }
        },
        exports={
            "pages": [
                {
                    "id": "dashboard",
                    "title": "Pulpit",
                    "path": "/",
                    "root": {
                        "id": "root",
                        "type": "page",
                        "props": {"title": "Pulpit"},
                        "children": [
                            {
                                "id": "heading",
                                "type": "text",
                                "props": {"content": default_title, "variant": "heading"},
                            }
                        ],
                    },
                }
            ]
        },
    )


def _install_module(client: TestClient, project: dict, module: ModuleManifest, **payload):
    return client.post(
        f"/api/projects/{project['project']['id']}/modules/{module.id}/install",
        json={
            "version": module.version,
            "expected_revision": project["project"]["revision"],
            **payload,
        },
    )


def test_module_install_adds_dependency_exports_and_exact_pins_in_one_revision(tmp_path):
    contacts = _installable_module(
        configuration={
            "region": {"type": "enum", "label": "Region", "default": "pl", "options": ["pl", "eu"]}
        }
    )
    crm = _installable_module(
        "business.crm",
        dependencies=[{"id": contacts.id, "version": contacts.version}],
        entity="client",
    )
    store = ProjectStore(tmp_path / "projects.sqlite3")
    registry = ModuleRegistry(manifests=[contacts, crm], runtime_version="0.2.0")
    with TestClient(create_app(project_store=store, module_registry=registry)) as client:
        project = client.post("/api/projects", json={"blueprint": _draft_blueprint()}).json()
        response = _install_module(client, project, crm)

        saved = response.json()
        assert response.status_code == 200
        assert saved["installed"] is True
        assert saved["project"]["revision"] == 2
        assert [item["name"] for item in saved["blueprint"]["entities"]] == ["contact", "client"]
        assert [item["id"] for item in saved["blueprint"]["modules"]] == [contacts.id, crm.id]
        assert saved["blueprint"]["modules"][0]["configuration"] == {"region": "pl"}
        assert saved["blueprint"]["modules"][0]["manifest_sha256"] == registry.fingerprint(contacts)
        assert saved["blueprint"]["modules"][0]["contributions"] == {
            "entities": ["contact"],
            "pages": [],
            "roles": [],
            "workflows": [],
        }
        assert saved["blueprint"]["modules"][1]["contributions"] == {
            "entities": ["client"],
            "pages": [],
            "roles": [],
            "workflows": [],
        }
        revisions = client.get(f"/api/projects/{project['project']['id']}/revisions").json()[
            "revisions"
        ]
        assert [item["revision"] for item in revisions] == [2, 1]


def test_module_configuration_is_materialized_and_survives_additive_upgrade(tmp_path):
    original = _configurable_module("1.0.0", "Klienci")
    upgraded = _configurable_module("1.1.0", "Klienci")
    registry = ModuleRegistry(manifests=[original, upgraded], runtime_version="0.2.0")
    store = ProjectStore(tmp_path / "projects.sqlite3")
    with TestClient(create_app(project_store=store, module_registry=registry)) as client:
        project = client.post("/api/projects", json={"blueprint": _draft_blueprint()}).json()
        installed_response = _install_module(
            client,
            project,
            original,
            configuration={original.id: {"section_title": "Klienci strategiczni"}},
        )
        assert installed_response.status_code == 200
        installed = installed_response.json()
        page = installed["blueprint"]["pages"][0]
        assert page["root"]["children"][0]["props"]["content"] == "Klienci strategiczni"

        configured_response = client.put(
            f"/api/projects/{project['project']['id']}/modules/{original.id}/configuration",
            json={
                "expected_revision": installed["project"]["revision"],
                "configuration": {"section_title": "Partnerzy"},
            },
        )
        assert configured_response.status_code == 200
        configured = configured_response.json()
        assert configured["blueprint"]["modules"][0]["configuration"] == {
            "section_title": "Partnerzy"
        }
        configured_page = configured["blueprint"]["pages"][0]
        configured_title = configured_page["root"]["children"][0]["props"]["content"]
        assert configured_title == "Partnerzy"

        upgraded_response = client.post(
            f"/api/projects/{project['project']['id']}/modules/{original.id}/upgrade",
            json={
                "expected_revision": configured["project"]["revision"],
                "target_version": upgraded.version,
                "confirm_changes": True,
            },
        )
        assert upgraded_response.status_code == 200
        result = upgraded_response.json()
        assert result["blueprint"]["modules"][0]["version"] == upgraded.version
        assert result["blueprint"]["modules"][0]["configuration"] == {
            "section_title": "Partnerzy"
        }
        upgraded_title = result["blueprint"]["pages"][0]["root"]["children"][0]["props"]["content"]
        assert upgraded_title == "Partnerzy"


def test_module_configuration_does_not_overwrite_manual_component_edits(tmp_path):
    module = _configurable_module()
    registry = ModuleRegistry(manifests=[module], runtime_version="0.2.0")
    store = ProjectStore(tmp_path / "projects.sqlite3")
    with TestClient(create_app(project_store=store, module_registry=registry)) as client:
        project = client.post("/api/projects", json={"blueprint": _draft_blueprint()}).json()
        installed = _install_module(client, project, module).json()
        customized = copy.deepcopy(installed["blueprint"])
        customized["pages"][0]["root"]["children"][0]["props"]["content"] = "Ręczny tytuł"
        saved = store.save(
            project["project"]["id"],
            customized,
            installed["project"]["revision"],
            "Manual Builder edit",
        )

        response = client.put(
            f"/api/projects/{project['project']['id']}/modules/{module.id}/configuration",
            json={
                "expected_revision": saved["project"]["revision"],
                "configuration": {"section_title": "Nowy tytuł"},
            },
        )
        assert response.status_code == 409
        current = client.get(f"/api/projects/{project['project']['id']}").json()
        customized_page = current["blueprint"]["pages"][0]
        customized_title = customized_page["root"]["children"][0]["props"]["content"]
        assert customized_title == "Ręczny tytuł"
        assert current["blueprint"]["modules"][0]["configuration"] == {"section_title": "Klienci"}


def test_module_install_configuration_errors_are_atomic(tmp_path):
    module = _installable_module(
        configuration={
            "region": {"type": "enum", "label": "Region", "required": True, "options": ["pl", "eu"]}
        }
    )
    store = ProjectStore(tmp_path / "projects.sqlite3")
    with TestClient(
        create_app(
            project_store=store,
            module_registry=ModuleRegistry(manifests=[module], runtime_version="0.2.0"),
        )
    ) as client:
        project = client.post("/api/projects", json={"blueprint": _draft_blueprint()}).json()
        response = _install_module(client, project, module)

        assert response.status_code == 422
        current = client.get(f"/api/projects/{project['project']['id']}").json()
        assert current == project


def test_module_install_never_overwrites_existing_blueprint_entities(tmp_path):
    module = _installable_module()
    blueprint = _draft_blueprint()
    blueprint["entities"] = [
        {
            "name": "contact",
            "label": "Własny kontakt",
            "fields": [{"name": "name", "label": "Nazwa", "type": "text"}],
        }
    ]
    store = ProjectStore(tmp_path / "projects.sqlite3")
    with TestClient(
        create_app(
            project_store=store,
            module_registry=ModuleRegistry(manifests=[module], runtime_version="0.2.0"),
        )
    ) as client:
        project = client.post("/api/projects", json={"blueprint": blueprint}).json()
        response = _install_module(client, project, module)

        assert response.status_code == 409
        assert client.get(f"/api/projects/{project['project']['id']}").json() == project


def test_module_install_rejects_stale_revision_without_overwriting_newer_draft(tmp_path):
    module = _installable_module()
    store = ProjectStore(tmp_path / "projects.sqlite3")
    with TestClient(
        create_app(
            project_store=store,
            module_registry=ModuleRegistry(manifests=[module], runtime_version="0.2.0"),
        )
    ) as client:
        project = client.post("/api/projects", json={"blueprint": _draft_blueprint()}).json()
        changed = {**project["blueprint"], "meta": {"name": "Nowsza wersja", "description": ""}}
        client.put(
            f"/api/projects/{project['project']['id']}",
            json={"blueprint": changed, "expected_revision": 1},
        )
        response = _install_module(client, project, module)

        assert response.status_code == 409
        assert response.json()["detail"]["current_revision"] == 2
        current = client.get(f"/api/projects/{project['project']['id']}").json()
        assert current["blueprint"]["meta"]["name"] == "Nowsza wersja"
        assert current["blueprint"]["modules"] == []


def test_module_install_retry_is_idempotent_and_does_not_create_revision(tmp_path):
    module = _installable_module()
    store = ProjectStore(tmp_path / "projects.sqlite3")
    with TestClient(
        create_app(
            project_store=store,
            module_registry=ModuleRegistry(manifests=[module], runtime_version="0.2.0"),
        )
    ) as client:
        project = client.post("/api/projects", json={"blueprint": _draft_blueprint()}).json()
        installed = _install_module(client, project, module).json()
        retry = _install_module(client, installed, module)

        assert retry.status_code == 200
        assert retry.json()["installed"] is False
        assert retry.json()["project"]["revision"] == 2
        assert (
            len(
                client.get(f"/api/projects/{project['project']['id']}/revisions").json()[
                    "revisions"
                ]
            )
            == 2
        )


def test_module_install_rejects_different_pin_for_already_installed_module(tmp_path):
    module = _installable_module()
    blueprint = _draft_blueprint()
    blueprint["modules"] = [
        {
            "id": module.id,
            "version": "0.9.0",
            "manifest_sha256": "0" * 64,
            "configuration": {},
        }
    ]
    store = ProjectStore(tmp_path / "projects.sqlite3")
    with TestClient(
        create_app(
            project_store=store,
            module_registry=ModuleRegistry(manifests=[module], runtime_version="0.2.0"),
        )
    ) as client:
        project = client.post("/api/projects", json={"blueprint": blueprint}).json()
        response = _install_module(client, project, module)

        assert response.status_code == 409
        assert "inną wersję" in response.json()["detail"]
        assert client.get(f"/api/projects/{project['project']['id']}").json() == project


def test_module_install_rejects_configuration_for_an_already_installed_dependency(tmp_path):
    contacts = _installable_module(
        configuration={
            "region": {
                "type": "enum",
                "label": "Region",
                "default": "pl",
                "options": ["pl", "eu"],
            }
        }
    )
    crm = _installable_module(
        "business.crm",
        dependencies=[{"id": contacts.id, "version": contacts.version}],
        entity="client",
    )
    store = ProjectStore(tmp_path / "projects.sqlite3")
    registry = ModuleRegistry(manifests=[contacts, crm], runtime_version="0.2.0")
    with TestClient(create_app(project_store=store, module_registry=registry)) as client:
        project = client.post("/api/projects", json={"blueprint": _draft_blueprint()}).json()
        installed_contacts = _install_module(
            client,
            project,
            contacts,
            configuration={contacts.id: {"region": "pl"}},
        ).json()
        response = _install_module(
            client,
            installed_contacts,
            crm,
            configuration={contacts.id: {"region": "eu"}},
        )

        assert response.status_code == 409
        assert "osobnej operacji" in response.json()["detail"]
        current = client.get(f"/api/projects/{project['project']['id']}").json()
        assert [item["id"] for item in current["blueprint"]["modules"]] == [contacts.id]
        assert current["blueprint"]["modules"][0]["configuration"] == {"region": "pl"}


def test_module_install_rejects_oversized_configuration_before_project_mutation(tmp_path):
    module = _installable_module(
        configuration={"notes": {"type": "text", "label": "Uwagi", "max_length": 10_000}}
    )
    store = ProjectStore(tmp_path / "projects.sqlite3")
    with TestClient(
        create_app(
            project_store=store,
            module_registry=ModuleRegistry(manifests=[module], runtime_version="0.2.0"),
        )
    ) as client:
        project = client.post("/api/projects", json={"blueprint": _draft_blueprint()}).json()
        response = _install_module(
            client,
            project,
            module,
            configuration={module.id: {"notes": "x" * 70_000}},
        )

        assert response.status_code == 422
        assert "64 KiB" in response.json()["detail"][0]["msg"]
        assert client.get(f"/api/projects/{project['project']['id']}").json() == project


def test_module_activation_is_revision_checked_and_preserves_blueprint_contributions(tmp_path):
    module = _installable_module()
    store = ProjectStore(tmp_path / "projects.sqlite3")
    with TestClient(
        create_app(
            project_store=store,
            module_registry=ModuleRegistry(manifests=[module], runtime_version="0.2.0"),
        )
    ) as client:
        project = client.post("/api/projects", json={"blueprint": _draft_blueprint()}).json()
        installed = _install_module(client, project, module).json()
        project_id = project["project"]["id"]

        plan = client.get(
            f"/api/projects/{project_id}/modules/{module.id}/activation-plan?enabled=false"
        )
        assert plan.status_code == 200
        assert plan.json()["activation"]["retained_entities"] == ["contact"]
        assert plan.json()["activation"]["data_preserved"] is True

        unconfirmed = client.put(
            f"/api/projects/{project_id}/modules/{module.id}/activation",
            json={"enabled": False, "expected_revision": installed["project"]["revision"]},
        )
        assert unconfirmed.status_code == 422

        disabled = client.put(
            f"/api/projects/{project_id}/modules/{module.id}/activation",
            json={
                "enabled": False,
                "expected_revision": installed["project"]["revision"],
                "confirm_changes": True,
            },
        )
        assert disabled.status_code == 200
        disabled_project = disabled.json()
        assert disabled_project["project"]["revision"] == 3
        assert disabled_project["blueprint"]["entities"][0]["name"] == "contact"
        assert disabled_project["blueprint"]["modules"][0]["enabled"] is False

        stale = client.put(
            f"/api/projects/{project_id}/modules/{module.id}/activation",
            json={
                "enabled": True,
                "expected_revision": installed["project"]["revision"],
                "confirm_changes": True,
            },
        )
        assert stale.status_code == 409

        enabled_plan = client.get(
            f"/api/projects/{project_id}/modules/{module.id}/activation-plan?enabled=true"
        )
        assert enabled_plan.status_code == 200
        enabled = client.put(
            f"/api/projects/{project_id}/modules/{module.id}/activation",
            json={
                "enabled": True,
                "expected_revision": disabled_project["project"]["revision"],
                "confirm_changes": True,
            },
        )
        assert enabled.status_code == 200
        assert enabled.json()["blueprint"]["modules"][0]["enabled"] is True


def test_module_activation_blocks_external_references_and_active_dependents(tmp_path):
    contacts = _installable_module()
    crm = _installable_module(
        "business.crm",
        dependencies=[{"id": contacts.id, "version": contacts.version}],
        entity="client",
    )
    store = ProjectStore(tmp_path / "projects.sqlite3")
    registry = ModuleRegistry(manifests=[contacts, crm], runtime_version="0.2.0")
    with TestClient(create_app(project_store=store, module_registry=registry)) as client:
        project = client.post("/api/projects", json={"blueprint": _draft_blueprint()}).json()
        installed = _install_module(client, project, crm).json()
        project_id = project["project"]["id"]

        dependent = client.get(
            f"/api/projects/{project_id}/modules/{contacts.id}/activation-plan?enabled=false"
        )
        assert dependent.status_code == 409
        assert crm.id in dependent.json()["detail"]

        changed = installed["blueprint"]
        changed["roles"][0]["permissions"] = [
            {"entity": "client", "actions": ["read"], "scope": "all"}
        ]
        saved = client.put(
            f"/api/projects/{project_id}",
            json={"blueprint": changed, "expected_revision": installed["project"]["revision"]},
        )
        assert saved.status_code == 200
        external_reference = client.get(
            f"/api/projects/{project_id}/modules/{crm.id}/activation-plan?enabled=false"
        )
        assert external_reference.status_code == 409
        assert "uprawnienie wskazuje" in external_reference.json()["detail"].lower()


def test_module_activation_refuses_legacy_pins_without_contribution_inventory(tmp_path):
    module = _installable_module()
    store = ProjectStore(tmp_path / "projects.sqlite3")
    registry = ModuleRegistry(manifests=[module], runtime_version="0.2.0")
    with TestClient(
        create_app(
            project_store=store,
            module_registry=registry,
        )
    ) as client:
        legacy = _draft_blueprint()
        legacy["entities"] = [item.model_dump(mode="json") for item in module.exports.entities]
        legacy["modules"] = [
            {
                "id": module.id,
                "version": module.version,
                "manifest_sha256": registry.fingerprint(module),
                "configuration": {},
                "contributions": None,
            }
        ]
        project = client.post("/api/projects", json={"blueprint": legacy}).json()

        plan = client.get(
            f"/api/projects/{project['project']['id']}/modules/{module.id}/activation-plan?enabled=false"
        )
        assert plan.status_code == 409
        assert "spisu" in plan.json()["detail"]


def test_module_detach_removes_only_pin_and_retains_all_project_content(tmp_path):
    module = _installable_module()
    store = ProjectStore(tmp_path / "projects.sqlite3")
    registry = ModuleRegistry(manifests=[module], runtime_version="0.2.0")
    with TestClient(create_app(project_store=store, module_registry=registry)) as client:
        project = client.post("/api/projects", json={"blueprint": _draft_blueprint()}).json()
        installed = _install_module(client, project, module).json()
        project_id = project["project"]["id"]
        original_content = {
            key: installed["blueprint"][key]
            for key in ("entities", "pages", "roles", "workflows")
        }

        plan = client.get(f"/api/projects/{project_id}/modules/{module.id}/detach-plan")
        assert plan.status_code == 200
        assert plan.json()["detachment"]["retained_contributions"]["entities"] == ["contact"]
        assert plan.json()["detachment"]["data_preserved"] is True
        assert plan.json()["detachment"]["ownership_known"] is True

        unconfirmed = client.put(
            f"/api/projects/{project_id}/modules/{module.id}/detach",
            json={"expected_revision": installed["project"]["revision"]},
        )
        assert unconfirmed.status_code == 422

        detached = client.put(
            f"/api/projects/{project_id}/modules/{module.id}/detach",
            json={
                "expected_revision": installed["project"]["revision"],
                "confirm_changes": True,
            },
        )
        assert detached.status_code == 200
        result = detached.json()
        assert result["project"]["revision"] == installed["project"]["revision"] + 1
        assert result["blueprint"]["modules"] == []
        assert {key: result["blueprint"][key] for key in original_content} == original_content
        assert result["detachment"]["data_preserved"] is True


def test_module_detach_does_not_infer_legacy_contribution_ownership(tmp_path):
    module = _installable_module()
    store = ProjectStore(tmp_path / "projects.sqlite3")
    registry = ModuleRegistry(manifests=[module], runtime_version="0.2.0")
    with TestClient(create_app(project_store=store, module_registry=registry)) as client:
        project = client.post("/api/projects", json={"blueprint": _draft_blueprint()}).json()
        installed = _install_module(client, project, module).json()
        project_id = project["project"]["id"]
        legacy_blueprint = copy.deepcopy(installed["blueprint"])
        legacy_blueprint["modules"][0]["contributions"] = None
        store.save(
            project_id,
            legacy_blueprint,
            installed["project"]["revision"],
            "Seed legacy pin without ownership inventory",
            allow_module_changes=True,
        )

        plan = client.get(f"/api/projects/{project_id}/modules/{module.id}/detach-plan")
        assert plan.status_code == 200
        detachment = plan.json()["detachment"]
        assert detachment["ownership_known"] is False
        assert detachment["retained_contributions"] is None
        assert detachment["retained_entities"] == []


def test_module_detach_blocks_pinned_dependents_and_disabled_modules(tmp_path):
    contacts = _installable_module()
    crm = _installable_module(
        "business.crm",
        dependencies=[{"id": contacts.id, "version": contacts.version}],
        entity="client",
    )
    store = ProjectStore(tmp_path / "projects.sqlite3")
    registry = ModuleRegistry(manifests=[contacts, crm], runtime_version="0.2.0")
    with TestClient(create_app(project_store=store, module_registry=registry)) as client:
        project = client.post("/api/projects", json={"blueprint": _draft_blueprint()}).json()
        installed = _install_module(client, project, crm).json()
        project_id = project["project"]["id"]

        dependency = client.get(f"/api/projects/{project_id}/modules/{contacts.id}/detach-plan")
        assert dependency.status_code == 409
        assert crm.id in dependency.json()["detail"]

        disabled = client.put(
            f"/api/projects/{project_id}/modules/{crm.id}/activation",
            json={
                "enabled": False,
                "expected_revision": installed["project"]["revision"],
                "confirm_changes": True,
            },
        )
        assert disabled.status_code == 200
        inactive_detach = client.get(
            f"/api/projects/{project_id}/modules/{crm.id}/detach-plan"
        )
        assert inactive_detach.status_code == 409
        assert "Najpierw włącz moduł" in inactive_detach.json()["detail"]


def test_generic_project_save_cannot_bypass_module_activation_plan(tmp_path):
    module = _installable_module()
    store = ProjectStore(tmp_path / "projects.sqlite3")
    with TestClient(
        create_app(
            project_store=store,
            module_registry=ModuleRegistry(manifests=[module], runtime_version="0.2.0"),
        )
    ) as client:
        project = client.post("/api/projects", json={"blueprint": _draft_blueprint()}).json()
        installed = _install_module(client, project, module).json()
        changed = copy.deepcopy(installed["blueprint"])
        changed["modules"][0]["enabled"] = False
        response = client.put(
            f"/api/projects/{project['project']['id']}",
            json={"blueprint": changed, "expected_revision": installed["project"]["revision"]},
        )

        assert response.status_code == 409
        assert "operacji z katalogu modułów" in response.json()["detail"]
        persisted = client.get(f"/api/projects/{project['project']['id']}").json()
        assert persisted["blueprint"] == installed["blueprint"]
        assert persisted["project"]["revision"] == installed["project"]["revision"]

        detached = copy.deepcopy(installed["blueprint"])
        detached["modules"] = []
        bypass_detach = client.put(
            f"/api/projects/{project['project']['id']}",
            json={"blueprint": detached, "expected_revision": installed["project"]["revision"]},
        )
        assert bypass_detach.status_code == 409
