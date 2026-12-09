"""Controlled local Runtime preview process lifecycle."""

from __future__ import annotations

import hmac
import http.client
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import urlsplit

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import JSONResponse

from core.blueprint import BranchStep, ForEachStep, IntegrationCallStep, TryCatchStep, WorkflowStep
from core.integrations import IntegrationManifest, IntegrationRegistry
from core.loader import load_document
from runtime.modules import active_runtime_blueprint
from runtime.rest_integrations import RestOriginAllowlist
from studio.connections import ConnectionErrorBase, ConnectionManager
from studio.projects import ProjectNotFound, ProjectStore

MAX_BLUEPRINT_BYTES = 1_000_000
MAX_PREVIEWS = 5


class PreviewError(ValueError):
    """A Blueprint or preview lifecycle operation could not be completed."""


class PreviewNotFound(PreviewError):
    """The requested preview does not exist or is no longer running."""


@dataclass
class PreviewSession:
    id: str
    process: subprocess.Popen
    workdir: Path
    port: int
    token: str
    roles: list[str]
    created_at: datetime
    activity_file: Path
    log_path: Path
    blueprint: dict[str, Any]
    project_id: str | None


class PreviewManager:
    """Run only the fixed Runtime worker with an isolated SQLite database.

    Blueprint JSON is data interpreted by Runtime. It is never executed as Python
    or used to select a process command. Each child receives only preview-specific
    configuration and a minimal set of operating-system environment variables.
    """

    def __init__(
        self,
        access_key: str,
        *,
        root: Path | None = None,
        bind_host: str = "127.0.0.1",
        public_host: str | None = None,
        public_url: str | None = None,
        preview_port: int | None = None,
        runtime_ui_dir: Path | None = None,
        idle_timeout: timedelta = timedelta(minutes=30),
        startup_timeout: float = 10,
        max_previews: int = MAX_PREVIEWS,
    ) -> None:
        if len(access_key) < 32:
            raise ValueError("Klucz API podglądu musi mieć co najmniej 32 znaki.")
        if not bind_host or any(char in bind_host for char in "/\\\r\n"):
            raise ValueError("Niepoprawny adres nasłuchiwania podglądu.")
        if public_host and any(char in public_host for char in "/\\?#@\r\n"):
            raise ValueError("Podaj sam host podglądu, bez schematu ani ścieżki URL.")
        if preview_port is not None and not 1 <= preview_port <= 65535:
            raise ValueError("Port Live Preview musi należeć do zakresu 1–65535.")
        if public_url:
            parsed_url = urlsplit(public_url)
            try:
                parsed_port = parsed_url.port
            except ValueError as error:
                raise ValueError(
                    "Publiczny URL podglądu musi zawierać tylko origin http(s)."
                ) from error
            if parsed_port == 0:
                raise ValueError("Publiczny URL podglądu musi zawierać tylko origin http(s).")
            if (
                parsed_url.scheme not in {"http", "https"}
                or not parsed_url.netloc
                or not parsed_url.hostname
                or any(char.isspace() for char in parsed_url.netloc)
                or parsed_url.username is not None
                or parsed_url.password is not None
                or parsed_url.path not in {"", "/"}
                or parsed_url.query
                or parsed_url.fragment
                or "?" in public_url
                or "#" in public_url
            ):
                raise ValueError("Publiczny URL podglądu musi zawierać tylko origin http(s).")
        if idle_timeout <= timedelta(0) or startup_timeout <= 0 or max_previews < 1:
            raise ValueError("Limity Live Preview muszą być dodatnie.")
        self._access_key = access_key
        self.root = (root or Path(tempfile.gettempdir()) / "business-studio-previews").resolve()
        self.bind_host = bind_host
        local_host = bind_host in {"127.0.0.1", "localhost"}
        self.public_host = public_host or ("127.0.0.1" if local_host else bind_host)
        self.public_url = public_url.rstrip("/") if public_url else None
        self.preview_port = preview_port
        self.runtime_ui_dir = runtime_ui_dir
        self.idle_timeout = idle_timeout
        self.startup_timeout = startup_timeout
        self.max_previews = min(max_previews, 1) if preview_port is not None else max_previews
        self._sessions: dict[str, PreviewSession] = {}
        self._lock = threading.RLock()
        self._start_lock = threading.Lock()
        self._closed = threading.Event()
        self._reaper = threading.Thread(target=self._reap_loop, name="preview-reaper", daemon=True)
        self._reaper.start()

    def authorize(self, supplied_key: str | None) -> bool:
        return bool(supplied_key) and hmac.compare_digest(self._access_key, supplied_key)

    def create(
        self,
        document: dict[str, Any],
        *,
        project_id: str | None = None,
        integration_runtime: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        encoded = json.dumps(document, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(encoded) > MAX_BLUEPRINT_BYTES:
            raise PreviewError("Blueprint przekracza limit 1 MB dla Live Preview.")
        loaded = load_document(document)
        if not loaded.ok or loaded.blueprint is None:
            messages = "; ".join(problem.message for problem in loaded.problems[:5])
            raise PreviewError(f"Blueprint jest niepoprawny: {messages}")
        blueprint = loaded.blueprint.model_dump(mode="json")
        with self._start_lock:
            with self._lock:
                self._remove_finished_locked()
                if len(self._sessions) >= self.max_previews:
                    raise PreviewError(f"Osiągnięto limit {self.max_previews} aktywnych podglądów.")
            return self._start(blueprint, project_id, integration_runtime or {})

    def refresh(
        self,
        preview_id: str,
        document: dict[str, Any],
        *,
        project_id: str | None = None,
        integration_runtime: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            session = self._sessions.get(preview_id)
            if session is None:
                raise PreviewNotFound("Nie znaleziono aktywnego podglądu.")
            if session.project_id != project_id:
                raise PreviewError("Nie można przenieść Live Preview do innego projektu.")
        encoded = json.dumps(document, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        loaded = load_document(document)
        if len(encoded) > MAX_BLUEPRINT_BYTES or not loaded.ok or loaded.blueprint is None:
            raise PreviewError("Nowy Blueprint jest niepoprawny lub przekracza limit 1 MB.")
        self.stop(preview_id)
        return self.create(
            document,
            project_id=project_id,
            integration_runtime=integration_runtime,
        )

    def get(self, preview_id: str) -> dict[str, Any]:
        with self._lock:
            session = self._sessions.get(preview_id)
            if session is None:
                raise PreviewNotFound("Nie znaleziono aktywnego podglądu.")
            if session.process.poll() is not None:
                raise PreviewError("Proces podglądu został nieoczekiwanie zatrzymany.")
            return self._public_record(session)

    def run_workflow(
        self,
        preview_id: str,
        workflow_id: str,
        role_name: str = "admin",
        parameters: dict[str, Any] | None = None,
    ) -> tuple[int, Any]:
        """Run one declared manual workflow through the fixed local Runtime API."""
        session = self._get_admin_session(preview_id, role_name)
        workflow = next(
            (
                item
                for item in session.blueprint.get("workflows", [])
                if item.get("id") == workflow_id
            ),
            None,
        )
        is_manual = workflow and workflow.get("trigger", {}).get("event") == "manual"
        if workflow is None or workflow.get("enabled") is not True or not is_manual:
            raise PreviewNotFound("Nie znaleziono aktywnego workflow manual w tym podglądzie.")
        return self._request_runtime(
            session,
            "POST",
            f"/api/runtime/workflows/{workflow_id}/run",
            role_name,
            json_body=parameters,
        )

    def workflow_runs(
        self,
        preview_id: str,
        limit: int = 20,
        role_name: str = "admin",
    ) -> tuple[int, Any]:
        """Read bounded execution history from an isolated preview Runtime."""
        session = self._get_admin_session(preview_id, role_name)
        bounded_limit = max(1, min(100, int(limit)))
        return self._request_runtime(
            session,
            "GET",
            f"/api/runtime/workflows/runs?limit={bounded_limit}",
            role_name,
        )

    def workflow_jobs(
        self,
        preview_id: str,
        limit: int = 50,
        role_name: str = "admin",
    ) -> tuple[int, Any]:
        """Read bounded queue diagnostics from an isolated preview Runtime."""
        session = self._get_admin_session(preview_id, role_name)
        bounded_limit = max(1, min(100, int(limit)))
        return self._request_runtime(
            session,
            "GET",
            f"/api/runtime/workflows/jobs?limit={bounded_limit}",
            role_name,
        )

    def retry_workflow_job(
        self,
        preview_id: str,
        job_id: int,
        role_name: str = "admin",
    ) -> tuple[int, Any]:
        """Retry one failed job in the current isolated preview Blueprint."""
        session = self._get_admin_session(preview_id, role_name)
        if job_id < 1:
            raise PreviewError("Nieprawidłowy identyfikator zadania workflow.")
        return self._request_runtime(
            session,
            "POST",
            f"/api/runtime/workflows/jobs/{job_id}/retry",
            role_name,
        )

    def _get_admin_session(self, preview_id: str, role_name: str) -> PreviewSession:
        with self._lock:
            session = self._sessions.get(preview_id)
            if session is None:
                raise PreviewNotFound("Nie znaleziono aktywnego podglądu.")
            if session.process.poll() is not None:
                raise PreviewError("Proces podglądu został nieoczekiwanie zatrzymany.")
            role = next(
                (
                    item
                    for item in session.blueprint.get("roles", [])
                    if item.get("name") == role_name
                ),
                None,
            )
            if not role or role.get("admin") is not True:
                raise PreviewError(
                    "Testy, historia, kolejka i ponawianie workflow wymagają roli administratora."
                )
            return session

    def _request_runtime(
        self,
        session: PreviewSession,
        method: str,
        path: str,
        role_name: str,
        json_body: dict[str, Any] | None = None,
    ) -> tuple[int, Any]:
        host = "127.0.0.1" if self.bind_host in {"0.0.0.0", "::"} else self.bind_host
        connection = http.client.HTTPConnection(host, session.port, timeout=5)
        try:
            request_body = (
                json.dumps(json_body, ensure_ascii=False).encode("utf-8")
                if json_body is not None
                else None
            )
            if request_body is not None and len(request_body) > 32_768:
                raise PreviewError("Dane wejściowe workflow przekraczają limit podglądu.")
            connection.request(
                method,
                path,
                body=request_body,
                headers={
                    "Content-Type": "application/json",
                    "X-Preview-Token": session.token,
                    "X-Preview-Role": role_name,
                },
            )
            response = connection.getresponse()
            raw = response.read(1_000_001)
            if len(raw) > 1_000_000:
                raise PreviewError("Odpowiedź Runtime przekracza limit podglądu.")
            try:
                payload = json.loads(raw.decode("utf-8")) if raw else {}
            except (UnicodeDecodeError, json.JSONDecodeError):
                payload = {"detail": "Runtime zwrócił niepoprawną odpowiedź JSON."}
            return response.status, payload
        except OSError as error:
            raise PreviewError("Nie udało się połączyć z izolowanym Runtime podglądu.") from error
        finally:
            connection.close()

    def list(self) -> list[dict[str, Any]]:
        self.reap_idle()
        with self._lock:
            self._remove_finished_locked()
            return [self._public_record(session) for session in self._sessions.values()]

    def stop(self, preview_id: str) -> None:
        with self._lock:
            session = self._sessions.get(preview_id)
        if session is None:
            raise PreviewNotFound("Nie znaleziono aktywnego podglądu.")
        self._stop_process(session.process)
        if not self._remove_workdir(session.workdir):
            raise PreviewError("Nie udało się usunąć katalogu danych podglądu; ponów zatrzymanie.")
        with self._lock:
            self._sessions.pop(preview_id, None)

    def close(self) -> None:
        self._closed.set()
        self._reaper.join(timeout=2)
        with self._lock:
            preview_ids = list(self._sessions)
        for preview_id in preview_ids:
            try:
                self.stop(preview_id)
            except PreviewError:
                pass

    def reap_idle(self) -> None:
        now = time.time()
        with self._lock:
            expired = [
                session.id
                for session in self._sessions.values()
                if session.process.poll() is not None
                or now - self._last_activity(session) >= self.idle_timeout.total_seconds()
            ]
        for preview_id in expired:
            try:
                self.stop(preview_id)
            except PreviewError:
                pass

    def _start(
        self,
        blueprint: dict[str, Any],
        project_id: str | None,
        integration_runtime: dict[str, Any],
    ) -> dict[str, Any]:
        source_runtime_ui = (
            Path(__file__).resolve().parents[2] / "frontend" / "apps" / "runtime-ui" / "dist"
        )
        runtime_ui = (self.runtime_ui_dir or source_runtime_ui).resolve()
        if not (runtime_ui / "index.html").is_file():
            raise PreviewError(
                "Runtime UI nie jest zbudowany. Uruchom npm run build przed Live Preview."
            )
        self.root.mkdir(parents=True, exist_ok=True)
        preview_id = uuid.uuid4().hex
        workdir = Path(tempfile.mkdtemp(prefix=f"preview-{preview_id}-", dir=self.root)).resolve()
        config_path = workdir / "worker.json"
        secrets_path = workdir / "integration-secrets.json"
        activity_file = workdir / "activity"
        log_path = workdir / "worker.log"
        token = secrets.token_urlsafe(32)
        config = {
            "blueprint": blueprint,
            "database_path": str(workdir / "preview.sqlite3"),
            "token": token,
            "activity_path": str(activity_file),
        }
        credentials = integration_runtime.get("credentials_by_connection", {})
        try:
            if credentials:
                secrets_path.write_text(
                    json.dumps(credentials, ensure_ascii=False, separators=(",", ":")),
                    encoding="utf-8",
                )
                if os.name != "nt":
                    secrets_path.chmod(0o600)
                config["integration_secrets_path"] = str(secrets_path)
            config["integration_manifests"] = integration_runtime.get("manifests", [])
            config["integration_origins"] = integration_runtime.get("origins", {})
            config_path.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
            if os.name != "nt":
                config_path.chmod(0o600)
            activity_file.touch()
        except (OSError, TypeError, ValueError) as error:
            self._remove_workdir(workdir)
            raise PreviewError(
                "Nie udało się przygotować prywatnej konfiguracji Live Preview."
            ) from error
        backend_dir = Path(__file__).resolve().parents[1]
        safe_env = self._worker_environment(config_path, runtime_ui, backend_dir)
        launch_error: str | None = None
        attempts = 1 if self.preview_port is not None else 5
        for _attempt in range(attempts):
            port = self._free_port()
            with log_path.open("ab") as log:
                try:
                    process = subprocess.Popen(
                        [
                            sys.executable,
                            "-m",
                            "uvicorn",
                            "studio.preview_worker:create_preview_app",
                            "--factory",
                            "--host",
                            self.bind_host,
                            "--port",
                            str(port),
                            "--no-access-log",
                            "--log-level",
                            "info",
                        ],
                        cwd=backend_dir,
                        env=safe_env,
                        stdin=subprocess.DEVNULL,
                        stdout=log,
                        stderr=subprocess.STDOUT,
                        close_fds=True,
                        **self._process_options(),
                    )
                except OSError as error:
                    launch_error = str(error)
                    break
            if self._wait_ready(process, port):
                roles = [role.name for role in loaded_blueprint_roles(blueprint)]
                session = PreviewSession(
                    id=preview_id,
                    process=process,
                    workdir=workdir,
                    port=port,
                    token=token,
                    roles=roles,
                    created_at=datetime.now(UTC),
                    activity_file=activity_file,
                    log_path=log_path,
                    blueprint=blueprint,
                    project_id=project_id,
                )
                with self._lock:
                    self._sessions[preview_id] = session
                return {
                    **self._public_record(session),
                    "preview_url": self._preview_url(port, token),
                }
            launch_error = self._worker_failure(process, log_path)
            self._stop_process(process)
            address_in_use = launch_error and "address already in use" in launch_error.lower()
            if process.returncode not in {None, 0} and launch_error and not address_in_use:
                break

        self._remove_workdir(workdir)
        raise PreviewError(f"Nie udało się uruchomić Runtime Preview. {launch_error or ''}".strip())

    def _worker_environment(
        self, config_path: Path, runtime_ui: Path, backend_dir: Path
    ) -> dict[str, str]:
        allowed = {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "LANG", "LC_ALL"}
        environment = {key: value for key, value in os.environ.items() if key.upper() in allowed}
        environment.update(
            {
                "PYTHONPATH": str(backend_dir),
                "BUSINESS_STUDIO_PREVIEW_CONFIG": str(config_path),
                "BUSINESS_STUDIO_RUNTIME_UI_DIR": str(runtime_ui),
            }
        )
        return environment

    def _process_options(self) -> dict[str, Any]:
        if os.name == "nt":
            return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)}
        return {"start_new_session": True}

    def _free_port(self) -> int:
        if self.preview_port is not None:
            return self.preview_port
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind((self.bind_host, 0))
            return int(listener.getsockname()[1])

    def _wait_ready(self, process: subprocess.Popen, port: int) -> bool:
        deadline = time.monotonic() + self.startup_timeout
        address = (
            "127.0.0.1"
            if self.bind_host in {"0.0.0.0", "localhost", "127.0.0.1"}
            else self.bind_host
        )
        while time.monotonic() < deadline:
            if process.poll() is not None:
                return False
            connection = http.client.HTTPConnection(address, port, timeout=0.4)
            try:
                connection.request("GET", "/healthz", headers={"Connection": "close"})
                response = connection.getresponse()
                response.read()
                if response.status == 200:
                    return True
            except OSError:
                pass
            finally:
                connection.close()
            time.sleep(0.1)
        return False

    @staticmethod
    def _worker_failure(process: subprocess.Popen, log_path: Path) -> str:
        try:
            lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
            if lines:
                return " ".join(lines[-3:])[-600:]
        except OSError:
            pass
        if process.poll() is None:
            return "Przekroczono limit czasu uruchamiania (worker nie zgłosił błędu)."
        return f"Proces zakończył się kodem {process.returncode}."

    @staticmethod
    def _stop_process(process: subprocess.Popen) -> None:
        if process.poll() is not None:
            return
        process.terminate()
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=3)

    def _last_activity(self, session: PreviewSession) -> float:
        try:
            return session.activity_file.stat().st_mtime
        except OSError:
            return session.created_at.timestamp()

    def _remove_finished_locked(self) -> None:
        finished = [
            preview_id
            for preview_id, session in self._sessions.items()
            if session.process.poll() is not None
        ]
        for preview_id in finished:
            session = self._sessions[preview_id]
            if self._remove_workdir(session.workdir):
                self._sessions.pop(preview_id, None)

    def _remove_workdir(self, workdir: Path) -> bool:
        resolved = workdir.resolve()
        if resolved.name.startswith("preview-") and resolved.parent == self.root:
            for attempt in range(10):
                try:
                    shutil.rmtree(resolved)
                except FileNotFoundError:
                    return True
                except OSError:
                    if attempt == 9:
                        return False
                    time.sleep(0.1)
                else:
                    return not resolved.exists()
        return False

    def _public_record(self, session: PreviewSession) -> dict[str, Any]:
        return {
            "id": session.id,
            "status": "running" if session.process.poll() is None else "stopped",
            "port": session.port,
            "roles": session.roles,
            "created_at": session.created_at.isoformat(),
            "last_activity_at": datetime.fromtimestamp(
                self._last_activity(session), UTC
            ).isoformat(),
        }

    def _preview_url(self, port: int, token: str) -> str:
        if self.public_url:
            return f"{self.public_url}/#token={token}"
        host = self.public_host
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        return f"http://{host}:{port}/#token={token}"

    def _reap_loop(self) -> None:
        while not self._closed.wait(30):
            try:
                self.reap_idle()
            except OSError:
                continue


def loaded_blueprint_roles(document: dict[str, Any]):
    """Return roles from a previously validated normalized Blueprint."""
    result = load_document(document)
    if result.blueprint is None:
        return []
    return active_runtime_blueprint(result.blueprint).roles


def _integration_steps(steps: list[WorkflowStep]):
    for step in steps:
        if isinstance(step, IntegrationCallStep):
            yield step
        elif isinstance(step, BranchStep):
            yield from _integration_steps(step.then_steps)
            yield from _integration_steps(step.else_steps)
        elif isinstance(step, ForEachStep):
            yield from _integration_steps(step.steps)
        elif isinstance(step, TryCatchStep):
            yield from _integration_steps(step.try_steps)
            yield from _integration_steps(step.catch_steps)


def _preview_rest_runtime(
    blueprint,
    project_id: str | None,
    projects: ProjectStore | None,
    connections: ConnectionManager | None,
    registry: IntegrationRegistry | None,
    origins: RestOriginAllowlist,
) -> dict[str, Any]:
    if registry is None:
        return {}
    steps = [
        step for workflow in blueprint.workflows for step in _integration_steps(workflow.steps)
    ]
    rest_steps = []
    manifests: dict[tuple[str, str], IntegrationManifest] = {}
    for step in steps:
        if step.action is None or step.integration_version is None:
            continue
        manifest = registry.get(step.integration, step.integration_version)
        action = (
            next((item for item in manifest.actions if item.id == step.action), None)
            if manifest is not None
            else None
        )
        if manifest is not None and action is not None and action.rest is not None:
            rest_steps.append((step, manifest))
            manifests[(manifest.id, manifest.version)] = manifest
    if not rest_steps:
        return {}
    if projects is None or connections is None or not project_id:
        raise PreviewError(
            "Akcje REST w Live Preview wymagają zapisanego projektu i połączenia testowego."
        )
    try:
        projects.get(project_id)
    except ProjectNotFound as error:
        raise PreviewError("Nie znaleziono aktywnego projektu Live Preview.") from error
    problems = registry.validate_blueprint(blueprint)
    blocking = [item for item in problems if item["severity"] == "error"]
    if blocking:
        raise PreviewError("Konfiguracja akcji REST w Blueprincie jest niepoprawna.")
    try:
        test_connections = connections.list(project_id, "test")
    except (ConnectionErrorBase, ProjectNotFound) as error:
        raise PreviewError("Nie można odczytać połączeń testowych projektu.") from error

    credentials_by_connection: dict[str, dict[str, str]] = {}
    origin_map: dict[str, str] = {}
    for step, manifest in rest_steps:
        origin = origins.get(manifest.id, manifest.version)
        if origin is None:
            raise PreviewError(
                "Origin tej wersji integracji REST nie znajduje się na allowliście serwera."
            )
        if not step.connection_name:
            raise PreviewError("Wybierz połączenie testowe dla każdej akcji REST.")
        candidate = next(
            (
                item
                for item in test_connections
                if item["integration_id"] == manifest.id
                and item["integration_version"] == manifest.version
                and item["name"] == step.connection_name
                and item["enabled"]
                and item["manifest_status"] == "current"
            ),
            None,
        )
        if candidate is None:
            raise PreviewError("Nie znaleziono aktywnego połączenia testowego dla akcji REST.")
        key = f"{manifest.id}@{manifest.version}:{step.connection_name}"
        if key not in credentials_by_connection:
            try:
                credentials_by_connection[key] = connections.run_with_credentials(
                    candidate["id"],
                    project_id=project_id,
                    integration_id=manifest.id,
                    integration_version=manifest.version,
                    environment="test",
                    operation=lambda value: dict(value),
                )
            except ConnectionErrorBase as error:
                raise PreviewError(
                    "Nie można udostępnić połączenia testowego temu podglądowi."
                ) from error
        origin_map[f"{manifest.id}@{manifest.version}"] = origin.rendered
    return {
        "credentials_by_connection": credentials_by_connection,
        "manifests": [item.model_dump(mode="json") for item in manifests.values()],
        "origins": origin_map,
    }


def create_preview_router(
    manager: PreviewManager | None,
    *,
    projects: ProjectStore | None = None,
    connections: ConnectionManager | None = None,
    integration_registry: IntegrationRegistry | None = None,
    rest_origins: RestOriginAllowlist | None = None,
):
    """Expose preview lifecycle operations behind a separate configured key."""
    router = APIRouter(prefix="/api/previews", tags=["Live Preview"])

    def authorize(request: Request) -> PreviewManager:
        if manager is None:
            raise HTTPException(status_code=503, detail="Live Preview nie jest skonfigurowany.")
        if not manager.authorize(request.headers.get("X-Studio-Preview-Key")):
            raise HTTPException(
                status_code=401,
                detail="Niepoprawny klucz dostępu do Live Preview.",
            )
        return manager

    def translate(error: PreviewError) -> HTTPException:
        status_code = 404 if isinstance(error, PreviewNotFound) else 422
        return HTTPException(status_code=status_code, detail=str(error))

    @router.get("")
    def list_previews(request: Request) -> list[dict[str, Any]]:
        return authorize(request).list()

    @router.post("")
    def start_preview(
        request: Request,
        document: Annotated[dict[str, Any], Body()],
        project_id: str | None = None,
    ) -> dict[str, Any]:
        active = authorize(request)
        try:
            loaded = load_document(document)
            if not loaded.ok or loaded.blueprint is None:
                raise PreviewError("Blueprint Preview nie przeszedł walidacji.")
            integration_runtime = _preview_rest_runtime(
                loaded.blueprint,
                project_id,
                projects,
                connections,
                integration_registry,
                rest_origins or RestOriginAllowlist(),
            )
            return active.create(
                document,
                project_id=project_id,
                integration_runtime=integration_runtime,
            )
        except PreviewError as error:
            raise translate(error) from error

    @router.get("/{preview_id}")
    def get_preview(preview_id: str, request: Request) -> dict[str, Any]:
        active = authorize(request)
        try:
            return active.get(preview_id)
        except PreviewError as error:
            raise translate(error) from error

    @router.post("/{preview_id}/workflows/{workflow_id}/run")
    async def run_preview_workflow(
        preview_id: str, workflow_id: str, request: Request
    ) -> JSONResponse:
        active = authorize(request)
        raw_body = bytearray()
        async for chunk in request.stream():
            raw_body.extend(chunk)
            if len(raw_body) > 32_768:
                raise HTTPException(
                    status_code=413, detail="Dane wejściowe workflow przekraczają limit."
                )
        payload: dict[str, Any] | None = None
        if raw_body:
            if (
                request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
                != "application/json"
            ):
                raise HTTPException(
                    status_code=415, detail="Dane wejściowe workflow muszą być w formacie JSON."
                )
            try:
                decoded = json.loads(raw_body)
            except (UnicodeDecodeError, json.JSONDecodeError) as error:
                raise HTTPException(
                    status_code=400, detail="Oczekiwano poprawnego dokumentu JSON."
                ) from error
            if not isinstance(decoded, dict):
                raise HTTPException(
                    status_code=422, detail="Nieprawidłowy format danych wejściowych workflow."
                )
            payload = decoded
        try:
            status_code, result = active.run_workflow(preview_id, workflow_id, parameters=payload)
            return JSONResponse(status_code=status_code, content=result)
        except PreviewError as error:
            raise translate(error) from error

    @router.get("/{preview_id}/workflow-runs")
    def preview_workflow_runs(preview_id: str, request: Request, limit: int = 20) -> JSONResponse:
        active = authorize(request)
        try:
            status_code, result = active.workflow_runs(preview_id, limit)
            return JSONResponse(status_code=status_code, content=result)
        except PreviewError as error:
            raise translate(error) from error

    @router.get("/{preview_id}/workflow-jobs")
    def preview_workflow_jobs(preview_id: str, request: Request, limit: int = 50) -> JSONResponse:
        active = authorize(request)
        try:
            status_code, result = active.workflow_jobs(preview_id, limit)
            return JSONResponse(status_code=status_code, content=result)
        except PreviewError as error:
            raise translate(error) from error

    @router.post("/{preview_id}/workflow-jobs/{job_id}/retry")
    def retry_preview_workflow_job(preview_id: str, job_id: int, request: Request) -> JSONResponse:
        active = authorize(request)
        try:
            status_code, result = active.retry_workflow_job(preview_id, job_id)
            return JSONResponse(status_code=status_code, content=result)
        except PreviewError as error:
            raise translate(error) from error

    @router.post("/{preview_id}/refresh")
    def refresh_preview(
        preview_id: str,
        request: Request,
        document: Annotated[dict[str, Any], Body()],
        project_id: str | None = None,
    ) -> dict[str, Any]:
        active = authorize(request)
        try:
            loaded = load_document(document)
            if not loaded.ok or loaded.blueprint is None:
                raise PreviewError("Nowy Blueprint jest niepoprawny lub przekracza limit 1 MB.")
            integration_runtime = _preview_rest_runtime(
                loaded.blueprint,
                project_id,
                projects,
                connections,
                integration_registry,
                rest_origins or RestOriginAllowlist(),
            )
            return active.refresh(
                preview_id,
                document,
                project_id=project_id,
                integration_runtime=integration_runtime,
            )
        except PreviewError as error:
            raise translate(error) from error

    @router.delete("/{preview_id}", status_code=204)
    def stop_preview(preview_id: str, request: Request) -> None:
        active = authorize(request)
        try:
            active.stop(preview_id)
        except PreviewError as error:
            raise translate(error) from error

    return router
