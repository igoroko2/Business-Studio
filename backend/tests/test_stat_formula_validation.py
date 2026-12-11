"""Etap 11: walidacja Blueprintu dla wskaźnika z metryką wyliczaną (``value_source: formula``).

Kontrakt uzgodniony z frontendem: propsy ``formula_operator``,
``formula_left_aggregate``/``formula_left_field``,
``formula_right_aggregate``/``formula_right_field`` i ``formula_scale`` odpowiadają
parametrom ``GET /api/runtime/analytics/{entity}/formula``.
"""

from __future__ import annotations

import pytest

from tests.test_blueprint import doc, messages  # noqa: F401 - fixture


def _stat(document: dict) -> dict:
    return document["pages"][0]["root"]["children"][0]["children"][1]


def test_formula_stat_with_numeric_fields_is_valid(doc):  # noqa: F811
    _stat(doc)["props"].update({
        "value_source": "formula",
        "formula_operator": "divide",
        "formula_left_aggregate": "sum",
        "formula_left_field": "wartosc",
        "formula_right_aggregate": "count",
        "formula_scale": 2,
    })
    assert messages(doc) == []


@pytest.mark.parametrize(
    ("patch", "message"),
    [
        ({"formula_left_field": None}, "wymaga pola liczbowego"),
        ({"formula_left_field": "numer"}, "potrzebne jest pole liczbowe"),
        (
            {"formula_right_aggregate": "avg", "formula_right_field": "stan"},
            "potrzebne jest pole liczbowe",
        ),
        ({"formula_right_aggregate": "max"}, "wymaga pola liczbowego"),
        ({"formula_scale": 11}, ""),
        ({"formula_operator": "power"}, ""),
    ],
)
def test_formula_stat_rejects_invalid_configuration(doc, patch, message):  # noqa: F811
    props = _stat(doc)["props"]
    props.update({
        "value_source": "formula",
        "formula_operator": "percent",
        "formula_left_aggregate": "sum",
        "formula_left_field": "wartosc",
        "formula_right_aggregate": "count",
    })
    for key, value in patch.items():
        if value is None:
            props.pop(key, None)
        else:
            props[key] = value
    found = messages(doc)
    assert found, "configuration should be rejected"
    assert any(message in item for item in found)


def test_formula_stat_requires_entity_and_excludes_period_comparison(doc):  # noqa: F811
    props = _stat(doc)["props"]
    props.update({
        "value_source": "formula",
        "formula_left_aggregate": "count",
        "comparison_enabled": True,
        "comparison_date_field": "wazna_do",
    })
    assert any("nie jest dostępne dla metryki wyliczanej" in item for item in messages(doc))

    props.pop("comparison_enabled")
    props.pop("comparison_date_field")
    props.pop("entity")
    props.pop("aggregate")
    props.pop("value_field")
    assert any("Metryka wyliczana wymaga wskazania encji" in item for item in messages(doc))
