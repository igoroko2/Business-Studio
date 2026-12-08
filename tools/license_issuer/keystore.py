"""Encrypted key storage for the Business Studio license issuer.

This code runs only on the issuer's own machine. It is never imported by Studio or Runtime and
is not copied into any Docker image. Private keys are stored encrypted with a password the
issuer chooses interactively (scrypt + AES-256-GCM); the password is never read from
arguments, environment variables, files, or logs.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import re
import secrets
import subprocess
import unicodedata
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import ValidationError

from runtime.licensing import (
    FORMAT_VERSION,
    PRODUCT_ID,
    SCOPE_RUNTIME,
    LicenseClaims,
    LicenseManager,
    LicenseVerificationError,
    TrustedKey,
    TrustStore,
    signing_input,
)

PRIVATE_KEY_FORMAT = "business-studio-private-key"
BACKUP_FORMAT = "business-studio-key-backup"
REGISTRY_FORMAT = "business-studio-key-registry"
REGISTRY_FILE = "registry.json"
KEY_ID_PATTERN = r"^[a-z0-9][a-z0-9._-]{2,63}$"
STATUSES = ("active", "retired", "distrusted")

SCRYPT_N = 2**16  # 64 MiB of memory per derivation; costly for password guessing
SCRYPT_R = 8
SCRYPT_P = 1
_SCRYPT_MAXMEM = 256 * 1024 * 1024
_ALLOWED_N = {2**14, 2**15, 2**16, 2**17}
MIN_PASSWORD_LENGTH = 12


class KeystoreError(Exception):
    """A user-correctable problem; the message is safe to show (never contains secrets)."""


# --------------------------------------------------------------------------- locations


def repository_root() -> Path:
    return Path(__file__).resolve().parents[2]


def default_keys_dir() -> Path:
    name = "BusinessStudioKeys" if os.name == "nt" else ".business-studio-keys"
    return Path.home() / name


def ensure_outside_repository(path: Path) -> Path:
    """Refuse locations inside any git repository, so keys can never be committed by accident."""
    resolved = path.expanduser().resolve()
    root = repository_root()
    if resolved == root or root in resolved.parents:
        raise KeystoreError("Klucze nie mogą leżeć w katalogu repozytorium Business Studio.")
    for candidate in (resolved, *resolved.parents):
        if (candidate / ".git").exists():
            raise KeystoreError(
                "Klucze nie mogą leżeć w repozytorium Git. Wskaż katalog poza repozytoriami."
            )
    return resolved


# --------------------------------------------------------------------------- permissions

_BROAD_PRINCIPALS = ("everyone", "builtin\\users", "authenticated users", "\\users:")


def _restrict_windows(path: Path, *, directory: bool) -> None:
    user = os.environ.get("USERNAME")
    if not user:
        raise KeystoreError("Nie można ustalić konta Windows do ustawienia uprawnień.")
    domain = os.environ.get("USERDOMAIN")
    principal = f"{domain}\\{user}" if domain else user
    grant = f"{principal}:(OI)(CI)F" if directory else f"{principal}:F"
    try:
        subprocess.run(
            ["icacls", str(path), "/inheritance:r", "/grant:r", grant],
            check=True,
            capture_output=True,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise KeystoreError(f"Nie udało się ograniczyć uprawnień do {path.name}.") from error


def restrict_permissions(path: Path, *, directory: bool) -> None:
    """Make the path accessible to the current user only."""
    if os.name == "nt":
        _restrict_windows(path, directory=directory)
    else:
        path.chmod(0o700 if directory else 0o600)


def assert_private_permissions(path: Path) -> None:
    """Fail if other accounts could read the path."""
    if os.name == "nt":
        try:
            listing = subprocess.run(
                ["icacls", str(path)], check=True, capture_output=True, text=True, timeout=30
            ).stdout.lower()
        except (OSError, subprocess.SubprocessError) as error:
            raise KeystoreError(f"Nie można sprawdzić uprawnień do {path.name}.") from error
        if any(marker in listing for marker in _BROAD_PRINCIPALS):
            raise KeystoreError(f"Plik {path.name} jest dostępny dla innych kont Windows.")
    elif path.stat().st_mode & 0o077:
        raise KeystoreError(f"Plik {path.name} ma zbyt szerokie uprawnienia (wymagane 0600).")


# --------------------------------------------------------------------------- atomic writes


def write_new_file(path: Path, data: bytes, *, private: bool) -> None:
    """Atomically create a file that must not exist yet. Never overwrites."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    descriptor = os.open(temporary, flags, 0o600 if private else 0o644)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.link(temporary, path)  # fails if the target exists: no overwrite, no race
        except FileExistsError as error:
            raise KeystoreError(
                f"Plik {path.name} już istnieje; nic nie zostało nadpisane."
            ) from error
        except OSError:
            # Filesystem without hard links: fall back to check-then-rename.
            if path.exists():
                raise KeystoreError(
                    f"Plik {path.name} już istnieje; nic nie zostało nadpisane."
                ) from None
            os.replace(temporary, path)
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass


