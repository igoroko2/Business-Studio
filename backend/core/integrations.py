"""Trusted, declarative integration catalog.

Manifests describe provider contracts only. They never contain credentials,
URLs, executable entrypoints, or user supplied code.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable
from datetime import date
from functools import cmp_to_key
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator

from core.blueprint import (
    Blueprint,
    BranchStep,
    ForEachStep,
    IntegrationCallStep,
    StrictModel,
    TryCatchStep,
    WorkflowStep,
    WorkflowValueReference,
)
from core.module_registry import RuntimeCompatibility, SemVer, _compare_versions

INTEGRATION_ID = r"^[a-z][a-z0-9]*(?:[.-][a-z0-9]+)*$"
INTEGRATION_ACTION_ID = r"^[a-z][a-z0-9_]{0,62}$"

# #246: the closed set of manifest ``required_permissions`` the Runtime can check against
# an existing RuntimePrincipal. Anything else is refused (fail-closed), at publication
# and again before the provider is called.
SUPPORTED_INTEGRATION_PERMISSIONS: dict[str, str] = {
    "runtime_admin": "rola administratora Blueprintu",
    "individual_account": "indywidualne konto użytkownika, nie wspólny token",
}


def integration_action_permissions(
    manifest: IntegrationManifest, action: IntegrationAction
) -> list[str]:
    """Manifest-wide and action-specific permissions, in declaration order, deduplicated."""
    return list(dict.fromkeys([*manifest.required_permissions, *action.required_permissions]))
MAX_INTEGRATION_MANIFESTS = 256
MAX_INTEGRATION_MANIFEST_BYTES = 1_048_576


def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Powtórzony klucz w manifeście: {key!r}.")
        result[key] = value
    return result


class IntegrationField(StrictModel):
    """A typed input or output in an action/trigger contract."""

    id: str = Field(pattern=INTEGRATION_ACTION_ID)
    label: str = Field(min_length=1, max_length=120)
    type: Literal["text", "number", "boolean", "date", "array"] = "text"
    required: bool = False
    description: str = Field(default="", max_length=500)


class RestAuthentication(StrictModel):
    """Maps encrypted connection fields to a fixed HTTP authentication scheme."""

    method: Literal["none", "api_key_header", "bearer", "basic"]
    api_key_field: str | None = Field(default=None, pattern=INTEGRATION_ACTION_ID)
    username_field: str | None = Field(default=None, pattern=INTEGRATION_ACTION_ID)
    password_field: str | None = Field(default=None, pattern=INTEGRATION_ACTION_ID)
    header_name: str | None = Field(default=None, min_length=1, max_length=64)

    @model_validator(mode="after")
    def check_authentication(self) -> RestAuthentication:
        expected = {
            "none": set(),
            "api_key_header": {"api_key_field", "header_name"},
            "bearer": {"api_key_field"},
            "basic": {"username_field", "password_field"},
        }[self.method]
        values = {
            "api_key_field": self.api_key_field,
            "username_field": self.username_field,
            "password_field": self.password_field,
            "header_name": self.header_name,
        }
        if {key for key, value in values.items() if value is not None} != expected:
            raise ValueError("Pola uwierzytelniania REST nie odpowiadają wybranej metodzie.")
        if self.header_name is not None:
            reserved = {
                "authorization",
                "connection",
                "content-length",
                "cookie",
                "expect",
                "host",
                "keep-alive",
                "proxy-authorization",
                "te",
                "trailer",
                "transfer-encoding",
                "upgrade",
            }
            if (
                not re.fullmatch(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+", self.header_name)
                or self.header_name.casefold() in reserved
            ):
                raise ValueError("Nagłówek klucza API jest niepoprawny lub zarezerwowany.")
        return self


class RestPagination(StrictModel):
    """Bounded cursor pagination for JSON list endpoints."""

    cursor_parameter: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")
    next_cursor_pointer: str = Field(min_length=1, max_length=500)
    items_pointer: str = Field(min_length=1, max_length=500)
    max_pages: int = Field(default=20, ge=1, le=100)
    initial_cursor: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def check_pointers(self) -> RestPagination:
        pointers = (self.next_cursor_pointer, self.items_pointer)
        if any(
            not pointer.startswith("/") or re.search(r"~(?![01])", pointer) for pointer in pointers
        ):
            raise ValueError("Mapowanie paginacji musi używać JSON Pointer.")
        return self


class RestHmacSignature(StrictModel):
    """Optional host-secret HMAC signing for outgoing REST webhook actions."""

    secret_field: str = Field(pattern=INTEGRATION_ACTION_ID)
    signature_header: str = Field(
        default="X-Business-Studio-Signature", min_length=1, max_length=64
    )
    timestamp_header: str = Field(
        default="X-Business-Studio-Timestamp", min_length=1, max_length=64
    )

    @model_validator(mode="after")
    def check_headers(self) -> RestHmacSignature:
        reserved = {
            "accept",
            "authorization",
            "connection",
            "content-length",
            "content-type",
            "cookie",
            "expect",
            "host",
            "idempotency-key",
            "keep-alive",
            "proxy-authorization",
            "te",
            "trailer",
            "transfer-encoding",
            "upgrade",
        }
        headers = (self.signature_header, self.timestamp_header)
        if any(
            not re.fullmatch(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+", name)
            or name.casefold() in reserved
            for name in headers
        ):
            raise ValueError("Nagłówki podpisu webhooka są niepoprawne lub zarezerwowane.")
        if self.signature_header.casefold() == self.timestamp_header.casefold():
            raise ValueError("Nagłówki podpisu i czasu webhooka muszą być różne.")
        return self


class RestActionDefinition(StrictModel):
    """Static REST contract. URLs, code, and credentials are deliberately absent."""

    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE"]
    path: str = Field(min_length=1, max_length=500)
    query_fields: dict[str, str] = Field(default_factory=dict, max_length=50)
    body_fields: dict[str, str] = Field(default_factory=dict, max_length=50)
    response_fields: dict[str, str] = Field(default_factory=dict, max_length=50)
    pagination: RestPagination | None = None
    # The remote API deduplicates repeated requests carrying the same
    # ``Idempotency-Key`` header. Only then may a workflow repeat a call whose
    # outcome is unknown. Leave false when unsure: the call is then at-most-once.
    deduplicates_idempotency_key: bool = False
    # HTTP 4xx statuses which this API documents as "rejected, nothing was done".
    # Any other answer received after the request was sent, 4xx included, leaves the
    # outcome unknown: a non-deduplicating call is then not repeated automatically.
    not_performed_statuses: list[int] = Field(default_factory=list, max_length=20)
    hmac_signature: RestHmacSignature | None = None

    @model_validator(mode="after")
    def check_mapping(self) -> RestActionDefinition:
        if (
            not self.path.startswith("/")
            or self.path.startswith("//")
            or "\\" in self.path
            or any(char in self.path for char in "?#%:\r\n\t ")
            or not re.fullmatch(r"/[A-Za-z0-9._~{}\-/]*", self.path)
        ):
            raise ValueError("Ścieżka REST musi być bezwzględną ścieżką bez hosta ani query.")
        path_values = re.sub(r"\{[a-z][a-z0-9_]{0,62}\}", "x", self.path)
        if "{" in path_values or "}" in path_values:
            raise ValueError("Parametry ścieżki REST muszą używać nazw pól akcji.")
        if any(segment in {".", ".."} for segment in path_values.split("/")):
            raise ValueError("Ścieżka REST nie może zawierać segmentu kropki.")
        for mapping in (self.query_fields, self.body_fields):
            if any(
                not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,63}", target)
                or not re.fullmatch(INTEGRATION_ACTION_ID, source)
                for target, source in mapping.items()
            ):
                raise ValueError("Mapowanie REST zawiera niepoprawne pole wejściowe.")
        if any(
            not re.fullmatch(INTEGRATION_ACTION_ID, target)
            or not pointer.startswith("/")
            or len(pointer) > 500
            or re.search(r"~(?![01])", pointer)
            for target, pointer in self.response_fields.items()
        ):
            raise ValueError("Mapowanie odpowiedzi REST musi używać pól i JSON Pointer.")
        if self.method in {"GET", "DELETE"} and self.body_fields:
            raise ValueError("Akcja GET ani DELETE nie może definiować mapowania body.")
        if self.deduplicates_idempotency_key and self.method == "GET":
            raise ValueError("Deduplikacja Idempotency-Key dotyczy tylko akcji zmieniających dane.")
        if self.hmac_signature is not None and (
            self.method not in {"POST", "PUT", "PATCH"} or not self.body_fields
        ):
            raise ValueError("Podpis HMAC wymaga akcji POST/PUT/PATCH z mapowaniem body.")
        if any(
            isinstance(code, bool) or not 400 <= code <= 499 for code in self.not_performed_statuses
        ) or len(set(self.not_performed_statuses)) != len(self.not_performed_statuses):
            raise ValueError(
                "not_performed_statuses może zawierać tylko różne statusy HTTP 400–499."
            )
        if self.pagination is not None:
            if self.method != "GET" or self.pagination.cursor_parameter in self.query_fields:
                raise ValueError("Paginacja cursor REST wymaga GET i osobnego parametru cursor.")
        return self


class EmailActionDefinition(StrictModel):
    """Typed mapping for a testable email action; transport is host-owned."""

    recipient_field: str = Field(pattern=INTEGRATION_ACTION_ID)
    subject_field: str = Field(pattern=INTEGRATION_ACTION_ID)
    text_body_field: str = Field(pattern=INTEGRATION_ACTION_ID)
    accepted_output: str = Field(pattern=INTEGRATION_ACTION_ID)
    message_id_output: str = Field(pattern=INTEGRATION_ACTION_ID)
    delivery_mode_output: str = Field(pattern=INTEGRATION_ACTION_ID)


class IntegrationAction(StrictModel):
    id: str = Field(pattern=INTEGRATION_ACTION_ID)
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=1000)
    inputs: list[IntegrationField] = Field(default_factory=list, max_length=50)
    outputs: list[IntegrationField] = Field(default_factory=list, max_length=50)
    required_permissions: list[str] = Field(default_factory=list, max_length=50)
    rest: RestActionDefinition | None = None
    email: EmailActionDefinition | None = None
    preview_only: bool = False

    @model_validator(mode="after")
    def check_fields(self) -> IntegrationAction:
        for label, fields in (("wejścia", self.inputs), ("wyjścia", self.outputs)):
            ids = [field.id for field in fields]
            if len(ids) != len(set(ids)):
                raise ValueError(f"Pola {label} akcji muszą mieć unikalne identyfikatory.")
        if len(set(self.required_permissions)) != len(self.required_permissions):
            raise ValueError("Wymagane uprawnienia akcji nie mogą się powtarzać.")
        if any(not re.fullmatch(INTEGRATION_ACTION_ID, item) for item in self.required_permissions):
            raise ValueError("Niepoprawny identyfikator wymaganego uprawnienia integracji.")
        if self.rest is not None and self.email is not None:
            raise ValueError("Akcja integracji nie może łączyć kontraktu REST i email.")
        if self.rest is not None:
            if any(field.type == "array" for field in self.inputs):
                raise ValueError("Wejścia REST muszą być pojedynczymi wartościami, nie tablicami.")
            input_ids = {field.id for field in self.inputs}
            output_ids = {field.id for field in self.outputs}
            required_output_ids = {field.id for field in self.outputs if field.required}
            path_ids = set(re.findall(r"\{([a-z][a-z0-9_]{0,62})\}", self.rest.path))
            mapped_inputs = set(self.rest.query_fields.values()) | set(
                self.rest.body_fields.values()
            )
            if not (path_ids | mapped_inputs) <= input_ids:
                raise ValueError("Mapowanie REST odwołuje się do niezadeklarowanego wejścia.")
            if not set(self.rest.response_fields) <= output_ids:
                raise ValueError("Mapowanie REST odwołuje się do niezadeklarowanego wyjścia.")
            if not required_output_ids <= set(self.rest.response_fields):
                raise ValueError("Brakuje mapowania wymaganego pola odpowiedzi REST.")
            if self.rest.pagination is not None:
                mapped_items = [
                    field
                    for field in self.outputs
                    if self.rest.response_fields.get(field.id) == self.rest.pagination.items_pointer
                ]
                if len(mapped_items) != 1 or mapped_items[0].type != "array":
                    raise ValueError("Wynik paginacji REST musi mapować jedną tablicę wyjściową.")
        if self.email is not None:
            input_ids = {field.id: field for field in self.inputs}
            output_ids = {field.id: field for field in self.outputs}
            email_inputs = {
                self.email.recipient_field,
                self.email.subject_field,
                self.email.text_body_field,
            }
            email_outputs = {
                self.email.accepted_output,
                self.email.message_id_output,
                self.email.delivery_mode_output,
            }
            if not email_inputs <= input_ids.keys() or not email_outputs <= output_ids.keys():
                raise ValueError("Mapowanie email odwołuje się do niezadeklarowanego pola.")
            if any(input_ids[item].type != "text" for item in email_inputs):
                raise ValueError("Odbiorca, temat i treść email muszą być polami tekstowymi.")
            if (
                input_ids[self.email.recipient_field].required is False
                or input_ids[self.email.subject_field].required is False
                or input_ids[self.email.text_body_field].required is False
            ):
                raise ValueError("Odbiorca, temat i treść email muszą być wymagane.")
            if (
                output_ids[self.email.accepted_output].type != "boolean"
                or output_ids[self.email.message_id_output].type != "text"
                or output_ids[self.email.delivery_mode_output].type != "text"
            ):
                raise ValueError("Wyjścia email muszą zawierać boolean i dwa pola tekstowe.")
        return self


class IntegrationTrigger(StrictModel):
    id: str = Field(pattern=INTEGRATION_ACTION_ID)
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=1000)
    outputs: list[IntegrationField] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def check_fields(self) -> IntegrationTrigger:
        ids = [field.id for field in self.outputs]
        if len(ids) != len(set(ids)):
            raise ValueError("Pola wyjściowe triggera muszą mieć unikalne identyfikatory.")
        return self


class IntegrationCredentialField(StrictModel):
    """Metadata for future connection forms; this contains no credential value."""

    id: str = Field(pattern=INTEGRATION_ACTION_ID)
    label: str = Field(min_length=1, max_length=120)
    required: bool = False


class IntegrationLimits(StrictModel):
    """Declared operational ceilings for a future host connector."""

    timeout_seconds: int = Field(default=30, ge=1, le=120)
    requests_per_minute: int = Field(default=60, ge=1, le=10_000)


class IntegrationManifest(StrictModel):
    """Versioned provider contract with no executable or secret material."""

    manifest_version: Literal[1] = 1
    id: str = Field(pattern=INTEGRATION_ID, max_length=128)
    version: SemVer
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2000)
    category: str = Field(pattern=r"^[a-z][a-z0-9-]{0,62}$")
    type: Literal["rest", "email", "calendar", "storage", "custom"] = "custom"
    status: Literal["active", "deprecated", "disabled"] = "active"
    documentation: str = Field(default="", max_length=4000)
    compatibility: RuntimeCompatibility
    limits: IntegrationLimits = Field(default_factory=IntegrationLimits)
    auth_methods: list[Literal["none", "api_key", "oauth2", "basic"]] = Field(
        default_factory=list, max_length=8
    )
    credential_fields: list[IntegrationCredentialField] = Field(default_factory=list, max_length=50)
    rest_auth: RestAuthentication | None = None
    actions: list[IntegrationAction] = Field(default_factory=list, max_length=100)
    triggers: list[IntegrationTrigger] = Field(default_factory=list, max_length=100)
    required_permissions: list[str] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def check_manifest(self) -> IntegrationManifest:
        action_ids = [item.id for item in self.actions]
        trigger_ids = [item.id for item in self.triggers]
        credential_ids = [item.id for item in self.credential_fields]
        if len(action_ids) != len(set(action_ids)):
            raise ValueError("Identyfikatory akcji integracji muszą być unikalne.")
        if len(trigger_ids) != len(set(trigger_ids)):
            raise ValueError("Identyfikatory triggerów integracji muszą być unikalne.")
        if len(credential_ids) != len(set(credential_ids)):
            raise ValueError("Pola poświadczeń integracji muszą mieć unikalne identyfikatory.")
        if len(set(self.auth_methods)) != len(self.auth_methods):
            raise ValueError("Metody uwierzytelniania integracji nie mogą się powtarzać.")
        if len(set(self.required_permissions)) != len(self.required_permissions):
            raise ValueError("Wymagane uprawnienia integracji nie mogą się powtarzać.")
        if any(not re.fullmatch(INTEGRATION_ACTION_ID, item) for item in self.required_permissions):
            raise ValueError("Niepoprawny identyfikator wymaganego uprawnienia integracji.")
        rest_actions = [item for item in self.actions if item.rest is not None]
        email_actions = [item for item in self.actions if item.email is not None]
        if rest_actions and self.type != "rest":
            raise ValueError("Tylko manifest typu REST może definiować akcje HTTP.")
        if email_actions and self.type != "email":
            raise ValueError("Tylko manifest typu email może definiować akcje email.")
        if self.type == "rest" and rest_actions and self.rest_auth is None:
            raise ValueError("Manifest REST z akcjami musi jawnie określić uwierzytelnianie.")
        signature_fields = {
            item.rest.hmac_signature.secret_field
            for item in rest_actions
            if item.rest is not None and item.rest.hmac_signature is not None
        }
        credential_by_id = {field.id: field for field in self.credential_fields}
        if any(
            field_id not in credential_by_id or not credential_by_id[field_id].required
            for field_id in signature_fields
        ):
            raise ValueError(
                "Podpis webhooka wskazuje niezadeklarowane albo niewymagane pole sekretu."
            )
        if self.rest_auth is not None and self.rest_auth.method == "api_key_header":
            authentication_header = self.rest_auth.header_name
            if any(
                action.rest is not None
                and action.rest.hmac_signature is not None
                and authentication_header is not None
                and authentication_header.casefold()
                in {
                    action.rest.hmac_signature.signature_header.casefold(),
                    action.rest.hmac_signature.timestamp_header.casefold(),
                }
                for action in rest_actions
            ):
                raise ValueError("Nagłówek podpisu webhooka koliduje z uwierzytelnianiem.")
        if self.rest_auth is not None:
            credential_ids = set(credential_ids)
            referenced = {
                value
                for value in (
                    self.rest_auth.api_key_field,
                    self.rest_auth.username_field,
                    self.rest_auth.password_field,
                )
                if value is not None
            }
            if not referenced <= credential_ids:
                raise ValueError("Uwierzytelnianie REST wskazuje niezadeklarowane pole sekretu.")
            declared_method = {
                "none": "none",
                "api_key_header": "api_key",
                "bearer": "api_key",
                "basic": "basic",
            }[self.rest_auth.method]
            if declared_method not in self.auth_methods:
                raise ValueError("Metoda uwierzytelniania REST nie znajduje się w auth_methods.")
        return self


class IntegrationRegistryError(ValueError):
    """An invalid catalog or duplicate provider version."""


class IntegrationRegistry:
    """Loads a bounded set of trusted JSON contracts; it never loads Python plugins."""

    def __init__(
        self,
        root: Path | None = None,
        *,
        manifests: Iterable[IntegrationManifest] | None = None,
    ) -> None:
        loaded = list(manifests) if manifests is not None else self._load(root)
        self._manifests: dict[tuple[str, str], IntegrationManifest] = {}
        for manifest in loaded:
            key = (manifest.id, manifest.version)
            if key in self._manifests:
                raise IntegrationRegistryError(
                    f"Powtórzony manifest integracji {manifest.id}@{manifest.version}."
                )
            self._manifests[key] = manifest

    @staticmethod
    def _load(root: Path | None) -> list[IntegrationManifest]:
        if root is None:
            return []
        if root.is_symlink():
            raise IntegrationRegistryError("Katalog manifestów integracji nie może być symlinkiem.")
        if not root.exists():
            return []
        if not root.is_dir():
            raise IntegrationRegistryError("Katalog manifestów integracji musi być katalogiem.")
        paths = sorted(root.glob("*.json"), key=lambda item: item.name)
        if len(paths) > MAX_INTEGRATION_MANIFESTS:
            raise IntegrationRegistryError(
                f"Katalog może zawierać maksymalnie {MAX_INTEGRATION_MANIFESTS} manifestów."
            )
        manifests: list[IntegrationManifest] = []
        for path in paths:
            if path.is_symlink() or not path.is_file():
                raise IntegrationRegistryError("Manifest integracji nie może być symlinkiem.")
            try:
                if path.stat().st_size > MAX_INTEGRATION_MANIFEST_BYTES:
                    raise IntegrationRegistryError("Manifest integracji przekracza limit 1 MiB.")
                document = json.loads(
                    path.read_text(encoding="utf-8"), object_pairs_hook=_reject_duplicate_keys
                )
                manifests.append(IntegrationManifest.model_validate(document))
            except IntegrationRegistryError:
                raise
            except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as error:
                raise IntegrationRegistryError(
                    f"Nieprawidłowy manifest integracji: {path.name}."
                ) from error
        return manifests

    def list(self) -> list[IntegrationManifest]:
        def compare(left: IntegrationManifest, right: IntegrationManifest) -> int:
            left_info = (left.category, left.name.casefold(), left.id)
            right_info = (right.category, right.name.casefold(), right.id)
            if left_info != right_info:
                return (left_info > right_info) - (left_info < right_info)
            return -_compare_versions(left.version, right.version)

        return sorted(self._manifests.values(), key=cmp_to_key(compare))

    def get(self, integration_id: str, version: str) -> IntegrationManifest | None:
        return self._manifests.get((integration_id, version))

    @staticmethod
    def fingerprint(manifest: IntegrationManifest) -> str:
        """Hash the normalized exact contract to prevent silent SemVer republishing."""
        document = manifest.model_dump(mode="json")
        # These fields were added after integration pins had shipped. Keep old manifests'
        # fingerprints stable when the new email capability is absent.
        for action in document["actions"]:
            if action.get("email") is None:
                action.pop("email", None)
            if action.get("preview_only") is False:
                action.pop("preview_only", None)
            rest = action.get("rest")
            if isinstance(rest, dict) and rest.get("deduplicates_idempotency_key") is False:
                rest.pop("deduplicates_idempotency_key", None)
            if isinstance(rest, dict) and rest.get("not_performed_statuses") == []:
                rest.pop("not_performed_statuses", None)
            if isinstance(rest, dict) and rest.get("hmac_signature") is None:
                rest.pop("hmac_signature", None)
        serialized = json.dumps(
            document,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()

    def validate_blueprint(self, blueprint: Blueprint) -> list[dict[str, str]]:
        """Validate version-pinned integration references without resolving secrets."""
        problems: list[dict[str, str]] = []

        def walk(steps: list[WorkflowStep], path: str) -> None:
            for index, step in enumerate(steps):
                location = f"{path}[{index}]"
                if isinstance(step, IntegrationCallStep):
                    # Pre-registry integrations remain loadable for backward compatibility.
                    if (
                        step.action is None
                        or step.integration_version is None
                        or step.integration_sha256 is None
                    ):
                        continue
                    manifest = self.get(step.integration, step.integration_version)
                    if manifest is None:
                        problems.append(
                            {
                                "severity": "error",
                                "where": location,
                                "message": (
                                    f"Nie znaleziono przypiętej integracji "
                                    f"{step.integration}@{step.integration_version}."
                                ),
                            }
                        )
                        continue
                    if self.fingerprint(manifest) != step.integration_sha256:
                        problems.append(
                            {
                                "severity": "error",
                                "where": location,
                                "message": (
                                    "Treść przypiętego manifestu integracji zmieniła się "
                                    "bez zmiany jego wersji."
                                ),
                            }
                        )
                        continue
                    action = next(
                        (item for item in manifest.actions if item.id == step.action), None
                    )
                    if action is None:
                        problems.append(
                            {
                                "severity": "error",
                                "where": location,
                                "message": (
                                    f"Integracja {manifest.name} nie zawiera akcji {step.action!r}."
                                ),
                            }
                        )
                        continue
                    unsupported = [
                        item
                        for item in integration_action_permissions(manifest, action)
                        if item not in SUPPORTED_INTEGRATION_PERMISSIONS
                    ]
                    if unsupported:
                        problems.append(
                            {
                                "severity": "error",
                                "where": location,
                                "message": (
                                    "Akcja integracji wymaga uprawnienia, którego Runtime nie "
                                    f"obsługuje: {', '.join(unsupported)}."
                                ),
                            }
                        )
                        continue
                    needs_connection = action.rest is not None or action.email is not None
                    if needs_connection and not step.connection_name:
                        problems.append(
                            {
                                "severity": "error",
                                "where": f"{location}.connection_name",
                                "message": "Wybierz logiczną nazwę połączenia integracji.",
                            }
                        )
                    if action.preview_only:
                        problems.append(
                            {
                                "severity": "warning",
                                "where": location,
                                "message": (
                                    "Ta akcja działa wyłącznie w Live Preview i nie może "
                                    "zostać wdrożona."
                                ),
                            }
                        )
                    declared = {item.id: item for item in action.inputs}
                    unknown = set(step.payload) - declared.keys()
                    missing = {
                        item.id
                        for item in action.inputs
                        if item.required
                        and (item.id not in step.payload or step.payload[item.id] == "")
                    }
                    if unknown:
                        for field_id in sorted(unknown):
                            problems.append(
                                {
                                    "severity": "error",
                                    "where": f"{location}.payload.{field_id}",
                                    "message": (
                                        "Pole nie jest zadeklarowane przez akcję integracji."
                                    ),
                                }
                            )
                    if missing:
                        problems.append(
                            {
                                "severity": "error",
                                "where": location,
                                "message": "Brakuje wymaganych pól wejściowych akcji integracji.",
                            }
                        )
                    for field_id, value in step.payload.items():
                        field = declared.get(field_id)
                        if field is None or isinstance(value, WorkflowValueReference):
                            continue
                        valid = (
                            isinstance(value, str)
                            if field.type in {"text", "date"}
                            else isinstance(value, bool)
                            if field.type == "boolean"
                            else isinstance(value, int | float) and not isinstance(value, bool)
                        )
                        if valid and field.type == "date" and isinstance(value, str):
                            try:
                                date.fromisoformat(value)
                            except ValueError:
                                valid = False
                        if not valid:
                            problems.append(
                                {
                                    "severity": "error",
                                    "where": f"{location}.payload.{field_id}",
                                    "message": (
                                        "Wartość nie odpowiada typowi z manifestu integracji."
                                    ),
                                }
                            )
                elif isinstance(step, BranchStep):
                    walk(step.then_steps, f"{location}.then_steps")
                    walk(step.else_steps, f"{location}.else_steps")
                elif isinstance(step, ForEachStep):
                    walk(step.steps, f"{location}.steps")
                elif isinstance(step, TryCatchStep):
                    walk(step.try_steps, f"{location}.try_steps")
                    walk(step.catch_steps, f"{location}.catch_steps")

        for workflow in blueprint.workflows:
            walk(workflow.steps, f"workflows.{workflow.id}.steps")
        return problems

