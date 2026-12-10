"""Klucz testowy i licencje dla BUSINESS_STUDIO_DEPLOY_SIMULATION (wyłącznie testy E2E).

Uruchamiaj z katalogu repozytorium z backendem na ścieżce importu::

    PYTHONPATH=backend python -m tools.deploy_simulation init <katalog>
    PYTHONPATH=backend python -m tools.deploy_simulation license <katalog> \\
        --app-id <app_id> --installation-id <installation_id>

``init`` tworzy w nowym katalogu świeży klucz Ed25519 (``signing-key.pem``, 0600) i
magazyn zaufania ``trust-store.json`` do ustawienia jako
``BUSINESS_STUDIO_LICENSE_TRUST_STORE`` testowego Studio. ``license`` wypisuje podpisaną
licencję JSON. Klucz jest generowany na jedno uruchomienie testów i nie jest zaufany przez
żadną prawdziwą instalację; do licencji klientów służy ``tools.license_issuer``.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from runtime.licensing import (
    FORMAT_VERSION,
    PRODUCT_ID,
    SCOPE_RUNTIME,
    TrustedKey,
    TrustStore,
    signing_input,
)

KEY_ID = "bs-e2e-simulation"
KEY_FILE = "signing-key.pem"
TRUST_FILE = "trust-store.json"


def init(directory: Path) -> dict[str, str]:
    directory.mkdir(parents=True, exist_ok=False, mode=0o700)
    private_key = Ed25519PrivateKey.generate()
    pem = private_key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    key_path = directory / KEY_FILE
    descriptor = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as stream:
        stream.write(pem)
    trust = TrustStore([TrustedKey(KEY_ID, private_key.public_key().public_bytes_raw(), "active")])
    trust_path = directory / TRUST_FILE
    descriptor = os.open(trust_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
        stream.write(trust.serialize())
    return {"trust_store": str(trust_path), "key_id": KEY_ID}


def issue(directory: Path, app_id: str, installation_id: str, days: int = 30) -> dict:
    loaded = serialization.load_pem_private_key((directory / KEY_FILE).read_bytes(), None)
    if not isinstance(loaded, Ed25519PrivateKey):
        raise ValueError("Klucz symulacji musi być kluczem Ed25519.")
    now = datetime.now(UTC)
    payload = {
        "format_version": FORMAT_VERSION,
        "product": PRODUCT_ID,
        "key_id": KEY_ID,
        "license_id": f"e2e-{app_id}",
        "customer_id": "e2e-simulation",
        "app_id": app_id,
        "installation_id": installation_id,
        "issued_at": (now - timedelta(minutes=5)).isoformat(),
        "activated_at": (now - timedelta(minutes=5)).isoformat(),
        "expires_at": (now + timedelta(days=days)).isoformat(),
        "scope": SCOPE_RUNTIME,
        "modules": [],
    }
    signature = loaded.sign(signing_input(payload))
    return {"payload": payload, "signature": base64.b64encode(signature).decode("ascii")}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tools.deploy_simulation")
    commands = parser.add_subparsers(dest="command", required=True)
    init_parser = commands.add_parser("init", help="utwórz klucz testowy i magazyn zaufania")
    init_parser.add_argument("directory")
    license_parser = commands.add_parser("license", help="wypisz podpisaną licencję testową")
    license_parser.add_argument("directory")
    license_parser.add_argument("--app-id", required=True)
    license_parser.add_argument("--installation-id", required=True)
    license_parser.add_argument("--days", type=int, default=30)
    args = parser.parse_args(argv)
    try:
        if args.command == "init":
            result = init(Path(args.directory))
        else:
            result = issue(Path(args.directory), args.app_id, args.installation_id, args.days)
    except (OSError, ValueError) as error:
        print(f"Błąd: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0
