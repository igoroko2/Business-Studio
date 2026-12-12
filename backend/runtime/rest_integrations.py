"""Bounded, allow-listed HTTPS executors for declarative REST integrations."""

from __future__ import annotations

import base64
import hashlib
import hmac
import http.client
import ipaddress
import json
import math
import re
import socket
import ssl
import threading
import time
from collections import deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date
from urllib.parse import quote, urlencode, urlsplit

from core.integrations import (
    INTEGRATION_ID,
    IntegrationAction,
    IntegrationField,
    IntegrationManifest,
)
from core.module_registry import SEMVER
from runtime.permissions import RuntimePrincipal

MAX_REST_REQUEST_BYTES = 65_536
MAX_REST_TARGET_BYTES = 65_536
MAX_REST_RESPONSE_BYTES = 1_048_576
MAX_REST_PAGINATION_BYTES = 4_194_304
MAX_REST_PAGINATION_ITEMS = 10_000
MAX_DNS_RESULTS = 32
MAX_PRIVATE_ADDRESSES = 16
_NAT64_PREFIX = ipaddress.ip_network("64:ff9b::/96")


def _embedded_ipv4(address: ipaddress.IPv4Address | ipaddress.IPv6Address):
    """The IPv4 address an IPv6 form really reaches (mapped, NAT64, compatible)."""
    if isinstance(address, ipaddress.IPv4Address):
        return address
    if address.ipv4_mapped is not None:
        return address.ipv4_mapped
    if address in _NAT64_PREFIX:
        # Python treats 64:ff9b::/96 as global, but a NAT64 gateway forwards it to the
        # embedded IPv4 address, e.g. 64:ff9b::a9fe:a9fe -> 169.254.169.254.
        return ipaddress.IPv4Address(int(address) & 0xFFFFFFFF)
    if int(address) >> 32 == 0 and int(address) > 1:
        # Deprecated IPv4-compatible form (::a.b.c.d); ipaddress calls ::127.0.0.1 global.
        return ipaddress.IPv4Address(int(address) & 0xFFFFFFFF)
    if address.sixtofour is not None:
        return address.sixtofour
    if address.teredo is not None:
        return address.teredo[1]
    return address


