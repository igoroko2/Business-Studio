"""Tests for durable Builder drafts, history, and conflict protection."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from studio.app import create_app
from studio.projects import ProjectConflict, ProjectStore

EXAMPLE = Path(__file__).resolve().parents[2] / "blueprint" / "examples" / "mini-crm.json"


def example_blueprint() -> dict:
    return json.loads(EXAMPLE.read_text(encoding="utf-8"))


@pytest.fixture
def project_client(tmp_path):
    store = ProjectStore(tmp_path / "projects.sqlite3")
    with TestClient(create_app(project_store=store)) as client:
        yield client


def create_project(client: TestClient, blueprint: dict | None = None) -> dict:
    response = client.post("/api/projects", json={"blueprint": blueprint or example_blueprint()})
    assert response.status_code == 201
    return response.json()


def test_project_create_and_load_persist_blueprint(project_client):
    created = create_project(project_client)

    assert created["project"]["revision"] == 1
    assert created["project"]["name"] == "Mini CRM"
    assert created["blueprint"]["meta"]["name"] == "Mini CRM"
    assert project_client.get("/api/projects").json()["projects"] == [created["project"]]
    assert project_client.get(f"/api/projects/{created['project']['id']}").json() == created


def test_save_creates_immutable_revision_and_is_idempotent(project_client):
    created = create_project(project_client)
    project_id = created["project"]["id"]
    changed = created["blueprint"] | {
        "meta": {"name": "CRM Usługowy", "description": "Projekt testowy"}
    }

    saved = project_client.put(
        f"/api/projects/{project_id}",
        json={"blueprint": changed, "expected_revision": 1},
    )
    assert saved.status_code == 200
    assert saved.json()["project"]["revision"] == 2
    assert saved.json()["project"]["name"] == "CRM Usługowy"

    unchanged = project_client.put(
        f"/api/projects/{project_id}",
        json={"blueprint": changed, "expected_revision": 2},
    )
    assert unchanged.status_code == 200
    assert unchanged.json()["project"]["revision"] == 2

    revisions = project_client.get(f"/api/projects/{project_id}/revisions").json()["revisions"]
    assert [item["revision"] for item in revisions] == [2, 1]
    assert revisions[0]["sha256"] != revisions[1]["sha256"]


def test_stale_save_returns_conflict_without_overwriting_newer_draft(project_client):
    created = create_project(project_client)
    project_id = created["project"]["id"]
    first = created["blueprint"] | {"meta": {"name": "Wersja A", "description": ""}}
    second = created["blueprint"] | {"meta": {"name": "Wersja B", "description": ""}}

    assert project_client.put(
        f"/api/projects/{project_id}",
        json={"blueprint": first, "expected_revision": 1},
    ).status_code == 200
    conflict = project_client.put(
        f"/api/projects/{project_id}",
        json={"blueprint": second, "expected_revision": 1},
    )

    assert conflict.status_code == 409
    assert conflict.json()["detail"]["current_revision"] == 2
    current = project_client.get(f"/api/projects/{project_id}").json()
    assert current["blueprint"]["meta"]["name"] == "Wersja A"


def test_restore_creates_a_new_revision_instead_of_rewriting_history(project_client):
    created = create_project(project_client)
    project_id = created["project"]["id"]
    changed = created["blueprint"] | {"meta": {"name": "Nowsza wersja", "description": ""}}
    project_client.put(
        f"/api/projects/{project_id}",
        json={"blueprint": changed, "expected_revision": 1},
    )

    restored = project_client.post(
        f"/api/projects/{project_id}/restore",
        json={"revision": 1, "expected_revision": 2},
    )

    assert restored.status_code == 200
    assert restored.json()["project"]["revision"] == 3
    assert restored.json()["blueprint"]["meta"]["name"] == "Mini CRM"
    revisions = project_client.get(f"/api/projects/{project_id}/revisions").json()["revisions"]
    assert [item["revision"] for item in revisions] == [3, 2, 1]
    assert revisions[0]["change_note"] == "Przywrócenie wersji 1"


def test_archive_is_reversible_and_never_deletes_the_project(project_client):
    created = create_project(project_client)
    project_id = created["project"]["id"]

    archived = project_client.patch(
        f"/api/projects/{project_id}/archive", json={"archived": True}
    )
    assert archived.status_code == 200
    assert archived.json()["project"]["archived_at"]
    assert project_client.get("/api/projects").json()["projects"] == []
    assert project_client.get(f"/api/projects/{project_id}").status_code == 404
    assert len(project_client.get("/api/projects?include_archived=true").json()["projects"]) == 1

    restored = project_client.patch(
        f"/api/projects/{project_id}/archive", json={"archived": False}
    )
    assert restored.status_code == 200
    assert restored.json()["project"]["archived_at"] is None
    assert len(project_client.get("/api/projects").json()["projects"]) == 1


def test_invalid_or_future_blueprints_are_rejected(project_client):
    invalid = project_client.post("/api/projects", json={"blueprint": {"meta": {"name": ""}}})
    future = example_blueprint() | {"format_version": 999}
    unsupported = project_client.post("/api/projects", json={"blueprint": future})

    assert invalid.status_code == 422
    assert unsupported.status_code == 422


def test_archived_projects_cannot_be_saved(project_client):
    created = create_project(project_client)
    project_id = created["project"]["id"]
    project_client.patch(f"/api/projects/{project_id}/archive", json={"archived": True})
    changed = created["blueprint"] | {"meta": {"name": "Zmiana", "description": ""}}

    response = project_client.put(
        f"/api/projects/{project_id}",
        json={"blueprint": changed, "expected_revision": 1},
    )

    assert response.status_code == 409
    assert response.json()["detail"] == "Projekt jest zarchiwizowany. Przywróć go przed edycją."


def test_project_store_survives_recreating_store_instance(tmp_path):
    path = tmp_path / "data" / "projects.sqlite3"
    created = ProjectStore(path).create(example_blueprint(), "Utworzenie testowe")

    reopened = ProjectStore(path).get(created["project"]["id"])

    assert reopened == created


def test_revision_history_pages_older_revisions_without_duplicates(tmp_path):
    store = ProjectStore(tmp_path / "projects.sqlite3")
    created = store.create(example_blueprint(), "Utworzenie")
    project_id = created["project"]["id"]
    store.save(
        project_id,
        created["blueprint"] | {"meta": {"name": "Wersja 2", "description": ""}},
        1,
        "Zapis 2",
    )
    store.save(
        project_id,
        created["blueprint"] | {"meta": {"name": "Wersja 3", "description": ""}},
        2,
        "Zapis 3",
    )

    newest = store.revisions(project_id, limit=2)
    older = store.revisions(project_id, limit=2, before_revision=newest[-1]["revision"])

    assert [item["revision"] for item in newest] == [3, 2]
    assert [item["revision"] for item in older] == [1]


def test_revision_history_api_returns_cursor_pages_and_has_more(project_client):
    created = create_project(project_client)
    project_id = created["project"]["id"]
    for revision in (2, 3):
        blueprint = created["blueprint"] | {
            "meta": {"name": f"Wersja {revision}", "description": ""}
        }
        response = project_client.put(
            f"/api/projects/{project_id}",
            json={"blueprint": blueprint, "expected_revision": revision - 1},
        )
        assert response.status_code == 200

    newest = project_client.get(f"/api/projects/{project_id}/revisions?limit=2")
    older = project_client.get(
        f"/api/projects/{project_id}/revisions?limit=2&before_revision=2"
    )

    assert newest.status_code == older.status_code == 200
    assert [item["revision"] for item in newest.json()["revisions"]] == [3, 2]
    assert newest.json()["has_more"] is True
    assert [item["revision"] for item in older.json()["revisions"]] == [1]
    assert older.json()["has_more"] is False


def test_store_raises_typed_conflict_for_stale_revision(tmp_path):
    store = ProjectStore(tmp_path / "projects.sqlite3")
    created = store.create(example_blueprint(), "Utworzenie")
    changed = created["blueprint"] | {"meta": {"name": "Zmienione", "description": ""}}
    store.save(created["project"]["id"], changed, 1, "Zapis")

    with pytest.raises(ProjectConflict) as error:
        store.save(created["project"]["id"], created["blueprint"], 1, "Stary zapis")

    assert error.value.current_revision == 2
