"""#257: SSRF hardening of the REST connector.

Every destination must be a global address, or one exact private address the host
administrator approved for that origin. IPv6 forms that embed an IPv4 address are
judged by it, the connection is pinned to the validated address (no DNS
rebinding), redirects are never followed and proxies from the environment are never
used. Synthetic data only: no request leaves the machine.
"""

from __future__ import annotations

import socket

import pytest

from runtime import rest_integrations
from runtime.permissions import RuntimePrincipal
from runtime.rest_integrations import (
    RestActionExecutor,
    RestIntegrationError,
    RestOriginAllowlist,
    RestResponse,
    _PinnedHTTPSConnection,
    _resolve_public_addresses,
    destination_allowed,
    parse_https_origin,
)
from tests.test_rest_integrations import rest_manifest

ADMIN = RuntimePrincipal(role="admin", user_id="u-1")
SECRET = "synthetic-token-never-leaves"


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "::1",
        "10.0.0.5",
        "172.16.0.1",
        "192.168.1.1",
        "100.64.0.1",
        "169.254.169.254",  # cloud metadata
        "fd00:ec2::254",  # IPv6 metadata (ULA)
        "fe80::1%eth0",
        "::ffff:127.0.0.1",
        "::ffff:169.254.169.254",
        "64:ff9b::a9fe:a9fe",  # NAT64 to the metadata address
        "64:ff9b::a00:5",
        "::127.0.0.1",  # deprecated IPv4-compatible form
        "2002:a9fe:a9fe::1",  # 6to4
        "0.0.0.0",
        "::",
        "224.0.0.1",
        "ff0e::1",
        "240.0.0.1",
        "not-an-ip",
    ],
)
def test_non_global_destinations_are_blocked(address):
    assert not destination_allowed(address)


@pytest.mark.parametrize("address", ["93.184.216.34", "2606:4700::1111", "64:ff9b::5db8:d822"])
def test_global_destinations_are_allowed(address):
    assert destination_allowed(address)


def _dns(monkeypatch, *answers: str) -> None:
    monkeypatch.setattr(
        rest_integrations.socket,
        "getaddrinfo",
        lambda *_args, **_kwargs: [
            (socket.AF_INET6 if ":" in item else socket.AF_INET, socket.SOCK_STREAM, 6, "",
             (item, 443))
            for item in answers
        ],
    )


@pytest.mark.parametrize("host", ["2130706433", "0x7f.1", "127.1", "internal.example.test"])
def test_alternative_notations_resolving_to_loopback_are_blocked(monkeypatch, host):
    # Not an IP literal for the origin parser, so it is resolved and then checked.
    assert parse_https_origin(f"https://{host}").host == host
    _dns(monkeypatch, "127.0.0.1")
    with pytest.raises(RestIntegrationError, match="niedozwolonego"):
        _resolve_public_addresses(host, 443)


def _executor(origin, *, transport, resolver=None) -> RestActionExecutor:
    manifest = rest_manifest()
    return RestActionExecutor(
        manifest,
        manifest.actions[0],
        origin,
        lambda _name: {"token": SECRET},
        transport=transport,
        address_resolver=resolver,
    )


def test_dns_rebinding_is_checked_on_every_call_before_sending(monkeypatch):
    sent: list[tuple[str, ...]] = []
    answers = iter([("93.184.216.34",), ("10.0.0.5",)])

    def transport(_method, _origin, _target, _headers, _body, _timeout, addresses):
        sent.append(addresses)
        return RestResponse(200, b'{"data":{"title":"A"}}')

    executor = _executor(
        parse_https_origin("https://api.example.test"),
        transport=transport,
        resolver=lambda _host, _port: next(answers),
    )
    assert executor({"item_id": "1", "_connection_name": "c"}, ADMIN) == {"title": "A"}
    with pytest.raises(RestIntegrationError, match="niedozwolonego"):
        executor({"item_id": "2", "_connection_name": "c"}, ADMIN)
    assert sent == [("93.184.216.34",)]  # the rebound answer never reached a socket


def _capture_connect(monkeypatch) -> list[tuple]:
    calls: list[tuple] = []

    def create_connection(address, timeout=None, *args, **kwargs):
        calls.append(address)
        raise ConnectionRefusedError("synthetic: no network in tests")

    monkeypatch.setattr(rest_integrations.socket, "create_connection", create_connection)
    return calls


def test_connection_is_pinned_and_ignores_proxy_environment(monkeypatch):
    for name in ("HTTPS_PROXY", "https_proxy", "ALL_PROXY", "HTTP_PROXY"):
        monkeypatch.setenv(name, "http://10.0.0.1:3128")
    calls = _capture_connect(monkeypatch)
    connection = _PinnedHTTPSConnection("api.example.test", 443, "93.184.216.34", 1.0)
    with pytest.raises(ConnectionRefusedError):
        connection.connect()
    assert calls == [("93.184.216.34", 443)]
    assert connection._tunnel_host is None  # no CONNECT tunnel through a proxy


