"""Safe, explicit updates of installed declarative modules."""

import copy
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from core.blueprint import Blueprint
from core.module_registry import ModuleManifest, ModuleRegistry
from studio.app import create_app
from studio.module_lifecycle import (
    ModuleActivationError,
    ModuleUpgradeError,
    prepare_module_activation,
    prepare_module_upgrade,
)
from studio.projects import ProjectStore


def _manifest(
    version: str,
    fields: list[dict],
    *,
    configuration: dict | None = None,
    pages: list[dict] | None = None,
    roles: list[dict] | None = None,
    workflows: list[dict] | None = None,
) -> ModuleManifest:
    return ModuleManifest.model_validate(
        {
            "id": "business.contacts",
            "version": version,
            "name": "Contacts",
            "category": "business",
            "compatibility": {"min_version": "0.2.0"},
            "configuration": configuration or {},
            "exports": {
                "entities": [
                    {
                        "name": "contact",
                        "label": "Kontakt",
                        "fields": fields,
                    }
                ],
                "pages": pages or [],
                "roles": roles or [],
                "workflows": workflows or [],
            },
        }
    )


def _project(client: TestClient) -> dict:
    return client.post(
        "/api/projects",
        json={
            "blueprint": {
                "format_version": 1,
                "meta": {"name": "Projekt testowy", "description": ""},
                "entities": [],
                "pages": [],
                "roles": [{"name": "admin", "label": "Administrator", "admin": True}],
                "workflows": [],
            }
        },
    ).json()


def _install(client: TestClient, project: dict, manifest: ModuleManifest) -> dict:
    return client.post(
        f"/api/projects/{project['project']['id']}/modules/{manifest.id}/install",
        json={"version": manifest.version, "expected_revision": project["project"]["revision"]},
    ).json()


def _update(
    client: TestClient,
    project_id: str,
    *,
    target: str,
    revision: int,
    module_id: str = "business.contacts",
    confirm=True,
):
    return client.post(
        f"/api/projects/{project_id}/modules/{module_id}/upgrade",
        json={
            "target_version": target,
            "expected_revision": revision,
            "confirm_changes": confirm,
        },
    )


def test_module_upgrade_preview_is_read_only_and_confirmed_apply_creates_one_revision(tmp_path):
    original = _manifest(
        "1.0.0", [{"name": "name", "label": "Nazwa", "type": "text", "required": True}]
    )
    target = _manifest(
        "1.1.0",
        [
            {"name": "name", "label": "Nazwa", "type": "text", "required": True},
            {"name": "email", "label": "E-mail", "type": "email"},
        ],
    )
    registry = ModuleRegistry(manifests=[original, target], runtime_version="0.2.0")
    store = ProjectStore(tmp_path / "projects.sqlite3")
    with TestClient(create_app(project_store=store, module_registry=registry)) as client:
        project = _project(client)
        installed = _install(client, project, original)
        project_id = project["project"]["id"]

        preview = client.get(
            f"/api/projects/{project_id}/modules/{original.id}/upgrade-plan",
            params={"target_version": target.version},
        )
        before = client.get(f"/api/projects/{project_id}").json()
        missing_confirmation = _update(
            client,
            project_id,
            target=target.version,
            revision=installed["project"]["revision"],
            confirm=False,
        )
        updated = _update(
            client,
            project_id,
            target=target.version,
            revision=installed["project"]["revision"],
        )
        revisions = client.get(f"/api/projects/{project_id}/revisions").json()["revisions"]

    assert preview.status_code == 200
    assert preview.json()["project_revision"] == 2
    assert preview.json()["upgrade"]["added"]["entities"] == []
    assert preview.json()["upgrade"]["updated"]["entities"] == [
        {"name": "contact", "added_fields": ["email"]}
    ]
    assert preview.json()["upgrade"]["removed"] == {
        "entities": [],
        "pages": [],
        "roles": [],
        "workflows": [],
    }
    assert before["project"]["revision"] == 2
    assert missing_confirmation.status_code == 422
    assert updated.status_code == 200, updated.text
    assert updated.json()["upgraded"] is True
    assert updated.json()["project"]["revision"] == 3
    assert updated.json()["blueprint"]["modules"][0]["version"] == "1.1.0"
    assert updated.json()["blueprint"]["modules"][0]["contributions"] == {
        "entities": ["contact"],
        "pages": [],
        "roles": [],
        "workflows": [],
    }
    assert [field["name"] for field in updated.json()["blueprint"]["entities"][0]["fields"]] == [
        "name",
        "email",
    ]
    assert [entry["revision"] for entry in revisions] == [3, 2, 1]


