"""Testy modelu Blueprintu, katalogu komponentów, walidacji i migracji formatu."""

import copy
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from core.blueprint import FORMAT_VERSION, Blueprint, blueprint_json_schema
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


def test_indexed_blueprint_fields_are_bounded_and_supported(doc):
    field = doc["entities"][0]["fields"][0]
    field["indexed"] = True
    assert messages(doc) == []

    field["max_length"] = 501
    assert any("maksymalnie 500 znaków" in message for message in messages(doc))

    field["type"] = "long_text"
    field.pop("max_length", None)
    assert any("nie obsługują tej opcji" in message for message in messages(doc))


def test_daily_scheduled_workflow_requires_one_valid_wall_clock_schedule(doc):
    doc["workflows"] = [
        {
            "id": "daily_report",
            "name": "Raport dzienny",
            "trigger": {
                "event": "scheduled",
                "daily_time": "09:30",
                "timezone": "Europe/Warsaw",
            },
            "run_as_role": "admin",
            "steps": [{"type": "set_variable", "name": "ready", "value": True}],
        }
    ]
    assert messages(doc) == []

    doc["workflows"][0]["trigger"]["timezone"] = "Invalid/Zone"
    assert any("strefę czasową IANA" in message for message in messages(doc))

    doc["workflows"][0]["trigger"] = {
        "event": "scheduled",
        "daily_time": "09:30",
        "timezone": "Europe/Warsaw",
        "interval_seconds": 3600,
    }
    assert any("wymaga jednego ustawienia" in message for message in messages(doc))


def test_container_layout_values_are_range_checked(doc):
    doc["pages"][0]["root"]["children"][0]["props"].update({"layout": "grid", "columns": 13})
    result = load_document(doc)
    assert any(
        problem.where.endswith(".columns") and "nie może być większa" in problem.message
        for problem in result.problems
    )


def test_example_has_expected_structure():
    bp = load_file(EXAMPLE).blueprint
    assert {e.name for e in bp.entities} == {"klient", "oferta", "zadanie"}
    assert [p.path for p in bp.pages] == ["/", "/klienci", "/oferty", "/zadania"]


def test_legacy_blueprint_gets_safe_default_theme(doc):
    doc.pop("theme", None)
    result = load_document(doc)
    assert result.ok
    assert result.blueprint is not None
    assert result.blueprint.theme.primary_color == "#4F46E5"
    assert result.blueprint.theme.navigation == "sidebar"


def test_legacy_module_pin_keeps_unknown_contribution_ownership(doc):
    doc["modules"] = [
        {
            "id": "business.crm",
            "version": "1.0.0",
            "manifest_sha256": "a" * 64,
            "configuration": {},
        }
    ]

    blueprint = Blueprint.model_validate(doc)

    assert blueprint.modules[0].contributions is None


def test_module_contribution_inventory_rejects_unknown_and_duplicate_owners(doc):
    pin = {
        "id": "business.crm",
        "version": "1.0.0",
        "manifest_sha256": "a" * 64,
        "configuration": {},
        "contributions": {"entities": ["not_in_blueprint"]},
    }
    with pytest.raises(ValidationError, match="wskazuje nieistniejący wkład"):
        Blueprint.model_validate({**doc, "modules": [pin]})

    owned = {
        **pin,
        "contributions": {"entities": [doc["entities"][0]["name"]]},
    }
    second = {**owned, "id": "business.other"}
    with pytest.raises(ValidationError, match="przypisany jednocześnie"):
        Blueprint.model_validate({**doc, "modules": [owned, second]})


def test_theme_rejects_unsafe_colors_and_unknown_options(doc):
    doc["theme"] = {
        "primary_color": "red; background:url(javascript:alert(1))",
        "appearance": "remote",
    }
    result = load_document(doc)
    assert not result.ok


def test_responsive_layout_accepts_bounded_device_overrides(doc):
    node = doc["pages"][0]["root"]["children"][0]
    node["responsive"] = {
        "tablet": {"layout": "grid", "columns": 2, "gap": 12},
        "mobile": {"layout": "block", "direction": "column", "width_percent": 100},
    }
    result = load_document(doc)
    assert result.ok, errors(result.problems)
    assert result.blueprint is not None
    assert result.blueprint.pages[0].root.children[0].responsive.mobile.width_percent == 100


@pytest.mark.parametrize("override", [
    {"columns": 13},
    {"gap": -1},
    {"padding": 65},
    {"width_percent": 101},
    {"min_height": 2001},
    {"layout": "absolute"},
])
def test_responsive_layout_rejects_values_outside_the_safe_schema(doc, override):
    doc["pages"][0]["root"]["children"][0]["responsive"] = {"mobile": override}
    assert not load_document(doc).ok


# ------------------------------------------------------------------ katalog


def test_catalog_contains_core_components():
    catalog = load_catalog()
    for ctype in ["page", "container", "card", "text", "button", "table", "form", "chart", "stat"]:
        assert catalog.get(ctype) is not None, ctype


def test_tags_are_allowed_as_table_filter_but_not_sort_fields(doc):
    entity = doc["entities"][0]
    entity["fields"].append({"name": "tags", "label": "Tagi", "type": "tags"})
    table = next(
        node
        for page in doc["pages"]
        for node in _walk_nodes(page["root"])
        if node["type"] == "table" and node["props"].get("entity") == entity["name"]
    )

    table["props"]["filter_field"] = "tags"
    table["props"]["filter_operator"] = "contains"
    assert not errors(load_document(doc).problems)

    table["props"]["filter_operator"] = "equals"
    result = load_document(doc)
    assert any(
        problem.where.endswith(".filter_operator") and "tagów" in problem.message
        for problem in errors(result.problems)
    )

    table["props"].pop("filter_operator")
    table["props"]["sort_field"] = "tags"
    result = load_document(doc)
    assert any(
        problem.where.endswith(".sort_field") and "tagów" in problem.message
        for problem in errors(result.problems)
    )


def test_tags_defaults_and_uniqueness_are_validated(doc):
    field = {"name": "tags", "label": "Tagi", "type": "tags"}
    doc["entities"][0]["fields"].append({**field, "default": [" VIP ", "vip"]})
    result = load_document(doc)
    assert any("powtórzony tag" in problem.message for problem in errors(result.problems))

    doc["entities"][0]["fields"][-1] = {**field, "unique": True}
    result = load_document(doc)
    assert any("unique" in problem.message for problem in errors(result.problems))


def _walk_nodes(node: dict):
    yield node
    for child in node.get("children", []):
        yield from _walk_nodes(child)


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


def test_catalog_exposes_bounded_layout_properties():
    container = load_catalog().get("container")
    assert container is not None
    assert container.props["columns"].minimum == 1
    assert container.props["columns"].maximum == 12


def test_catalog_exposes_workflow_action_and_property_groups():
    catalog = load_catalog()
    assert catalog.get("button").props["workflow_id"].type == "workflow"
    assert catalog.get("form").props["workflow_defaults"].type == "workflow_defaults"
    assert catalog.get("table").props["filter_field"].group == "Dane"
    assert catalog.get("chart").props["value_field"].field_types == ("integer", "decimal")
    assert catalog.get("chart").props["target_value"].default == 100
    assert catalog.get("chart").props["target_value"].minimum == 0.000001


