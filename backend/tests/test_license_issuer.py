"""Tests for the offline license issuer (key storage, signing, backup, CLI).

Only throw-away keys generated inside ``tmp_path`` are used. Nothing here touches real keys.
"""

from __future__ import annotations

import base64
from datetime import UTC, datetime, timedelta

import pytest
from tools.license_issuer import cli
from tools.license_issuer.keystore import Keystore, KeystoreError, repository_root

from runtime.licensing import LicenseManager, LicenseVerificationError, TrustStore

NOW = datetime(2026, 12, 8, 12, tzinfo=UTC)
KEY_ID = "bs-test-a"
INSTALLATION = "install-001"
APP_ID = "app-001"
KEY_PASSPHRASE = "correct-horse-battery"
BACKUP_PASSPHRASE = "another-long-passphrase"


@pytest.fixture
def store(tmp_path) -> Keystore:
    keystore = Keystore(tmp_path / "keys", create=True)
    keystore.generate(KEY_ID, KEY_PASSPHRASE, now=NOW)
    return keystore


def issue(keystore: Keystore, key_id: str | None = None, passphrase: str = KEY_PASSPHRASE):
    return keystore.sign(
        key_id,
        passphrase,
        customer_id="customer-001",
        app_id=APP_ID,
        installation_id=INSTALLATION,
        days=30,
        modules=("reports",),
        now=NOW,
    )


def verifier(trust: TrustStore) -> LicenseManager:
    return LicenseManager(trust, INSTALLATION, app_id=APP_ID, clock=lambda: NOW)


# --------------------------------------------------------------------------- keystore


def test_signed_license_verifies_with_exported_public_keys_only(store):
    document = issue(store)
    trust = TrustStore.from_document(store.trust_store().to_document())

    status = verifier(trust).install(document)

    assert status.status == "active"
    assert status.key_id == KEY_ID
    assert status.modules == ["reports"]
    assert document["payload"]["issued_at"] == NOW.isoformat()
    assert "private" not in trust.serialize().lower()


def test_private_key_is_encrypted_at_rest(store):
    raw = store._decrypt_private(KEY_ID, KEY_PASSPHRASE)
    text = (store.directory / f"{KEY_ID}.key.json").read_text(encoding="utf-8")

    assert base64.b64encode(raw).decode("ascii") not in text
    assert KEY_PASSPHRASE not in text
    assert "aes-256-gcm" in text


def test_wrong_passphrase_is_rejected(store):
    with pytest.raises(KeystoreError):
        issue(store, passphrase="definitely-not-the-passphrase")


def test_weak_passphrases_are_rejected(tmp_path):
    keystore = Keystore(tmp_path / "keys", create=True)
    for weak in ("short", "aaaaaaaaaaaaaaaaaaaa"):
        with pytest.raises(KeystoreError):
            keystore.generate(KEY_ID, weak)
    assert keystore.records() == []


def test_existing_key_is_never_overwritten(store):
    before = (store.directory / f"{KEY_ID}.key.json").read_bytes()
    with pytest.raises(KeystoreError):
        store.generate(KEY_ID, "a-completely-different-passphrase")
    assert (store.directory / f"{KEY_ID}.key.json").read_bytes() == before
    assert len(store.records()) == 1


def test_invalid_key_id_is_rejected(tmp_path):
    keystore = Keystore(tmp_path / "keys", create=True)
    for bad in ("A", "ab", "../escape", "with space"):
        with pytest.raises(KeystoreError):
            keystore.generate(bad, KEY_PASSPHRASE)


def test_keys_cannot_live_inside_a_git_repository(tmp_path):
    with pytest.raises(KeystoreError):
        Keystore(repository_root() / "keys", create=True)

    foreign = tmp_path / "other-repo"
    (foreign / ".git").mkdir(parents=True)
    with pytest.raises(KeystoreError):
        Keystore(foreign / "keys", create=True)


