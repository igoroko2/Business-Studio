"""FastAPI routes for a Blueprint-driven Runtime instance."""

from __future__ import annotations

import base64
import binascii
import hmac
import json
import math
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import (
    APIRouter,
    Body,
    Depends,
    Header,
    HTTPException,
    Query,
    Request,
    Response,
    status,
)
from fastapi import Path as PathParam
from fastapi.responses import StreamingResponse
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from starlette.concurrency import run_in_threadpool

from core.blueprint import Action, Blueprint, FieldType, Scope, Workflow
from core.integrations import IntegrationRegistry
from runtime.analytics import (
    AnalyticsWindowError,
    comparison_change,
    comparison_windows,
    formula_value,
)
from runtime.analytics_cache import AnalyticsCacheSettings, AnalyticsResultCache
from runtime.auth import RuntimeAuthManager
from runtime.data_transfer import (
    MAX_EXPORT_ROWS,
    DataTransferError,
    export_csv,
    export_grouped_xlsx,
    export_json,
    export_xlsx,
    prepare_import,
    source_columns,
)
from runtime.import_idempotency import (
    ImportIdempotencyCapacityError,
    ImportIdempotencyConflict,
    ImportIdempotencyPending,
    ImportWorkflowOutboxCapacityError,
    commit_import_idempotently,
    hash_idempotency_key,
    hash_import_request,
    hash_principal,
    lookup_import_receipt,
    lookup_import_workflow_status,
    public_import_response,
)
from runtime.licensing import LicenseManager, LicenseVerificationError
from runtime.modules import active_runtime_blueprint
from runtime.permissions import (
    PermissionDenied,
    RuntimePrincipal,
    authorize,
    can_access_page,
)
from runtime.record_timeline import record_timeline
from runtime.records import (
    MAX_ANALYTICS_GROUPS,
    AnalyticsQueryTimeout,
    RecordNotFound,
    RecordStore,
    RecordValidationError,
    parse_analytics_filters,
)
from runtime.report_pdf import ReportPdfError, render_grouped_pdf
from runtime.report_recipients import RecipientNotAllowed, ReportRecipientAllowlist
from runtime.report_schedules import (
    DailyReportScheduleCreate,
    ReportScheduleLimitError,
    ReportScheduleManager,
    ReportScheduleRecipients,
    find_report,
    report_query_config,
    report_snapshot,
    schedule_recipient_groups,
    scheduled_report_date_range,
)
from runtime.schema import apply_schema
from runtime.webhooks import (
    MAX_WEBHOOK_BODY_BYTES,
    InboundWebhookConfig,
    InboundWebhookReceiver,
    WebhookRequestError,
)
from runtime.workflows import WorkflowExecutor, ensure_workflow_log_table

PrincipalDependency = Callable[..., RuntimePrincipal]


def runtime_route_path(request: Request) -> str:
    """Return the path exactly as the router matches it.

    With a configured ASGI ``root_path`` (``uvicorn --root-path`` or ``UVICORN_ROOT_PATH``)
    ``request.url.path`` keeps that prefix while routing strips it. Path-based gates (license
    read-only mode, Runtime/Preview tokens) must use the routed path, or a prefixed request would
    reach ``/api/runtime`` handlers without passing the gate.
    """
    path: str = request.scope["path"]
    root_path: str = request.scope.get("root_path", "")
    if root_path and path.startswith(root_path):
        if path == root_path:
            return "/"
        if path[len(root_path)] == "/":
            return path[len(root_path) :]
    return path


def principal_from_request(request: Request) -> RuntimePrincipal:
    """Reads identity installed by the host's authentication middleware.

    Runtime never trusts a role or user identifier supplied directly in a
    request header. The host must authenticate the user and place a
    ``RuntimePrincipal`` on ``request.state.runtime_principal``.
    """
    principal = getattr(request.state, "runtime_principal", None)
    if not isinstance(principal, RuntimePrincipal):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Wymagane logowanie.")
    return principal


@dataclass(frozen=True)
class RuntimeConfig:
    blueprint: Blueprint
    engine: Engine
    principal_dependency: PrincipalDependency = principal_from_request
    migrate_on_startup: bool = True
    integrations: Mapping[str, Callable[..., Any]] | None = None
    license_manager: LicenseManager | None = None
    workflow_activation_file: Path | None = None
    # Exact executor keys use "integration@version:action". Legacy provider
    # callbacks in `integrations` remain supported for pre-registry Blueprints.
    integration_actions: Mapping[
        str, Callable[[dict[str, Any], RuntimePrincipal], Any]
    ] | None = None
    integration_registry: IntegrationRegistry | None = None
    inbound_webhooks: Mapping[str, InboundWebhookConfig] | None = None
    # #242: approved e-mail recipients of report snapshots, owned by the deployment
    # administrator (host file, never the Blueprint). None disables e-mail delivery.
    report_recipients: ReportRecipientAllowlist | None = None
    # Configured only by deployed Runtime; Builder previews retain their isolated role switch.
    auth_manager: RuntimeAuthManager | None = None
    # Accepts only statically unsafe patterns from previously published snapshots.
    # Every Runtime match is still bounded by PATTERN_MATCH_TIMEOUT_SECONDS.
    allow_legacy_runtime_patterns: bool = False
    # Process-local analytics cache; environment overrides are parsed once at startup.
    analytics_cache_settings: AnalyticsCacheSettings = field(
        default_factory=AnalyticsCacheSettings.from_environment
    )

    @property
    def effective_blueprint(self) -> Blueprint:
        return active_runtime_blueprint(
            self.blueprint,
            allow_legacy_runtime_patterns=self.allow_legacy_runtime_patterns,
        )


def _entity_or_404(blueprint: Blueprint, entity_name: str) -> None:
    if blueprint.entity(entity_name) is None:
        raise HTTPException(status_code=404, detail="Nie znaleziono encji.")


def _scope(blueprint: Blueprint, principal: RuntimePrincipal, entity: str, action: Action) -> Scope:
    try:
        return authorize(blueprint, principal, entity, action)
    except PermissionDenied as error:
        raise HTTPException(status_code=403, detail=str(error)) from error


def _grouped_report_download(
    file_format: str,
    groups: list[Any],
    *,
    filename: str,
    group_label: str,
    aggregate_label: str,
    series_label: str | None,
    total_value: Any,
    include_total: bool,
    title: str | None = None,
    generated_at: str | None = None,
) -> Response:
    """Return the same bounded grouped table as XLSX (streamed) or PDF (in memory)."""
    headers = {
        "Content-Disposition": f'attachment; filename="{filename}.{file_format}"',
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "no-store",
    }
    if file_format == "pdf":
        try:
            content = render_grouped_pdf(
                groups,
                group_label=group_label,
                aggregate_label=aggregate_label,
                series_label=series_label,
                total_value=total_value,
                include_total=include_total,
                title=title,
                generated_at=generated_at,
            )
        except ReportPdfError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        return Response(content=content, media_type="application/pdf", headers=headers)
    return StreamingResponse(
        export_grouped_xlsx(
            groups,
            group_label=group_label,
            aggregate_label=aggregate_label,
            series_label=series_label,
            total_value=total_value,
            include_total=include_total,
            title=title,
            generated_at=generated_at,
        ),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers=headers,
    )


def _is_snapshot_metric(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return True
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, str) and len(value) <= 128:
        try:
            return Decimal(value).is_finite()
        except InvalidOperation:
            return False
    return False


def _not_found(error: Exception) -> HTTPException:
    return HTTPException(status_code=404, detail="Nie znaleziono rekordu.")


MAX_MANUAL_WORKFLOW_BODY_BYTES = 32_768
MAX_MANUAL_WORKFLOW_TEXT_LENGTH = 5_000
MAX_IMPORT_BYTES = 2 * 1024 * 1024
MAX_IMPORT_MAPPING_BYTES = 8 * 1024

