"""SEC-06: base images used by deployments are pinned by digest.

A floating tag (``postgres:16``, ``python:3.12-slim``) can change content between CI
and the device. Every ``FROM`` in the deployment Dockerfiles, the generated Compose
database image and the ARM64 smoke test must name the same digest-pinned image.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from studio.deployments import POSTGRES_IMAGE

ROOT = Path(__file__).resolve().parents[2]
DIGEST = re.compile(r"^[a-z0-9./-]+:[A-Za-z0-9._-]+@sha256:[0-9a-f]{64}$")
DOCKERFILES = [
    "deploy/Dockerfile.runtime",
    "deploy/studio/Dockerfile",
    "deploy/postgres/Dockerfile",
]


def _from_images(path: Path) -> list[str]:
    images = []
    for line in path.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^\s*FROM\s+(?:--platform=\S+\s+)?(\S+)", line, re.IGNORECASE)
        if match:
            images.append(match.group(1))
    return images


@pytest.mark.parametrize("relative", DOCKERFILES)
def test_dockerfile_base_images_are_pinned_by_digest(relative):
    images = _from_images(ROOT / relative)
    assert images, relative
    for image in images:
        assert DIGEST.match(image), f"{relative}: {image} is not pinned by digest"


def test_same_base_image_digest_in_every_dockerfile():
    by_tag: dict[str, set[str]] = {}
    for relative in DOCKERFILES:
        for image in _from_images(ROOT / relative):
            tag, digest = image.split("@", 1)
            by_tag.setdefault(tag, set()).add(digest)
    assert all(len(digests) == 1 for digests in by_tag.values()), by_tag


def test_generated_compose_database_and_arm64_smoke_use_pinned_postgres():
    assert DIGEST.match(POSTGRES_IMAGE)
    assert POSTGRES_IMAGE.startswith("postgres:16@")
    workflow = (ROOT / ".github/workflows/build-multiarch.yml").read_text(encoding="utf-8")
    assert workflow.count(POSTGRES_IMAGE) == 2
    assert not re.search(r"postgres:16(?!@)\s*$", workflow, re.MULTILINE)


def test_postgres_reference_dockerfile_matches_generated_compose():
    """Dependabot bumps deploy/postgres/Dockerfile; the Python constant must follow."""
    assert _from_images(ROOT / "deploy/postgres/Dockerfile") == [POSTGRES_IMAGE]


def test_dependabot_watches_every_pinned_dockerfile():
    config = (ROOT / ".github/dependabot.yml").read_text(encoding="utf-8")
    assert "package-ecosystem: docker" in config
    for relative in DOCKERFILES:
        directory = "/" + Path(relative).parent.as_posix()
        assert f"- {directory}\n" in config, directory
    # One PR per image across all directories keeps shared images in sync.
    assert "group-by: dependency-name" in config
    assert "version-update:semver-major" in config
    assert "version-update:semver-minor" in config
