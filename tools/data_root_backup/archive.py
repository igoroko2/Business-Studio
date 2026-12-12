"""Szyfrowana kopia katalogu ``BUSINESS_STUDIO_DATA_ROOT``.

Katalog danych Studio zawiera stan sterujący, którego nie obejmuje kopia PostgreSQL:
rejestr wydań i audyt (``deployment-registry.sqlite3``), projekty, połączenia
integracji, stan licencji, snapshoty sekretów Runtime i sekrety webhooków.

Zasady:

- archiwum tar.gz jest budowane strumieniowo prosto na wejście ``age``; jawna kopia
  sekretów nigdy nie jest zapisywana na dysk;
- pliki SQLite są kopiowane przez API kopii SQLite (spójny stan także w trybie WAL),
  pliki ``-wal``/``-shm``/``-journal`` są pomijane;
- inwentarz i metadane źródeł są sprawdzane przed i po snapshotach; wykryta zmiana
  podczas backupu przerywa operację i nie publikuje archiwum;
- domyślnie pomijane są ``apps/*/backups/`` (osobno szyfrowane kopie PostgreSQL);
- wewnątrz archiwum leży ``MANIFEST.json`` z SHA-256 każdego pliku, a obok archiwum
  jawny manifest zawiera tylko SHA-256 i rozmiar całego zaszyfrowanego pliku;
- odtworzenie zapisuje wyłącznie do nowego lub pustego katalogu, odrzuca ścieżki
  absolutne, ``..``, dowiązania i pliki specjalne oraz sprawdza każdą sumę;
- odtworzenie najpierw zapisuje pliki do katalogu tymczasowego obok celu i dopiero
  kompletny, zsynchronizowany z dyskiem katalog przenosi pod docelową nazwę; przerwane
  odtworzenie nie zostawia połowicznego katalogu danych;
- jawny manifest zapisuje publiczny klucz odbiorcy ``age``, a ``verify``/``restore``
  od razu wskazują, jeśli podany klucz prywatny do niego nie pasuje;
- kopia jest odrzucana, jeśli jedyny klucz prywatny do jej odszyfrowania leży w
  kopiowanym katalogu danych (kopia nie dałaby się odzyskać po utracie serwera).
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import sqlite3
import stat
import subprocess
import tarfile
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import IO, Any

FORMAT = "business-studio-data-root-backup"
FORMAT_VERSION = 2
MAX_OWNER_ID = 2**31 - 1
MANIFEST_MEMBER = "MANIFEST.json"
SQLITE_SUFFIXES = (".sqlite3", ".sqlite", ".db")
SKIPPED_SUFFIXES = ("-wal", "-shm", "-journal")
COMMAND_TIMEOUT = 600


class BackupError(Exception):
    """Błąd, który można pokazać operatorowi (nie zawiera sekretów)."""


@dataclass(frozen=True)
class Member:
    path: str
    mode: int | None
    uid: int | None
    gid: int | None
    sha256: str
    size: int
    sqlite: bool


def default_data_root() -> Path:
    configured = os.environ.get("BUSINESS_STUDIO_DATA_ROOT")
    return Path(configured) if configured else Path.home() / ".business-studio"


def _changed_source() -> BackupError:
    return BackupError(
        "Katalog danych zmienił się podczas tworzenia kopii; przerwano ją bez publikacji. "
        "Ponów po zakończeniu zapisów albo zatrzymaj Studio na czas kopii."
    )


def _signature_from_stat(value: os.stat_result) -> tuple[int | None, ...]:
    return (
        value.st_dev,
        value.st_ino,
        value.st_mode,
        value.st_size,
        value.st_mtime_ns,
        value.st_ctime_ns,
        value.st_uid if os.name != "nt" else None,
        value.st_gid if os.name != "nt" else None,
    )


def _matches_open_file(value: os.stat_result, expected: tuple[int | None, ...]) -> bool:
    actual = _signature_from_stat(value)
    # Windows exposes different ctime semantics for path stats and open handles.
    # Path lstat-to-lstat comparisons still track it; handle checks use the stable
    # identity, mode, size, and mtime fields shared by both APIs.
    return actual[:5] == expected[:5] if os.name == "nt" else actual == expected


def _source_signature(path: Path, *, missing_ok: bool = False) -> tuple[int | None, ...] | None:
    try:
        value = path.lstat()
    except FileNotFoundError:
        if missing_ok:
            return None
        raise _changed_source() from None
    except OSError as error:
        raise BackupError("Nie można sprawdzić pliku w katalogu danych.") from error
    if not stat.S_ISREG(value.st_mode):
        raise BackupError("Katalog danych zmienił się lub zawiera plik specjalny; przerwano kopię.")
    if value.st_mode & (stat.S_ISUID | stat.S_ISGID | stat.S_ISVTX):
        raise BackupError("Katalog danych zawiera plik ze specjalnymi bitami uprawnień.")
    return _signature_from_stat(value)


def _source_directory_signature(path: Path) -> tuple[int | None, ...]:
    try:
        value = path.lstat()
    except OSError as error:
        raise BackupError("Nie można sprawdzić katalogu w katalogu danych.") from error
    if not stat.S_ISDIR(value.st_mode):
        raise BackupError("Katalog danych zmienił się lub zawiera dowiązanie symboliczne.")
    if value.st_mode & (stat.S_ISUID | stat.S_ISGID | stat.S_ISVTX):
        raise BackupError("Katalog danych zawiera katalog ze specjalnymi bitami uprawnień.")
    signature = list(_signature_from_stat(value))
    # File inventory detects additions/removals. Directory metadata checks only
    # identity, mode, and ownership so SQLite's transient sidecars do not cause
    # false snapshot failures by changing parent-directory timestamps.
    signature[3:6] = [0, 0, 0]
    return tuple(signature)


def _source_directories(root: Path, *, include_db_backups: bool) -> list[tuple[str, Path]]:
    directories = [("", root)]
    for current, dirnames, _filenames in os.walk(root, followlinks=False):
        base = Path(current)
        relative_base = base.relative_to(root)
        kept: list[str] = []
        for name in sorted(dirnames):
            path = base / name
            if path.is_symlink():
                raise BackupError("Katalog danych zawiera dowiązanie symboliczne.")
            relative = (relative_base / name).as_posix()
            parts = PurePosixPath(relative).parts
            if (
                not include_db_backups
                and len(parts) == 3
                and parts[0] == "apps"
                and parts[2] == "backups"
            ):
                continue
            directories.append((relative, path))
            kept.append(name)
        dirnames[:] = kept
    return directories


def _source_inventory(
    root: Path, *, include_db_backups: bool
) -> tuple[list[tuple[str, Path]], dict[tuple[str, str], tuple[int | None, ...] | None]]:
    files = list(iter_files(root, include_db_backups=include_db_backups))
    signatures: dict[tuple[str, str], tuple[int | None, ...] | None] = {}
    for relative, path in _source_directories(root, include_db_backups=include_db_backups):
        signatures[(relative, "directory")] = _source_directory_signature(path)
    for relative, path in files:
        signatures[(relative, "file")] = _source_signature(path)
        if path.suffix.lower() in SQLITE_SUFFIXES:
            for suffix in SKIPPED_SUFFIXES:
                sidecar = Path(f"{path}{suffix}")
                signatures[(relative, suffix)] = _source_signature(sidecar, missing_ok=True)
    return files, signatures


def _stable_signatures(
    signatures: dict[tuple[str, str], tuple[int | None, ...] | None],
) -> dict[tuple[str, str], tuple[int | None, ...] | None]:
    # SQLite's -shm file is a transient shared-memory index. Opening a read-only
    # connection may update it without changing database state. When a WAL-mode
    # database has no active writer, SQLite may also create a zero-byte -wal on open;
    # it contains no frames and is equivalent to an absent WAL.
    stable = {}
    for key, value in signatures.items():
        if key[1] == "-shm":
            continue
        if key[1] == "-wal" and value is not None and value[3] == 0:
            value = None
        stable[key] = value
    return stable


def _assert_source_unchanged(
    root: Path,
    expected: dict[tuple[str, str], tuple[int | None, ...] | None],
    *,
    include_db_backups: bool,
) -> None:
    _files, current = _source_inventory(root, include_db_backups=include_db_backups)
    if _stable_signatures(current) != _stable_signatures(expected):
        raise _changed_source()


def _read_source(path: Path, expected: tuple[int | None, ...], *, size: int = -1) -> bytes:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    try:
        descriptor = os.open(path, flags)
    except OSError as error:
        raise _changed_source() from error
    try:
        if not _matches_open_file(os.fstat(descriptor), expected):
            raise _changed_source()
        chunks: list[bytes] = []
        remaining = size
        while remaining != 0:
            chunk_size = 1024 * 1024 if remaining < 0 else min(1024 * 1024, remaining)
            chunk = os.read(descriptor, chunk_size)
            if not chunk:
                break
            chunks.append(chunk)
            if remaining > 0:
                remaining -= len(chunk)
        if remaining > 0 or not _matches_open_file(os.fstat(descriptor), expected):
            raise _changed_source()
        if _source_signature(path) != expected:
            raise _changed_source()
        return b"".join(chunks)
    except OSError as error:
        raise _changed_source() from error
    finally:
        os.close(descriptor)


class _HashingReader:
    def __init__(self, stream: IO[bytes]) -> None:
        self.stream = stream
        self.digest = hashlib.sha256()
        self.bytes_read = 0

    def read(self, size: int = -1) -> bytes:
        data = self.stream.read(size)
        self.digest.update(data)
        self.bytes_read += len(data)
        return data


def _add_source_file(
    archive: tarfile.TarFile,
    name: str,
    path: Path,
    expected: tuple[int | None, ...],
) -> str:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    try:
        descriptor = os.open(path, flags)
        with os.fdopen(descriptor, "rb") as stream:
            if not _matches_open_file(os.fstat(stream.fileno()), expected):
                raise _changed_source()
            info = tarfile.TarInfo(name)
            info.size = expected[3]
            info.mode = expected[2] & 0o777 if os.name != "nt" else 0o600
            info.mtime = 0
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            reader = _HashingReader(stream)
            archive.addfile(info, reader)
            if reader.bytes_read != expected[3]:
                raise _changed_source()
            if (
                not _matches_open_file(os.fstat(stream.fileno()), expected)
                or _source_signature(path) != expected
            ):
                raise _changed_source()
            return reader.digest.hexdigest()
    except OSError as error:
        raise _changed_source() from error


def _is_sqlite(path: Path, expected: tuple[int | None, ...]) -> bool:
    if path.suffix.lower() not in SQLITE_SUFFIXES:
        return False
    return _read_source(path, expected, size=min(16, expected[3])) == b"SQLite format 3\x00"


def _sqlite_snapshot(path: Path) -> bytes:
    source = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=30)
    target = sqlite3.connect(":memory:")
    try:
        source.backup(target)
        data = target.serialize()
    finally:
        source.close()
        target.close()
    snapshot = bytearray(data)
    # Bajty 18-19 nagłówka oznaczają tryb WAL; kopia jest samodzielnym plikiem bez
    # pliku -wal, więc zapisujemy ją w trybie rollback journal (Studio przy otwarciu
    # i tak włącza WAL).
    if snapshot[18:20] == b"\x02\x02":
        snapshot[18:20] = b"\x01\x01"
    return bytes(snapshot)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def iter_files(root: Path, *, include_db_backups: bool = False) -> Iterator[tuple[str, Path]]:
    """Zwraca (ścieżka względna POSIX, ścieżka) plików do kopii, w stałej kolejności."""
    skipped_links: list[str] = []
    for directory, dirnames, filenames in os.walk(root, followlinks=False):
        current = Path(directory)
        relative_dir = current.relative_to(root)
        kept = []
        for name in sorted(dirnames):
            candidate = current / name
            relative = (relative_dir / name).as_posix()
            if candidate.is_symlink():
                skipped_links.append(relative)
                continue
            parts = PurePosixPath(relative).parts
            if (
                not include_db_backups
                and len(parts) == 3
                and parts[0] == "apps"
                and parts[2] == "backups"
            ):
                continue
            kept.append(name)
        dirnames[:] = kept
        for name in sorted(filenames):
            path = current / name
            relative = (relative_dir / name).as_posix()
            if path.is_symlink():
                skipped_links.append(relative)
                continue
            if not path.is_file() or name.endswith(SKIPPED_SUFFIXES):
                continue
            if name.startswith(".") and name.endswith(".partial"):
                continue
            yield relative, path
    if skipped_links:
        raise BackupError(
            "Katalog danych zawiera dowiązania symboliczne, których kopia nie obejmuje: "
            + ", ".join(skipped_links[:5])
        )


def _add_bytes(archive: tarfile.TarFile, name: str, data: bytes, mode: int) -> None:
    info = tarfile.TarInfo(name)
    info.size = len(data)
    info.mode = mode
    info.mtime = 0
    info.uid = info.gid = 0
    info.uname = info.gname = ""
    archive.addfile(info, io.BytesIO(data))


def _metadata_from_signature(signature: tuple[int | None, ...]) -> dict[str, int | None]:
    if os.name == "nt":
        return {"mode": None, "uid": None, "gid": None}
    return {
        "mode": signature[2] & 0o777,
        "uid": signature[6],
        "gid": signature[7],
    }


def write_archive(
    root: Path, stream: IO[bytes], *, include_db_backups: bool = False
) -> list[Member]:
    """Zapisuje stabilny tar.gz katalogu danych do ``stream`` i zwraca listę plików.

    Operacja nie blokuje zapisów Studio. Dwa pomiary katalogu przed kopiowaniem i
    kontrola po zrobieniu snapshotów wykrywają pliki dodane, usunięte lub zmienione
    podczas backupu. SQLite jest snapshotowane przez API backupu; zmiana pliku bazy
    albo jego WAL/SHM/journal w trakcie całej operacji również przerywa kopię.
    """
    root = root.resolve()
    if not root.is_dir():
        raise BackupError(f"Nie znaleziono katalogu danych: {root}")
    files, expected = _source_inventory(root, include_db_backups=include_db_backups)
    current_files, current = _source_inventory(root, include_db_backups=include_db_backups)
    if _stable_signatures(current) != _stable_signatures(expected):
        raise _changed_source()
    files = current_files
    directories = _source_directories(root, include_db_backups=include_db_backups)
    root_metadata = _metadata_from_signature(expected[("", "directory")])
    directory_metadata = [
        {"path": relative, **_metadata_from_signature(expected[(relative, "directory")])}
        for relative, _path in directories
        if relative
    ]
    members: list[Member] = []
    with tarfile.open(fileobj=stream, mode="w|gz") as archive:
        for relative, path in files:
            if relative == MANIFEST_MEMBER:
                raise BackupError(f"Nazwa {MANIFEST_MEMBER} w katalogu danych jest zarezerwowana.")
            source_signature = expected[(relative, "file")]
            assert source_signature is not None
            sqlite = _is_sqlite(path, source_signature)
            if sqlite:
                if _source_signature(path) != source_signature:
                    raise _changed_source()
                data = _sqlite_snapshot(path)
                if _source_signature(path) != source_signature:
                    raise _changed_source()
                metadata = _metadata_from_signature(source_signature)
                mode = metadata["mode"]
                _add_bytes(archive, relative, data, mode if mode is not None else 0o600)
                digest = hashlib.sha256(data).hexdigest()
                size = len(data)
            else:
                metadata = _metadata_from_signature(source_signature)
                mode = metadata["mode"]
                digest = _add_source_file(archive, relative, path, source_signature)
                size = source_signature[3]
            members.append(
                Member(relative, mode, metadata["uid"], metadata["gid"], digest, size, sqlite)
            )
        _assert_source_unchanged(root, expected, include_db_backups=include_db_backups)
        manifest = {
            "format": FORMAT,
            "format_version": FORMAT_VERSION,
            "created_at": datetime.now(UTC).isoformat(),
            "root": root_metadata,
            "directories": directory_metadata,
            "files": [member.__dict__ for member in members],
        }
        encoded = json.dumps(manifest, indent=2, sort_keys=True).encode("utf-8")
        _add_bytes(archive, MANIFEST_MEMBER, encoded, 0o600)
    return members


def _safe_name(name: str) -> PurePosixPath:
    path = PurePosixPath(name)
    if (
        path.is_absolute()
        or not path.parts
        or "\\" in name
        or ":" in name
        or "\x00" in name
        or any(part in {"", ".", ".."} for part in path.parts)
    ):
        raise BackupError(f"Niebezpieczna ścieżka w archiwum: {name!r}")
    return path


def _validate_metadata(metadata: Any, *, label: str) -> None:
    if not isinstance(metadata, dict):
        raise BackupError(f"Nieprawidłowe metadane {label!r} w manifeście.")
    mode = metadata.get("mode")
    uid = metadata.get("uid")
    gid = metadata.get("gid")
    if mode is not None and (type(mode) is not int or mode < 0 or mode & ~0o777):
        raise BackupError(f"Niedozwolony tryb pliku lub katalogu {label!r}.")
    if (uid is None) != (gid is None):
        raise BackupError(f"Niekompletny właściciel pliku lub katalogu {label!r}.")
    if uid is not None and (
        type(uid) is not int
        or type(gid) is not int
        or not 0 <= uid <= MAX_OWNER_ID
        or not 0 <= gid <= MAX_OWNER_ID
    ):
        raise BackupError(f"Niedozwolony UID/GID pliku lub katalogu {label!r}.")
    if mode is None and (uid is not None or gid is not None):
        raise BackupError(f"Metadane POSIX {label!r} nie mogą zawierać właściciela bez trybu.")


def _manifest_entries(
    manifest: dict[str, Any],
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    version = manifest.get("format_version")
    raw_files = manifest.get("files")
    if not isinstance(raw_files, list):
        raise BackupError("Manifest nie zawiera poprawnej listy plików.")
    files: dict[str, dict[str, Any]] = {}
    for item in raw_files:
        if not isinstance(item, dict) or not isinstance(item.get("path"), str):
            raise BackupError("Manifest zawiera nieprawidłowy wpis pliku.")
        name = _safe_name(item["path"]).as_posix()
        if name != item["path"] or name in files or name == MANIFEST_MEMBER:
            raise BackupError(f"Powtórzona lub zarezerwowana ścieżka pliku: {name!r}.")
        if (
            type(item.get("size")) is not int
            or item["size"] < 0
            or not isinstance(item.get("sha256"), str)
            or len(item["sha256"]) != 64
            or any(char not in "0123456789abcdef" for char in item["sha256"])
            or type(item.get("sqlite")) is not bool
        ):
            raise BackupError(f"Manifest zawiera nieprawidłowy opis pliku {name!r}.")
        _validate_metadata(item, label=name)
        if version == 1 and ("uid" in item or "gid" in item):
            raise BackupError(f"Stary manifest pliku {name!r} zawiera nieobsługiwane metadane.")
        files[name] = item

    directories: dict[str, dict[str, Any]] = {}
    if version == 2:
        root_metadata = manifest.get("root")
        _validate_metadata(root_metadata, label="root")
        raw_directories = manifest.get("directories")
        if not isinstance(raw_directories, list):
            raise BackupError("Manifest nie zawiera poprawnej listy katalogów.")
        for item in raw_directories:
            if not isinstance(item, dict) or not isinstance(item.get("path"), str):
                raise BackupError("Manifest zawiera nieprawidłowy wpis katalogu.")
            name = _safe_name(item["path"]).as_posix()
            if name != item["path"] or name in directories or name in files:
                raise BackupError(f"Powtórzona lub kolidująca ścieżka katalogu: {name!r}.")
            _validate_metadata(item, label=name)
            directories[name] = item

        directories_with_root = set(directories) | {""}
        for name in (*files, *directories):
            parent = PurePosixPath(name).parent
            while parent != PurePosixPath("."):
                parent_name = parent.as_posix()
                if parent_name in files:
                    raise BackupError(
                        f"Ścieżka pliku jest rodzicem innej ścieżki: {parent_name!r}."
                    )
                if parent_name not in directories_with_root:
                    raise BackupError(f"Manifest nie opisuje katalogu nadrzędnego {parent_name!r}.")
                parent = parent.parent
    elif version != 1:
        raise BackupError("Nieobsługiwana wersja formatu kopii.")
    return files, directories


def read_archive(stream: IO[bytes]) -> tuple[dict[str, Any], dict[str, tuple[bytes, int]]]:
    """Czyta archiwum, sprawdza manifest i sumy; zwraca (manifest, pliki)."""
    files: dict[str, tuple[bytes, int]] = {}
    manifest: dict[str, Any] | None = None
    try:
        with tarfile.open(fileobj=stream, mode="r|gz") as archive:
            for info in archive:
                name = _safe_name(info.name).as_posix()
                if not info.isfile():
                    raise BackupError(f"Archiwum zawiera element inny niż plik: {name!r}")
                if info.mode < 0 or info.mode & ~0o777:
                    raise BackupError(f"Archiwum zawiera niedozwolone bity uprawnień: {name!r}")
                if name in files or (name == MANIFEST_MEMBER and manifest is not None):
                    raise BackupError(f"Powtórzony plik w archiwum: {name!r}")
                extracted = archive.extractfile(info)
                if extracted is None:
                    raise BackupError(f"Nie można odczytać pliku {name!r}.")
                data = extracted.read()
                if name == MANIFEST_MEMBER:
                    manifest = json.loads(data.decode("utf-8"))
                else:
                    files[name] = (data, info.mode & 0o777)
    except (tarfile.TarError, OSError, EOFError, json.JSONDecodeError) as error:
        raise BackupError(f"Archiwum jest uszkodzone: {type(error).__name__}") from error
    if not isinstance(manifest, dict) or manifest.get("format") != FORMAT:
        raise BackupError("Archiwum nie zawiera manifestu kopii katalogu danych.")
    version = manifest.get("format_version")
    if type(version) is not int or version not in {1, FORMAT_VERSION}:
        raise BackupError("Nieobsługiwana wersja formatu kopii.")
    expected, _directories = _manifest_entries(manifest)
    if set(expected) != set(files):
        raise BackupError("Lista plików w archiwum nie zgadza się z manifestem.")
    for name, (data, _mode) in files.items():
        item = expected[name]
        if item["mode"] is not None and item["mode"] != _mode:
            raise BackupError(f"Tryb pliku {name!r} nie zgadza się z manifestem.")
        if hashlib.sha256(data).hexdigest() != item["sha256"] or len(data) != item["size"]:
            raise BackupError(f"Suma kontrolna pliku {name!r} nie zgadza się z manifestem.")
        if item.get("sqlite"):
            _check_sqlite(name, data)
    return manifest, files


def _check_sqlite(name: str, data: bytes) -> None:
    connection = sqlite3.connect(":memory:")
    try:
        connection.deserialize(data)
        result = connection.execute("PRAGMA integrity_check").fetchone()[0]
    except sqlite3.DatabaseError as error:
        raise BackupError(f"Baza SQLite {name!r} jest uszkodzona.") from error
    finally:
        connection.close()
    if result != "ok":
        raise BackupError(f"Baza SQLite {name!r} nie przeszła integrity_check.")


def _fsync_directory(path: Path) -> None:
    if os.name == "nt":
        return
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _fsync_tree(root: Path) -> None:
    """Synchronizuje wpisy wszystkich katalogów drzewa, od najgłębszych do ``root``."""
    directories = [Path(path) for path, _dirs, _files in os.walk(root)]
    directories.sort(key=lambda path: len(path.parts), reverse=True)
    for directory in directories:
        _fsync_directory(directory)


class RestorePublishedNotDurable(BackupError):
    """Drzewo jest już pod ``target``, ale nie potwierdzono zapisu wpisów katalogów."""


class RestorePublishRecoveryRequired(BackupError):
    """Publikacja nie powiodła się, a na Windows trzeba ręcznie odtworzyć ścieżki."""


class RestorePublishedCleanupRequired(BackupError):
    """Dane opublikowano, ale nie usunięto tymczasowego pustego katalogu."""


def _missing_ancestors(path: Path) -> list[Path]:
    """Katalogi od ``path`` w górę, które jeszcze nie istnieją (najgłębszy pierwszy)."""
    missing: list[Path] = []
    current = path
    while not current.exists() and current != current.parent:
        missing.append(current)
        current = current.parent
    return missing


def _publish_staging(staging: Path, target: Path) -> None:
    """Publikuje gotowe drzewo, zachowując istniejący pusty cel przy błędzie."""
    if target.is_symlink() or (target.exists() and (not target.is_dir() or any(target.iterdir()))):
        raise BackupError("Katalog docelowy musi nie istnieć albo być pusty.")
    if not target.exists():
        os.rename(staging, target)
        return
    if os.name != "nt":
        os.replace(staging, target)
        return

    # Windows nie pozwala zastąpić istniejącego katalogu os.replace. Przenieś pusty
    # katalog na bok, opublikuj staging i przy błędzie przywróć oryginalną ścieżkę.
    backup = target.parent / f".{target.name}.empty-{os.getpid()}-{os.urandom(4).hex()}"
    os.rename(target, backup)
    try:
        os.rename(staging, target)
    except BaseException as publish_error:
        try:
            os.rename(backup, target)
        except OSError as restore_error:
            raise RestorePublishRecoveryRequired(
                "Publikacja kopii nie powiodła się. Pierwotny pusty katalog pozostał pod "
                f"{backup}, a komplet odtwarzanych danych pozostał w {staging}. "
                "Nie usuwaj tych ścieżek; przywróć pusty katalog pod ścieżkę docelową "
                "i ponów odtwarzanie po sprawdzeniu miejsca na dysku."
            ) from restore_error
        raise publish_error
    try:
        backup.rmdir()
    except OSError as error:
        raise RestorePublishedCleanupRequired(
            f"Dane zostały odtworzone w {target}, ale nie udało się usunąć pustego "
            f"katalogu tymczasowego {backup}. Sprawdź go przed ręcznym usunięciem."
        ) from error


def _validate_restore_owners(
    manifest: dict[str, Any], allowed_owners: set[tuple[int, int]] | None
) -> None:
    if manifest.get("format_version") != 2 or os.name == "nt":
        return
    if allowed_owners is None:
        allowed_owners = {(os.geteuid(), os.getegid())}
    metadata = [manifest["root"], *manifest["directories"], *manifest["files"]]
    for item in metadata:
        uid, gid = item["uid"], item["gid"]
        if uid is not None and (uid, gid) not in allowed_owners:
            raise BackupError(
                f"Właściciel UID:GID {uid}:{gid} nie znajduje się na allowliście "
                "odtwarzania; użyj jawnego --allow-owner UID:GID."
            )


def _apply_directory_metadata(path: Path, metadata: dict[str, Any]) -> None:
    if os.name == "nt":
        return
    uid, gid, mode = metadata["uid"], metadata["gid"], metadata["mode"]
    current = path.stat(follow_symlinks=False)
    if uid is not None and (current.st_uid != uid or current.st_gid != gid):
        os.chown(path, uid, gid, follow_symlinks=False)
    if mode is not None:
        os.chmod(path, mode, follow_symlinks=False)


def extract(
    files: dict[str, tuple[bytes, int]],
    target: Path,
    *,
    manifest: dict[str, Any] | None = None,
    allowed_owners: set[tuple[int, int]] | None = None,
) -> None:
    """Zapisuje sprawdzone pliki do nowego lub pustego katalogu ``target``.

    Pliki trafiają najpierw do katalogu tymczasowego obok ``target``. Dopiero gdy
    wszystkie pliki i katalogi są zapisane i zsynchronizowane, katalog jest
    przenoszony pod nazwę ``target`` jedną operacją ``rename``. Błąd przed
    ``rename`` (brak miejsca, uprawnienia, przerwanie) usuwa katalog tymczasowy i
    zostawia ``target`` bez zmian. Po ``rename`` synchronizowane są wpisy katalogu
    nadrzędnego oraz każdego katalogu nadrzędnego utworzonego w tej operacji, od
    najgłębszego do pierwszego istniejącego przodka. Błąd na tym etapie nie cofa
    publikacji: zgłasza :class:`RestorePublishedNotDurable`.
    """
    if manifest is not None:
        _manifest_entries(manifest)
        _validate_restore_owners(manifest, allowed_owners)
    if target.is_symlink() or (target.exists() and (not target.is_dir() or any(target.iterdir()))):
        raise BackupError("Katalog docelowy musi nie istnieć albo być pusty.")
    target = target.absolute()
    created_parents = _missing_ancestors(target.parent)
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = target.parent / f".{target.name}.restore-{os.getpid()}-{os.urandom(4).hex()}"
    staging.mkdir(mode=0o700)
    try:
        metadata_synced = _write_files(files, staging, manifest=manifest)
        if not metadata_synced:
            _fsync_tree(staging)
        _publish_staging(staging, target)
    except BaseException as error:
        if not isinstance(error, RestorePublishRecoveryRequired):
            shutil.rmtree(staging, ignore_errors=True)
        raise
    # Published: from here on the tree must stay where it is.
    try:
        _fsync_directory(target.parent)
        for created in created_parents:
            _fsync_directory(created.parent)
    except OSError as error:
        raise RestorePublishedNotDurable(
            f"Dane zostały odtworzone w {target}, ale nie udało się potwierdzić zapisu "
            f"wpisów katalogów na dysku ({error.strerror or error}). Treść plików jest już "
            "zsynchronizowana; niepotwierdzone są tylko wpisy katalogów. Nie usuwaj tego "
            "katalogu: uruchom `sync` i sprawdź stan dysku. Ponowne `restore` wymaga "
            "innego, pustego katalogu docelowego."
        ) from error


def _write_files(
    files: dict[str, tuple[bytes, int]],
    target: Path,
    *,
    manifest: dict[str, Any] | None = None,
) -> bool:
    if os.name != "nt":
        target.chmod(0o700)
    root = target.resolve()
    file_metadata: dict[str, dict[str, Any]] = {}
    directories: list[dict[str, Any]] = []
    root_metadata: dict[str, Any] | None = None
    if manifest is not None and manifest.get("format_version") == 2:
        file_metadata, _ = _manifest_entries(manifest)
        directories = manifest["directories"]
        root_metadata = manifest["root"]
        for item in sorted(
            directories, key=lambda value: (value["path"].count("/"), value["path"])
        ):
            destination = root.joinpath(*_safe_name(item["path"]).parts)
            if root not in destination.resolve().parents:
                raise BackupError(f"Niebezpieczna ścieżka katalogu: {item['path']!r}")
            destination.mkdir(mode=0o700, parents=True, exist_ok=True)

    for name, (data, mode) in sorted(files.items()):
        destination = root.joinpath(*_safe_name(name).parts)
        if root not in destination.resolve().parents:
            raise BackupError(f"Niebezpieczna ścieżka w archiwum: {name!r}")
        destination.parent.mkdir(parents=True, exist_ok=True)
        if os.name != "nt":
            destination.parent.chmod(0o700)
        descriptor = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            if os.name != "nt":
                item = file_metadata.get(name)
                uid, gid = (item["uid"], item["gid"]) if item is not None else (None, None)
                restored_mode = item["mode"] if item is not None else mode
                current = os.fstat(stream.fileno())
                if uid is not None and (current.st_uid != uid or current.st_gid != gid):
                    os.fchown(stream.fileno(), uid, gid)
                os.fchmod(stream.fileno(), restored_mode if restored_mode is not None else 0o600)
            os.fsync(stream.fileno())

    if manifest is not None and manifest.get("format_version") == 2 and os.name != "nt":
        assert root_metadata is not None
        # Sync directory entries before restoring possibly restrictive modes. Keep
        # descriptors open so the final metadata can also be synced without needing
        # path traversal permissions after chmod/chown.
        _fsync_tree(root)
        directory_handles: list[tuple[int, os.stat_result]] = []
        try:
            paths = [
                root,
                *(root.joinpath(*_safe_name(item["path"]).parts) for item in directories),
            ]
            for path in paths:
                descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
                directory_handles.append((descriptor, os.fstat(descriptor)))
            for item in sorted(
                directories,
                key=lambda value: (value["path"].count("/"), value["path"]),
                reverse=True,
            ):
                _apply_directory_metadata(root.joinpath(*_safe_name(item["path"]).parts), item)
            _apply_directory_metadata(root, root_metadata)
            for descriptor, _original in directory_handles:
                os.fsync(descriptor)
        except BaseException:
            # If applying or syncing metadata failed, make staging traversable so
            # extract() can remove it and leave an existing target untouched.
            for descriptor, original in directory_handles:
                try:
                    current = os.fstat(descriptor)
                    if (current.st_uid, current.st_gid) != (original.st_uid, original.st_gid):
                        os.fchown(descriptor, original.st_uid, original.st_gid)
                    os.fchmod(descriptor, 0o700)
                except OSError:
                    pass
            raise
        finally:
            for descriptor, _original in directory_handles:
                os.close(descriptor)
        return True
    return False


# --------------------------------------------------------------------------- age


def require_age() -> None:
    if shutil.which("age") is None:
        raise BackupError("Brakuje polecenia age (https://age-encryption.org).")


AGE_SECRET_MARKER = b"AGE-SECRET-KEY-1"
MAX_KEY_SCAN_BYTES = 64 * 1024


class KeyInspectionUnavailable(BackupError):
    """Nie da się sprawdzić klucza age (brak ``age-keygen``); to nie jest zły klucz."""


def recipients_of_identity(identity: Path) -> list[str]:
    """Publiczne klucze ``age1...`` odpowiadające plikowi klucza prywatnego."""
    if shutil.which("age-keygen") is None:
        raise KeyInspectionUnavailable("Brakuje polecenia age-keygen (https://age-encryption.org).")
    result = subprocess.run(
        ["age-keygen", "-y", str(identity)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    if result.returncode != 0:
        # Treść błędu age-keygen może cytować plik klucza: nie pokazujemy jej.
        raise BackupError("Plik nie jest poprawnym kluczem prywatnym age.")
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def check_key(identity: Path, recipient: str | None = None) -> dict[str, Any]:
    """Ćwiczenie odzyskania klucza: czy odzyskany plik klucza pasuje do kopii."""
    if not identity.is_file():
        raise BackupError("Nie znaleziono prywatnego klucza age.")
    recipients = recipients_of_identity(identity)
    summary: dict[str, Any] = {"recipients": recipients}
    if recipient is not None:
        summary["matches"] = recipient in recipients
        if not summary["matches"]:
            raise BackupError(f"Klucz prywatny nie odpowiada odbiorcy {recipient}.")
    return summary


def _identities_inside(root: Path, include_db_backups: bool) -> list[tuple[str, list[str]]]:
    """Pliki kluczy prywatnych age w katalogu danych i ich klucze publiczne."""
    found: list[tuple[str, list[str]]] = []
    for relative, path in iter_files(root, include_db_backups=include_db_backups):
        with path.open("rb") as stream:
            head = stream.read(MAX_KEY_SCAN_BYTES)
        if AGE_SECRET_MARKER not in head:
            continue
        try:
            found.append((relative, recipients_of_identity(path)))
        except KeyInspectionUnavailable as error:
            # Fail closed: without age-keygen the circular-key check cannot run.
            raise BackupError(
                f"Katalog danych zawiera klucz prywatny age ({relative}), a nie można "
                "sprawdzić, czy to klucz tej kopii: brakuje polecenia age-keygen. "
                "Zainstaluj age-keygen i ponów tworzenie kopii."
            ) from error
        except BackupError:
            found.append((relative, []))
    return found


def create_backup(
    root: Path, output_dir: Path, recipient: str, *, include_db_backups: bool = False
) -> dict[str, Any]:
    """Tworzy ``data-root-<czas>.tar.gz.age`` i jawny manifest obok niego."""
    require_age()
    if not recipient.startswith("age1"):
        raise BackupError("Odbiorca musi być kluczem publicznym age (age1...).")
    output_dir.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        output_dir.chmod(0o700)
    root_resolved = root.resolve()
    output_resolved = output_dir.resolve()
    if output_resolved == root_resolved or root_resolved in output_resolved.parents:
        raise BackupError("Katalog kopii nie może leżeć w katalogu danych.")
    if not root_resolved.is_dir():
        raise BackupError(f"Nie znaleziono katalogu danych: {root_resolved}")
    identities = _identities_inside(root_resolved, include_db_backups)
    circular = [relative for relative, keys in identities if recipient in keys]
    if circular:
        raise BackupError(
            "Klucz prywatny do odszyfrowania tej kopii leży w kopiowanym katalogu danych "
            f"({circular[0]}). Po utracie serwera kopii nie dałoby się odszyfrować; użyj "
            "klucza przechowywanego poza serwerem."
        )
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    name = f"data-root-{stamp}.tar.gz.age"
    final = output_dir / name
    partial = output_dir / f".{name}.partial"
    manifest_path = output_dir / f"data-root-{stamp}.manifest.json"
    if final.exists() or manifest_path.exists():
        raise BackupError(f"Kopia {name} już istnieje.")
    try:
        descriptor = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "wb") as encrypted:
            process = subprocess.Popen(
                ["age", "-r", recipient],
                stdin=subprocess.PIPE,
                stdout=encrypted,
                stderr=subprocess.PIPE,
            )
            assert process.stdin is not None
            try:
                members = write_archive(root, process.stdin, include_db_backups=include_db_backups)
            except BaseException:
                process.kill()
                process.wait()
                raise
            finally:
                if not process.stdin.closed:
                    try:
                        process.stdin.close()
                    except BrokenPipeError:
                        pass
            assert process.stderr is not None
            error = process.stderr.read()
            if process.wait(timeout=COMMAND_TIMEOUT) != 0:
                raise BackupError(
                    "Szyfrowanie age nie powiodło się: " + error.decode(errors="replace")[:300]
                )
            encrypted.flush()
            os.fsync(encrypted.fileno())
        digest = _sha256_file(partial)
        summary = {
            "format": FORMAT,
            "format_version": FORMAT_VERSION,
            "file": name,
            "sha256": digest,
            "size": partial.stat().st_size,
            "files": len(members),
            "created_at": datetime.now(UTC).isoformat(),
            "include_db_backups": include_db_backups,
            # Klucz publiczny nie jest sekretem; wskazuje, którego klucza prywatnego
            # potrzeba do odtworzenia.
            "recipient": recipient,
            # Klucze prywatne age skopiowane w katalogu danych (np. klucz kopii
            # PostgreSQL); do ich odzyskania potrzebny jest klucz tej kopii.
            "age_identities_in_backup": [relative for relative, _keys in identities],
        }
        descriptor = os.open(manifest_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(summary, stream, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(partial, final)
        _fsync_directory(output_dir)
    except BaseException:
        if not final.exists():
            manifest_path.unlink(missing_ok=True)
        raise
    finally:
        partial.unlink(missing_ok=True)
    return summary


def _decrypt(archive_path: Path, identity: Path) -> bytes:
    require_age()
    if not identity.is_file():
        raise BackupError("Nie znaleziono prywatnego klucza age.")
    if os.name != "nt" and identity.stat().st_mode & 0o077:
        raise BackupError("Plik klucza age musi mieć uprawnienia 0600.")
    result = subprocess.run(
        ["age", "-d", "-i", str(identity), str(archive_path)],
        capture_output=True,
        timeout=COMMAND_TIMEOUT,
    )
    if result.returncode != 0:
        raise BackupError(
            "Odszyfrowanie age nie powiodło się: " + result.stderr.decode(errors="replace")[:300]
        )
    return result.stdout


def _check_outer(archive_path: Path) -> dict[str, Any] | None:
    if not archive_path.is_file():
        raise BackupError(f"Nie znaleziono kopii: {archive_path}")
    suffix = ".tar.gz.age"
    if not archive_path.name.endswith(suffix):
        return None
    manifest_path = archive_path.with_name(archive_path.name[: -len(suffix)] + ".manifest.json")
    if not manifest_path.is_file():
        return None
    summary = json.loads(manifest_path.read_text(encoding="utf-8"))
    digest = _sha256_file(archive_path)
    if digest != summary.get("sha256"):
        raise BackupError("SHA-256 zaszyfrowanej kopii nie zgadza się z manifestem.")
    return summary


def _open_backup(
    archive_path: Path, identity: Path
) -> tuple[dict[str, Any], dict[str, tuple[bytes, int]], dict[str, Any]]:
    outer = _check_outer(archive_path)
    expected_recipient = outer.get("recipient") if outer is not None else None
    if expected_recipient is not None and identity.is_file():
        if expected_recipient not in recipients_of_identity(identity):
            raise BackupError(
                f"Ta kopia wymaga klucza prywatnego dla {expected_recipient}; "
                "podany klucz do niego nie pasuje."
            )
    manifest, files = read_archive(io.BytesIO(_decrypt(archive_path, identity)))
    summary = {
        "file": archive_path.name,
        "outer_manifest_checked": outer is not None,
        "files": len(files),
        "sqlite": sum(1 for item in manifest["files"] if item.get("sqlite")),
        "created_at": manifest["created_at"],
    }
    return summary, files, manifest


def verify_backup(archive_path: Path, identity: Path) -> dict[str, Any]:
    return _open_backup(archive_path, identity)[0]


def restore_backup(
    archive_path: Path,
    identity: Path,
    target: Path,
    *,
    allowed_owners: set[tuple[int, int]] | None = None,
) -> dict[str, Any]:
    summary, files, manifest = _open_backup(archive_path, identity)
    extract(files, target, manifest=manifest, allowed_owners=allowed_owners)
    return {**summary, "target": str(target)}