def test_module_upgrade_rejects_stale_revision_and_does_not_mutate_project(tmp_path):
    original = _manifest("1.0.0", [{"name": "name", "label": "Nazwa", "type": "text"}])
    target = _manifest(
        "1.1.0",
        [
            {"name": "name", "label": "Nazwa", "type": "text"},
            {"name": "email", "label": "E-mail", "type": "email"},
        ],
    )
    registry = ModuleRegistry(manifests=[original, target], runtime_version="0.2.0")
    store = ProjectStore(tmp_path / "projects.sqlite3")
    with TestClient(create_app(project_store=store, module_registry=registry)) as client:
        project = _project(client)
        installed = _install(client, project, original)
        project_id = project["project"]["id"]
        changed = {
            **installed["blueprint"],
            "meta": {"name": "Nowsza nazwa", "description": ""},
        }
        saved = client.put(
            f"/api/projects/{project_id}",
            json={"blueprint": changed, "expected_revision": 2},
        ).json()
        stale = _update(client, project_id, target=target.version, revision=2)
        current = client.get(f"/api/projects/{project_id}").json()

    assert saved["project"]["revision"] == 3
    assert stale.status_code == 409
    assert stale.json()["detail"]["current_revision"] == 3
    assert current["blueprint"]["meta"]["name"] == "Nowsza nazwa"
    assert current["blueprint"]["modules"][0]["version"] == "1.0.0"


def test_module_upgrade_preserves_builder_customizations_and_adds_optional_field(tmp_path):
    original_page = {
        "id": "contacts",
        "title": "Kontakty",
        "path": "/contacts",
        "root": {
            "id": "contacts_root",
            "type": "page",
            "props": {"title": "Kontakty"},
            "children": [
                {"id": "contacts_text", "type": "text", "props": {"content": "Kontakty"}}
            ],
        },
    }
    newer_page = {
        **original_page,
        "title": "Lista kontaktów",
        "root": {
            **original_page["root"],
            "props": {"title": "Lista kontaktów"},
            "children": [
                {"id": "contacts_text", "type": "text", "props": {"content": "Lista kontaktów"}}
            ],
        },
    }
    original = _manifest(
        "1.0.0",
        [
            {"name": "name", "label": "Nazwa", "type": "text"},
            {"name": "phone", "label": "Telefon", "type": "phone"},
        ],
        pages=[original_page],
    )
    target = _manifest(
        "1.1.0",
        [
            {"name": "name", "label": "Nazwa kontaktu", "type": "text"},
            {"name": "phone", "label": "Telefon", "type": "phone"},
            {"name": "email", "label": "E-mail", "type": "email"},
        ],
        pages=[newer_page],
    )
    registry = ModuleRegistry(manifests=[original, target], runtime_version="0.2.0")
    store = ProjectStore(tmp_path / "projects.sqlite3")
    with TestClient(create_app(project_store=store, module_registry=registry)) as client:
        project = _project(client)
        installed = _install(client, project, original)
        project_id = project["project"]["id"]
        edited = installed["blueprint"]
        edited_entity = edited["entities"][0]
        edited_entity["label"] = "Kontakty partnerów"
        edited_entity["fields"][0]["label"] = "Nazwa kontaktu klienta"
        edited_entity["fields"].append(
            {"name": "notes", "label": "Notatki klienta", "type": "long_text"}
        )
        edited_entity["fields"] = [
            edited_entity["fields"][1],
            edited_entity["fields"][0],
            edited_entity["fields"][2],
        ]
        edited_page = edited["pages"][0]
        edited_page["title"] = "Moja lista kontaktów"
        edited_page["root"]["props"]["title"] = "Moja lista kontaktów"
        edited_page["root"]["children"][0]["props"]["content"] = "Widok dopasowany do firmy"
        saved = client.put(
            f"/api/projects/{project_id}",
            json={"blueprint": edited, "expected_revision": 2},
        ).json()
        preview = client.get(
            f"/api/projects/{project_id}/modules/{original.id}/upgrade-plan",
            params={"target_version": target.version},
        )
        updated = _update(
            client,
            project_id,
            target=target.version,
            revision=saved["project"]["revision"],
        )
        current = client.get(f"/api/projects/{project_id}").json()

    assert preview.status_code == 200
    assert preview.json()["upgrade"]["preserved_customizations"] == {
        "entities": [
            {
                "name": "contact",
                "custom_fields": ["notes"],
                "customized_field_labels": ["name"],
                "customized_properties": ["label"],
                "field_order_preserved": True,
            }
        ],
        "pages": ["contacts"],
    }
    assert updated.status_code == 200, updated.text
    upgraded = updated.json()["blueprint"]
    upgraded_entity = upgraded["entities"][0]
    assert upgraded_entity["label"] == "Kontakty partnerów"
    assert [field["name"] for field in upgraded_entity["fields"]] == [
        "phone", "name", "notes", "email"
    ]
    assert upgraded_entity["fields"][1]["label"] == "Nazwa kontaktu klienta"
    assert upgraded["pages"][0] == edited_page
    assert current["blueprint"]["modules"][0]["version"] == "1.1.0"