def _never_allowed(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Loopback, link-local (cloud metadata), multicast and unspecified stay blocked."""
    return (
        address.is_loopback
        or address.is_link_local
        or address.is_multicast
        or address.is_unspecified
        # IPv6 is_reserved covers all of ::/8, including the mapped and NAT64 forms
        # judged by their embedded IPv4 address instead.
        or (address.version == 4 and address.is_reserved)
    )


def destination_allowed(candidate: str, private_addresses: frozenset[str] = frozenset()) -> bool:
    """True for a global address, or for an exactly approved private one.

    Every IPv6 form that embeds an IPv4 address is judged by the IPv4 address too.
    """
    try:
        address = ipaddress.ip_address(candidate.split("%", 1)[0])
    except ValueError:
        return False
    effective = _embedded_ipv4(address)
    for item in {address, effective}:
        if _never_allowed(item):
            return False
    if str(address) in private_addresses or str(effective) in private_addresses:
        return True
    return address.is_global and effective.is_global


def _private_address(value: object) -> str:
    try:
        address = ipaddress.ip_address(value) if isinstance(value, str) else None
    except ValueError:
        address = None
    if address is None:
        raise ValueError("Adres prywatny REST musi być dokładnym adresem IP.")
    effective = _embedded_ipv4(address)
    if _never_allowed(address) or _never_allowed(effective) or address.is_global:
        raise ValueError(
            "Allowlista prywatna REST nie przyjmuje adresów publicznych, loopback, "
            "link-local ani multicast."
        )
    return str(address)


class RestIntegrationError(RuntimeError):
    """Safe-to-report REST failure; never contains a URL, response body, or secret."""


class RestConnectionError(RestIntegrationError, ConnectionError):
    """No request bytes reached the provider (DNS or TCP/TLS connect failed).

    Being a ``ConnectionError`` makes the durable workflow queue retry the job
    with backoff; a failure after the request was sent stays non-retryable.
    """

    # Nothing reached the provider, so the workflow may drop its in-flight marker.
    workflow_effect_not_performed = True


def _not_performed(error: RestIntegrationError) -> RestIntegrationError:
    """Mark a failure that certainly did not execute the remote operation."""
    error.workflow_effect_not_performed = True  # type: ignore[attr-defined]
    return error


@dataclass(frozen=True)
class RestOrigin:
    host: str
    port: int
    rendered: str
    # #257: exact private addresses the host administrator approved for this origin.
    private_addresses: frozenset[str] = frozenset()

    def document(self) -> str | dict[str, object]:
        """Value for the Runtime configuration: a plain origin unless private targets."""
        if not self.private_addresses:
            return self.rendered
        return {"origin": self.rendered, "private_addresses": sorted(self.private_addresses)}


@dataclass(frozen=True)
class RestResponse:
    status: int
    body: bytes


class _RequestRateLimiter:
    def __init__(self, requests_per_minute: int) -> None:
        self._limit = requests_per_minute
        self._lock = threading.Lock()
        self._request_times: deque[float] = deque()

    def acquire(self) -> None:
        now = time.monotonic()
        with self._lock:
            while self._request_times and now - self._request_times[0] >= 60:
                self._request_times.popleft()
            if len(self._request_times) >= self._limit:
                raise RestIntegrationError("Osiągnięto limit zapytań integracji.")
            self._request_times.append(now)


def parse_https_origin(
    value: str, private_addresses: frozenset[str] = frozenset()
) -> RestOrigin:
    """Require one exact HTTPS origin, with no path/query/userinfo/wildcards."""
    if not isinstance(value, str) or not value or any(char.isspace() for char in value):
        raise ValueError("Niepoprawny origin REST.")
    parsed = urlsplit(value)
    try:
        port = parsed.port or 443
    except ValueError as error:
        raise ValueError("Niepoprawny port originu REST.") from error
    host = parsed.hostname
    if (
        parsed.scheme != "https"
        or not host
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
        or "?" in value
        or "#" in value
        or "*" in host
        or not 1 <= port <= 65535
    ):
        raise ValueError("Origin REST musi być dokładnym originem HTTPS.")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        if not re.fullmatch(r"[A-Za-z0-9.-]+", host) or host.startswith("."):
            raise ValueError("Origin REST zawiera niepoprawną nazwę hosta.") from None
    else:
        if not destination_allowed(str(address), private_addresses):
            raise ValueError("Origin REST nie może wskazywać adresu IP niepublicznego.")
    rendered_host = f"[{host}]" if ":" in host else host.lower()
    rendered = f"https://{rendered_host}" + (f":{port}" if port != 443 else "")
    return RestOrigin(
        host=host, port=port, rendered=rendered, private_addresses=private_addresses
    )


def parse_origin_entry(value: object) -> RestOrigin:
    """An allowlist value: ``"https://..."`` or, for self-hosted services on a private
    network, ``{"origin": "https://...", "private_addresses": ["10.0.0.5"]}``.
    Private targets are only those exact addresses; nothing else private is reachable.
    """
    if isinstance(value, str):
        return parse_https_origin(value)
    if not isinstance(value, dict) or set(value) != {"origin", "private_addresses"}:
        raise ValueError("Niepoprawny wpis allowlisty REST.")
    addresses = value["private_addresses"]
    if (
        not isinstance(addresses, list)
        or not addresses
        or len(addresses) > MAX_PRIVATE_ADDRESSES
    ):
        raise ValueError("Allowlista prywatna REST musi mieć od 1 do 16 adresów.")
    origin = value["origin"]
    if not isinstance(origin, str):
        raise ValueError("Niepoprawny origin REST.")
    return parse_https_origin(origin, frozenset(_private_address(item) for item in addresses))


class RestOriginAllowlist:
    """Server-owned exact origins indexed by pinned integration version."""

    def __init__(self, origins: Mapping[str, str] | None = None) -> None:
        self._origins: dict[str, RestOrigin] = {}
        values = origins or {}
        if len(values) > 256:
            raise ValueError("Allowlista REST może zawierać maksymalnie 256 originów.")
        integration_pattern = INTEGRATION_ID.removeprefix("^").removesuffix("$")
        version_pattern = SEMVER.removeprefix("^").removesuffix("$")
        for integration_key, origin in values.items():
            if not isinstance(integration_key, str) or not re.fullmatch(
                rf"{integration_pattern}@{version_pattern}", integration_key
            ):
                raise ValueError("Niepoprawny klucz wersji w allowliście REST.")
            self._origins[integration_key] = parse_origin_entry(origin)

    @classmethod
    def from_environment(cls, value: str | None) -> RestOriginAllowlist:
        if value is None or value == "":
            return cls()
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError as error:
            raise ValueError(
                "BUSINESS_STUDIO_REST_ORIGIN_ALLOWLIST musi być poprawnym JSON."
            ) from error
        if (
            not isinstance(parsed, dict)
            or len(parsed) > 256
            or any(
                not isinstance(key, str) or not isinstance(origin, str | dict)
                for key, origin in parsed.items()
            )
        ):
            raise ValueError("Allowlista REST musi być mapą ograniczoną do 256 originów.")
        return cls(parsed)

    def get(self, integration_id: str, version: str) -> RestOrigin | None:
        return self._origins.get(f"{integration_id}@{version}")


def _resolve_public_addresses(
    host: str, port: int, private_addresses: frozenset[str] = frozenset()
) -> tuple[str, ...]:
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        try:
            records = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except OSError as error:
            raise RestConnectionError("Nie udało się rozwiązać hosta integracji.") from error
        addresses = tuple(dict.fromkeys(record[4][0].split("%", 1)[0] for record in records))
    else:
        addresses = (str(literal),)
    if not addresses or len(addresses) > MAX_DNS_RESULTS:
        raise RestIntegrationError("Host integracji zwrócił niepoprawną liczbę adresów.")
    for candidate in addresses:
        try:
            ipaddress.ip_address(candidate)
        except ValueError as error:
            raise RestIntegrationError("Host integracji zwrócił niepoprawny adres.") from error
        if not destination_allowed(candidate, private_addresses):
            raise RestIntegrationError("Host integracji rozwiązuje się do adresu niedozwolonego.")
    return addresses


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """Connect to an already validated IP while retaining hostname TLS verification."""

    def __init__(self, host: str, port: int, address: str, timeout: float) -> None:
        super().__init__(host, port, timeout=timeout, context=ssl.create_default_context())
        self._pinned_address = address

    def connect(self) -> None:
        raw_socket = socket.create_connection((self._pinned_address, self.port), self.timeout)
        try:
            self.sock = self._context.wrap_socket(raw_socket, server_hostname=self.host)
        except Exception:
            raw_socket.close()
            raise


def _send_https(
    method: str,
    origin: RestOrigin,
    target: str,
    headers: dict[str, str],
    body: bytes | None,
    timeout: float,
    addresses: tuple[str, ...],
) -> RestResponse:
    """Send one request, failing over between addresses only before it is sent.

    Once a connection is established the request may reach the provider, so any
    later error ends the call instead of repeating the request elsewhere. All
    addresses share one time budget.
    """
    deadline = time.monotonic() + timeout
    last_error: OSError | None = None
    for address in addresses:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        connection = _PinnedHTTPSConnection(origin.host, origin.port, address, remaining)
        try:
            try:
                connection.connect()
            except (OSError, ssl.SSLError, http.client.HTTPException) as error:
                last_error = error if isinstance(error, OSError) else OSError()
                continue
            try:
                connection.request(method, target, body=body, headers=headers)
                response = connection.getresponse()
                payload = response.read(MAX_REST_RESPONSE_BYTES + 1)
            except (OSError, ssl.SSLError, http.client.HTTPException) as error:
                raise RestIntegrationError(
                    "Połączenie z integracją zostało przerwane po wysłaniu żądania."
                ) from error
            return RestResponse(response.status, payload)
        finally:
            connection.close()
    raise RestConnectionError("Połączenie z integracją nie powiodło się.") from last_error


def _json_pointer(document: object, pointer: str) -> object:
    value = document
    for raw_part in pointer[1:].split("/"):
        if re.search(r"~(?![01])", raw_part):
            raise RestIntegrationError("Odpowiedź integracji nie pasuje do mapowania.")
        part = raw_part.replace("~1", "/").replace("~0", "~")
        try:
            if isinstance(value, dict):
                value = value[part]
            elif isinstance(value, list) and part.isdecimal():
                value = value[int(part)]
            else:
                raise KeyError(part)
        except (KeyError, IndexError, TypeError) as error:
            raise RestIntegrationError("Odpowiedź integracji nie pasuje do mapowania.") from error
    return value


def _validate_action_inputs(action: IntegrationAction, payload: Mapping[str, object]) -> None:
    declared = {field.id: field for field in action.inputs}
    if set(payload) - declared.keys() - {"_connection_name"}:
        raise RestIntegrationError("Dane wejściowe integracji są niepoprawne.")
    for field in action.inputs:
        value = payload.get(field.id)
        if value is None:
            if field.required:
                raise RestIntegrationError("Brakuje wymaganego pola integracji.")
            continue
        if field.type == "text":
            valid = isinstance(value, str) and len(value) <= 10_000
        elif field.type == "date":
            if isinstance(value, str) and len(value) <= 10:
                try:
                    date.fromisoformat(value)
                except ValueError:
                    valid = False
                else:
                    valid = True
            else:
                valid = False
        elif field.type == "boolean":
            valid = isinstance(value, bool)
        else:
            valid = (
                isinstance(value, int | float)
                and not isinstance(value, bool)
                and (value.bit_length() <= 1024 if isinstance(value, int) else math.isfinite(value))
            )
        if not valid:
            raise RestIntegrationError("Pole integracji ma niepoprawny typ.")


def _auth_headers(manifest: IntegrationManifest, credentials: Mapping[str, str]) -> dict[str, str]:
    auth = manifest.rest_auth
    if auth is None or auth.method == "none":
        return {}
    if auth.method == "api_key_header":
        value = credentials.get(auth.api_key_field or "")
        if not value:
            raise RestIntegrationError("Połączenie integracji nie ma wymaganego sekretu.")
        return {auth.header_name or "": value}
    if auth.method == "bearer":
        value = credentials.get(auth.api_key_field or "")
        if not value:
            raise RestIntegrationError("Połączenie integracji nie ma wymaganego sekretu.")
        return {"Authorization": f"Bearer {value}"}
    username = credentials.get(auth.username_field or "")
    password = credentials.get(auth.password_field or "")
    if username is None or password is None or ":" in username:
        raise RestIntegrationError("Połączenie integracji nie ma wymaganych sekretów.")
    encoded = base64.b64encode(f"{username}:{password}".encode()).decode("ascii")
    return {"Authorization": f"Basic {encoded}"}


def _validate_output_value(field: IntegrationField, value: object) -> object:
    valid = False
    if field.type == "text":
        valid = isinstance(value, str) and len(value) <= 10_000
    elif field.type == "date":
        if isinstance(value, str) and len(value) <= 10:
            try:
                date.fromisoformat(value)
            except ValueError:
                pass
            else:
                valid = True
    elif field.type == "boolean":
        valid = isinstance(value, bool)
    elif field.type == "number":
        valid = (
            isinstance(value, int | float)
            and not isinstance(value, bool)
            and (value.bit_length() <= 1024 if isinstance(value, int) else math.isfinite(value))
        )
    elif field.type == "array":
        valid = isinstance(value, list) and len(value) <= MAX_REST_PAGINATION_ITEMS
    if not valid:
        raise RestIntegrationError("Odpowiedź integracji nie pasuje do zadeklarowanego typu.")
    return value


class RestActionExecutor:
    def __init__(
        self,
        manifest: IntegrationManifest,
        action: IntegrationAction,
        origin: RestOrigin,
        credentials: Callable[[str], Mapping[str, str]],
        *,
        transport: Callable[..., RestResponse] = _send_https,
        address_resolver: Callable[[str, int], tuple[str, ...]] | None = None,
        rate_limiter: _RequestRateLimiter | None = None,
    ) -> None:
        if action.rest is None or manifest.type != "rest":
            raise ValueError("Executor wymaga akcji REST z manifestu REST.")
        self.manifest = manifest
        self.action = action
        self.origin = origin
        self.credential_resolver = credentials
        self.transport = transport
        self.address_resolver = address_resolver or (
            lambda host, port: _resolve_public_addresses(host, port, origin.private_addresses)
        )
        self.rate_limiter = rate_limiter or _RequestRateLimiter(manifest.limits.requests_per_minute)

    @property
    def workflow_retry_safe(self) -> bool:
        """GET has no side effect; other methods only when the API deduplicates keys."""
        definition = self.action.rest
        assert definition is not None
        return definition.method == "GET" or definition.deduplicates_idempotency_key

    def __call__(
        self,
        payload: dict[str, object],
        _principal: RuntimePrincipal,
        *,
        idempotency_key: str | None = None,
        timeout_seconds: float | None = None,
    ) -> dict[str, object]:
        progress = {"sent": False}
        try:
            return self._call(
                payload,
                idempotency_key=idempotency_key,
                timeout_seconds=timeout_seconds,
                progress=progress,
            )
        except RestIntegrationError as error:
            if not progress["sent"]:
                # Validation, credentials, DNS or connect failed: no request left.
                _not_performed(error)
            raise

    def _call(
        self,
        payload: dict[str, object],
        *,
        idempotency_key: str | None,
        timeout_seconds: float | None,
        progress: dict[str, bool],
    ) -> dict[str, object]:
        definition = self.action.rest
        assert definition is not None
        _validate_action_inputs(self.action, payload)
        if idempotency_key is not None and (
            not isinstance(idempotency_key, str)
            or not re.fullmatch(r"[\x21-\x7e]{1,255}", idempotency_key)
        ):
            raise RestIntegrationError("Klucz idempotentności integracji jest niepoprawny.")
        if timeout_seconds is not None and (
            isinstance(timeout_seconds, bool)
            or not isinstance(timeout_seconds, int | float)
            or not math.isfinite(timeout_seconds)
            or timeout_seconds <= 0
        ):
            raise RestIntegrationError("Limit czasu integracji jest niepoprawny.")
        workflow_deadline = (
            time.monotonic() + timeout_seconds if timeout_seconds is not None else None
        )
        connection_name = payload.get("_connection_name")
        if not isinstance(connection_name, str) or not connection_name.strip():
            raise RestIntegrationError("Nie wybrano nazwy połączenia integracji.")
        credentials = self.credential_resolver(connection_name)

        path = definition.path
        for field_id in re.findall(r"\{([a-z][a-z0-9_]{0,62})\}", path):
            value = payload.get(field_id)
            if value is None or isinstance(value, dict | list):
                raise RestIntegrationError("Parametr ścieżki integracji jest niepoprawny.")
            if str(value) in {".", ".."}:
                raise RestIntegrationError("Parametr ścieżki integracji jest niepoprawny.")
            path = path.replace("{" + field_id + "}", quote(str(value), safe=""))
        query_fields = [
            (name, payload[field_id])
            for name, field_id in definition.query_fields.items()
            if field_id in payload and payload[field_id] is not None
        ]
        body_values = {
            name: payload[field_id]
            for name, field_id in definition.body_fields.items()
            if field_id in payload and payload[field_id] is not None
        }
        body = (
            json.dumps(body_values, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            if body_values or definition.hmac_signature is not None
            else None
        )
        if body is not None and len(body) > MAX_REST_REQUEST_BYTES:
            raise RestIntegrationError("Dane integracji przekraczają limit żądania.")

        headers = {"Accept": "application/json", **_auth_headers(self.manifest, credentials)}
        if body is not None:
            headers["Content-Type"] = "application/json"
        if idempotency_key is not None and definition.method in {"POST", "PUT", "PATCH", "DELETE"}:
            headers["Idempotency-Key"] = idempotency_key
        if definition.hmac_signature is not None:
            signature = definition.hmac_signature
            if idempotency_key is None:
                raise RestIntegrationError("Podpis webhooka wymaga klucza idempotentności.")
            secret = credentials.get(signature.secret_field)
            if not isinstance(secret, str) or len(secret.encode("utf-8")) < 32:
                raise RestIntegrationError("Połączenie webhooka nie ma poprawnego klucza HMAC.")
            timestamp = str(int(time.time()))
            signing_input = (
                timestamp.encode("ascii")
                + b"."
                + idempotency_key.encode("ascii")
                + b"."
                + (body or b"")
            )
            digest = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).hexdigest()
            headers[signature.timestamp_header] = timestamp
            headers[signature.signature_header] = f"sha256={digest}"

        def send_page(cursor: str | int | None = None) -> tuple[RestResponse, object]:
            self.rate_limiter.acquire()
            request_timeout = float(self.manifest.limits.timeout_seconds)
            if workflow_deadline is not None:
                remaining = workflow_deadline - time.monotonic()
                if remaining <= 0:
                    raise RestIntegrationError("Przekroczono limit czasu integracji.")
                request_timeout = min(request_timeout, remaining)
            page_query = list(query_fields)
            if definition.pagination is not None and cursor is not None:
                page_query.append((definition.pagination.cursor_parameter, cursor))
            query = urlencode(page_query)
            target = path + (f"?{query}" if query else "")
            if len(target.encode("ascii")) > MAX_REST_TARGET_BYTES:
                raise RestIntegrationError("Adres żądania integracji przekracza limit rozmiaru.")
            addresses = self.address_resolver(self.origin.host, self.origin.port)
            # Checked again after any resolver, so the connection is pinned only to
            # global addresses or this origin's exactly approved private ones.
            if not addresses or any(
                not destination_allowed(item, self.origin.private_addresses)
                for item in addresses
            ):
                raise RestIntegrationError(
                    "Host integracji rozwiązuje się do adresu niedozwolonego."
                )
            try:
                progress["sent"] = True
                response = self.transport(
                    definition.method,
                    self.origin,
                    target,
                    headers,
                    body,
                    request_timeout,
                    addresses,
                )
            except RestIntegrationError:
                raise
            except Exception as error:
                raise RestIntegrationError("Wywołanie integracji REST nie powiodło się.") from error
            if len(response.body) > MAX_REST_RESPONSE_BYTES:
                raise RestIntegrationError("Odpowiedź integracji przekracza limit rozmiaru.")
            if not 200 <= response.status < 300:
                error = RestIntegrationError(f"Integracja zwróciła status HTTP {response.status}.")
                if response.status in definition.not_performed_statuses:
                    # The manifest documents this answer as a rejection with no effect.
                    raise _not_performed(error)
                # The request reached the provider: without a documented guarantee the
                # outcome is unknown, even for 4xx (the provider may have acted first).
                raise error
            if not self.action.outputs:
                return response, {}
            try:
                document = json.loads(
                    response.body.decode("utf-8"),
                    parse_constant=lambda _value: (_ for _ in ()).throw(ValueError()),
                )
            except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as error:
                raise RestIntegrationError("Integracja nie zwróciła poprawnego JSON.") from error
            return response, document

        pagination = definition.pagination
        if pagination is None:
            _response, document = send_page()
            output_fields = {field.id: field for field in self.action.outputs}
            output: dict[str, object] = {}
            for output_id, pointer in definition.response_fields.items():
                field = output_fields[output_id]
                value = _json_pointer(document, pointer)
                if value is None and not field.required:
                    continue
                output[output_id] = _validate_output_value(field, value)
            return output

        cursor: str | int | None = pagination.initial_cursor
        seen_cursors: set[str] = set()
        collected: list[object] = []
        collected_bytes = 0
        for page_index in range(pagination.max_pages):
            response, document = send_page(cursor)
            items = _json_pointer(document, pagination.items_pointer)
            if not isinstance(items, list):
                raise RestIntegrationError("Wynik paginacji integracji nie jest listą.")
            collected.extend(items)
            collected_bytes += len(response.body)
            if (
                len(collected) > MAX_REST_PAGINATION_ITEMS
                or collected_bytes > MAX_REST_PAGINATION_BYTES
            ):
                raise RestIntegrationError("Wynik paginacji przekracza limit rozmiaru.")
            try:
                next_cursor = _json_pointer(document, pagination.next_cursor_pointer)
            except RestIntegrationError:
                next_cursor = None
            if next_cursor is None or next_cursor == "":
                break
            if isinstance(next_cursor, bool) or not isinstance(next_cursor, str | int):
                raise RestIntegrationError("Kursor paginacji integracji jest niepoprawny.")
            cursor_key = str(next_cursor)
            if cursor_key in seen_cursors:
                raise RestIntegrationError("Integracja zwróciła powtarzający się kursor.")
            seen_cursors.add(cursor_key)
            if page_index == pagination.max_pages - 1:
                raise RestIntegrationError("Integracja przekroczyła limit stron paginacji.")
            cursor = next_cursor
        output_id = next(
            output_id
            for output_id, pointer in definition.response_fields.items()
            if pointer == pagination.items_pointer
        )
        output_field = next(field for field in self.action.outputs if field.id == output_id)
        return {output_id: _validate_output_value(output_field, collected)}


def create_rest_integration_actions(
    manifests: list[IntegrationManifest],
    origins: RestOriginAllowlist,
    credentials_by_connection: Mapping[str, Mapping[str, Mapping[str, str]]],
) -> dict[str, Callable[[dict[str, object], RuntimePrincipal], object]]:
    """Build pinned host callbacks with connection credentials held outside Blueprints.

    `credentials_by_connection` is keyed by ``integration@version:connection-name`` and
    is supplied only by the installation host/preview supervisor.
    """
    result: dict[str, Callable[[dict[str, object], RuntimePrincipal], object]] = {}
    for manifest in manifests:
        if manifest.type != "rest":
            continue
        origin = origins.get(manifest.id, manifest.version)
        if origin is None:
            continue
        rate_limiter = _RequestRateLimiter(manifest.limits.requests_per_minute)
        for action in manifest.actions:
            if action.rest is None:
                continue

            def resolve(name: str, *, selected=manifest, available=credentials_by_connection):
                key = f"{selected.id}@{selected.version}:{name}"
                values = available.get(key)
                if values is None:
                    raise RestIntegrationError(
                        "Nie znaleziono skonfigurowanego połączenia integracji."
                    )
                return values

            result[f"{manifest.id}@{manifest.version}:{action.id}"] = RestActionExecutor(
                manifest, action, origin, resolve, rate_limiter=rate_limiter
            )
    return result

