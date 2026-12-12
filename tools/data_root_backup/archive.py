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
FORMAT_VERSION = 1
MANIFEST_MEMBER = "MANIFEST.json"
SQLITE_SUFFIXES = (".sqlite3", ".sqlite", ".db")
SKIPPED_SUFFIXES = ("-wal", "-shm", "-journal")
COMMAND_TIMEOUT = 600


class BackupError(Exception):
    """Błąd, który można pokazać operatorowi (nie zawiera sekretów)."""


@dataclass(frozen=True)
class Member:
    path: str
    mode: int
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


def _signature_from_stat(value: os.stat_result) -> tuple[int, ...]:
    return (
        value.st_dev,
        value.st_ino,
        value.st_mode,
        value.st_size,
        value.st_mtime_ns,
        value.st_ctime_ns,
    )


def _matches_open_file(value: os.stat_result, expected: tuple[int, ...]) -> bool:
    actual = _signature_from_stat(value)
    # Windows exposes different ctime semantics for path stats and open handles.
    # Path lstat-to-lstat comparisons still track it; handle checks use the stable
    # identity, mode, size, and mtime fields shared by both APIs.
    return actual[:5] == expected[:5] if os.name == "nt" else actual == expected


def _source_signature(path: Path, *, missing_ok: bool = False) -> tuple[int, ...] | None:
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
    return _signature_from_stat(value)


def _source_inventory(
    root: Path, *, include_db_backups: bool
) -> tuple[list[tuple[str, Path]], dict[tuple[str, str], tuple[int, ...] | None]]:
    files = list(iter_files(root, include_db_backups=include_db_backups))
    signatures: dict[tuple[str, str], tuple[int, ...] | None] = {}
    for relative, path in files:
        signatures[(relative, "file")] = _source_signature(path)
        if path.suffix.lower() in SQLITE_SUFFIXES:
            for suffix in SKIPPED_SUFFIXES:
                sidecar = Path(f"{path}{suffix}")
                signatures[(relative, suffix)] = _source_signature(sidecar, missing_ok=True)
    return files, signatures


def _stable_signatures(
    signatures: dict[tuple[str, str], tuple[int, ...] | None],
) -> dict[tuple[str, str], tuple[int, ...] | None]:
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
    expected: dict[tuple[str, str], tuple[int, ...] | None],
    *,
    include_db_backups: bool,
) -> None:
    _files, current = _source_inventory(root, include_db_backups=include_db_backups)
    if _stable_signatures(current) != _stable_signatures(expected):
        raise _changed_source()


def _read_source(path: Path, expected: tuple[int, ...], *, size: int = -1) -> bytes:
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
    expected: tuple[int, ...],
) -> str:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    try:
        descriptor = os.open(path, flags)
        with os.fdopen(descriptor, "rb") as stream:
            if not _matches_open_file(os.fstat(stream.fileno()), expected):
                raise _changed_source()
            info = tarfile.TarInfo(name)
            info.size = expected[3]
            info.mode = expected[2] & 0o777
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


def _is_sqlite(path: Path, expected: tuple[int, ...]) -> bool:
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
                mode = source_signature[2] & 0o777
                _add_bytes(archive, relative, data, mode)
                digest = hashlib.sha256(data).hexdigest()
                size = len(data)
            else:
                mode = source_signature[2] & 0o777
                digest = _add_source_file(archive, relative, path, source_signature)
                size = source_signature[3]
            members.append(Member(relative, mode, digest, size, sqlite))
        _assert_source_unchanged(root, expected, include_db_backups=include_db_backups)
        manifest = {
            "format": FORMAT,
            "format_version": FORMAT_VERSION,
            "created_at": datetime.now(UTC).isoformat(),
            "files": [member.__dict__ for member in members],
        }
        encoded = json.dumps(manifest, indent=2, sort_keys=True).encode("utf-8")
        _add_bytes(archive, MANIFEST_MEMBER, encoded, 0o600)
    return members


def _safe_name(name: str) -> PurePosixPath:
    path = PurePosixPath(name)
    if path.is_absolute() or not path.parts or any(part in {"", ".", ".."} for part in path.parts):
        raise BackupError(f"Niebezpieczna ścieżka w archiwum: {name!r}")
    return path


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
    if manifest is None or manifest.get("format") != FORMAT:
        raise BackupError("Archiwum nie zawiera manifestu kopii katalogu danych.")
    if manifest.get("format_version") != FORMAT_VERSION:
        raise BackupError("Nieobsługiwana wersja formatu kopii.")
    expected = {item["path"]: item for item in manifest.get("files", [])}
    if set(expected) != set(files):
        raise BackupError("Lista plików w archiwum nie zgadza się z manifestem.")
    for name, (data, _mode) in files.items():
        item = expected[name]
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


def _missing_ancestors(path: Path) -> list[Path]:
    """Katalogi od ``path`` w górę, które jeszcze nie istnieją (najgłębszy pierwszy)."""
    missing: list[Path] = []
    current = path
    while not current.exists() and current != current.parent:
        missing.append(current)
        current = current.parent
    return missing


def extract(files: dict[str, tuple[bytes, int]], target: Path) -> None:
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
    if target.exists() and (not target.is_dir() or any(target.iterdir())):
        raise BackupError("Katalog docelowy musi nie istnieć albo być pusty.")
    target = target.absolute()
    created_parents = _missing_ancestors(target.parent)
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = target.parent / f".{target.name}.restore-{os.getpid()}-{os.urandom(4).hex()}"
    staging.mkdir(mode=0o700)
    try:
        _write_files(files, staging)
        _fsync_tree(staging)
        if target.exists():
            target.rmdir()  # pusty katalog; rename nie zastępuje katalogu na Windows
        os.rename(staging, target)
    except BaseException:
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


def _write_files(files: dict[str, tuple[bytes, int]], target: Path) -> None:
    if os.name != "nt":
        target.chmod(0o700)
    root = target.resolve()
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
            # Set the final mode on the open descriptor before the last fsync, so that the
            # mode change is part of what is synced before the directory is published.
            if os.name != "nt":
                os.fchmod(stream.fileno(), mode)
            os.fsync(stream.fileno())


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
) -> tuple[dict[str, Any], dict[str, tuple[bytes, int]]]:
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
    return summary, files


def verify_backup(archive_path: Path, identity: Path) -> dict[str, Any]:
    return _open_backup(archive_path, identity)[0]


def restore_backup(archive_path: Path, identity: Path, target: Path) -> dict[str, Any]:
    summary, files = _open_backup(archive_path, identity)
    extract(files, target)
    return {**summary, "target": str(target)}
