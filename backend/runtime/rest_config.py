"""Load installation-scoped REST manifests, origins, and credentials safely."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path
from typing import Any, Literal

from core.integrations import IntegrationManifest
from runtime.email_integrations import create_email_test_actions
from runtime.rest_integrations import RestOriginAllowlist, create_rest_integration_actions
from runtime.smtp_integrations import SmtpServerAllowlist, create_smtp_email_actions

MAX_REST_MANIFESTS = 256
MAX_REST_CONNECTIONS = 500
MAX_REST_CREDENTIAL_FIELDS = 50
MAX_REST_CREDENTIAL_LENGTH = 8192
MAX_REST_SECRET_FILE_BYTES = 8 * 1024 * 1024


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Konfiguracja REST zawiera powtórzony klucz.")
        result[key] = value
    return result


def load_rest_integration_actions(
    manifest_documents: object,
    origin_documents: object,
    secrets_path: Path | None,
    *,
    config_root: Path,
    email_test_connections: object = None,
    environment: Literal["test", "production"] = "production",
) -> dict[str, Any]:
    """Build trusted Runtime callbacks from bounded manifests and private configuration."""
    if (
        not isinstance(manifest_documents, list)
        or len(manifest_documents) > MAX_REST_MANIFESTS
        or not isinstance(origin_documents, dict)
    ):
        raise ValueError("Konfiguracja integracji REST jest niepoprawna.")
    try:
        manifests = [IntegrationManifest.model_validate(item) for item in manifest_documents]
        email_keys = {
            f"{manifest.id}@{manifest.version}"
            for manifest in manifests
            if manifest.type == "email"
        }
        origins = RestOriginAllowlist(
            {key: value for key, value in origin_documents.items() if key not in email_keys}
        )
        smtp_servers = SmtpServerAllowlist(
            {key: value for key, value in origin_documents.items() if key in email_keys}
        )
        if email_test_connections is None:
            email_test_connections = []
        if (
            not isinstance(email_test_connections, list)
            or len(email_test_connections) > MAX_REST_CONNECTIONS
            or any(
                not isinstance(item, str) or not item or len(item) > 400
                for item in email_test_connections
            )
        ):
            raise ValueError("Konfiguracja testowych połączeń email jest niepoprawna.")
        email_actions = [
            action
            for manifest in manifests
            if manifest.type == "email"
            for action in manifest.actions
            if action.email is not None
        ]
        if environment != "test" and any(action.preview_only for action in email_actions):
            raise ValueError("Testowa akcja email nie jest dostępna w Runtime produkcyjnym.")
        if email_actions and environment == "test" and not email_test_connections:
            raise ValueError("Brakuje przypiętego testowego połączenia email.")
        smtp_manifests = [
            manifest
            for manifest in manifests
            if manifest.type == "email"
            and any(
                action.email is not None and not action.preview_only
                for action in manifest.actions
            )
        ]
        if environment != "test" and any(
            smtp_servers.get(manifest.id, manifest.version) is None for manifest in smtp_manifests
        ):
            raise ValueError("Brakuje serwera SMTP z allowlisty dla akcji email.")
        if secrets_path is None:
            credentials_by_connection: dict[str, dict[str, str]] = {}
        else:
            root = config_root.resolve()
            if secrets_path.is_symlink() or secrets_path.resolve().parent != root:
                raise ValueError("Plik sekretów Runtime musi znajdować się w katalogu config.")
            resolved_secrets = secrets_path.resolve()
            if (
                not resolved_secrets.is_file()
                or resolved_secrets.stat().st_size > MAX_REST_SECRET_FILE_BYTES
            ):
                raise ValueError("Plik sekretów REST jest niedostępny lub przekracza limit.")
            if os.name != "nt" and stat.S_IMODE(resolved_secrets.stat().st_mode) & 0o7137:
                raise ValueError("Uprawnienia pliku sekretów REST są zbyt szerokie.")
            document = json.loads(
                resolved_secrets.read_text(encoding="utf-8"),
                object_pairs_hook=_reject_duplicate_keys,
            )
            if (
                not isinstance(document, dict)
                or len(document) > MAX_REST_CONNECTIONS
                or any(
                    not isinstance(key, str)
                    or not key
                    or len(key) > 400
                    or not isinstance(values, dict)
                    or len(values) > MAX_REST_CREDENTIAL_FIELDS
                    or any(
                        not isinstance(field, str)
                        or not isinstance(value, str)
                        or len(value) > MAX_REST_CREDENTIAL_LENGTH
                        for field, value in values.items()
                    )
                    for key, values in document.items()
                )
            ):
                raise ValueError("Plik sekretów REST ma niepoprawny format.")
            credentials_by_connection = document
    except (OSError, UnicodeError, json.JSONDecodeError, TypeError) as error:
        raise ValueError("Nie można odczytać bezpiecznej konfiguracji integracji REST.") from error

    has_rest_actions = any(
        manifest.type == "rest" and any(action.rest is not None for action in manifest.actions)
        for manifest in manifests
    )
    if has_rest_actions and secrets_path is None:
        raise ValueError("Brakuje prywatnego pliku połączeń integracji REST.")
    if smtp_manifests and environment != "test" and secrets_path is None:
        raise ValueError("Brakuje prywatnego pliku połączeń integracji email.")

    result = create_rest_integration_actions(manifests, origins, credentials_by_connection)
    if environment == "test":
        # Live Preview never delivers mail, even for production e-mail actions.
        result.update(
            create_email_test_actions(
                manifests, email_test_connections, include_deliverable=True
            )
        )
    else:
        result.update(
            create_smtp_email_actions(manifests, smtp_servers, credentials_by_connection)
        )
    return result
