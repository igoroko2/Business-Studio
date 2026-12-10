"""SEC-03: wzorce ``pattern`` podatne na ReDoS są odrzucane przy walidacji Blueprintu."""

import json
import re
import time
from pathlib import Path

import pytest

from core.loader import load_document
from core.regex_safety import has_exponential_backtracking
from core.validation import errors

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "blueprint" / "examples" / "mini-crm.json"

# Wzorce, które w CPython dają wykładniczy albo wysoki wielomianowy czas
# re.fullmatch dla krótkiego, złośliwego wejścia (zmierzone lokalnie:
# (a|a)+ ok. 4 s dla 26 znaków, (a?a?)+ ok. 8 s dla 21 znaków,
# \d*\d*\d*\d* ok. 1,8 s dla 300 znaków).
UNSAFE_PATTERNS = [
    r"(a|aa)+$",
    r"(a|a)+",
    r"(a?a?)+",
    r"(\d|\d\d)+",
    r"(.|a)+",
    r"(?:a|ab|b)+c",
    r"((ab)*|a)*",
    r"(a|a){2,30}",
    r"(a+)+",
    r"(a*)*b",
    r"(\w+\s?)+$",
    r"(x+x+)+y",
    r"\d*\d*\d*",
    r"\d*\d*\d*\d*",
    r"\w+\s*\w+\s*\w+",
]

# Typowe wzorce pól formularzy, które muszą przejść.
SAFE_PATTERNS = [
    r"^\d{2}-\d{3}$",
    r"[A-Z]{2}\d{6}",
    r"[A-Z]{2}-\d+",
    r"\+?\d{9,15}",
    r"^(?:\+48)?\d{9}$",
    r"^[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}$",
    r"(\d{1,3}\.){3}\d{1,3}",
    r"[A-Z][a-z]+( [A-Z][a-z]+)*",
    r"(\.[a-z]+|-[a-z]+)*",
    r"(ab|a)+",
    r"(\w|\s)+",
    r"(a|b)*c",
    r"(?i)[a-z]+",
    r"PL\d{26}",
    r"\d{2}:\d{2}",
    r"^[0-9]{10}$",
    r"\d*\d*",
    r".*-.*",
]


@pytest.mark.parametrize("pattern", UNSAFE_PATTERNS)
def test_unsafe_pattern_is_detected(pattern: str) -> None:
    assert has_exponential_backtracking(pattern)


@pytest.mark.parametrize("pattern", SAFE_PATTERNS)
def test_safe_pattern_is_accepted(pattern: str) -> None:
    assert not has_exponential_backtracking(pattern)


@pytest.mark.parametrize("pattern", SAFE_PATTERNS)
def test_accepted_pattern_matches_adversarial_input_quickly(pattern: str) -> None:
    # Wartość o maksymalnej długości sprawdzanej w Runtime (1000 znaków),
    # zbudowana tak, by dopasowanie nie powiodło się na końcu.
    for unit in ("a", "1", "ab", "a ", "-", "A"):
        value = (unit * 1000)[:999] + "!"
        started = time.perf_counter()
        re.fullmatch(pattern, value)
        assert time.perf_counter() - started < 0.5, (pattern, unit)


def test_invalid_pattern_is_left_to_compile_rule() -> None:
    assert not has_exponential_backtracking("(a|")


def test_too_complex_pattern_is_rejected_within_budget() -> None:
    started = time.perf_counter()
    assert has_exponential_backtracking(".*" * 200)
    assert time.perf_counter() - started < 5


def _messages_for_pattern(pattern: str) -> list[str]:
    document = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    document["entities"][0]["fields"].append(
        {"name": "kod", "label": "Kod", "type": "text", "pattern": pattern}
    )
    return [problem.message for problem in errors(load_document(document).problems)]


@pytest.mark.parametrize("pattern", [r"(a|aa)+$", r"(a?a?)+", r"\d*\d*\d*"])
def test_blueprint_validation_rejects_ambiguous_pattern(pattern: str) -> None:
    assert any("ReDoS" in message for message in _messages_for_pattern(pattern))


def test_blueprint_validation_keeps_nested_quantifier_message() -> None:
    messages = _messages_for_pattern(r"(a+)+$")
    assert any("zagnieżdżone kwantyfikatory" in message for message in messages)
    assert not any("niejednoznaczny" in message for message in messages)


def test_blueprint_validation_accepts_safe_pattern() -> None:
    assert not any("ReDoS" in message for message in _messages_for_pattern(r"[A-Z]{2}-\d+"))