def test_chart_progress_target_must_be_positive(doc):
    chart_props = doc["pages"][0]["root"]["children"][1]["children"][0]["props"]
    chart_props.update({"kind": "progress", "target_value": 0.5})
    assert messages(doc) == []

    chart_props["target_value"] = 0
    result = load_document(doc)
    assert any(
        problem.where.endswith(".target_value") and "mniejsza" in problem.message
        for problem in errors(result.problems)
    )


def test_catalog_rejects_invalid_numeric_range():
    raw = {
        "catalog_version": 1,
        "components": [{
            "type": "x",
            "label": "X",
            "container": False,
            "props": {"size": {"type": "number", "label": "Rozmiar", "min": 10, "max": 1}},
        }],
    }
    with pytest.raises(ValueError, match="min nie może być większe"):
        parse_catalog(raw)


@pytest.mark.parametrize(
    "field_types",
    [["integer", "integer"], ["unsupported"], [{"bad": "type"}], "integer"],
)
def test_catalog_rejects_invalid_field_type_metadata(field_types):
    raw = {
        "catalog_version": 1,
        "components": [{
            "type": "x",
            "label": "X",
            "container": False,
            "props": {"field": {"type": "field", "label": "Pole", "field_types": field_types}},
        }],
    }
    with pytest.raises(ValueError, match="field_types"):
        parse_catalog(raw)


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


def test_interactive_table_filter_accepts_a_relation_field(doc):
    table = doc["pages"][2]["root"]["children"][0]
    table["props"].update({"filter_field": "klient", "filter_interactive": True})
    result = load_document(doc)
    assert result.ok, errors(result.problems)


def test_interactive_table_filter_rejects_non_relation_fields(doc):
    table = doc["pages"][1]["root"]["children"][0]
    table["props"].update({"filter_field": "nazwa", "filter_interactive": True})
    assert any("Interaktywny filtr wymaga pola relacji" in message for message in messages(doc))


def test_required_interactive_relation_filter_is_valid(doc):
    table = doc["pages"][2]["root"]["children"][0]
    table["props"].update(
        {"filter_field": "klient", "filter_interactive": True, "filter_required": True}
    )
    result = load_document(doc)
    assert result.ok, errors(result.problems)


def test_required_table_filter_requires_interactive_relation_filter(doc):
    table = doc["pages"][1]["root"]["children"][0]
    table["props"]["filter_required"] = True
    assert any("Wymagany wybór rekordu wymaga" in message for message in messages(doc))


def test_enum_prop_out_of_range(doc):
    doc["pages"][0]["root"]["children"][1]["children"][0]["props"]["kind"] = "radar"
    assert any("poza dozwolonymi" in m for m in messages(doc))


def test_metric_display_format_options_are_validated(doc):
    stat = doc["pages"][0]["root"]["children"][0]["children"][0]
    stat["props"].update({
        "number_format": "currency",
        "number_locale": "pl-PL",
        "currency_code": "PLN",
    })
    assert messages(doc) == []

    stat["props"]["number_locale"] = "pl-PL;drop-table"
    assert any("poza dozwolonymi" in message for message in messages(doc))

    stat["props"]["number_locale"] = "en-GB"
    stat["props"]["currency_code"] = "BTC"
    assert any("poza dozwolonymi" in message for message in messages(doc))


def test_number_prop_rejects_boolean(doc):
    doc["pages"][1]["root"]["children"][0]["props"]["page_size"] = True
    assert any("liczbą" in m for m in messages(doc))


def test_chart_value_field_must_be_numeric(doc):
    doc["pages"][0]["root"]["children"][1]["children"][0]["props"]["value_field"] = "numer"
    assert any("pole liczbowe" in m for m in messages(doc))


def test_chart_group_by_rejects_long_text_field(doc):
    chart = doc["pages"][0]["root"]["children"][1]["children"][0]
    chart["props"].update({"entity": "klient", "group_by": "notatki"})
    del chart["props"]["value_field"]
    assert any("musi mieć jeden z typów" in m for m in messages(doc))


def test_chart_numeric_aggregations_require_a_numeric_value_field(doc):
    chart = doc["pages"][0]["root"]["children"][1]["children"][0]
    chart["props"].update({"aggregate": "avg", "value_field": "wartosc"})
    assert messages(doc) == []

    chart["props"].pop("value_field")
    assert any("wymaga pola value_field" in message for message in messages(doc))


def test_chart_count_aggregation_does_not_require_a_value_field(doc):
    chart = doc["pages"][0]["root"]["children"][1]["children"][0]
    chart["props"].update({"aggregate": "count"})
    chart["props"].pop("value_field")
    assert messages(doc) == []


def test_stacked_chart_requires_distinct_series_field_and_supported_aggregate(doc):
    chart = doc["pages"][0]["root"]["children"][1]["children"][0]
    chart["props"].update({
        "entity": "oferta",
        "kind": "stacked",
        "group_by": "stan",
        "series_field": "wazna_do",
        "aggregate": "sum",
        "value_field": "wartosc",
    })
    assert messages(doc) == []

    chart["props"]["series_field"] = "stan"
    assert any("muszą być różne" in message for message in messages(doc))

    chart["props"]["series_field"] = "wazna_do"
    chart["props"]["aggregate"] = "avg"
    assert any("obsługuje agregację" in message for message in messages(doc))

    chart["props"].pop("series_field")
    assert any("wymaga wskazania pola podziału" in message for message in messages(doc))


def test_combo_chart_draws_a_second_numeric_metric_over_the_same_groups(doc):
    chart = doc["pages"][0]["root"]["children"][1]["children"][0]
    chart["props"].pop("series_field", None)
    chart["props"].update({
        "entity": "oferta",
        "kind": "combo",
        "group_by": "stan",
        "aggregate": "sum",
        "value_field": "wartosc",
        "line_aggregate": "count",
    })
    assert messages(doc) == []

    chart["props"].update({"line_aggregate": "avg", "line_value_field": "wartosc"})
    assert messages(doc) == []

    chart["props"].pop("line_value_field")
    assert any("wymaga pola wartości linii" in message for message in messages(doc))

    chart["props"]["line_value_field"] = "stan"
    assert any("potrzebne jest pole liczbowe" in message for message in messages(doc))

    chart["props"]["line_value_field"] = "nie_istnieje"
    assert "Encja 'oferta' nie ma pola 'nie_istnieje'." in messages(doc)

    chart["props"].update({"line_aggregate": "count", "line_value_field": "wartosc"})
    assert any("nie używa pola wartości" in message for message in messages(doc))

    chart["props"].pop("line_value_field")
    chart["props"]["series_field"] = "wazna_do"
    assert any("nie obsługuje podziału serii" in message for message in messages(doc))


