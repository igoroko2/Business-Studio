"""Testy etapu 2: model Blueprintu, katalog komponentów, walidacja, migracje formatu.

Uwaga: te testy nie zostały jeszcze uruchomione (brak limitu GitHub Actions).
"""

import copy
import json
from pathlib import Path

import pytest

from core.blueprint import FORMAT_VERSION, blueprint_json_schema
from core.components import load_catalog, parse_catalog
from core.format_migrations import FormatMigrationError, upgrade
from core.loader import load_document, load_file
from core.validation import errors

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "blueprint" / "examples" / "mini-crm.json"


@pytest.fixture
def doc() -> dict:
    return json.loads(EXAMPLE.read_text(encoding="utf-8"))


def messages(document: dict) -> list[str]:
    result = load_document(document)
    return [p.message for p in errors(result.problems)]


# ------------------------------------------------------------------ przykład


def test_example_is_publishable():
    result = load_file(EXAMPLE)
    assert result.blueprint is not None
    assert errors(result.problems) == [], errors(result.problems)
    assert result.ok


def test_example_has_expected_structure():
    bp = load_file(EXAMPLE).blueprint
    assert {e.name for e in bp.entities} == {"klient", "oferta", "zadanie"}
    assert [p.path for p in bp.pages] == ["/", "/klienci", "/oferty", "/zadania"]


# ------------------------------------------------------------------ katalog


def test_catalog_contains_core_components():
    catalog = load_catalog()
    for ctype in ["page", "container", "card", "text", "button", "table", "form", "chart", "stat"]:
        assert catalog.get(ctype) is not None, ctype


def test_catalog_rejects_duplicate_component():
    raw = {
        "catalog_version": 1,
        "components": [
            {"type": "x", "label": "X", "container": False},
            {"type": "x", "label": "X", "container": False},
        ],
    }
    with pytest.raises(ValueError):
        parse_catalog(raw)


def test_catalog_rejects_enum_without_options():
    raw = {
        "catalog_version": 1,
        "components": [
            {
                "type": "x",
                "label": "X",
                "container": False,
                "props": {"kind": {"type": "enum", "label": "Rodzaj"}},
            }
        ],
    }
    with pytest.raises(ValueError):
        parse_catalog(raw)


def test_catalog_round_trips_to_dict():
    catalog = load_catalog()
    again = parse_catalog(catalog.to_dict())
    assert again == catalog


# ------------------------------------------------------------------ kształt


def test_unknown_top_level_key_is_rejected(doc):
    doc["nieznane"] = 1
    assert load_document(doc).blueprint is None


def test_identifier_must_be_safe_for_sql(doc):
    doc["entities"][0]["name"] = "Klient; DROP TABLE"
    assert load_document(doc).blueprint is None


def test_json_schema_is_generated():
    schema = blueprint_json_schema()
    assert schema["title"] == f"App Blueprint v{FORMAT_VERSION}"
    assert "entities" in schema["properties"]


# ------------------------------------------------------------------ encje


def test_duplicate_entity(doc):
    doc["entities"].append(copy.deepcopy(doc["entities"][0]))
    assert any("dwa razy" in m for m in messages(doc))


def test_reserved_field_name(doc):
    doc["entities"][0]["fields"].append({"name": "id", "label": "Id", "type": "integer"})
    assert any("zarezerwowana" in m for m in messages(doc))


def test_relation_to_missing_entity(doc):
    doc["entities"][1]["fields"][1]["target"] = "nie_ma"
    assert any("nieistniejącą encję" in m for m in messages(doc))


def test_relation_without_target(doc):
    del doc["entities"][1]["fields"][1]["target"]
    assert any("target" in m for m in messages(doc))


def test_enum_without_options(doc):
    del doc["entities"][0]["fields"][4]["options"]
    assert any("options" in m for m in messages(doc))


def test_min_greater_than_max(doc):
    field = doc["entities"][1]["fields"][2]
    field["min"], field["max"] = 10, 1
    assert any("min" in m for m in messages(doc))


def test_display_field_must_exist(doc):
    doc["entities"][0]["display_field"] = "nie_ma"
    assert any("display_field" in m for m in messages(doc))


# ------------------------------------------------------------------ strony


def test_unknown_component(doc):
    doc["pages"][1]["root"]["children"][0]["type"] = "kalendarz"
    assert any("Nieznany komponent" in m for m in messages(doc))


def test_children_in_non_container(doc):
    table = doc["pages"][1]["root"]["children"][0]
    table["children"] = [{"id": "x", "type": "text"}]
    assert any("nie może zawierać" in m for m in messages(doc))


def test_unknown_prop(doc):
    doc["pages"][1]["root"]["children"][0]["props"]["kolor"] = "czerwony"
    assert any("nie ma właściwości" in m for m in messages(doc))


def test_table_column_must_exist_in_entity(doc):
    doc["pages"][1]["root"]["children"][0]["props"]["columns"].append("nie_ma")
    assert any("nie ma pola" in m for m in messages(doc))


def test_table_requires_entity(doc):
    del doc["pages"][1]["root"]["children"][0]["props"]["entity"]
    assert any("wymaga wskazania encji" in m for m in messages(doc))


def test_enum_prop_out_of_range(doc):
    doc["pages"][0]["root"]["children"][1]["children"][0]["props"]["kind"] = "radar"
    assert any("poza dozwolonymi" in m for m in messages(doc))


def test_number_prop_rejects_boolean(doc):
    doc["pages"][1]["root"]["children"][0]["props"]["page_size"] = True
    assert any("liczbą" in m for m in messages(doc))


