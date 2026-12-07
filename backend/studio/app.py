"""Studio API — backend Buildera.

Etap 2: katalog komponentów, JSON Schema formatu i walidacja Blueprintu.
Projekty, wersje, publikacja i wdrożenia dochodzą w kolejnych etapach.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import Body, FastAPI

from core.blueprint import FORMAT_VERSION, blueprint_json_schema
from core.components import load_catalog
from core.loader import load_document
from core.validation import is_publishable
from runtime.api import RuntimeConfig, create_runtime_router, prepare_runtime

VERSION = "0.2.0"


def create_app(runtime: RuntimeConfig | None = None) -> FastAPI:
    """Fabryka aplikacji FastAPI (wzorzec create_app ze Smart Home Registry)."""
    app = FastAPI(title="Business Studio", version=VERSION)

    if runtime is not None:
        app.include_router(create_runtime_router(runtime))
        if runtime.migrate_on_startup:

            @app.on_event("startup")
            def _prepare_runtime() -> None:
                prepare_runtime(runtime)

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/info")
    def info() -> dict[str, object]:
        return {
            "name": "Business Studio",
            "version": VERSION,
            "blueprint_format_version": FORMAT_VERSION,
        }

    @app.get("/api/components")
    def components() -> dict[str, Any]:
        """Katalog komponentów — Builder buduje z niego paletę i panel właściwości."""
        return load_catalog().to_dict()

    @app.get("/api/blueprint/schema")
    def schema() -> dict[str, Any]:
        return blueprint_json_schema()

    @app.post("/api/blueprint/validate")
    def validate_blueprint(document: Annotated[dict[str, Any], Body()]) -> dict[str, Any]:
        """Sprawdza Blueprint. Zawsze 200 — wynik jest w treści, nie w kodzie odpowiedzi."""
        result = load_document(document)
        return {
            "valid": result.blueprint is not None,
            "publishable": result.blueprint is not None and is_publishable(result.problems),
            "problems": [
                {"severity": p.severity, "where": p.where, "message": p.message}
                for p in result.problems
            ],
        }

    return app


app = create_app()
