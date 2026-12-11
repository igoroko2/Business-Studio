"""Network-free email sink for isolated Runtime previews."""

from __future__ import annotations

import re
import uuid
from collections.abc import Callable, Iterable, Mapping

from core.integrations import IntegrationManifest
from runtime.permissions import RuntimePrincipal

MAX_EMAIL_RECIPIENT_LENGTH = 254
MAX_EMAIL_SUBJECT_LENGTH = 200
MAX_EMAIL_BODY_LENGTH = 100_000
_MAILBOX = re.compile(
    r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@"
    r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$"
)


class EmailIntegrationError(RuntimeError):
    """Safe-to-report preview email validation failure."""


def _validate_text_payload(payload: Mapping[str, object], definition) -> None:
    recipient = payload.get(definition.recipient_field)
    subject = payload.get(definition.subject_field)
    body = payload.get(definition.text_body_field)
    if not isinstance(recipient, str) or len(recipient) > MAX_EMAIL_RECIPIENT_LENGTH:
        raise EmailIntegrationError("Adres odbiorcy email jest niepoprawny.")
    if not _MAILBOX.fullmatch(recipient):
        raise EmailIntegrationError("Adres odbiorcy email jest niepoprawny.")
    if (
        not isinstance(subject, str)
        or not subject.strip()
        or len(subject) > MAX_EMAIL_SUBJECT_LENGTH
    ):
        raise EmailIntegrationError("Temat email jest pusty lub przekracza limit.")
    if any(ord(character) < 32 or ord(character) == 127 for character in subject):
        raise EmailIntegrationError("Temat email zawiera niedozwolone znaki sterujące.")
    if not isinstance(body, str) or len(body) > MAX_EMAIL_BODY_LENGTH:
        raise EmailIntegrationError("Treść email jest niepoprawna lub przekracza limit.")


def create_email_test_actions(
    manifests: Iterable[IntegrationManifest],
    enabled_test_connections: Iterable[str],
    *,
    include_deliverable: bool = False,
) -> dict[str, Callable[[dict[str, object], RuntimePrincipal], object]]:
    """Return preview-only action callbacks that never persist or transmit message content.

    The Studio host supplies the exact project/environment connection names that were
    verified by Connection Manager. No credential values are loaded into the preview
    process for this sink. With ``include_deliverable`` a test Runtime also routes
    production (SMTP) e-mail actions to this sink, so Live Preview never sends mail.
    """
    enabled = frozenset(enabled_test_connections)
    result: dict[str, Callable[[dict[str, object], RuntimePrincipal], object]] = {}
    for manifest in manifests:
        if manifest.type != "email":
            continue
        for action in manifest.actions:
            definition = action.email
            if definition is None or not (action.preview_only or include_deliverable):
                continue
            executor_key = f"{manifest.id}@{manifest.version}:{action.id}"

            def preview_sink(
                payload: dict[str, object],
                _principal: RuntimePrincipal,
                *,
                idempotency_key: str | None = None,
                timeout_seconds: float | None = None,
                selected=definition,
                allowed=enabled,
                integration_key=f"{manifest.id}@{manifest.version}",
            ) -> object:
                # This sink has no external side effect, so retries are intrinsically safe.
                # Accept the durable provider contract without using its operation key/budget.
                del idempotency_key, timeout_seconds
                connection_name = payload.get("_connection_name")
                if not isinstance(connection_name, str) or not connection_name:
                    raise EmailIntegrationError("Wybierz połączenie testowe email.")
                if f"{integration_key}:{connection_name}" not in allowed:
                    raise EmailIntegrationError(
                        "Nie znaleziono aktywnego testowego połączenia email."
                    )
                allowed_inputs = {
                    selected.recipient_field,
                    selected.subject_field,
                    selected.text_body_field,
                    "_connection_name",
                }
                if set(payload) - allowed_inputs:
                    raise EmailIntegrationError("Akcja email zawiera nieznane pola wejściowe.")
                _validate_text_payload(payload, selected)
                return {
                    selected.accepted_output: True,
                    selected.message_id_output: f"test-{uuid.uuid4().hex}",
                    selected.delivery_mode_output: "test_sink",
                }

            # No message leaves the process, so repeating an unrecorded call is safe.
            preview_sink.workflow_retry_safe = True  # type: ignore[attr-defined]
            result[executor_key] = preview_sink
    return result
