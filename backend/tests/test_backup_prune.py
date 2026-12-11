"""Retention of encrypted deployment backups (BackupManager.prune).

Restore and listing already refuse manifests whose ``file`` points outside the
backup directory. Retention deleted ``directory / manifest["file"]`` without that
check, so a corrupted or crafted manifest could delete e.g. the release registry.
Data is synthetic.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from studio.deployments import BackupManager


def _write_backup(directory, name, *, file, age_days):
    created = (datetime.now(UTC) - timedelta(days=age_days)).isoformat()
    manifest = directory / f"{name}.json"
    manifest.write_text(json.dumps({"file": file, "created_at": created, "sha256": "x"}))
    return manifest


def test_prune_removes_only_expired_backups_inside_directory(tmp_path):
    backups = tmp_path / "app" / "backups"
    backups.mkdir(parents=True)
    old_archive = backups / "old.dump.age"
    old_archive.write_bytes(b"old")
    old_manifest = _write_backup(backups, "old", file=old_archive.name, age_days=120)
    fresh_archive = backups / "fresh.dump.age"
    fresh_archive.write_bytes(b"fresh")
    fresh_manifest = _write_backup(backups, "fresh", file=fresh_archive.name, age_days=1)

    BackupManager(None, None, retention_days=90).prune(backups)

    assert not old_archive.exists()
    assert not old_manifest.exists()
    assert fresh_archive.exists()
    assert fresh_manifest.exists()


def test_prune_never_deletes_files_outside_backup_directory(tmp_path):
    app_root = tmp_path / "app"
    backups = app_root / "backups"
    backups.mkdir(parents=True)
    registry = tmp_path / "release-registry.sqlite3"
    registry.write_bytes(b"registry")
    sibling = app_root / "runtime-token-registry.json"
    sibling.write_text("{}")
    traversal = _write_backup(
        backups, "traversal", file="../../release-registry.sqlite3", age_days=400
    )
    absolute = _write_backup(backups, "absolute", file=str(sibling), age_days=400)

    BackupManager(None, None, retention_days=90).prune(backups)

    assert registry.read_bytes() == b"registry"
    assert sibling.read_text() == "{}"
    # The suspicious manifests stay for the operator to inspect.
    assert traversal.exists()
    assert absolute.exists()
