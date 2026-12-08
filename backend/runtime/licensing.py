"""Offline Ed25519 license verification (format v2) and expiry policy for Runtime.

Licenses are signed by the separate Business Studio issuer tool (kept under ``tools/``), which runs
only on the issuer's own machine. Runtime holds a *trust store* of public keys and can verify
licenses without any network connection. A public key cannot create new valid licenses.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import os
import threading
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any, Literal

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

GRACE_PERIOD = timedelta(days=14)
WARNING_PERIOD = timedelta(days=14)

FORMAT_VERSION = 2
PRODUCT_ID = "business-studio"
SCOPE_RUNTIME = "runtime"
# Prefix of every signed message. It binds a signature to Business Studio licenses, so a
# signature made by the same key for another purpose or product can never validate here.
SIGNING_DOMAIN = b"business-studio/license/v2\n"

TRUST_STORE_FORMAT = "business-studio-trust-store"
TRUST_STORE_VERSION = 1
KEY_ID_PATTERN = r"^[a-z0-9][a-z0-9._-]{2,63}$"
KeyStatus = Literal["active", "retired", "distrusted"]
# Status can only move forward: a distrusted key can never become trusted again by accident.
_STATUS_RANK: dict[str, int] = {"active": 0, "retired": 1, "distrusted": 2}


class LicenseVerificationError(ValueError):
    """The signed license is malformed, invalid, expired for this installation, or tampered with."""


class TrustStoreError(ValueError):
    """The trust store of public keys is malformed, unsafe, or changed in a forbidden way."""


@dataclass(frozen=True)
class TrustedKey:
    """One public key the installation trusts to sign licenses."""

    key_id: str
    public_key: bytes
    status: KeyStatus
    retired_at: datetime | None = None


class _TrustedKeyModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key_id: str = Field(pattern=KEY_ID_PATTERN)
    public_key: str = Field(min_length=1, max_length=128)
    status: KeyStatus
    retired_at: datetime | None = None

    @field_validator("retired_at", mode="before")
    @classmethod
    def retired_at_is_text(cls, value: Any) -> Any:
        if value is not None and not isinstance(value, str):
            raise ValueError("retired_at musi być tekstem ISO 8601.")
        return value

    @field_validator("retired_at")
    @classmethod
    def retired_at_has_timezone(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("retired_at musi zawierać strefę czasową.")
        return value.astimezone(UTC)

    @model_validator(mode="after")
    def active_key_is_not_retired(self) -> _TrustedKeyModel:
        if self.status == "active" and self.retired_at is not None:
            raise ValueError("Aktywny klucz nie może mieć daty wycofania.")
        return self


class _TrustStoreModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    format: Literal["business-studio-trust-store"]
    version: Literal[1]
    keys: list[_TrustedKeyModel] = Field(min_length=1, max_length=64)


class TrustStore:
    """Immutable set of trusted public keys, addressed by ``key_id``.

    ``active`` and ``retired`` keys verify licenses (a retired key keeps validating licenses it
    already signed). ``distrusted`` keys never validate anything. The store contains public
    keys only; it carries no secret and cannot be used to issue licenses.
    """

    def __init__(self, keys: Iterable[TrustedKey]) -> None:
        by_id: dict[str, TrustedKey] = {}
        for key in keys:
            if key.key_id in by_id:
                raise TrustStoreError("Identyfikatory kluczy w magazynie muszą być unikalne.")
            if len(key.public_key) != 32:
                raise TrustStoreError("Klucz publiczny Ed25519 musi mieć 32 bajty.")
            if key.status not in _STATUS_RANK:
                raise TrustStoreError("Nieznany status klucza.")
            by_id[key.key_id] = key
        if not by_id:
            raise TrustStoreError("Magazyn zaufanych kluczy jest pusty.")
        self._keys = by_id

    @property
    def keys(self) -> tuple[TrustedKey, ...]:
        return tuple(self._keys[key_id] for key_id in sorted(self._keys))

    def get(self, key_id: str) -> TrustedKey | None:
        return self._keys.get(key_id)

    @classmethod
    def from_document(cls, document: Any) -> TrustStore:
        try:
            model = _TrustStoreModel.model_validate(document)
        except ValidationError as error:
            raise TrustStoreError("Niepoprawny format magazynu zaufanych kluczy.") from error
        keys: list[TrustedKey] = []
        for item in model.keys:
            try:
                raw = base64.b64decode(item.public_key, validate=True)
            except (binascii.Error, ValueError) as error:
                raise TrustStoreError("Klucz publiczny musi być poprawnym Base64.") from error
            keys.append(TrustedKey(item.key_id, raw, item.status, item.retired_at))
        return cls(keys)

    @classmethod
    def load(cls, path: Path, *, expected_sha256: str | None = None) -> TrustStore:
        """Load a store file, refusing files other users could have modified.

        ``expected_sha256`` optionally pins the exact file content, so a changed file is
        rejected even when the attacker can write to it.
        """
        try:
            status = path.stat()
            raw = path.read_bytes()
        except OSError as error:
            raise TrustStoreError("Nie można odczytać magazynu zaufanych kluczy.") from error
        if os.name != "nt" and status.st_mode & 0o022:
            raise TrustStoreError(
                "Magazyn zaufanych kluczy może być modyfikowany przez inne konta (uprawnienia)."
            )
        if expected_sha256 is not None and not hmac.compare_digest(
            hashlib.sha256(raw).hexdigest(), expected_sha256.strip().lower()
        ):
            raise TrustStoreError("Suma SHA-256 magazynu zaufanych kluczy nie zgadza się.")
        try:
            document = json.loads(raw.decode("utf-8"))
        except ValueError as error:
            raise TrustStoreError("Magazyn zaufanych kluczy nie jest poprawnym JSON.") from error
        return cls.from_document(document)

    def to_document(self) -> dict[str, Any]:
        return {
            "format": TRUST_STORE_FORMAT,
            "version": TRUST_STORE_VERSION,
            "keys": [
                {
                    "key_id": key.key_id,
                    "public_key": base64.b64encode(key.public_key).decode("ascii"),
                    "status": key.status,
                    "retired_at": key.retired_at.isoformat() if key.retired_at else None,
                }
                for key in self.keys
            ],
        }

    def serialize(self) -> str:
        return json.dumps(self.to_document(), indent=2, sort_keys=True) + "\n"


def check_trust_store_transition(previous: TrustStore, new: TrustStore) -> None:
    """Allow only controlled rotation steps between two versions of one installation's store.

    Keys may be added. A key already known keeps its identifier and public key and may only
    move forward: active -> retired -> distrusted. Nothing is removed or re-trusted silently.
    """
    for old_key in previous.keys:
        new_key = new.get(old_key.key_id)
        if new_key is None:
            raise TrustStoreError(
                f"Klucz {old_key.key_id!r} nie może zniknąć z magazynu; oznacz go jako distrusted."
            )
        if new_key.public_key != old_key.public_key:
            raise TrustStoreError(
                f"Klucz {old_key.key_id!r} ma inny materiał kryptograficzny niż wcześniej."
            )
        if _STATUS_RANK[new_key.status] < _STATUS_RANK[old_key.status]:
            raise TrustStoreError(
                f"Klucz {old_key.key_id!r} nie może wrócić ze statusu {old_key.status} "
                f"do {new_key.status}."
            )


def load_trust_store_from_env(environ: Mapping[str, str] | None = None) -> TrustStore | None:
    """Read ``BUSINESS_STUDIO_LICENSE_TRUST_STORE`` (+ optional ``_SHA256`` pin)."""
    env = os.environ if environ is None else environ
    path = env.get("BUSINESS_STUDIO_LICENSE_TRUST_STORE")
    if not path:
        return None
    pin = env.get("BUSINESS_STUDIO_LICENSE_TRUST_STORE_SHA256") or None
    return TrustStore.load(Path(path), expected_sha256=pin)


_Identifier = Annotated[str, Field(min_length=1, max_length=128)]
_Module = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_.-]{0,63}$")]


class LicenseClaims(BaseModel):
    """Fields covered by the license signature (format version 2)."""

    model_config = ConfigDict(extra="forbid")

    format_version: Literal[2]
    product: Literal["business-studio"]
    key_id: str = Field(pattern=KEY_ID_PATTERN)
    license_id: _Identifier
    customer_id: _Identifier
    app_id: _Identifier
    installation_id: _Identifier
    issued_at: datetime
    activated_at: datetime
    expires_at: datetime
    scope: Literal["runtime"]
    modules: list[_Module] = Field(max_length=64)

    @field_validator("issued_at", "activated_at", "expires_at", mode="before")
    @classmethod
    def dates_are_text(cls, value: Any) -> Any:
        if not isinstance(value, str):
            raise ValueError("Daty licencji muszą być tekstem ISO 8601.")
        return value

    @field_validator("issued_at", "activated_at", "expires_at")
    @classmethod
    def require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Daty licencji muszą zawierać strefę czasową.")
        return value.astimezone(UTC)

    @field_validator("modules")
    @classmethod
    def modules_are_unique(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError("Moduły licencji nie mogą się powtarzać.")
        return value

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
    key_id: str | None = None
    app_id: str | None = None
    scope: str | None = None
    modules: list[str] | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class LicenseHistoryEntry:
    at: str
    action: Literal["installed", "renewed"]
    license_id: str
    expires_at: str
    document_sha256: str
    key_id: str | None = None


def canonical_payload(payload: dict[str, Any]) -> bytes:
    """Return the one canonical JSON representation signed by the issuer."""
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")


def signing_input(payload: dict[str, Any]) -> bytes:
    """Return the exact bytes that are signed: domain prefix + canonical payload."""
    return SIGNING_DOMAIN + canonical_payload(payload)


class LicenseManager:
    """Verifies an offline signed license and records license replacement history.

    ``trust_store`` holds the issuer's *public* keys only. The private signing key must never
    be present in Business Studio, in a Runtime image, or in a Blueprint.
    """

    def __init__(
        self,
        trust_store: TrustStore,
        installation_id: str,
        license_document: dict[str, Any] | None = None,
        storage_path: Path | None = None,
        clock=None,
        app_id: str | None = None,
    ) -> None:
        if not isinstance(trust_store, TrustStore):
            raise TypeError("LicenseManager wymaga magazynu zaufanych kluczy (TrustStore).")
        self._trust_store = trust_store
        self.installation_id = installation_id
        self.app_id = app_id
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

    def _claims(self, document: dict[str, Any]) -> LicenseClaims:
        failure = "Nie można zweryfikować podpisu lub danych licencji."
        try:
            if not isinstance(document, dict) or set(document) != {"payload", "signature"}:
                raise LicenseVerificationError("Niepoprawny format licencji.")
            payload = document["payload"]
            signature_text = document["signature"]
            if not isinstance(payload, dict) or not isinstance(signature_text, str):
                raise LicenseVerificationError("Niepoprawny format licencji.")
            version = payload.get("format_version")
            if isinstance(version, bool) or version != FORMAT_VERSION:
                raise LicenseVerificationError("Nieobsługiwana wersja formatu licencji.")
            if payload.get("product") != PRODUCT_ID:
                raise LicenseVerificationError("Licencja nie dotyczy produktu Business Studio.")
            key_id = payload.get("key_id")
            trusted = self._trust_store.get(key_id) if isinstance(key_id, str) else None
            if trusted is None:
                raise LicenseVerificationError("Nieznany identyfikator klucza podpisującego.")
            if trusted.status == "distrusted":
                raise LicenseVerificationError("Klucz podpisujący został wycofany z zaufania.")
            signature = base64.b64decode(signature_text, validate=True)
            Ed25519PublicKey.from_public_bytes(trusted.public_key).verify(
                signature, signing_input(payload)
            )
            claims = LicenseClaims.model_validate(payload)
        except LicenseVerificationError:
            raise
        except (
            KeyError,
            TypeError,
            ValueError,
            binascii.Error,
            InvalidSignature,
            ValidationError,
        ) as error:
            raise LicenseVerificationError(failure) from error
        if trusted.status == "retired" and (
            trusted.retired_at is not None and claims.issued_at > trusted.retired_at
        ):
            raise LicenseVerificationError(
                "Licencja wystawiona po wycofaniu klucza podpisującego."
            )
        if claims.installation_id != self.installation_id:
            raise LicenseVerificationError("Licencja jest przypisana do innej instalacji.")
        if self.app_id is not None and claims.app_id != self.app_id:
            raise LicenseVerificationError("Licencja jest przypisana do innej aplikacji.")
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
            "key_id": claims.key_id,
            "app_id": claims.app_id,
            "scope": claims.scope,
            "modules": list(claims.modules),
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
                key_id=claims.key_id,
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
