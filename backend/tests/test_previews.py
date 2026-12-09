"""Integration tests for isolated, authenticated Runtime preview instances."""

from __future__ import annotations

import copy
import http.client
import json
import os
import time
from datetime import timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
from starlette.routing import Mount

from studio.app import create_app
from studio.preview_worker import create_preview_app
from studio.previews import PreviewError, PreviewManager

EXAMPLE_BLUEPRINT = Path(__file__).resolve().parents[2] / "blueprint" / "examples" / "mini-crm.json"
ACCESS_KEY = "preview-test-key-which-is-at-least-thirty-two-characters"


@pytest.fixture
def blueprint_document() -> dict:
    return json.loads(EXAMPLE_BLUEPRINT.read_text(encoding="utf-8"))


@pytest.fixture
def runtime_ui_dir(tmp_path):
    built_ui = EXAMPLE_BLUEPRINT.parents[2] / "frontend" / "apps" / "runtime-ui" / "dist"
    if (built_ui / "index.html").is_file():
        return built_ui
    ui = tmp_path / "runtime-ui"
    ui.mkdir()
    (ui / "index.html").write_text(
        '<!doctype html><html><div id="root"></div></html>', encoding="utf-8"
    )
    return ui


def test_preview_starts_fixed_runtime_with_isolated_database_and_token(
    tmp_path, blueprint_document, runtime_ui_dir
):
    root = tmp_path / "previews"
    manager = PreviewManager(
        ACCESS_KEY,
        root=root,
        runtime_ui_dir=runtime_ui_dir,
        startup_timeout=15,
    )
    session = manager.create(blueprint_document)
    try:
        parts = urlsplit(session["preview_url"])
        token = parse_qs(parts.fragment)["token"][0]
        connection = http.client.HTTPConnection("127.0.0.1", session["port"], timeout=3)
        connection.request("GET", "/api/runtime/blueprint")
        unauthorized = connection.getresponse()
        unauthorized.read()
        assert unauthorized.status == 401

        connection.request(
            "GET",
            "/api/runtime/blueprint",
            headers={"X-Preview-Token": token},
        )
        response = connection.getresponse()
        body = json.loads(response.read())
        assert response.status == 200
        assert body["meta"]["name"] == blueprint_document["meta"]["name"]

        connection.request(
            "POST",
            "/api/runtime/klient",
            body=json.dumps({"nazwa": "Testowy klient Preview", "status": "aktywny"}),
            headers={"X-Preview-Token": token, "Content-Type": "application/json"},
        )
        created_response = connection.getresponse()
        created = json.loads(created_response.read())
        assert created_response.status == 201
        assert created["nazwa"] == "Testowy klient Preview"

        connection.request(
            "GET",
            f"/api/runtime/klient/{created['id']}",
            headers={"X-Preview-Token": token},
        )
        read_response = connection.getresponse()
        assert read_response.status == 200
        assert json.loads(read_response.read())["id"] == created["id"]

        connection.request(
            "PATCH",
            f"/api/runtime/klient/{created['id']}",
            body=json.dumps({"notatki": "Dane testowe"}),
            headers={"X-Preview-Token": token, "Content-Type": "application/json"},
        )
        updated_response = connection.getresponse()
        assert updated_response.status == 200
        assert json.loads(updated_response.read())["notatki"] == "Dane testowe"

        connection.request(
            "DELETE",
            f"/api/runtime/klient/{created['id']}",
            headers={"X-Preview-Token": token},
        )
        deleted_response = connection.getresponse()
        assert deleted_response.status == 204
        deleted_response.read()

        connection.request("GET", "/")
        ui_response = connection.getresponse()
        assert ui_response.status == 200
        assert b'id="root"' in ui_response.read()
        connection.request("GET", "/klienci")
        direct_page_response = connection.getresponse()
        assert direct_page_response.status == 200
        assert b'id="root"' in direct_page_response.read()
        instance_dirs = list(root.glob("preview-*"))
        assert len(instance_dirs) == 1
        assert (instance_dirs[0] / "preview.sqlite3").is_file()
        assert manager.get(session["id"])["status"] == "running"
        connection.close()
    finally:
        manager.close()
    assert not list(root.glob("preview-*"))


