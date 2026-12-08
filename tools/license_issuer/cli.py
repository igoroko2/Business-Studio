"""Command line for the Business Studio license issuer.

Run from the repository root of a trusted machine, with the backend on the import path::

    PYTHONPATH=backend python -m tools.license_issuer <command> ...

Secrets are read only from an interactive prompt (``getpass``). They are never accepted as
arguments, environment variables or files, and private keys are never printed.
"""

from __future__ import annotations

import argparse
import getpass
import json
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from runtime.licensing import (
    LicenseManager,
    LicenseVerificationError,
    TrustStore,
    TrustStoreError,
)

from tools.license_issuer.keystore import (
    Keystore,
    KeystoreError,
    default_keys_dir,
    write_new_file,
)


def _prompt(label: str, *, confirm: bool = False) -> str:
    first = getpass.getpass(f"{label}: ")
    if confirm and getpass.getpass(f"{label} (powtórz): ") != first:
        raise KeystoreError("Wpisane wartości nie są identyczne.")
    return first


def _keys_dir(args: argparse.Namespace) -> Path:
    return Path(args.keys_dir) if args.keys_dir else default_keys_dir()


def _parse_moment(text: str) -> datetime:
    try:
        moment = datetime.fromisoformat(text)
    except ValueError as error:
        raise KeystoreError(f"Niepoprawna data {text!r} (format ISO 8601).") from error
    if moment.tzinfo is None:
        raise KeystoreError("Data musi zawierać strefę czasową, np. 2027-01-31T00:00:00+00:00.")
    return moment.astimezone(UTC)


def _emit(data: bytes, output: str | None) -> None:
    if output:
        write_new_file(Path(output), data, private=False)
        print(f"Zapisano: {output}")
    else:
        sys.stdout.write(data.decode("utf-8"))


# --------------------------------------------------------------------------- commands


def cmd_keygen(args: argparse.Namespace) -> int:
    store = Keystore(_keys_dir(args), create=True)
    secret = _prompt("Hasło do klucza prywatnego", confirm=True)
    record = store.generate(args.key_id, secret)
    print(f"Utworzono klucz {record.key_id} (status: {record.status}).")
    print(f"Odcisk klucza publicznego: {record.fingerprint()}")
    print(f"Katalog kluczy: {store.directory}")
    print(f"Zrób teraz kopię zapasową: backup --key-id {record.key_id}")
    return 0


def cmd_export_public(args: argparse.Namespace) -> int:
    store = Keystore(_keys_dir(args))
    document = store.trust_store().serialize().encode("utf-8")
    _emit(document, args.output)
    return 0


