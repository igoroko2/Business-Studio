"""Świeża instalacja Studio: uprawnienia katalogu danych i trwały projekt Buildera."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any

import pytest
import yaml

REPOSITORY = Path(__file__).resolve().parents[2]
STUDIO_IMAGE = os.environ.get("BUSINESS_STUDIO_STUDIO_IMAGE", "business-studio-studio:ci")
STUDIO_PLATFORM = os.environ.get("BUSINESS_STUDIO_STUDIO_PLATFORM")
STUDIO_UID_GID = "10001:10001"
PROJECT_BLUEPRINT = REPOSITORY / "blueprint" / "examples" / "mini-crm.json"
BASE_URL = "http://127.0.0.1:8770"


def _request(path: str, *, payload: dict[str, Any] | None = None) -> tuple[int, Any]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(
        f"{BASE_URL}{path}",
        data=data,
        headers={"Content-Type": "application/json"} if data is not None else {},
        method="POST" if data is not None else "GET",
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        return response.status, json.load(response)


def _wait_for_studio() -> None:
    deadline = time.monotonic() + 90
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        try:
            status, body = _request("/healthz")
            if status == 200 and body == {"status": "ok"}:
                return
        except (OSError, urllib.error.URLError, json.JSONDecodeError) as error:
            last_error = error
        time.sleep(1)
    pytest.fail(f"Studio nie osiągnęło /healthz w 90 s: {last_error}")


def test_studio_compose_mounts_data_root_for_the_container_user() -> None:
    compose_path = REPOSITORY / "deploy" / "studio" / "compose.yaml"
    compose = yaml.safe_load(compose_path.read_text(encoding="utf-8"))
    service = compose["services"]["studio"]

    assert service["user"] == STUDIO_UID_GID
    assert service["read_only"] is True
    assert service["cap_drop"] == ["ALL"]
    assert service["security_opt"] == ["no-new-privileges:true"]
    assert service["tmpfs"] == ["/tmp:rw,noexec,nosuid,nodev,size=64m"]
    assert "mem_limit" not in service  # SEC-06: no limits without measurements
    assert "/var/lib/business-studio:/var/lib/business-studio" in service["volumes"]
    assert service["environment"]["BUSINESS_STUDIO_DATA_ROOT"] == "/var/lib/business-studio"
    assert service["environment"]["BUSINESS_STUDIO_PREVIEW_ROOT"] == (
        "/var/lib/business-studio/previews"
    )


@pytest.mark.skipif(
    os.name == "nt",
    reason="Test ustawień POSIX katalogu danych wykonuje Linux CI.",
)
def test_prepare_data_root_repairs_existing_directories_without_chowning_files(tmp_path) -> None:
    if shutil.which("bash") is None or shutil.which("stat") is None:
        pytest.fail("Test wymaga Bash i stat.")
    data_root = tmp_path / "existing-data"
    previews = data_root / "previews"
    previews.mkdir(parents=True)
    data_file = data_root / "projects.sqlite3"
    data_file.write_bytes(b"synthetic existing data")
    os.chmod(data_root, 0o700)
    os.chmod(previews, 0o755)
    os.chmod(data_file, 0o640)
    original_file_owner = f"{data_file.stat().st_uid}:{data_file.stat().st_gid}"

    command = [
        "bash",
        str(REPOSITORY / "deploy" / "studio" / "prepare-data-root.sh"),
        str(data_root),
    ]
    if os.geteuid() != 0:
        if shutil.which("sudo") is None:
            pytest.fail("Test wymaga roota albo sudo do ustawienia UID kontenera.")
        command.insert(0, "sudo")
    try:
        subprocess.run(command, check=True, capture_output=True, text=True, timeout=30)
        subprocess.run(command, check=True, capture_output=True, text=True, timeout=30)
        for directory in (data_root, previews):
            stat_command = ["stat", "-c", "%u:%g:%a", str(directory)]
            if os.geteuid() != 0:
                stat_command.insert(0, "sudo")
            metadata = subprocess.run(
                stat_command,
                check=True,
                capture_output=True,
                text=True,
                timeout=10,
            )
            assert metadata.stdout.strip() == "10001:10001:750"

        file_stat_command = ["stat", "-c", "%u:%g:%a", str(data_file)]
        content_command = ["cat", str(data_file)]
        if os.geteuid() != 0:
            file_stat_command.insert(0, "sudo")
            content_command.insert(0, "sudo")
        file_stat = subprocess.run(
            file_stat_command,
            check=True,
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert file_stat.stdout.strip() == f"{original_file_owner}:640"
        content = subprocess.run(
            content_command,
            check=True,
            capture_output=True,
            timeout=10,
        )
        assert content.stdout == b"synthetic existing data"
    finally:
        # Restore only the two directory inodes changed by the helper.
        owner = f"{os.getuid()}:{os.getgid()}"
        restore = ["chown", owner, str(data_root), str(previews)]
        if os.geteuid() != 0:
            restore.insert(0, "sudo")
        subprocess.run(restore, check=True, capture_output=True, text=True, timeout=30)


@pytest.mark.skipif(
    os.name == "nt",
    reason="Test zabezpieczeń ścieżek POSIX wykonuje Linux CI.",
)
def test_prepare_data_root_rejects_unsafe_paths_without_touching_targets(tmp_path) -> None:
    if shutil.which("bash") is None:
        pytest.fail("Test wymaga Bash.")
    helper = REPOSITORY / "deploy" / "studio" / "prepare-data-root.sh"
    real_root = tmp_path / "real-data"
    real_root.mkdir()
    root_link = tmp_path / "root-link"
    root_link.symlink_to(real_root, target_is_directory=True)
    previews_link_root = tmp_path / "previews-link-data"
    previews_link_root.mkdir()
    previews_target = tmp_path / "previews-target"
    previews_target.mkdir()
    (previews_link_root / "previews").symlink_to(previews_target, target_is_directory=True)
    forbidden_absolute = f"/opt/business-studio-test-{uuid.uuid4().hex}"
    forbidden_relative = f"business-studio-test-{uuid.uuid4().hex}"

    rejected_paths = (
        str(root_link),
        str(previews_link_root),
        forbidden_absolute,
        forbidden_relative,
    )
    for rejected_path in rejected_paths:
        result = subprocess.run(
            ["bash", str(helper), rejected_path],
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert result.returncode != 0, rejected_path

    assert not (real_root / "previews").exists()
    assert not (previews_link_root / "previews" / "new-file").exists()
    assert not Path(forbidden_absolute).exists()


@pytest.mark.skipif(
    os.name == "nt" or os.environ.get("BUSINESS_STUDIO_STUDIO_DOCKER_SMOKE") != "1",
    reason="Test kontenera Studio wykonuje CI Linux (BUSINESS_STUDIO_STUDIO_DOCKER_SMOKE=1).",
)
def test_fresh_studio_data_root_can_create_and_reopen_project() -> None:
    if shutil.which("docker") is None:
        pytest.fail("BUSINESS_STUDIO_STUDIO_DOCKER_SMOKE=1 wymaga Dockera.")
    if shutil.which("bash") is None:
        pytest.fail("Test wymaga Bash do uruchomienia helpera instalacyjnego.")

    container_name = f"business-studio-install-{uuid.uuid4().hex[:12]}"
    temporary_directory = tempfile.TemporaryDirectory(prefix="business-studio-install-")
    os.chmod(temporary_directory.name, 0o755)
    data_root = Path(temporary_directory.name) / "data"
    container_started = False
    try:
        prepare = [
            "bash",
            str(REPOSITORY / "deploy" / "studio" / "prepare-data-root.sh"),
            str(data_root),
        ]
        if os.geteuid() != 0:
            prepare.insert(0, "sudo")
        subprocess.run(prepare, check=True, capture_output=True, text=True, timeout=30)

        for directory in (data_root, data_root / "previews"):
            stat_command = ["stat", "-c", "%u:%g:%a", str(directory)]
            if os.geteuid() != 0:
                stat_command.insert(0, "sudo")
            metadata = subprocess.run(
                stat_command,
                check=True,
                capture_output=True,
                text=True,
                timeout=10,
            )
            assert metadata.stdout.strip() == "10001:10001:750"

        run_command = ["docker", "run", "--detach", "--name", container_name]
        if STUDIO_PLATFORM:
            if STUDIO_PLATFORM not in {"linux/amd64", "linux/arm64"}:
                pytest.fail(f"Nieobsługiwana platforma Studio Docker: {STUDIO_PLATFORM}")
            run_command.extend(["--platform", STUDIO_PLATFORM])
        # Run with the same least-privilege options as deploy/studio/compose.yaml.
        compose_service = yaml.safe_load(
            (REPOSITORY / "deploy" / "studio" / "compose.yaml").read_text(encoding="utf-8")
        )["services"]["studio"]
        if compose_service.get("read_only"):
            run_command.append("--read-only")
        for mount in compose_service.get("tmpfs", []):
            run_command.extend(["--tmpfs", mount])
        for capability in compose_service.get("cap_drop", []):
            run_command.extend(["--cap-drop", capability])
        for option in compose_service.get("security_opt", []):
            run_command.extend(["--security-opt", option])
        run_command.extend(
            [
                "--network",
                "host",
                "--user",
                STUDIO_UID_GID,
                "--volume",
                f"{data_root}:/var/lib/business-studio",
                "--env",
                "BUSINESS_STUDIO_PREVIEW_KEY=" + "a" * 64,
                "--env",
                "BUSINESS_STUDIO_PREVIEW_PUBLIC_URL=https://localhost:8445",
                "--env",
                "BUSINESS_STUDIO_PREVIEW_BIND_HOST=127.0.0.1",
                "--env",
                "BUSINESS_STUDIO_PREVIEW_PORT=8790",
                "--env",
                "BUSINESS_STUDIO_PREVIEW_ROOT=/var/lib/business-studio/previews",
                "--env",
                "BUSINESS_STUDIO_DATA_ROOT=/var/lib/business-studio",
                STUDIO_IMAGE,
            ]
        )
        subprocess.run(
            run_command,
            check=True,
            capture_output=True,
            text=True,
            timeout=60,
        )
        container_started = True
        _wait_for_studio()
        status, initial = _request("/api/projects")
        assert status == 200
        assert initial == {"projects": []}

        blueprint = json.loads(PROJECT_BLUEPRINT.read_text(encoding="utf-8"))
        status, created = _request("/api/projects", payload={"blueprint": blueprint})
        assert status == 201
        project_id = created["project"]["id"]

        status, projects = _request("/api/projects")
        assert status == 200
        assert any(row["id"] == project_id for row in projects["projects"])
        status, reopened = _request(f"/api/projects/{project_id}")
        assert status == 200
        assert reopened["blueprint"]["meta"]["name"] == blueprint["meta"]["name"]
        host_config = json.loads(
            subprocess.run(
                ["docker", "inspect", container_name],
                check=True,
                capture_output=True,
                text=True,
                timeout=30,
            ).stdout
        )[0]["HostConfig"]
        assert host_config["ReadonlyRootfs"] is True
        assert host_config["CapDrop"] == ["ALL"]
        assert "no-new-privileges:true" in host_config["SecurityOpt"]

        subprocess.run(
            ["docker", "restart", "--time", "3", container_name],
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
        )
        _wait_for_studio()
        status, projects_after_restart = _request("/api/projects")
        assert status == 200
        assert any(row["id"] == project_id for row in projects_after_restart["projects"])
        status, reopened_after_restart = _request(f"/api/projects/{project_id}")
        assert status == 200
        assert reopened_after_restart["blueprint"] == reopened["blueprint"]
    finally:
        remove_result = subprocess.run(
            ["docker", "rm", "--force", container_name],
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
        if container_started and remove_result.returncode != 0:
            raise RuntimeError(
                "Nie udało się zatrzymać testowego kontenera; "
                "katalog danych pozostawiono bez zmian."
            )
        if data_root.exists():
            owner = f"{os.getuid()}:{os.getgid()}"
            restore_owner = ["chown", "-R", owner, temporary_directory.name]
            if os.geteuid() != 0:
                restore_owner.insert(0, "sudo")
            subprocess.run(
                restore_owner,
                check=True,
                capture_output=True,
                text=True,
                timeout=30,
            )
        temporary_directory.cleanup()