def test_signing_needs_exactly_one_active_key_or_an_explicit_choice(store):
    store.generate("bs-test-b", KEY_PASSPHRASE, now=NOW)
    with pytest.raises(KeystoreError):
        issue(store)
    assert issue(store, "bs-test-b")["payload"]["key_id"] == "bs-test-b"


def test_retired_and_distrusted_keys_cannot_sign_and_never_come_back(store):
    store.set_status(KEY_ID, "retired", now=NOW)
    with pytest.raises(KeystoreError):
        issue(store, KEY_ID)
    with pytest.raises(KeystoreError):
        issue(store)

    store.set_status(KEY_ID, "distrusted", now=NOW)
    with pytest.raises(KeystoreError):
        store.set_status(KEY_ID, "retired", now=NOW)
    with pytest.raises(KeystoreError):
        store.set_status("missing-key", "retired")


def test_rotation_keeps_old_licenses_valid_and_blocks_new_ones_from_old_key(store):
    old_license = issue(store)
    store.set_status(KEY_ID, "retired", now=NOW + timedelta(days=1))
    store.generate("bs-test-b", KEY_PASSPHRASE, now=NOW)
    trust = store.trust_store()

    assert verifier(trust).install(old_license).status == "active"
    new_license = issue(store)
    assert new_license["payload"]["key_id"] == "bs-test-b"
    assert verifier(trust).install(new_license).status == "active"

    store.set_status(KEY_ID, "distrusted", now=NOW + timedelta(days=2))
    with pytest.raises(LicenseVerificationError):
        verifier(store.trust_store()).install(old_license)


def test_sign_validates_period_and_fields(store):
    common = {"customer_id": "c", "app_id": APP_ID, "installation_id": INSTALLATION, "now": NOW}
    with pytest.raises(KeystoreError):
        store.sign(None, KEY_PASSPHRASE, **common)  # neither --days nor --expires-at
    with pytest.raises(KeystoreError):
        store.sign(None, KEY_PASSPHRASE, days=0, **common)
    with pytest.raises(KeystoreError):
        store.sign(None, KEY_PASSPHRASE, days=30, expires_at=NOW + timedelta(days=5), **common)
    with pytest.raises(KeystoreError):
        store.sign(None, KEY_PASSPHRASE, days=30, modules=("Bad Module",), **common)


# --------------------------------------------------------------------------- backup


def test_backup_and_restore_recreates_a_working_key(store, tmp_path):
    target = tmp_path / "backups"
    target.mkdir()
    backup = store.backup(KEY_ID, KEY_PASSPHRASE, BACKUP_PASSPHRASE, target, now=NOW)
    text = backup.read_text(encoding="utf-8")
    raw = store._decrypt_private(KEY_ID, KEY_PASSPHRASE)
    assert base64.b64encode(raw).decode("ascii") not in text

    recovered = Keystore(tmp_path / "recovered", create=True)
    record = recovered.restore(backup, BACKUP_PASSPHRASE, "a-brand-new-passphrase")

    assert record.public_key == store.record(KEY_ID).public_key
    document = issue(recovered, passphrase="a-brand-new-passphrase")
    assert verifier(store.trust_store()).install(document).status == "active"


def test_backup_restore_failures_do_not_overwrite_or_leak(store, tmp_path):
    target = tmp_path / "backups"
    target.mkdir()
    backup = store.backup(KEY_ID, KEY_PASSPHRASE, BACKUP_PASSPHRASE, target, now=NOW)

    with pytest.raises(KeystoreError):  # same file name: never overwritten
        store.backup(KEY_ID, KEY_PASSPHRASE, BACKUP_PASSPHRASE, target, now=NOW)
    with pytest.raises(KeystoreError):  # wrong backup passphrase
        Keystore(tmp_path / "r1", create=True).restore(backup, "wrong-passphrase-1", KEY_PASSPHRASE)
    with pytest.raises(KeystoreError):  # key already present
        store.restore(backup, BACKUP_PASSPHRASE, KEY_PASSPHRASE)
    with pytest.raises(KeystoreError):  # backup inside a git repository
        foreign = tmp_path / "repo"
        (foreign / ".git").mkdir(parents=True)
        store.backup(KEY_ID, KEY_PASSPHRASE, BACKUP_PASSPHRASE, foreign, now=NOW)