def test_chart_date_interval_requires_an_entity_date_group_field(doc):
    chart = doc["pages"][0]["root"]["children"][1]["children"][0]
    chart["props"].pop("series_field", None)
    chart["props"].update({
        "entity": "oferta",
        "kind": "bar",
        "group_by": "wazna_do",
        "aggregate": "count",
    })
    chart["props"].pop("value_field", None)
    for interval in ("day", "month", "quarter", "year"):
        chart["props"]["group_interval"] = interval
        assert messages(doc) == [], interval

    chart["props"]["group_by"] = "stan"
    chart["props"]["group_interval"] = "month"
    assert any("Przedział dat wymaga grupowania" in message for message in messages(doc))

    chart["props"]["group_by"] = "wazna_do"
    chart["props"]["group_interval"] = "week"
    assert messages(doc) != []


def test_line_metric_is_rejected_outside_combo_charts(doc):
    chart = doc["pages"][0]["root"]["children"][1]["children"][0]
    chart["props"].pop("series_field", None)
    chart["props"].update({
        "entity": "oferta",
        "kind": "bar",
        "group_by": "stan",
        "aggregate": "count",
        "line_aggregate": "count",
    })
    chart["props"].pop("value_field", None)
    # An inert "count" left by older Builder defaults does not block publishing.
    assert messages(doc) == []

    chart["props"]["line_aggregate"] = "sum"
    assert any("wyłącznie dla wykresu kombinowanego" in message for message in messages(doc))

    chart["props"].update({"line_aggregate": "count", "line_value_field": "wartosc"})
    assert any("wyłącznie dla wykresu kombinowanego" in message for message in messages(doc))


def test_funnel_chart_accepts_only_count_or_sum(doc):
    chart = doc["pages"][0]["root"]["children"][1]["children"][0]
    chart["props"].update(
        {
            "entity": "oferta",
            "kind": "funnel",
            "group_by": "stan",
            "aggregate": "count",
        }
    )
    chart["props"].pop("series_field", None)
    chart["props"].pop("value_field", None)
    assert messages(doc) == []

    chart["props"].update({"aggregate": "sum", "value_field": "wartosc"})
    assert messages(doc) == []

    chart["props"]["aggregate"] = "avg"
    assert any("Wykres lejkowy obsługuje" in message for message in messages(doc))


def test_grouped_report_is_valid_and_numeric_aggregates_require_numeric_values(doc):
    report = {
        "id": "offers-by-status",
        "type": "report",
        "props": {
            "title": "Oferty według statusu",
            "entity": "oferta",
            "group_by": "stan",
            "aggregate": "sum",
            "value_field": "wartosc",
            "analytics_filters": [{"field": "stan", "operator": "equals", "value": "wyslana"}],
        },
        "children": [],
    }
    doc["pages"][0]["root"]["children"].append(report)
    assert messages(doc) == []

    report["props"]["sort_by"] = "value"
    report["props"]["sort_direction"] = "desc"
    assert messages(doc) == []
    report["props"]["sort_by"] = "raw_sql"
    assert any("poza dozwolonymi" in message for message in messages(doc))
    report["props"].pop("sort_by")
    report["props"].pop("sort_direction")
    assert messages(doc) == []

    report["props"]["series_field"] = "wazna_do"
    assert messages(doc) == []
    report["props"]["series_field"] = "stan"
    assert any("musi różnić się od głównego" in message for message in messages(doc))
    report["props"].pop("series_field")
    assert messages(doc) == []

    report["props"].pop("value_field")
    assert any("wymaga pola wartości" in message for message in messages(doc))


def test_grouped_report_requires_supported_group_field(doc):
    report = {
        "id": "offers-by-amount",
        "type": "report",
        "props": {"entity": "oferta", "group_by": "wartosc", "aggregate": "count"},
        "children": [],
    }
    doc["pages"][0]["root"]["children"].append(report)
    assert any("musi mieć jeden z typów" in message for message in messages(doc))

    report["props"].pop("group_by")
    assert any("wskazania pola grupującego" in message for message in messages(doc))


def test_grouped_report_date_interval_requires_an_entity_date_group_field(doc):
    report = {
        "id": "offers-by-month",
        "type": "report",
        "props": {"entity": "oferta", "group_by": "wazna_do", "aggregate": "count"},
        "children": [],
    }
    doc["pages"][0]["root"]["children"].append(report)
    for interval in ("day", "month", "quarter", "year"):
        report["props"]["group_interval"] = interval
        assert messages(doc) == [], interval

    report["props"]["group_by"] = "stan"
    report["props"]["group_interval"] = "quarter"
    assert any("Przedział dat wymaga grupowania" in message for message in messages(doc))

    report["props"]["group_by"] = "wazna_do"
    report["props"]["group_interval"] = "week"
    assert messages(doc) != []


def test_grouped_report_supports_page_scoped_date_and_enum_filters(doc):
    report = {
        "id": "offers-by-status",
        "type": "report",
        "props": {
            "entity": "oferta",
            "group_by": "stan",
            "aggregate": "count",
            "global_filter_id": "offer-status-filter",
            "global_date_field": "wazna_do",
        },
        "children": [],
    }
    page_children = doc["pages"][0]["root"]["children"]
    page_children.extend([
        report,
        {
            "id": "offer-status-filter",
            "type": "global_select_filter",
            "props": {"entity": "oferta", "field": "stan", "label": "Status"},
            "children": [],
        },
        {"id": "report-date-filter", "type": "date_filter", "props": {}, "children": []},
    ])
    assert messages(doc) == []

    report["props"]["global_filter_id"] = "missing-filter"
    assert any("wskazanym identyfikatorze" in message for message in messages(doc))


def test_chart_analytics_filters_accept_typed_entity_conditions(doc):
    chart = doc["pages"][0]["root"]["children"][1]["children"][0]
    chart["props"]["analytics_filters"] = [
        {"field": "stan", "operator": "equals", "value": "wyslana"},
        {"field": "wartosc", "operator": "gte", "value": "100.25"},
        {"field": "wazna_do", "operator": "lt", "value": "2026-12-31"},
    ]
    assert messages(doc) == []


@pytest.mark.parametrize(
    ("rule", "message"),
    [
        ({"field": "missing", "operator": "equals", "value": "ok"}, "nieobsługiwane pole"),
        ({"field": "stan", "operator": "gte", "value": "wyslana"}, "nie jest obsługiwany"),
        ({"field": "wartosc", "operator": "gte", "value": "NaN"}, "nie pasuje do pola"),
        ({"field": "wazna_do", "operator": "lt", "value": "not-a-date"}, "nie pasuje do pola"),
        ({"field": "stan", "operator": "equals", "value": "nieznany"}, "nie pasuje do pola"),
        ({"field": "stan", "operator": ["equals"], "value": "wyslana"}, "operator filtra"),
        (
            {"field": "stan", "operator": "equals", "value": "wyslana", "sql": "drop table"},
            "tylko pola",
        ),
    ],
)
def test_chart_analytics_filters_reject_invalid_bindings(doc, rule, message):
    chart = doc["pages"][0]["root"]["children"][1]["children"][0]
    chart["props"]["analytics_filters"] = [rule]
    assert any(message in item for item in messages(doc))


