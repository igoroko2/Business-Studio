"""SEC-06: ograniczenia kontenerów w generowanym Compose wdrożenia.

Test jednostkowy sprawdza treść Compose. Test dymny (``BUSINESS_STUDIO_DOCKER_SMOKE=1``,
uruchamiany w CI w zadaniu ``runtime-image``) wykonuje prawdziwe wdrożenie przez Docker
Compose na danych syntetycznych i sprawdza, że utwardzony Runtime startuje, zapisuje stan
licencji i odpowiada przez API, a ograniczenia są faktycznie nałożone na kontenery.

Dodatkowy test ``test_builder_crm_template_publishes_and_runs_in_real_runtime`` przechodzi
od utworzenia projektu przez API szablonów do opublikowanego wydania oraz rzeczywistego
wdrożenia CRM w kontenerze. Oba testy Docker uruchamia CI z ``BUSINESS_STUDIO_DOCKER_SMOKE=1``.
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import urllib.request
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from core.module_registry import ModuleRegistry
from runtime.licensing import (
    FORMAT_VERSION,
    PRODUCT_ID,
    SCOPE_RUNTIME,
    TrustedKey,
    TrustStore,
    signing_input,
)
from studio.app import create_app
from studio.deployments import (
    DB_CAPABILITIES,
    DB_PIDS_LIMIT,
    RUNTIME_MEMORY_LIMIT,
    RUNTIME_PIDS_LIMIT,
    DeploymentManager,
)
from studio.projects import ProjectStore

REPOSITORY = Path(__file__).resolve().parents[2]
EXAMPLE = REPOSITORY / "blueprint" / "examples" / "mini-crm.json"
KEY = "management-key-that-is-at-least-32-characters"
KEY_ID = "bs-smoke-a"


def _license(private_key, app_id: str, installation_id: str) -> dict:
    now = datetime.now(UTC)
    payload = {
        "format_version": FORMAT_VERSION,
        "product": PRODUCT_ID,
        "key_id": KEY_ID,
        "license_id": "license-smoke",
        "customer_id": "customer-smoke",
        "app_id": app_id,
        "installation_id": installation_id,
        "issued_at": (now - timedelta(days=1)).isoformat(),
        "activated_at": (now - timedelta(days=1)).isoformat(),
        "expires_at": (now + timedelta(days=30)).isoformat(),
        "scope": SCOPE_RUNTIME,
        "modules": [],
    }
    signature = private_key.sign(signing_input(payload))
    return {"payload": payload, "signature": base64.b64encode(signature).decode("ascii")}


def _manager(tmp_path: Path, **kwargs) -> tuple[DeploymentManager, Ed25519PrivateKey]:
    private_key = Ed25519PrivateKey.generate()
    trust = TrustStore([TrustedKey(KEY_ID, private_key.public_key().public_bytes_raw(), "active")])
    manager = DeploymentManager(tmp_path / "data", KEY, trust, **kwargs)
    return manager, private_key


def _deploy(manager: DeploymentManager, private_key) -> dict:
    document = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    created = manager.create_app(document, "Smoke")
    app_id = created["app_id"]
    manager.publish(app_id, 1)
    installation_id = manager.store.get_app(app_id)["installation_id"]
    return manager.deploy(app_id, 1, _license(private_key, app_id, installation_id))


@pytest.mark.skipif(os.name == "nt", reason="Compose wdrożenia jest generowany dla Linuksa.")
def test_generated_compose_hardens_runtime_and_database(tmp_path):
    commands: list[list[str]] = []

    def record(args, *, cwd, timeout):
        commands.append(args)

    manager, private_key = _manager(
        tmp_path, command_runner=record, health_check=lambda _url, timeout=90: True
    )
    if os.getegid() == 0:
        pytest.skip("Wdrożenie wymaga grupy sekretów innej niż root.")
    deployment = _deploy(manager, private_key)
    yaml = pytest.importorskip("yaml")
    compose = yaml.safe_load(Path(deployment["compose_path"]).read_text(encoding="utf-8"))

    runtime = compose["services"]["runtime"]
    assert runtime["read_only"] is True
    assert runtime["tmpfs"] == ["/tmp:rw,noexec,nosuid,nodev,size=64m"]
    assert runtime["cap_drop"] == ["ALL"]
    assert runtime["security_opt"] == ["no-new-privileges:true"]
    assert runtime["mem_limit"] == RUNTIME_MEMORY_LIMIT
    assert runtime["pids_limit"] == RUNTIME_PIDS_LIMIT
    assert runtime["logging"]["options"] == {"max-size": "10m", "max-file": "5"}
    # Zapis stanu nadal idzie wyłącznie na wolumin /state.
    assert "license-state:/state" in runtime["volumes"]

    db = compose["services"]["db"]
    assert db["security_opt"] == ["no-new-privileges:true"]
    assert db["pids_limit"] == DB_PIDS_LIMIT
    assert db["read_only"] is True
    assert db["tmpfs"] == [
        "/tmp:rw,noexec,nosuid,nodev,size=64m",
        "/var/run/postgresql:rw,noexec,nosuid,nodev,size=8m",
    ]
    assert db["cap_drop"] == ["ALL"]
    assert db["cap_add"] == list(DB_CAPABILITIES)
    # Bez pomiarów na docelowym sprzęcie PostgreSQL nie dostaje limitu pamięci.
    assert "mem_limit" not in db
    assert db["logging"]["driver"] == "json-file"


def _docker(*args: str) -> str:
    return subprocess.run(
        ["docker", *args], check=True, capture_output=True, text=True, timeout=120
    ).stdout


@pytest.mark.skipif(
    os.environ.get("BUSINESS_STUDIO_DOCKER_SMOKE") != "1",
    reason="Prawdziwe wdrożenie w Dockerze uruchamia CI (BUSINESS_STUDIO_DOCKER_SMOKE=1).",
)
def test_hardened_deployment_starts_and_serves_in_docker(tmp_path):
    if shutil.which("docker") is None:
        pytest.fail("BUSINESS_STUDIO_DOCKER_SMOKE=1 wymaga Dockera.")
    manager, private_key = _manager(tmp_path, repository_root=REPOSITORY)
    deployment = None
    try:
        deployment = _deploy(manager, private_key)
        assert deployment["status"] == "active"
        assert deployment["health"] == "healthy"

        project = deployment["project_name"]
        containers = {
            service: _docker(
                "ps",
                "-q",
                "--filter",
                f"label=com.docker.compose.project={project}",
                "--filter",
                f"label=com.docker.compose.service={service}",
            ).strip()
            for service in ("runtime", "db")
        }
        runtime_host = json.loads(_docker("inspect", containers["runtime"]))[0]["HostConfig"]
        assert runtime_host["ReadonlyRootfs"] is True
        assert runtime_host["CapDrop"] == ["ALL"]
        assert "no-new-privileges:true" in runtime_host["SecurityOpt"]
        assert runtime_host["Memory"] == 768 * 1024 * 1024
        assert runtime_host["PidsLimit"] == RUNTIME_PIDS_LIMIT
        db_host = json.loads(_docker("inspect", containers["db"]))[0]["HostConfig"]
        assert "no-new-privileges:true" in db_host["SecurityOpt"]
        assert db_host["ReadonlyRootfs"] is True
        assert db_host["CapDrop"] == ["ALL"]
        assert sorted(item.removeprefix("CAP_") for item in db_host["CapAdd"]) == sorted(
            DB_CAPABILITIES
        )

        # Runtime z systemem plików tylko do odczytu zapisał stan licencji na woluminie
        # i obsługuje uwierzytelnione żądanie API z odczytem z PostgreSQL.
        token = next(iter(deployment["login_urls"].values())).split("#runtime_token=", 1)[1]
        entity = json.loads(EXAMPLE.read_text(encoding="utf-8"))["entities"][0]["name"]
        request = urllib.request.Request(
            f"{deployment['url']}/api/runtime/{entity}",
            headers={"Authorization": f"Bearer {token}"},
        )
        with urllib.request.urlopen(request, timeout=10) as response:
            assert response.status == 200
            assert isinstance(json.load(response), list)
        state = _docker("exec", containers["runtime"], "ls", "/state")
        assert "license-store.json" in state
        write_attempt = subprocess.run(
            ["docker", "exec", containers["runtime"], "touch", "/app/should-fail"],
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert write_attempt.returncode != 0
        db_write_attempt = subprocess.run(
            ["docker", "exec", containers["db"], "touch", "/usr/should-fail"],
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert db_write_attempt.returncode != 0

        # Kopia (pg_dump), próba odtworzenia (createdb + pg_restore) i restart bazy na
        # istniejącym woluminie działają z odebranymi capabilities.
        dump = subprocess.run(
            ["docker", "exec", containers["db"], "pg_dump", "-Fc", "-U", "studio",
             "business_studio"],
            capture_output=True,
            timeout=120,
            check=True,
        ).stdout
        assert dump.startswith(b"PGDMP")
        _docker("exec", containers["db"], "createdb", "-U", "studio", "restore_check")
        subprocess.run(
            ["docker", "exec", "-i", containers["db"], "pg_restore", "--exit-on-error",
             "--no-owner", "--no-acl", "-U", "studio", "-d", "restore_check"],
            input=dump,
            capture_output=True,
            timeout=120,
            check=True,
        )
        _docker("restart", "--time", "10", containers["db"])
        deadline = datetime.now(UTC) + timedelta(seconds=60)
        while True:
            ready = subprocess.run(
                ["docker", "exec", containers["db"], "pg_isready", "-U", "studio",
                 "-d", "business_studio"],
                capture_output=True,
                timeout=30,
            )
            if ready.returncode == 0:
                break
            assert datetime.now(UTC) < deadline, "PostgreSQL nie wstał po restarcie."
            subprocess.run(["sleep", "1"], check=True)
    finally:
        if deployment is not None:
            subprocess.run(
                [
                    "docker",
                    "compose",
                    "--env-file",
                    deployment["env_path"],
                    "-p",
                    deployment["project_name"],
                    "-f",
                    deployment["compose_path"],
                    "down",
                    "-v",
                ],
                cwd=REPOSITORY,
                capture_output=True,
                timeout=300,
            )
            subprocess.run(
                ["docker", "volume", "rm", "-f", f"business-studio-{deployment['app_id']}-license"],
                capture_output=True,
                timeout=60,
            )

@pytest.mark.skipif(os.name == "nt", reason="Compose wdrożenia jest generowany dla Linuksa.")
@pytest.mark.skipif(
    os.environ.get("BUSINESS_STUDIO_DOCKER_SMOKE") != "1",
    reason="Prawdziwe wdrożenie CRM z szablonu uruchamia CI (BUSINESS_STUDIO_DOCKER_SMOKE=1).",
)
def test_builder_crm_template_publishes_and_runs_in_real_runtime(tmp_path):
    """E2E from the Builder template API through an actual Runtime/PostgreSQL Compose."""
    if shutil.which("docker") is None:
        pytest.fail("BUSINESS_STUDIO_DOCKER_SMOKE=1 wymaga Dockera.")
    if os.getegid() == 0:
        pytest.skip("Wdrożenie wymaga grupy sekretów innej niż root.")

    manager, private_key = _manager(
        tmp_path, repository_root=REPOSITORY
    )
    project_store = ProjectStore(tmp_path / "studio-projects.sqlite3")
    deployment = None
    app_id = None
    try:
        # Use the same Builder API endpoint as the browser E2E, so this test starts from
        # the project Blueprint saved by the versioned CRM template catalog.
        with TestClient(
            create_app(
                project_store=project_store,
                deployment_manager=manager,
                serve_builder_ui=False,
            )
        ) as client:
            response = client.post(
                "/api/projects/from-template",
                json={
                    "template_id": "crm-services",
                    "template_version": "1.0.0",
                    "project_name": "CRM Docker E2E — dane syntetyczne",
                },
            )
            assert response.status_code == 201, response.text
            created_project = response.json()

        project_id = created_project["project"]["id"]
        blueprint = created_project["blueprint"]
        assert created_project["template"] == {
            "id": "crm-services",
            "version": "1.0.0",
        }
        administrator = blueprint["roles"][0]
        assert administrator["name"] == "admin"
        assert administrator["label"] == "Administrator"
        assert administrator["admin"] is True
        assert administrator.get("pages") is None
        assert blueprint["modules"][0]["id"] == "business.crm"
        assert blueprint["modules"][0]["version"] == "1.0.0"
        assert {entity["name"] for entity in blueprint["entities"]} == {
            "crm_company",
            "crm_contact",
            "crm_activity",
            "crm_opportunity",
        }
        assert all("records" not in entity for entity in blueprint["entities"])

        release_app = manager.create_app(
            blueprint,
            "Wdrożenie z szablonu CRM — test syntetyczny",
            source_project_id=project_id,
        )
        app_id = release_app["app_id"]
        assert manager.store.get_app(app_id)["source_project_id"] == project_id
        published = manager.publish(app_id, release_app["version"])
        assert published["status"] == "published"
        release = manager.store.get_version(app_id, release_app["version"])
        assert release is not None
        assert release["status"] == "published"
        assert release["blueprint"] == blueprint

        installation_id = release_app["installation_id"]
        deployment = manager.deploy(
            app_id,
            release_app["version"],
            _license(private_key, app_id, installation_id),
        )
        assert deployment["status"] == "active"
        assert deployment["health"] == "healthy"
        assert deployment["version"] == release_app["version"]

        runtime_container = _docker(
            "ps",
            "-q",
            "--filter",
            f"label=com.docker.compose.project={deployment['project_name']}",
            "--filter",
            "label=com.docker.compose.service=runtime",
        ).strip()
        database_container = _docker(
            "ps",
            "-q",
            "--filter",
            f"label=com.docker.compose.project={deployment['project_name']}",
            "--filter",
            "label=com.docker.compose.service=db",
        ).strip()
        assert runtime_container
        assert database_container
        runtime_state = json.loads(_docker("inspect", runtime_container))[0]["State"]
        assert runtime_state["Status"] == "running"

        # Prove this is a working authenticated CRM Runtime, not just a container or
        # registry entry. All data is synthetic and the new entity starts empty.
        login_url = deployment["login_urls"]["admin"]
        token = login_url.split("#runtime_token=", 1)[1]
        request = urllib.request.Request(
            f"{deployment['url']}/api/runtime/crm_company",
            headers={"Authorization": f"Bearer {token}"},
        )
        with urllib.request.urlopen(request, timeout=10) as result:
            assert result.status == 200
            assert json.load(result) == []
    finally:
        if deployment is not None:
            subprocess.run(
                [
                    "docker",
                    "compose",
                    "--env-file",
                    deployment["env_path"],
                    "-p",
                    deployment["project_name"],
                    "-f",
                    deployment["compose_path"],
                    "down",
                    "-v",
                ],
                cwd=REPOSITORY,
                capture_output=True,
                timeout=300,
            )
        if app_id is not None:
            subprocess.run(
                [
                    "docker",
                    "volume",
                    "rm",
                    "-f",
                    f"business-studio-{app_id}-license",
                ],
                capture_output=True,
                timeout=60,
            )

