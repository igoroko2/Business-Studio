"""Kopia BUSINESS_STUDIO_DATA_ROOT (tools/data_root_backup): szyfrowanie, weryfikacja, odtworzenie.

Dane są syntetyczne. Test używa prawdziwego ``age`` ze świeżym kluczem; w CI brak ``age``
kończy test błędem zamiast pominięcia.
"""

from __future__ import annotations

import io
import json
import os
import shutil
import sqlite3
import subprocess
import tarfile
from pathlib import Path

import pytest
from tools.data_root_backup import cli
from tools.data_root_backup.archive import (
    BackupError,
    create_backup,
    read_archive,
    restore_backup,
    verify_backup,
)

from studio.deployments import ReleaseStore

SECRET = "syntetyczny-sekret-integracji-7f3a9c"
WEBHOOK_SECRET = "syntetyczny-sekret-webhooka-41d2e8"


@pytest.fixture
def age_key(tmp_path) -> tuple[Path, str]:
    if shutil.which("age") is None or shutil.which("age-keygen") is None:
        if os.environ.get("CI"):
            pytest.fail("CI must install age/age-keygen; the data root backup may not be skipped.")
        pytest.skip("Install age and age-keygen to run the data root backup test.")
    identity = tmp_path / "keys" / "data-root.agekey"
    identity.parent.mkdir()
    subprocess.run(["age-keygen", "-o", str(identity)], check=True, capture_output=True)
    identity.chmod(0o600)
    recipient = subprocess.run(
        ["age-keygen", "-y", str(identity)], check=True, capture_output=True, text=True
    ).stdout.strip()
    return identity, recipient


@pytest.fixture
def data_root(tmp_path) -> tuple[Path, sqlite3.Connection]:
    root = tmp_path / "data-root"
    root.mkdir(mode=0o700)
    store = ReleaseStore(root / "deployment-registry.sqlite3")
    store.create_app("crm", "Mini CRM", "install-1", "project-1")

    # Zapis, który zostaje w pliku WAL, dopóki połączenie jest otwarte.
    writer = sqlite3.connect(root / "deployment-registry.sqlite3")
    writer.execute("PRAGMA wal_autocheckpoint=0")
    writer.execute(
        "INSERT INTO release_apps (app_id, name, installation_id, created_at) "
        "VALUES ('wal-only', 'Tylko w WAL', 'install-2', '2026-12-10')"
    )
    writer.commit()
    assert (root / "deployment-registry.sqlite3-wal").stat().st_size > 0

    secrets_dir = root / "apps" / "crm" / "runtime-secrets"
    secrets_dir.mkdir(parents=True, mode=0o700)
    secret_file = secrets_dir / "deployment-1.json"
    secret_file.write_text(json.dumps({"token": SECRET}), encoding="utf-8")
    secret_file.chmod(0o640)
    webhook = root / "apps" / "crm" / "webhook-secrets.json"
    webhook.write_text(json.dumps({"hook": WEBHOOK_SECRET}), encoding="utf-8")
    webhook.chmod(0o600)
    (root / "apps" / "crm" / "license-store.json").write_text('{"state": "active"}')

    backups = root / "apps" / "crm" / "backups"
    backups.mkdir(mode=0o700)
    (backups / "crm-20261210.dump.age").write_bytes(b"age-encrypted-postgres-dump")
    return root, writer


def _rows(path: Path) -> list[tuple]:
    connection = sqlite3.connect(path)
    try:
        return connection.execute(
            "SELECT app_id, name FROM release_apps ORDER BY app_id"
        ).fetchall()
    finally:
        connection.close()


def test_round_trip_restores_state_secrets_and_modes(tmp_path, age_key, data_root):
    identity, recipient = age_key
    root, writer = data_root
    output = tmp_path / "copies"

    summary = create_backup(root, output, recipient)
    archive = output / summary["file"]
    manifest = output / summary["file"].replace(".tar.gz.age", ".manifest.json")
    assert archive.is_file() and manifest.is_file()
    assert not list(output.glob(".*.partial"))
    assert oct(archive.stat().st_mode & 0o777) == "0o600"
    assert oct(output.stat().st_mode & 0o777) == "0o700"

    # Zaszyfrowany plik i jawny manifest nie ujawniają sekretów ani nazw plików.
    encrypted = archive.read_bytes()
    assert encrypted.startswith(b"age-encryption.org/v1")
    for secret in (SECRET, WEBHOOK_SECRET, "runtime-secrets"):
        assert secret.encode() not in encrypted
        assert secret not in manifest.read_text(encoding="utf-8")

    verified = verify_backup(archive, identity)
    assert verified["outer_manifest_checked"] is True
    assert verified["sqlite"] == 1

    target = tmp_path / "restored"
    restore_backup(archive, identity, target)
    writer.close()

    restored = sorted(p.relative_to(target).as_posix() for p in target.rglob("*") if p.is_file())
    assert restored == [
        "apps/crm/license-store.json",
        "apps/crm/runtime-secrets/deployment-1.json",
        "apps/crm/webhook-secrets.json",
        "deployment-registry.sqlite3",
    ]
    assert ("wal-only", "Tylko w WAL") in _rows(target / "deployment-registry.sqlite3")
    assert _rows(target / "deployment-registry.sqlite3") == _rows(
        root / "deployment-registry.sqlite3"
    )
    secret_copy = target / "apps" / "crm" / "runtime-secrets" / "deployment-1.json"
    assert json.loads(secret_copy.read_text(encoding="utf-8")) == {"token": SECRET}
    assert oct(secret_copy.stat().st_mode & 0o777) == "0o640"
    webhook_copy = target / "apps" / "crm" / "webhook-secrets.json"
    assert oct(webhook_copy.stat().st_mode & 0o777) == "0o600"
    assert oct(target.stat().st_mode & 0o777) == "0o700"

    # Restored registry opens with the Studio code.
    assert ReleaseStore(target / "deployment-registry.sqlite3").get_app("crm")["name"] == "Mini CRM"