_WORKFLOW_ERROR_SECRET_PATTERNS = (
    re.compile(r"(?i)\b(?:Bearer|Basic)\s+[A-Za-z0-9._~+/-]+=*"),
    re.compile(r"\b(?:ghp_|github_pat_|gho_|ghu_|ghs_|ghr_|xox[baprs]-|sk-)[A-Za-z0-9_-]{8,}\b"),
    re.compile(
        r"(?i)(\b(?:password|passwd|secret|client[_-]?secret|secret[_-]?key|api[_-]?key|key|token|access[_-]?token|refresh[_-]?token|authorization)\b\s*[:=]\s*)(?:\"[^\"]*\"|'[^']*'|[^\s,;&]+)"
    ),
    re.compile(r"(?i)([?&](?:token|key|api_key|access_token|refresh_token|client_secret|password|secret)=)[^&\s]+"),
    re.compile(r"(?i)(https?://)[^/@\s:]+:[^/@\s]+(@)"),
)


def _redact_workflow_job_error(value: str | None) -> str | None:
    if value is None:
        return None
    result = value
    for pattern in _WORKFLOW_ERROR_SECRET_PATTERNS:
        def replace_secret(match: re.Match[str]) -> str:
            prefix = match.group(1) if match.lastindex else ""
            suffix = match.group(2) if match.lastindex and match.lastindex >= 2 else ""
            return f"{prefix}[ukryto]{suffix}"

        result = pattern.sub(replace_secret, result)
    return result[:1_000]


def _encode_workflow_job_cursor(job_id: int) -> str:
    return base64.urlsafe_b64encode(str(job_id).encode("ascii")).decode("ascii").rstrip("=")


def _decode_workflow_job_cursor(cursor: str) -> int:
    try:
        if not cursor or len(cursor) > 32 or re.fullmatch(r"[A-Za-z0-9_-]+", cursor) is None:
            raise ValueError
        encoded = cursor + "=" * (-len(cursor) % 4)
        value = base64.b64decode(encoded, altchars=b"-_", validate=True).decode("ascii")
        job_id = int(value)
        if job_id < 1 or str(job_id) != value:
            raise ValueError
    except (ValueError, UnicodeDecodeError, binascii.Error) as error:
        raise HTTPException(
            status_code=422, detail="Nieprawidłowy kursor kolejki workflow."
        ) from error
    return job_id


def _manual_workflow_parameters(raw: bytes, workflow: Workflow) -> dict[str, Any]:
    if len(raw) > MAX_MANUAL_WORKFLOW_BODY_BYTES:
        raise HTTPException(status_code=413, detail="Dane wejściowe workflow przekraczają limit.")
    if not raw:
        payload: Any = {}
    else:
        try:
            payload = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise HTTPException(
                status_code=400, detail="Oczekiwano poprawnego dokumentu JSON."
            ) from error
    if not isinstance(payload, dict) or set(payload) - {"parameters"}:
        raise HTTPException(
            status_code=422, detail="Nieprawidłowy format danych wejściowych workflow."
        )
    values = payload.get("parameters", {})
    if not isinstance(values, dict) or len(values) > 25:
        raise HTTPException(status_code=422, detail="Nieprawidłowa lista parametrów workflow.")

    declared = {parameter.name: parameter for parameter in workflow.trigger.parameters}
    unknown = set(values) - declared.keys()
    if unknown:
        raise HTTPException(
            status_code=422, detail="Przekazano niezadeklarowany parametr workflow."
        )
    missing = {
        parameter.name
        for parameter in workflow.trigger.parameters
        if parameter.required and parameter.name not in values
    }
    if missing:
        raise HTTPException(status_code=422, detail="Brakuje wymaganego parametru workflow.")

    for name, value in values.items():
        parameter = declared[name]
        if parameter.type == "text":
            valid = isinstance(value, str) and len(value) <= MAX_MANUAL_WORKFLOW_TEXT_LENGTH
        elif parameter.type == "date":
            if isinstance(value, str):
                try:
                    date.fromisoformat(value)
                    valid = True
                except ValueError:
                    valid = False
            else:
                valid = False
        elif parameter.type == "number":
            try:
                valid = (
                    not isinstance(value, bool)
                    and isinstance(value, int | float)
                    and math.isfinite(value)
                )
            except OverflowError:
                valid = False
        else:
            valid = isinstance(value, bool)
        if not valid:
            raise HTTPException(
                status_code=422,
                detail=f"Wartość parametru {name!r} ma niezgodny typ lub format.",
            )
    return values


def _analytics_now_utc() -> datetime:
    """One clock read per comparison request makes both ranges consistent."""
    return datetime.now(UTC)


