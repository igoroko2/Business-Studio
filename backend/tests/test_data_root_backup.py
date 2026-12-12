"""Kopia BUSINESS_STUDIO_DATA_ROOT (tools/data_root_backup): szyfrowanie, weryfikacja, odtworzenie.

Dane są syntetyczne. Test używa prawdziwego ``age`` ze świeżym kluczem; w CI brak ``age``
kończy test błędem zamiast pominięcia.
"""

from __future__ import annotations

import hashlib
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
    write_archive,
)

from studio.deployments import ReleaseStore

SECRET = "syntetyczny-sekret-integracji-7f3a9c"
WEBHOOK_SECRET = "syntetyczny-sekret-webhooka-41d2e8"


@pytest.mark.parametrize("value", ["10001:10001", "0:0"])
def test_cli_parse_owner_accepts_bounded_uid_gid(value):
    assert cli._parse_owner(value) == tuple(int(item) for item in value.split(":"))


@pytest.mark.parametrize("value", ["", "10001", "10001:abc", "-1:0", "2147483648:0"])
def test_cli_parse_owner_rejects_malformed_or_out_of_range_uid_gid(value):
    with pytest.raises(cli.argparse.ArgumentTypeError):
        cli._parse_owner(value)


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


def test_write_archive_aborts_when_regular_file_changes_during_snapshot(tmp_path, monkeypatch):
    from tools.data_root_backup import archive as archive_module

    root = tmp_path / "data-root"
    root.mkdir()
    source = root / "settings.json"
    source.write_text('{"state":"before"}', encoding="utf-8")
    add_source_file = archive_module._add_source_file

    def mutate_after_copy(archive, name, path, expected):
        digest = add_source_file(archive, name, path, expected)
        if name == "settings.json":
            source.write_text('{"state":"changed-during-backup"}', encoding="utf-8")
        return digest

    monkeypatch.setattr(archive_module, "_add_source_file", mutate_after_copy)
    with pytest.raises(BackupError, match="zmienił się podczas tworzenia kopii"):
        write_archive(root, io.BytesIO())


def test_write_archive_aborts_when_sqlite_wal_changes_during_snapshot(tmp_path, monkeypatch):
    from tools.data_root_backup import archive as archive_module

    root = tmp_path / "data-root"
    root.mkdir()
    database = root / "state.sqlite3"
    writer = sqlite3.connect(database)
    writer.execute("PRAGMA journal_mode=WAL")
    writer.execute("PRAGMA wal_autocheckpoint=0")
    writer.execute("CREATE TABLE state (value TEXT NOT NULL)")
    writer.execute("INSERT INTO state VALUES ('before')")
    writer.commit()
    assert Path(f"{database}-wal").is_file()
    add_bytes = archive_module._add_bytes

    def commit_after_snapshot(archive, name, data, mode):
        add_bytes(archive, name, data, mode)
        if name == "state.sqlite3":
            writer.execute("INSERT INTO state VALUES ('during')")
            writer.commit()

    monkeypatch.setattr(archive_module, "_add_bytes", commit_after_snapshot)
    try:
        with pytest.raises(BackupError, match="zmienił się podczas tworzenia kopii"):
            write_archive(root, io.BytesIO())
    finally:
        writer.close()


def test_write_archive_allows_read_only_sqlite_snapshot_with_wal(tmp_path):
    root = tmp_path / "data-root"
    root.mkdir()
    database = root / "state.sqlite3"
    writer = sqlite3.connect(database)
    writer.execute("PRAGMA journal_mode=WAL")
    writer.execute("PRAGMA wal_autocheckpoint=0")
    writer.execute("CREATE TABLE state (value TEXT NOT NULL)")
    writer.execute("INSERT INTO state VALUES ('stable')")
    writer.commit()
    try:
        members = write_archive(root, io.BytesIO())
        assert [(member.path, member.sqlite) for member in members] == [("state.sqlite3", True)]
    finally:
        writer.close()


def test_write_archive_allows_checkpointed_release_store_wal(tmp_path, data_root):
    root, writer = data_root
    database = root / "deployment-registry.sqlite3"
    writer.close()
    assert not Path(f"{database}-wal").exists()
    try:
        members = write_archive(root, io.BytesIO())
        assert any(
            member.path == "deployment-registry.sqlite3" and member.sqlite for member in members
        )
    finally:
        writer.close()