def test_chart_analytics_filters_reject_workflow_output_source(doc):
    chart = doc["pages"][0]["root"]["children"][1]["children"][0]
    chart["props"].update({
        "data_source": "workflow_output",
        "analytics_filters": [{"field": "stan", "operator": "equals", "value": "wyslana"}],
    })
    assert any("wymagają źródła danych wskazującego encję" in item for item in messages(doc))


def test_chart_analytics_filters_enforce_count_and_total_size_limits(doc):
    chart = doc["pages"][0]["root"]["children"][1]["children"][0]
    chart["props"]["analytics_filters"] = [
        {"field": "numer", "operator": "contains", "value": "x"} for _ in range(13)
    ]
    assert any("najwyżej 12" in item for item in messages(doc))

    chart["props"]["analytics_filters"] = [
        {"field": "numer", "operator": "contains", "value": "x" * 1000} for _ in range(4)
    ]
    assert any("Łączny rozmiar" in item for item in messages(doc))


def test_global_date_filter_binds_chart_to_a_page_scoped_date_control(doc):
    chart = doc["pages"][0]["root"]["children"][1]["children"][0]
    chart["props"]["global_date_field"] = "wazna_do"
    assert any("Dodaj na stronie komponent „Zakres dat”" in item for item in messages(doc))

    doc["pages"][0]["root"]["children"].append({
        "id": "global-date-range",
        "type": "date_filter",
        "props": {"label": "Zakres dat"},
    })
    assert messages(doc) == []

    chart["props"]["global_date_field"] = "stan"
    assert any("musi mieć jeden z typów" in item for item in messages(doc))


def test_global_date_filter_binds_entity_table_to_a_page_scoped_date_control(doc):
    def nodes(root):
        yield root
        for child in root.get("children", []):
            yield from nodes(child)

    page, table = next(
        (page, node)
        for page in doc["pages"]
        for node in nodes(page["root"])
        if node["type"] == "table"
    )
    entity = next(item for item in doc["entities"] if item["name"] == table["props"]["entity"])
    entity["fields"].append({"name": "created_on", "label": "Utworzono", "type": "date"})
    table["props"]["global_date_field"] = "created_on"
    assert any("Dodaj na stronie komponent „Zakres dat”" in item for item in messages(doc))

    page["root"]["children"].append({
        "id": "table-global-date-range",
        "type": "date_filter",
        "props": {},
    })
    assert messages(doc) == []

    table["props"]["data_source"] = "workflow_output"
    assert any(
        "Globalny zakres dat wymaga źródła danych wskazującego encję" in item
        for item in messages(doc)
    )


def test_global_date_filter_rejects_duplicate_controls_and_workflow_sources(doc):
    page = doc["pages"][0]
    page["root"]["children"].extend([
        {"id": "global-date-range-1", "type": "date_filter", "props": {}},
        {"id": "global-date-range-2", "type": "date_filter", "props": {}},
    ])
    chart = page["root"]["children"][1]["children"][0]
    chart["props"].update({"global_date_field": "wazna_do", "data_source": "workflow_output"})
    errors_found = messages(doc)
    assert any("tylko jeden globalny komponent zakresu dat" in item for item in errors_found)
    assert any(
        "Globalny zakres dat wymaga źródła danych wskazującego encję" in item
        for item in errors_found
    )


def test_global_date_filter_reserves_two_slots_in_the_analytics_filter_limit(doc):
    page = doc["pages"][0]
    page["root"]["children"].append({"id": "global-date-range", "type": "date_filter", "props": {}})
    chart = page["root"]["children"][1]["children"][0]
    chart["props"].update({
        "global_date_field": "wazna_do",
        "analytics_filters": [
            {"field": "numer", "operator": "equals", "value": "test"} for _ in range(11)
        ],
    })
    assert any("najwyżej 10 filtrów ręcznych" in item for item in messages(doc))


def test_global_enum_filter_binds_same_page_selector_to_an_entity_component(doc):
    page = doc["pages"][0]
    chart = page["root"]["children"][1]["children"][0]
    chart["props"]["global_filter_id"] = "offer-status-filter"
    page["root"]["children"].append({
        "id": "offer-status-filter",
        "type": "global_select_filter",
        "props": {"entity": "oferta", "field": "stan", "label": "Status"},
    })
    assert messages(doc) == []

    chart["props"]["global_filter_id"] = "missing-filter"
    assert any("komponent „Filtr wyboru”" in item for item in messages(doc))

    chart["props"]["global_filter_id"] = "offer-status-filter"
    page["root"]["children"][-1]["props"]["field"] = "numer"
    assert any("pole typu enum, Tak/Nie albo relację" in item for item in messages(doc))
    page["root"]["children"][-1]["props"]["field"] = "klient"
    assert messages(doc) == []


def test_global_select_filter_accepts_a_yes_no_field(doc):
    page = doc["pages"][0]
    page["root"]["children"].extend([
        {
            "id": "task-done-filter",
            "type": "global_select_filter",
            "props": {"entity": "zadanie", "field": "zrobione", "label": "Zrobione"},
        },
        {
            "id": "tasks-by-client",
            "type": "report",
            "props": {
                "entity": "zadanie",
                "group_by": "tytul",
                "aggregate": "count",
                "global_filter_id": "task-done-filter",
            },
        },
    ])
    assert messages(doc) == []

    page["root"]["children"][-2]["props"]["field"] = "termin"
    assert messages(doc) != []


@pytest.mark.parametrize(
    "options",
    [["", "aktywny"], ["   ", "aktywny"], [" aktywny ", "nieaktywny"], ["x" * 1001]],
)
def test_global_enum_filter_rejects_options_runtime_cannot_filter(doc, options):
    selector = {
        "id": "offer-status-filter",
        "type": "global_select_filter",
        "props": {"entity": "oferta", "field": "stan"},
    }
    doc["pages"][0]["root"]["children"].append(selector)
    offer = next(entity for entity in doc["entities"] if entity["name"] == "oferta")
    status = next(field for field in offer["fields"] if field["name"] == "stan")
    status["options"] = options

    assert any("Opcje globalnego filtra" in message for message in messages(doc))


def test_global_enum_filter_limits_number_of_runtime_options(doc):
    selector = {
        "id": "offer-status-filter",
        "type": "global_select_filter",
        "props": {"entity": "oferta", "field": "stan"},
    }
    doc["pages"][0]["root"]["children"].append(selector)
    offer = next(entity for entity in doc["entities"] if entity["name"] == "oferta")
    status = next(field for field in offer["fields"] if field["name"] == "stan")
    status["options"] = [f"status-{index}" for index in range(101)]

    assert any("najwyżej 100 opcji" in message for message in messages(doc))


def test_global_enum_filter_rejects_other_entity_workflow_and_other_page_bindings(doc):
    page = doc["pages"][0]
    chart = page["root"]["children"][1]["children"][0]
    chart["props"]["global_filter_id"] = "offer-status-filter"
    selector = {
        "id": "offer-status-filter",
        "type": "global_select_filter",
        "props": {"entity": "klient", "field": "status", "label": "Status"},
    }
    page["root"]["children"].append(selector)
    assert any("tej samej encji" in item for item in messages(doc))

    selector["props"].update({"entity": "oferta", "field": "stan"})
    chart["props"]["data_source"] = "workflow_output"
    assert any("wymaga źródła danych wskazującego encję" in item for item in messages(doc))

    chart["props"]["data_source"] = "entity"
    page["root"]["children"].remove(selector)
    doc["pages"][1]["root"]["children"].append(selector)
    assert any("na tej stronie komponent „Filtr wyboru”" in item for item in messages(doc))


