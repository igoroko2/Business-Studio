"""Synthetic CRM journey across Builder persistence and isolated Runtime Preview."""

from __future__ import annotations

import copy
import http.client
import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient

from studio.app import create_app
from studio.previews import PreviewManager
from studio.projects import ProjectStore

EXAMPLE_BLUEPRINT = Path(__file__).resolve().parents[2] / "blueprint" / "examples" / "mini-crm.json"
ACCESS_KEY = "acceptance-preview-key-which-is-at-least-thirty-two-characters"


def test_synthetic_crm_project_runs_in_an_isolated_preview(tmp_path):
    document = json.loads(EXAMPLE_BLUEPRINT.read_text(encoding="utf-8"))
    document = copy.deepcopy(document)
    document["workflows"] = [{
        "id": "acceptance_status",
        "name": "Przygotuj status",
        "enabled": True,
        "trigger": {
            "event": "manual",
            "parameters": [{"name": "status", "label": "Status", "type": "text"}],
        },
        "steps": [
            {"type": "query_records", "entity": "klient", "variable": "clients", "limit": 100},
            {
                "type": "set_variable",
                "name": "result",
                "value": {"ref": "trigger.params.status"},
            },
        ],
        "outputs": [
            {"name": "result", "label": "Status", "value_type": "text"},
            {
                "name": "clients",
                "label": "Klienci",
                "value_type": "records",
                "entity": "klient",
                "fields": ["nazwa", "status"],
            },
        ],
    }]

    preview_root = tmp_path / "previews"
    runtime_ui = tmp_path / "runtime-ui"
    runtime_ui.mkdir()
    (runtime_ui / "index.html").write_text(
        '<!doctype html><html lang="pl"><div id="root"></div></html>',
        encoding="utf-8",
    )
    manager = PreviewManager(
        ACCESS_KEY,
        root=preview_root,
        runtime_ui_dir=runtime_ui,
        startup_timeout=15,
    )
    store = ProjectStore(tmp_path / "studio.sqlite3")

    try:
        with TestClient(create_app(preview_manager=manager, project_store=store)) as client:
            created = client.post("/api/projects", json={"blueprint": document})
            assert created.status_code == 201
            project_id = created.json()["project"]["id"]

            saved_blueprint = copy.deepcopy(created.json()["blueprint"])
            saved_blueprint["meta"]["description"] = "Syntetyczny scenariusz odbioru etapu 8"
            saved = client.put(
                f"/api/projects/{project_id}",
                json={"blueprint": saved_blueprint, "expected_revision": 1},
            )
            assert saved.status_code == 200
            assert saved.json()["project"]["revision"] == 2

            reopened = client.get(f"/api/projects/{project_id}")
            assert reopened.status_code == 200
            assert reopened.json()["blueprint"] == saved_blueprint
            validation = client.post("/api/blueprint/validate", json=reopened.json()["blueprint"])
            assert validation.status_code == 200
            assert validation.json()["publishable"] is True

            started = client.post(
                "/api/previews",
                headers={"X-Studio-Preview-Key": ACCESS_KEY},
                json=reopened.json()["blueprint"],
            )
            assert started.status_code == 200
            preview = started.json()
            token = parse_qs(urlsplit(preview["preview_url"]).fragment)["token"][0]
            preview_databases = list(
                preview_root.glob(f"preview-{preview['id']}-*/preview.sqlite3")
            )
            assert len(preview_databases) == 1
            preview_database = preview_databases[0]
            assert preview_database.resolve() != (tmp_path / "studio.sqlite3").resolve()
            connection = http.client.HTTPConnection("127.0.0.1", preview["port"], timeout=5)

            def request_json(
                method: str,
                path: str,
                payload: dict | None = None,
                role: str = "admin",
                preview_token: str | None = token,
            ):
                headers = {
                    "X-Preview-Role": role,
                }
                if preview_token is not None:
                    headers["X-Preview-Token"] = preview_token
                body = None
                if payload is not None:
                    headers["Content-Type"] = "application/json"
                    body = json.dumps(payload)
                connection.request(method, path, body=body, headers=headers)
                response = connection.getresponse()
                raw = response.read()
                return response.status, json.loads(raw) if raw else None

            connection.request("GET", "/")
            ui = connection.getresponse()
            assert ui.status == 200
            assert b'id="root"' in ui.read()

            status, _ = request_json(
                "GET", "/api/runtime/klient", preview_token=None
            )
            assert status == 401

            status, _ = request_json(
                "GET", "/api/runtime/klient", role="nieznana-rola"
            )
            assert status == 403

            status, _ = request_json(
                "POST",
                "/api/runtime/klient",
                {"nazwa": "Niedozwolony klient", "status": "aktywny"},
                role="podglad",
            )
            assert status == 403

            status, client_record = request_json(
                "POST",
                "/api/runtime/klient",
                {"nazwa": "Syntetyczna Firma Testowa", "status": "aktywny"},
            )
            assert status == 201
            record_id = client_record["id"]

            status, clients = request_json(
                "GET",
                "/api/runtime/klient?search=Syntetyczna&search_field=nazwa&limit=25&offset=0",
            )
            assert status == 200
            assert [record["id"] for record in clients] == [record_id]

            status, offer = request_json(
                "POST",
                "/api/runtime/oferta",
                {
                    "numer": "SYN-OF-001",
                    "klient": record_id,
                    "wartosc": 145.5,
                    "stan": "szkic",
                },
            )
            assert status == 201
            offer_id = offer["id"]
            status, offer = request_json(
                "GET", f"/api/runtime/oferta/{offer_id}"
            )
            assert status == 200
            assert offer["klient"] == record_id

            status, record = request_json(
                "GET", f"/api/runtime/klient/{record_id}", role="podglad"
            )
            assert status == 200
            assert record["nazwa"] == "Syntetyczna Firma Testowa"

            status, _ = request_json(
                "PATCH",
                f"/api/runtime/klient/{record_id}",
                {"notatki": "Niedozwolona zmiana"},
                role="podglad",
            )
            assert status == 403

            status, updated = request_json(
                "PATCH",
                f"/api/runtime/klient/{record_id}",
                {"notatki": "Dane testowe — bez danych klienta"},
            )
            assert status == 200
            assert updated["notatki"] == "Dane testowe — bez danych klienta"

            status, workflow = request_json(
                "POST",
                "/api/runtime/workflows/acceptance_status/run",
                {"parameters": {"status": "aktywny"}},
            )
            assert status == 200
            assert workflow["status"] == "success"
            assert workflow["outputs"]["result"] == "aktywny"
            assert workflow["outputs"]["clients"] == {
                "records": [
                    {
                        "id": record_id,
                        "nazwa": "Syntetyczna Firma Testowa",
                        "status": "aktywny",
                    }
                ],
                "truncated": False,
            }

            status, _ = request_json(
                "POST",
                "/api/runtime/workflows/acceptance_status/run",
                {"parameters": {"status": "aktywny"}},
                role="podglad",
            )
            assert status == 403

            status, _ = request_json("DELETE", f"/api/runtime/oferta/{offer_id}")
            assert status == 204

            status, _ = request_json("DELETE", f"/api/runtime/klient/{record_id}")
            assert status == 204

            stopped = client.delete(
                f"/api/previews/{preview['id']}",
                headers={"X-Studio-Preview-Key": ACCESS_KEY},
            )
            assert stopped.status_code == 204
            assert manager.list() == []
            connection.close()
    finally:
        manager.close()

    assert not list(preview_root.glob("preview-*"))