def test_create_backup_removes_partial_output_when_source_changes(
    tmp_path, age_key, data_root, monkeypatch
):
    from tools.data_root_backup import archive as archive_module

    _identity, recipient = age_key
    root, writer = data_root
    output = tmp_path / "copies"
    add_source_file = archive_module._add_source_file
    source = root / "apps" / "crm" / "license-store.json"

    def mutate_after_copy(archive, name, path, expected):
        digest = add_source_file(archive, name, path, expected)
        if name == "apps/crm/license-store.json":
            source.write_text('{"state":"changed-during-backup"}', encoding="utf-8")
        return digest

    monkeypatch.setattr(archive_module, "_add_source_file", mutate_after_copy)
    try:
        with pytest.raises(BackupError, match="zmienił się podczas tworzenia kopii"):
            create_backup(root, output, recipient)
        assert not list(output.glob("*.tar.gz.age"))
        assert not list(output.glob("*.manifest.json"))
        assert not list(output.glob(".*.partial"))
    finally:
        writer.close()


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
    if os.name != "nt":
        for relative in ("", "apps", "apps/crm", "apps/crm/runtime-secrets"):
            source = root / relative
            restored_path = target / relative
            source_stat = source.stat()
            restored_stat = restored_path.stat()
            assert (restored_stat.st_uid, restored_stat.st_gid) == (
                source_stat.st_uid,
                source_stat.st_gid,
            )
            assert restored_stat.st_mode & 0o777 == source_stat.st_mode & 0o777
        for relative in restored:
            source_stat = (root / relative).stat()
            restored_stat = (target / relative).stat()
            assert (restored_stat.st_uid, restored_stat.st_gid) == (
                source_stat.st_uid,
                source_stat.st_gid,
            )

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


@pytest.mark.parametrize(
    "name",
    ["../escape.txt", "/etc/passwd", "apps/../../x", r"apps\..\outside", "C:/outside.txt"],
)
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


def _archive_with_manifest(manifest_data: dict, entries: dict[str, bytes]) -> io.BytesIO:
    buffer = io.BytesIO()
    metadata = {item["path"]: item for item in manifest_data["files"]}
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for name, data in entries.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = metadata[name]["mode"] if metadata[name]["mode"] is not None else 0o600
            archive.addfile(info, io.BytesIO(data))
        payload = json.dumps(manifest_data).encode()
        manifest_info = tarfile.TarInfo("MANIFEST.json")
        manifest_info.size = len(payload)
        manifest_info.mode = 0o600
        archive.addfile(manifest_info, io.BytesIO(payload))
    buffer.seek(0)
    return buffer


def _v2_manifest(data: bytes, *, mode: int | None = 0o640, uid=0, gid=0) -> dict:
    return {
        "format": "business-studio-data-root-backup",
        "format_version": 2,
        "created_at": "2026-12-12T00:00:00+00:00",
        "root": {"mode": 0o700, "uid": uid, "gid": gid},
        "directories": [{"path": "nested", "mode": 0o750, "uid": uid, "gid": gid}],
        "files": [
            {
                "path": "nested/value.txt",
                "mode": mode,
                "uid": uid,
                "gid": gid,
                "sha256": hashlib.sha256(data).hexdigest(),
                "size": len(data),
                "sqlite": False,
            }
        ],
    }


def test_restore_accepts_only_explicit_owner_allowlist_and_keeps_empty_target(
    tmp_path, age_key, data_root
):
    if os.name == "nt":
        pytest.skip("Windows nie odtwarza metadanych POSIX.")
    identity, recipient = age_key
    root, writer = data_root
    writer.close()
    summary = create_backup(root, tmp_path / "copies", recipient)
    target = tmp_path / "existing-empty"
    target.mkdir(mode=0o750)
    original_mode = target.stat().st_mode & 0o777
    with pytest.raises(BackupError, match="allowliście"):
        restore_backup(
            tmp_path / "copies" / summary["file"],
            identity,
            target,
            allowed_owners=set(),
        )
    assert target.is_dir()
    assert list(target.iterdir()) == []
    assert target.stat().st_mode & 0o777 == original_mode

    owner = (os.geteuid(), os.getegid())
    restore_backup(
        tmp_path / "copies" / summary["file"],
        identity,
        target,
        allowed_owners={owner},
    )
    assert (target / "deployment-registry.sqlite3").is_file()


