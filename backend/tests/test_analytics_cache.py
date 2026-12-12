"""Bounded analytics result cache behavior and configuration."""

from __future__ import annotations

import pytest

from core.blueprint import Scope
from runtime.analytics_cache import AnalyticsCacheSettings, AnalyticsResultCache
from runtime.permissions import RuntimePermissionOverride, RuntimePrincipal


def test_cache_key_is_scoped_to_blueprint_data_principal_permissions_and_query():
    cache_key = AnalyticsResultCache.make_key
    principal = RuntimePrincipal(role="owner", user_id="user-a")
    base = {
        "blueprint_fingerprint": "blueprint-a",
        "data_version": 3,
        "principal": principal,
        "scope": Scope.OWN,
        "query": {"entity": "customer", "filters": []},
    }
    key = cache_key(**base)

    assert key != cache_key(**{**base, "blueprint_fingerprint": "blueprint-b"})
    assert key != cache_key(**{**base, "data_version": 4})
    assert key != cache_key(**{**base, "query": {"entity": "task", "filters": []}})
    assert key != cache_key(
        **{**base, "principal": RuntimePrincipal(role="admin", user_id="user-a")}
    )
    assert key != cache_key(
        **{**base, "principal": RuntimePrincipal(role="owner", user_id="user-b")}
    )
    assert key != cache_key(**{**base, "scope": Scope.ALL})
    assert key != cache_key(**{**base, "query": {"entity": "customer", "filters": ["x"]}})
    assert key != cache_key(
        **{
            **base,
            "principal": RuntimePrincipal(
                role="owner",
                user_id="user-a",
                permission_overrides=(
                    RuntimePermissionOverride("entity", "customer", "read", "deny"),
                ),
            ),
        }
    )
    # Malformed host-supplied override sets must not crash canonicalization.
    with_optional_scopes = RuntimePrincipal(
        role="owner",
        user_id="user-a",
        permission_overrides=(
            RuntimePermissionOverride("entity", "customer", "read", "allow", None),
            RuntimePermissionOverride("entity", "customer", "read", "allow", ""),
        ),
    )
    assert cache_key(**{**base, "principal": with_optional_scopes})


def test_cache_enforces_lru_entry_and_total_byte_limits():
    cache = AnalyticsResultCache(
        AnalyticsCacheSettings(ttl_seconds=10, max_entries=2, max_entry_bytes=64, max_bytes=96)
    )
    cache.put("first", {"value": "a" * 20})
    cache.put("second", {"value": "b" * 20})
    assert cache.get("first") == {"value": "a" * 20}

    cache.put("third", {"value": "c" * 20})

    assert cache.get("first") == {"value": "a" * 20}
    assert cache.get("second") is None
    assert cache.get("third") == {"value": "c" * 20}
    assert cache._size_bytes <= 96
    assert len(cache._entries) <= 2


def test_cache_ttl_and_oversized_results(monkeypatch):
    now = [100.0]
    monkeypatch.setattr("runtime.analytics_cache.monotonic", lambda: now[0])
    cache = AnalyticsResultCache(
        AnalyticsCacheSettings(ttl_seconds=2, max_entries=4, max_entry_bytes=32, max_bytes=64)
    )
    cache.put("small", {"value": 1})
    cache.put("large", {"value": "x" * 64})

    assert cache.get("small") == {"value": 1}
    assert cache.get("large") is None
    now[0] += 2
    assert cache.get("small") is None


def test_cache_can_be_disabled_and_reads_bounded_runtime_environment(monkeypatch):
    monkeypatch.setenv("BUSINESS_STUDIO_ANALYTICS_CACHE_TTL_SECONDS", "0")
    monkeypatch.setenv("BUSINESS_STUDIO_ANALYTICS_CACHE_MAX_ENTRIES", "0")
    settings = AnalyticsCacheSettings.from_environment()
    cache = AnalyticsResultCache(settings)
    cache.put("disabled", {"value": 1})
    assert cache.get("disabled") is None

    monkeypatch.setenv("BUSINESS_STUDIO_ANALYTICS_CACHE_TTL_SECONDS", "61")
    with pytest.raises(ValueError):
        AnalyticsCacheSettings.from_environment()

