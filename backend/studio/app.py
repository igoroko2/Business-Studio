"""Studio API — backend Buildera.

Etap 2: katalog komponentów, JSON Schema formatu i walidacja Blueprintu.
Projekty, wersje, publikacja i wdrożenia dochodzą w kolejnych etapach.
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from typing import Annotated, Any

from fastapi import Body, FastAPI

from core.blueprint import FORMAT_VERSION, blueprint_json_schema
from core.components import load_catalog
from core.loader import load_document
from core.validation import is_publishable
from runtime.api import RuntimeConfig, create_runtime_router, prepare_runtime
from runtime.workflows import WorkflowExecutor

VERSION = "0.2.0"
logger = logging.getLogger(__name__)


def create_app(runtime: RuntimeConfig | None = None) -> FastAPI:
    """Fabryka aplikacji FastAPI (wzorzec create_app ze Smart Home Registry)."""

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if runtime is not None and runtime.migrate_on_startup:
            prepare_runtime(runtime)

        scheduler = None
        if runtime is not None and any(
            workflow.trigger.event == "scheduled" for workflow in runtime.blueprint.workflows
        ):
            executor = WorkflowExecutor(runtime.blueprint, runtime.engine, runtime.integrations)
            scheduler = asyncio.create_task(_workflow_scheduler_loop(executor))
            app.state.workflow_scheduler = scheduler
        try:
            yield
        finally:
            if scheduler is not None:
                scheduler.cancel()
                try:
                    await scheduler
                except asyncio.CancelledError:
                    pass

    app = FastAPI(title="Business Studio", version=VERSION, lifespan=lifespan)

    if runtime is not None:
        app.include_router(create_runtime_router(runtime))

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


async def _workflow_scheduler_loop(executor: WorkflowExecutor) -> None:
    """Poll durable schedule rows without blocking the ASGI event loop."""
    while True:
        try:
            await asyncio.to_thread(executor.run_due_schedules)
        except Exception:
            logger.exception("Błąd workera harmonogramu workflow.")
        await asyncio.sleep(10)


app = create_app()
