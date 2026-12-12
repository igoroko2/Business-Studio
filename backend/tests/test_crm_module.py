"""Acceptance tests for the bundled declarative CRM module and Runtime preview."""

from __future__ import annotations

import http.client
import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient

from core.module_registry import ModuleRegistry
from studio.app import create_app
from studio.previews import PreviewManager
from studio.projects import ProjectStore

ROOT = Path(__file__).resolve().parents[2]
PREVIEW_KEY = "crm-module-preview-test-key-at-least-thirty-two-characters"
CRM_ID = "business.crm"
CRM_VERSION = "1.4.0"


def _draft_blueprint() -> dict:
    return {
        "format_version": 1,
        "meta": {"name": "CRM — projekt testowy", "description": "Dane syntetyczne"},
        "entities": [],
        "pages": [],
        "roles": [{"name": "admin", "label": "Administrator", "admin": True}],
        "workflows": [],
    }


def _preview_request(
    connection: http.client.HTTPConnection,
    token: str,
    method: str,
    path: str,
    *,
    body: dict | None = None,
    role: str = "crm_manager",
) -> tuple[int, dict | list | str | None, dict[str, str]]:
    headers = {
        "X-Preview-Token": token,
        "X-Preview-Role": role,
        "Content-Type": "application/json",
    }
    connection.request(
        method,
        path,
        body=json.dumps(body) if body is not None else None,
        headers=headers,
    )
    response = connection.getresponse()
    payload = response.read()
    response_headers = {key.lower(): value for key, value in response.getheaders()}
    parsed = (
        json.loads(payload)
        if payload and "application/json" in response_headers.get("content-type", "")
        else payload.decode("utf-8")
        if payload
        else None
    )
    return response.status, parsed, response_headers