def test_db_backups_can_be_included_explicitly(tmp_path, age_key, data_root):
    identity, recipient = age_key
    root, writer = data_root
    writer.close()
    summary = create_backup(root, tmp_path / "copies", recipient, include_db_backups=True)
    target = tmp_path / "restored"
    restore_backup(tmp_path / "copies" / summary["file"], identity, target)
    copied = target / "apps" / "crm" / "backups" / "crm-20261210.dump.age"
    assert copied.read_bytes() == b"age-encrypted-postgres-dump"


def test_tampered_or_foreign_backup_is_rejected(tmp_path, age_key, data_root):
    identity, recipient = age_key
    root, writer = data_root
    writer.close()
    summary = create_backup(root, tmp_path / "copies", recipient)
    archive = tmp_path / "copies" / summary["file"]

    data = bytearray(archive.read_bytes())
    data[-10] ^= 0xFF
    archive.write_bytes(bytes(data))
    with pytest.raises(BackupError, match="SHA-256"):
        verify_backup(archive, identity)

    # Bez zewnętrznego manifestu uszkodzenie wykrywa age.
    renamed = tmp_path / "copies" / "kopia.age"
    archive.rename(renamed)
    with pytest.raises(BackupError, match="age"):
        verify_backup(renamed, identity)

    other = tmp_path / "keys" / "other.agekey"
    subprocess.run(["age-keygen", "-o", str(other)], check=True, capture_output=True)
    other.chmod(0o600)
    good = create_backup(root, tmp_path / "copies-2", recipient)
    with pytest.raises(BackupError, match="age"):
        verify_backup(tmp_path / "copies-2" / good["file"], other)


def test_restore_never_writes_into_non_empty_directory(tmp_path, age_key, data_root):
    identity, recipient = age_key
    root, writer = data_root
    writer.close()
    summary = create_backup(root, tmp_path / "copies", recipient)
    target = tmp_path / "existing"
    target.mkdir()
    (target / "keep.txt").write_text("nie ruszać")
    with pytest.raises(BackupError, match="pusty"):
        restore_backup(tmp_path / "copies" / summary["file"], identity, target)
    assert [p.name for p in target.iterdir()] == ["keep.txt"]


def test_unsafe_inputs_are_refused(tmp_path, age_key, data_root):
    _identity, recipient = age_key
    root, writer = data_root
    writer.close()

    with pytest.raises(BackupError, match="nie może leżeć"):
        create_backup(root, root / "copies", recipient)
    with pytest.raises(BackupError, match="age1"):
        create_backup(root, tmp_path / "copies", "not-a-recipient")

    (root / "link").symlink_to(tmp_path)
    with pytest.raises(BackupError, match="dowiązania"):
        create_backup(root, tmp_path / "copies", recipient)
    assert not list((tmp_path / "copies").glob("*"))


def _tar_with(members: list[tarfile.TarInfo], payload: bytes = b"x") -> io.BytesIO:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for info in members:
            if info.isfile():
                info.size = len(payload)
                archive.addfile(info, io.BytesIO(payload))
            else:
                archive.addfile(info)
    buffer.seek(0)
    return buffer


@pytest.mark.parametrize("name", ["../escape.txt", "/etc/passwd", "apps/../../x"])
def test_archive_with_path_traversal_is_rejected(name):
    with pytest.raises(BackupError, match="Niebezpieczna"):
        read_archive(_tar_with([tarfile.TarInfo(name)]))


def test_archive_with_symlink_is_rejected():
    link = tarfile.TarInfo("apps/link")
    link.type = tarfile.SYMTYPE
    link.linkname = "/etc"
    with pytest.raises(BackupError, match="inny niż plik"):
        read_archive(_tar_with([link]))


def test_archive_with_unlisted_file_is_rejected():
    manifest = tarfile.TarInfo("MANIFEST.json")
    payload = json.dumps(
        {"format": "business-studio-data-root-backup", "format_version": 1, "files": []}
    ).encode()
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        extra = tarfile.TarInfo("extra.json")
        extra.size = 2
        archive.addfile(extra, io.BytesIO(b"{}"))
        manifest.size = len(payload)
        archive.addfile(manifest, io.BytesIO(payload))
    buffer.seek(0)
    with pytest.raises(BackupError, match="manifestem"):
        read_archive(buffer)


def test_cli_create_verify_restore(tmp_path, age_key, data_root, capsys):
    identity, recipient = age_key
    root, writer = data_root
    writer.close()
    output = tmp_path / "copies"
    assert (
        cli.main(
            ["create", "--data-root", str(root), "--output", str(output), "--recipient", recipient]
        )
        == 0
    )
    created = json.loads(capsys.readouterr().out)
    archive = output / created["file"]
    assert cli.main(["verify", str(archive), "--identity", str(identity)]) == 0
    assert json.loads(capsys.readouterr().out)["files"] == 4
    target = tmp_path / "restored"
    assert (
        cli.main(["restore", str(archive), "--identity", str(identity), "--target", str(target)])
        == 0
    )
    capsys.readouterr()
    assert (
        cli.main(["restore", str(archive), "--identity", str(identity), "--target", str(target)])
        == 1
    )
    assert "pusty" in capsys.readouterr().err
