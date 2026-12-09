"""Katalog komponentów — wspólny dla backendu i frontendu.

Jedno źródło: `blueprint/schema/v1/components.json`. Frontend importuje ten sam
plik, więc lista komponentów w Builderze i walidacja w backendzie nie mogą
się rozjechać.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
CATALOG_PATH = REPO_ROOT / "blueprint" / "schema" / "v1" / "components.json"

# Typy właściwości. "entity", "field" i "field_list" to odwołania do modelu danych
# i są sprawdzane względem encji z Blueprintu.
PROP_TYPES = frozenset(
    {
        "string", "number", "boolean", "enum", "entity", "field", "field_list",
        "workflow", "workflow_defaults", "workflow_bindings", "analytics_filters",
    }
)
FIELD_TYPES = frozenset(
    {
        "text",
        "long_text",
        "integer",
        "decimal",
        "boolean",
        "date",
        "datetime",
        "email",
        "phone",
        "enum",
        "relation",
        "tags",
    }
)


@dataclass(frozen=True)
class PropDefinition:
    type: str
    label: str
    group: str | None = None
    default: Any = None
    options: tuple[str, ...] = ()
    field_types: tuple[str, ...] = ()
    minimum: float | int | None = None
    maximum: float | int | None = None


@dataclass(frozen=True)
class ComponentDefinition:
    type: str
    label: str
    container: bool
    props: dict[str, PropDefinition] = field(default_factory=dict)


@dataclass(frozen=True)
class ComponentCatalog:
    version: int
    components: dict[str, ComponentDefinition]

    def get(self, component_type: str) -> ComponentDefinition | None:
        return self.components.get(component_type)

    def to_dict(self) -> dict[str, Any]:
        return {
            "catalog_version": self.version,
            "components": [
                {
                    "type": c.type,
                    "label": c.label,
                    "container": c.container,
                    "props": {
                        name: {
                            "type": p.type,
                            "label": p.label,
                            **({"group": p.group} if p.group is not None else {}),
                            **({"default": p.default} if p.default is not None else {}),
                            **({"options": list(p.options)} if p.options else {}),
                            **({"field_types": list(p.field_types)} if p.field_types else {}),
                            **({"min": p.minimum} if p.minimum is not None else {}),
                            **({"max": p.maximum} if p.maximum is not None else {}),
                        }
                        for name, p in c.props.items()
                    },
                }
                for c in self.components.values()
            ],
        }


def parse_catalog(raw: dict[str, Any]) -> ComponentCatalog:
    """Zamienia surowy JSON katalogu na obiekty, sprawdzając jego poprawność."""
    components: dict[str, ComponentDefinition] = {}
    for item in raw["components"]:
        ctype = item["type"]
        if ctype in components:
            raise ValueError(f"Komponent {ctype!r} występuje w katalogu dwa razy.")
        props: dict[str, PropDefinition] = {}
        for name, prop in item.get("props", {}).items():
            if prop["type"] not in PROP_TYPES:
                raise ValueError(f"{ctype}.{name}: nieznany typ właściwości {prop['type']!r}.")
            group = prop.get("group")
            if group is not None and (not isinstance(group, str) or not group.strip()):
                raise ValueError(f"{ctype}.{name}: grupa właściwości musi być niepustym tekstem.")
            options = tuple(prop.get("options", ()))
            if prop["type"] == "enum" and not options:
                raise ValueError(f"{ctype}.{name}: właściwość enum wymaga listy options.")
            raw_field_types = prop.get("field_types")
            field_types: tuple[str, ...] = ()
            if raw_field_types is not None:
                if prop["type"] != "field":
                    raise ValueError(
                        f"{ctype}.{name}: field_types dotyczy tylko właściwości field."
                    )
                if not isinstance(raw_field_types, list) or not raw_field_types:
                    raise ValueError(f"{ctype}.{name}: field_types zawiera nieprawidłowe typy pól.")
                if any(
                    not isinstance(field_type, str) or field_type not in FIELD_TYPES
                    for field_type in raw_field_types
                ):
                    raise ValueError(f"{ctype}.{name}: field_types zawiera nieprawidłowe typy pól.")
                field_types = tuple(raw_field_types)
                if len(set(field_types)) != len(field_types):
                    raise ValueError(f"{ctype}.{name}: field_types zawiera nieprawidłowe typy pól.")
            minimum = prop.get("min")
            maximum = prop.get("max")
            if (minimum is not None or maximum is not None) and prop["type"] != "number":
                raise ValueError(f"{ctype}.{name}: zakres min/max dotyczy tylko liczb.")
            for bound in (minimum, maximum):
                if bound is not None and (
                    isinstance(bound, bool)
                    or not isinstance(bound, int | float)
                    or not math.isfinite(bound)
                ):
                    raise ValueError(f"{ctype}.{name}: zakres min/max musi być skończoną liczbą.")
            if minimum is not None and maximum is not None and minimum > maximum:
                raise ValueError(f"{ctype}.{name}: min nie może być większe od max.")
            props[name] = PropDefinition(
                type=prop["type"],
                label=prop["label"],
                group=group,
                default=prop.get("default"),
                options=options,
                field_types=field_types,
                minimum=minimum,
                maximum=maximum,
            )
        components[ctype] = ComponentDefinition(
            type=ctype, label=item["label"], container=bool(item["container"]), props=props
        )
    return ComponentCatalog(version=int(raw["catalog_version"]), components=components)


@lru_cache(maxsize=1)
def load_catalog(path: Path = CATALOG_PATH) -> ComponentCatalog:
    return parse_catalog(json.loads(path.read_text(encoding="utf-8")))