def test_module_upgrade_still_blocks_destructive_schema_changes(tmp_path):
    original = _manifest(
        "1.0.0", [{"name": "name", "label": "Nazwa", "type": "text"}]
    )
    optional_addition = _manifest(
        "1.1.0",
        [
            {"name": "name", "label": "Nazwa", "type": "text"},
            {"name": "email", "label": "E-mail", "type": "email"},
        ],
    )
    required_addition = _manifest(
        "1.2.0",
        [
            {"name": "name", "label": "Nazwa", "type": "text"},
            {"name": "email", "label": "E-mail", "type": "email", "required": True},
        ],
    )
    removed_field = _manifest(
        "1.3.0", [{"name": "email", "label": "E-mail", "type": "email"}]
    )
    registry = ModuleRegistry(
        manifests=[original, optional_addition, required_addition, removed_field],
        runtime_version="0.2.0",
    )
    store = ProjectStore(tmp_path / "projects.sqlite3")
    with TestClient(create_app(project_store=store, module_registry=registry)) as client:
        project = _project(client)
        installed = _install(client, project, original)
        project_id = project["project"]["id"]
        changed = copy.deepcopy(installed["blueprint"])
        changed["entities"][0]["fields"][0]["max_length"] = 80
        saved = client.put(
            f"/api/projects/{project_id}",
            json={"blueprint": changed, "expected_revision": installed["project"]["revision"]},
        ).json()
        shape_change = client.get(
            f"/api/projects/{project_id}/modules/{original.id}/upgrade-plan",
            params={"target_version": optional_addition.version},
        )
        reset = client.put(
            f"/api/projects/{project_id}",
            json={
                "blueprint": installed["blueprint"],
                "expected_revision": saved["project"]["revision"],
            },
        ).json()
        required = client.get(
            f"/api/projects/{project_id}/modules/{original.id}/upgrade-plan",
            params={"target_version": required_addition.version},
        )
        removed = client.get(
            f"/api/projects/{project_id}/modules/{original.id}/upgrade-plan",
            params={"target_version": removed_field.version},
        )
        current = client.get(f"/api/projects/{project_id}").json()

    assert shape_change.status_code == 409
    assert "Ograniczenia pola contact.name zostały zmienione" in shape_change.json()["detail"]
    assert required.status_code == 409
    assert "musi być opcjonalne" in required.json()["detail"]
    assert removed.status_code == 409
    assert "Aktualizacja usuwa pole contact.name" in removed.json()["detail"]
    assert current["project"]["revision"] == reset["project"]["revision"]
    assert current["blueprint"]["modules"][0]["version"] == "1.0.0"


