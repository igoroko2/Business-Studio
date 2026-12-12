"""Durable Builder projects and immutable Blueprint draft history."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from core.blueprint import Blueprint

PROJECT_STORE_SCHEMA_VERSION = 2
MAX_IMPORTED_TEMPLATE_COUNT = 50
MAX_IMPORTED_TEMPLATE_CATALOG_BYTES = 16 * 1024 * 1024


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def _canonical(document: dict[str, Any]) -> str:
    return json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


class ProjectError(RuntimeError):
    """Base exception for Builder project storage."""


class ImportedTemplateCatalogFull(ProjectError):
    """The persisted imported-template catalog reached its explicit size limit."""


class ProjectNotFound(ProjectError):
    """The requested project or revision does not exist."""


class ProjectConflict(ProjectError):
    """A save was based on an outdated project revision."""

    def __init__(self, current_revision: int) -> None:
        super().__init__("Projekt zmienił się od ostatniego odczytu.")
        self.current_revision = current_revision


class ProjectArchived(ProjectError):
    """The project was archived and must be restored before editing."""


class ModuleLifecycleRequired(ProjectError):
    """Module pins may only change through the reviewed module lifecycle API."""


class InvalidProjectBlueprint(ProjectError):
    """The document is not a supported App Blueprint."""


class ProjectCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    blueprint: dict[str, Any]
    change_note: str = Field(default="Utworzenie projektu", max_length=1000)


class ProjectUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    blueprint: dict[str, Any]
    expected_revision: int = Field(ge=1)
    change_note: str = Field(default="Autozapis", max_length=1000)


class ProjectRestoreRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revision: int = Field(ge=1)
    expected_revision: int = Field(ge=1)


class ProjectArchiveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    archived: bool


def _blueprint_document(document: dict[str, Any]) -> dict[str, Any]:
    try:
        blueprint = Blueprint.model_validate(document)
    except ValidationError as error:
        paths = [".".join(str(part) for part in item["loc"]) for item in error.errors()]
        raise InvalidProjectBlueprint(
            "Blueprint nie spełnia formatu v1" + (f": {', '.join(paths[:8])}" if paths else ".")
        ) from error
    if not blueprint.is_supported():
        raise InvalidProjectBlueprint(
            f"Format Blueprintu {blueprint.format_version} nie jest obsługiwany."
        )
    return blueprint.model_dump(mode="json")


class ProjectStore:
    """Transactional SQLite store for drafts; published releases stay immutable elsewhere."""

    def __init__(self, path: Path | None = None) -> None:
        configured_path = os.environ.get("BUSINESS_STUDIO_PROJECTS_DB")
        if path is not None:
            selected_path = path
        elif configured_path:
            selected_path = Path(configured_path)
        elif os.environ.get("BUSINESS_STUDIO_DATA_ROOT"):
            selected_path = Path(os.environ["BUSINESS_STUDIO_DATA_ROOT"]) / "projects.sqlite3"
        else:
            # Preview workers intentionally have no home directory in their allowlisted env.
            # Resolve the developer default only if the project API is actually used.
            selected_path = None
        self.path = selected_path.resolve() if selected_path is not None else None
        self._initialized = False
        self._init_lock = threading.Lock()
        self._write_lock = threading.RLock()

    def _ensure_schema(self) -> None:
        if self._initialized:
            return
        with self._init_lock:
            if self._initialized:
                return
            if self.path is None:
                self.path = (Path.home() / ".business-studio" / "projects.sqlite3").resolve()
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            connection = sqlite3.connect(self.path, timeout=15)
            try:
                connection.execute("PRAGMA journal_mode=WAL")
                version = int(connection.execute("PRAGMA user_version").fetchone()[0])
                if version > PROJECT_STORE_SCHEMA_VERSION:
                    raise RuntimeError(
                        "Rejestr projektów został utworzony przez nowszą wersję Business Studio."
                    )
                connection.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS studio_projects (
                        project_id TEXT PRIMARY KEY,
                        name TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        current_revision INTEGER NOT NULL CHECK(current_revision >= 1),
                        blueprint_json TEXT NOT NULL,
                        archived_at TEXT
                    );
                    CREATE TABLE IF NOT EXISTS studio_project_revisions (
                        project_id TEXT NOT NULL REFERENCES studio_projects(project_id),
                        revision INTEGER NOT NULL CHECK(revision >= 1),
                        blueprint_json TEXT NOT NULL,
                        sha256 TEXT NOT NULL,
                        change_note TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        PRIMARY KEY(project_id, revision)
                    );
                    CREATE INDEX IF NOT EXISTS idx_studio_projects_updated
                        ON studio_projects(archived_at, updated_at DESC);
                    CREATE TABLE IF NOT EXISTS studio_imported_templates (
                        template_id TEXT PRIMARY KEY,
                        name TEXT NOT NULL CHECK(length(name) BETWEEN 1 AND 120),
                        category TEXT NOT NULL CHECK(length(category) BETWEEN 1 AND 64),
                        format_version INTEGER NOT NULL CHECK(format_version = 1),
                        package_json TEXT NOT NULL,
                        package_sha256 TEXT NOT NULL,
                        created_at TEXT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_studio_imported_templates_category
                        ON studio_imported_templates(category, name COLLATE NOCASE);
                    """
                )
                connection.execute(f"PRAGMA user_version={PROJECT_STORE_SCHEMA_VERSION}")
                connection.commit()
            finally:
                connection.close()
            if os.name != "nt":
                try:
                    self.path.parent.chmod(0o700)
                    self.path.chmod(0o600)
                except OSError:
                    pass
            self._initialized = True

    def _connect(self) -> sqlite3.Connection:
        self._ensure_schema()
        assert self.path is not None
        connection = sqlite3.connect(self.path, timeout=15)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA busy_timeout=15000")
        return connection

    @contextmanager
    def _session(self) -> Iterator[sqlite3.Connection]:
        connection = self._connect()
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    @staticmethod
    def _summary(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
        return {
            "id": row["project_id"],
            "name": row["name"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "revision": int(row["current_revision"]),
            "archived_at": row["archived_at"],
        }

    @staticmethod
    def _detail(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
        return {
            "project": ProjectStore._summary(row),
            "blueprint": json.loads(row["blueprint_json"]),
        }

    @staticmethod
    def _write_revision(
        connection: sqlite3.Connection,
        project_id: str,
        revision: int,
        document: dict[str, Any],
        note: str,
        timestamp: str,
    ) -> tuple[str, str]:
        encoded = _canonical(document)
        digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
        connection.execute(
            "INSERT INTO studio_project_revisions "
            "(project_id, revision, blueprint_json, sha256, change_note, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (project_id, revision, encoded, digest, note[:1000], timestamp),
        )
        return encoded, digest

    def create(self, raw_document: dict[str, Any], note: str) -> dict[str, Any]:
        document = _blueprint_document(raw_document)
        project_id = str(uuid.uuid4())
        timestamp = _now()
        name = document["meta"]["name"].strip() or "Nowa aplikacja"
        encoded = _canonical(document)
        with self._write_lock, self._session() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "INSERT INTO studio_projects "
                "(project_id, name, created_at, updated_at, current_revision, "
                "blueprint_json, archived_at) "
                "VALUES (?, ?, ?, ?, 1, ?, NULL)",
                (project_id, name, timestamp, timestamp, encoded),
            )
            self._write_revision(
                connection,
                project_id,
                1,
                document,
                note or "Utworzenie projektu",
                timestamp,
            )
            row = connection.execute(
                "SELECT * FROM studio_projects WHERE project_id=?", (project_id,)
            ).fetchone()
        assert row is not None
        return self._detail(row)

    def list(self, *, include_archived: bool = False, limit: int = 100) -> list[dict[str, Any]]:
        with self._session() as connection:
            if include_archived:
                rows = connection.execute(
                    "SELECT * FROM studio_projects ORDER BY updated_at DESC LIMIT ?", (limit,)
                ).fetchall()
            else:
                rows = connection.execute(
                    "SELECT * FROM studio_projects WHERE archived_at IS NULL "
                    "ORDER BY updated_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [self._summary(row) for row in rows]

    def get(self, project_id: str, *, include_archived: bool = False) -> dict[str, Any]:
        with self._session() as connection:
            row = connection.execute(
                "SELECT * FROM studio_projects WHERE project_id=?", (project_id,)
            ).fetchone()
        if row is None or (row["archived_at"] is not None and not include_archived):
            raise ProjectNotFound("Nie znaleziono projektu.")
        return self._detail(row)

    def save(
        self,
        project_id: str,
        raw_document: dict[str, Any],
        expected_revision: int,
        note: str,
        *,
        allow_module_changes: bool = False,
    ) -> dict[str, Any]:
        document = _blueprint_document(raw_document)
        encoded = _canonical(document)
        timestamp = _now()
        name = document["meta"]["name"].strip() or "Nowa aplikacja"
        with self._write_lock, self._session() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT * FROM studio_projects WHERE project_id=?", (project_id,)
            ).fetchone()
            if row is None:
                raise ProjectNotFound("Nie znaleziono projektu.")
            if row["archived_at"] is not None:
                raise ProjectArchived("Projekt jest zarchiwizowany. Przywróć go przed edycją.")
            current_revision = int(row["current_revision"])
            if current_revision != expected_revision:
                raise ProjectConflict(current_revision)
            current_document = json.loads(row["blueprint_json"])
            if (
                not allow_module_changes
                and current_document.get("modules", []) != document.get("modules", [])
            ):
                raise ModuleLifecycleRequired(
                    "Zmiany przypiętych modułów wymagają podglądu i operacji z katalogu modułów."
                )
            if current_document != document:
                next_revision = current_revision + 1
                connection.execute(
                    "UPDATE studio_projects SET name=?, updated_at=?, current_revision=?, "
                    "blueprint_json=? "
                    "WHERE project_id=? AND current_revision=?",
                    (name, timestamp, next_revision, encoded, project_id, current_revision),
                )
                self._write_revision(
                    connection,
                    project_id,
                    next_revision,
                    document,
                    note or "Autozapis",
                    timestamp,
                )
                row = connection.execute(
                    "SELECT * FROM studio_projects WHERE project_id=?", (project_id,)
                ).fetchone()
        assert row is not None
        return self._detail(row)

    def revisions(
        self,
        project_id: str,
        *,
        limit: int = 100,
        before_revision: int | None = None,
    ) -> list[dict[str, Any]]:
        with self._session() as connection:
            exists = connection.execute(
                "SELECT 1 FROM studio_projects WHERE project_id=?", (project_id,)
            ).fetchone()
            if exists is None:
                raise ProjectNotFound("Nie znaleziono projektu.")
            query = (
                "SELECT revision, sha256, change_note, created_at "
                "FROM studio_project_revisions WHERE project_id=?"
            )
            parameters: list[Any] = [project_id]
            if before_revision is not None:
                query += " AND revision < ?"
                parameters.append(before_revision)
            query += " ORDER BY revision DESC LIMIT ?"
            parameters.append(limit)
            rows = connection.execute(
                query,
                parameters,
            ).fetchall()
        return [dict(row) for row in rows]

    def restore(self, project_id: str, revision: int, expected_revision: int) -> dict[str, Any]:
        timestamp = _now()
        with self._write_lock, self._session() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT * FROM studio_projects WHERE project_id=?", (project_id,)
            ).fetchone()
            if row is None:
                raise ProjectNotFound("Nie znaleziono projektu.")
            if row["archived_at"] is not None:
                raise ProjectArchived("Projekt jest zarchiwizowany. Przywróć go przed edycją.")
            if int(row["current_revision"]) != expected_revision:
                raise ProjectConflict(int(row["current_revision"]))
            source = connection.execute(
                "SELECT blueprint_json FROM studio_project_revisions "
                "WHERE project_id=? AND revision=?",
                (project_id, revision),
            ).fetchone()
            if source is None:
                raise ProjectNotFound("Nie znaleziono wskazanej wersji projektu.")
            document = json.loads(source["blueprint_json"])
            current_document = json.loads(row["blueprint_json"])
            if document.get("modules", []) != current_document.get("modules", []):
                raise ModuleLifecycleRequired(
                    "Przywrócenie zmieniłoby stan przypiętych modułów. "
                    "Najpierw użyj kontrolowanej operacji w katalogu modułów."
                )
            if document == current_document:
                return self._detail(row)
            next_revision = expected_revision + 1
            encoded = _canonical(document)
            name = document["meta"]["name"].strip() or "Nowa aplikacja"
            connection.execute(
                "UPDATE studio_projects SET name=?, updated_at=?, current_revision=?, "
                "blueprint_json=? "
                "WHERE project_id=? AND current_revision=?",
                (name, timestamp, next_revision, encoded, project_id, expected_revision),
            )
            self._write_revision(
                connection,
                project_id,
                next_revision,
                document,
                f"Przywrócenie wersji {revision}",
                timestamp,
            )
            row = connection.execute(
                "SELECT * FROM studio_projects WHERE project_id=?", (project_id,)
            ).fetchone()
        assert row is not None
        return self._detail(row)

    @staticmethod
    def _imported_template(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
        return {
            "id": row["template_id"],
            "name": row["name"],
            "category": row["category"],
            "format_version": int(row["format_version"]),
            "package_json": row["package_json"],
            "package_sha256": row["package_sha256"],
            "created_at": row["created_at"],
        }

    def add_imported_template(
        self,
        *,
        name: str,
        category: str,
        package: dict[str, Any],
    ) -> dict[str, Any]:
        encoded = _canonical(package)
        encoded_bytes = len(encoded.encode("utf-8"))
        if encoded_bytes > 2 * 1024 * 1024:
            raise ValueError("Pakiet szablonu przekracza limit 2 MiB.")
        template_id = str(uuid.uuid4())
        timestamp = _now()
        digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
        with self._write_lock, self._session() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT COUNT(*) AS count, "
                "COALESCE(SUM(length(CAST(package_json AS BLOB))), 0) AS size "
                "FROM studio_imported_templates"
            ).fetchone()
            count, total_size = int(row["count"]), int(row["size"])
            if (
                count >= MAX_IMPORTED_TEMPLATE_COUNT
                or total_size + encoded_bytes > MAX_IMPORTED_TEMPLATE_CATALOG_BYTES
            ):
                raise ImportedTemplateCatalogFull(
                    "Katalog osiągnął limit liczby szablonów lub zajmowanego miejsca."
                )
            connection.execute(
                "INSERT INTO studio_imported_templates "
                "(template_id, name, category, format_version, package_json, "
                "package_sha256, created_at) "
                "VALUES (?, ?, ?, 1, ?, ?, ?)",
                (template_id, name, category, encoded, digest, timestamp),
            )
            stored = connection.execute(
                "SELECT * FROM studio_imported_templates WHERE template_id=?",
                (template_id,),
            ).fetchone()
        assert stored is not None
        return self._imported_template(stored)

    def imported_templates(self) -> list[dict[str, Any]]:
        with self._session() as connection:
            rows = connection.execute(
                "SELECT * FROM studio_imported_templates "
                "ORDER BY created_at DESC, name COLLATE NOCASE, template_id"
            ).fetchall()
        return [self._imported_template(row) for row in rows]

    def imported_template(self, template_id: str) -> dict[str, Any] | None:
        with self._session() as connection:
            row = connection.execute(
                "SELECT * FROM studio_imported_templates WHERE template_id=?",
                (template_id,),
            ).fetchone()
        return self._imported_template(row) if row is not None else None

    def delete_imported_template(self, template_id: str) -> bool:
        with self._write_lock, self._session() as connection:
            cursor = connection.execute(
                "DELETE FROM studio_imported_templates WHERE template_id=?",
                (template_id,),
            )
        return cursor.rowcount > 0

    def set_archived(self, project_id: str, archived: bool) -> dict[str, Any]:
        timestamp = _now()
        with self._write_lock, self._session() as connection:
            cursor = connection.execute(
                "UPDATE studio_projects SET archived_at=?, updated_at=? WHERE project_id=?",
                (timestamp if archived else None, timestamp, project_id),
            )
            if cursor.rowcount == 0:
                raise ProjectNotFound("Nie znaleziono projektu.")
            row = connection.execute(
                "SELECT * FROM studio_projects WHERE project_id=?", (project_id,)
            ).fetchone()
        assert row is not None
        return self._summary(row)


def create_projects_router(store: ProjectStore) -> APIRouter:
    router = APIRouter(prefix="/api/projects", tags=["Builder projects"])

    @router.get("")
    def list_projects(
        include_archived: bool = False,
        limit: int = Query(default=100, ge=1, le=500),
    ) -> dict[str, Any]:
        return {"projects": store.list(include_archived=include_archived, limit=limit)}

    @router.post("", status_code=status.HTTP_201_CREATED)
    def create_project(request: ProjectCreate) -> dict[str, Any]:
        try:
            return store.create(request.blueprint, request.change_note)
        except InvalidProjectBlueprint as error:
            raise HTTPException(status_code=422, detail=str(error)) from error

    @router.get("/{project_id}")
    def get_project(project_id: str) -> dict[str, Any]:
        try:
            return store.get(project_id)
        except ProjectNotFound as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

    @router.put("/{project_id}")
    def save_project(project_id: str, request: ProjectUpdate) -> dict[str, Any]:
        try:
            return store.save(
                project_id,
                request.blueprint,
                request.expected_revision,
                request.change_note,
            )
        except ProjectNotFound as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except ProjectArchived as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        except ProjectConflict as error:
            raise HTTPException(
                status_code=409,
                detail={"message": str(error), "current_revision": error.current_revision},
            ) from error
        except ModuleLifecycleRequired as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        except InvalidProjectBlueprint as error:
            raise HTTPException(status_code=422, detail=str(error)) from error

    @router.get("/{project_id}/revisions")
    def list_revisions(
        project_id: str,
        limit: int = Query(default=100, ge=1, le=500),
        before_revision: int | None = Query(default=None, ge=1),
    ) -> dict[str, Any]:
        try:
            page = store.revisions(
                project_id,
                limit=limit + 1,
                before_revision=before_revision,
            )
            return {"revisions": page[:limit], "has_more": len(page) > limit}
        except ProjectNotFound as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

    @router.post("/{project_id}/restore")
    def restore_revision(project_id: str, request: ProjectRestoreRequest) -> dict[str, Any]:
        try:
            return store.restore(project_id, request.revision, request.expected_revision)
        except ProjectNotFound as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except ProjectArchived as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        except ProjectConflict as error:
            raise HTTPException(
                status_code=409,
                detail={"message": str(error), "current_revision": error.current_revision},
            ) from error
        except ModuleLifecycleRequired as error:
            raise HTTPException(status_code=409, detail=str(error)) from error

    @router.patch("/{project_id}/archive")
    def archive_project(project_id: str, request: ProjectArchiveRequest) -> dict[str, Any]:
        try:
            return {"project": store.set_archived(project_id, request.archived)}
        except ProjectNotFound as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

    return router