def test_global_enum_filter_reserves_one_analytics_filter_slot(doc):
    page = doc["pages"][0]
    page["root"]["children"].append({
        "id": "offer-status-filter",
        "type": "global_select_filter",
        "props": {"entity": "oferta", "field": "stan"},
    })
    chart = page["root"]["children"][1]["children"][0]
    chart["props"].update({
        "global_filter_id": "offer-status-filter",
        "analytics_filters": [
            {"field": "stan", "operator": "equals", "value": "wyslana"} for _ in range(12)
        ],
    })
    assert any("najwyżej 11 filtrów ręcznych" in item for item in messages(doc))

    page["root"]["children"].append({"id": "global-date-range", "type": "date_filter", "props": {}})
    chart["props"].update({
        "global_date_field": "wazna_do",
        "analytics_filters": [
            {"field": "stan", "operator": "equals", "value": "wyslana"} for _ in range(10)
        ],
    })
    assert any("najwyżej 9 filtrów ręcznych" in item for item in messages(doc))


@pytest.mark.parametrize("aggregate", ["sum", "avg", "min", "max"])
def test_stat_aggregates_require_numeric_fields(doc, aggregate):
    stat = doc["pages"][0]["root"]["children"][0]["children"][1]
    stat["props"].update({"aggregate": aggregate, "value_field": "numer"})
    assert any("pole liczbowe" in m for m in messages(doc))


def test_stat_sum_requires_value_field(doc):
    del doc["pages"][0]["root"]["children"][0]["children"][1]["props"]["value_field"]
    assert any("value_field" in m for m in messages(doc))


def test_stat_period_comparison_accepts_a_date_field_and_iana_timezone(doc):
    stat = doc["pages"][0]["root"]["children"][0]["children"][1]
    stat["props"].update({
        "comparison_enabled": True,
        "comparison_date_field": "wazna_do",
        "comparison_window_days": 14,
        "comparison_timezone": "Europe/Warsaw",
    })
    assert messages(doc) == []


@pytest.mark.parametrize(
    ("patch", "message"),
    [
        ({"comparison_date_field": "stan"}, "istniejące pole daty"),
        ({"comparison_timezone": "Not/A-Timezone"}, "strefę czasową IANA"),
        ({"comparison_window_days": 0}, "nie może być mniejsza niż 1"),
    ],
)
def test_stat_period_comparison_rejects_invalid_configuration(doc, patch, message):
    stat = doc["pages"][0]["root"]["children"][0]["children"][1]
    stat["props"].update({"comparison_enabled": True, "comparison_date_field": "wazna_do", **patch})
    assert any(message in item for item in messages(doc))


def test_stat_period_comparison_rejects_a_date_filter_and_workflow_output(doc):
    stat = doc["pages"][0]["root"]["children"][0]["children"][1]
    stat["props"].update({
        "comparison_enabled": True,
        "comparison_date_field": "wazna_do",
        "analytics_filters": [{"field": "wazna_do", "operator": "gte", "value": "2026-01-01"}],
    })
    assert any("nie może być równocześnie filtrem" in item for item in messages(doc))

    stat["props"].update({"value_source": "workflow_output"})
    assert any("wymaga źródła danych wskazującego encję" in item for item in messages(doc))


def test_button_can_reference_only_an_enabled_manual_workflow(doc):
    doc["workflows"] = [{
        "id": "recalculate",
        "name": "Przelicz",
        "enabled": True,
        "trigger": {"event": "manual"},
        "steps": [{"type": "set_variable", "name": "result", "value": "ok"}],
    }]
    doc["pages"][0]["root"]["children"].append({
        "id": "run_recalculate",
        "type": "button",
        "props": {"action": "run_workflow", "workflow_id": "recalculate"},
    })
    assert messages(doc) == []


def test_button_manual_workflow_must_exist_and_be_enabled(doc):
    doc["pages"][0]["root"]["children"].append({
        "id": "run_missing",
        "type": "button",
        "props": {"action": "run_workflow", "workflow_id": "missing"},
    })
    assert any("aktywny workflow z wyzwalaczem ręcznym" in message for message in messages(doc))


def test_button_workflow_action_requires_workflow_id(doc):
    doc["pages"][0]["root"]["children"].append({
        "id": "run_unset",
        "type": "button",
        "props": {"action": "run_workflow"},
    })
    assert any("wymaga wskazania workflow_id" in message for message in messages(doc))


def test_button_can_bind_manual_parameters_to_selected_fields_on_the_same_page(doc):
    doc["workflows"] = [{
        "id": "create_followup",
        "name": "Utwórz zadanie",
        "trigger": {
            "event": "manual",
            "parameters": [{"name": "customer_name", "label": "Klient", "type": "text"}],
        },
        "steps": [{"type": "set_variable", "name": "result", "value": "ok"}],
    }]
    doc["pages"][0]["root"]["children"].extend([
        {
            "id": "customer-form",
            "type": "form",
            "props": {"entity": "klient", "fields": ["nazwa"]},
        },
        {
            "id": "create-followup-button",
            "type": "button",
            "props": {
                "action": "run_workflow",
                "workflow_id": "create_followup",
                "workflow_bindings": {
                    "customer_name": {"form_id": "customer-form", "field": "nazwa"},
                },
            },
        },
    ])

    assert messages(doc) == []


def test_button_workflow_binding_rejects_mismatched_form_field_type(doc):
    doc["entities"][0]["fields"].append({"name": "kwota", "label": "Kwota", "type": "decimal"})
    doc["workflows"] = [{
        "id": "create_followup",
        "name": "Utwórz zadanie",
        "trigger": {
            "event": "manual",
            "parameters": [{"name": "customer_name", "label": "Klient", "type": "text"}],
        },
        "steps": [{"type": "set_variable", "name": "result", "value": "ok"}],
    }]
    doc["pages"][0]["root"]["children"].extend([
        {"id": "customer-form", "type": "form", "props": {"entity": "klient", "fields": ["kwota"]}},
        {
            "id": "create-followup-button",
            "type": "button",
            "props": {
                "action": "run_workflow",
                "workflow_id": "create_followup",
                "workflow_bindings": {
                    "customer_name": {"form_id": "customer-form", "field": "kwota"},
                },
            },
        },
    ])

    assert any("nie pasuje do parametru typu text" in message for message in messages(doc))


