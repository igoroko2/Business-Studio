"""Wiersz poleceń kopii ``BUSINESS_STUDIO_DATA_ROOT``.

Uruchamiaj z katalogu repozytorium na serwerze Studio::

    python -m tools.data_root_backup create --output /srv/kopie --recipient age1...
    python -m tools.data_root_backup verify /srv/kopie/data-root-....tar.gz.age \\
        --identity /bezpieczne/miejsce/data-root.agekey
    python -m tools.data_root_backup restore /srv/kopie/data-root-....tar.gz.age \\
        --identity /bezpieczne/miejsce/data-root.agekey --target /srv/nowy-data-root
    python -m tools.data_root_backup check-key \\
        --identity /bezpieczne/miejsce/data-root.agekey --recipient age1...

Do szyfrowania wystarcza klucz publiczny age; klucz prywatny jest potrzebny tylko do
weryfikacji i odtworzenia i powinien być przechowywany poza serwerem.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from tools.data_root_backup.archive import (
    MAX_OWNER_ID,
    BackupError,
    check_key,
    create_backup,
    default_data_root,
    restore_backup,
    verify_backup,
)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m tools.data_root_backup",
        description="Szyfrowana kopia katalogu BUSINESS_STUDIO_DATA_ROOT.",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    create = commands.add_parser("create", help="utwórz zaszyfrowaną kopię")
    create.add_argument(
        "--data-root",
        help="katalog danych (domyślnie BUSINESS_STUDIO_DATA_ROOT albo ~/.business-studio)",
    )
    create.add_argument("--output", required=True, help="katalog na kopie (poza katalogiem danych)")
    create.add_argument("--recipient", required=True, help="klucz publiczny age (age1...)")
    create.add_argument(
        "--include-db-backups",
        action="store_true",
        help="dołącz apps/*/backups (zaszyfrowane kopie PostgreSQL); domyślnie pomijane",
    )

    key = commands.add_parser(
        "check-key",
        help="sprawdź, czy odzyskany klucz prywatny pasuje do odbiorcy kopii",
    )
    key.add_argument("--identity", required=True, help="plik prywatnego klucza age")
    key.add_argument("--recipient", help="oczekiwany klucz publiczny age (age1...)")

    for name, text in (("verify", "sprawdź kopię"), ("restore", "odtwórz kopię")):
        command = commands.add_parser(name, help=text)
        command.add_argument("archive", help="plik data-root-*.tar.gz.age")
        command.add_argument("--identity", required=True, help="plik prywatnego klucza age")
        if name == "restore":
            command.add_argument("--target", required=True, help="nowy lub pusty katalog docelowy")
            command.add_argument(
                "--allow-owner",
                action="append",
                type=_parse_owner,
                metavar="UID:GID",
                help=(
                    "jawnie dozwolony właściciel odtwarzanych plików i katalogów; "
                    "można podać wielokrotnie, domyślnie bieżący UID:GID"
                ),
            )
    return parser


def _parse_owner(value: str) -> tuple[int, int]:
    try:
        uid_text, gid_text = value.split(":", maxsplit=1)
        uid, gid = int(uid_text, 10), int(gid_text, 10)
    except (ValueError, TypeError) as error:
        raise argparse.ArgumentTypeError("właściciel musi mieć postać UID:GID") from error
    if not (0 <= uid <= MAX_OWNER_ID and 0 <= gid <= MAX_OWNER_ID):
        raise argparse.ArgumentTypeError("UID i GID muszą mieścić się w zakresie 0..2147483647")
    return uid, gid


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "create":
            root = Path(args.data_root) if args.data_root else default_data_root()
            result = create_backup(
                root,
                Path(args.output),
                args.recipient,
                include_db_backups=args.include_db_backups,
            )
        elif args.command == "check-key":
            result = check_key(Path(args.identity), args.recipient)
        elif args.command == "verify":
            result = verify_backup(Path(args.archive), Path(args.identity))
        else:
            result = restore_backup(
                Path(args.archive),
                Path(args.identity),
                Path(args.target),
                allowed_owners=set(args.allow_owner) if args.allow_owner else None,
            )
    except BackupError as error:
        print(f"Błąd: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0
