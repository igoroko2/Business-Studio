from fastapi import FastAPI
from fastapi.testclient import TestClient

from studio.runtime_ui import RuntimeUIFiles


def test_runtime_ui_uses_app_shell_for_page_routes_but_not_missing_assets(tmp_path):
    (tmp_path / "index.html").write_text(
        "<!doctype html><main>runtime app</main>", encoding="utf-8"
    )
    assets = tmp_path / "assets"
    assets.mkdir()
    (assets / "app.js").write_text("console.log('runtime')", encoding="utf-8")
    app = FastAPI()
    app.mount("/", RuntimeUIFiles(directory=tmp_path, html=True), name="runtime-ui")

    with TestClient(app) as client:
        route_response = client.get("/customers/orders")
        asset_response = client.get("/assets/app.js")
        missing_asset_response = client.get("/assets/missing.js")

    assert route_response.status_code == 200
    assert "runtime app" in route_response.text
    assert asset_response.status_code == 200
    assert "console.log" in asset_response.text
    assert missing_asset_response.status_code == 404