@pytest.mark.parametrize("mode,uid,gid", [(0o4755, 0, 0), (0o640, -1, 0), (0o640, 0, True)])
def test_archive_rejects_unsafe_file_metadata(mode, uid, gid):
    from tools.data_root_backup.archive import _manifest_entries

    data = b"payload"
    item = {
        "path": "nested/value.txt",
        "mode": mode,
        "uid": uid,
        "gid": gid,
        "sha256": hashlib.sha256(data).hexdigest(),
        "size": len(data),
        "sqlite": False,
    }
    manifest = {
        "format": "business-studio-data-root-backup",
        "format_version": 2,
        "root": {"mode": 0o700, "uid": 0, "gid": 0},
        "directories": [{"path": "nested", "mode": 0o750, "uid": 0, "gid": 0}],
        "files": [item],
    }
    with pytest.raises(BackupError):
        _manifest_entries(manifest)


def test_archive_rejects_manifest_directory_traversal():
    data = b"payload"
    manifest = {
        "format": "business-studio-data-root-backup",
        "format_version": 2,
        "root": {"mode": 0o700, "uid": 0, "gid": 0},
        "directories": [{"path": "../outside", "mode": 0o700, "uid": 0, "gid": 0}],
        "files": [
            {
                "path": "nested/value.txt",
                "mode": 0o640,
                "uid": 0,
                "gid": 0,
                "sha256": hashlib.sha256(data).hexdigest(),
                "size": len(data),
                "sqlite": False,
            }
        ],
    }
    with pytest.raises(BackupError, match="Niebezpieczna"):
        read_archive(_archive_with_manifest(manifest, {"nested/value.txt": data}))


def test_format_v1_backup_remains_readable_and_restorable(tmp_path):
    data = b"legacy"
    manifest = {
        "format": "business-studio-data-root-backup",
        "format_version": 1,
        "files": [
            {
                "path": "legacy.txt",
                "mode": 0o640,
                "sha256": hashlib.sha256(data).hexdigest(),
                "size": len(data),
                "sqlite": False,
            }
        ],
    }
    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode="w:gz") as tar:
        info = tarfile.TarInfo("legacy.txt")
        info.size = len(data)
        info.mode = 0o640
        tar.addfile(info, io.BytesIO(data))
        encoded = json.dumps(manifest).encode()
        info = tarfile.TarInfo("MANIFEST.json")
        info.size = len(encoded)
        info.mode = 0o600
        tar.addfile(info, io.BytesIO(encoded))
    archive.seek(0)
    restored_manifest, files = read_archive(archive)
    target = tmp_path / "legacy-restore"
    from tools.data_root_backup.archive import extract

    extract(files, target, manifest=restored_manifest)
    assert (target / "legacy.txt").read_bytes() == data
    if os.name != "nt":
        assert (target / "legacy.txt").stat().st_mode & 0o777 == 0o640


@pytest.mark.skipif(os.name == "nt", reason="Windows nie odtwarza metadanych POSIX")
def test_extract_enforces_owner_allowlist_before_creating_target(tmp_path):
    from tools.data_root_backup.archive import extract

    target = tmp_path / "restore-target"
    data = b"synthetic metadata"
    manifest = _v2_manifest(data, uid=12345, gid=23456)

    with pytest.raises(BackupError, match="allowliście"):
        extract(
            {"nested/value.txt": (data, 0o640)},
            target,
            manifest=manifest,
            allowed_owners=set(),
        )

    assert not target.exists()


def test_extract_restores_into_existing_empty_directory_without_age(tmp_path):
    from tools.data_root_backup.archive import extract

    target = tmp_path / "existing-empty"
    target.mkdir()
    extract({"value.txt": (b"restored", 0o640)}, target)

    assert (target / "value.txt").read_bytes() == b"restored"


