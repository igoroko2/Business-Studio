"""Offline Ed25519 license verification and expiry policy for Runtime."""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import threading
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

GRACE_PERIOD = timedelta(days=14)
WARNING_PERIOD = timedelta(days=14)


class LicenseVerificationError(ValueError):
    """The signed license is malformed, invalid, expired for this installation, or tampered with."""


class LicenseClaims(BaseModel):
    """Fields covered by the license signature."""

    model_config = ConfigDict(extra="forbid")

    license_id: str = Field(min_length=1, max_length=128)
    customer_id: str = Field(min_length=1, max_length=128)
    installation_id: str = Field(min_length=1, max_length=128)
    activated_at: datetime
    expires_at: datetime

    @field_validator("activated_at", "expires_at")
    @classmethod
    def require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Daty licencji muszą zawierać strefę czasową.")
        return value.astimezone(UTC)

    @model_validator(mode="after")
    def require_positive_period(self) -> LicenseClaims:
        if self.expires_at <= self.activated_at:
            raise ValueError("Data wygaśnięcia musi być późniejsza niż aktywacja.")
        return self


@dataclass(frozen=True)
class LicenseStatus:
    status: Literal["active", "reminder", "read_only", "unlicensed", "invalid", "not_yet_active"]
    read_only: bool
    license_id: str | None = None
    customer_id: str | None = None
    installation_id: str | None = None
    activated_at: str | None = None
    expires_at: str | None = None
    days_until_expiry: int | None = None
    grace_days_left: int | None = None
    message: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class LicenseHistoryEntry:
    at: str
    action: Literal["installed", "renewed"]
    license_id: str
    expires_at: str
    document_sha256: str


def canonical_payload(payload: dict[str, Any]) -> bytes:
    """Return the one canonical JSON representation signed by the issuer."""
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")