def test_button_workflow_binding_cannot_reference_form_from_another_page(doc):
    doc["workflows"] = [{
        "id": "create_followup",
        "name": "Utwórz zadanie",
        "trigger": {
            "event": "manual",
            "parameters": [{"name": "customer_name", "label": "Klient", "type": "text"}],
        },
        "steps": [{"type": "set_variable", "name": "result", "value": "ok"}],
    }]
    doc["pages"][1]["root"]["children"].append(
        {"id": "customer-form", "type": "form", "props": {"entity": "klient", "fields": ["nazwa"]}},
    )
    doc["pages"][0]["root"]["children"].append({
        "id": "create-followup-button",
        "type": "button",
        "props": {
            "action": "run_workflow",
            "workflow_id": "create_followup",
            "workflow_bindings": {"customer_name": {"form_id": "customer-form", "field": "nazwa"}},
        },
    })

    assert any("formularz z tej samej strony" in message for message in messages(doc))


def test_button_workflow_binding_requires_workflow_action(doc):
    doc["workflows"] = [{
        "id": "create_followup",
        "name": "Utwórz zadanie",
        "trigger": {
            "event": "manual",
            "parameters": [{"name": "customer_name", "label": "Klient", "type": "text"}],
        },
        "steps": [{"type": "set_variable", "name": "result", "value": "ok"}],
    }]
    doc["pages"][0]["root"]["children"].extend([
        {"id": "customer-form", "type": "form", "props": {"entity": "klient", "fields": ["nazwa"]}},
        {
            "id": "create-followup-button",
            "type": "button",
            "props": {
                "workflow_id": "create_followup",
                "workflow_bindings": {
                    "customer_name": {"form_id": "customer-form", "field": "nazwa"},
                },
            },
        },
    ])

    assert any("wymagają akcji uruchomienia workflow" in message for message in messages(doc))


def test_text_can_bind_a_declared_manual_workflow_output(doc):
    doc["workflows"] = [{
        "id": "set_status",
        "name": "Ustaw status",
        "trigger": {"event": "manual"},
        "steps": [{"type": "set_variable", "name": "status", "value": "Gotowe"}],
        "outputs": [{"name": "status", "label": "Status"}],
    }]
    doc["pages"][0]["root"]["children"].append({
        "id": "workflow_status",
        "type": "text",
        "props": {
            "content_source": "workflow_output",
            "workflow_id": "set_status",
            "workflow_output": "status",
        },
    })

    assert messages(doc) == []


def test_stat_can_bind_only_a_numeric_workflow_output(doc):
    doc["workflows"] = [{
        "id": "calculate_total",
        "name": "Oblicz sumę",
        "trigger": {"event": "manual"},
        "steps": [{"type": "set_variable", "name": "total", "value": 42}],
        "outputs": [{
            "name": "total",
            "label": "Suma",
            "value_type": "number",
        }],
    }]
    doc["pages"][0]["root"]["children"].append({
        "id": "total-stat",
        "type": "stat",
        "props": {
            "value_source": "workflow_output",
            "workflow_id": "calculate_total",
            "workflow_output": "total",
        },
    })

    assert messages(doc) == []

    doc["workflows"][0]["outputs"][0]["value_type"] = "text"
    result = load_document(doc)

    assert any(
        "zadeklarowanego jako liczba" in problem.message
        for problem in errors(result.problems)
    )


def test_form_can_bind_compatible_manual_workflow_outputs(doc):
    doc["entities"][0]["fields"].extend([
        {"name": "wartosc", "label": "Wartość", "type": "decimal"},
        {"name": "aktywny", "label": "Aktywny", "type": "boolean"},
    ])
    doc["workflows"] = [{
        "id": "form_defaults",
        "name": "Przygotuj domyślne wartości",
        "trigger": {"event": "manual"},
        "steps": [
            {"type": "set_variable", "name": "name", "value": "Nowy klient"},
            {"type": "set_variable", "name": "amount", "value": 125.5},
            {"type": "set_variable", "name": "active", "value": True},
        ],
        "outputs": [
            {"name": "name", "label": "Nazwa"},
            {"name": "amount", "label": "Wartość", "value_type": "number"},
            {"name": "active", "label": "Aktywny", "value_type": "boolean"},
        ],
    }]
    doc["pages"][0]["root"]["children"].append({
        "id": "workflow-form",
        "type": "form",
        "props": {
            "entity": "klient",
            "fields": ["nazwa", "wartosc", "aktywny"],
            "workflow_defaults": {
                "nazwa": {"workflow_id": "form_defaults", "output": "name"},
                "wartosc": {"workflow_id": "form_defaults", "output": "amount"},
                "aktywny": {"workflow_id": "form_defaults", "output": "active"},
            },
        },
    })

    assert messages(doc) == []


@pytest.mark.parametrize(
    ("output_type", "output_value"),
    [("text", "42"), ("number", 42)],
)
def test_form_can_bind_a_text_or_number_workflow_output_to_relation(doc, output_type, output_value):
    doc["entities"].append({
        "name": "firma",
        "label": "Firma",
        "fields": [{"name": "nazwa", "label": "Nazwa", "type": "text"}],
    })
    doc["entities"][0]["fields"].append({
        "name": "firma_id",
        "label": "Firma",
        "type": "relation",
        "target": "firma",
    })
    doc["workflows"] = [{
        "id": "relation_default",
        "name": "Ustaw firmę",
        "trigger": {"event": "manual"},
        "steps": [{"type": "set_variable", "name": "firma_id", "value": output_value}],
        "outputs": [{
            "name": "firma_id",
            "label": "Firma ID",
            "value_type": output_type,
        }],
    }]
    doc["pages"][0]["root"]["children"].append({
        "id": "relation-form",
        "type": "form",
        "props": {
            "entity": "klient",
            "fields": ["firma_id"],
            "workflow_defaults": {
                "firma_id": {"workflow_id": "relation_default", "output": "firma_id"},
            },
        },
    })

    assert messages(doc) == []


def test_form_rejects_a_boolean_workflow_output_for_relation(doc):
    doc["entities"].append({
        "name": "firma",
        "label": "Firma",
        "fields": [{"name": "nazwa", "label": "Nazwa", "type": "text"}],
    })
    doc["entities"][0]["fields"].append({
        "name": "firma_id",
        "label": "Firma",
        "type": "relation",
        "target": "firma",
    })
    doc["workflows"] = [{
        "id": "invalid_relation_default",
        "name": "Nieprawidłowa firma",
        "trigger": {"event": "manual"},
        "steps": [{"type": "set_variable", "name": "firma_id", "value": True}],
        "outputs": [{"name": "firma_id", "label": "Firma ID", "value_type": "boolean"}],
    }]
    doc["pages"][0]["root"]["children"].append({
        "id": "relation-form",
        "type": "form",
        "props": {
            "entity": "klient",
            "fields": ["firma_id"],
            "workflow_defaults": {
                "firma_id": {"workflow_id": "invalid_relation_default", "output": "firma_id"},
            },
        },
    })

    assert any("nie pasuje do pola typu relation" in message for message in messages(doc))


def test_form_can_bind_a_declared_date_workflow_output(doc):
    doc["entities"][0]["fields"].append({"name": "data", "label": "Data", "type": "date"})
    doc["workflows"] = [{
        "id": "date_default",
        "name": "Ustaw datę",
        "trigger": {"event": "manual"},
        "steps": [{"type": "set_variable", "name": "date", "value": "2024-02-29"}],
        "outputs": [{"name": "date", "label": "Data", "value_type": "date"}],
    }]
    doc["pages"][0]["root"]["children"].append({
        "id": "date-form",
        "type": "form",
        "props": {
            "entity": "klient",
            "fields": ["data"],
            "workflow_defaults": {"data": {"workflow_id": "date_default", "output": "date"}},
        },
    })

    assert messages(doc) == []