def test_preview_mounts_runtime_ui_without_builder(tmp_path, blueprint_document, monkeypatch):
    workdir = tmp_path / "preview"
    workdir.mkdir()
    runtime_ui = tmp_path / "runtime-ui"
    runtime_ui.mkdir()
    (runtime_ui / "index.html").write_text(
        "<!doctype html><main>runtime preview</main>", encoding="utf-8"
    )
    builder_ui = tmp_path / "builder-ui"
    builder_ui.mkdir()
    (builder_ui / "index.html").write_text(
        "<!doctype html><main>Business Studio Builder</main>", encoding="utf-8"
    )
    config_path = workdir / "worker.json"
    config_path.write_text(
        json.dumps(
            {
                "blueprint": blueprint_document,
                "database_path": str(workdir / "preview.sqlite3"),
                "token": "preview-token-which-is-long-enough-for-this-test",
                "activity_path": str(workdir / "activity"),
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("BUSINESS_STUDIO_PREVIEW_CONFIG", str(config_path))
    monkeypatch.setenv("BUSINESS_STUDIO_RUNTIME_UI_DIR", str(runtime_ui))
    monkeypatch.setenv("BUSINESS_STUDIO_BUILDER_UI_DIR", str(builder_ui))
    monkeypatch.delenv("BUSINESS_STUDIO_PREVIEW_KEY", raising=False)
    monkeypatch.delenv("BUSINESS_STUDIO_DEPLOYMENT_KEY", raising=False)

    app = create_preview_app()
    ui_mounts = [route for route in app.routes if isinstance(route, Mount)]

    assert [route.name for route in ui_mounts] == ["runtime-ui"]


def test_preview_key_is_required_and_invalid_blueprint_is_rejected(tmp_path, blueprint_document):
    manager = PreviewManager(ACCESS_KEY, root=tmp_path / "previews")
    try:
        with TestClient(create_app(preview_manager=manager)) as client:
            response = client.post("/api/previews", json=blueprint_document)
            assert response.status_code == 401
            response = client.post(
                "/api/previews",
                headers={"X-Studio-Preview-Key": ACCESS_KEY},
                json={"not": "a blueprint"},
            )
            assert response.status_code == 422
            assert manager.list() == []
        invalid_component = copy.deepcopy(blueprint_document)
        invalid_component["pages"][0]["root"]["type"] = "arbitrary_code"
        with pytest.raises(PreviewError, match="Blueprint jest niepoprawny"):
            manager.create(invalid_component)
    finally:
        manager.close()


def test_preview_workflow_proxy_runs_and_lists_history_only_with_studio_key(
    tmp_path, blueprint_document, runtime_ui_dir
):
    document = copy.deepcopy(blueprint_document)
    document["workflows"] = [
        {
            "id": "preview_manual_test",
            "name": "Test podglądu",
            "enabled": True,
            "trigger": {
                "event": "manual",
                "parameters": [{"name": "request_label", "label": "Opis", "type": "text"}],
            },
            "steps": [
                {
                    "type": "set_variable",
                    "name": "result",
                    "value": {"ref": "trigger.params.request_label"},
                }
            ],
        }
    ]
    manager = PreviewManager(
        ACCESS_KEY,
        root=tmp_path / "previews",
        runtime_ui_dir=runtime_ui_dir,
        startup_timeout=15,
    )
    try:
        with TestClient(create_app(preview_manager=manager)) as client:
            started = client.post(
                "/api/previews",
                headers={"X-Studio-Preview-Key": ACCESS_KEY},
                json=document,
            )
            assert started.status_code == 200
            preview_id = started.json()["id"]

            run_path = f"/api/previews/{preview_id}/workflows/preview_manual_test/run"
            assert client.post(run_path).status_code == 401
            jobs_path = f"/api/previews/{preview_id}/workflow-jobs"
            retry_path = f"{jobs_path}/999/retry"
            assert client.get(jobs_path).status_code == 401
            assert client.post(retry_path).status_code == 401
            missing_parameter = client.post(run_path, headers={"X-Studio-Preview-Key": ACCESS_KEY})
            assert missing_parameter.status_code == 422
            entered_value = "preview-only input"
            executed = client.post(
                run_path,
                headers={"X-Studio-Preview-Key": ACCESS_KEY},
                json={"parameters": {"request_label": entered_value}},
            )
            assert executed.status_code == 200
            assert executed.json()["workflow_id"] == "preview_manual_test"
            assert executed.json()["status"] == "success"
            assert entered_value not in executed.text
            assert "#token=" not in executed.text

            history = client.get(
                f"/api/previews/{preview_id}/workflow-runs?limit=20",
                headers={"X-Studio-Preview-Key": ACCESS_KEY},
            )
            assert history.status_code == 200
            assert len(history.json()) == 1
            assert history.json()[0]["workflow_id"] == "preview_manual_test"
            assert history.json()[0]["status"] == "success"
            assert "#token=" not in history.text

            jobs = client.get(
                f"{jobs_path}?limit=20",
                headers={"X-Studio-Preview-Key": ACCESS_KEY},
            )
            assert jobs.status_code == 200
            assert jobs.json() == []
            missing_job = client.post(retry_path, headers={"X-Studio-Preview-Key": ACCESS_KEY})
            assert missing_job.status_code == 404

            missing = client.post(
                f"/api/previews/{preview_id}/workflows/not_configured/run",
                headers={"X-Studio-Preview-Key": ACCESS_KEY},
            )
            assert missing.status_code == 404

            stopped = client.delete(
                f"/api/previews/{preview_id}",
                headers={"X-Studio-Preview-Key": ACCESS_KEY},
            )
            assert stopped.status_code == 204
            assert manager.list() == []
    finally:
        manager.close()


def test_fixed_preview_port_uses_stable_public_https_url(tmp_path):
    manager = PreviewManager(
        ACCESS_KEY,
        root=tmp_path / "previews",
        preview_port=8790,
        public_url="https://studio.example.ts.net:8445",
    )
    try:
        assert manager.max_previews == 1
        assert manager._free_port() == 8790
        assert manager._preview_url(8790, "preview-token") == (
            "https://studio.example.ts.net:8445/#token=preview-token"
        )
    finally:
        manager.close()


@pytest.mark.parametrize(
    "public_url",
    [
        "studio.example.ts.net:8445",
        "https://user:password@studio.example.ts.net:8445",
        "https://studio.example.ts.net:0",
        "https://studio.example.ts.net:99999",
        "https://studio.example.ts.net:8445/preview",
        "https://studio.example.ts.net:8445/?next=/crm",
        "https://studio.example.ts.net:8445/?",
        "https://studio.example.ts.net:8445/#",
    ],
)
def test_preview_rejects_non_origin_public_url(tmp_path, public_url):
    with pytest.raises(ValueError, match="Publiczny URL podglądu"):
        PreviewManager(ACCESS_KEY, root=tmp_path / "previews", public_url=public_url)


def test_idle_preview_is_stopped_and_removed(tmp_path, blueprint_document, runtime_ui_dir):
    root = tmp_path / "business-studio-previews"
    manager = PreviewManager(
        ACCESS_KEY,
        root=root,
        runtime_ui_dir=runtime_ui_dir,
        startup_timeout=15,
        idle_timeout=timedelta(seconds=1),
    )
    session = manager.create(blueprint_document)
    try:
        activity_files = list(root.glob("preview-*/activity"))
        assert len(activity_files) == 1
        old = time.time() - 3
        os.utime(activity_files[0], (old, old))
        manager.reap_idle()
        assert manager.list() == []
        assert not list(root.glob("preview-*"))
        assert session["status"] == "running"
    finally:
        manager.close()