def test_module_upgrade_blocks_modified_role_and_workflow_contributions(tmp_path):
    roles = [
        {
            "name": "contacts_reader",
            "label": "Czytelnik kontaktów",
            "permissions": [{"entity": "contact", "actions": ["read"]}],
        }
    ]
    workflows = [
        {
            "id": "contacts_process",
            "name": "Proces kontaktu",
            "trigger": {"event": "manual"},
            "steps": [{"type": "set_variable", "name": "result", "value": "ok"}],
        }
    ]
    original = _manifest(
        "1.0.0",
        [{"name": "name", "label": "Nazwa", "type": "text"}],
        roles=roles,
        workflows=workflows,
    )
    target = _manifest(
        "1.1.0",
        [
            {"name": "name", "label": "Nazwa", "type": "text"},
            {"name": "email", "label": "E-mail", "type": "email"},
        ],
        roles=roles,
        workflows=workflows,
    )
    registry = ModuleRegistry(manifests=[original, target], runtime_version="0.2.0")
    store = ProjectStore(tmp_path / "projects.sqlite3")
    with TestClient(create_app(project_store=store, module_registry=registry)) as client:
        project = _project(client)
        installed = _install(client, project, original)
        project_id = project["project"]["id"]
        changed_role = copy.deepcopy(installed["blueprint"])
        changed_role["roles"][1]["label"] = "Czytelnik projektu"
        role_saved = client.put(
            f"/api/projects/{project_id}",
            json={"blueprint": changed_role, "expected_revision": installed["project"]["revision"]},
        ).json()
        role_plan = client.get(
            f"/api/projects/{project_id}/modules/{original.id}/upgrade-plan",
            params={"target_version": target.version},
        )
        changed_workflow = client.get(f"/api/projects/{project_id}").json()["blueprint"]
        changed_workflow["roles"][1] = installed["blueprint"]["roles"][1]
        changed_workflow["workflows"][0]["steps"][0]["value"] = "custom"
        client.put(
            f"/api/projects/{project_id}",
            json={
                "blueprint": changed_workflow,
                "expected_revision": role_saved["project"]["revision"],
            },
        )
        workflow_plan = client.get(
            f"/api/projects/{project_id}/modules/{original.id}/upgrade-plan",
            params={"target_version": target.version},
        )

    assert role_plan.status_code == 409
    assert "Zmiany ról i workflow" in role_plan.json()["detail"]
    assert workflow_plan.status_code == 409
    assert "Zmiany ról i workflow" in workflow_plan.json()["detail"]


def test_module_upgrade_blocks_unknown_legacy_ownership(tmp_path):
    original = _manifest(
        "1.0.0", [{"name": "name", "label": "Nazwa", "type": "text"}]
    )
    target = _manifest(
        "1.1.0",
        [
            {"name": "name", "label": "Nazwa", "type": "text"},
            {"name": "email", "label": "E-mail", "type": "email"},
        ],
    )
    registry = ModuleRegistry(manifests=[original, target], runtime_version="0.2.0")
    store = ProjectStore(tmp_path / "projects.sqlite3")
    with TestClient(create_app(project_store=store, module_registry=registry)) as client:
        project = _project(client)
        installed = _install(client, project, original)

    blueprint = Blueprint.model_validate(installed["blueprint"])
    legacy_pin = blueprint.modules[0].model_copy(update={"contributions": None})
    legacy_blueprint = blueprint.model_copy(update={"modules": [legacy_pin]})
    with pytest.raises(ModuleUpgradeError, match="Nie można zweryfikować własności wkładów"):
        prepare_module_upgrade(legacy_blueprint, registry, original.id, target.version)


def test_module_configuration_update_is_revisioned_validated_and_idempotent(tmp_path):
    manifest = _manifest(
        "1.0.0",
        [{"name": "name", "label": "Nazwa", "type": "text"}],
        configuration={
            "region": {
                "type": "enum",
                "label": "Region",
                "required": True,
                "options": ["pl", "eu"],
            },
            "limit": {
                "type": "integer",
                "label": "Limit",
                "default": 10,
                "min": 1,
                "max": 20,
            },
        },
    )
    registry = ModuleRegistry(manifests=[manifest], runtime_version="0.2.0")
    store = ProjectStore(tmp_path / "projects.sqlite3")
    with TestClient(create_app(project_store=store, module_registry=registry)) as client:
        project = _project(client)
        project_id = project["project"]["id"]
        installed = client.post(
            f"/api/projects/{project_id}/modules/{manifest.id}/install",
            json={
                "version": manifest.version,
                "expected_revision": project["project"]["revision"],
                "configuration": {manifest.id: {"region": "pl"}},
            },
        ).json()
        path = f"/api/projects/{project_id}/modules/{manifest.id}/configuration"
        invalid = client.put(
            path,
            json={
                "expected_revision": installed["project"]["revision"],
                "configuration": {"region": "us", "limit": 21},
            },
        )
        current_after_invalid = client.get(f"/api/projects/{project_id}").json()
        updated = client.put(
            path,
            json={
                "expected_revision": installed["project"]["revision"],
                "configuration": {"region": "eu", "limit": 15},
            },
        )
        unchanged = client.put(
            path,
            json={
                "expected_revision": updated.json()["project"]["revision"],
                "configuration": {"region": "eu", "limit": 15},
            },
        )
        revisions = client.get(f"/api/projects/{project_id}/revisions").json()["revisions"]

    assert invalid.status_code == 422
    assert current_after_invalid["project"]["revision"] == 2
    assert current_after_invalid["blueprint"]["modules"][0]["configuration"] == {
        "region": "pl",
        "limit": 10,
    }
    assert updated.status_code == 200, updated.text
    assert updated.json()["configured"] is True
    assert updated.json()["project"]["revision"] == 3
    assert updated.json()["blueprint"]["modules"][0]["configuration"] == {
        "region": "eu",
        "limit": 15,
    }
    assert unchanged.status_code == 200
    assert unchanged.json()["configured"] is False
    assert unchanged.json()["project"]["revision"] == 3
    assert [entry["revision"] for entry in revisions] == [3, 2, 1]


