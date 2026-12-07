"""Studio API — backend Buildera.

Na etapie 1 wystawia tylko stan zdrowia usługi i wersję formatu Blueprintu.
Projekty, wersje, publikacja i wdrożenia dochodzą w kolejnych etapach.
"""

from __future__ import annotations

from fastapi import FastAPI

from core.blueprint import FORMAT_VERSION


def create_app() -> FastAPI:
    """Fabryka aplikacji FastAPI (wzorzec create_app ze Smart Home Registry)."""
    app = FastAPI(title="Business Studio", version="0.1.0")

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/info")
    def info() -> dict[str, object]:
        return {
            "name": "Business Studio",
            "version": "0.1.0",
            "blueprint_format_version": FORMAT_VERSION,
        }

    return app


app = create_app()