def test_redirect_is_not_followed_and_credentials_go_to_one_host_only():
    calls: list[dict] = []

    def transport(_method, origin, target, headers, _body, _timeout, addresses):
        calls.append({"host": origin.host, "target": target, "headers": dict(headers)})
        return RestResponse(302, b"")  # Location: http://169.254.169.254/... is ignored

    executor = _executor(
        parse_https_origin("https://api.example.test"),
        transport=transport,
        resolver=lambda _host, _port: ("93.184.216.34",),
    )
    with pytest.raises(RestIntegrationError, match="status HTTP 302"):
        executor({"item_id": "1", "_connection_name": "c"}, ADMIN)
    assert len(calls) == 1
    assert calls[0]["host"] == "api.example.test"
    assert calls[0]["headers"]["Authorization"] == f"Bearer {SECRET}"


def test_injected_resolver_cannot_widen_the_policy():
    called = []
    executor = _executor(
        parse_https_origin("https://api.example.test"),
        transport=lambda *args: called.append(args),
        resolver=lambda _host, _port: ("169.254.169.254",),
    )
    with pytest.raises(RestIntegrationError, match="niedozwolonego"):
        executor({"item_id": "1", "_connection_name": "c"}, ADMIN)
    assert called == []


# --- exact private allowlist for self-hosted services ----------------------------------


def test_exact_private_address_is_reachable_only_for_its_origin(monkeypatch):
    allowlist = RestOriginAllowlist(
        {
            "example.api@1.0.0": {
                "origin": "https://crm.internal.example.test:8443",
                "private_addresses": ["10.0.0.5", "FD00::5"],
            },
            "other.api@1.0.0": "https://api.example.test",
        }
    )
    origin = allowlist.get("example.api", "1.0.0")
    assert origin.private_addresses == frozenset({"10.0.0.5", "fd00::5"})
    # Round trip through the Runtime configuration written by Studio.
    assert RestOriginAllowlist(
        {"example.api@1.0.0": origin.document()}
    ).get("example.api", "1.0.0") == origin
    assert allowlist.get("other.api", "1.0.0").document() == "https://api.example.test"

    sent = []

    def transport(_method, _origin, _target, _headers, _body, _timeout, addresses):
        sent.append(addresses)
        return RestResponse(200, b'{"data":{"title":"A"}}')

    def call(item: str):  # a fresh executor each time: the manifest allows 2 calls/min
        executor = _executor(origin, transport=transport)
        return executor({"item_id": item, "_connection_name": "c"}, ADMIN)

    _dns(monkeypatch, "10.0.0.5")
    assert call("1") == {"title": "A"}
    _dns(monkeypatch, "10.0.0.6")  # same network, not approved
    with pytest.raises(RestIntegrationError, match="niedozwolonego"):
        call("2")
    _dns(monkeypatch, "127.0.0.1")
    with pytest.raises(RestIntegrationError, match="niedozwolonego"):
        call("3")
    assert sent == [("10.0.0.5",)]

    # The approval is per origin: another integration cannot reach 10.0.0.5.
    other = _executor(allowlist.get("other.api", "1.0.0"), transport=transport)
    _dns(monkeypatch, "10.0.0.5")
    with pytest.raises(RestIntegrationError, match="niedozwolonego"):
        other({"item_id": "4", "_connection_name": "c"}, ADMIN)


def test_private_ip_literal_origin_requires_its_exact_approval():
    with pytest.raises(ValueError):
        RestOriginAllowlist({"example.api@1.0.0": "https://10.0.0.5:8443"})
    allowed = RestOriginAllowlist(
        {
            "example.api@1.0.0": {
                "origin": "https://10.0.0.5:8443",
                "private_addresses": ["10.0.0.5"],
            }
        }
    )
    assert allowed.get("example.api", "1.0.0").rendered == "https://10.0.0.5:8443"


@pytest.mark.parametrize(
    "addresses",
    [
        [],
        ["127.0.0.1"],
        ["::1"],
        ["169.254.169.254"],
        ["fe80::1"],
        ["93.184.216.34"],  # public needs no approval
        ["10.0.0.0/8"],  # ranges are not exact addresses
        ["crm.internal"],
        ["224.0.0.1"],
        [f"10.0.0.{index}" for index in range(1, 18)],
    ],
)
def test_private_allowlist_accepts_only_exact_private_addresses(addresses):
    with pytest.raises(ValueError):
        RestOriginAllowlist(
            {
                "example.api@1.0.0": {
                    "origin": "https://crm.internal.example.test",
                    "private_addresses": addresses,
                }
            }
        )


def test_private_allowlist_entry_rejects_unknown_fields():
    with pytest.raises(ValueError):
        RestOriginAllowlist(
            {
                "example.api@1.0.0": {
                    "origin": "https://crm.internal.example.test",
                    "private_addresses": ["10.0.0.5"],
                    "allow_all": True,
                }
            }
        )
    with pytest.raises(ValueError):
        RestOriginAllowlist.from_environment('{"example.api@1.0.0": ["https://x.example.test"]}')