def test_module_configuration_rejects_stale_or_unknown_module_without_changes(tmp_path):
    manifest = _manifest("1.0.0", [{"name": "name", "label": "Nazwa", "type": "text"}])
    registry = ModuleRegistry(manifests=[manifest], runtime_version="0.2.0")
    store = ProjectStore(tmp_path / "projects.sqlite3")
    with TestClient(create_app(project_store=store, module_registry=registry)) as client:
        project = _project(client)
        installed = _install(client, project, manifest)
        project_id = project["project"]["id"]
        path = f"/api/projects/{project_id}/modules/{manifest.id}/configuration"
        stale = client.put(
            path,
            json={"expected_revision": 1, "configuration": {}},
        )
        missing = client.put(
            f"/api/projects/{project_id}/modules/business.missing/configuration",
            json={"expected_revision": installed["project"]["revision"], "configuration": {}},
        )
        current = client.get(f"/api/projects/{project_id}").json()

    assert stale.status_code == 409
    assert stale.json()["detail"]["current_revision"] == 2
    assert missing.status_code == 404
    assert current["project"]["revision"] == 2


def test_bundled_crm_upgrade_adds_only_optional_company_website_field(tmp_path):
    manifests = Path(__file__).resolve().parents[1] / "studio" / "module_manifests"
    registry = ModuleRegistry(root=manifests, runtime_version="0.2.0")
    store = ProjectStore(tmp_path / "projects.sqlite3")
    with TestClient(create_app(project_store=store, module_registry=registry)) as client:
        project = _project(client)
        original = registry.get("business.crm", "1.0.0")
        assert original is not None
        installed = _install(client, project, original)
        preview = client.get(
            f"/api/projects/{project['project']['id']}/modules/business.crm/upgrade-plan",
            params={"target_version": "1.1.0"},
        )
        updated = _update(
            client,
            project["project"]["id"],
            target="1.1.0",
            revision=installed["project"]["revision"],
            module_id="business.crm",
        )

    assert preview.status_code == 200
    assert preview.json()["upgrade"]["updated"]["entities"] == [
        {"name": "crm_company", "added_fields": ["website"]}
    ]
    assert preview.json()["upgrade"]["updated"]["pages"] == ["crm_companies"]
    assert installed["project"]["revision"] == preview.json()["project_revision"] == 2
    assert updated.status_code == 200, updated.text
    assert updated.json()["project"]["revision"] == 3
    assert updated.json()["blueprint"]["modules"][0]["version"] == "1.1.0"
    company = next(
        entity
        for entity in updated.json()["blueprint"]["entities"]
        if entity["name"] == "crm_company"
    )
    website = next(field for field in company["fields"] if field["name"] == "website")
    assert website["required"] is False


def test_bundled_crm_upgrade_adds_optional_tags_additively(tmp_path):
    manifests = Path(__file__).resolve().parents[1] / "studio" / "module_manifests"
    registry = ModuleRegistry(root=manifests, runtime_version="0.2.0")
    store = ProjectStore(tmp_path / "projects.sqlite3")
    with TestClient(create_app(project_store=store, module_registry=registry)) as client:
        project = _project(client)
        original = registry.get("business.crm", "1.1.0")
        assert original is not None
        installed = _install(client, project, original)
        preview = client.get(
            f"/api/projects/{project['project']['id']}/modules/business.crm/upgrade-plan",
            params={"target_version": "1.2.0"},
        )
        updated = _update(
            client,
            project["project"]["id"],
            target="1.2.0",
            revision=installed["project"]["revision"],
            module_id="business.crm",
        )

    assert preview.status_code == 200
    assert preview.json()["upgrade"]["added"]["entities"] == []
    assert preview.json()["upgrade"]["updated"]["entities"] == [
        {"name": name, "added_fields": ["tags"]}
        for name in ("crm_activity", "crm_company", "crm_contact", "crm_opportunity")
    ]
    assert preview.json()["upgrade"]["removed"] == {
        "entities": [],
        "pages": [],
        "roles": [],
        "workflows": [],
    }
    assert updated.status_code == 200, updated.text
    assert updated.json()["blueprint"]["modules"][0]["version"] == "1.2.0"


