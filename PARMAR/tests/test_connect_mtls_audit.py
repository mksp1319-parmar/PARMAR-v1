from datetime import datetime, timedelta, timezone
import sqlite3

import pytest

from PARMAR.connect.client_auth import VerifiedClientIdentity
from PARMAR.connect.mtls_registry import SQLiteMTLSClientRegistry


IDENTITY = VerifiedClientIdentity("audit-client", "Audit Test Client")
CERT_A = b"private test DER material A"
CERT_B = b"private test DER material B"
NOW = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)


def store(tmp_path):
    return SQLiteMTLSClientRegistry(tmp_path / "private" / "mtls.sqlite3")


def test_registration_revocation_and_rotation_append_ordered_audit_events(tmp_path):
    registry = store(tmp_path)
    first = registry.register(certificate_der=CERT_A, identity=IDENTITY, now=NOW)
    assert registry.verify_audit_chain()
    second = registry.rotate(
        old_fingerprint=first.fingerprint,
        new_certificate_der=CERT_B,
        identity=IDENTITY,
        now=NOW + timedelta(minutes=1),
    )
    assert registry.revoke(fingerprint=second.fingerprint, now=NOW + timedelta(minutes=2))
    events = registry.list_audit_events(limit=20)
    assert [event.event_type for event in events] == [
        "certificate_registered",
        "certificate_rotated_out",
        "certificate_rotated_in",
        "certificate_revoked",
    ]
    assert [event.sequence for event in events] == [1, 2, 3, 4]
    assert all(events[i].previous_hash == events[i - 1].event_hash for i in range(1, len(events)))
    assert registry.verify_audit_chain()


def test_expiry_is_recorded_once_when_certificate_is_first_resolved_as_expired(tmp_path):
    registry = store(tmp_path)
    record = registry.register(certificate_der=CERT_A, identity=IDENTITY, ttl_days=1, now=NOW)
    assert registry.resolve_fingerprint(record.fingerprint, now=NOW + timedelta(days=1)) is None
    assert registry.resolve_fingerprint(record.fingerprint, now=NOW + timedelta(days=2)) is None
    assert [event.event_type for event in registry.list_audit_events()] == [
        "certificate_registered",
        "certificate_expired",
    ]
    assert registry.verify_audit_chain()


def test_audit_event_details_are_immutable_and_contain_no_certificate_or_private_key(tmp_path):
    registry = store(tmp_path)
    registry.register(certificate_der=CERT_A, identity=IDENTITY, now=NOW)
    event = registry.list_audit_events()[0]
    with pytest.raises(TypeError):
        event.details["secret"] = "should-not-work"
    with open(registry.database_path, "rb") as handle:
        raw_db = handle.read()
    assert CERT_A not in raw_db
    assert b"PRIVATE KEY" not in raw_db
    assert "certificate_der" not in event.details


def test_audit_chain_detects_event_tampering(tmp_path):
    registry = store(tmp_path)
    registry.register(certificate_der=CERT_A, identity=IDENTITY, now=NOW)
    assert registry.verify_audit_chain()
    with sqlite3.connect(registry.database_path) as db:
        db.execute(
            "UPDATE connect_mtls_audit SET details_json=? WHERE sequence=1",
            ('{"expires_at":"2099-01-01T00:00:00+00:00"}',),
        )
    assert not registry.verify_audit_chain()


def test_audit_chain_detects_deleted_middle_event(tmp_path):
    registry = store(tmp_path)
    registry.register(certificate_der=CERT_A, identity=IDENTITY, now=NOW)
    registry.register(certificate_der=CERT_B, identity=IDENTITY, now=NOW)
    with sqlite3.connect(registry.database_path) as db:
        db.execute("DELETE FROM connect_mtls_audit WHERE sequence=1")
    assert not registry.verify_audit_chain()


@pytest.mark.parametrize("limit", [0, -1, 1001, True, 1.5])
def test_audit_query_rejects_invalid_limits(tmp_path, limit):
    with pytest.raises(ValueError):
        store(tmp_path).list_audit_events(limit=limit)