def test_chart_value_field_must_be_numeric(doc):
    doc["pages"][0]["root"]["children"][1]["children"][0]["props"]["value_field"] = "numer"
    assert any("pole liczbowe" in m for m in messages(doc))


def test_stat_sum_requires_value_field(doc):
    del doc["pages"][0]["root"]["children"][0]["children"][1]["props"]["value_field"]
    assert any("value_field" in m for m in messages(doc))


def test_duplicate_page_path(doc):
    doc["pages"][2]["path"] = "/klienci"
    assert any("Ścieżka" in m for m in messages(doc))


def test_duplicate_node_id_on_page(doc):
    doc["pages"][1]["root"]["children"][0]["id"] = "k1"
    assert any("powtarza się" in m for m in messages(doc))


# ------------------------------------------------------------------ role


def test_permission_for_missing_entity(doc):
    doc["roles"][1]["permissions"][0]["entity"] = "nie_ma"
    assert any("nieistniejącą encję" in m for m in messages(doc))


def test_role_page_must_exist(doc):
    doc["roles"][2]["pages"].append("nie_ma")
    assert any("nieistniejącej strony" in m for m in messages(doc))


def test_own_delete_on_cascading_target_is_rejected(doc):
    # zadanie.klient ma on_delete=set_null, więc usunięcie klienta zmienia cudze zadania
    doc["roles"][1]["permissions"][0]["actions"].append("delete")
    doc["roles"][1]["permissions"][0]["scope"] = "own"
    assert any("zadanie.klient" in m and "cudze rekordy" in m for m in messages(doc))


def test_all_scope_delete_on_cascading_target_is_allowed(doc):
    doc["roles"][1]["permissions"][0]["actions"].append("delete")
    assert not any("cudze rekordy" in m for m in messages(doc))


def test_pattern_with_nested_quantifier_is_rejected(doc):
    doc["entities"][0]["fields"].append(
        {"name": "kod", "label": "Kod", "type": "text", "pattern": "(a+)+$"}
    )
    assert any("zagnieżdżone kwantyfikatory" in m for m in messages(doc))


def test_simple_pattern_is_allowed(doc):
    doc["entities"][0]["fields"].append(
        {"name": "kod", "label": "Kod", "type": "text", "pattern": r"[A-Z]{2}-\d+"}
    )
    assert not any("zagnieżdżone" in m for m in messages(doc))


def _manual_workflow(steps: list[dict]) -> dict:
    return {
        "id": "przeplyw",
        "name": "Przepływ testowy",
        "trigger": {"event": "manual"},
        "steps": steps,
    }


def test_reserved_entity_prefix_is_rejected(doc):
    for name in ("business_studio_workflow_runs", "business_studio_schema_migrations"):
        document = copy.deepcopy(doc)
        document["entities"].append(
            {
                "name": name,
                "label": "Zarezerwowana",
                "fields": [{"name": "nazwa", "label": "Nazwa", "type": "text"}],
            }
        )
        assert any("zarezerwowana" in m and name in m for m in messages(document))


def test_entity_name_similar_to_reserved_prefix_is_allowed(doc):
    doc["entities"].append(
        {
            "name": "business_studio",
            "label": "Podobna nazwa",
            "fields": [{"name": "nazwa", "label": "Nazwa", "type": "text"}],
        }
    )
    assert not any("zarezerwowana" in m for m in messages(doc))


def test_delete_record_for_missing_entity_is_rejected(doc):
    doc["workflows"] = [
        _manual_workflow([{"type": "delete_record", "entity": "nie_ma", "record_id": "1"}])
    ]
    assert any("Nieistniejąca encja" in m and "nie_ma" in m for m in messages(doc))


def test_delete_record_for_existing_entity_is_allowed(doc):
    doc["workflows"] = [
        _manual_workflow([{"type": "delete_record", "entity": "klient", "record_id": "1"}])
    ]
    assert messages(doc) == []


def test_integration_call_is_reported_as_warning(doc):
    doc["workflows"] = [
        _manual_workflow([{"type": "integration_call", "integration": "powiadom"}])
    ]
    result = load_document(doc)
    assert result.ok  # ostrzeżenie nie blokuje
    assert any(
        p.severity == "warning" and "powiadom" in p.message and "hosta" in p.message
        for p in result.problems
    )
    assert not any("powiadom" in m for m in messages(doc))


def test_warning_when_no_admin_role(doc):
    doc["roles"][0]["admin"] = False
    result = load_document(doc)
    assert result.ok  # ostrzeżenie nie blokuje
    assert any(p.severity == "warning" and "administratorem" in p.message for p in result.problems)


# ------------------------------------------------------------------ migracje formatu


def test_upgrade_current_version_is_noop(doc):
    assert upgrade(doc) == doc


def test_upgrade_does_not_mutate_input(doc):
    original = copy.deepcopy(doc)
    upgrade(doc)
    assert doc == original


def test_upgrade_rejects_future_version(doc):
    doc["format_version"] = FORMAT_VERSION + 1
    with pytest.raises(FormatMigrationError):
        upgrade(doc)


def test_upgrade_applies_steps(monkeypatch):
    from core import format_migrations

    def step(d):
        d["meta"]["name"] += " (v2)"
        return d

    monkeypatch.setattr(format_migrations, "MIGRATIONS", {1: step})
    result = format_migrations.upgrade({"format_version": 1, "meta": {"name": "A"}}, target=2)
    assert result["format_version"] == 2
    assert result["meta"]["name"] == "A (v2)"


def test_loader_reports_future_version_as_problem(doc):
    doc["format_version"] = FORMAT_VERSION + 1
    result = load_document(doc)
    assert result.blueprint is None
    assert result.problems[0].where == "format_version"
