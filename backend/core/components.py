"""Katalog komponentów — wspólny dla backendu i frontendu.

Jedno źródło: `blueprint/schema/v1/components.json`. Frontend importuje ten sam
plik, więc lista komponentów w Builderze i walidacja w backendzie nie mogą
się rozjechać.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
CATALOG_PATH = REPO_ROOT / "blueprint" / "schema" / "v1" / "components.json"

# Typy właściwości. "entity", "field" i "field_list" to odwołania do modelu danych
# i są sprawdzane względem encji z Blueprintu.
PROP_TYPES = frozenset({"string", "number", "boolean", "enum", "entity", "field", "field_list"})


@dataclass(frozen=True)
class PropDefinition:
    type: str
    label: str
    default: Any = None
    options: tuple[str, ...] = ()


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
                            **({"default": p.default} if p.default is not None else {}),
                            **({"options": list(p.options)} if p.options else {}),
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
            options = tuple(prop.get("options", ()))
            if prop["type"] == "enum" and not options:
                raise ValueError(f"{ctype}.{name}: właściwość enum wymaga listy options.")
            props[name] = PropDefinition(
                type=prop["type"],
                label=prop["label"],
                default=prop.get("default"),
                options=options,
            )
        components[ctype] = ComponentDefinition(
            type=ctype, label=item["label"], container=bool(item["container"]), props=props
        )
    return ComponentCatalog(version=int(raw["catalog_version"]), components=components)


@lru_cache(maxsize=1)
def load_catalog(path: Path = CATALOG_PATH) -> ComponentCatalog:
    return parse_catalog(json.loads(path.read_text(encoding="utf-8")))
