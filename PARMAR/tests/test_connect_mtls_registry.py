from datetime import datetime, timedelta, timezone
import hashlib
import os

import pytest

from PARMAR.connect.client_auth import VerifiedClientIdentity
from PARMAR.connect.mtls_registry import SQLiteMTLSClientRegistry


IDENTITY = VerifiedClientIdentity("client-lifecycle-1", "Lifecycle Client")
CERT_A = b"certificate DER A"
CERT_B = b"certificate DER B"
NOW = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)


def registry(tmp_path):
    return SQLiteMTLSClientRegistry(tmp_path / "private" / "mtls.sqlite3")


def test_registration_persists_and_resolves_only_active_certificate(tmp_path):
    store = registry(tmp_path)
    record = store.register(certificate_der=CERT_A, identity=IDENTITY, now=NOW)
    reopened = SQLiteMTLSClientRegistry(store.database_path)
    assert record.fingerprint == hashlib.sha256(CERT_A).hexdigest()
    assert reopened.resolve_fingerprint(record.fingerprint, now=NOW) == IDENTITY
    assert os.stat(store.database_path).st_mode & 0o777 == 0o600


def test_registration_rejects_duplicate_certificate_and_invalid_identity(tmp_path):
    store = registry(tmp_path)
    store.register(certificate_der=CERT_A, identity=IDENTITY, now=NOW)
    with pytest.raises(Exception):
        store.register(certificate_der=CERT_A, identity=IDENTITY, now=NOW)
    with pytest.raises(TypeError):
        store.register(certificate_der=CERT_B, identity={"client_id": "spoof"}, now=NOW)


@pytest.mark.parametrize("ttl_days", [0, -1, 398, True, 1.5])
def test_registration_rejects_unsafe_lifetime(tmp_path, ttl_days):
    with pytest.raises(ValueError):
        registry(tmp_path).register(
            certificate_der=CERT_A, identity=IDENTITY, ttl_days=ttl_days, now=NOW
        )


def test_expired_certificate_is_denied_and_marked_terminal(tmp_path):
    store = registry(tmp_path)
    record = store.register(certificate_der=CERT_A, identity=IDENTITY, ttl_days=1, now=NOW)
    assert store.resolve_fingerprint(record.fingerprint, now=NOW + timedelta(days=1)) is None
    assert store.list_for_client(client_id=IDENTITY.client_id)[0].status == "expired"


def test_revocation_is_immediate_idempotent_and_persistent(tmp_path):
    store = registry(tmp_path)
    record = store.register(certificate_der=CERT_A, identity=IDENTITY, now=NOW)
    assert store.revoke(fingerprint=record.fingerprint, now=NOW + timedelta(minutes=1))
    assert not store.revoke(fingerprint=record.fingerprint, now=NOW + timedelta(minutes=2))
    assert SQLiteMTLSClientRegistry(store.database_path).resolve_fingerprint(
        record.fingerprint, now=NOW + timedelta(minutes=2)
    ) is None


def test_rotation_atomically_revokes_old_certificate_and_keeps_identity_binding(tmp_path):
    store = registry(tmp_path)
    old = store.register(certificate_der=CERT_A, identity=IDENTITY, now=NOW)
    new = store.rotate(
        old_fingerprint=old.fingerprint,
        new_certificate_der=CERT_B,
        identity=IDENTITY,
        now=NOW + timedelta(minutes=1),
    )
    assert new.rotated_from == old.fingerprint
    assert store.resolve_fingerprint(old.fingerprint, now=NOW + timedelta(minutes=2)) is None
    assert store.resolve_fingerprint(new.fingerprint, now=NOW + timedelta(minutes=2)) == IDENTITY
    history = store.list_for_client(client_id=IDENTITY.client_id)
    assert {item.status for item in history} == {"active", "revoked"}


def test_rotation_cannot_change_client_identity_or_reuse_same_certificate(tmp_path):
    store = registry(tmp_path)
    old = store.register(certificate_der=CERT_A, identity=IDENTITY, now=NOW)
    different = VerifiedClientIdentity("different-client", "Different Client")
    with pytest.raises(PermissionError):
        store.rotate(
            old_fingerprint=old.fingerprint,
            new_certificate_der=CERT_B,
            identity=different,
            now=NOW + timedelta(minutes=1),
        )
    with pytest.raises(ValueError):
        store.rotate(
            old_fingerprint=old.fingerprint,
            new_certificate_der=CERT_A,
            identity=IDENTITY,
            now=NOW + timedelta(minutes=1),
        )
    assert store.resolve_fingerprint(old.fingerprint, now=NOW) == IDENTITY


def test_rotation_rejects_expired_or_revoked_source_certificate(tmp_path):
    store = registry(tmp_path)
    old = store.register(certificate_der=CERT_A, identity=IDENTITY, ttl_days=1, now=NOW)
    with pytest.raises(PermissionError):
        store.rotate(
            old_fingerprint=old.fingerprint,
            new_certificate_der=CERT_B,
            identity=IDENTITY,
            now=NOW + timedelta(days=1),
        )


def test_registry_rejects_naive_time_and_malformed_certificate_inputs(tmp_path):
    store = registry(tmp_path)
    with pytest.raises(ValueError):
        store.register(
            certificate_der=CERT_A,
            identity=IDENTITY,
            now=datetime(2026, 12, 12),
        )
    with pytest.raises(ValueError):
        store.fingerprint(b"")
    with pytest.raises(ValueError):
        store.fingerprint(b"x" * 65537)


def test_registry_rejects_non_private_directory_and_symlink_database(tmp_path):
    parent = tmp_path / "not-private"
    parent.mkdir(mode=0o700)
    os.chmod(parent, 0o755)
    with pytest.raises(ValueError):
        SQLiteMTLSClientRegistry(parent / "db.sqlite3")

    secure = tmp_path / "secure"
    secure.mkdir(mode=0o700)
    target = secure / "target.sqlite3"
    target.write_bytes(b"")
    link = secure / "link.sqlite3"
    link.symlink_to(target)
    with pytest.raises(ValueError):
        SQLiteMTLSClientRegistry(link)
