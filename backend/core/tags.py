"""Shared validation and normalization for Blueprint tag-list fields."""

from __future__ import annotations

from typing import Any

MAX_TAGS_PER_FIELD = 50
MAX_TAG_LENGTH = 64


def normalize_tags(value: Any, *, required: bool = False) -> list[str]:
    """Return trimmed unique labels or reject an invalid/unbounded payload."""
    if not isinstance(value, list):
        raise ValueError("wartość musi być listą tagów")
    if len(value) > MAX_TAGS_PER_FIELD:
        raise ValueError(f"może zawierać najwyżej {MAX_TAGS_PER_FIELD} tagów")

    normalized: list[str] = []
    seen: set[str] = set()
    for item in value:
        if not isinstance(item, str):
            raise ValueError("każdy tag musi być tekstem")
        tag = item.strip()
        if not tag:
            raise ValueError("tagi nie mogą być puste")
        if len(tag) > MAX_TAG_LENGTH:
            raise ValueError(f"tag przekracza {MAX_TAG_LENGTH} znaków")
        if any(ord(char) < 32 or ord(char) == 127 for char in tag):
            raise ValueError("tag zawiera niedozwolony znak sterujący")
        folded = tag.lower()
        if folded in seen:
            raise ValueError(f"zawiera powtórzony tag: {tag!r}")
        seen.add(folded)
        normalized.append(tag)

    if required and not normalized:
        raise ValueError("wymaga co najmniej jednego tagu")
    return normalized
