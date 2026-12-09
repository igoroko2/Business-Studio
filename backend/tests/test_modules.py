"""Tests for declarative module manifests, dependency plans and Studio catalog routes."""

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
    left = manifest(
        "business.left", dependencies=[{"id": "business.base", "version": "1.0.0"}]
    )
    right = manifest(
        "business.right", dependencies=[{"id": "business.base", "version": "2.0.0"}]
    )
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
    with TestClient(
        create_app(module_registry=ModuleRegistry(runtime_version="0.2.0"))
    ) as client:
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