class LicenseManager:
    """Verifies an offline signed license and records license replacement history.

    ``public_key`` is the issuer's raw 32-byte Ed25519 public key, or its base64 form.
    The private signing key must never be present in Business Studio.
    """

    def __init__(
        self,
        public_key: bytes | str,
        installation_id: str,
        license_document: dict[str, Any] | None = None,
        storage_path: Path | None = None,
        clock=None,
    ) -> None:
        self._public_key_bytes = self._decode_public_key(public_key)
        self.installation_id = installation_id
        self.storage_path = storage_path
        self._clock = clock or (lambda: datetime.now(UTC))
        self._lock = threading.RLock()
        self._history: list[LicenseHistoryEntry] = []
        self._storage_invalid = False
        self._document = license_document
        if storage_path is not None and storage_path.exists():
            try:
                saved = json.loads(storage_path.read_text(encoding="utf-8"))
                self._document = saved.get("license")
                self._history = [LicenseHistoryEntry(**row) for row in saved.get("history", [])]
            except (OSError, ValueError, TypeError, json.JSONDecodeError):
                self._storage_invalid = True

    @staticmethod
    def _decode_public_key(value: bytes | str) -> bytes:
        if isinstance(value, bytes):
            raw = value
        else:
            try:
                raw = base64.b64decode(value, validate=True)
            except (binascii.Error, ValueError) as error:
                raise ValueError("Klucz publiczny licencji musi być poprawnym Base64.") from error
        if len(raw) != 32:
            raise ValueError("Klucz publiczny Ed25519 musi mieć 32 bajty.")
        return raw

    def _claims(self, document: dict[str, Any]) -> LicenseClaims:
        try:
            payload = document["payload"]
            signature_text = document["signature"]
            if not isinstance(payload, dict) or not isinstance(signature_text, str):
                raise LicenseVerificationError("Niepoprawny format licencji.")
            signature = base64.b64decode(signature_text, validate=True)
            Ed25519PublicKey.from_public_bytes(self._public_key_bytes).verify(
                signature, canonical_payload(payload)
            )
            claims = LicenseClaims.model_validate(payload)
        except (
            KeyError,
            TypeError,
            ValueError,
            binascii.Error,
            InvalidSignature,
            ValidationError,
        ) as error:
            raise LicenseVerificationError(
                "Nie można zweryfikować podpisu lub danych licencji."
            ) from error
        if claims.installation_id != self.installation_id:
            raise LicenseVerificationError("Licencja jest przypisana do innej instalacji.")
        return claims

    def current_status(self) -> LicenseStatus:
        with self._lock:
            document = self._document
            storage_invalid = self._storage_invalid
        if storage_invalid:
            return LicenseStatus("invalid", True, message="Nie można odczytać magazynu licencji.")
        if document is None:
            return LicenseStatus("unlicensed", True, message="Instalacja nie ma aktywnej licencji.")
        try:
            claims = self._claims(document)
        except LicenseVerificationError:
            return LicenseStatus("invalid", True, message="Licencja jest nieprawidłowa.")

        now = self._clock()
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("Zegar licencji musi zwracać datę ze strefą czasową.")
        now = now.astimezone(UTC)
        common = {
            "license_id": claims.license_id,
            "customer_id": claims.customer_id,
            "installation_id": claims.installation_id,
            "activated_at": claims.activated_at.isoformat(),
            "expires_at": claims.expires_at.isoformat(),
        }
        if now < claims.activated_at:
            return LicenseStatus(
                "not_yet_active", True, **common, message="Licencja nie jest jeszcze aktywna."
            )
        if now < claims.expires_at:
            remaining = claims.expires_at - now
            days = max(0, (remaining + timedelta(days=1) - timedelta(microseconds=1)).days)
            message = "Licencja wkrótce wygaśnie." if remaining <= WARNING_PERIOD else None
            return LicenseStatus("active", False, **common, days_until_expiry=days, message=message)

        grace_end = claims.expires_at + GRACE_PERIOD
        if now < grace_end:
            remaining = grace_end - now
            days = max(0, (remaining + timedelta(days=1) - timedelta(microseconds=1)).days)
            return LicenseStatus(
                "reminder",
                False,
                **common,
                grace_days_left=days,
                message="Licencja wygasła. Odnow ją w ciągu 14 dni.",
            )
        return LicenseStatus(
            "read_only", True, **common, grace_days_left=0,
            message="Okres przypomnień minął. Aplikacja działa w trybie tylko do odczytu.",
        )

    def install(self, document: dict[str, Any]) -> LicenseStatus:
        """Validate and atomically replace the license, retaining a sanitized audit trail."""
        claims = self._claims(document)
        now = self._clock()
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("Zegar licencji musi zwracać datę ze strefą czasową.")
        with self._lock:
            previous = self._document
            action: Literal["installed", "renewed"] = (
                "renewed" if previous is not None else "installed"
            )
            entry = LicenseHistoryEntry(
                at=now.astimezone(UTC).isoformat(),
                action=action,
                license_id=claims.license_id,
                expires_at=claims.expires_at.isoformat(),
                document_sha256=hashlib.sha256(canonical_payload(document)).hexdigest(),
            )
            history = [*self._history, entry]
            if self.storage_path is not None:
                self._persist(document, history)
            self._document = document
            self._history = history
            self._storage_invalid = False
        return self.current_status()

    def history(self) -> list[dict[str, str]]:
        with self._lock:
            return [asdict(entry) for entry in self._history]

    def _persist(self, document: dict[str, Any], history: list[LicenseHistoryEntry]) -> None:
        assert self.storage_path is not None
        self.storage_path.parent.mkdir(parents=True, exist_ok=True)
        content = json.dumps(
            {"license": document, "history": [asdict(entry) for entry in history]},
            indent=2,
            ensure_ascii=False,
        )
        temporary = self.storage_path.with_name(f".{self.storage_path.name}.tmp")
        temporary.write_text(content, encoding="utf-8")
        if os.name != "nt":
            temporary.chmod(0o600)
        temporary.replace(self.storage_path)
