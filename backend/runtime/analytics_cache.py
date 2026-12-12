"""Small process-local cache for permission-scoped analytics results."""

from __future__ import annotations

import hashlib
import json
import math
import os
import threading
from collections import OrderedDict
from dataclasses import dataclass
from time import monotonic
from typing import Any

from core.blueprint import Blueprint, Scope
from runtime.permissions import RuntimePrincipal


def _environment_integer(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        return int(raw, 10)
    except ValueError as error:
        raise ValueError(f"{name} musi być liczbą całkowitą.") from error


def _environment_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        return float(raw)
    except ValueError as error:
        raise ValueError(f"{name} musi być liczbą.") from error


@dataclass(frozen=True)
class AnalyticsCacheSettings:
    """Explicit in-process limits. A zero value disables the corresponding cache."""

    ttl_seconds: float = 5.0
    max_entries: int = 64
    max_entry_bytes: int = 32_768
    max_bytes: int = 1_048_576

    def __post_init__(self) -> None:
        if (
            isinstance(self.ttl_seconds, bool)
            or not isinstance(self.ttl_seconds, int | float)
            or not math.isfinite(self.ttl_seconds)
            or not 0 <= self.ttl_seconds <= 60
        ):
            raise ValueError("TTL cache analitycznego musi wynosić od 0 do 60 sekund.")
        for name, value, maximum in (
            ("max_entries", self.max_entries, 4096),
            ("max_entry_bytes", self.max_entry_bytes, 524_288),
            ("max_bytes", self.max_bytes, 33_554_432),
        ):
            if type(value) is not int or not 0 <= value <= maximum:
                raise ValueError(f"Limit {name} cache analitycznego jest nieprawidłowy.")

    @classmethod
    def from_environment(cls) -> AnalyticsCacheSettings:
        """Read optional Runtime environment overrides, rejecting invalid values."""
        return cls(
            ttl_seconds=_environment_float("BUSINESS_STUDIO_ANALYTICS_CACHE_TTL_SECONDS", 5.0),
            max_entries=_environment_integer("BUSINESS_STUDIO_ANALYTICS_CACHE_MAX_ENTRIES", 64),
            max_entry_bytes=_environment_integer(
                "BUSINESS_STUDIO_ANALYTICS_CACHE_MAX_ENTRY_BYTES", 32_768
            ),
            max_bytes=_environment_integer("BUSINESS_STUDIO_ANALYTICS_CACHE_MAX_BYTES", 1_048_576),
        )


@dataclass(frozen=True)
class _CacheEntry:
    expires_at: float
    payload: bytes


class AnalyticsResultCache:
    """LRU cache with a short TTL and strict entry and total-memory ceilings."""

    def __init__(self, settings: AnalyticsCacheSettings) -> None:
        self.settings = settings
        self._entries: OrderedDict[str, _CacheEntry] = OrderedDict()
        self._size_bytes = 0
        self._lock = threading.Lock()

    @property
    def enabled(self) -> bool:
        return all(
            value > 0
            for value in (
                self.settings.ttl_seconds,
                self.settings.max_entries,
                self.settings.max_entry_bytes,
                self.settings.max_bytes,
            )
        )

    @staticmethod
    def blueprint_fingerprint(blueprint: Blueprint) -> str:
        document = json.dumps(
            blueprint.model_dump(mode="json"),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
        return hashlib.sha256(document.encode("utf-8")).hexdigest()

    @staticmethod
    def make_key(
        *,
        blueprint_fingerprint: str,
        data_version: int,
        principal: RuntimePrincipal,
        scope: Scope,
        query: dict[str, Any],
    ) -> str:
        overrides = [
            (
                item.resource_type,
                item.resource_name,
                item.action,
                item.effect,
                item.scope,
            )
            for item in principal.permission_overrides
        ]
        overrides.sort(key=lambda item: json.dumps(item, ensure_ascii=False, separators=(",", ":")))
        material = {
            "blueprint": blueprint_fingerprint,
            "data_version": data_version,
            "principal": {
                "role": principal.role,
                "user_id": principal.user_id,
                "account_backed": principal.account_backed,
                "permission_overrides": overrides,
            },
            "scope": scope.value,
            "query": query,
        }
        encoded = json.dumps(
            material,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()

    def get(self, key: str) -> dict[str, Any] | None:
        now = monotonic()
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            if entry.expires_at <= now:
                self._remove(key)
                return None
            self._entries.move_to_end(key)
            try:
                value = json.loads(entry.payload)
            except (UnicodeDecodeError, json.JSONDecodeError):
                self._remove(key)
                return None
            return value if isinstance(value, dict) else None

    def put(self, key: str, value: dict[str, Any]) -> None:
        settings = self.settings
        if (
            settings.ttl_seconds == 0
            or settings.max_entries == 0
            or settings.max_entry_bytes == 0
            or settings.max_bytes == 0
        ):
            return
        try:
            payload = json.dumps(
                value,
                ensure_ascii=False,
                separators=(",", ":"),
                allow_nan=False,
            ).encode("utf-8")
        except (TypeError, ValueError, UnicodeEncodeError):
            return
        if len(payload) > settings.max_entry_bytes or len(payload) > settings.max_bytes:
            return

        with self._lock:
            self._remove(key)
            self._entries[key] = _CacheEntry(monotonic() + settings.ttl_seconds, payload)
            self._size_bytes += len(payload)
            while (
                len(self._entries) > settings.max_entries or self._size_bytes > settings.max_bytes
            ):
                oldest = next(iter(self._entries))
                self._remove(oldest)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
            self._size_bytes = 0

    def _remove(self, key: str) -> None:
        entry = self._entries.pop(key, None)
        if entry is not None:
            self._size_bytes -= len(entry.payload)

