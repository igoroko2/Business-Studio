"""Runtime view of the Blueprint after applying module activation state."""

from __future__ import annotations

from core.blueprint import Blueprint
from core.validation import errors, validate


def active_runtime_blueprint(
    blueprint: Blueprint, *, allow_legacy_runtime_patterns: bool = False
) -> Blueprint:
    """Hide disabled module contributions without dropping their stored schema/data."""
    disabled = [module for module in blueprint.modules if not module.enabled]
    for module in disabled:
        if module.contributions is None:
            raise ValueError(
                f"Nie można uruchomić wyłączonego modułu {module.id}: "
                "brakuje bezpiecznego spisu jego wkładów."
            )

    removed = {
        kind: {
            identifier
            for module in disabled
            for identifier in getattr(module.contributions, kind)
        }
        for kind in ("entities", "pages", "roles", "workflows")
    }
    document = blueprint.model_dump(mode="json")
    document["entities"] = [
        item for item in document["entities"] if item["name"] not in removed["entities"]
    ]
    document["pages"] = [item for item in document["pages"] if item["id"] not in removed["pages"]]
    document["roles"] = [
        item for item in document["roles"] if item["name"] not in removed["roles"]
    ]
    document["workflows"] = [
        item for item in document["workflows"] if item["id"] not in removed["workflows"]
    ]
    document["modules"] = [item for item in document["modules"] if item["enabled"]]
    effective = Blueprint.model_validate(document)
    problems = errors(
        validate(effective, allow_legacy_runtime_patterns=allow_legacy_runtime_patterns)
    )
    if problems:
        issue = problems[0]
        raise ValueError(
            "Wyłączone moduły pozostawiają nieprawidłowe odwołania w Runtime "
            f"({issue.where}): {issue.message}"
        )
    return effective
