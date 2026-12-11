"""Etap 12 DR: odtworzenie całego BUSINESS_STUDIO_DATA_ROOT i dalsza obsługa wdrożeń.

Ćwiczenie odtwarza stan wdrożeń z zaszyfrowanej kopii ``tools/data_root_backup``
zgodnie z procedurą z ``deploy/README.md`` (odtworzenie do nowego katalogu, podmiana
katalogu danych, ponowne uruchomienie Studio) i sprawdza, że nowy DeploymentManager
widzi aplikację, aktywne wdrożenie i może wykonać rollback. Dane są syntetyczne,
polecenia Docker są zastąpione rejestratorem, a ``age`` jest prawdziwe.
"""

from __future__ import annotations

import os
import shutil
import subprocess

import pytest
from tools.data_root_backup.archive import create_backup, restore_backup

from studio.deployments import DeploymentManager
from tests.test_deployments import deployment_manager, make_app, signed_license  # noqa: F401


@pytest.fixture
def outside(tmp_path_factory):
    """Katalog poza katalogiem danych (fixture wdrożeń używa ``tmp_path`` jako DATA_ROOT)."""
    return tmp_path_factory.mktemp("dr-outside")


@pytest.fixture
def age_key(outside):
    if shutil.which("age") is None or shutil.which("age-keygen") is None:
        if os.environ.get("CI"):
            pytest.fail("CI must install age/age-keygen; the DR drill may not be skipped.")
        pytest.skip("Install age and age-keygen to run the DR drill.")
    identity = outside / "data-root.agekey"
    subprocess.run(["age-keygen", "-o", str(identity)], check=True, capture_output=True)
    identity.chmod(0o600)
    recipient = subprocess.run(
        ["age-keygen", "-y", str(identity)], check=True, capture_output=True, text=True
    ).stdout.strip()
    return identity, recipient


class _Backups:
    def create(self, deployment, *_args):
        return {"file": "verified.age", "sha256": "test"}

    def restore(self, manifest, directory, target):
        pass


def _deploy_two_versions(manager, document, private_key, payload):
    app_id, created = make_app(manager, document)
    payload["installation_id"] = created["installation_id"]
    payload["app_id"] = app_id
    manager.backups = _Backups()
    manager.deploy(app_id, 1, signed_license(private_key, payload))
    updated = dict(document)
    updated["meta"] = {**document["meta"], "description": "Druga wersja"}
    manager.create_version(app_id, updated, "Druga wersja")
    manager.publish(app_id, 2)
    manager.deploy(app_id, 2, signed_license(private_key, payload))
    return app_id


def _files(root):
    """Pliki instalacji z treścią (bez plików pomocniczych SQLite -wal/-shm)."""
    return {
        str(path): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file() and not path.name.endswith(("-wal", "-shm"))
    }


def _restarted(manager, root, commands):
    def command_runner(args, *, cwd, timeout):
        commands.append((args, cwd, timeout))

    restored = DeploymentManager(
        root,
        manager.access_key,
        manager.license_trust_store,
        command_runner=command_runner,
        health_check=lambda _url, timeout=90: True,
        integration_registry=manager.integration_registry,
    )
    restored.backups = _Backups()
    return restored


def test_documented_restore_and_swap_keeps_deployments_operable(
    outside, age_key, deployment_manager  # noqa: F811
):
    identity, recipient = age_key
    manager, document, private_key, payload, _commands = deployment_manager
    app_id = _deploy_two_versions(manager, document, private_key, payload)
    before = manager.status(app_id)
    root = manager.root

    created = create_backup(root, outside / "copies", recipient)
    staging = outside / "restored"
    restore_backup(outside / "copies" / created["file"], identity, staging)
    # Utrata serwera: stary katalog znika, odtworzony trafia w jego miejsce.
    shutil.rmtree(root)
    staging.rename(root)

    commands: list = []
    restored = _restarted(manager, root, commands)
    after = restored.status(app_id)
    assert after["active_deployment"]["version"] == 2
    assert after["deployments"] == before["deployments"]
    assert sorted(v["version"] for v in after["versions"]) == [1, 2]

    rolled_back = restored.rollback_deployment(app_id, 1)
    assert rolled_back["version"] == 1
    assert restored.store.active_deployment(app_id)["version"] == 1
    compose_files = [arg for args, *_ in commands for arg in args if str(arg).endswith(".yml")]
    assert compose_files
    assert all(str(path).startswith(str(root) + "/") for path in compose_files)


def test_restore_to_another_path_is_refused_without_touching_the_old_installation(
    outside, age_key, deployment_manager  # noqa: F811
):
    identity, recipient = age_key
    manager, document, private_key, payload, _commands = deployment_manager
    app_id = _deploy_two_versions(manager, document, private_key, payload)
    old_root = manager.root
    old_files = _files(old_root)

    created = create_backup(old_root, outside / "copies", recipient)
    new_root = outside / "new-data-root"
    restore_backup(outside / "copies" / created["file"], identity, new_root)

    # Bez blokady rollback na nowym katalogu zapisywał i uruchamiał Compose starej instalacji.
    commands: list = []
    with pytest.raises(ValueError, match="pierwotną ścieżką"):
        _restarted(manager, new_root, commands)
    assert commands == []
    assert _files(old_root) == old_files
    assert manager.status(app_id)["active_deployment"]["version"] == 2
