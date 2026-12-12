"""Approved recipients for e-mailed report snapshots (#242, Igor's decision of 2026-12-11).

The deployment administrator keeps the list in a private host file next to the
Runtime configuration, never in the Blueprint. A schedule owner may only pick
groups from it that name the owner's role; READ access to a report alone never
allows sending. A missing file means delivery is off, and an invalid file stops
the Runtime from starting (fail closed). Error messages never echo addresses.
"""

from __future__ import annotations

import json
import os
import re
import stat
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.blueprint import IDENTIFIER, Blueprint

REPORT_RECIPIENTS_FORMAT_VERSION = 1
MAX_RECIPIENT_GROUPS = 32
MAX_GROUP_ADDRESSES = 50
MAX_GROUP_ROLES = 64
MAX_SCHEDULE_RECIPIENT_GROUPS = 5
MAX_RECIPIENTS_FILE_BYTES = 65_536
MAX_ADDRESS_CHARS = 254

_IDENTIFIER = re.compile(IDENTIFIER)
# Deliberately narrow: ASCII addr-spec without quoting, comments or whitespace, so a
# value can never inject an SMTP command or a header.
_ADDRESS = re.compile(
    r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@"
    r"(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}$"
)


class RecipientNotAllowed(ValueError):
    """A schedule names a group that is missing or not granted to the owner's role."""


@dataclass(frozen=True)
class RecipientGroup:
    id: str
    label: str
    addresses: tuple[str, ...]
    roles: frozenset[str]


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Powtórzony klucz JSON.")
        result[key] = value
    return result


def _reject_constant(_value: str) -> None:
    raise ValueError("Niedozwolona stała JSON.")


def _address(value: object) -> str:
    if (
        not isinstance(value, str)
        or len(value) > MAX_ADDRESS_CHARS
        or not _ADDRESS.fullmatch(value)
        or ".." in value
        or value.split("@", 1)[0].startswith(".")
        or value.split("@", 1)[0].endswith(".")
    ):
        raise ValueError("Niepoprawny adres odbiorcy.")
    return value.lower()


class ReportRecipientAllowlist:
    """Validated, immutable groups of approved snapshot recipients."""

    def __init__(self, groups: Iterable[RecipientGroup]) -> None:
        self._groups = {group.id: group for group in groups}

    @classmethod
    def from_document(cls, document: object, blueprint: Blueprint) -> ReportRecipientAllowlist:
        if not isinstance(document, dict) or set(document) != {"version", "groups"}:
            raise ValueError("Niepoprawny dokument odbiorców raportów.")
        version = document["version"]
        if type(version) is not int or version != REPORT_RECIPIENTS_FORMAT_VERSION:
            raise ValueError("Nieobsługiwana wersja listy odbiorców raportów.")
        entries = document["groups"]
        if not isinstance(entries, list) or len(entries) > MAX_RECIPIENT_GROUPS:
            raise ValueError("Niepoprawna lista grup odbiorców.")
        role_names = {role.name for role in blueprint.roles}
        groups: list[RecipientGroup] = []
        seen: set[str] = set()
        for entry in entries:
            if not isinstance(entry, dict) or set(entry) != {"id", "label", "addresses", "roles"}:
                raise ValueError("Niepoprawna grupa odbiorców.")
            group_id, label = entry["id"], entry["label"]
            addresses, roles = entry["addresses"], entry["roles"]
            if not isinstance(group_id, str) or not _IDENTIFIER.fullmatch(group_id):
                raise ValueError("Niepoprawny identyfikator grupy odbiorców.")
            if group_id in seen:
                raise ValueError("Powtórzony identyfikator grupy odbiorców.")
            seen.add(group_id)
            if not isinstance(label, str) or not label.strip() or len(label) > 120:
                raise ValueError("Niepoprawna nazwa grupy odbiorców.")
            if (
                not isinstance(addresses, list)
                or not addresses
                or len(addresses) > MAX_GROUP_ADDRESSES
            ):
                raise ValueError("Grupa odbiorców musi mieć od 1 do 50 adresów.")
            normalized = [_address(item) for item in addresses]
            if len(set(normalized)) != len(normalized):
                raise ValueError("Grupa odbiorców zawiera powtórzony adres.")
            if not isinstance(roles, list) or not roles or len(roles) > MAX_GROUP_ROLES:
                raise ValueError("Grupa odbiorców musi wskazywać role, które mogą jej użyć.")
            if any(not isinstance(role, str) or role not in role_names for role in roles):
                raise ValueError("Grupa odbiorców wskazuje rolę spoza Blueprintu.")
            groups.append(
                RecipientGroup(
                    id=group_id,
                    label=label.strip(),
                    addresses=tuple(normalized),
                    roles=frozenset(roles),
                )
            )
        return cls(groups)

    def groups_for_role(self, role: str) -> list[RecipientGroup]:
        return [group for group in self._groups.values() if role in group.roles]

    def resolve(self, group_ids: Iterable[str], role: str) -> list[tuple[str, str]]:
        """(group id, address) pairs for the role; unknown or foreign groups are refused.

        An address present in several groups is delivered once, under its first group.
        """
        pairs: list[tuple[str, str]] = []
        seen: set[str] = set()
        for group_id in group_ids:
            group = self._groups.get(group_id)
            if group is None or role not in group.roles:
                raise RecipientNotAllowed(
                    "Wybrana grupa odbiorców nie istnieje albo nie jest dostępna dla tej roli."
                )
            for address in group.addresses:
                if address not in seen:
                    seen.add(address)
                    pairs.append((group_id, address))
        return pairs

    def allows(self, group_id: str, address: str, role: str) -> bool:
        group = self._groups.get(group_id)
        return group is not None and role in group.roles and address in group.addresses


def validate_schedule_recipient_groups(value: object) -> list[str]:
    """Shape check of a schedule's requested group ids (membership is checked later)."""
    if not isinstance(value, list) or len(value) > MAX_SCHEDULE_RECIPIENT_GROUPS:
        raise ValueError("Harmonogram może wskazywać najwyżej 5 grup odbiorców.")
    if any(not isinstance(item, str) or not _IDENTIFIER.fullmatch(item) for item in value):
        raise ValueError("Niepoprawny identyfikator grupy odbiorców.")
    if len(set(value)) != len(value):
        raise ValueError("Grupy odbiorców nie mogą się powtarzać.")
    return list(value)


def load_report_recipients(
    path: Path | None, blueprint: Blueprint, *, config_root: Path | None = None
) -> ReportRecipientAllowlist | None:
    """Read the optional private file; never log its contents or validation details."""
    if path is None:
        return None
    try:
        if path.is_symlink():
            raise ValueError("Plik nie może być dowiązaniem symbolicznym.")
        resolved = path.resolve()
        if config_root is not None and resolved.parent != config_root.resolve():
            raise ValueError("Plik musi znajdować się w katalogu config Runtime.")
        info = resolved.stat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_RECIPIENTS_FILE_BYTES:
            raise ValueError("Niepoprawny typ lub rozmiar pliku.")
        if os.name != "nt" and (stat.S_IMODE(info.st_mode) != 0o640 or info.st_gid == 0):
            raise ValueError("Plik musi mieć uprawnienia 0640 i prywatną grupę.")
        parsed = json.loads(
            resolved.read_bytes(),
            object_pairs_hook=_unique_object,
            parse_constant=_reject_constant,
        )
        return ReportRecipientAllowlist.from_document(parsed, blueprint)
    except Exception as error:
        raise RuntimeError(
            "Nie można bezpiecznie odczytać listy odbiorców raportów."
        ) from error