@pytest.mark.skipif(os.name != "nt", reason="Windows nie pozwala os.replace zastąpić katalogu.")
def test_extract_restores_original_empty_directory_if_windows_publish_fails(tmp_path, monkeypatch):
    from tools.data_root_backup import archive as backup_archive

    target = tmp_path / "existing-empty"
    target.mkdir()
    original_rename = backup_archive.os.rename

    def fail_staging_publish(source, destination):
        if Path(source).name.startswith(f".{target.name}.restore-"):
            raise PermissionError("testowa odmowa publikacji")
        original_rename(source, destination)

    monkeypatch.setattr(backup_archive.os, "rename", fail_staging_publish)
    with pytest.raises(PermissionError, match="testowa odmowa"):
        backup_archive.extract({"value.txt": (b"restored", 0o640)}, target)

    assert target.is_dir()
    assert list(target.iterdir()) == []
    assert list(tmp_path.glob(f".{target.name}.empty-*")) == []
    assert list(tmp_path.glob(f".{target.name}.restore-*")) == []


def test_write_and_read_v2_archive_records_file_and_directory_metadata(tmp_path):
    root = tmp_path / "data-root"
    nested = root / "nested"
    nested.mkdir(parents=True, mode=0o750)
    source = nested / "value.txt"
    source.write_text("synthetic", encoding="utf-8")
    if os.name != "nt":
        root.chmod(0o700)
        nested.chmod(0o750)
        source.chmod(0o640)

    encoded = io.BytesIO()
    write_archive(root, encoded)
    encoded.seek(0)
    manifest, files = read_archive(encoded)

    assert manifest["format_version"] == 2
    assert files["nested/value.txt"][0] == b"synthetic"
    if os.name != "nt":
        assert manifest["root"] == {
            "mode": 0o700,
            "uid": os.geteuid(),
            "gid": os.getegid(),
        }
        assert manifest["directories"] == [
            {"path": "nested", "mode": 0o750, "uid": os.geteuid(), "gid": os.getegid()}
        ]
        assert manifest["files"][0]["mode"] == 0o640
        assert (manifest["files"][0]["uid"], manifest["files"][0]["gid"]) == (
            os.geteuid(),
            os.getegid(),
        )
    else:
        assert manifest["root"] == {"mode": None, "uid": None, "gid": None}
        assert manifest["directories"] == [
            {"path": "nested", "mode": None, "uid": None, "gid": None}
        ]
        assert manifest["files"][0]["mode"] is None
        assert manifest["files"][0]["uid"] is None
        assert manifest["files"][0]["gid"] is None


@pytest.mark.skipif(os.name == "nt", reason="Windows nie odtwarza metadanych POSIX")
def test_restore_owner_allowlist_rejects_unexpected_pair():
    from tools.data_root_backup.archive import _validate_restore_owners

    manifest = _v2_manifest(b"payload", uid=12345, gid=23456)
    with pytest.raises(BackupError, match="allowliście"):
        _validate_restore_owners(manifest, set())


@pytest.mark.skipif(os.name == "nt", reason="Windows nie ma POSIX-owych uprawnień plików")
def test_v2_archive_and_restore_preserve_allowed_file_and_directory_metadata(tmp_path):
    from tools.data_root_backup.archive import _validate_restore_owners, extract

    data = b"synthetic metadata"
    manifest = _v2_manifest(data, uid=os.geteuid(), gid=os.getegid())
    _validate_restore_owners(manifest, {(os.geteuid(), os.getegid())})
    files = {"nested/value.txt": (data, 0o640)}
    target = tmp_path / "restored"
    extract(files, target, manifest=manifest)

    restored_file = (target / "nested" / "value.txt").stat()
    restored_directory = (target / "nested").stat()
    restored_root = target.stat()
    assert (restored_file.st_uid, restored_file.st_gid) == (os.geteuid(), os.getegid())
    assert restored_file.st_mode & 0o777 == 0o640
    assert restored_directory.st_mode & 0o777 == 0o750
    assert restored_root.st_mode & 0o777 == 0o700
    assert (target / "nested" / "value.txt").read_bytes() == data