def replace_file(path: Path, data: bytes, *, private: bool) -> None:
    """Atomically replace (or create) a file; readers see the old or the new content."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    descriptor = os.open(temporary, flags, 0o600 if private else 0o644)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass


# --------------------------------------------------------------------------- encryption


def validate_password(password: str) -> None:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise KeystoreError(f"Hasło musi mieć co najmniej {MIN_PASSWORD_LENGTH} znaków.")
    if len(set(password)) < 6:
        raise KeystoreError("Hasło jest zbyt proste (zbyt mało różnych znaków).")


def _derive(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    normalized = unicodedata.normalize("NFKC", password).encode("utf-8")
    return hashlib.scrypt(
        normalized, salt=salt, n=n, r=r, p=p, maxmem=_SCRYPT_MAXMEM, dklen=32
    )


def _aad(format_name: str, key_id: str) -> bytes:
    return f"{format_name}\n{key_id}".encode()


def encrypt_secret(
    plaintext: bytes, password: str, *, format_name: str, key_id: str
) -> dict[str, Any]:
    salt = secrets.token_bytes(16)
    nonce = secrets.token_bytes(12)
    key = _derive(password, salt, SCRYPT_N, SCRYPT_R, SCRYPT_P)
    ciphertext = AESGCM(key).encrypt(nonce, plaintext, _aad(format_name, key_id))
    return {
        "format": format_name,
        "version": 1,
        "key_id": key_id,
        "kdf": {
            "name": "scrypt",
            "n": SCRYPT_N,
            "r": SCRYPT_R,
            "p": SCRYPT_P,
            "salt": base64.b64encode(salt).decode("ascii"),
        },
        "cipher": "aes-256-gcm",
        "nonce": base64.b64encode(nonce).decode("ascii"),
        "ciphertext": base64.b64encode(ciphertext).decode("ascii"),
    }


def decrypt_secret(envelope: Any, password: str, *, format_name: str) -> tuple[bytes, str]:
    wrong = "Błędne hasło albo uszkodzony plik."
    try:
        if envelope["format"] != format_name or envelope["version"] != 1:
            raise KeystoreError("Nieobsługiwany format pliku klucza.")
        kdf = envelope["kdf"]
        key_id = envelope["key_id"]
        n, r, p = kdf["n"], kdf["r"], kdf["p"]
        if kdf["name"] != "scrypt" or n not in _ALLOWED_N or r != SCRYPT_R or p != SCRYPT_P:
            raise KeystoreError("Nieobsługiwane parametry szyfrowania pliku klucza.")
        if envelope["cipher"] != "aes-256-gcm" or not isinstance(key_id, str):
            raise KeystoreError("Nieobsługiwany szyfr pliku klucza.")
        salt = base64.b64decode(kdf["salt"], validate=True)
        nonce = base64.b64decode(envelope["nonce"], validate=True)
        ciphertext = base64.b64decode(envelope["ciphertext"], validate=True)
        key = _derive(password, salt, n, r, p)
        return AESGCM(key).decrypt(nonce, ciphertext, _aad(format_name, key_id)), key_id
    except KeystoreError:
        raise
    except InvalidTag as error:
        raise KeystoreError(wrong) from error
    except (KeyError, TypeError, ValueError, binascii.Error) as error:
        raise KeystoreError(wrong) from error


# --------------------------------------------------------------------------- keystore


@dataclass(frozen=True)
class KeyRecord:
    key_id: str
    public_key: str  # base64 of the raw 32-byte public key
    status: str
    created_at: str
    retired_at: str | None = None

    def fingerprint(self) -> str:
        digest = hashlib.sha256(base64.b64decode(self.public_key)).hexdigest()[:32]
        return ":".join(digest[index : index + 4] for index in range(0, 32, 4))


def _check_key_id(key_id: str) -> None:
    if not re.fullmatch(KEY_ID_PATTERN, key_id):
        raise KeystoreError(
            "Identyfikator klucza: 3-64 znaki, małe litery, cyfry, '.', '_' lub '-' "
            "(np. bs-2026-a)."
        )


def _json_bytes(document: Any) -> bytes:
    return (json.dumps(document, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def _utc_now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


class Keystore:
    """A directory with encrypted private keys and a registry of public keys and statuses."""

    def __init__(self, directory: Path, *, create: bool = False) -> None:
        self.directory = ensure_outside_repository(directory)
        if create:
            existed = self.directory.exists()
            self.directory.mkdir(parents=True, exist_ok=True)
            if not existed:
                restrict_permissions(self.directory, directory=True)
        elif not self.directory.is_dir():
            raise KeystoreError(
                "Katalog z kluczami nie istnieje. Najpierw wykonaj polecenie keygen."
            )

    # -- registry

    def _private_path(self, key_id: str) -> Path:
        return self.directory / f"{key_id}.key.json"

    def records(self) -> list[KeyRecord]:
        path = self.directory / REGISTRY_FILE
        if not path.exists():
            return []
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
            if document["format"] != REGISTRY_FORMAT or document["version"] != 1:
                raise KeystoreError("Nieobsługiwany format rejestru kluczy.")
            records = [KeyRecord(**row) for row in document["keys"]]
            for record in records:
                _check_key_id(record.key_id)
                public = base64.b64decode(record.public_key)
                if record.status not in STATUSES or len(public) != 32:
                    raise KeystoreError("Rejestr kluczy jest uszkodzony.")
        except KeystoreError:
            raise
        except (OSError, ValueError, KeyError, TypeError, binascii.Error) as error:
            raise KeystoreError("Nie można odczytać rejestru kluczy (uszkodzony plik).") from error
        return records

    def _save_records(self, records: list[KeyRecord]) -> None:
        document = {
            "format": REGISTRY_FORMAT,
            "version": 1,
            "keys": [asdict(record) for record in sorted(records, key=lambda r: r.key_id)],
        }
        replace_file(self.directory / REGISTRY_FILE, _json_bytes(document), private=True)

    def record(self, key_id: str) -> KeyRecord:
        for record in self.records():
            if record.key_id == key_id:
                return record
        raise KeystoreError(f"Nie ma klucza o identyfikatorze {key_id!r}.")

    def trust_store(self) -> TrustStore:
        keys = [
            TrustedKey(
                key_id=record.key_id,
                public_key=base64.b64decode(record.public_key),
                status=record.status,  # type: ignore[arg-type]
                retired_at=datetime.fromisoformat(record.retired_at)
                if record.retired_at
                else None,
            )
            for record in self.records()
        ]
        if not keys:
            raise KeystoreError("Brak kluczy. Najpierw wykonaj polecenie keygen.")
        return TrustStore(keys)

    # -- private keys

    def _decrypt_private(self, key_id: str, password: str) -> bytes:
        path = self._private_path(key_id)
        if not path.is_file():
            raise KeystoreError(f"Brak pliku klucza prywatnego dla {key_id!r}.")
        assert_private_permissions(path)
        try:
            envelope = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise KeystoreError("Plik klucza prywatnego jest uszkodzony.") from error
        raw, stored_id = decrypt_secret(envelope, password, format_name=PRIVATE_KEY_FORMAT)
        if stored_id != key_id or len(raw) != 32:
            raise KeystoreError("Plik klucza prywatnego jest uszkodzony.")
        return raw

    def load_private(self, key_id: str, password: str) -> Ed25519PrivateKey:
        record = self.record(key_id)
        private = Ed25519PrivateKey.from_private_bytes(self._decrypt_private(key_id, password))
        if private.public_key().public_bytes_raw() != base64.b64decode(record.public_key):
            raise KeystoreError("Klucz prywatny nie pasuje do klucza publicznego w rejestrze.")
        return private

    def _store_private(self, record: KeyRecord, raw_private: bytes, password: str) -> None:
        envelope = encrypt_secret(
            raw_private, password, format_name=PRIVATE_KEY_FORMAT, key_id=record.key_id
        )
        path = self._private_path(record.key_id)
        write_new_file(path, _json_bytes(envelope), private=True)
        try:
            assert_private_permissions(path)
        except KeystoreError:
            path.unlink(missing_ok=True)
            raise

    # -- commands

    def generate(self, key_id: str, password: str, *, now: datetime | None = None) -> KeyRecord:
        _check_key_id(key_id)
        validate_password(password)
        records = self.records()
        if any(item.key_id == key_id for item in records) or self._private_path(key_id).exists():
            raise KeystoreError(
                f"Klucz {key_id!r} już istnieje. Nic nie zostało nadpisane; "
                "wybierz inny identyfikator."
            )
        private = Ed25519PrivateKey.generate()
        record = KeyRecord(
            key_id=key_id,
            public_key=base64.b64encode(private.public_key().public_bytes_raw()).decode("ascii"),
            status="active",
            created_at=(now or _utc_now()).isoformat(),
        )
        self._store_private(record, private.private_bytes_raw(), password)
        self._save_records([*records, record])
        self.load_private(key_id, password)  # round trip: the saved key really decrypts
        return record

    def set_status(
        self, key_id: str, new_status: str, *, now: datetime | None = None
    ) -> KeyRecord:
        if new_status not in ("retired", "distrusted"):
            raise KeystoreError("Status można zmienić tylko na retired lub distrusted.")
        records = self.records()
        current = next((item for item in records if item.key_id == key_id), None)
        if current is None:
            raise KeystoreError(f"Nie ma klucza o identyfikatorze {key_id!r}.")
        if current.status == new_status:
            raise KeystoreError(f"Klucz {key_id!r} ma już status {new_status}.")
        if current.status == "distrusted":
            raise KeystoreError("Klucza distrusted nie można przywrócić.")
        retired_at = current.retired_at or (now or _utc_now()).isoformat()
        updated = KeyRecord(
            current.key_id, current.public_key, new_status, current.created_at, retired_at
        )
        self._save_records([updated if item.key_id == key_id else item for item in records])
        return updated

    def resolve_signing_key(self, key_id: str | None) -> KeyRecord:
        records = self.records()
        if key_id is None:
            active = [item for item in records if item.status == "active"]
            if len(active) != 1:
                raise KeystoreError(
                    "Wskaż klucz opcją --key-id (aktywnych kluczy jest "
                    f"{len(active)}, a potrzebny jest dokładnie jeden)."
                )
            return active[0]
        record = self.record(key_id)
        if record.status != "active":
            raise KeystoreError(
                f"Klucz {key_id!r} ma status {record.status} i nie może wystawiać nowych licencji."
            )
        return record

    def sign(
        self,
        key_id: str | None,
        password: str,
        *,
        customer_id: str,
        app_id: str,
        installation_id: str,
        license_id: str | None = None,
        activated_at: datetime | None = None,
        expires_at: datetime | None = None,
        days: int | None = None,
        modules: tuple[str, ...] = (),
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """Issue one signed v2 license. Only an ``active`` key may sign."""
        record = self.resolve_signing_key(key_id)
        issued_at = now or _utc_now()
        start = activated_at or issued_at
        if (expires_at is None) == (days is None):
            raise KeystoreError("Podaj dokładnie jedno: --days albo --expires-at.")
        if days is not None:
            if days < 1 or days > 3660:
                raise KeystoreError("Liczba dni musi być z zakresu 1-3660.")
            expires_at = start + timedelta(days=days)
        payload = {
            "format_version": FORMAT_VERSION,
            "product": PRODUCT_ID,
            "key_id": record.key_id,
            "license_id": license_id or f"lic-{issued_at:%Y%m%d}-{secrets.token_hex(4)}",
            "customer_id": customer_id,
            "app_id": app_id,
            "installation_id": installation_id,
            "issued_at": issued_at.isoformat(),
            "activated_at": start.isoformat(),
            "expires_at": expires_at.isoformat() if expires_at else None,
            "scope": SCOPE_RUNTIME,
            "modules": sorted(set(modules)),
        }
        try:
            LicenseClaims.model_validate(payload)
        except ValidationError as error:
            first = error.errors()[0]
            where = ".".join(str(part) for part in first["loc"])
            raise KeystoreError(f"Niepoprawne dane licencji ({where}): {first['msg']}") from error
        private = self.load_private(record.key_id, password)
        document = {
            "payload": payload,
            "signature": base64.b64encode(private.sign(signing_input(payload))).decode("ascii"),
        }
        try:  # the issuer verifies its own output with a store containing only this key
            verifier = TrustStore(
                [TrustedKey(record.key_id, base64.b64decode(record.public_key), "active")]
            )
            LicenseManager(verifier, installation_id, app_id=app_id).install(document)
        except LicenseVerificationError as error:
            raise KeystoreError("Wystawiona licencja nie przeszła własnej weryfikacji.") from error
        return document

    def backup(
        self,
        key_id: str,
        key_password: str,
        backup_password: str,
        output: Path | None = None,
        *,
        now: datetime | None = None,
    ) -> Path:
        """Write an encrypted backup (own password) and verify that it can be decrypted."""
        validate_password(backup_password)
        record = self.record(key_id)
        raw = self._decrypt_private(key_id, key_password)
        plaintext = json.dumps(
            {"record": asdict(record), "private_key": base64.b64encode(raw).decode("ascii")}
        ).encode("utf-8")
        envelope = encrypt_secret(
            plaintext, backup_password, format_name=BACKUP_FORMAT, key_id=key_id
        )
        stamp = (now or _utc_now()).strftime("%Y%m%dT%H%M%SZ")
        name = f"{key_id}-{stamp}.bsbackup"
        if output is None:
            destination = self.directory / "backups" / name
        else:
            candidate = output.expanduser()
            destination = candidate / name if candidate.is_dir() else candidate
        ensure_outside_repository(destination.parent)
        write_new_file(destination, _json_bytes(envelope), private=True)
        self.read_backup(destination, backup_password)  # prove the backup restores
        return destination

    @staticmethod
    def read_backup(path: Path, backup_password: str) -> tuple[KeyRecord, bytes]:
        try:
            envelope = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise KeystoreError("Nie można odczytać pliku kopii zapasowej.") from error
        plaintext, key_id = decrypt_secret(envelope, backup_password, format_name=BACKUP_FORMAT)
        try:
            data = json.loads(plaintext.decode("utf-8"))
            record = KeyRecord(**data["record"])
            raw = base64.b64decode(data["private_key"], validate=True)
        except (ValueError, KeyError, TypeError, binascii.Error) as error:
            raise KeystoreError("Kopia zapasowa jest uszkodzona.") from error
        if record.key_id != key_id or len(raw) != 32:
            raise KeystoreError("Kopia zapasowa jest uszkodzona.")
        public = Ed25519PrivateKey.from_private_bytes(raw).public_key().public_bytes_raw()
        if public != base64.b64decode(record.public_key):
            raise KeystoreError("Kopia zapasowa jest uszkodzona (klucz nie pasuje).")
        return record, raw

    def restore(self, backup_file: Path, backup_password: str, key_password: str) -> KeyRecord:
        """Recreate a key from a backup under a (new) key password. Never overwrites a key."""
        validate_password(key_password)
        record, raw = self.read_backup(backup_file, backup_password)
        records = self.records()
        if any(item.key_id == record.key_id for item in records) or self._private_path(
            record.key_id
        ).exists():
            raise KeystoreError(
                f"Klucz {record.key_id!r} już istnieje w tym katalogu. Nic nie zostało nadpisane."
            )
        self._store_private(record, raw, key_password)
        self._save_records([*records, record])
        self.load_private(record.key_id, key_password)
        return record
