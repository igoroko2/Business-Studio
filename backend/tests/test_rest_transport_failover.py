"""Etap 10: HTTPS failover between resolved addresses must not resend a request.

A host can resolve to several public addresses. Trying the next address is safe
only while no request bytes were sent (the TCP/TLS connection failed). Once a
request may have reached the provider, a failure must end the call: sending the
same POST to another address can perform the external operation twice even
within one workflow attempt.

The whole call also has one time budget: each extra address must not get a fresh
full timeout, or the provider call can outlive the workflow deadline.
"""

from __future__ import annotations

import pytest

from runtime import rest_integrations
from runtime.rest_integrations import RestIntegrationError, RestOrigin, _send_https

ORIGIN = RestOrigin(host="api.example.test", port=443, rendered="https://api.example.test")


class _Response:
    status = 201

    def read(self, _limit: int) -> bytes:
        return b'{"id":"synthetic"}'


class _FakeConnectionFactory:
    """Synthetic replacement for the pinned HTTPS connection; no network is used."""

    def __init__(self, behaviour: dict[str, str]) -> None:
        self.behaviour = behaviour
        self.connected: list[str] = []
        self.requests: list[str] = []
        self.timeouts: list[float] = []

    def __call__(self, host: str, port: int, address: str, timeout: float):
        factory = self
        factory.timeouts.append(timeout)

        class _Connection:
            def connect(self) -> None:
                if factory.behaviour.get(address) == "connect_fails":
                    raise ConnectionRefusedError("synthetic refused")
                factory.connected.append(address)

            def request(self, method, target, body=None, headers=None) -> None:
                if address not in factory.connected:
                    self.connect()
                factory.requests.append(address)

            def getresponse(self):
                if factory.behaviour.get(address) == "response_times_out":
                    raise TimeoutError("synthetic read timeout after request was sent")
                return _Response()

            def close(self) -> None:
                pass

        return _Connection()


def _send(monkeypatch, behaviour: dict[str, str], timeout: float = 5):
    factory = _FakeConnectionFactory(behaviour)
    monkeypatch.setattr(rest_integrations, "_PinnedHTTPSConnection", factory)
    addresses = ("203.0.113.10", "203.0.113.11")
    try:
        return factory, _send_https(
            "POST", ORIGIN, "/orders", {"Idempotency-Key": "k"}, b"{}", timeout, addresses
        )
    except RestIntegrationError as error:
        return factory, error


def test_failover_after_request_was_sent_does_not_resend_the_post(monkeypatch):
    factory, result = _send(monkeypatch, {"203.0.113.10": "response_times_out"})

    assert isinstance(result, RestIntegrationError)
    # The provider may already have executed the POST; it must reach it only once.
    assert factory.requests == ["203.0.113.10"]


def test_failover_before_any_request_tries_the_next_address(monkeypatch):
    factory, result = _send(monkeypatch, {"203.0.113.10": "connect_fails"})

    assert result.status == 201
    assert factory.requests == ["203.0.113.11"]


def test_failover_shares_one_time_budget(monkeypatch):
    # start, first address, second address (3.5 s spent on the refused connect)
    readings = [100.0, 100.0, 103.5]
    monkeypatch.setattr(
        rest_integrations.time,
        "monotonic",
        lambda: readings.pop(0) if len(readings) > 1 else readings[0],
    )
    factory, result = _send(monkeypatch, {"203.0.113.10": "connect_fails"}, timeout=5)

    assert result.status == 201
    assert factory.timeouts[0] == pytest.approx(5)
    assert factory.timeouts[1] == pytest.approx(1.5)