@pytest.mark.skipif(os.name == "nt", reason="Windows nie odtwarza metadanych POSIX")
def test_restore_syncs_restrictive_directory_modes_before_publishing(tmp_path):
    from tools.data_root_backup.archive import extract

    data = b"restricted directory"
    manifest = _v2_manifest(data, uid=os.geteuid(), gid=os.getegid())
    manifest["directories"][0]["mode"] = 0
    target = tmp_path / "restored"
    extract({"nested/value.txt": (data, 0o640)}, target, manifest=manifest)

    nested = target / "nested"
    assert nested.stat().st_mode & 0o777 == 0
    nested.chmod(0o700)
    assert (nested / "value.txt").read_bytes() == data


@pytest.mark.skipif(os.name == "nt", reason="Windows nie ma POSIX-owych bitów trybu")
def test_write_archive_rejects_special_permission_bits(tmp_path):
    source = tmp_path / "setuid.txt"
    source.write_text("synthetic", encoding="utf-8")
    source.chmod(0o4755)
    with pytest.raises(BackupError, match="specjalnymi bitami"):
        write_archive(tmp_path, io.BytesIO())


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


# --- DR gaps: partial restore, key recovery, circular keys ------------------------------


def test_failed_restore_leaves_no_partial_data_root_and_can_be_retried(
    tmp_path, age_key, data_root, monkeypatch
):
    from tools.data_root_backup import archive as archive_module

    identity, recipient = age_key
    root, writer = data_root
    writer.close()
    summary = create_backup(root, tmp_path / "copies", recipient)
    backup = tmp_path / "copies" / summary["file"]
    target = tmp_path / "restore-area" / "data-root"
    real_open = os.open
    written: list[str] = []

    def disk_full_on_third_file(path, flags, *args, **kwargs):
        if flags & os.O_CREAT and flags & os.O_EXCL and "restore-" in str(path):
            written.append(str(path))
            if len(written) == 3:
                raise OSError(28, "No space left on device")
        return real_open(path, flags, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(archive_module.os, "open", disk_full_on_third_file)
        with pytest.raises(OSError, match="No space"):
            restore_backup(backup, identity, target)

    # Neither a half-written target nor the staging directory remains.
    assert not target.exists()
    assert list((tmp_path / "restore-area").iterdir()) == []

    restore_backup(backup, identity, target)
    assert (target / "apps" / "crm" / "webhook-secrets.json").is_file()


def test_restore_into_existing_empty_directory_is_atomic(tmp_path, age_key, data_root):
    identity, recipient = age_key
    root, writer = data_root
    writer.close()
    summary = create_backup(root, tmp_path / "copies", recipient)
    target = tmp_path / "empty-target"
    target.mkdir()
    restore_backup(tmp_path / "copies" / summary["file"], identity, target)
    assert (target / "deployment-registry.sqlite3").is_file()
    assert [p.name for p in tmp_path.iterdir() if ".restore-" in p.name] == []


def test_manifest_names_required_key_and_wrong_key_is_explained(tmp_path, age_key, data_root):
    identity, recipient = age_key
    root, writer = data_root
    writer.close()
    summary = create_backup(root, tmp_path / "copies", recipient)
    assert summary["recipient"] == recipient
    assert summary["age_identities_in_backup"] == []
    other = tmp_path / "keys" / "other.agekey"
    subprocess.run(["age-keygen", "-o", str(other)], check=True, capture_output=True)
    other.chmod(0o600)
    with pytest.raises(BackupError, match=f"wymaga klucza prywatnego dla {recipient}"):
        verify_backup(tmp_path / "copies" / summary["file"], other)


def test_check_key_is_a_key_recovery_drill(tmp_path, age_key, capsys):
    from tools.data_root_backup.archive import check_key

    identity, recipient = age_key
    assert check_key(identity, recipient) == {"recipients": [recipient], "matches": True}
    with pytest.raises(BackupError, match="nie odpowiada"):
        check_key(identity, "age1qqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqq")
    damaged = tmp_path / "damaged.agekey"
    damaged.write_text("AGE-SECRET-KEY-1NOTAREALKEYBUTLOOKSSECRET\n")
    damaged.chmod(0o600)
    with pytest.raises(BackupError) as caught:
        check_key(damaged)
    assert "NOTAREALKEY" not in str(caught.value)

    assert cli.main(["check-key", "--identity", str(identity), "--recipient", recipient]) == 0
    assert json.loads(capsys.readouterr().out)["matches"] is True


def test_backup_refuses_when_its_only_key_is_inside_the_data_root(tmp_path, age_key, data_root):
    identity, recipient = age_key
    root, writer = data_root
    writer.close()
    shutil.copy2(identity, root / "keys-copy.agekey")
    with pytest.raises(BackupError, match="leży w kopiowanym katalogu danych"):
        create_backup(root, tmp_path / "copies", recipient)
    assert not (tmp_path / "copies").exists() or not list((tmp_path / "copies").iterdir())


def test_other_age_keys_in_data_root_are_listed_and_restored(tmp_path, age_key, data_root):
    identity, recipient = age_key
    root, writer = data_root
    writer.close()
    postgres_key = root / "keys" / "postgres-backups.agekey"
    postgres_key.parent.mkdir(mode=0o700)
    subprocess.run(["age-keygen", "-o", str(postgres_key)], check=True, capture_output=True)
    postgres_key.chmod(0o600)

    summary = create_backup(root, tmp_path / "copies", recipient)
    assert summary["age_identities_in_backup"] == ["keys/postgres-backups.agekey"]
    target = tmp_path / "restored"
    restore_backup(tmp_path / "copies" / summary["file"], identity, target)
    restored_key = target / "keys" / "postgres-backups.agekey"
    assert restored_key.read_bytes() == postgres_key.read_bytes()
    assert oct(restored_key.stat().st_mode & 0o777) == "0o600"


def test_restore_syncs_every_nested_directory_before_publishing(
    tmp_path, age_key, data_root, monkeypatch
):
    import tools.data_root_backup.archive as archive_module

    identity, recipient = age_key
    root, writer = data_root
    writer.close()
    summary = create_backup(root, tmp_path / "copies", recipient)
    target = tmp_path / "restored"
    synced: list[Path] = []
    real_fsync_directory = archive_module._fsync_directory
    real_rename = archive_module.os.rename
    synced_before_rename: list[Path] = []

    def record_fsync(path):
        synced.append(Path(path))
        real_fsync_directory(path)

    def record_rename(source, destination):
        synced_before_rename.extend(synced)
        real_rename(source, destination)

    monkeypatch.setattr(archive_module, "_fsync_directory", record_fsync)
    monkeypatch.setattr(archive_module.os, "rename", record_rename)
    restore_backup(tmp_path / "copies" / summary["file"], identity, target)

    staging = synced_before_rename[-1]
    assert ".restore-" in staging.name
    relative = [path.relative_to(staging) for path in synced_before_rename]
    expected = {path.relative_to(target) for path in [target, *target.rglob("*")] if path.is_dir()}
    assert Path("apps/crm") in expected
    assert set(relative) == expected
    # Children are synced before their parents.
    depths = [len(path.parts) for path in relative]
    assert depths == sorted(depths, reverse=True)


@pytest.mark.skipif(
    not Path("/proc/self/fd").is_dir(), reason="needs /proc to map descriptors to files"
)
def test_restore_sets_file_mode_before_final_fsync_and_publish(
    tmp_path, age_key, data_root, monkeypatch
):
    import stat

    import tools.data_root_backup.archive as archive_module

    identity, recipient = age_key
    root, writer = data_root
    writer.close()
    summary = create_backup(root, tmp_path / "copies", recipient)
    target = tmp_path / "restored"

    events: list[tuple[str, str]] = []
    mode_at_fsync: dict[str, int] = {}
    real_fsync = archive_module.os.fsync
    real_rename = archive_module.os.rename

    def record_fsync(fd):
        info = os.fstat(fd)
        if stat.S_ISREG(info.st_mode):
            name = Path(os.readlink(f"/proc/self/fd/{fd}")).name
            mode_at_fsync[name] = stat.S_IMODE(info.st_mode)
            events.append(("fsync", name))
        real_fsync(fd)

    def record_rename(source, destination):
        events.append(("publish", Path(destination).name))
        real_rename(source, destination)

    monkeypatch.setattr(archive_module.os, "fsync", record_fsync)
    monkeypatch.setattr(archive_module.os, "rename", record_rename)
    restore_backup(tmp_path / "copies" / summary["file"], identity, target)

    publish_at = events.index(("publish", target.name))
    assert events.index(("fsync", "deployment-1.json")) < publish_at
    assert events.index(("fsync", "webhook-secrets.json")) < publish_at
    # The mode is final when the file is synced: no chmod after the last fsync.
    assert mode_at_fsync["deployment-1.json"] == 0o640
    assert mode_at_fsync["webhook-secrets.json"] == 0o600
    secret = target / "apps" / "crm" / "runtime-secrets" / "deployment-1.json"
    assert stat.S_IMODE(secret.stat().st_mode) == 0o640
    webhook = target / "apps" / "crm" / "webhook-secrets.json"
    assert stat.S_IMODE(webhook.stat().st_mode) == 0o600


def test_backup_fails_closed_without_age_keygen_when_data_root_holds_a_key(
    tmp_path, age_key, data_root, monkeypatch
):
    import tools.data_root_backup.archive as archive_module

    identity, recipient = age_key
    root, writer = data_root
    writer.close()
    shutil.copy2(identity, root / "keys-copy.agekey")
    real_which = shutil.which
    monkeypatch.setattr(
        archive_module.shutil,
        "which",
        lambda name, *a, **k: None if name == "age-keygen" else real_which(name, *a, **k),
    )
    with pytest.raises(BackupError, match="brakuje polecenia age-keygen"):
        create_backup(root, tmp_path / "copies", recipient)
    assert not (tmp_path / "copies").exists() or not list((tmp_path / "copies").iterdir())

    # Without a key-like file in the data root, age alone is enough.
    (root / "keys-copy.agekey").unlink()
    summary = create_backup(root, tmp_path / "copies", recipient)
    assert summary["age_identities_in_backup"] == []


def test_restore_syncs_newly_created_parent_chain_bottom_up(
    tmp_path, age_key, data_root, monkeypatch
):
    import tools.data_root_backup.archive as archive_module

    identity, recipient = age_key
    root, writer = data_root
    writer.close()
    summary = create_backup(root, tmp_path / "copies", recipient)
    existing = tmp_path / "restore-area"
    existing.mkdir()
    target = existing / "new-a" / "new-b" / "data"
    events: list[tuple[str, Path]] = []
    real_fsync_directory = archive_module._fsync_directory
    real_rename = archive_module.os.rename

    def record_fsync(path):
        events.append(("fsync", Path(path)))
        real_fsync_directory(path)

    def record_rename(source, destination):
        events.append(("rename", Path(destination)))
        real_rename(source, destination)

    monkeypatch.setattr(archive_module, "_fsync_directory", record_fsync)
    monkeypatch.setattr(archive_module.os, "rename", record_rename)
    restore_backup(tmp_path / "copies" / summary["file"], identity, target)

    after = events[events.index(("rename", target)) + 1 :]
    assert after == [
        ("fsync", existing / "new-a" / "new-b"),  # holds target
        ("fsync", existing / "new-a"),  # holds new-b
        ("fsync", existing),  # first existing ancestor, holds new-a
    ]


def test_fsync_failure_after_publish_keeps_target_and_says_so(
    tmp_path, age_key, data_root, monkeypatch
):
    import tools.data_root_backup.archive as archive_module
    from tools.data_root_backup.archive import RestorePublishedNotDurable

    identity, recipient = age_key
    root, writer = data_root
    writer.close()
    summary = create_backup(root, tmp_path / "copies", recipient)
    target = tmp_path / "restored"
    real_fsync_directory = archive_module._fsync_directory

    def fail_on_parent(path):
        if Path(path) == tmp_path:
            raise OSError(5, "Input/output error")
        real_fsync_directory(path)

    monkeypatch.setattr(archive_module, "_fsync_directory", fail_on_parent)
    with pytest.raises(RestorePublishedNotDurable) as raised:
        restore_backup(tmp_path / "copies" / summary["file"], identity, target)

    message = str(raised.value)
    assert "zostały odtworzone" in message and "Nie usuwaj" in message
    # The published tree is complete and was not cleaned up.
    assert (target / "deployment-registry.sqlite3").is_file()
    assert (target / "apps" / "crm" / "webhook-secrets.json").is_file()
    assert [p.name for p in tmp_path.iterdir() if ".restore-" in p.name] == []