# --------------------------------------------------------------------------- command line


@pytest.fixture
def prompts(monkeypatch):
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt="": KEY_PASSPHRASE)


def run(keys_dir, *arguments) -> int:
    return cli.main(["--keys-dir", str(keys_dir), *arguments])


def test_cli_issues_and_verifies_a_license_without_printing_secrets(tmp_path, prompts, capsys):
    keys = tmp_path / "keys"
    trust_file = tmp_path / "trust.json"
    license_file = tmp_path / "license.json"

    assert run(keys, "keygen", "--key-id", KEY_ID) == 0
    raw = Keystore(keys)._decrypt_private(KEY_ID, KEY_PASSPHRASE)
    assert run(keys, "export-public", "--output", str(trust_file)) == 0
    assert (
        run(
            keys, "sign", "--customer-id", "customer-001", "--app-id", APP_ID,
            "--installation-id", INSTALLATION, "--days", "30", "--output", str(license_file),
        )
        == 0
    )  # fmt: skip
    assert (
        run(
            keys, "verify", "--license", str(license_file), "--installation-id", INSTALLATION,
            "--app-id", APP_ID, "--trust-store", str(trust_file),
        )
        == 0
    )  # fmt: skip
    assert run(keys, "list") == 0

    output = capsys.readouterr()
    combined = output.out + output.err + trust_file.read_text() + license_file.read_text()
    assert KEY_PASSPHRASE not in combined
    assert base64.b64encode(raw).decode("ascii") not in combined
    assert "Licencja poprawna" in output.out


def test_cli_refuses_to_overwrite_keys_and_outputs(tmp_path, prompts):
    keys = tmp_path / "keys"
    license_file = tmp_path / "license.json"
    assert run(keys, "keygen", "--key-id", KEY_ID) == 0
    key_file = keys / f"{KEY_ID}.key.json"
    before = key_file.read_bytes()

    assert run(keys, "keygen", "--key-id", KEY_ID) == 2
    assert key_file.read_bytes() == before

    sign = [
        "sign", "--customer-id", "c1", "--app-id", APP_ID, "--installation-id", INSTALLATION,
        "--days", "30", "--output", str(license_file),
    ]  # fmt: skip
    assert run(keys, *sign) == 0
    first = license_file.read_bytes()
    assert run(keys, *sign) == 2
    assert license_file.read_bytes() == first


def test_cli_verify_rejects_a_license_for_another_installation(tmp_path, prompts):
    keys = tmp_path / "keys"
    license_file = tmp_path / "license.json"
    assert run(keys, "keygen", "--key-id", KEY_ID) == 0
    sign = [
        "sign", "--customer-id", "c1", "--app-id", APP_ID, "--installation-id", INSTALLATION,
        "--days", "30", "--output", str(license_file),
    ]  # fmt: skip
    assert run(keys, *sign) == 0

    verify = ["verify", "--license", str(license_file), "--installation-id", "someone-else"]
    assert run(keys, *verify) == 1


def test_cli_distrust_needs_explicit_confirmation(tmp_path, prompts):
    keys = tmp_path / "keys"
    assert run(keys, "keygen", "--key-id", KEY_ID) == 0
    assert run(keys, "set-status", "--key-id", KEY_ID, "--status", "distrusted") == 2
    assert Keystore(keys).record(KEY_ID).status == "active"
    assert (
        run(keys, "set-status", "--key-id", KEY_ID, "--status", "distrusted", "--confirm-distrust")
        == 0
    )
    assert Keystore(keys).record(KEY_ID).status == "distrusted"