def test_form_can_bind_a_declared_datetime_workflow_output(doc):
    doc["entities"][0]["fields"].append({
        "name": "appointment_at",
        "label": "Termin",
        "type": "datetime",
    })
    doc["workflows"] = [{
        "id": "appointment_default",
        "name": "Ustaw termin",
        "trigger": {"event": "manual"},
        "steps": [{
            "type": "set_variable",
            "name": "appointment_at",
            "value": "2024-02-29T10:15:30Z",
        }],
        "outputs": [{"name": "appointment_at", "label": "Termin", "value_type": "datetime"}],
    }]
    doc["pages"][0]["root"]["children"].append({
        "id": "appointment-form",
        "type": "form",
        "props": {
            "entity": "klient",
            "fields": ["appointment_at"],
            "workflow_defaults": {
                "appointment_at": {
                    "workflow_id": "appointment_default",
                    "output": "appointment_at",
                },
            },
        },
    })

    assert messages(doc) == []


def test_form_rejects_a_date_workflow_output_for_datetime_field(doc):
    doc["entities"][0]["fields"].append({
        "name": "appointment_at",
        "label": "Termin",
        "type": "datetime",
    })
    doc["workflows"] = [{
        "id": "date_default",
        "name": "Ustaw dzień",
        "trigger": {"event": "manual"},
        "steps": [{"type": "set_variable", "name": "date", "value": "2024-02-29"}],
        "outputs": [{"name": "date", "label": "Data", "value_type": "date"}],
    }]
    doc["pages"][0]["root"]["children"].append({
        "id": "appointment-form",
        "type": "form",
        "props": {
            "entity": "klient",
            "fields": ["appointment_at"],
            "workflow_defaults": {
                "appointment_at": {
                    "workflow_id": "date_default",
                    "output": "date",
                },
            },
        },
    })

    assert any("nie pasuje do pola typu datetime" in message for message in messages(doc))


def test_form_can_bind_a_text_workflow_output_to_enum_field(doc):
    doc["workflows"] = [{
        "id": "status_default",
        "name": "Ustaw status",
        "trigger": {"event": "manual"},
        "steps": [{"type": "set_variable", "name": "status", "value": "aktywny"}],
        "outputs": [{"name": "status", "label": "Status", "value_type": "text"}],
    }]
    doc["pages"][0]["root"]["children"].append({
        "id": "status-form",
        "type": "form",
        "props": {
            "entity": "klient",
            "fields": ["status"],
            "workflow_defaults": {"status": {"workflow_id": "status_default", "output": "status"}},
        },
    })

    assert messages(doc) == []


def test_form_rejects_a_non_date_workflow_output_for_date_field(doc):
    doc["entities"][0]["fields"].append({"name": "data", "label": "Data", "type": "date"})
    doc["workflows"] = [{
        "id": "number_default",
        "name": "Niepoprawna data",
        "trigger": {"event": "manual"},
        "steps": [{"type": "set_variable", "name": "value", "value": 20241208}],
        "outputs": [{"name": "value", "label": "Wartość", "value_type": "number"}],
    }]
    doc["pages"][0]["root"]["children"].append({
        "id": "date-form",
        "type": "form",
        "props": {
            "entity": "klient",
            "fields": ["data"],
            "workflow_defaults": {"data": {"workflow_id": "number_default", "output": "value"}},
        },
    })

    assert any("nie pasuje do pola typu" in message for message in messages(doc))


@pytest.mark.parametrize(
    ("field_name", "output_type"),
    [("status", "number"), ("status", "boolean"), ("nazwa", "number"), ("nazwa", "boolean")],
)
def test_form_rejects_incompatible_workflow_output_types(doc, field_name, output_type):
    doc["workflows"] = [{
        "id": "bad_default",
        "name": "Niepasujący wynik",
        "trigger": {"event": "manual"},
        "steps": [{"type": "set_variable", "name": "value", "value": 42}],
        "outputs": [{"name": "value", "label": "Wartość", "value_type": output_type}],
    }]
    doc["pages"][0]["root"]["children"].append({
        "id": "workflow-form",
        "type": "form",
        "props": {
            "entity": "klient",
            "fields": ["nazwa", "status"],
            "workflow_defaults": {
                field_name: {"workflow_id": "bad_default", "output": "value"},
            },
        },
    })

    assert any("nie pasuje do pola typu" in message for message in messages(doc))


def test_form_workflow_default_must_target_selected_field_and_declared_output(doc):
    doc["workflows"] = [{
        "id": "default_name",
        "name": "Domyślna nazwa",
        "trigger": {"event": "manual"},
        "steps": [{"type": "set_variable", "name": "value", "value": "Nowy"}],
        "outputs": [{"name": "value", "label": "Wartość"}],
    }]
    doc["pages"][0]["root"]["children"].append({
        "id": "workflow-form",
        "type": "form",
        "props": {
            "entity": "klient",
            "fields": ["nazwa"],
            "workflow_defaults": {
                "status": {"workflow_id": "default_name", "output": "value"},
                "nazwa": {"workflow_id": "default_name", "output": "missing"},
            },
        },
    })

    result = load_document(doc)
    messages_found = [problem.message for problem in errors(result.problems)]
    assert any("pole wybrane w formularzu" in message for message in messages_found)
    assert any("wynik zadeklarowany" in message for message in messages_found)


def test_static_text_ignores_saved_workflow_binding(doc):
    doc["pages"][0]["root"]["children"].append({
        "id": "static_text",
        "type": "text",
        "props": {
            "content": "Treść statyczna",
            "content_source": "static",
            "workflow_id": "removed_workflow",
            "workflow_output": "removed_output",
        },
    })

    assert messages(doc) == []


def test_workflow_output_must_be_guaranteed_and_unique(doc):
    doc["workflows"] = [{
        "id": "conditional",
        "name": "Warunkowy wynik",
        "trigger": {"event": "manual"},
        "steps": [{
            "type": "branch",
            "condition": {"ref": "trigger.event", "operator": "is_set"},
            "then_steps": [{"type": "set_variable", "name": "status", "value": "Gotowe"}],
            "else_steps": [],
        }],
        "outputs": [
            {"name": "status", "label": "Status"},
            {"name": "status", "label": "Duplikat"},
        ],
    }]

    result = load_document(doc)
    problems = errors(result.problems)
    assert any("nie jest ustawiana na każdej ścieżce" in problem.message for problem in problems)
    assert any("zadeklarowany dwa razy" in problem.message for problem in problems)