def test_bundled_crm_module_is_discoverable_and_installable_into_preview(tmp_path):
    project_store = ProjectStore(tmp_path / "projects.sqlite3")
    manifest_registry = ModuleRegistry(
        root=ROOT / "backend" / "studio" / "module_manifests",
        runtime_version="0.2.0",
    )
    manifest = manifest_registry.get(CRM_ID, CRM_VERSION)
    assert manifest is not None
    expected_fingerprint = manifest_registry.fingerprint(manifest)
    with TestClient(create_app(project_store=project_store, serve_builder_ui=False)) as client:
        catalog_response = client.get("/api/modules")
        assert catalog_response.status_code == 200
        crm_entries = [
            item
            for item in catalog_response.json()["modules"]
            if item["manifest"]["id"] == CRM_ID
        ]
        assert {item["manifest"]["version"] for item in crm_entries} == {
            "1.0.0",
            "1.1.0",
            "1.2.0",
            "1.3.0",
            "1.4.0",
        }
        crm_entry = next(item for item in crm_entries if item["manifest"]["version"] == CRM_VERSION)
        assert crm_entry["installable"] is True

        project = client.post("/api/projects", json={"blueprint": _draft_blueprint()}).json()
        installed_response = client.post(
            f"/api/projects/{project['project']['id']}/modules/{CRM_ID}/install",
            json={"version": CRM_VERSION, "expected_revision": project["project"]["revision"]},
        )

        assert installed_response.status_code == 200, installed_response.text
        installed = installed_response.json()
        assert installed["installed"] is True
        assert [entity["name"] for entity in installed["blueprint"]["entities"]] == [
            "crm_company",
            "crm_contact",
            "crm_activity",
            "crm_opportunity",
        ]
        assert installed["blueprint"]["modules"] == [
            {
                "id": CRM_ID,
                "version": CRM_VERSION,
                "manifest_sha256": expected_fingerprint,
                    "enabled": True,
                # 1.4.0 settings are pinned with their defaults at install.
                "configuration": {
                    "dashboard_title": "Pulpit CRM",
                    "pipeline_currency": "PLN",
                    "number_locale": "pl-PL",
                },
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

        custom_blueprint = installed["blueprint"]
        company_entity = next(
            entity for entity in custom_blueprint["entities"] if entity["name"] == "crm_company"
        )
        company_entity["fields"].append(
            {
                "name": "industry_segment",
                "label": "Branża klienta",
                "type": "text",
                "max_length": 120,
            }
        )
        companies_page = next(
            page for page in custom_blueprint["pages"] if page["id"] == "crm_companies"
        )
        company_table, company_card = companies_page["root"]["children"]
        company_table["props"]["columns"].append("industry_segment")
        company_card["children"][0]["props"]["fields"].append("industry_segment")

        custom_field_saved = client.put(
            f"/api/projects/{project['project']['id']}",
            json={
                "blueprint": custom_blueprint,
                "expected_revision": installed["project"]["revision"],
            },
        )
        assert custom_field_saved.status_code == 200, custom_field_saved.text
        installed_blueprint = client.get(
            f"/api/projects/{project['project']['id']}"
        ).json()["blueprint"]
        persisted_company = next(
            entity for entity in installed_blueprint["entities"] if entity["name"] == "crm_company"
        )
        assert any(field["name"] == "industry_segment" for field in persisted_company["fields"])
        persisted_companies_page = next(
            page for page in installed_blueprint["pages"] if page["id"] == "crm_companies"
        )
        persisted_table, persisted_card = persisted_companies_page["root"]["children"]
        assert "industry_segment" in persisted_table["props"]["columns"]
        assert "industry_segment" in persisted_card["children"][0]["props"]["fields"]

        validation = client.post("/api/blueprint/validate", json=installed_blueprint).json()
        assert validation["valid"] is True, validation["problems"]
        assert validation["publishable"] is True, validation["problems"]

    runtime_ui = ROOT / "frontend" / "apps" / "runtime-ui" / "dist"
    if not (runtime_ui / "index.html").is_file():
        runtime_ui = tmp_path / "runtime-ui"
        runtime_ui.mkdir()
        (runtime_ui / "index.html").write_text(
            '<!doctype html><html lang="pl"><div id="root"></div></html>', encoding="utf-8"
        )

    manager = PreviewManager(
        PREVIEW_KEY,
        root=tmp_path / "previews",
        runtime_ui_dir=runtime_ui,
        startup_timeout=15,
    )
    session = manager.create(installed_blueprint)
    connection = http.client.HTTPConnection("127.0.0.1", session["port"], timeout=5)
    token = parse_qs(urlsplit(session["preview_url"]).fragment)["token"][0]
    try:
        status, blueprint, _ = _preview_request(connection, token, "GET", "/api/runtime/blueprint")
        assert status == 200
        assert {page["id"] for page in blueprint["pages"]} == {
            "crm_dashboard",
            "crm_companies",
            "crm_contacts",
            "crm_activities",
            "crm_opportunities",
        }
        contacts_page = next(page for page in blueprint["pages"] if page["id"] == "crm_contacts")
        contact_activity_card = next(
            node
            for node in contacts_page["root"]["children"]
            if node["id"] == "crm_contact_activity_card"
        )
        activity_timeline = contact_activity_card["children"][0]
        assert activity_timeline["props"] == {
            "entity": "crm_activity",
            "columns": ["subject", "kind", "status", "due_at", "details"],
            "page_size": 10,
            "searchable": True,
            "filter_field": "contact_id",
            "filter_interactive": True,
            "filter_required": True,
            "filter_operator": "equals",
            "sort_field": "due_at",
            "sort_order": "desc",
        }

        status, company, _ = _preview_request(
            connection,
            token,
            "POST",
            "/api/runtime/crm_company",
            body={
                "name": "Syntetyczna Firma Testowa",
                "tax_id": "1234567890",
                "email": "biuro@example.test",
                "city": "Warszawa",
                "status": "Aktywny",
                "industry_segment": "Usługi",
            },
        )
        assert status == 201

        assert company["country"] == "Polska"
        assert company["industry_segment"] == "Usługi"

        status, duplicate_company, _ = _preview_request(
            connection,
            token,
            "POST",
            "/api/runtime/crm_company",
            body={"name": "Duplikat", "tax_id": "1234567890", "status": "Aktywny"},
        )
        assert status == 409
        assert "detail" in duplicate_company

        status, contact, _ = _preview_request(
            connection,
            token,
            "POST",
            "/api/runtime/crm_contact",
            body={
                "full_name": "Jan Testowy",
                "job_title": "Kupiec",
                "email": "jan@example.test",
                "company_id": company["id"],
                "status": "Aktywny",
            },
        )
        assert status == 201

        status, newer_activity, _ = _preview_request(
            connection,
            token,
            "POST",
            "/api/runtime/crm_activity",
            body={
                "subject": "Spotkanie z klientem",
                "kind": "Spotkanie",
                "status": "Zakończone",
                "due_at": "2026-12-11T14:00:00+01:00",
                "company_id": company["id"],
                "contact_id": contact["id"],
                "details": "Nowsza aktywność syntetyczna.",
            },
        )
        assert status == 201

        status, updated_contact, _ = _preview_request(
            connection,
            token,
            "PATCH",
            f"/api/runtime/crm_contact/{contact['id']}",
            body={"notes": "Dane zaktualizowane w Preview."},
        )
        assert status == 200
        assert updated_contact["notes"] == "Dane zaktualizowane w Preview."

        status, opportunity, _ = _preview_request(
            connection,
            token,
            "POST",
            "/api/runtime/crm_opportunity",
            body={
                "title": "Syntetyczna szansa",
                "company_id": company["id"],
                "contact_id": contact["id"],
                "amount": "12500.00",
                "stage": "Oferta",
                "probability": 60,
                "expected_close": "2026-12-31",
            },
        )
        assert status == 201

        status, activity, _ = _preview_request(
            connection,
            token,
            "POST",
            "/api/runtime/crm_activity",
            body={
                "subject": "Telefon do klienta",
                "kind": "Telefon",
                "status": "Otwarte",
                "due_at": "2026-12-10T09:00:00+01:00",
                "company_id": company["id"],
                "contact_id": contact["id"],
                "details": "Dane syntetyczne do testu Live Preview.",
            },
        )
        assert status == 201

        status, conflict, _ = _preview_request(
            connection,
            token,
            "DELETE",
            f"/api/runtime/crm_company/{company['id']}",
        )
        assert status == 409
        assert "detail" in conflict

        status, rows, headers = _preview_request(
            connection,
            token,
            "GET",
            "/api/runtime/crm_activity?search=Telefon&search_field=subject",
        )
        assert status == 200
        assert [row["id"] for row in rows] == [activity["id"]]
        assert headers["x-total-count"] == "1"

        status, contact_activity, headers = _preview_request(
            connection,
            token,
            "GET",
            f"/api/runtime/crm_activity?filter_field=contact_id&filter_operator=equals&filter_value={contact['id']}&sort_field=due_at&sort_order=desc",
        )
        assert status == 200, contact_activity
        assert [row["id"] for row in contact_activity] == [newer_activity["id"], activity["id"]]
        assert headers["x-total-count"] == "2"

        status, forbidden, _ = _preview_request(
            connection,
            token,
            "DELETE",
            f"/api/runtime/crm_company/{company['id']}",
            role="crm_sales",
        )
        assert status == 403
        assert "detail" in forbidden

        status, forbidden, _ = _preview_request(
            connection,
            token,
            "POST",
            "/api/runtime/crm_company",
            role="crm_viewer",
            body={"name": "Niedozwolony zapis"},
        )
        assert status == 403
        assert "detail" in forbidden

        status, invalid, _ = _preview_request(
            connection,
            token,
            "POST",
            "/api/runtime/crm_opportunity",
            body={
                "title": "Nieprawidłowa szansa",
                "company_id": company["id"],
                "amount": 10,
                "probability": 101,
            },
        )
        assert status == 422
        assert "detail" in invalid

        status, page_body, _ = _preview_request(connection, token, "GET", "/crm/companies")
        assert status == 200
        assert isinstance(page_body, str) and 'id="root"' in page_body

        status, deleted_activity, _ = _preview_request(
            connection,
            token,
            "DELETE",
            f"/api/runtime/crm_activity/{activity['id']}",
        )
        assert status == 204
        status, deleted_newer_activity, _ = _preview_request(
            connection,
            token,
            "DELETE",
            f"/api/runtime/crm_activity/{newer_activity['id']}",
        )
        assert status == 204
        status, deleted_opportunity, _ = _preview_request(
            connection,
            token,
            "DELETE",
            f"/api/runtime/crm_opportunity/{opportunity['id']}",
        )
        assert status == 204
        status, deleted_company, _ = _preview_request(
            connection,
            token,
            "DELETE",
            f"/api/runtime/crm_company/{company['id']}",
        )
        assert status == 204

        status, updated_contact, _ = _preview_request(
            connection,
            token,
            "GET",
            f"/api/runtime/crm_contact/{contact['id']}",
        )
        assert status == 200
        assert updated_contact["company_id"] is None
    finally:
        connection.close()
        manager.close()

    assert not list((tmp_path / "previews").glob("preview-*"))


def _crm_dashboard_props(blueprint: dict) -> tuple[dict, dict]:
    page = next(item for item in blueprint["pages"] if item["id"] == "crm_dashboard")
    stats = next(item for item in page["root"]["children"] if item["id"] == "crm_dashboard_stats")
    pipeline = next(item for item in stats["children"] if item["id"] == "crm_stat_pipeline_value")
    return page["root"]["props"], pipeline["props"]


def test_crm_settings_materialize_on_the_dashboard_and_reject_invalid_values(tmp_path):
    """#255: CRM 1.4.0 settings change ordinary Blueprint props; bad values change nothing."""
    project_store = ProjectStore(tmp_path / "projects.sqlite3")
    with TestClient(create_app(project_store=project_store, serve_builder_ui=False)) as client:
        project = client.post("/api/projects", json={"blueprint": _draft_blueprint()}).json()
        project_id = project["project"]["id"]
        revision = project["project"]["revision"]
        for bad in (
            {"pipeline_currency": "JPY"},
            {"number_locale": "de-DE"},
            {"dashboard_title": "x" * 121},
            {"dashboard_title": 7},
            {"unknown": "x"},
        ):
            refused = client.post(
                f"/api/projects/{project_id}/modules/{CRM_ID}/install",
                json={
                    "version": "1.4.0",
                    "expected_revision": revision,
                    "configuration": {CRM_ID: bad},
                },
            )
            assert refused.status_code in {400, 409, 422}, (bad, refused.text)
        assert client.get(f"/api/projects/{project_id}").json()["project"]["revision"] == revision

        installed = client.post(
            f"/api/projects/{project_id}/modules/{CRM_ID}/install",
            json={
                "version": "1.4.0",
                "expected_revision": revision,
                "configuration": {
                    CRM_ID: {
                        "dashboard_title": "Pulpit serwisu",
                        "pipeline_currency": "EUR",
                        "number_locale": "en-GB",
                    }
                },
            },
        )
        assert installed.status_code == 200, installed.text
        root_props, pipeline_props = _crm_dashboard_props(installed.json()["blueprint"])
        assert root_props["title"] == "Pulpit serwisu"
        assert pipeline_props["number_format"] == "currency"
        assert pipeline_props["currency_code"] == "EUR"
        assert pipeline_props["number_locale"] == "en-GB"
