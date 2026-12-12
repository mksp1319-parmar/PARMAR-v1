from dataclasses import replace
from datetime import datetime, timezone

import pytest

from PARMAR.connect.client_auth import VerifiedClientIdentity
from PARMAR.connect.mtls_registry import AuditAnchor, SQLiteMTLSClientRegistry

NOW = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)
IDENTITY = VerifiedClientIdentity("anchor-client", "Anchor Client")
CERT = b"anchor test certificate"


class MemoryAppendOnlyAnchorStore:
    """Test double only; not an independent production anchor service."""
    def __init__(self):
        self._anchor = None

    def publish(self, anchor):
        if self._anchor is not None:
            if anchor.sequence < self._anchor.sequence:
                raise ValueError("anchor rollback rejected")
            if anchor.sequence == self._anchor.sequence:
                if anchor.event_hash != self._anchor.event_hash:
                    raise ValueError("anchor equivocation rejected")
                return
        self._anchor = anchor

    def latest(self):
        return self._anchor


def registry(tmp_path):
    return SQLiteMTLSClientRegistry(tmp_path / "private" / "mtls.sqlite3")


def test_publish_and_verify_external_anchor(tmp_path):
    r = registry(tmp_path)
    r.register(certificate_der=CERT, identity=IDENTITY, now=NOW)
    remote = MemoryAppendOnlyAnchorStore()
    published = r.publish_audit_anchor(remote, source_id="parmar-mtls-prod", now=NOW)
    assert published.sequence == 1
    result = r.verify_audit_anchor(remote)
    assert result.matches and result.reason == "verified"
    assert result.unanchored_events == 0


def test_new_local_events_are_reported_as_unanchored(tmp_path):
    r = registry(tmp_path)
    r.register(certificate_der=CERT, identity=IDENTITY, now=NOW)
    remote = MemoryAppendOnlyAnchorStore()
    r.publish_audit_anchor(remote, source_id="parmar-mtls-prod", now=NOW)
    r.revoke(fingerprint=r.fingerprint(CERT), now=NOW)
    result = r.verify_audit_anchor(remote)
    assert result.matches
    assert result.reason == "verified_with_unanchored_tail"
    assert result.unanchored_events == 1


def test_external_anchor_detects_local_tail_truncation(tmp_path):
    r = registry(tmp_path)
    r.register(certificate_der=CERT, identity=IDENTITY, now=NOW)
    remote = MemoryAppendOnlyAnchorStore()
    r.publish_audit_anchor(remote, source_id="parmar-mtls-prod", now=NOW)
    with r._connect() as db:
        db.execute("DELETE FROM connect_mtls_audit WHERE sequence=1")
    result = r.verify_audit_anchor(remote)
    assert not result.matches
    assert result.reason == "local_audit_truncated_before_anchor"


def test_external_anchor_detects_rewritten_anchored_event(tmp_path):
    r = registry(tmp_path)
    r.register(certificate_der=CERT, identity=IDENTITY, now=NOW)
    remote = MemoryAppendOnlyAnchorStore()
    r.publish_audit_anchor(remote, source_id="parmar-mtls-prod", now=NOW)
    with r._connect() as db:
        db.execute("UPDATE connect_mtls_audit SET event_hash=? WHERE sequence=1", ("f" * 64,))
    result = r.verify_audit_anchor(remote)
    assert not result.matches
    assert result.reason == "local_hash_chain_invalid"


def test_publish_rejects_remote_rollback_and_equivocation(tmp_path):
    r = registry(tmp_path)
    r.register(certificate_der=CERT, identity=IDENTITY, now=NOW)
    remote = MemoryAppendOnlyAnchorStore()
    r.publish_audit_anchor(remote, source_id="parmar-mtls-prod", now=NOW)
    with pytest.raises(ValueError):
        remote.publish(AuditAnchor(0, "0" * 64, NOW, "parmar-mtls-prod"))
    with pytest.raises(ValueError):
        remote.publish(replace(remote.latest(), event_hash="e" * 64))


def test_missing_anchor_is_explicitly_unverified(tmp_path):
    result = registry(tmp_path).verify_audit_anchor(MemoryAppendOnlyAnchorStore())
    assert not result.matches and result.reason == "no_external_anchor"


def test_invalid_anchor_metadata_is_rejected(tmp_path):
    r = registry(tmp_path)
    remote = MemoryAppendOnlyAnchorStore()
    remote._anchor = AuditAnchor(-1, "x" * 64, NOW, "parmar")
    with pytest.raises(ValueError):
        r.verify_audit_anchor(remote)

def test_external_anchor_verification_checks_entire_prefix_chain(tmp_path):
    r = registry(tmp_path)
    r.register(certificate_der=CERT, identity=IDENTITY, now=NOW)
    r.revoke(fingerprint=r.fingerprint(CERT), now=NOW)
    remote = MemoryAppendOnlyAnchorStore()
    r.publish_audit_anchor(remote, source_id="parmar-mtls-prod", now=NOW)
    with r._connect() as db:
        db.execute(
            "UPDATE connect_mtls_audit SET details_json=? WHERE sequence=1",
            ('{"expires_at":"2099-01-01T00:00:00+00:00"}',),
        )
    result = r.verify_audit_anchor(remote)
    assert not result.matches
    assert result.reason == "local_hash_chain_invalid"