def _activation_blueprint(manifest: ModuleManifest, registry: ModuleRegistry, **pin) -> Blueprint:
    exports = manifest.exports
    return Blueprint.model_validate(
        {
            "format_version": 1,
            "meta": {"name": "Projekt testowy", "description": ""},
            "entities": [item.model_dump(mode="json") for item in exports.entities]
            + [
                {
                    "name": "project_note",
                    "label": "Notatka",
                    "fields": [{"name": "title", "label": "Tytuł", "type": "text"}],
                }
            ],
            "pages": [],
            "roles": [{"name": "admin", "label": "Administrator", "admin": True}],
            "workflows": [],
            "modules": [
                {
                    "id": manifest.id,
                    "version": manifest.version,
                    "manifest_sha256": registry.fingerprint(manifest),
                    "configuration": {},
                    "contributions": manifest.blueprint_contributions().model_dump(mode="json"),
                    **pin,
                }
            ],
        }
    )


@pytest.mark.parametrize("enabled", [True, False])
def test_module_activation_accepts_exact_pin_including_no_op(enabled):
    manifest = _manifest("1.0.0", [{"name": "name", "label": "Nazwa", "type": "text"}])
    registry = ModuleRegistry(manifests=[manifest], runtime_version="0.2.0")
    blueprint = _activation_blueprint(manifest, registry, enabled=enabled)

    candidate, activation = prepare_module_activation(blueprint, registry, manifest.id, enabled)

    assert candidate is blueprint
    assert activation["changed"] is False
    assert activation["contributions"]["entities"] == ["contact"]


@pytest.mark.parametrize("target_enabled", [True, False])
@pytest.mark.parametrize(
    "corruption",
    [
        {"contributions": {"entities": ["contact", "project_note"]}},
        {"contributions": {"entities": []}},
        {"contributions": None},
        {"manifest_sha256": "0" * 64},
    ],
    ids=["foreign-resource", "omitted-resource", "missing-inventory", "manifest-sha"],
)
def test_module_activation_rejects_corrupted_pin_even_for_no_op(corruption, target_enabled):
    manifest = _manifest("1.0.0", [{"name": "name", "label": "Nazwa", "type": "text"}])
    registry = ModuleRegistry(manifests=[manifest], runtime_version="0.2.0")
    # The pin already has the requested state, so the old code returned a "safe" no-op.
    blueprint = _activation_blueprint(manifest, registry, enabled=target_enabled, **corruption)

    with pytest.raises(ModuleActivationError):
        prepare_module_activation(blueprint, registry, manifest.id, target_enabled)


def test_module_activation_api_rejects_no_op_for_forged_inventory(tmp_path):
    manifest = _manifest("1.0.0", [{"name": "name", "label": "Nazwa", "type": "text"}])
    registry = ModuleRegistry(manifests=[manifest], runtime_version="0.2.0")
    forged = _activation_blueprint(
        manifest, registry, contributions={"entities": ["contact", "project_note"]}
    )
    store = ProjectStore(tmp_path / "projects.sqlite3")
    project = store.create(forged.model_dump(mode="json"), "Uszkodzony pin")
    project_id = project["project"]["id"]

    with TestClient(create_app(project_store=store, module_registry=registry)) as client:
        plan = client.get(
            f"/api/projects/{project_id}/modules/{manifest.id}/activation-plan?enabled=true"
        )
        assert plan.status_code == 409
        assert "Spis wkładów" in plan.json()["detail"]

        applied = client.put(
            f"/api/projects/{project_id}/modules/{manifest.id}/activation",
            json={
                "enabled": True,
                "expected_revision": project["project"]["revision"],
                "confirm_changes": True,
            },
        )
        assert applied.status_code == 409
        assert store.get(project_id)["project"]["revision"] == project["project"]["revision"]