def cmd_sign(args: argparse.Namespace) -> int:
    store = Keystore(_keys_dir(args))
    secret = _prompt("Hasło do klucza prywatnego")
    document = store.sign(
        args.key_id,
        secret,
        customer_id=args.customer_id,
        app_id=args.app_id,
        installation_id=args.installation_id,
        license_id=args.license_id,
        expires_at=_parse_moment(args.expires_at) if args.expires_at else None,
        days=args.days,
        modules=tuple(args.module or ()),
    )
    text = json.dumps(document, indent=2, ensure_ascii=False) + "\n"
    _emit(text.encode("utf-8"), args.output)
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    try:
        document = json.loads(Path(args.license).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise KeystoreError("Nie można odczytać pliku licencji.") from error
    if args.trust_store:
        try:
            trust = TrustStore.load(Path(args.trust_store))
        except TrustStoreError as error:
            raise KeystoreError(str(error)) from error
    else:
        trust = Keystore(_keys_dir(args)).trust_store()
    manager = LicenseManager(trust, args.installation_id, app_id=args.app_id)
    try:
        status = manager.install(document)
    except LicenseVerificationError as error:
        print(f"Licencja NIEPOPRAWNA: {error}")
        return 1
    print("Licencja poprawna.")
    print(json.dumps(status.to_dict(), indent=2, ensure_ascii=False, default=str))
    return 0


def cmd_backup(args: argparse.Namespace) -> int:
    store = Keystore(_keys_dir(args))
    key_secret = _prompt("Hasło do klucza prywatnego")
    backup_secret = _prompt("Hasło kopii zapasowej (inne niż do klucza)", confirm=True)
    if backup_secret == key_secret:
        raise KeystoreError("Hasło kopii zapasowej musi się różnić od hasła klucza.")
    output = Path(args.output) if args.output else None
    destination = store.backup(args.key_id, key_secret, backup_secret, output)
    print(f"Kopia zapasowa zapisana i sprawdzona: {destination}")
    print("Przechowuj ją osobno od komputera wystawcy (np. na zaszyfrowanym nośniku offline).")
    return 0


def cmd_restore(args: argparse.Namespace) -> int:
    store = Keystore(_keys_dir(args), create=True)
    backup_secret = _prompt("Hasło kopii zapasowej")
    key_secret = _prompt("Nowe hasło do klucza prywatnego", confirm=True)
    record = store.restore(Path(args.backup_file), backup_secret, key_secret)
    print(f"Odtworzono klucz {record.key_id} (status: {record.status}).")
    print(f"Odcisk klucza publicznego: {record.fingerprint()}")
    return 0


def cmd_set_status(args: argparse.Namespace) -> int:
    store = Keystore(_keys_dir(args))
    if args.status == "distrusted" and not args.confirm_distrust:
        raise KeystoreError(
            "distrusted odrzuca wszystkie licencje tego klucza i jest nieodwracalny. "
            "Dodaj --confirm-distrust, jeśli to świadoma decyzja."
        )
    record = store.set_status(args.key_id, args.status)
    print(f"Klucz {record.key_id} ma teraz status {record.status}.")
    print("Wyeksportuj i wdróż nowy magazyn zaufanych kluczy (export-public).")
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    for record in Keystore(_keys_dir(args)).records():
        print(f"{record.key_id}\t{record.status}\t{record.fingerprint()}\t{record.created_at}")
    return 0


# --------------------------------------------------------------------------- parser


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="license_issuer", description="Wystawianie licencji Business Studio (offline)."
    )
    parser.add_argument("--keys-dir", help="Katalog kluczy (poza repozytorium Git).")
    commands = parser.add_subparsers(dest="command", required=True)

    keygen = commands.add_parser("keygen", help="Wygeneruj nową parę kluczy.")
    keygen.add_argument("--key-id", required=True)
    keygen.set_defaults(handler=cmd_keygen)

    export = commands.add_parser("export-public", help="Wyeksportuj magazyn kluczy publicznych.")
    export.add_argument("--output", help="Plik wyjściowy (nie nadpisuje istniejących).")
    export.set_defaults(handler=cmd_export_public)

    sign = commands.add_parser("sign", help="Wystaw licencję.")
    sign.add_argument("--key-id", help="Domyślnie jedyny aktywny klucz.")
    sign.add_argument("--customer-id", required=True)
    sign.add_argument("--app-id", required=True)
    sign.add_argument("--installation-id", required=True)
    sign.add_argument("--license-id")
    sign.add_argument("--days", type=int)
    sign.add_argument("--expires-at", help="ISO 8601 ze strefą czasową.")
    sign.add_argument("--module", action="append", help="Powtarzalne.")
    sign.add_argument("--output", help="Plik licencji (nie nadpisuje istniejących).")
    sign.set_defaults(handler=cmd_sign)

    verify = commands.add_parser("verify", help="Sprawdź licencję.")
    verify.add_argument("--license", required=True)
    verify.add_argument("--installation-id", required=True)
    verify.add_argument("--app-id")
    verify.add_argument("--trust-store", help="Domyślnie klucze z katalogu wystawcy.")
    verify.set_defaults(handler=cmd_verify)

    backup = commands.add_parser("backup", help="Zaszyfrowana kopia zapasowa klucza.")
    backup.add_argument("--key-id", required=True)
    backup.add_argument("--output", help="Katalog lub plik docelowy.")
    backup.set_defaults(handler=cmd_backup)

    restore = commands.add_parser("restore", help="Odtwórz klucz z kopii zapasowej.")
    restore.add_argument("--backup-file", required=True)
    restore.set_defaults(handler=cmd_restore)

    status = commands.add_parser("set-status", help="Rotacja: retired albo distrusted.")
    status.add_argument("--key-id", required=True)
    status.add_argument("--status", required=True, choices=("retired", "distrusted"))
    status.add_argument("--confirm-distrust", action="store_true")
    status.set_defaults(handler=cmd_set_status)

    listing = commands.add_parser("list", help="Pokaż klucze i ich statusy.")
    listing.set_defaults(handler=cmd_list)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.handler(args)
    except KeystoreError as error:
        print(f"Błąd: {error}", file=sys.stderr)
        return 2
    except (KeyboardInterrupt, EOFError):
        print("Przerwano.", file=sys.stderr)
        return 130