def test_workflow_output_allows_explicit_query_record_collection(doc):
    doc["workflows"] = [{
        "id": "load_customers",
        "name": "Pobierz klientów",
        "trigger": {"event": "manual"},
        "steps": [{
            "type": "query_records",
            "entity": "klient",
            "variable": "customers",
            "limit": 10,
        }, {
            "type": "set_variable",
            "name": "customers_copy",
            "value": {"ref": "variables.customers"},
        }],
        "outputs": [
            {
                "name": "customers",
                "label": "Klienci",
                "value_type": "records",
                "entity": "klient",
                "fields": ["nazwa", "status"],
            },
            {"name": "customers_copy", "label": "Kopia klientów"},
        ],
    }]

    result = load_document(doc)

    problems = errors(result.problems)
    assert not any("query_records dla tej samej encji" in problem.message for problem in problems)
    assert any("może zawierać kolekcję" in problem.message for problem in problems)


def test_workflow_record_output_requires_matching_query_entity_and_declared_fields(doc):
    doc["workflows"] = [{
        "id": "load_customers",
        "name": "Pobierz klientów",
        "trigger": {"event": "manual"},
        "steps": [{
            "type": "query_records",
            "entity": "klient",
            "variable": "customers",
            "limit": 10,
        }],
        "outputs": [{
            "name": "customers",
            "label": "Klienci",
            "value_type": "records",
            "entity": "other_entity",
            "fields": ["missing", "missing"],
        }],
    }]

    problems = errors(load_document(doc).problems)

    assert any("Encja wyniku" in problem.message for problem in problems)
    assert any("query_records dla tej samej encji" in problem.message for problem in problems)


def test_table_and_chart_can_bind_only_declared_workflow_record_fields(doc):
    doc["workflows"] = [{
        "id": "load_offers",
        "name": "Pobierz oferty",
        "trigger": {"event": "manual"},
        "steps": [{"type": "query_records", "entity": "oferta", "variable": "offers", "limit": 20}],
        "outputs": [{
            "name": "offers",
            "label": "Oferty",
            "value_type": "records",
            "entity": "oferta",
            "fields": ["numer", "wartosc", "stan"],
        }],
    }]
    doc["pages"][0]["root"]["children"].extend([
        {
            "id": "workflow_offers_table",
            "type": "table",
            "props": {
                "entity": "oferta",
                "data_source": "workflow_output",
                "workflow_id": "load_offers",
                "workflow_output": "offers",
                "columns": ["numer", "wartosc", "stan"],
            },
        },
        {
            "id": "workflow_offers_chart",
            "type": "chart",
            "props": {
                "entity": "oferta",
                "data_source": "workflow_output",
                "workflow_id": "load_offers",
                "workflow_output": "offers",
                "group_by": "stan",
                "value_field": "wartosc",
                "aggregate": "sum",
            },
        },
    ])

    assert messages(doc) == []

    doc["pages"][0]["root"]["children"][-2]["props"]["columns"] = ["wazna_do"]
    doc["pages"][0]["root"]["children"][-1]["props"]["group_by"] = "wazna_do"
    result = load_document(doc)
    problems = errors(result.problems)
    assert any(
        "columns" in problem.where and "nie jest udostępnione" in problem.message
        for problem in problems
    )
    assert any(
        "group_by" in problem.where and "udostępnione" in problem.message
        for problem in problems
    )


def test_duplicate_page_path(doc):
    doc["pages"][2]["path"] = "/klienci"
    assert any("Ścieżka" in m for m in messages(doc))


@pytest.mark.parametrize("reserved_path", ["/api", "/api/klienci", "/healthz", "/docs", "/redoc"])
def test_page_path_cannot_shadow_studio_endpoints(doc, reserved_path):
    doc["pages"][1]["path"] = reserved_path
    assert any("zarezerwowana przez endpointy Studio/Runtime" in m for m in messages(doc))


def test_page_menu_rejects_missing_parent(doc):
    doc["pages"][1]["menu_parent_id"] = "brak"
    assert any("nieistniejącej strony nadrzędnej" in m for m in messages(doc))


def test_page_menu_rejects_self_parent(doc):
    doc["pages"][1]["menu_parent_id"] = doc["pages"][1]["id"]
    assert any("własną stroną nadrzędną" in m for m in messages(doc))


def test_page_menu_rejects_cycles(doc):
    doc["pages"][1]["menu_parent_id"] = doc["pages"][2]["id"]
    doc["pages"][2]["menu_parent_id"] = doc["pages"][1]["id"]
    assert any("zawiera cykl" in m for m in messages(doc))


def test_page_menu_warns_when_parent_is_hidden(doc):
    doc["pages"][1]["menu_parent_id"] = doc["pages"][0]["id"]
    doc["pages"][0]["in_menu"] = False
    result = load_document(doc)
    assert result.ok
    assert any(
        problem.severity == "warning" and "jest ukryta w menu" in problem.message
        for problem in result.problems
    )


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


@pytest.mark.parametrize(
    ("rule", "expected"),
    [
        ({"field": "missing", "operator": "equals", "value": "x"}, "nie ma pola"),
        ({"field": "nazwa", "operator": "gt", "value": "10"}, "Operator"),
        (
            {
                "field": "nazwa",
                "operator": "equals",
                "value": {"ref": "trigger.params.missing"},
            },
            "Parametr workflow",
        ),
    ],
)
def test_query_records_filters_validate_fields_operators_and_references(doc, rule, expected):
    doc["workflows"] = [_manual_workflow([{
        "type": "query_records",
        "entity": "klient",
        "variable": "matches",
        "filters": [rule],
    }])]

    assert any(expected in message for message in messages(doc))


def _offer_report(**props) -> dict:
    return {
        "id": "offers-report",
        "type": "report",
        "props": {"entity": "oferta", "group_by": "stan", "aggregate": "count", **props},
    }


def test_report_declares_reader_text_and_number_filters(doc):
    """#240: a report may name one text field and one number field for reader filters."""
    page = doc["pages"][0]
    page["root"]["children"].append(
        _offer_report(global_text_field="numer", global_number_field="wartosc")
    )
    assert messages(doc) == []


@pytest.mark.parametrize(
    ("props", "expected"),
    [
        ({"global_text_field": "stan"}, "global_text_field"),
        ({"global_text_field": "wazna_do"}, "global_text_field"),
        ({"global_text_field": "brak"}, "global_text_field"),
        ({"global_number_field": "numer"}, "global_number_field"),
        ({"global_number_field": "id"}, "global_number_field"),
        ({"global_number_field": "created_by"}, "global_number_field"),
        ({"global_number_field": "klient"}, "global_number_field"),
    ],
)
def test_report_reader_filters_reject_wrong_or_system_fields(doc, props, expected):
    doc["pages"][0]["root"]["children"].append(_offer_report(**props))
    result = load_document(doc)
    assert any(expected in problem.where for problem in errors(result.problems)), [
        (problem.where, problem.message) for problem in errors(result.problems)
    ]


def test_report_reader_filters_reserve_room_in_the_twelve_condition_limit(doc):
    static = [
        {"field": "numer", "operator": "contains", "value": f"x{index}"} for index in range(9)
    ]
    report = _offer_report(
        global_text_field="numer", global_number_field="wartosc", analytics_filters=static
    )
    doc["pages"][0]["root"]["children"].append(report)
    assert messages(doc) == []
    report["props"]["analytics_filters"] = [*static, static[0]]
    assert any("limit 12" in item for item in messages(doc))
