"""Studio app for the headless E2E suite only.

It is the regular ``studio.app.create_app()`` with one extra, synthetic module manifest
from ``e2e/fixtures/modules`` added to the bundled catalog, so module configuration can
be tested without changing a production manifest. Never used outside ``e2e/``.
"""

from __future__ import annotations

from pathlib import Path

from core.module_registry import ModuleRegistry
from studio.app import VERSION, create_app

BUNDLED = Path(__file__).resolve().parents[2] / "backend" / "studio" / "module_manifests"
FIXTURES = Path(__file__).resolve().parent / "modules"

registry = ModuleRegistry(
    manifests=[
        *ModuleRegistry(root=BUNDLED, runtime_version=VERSION).list(),
        *ModuleRegistry(root=FIXTURES, runtime_version=VERSION).list(),
    ],
    runtime_version=VERSION,
)
app = create_app(module_registry=registry)
