"""Safe, explicit updates of installed declarative modules."""

from pathlib import Path

from fastapi.testclient import TestClient

from core.module_registry import ModuleManifest, ModuleRegistry
from studio.app import create_app
from studio.projects import ProjectStore


def _manifest(
    version: str,
    fields: list[dict],
    *,
    configuration: dict | None = None,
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
                ]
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


def test_module_upgrade_rejects_changed_module_contributions(tmp_path):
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
        edited = installed["blueprint"]
        edited["entities"][0]["label"] = "Edycja użytkownika"
        client.put(
            f"/api/projects/{project_id}",
            json={"blueprint": edited, "expected_revision": 2},
        )
        preview = client.get(
            f"/api/projects/{project_id}/modules/{original.id}/upgrade-plan",
            params={"target_version": target.version},
        )
        current = client.get(f"/api/projects/{project_id}").json()

    assert preview.status_code == 409
    assert "zmieniony albo usunięty" in preview.json()["detail"]
    assert current["blueprint"]["entities"][0]["label"] == "Edycja użytkownika"
    assert current["blueprint"]["modules"][0]["version"] == "1.0.0"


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