def create_runtime_router(
    config: RuntimeConfig,
    *,
    integration_registry: IntegrationRegistry | None = None,
) -> APIRouter:
    router = APIRouter(prefix="/api/runtime", tags=["Runtime"])
    if config.auth_manager is not None:
        router.include_router(config.auth_manager.router())
    blueprint = config.effective_blueprint
    principal_loader = (
        config.auth_manager.principal_for_execution if config.auth_manager is not None else None
    )
    workflows = WorkflowExecutor(
        blueprint,
        config.engine,
        config.integrations,
        config.integration_actions,
        config.integration_registry or integration_registry,
        principal_loader=principal_loader,
        recipient_allowlist=config.report_recipients,
    )
    store = RecordStore(blueprint, config.engine, workflow_enqueuer=workflows)
    analytics_cache = AnalyticsResultCache(config.analytics_cache_settings)
    blueprint_fingerprint = AnalyticsResultCache.blueprint_fingerprint(blueprint)
    report_schedules = ReportScheduleManager(
        blueprint,
        config.engine,
        principal_loader=principal_loader,
        workflow_enqueuer=workflows,
        recipient_allowlist=config.report_recipients,
    )
    webhook_receiver = (
        InboundWebhookReceiver(blueprint, config.engine, workflows.queue, config.inbound_webhooks)
        if config.inbound_webhooks
        else None
    )
    principal = Depends(config.principal_dependency)

    def cached_analytics_result(
        *,
        entity: str,
        active: RuntimePrincipal,
        scope: Scope,
        query: dict[str, Any],
        compute: Callable[[], dict[str, Any]],
    ) -> dict[str, Any]:
        if not analytics_cache.enabled:
            return compute()
        key = analytics_cache.make_key(
            blueprint_fingerprint=blueprint_fingerprint,
            data_version=store.analytics_data_version(entity),
            principal=active,
            scope=scope,
            query={**query, "entity": entity},
        )
        cached = analytics_cache.get(key)
        if cached is not None:
            return cached
        result = compute()
        analytics_cache.put(key, result)
        return result

    @router.get("/license")
    def license_status() -> dict[str, Any]:
        if config.license_manager is None:
            return {"status": "not_configured", "read_only": False}
        return config.license_manager.current_status().to_dict()

    @router.post("/webhooks/{webhook_id}", status_code=status.HTTP_202_ACCEPTED)
    async def receive_webhook(webhook_id: str, request: Request) -> dict[str, Any]:
        if webhook_receiver is None:
            raise HTTPException(status_code=404, detail="Nie znaleziono aktywnego webhooka.")
        if (
            config.workflow_activation_file is not None
            and not config.workflow_activation_file.is_file()
        ):
            raise HTTPException(status_code=423, detail="Workflow są wyłączone.")
        if (
            config.license_manager is not None
            and config.license_manager.current_status().read_only
        ):
            raise HTTPException(
                status_code=423,
                detail="Licencja działa w trybie tylko do odczytu.",
            )
        content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if content_type != "application/json":
            raise HTTPException(status_code=415, detail="Webhook musi mieć treść application/json.")
        content_length = request.headers.get("content-length")
        if content_length and content_length.isascii() and content_length.isdigit():
            if int(content_length) > MAX_WEBHOOK_BODY_BYTES:
                raise HTTPException(
                    status_code=413,
                    detail="Treść webhooka przekracza limit 1 MiB.",
                )
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > MAX_WEBHOOK_BODY_BYTES:
                raise HTTPException(
                    status_code=413,
                    detail="Treść webhooka przekracza limit 1 MiB.",
                )
            body.extend(chunk)
        try:
            accepted = await run_in_threadpool(
                webhook_receiver.receive,
                webhook_id,
                raw_body=bytes(body),
                timestamp_header=request.headers.get("x-business-studio-timestamp", ""),
                signature_header=request.headers.get("x-business-studio-signature", ""),
                idempotency_key=request.headers.get("idempotency-key", ""),
            )
        except WebhookRequestError as error:
            raise HTTPException(status_code=error.status_code, detail=error.detail) from error
        return {"accepted": True, **accepted}

    @router.get("/webhooks/{webhook_id}/deliveries")
    def webhook_deliveries(
        webhook_id: str,
        limit: Annotated[int, Query(ge=1, le=100)] = 50,
        active: RuntimePrincipal = principal,
    ) -> list[dict[str, Any]]:
        role = next((item for item in blueprint.roles if item.name == active.role), None)
        if role is None or not role.admin:
            raise HTTPException(
                status_code=403,
                detail="Historia webhooków jest dostępna dla administratora.",
            )
        if webhook_receiver is None:
            raise HTTPException(status_code=404, detail="Nie znaleziono aktywnego webhooka.")
        try:
            return webhook_receiver.list_deliveries(webhook_id, limit=limit)
        except WebhookRequestError as error:
            raise HTTPException(status_code=error.status_code, detail=error.detail) from error

    @router.get("/license/history")
    def license_history(active: RuntimePrincipal = principal) -> list[dict[str, str]]:
        if config.license_manager is None:
            return []
        role = next((item for item in blueprint.roles if item.name == active.role), None)
        if role is None or not role.admin:
            raise HTTPException(
                status_code=403,
                detail="Historia licencji jest dostępna dla administratora.",
            )
        return config.license_manager.history()

    @router.post("/license")
    def install_license(
        document: Annotated[dict[str, Any], Body()],
        active: RuntimePrincipal = principal,
    ) -> dict[str, Any]:
        if config.license_manager is None:
            raise HTTPException(status_code=404, detail="Moduł licencji nie jest skonfigurowany.")
        role = next((item for item in blueprint.roles if item.name == active.role), None)
        if role is None or not role.admin:
            raise HTTPException(status_code=403, detail="Licencję może aktywować administrator.")
        try:
            return config.license_manager.install(document).to_dict()
        except LicenseVerificationError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error

    @router.get("/blueprint")
    def get_blueprint(active: RuntimePrincipal = principal) -> dict[str, Any]:
        role = next((item for item in blueprint.roles if item.name == active.role), None)
        if role is None:
            raise HTTPException(
                status_code=403,
                detail="Rola użytkownika nie istnieje w Blueprincie.",
            )
        document = blueprint.model_dump(mode="json")
        accessible_pages = [
            page for page in blueprint.pages
            if can_access_page(blueprint, active, page.id)
        ]
        visible_menu_page_ids = {page.id for page in accessible_pages if page.in_menu}
        page_documents = []
        for page in accessible_pages:
            page_document = page.model_dump(mode="json")
            if page_document["menu_parent_id"] not in visible_menu_page_ids:
                page_document["menu_parent_id"] = None
            page_documents.append(page_document)
        document["pages"] = page_documents
        return document

    @router.get("/workflows/runs")
    def workflow_runs(
        active: RuntimePrincipal = principal,
        limit: int = Query(default=50, ge=1, le=100),
    ) -> list[dict[str, Any]]:
        role = next((item for item in blueprint.roles if item.name == active.role), None)
        if role is None or not role.admin:
            raise HTTPException(
                status_code=403, detail="Logi workflow są dostępne dla administratora."
            )
        return workflows.list_runs(limit=limit)

    @router.get("/workflows/jobs")
    def workflow_jobs(
        response: Response,
        active: RuntimePrincipal = principal,
        limit: int = Query(default=50, ge=1, le=100),
        cursor: str | None = Query(default=None, max_length=32),
        status: Literal["pending", "running", "completed", "failed"] | None = None,
        created_after: datetime | None = None,
        created_before: datetime | None = None,
    ) -> dict[str, Any]:
        role = next((item for item in blueprint.roles if item.name == active.role), None)
        if role is None or not role.admin:
            raise HTTPException(
                status_code=403, detail="Kolejka workflow jest dostępna dla administratora."
            )
        if any(
            value is not None and (value.tzinfo is None or value.utcoffset() is None)
            for value in (created_after, created_before)
        ):
            raise HTTPException(
                status_code=422, detail="Daty kolejki workflow muszą zawierać strefę czasową."
            )
        if (
            created_after is not None
            and created_before is not None
            and created_after > created_before
        ):
            raise HTTPException(
                status_code=422,
                detail="Początek okresu kolejki workflow jest późniejszy niż koniec.",
            )
        before_id = _decode_workflow_job_cursor(cursor) if cursor is not None else None
        jobs, has_more = workflows.queue.list_jobs_page(
            limit=limit,
            before_id=before_id,
            status=status,
            created_after=created_after,
            created_before=created_before,
        )
        response.headers["Cache-Control"] = "no-store"
        return {
            "items": [
                {**job, "last_error": _redact_workflow_job_error(job["last_error"])}
                for job in jobs
            ],
            "next_cursor": _encode_workflow_job_cursor(jobs[-1]["id"])
            if has_more and jobs
            else None,
        }

    @router.post("/workflows/jobs/{job_id}/retry")
    def retry_workflow_job(
        job_id: int,
        active: RuntimePrincipal = principal,
        confirm_unknown_effects: Annotated[bool, Body(embed=True)] = False,
    ) -> dict[str, Any]:
        role = next((item for item in blueprint.roles if item.name == active.role), None)
        if role is None or not role.admin:
            raise HTTPException(
                status_code=403,
                detail="Ponawianie zadań workflow jest dostępne dla administratora.",
            )
        outcome = workflows.queue.retry_failed(
            job_id,
            blueprint_fingerprint=workflows.fingerprint,
            release_unknown_effects=confirm_unknown_effects,
        )
        if outcome == "unknown_effects":
            raise HTTPException(
                status_code=409,
                detail=(
                    "Zadanie ma wywołanie integracji o nieznanym wyniku. Sprawdź skutek u "
                    "dostawcy i ponów z confirm_unknown_effects=true, akceptując możliwy "
                    "duplikat."
                ),
            )
        if outcome == "not_found":
            raise HTTPException(status_code=404, detail="Nie znaleziono zadania workflow.")
        if outcome == "stale_blueprint":
            raise HTTPException(
                status_code=409,
                detail="Nie można ponowić zadania utworzonego dla innego Blueprintu.",
            )
        if outcome == "not_failed":
            raise HTTPException(
                status_code=409, detail="Można ponowić wyłącznie zadanie ze statusem failed."
            )
        return {"job_id": job_id, "status": outcome}

    def report_schedule_access(
        schedule_id: str,
        active: RuntimePrincipal,
    ) -> dict[str, Any]:
        schedule = report_schedules.get(schedule_id)
        if schedule is None:
            raise HTTPException(status_code=404, detail="Nie znaleziono harmonogramu raportu.")
        role = next((item for item in blueprint.roles if item.name == active.role), None)
        if role is None:
            raise HTTPException(status_code=403, detail="Rola użytkownika nie istnieje.")
        is_admin = role.admin
        if not is_admin and (
            active.user_id is None
            or schedule["owner_user_id"] != active.user_id
            or (
                not active.account_backed
                and schedule["owner_role"] != active.role
            )
        ):
            raise HTTPException(status_code=404, detail="Nie znaleziono harmonogramu raportu.")
        found = find_report(blueprint, schedule["page_id"], schedule["report_id"])
        if found is not None:
            page, report = found
            if not can_access_page(blueprint, active, page.id):
                raise HTTPException(status_code=404, detail="Nie znaleziono harmonogramu raportu.")
            pinned_report = json.loads(schedule["report_config"])
            entity_name = pinned_report.get("entity")
            if isinstance(entity_name, str):
                _scope(blueprint, active, entity_name, Action.READ)
        elif not is_admin:
            # A removed or disabled report can leave its schedule history visible only to admins.
            raise HTTPException(status_code=404, detail="Nie znaleziono harmonogramu raportu.")
        return schedule

    def public_report_schedule(schedule: dict[str, Any]) -> dict[str, Any]:
        public = {
            "id": schedule["id"],
            "report_id": schedule["report_id"],
            "page_id": schedule["page_id"],
            "daily_time": schedule["daily_time"],
            "timezone": schedule["timezone"],
            "next_run_at": schedule["next_run_at"],
            "enabled": schedule["enabled"],
            "created_at": schedule["created_at"],
            "recipient_groups": schedule_recipient_groups(schedule),
        }
        try:
            pinned_report = json.loads(schedule["report_config"])
        except (json.JSONDecodeError, TypeError):
            pinned_report = {}
        if isinstance(pinned_report, dict) and isinstance(
            pinned_report.get("global_filter_id"), str
        ):
            public["global_select_filter_value"] = pinned_report.get(
                "scheduled_global_select_value"
            )
        if isinstance(pinned_report, dict) and isinstance(
            pinned_report.get("scheduled_global_date_period"), str
        ):
            public["global_date_period"] = pinned_report["scheduled_global_date_period"]
        if isinstance(pinned_report, dict):
            if isinstance(pinned_report.get("scheduled_global_text_value"), str):
                public["global_text_value"] = pinned_report["scheduled_global_text_value"]
            pinned_range = pinned_report.get("scheduled_global_number_range")
            if isinstance(pinned_range, list) and len(pinned_range) == 2:
                public["global_number_min"], public["global_number_max"] = pinned_range
        return public

    def ensure_report_schedules_writable() -> None:
        if (
            config.workflow_activation_file is not None
            and not config.workflow_activation_file.is_file()
        ):
            raise HTTPException(status_code=423, detail="Zaplanowane raporty są wyłączone.")
        if config.license_manager is not None and config.license_manager.current_status().read_only:
            raise HTTPException(
                status_code=423,
                detail="Licencja działa w trybie tylko do odczytu.",
            )

    @router.post("/reports/schedules", status_code=status.HTTP_201_CREATED)
    def create_report_schedule(
        payload: DailyReportScheduleCreate,
        response: Response,
        active: RuntimePrincipal = principal,
    ) -> dict[str, Any]:
        ensure_report_schedules_writable()
        role = next((item for item in blueprint.roles if item.name == active.role), None)
        if role is None:
            raise HTTPException(status_code=403, detail="Rola użytkownika nie istnieje.")
        if not role.admin and active.user_id is None:
            raise HTTPException(
                status_code=403,
                detail="Harmonogram wymaga indywidualnego identyfikatora użytkownika.",
            )
        found = find_report(blueprint, payload.page_id, payload.report_id)
        if found is None:
            raise HTTPException(status_code=404, detail="Nie znaleziono raportu.")
        page, report = found
        if not can_access_page(blueprint, active, page.id):
            raise HTTPException(status_code=403, detail="Brak dostępu do strony raportu.")
        try:
            report_schedules.check_recipient_groups(payload.recipient_groups, active.role)
        except RecipientNotAllowed as error:
            raise HTTPException(status_code=403, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        try:
            global_date_range = scheduled_report_date_range(
                payload.global_date_period, datetime.now(UTC), payload.timezone
            )
            report_snapshot(
                blueprint,
                store,
                page,
                report,
                active,
                global_select_value=payload.global_select_value,
                global_date_range=global_date_range,
                global_text_value=payload.global_text_value,
                global_number_range=payload.global_number_range(),
            )
            report_config = report_query_config(blueprint, page, report)
            report_config["scheduled_global_select_value"] = payload.global_select_value
            report_config["scheduled_global_date_period"] = payload.global_date_period
            # Pinned only when used, so older schedules keep their exact stored config.
            if payload.global_text_value is not None:
                report_config["scheduled_global_text_value"] = payload.global_text_value.strip()
            if payload.global_number_range() is not None:
                report_config["scheduled_global_number_range"] = [
                    None if bound is None else bound.strip()
                    for bound in payload.global_number_range()
                ]
            schedule = report_schedules.create(
                report_id=report.id,
                page_id=page.id,
                report_config=report_config,
                principal=active,
                daily_time=payload.daily_time,
                timezone=payload.timezone,
                recipient_groups=payload.recipient_groups,
            )
        except AnalyticsQueryTimeout as error:
            raise HTTPException(status_code=504, detail=str(error)) from error
        except PermissionDenied as error:
            raise HTTPException(status_code=403, detail=str(error)) from error
        except RecordValidationError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        except ReportScheduleLimitError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        except (ValueError, KeyError) as error:
            raise HTTPException(
                status_code=422,
                detail="Konfiguracja harmonogramu jest nieprawidłowa.",
            ) from error
        response.headers["Cache-Control"] = "no-store"
        return public_report_schedule(schedule)

    @router.get("/reports/schedules")
    def list_report_schedules(
        response: Response,
        active: RuntimePrincipal = principal,
    ) -> list[dict[str, Any]]:
        role = next((item for item in blueprint.roles if item.name == active.role), None)
        if role is None:
            raise HTTPException(status_code=403, detail="Rola użytkownika nie istnieje.")
        schedules = report_schedules.list(active, is_admin=role.admin)
        response.headers["Cache-Control"] = "no-store"
        return [public_report_schedule(item) for item in schedules]

    @router.get("/reports/schedules/{schedule_id}/runs")
    def report_schedule_runs(
        schedule_id: str,
        response: Response,
        active: RuntimePrincipal = principal,
        limit: int = Query(default=50, ge=1, le=100),
    ) -> list[dict[str, Any]]:
        report_schedule_access(schedule_id, active)
        response.headers["Cache-Control"] = "no-store"
        return report_schedules.history(schedule_id, limit=limit)

    @router.get("/reports/schedules/{schedule_id}/runs/{run_id}/export")
    def export_report_schedule_run_xlsx(
        schedule_id: str,
        run_id: int,
        response: Response,
        active: RuntimePrincipal = principal,
        file_format: Literal["xlsx", "pdf"] = Query(default="xlsx", alias="format"),
    ) -> Response:
        schedule = report_schedule_access(schedule_id, active)
        run = report_schedules.get_run(schedule_id, run_id)
        if run is None or run["report_id"] != schedule["report_id"]:
            raise HTTPException(status_code=404, detail="Nie znaleziono wykonania raportu.")
        snapshot = run["result"]
        if run["status"] != "completed" or not isinstance(snapshot, dict):
            raise HTTPException(
                status_code=409,
                detail="Eksport jest dostępny wyłącznie dla ukończonej migawki raportu.",
            )

        groups = snapshot.get("groups")
        group_label = snapshot.get("group_label", "Grupa")
        series_label = snapshot.get("series_label")
        aggregate_label = snapshot.get("aggregate_label", "Wartość")
        total_value = snapshot.get("total")
        title = snapshot.get("title", "Raport")
        generated_at = snapshot.get("generated_at")
        valid_labels = (
            isinstance(title, str)
            and len(title) <= 120
            and isinstance(group_label, str)
            and len(group_label) <= 120
            and isinstance(aggregate_label, str)
            and len(aggregate_label) <= 120
            and (
                series_label is None
                or isinstance(series_label, str) and len(series_label) <= 120
            )
            and isinstance(generated_at, str)
            and len(generated_at) <= 64
        )
        valid_groups = (
            isinstance(groups, list)
            and len(groups) <= MAX_ANALYTICS_GROUPS
            and all(
                isinstance(group, dict)
                and isinstance(group.get("key"), str)
                and len(group["key"]) <= 1_000
                and _is_snapshot_metric(group.get("value"))
                and (
                    "series_key" not in group
                    or isinstance(group["series_key"], str)
                    and len(group["series_key"]) <= 1_000
                )
                for group in groups
            )
        )
        include_total = "total" in snapshot
        valid_total = not include_total or total_value is None or _is_snapshot_metric(total_value)
        if not (valid_labels and valid_groups and valid_total):
            raise HTTPException(status_code=409, detail="Migawka raportu ma nieprawidłowy format.")

        response.headers["Cache-Control"] = "no-store"
        return _grouped_report_download(
            file_format,
            groups,
            filename="migawka-raportu",
            group_label=group_label,
            aggregate_label=aggregate_label,
            series_label=series_label,
            total_value=total_value,
            include_total=include_total,
            title=title,
            generated_at=generated_at,
        )

    @router.delete("/reports/schedules/{schedule_id}", status_code=status.HTTP_204_NO_CONTENT)
    def disable_report_schedule(
        schedule_id: str,
        active: RuntimePrincipal = principal,
    ) -> Response:
        ensure_report_schedules_writable()
        report_schedule_access(schedule_id, active)
        report_schedules.disable(schedule_id, actor=active)
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @router.get("/reports/recipient-groups")
    def list_report_recipient_groups(
        response: Response,
        active: RuntimePrincipal = principal,
    ) -> list[dict[str, Any]]:
        """Approved groups the current role may pick; addresses are not exposed."""
        response.headers["Cache-Control"] = "no-store"
        if config.report_recipients is None:
            return []
        return [
            {"id": group.id, "label": group.label, "address_count": len(group.addresses)}
            for group in config.report_recipients.groups_for_role(active.role)
        ]

    @router.put("/reports/schedules/{schedule_id}/recipients")
    def update_report_schedule_recipients(
        schedule_id: str,
        payload: ReportScheduleRecipients,
        response: Response,
        active: RuntimePrincipal = principal,
    ) -> dict[str, Any]:
        ensure_report_schedules_writable()
        report_schedule_access(schedule_id, active)
        try:
            schedule = report_schedules.set_recipient_groups(
                schedule_id, payload.recipient_groups, actor=active
            )
        except RecipientNotAllowed as error:
            raise HTTPException(status_code=403, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        if schedule is None:
            raise HTTPException(status_code=404, detail="Nie znaleziono harmonogramu raportu.")
        response.headers["Cache-Control"] = "no-store"
        return public_report_schedule(schedule)

    @router.get("/reports/delivery-audit")
    def report_delivery_audit(
        response: Response,
        active: RuntimePrincipal = principal,
        schedule_id: str | None = Query(default=None, max_length=36),
        limit: int = Query(default=100, ge=1, le=500),
    ) -> list[dict[str, Any]]:
        role = next((item for item in blueprint.roles if item.name == active.role), None)
        if role is None or not role.admin:
            raise HTTPException(
                status_code=403, detail="Audyt wysyłek jest dostępny dla administratora."
            )
        response.headers["Cache-Control"] = "no-store"
        return report_schedules.delivery_audit(schedule_id=schedule_id, limit=limit)

    @router.get("/analytics/{entity}")
    def aggregate_records(
        entity: str,
        response: Response,
        active: RuntimePrincipal = principal,
        aggregate_name: Literal["count", "sum", "avg", "min", "max"] = Query(
            default="count", alias="aggregate"
        ),
        value_field: str | None = Query(default=None, max_length=63),
        group_by: str | None = Query(default=None, max_length=63),
        series_field: str | None = Query(default=None, max_length=63),
        sort_by: Literal["group", "value"] = Query(default="group"),
        sort_direction: Literal["asc", "desc"] = Query(default="asc"),
        include_total: bool = Query(default=False),
        limit: int = Query(default=50, ge=1, le=MAX_ANALYTICS_GROUPS),
        filter_values: Annotated[list[str] | None, Query(alias="filter")] = None,
        group_interval: Literal["day", "month", "quarter", "year"] = Query(default="day"),
    ) -> dict[str, Any]:
        _entity_or_404(blueprint, entity)
        scope = _scope(blueprint, active, entity, Action.READ)
        try:
            filters = parse_analytics_filters(filter_values)
            query = {
                "entity": entity,
                "aggregate": aggregate_name,
                "value_field": value_field,
                "group_by": group_by,
                "series_field": series_field,
                "sort_by": sort_by,
                "sort_direction": sort_direction,
                "include_total": include_total,
                "limit": limit,
                "filters": [item.model_dump(mode="json") for item in filters],
                "group_interval": group_interval,
            }
            result = cached_analytics_result(
                entity=entity,
                active=active,
                scope=scope,
                query=query,
                compute=lambda: store.aggregate(
                    entity,
                    active,
                    scope,
                    aggregate=aggregate_name,
                    value_field=value_field,
                    group_by=group_by,
                    series_field=series_field,
                    sort_by=sort_by,
                    sort_direction=sort_direction,
                    include_total=include_total,
                    limit=limit,
                    filters=filters,
                    group_interval=group_interval,
                ),
            )
            response.headers["Cache-Control"] = "no-store"
            return {
                "entity": entity,
                "aggregate": aggregate_name,
                "value_field": value_field,
                "group_by": group_by,
                "group_interval": group_interval,
                "series_field": series_field,
                "sort_by": sort_by,
                "sort_direction": sort_direction,
                "filter_count": len(filters),
                **result,
            }
        except AnalyticsQueryTimeout as error:
            raise HTTPException(status_code=504, detail=str(error)) from error
        except RecordValidationError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        except PermissionDenied as error:
            raise HTTPException(status_code=403, detail=str(error)) from error

    @router.get("/analytics/{entity}/export")
    def export_grouped_analytics_xlsx(
        entity: str,
        active: RuntimePrincipal = principal,
        aggregate_name: Literal["count", "sum", "avg", "min", "max"] = Query(
            default="count", alias="aggregate"
        ),
        value_field: str | None = Query(default=None, max_length=63),
        group_by: str = Query(min_length=1, max_length=63),
        series_field: str | None = Query(default=None, max_length=63),
        sort_by: Literal["group", "value"] = Query(default="group"),
        sort_direction: Literal["asc", "desc"] = Query(default="asc"),
        include_total: bool = Query(default=False),
        limit: int = Query(default=MAX_ANALYTICS_GROUPS, ge=1, le=MAX_ANALYTICS_GROUPS),
        filter_values: Annotated[list[str] | None, Query(alias="filter")] = None,
        group_interval: Literal["day", "month", "quarter", "year"] = Query(default="day"),
        file_format: Literal["xlsx", "pdf"] = Query(default="xlsx", alias="format"),
    ) -> Response:
        _entity_or_404(blueprint, entity)
        scope = _scope(blueprint, active, entity, Action.READ)
        try:
            filters = parse_analytics_filters(filter_values)
            query = {
                "entity": entity,
                "aggregate": aggregate_name,
                "value_field": value_field,
                "group_by": group_by,
                "series_field": series_field,
                "sort_by": sort_by,
                "sort_direction": sort_direction,
                "include_total": include_total,
                "limit": limit,
                "filters": [item.model_dump(mode="json") for item in filters],
                "group_interval": group_interval,
            }
            result = cached_analytics_result(
                entity=entity,
                active=active,
                scope=scope,
                query=query,
                compute=lambda: store.aggregate(
                    entity,
                    active,
                    scope,
                    aggregate=aggregate_name,
                    value_field=value_field,
                    group_by=group_by,
                    series_field=series_field,
                    sort_by=sort_by,
                    sort_direction=sort_direction,
                    include_total=include_total,
                    limit=limit,
                    filters=filters,
                    group_interval=group_interval,
                ),
            )
        except AnalyticsQueryTimeout as error:
            raise HTTPException(status_code=504, detail=str(error)) from error
        except RecordValidationError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        except PermissionDenied as error:
            raise HTTPException(status_code=403, detail=str(error)) from error

        definition = blueprint.entity(entity)
        assert definition is not None
        field = next((item for item in definition.fields if item.name == group_by), None)
        group_label = (field.label or field.name) if field is not None else group_by
        interval_label = {"month": "miesiąc", "quarter": "kwartał", "year": "rok"}.get(
            group_interval
        )
        if interval_label is not None:
            group_label = f"{group_label} ({interval_label})"
        series_definition = next(
            (item for item in definition.fields if item.name == series_field), None
        ) if series_field is not None else None
        series_label = (
            (series_definition.label or series_definition.name)
            if series_definition
            else None
        )
        aggregate_label = {
            "count": "Liczba rekordów",
            "sum": "Suma",
            "avg": "Średnia",
            "min": "Minimum",
            "max": "Maksimum",
        }[aggregate_name]
        pdf_context: dict[str, Any] = {}
        if file_format == "pdf":
            # XLSX keeps its historical layout; the PDF adds a heading and timestamp.
            pdf_context = {
                "title": f"{definition.label or definition.name}: {aggregate_label}",
                "generated_at": datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"),
            }
        return _grouped_report_download(
            file_format,
            result["groups"],
            filename="raport",
            group_label=group_label,
            aggregate_label=aggregate_label,
            series_label=series_label,
            total_value=result.get("total"),
            include_total=include_total,
            **pdf_context,
        )

    @router.get("/analytics/{entity}/comparison")
    def compare_aggregate_periods(
        entity: str,
        response: Response,
        active: RuntimePrincipal = principal,
        aggregate_name: Literal["count", "sum", "avg", "min", "max"] = Query(
            default="count", alias="aggregate"
        ),
        value_field: str | None = Query(default=None, max_length=63),
        date_field: str = Query(min_length=1, max_length=63),
        window_days: int = Query(default=30, ge=1, le=366),
        timezone_name: str = Query(default="UTC", alias="timezone", min_length=1, max_length=64),
        filter_values: Annotated[list[str] | None, Query(alias="filter")] = None,
    ) -> dict[str, Any]:
        """Compare adjacent, equal local-time windows in one SQL statement."""
        _entity_or_404(blueprint, entity)
        definition = blueprint.entity(entity)
        assert definition is not None
        scope = _scope(blueprint, active, entity, Action.READ)
        field = next((item for item in definition.fields if item.name == date_field), None)
        if field is None or field.type not in {FieldType.DATE, FieldType.DATETIME}:
            raise HTTPException(
                status_code=422, detail="Porównanie wymaga pola daty lub daty i czasu."
            )
        date_only = field.type is FieldType.DATE
        try:
            filters = parse_analytics_filters(filter_values)
            windows = comparison_windows(
                now=_analytics_now_utc(),
                days=window_days,
                timezone_name=timezone_name,
                date_only=date_only,
            )
            query = {
                "entity": entity,
                "aggregate": aggregate_name,
                "value_field": value_field,
                "date_field": date_field,
                "window_days": window_days,
                "timezone": windows.timezone,
                "current_start": windows.current_start.isoformat(),
                "current_end": windows.current_end.isoformat(),
                "previous_start": windows.previous_start.isoformat(),
                "previous_end": windows.previous_end.isoformat(),
                "filters": [item.model_dump(mode="json") for item in filters],
            }
            values = cached_analytics_result(
                entity=entity,
                active=active,
                scope=scope,
                query=query,
                compute=lambda: store.aggregate_comparison(
                    entity,
                    active,
                    scope,
                    aggregate=aggregate_name,
                    value_field=value_field,
                    date_field=date_field,
                    current_start=windows.current_start,
                    current_end=windows.current_end,
                    previous_start=windows.previous_start,
                    previous_end=windows.previous_end,
                    filters=filters,
                ),
            )
            change, change_percent = comparison_change(
                values["current"], values["previous"]
            )
            response.headers["Cache-Control"] = "no-store"
            return {
                "entity": entity,
                "aggregate": aggregate_name,
                "value_field": value_field,
                "date_field": date_field,
                "window_days": window_days,
                "timezone": windows.timezone,
                "current_period": {
                    "start": windows.current_start.isoformat(),
                    "end_exclusive": windows.current_end.isoformat(),
                },
                "previous_period": {
                    "start": windows.previous_start.isoformat(),
                    "end_exclusive": windows.previous_end.isoformat(),
                },
                **values,
                "change": change,
                "change_percent": change_percent,
            }
        except AnalyticsQueryTimeout as error:
            raise HTTPException(status_code=504, detail=str(error)) from error
        except (AnalyticsWindowError, RecordValidationError) as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        except PermissionDenied as error:
            raise HTTPException(status_code=403, detail=str(error)) from error

    @router.get("/analytics/{entity}/formula")
    def computed_metric(
        entity: str,
        response: Response,
        active: RuntimePrincipal = principal,
        operator: Literal["add", "subtract", "multiply", "divide", "percent"] = Query(),
        left_aggregate: Literal["count", "sum", "avg", "min", "max"] = Query(default="count"),
        left_field: str | None = Query(default=None, max_length=63),
        right_aggregate: Literal["count", "sum", "avg", "min", "max"] = Query(default="count"),
        right_field: str | None = Query(default=None, max_length=63),
        scale: int = Query(default=2, ge=0, le=10),
        filter_values: Annotated[list[str] | None, Query(alias="filter")] = None,
    ) -> dict[str, Any]:
        """Compute ``left <operator> right`` from two aggregates of one entity.

        Both operands come from one SQL statement (one snapshot) with the same
        caller scope and analytics filters; only enum operators and Blueprint
        field names are accepted, never an expression.
        """
        _entity_or_404(blueprint, entity)
        scope = _scope(blueprint, active, entity, Action.READ)
        try:
            filters = parse_analytics_filters(filter_values)
            query = {
                "entity": entity,
                "operator": operator,
                "scale": scale,
                "left": {"aggregate": left_aggregate, "field": left_field},
                "right": {"aggregate": right_aggregate, "field": right_field},
                "filters": [item.model_dump(mode="json") for item in filters],
            }
            operands_result = cached_analytics_result(
                entity=entity,
                active=active,
                scope=scope,
                query=query,
                compute=lambda: dict(
                    zip(
                        ("left", "right"),
                        store.aggregate_pair(
                            entity,
                            active,
                            scope,
                            left=(left_aggregate, left_field),
                            right=(right_aggregate, right_field),
                            filters=filters,
                        ),
                        strict=True,
                    )
                ),
            )
            left_value = operands_result["left"]
            right_value = operands_result["right"]
            operands = {
                "left": {
                    "aggregate": left_aggregate,
                    "value_field": left_field,
                    "value": left_value,
                },
                "right": {
                    "aggregate": right_aggregate,
                    "value_field": right_field,
                    "value": right_value,
                },
            }
            value, reason = formula_value(
                operator, operands["left"]["value"], operands["right"]["value"], scale=scale
            )
            response.headers["Cache-Control"] = "no-store"
            return {
                "entity": entity,
                "operator": operator,
                "scale": scale,
                "filter_count": len(filters),
                "left": operands["left"],
                "right": operands["right"],
                "value": value,
                "undefined_reason": reason,
            }
        except AnalyticsQueryTimeout as error:
            raise HTTPException(status_code=504, detail=str(error)) from error
        except (AnalyticsWindowError, RecordValidationError) as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        except PermissionDenied as error:
            raise HTTPException(status_code=403, detail=str(error)) from error

    @router.get("/{entity}")
    def list_records(
        entity: str,
        response: Response,
        active: RuntimePrincipal = principal,
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
        search: str | None = Query(default=None, max_length=200),
        search_field: Annotated[list[str] | None, Query()] = None,
        filter_field: str | None = Query(default=None),
        filter_operator: Literal["contains", "equals"] = Query(default="contains"),
        filter_value: str | None = Query(default=None, max_length=1000),
        filter_values: Annotated[list[str] | None, Query(alias="filter")] = None,
        sort_field: str | None = Query(default=None),
        sort_order: Literal["asc", "desc"] = Query(default="asc"),
        record_ids: Annotated[list[int] | None, Query(alias="record_id")] = None,
    ) -> list[dict[str, Any]]:
        _entity_or_404(blueprint, entity)
        scope = _scope(blueprint, active, entity, Action.READ)
        if record_ids is not None and len(record_ids) > 200:
            raise HTTPException(status_code=422, detail="Wyszukiwanie rekordów przekracza limit.")
        try:
            analytics_filters = parse_analytics_filters(filter_values)
            records, total = store.query(
                entity,
                active,
                scope,
                limit=limit,
                offset=offset,
                search=search,
                search_fields=search_field,
                filter_field=filter_field,
                filter_operator=filter_operator,
                filter_value=filter_value,
                analytics_filters=analytics_filters,
                sort_field=sort_field,
                sort_order=sort_order,
                record_ids=record_ids,
            )
            response.headers["X-Total-Count"] = str(total)
            return records
        except RecordValidationError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        except PermissionDenied as error:
            raise HTTPException(status_code=403, detail=str(error)) from error

    @router.get("/{entity}/export")
    def export_records(
        entity: str,
        file_format: Literal["csv", "json", "xlsx"] = Query(default="csv", alias="format"),
        active: RuntimePrincipal = principal,
    ) -> StreamingResponse:
        _entity_or_404(blueprint, entity)
        scope = _scope(blueprint, active, entity, Action.READ)
        if scope is Scope.OWN and active.user_id is None:
            raise HTTPException(
                status_code=403,
                detail="Uprawnienie own wymaga identyfikatora użytkownika.",
            )
        try:
            first_page, total = store.query(entity, active, scope, limit=500, offset=0)
        except RecordValidationError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        if total > MAX_EXPORT_ROWS:
            raise HTTPException(
                status_code=413,
                detail=f"Eksport przekracza limit {MAX_EXPORT_ROWS} rekordów.",
            )

        def all_records():
            yield from first_page
            offset = len(first_page)
            while offset < total:
                page, _ = store.query(
                    entity,
                    active,
                    scope,
                    limit=min(500, total - offset),
                    offset=offset,
                )
                if not page:
                    break
                yield from page
                offset += len(page)

        entity_definition = blueprint.entity(entity)
        assert entity_definition is not None
        filename = f"{entity}.{file_format}"
        if file_format == "csv":
            content = export_csv(all_records(), entity_definition)
            media_type = "text/csv; charset=utf-8"
        elif file_format == "json":
            content = export_json(all_records(), entity_definition)
            media_type = "application/json"
        else:
            content = export_xlsx(all_records(), entity_definition)
            media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        return StreamingResponse(
            content,
            media_type=media_type,
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "no-store",
            },
        )

    async def read_import_body(request: Request) -> bytes:
        raw = bytearray()
        async for chunk in request.stream():
            raw.extend(chunk)
            if len(raw) > MAX_IMPORT_BYTES:
                raise HTTPException(status_code=413, detail="Plik importu przekracza limit 2 MiB.")
        return bytes(raw)

    def parse_import_mapping(raw_mapping: str) -> dict[str, str]:
        if len(raw_mapping.encode("utf-8")) > MAX_IMPORT_MAPPING_BYTES:
            raise HTTPException(status_code=413, detail="Mapowanie importu przekracza limit.")
        def mapping_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
            result: dict[str, Any] = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError("powtórzony klucz")
                result[key] = value
            return result

        try:
            mapping = json.loads(raw_mapping, object_pairs_hook=mapping_object)
        except (json.JSONDecodeError, RecursionError, ValueError) as error:
            raise HTTPException(
                status_code=422, detail="Mapowanie importu musi być JSON."
            ) from error
        if not isinstance(mapping, dict) or len(mapping) > 100:
            raise HTTPException(status_code=422, detail="Mapowanie importu jest nieprawidłowe.")
        return mapping

    async def prepare_import_request(
        entity_name: str,
        request: Request,
        file_format: Literal["csv", "json", "xlsx"],
        raw_mapping: str,
        active: RuntimePrincipal,
    ) -> dict[str, Any]:
        _entity_or_404(blueprint, entity_name)
        scope = _scope(blueprint, active, entity_name, Action.CREATE)
        if scope is Scope.OWN and active.user_id is None:
            raise HTTPException(
                status_code=403,
                detail="Uprawnienie own wymaga identyfikatora użytkownika.",
            )
        raw = await read_import_body(request)
        mapping = parse_import_mapping(raw_mapping)
        entity_definition = blueprint.entity(entity_name)
        assert entity_definition is not None
        content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        expected_content_type = {
            "csv": "text/csv",
            "json": "application/json",
            "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        }[file_format]
        if content_type != expected_content_type:
            raise HTTPException(
                status_code=415,
                detail=(
                    f"Dla formatu {file_format} wymagany jest Content-Type "
                    f"{expected_content_type}."
                ),
            )
        try:
            return prepare_import(
                raw, file_format, mapping, entity_definition, store, active
            )
        except DataTransferError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error

    @router.post("/{entity}/import/preview")
    async def preview_import(
        entity: str,
        request: Request,
        file_format: Literal["csv", "json", "xlsx"] = Query(alias="format"),
        mapping: str = Query(min_length=2, max_length=MAX_IMPORT_MAPPING_BYTES),
        active: RuntimePrincipal = principal,
    ) -> dict[str, Any]:
        result = await prepare_import_request(entity, request, file_format, mapping, active)
        return {key: value for key, value in result.items() if key != "rows"}

    @router.get("/{entity}/import/status")
    def import_workflow_status(
        entity: str,
        response: Response,
        idempotency_key: str = Header(
            alias="Idempotency-Key", min_length=1, max_length=128
        ),
        active: RuntimePrincipal = principal,
    ) -> dict[str, Any]:
        _entity_or_404(blueprint, entity)
        scope = _scope(blueprint, active, entity, Action.CREATE)
        if scope is Scope.OWN and active.user_id is None:
            raise HTTPException(
                status_code=403,
                detail="Uprawnienie own wymaga identyfikatora użytkownika.",
            )
        if not re.fullmatch(r"[A-Za-z0-9._~-]{1,128}", idempotency_key):
            raise HTTPException(
                status_code=422, detail="Klucz idempotencji ma nieprawidłowy format."
            )
        receipt = lookup_import_workflow_status(
            config.engine,
            principal_hash=hash_principal(active),
            key_hash=hash_idempotency_key(idempotency_key),
            entity=entity,
        )
        if receipt is None:
            raise HTTPException(status_code=404, detail="Nie znaleziono statusu importu.")
        response.headers["Cache-Control"] = "no-store"
        return receipt

    @router.post("/{entity}/import/columns")
    async def inspect_import_columns(
        entity: str,
        request: Request,
        file_format: Literal["xlsx"] = Query(alias="format"),
        active: RuntimePrincipal = principal,
    ) -> dict[str, Any]:
        _entity_or_404(blueprint, entity)
        scope = _scope(blueprint, active, entity, Action.CREATE)
        if scope is Scope.OWN and active.user_id is None:
            raise HTTPException(
                status_code=403,
                detail="Uprawnienie own wymaga identyfikatora użytkownika.",
            )
        content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if content_type != "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet":
            raise HTTPException(
                status_code=415,
                detail="Dla XLSX wymagany jest poprawny Content-Type.",
            )
        try:
            columns, rows = source_columns(await read_import_body(request), file_format)
        except DataTransferError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        return {"columns": columns, "total_rows": len(rows)}

    @router.post("/{entity}/import/commit")
    async def commit_import(
        entity: str,
        request: Request,
        response: Response,
        file_format: Literal["csv", "json", "xlsx"] = Query(alias="format"),
        mapping: str = Query(min_length=2, max_length=MAX_IMPORT_MAPPING_BYTES),
        expected_digest: str = Query(min_length=64, max_length=64),
        trigger_workflows: bool = Query(default=False),
        idempotency_key: str | None = Header(
            default=None, alias="Idempotency-Key", max_length=128
        ),
        active: RuntimePrincipal = principal,
    ) -> dict[str, Any]:
        if not re.fullmatch(r"[0-9a-f]{64}", expected_digest):
            raise HTTPException(
                status_code=422, detail="Identyfikator podglądu jest nieprawidłowy."
            )
        if idempotency_key is not None and not re.fullmatch(
            r"[A-Za-z0-9._~-]{1,128}", idempotency_key
        ):
            raise HTTPException(
                status_code=422, detail="Klucz idempotencji ma nieprawidłowy format."
            )
        if trigger_workflows and idempotency_key is None:
            raise HTTPException(
                status_code=422,
                detail="Uruchomienie workflow wymaga klucza Idempotency-Key.",
            )
        result = await prepare_import_request(entity, request, file_format, mapping, active)
        if not hmac.compare_digest(result["digest"], expected_digest):
            raise HTTPException(
                status_code=409,
                detail="Plik lub mapowanie zmieniło się od podglądu. Wykonaj podgląd ponownie.",
            )

        principal_hash = key_hash = request_hash = None
        if idempotency_key is not None:
            try:
                mapping_value = json.loads(mapping)
            except json.JSONDecodeError as error:
                raise HTTPException(
                    status_code=422, detail="Mapowanie importu jest nieprawidłowe."
                ) from error
            if not isinstance(mapping_value, dict) or not all(
                isinstance(source, str) and isinstance(target, str)
                for source, target in mapping_value.items()
            ):
                raise HTTPException(status_code=422, detail="Mapowanie importu jest nieprawidłowe.")
            principal_hash = hash_principal(active)
            key_hash = hash_idempotency_key(idempotency_key)
            request_hash = hash_import_request(
                entity=entity,
                file_format=file_format,
                digest=result["digest"],
                mapping=mapping_value,
                trigger_workflows=trigger_workflows,
            )
            try:
                previous = lookup_import_receipt(
                    config.engine,
                    principal_hash=principal_hash,
                    key_hash=key_hash,
                    request_hash=request_hash,
                )
            except ImportIdempotencyConflict as error:
                raise HTTPException(status_code=409, detail=str(error)) from error
            except ImportIdempotencyPending as error:
                raise HTTPException(status_code=409, detail=str(error)) from error
            if previous is not None:
                response.headers["Idempotency-Replayed"] = "true"
                return public_import_response(previous)

        if result["invalid_rows"]:
            raise HTTPException(
                status_code=422,
                detail={
                    "message": (
                        "Import zawiera błędne lub zduplikowane wiersze; "
                        "nie zapisano żadnych danych."
                    ),
                    "invalid_rows": result["invalid_rows"],
                    "errors": result["errors"],
                    "errors_truncated": result["errors_truncated"],
                },
            )
        if trigger_workflows and result["total_rows"] > 100:
            raise HTTPException(
                status_code=422,
                detail="Przy uruchamianiu workflow limit importu wynosi 100 rekordów.",
            )
        receipt = None
        try:
            if idempotency_key is None:
                created = store.create_many(entity, result["rows"], active)
            else:
                assert (
                    principal_hash is not None
                    and key_hash is not None
                    and request_hash is not None
                )
                receipt = commit_import_idempotently(
                    config.engine,
                    store,
                    entity=entity,
                    rows=result["rows"],
                    principal=active,
                    principal_hash=principal_hash,
                    key_hash=key_hash,
                    request_hash=request_hash,
                    trigger_workflows=trigger_workflows,
                )
                if receipt.replayed:
                    response.headers["Idempotency-Replayed"] = "true"
                    return public_import_response(receipt.response)
                created = receipt.created_records
        except RecordValidationError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        except IntegrityError as error:
            raise HTTPException(
                status_code=409,
                detail="Import narusza ograniczenia encji; transakcja została wycofana.",
            ) from error
        except ImportIdempotencyConflict as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        except ImportIdempotencyPending as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        except ImportIdempotencyCapacityError as error:
            raise HTTPException(status_code=503, detail=str(error)) from error
        except ImportWorkflowOutboxCapacityError as error:
            raise HTTPException(status_code=503, detail=str(error)) from error

        if receipt is not None:
            return public_import_response(receipt.response)
        return {
            "created": len(created),
            "workflows_requested": False,
            "workflow_runs": {"success": 0, "failed": 0},
        }

    @router.post("/{entity}", status_code=status.HTTP_201_CREATED)
    def create_record(
        entity: str,
        payload: Annotated[dict[str, Any], Body()],
        active: RuntimePrincipal = principal,
    ) -> dict[str, Any]:
        _entity_or_404(blueprint, entity)
        scope = _scope(blueprint, active, entity, Action.CREATE)
        if scope is Scope.OWN and active.user_id is None:
            raise HTTPException(
                status_code=403,
                detail="Uprawnienie own wymaga identyfikatora użytkownika.",
            )
        try:
            return store.create(entity, payload, active)
        except RecordValidationError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        except IntegrityError as error:
            raise HTTPException(
                status_code=409,
                detail="Rekord narusza ograniczenia modelu danych.",
            ) from error

    @router.get("/{entity}/{record_id}")
    def get_record(
        entity: str,
        record_id: int,
        active: RuntimePrincipal = principal,
    ) -> dict[str, Any]:
        _entity_or_404(blueprint, entity)
        scope = _scope(blueprint, active, entity, Action.READ)
        try:
            return store.get(entity, record_id, active, scope)
        except (RecordNotFound, PermissionDenied) as error:
            raise _not_found(error) from error

    @router.get("/{entity}/{record_id}/history")
    def record_history(
        entity: str,
        record_id: int,
        response: Response,
        limit: Annotated[int, Query(ge=1, le=100)] = 50,
        offset: Annotated[int, Query(ge=0, le=5000)] = 0,
        active: RuntimePrincipal = principal,
    ) -> list[dict[str, Any]]:
        _entity_or_404(blueprint, entity)
        scope = _scope(blueprint, active, entity, Action.READ)
        try:
            entries, total = store.history(
                entity, record_id, active, scope, limit=limit, offset=offset
            )
        except (RecordNotFound, PermissionDenied) as error:
            raise _not_found(error) from error
        response.headers["X-Total-Count"] = str(total)
        return entries

    @router.get("/{entity}/{record_id}/timeline")
    def get_record_timeline(
        entity: str,
        record_id: Annotated[int, PathParam(ge=1, lt=2**31)],
        related_entity: Annotated[str, Query(max_length=63)],
        relation_field: Annotated[str, Query(max_length=63)],
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
        cursor: Annotated[str | None, Query(max_length=128)] = None,
        active: RuntimePrincipal = principal,
    ) -> dict[str, Any]:
        _entity_or_404(blueprint, entity)
        _entity_or_404(blueprint, related_entity)
        parent_scope = _scope(blueprint, active, entity, Action.READ)
        related_scope = _scope(blueprint, active, related_entity, Action.READ)
        try:
            return record_timeline(
                store,
                entity,
                record_id,
                related_entity,
                relation_field,
                principal=active,
                parent_scope=parent_scope,
                related_scope=related_scope,
                limit=limit,
                cursor=cursor,
            )
        except RecordValidationError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        except PermissionDenied as error:
            raise _not_found(error) from error

    @router.patch("/{entity}/{record_id}")
    def update_record(
        entity: str,
        record_id: int,
        payload: Annotated[dict[str, Any], Body()],
        active: RuntimePrincipal = principal,
    ) -> dict[str, Any]:
        _entity_or_404(blueprint, entity)
        scope = _scope(blueprint, active, entity, Action.UPDATE)
        try:
            return store.update(entity, record_id, payload, active, scope)
        except RecordValidationError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        except (RecordNotFound, PermissionDenied) as error:
            raise _not_found(error) from error
        except IntegrityError as error:
            raise HTTPException(
                status_code=409,
                detail="Rekord narusza ograniczenia modelu danych.",
            ) from error

    @router.delete("/{entity}/{record_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_record(
        entity: str,
        record_id: int,
        active: RuntimePrincipal = principal,
    ) -> Response:
        _entity_or_404(blueprint, entity)
        scope = _scope(blueprint, active, entity, Action.DELETE)
        try:
            store.delete(entity, record_id, active, scope)
        except (RecordNotFound, PermissionDenied) as error:
            raise _not_found(error) from error
        except IntegrityError as error:
            raise HTTPException(
                status_code=409,
                detail="Rekord jest używany przez inną encję i nie może zostać usunięty.",
            ) from error
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @router.post("/workflows/{workflow_id}/run")
    async def run_workflow(
        workflow_id: str,
        request: Request,
        active: RuntimePrincipal = principal,
    ) -> dict[str, Any]:
        role = next((item for item in blueprint.roles if item.name == active.role), None)
        if role is None or not role.admin:
            raise HTTPException(
                status_code=403, detail="Workflow może ręcznie uruchomić administrator."
            )
        workflow = next(
            (item for item in blueprint.workflows if item.id == workflow_id), None
        )
        if workflow is None or not workflow.enabled or workflow.trigger.event != "manual":
            raise HTTPException(status_code=404, detail="Nie znaleziono aktywnego workflow manual.")
        raw_body = bytearray()
        async for chunk in request.stream():
            raw_body.extend(chunk)
            if len(raw_body) > MAX_MANUAL_WORKFLOW_BODY_BYTES:
                raise HTTPException(
                    status_code=413, detail="Dane wejściowe workflow przekraczają limit."
                )
        if (
            raw_body
            and request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
            != "application/json"
        ):
            raise HTTPException(
                status_code=415, detail="Dane wejściowe workflow muszą być w formacie JSON."
            )
        parameters = _manual_workflow_parameters(bytes(raw_body), workflow)
        result = workflows.dispatch(
            "manual",
            None,
            None,
            active,
            workflow_id=workflow_id,
            trigger_params=parameters,
            durable=True,
        )
        return result[0] if result else {"workflow_id": workflow_id, "status": "skipped"}

    return router


def prepare_runtime(config: RuntimeConfig) -> None:
    """Applies Blueprint schema migrations before Runtime starts serving."""
    apply_schema(
        config.engine,
        config.effective_blueprint,
        allow_legacy_runtime_patterns=config.allow_legacy_runtime_patterns,
    )
    ensure_workflow_log_table(config.engine)
    if config.auth_manager is not None:
        config.auth_manager.ensure_schema()
