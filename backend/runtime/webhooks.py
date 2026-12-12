"""Authenticated inbound webhooks backed by the Runtime workflow queue.

Webhook secrets are host configuration and never belong in an App Blueprint.
Only digests and queue metadata are retained in the delivery ledger.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import os
import re
import stat
from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, SecretStr
from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    Integer,
    MetaData,
    String,
    Table,
    delete,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import Connection, Engine

from core.blueprint import IDENTIFIER, Blueprint, Workflow
from runtime.workflow_queue import WorkflowJobQueue

WEBHOOK_RECEIPT_TABLE = "business_studio_webhook_receipts"
WEBHOOK_RATE_TABLE = "business_studio_webhook_rate_windows"
MAX_WEBHOOK_BODY_BYTES = 1_048_576
MAX_WEBHOOK_IDEMPOTENCY_KEY_CHARS = 128
MAX_WEBHOOK_CONFIG_BYTES = 65_536
WEBHOOK_RECEIPT_RETENTION_DAYS = 30
_DELIVERY_KEY = re.compile(r"^[A-Za-z0-9._~:-]{1,128}$")
_SIGNATURE = re.compile(r"^sha256=([0-9a-f]{64})$")
_IDENTIFIER = re.compile(IDENTIFIER)

_metadata = MetaData()
_receipts = Table(
    WEBHOOK_RECEIPT_TABLE,
    _metadata,
    Column("webhook_id", String(63), primary_key=True),
    Column("delivery_hash", String(64), primary_key=True),
    Column("body_hash", String(64), nullable=False),
    Column("job_id", Integer, nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
)
_rate_windows = Table(
    WEBHOOK_RATE_TABLE,
    _metadata,
    Column("webhook_id", String(63), primary_key=True),
    Column("window_start", DateTime(timezone=True), primary_key=True),
    Column("request_count", Integer, nullable=False),
    CheckConstraint("request_count >= 1"),
)


class InboundWebhookConfig(BaseModel):
    """Secret material and server-owned limits for one webhook ID.

    During a controlled rotation (#247) ``previous_secret`` is also accepted until
    ``previous_secret_expires_at``; the overlap is bounded when the file is loaded.
    """

    model_config = ConfigDict(extra="forbid", strict=True)

    secret: SecretStr = Field(min_length=32, max_length=512)
    timestamp_tolerance_seconds: int = Field(default=300, ge=30, le=3600)
    rate_limit_per_minute: int = Field(default=120, ge=1, le=600)
    previous_secret: SecretStr | None = Field(default=None, min_length=32, max_length=512)
    previous_secret_expires_at: datetime | None = None

    def signing_secrets(self, now: datetime) -> list[bytes]:
        """Secrets accepted at ``now``: the current one, then a still valid previous one."""
        secrets = [self.secret.get_secret_value().encode("utf-8")]
        if (
            self.previous_secret is not None
            and self.previous_secret_expires_at is not None
            and now < self.previous_secret_expires_at
        ):
            secrets.append(self.previous_secret.get_secret_value().encode("utf-8"))
        return secrets


WEBHOOK_CONFIG_FORMAT_VERSION = 2
MAX_WEBHOOK_SECRET_OVERLAP = timedelta(days=7)


def _rotation_config(value: object, now: datetime) -> InboundWebhookConfig:
    """Validate one version-2 entry; the strict model rejects anything but ISO strings."""
    if not isinstance(value, dict):
        raise ValueError("Niepoprawny wpis webhooka.")
    entry = dict(value)
    expires = entry.get("previous_secret_expires_at")
    if expires is not None:
        if not isinstance(expires, str) or len(expires) > 40:
            raise ValueError("Niepoprawny termin wygaśnięcia poprzedniego sekretu.")
        parsed = datetime.fromisoformat(expires)
        if parsed.tzinfo is None:
            raise ValueError("Termin wygaśnięcia poprzedniego sekretu wymaga strefy czasowej.")
        entry["previous_secret_expires_at"] = parsed.astimezone(UTC)
    config = InboundWebhookConfig.model_validate(entry)
    previous = config.previous_secret
    expires_at = config.previous_secret_expires_at
    if (previous is None) != (expires_at is None):
        raise ValueError("Poprzedni sekret wymaga terminu wygaśnięcia i odwrotnie.")
    if previous is not None and hmac.compare_digest(
        previous.get_secret_value().encode("utf-8"),
        config.secret.get_secret_value().encode("utf-8"),
    ):
        raise ValueError("Poprzedni sekret musi różnić się od bieżącego.")
    if expires_at is not None and expires_at > now + MAX_WEBHOOK_SECRET_OVERLAP:
        raise ValueError("Okres nakładania sekretów może trwać najwyżej 7 dni.")
    return config


def parse_inbound_webhook_configs(
    parsed: object, *, now: datetime | None = None
) -> dict[str, InboundWebhookConfig]:
    """Accept the original mapping format or the versioned rotation format.

    Original: ``{"<webhook_id>": {"secret": ..., limits}}`` (no rotation fields).
    Version 2: ``{"format_version": 2, "webhooks": {"<webhook_id>": {..., optional
    "previous_secret" and "previous_secret_expires_at"}}}``.
    """
    current = now or datetime.now(UTC)
    if not isinstance(parsed, dict):
        raise ValueError("Niepoprawny dokument konfiguracji.")
    # A webhook may itself be called "format_version" in the original format; only a
    # non-object value marks the versioned document.
    if "format_version" in parsed and not isinstance(parsed["format_version"], dict):
        if set(parsed) != {"format_version", "webhooks"}:
            raise ValueError("Nieznane pola dokumentu konfiguracji.")
        version = parsed["format_version"]
        if type(version) is not int or version != WEBHOOK_CONFIG_FORMAT_VERSION:
            raise ValueError("Nieobsługiwana wersja formatu konfiguracji.")
        entries = parsed["webhooks"]
        if not isinstance(entries, dict):
            raise ValueError("Niepoprawna lista webhooków.")
        build = lambda value: _rotation_config(value, current)  # noqa: E731
    else:
        entries = parsed
        build = None
    if len(entries) > 100:
        raise ValueError("Niepoprawny dokument konfiguracji.")
    configs: dict[str, InboundWebhookConfig] = {}
    for webhook_id, value in entries.items():
        if not isinstance(webhook_id, str) or not _IDENTIFIER.fullmatch(webhook_id):
            raise ValueError("Niepoprawny identyfikator.")
        if build is None:
            if isinstance(value, dict) and (
                "previous_secret" in value or "previous_secret_expires_at" in value
            ):
                raise ValueError("Rotacja sekretów wymaga formatu w wersji 2.")
            configs[webhook_id] = InboundWebhookConfig.model_validate(value)
        else:
            configs[webhook_id] = build(value)
    return configs


class WebhookRequestError(ValueError):
    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Powtórzony klucz JSON.")
        result[key] = value
    return result


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"Niedozwolona stała JSON: {value}.")


def is_public_webhook_request(method: str, path: str) -> bool:
    """Match only the single unauthenticated POST route protected by HMAC."""
    parts = path.split("/")
    return (
        method.upper() == "POST"
        and len(parts) == 5
        and parts[1:4] == ["api", "runtime", "webhooks"]
        and bool(_IDENTIFIER.fullmatch(parts[4]))
    )


def _dialect_insert(connection: Connection, table: Table):
    if connection.dialect.name == "postgresql":
        return postgres_insert(table)
    if connection.dialect.name == "sqlite":
        return sqlite_insert(table)
    raise RuntimeError("Webhooki wymagają bazy PostgreSQL lub SQLite Runtime.")


def load_inbound_webhook_configs(
    path: Path | None, *, config_root: Path | None = None
) -> dict[str, InboundWebhookConfig]:
    """Read an optional private JSON file; never log its contents or validation errors."""
    if path is None:
        return {}
    try:
        if path.is_symlink():
            raise ValueError("Plik nie może być dowiązaniem symbolicznym.")
        resolved = path.resolve()
        if config_root is not None and resolved.parent != config_root.resolve():
            raise ValueError("Plik musi znajdować się w katalogu config Runtime.")
        info = resolved.stat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_WEBHOOK_CONFIG_BYTES:
            raise ValueError("Niepoprawny typ lub rozmiar pliku.")
        if os.name != "nt" and (stat.S_IMODE(info.st_mode) != 0o640 or info.st_gid == 0):
            raise ValueError("Plik musi mieć uprawnienia 0640 i prywatną grupę.")
        raw = resolved.read_bytes()
        parsed = json.loads(
            raw,
            object_pairs_hook=_unique_object,
            parse_constant=_reject_json_constant,
        )
        return parse_inbound_webhook_configs(parsed)
    except Exception as error:
        raise RuntimeError("Nie można bezpiecznie odczytać konfiguracji webhooków.") from error


class InboundWebhookReceiver:
    def __init__(
        self,
        blueprint: Blueprint,
        engine: Engine,
        queue: WorkflowJobQueue,
        configs: Mapping[str, InboundWebhookConfig],
    ) -> None:
        self.blueprint = blueprint
        self.engine = engine
        self.queue = queue
        self.configs = dict(configs)
        _metadata.create_all(engine, checkfirst=True)

        configured_workflows = {
            workflow.trigger.webhook_id: workflow
            for workflow in blueprint.workflows
            if workflow.enabled
            and workflow.trigger.event == "webhook"
            and workflow.trigger.webhook_id is not None
        }
        if len(configured_workflows) != sum(
            1
            for workflow in blueprint.workflows
            if workflow.enabled and workflow.trigger.event == "webhook"
        ):
            raise RuntimeError(
                "Identyfikator webhooka jest przypisany do więcej niż jednego workflow."
            )
        if set(self.configs) - set(configured_workflows):
            raise RuntimeError("Konfiguracja wskazuje nieznany lub wyłączony webhook.")
        self.workflows = configured_workflows

    def receive(
        self,
        webhook_id: str,
        *,
        raw_body: bytes,
        timestamp_header: str,
        signature_header: str,
        idempotency_key: str,
        now: datetime | None = None,
    ) -> dict[str, int | bool]:
        workflow = self.workflows.get(webhook_id)
        config = self.configs.get(webhook_id)
        if workflow is None or config is None or workflow.run_as_role is None:
            raise WebhookRequestError(404, "Nie znaleziono aktywnego webhooka.")
        if len(raw_body) > MAX_WEBHOOK_BODY_BYTES:
            raise WebhookRequestError(413, "Treść webhooka przekracza limit 1 MiB.")
        if not isinstance(idempotency_key, str) or not _DELIVERY_KEY.fullmatch(idempotency_key):
            raise WebhookRequestError(400, "Brakuje prawidłowego klucza Idempotency-Key.")
        if (
            not isinstance(timestamp_header, str)
            or len(timestamp_header) > 12
            or not timestamp_header.isascii()
            or not timestamp_header.isdigit()
        ):
            raise WebhookRequestError(401, "Nieprawidłowy podpis webhooka.")
        match = _SIGNATURE.fullmatch(signature_header or "")
        if match is None:
            raise WebhookRequestError(401, "Nieprawidłowy podpis webhooka.")
        try:
            timestamp = int(timestamp_header)
        except ValueError as error:
            raise WebhookRequestError(401, "Nieprawidłowy podpis webhooka.") from error
        current = now or datetime.now(UTC)
        if current.tzinfo is None:
            current = current.replace(tzinfo=UTC)
        if abs(current.timestamp() - timestamp) > config.timestamp_tolerance_seconds:
            raise WebhookRequestError(401, "Podpis webhooka wygasł.")
        signed = (
            timestamp_header.encode("ascii")
            + b"."
            + idempotency_key.encode("ascii")
            + b"."
            + raw_body
        )
        # Every accepted secret is checked (no early exit), so timing does not reveal
        # whether a request matched the current or the previous secret.
        matches = [
            hmac.compare_digest(
                hmac.new(secret, signed, hashlib.sha256).hexdigest(), match.group(1)
            )
            for secret in config.signing_secrets(current)
        ]
        if not any(matches):
            raise WebhookRequestError(401, "Nieprawidłowy podpis webhooka.")

        try:
            decoded_body = raw_body.decode("utf-8")
            payload = json.loads(
                decoded_body,
                object_pairs_hook=_unique_object,
                parse_constant=_reject_json_constant,
            )
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError, RecursionError) as error:
            raise WebhookRequestError(400, "Treść webhooka musi być poprawnym JSON-em.") from error
        parameters = self._validate_parameters(payload, workflow)
        delivery_hash = hashlib.sha256(idempotency_key.encode("ascii")).hexdigest()
        body_hash = hashlib.sha256(raw_body).hexdigest()
        queue_key = f"webhook:{webhook_id}:{delivery_hash}"
        window_start = current.replace(second=0, microsecond=0)
        rate_limited = False
        result: dict[str, int | bool] | None = None
        request_error: WebhookRequestError | None = None

        with self.engine.begin() as connection:
            rate_statement = _dialect_insert(connection, _rate_windows).values(
                webhook_id=webhook_id,
                window_start=window_start,
                request_count=1,
            )
            rate_statement = rate_statement.on_conflict_do_update(
                index_elements=[_rate_windows.c.webhook_id, _rate_windows.c.window_start],
                set_={"request_count": _rate_windows.c.request_count + 1},
            )
            connection.execute(rate_statement)
            request_count = connection.execute(
                select(_rate_windows.c.request_count).where(
                    _rate_windows.c.webhook_id == webhook_id,
                    _rate_windows.c.window_start == window_start,
                )
            ).scalar_one()
            rate_limited = request_count > config.rate_limit_per_minute
            connection.execute(
                delete(_rate_windows).where(
                    _rate_windows.c.window_start < current - timedelta(hours=1)
                )
            )
            if not rate_limited:
                receipt_insert = (
                    _dialect_insert(connection, _receipts)
                    .values(
                        webhook_id=webhook_id,
                        delivery_hash=delivery_hash,
                        body_hash=body_hash,
                        job_id=None,
                        created_at=current,
                    )
                    .on_conflict_do_nothing(
                        index_elements=[_receipts.c.webhook_id, _receipts.c.delivery_hash]
                    )
                )
                inserted = connection.execute(receipt_insert)
                if inserted.rowcount != 1:
                    previous = (
                        connection.execute(
                            select(_receipts)
                            .where(
                                _receipts.c.webhook_id == webhook_id,
                                _receipts.c.delivery_hash == delivery_hash,
                            )
                            .with_for_update()
                        )
                        .mappings()
                        .one_or_none()
                    )
                    if previous is None or previous["job_id"] is None:
                        request_error = WebhookRequestError(
                            503, "Nie można potwierdzić dostarczenia webhooka."
                        )
                    elif not hmac.compare_digest(previous["body_hash"], body_hash):
                        request_error = WebhookRequestError(
                            409, "Klucz dostarczenia został już użyty z inną treścią."
                        )
                    else:
                        result = {"job_id": int(previous["job_id"]), "duplicate": True}
                else:
                    job_id = self.queue.enqueue(
                        connection,
                        event="webhook",
                        entity=webhook_id,
                        record=None,
                        role=workflow.run_as_role,
                        user_id=None,
                        workflow_ids=[workflow.id],
                        blueprint_fingerprint=self.queue_fingerprint,
                        idempotency_key=queue_key,
                        trigger_params=parameters,
                    )
                    if job_id is None:
                        raise RuntimeError("Kolejka nie zwróciła identyfikatora joba webhooka.")
                    connection.execute(
                        update(_receipts)
                        .where(
                            _receipts.c.webhook_id == webhook_id,
                            _receipts.c.delivery_hash == delivery_hash,
                        )
                        .values(job_id=job_id)
                    )
                    result = {"job_id": int(job_id), "duplicate": False}
                connection.execute(
                    delete(_receipts).where(
                        _receipts.c.created_at
                        < current - timedelta(days=WEBHOOK_RECEIPT_RETENTION_DAYS)
                    )
                )
        if rate_limited:
            raise WebhookRequestError(429, "Przekroczono limit webhooka; spróbuj ponownie później.")
        if request_error is not None:
            raise request_error
        if result is None:
            raise RuntimeError("Webhook nie zwrócił wyniku przyjęcia.")
        return result

    @property
    def queue_fingerprint(self) -> str:
        from runtime.schema import blueprint_fingerprint

        return blueprint_fingerprint(self.blueprint)

    @staticmethod
    def _validate_parameters(payload: Any, workflow: Workflow) -> dict[str, Any]:
        if not isinstance(payload, dict) or len(payload) > 25:
            raise WebhookRequestError(422, "Treść webhooka musi być obiektem z polami parametrów.")
        declared = {parameter.name: parameter for parameter in workflow.trigger.parameters}
        if set(payload) - declared.keys():
            raise WebhookRequestError(422, "Treść zawiera niezadeklarowane parametry.")
        missing = {
            parameter.name
            for parameter in workflow.trigger.parameters
            if parameter.required and parameter.name not in payload
        }
        if missing:
            raise WebhookRequestError(422, "Treść nie zawiera wszystkich wymaganych parametrów.")
        for name, value in payload.items():
            parameter = declared[name]
            if parameter.type == "text":
                valid = isinstance(value, str) and len(value) <= 5000
            elif parameter.type == "number":
                try:
                    valid = (
                        not isinstance(value, bool)
                        and isinstance(value, int | float)
                        and math.isfinite(value)
                    )
                except OverflowError:
                    valid = False
            elif parameter.type == "boolean":
                valid = isinstance(value, bool)
            else:
                try:
                    valid = (
                        isinstance(value, str) and date.fromisoformat(value).isoformat() == value
                    )
                except ValueError:
                    valid = False
            if not valid:
                raise WebhookRequestError(422, f"Parametr {name!r} ma niezgodny typ lub format.")
        return payload

    def list_deliveries(self, webhook_id: str, *, limit: int = 50) -> list[dict[str, Any]]:
        if webhook_id not in self.configs:
            raise WebhookRequestError(404, "Nie znaleziono aktywnego webhooka.")
        with self.engine.connect() as connection:
            rows = (
                connection.execute(
                    select(_receipts.c.job_id, _receipts.c.created_at)
                    .where(_receipts.c.webhook_id == webhook_id)
                    .order_by(_receipts.c.created_at.desc())
                    .limit(limit)
                )
                .mappings()
                .all()
            )
        job_ids = [int(row["job_id"]) for row in rows if row["job_id"] is not None]
        statuses = self.queue.job_statuses(job_ids)
        return [
            {
                "job_id": row["job_id"],
                "received_at": row["created_at"],
                "status": statuses.get(int(row["job_id"]), "expired"),
            }
            for row in rows
            if row["job_id"] is not None
        ]
