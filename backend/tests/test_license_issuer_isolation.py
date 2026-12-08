"""The license issuer and any private key material must never reach Studio or Runtime images."""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKIPPED_DIRECTORIES = {
    ".git",
    ".codex",
    ".codex-test-env",
    ".venv",
    "node_modules",
    "__pycache__",
    "dist",
    ".pytest_cache",
    ".ruff_cache",
}
TEXT_SUFFIXES = {
    ".py", ".md", ".json", ".yml", ".yaml", ".toml", ".txt", ".env", ".pem", ".key",
    ".cfg", ".ini", ".ts", ".tsx", ".js", ".sh", ".ps1",
}  # fmt: skip
PRIVATE_KEY_BLOCK = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")


def repository_files() -> Iterator[Path]:
    for directory, names, files in os.walk(ROOT):
        names[:] = [name for name in names if name not in SKIPPED_DIRECTORIES]
        for file in files:
            yield Path(directory) / file


def dockerfiles() -> list[Path]:
    return [
        path
        for path in repository_files()
        if path.name == "Dockerfile" or path.name.startswith("Dockerfile.")
    ]


def test_backend_never_imports_the_issuer():
    offenders = [
        path
        for path in (ROOT / "backend").rglob("*.py")
        if "tests" not in path.relative_to(ROOT / "backend").parts
        and "license_issuer" in path.read_text(encoding="utf-8", errors="ignore")
    ]
    assert offenders == []


def test_docker_context_excludes_issuer_and_key_files():
    entries = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    for required in ("tools/license_issuer", "**/*.key.json", "**/*.bsbackup"):
        assert required in entries


def test_dockerfiles_do_not_copy_the_issuer():
    copy_from_tools = re.compile(r"^\s*(COPY|ADD)\b[^\n]*\btools\b", re.IGNORECASE | re.MULTILINE)
    offenders = [
        path
        for path in dockerfiles()
        if copy_from_tools.search(path.read_text(encoding="utf-8", errors="ignore"))
    ]
    assert offenders == []


def test_repository_contains_no_private_key_blocks():
    offenders = [
        path.relative_to(ROOT).as_posix()
        for path in repository_files()
        if path.suffix.lower() in TEXT_SUFFIXES
        and path.stat().st_size < 2_000_000
        and PRIVATE_KEY_BLOCK.search(path.read_text(encoding="utf-8", errors="ignore"))
    ]
    assert offenders == []


def test_repository_contains_no_issuer_key_or_backup_files():
    offenders = [
        path.relative_to(ROOT).as_posix()
        for path in repository_files()
        if path.name.endswith((".key.json", ".bsbackup")) or path.name == "registry.json"
    ]
    assert offenders == []
