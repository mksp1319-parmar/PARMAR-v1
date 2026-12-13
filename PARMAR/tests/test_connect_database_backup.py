import hashlib
import hmac
import json
import sqlite3
import stat
import threading
from datetime import datetime, timedelta, timezone

import pytest

from PARMAR.connect.sqlite_invitations import SQLiteInvitationRegistry


def test_backup_is_consistent_private_and_preserves_persisted_records(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    created = registry.create(owner_id="owner-1", scopes={"connect.tools.read"})
    backup = registry.backup_database(tmp_path / "backups" / "connect-backup.sqlite3")

    assert backup.is_file()
    assert stat.S_IMODE(backup.stat().st_mode) == 0o600
    SQLiteInvitationRegistry.validate_database_backup(backup)

    with sqlite3.connect(backup) as db:
        row = db.execute(
            "SELECT owner_id, token_digest, status FROM connect_invitations WHERE invitation_id=?",
            (created.invitation_id,),
        ).fetchone()
    assert row is not None
    assert row[0] == "owner-1"
    assert row[1] != created.token
    assert row[2] == "pending"


def test_backup_refuses_to_overwrite_existing_destination(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    destination = tmp_path / "backups" / "existing.sqlite3"
    destination.parent.mkdir(mode=0o700)
    destination.write_bytes(b"preserve-existing-file")

    with pytest.raises(FileExistsError):
        registry.backup_database(destination)
    assert destination.read_bytes() == b"preserve-existing-file"


def test_backup_validation_rejects_non_private_file(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    backup = registry.backup_database(tmp_path / "backups" / "connect-backup.sqlite3")
    backup.chmod(0o644)

    with pytest.raises(ValueError, match="permissions must be private"):
        SQLiteInvitationRegistry.validate_database_backup(backup)


def test_backup_validation_rejects_incomplete_sqlite_schema(tmp_path):
    incomplete = tmp_path / "incomplete.sqlite3"
    with sqlite3.connect(incomplete) as db:
        db.execute("CREATE TABLE unrelated (id INTEGER PRIMARY KEY)")
    incomplete.chmod(0o600)

    with pytest.raises(sqlite3.DatabaseError, match="schema is incomplete"):
        SQLiteInvitationRegistry.validate_database_backup(incomplete)


def test_restore_publishes_validated_snapshot_to_new_path(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    created = registry.create(owner_id="owner-restore", scopes={"connect.tools.read"})
    backup = registry.backup_database(tmp_path / "backups" / "snapshot.sqlite3")

    restored = SQLiteInvitationRegistry.restore_database(
        backup, tmp_path / "restore" / "restored.sqlite3"
    )

    assert restored.is_file()
    assert stat.S_IMODE(restored.stat().st_mode) == 0o600
    SQLiteInvitationRegistry.validate_database_backup(restored)
    with sqlite3.connect(restored) as db:
        row = db.execute(
            "SELECT owner_id, token_digest FROM connect_invitations WHERE invitation_id=?",
            (created.invitation_id,),
        ).fetchone()
    assert row is not None
    assert row[0] == "owner-restore"
    assert row[1] != created.token
    registry.verify_database_integrity()


def test_restore_never_overwrites_existing_destination(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    backup = registry.backup_database(tmp_path / "backups" / "snapshot.sqlite3")
    destination = tmp_path / "restore" / "existing.sqlite3"
    destination.parent.mkdir(mode=0o700)
    destination.write_bytes(b"keep-this-file")

    with pytest.raises(FileExistsError):
        SQLiteInvitationRegistry.restore_database(backup, destination)
    assert destination.read_bytes() == b"keep-this-file"


def test_restore_rejects_backup_as_its_own_destination(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    backup = registry.backup_database(tmp_path / "backups" / "snapshot.sqlite3")

    with pytest.raises(ValueError, match="must differ"):
        SQLiteInvitationRegistry.restore_database(backup, backup)


def test_restore_rejects_invalid_backup_without_creating_destination(tmp_path):
    invalid = tmp_path / "invalid.sqlite3"
    invalid.write_bytes(b"not-a-database")
    invalid.chmod(0o600)
    destination = tmp_path / "restore" / "restored.sqlite3"

    with pytest.raises(sqlite3.DatabaseError):
        SQLiteInvitationRegistry.restore_database(invalid, destination)
    assert not destination.exists()


def test_backup_evidence_contains_hash_and_non_secret_integrity_metadata(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    created = registry.create(owner_id="owner-evidence", scopes={"connect.tools.read"})
    backup = registry.backup_database(tmp_path / "backups" / "evidence.sqlite3")

    evidence = SQLiteInvitationRegistry.database_backup_evidence(backup)

    assert evidence["format"] == "parmar-connect-sqlite-backup-v1"
    assert len(evidence["sha256"]) == 64
    assert evidence["size_bytes"] == backup.stat().st_size
    assert evidence["integrity"] == "ok"
    assert evidence["foreign_keys"] == "ok"
    assert "connect_invitations" in evidence["tables"]
    assert "token_digest" not in str(evidence)
    assert created.token not in str(evidence)


def test_backup_evidence_verification_accepts_matching_retained_baseline(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    registry.create(owner_id="owner-baseline", scopes={"connect.tools.read"})
    backup = registry.backup_database(tmp_path / "backups" / "baseline.sqlite3")
    evidence = SQLiteInvitationRegistry.database_backup_evidence(backup)

    assert SQLiteInvitationRegistry.verify_database_backup_evidence(backup, evidence)


def test_backup_evidence_verification_detects_digest_tampering(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    registry.create(owner_id="owner-tamper", scopes={"connect.tools.read"})
    backup = registry.backup_database(tmp_path / "backups" / "tamper.sqlite3")
    evidence = SQLiteInvitationRegistry.database_backup_evidence(backup)
    evidence["sha256"] = "0" * 64

    with pytest.raises(ValueError, match="SHA-256 evidence mismatch"):
        SQLiteInvitationRegistry.verify_database_backup_evidence(backup, evidence)


def test_backup_evidence_verification_detects_metadata_mismatch(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    backup = registry.backup_database(tmp_path / "backups" / "metadata.sqlite3")
    evidence = SQLiteInvitationRegistry.database_backup_evidence(backup)
    evidence["schema_version"] = int(evidence["schema_version"]) + 1

    with pytest.raises(ValueError, match="schema_version"):
        SQLiteInvitationRegistry.verify_database_backup_evidence(backup, evidence)


def test_backup_evidence_verification_rejects_unexpected_manifest_fields(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    backup = registry.backup_database(tmp_path / "backups" / "manifest.sqlite3")
    evidence = SQLiteInvitationRegistry.database_backup_evidence(backup)
    evidence["secret"] = "must-not-be-accepted"

    with pytest.raises(ValueError, match="fields are incomplete or unexpected"):
        SQLiteInvitationRegistry.verify_database_backup_evidence(backup, evidence)


def test_signed_backup_manifest_verifies_with_caller_supplied_key(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    registry.create(owner_id="owner-signed", scopes={"connect.tools.read"})
    backup = registry.backup_database(tmp_path / "backups" / "signed.sqlite3")
    key = b"K" * 32

    manifest = SQLiteInvitationRegistry.sign_database_backup_evidence(
        backup, key, "operator-key-2026-01"
    )

    assert manifest["format"] == "parmar-connect-signed-backup-manifest-v1"
    assert manifest["signature"]["algorithm"] == "hmac-sha256"
    assert SQLiteInvitationRegistry.verify_signed_database_backup_manifest(
        backup, manifest, key, "operator-key-2026-01"
    )


def test_signed_backup_manifest_rejects_modified_signature(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    backup = registry.backup_database(tmp_path / "backups" / "signed-tamper.sqlite3")
    key = b"S" * 32
    manifest = SQLiteInvitationRegistry.sign_database_backup_evidence(
        backup, key, "key-a"
    )
    manifest["signature"]["value"] = "0" * 64

    with pytest.raises(ValueError, match="signature verification failed"):
        SQLiteInvitationRegistry.verify_signed_database_backup_manifest(
            backup, manifest, key, "key-a"
        )


def test_signed_backup_manifest_rejects_wrong_key_and_key_id(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    backup = registry.backup_database(tmp_path / "backups" / "signed-key.sqlite3")
    manifest = SQLiteInvitationRegistry.sign_database_backup_evidence(
        backup, b"A" * 32, "active-key"
    )

    with pytest.raises(ValueError, match="key ID mismatch"):
        SQLiteInvitationRegistry.verify_signed_database_backup_manifest(
            backup, manifest, b"A" * 32, "retired-key"
        )
    with pytest.raises(ValueError, match="signature verification failed"):
        SQLiteInvitationRegistry.verify_signed_database_backup_manifest(
            backup, manifest, b"B" * 32, "active-key"
        )


def test_signed_backup_manifest_requires_strong_caller_key(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    backup = registry.backup_database(tmp_path / "backups" / "weak-key.sqlite3")

    with pytest.raises(ValueError, match="at least 32 bytes"):
        SQLiteInvitationRegistry.sign_database_backup_evidence(
            backup, b"short", "weak-key"
        )


def test_backup_signing_key_registration_stores_metadata_not_key_material(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    record = registry.register_backup_signing_key("key-2026-a")

    assert record["status"] == "active"
    assert registry.get_backup_signing_key_status("key-2026-a") == record
    with sqlite3.connect(registry.database_path) as db:
        columns = {
            row[1] for row in db.execute("PRAGMA table_info(connect_backup_signing_keys)")
        }
    assert "key_material" not in columns
    assert "secret" not in columns


def test_backup_signing_key_rotation_is_atomic_and_preserves_history(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    registry.register_backup_signing_key("key-old")
    result = registry.rotate_backup_signing_key("key-new")

    assert result["retired_key_id"] == "key-old"
    assert result["active_key_id"] == "key-new"
    assert registry.get_backup_signing_key_status("key-old")["status"] == "retired"
    assert registry.get_backup_signing_key_status("key-new")["status"] == "active"


def test_backup_signing_key_rotation_rejects_duplicate_or_missing_active_key(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    with pytest.raises(ValueError, match="No active"):
        registry.rotate_backup_signing_key("key-new")

    registry.register_backup_signing_key("key-a")
    with pytest.raises(ValueError, match="already exists"):
        registry.rotate_backup_signing_key("key-a")
    assert registry.get_backup_signing_key_status("key-a")["status"] == "active"


def test_historical_backup_manifest_verifies_with_retired_key(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    backup = registry.backup_database(tmp_path / "backups" / "historical.sqlite3")
    key = b"H" * 32
    registry.register_backup_signing_key("historic-key")
    manifest = SQLiteInvitationRegistry.sign_database_backup_evidence(
        backup, key, "historic-key"
    )
    registry.rotate_backup_signing_key("replacement-key")

    assert registry.verify_historical_backup_manifest(backup, manifest, key)
    assert registry.get_backup_signing_key_status("historic-key")["status"] == "retired"


def test_revoked_backup_signing_key_is_rejected_for_historical_verification(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    backup = registry.backup_database(tmp_path / "backups" / "revoked.sqlite3")
    key = b"R" * 32
    registry.register_backup_signing_key("revoked-key")
    manifest = SQLiteInvitationRegistry.sign_database_backup_evidence(
        backup, key, "revoked-key"
    )
    assert registry.revoke_backup_signing_key("revoked-key")
    assert registry.revoke_backup_signing_key("revoked-key")

    with pytest.raises(ValueError, match="unknown or revoked"):
        registry.verify_historical_backup_manifest(backup, manifest, key)
    assert registry.get_backup_signing_key_status("revoked-key")["status"] == "revoked"


def test_backup_key_lifecycle_events_form_verifiable_hash_chain(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    registry.register_backup_signing_key("audit-old")
    registry.rotate_backup_signing_key("audit-new")
    assert registry.revoke_backup_signing_key("audit-old")

    assert registry.verify_backup_key_audit_chain()
    events = registry.list_backup_key_audit_events()
    assert [event["event_type"] for event in events] == [
        "key_revoked", "key_rotated_in", "key_rotated_out", "key_registered"
    ]
    assert all(len(event["event_hash"]) == 64 for event in events)


def test_backup_key_audit_chain_detects_event_tampering(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    registry.register_backup_signing_key("audit-tamper")
    with sqlite3.connect(registry.database_path) as db:
        db.execute(
            "UPDATE connect_backup_key_events SET details_json=? WHERE event_id=1",
            ('{"changed":true}',),
        )

    with pytest.raises(sqlite3.DatabaseError, match="audit chain integrity failure"):
        registry.verify_backup_key_audit_chain()


def test_backup_key_compromise_response_revokes_and_replaces_atomically(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    registry.register_backup_signing_key("compromised-key")
    result = registry.respond_to_backup_key_compromise(
        "compromised-key", "emergency-replacement"
    )

    assert result["status"] == "replacement_active"
    assert registry.get_backup_signing_key_status("compromised-key")["status"] == "revoked"
    assert registry.get_backup_signing_key_status("emergency-replacement")["status"] == "active"
    assert registry.verify_backup_key_audit_chain()


def test_registered_signing_and_historical_verification_are_audited(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    backup = registry.backup_database(tmp_path / "backups" / "audited.sqlite3")
    key = b"V" * 32
    registry.register_backup_signing_key("audit-signing-key")
    manifest = registry.sign_registered_backup_manifest(
        backup, key, "audit-signing-key"
    )
    assert registry.verify_historical_backup_manifest(backup, manifest, key)

    events = registry.list_backup_key_audit_events()
    assert events[0]["event_type"] == "backup_manifest_verification_verified"
    assert events[1]["event_type"] == "backup_manifest_signed"
    assert registry.verify_backup_key_audit_chain()


def test_backup_audit_event_listing_has_bounded_limit(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    with pytest.raises(ValueError, match="between 1 and 1000"):
        registry.list_backup_key_audit_events(limit=1001)

def test_backup_key_audit_checkpoint_verifies_empty_and_populated_prefix(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    empty = registry.create_backup_key_audit_checkpoint()
    assert empty["event_count"] == 0
    assert registry.verify_backup_key_audit_checkpoint(empty)

    registry.register_backup_signing_key("checkpoint-key")
    checkpoint = registry.create_backup_key_audit_checkpoint()
    assert checkpoint["event_count"] == 1
    assert registry.verify_backup_key_audit_checkpoint(checkpoint)


def test_backup_key_audit_checkpoint_remains_valid_after_later_appends(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    registry.register_backup_signing_key("checkpoint-first")
    checkpoint = registry.create_backup_key_audit_checkpoint()
    registry.rotate_backup_signing_key("checkpoint-second")

    assert registry.verify_backup_key_audit_checkpoint(checkpoint)
    assert registry.verify_backup_key_audit_chain()


def test_backup_key_audit_checkpoint_detects_tampered_anchored_prefix(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    registry.register_backup_signing_key("checkpoint-tamper")
    checkpoint = registry.create_backup_key_audit_checkpoint()
    with sqlite3.connect(registry.database_path) as db:
        db.execute(
            "UPDATE connect_backup_key_events SET details_json=? WHERE event_id=1",
            ('{"tampered":true}',),
        )

    with pytest.raises(sqlite3.DatabaseError, match="checkpoint chain mismatch"):
        registry.verify_backup_key_audit_checkpoint(checkpoint)


def test_backup_key_audit_checkpoint_rejects_modified_or_malformed_checkpoint(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    registry.register_backup_signing_key("checkpoint-invalid")
    checkpoint = registry.create_backup_key_audit_checkpoint()

    modified = dict(checkpoint)
    modified["head_hash"] = "f" * 64
    with pytest.raises(ValueError, match="digest mismatch"):
        registry.verify_backup_key_audit_checkpoint(modified)

    malformed = dict(checkpoint)
    malformed["unexpected"] = "field"
    with pytest.raises(ValueError, match="shape is invalid"):
        registry.verify_backup_key_audit_checkpoint(malformed)


_RECEIPT_KEY = b"connect-test-receipt-key-material-32-bytes"


def _signed_test_receipt(receipt, key=_RECEIPT_KEY):
    payload = {k: receipt[k] for k in ("receipt_id", "checkpoint_sha256", "idempotency_key", "key_id")}
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii")
    receipt["signature"] = hmac.new(key, canonical, hashlib.sha256).hexdigest()
    return receipt


class _CheckpointSink:
    def __init__(self, *, fail=False, bad_receipt=False, bad_signature=False):
        self.fail, self.bad_receipt, self.bad_signature = fail, bad_receipt, bad_signature
        self.calls = []

    def store_checkpoint(self, checkpoint, *, idempotency_key):
        self.calls.append((checkpoint, idempotency_key))
        if self.fail:
            raise OSError("private transport detail")
        receipt = {
            "receipt_id": "receipt-001",
            "checkpoint_sha256": "0" * 64 if self.bad_receipt else idempotency_key,
            "idempotency_key": idempotency_key,
            "key_id": "sink-key-01",
        }
        _signed_test_receipt(receipt)
        if self.bad_signature:
            receipt["signature"] = "0" * 64
        return receipt


def _deliver_checkpoint(registry, digest, sink):
    return registry.deliver_backup_key_audit_checkpoint(
        digest, sink, receipt_key=_RECEIPT_KEY, receipt_key_id="sink-key-01"
    )


def test_checkpoint_outbox_enqueue_is_idempotent_and_does_not_call_network(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    registry.register_backup_signing_key("outbox-key")
    first = registry.enqueue_backup_key_audit_checkpoint()
    second = registry.enqueue_backup_key_audit_checkpoint()

    assert first["checkpoint_sha256"] == second["checkpoint_sha256"]
    assert first["status"] == "pending"
    assert second["attempts"] == 0
    assert len(registry.list_backup_key_audit_checkpoint_outbox()) == 1


def test_checkpoint_delivery_acknowledges_and_is_idempotent(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    registry.register_backup_signing_key("delivery-key")
    item = registry.enqueue_backup_key_audit_checkpoint()
    sink = _CheckpointSink()

    result = _deliver_checkpoint(registry, item["checkpoint_sha256"], sink)
    again = registry.deliver_backup_key_audit_checkpoint(item["checkpoint_sha256"], sink)

    assert result["status"] == "acknowledged"
    assert again["status"] == "acknowledged"
    assert result["receipt_id"] == "receipt-001"
    assert len(sink.calls) == 1


def test_checkpoint_delivery_failure_is_retryable_without_leaking_exception(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    registry.register_backup_signing_key("retry-key")
    item = registry.enqueue_backup_key_audit_checkpoint()
    failed = _deliver_checkpoint(registry, item["checkpoint_sha256"], _CheckpointSink(fail=True))
    assert failed == {
        "status": "pending",
        "checkpoint_sha256": item["checkpoint_sha256"],
        "error_code": "transport_error",
    }
    retry = _deliver_checkpoint(registry, item["checkpoint_sha256"], _CheckpointSink())
    assert retry["status"] == "acknowledged"
    record = registry.list_backup_key_audit_checkpoint_outbox()[0]
    assert record["attempts"] == 2
    assert record["last_error_code"] is None


def test_checkpoint_delivery_rejects_bad_receipt_and_missing_transport(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    item = registry.enqueue_backup_key_audit_checkpoint()
    result = _deliver_checkpoint(registry, item["checkpoint_sha256"], _CheckpointSink(bad_receipt=True))
    assert result["status"] == "pending"
    assert result["error_code"] == "invalid_receipt"
    with pytest.raises(TypeError, match="store_checkpoint"):
        registry.deliver_backup_key_audit_checkpoint(item["checkpoint_sha256"], object(), receipt_key=_RECEIPT_KEY, receipt_key_id="sink-key-01")


def test_checkpoint_outbox_validates_digest_and_listing_limit(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    with pytest.raises(ValueError, match="digest is invalid"):
        registry.deliver_backup_key_audit_checkpoint("bad", _CheckpointSink(), receipt_key=_RECEIPT_KEY, receipt_key_id="sink-key-01")
    with pytest.raises(ValueError, match="between 1 and 500"):
        registry.list_backup_key_audit_checkpoint_outbox(limit=501)


def test_checkpoint_delivery_rejects_unsigned_or_forged_receipts(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    item = registry.enqueue_backup_key_audit_checkpoint()
    result = _deliver_checkpoint(registry, item["checkpoint_sha256"], _CheckpointSink(bad_signature=True))
    assert result["status"] == "pending"
    assert result["error_code"] == "invalid_receipt"


def test_checkpoint_delivery_requires_strong_receipt_key(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    item = registry.enqueue_backup_key_audit_checkpoint()
    with pytest.raises(ValueError, match="at least 32 bytes"):
        registry.deliver_backup_key_audit_checkpoint(
            item["checkpoint_sha256"], _CheckpointSink(),
            receipt_key=b"weak", receipt_key_id="sink-key-01",
        )


def test_checkpoint_delivery_claim_blocks_concurrent_duplicate_call(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    item = registry.enqueue_backup_key_audit_checkpoint()
    entered = threading.Event()
    release = threading.Event()

    class BlockingSink(_CheckpointSink):
        def store_checkpoint(self, checkpoint, *, idempotency_key):
            entered.set()
            assert release.wait(5)
            return super().store_checkpoint(checkpoint, idempotency_key=idempotency_key)

    sink = BlockingSink()
    results = []
    worker = threading.Thread(target=lambda: results.append(
        _deliver_checkpoint(registry, item["checkpoint_sha256"], sink)
    ))
    worker.start()
    assert entered.wait(5)
    concurrent = _deliver_checkpoint(registry, item["checkpoint_sha256"], _CheckpointSink())
    assert concurrent["status"] == "in_progress"
    release.set()
    worker.join(5)
    assert not worker.is_alive()
    assert results[0]["status"] == "acknowledged"
    assert len(sink.calls) == 1


def test_checkpoint_delivery_expired_lease_rejects_stale_worker_ack(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    item = registry.enqueue_backup_key_audit_checkpoint()
    entered = threading.Event()
    release = threading.Event()
    first_results = []

    class SlowSink(_CheckpointSink):
        def store_checkpoint(self, checkpoint, *, idempotency_key):
            entered.set()
            assert release.wait(5)
            return super().store_checkpoint(checkpoint, idempotency_key=idempotency_key)

    worker = threading.Thread(target=lambda: first_results.append(
        _deliver_checkpoint(registry, item["checkpoint_sha256"], SlowSink())
    ))
    worker.start()
    assert entered.wait(5)
    with registry._connect() as db:
        db.execute(
            "UPDATE connect_backup_checkpoint_claims SET lease_expires_at=? WHERE checkpoint_sha256=?",
            ((datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat(), item["checkpoint_sha256"]),
        )
    replacement = _deliver_checkpoint(registry, item["checkpoint_sha256"], _CheckpointSink())
    assert replacement["status"] == "acknowledged"
    release.set()
    worker.join(5)
    assert not worker.is_alive()
    assert first_results[0]["status"] == "stale_worker"
    assert registry.list_backup_key_audit_checkpoint_outbox()[0]["status"] == "acknowledged"


def _make_checkpoint(registry, event_count, head_event_id, head_hash):
    checkpoint = {
        "format": "parmar-connect-backup-audit-checkpoint-v1",
        "event_count": event_count,
        "head_event_id": head_event_id,
        "head_hash": head_hash,
    }
    checkpoint["checkpoint_sha256"] = hashlib.sha256(
        registry._canonical_backup_key_checkpoint_payload(checkpoint)
    ).hexdigest()
    return checkpoint


def test_checkpoint_progress_rejects_older_external_anchor(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    older = _make_checkpoint(registry, 2, 2, "a" * 64)
    newer = _make_checkpoint(registry, 3, 3, "b" * 64)
    with pytest.raises(sqlite3.DatabaseError, match="rollback detected"):
        registry.verify_backup_key_audit_checkpoint_progress(older, newer)


def test_checkpoint_progress_rejects_same_position_fork(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    trusted = _make_checkpoint(registry, 4, 4, "a" * 64)
    forked = _make_checkpoint(registry, 4, 4, "b" * 64)
    with pytest.raises(sqlite3.DatabaseError, match="fork detected"):
        registry.verify_backup_key_audit_checkpoint_progress(forked, trusted)


def test_checkpoint_progress_accepts_identical_and_newer_checkpoints(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    trusted = _make_checkpoint(registry, 2, 2, "a" * 64)
    same = dict(trusted)
    newer = _make_checkpoint(registry, 3, 5, "b" * 64)
    assert registry.verify_backup_key_audit_checkpoint_progress(same, trusted)
    assert registry.verify_backup_key_audit_checkpoint_progress(newer, trusted)


def test_checkpoint_progress_rejects_invalid_digest(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    trusted = _make_checkpoint(registry, 2, 2, "a" * 64)
    invalid = dict(trusted, checkpoint_sha256="0" * 64)
    with pytest.raises(ValueError, match="digest mismatch"):
        registry.verify_backup_key_audit_checkpoint_progress(invalid, trusted)

def test_signed_external_checkpoint_authenticates_and_round_trips(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    registry.register_backup_signing_key("anchor-v1")
    key = b"k" * 32
    signed = registry.sign_backup_key_audit_checkpoint(key, "anchor-v1")
    verified = registry.verify_signed_backup_key_audit_checkpoint(signed, key, "anchor-v1")
    assert verified["checkpoint_sha256"] == signed["checkpoint"]["checkpoint_sha256"]

def test_signed_external_checkpoint_rejects_tampered_head(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    signed = registry.sign_backup_key_audit_checkpoint(b"k" * 32, "anchor-v1")
    changed = dict(signed["checkpoint"], head_hash="f" * 64)
    changed["checkpoint_sha256"] = hashlib.sha256(
        registry._canonical_backup_key_checkpoint_payload(changed)
    ).hexdigest()
    tampered = dict(signed, checkpoint=changed)
    with pytest.raises(ValueError, match="signature mismatch"):
        registry.verify_signed_backup_key_audit_checkpoint(tampered, b"k" * 32, "anchor-v1")

def test_signed_external_checkpoint_rejects_wrong_key_and_key_id(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    signed = registry.sign_backup_key_audit_checkpoint(b"k" * 32, "anchor-v1")
    with pytest.raises(ValueError, match="signature mismatch"):
        registry.verify_signed_backup_key_audit_checkpoint(signed, b"x" * 32, "anchor-v1")
    with pytest.raises(ValueError, match="key ID mismatch"):
        registry.verify_signed_backup_key_audit_checkpoint(signed, b"k" * 32, "anchor-v2")

def test_signed_external_checkpoint_rejects_malformed_shape_and_weak_key(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    with pytest.raises(ValueError, match="at least 32"):
        registry.sign_backup_key_audit_checkpoint(b"short", "anchor-v1")
    signed = registry.sign_backup_key_audit_checkpoint(b"k" * 32, "anchor-v1")
    malformed = dict(signed, unexpected=True)
    with pytest.raises(ValueError, match="shape"):
        registry.verify_signed_backup_key_audit_checkpoint(malformed, b"k" * 32, "anchor-v1")

def test_checkpoint_recovery_verifies_signed_anchor_and_local_continuity(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    registry.register_backup_signing_key("anchor-v1")
    registry.create(owner_id="owner-1", scopes={"connect.tools.read"})
    trusted = registry.sign_backup_key_audit_checkpoint(b"k" * 32, "anchor-v1")
    registry.create(owner_id="owner-2", scopes={"connect.tools.read"})
    candidate = registry.create_backup_key_audit_checkpoint()
    result = registry.verify_backup_key_audit_recovery(candidate, trusted, b"k" * 32, "anchor-v1")
    assert result["status"] == "verified"
    assert result["candidate_event_count"] > trusted["checkpoint"]["event_count"]

def test_checkpoint_recovery_rejects_candidate_older_than_signed_anchor(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    registry.register_backup_signing_key("anchor-v1")
    registry.create(owner_id="owner-1", scopes={"connect.tools.read"})
    candidate = registry.create_backup_key_audit_checkpoint()
    trusted = registry.sign_backup_key_audit_checkpoint(b"k" * 32, "anchor-v1")
    with pytest.raises(sqlite3.DatabaseError, match="rollback detected"):
        registry.verify_backup_key_audit_recovery(candidate, trusted, b"k" * 32, "anchor-v1")

def test_checkpoint_recovery_rejects_signed_anchor_not_in_local_chain(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    foreign = SQLiteInvitationRegistry(tmp_path / "foreign" / "connect.sqlite3")
    foreign.register_backup_signing_key("anchor-v1")
    foreign.create(owner_id="different-owner", scopes={"connect.tools.read"})
    signed_anchor = foreign.sign_backup_key_audit_checkpoint(b"k" * 32, "anchor-v1")
    registry.register_backup_signing_key("local-v1")
    registry.rotate_backup_signing_key("local-v2")
    candidate = registry.create_backup_key_audit_checkpoint()
    with pytest.raises(sqlite3.DatabaseError, match="head mismatch"):
        registry.verify_backup_key_audit_recovery(candidate, signed_anchor, b"k" * 32, "anchor-v1")

def test_recovery_validation_report_authenticates_artifact_and_audit(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    registry.register_backup_signing_key("audit-v1")
    registry.create(owner_id="owner-1", scopes={"connect.tools.read"})
    trusted = registry.sign_backup_key_audit_checkpoint(b"a" * 32, "audit-v1")
    backup = registry.backup_database(tmp_path / "backups" / "connect.sqlite3")
    manifest = SQLiteInvitationRegistry.sign_database_backup_evidence(backup, b"b" * 32, "backup-v1")
    candidate = registry.create_backup_key_audit_checkpoint()
    report = registry.create_recovery_validation_report(
        backup, manifest, b"b" * 32, "backup-v1", trusted, b"a" * 32, "audit-v1", candidate
    )
    assert report["status"] == "validated"
    assert report["restore_performed"] is False
    assert report["live_database_modified"] is False
    assert report["backup"]["sha256"] == manifest["evidence"]["sha256"]
    assert len(report["limitations"]) == 3

def test_recovery_validation_report_rejects_tampered_backup(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    registry.register_backup_signing_key("audit-v1")
    trusted = registry.sign_backup_key_audit_checkpoint(b"a" * 32, "audit-v1")
    backup = registry.backup_database(tmp_path / "backups" / "connect.sqlite3")
    manifest = SQLiteInvitationRegistry.sign_database_backup_evidence(backup, b"b" * 32, "backup-v1")
    with backup.open("ab") as stream:
        stream.write(b"tamper")
    candidate = registry.create_backup_key_audit_checkpoint()
    with pytest.raises(ValueError, match="backup SHA-256 evidence mismatch|quick_check failed"):
        registry.create_recovery_validation_report(
            backup, manifest, b"b" * 32, "backup-v1", trusted, b"a" * 32, "audit-v1", candidate
        )

def test_recovery_validation_report_requires_anchor_inside_backup(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    registry.register_backup_signing_key("audit-v1")
    backup = registry.backup_database(tmp_path / "backups" / "connect.sqlite3")
    manifest = SQLiteInvitationRegistry.sign_database_backup_evidence(backup, b"b" * 32, "backup-v1")
    # This later event is present in the live registry but absent from the backup snapshot.
    registry.rotate_backup_signing_key("audit-v2")
    trusted = registry.sign_backup_key_audit_checkpoint(b"a" * 32, "audit-v1")
    candidate = registry.create_backup_key_audit_checkpoint()
    with pytest.raises(sqlite3.DatabaseError, match="prefix is missing from backup"):
        registry.create_recovery_validation_report(
            backup, manifest, b"b" * 32, "backup-v1", trusted, b"a" * 32, "audit-v1", candidate
        )

def test_recovery_validation_rejects_unsupported_schema_version(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    registry.register_backup_signing_key("audit-v1")
    backup = registry.backup_database(tmp_path / "backups" / "connect.sqlite3")
    with sqlite3.connect(backup) as db:
        db.execute("PRAGMA user_version = 999")
    manifest = SQLiteInvitationRegistry.sign_database_backup_evidence(backup, b"b" * 32, "backup-v1")
    trusted = registry.sign_backup_key_audit_checkpoint(b"a" * 32, "audit-v1")
    candidate = registry.create_backup_key_audit_checkpoint()
    with pytest.raises(sqlite3.DatabaseError, match="schema version 999 is unsupported"):
        registry.create_recovery_validation_report(
            backup, manifest, b"b" * 32, "backup-v1", trusted, b"a" * 32, "audit-v1", candidate
        )

def test_recovery_validation_rejects_missing_audit_table(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    registry.register_backup_signing_key("audit-v1")
    backup = registry.backup_database(tmp_path / "backups" / "connect.sqlite3")
    with sqlite3.connect(backup) as db:
        db.execute("DROP TABLE connect_backup_key_events")
    manifest = SQLiteInvitationRegistry.sign_database_backup_evidence(backup, b"b" * 32, "backup-v1")
    trusted = registry.sign_backup_key_audit_checkpoint(b"a" * 32, "audit-v1")
    candidate = registry.create_backup_key_audit_checkpoint()
    with pytest.raises(sqlite3.DatabaseError, match="missing required tables: connect_backup_key_events"):
        registry.create_recovery_validation_report(
            backup, manifest, b"b" * 32, "backup-v1", trusted, b"a" * 32, "audit-v1", candidate
        )

def test_recovery_validation_accepts_current_schema_profile(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    registry.register_backup_signing_key("audit-v1")
    backup = registry.backup_database(tmp_path / "backups" / "connect.sqlite3")
    manifest = SQLiteInvitationRegistry.sign_database_backup_evidence(backup, b"b" * 32, "backup-v1")
    trusted = registry.sign_backup_key_audit_checkpoint(b"a" * 32, "audit-v1")
    candidate = registry.create_backup_key_audit_checkpoint()
    report = registry.create_recovery_validation_report(
        backup, manifest, b"b" * 32, "backup-v1", trusted, b"a" * 32, "audit-v1", candidate
    )
    assert report["status"] == "validated"
    assert report["audit"]["trusted_checkpoint_in_backup"] is True


def test_recovery_report_includes_schema_inventory_and_compatibility_evidence(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    registry.register_backup_signing_key("audit-v1")
    backup = registry.backup_database(tmp_path / "backups" / "connect.sqlite3")
    manifest = SQLiteInvitationRegistry.sign_database_backup_evidence(backup, b"b" * 32, "backup-v1")
    trusted = registry.sign_backup_key_audit_checkpoint(b"a" * 32, "audit-v1")
    candidate = registry.create_backup_key_audit_checkpoint()

    report = registry.create_recovery_validation_report(
        backup, manifest, b"b" * 32, "backup-v1", trusted, b"a" * 32, "audit-v1", candidate
    )

    schema = report["schema"]
    assert schema["user_version"] == manifest["evidence"]["schema_version"] == 0
    assert schema["application_id"] == manifest["evidence"]["application_id"]
    assert tuple(schema["tables"]) == tuple(manifest["evidence"]["tables"])
    assert schema["required_tables_verified"] is True
    assert schema["required_columns_verified"] is True
    assert schema["compatibility_profile"] == "parmar-connect-recovery-schema-v1"
    assert report["audit"]["trusted_checkpoint_in_backup"] is True
    assert report["restore_performed"] is False
    assert report["live_database_modified"] is False
    assert "not cryptographically bound to rows inside the backup artifact" not in " ".join(report["limitations"])


def test_recovery_report_schema_inventory_is_signed_manifest_inventory(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    registry.register_backup_signing_key("audit-v1")
    backup = registry.backup_database(tmp_path / "backups" / "connect.sqlite3")
    manifest = SQLiteInvitationRegistry.sign_database_backup_evidence(backup, b"b" * 32, "backup-v1")
    trusted = registry.sign_backup_key_audit_checkpoint(b"a" * 32, "audit-v1")
    candidate = registry.create_backup_key_audit_checkpoint()
    manifest["evidence"]["tables"] = ["forged_table"]

    with pytest.raises(ValueError, match="signature"):
        registry.create_recovery_validation_report(
            backup, manifest, b"b" * 32, "backup-v1", trusted, b"a" * 32, "audit-v1", candidate
        )


def test_recovery_report_serialization_is_deterministic_and_signature_verifies(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    registry.register_backup_signing_key("audit-v1")
    backup = registry.backup_database(tmp_path / "backups" / "connect.sqlite3")
    manifest = SQLiteInvitationRegistry.sign_database_backup_evidence(backup, b"b" * 32, "backup-v1")
    trusted = registry.sign_backup_key_audit_checkpoint(b"a" * 32, "audit-v1")
    candidate = registry.create_backup_key_audit_checkpoint()
    report = registry.create_recovery_validation_report(
        backup, manifest, b"b" * 32, "backup-v1", trusted, b"a" * 32, "audit-v1", candidate
    )

    canonical = SQLiteInvitationRegistry.serialize_recovery_validation_report(report)
    assert canonical == SQLiteInvitationRegistry.serialize_recovery_validation_report(dict(reversed(list(report.items()))))
    envelope = SQLiteInvitationRegistry.sign_recovery_validation_report(report, b"r" * 32, "report-v1")
    verified = SQLiteInvitationRegistry.verify_signed_recovery_validation_report(envelope, b"r" * 32, "report-v1")
    assert verified == report


def test_signed_recovery_report_rejects_tampered_report_and_signature(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    registry.register_backup_signing_key("audit-v1")
    backup = registry.backup_database(tmp_path / "backups" / "connect.sqlite3")
    manifest = SQLiteInvitationRegistry.sign_database_backup_evidence(backup, b"b" * 32, "backup-v1")
    trusted = registry.sign_backup_key_audit_checkpoint(b"a" * 32, "audit-v1")
    candidate = registry.create_backup_key_audit_checkpoint()
    report = registry.create_recovery_validation_report(
        backup, manifest, b"b" * 32, "backup-v1", trusted, b"a" * 32, "audit-v1", candidate
    )
    envelope = SQLiteInvitationRegistry.sign_recovery_validation_report(report, b"r" * 32, "report-v1")

    tampered = dict(envelope)
    tampered["report"] = dict(envelope["report"], status="rejected")
    with pytest.raises(ValueError, match="status is not validated"):
        SQLiteInvitationRegistry.verify_signed_recovery_validation_report(tampered, b"r" * 32, "report-v1")

    tampered = dict(envelope, signature="0" * 64)
    with pytest.raises(ValueError, match="signature verification failed"):
        SQLiteInvitationRegistry.verify_signed_recovery_validation_report(tampered, b"r" * 32, "report-v1")


def test_signed_recovery_report_rejects_wrong_key_and_malformed_envelope(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    registry.register_backup_signing_key("audit-v1")
    backup = registry.backup_database(tmp_path / "backups" / "connect.sqlite3")
    manifest = SQLiteInvitationRegistry.sign_database_backup_evidence(backup, b"b" * 32, "backup-v1")
    trusted = registry.sign_backup_key_audit_checkpoint(b"a" * 32, "audit-v1")
    candidate = registry.create_backup_key_audit_checkpoint()
    report = registry.create_recovery_validation_report(
        backup, manifest, b"b" * 32, "backup-v1", trusted, b"a" * 32, "audit-v1", candidate
    )
    envelope = SQLiteInvitationRegistry.sign_recovery_validation_report(report, b"r" * 32, "report-v1")

    with pytest.raises(ValueError, match="signature verification failed"):
        SQLiteInvitationRegistry.verify_signed_recovery_validation_report(envelope, b"x" * 32, "report-v1")
    malformed = dict(envelope, unexpected="field")
    with pytest.raises(ValueError, match="envelope is invalid"):
        SQLiteInvitationRegistry.verify_signed_recovery_validation_report(malformed, b"r" * 32, "report-v1")


def test_recovery_report_registry_retains_verifies_and_deduplicates(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    registry.register_backup_signing_key("audit-v1")
    backup = registry.backup_database(tmp_path / "backups" / "connect.sqlite3")
    manifest = SQLiteInvitationRegistry.sign_database_backup_evidence(backup, b"b" * 32, "backup-v1")
    trusted = registry.sign_backup_key_audit_checkpoint(b"a" * 32, "audit-v1")
    candidate = registry.create_backup_key_audit_checkpoint()
    report = registry.create_recovery_validation_report(
        backup, manifest, b"b" * 32, "backup-v1", trusted, b"a" * 32, "audit-v1", candidate
    )
    envelope = SQLiteInvitationRegistry.sign_recovery_validation_report(report, b"r" * 32, "report-v1")

    first = registry.retain_signed_recovery_report(envelope, b"r" * 32, "report-v1")
    duplicate = registry.retain_signed_recovery_report(envelope, b"r" * 32, "report-v1")

    assert first["status"] == "retained"
    assert duplicate["status"] == "already_retained"
    assert duplicate["report_id"] == first["report_id"]
    assert registry.verify_recovery_report_registry() is True
    listed = registry.list_retained_recovery_reports()
    assert len(listed) == 1
    assert listed[0]["report_sha256"] == first["report_sha256"]
    assert "envelope_json" not in listed[0]


def test_recovery_report_registry_detects_record_tampering(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    registry.register_backup_signing_key("audit-v1")
    backup = registry.backup_database(tmp_path / "backups" / "connect.sqlite3")
    manifest = SQLiteInvitationRegistry.sign_database_backup_evidence(backup, b"b" * 32, "backup-v1")
    trusted = registry.sign_backup_key_audit_checkpoint(b"a" * 32, "audit-v1")
    candidate = registry.create_backup_key_audit_checkpoint()
    report = registry.create_recovery_validation_report(
        backup, manifest, b"b" * 32, "backup-v1", trusted, b"a" * 32, "audit-v1", candidate
    )
    envelope = SQLiteInvitationRegistry.sign_recovery_validation_report(report, b"r" * 32, "report-v1")
    registry.retain_signed_recovery_report(envelope, b"r" * 32, "report-v1")

    with registry._connect() as db:
        db.execute("UPDATE connect_recovery_reports SET report_sha256=?", ("0" * 64,))

    with pytest.raises(sqlite3.DatabaseError, match="registry digest mismatch"):
        registry.verify_recovery_report_registry()


def test_recovery_report_registry_rejects_untrusted_signature_before_retention(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    report = {
        "format": "parmar-connect-recovery-validation-report-v1",
        "status": "validated",
        "backup": {}, "schema": {}, "audit": {},
        "restore_performed": False, "live_database_modified": False,
        "limitations": [],
    }
    envelope = SQLiteInvitationRegistry.sign_recovery_validation_report(report, b"r" * 32, "report-v1")
    with pytest.raises(ValueError, match="signature verification failed"):
        registry.retain_signed_recovery_report(envelope, b"x" * 32, "report-v1")


def test_retained_recovery_report_verification_uses_caller_key_and_records_history(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    registry.register_backup_signing_key("audit-v1")
    backup = registry.backup_database(tmp_path / "backups" / "connect.sqlite3")
    manifest = SQLiteInvitationRegistry.sign_database_backup_evidence(backup, b"b" * 32, "backup-v1")
    trusted = registry.sign_backup_key_audit_checkpoint(b"a" * 32, "audit-v1")
    candidate = registry.create_backup_key_audit_checkpoint()
    report = registry.create_recovery_validation_report(
        backup, manifest, b"b" * 32, "backup-v1", trusted, b"a" * 32, "audit-v1", candidate
    )
    envelope = SQLiteInvitationRegistry.sign_recovery_validation_report(report, b"r" * 32, "report-v1")
    retained = registry.retain_signed_recovery_report(envelope, b"r" * 32, "report-v1")

    with pytest.raises(ValueError, match="signature verification failed"):
        registry.verify_retained_recovery_report(retained["report_sha256"], b"x" * 32, "report-v1")
    assert registry.list_recovery_report_verification_events() == []

    event = registry.verify_retained_recovery_report(
        retained["report_sha256"], b"r" * 32, "report-v1"
    )
    assert event["status"] == "verified"
    assert event["report_sha256"] == retained["report_sha256"]
    assert registry.verify_recovery_report_verification_history() is True
    assert len(registry.list_recovery_report_verification_events()) == 1


def test_recovery_report_verification_history_detects_tampering(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    registry.register_backup_signing_key("audit-v1")
    backup = registry.backup_database(tmp_path / "backups" / "connect.sqlite3")
    manifest = SQLiteInvitationRegistry.sign_database_backup_evidence(backup, b"b" * 32, "backup-v1")
    trusted = registry.sign_backup_key_audit_checkpoint(b"a" * 32, "audit-v1")
    candidate = registry.create_backup_key_audit_checkpoint()
    report = registry.create_recovery_validation_report(
        backup, manifest, b"b" * 32, "backup-v1", trusted, b"a" * 32, "audit-v1", candidate
    )
    envelope = SQLiteInvitationRegistry.sign_recovery_validation_report(report, b"r" * 32, "report-v1")
    retained = registry.retain_signed_recovery_report(envelope, b"r" * 32, "report-v1")
    registry.verify_retained_recovery_report(retained["report_sha256"], b"r" * 32, "report-v1")

    with registry._connect() as db:
        db.execute(
            "UPDATE connect_recovery_report_verifications SET key_id=?",
            ("altered-key",),
        )
    with pytest.raises(sqlite3.DatabaseError, match="verification history integrity failure"):
        registry.verify_recovery_report_verification_history()


def test_recovery_report_registry_export_is_deterministic_and_independently_verifiable(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    registry.register_backup_signing_key("audit-v1")
    backup = registry.backup_database(tmp_path / "backups" / "connect.sqlite3")
    manifest = SQLiteInvitationRegistry.sign_database_backup_evidence(backup, b"b" * 32, "backup-v1")
    trusted = registry.sign_backup_key_audit_checkpoint(b"a" * 32, "audit-v1")
    candidate = registry.create_backup_key_audit_checkpoint()
    report = registry.create_recovery_validation_report(
        backup, manifest, b"b" * 32, "backup-v1", trusted, b"a" * 32, "audit-v1", candidate
    )
    envelope = SQLiteInvitationRegistry.sign_recovery_validation_report(report, b"r" * 32, "report-v1")
    retained = registry.retain_signed_recovery_report(envelope, b"r" * 32, "report-v1")
    registry.verify_retained_recovery_report(retained["report_sha256"], b"r" * 32, "report-v1")

    first = registry.export_recovery_report_registry()
    second = registry.export_recovery_report_registry()
    assert first == second
    assert SQLiteInvitationRegistry.verify_recovery_report_registry_export(first) is True
    assert len(first["reports"]) == 1
    assert len(first["verifications"]) == 1


def test_recovery_report_registry_export_detects_tampering(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    exported = registry.export_recovery_report_registry()
    tampered = dict(exported, reports=[{"unexpected": "record"}])
    with pytest.raises(ValueError, match="export digest mismatch"):
        SQLiteInvitationRegistry.verify_recovery_report_registry_export(tampered)


def test_recovery_report_registry_export_detects_chain_tampering_after_rehash(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    registry.register_backup_signing_key("audit-v1")
    backup = registry.backup_database(tmp_path / "backups" / "connect.sqlite3")
    manifest = SQLiteInvitationRegistry.sign_database_backup_evidence(backup, b"b" * 32, "backup-v1")
    trusted = registry.sign_backup_key_audit_checkpoint(b"a" * 32, "audit-v1")
    candidate = registry.create_backup_key_audit_checkpoint()
    report = registry.create_recovery_validation_report(
        backup, manifest, b"b" * 32, "backup-v1", trusted, b"a" * 32, "audit-v1", candidate
    )
    envelope = SQLiteInvitationRegistry.sign_recovery_validation_report(report, b"r" * 32, "report-v1")
    registry.retain_signed_recovery_report(envelope, b"r" * 32, "report-v1")
    exported = registry.export_recovery_report_registry()
    changed = json.loads(json.dumps(exported))
    changed["reports"][0]["event_hash"] = "0" * 64
    payload = {key: changed[key] for key in ("format", "reports", "verifications")}
    changed["export_sha256"] = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    ).hexdigest()
    with pytest.raises(ValueError, match="report event hash mismatch"):
        SQLiteInvitationRegistry.verify_recovery_report_registry_export(changed)



def test_signed_recovery_registry_export_round_trip_and_metadata_binding(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    exported = registry.export_recovery_report_registry()
    signed = SQLiteInvitationRegistry.sign_recovery_report_registry_export(
        exported, b"e" * 32, "registry-anchor-v1"
    )
    assert signed["anchor"] == {
        "export_sha256": exported["export_sha256"],
        "report_count": 0,
        "verification_count": 0,
        "report_head_hash": "0" * 64,
        "verification_head_hash": "0" * 64,
    }
    verified = SQLiteInvitationRegistry.verify_signed_recovery_report_registry_export(
        signed, b"e" * 32, "registry-anchor-v1"
    )
    assert verified == exported


def test_signed_recovery_registry_export_rejects_wrong_key_and_key_id(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    signed = SQLiteInvitationRegistry.sign_recovery_report_registry_export(
        registry.export_recovery_report_registry(), b"e" * 32, "registry-anchor-v1"
    )
    with pytest.raises(ValueError, match="signature verification failed"):
        SQLiteInvitationRegistry.verify_signed_recovery_report_registry_export(
            signed, b"x" * 32, "registry-anchor-v1"
        )
    with pytest.raises(ValueError, match="key ID mismatch"):
        SQLiteInvitationRegistry.verify_signed_recovery_report_registry_export(
            signed, b"e" * 32, "different-anchor"
        )


def test_signed_recovery_registry_export_rejects_tampered_export_and_signature(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    signed = SQLiteInvitationRegistry.sign_recovery_report_registry_export(
        registry.export_recovery_report_registry(), b"e" * 32, "registry-anchor-v1"
    )
    changed_export = json.loads(json.dumps(signed))
    changed_export["export"]["reports"].append({"unexpected": "record"})
    with pytest.raises(ValueError, match="export digest mismatch"):
        SQLiteInvitationRegistry.verify_signed_recovery_report_registry_export(
            changed_export, b"e" * 32, "registry-anchor-v1"
        )
    changed_signature = dict(signed, signature="0" * 64)
    with pytest.raises(ValueError, match="signature verification failed"):
        SQLiteInvitationRegistry.verify_signed_recovery_report_registry_export(
            changed_signature, b"e" * 32, "registry-anchor-v1"
        )


def test_signed_recovery_registry_export_rechecks_report_chain_after_outer_rehash(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    registry.register_backup_signing_key("audit-v1")
    backup = registry.backup_database(tmp_path / "backups" / "connect.sqlite3")
    manifest = SQLiteInvitationRegistry.sign_database_backup_evidence(
        backup, b"b" * 32, "backup-v1"
    )
    trusted = registry.sign_backup_key_audit_checkpoint(b"a" * 32, "audit-v1")
    candidate = registry.create_backup_key_audit_checkpoint()
    report = registry.create_recovery_validation_report(
        backup, manifest, b"b" * 32, "backup-v1", trusted, b"a" * 32, "audit-v1", candidate
    )
    report_envelope = SQLiteInvitationRegistry.sign_recovery_validation_report(
        report, b"r" * 32, "report-v1"
    )
    registry.retain_signed_recovery_report(report_envelope, b"r" * 32, "report-v1")
    signed = SQLiteInvitationRegistry.sign_recovery_report_registry_export(
        registry.export_recovery_report_registry(), b"e" * 32, "registry-anchor-v1"
    )
    changed = json.loads(json.dumps(signed))
    changed["export"]["reports"][0]["event_hash"] = "0" * 64
    payload = {
        key: changed["export"][key]
        for key in ("format", "reports", "verifications")
    }
    changed["export"]["export_sha256"] = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    ).hexdigest()
    with pytest.raises(ValueError, match="report event hash mismatch"):
        SQLiteInvitationRegistry.verify_signed_recovery_report_registry_export(
            changed, b"e" * 32, "registry-anchor-v1"
        )



def test_recovery_registry_export_outbox_enqueue_is_idempotent_and_network_free(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    exported = registry.export_recovery_report_registry()
    signed = SQLiteInvitationRegistry.sign_recovery_report_registry_export(
        exported, b"e" * 32, "registry-anchor-v1"
    )
    first = registry.enqueue_recovery_report_registry_export(
        signed, b"e" * 32, "registry-anchor-v1"
    )
    second = registry.enqueue_recovery_report_registry_export(
        signed, b"e" * 32, "registry-anchor-v1"
    )
    assert first == second
    assert first["status"] == "pending"
    assert first["attempts"] == 0
    assert registry.list_backup_key_audit_checkpoint_outbox()[0]["checkpoint_sha256"] == exported["export_sha256"]


def test_recovery_registry_export_outbox_rejects_invalid_signature_before_enqueue(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    signed = SQLiteInvitationRegistry.sign_recovery_report_registry_export(
        registry.export_recovery_report_registry(), b"e" * 32, "registry-anchor-v1"
    )
    signed["signature"] = "0" * 64
    with pytest.raises(ValueError, match="signature verification failed"):
        registry.enqueue_recovery_report_registry_export(
            signed, b"e" * 32, "registry-anchor-v1"
        )
    assert registry.list_backup_key_audit_checkpoint_outbox() == []


def test_recovery_registry_export_delivery_uses_authenticated_receipt_and_lease(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    exported = registry.export_recovery_report_registry()
    signed = SQLiteInvitationRegistry.sign_recovery_report_registry_export(
        exported, b"e" * 32, "registry-anchor-v1"
    )
    registry.enqueue_recovery_report_registry_export(
        signed, b"e" * 32, "registry-anchor-v1"
    )
    sink = _CheckpointSink()
    result = registry.deliver_recovery_report_registry_export(
        signed, b"e" * 32, "registry-anchor-v1", sink,
        receipt_key=_RECEIPT_KEY, receipt_key_id="sink-key-01",
    )
    assert result["status"] == "acknowledged"
    assert result["checkpoint_sha256"] == exported["export_sha256"]
    assert sink.calls == [(signed, exported["export_sha256"])]
    assert registry.list_backup_key_audit_checkpoint_outbox()[0]["status"] == "acknowledged"


def test_recovery_registry_export_delivery_rejects_unmatched_outbox_payload(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    exported = registry.export_recovery_report_registry()
    signed = SQLiteInvitationRegistry.sign_recovery_report_registry_export(
        exported, b"e" * 32, "registry-anchor-v1"
    )
    registry.enqueue_recovery_report_registry_export(
        signed, b"e" * 32, "registry-anchor-v1"
    )
    altered = dict(signed, signature="f" * 64)
    with pytest.raises(ValueError, match="signature verification failed"):
        registry.deliver_recovery_report_registry_export(
            altered, b"e" * 32, "registry-anchor-v1", _CheckpointSink(),
            receipt_key=_RECEIPT_KEY, receipt_key_id="sink-key-01",
        )


def test_recovery_export_delivery_receipt_is_atomically_audited_and_idempotent(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    exported = registry.export_recovery_report_registry()
    signed = SQLiteInvitationRegistry.sign_recovery_report_registry_export(
        exported, b"e" * 32, "registry-anchor-v1"
    )
    registry.enqueue_recovery_report_registry_export(signed, b"e" * 32, "registry-anchor-v1")
    sink = _CheckpointSink()
    first = registry.deliver_recovery_report_registry_export(
        signed, b"e" * 32, "registry-anchor-v1", sink,
        receipt_key=_RECEIPT_KEY, receipt_key_id="sink-key-01",
    )
    second = registry.deliver_recovery_report_registry_export(
        signed, b"e" * 32, "registry-anchor-v1", sink,
        receipt_key=_RECEIPT_KEY, receipt_key_id="sink-key-01",
    )
    events = registry.list_recovery_export_delivery_events()
    assert first["status"] == second["status"] == "acknowledged"
    assert len(events) == 1
    assert events[0]["export_sha256"] == exported["export_sha256"]
    assert events[0]["receipt_id"] == "receipt-001"
    assert events[0]["receipt_key_id"] == "sink-key-01"
    assert registry.verify_recovery_export_delivery_history() is True
    assert len(sink.calls) == 1


def test_recovery_export_delivery_invalid_receipt_is_not_audited(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    exported = registry.export_recovery_report_registry()
    signed = SQLiteInvitationRegistry.sign_recovery_report_registry_export(
        exported, b"e" * 32, "registry-anchor-v1"
    )
    registry.enqueue_recovery_report_registry_export(signed, b"e" * 32, "registry-anchor-v1")
    result = registry.deliver_recovery_report_registry_export(
        signed, b"e" * 32, "registry-anchor-v1", _CheckpointSink(bad_signature=True),
        receipt_key=_RECEIPT_KEY, receipt_key_id="sink-key-01",
    )
    assert result["status"] == "pending"
    assert registry.list_recovery_export_delivery_events() == []


def test_recovery_export_delivery_history_detects_tampering(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    exported = registry.export_recovery_report_registry()
    signed = SQLiteInvitationRegistry.sign_recovery_report_registry_export(
        exported, b"e" * 32, "registry-anchor-v1"
    )
    registry.enqueue_recovery_report_registry_export(signed, b"e" * 32, "registry-anchor-v1")
    registry.deliver_recovery_report_registry_export(
        signed, b"e" * 32, "registry-anchor-v1", _CheckpointSink(),
        receipt_key=_RECEIPT_KEY, receipt_key_id="sink-key-01",
    )
    with registry._connect() as db:
        db.execute(
            "UPDATE connect_recovery_export_delivery_events SET receipt_key_id=?",
            ("tampered-key",),
        )
    with pytest.raises(sqlite3.DatabaseError, match="delivery history integrity failure"):
        registry.verify_recovery_export_delivery_history()


def test_ordinary_checkpoint_delivery_does_not_create_recovery_export_event(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    registry.register_backup_signing_key("ordinary-checkpoint-key")
    item = registry.enqueue_backup_key_audit_checkpoint()
    result = _deliver_checkpoint(registry, item["checkpoint_sha256"], _CheckpointSink())
    assert result["status"] == "acknowledged"
    assert registry.list_recovery_export_delivery_events() == []



def test_recovery_export_delivery_checkpoint_round_trip_and_external_prefix(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    exported = registry.export_recovery_report_registry()
    signed = SQLiteInvitationRegistry.sign_recovery_report_registry_export(
        exported, b"e" * 32, "registry-anchor-v1"
    )
    registry.enqueue_recovery_report_registry_export(signed, b"e" * 32, "registry-anchor-v1")
    registry.deliver_recovery_report_registry_export(
        signed, b"e" * 32, "registry-anchor-v1", _CheckpointSink(),
        receipt_key=_RECEIPT_KEY, receipt_key_id="sink-key-01",
    )
    anchor = registry.sign_recovery_export_delivery_checkpoint(b"a" * 32, "delivery-anchor-v1")
    checkpoint = SQLiteInvitationRegistry.verify_signed_recovery_export_delivery_checkpoint(
        registry, anchor, b"a" * 32, "delivery-anchor-v1"
    )
    assert checkpoint["event_count"] == 1
    assert registry.verify_recovery_export_delivery_checkpoint(checkpoint) is True


def test_recovery_export_delivery_checkpoint_detects_prefix_tampering(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    exported = registry.export_recovery_report_registry()
    signed = SQLiteInvitationRegistry.sign_recovery_report_registry_export(
        exported, b"e" * 32, "registry-anchor-v1"
    )
    registry.enqueue_recovery_report_registry_export(signed, b"e" * 32, "registry-anchor-v1")
    registry.deliver_recovery_report_registry_export(
        signed, b"e" * 32, "registry-anchor-v1", _CheckpointSink(),
        receipt_key=_RECEIPT_KEY, receipt_key_id="sink-key-01",
    )
    checkpoint = registry.create_recovery_export_delivery_checkpoint()
    with registry._connect() as db:
        db.execute("UPDATE connect_recovery_export_delivery_events SET receipt_id='changed'")
    with pytest.raises(sqlite3.DatabaseError, match="checkpoint chain mismatch"):
        registry.verify_recovery_export_delivery_checkpoint(checkpoint)


def test_signed_recovery_export_delivery_checkpoint_rejects_wrong_key_and_tampering(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    signed = registry.sign_recovery_export_delivery_checkpoint(b"a" * 32, "delivery-anchor-v1")
    with pytest.raises(ValueError, match="signature verification failed"):
        registry.verify_signed_recovery_export_delivery_checkpoint(
            signed, b"x" * 32, "delivery-anchor-v1"
        )
    changed = dict(signed, signature="0" * 64)
    with pytest.raises(ValueError, match="signature verification failed"):
        registry.verify_signed_recovery_export_delivery_checkpoint(
            changed, b"a" * 32, "delivery-anchor-v1"
        )



def test_recovery_delivery_progression_accepts_extension_of_trusted_anchor(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    trusted = registry.sign_recovery_export_delivery_checkpoint(b"a" * 32, "delivery-anchor-v1")
    exported = registry.export_recovery_report_registry()
    signed_export = SQLiteInvitationRegistry.sign_recovery_report_registry_export(
        exported, b"e" * 32, "registry-anchor-v1"
    )
    registry.enqueue_recovery_report_registry_export(signed_export, b"e" * 32, "registry-anchor-v1")
    registry.deliver_recovery_report_registry_export(
        signed_export, b"e" * 32, "registry-anchor-v1", _CheckpointSink(),
        receipt_key=_RECEIPT_KEY, receipt_key_id="sink-key-01",
    )
    candidate = registry.sign_recovery_export_delivery_checkpoint(b"a" * 32, "delivery-anchor-v1")
    result = registry.verify_recovery_export_delivery_progression(
        trusted, b"a" * 32, "delivery-anchor-v1",
        candidate, b"a" * 32, "delivery-anchor-v1",
    )
    assert result == {
        "trusted_event_count": 0, "candidate_event_count": 1,
        "advanced": True, "verified": True,
    }


def test_recovery_delivery_progression_rejects_rollback_and_same_position_fork(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    empty = registry.create_recovery_export_delivery_checkpoint()
    empty_signed = registry.sign_recovery_export_delivery_checkpoint(b"a" * 32, "delivery-anchor-v1")
    exported = registry.export_recovery_report_registry()
    signed_export = SQLiteInvitationRegistry.sign_recovery_report_registry_export(
        exported, b"e" * 32, "registry-anchor-v1"
    )
    registry.enqueue_recovery_report_registry_export(signed_export, b"e" * 32, "registry-anchor-v1")
    registry.deliver_recovery_report_registry_export(
        signed_export, b"e" * 32, "registry-anchor-v1", _CheckpointSink(),
        receipt_key=_RECEIPT_KEY, receipt_key_id="sink-key-01",
    )
    current = registry.create_recovery_export_delivery_checkpoint()
    current_signed = registry.sign_recovery_export_delivery_checkpoint(b"a" * 32, "delivery-anchor-v1")
    with pytest.raises(sqlite3.DatabaseError, match="rollback detected"):
        registry.verify_recovery_export_delivery_progression(
            current_signed, b"a" * 32, "delivery-anchor-v1",
            empty_signed, b"a" * 32, "delivery-anchor-v1",
        )
    fork = dict(current)
    fork["head_hash"] = "f" * 64
    fork["checkpoint_sha256"] = hashlib.sha256(
        registry._canonical_recovery_export_delivery_checkpoint(fork)
    ).hexdigest()
    fork_signed = {
        "format": "parmar-connect-signed-recovery-export-delivery-checkpoint-v1",
        "key_id": "delivery-anchor-v1", "checkpoint": fork,
        "signature": hmac.new(
            b"a" * 32,
            registry._canonical_signed_recovery_export_delivery_checkpoint(fork, "delivery-anchor-v1"),
            hashlib.sha256,
        ).hexdigest(),
    }
    with pytest.raises(sqlite3.DatabaseError, match="fork detected"):
        registry.verify_recovery_export_delivery_progression(
            current_signed, b"a" * 32, "delivery-anchor-v1",
            fork_signed, b"a" * 32, "delivery-anchor-v1",
        )



def test_recovery_delivery_handoff_is_portable_and_signature_verified(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    trusted = registry.sign_recovery_export_delivery_checkpoint(b"a" * 32, "delivery-anchor-v1")
    exported = registry.export_recovery_report_registry()
    signed_export = SQLiteInvitationRegistry.sign_recovery_report_registry_export(exported, b"e" * 32, "registry-anchor-v1")
    registry.enqueue_recovery_report_registry_export(signed_export, b"e" * 32, "registry-anchor-v1")
    registry.deliver_recovery_report_registry_export(
        signed_export, b"e" * 32, "registry-anchor-v1", _CheckpointSink(),
        receipt_key=_RECEIPT_KEY, receipt_key_id="sink-key-01",
    )
    handoff = registry.create_recovery_delivery_handoff(
        trusted_checkpoint=trusted, trusted_key=b"a" * 32, trusted_key_id="delivery-anchor-v1",
        handoff_key=b"h" * 32, handoff_key_id="handoff-key-v1",
    )
    result = SQLiteInvitationRegistry.verify_recovery_delivery_handoff(
        handoff, trusted_key=b"a" * 32, trusted_key_id="delivery-anchor-v1",
        handoff_key=b"h" * 32, expected_handoff_key_id="handoff-key-v1",
    )
    assert result["verified"] is True
    assert result["candidate_event_count"] == 1


def test_recovery_delivery_handoff_rejects_wrong_key_and_tampering(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    trusted = registry.sign_recovery_export_delivery_checkpoint(b"a" * 32, "delivery-anchor-v1")
    handoff = registry.create_recovery_delivery_handoff(
        trusted_checkpoint=trusted, trusted_key=b"a" * 32, trusted_key_id="delivery-anchor-v1",
        handoff_key=b"h" * 32, handoff_key_id="handoff-key-v1",
    )
    with pytest.raises(ValueError, match="signature verification failed"):
        SQLiteInvitationRegistry.verify_recovery_delivery_handoff(
            handoff, trusted_key=b"a" * 32, trusted_key_id="delivery-anchor-v1",
            handoff_key=b"x" * 32, expected_handoff_key_id="handoff-key-v1",
        )
    changed = json.loads(json.dumps(handoff))
    changed["trusted_checkpoint"]["checkpoint"]["event_count"] = 99
    with pytest.raises(ValueError):
        SQLiteInvitationRegistry.verify_recovery_delivery_handoff(
            changed, trusted_key=b"a" * 32, trusted_key_id="delivery-anchor-v1",
            handoff_key=b"h" * 32, expected_handoff_key_id="handoff-key-v1",
        )



def test_recovery_delivery_evidence_bundle_verifies_full_portable_event_chain(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    trusted = registry.sign_recovery_export_delivery_checkpoint(b"a" * 32, "delivery-anchor-v1")
    exported = registry.export_recovery_report_registry()
    signed_export = SQLiteInvitationRegistry.sign_recovery_report_registry_export(
        exported, b"e" * 32, "registry-anchor-v1"
    )
    registry.enqueue_recovery_report_registry_export(signed_export, b"e" * 32, "registry-anchor-v1")
    registry.deliver_recovery_report_registry_export(
        signed_export, b"e" * 32, "registry-anchor-v1", _CheckpointSink(),
        receipt_key=_RECEIPT_KEY, receipt_key_id="sink-key-01",
    )
    bundle = registry.create_recovery_delivery_evidence_bundle(
        trusted_checkpoint=trusted, trusted_key=b"a" * 32, trusted_key_id="delivery-anchor-v1",
        handoff_key=b"h" * 32, handoff_key_id="handoff-key-v1",
    )
    result = SQLiteInvitationRegistry.verify_recovery_delivery_evidence_bundle(
        bundle, trusted_key=b"a" * 32, trusted_key_id="delivery-anchor-v1",
        handoff_key=b"h" * 32, expected_handoff_key_id="handoff-key-v1",
    )
    assert result["verified_event_count"] == 1
    assert result["event_chain_verified"] is True


def test_recovery_delivery_evidence_bundle_rejects_event_tampering(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    trusted = registry.sign_recovery_export_delivery_checkpoint(b"a" * 32, "delivery-anchor-v1")
    bundle = registry.create_recovery_delivery_evidence_bundle(
        trusted_checkpoint=trusted, trusted_key=b"a" * 32, trusted_key_id="delivery-anchor-v1",
        handoff_key=b"h" * 32, handoff_key_id="handoff-key-v1",
    )
    changed = json.loads(json.dumps(bundle))
    changed["events"].append({
        "delivery_id": 1, "export_sha256": "a" * 64, "envelope_sha256": "b" * 64,
        "receipt_id": "fake-receipt", "receipt_key_id": "fake-key",
        "acknowledged_at": "2026-01-01T00:00:00+00:00",
        "previous_hash": "0" * 64, "event_hash": "c" * 64,
    })
    with pytest.raises(ValueError):
        SQLiteInvitationRegistry.verify_recovery_delivery_evidence_bundle(
            changed, trusted_key=b"a" * 32, trusted_key_id="delivery-anchor-v1",
            handoff_key=b"h" * 32, expected_handoff_key_id="handoff-key-v1",
        )



def test_recovery_delivery_validation_report_is_signed_and_audited(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    trusted = registry.sign_recovery_export_delivery_checkpoint(b"a" * 32, "delivery-anchor-v1")
    bundle = registry.create_recovery_delivery_evidence_bundle(
        trusted_checkpoint=trusted, trusted_key=b"a" * 32, trusted_key_id="delivery-anchor-v1",
        handoff_key=b"h" * 32, handoff_key_id="handoff-key-v1",
    )
    report = registry.create_recovery_delivery_validation_report(
        bundle, trusted_key=b"a" * 32, trusted_key_id="delivery-anchor-v1",
        handoff_key=b"h" * 32, handoff_key_id="handoff-key-v1",
    )
    verified = SQLiteInvitationRegistry.verify_recovery_delivery_validation_report(
        report, key=b"h" * 32, expected_key_id="handoff-key-v1",
    )
    assert verified["verified"] is True
    assert registry.verify_recovery_delivery_validation_history() is True
    assert len(registry.list_recovery_delivery_validation_events()) == 1


def test_recovery_delivery_validation_report_rejects_signature_tampering(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    trusted = registry.sign_recovery_export_delivery_checkpoint(b"a" * 32, "delivery-anchor-v1")
    bundle = registry.create_recovery_delivery_evidence_bundle(
        trusted_checkpoint=trusted, trusted_key=b"a" * 32, trusted_key_id="delivery-anchor-v1",
        handoff_key=b"h" * 32, handoff_key_id="handoff-key-v1",
    )
    report = registry.create_recovery_delivery_validation_report(
        bundle, trusted_key=b"a" * 32, trusted_key_id="delivery-anchor-v1",
        handoff_key=b"h" * 32, handoff_key_id="handoff-key-v1",
    )
    report["validation"]["verified"] = False
    with pytest.raises(ValueError):
        SQLiteInvitationRegistry.verify_recovery_delivery_validation_report(
            report, key=b"h" * 32, expected_key_id="handoff-key-v1",
        )



def test_recovery_delivery_validation_report_retention_and_checkpoint_progression(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    trusted = registry.create_recovery_delivery_validation_checkpoint()
    trusted_signed = registry.sign_recovery_delivery_validation_checkpoint(
        trusted, key=b"c" * 32, key_id="validation-anchor-v1",
    )
    evidence_anchor = registry.sign_recovery_export_delivery_checkpoint(b"a" * 32, "delivery-anchor-v1")
    bundle = registry.create_recovery_delivery_evidence_bundle(
        trusted_checkpoint=evidence_anchor, trusted_key=b"a" * 32, trusted_key_id="delivery-anchor-v1",
        handoff_key=b"h" * 32, handoff_key_id="handoff-key-v1",
    )
    report = registry.create_recovery_delivery_validation_report(
        bundle, trusted_key=b"a" * 32, trusted_key_id="delivery-anchor-v1",
        handoff_key=b"h" * 32, handoff_key_id="handoff-key-v1",
    )
    retained = registry.retain_recovery_delivery_validation_report(
        report, key=b"h" * 32, expected_key_id="handoff-key-v1",
    )
    assert retained["retained"] is True
    assert registry.retain_recovery_delivery_validation_report(
        report, key=b"h" * 32, expected_key_id="handoff-key-v1",
    )["idempotent"] is True
    candidate = registry.create_recovery_delivery_validation_checkpoint()
    candidate_signed = registry.sign_recovery_delivery_validation_checkpoint(
        candidate, key=b"d" * 32, key_id="candidate-anchor-v1",
    )
    progression = registry.verify_recovery_delivery_validation_checkpoint_progression(
        trusted_signed, trusted_key=b"c" * 32, trusted_key_id="validation-anchor-v1",
        candidate_envelope=candidate_signed, candidate_key=b"d" * 32,
        candidate_key_id="candidate-anchor-v1",
    )
    assert progression["advanced"] is True
    assert len(registry.list_retained_recovery_delivery_validation_reports()) == 1


def test_recovery_delivery_validation_retention_rejects_invalid_signature(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    report = {"format": "invalid"}
    with pytest.raises(ValueError):
        registry.retain_recovery_delivery_validation_report(
            report, key=b"h" * 32, expected_key_id="handoff-key-v1",
        )
    assert registry.list_retained_recovery_delivery_validation_reports() == []



def test_recovery_delivery_validation_registry_export_is_portable_and_signed(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    evidence_anchor = registry.sign_recovery_export_delivery_checkpoint(b"a" * 32, "delivery-anchor-v1")
    bundle = registry.create_recovery_delivery_evidence_bundle(
        trusted_checkpoint=evidence_anchor, trusted_key=b"a" * 32, trusted_key_id="delivery-anchor-v1",
        handoff_key=b"h" * 32, handoff_key_id="handoff-key-v1",
    )
    report = registry.create_recovery_delivery_validation_report(
        bundle, trusted_key=b"a" * 32, trusted_key_id="delivery-anchor-v1",
        handoff_key=b"h" * 32, handoff_key_id="handoff-key-v1",
    )
    registry.retain_recovery_delivery_validation_report(
        report, key=b"h" * 32, expected_key_id="handoff-key-v1",
    )
    package = registry.export_recovery_delivery_validation_registry(
        checkpoint_key=b"c" * 32, checkpoint_key_id="validation-anchor-v1",
        package_key=b"p" * 32, package_key_id="package-key-v1",
    )
    verified = SQLiteInvitationRegistry.verify_recovery_delivery_validation_registry_export(
        package, report_keys={"handoff-key-v1": b"h" * 32},
        checkpoint_key=b"c" * 32, checkpoint_key_id="validation-anchor-v1",
        package_key=b"p" * 32, expected_package_key_id="package-key-v1",
    )
    assert verified["verified"] is True
    assert verified["report_count"] == 1


def test_recovery_delivery_validation_registry_export_rejects_tampering(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    package = registry.export_recovery_delivery_validation_registry(
        checkpoint_key=b"c" * 32, checkpoint_key_id="validation-anchor-v1",
        package_key=b"p" * 32, package_key_id="package-key-v1",
    )
    package["reports"].append({"report": {}, "previous_hash": "0" * 64, "event_hash": "0" * 64})
    with pytest.raises(ValueError):
        SQLiteInvitationRegistry.verify_recovery_delivery_validation_registry_export(
            package, report_keys={}, checkpoint_key=b"c" * 32,
            checkpoint_key_id="validation-anchor-v1", package_key=b"p" * 32,
            expected_package_key_id="package-key-v1",
        )



def test_recovery_delivery_validation_registry_export_extends_external_anchor(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    old_checkpoint = registry.create_recovery_delivery_validation_checkpoint()
    old_anchor = registry.sign_recovery_delivery_validation_checkpoint(
        old_checkpoint, key=b"c" * 32, key_id="validation-anchor-v1",
    )
    evidence_anchor = registry.sign_recovery_export_delivery_checkpoint(b"a" * 32, "delivery-anchor-v1")
    bundle = registry.create_recovery_delivery_evidence_bundle(
        trusted_checkpoint=evidence_anchor, trusted_key=b"a" * 32, trusted_key_id="delivery-anchor-v1",
        handoff_key=b"h" * 32, handoff_key_id="handoff-key-v1",
    )
    report = registry.create_recovery_delivery_validation_report(
        bundle, trusted_key=b"a" * 32, trusted_key_id="delivery-anchor-v1",
        handoff_key=b"h" * 32, handoff_key_id="handoff-key-v1",
    )
    registry.retain_recovery_delivery_validation_report(
        report, key=b"h" * 32, expected_key_id="handoff-key-v1",
    )
    package = registry.export_recovery_delivery_validation_registry(
        checkpoint_key=b"d" * 32, checkpoint_key_id="candidate-anchor-v1",
        package_key=b"p" * 32, package_key_id="package-key-v1",
    )
    result = SQLiteInvitationRegistry.verify_recovery_delivery_validation_registry_export_progression(
        package, report_keys={"handoff-key-v1": b"h" * 32},
        checkpoint_key=b"d" * 32, checkpoint_key_id="candidate-anchor-v1",
        package_key=b"p" * 32, expected_package_key_id="package-key-v1",
        trusted_checkpoint_envelope=old_anchor, trusted_checkpoint_key=b"c" * 32,
        trusted_checkpoint_key_id="validation-anchor-v1",
    )
    assert result["advanced"] is True
    assert result["trusted_prefix_verified"] is True


def test_recovery_delivery_validation_registry_export_rejects_rollback(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    evidence_anchor = registry.sign_recovery_export_delivery_checkpoint(b"a" * 32, "delivery-anchor-v1")
    bundle = registry.create_recovery_delivery_evidence_bundle(
        trusted_checkpoint=evidence_anchor, trusted_key=b"a" * 32, trusted_key_id="delivery-anchor-v1",
        handoff_key=b"h" * 32, handoff_key_id="handoff-key-v1",
    )
    report = registry.create_recovery_delivery_validation_report(
        bundle, trusted_key=b"a" * 32, trusted_key_id="delivery-anchor-v1",
        handoff_key=b"h" * 32, handoff_key_id="handoff-key-v1",
    )
    registry.retain_recovery_delivery_validation_report(
        report, key=b"h" * 32, expected_key_id="handoff-key-v1",
    )
    trusted = registry.create_recovery_delivery_validation_checkpoint()
    trusted_anchor = registry.sign_recovery_delivery_validation_checkpoint(
        trusted, key=b"c" * 32, key_id="validation-anchor-v1",
    )
    empty = SQLiteInvitationRegistry(tmp_path / "empty" / "connect.sqlite3")
    package = empty.export_recovery_delivery_validation_registry(
        checkpoint_key=b"d" * 32, checkpoint_key_id="candidate-anchor-v1",
        package_key=b"p" * 32, package_key_id="package-key-v1",
    )
    with pytest.raises(ValueError, match="rollback"):
        SQLiteInvitationRegistry.verify_recovery_delivery_validation_registry_export_progression(
            package, report_keys={}, checkpoint_key=b"d" * 32,
            checkpoint_key_id="candidate-anchor-v1", package_key=b"p" * 32,
            expected_package_key_id="package-key-v1",
            trusted_checkpoint_envelope=trusted_anchor, trusted_checkpoint_key=b"c" * 32,
            trusted_checkpoint_key_id="validation-anchor-v1",
        )


def _make_validation_anchor_receipt(registry, checkpoint_envelope, *, sequence=1, receipt_id="anchor-r1", nonce="nonce-r1", key_id="external-anchor-v1", key=b"external-anchor-receipt-key-32-bytes"):
    checkpoint = checkpoint_envelope["checkpoint"]
    canonical = json.dumps(checkpoint_envelope, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii")
    return registry.sign_recovery_delivery_validation_anchor_receipt({
        "receipt_id": receipt_id, "nonce": nonce, "anchor_key_id": key_id,
        "anchor_sequence": sequence, "checkpoint_sha256": hashlib.sha256(canonical).hexdigest(),
        "checkpoint_head_hash": checkpoint["head_hash"],
        "checkpoint_report_count": checkpoint["report_count"],
        "issued_at": "2026-12-13T00:00:00+00:00",
    }, key=key, key_id=key_id)


def test_validation_anchor_receipt_is_bound_and_recorded_once(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    checkpoint = registry.create_recovery_delivery_validation_checkpoint()
    envelope = registry.sign_recovery_delivery_validation_checkpoint(
        checkpoint, key=b"c" * 32, key_id="validation-checkpoint-v1"
    )
    receipt = _make_validation_anchor_receipt(registry, envelope)
    result = registry.record_recovery_delivery_validation_anchor_receipt(
        receipt, receipt_key=b"external-anchor-receipt-key-32-bytes",
        expected_anchor_key_id="external-anchor-v1", checkpoint_envelope=envelope,
        checkpoint_key=b"c" * 32, expected_checkpoint_key_id="validation-checkpoint-v1",
    )
    assert result["verified"] is True
    assert registry.verify_recovery_delivery_validation_anchor_receipt_history()["receipt_count"] == 1
    assert registry.list_recovery_delivery_validation_anchor_receipts()[0]["receipt_id"] == "anchor-r1"


def test_validation_anchor_receipt_rejects_replay_and_sequence_rollback(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    envelope = registry.sign_recovery_delivery_validation_checkpoint(
        registry.create_recovery_delivery_validation_checkpoint(),
        key=b"c" * 32, key_id="validation-checkpoint-v1"
    )
    first = _make_validation_anchor_receipt(registry, envelope)
    args = dict(receipt_key=b"external-anchor-receipt-key-32-bytes",
                expected_anchor_key_id="external-anchor-v1", checkpoint_envelope=envelope,
                checkpoint_key=b"c" * 32, expected_checkpoint_key_id="validation-checkpoint-v1")
    registry.record_recovery_delivery_validation_anchor_receipt(first, **args)
    with pytest.raises(ValueError, match="replay or sequence rollback"):
        registry.record_recovery_delivery_validation_anchor_receipt(first, **args)
    second = _make_validation_anchor_receipt(registry, envelope, sequence=1, receipt_id="anchor-r2", nonce="nonce-r2")
    with pytest.raises(ValueError, match="replay or sequence rollback"):
        registry.record_recovery_delivery_validation_anchor_receipt(second, **args)


def test_validation_anchor_receipt_rejects_bad_signature_and_checkpoint_binding(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    envelope = registry.sign_recovery_delivery_validation_checkpoint(
        registry.create_recovery_delivery_validation_checkpoint(),
        key=b"c" * 32, key_id="validation-checkpoint-v1"
    )
    args = dict(receipt_key=b"external-anchor-receipt-key-32-bytes",
                expected_anchor_key_id="external-anchor-v1", checkpoint_envelope=envelope,
                checkpoint_key=b"c" * 32, expected_checkpoint_key_id="validation-checkpoint-v1")
    bad = _make_validation_anchor_receipt(registry, envelope)
    bad["signature"] = "0" * 64
    with pytest.raises(ValueError, match="signature verification failed"):
        registry.record_recovery_delivery_validation_anchor_receipt(bad, **args)
    wrong = _make_validation_anchor_receipt(registry, envelope, receipt_id="anchor-r2", nonce="nonce-r2")
    wrong["checkpoint_head_hash"] = "f" * 64
    wrong["signature"] = hmac.new(args["receipt_key"], registry._canonical_recovery_delivery_validation_anchor_receipt_payload({**wrong, "signature": ""}), hashlib.sha256).hexdigest()
    with pytest.raises(ValueError, match="checkpoint binding mismatch"):
        registry.record_recovery_delivery_validation_anchor_receipt(wrong, **args)


def test_validation_anchor_receipt_history_detects_tampering(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    envelope = registry.sign_recovery_delivery_validation_checkpoint(
        registry.create_recovery_delivery_validation_checkpoint(),
        key=b"c" * 32, key_id="validation-checkpoint-v1"
    )
    receipt = _make_validation_anchor_receipt(registry, envelope)
    registry.record_recovery_delivery_validation_anchor_receipt(
        receipt, receipt_key=b"external-anchor-receipt-key-32-bytes",
        expected_anchor_key_id="external-anchor-v1", checkpoint_envelope=envelope,
        checkpoint_key=b"c" * 32, expected_checkpoint_key_id="validation-checkpoint-v1",
    )
    with sqlite3.connect(registry.database_path) as db:
        db.execute("UPDATE connect_recovery_delivery_validation_anchor_receipts SET nonce='tampered' WHERE receipt_id='anchor-r1'")
    with pytest.raises(sqlite3.DatabaseError, match="history integrity failure"):
        registry.verify_recovery_delivery_validation_anchor_receipt_history()


def test_validation_anchor_receipt_export_verifies_offline(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    checkpoint = registry.sign_recovery_delivery_validation_checkpoint(
        registry.create_recovery_delivery_validation_checkpoint(),
        key=b"c" * 32, key_id="validation-checkpoint-v1"
    )
    receipt = _make_validation_anchor_receipt(registry, checkpoint)
    registry.record_recovery_delivery_validation_anchor_receipt(
        receipt, receipt_key=b"external-anchor-receipt-key-32-bytes",
        expected_anchor_key_id="external-anchor-v1", checkpoint_envelope=checkpoint,
        checkpoint_key=b"c" * 32, expected_checkpoint_key_id="validation-checkpoint-v1",
    )
    package = registry.export_recovery_delivery_validation_anchor_receipts(
        package_key=b"package-export-key-material-32-bytes",
        package_key_id="receipt-export-v1",
    )
    result = SQLiteInvitationRegistry.verify_recovery_delivery_validation_anchor_receipt_export(
        package, receipt_keys={"external-anchor-v1": b"external-anchor-receipt-key-32-bytes"},
        checkpoint_keys={"validation-checkpoint-v1": b"c" * 32},
        package_key=b"package-export-key-material-32-bytes",
        expected_package_key_id="receipt-export-v1",
    )
    assert result["verified"] is True
    assert result["receipt_count"] == 1


def test_validation_anchor_receipt_export_rejects_missing_keys_and_tampering(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    checkpoint = registry.sign_recovery_delivery_validation_checkpoint(
        registry.create_recovery_delivery_validation_checkpoint(),
        key=b"c" * 32, key_id="validation-checkpoint-v1"
    )
    receipt = _make_validation_anchor_receipt(registry, checkpoint)
    registry.record_recovery_delivery_validation_anchor_receipt(
        receipt, receipt_key=b"external-anchor-receipt-key-32-bytes",
        expected_anchor_key_id="external-anchor-v1", checkpoint_envelope=checkpoint,
        checkpoint_key=b"c" * 32, expected_checkpoint_key_id="validation-checkpoint-v1",
    )
    package = registry.export_recovery_delivery_validation_anchor_receipts(
        package_key=b"package-export-key-material-32-bytes", package_key_id="receipt-export-v1",
    )
    verify_args = dict(
        checkpoint_keys={"validation-checkpoint-v1": b"c" * 32},
        package_key=b"package-export-key-material-32-bytes",
        expected_package_key_id="receipt-export-v1",
    )
    with pytest.raises(ValueError, match="missing a required verification key"):
        SQLiteInvitationRegistry.verify_recovery_delivery_validation_anchor_receipt_export(
            package, receipt_keys={}, **verify_args
        )
    tampered = json.loads(json.dumps(package))
    tampered["receipts"][0]["receipt"]["nonce"] = "changed"
    with pytest.raises(ValueError, match="signature or digest"):
        SQLiteInvitationRegistry.verify_recovery_delivery_validation_anchor_receipt_export(
            tampered, receipt_keys={"external-anchor-v1": b"external-anchor-receipt-key-32-bytes"},
            **verify_args
        )


def test_validation_anchor_receipt_export_rejects_invalid_package_signature(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    package = registry.export_recovery_delivery_validation_anchor_receipts(
        package_key=b"package-export-key-material-32-bytes", package_key_id="receipt-export-v1",
    )
    package["package_signature"] = "0" * 64
    with pytest.raises(ValueError, match="signature or digest"):
        SQLiteInvitationRegistry.verify_recovery_delivery_validation_anchor_receipt_export(
            package, receipt_keys={}, checkpoint_keys={},
            package_key=b"package-export-key-material-32-bytes",
            expected_package_key_id="receipt-export-v1",
        )


def test_validation_anchor_receipt_export_progression_accepts_exact_extension(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    checkpoint = registry.sign_recovery_delivery_validation_checkpoint(
        registry.create_recovery_delivery_validation_checkpoint(),
        key=b"c" * 32, key_id="validation-checkpoint-v1"
    )
    first = _make_validation_anchor_receipt(registry, checkpoint)
    common = dict(
        receipt_key=b"external-anchor-receipt-key-32-bytes",
        expected_anchor_key_id="external-anchor-v1", checkpoint_envelope=checkpoint,
        checkpoint_key=b"c" * 32, expected_checkpoint_key_id="validation-checkpoint-v1",
    )
    registry.record_recovery_delivery_validation_anchor_receipt(first, **common)
    package_args = dict(package_key=b"package-export-key-material-32-bytes",
                        package_key_id="receipt-export-v1")
    trusted = registry.export_recovery_delivery_validation_anchor_receipts(**package_args)
    second = _make_validation_anchor_receipt(
        registry, checkpoint, sequence=2, receipt_id="anchor-r2", nonce="nonce-r2"
    )
    registry.record_recovery_delivery_validation_anchor_receipt(second, **common)
    candidate = registry.export_recovery_delivery_validation_anchor_receipts(**package_args)
    result = SQLiteInvitationRegistry.verify_recovery_delivery_validation_anchor_receipt_export_progression(
        trusted, candidate,
        receipt_keys={"external-anchor-v1": b"external-anchor-receipt-key-32-bytes"},
        checkpoint_keys={"validation-checkpoint-v1": b"c" * 32},
        package_key=package_args["package_key"], expected_package_key_id="receipt-export-v1",
    )
    assert result["verified"] is True
    assert result["advanced"] is True
    assert result["trusted_receipt_count"] == 1
    assert result["candidate_receipt_count"] == 2


def test_validation_anchor_receipt_export_progression_rejects_rollback_and_fork(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    checkpoint = registry.sign_recovery_delivery_validation_checkpoint(
        registry.create_recovery_delivery_validation_checkpoint(),
        key=b"c" * 32, key_id="validation-checkpoint-v1"
    )
    common = dict(
        receipt_key=b"external-anchor-receipt-key-32-bytes",
        expected_anchor_key_id="external-anchor-v1", checkpoint_envelope=checkpoint,
        checkpoint_key=b"c" * 32, expected_checkpoint_key_id="validation-checkpoint-v1",
    )
    registry.record_recovery_delivery_validation_anchor_receipt(
        _make_validation_anchor_receipt(registry, checkpoint), **common
    )
    args = dict(package_key=b"package-export-key-material-32-bytes", package_key_id="receipt-export-v1")
    trusted = registry.export_recovery_delivery_validation_anchor_receipts(**args)
    registry.record_recovery_delivery_validation_anchor_receipt(
        _make_validation_anchor_receipt(registry, checkpoint, sequence=2, receipt_id="anchor-r2", nonce="nonce-r2"),
        **common
    )
    candidate = registry.export_recovery_delivery_validation_anchor_receipts(**args)
    verify = dict(
        receipt_keys={"external-anchor-v1": b"external-anchor-receipt-key-32-bytes"},
        checkpoint_keys={"validation-checkpoint-v1": b"c" * 32},
        package_key=args["package_key"], expected_package_key_id="receipt-export-v1",
    )
    with pytest.raises(ValueError, match="rollback"):
        SQLiteInvitationRegistry.verify_recovery_delivery_validation_anchor_receipt_export_progression(
            candidate, trusted, **verify
        )
    fork = json.loads(json.dumps(candidate))
    fork["receipts"][0]["event"]["nonce"] = "forked"
    payload = {key: fork[key] for key in ("format", "receipts")}
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii")
    fork["package_sha256"] = hashlib.sha256(canonical).hexdigest()
    fork["package_signature"] = hmac.new(args["package_key"], canonical, hashlib.sha256).hexdigest()
    with pytest.raises(ValueError, match="chain mismatch|trusted-prefix"):
        SQLiteInvitationRegistry.verify_recovery_delivery_validation_anchor_receipt_export_progression(
            trusted, fork, **verify
        )


def test_validation_anchor_key_rotation_requires_old_and_new_signatures():
    rotation = SQLiteInvitationRegistry.create_recovery_delivery_anchor_key_rotation(
        anchor_id="anchor-main", old_key_id="anchor-key-v1", new_key_id="anchor-key-v2",
        effective_sequence=12, issued_at="2026-12-13T00:00:00+00:00",
        old_key=b"o" * 32, new_key=b"n" * 32,
    )
    result = SQLiteInvitationRegistry.verify_recovery_delivery_anchor_key_rotation(
        rotation, old_key=b"o" * 32, new_key=b"n" * 32,
        expected_anchor_id="anchor-main", expected_old_key_id="anchor-key-v1",
        expected_new_key_id="anchor-key-v2",
    )
    assert result["verified"] is True
    assert result["effective_sequence"] == 12


def test_validation_anchor_key_rotation_rejects_wrong_key_and_identity():
    rotation = SQLiteInvitationRegistry.create_recovery_delivery_anchor_key_rotation(
        anchor_id="anchor-main", old_key_id="anchor-key-v1", new_key_id="anchor-key-v2",
        effective_sequence=12, issued_at="2026-12-13T00:00:00+00:00",
        old_key=b"o" * 32, new_key=b"n" * 32,
    )
    with pytest.raises(ValueError, match="dual signature"):
        SQLiteInvitationRegistry.verify_recovery_delivery_anchor_key_rotation(
            rotation, old_key=b"x" * 32, new_key=b"n" * 32,
            expected_anchor_id="anchor-main", expected_old_key_id="anchor-key-v1",
            expected_new_key_id="anchor-key-v2",
        )
    with pytest.raises(ValueError, match="identity mismatch"):
        SQLiteInvitationRegistry.verify_recovery_delivery_anchor_key_rotation(
            rotation, old_key=b"o" * 32, new_key=b"n" * 32,
            expected_anchor_id="other-anchor", expected_old_key_id="anchor-key-v1",
            expected_new_key_id="anchor-key-v2",
        )



def test_validation_anchor_export_key_history_enforces_rotation_cutover(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    checkpoint = registry.sign_recovery_delivery_validation_checkpoint(
        registry.create_recovery_delivery_validation_checkpoint(),
        key=b"c" * 32, key_id="validation-checkpoint-v1"
    )
    old_key, new_key = b"o" * 32, b"n" * 32
    common = dict(
        expected_anchor_key_id="anchor-key-v1", checkpoint_envelope=checkpoint,
        checkpoint_key=b"c" * 32, expected_checkpoint_key_id="validation-checkpoint-v1",
    )
    first = _make_validation_anchor_receipt(
        registry, checkpoint, key_id="anchor-key-v1", key=old_key,
        receipt_id="rotation-r1", nonce="rotation-n1", sequence=1,
    )
    registry.record_recovery_delivery_validation_anchor_receipt(first, receipt_key=old_key, **common)
    rotation = SQLiteInvitationRegistry.create_recovery_delivery_anchor_key_rotation(
        anchor_id="anchor-main", old_key_id="anchor-key-v1", new_key_id="anchor-key-v2",
        effective_sequence=2, issued_at="2026-12-13T00:00:00+00:00",
        old_key=old_key, new_key=new_key,
    )
    second = _make_validation_anchor_receipt(
        registry, checkpoint, key_id="anchor-key-v2", key=new_key,
        receipt_id="rotation-r2", nonce="rotation-n2", sequence=2,
    )
    registry.record_recovery_delivery_validation_anchor_receipt(
        second, receipt_key=new_key, expected_anchor_key_id="anchor-key-v2",
        checkpoint_envelope=checkpoint, checkpoint_key=b"c" * 32,
        expected_checkpoint_key_id="validation-checkpoint-v1",
    )
    package = registry.export_recovery_delivery_validation_anchor_receipts(
        package_key=b"package-export-key-material-32-bytes", package_key_id="receipt-export-v1",
    )
    result = SQLiteInvitationRegistry.verify_recovery_delivery_validation_anchor_receipt_export_with_key_history(
        package, anchor_id="anchor-main", initial_key_id="anchor-key-v1", initial_key=old_key,
        rotations=[{"rotation": rotation, "old_key": old_key, "new_key": new_key}],
        checkpoint_keys={"validation-checkpoint-v1": b"c" * 32},
        package_key=b"package-export-key-material-32-bytes",
        expected_package_key_id="receipt-export-v1",
    )
    assert result["verified"] is True
    assert result["verified_key_ids"] == ["anchor-key-v1", "anchor-key-v2"]
    assert result["verified_rotation_count"] == 1


def test_validation_anchor_export_key_history_rejects_wrong_key_chain_and_cutover(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    checkpoint = registry.sign_recovery_delivery_validation_checkpoint(
        registry.create_recovery_delivery_validation_checkpoint(),
        key=b"c" * 32, key_id="validation-checkpoint-v1"
    )
    old_key, new_key = b"o" * 32, b"n" * 32
    receipt = _make_validation_anchor_receipt(
        registry, checkpoint, key_id="anchor-key-v2", key=new_key,
        receipt_id="rotation-r1", nonce="rotation-n1", sequence=1,
    )
    registry.record_recovery_delivery_validation_anchor_receipt(
        receipt, receipt_key=new_key, expected_anchor_key_id="anchor-key-v2",
        checkpoint_envelope=checkpoint, checkpoint_key=b"c" * 32,
        expected_checkpoint_key_id="validation-checkpoint-v1",
    )
    package = registry.export_recovery_delivery_validation_anchor_receipts(
        package_key=b"package-export-key-material-32-bytes", package_key_id="receipt-export-v1",
    )
    rotation = SQLiteInvitationRegistry.create_recovery_delivery_anchor_key_rotation(
        anchor_id="anchor-main", old_key_id="anchor-key-v1", new_key_id="anchor-key-v2",
        effective_sequence=2, issued_at="2026-12-13T00:00:00+00:00",
        old_key=old_key, new_key=new_key,
    )
    args = dict(
        package=package, anchor_id="anchor-main", initial_key_id="anchor-key-v1",
        initial_key=old_key,
        rotations=[{"rotation": rotation, "old_key": b"x" * 32, "new_key": new_key}],
        checkpoint_keys={"validation-checkpoint-v1": b"c" * 32},
        package_key=b"package-export-key-material-32-bytes",
        expected_package_key_id="receipt-export-v1",
    )
    with pytest.raises(ValueError, match="trusted key"):
        SQLiteInvitationRegistry.verify_recovery_delivery_validation_anchor_receipt_export_with_key_history(**args)
    args["rotations"] = [{"rotation": rotation, "old_key": old_key, "new_key": new_key}]
    with pytest.raises(ValueError, match="cutover"):
        SQLiteInvitationRegistry.verify_recovery_delivery_validation_anchor_receipt_export_with_key_history(**args)
    duplicate = dict(rotation)
    duplicate["new_key_id"] = "anchor-key-v1"
    args["rotations"] = [{"rotation": duplicate, "old_key": old_key, "new_key": new_key}]
    with pytest.raises(ValueError, match="duplicate key ID"):
        SQLiteInvitationRegistry.verify_recovery_delivery_validation_anchor_receipt_export_with_key_history(**args)



def test_validation_anchor_export_key_history_rejects_retired_key_after_cutover(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    checkpoint = registry.sign_recovery_delivery_validation_checkpoint(
        registry.create_recovery_delivery_validation_checkpoint(),
        key=b"c" * 32, key_id="validation-checkpoint-v1"
    )
    old_key, new_key = b"o" * 32, b"n" * 32
    retired_receipt = _make_validation_anchor_receipt(
        registry, checkpoint, key_id="anchor-key-v1", key=old_key,
        receipt_id="retired-r2", nonce="retired-n2", sequence=2,
    )
    registry.record_recovery_delivery_validation_anchor_receipt(
        retired_receipt, receipt_key=old_key, expected_anchor_key_id="anchor-key-v1",
        checkpoint_envelope=checkpoint, checkpoint_key=b"c" * 32,
        expected_checkpoint_key_id="validation-checkpoint-v1",
    )
    package = registry.export_recovery_delivery_validation_anchor_receipts(
        package_key=b"package-export-key-material-32-bytes", package_key_id="receipt-export-v1",
    )
    rotation = SQLiteInvitationRegistry.create_recovery_delivery_anchor_key_rotation(
        anchor_id="anchor-main", old_key_id="anchor-key-v1", new_key_id="anchor-key-v2",
        effective_sequence=2, issued_at="2026-12-13T00:00:00+00:00",
        old_key=old_key, new_key=new_key,
    )
    with pytest.raises(ValueError, match="cutover"):
        SQLiteInvitationRegistry.verify_recovery_delivery_validation_anchor_receipt_export_with_key_history(
            package, anchor_id="anchor-main", initial_key_id="anchor-key-v1",
            initial_key=old_key,
            rotations=[{"rotation": rotation, "old_key": old_key, "new_key": new_key}],
            checkpoint_keys={"validation-checkpoint-v1": b"c" * 32},
            package_key=b"package-export-key-material-32-bytes",
            expected_package_key_id="receipt-export-v1",
        )


def test_validation_anchor_export_key_history_rejects_discontinuous_rotation_and_anchor():
    old_key, new_key, final_key = b"o" * 32, b"n" * 32, b"f" * 32
    first = SQLiteInvitationRegistry.create_recovery_delivery_anchor_key_rotation(
        anchor_id="anchor-main", old_key_id="anchor-key-v1", new_key_id="anchor-key-v2",
        effective_sequence=10, issued_at="2026-12-13T00:00:00+00:00",
        old_key=old_key, new_key=new_key,
    )
    broken = SQLiteInvitationRegistry.create_recovery_delivery_anchor_key_rotation(
        anchor_id="anchor-main", old_key_id="unexpected-key", new_key_id="anchor-key-v3",
        effective_sequence=20, issued_at="2026-12-13T00:00:00+00:00",
        old_key=new_key, new_key=final_key,
    )
    empty_package = {
        "format": "parmar-connect-validation-anchor-receipt-export-v1",
        "receipts": [], "package_key_id": "receipt-export-v1",
    }
    canonical = json.dumps(
        {key: empty_package[key] for key in ("format", "receipts")},
        sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False,
    ).encode("ascii")
    empty_package["package_sha256"] = hashlib.sha256(canonical).hexdigest()
    empty_package["package_signature"] = hmac.new(
        b"package-export-key-material-32-bytes", canonical, hashlib.sha256
    ).hexdigest()
    args = dict(
        package=empty_package, anchor_id="anchor-main", initial_key_id="anchor-key-v1",
        initial_key=old_key,
        rotations=[
            {"rotation": first, "old_key": old_key, "new_key": new_key},
            {"rotation": broken, "old_key": new_key, "new_key": final_key},
        ],
        checkpoint_keys={}, package_key=b"package-export-key-material-32-bytes",
        expected_package_key_id="receipt-export-v1",
    )
    with pytest.raises(ValueError, match="continuity mismatch"):
        SQLiteInvitationRegistry.verify_recovery_delivery_validation_anchor_receipt_export_with_key_history(**args)
    args["rotations"] = [
        {"rotation": first, "old_key": old_key, "new_key": new_key}
    ]
    args["anchor_id"] = "different-anchor"
    with pytest.raises(ValueError, match="identity or continuity mismatch"):
        SQLiteInvitationRegistry.verify_recovery_delivery_validation_anchor_receipt_export_with_key_history(**args)



def test_validation_anchor_revocation_uses_independent_recovery_authority(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    checkpoint = registry.sign_recovery_delivery_validation_checkpoint(
        registry.create_recovery_delivery_validation_checkpoint(),
        key=b"c" * 32, key_id="validation-checkpoint-v1"
    )
    anchor_key = b"a" * 32
    receipt = _make_validation_anchor_receipt(
        registry, checkpoint, key_id="anchor-key-v1", key=anchor_key,
        receipt_id="revocation-r1", nonce="revocation-n1", sequence=4,
    )
    registry.record_recovery_delivery_validation_anchor_receipt(
        receipt, receipt_key=anchor_key, expected_anchor_key_id="anchor-key-v1",
        checkpoint_envelope=checkpoint, checkpoint_key=b"c" * 32,
        expected_checkpoint_key_id="validation-checkpoint-v1",
    )
    package = registry.export_recovery_delivery_validation_anchor_receipts(
        package_key=b"package-export-key-material-32-bytes", package_key_id="receipt-export-v1",
    )
    authority_key = b"independent-recovery-authority-key-32"
    certificate = SQLiteInvitationRegistry.create_recovery_delivery_anchor_key_revocation(
        anchor_id="anchor-main", revoked_key_id="anchor-key-v1",
        effective_sequence=4, issued_at="2026-12-13T00:00:00+00:00",
        reason_code="compromised", authority_key_id="recovery-authority-v1",
        recovery_authority_key=authority_key,
    )
    with pytest.raises(ValueError, match="revoked anchor key"):
        SQLiteInvitationRegistry.verify_recovery_delivery_validation_anchor_receipt_export_with_key_history_and_revocations(
            package, anchor_id="anchor-main", initial_key_id="anchor-key-v1",
            initial_key=anchor_key, rotations=[],
            revocations=[{"certificate": certificate, "authority_key": authority_key}],
            recovery_authority_keys={"recovery-authority-v1": authority_key},
            checkpoint_keys={"validation-checkpoint-v1": b"c" * 32},
            package_key=b"package-export-key-material-32-bytes",
            expected_package_key_id="receipt-export-v1",
        )


def test_validation_anchor_revocation_rejects_untrusted_authority_and_tampering():
    authority_key = b"independent-recovery-authority-key-32"
    certificate = SQLiteInvitationRegistry.create_recovery_delivery_anchor_key_revocation(
        anchor_id="anchor-main", revoked_key_id="anchor-key-v1",
        effective_sequence=10, issued_at="2026-12-13T00:00:00+00:00",
        reason_code="compromised", authority_key_id="recovery-authority-v1",
        recovery_authority_key=authority_key,
    )
    with pytest.raises(ValueError, match="signature verification failed"):
        SQLiteInvitationRegistry.verify_recovery_delivery_anchor_key_revocation(
            certificate, recovery_authority_key=b"x" * 32,
            expected_anchor_id="anchor-main", expected_revoked_key_id="anchor-key-v1",
            expected_authority_key_id="recovery-authority-v1",
        )
    with pytest.raises(ValueError, match="identity mismatch"):
        SQLiteInvitationRegistry.verify_recovery_delivery_anchor_key_revocation(
            certificate, recovery_authority_key=authority_key,
            expected_anchor_id="other-anchor", expected_revoked_key_id="anchor-key-v1",
            expected_authority_key_id="recovery-authority-v1",
        )



def test_validation_anchor_revocation_preserves_receipts_before_cutover(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    checkpoint = registry.sign_recovery_delivery_validation_checkpoint(
        registry.create_recovery_delivery_validation_checkpoint(),
        key=b"c" * 32, key_id="validation-checkpoint-v1"
    )
    anchor_key = b"a" * 32
    receipt = _make_validation_anchor_receipt(
        registry, checkpoint, key_id="anchor-key-v1", key=anchor_key,
        receipt_id="pre-revoke-r1", nonce="pre-revoke-n1", sequence=3,
    )
    registry.record_recovery_delivery_validation_anchor_receipt(
        receipt, receipt_key=anchor_key, expected_anchor_key_id="anchor-key-v1",
        checkpoint_envelope=checkpoint, checkpoint_key=b"c" * 32,
        expected_checkpoint_key_id="validation-checkpoint-v1",
    )
    package = registry.export_recovery_delivery_validation_anchor_receipts(
        package_key=b"package-export-key-material-32-bytes", package_key_id="receipt-export-v1",
    )
    authority_key = b"independent-recovery-authority-key-32"
    certificate = SQLiteInvitationRegistry.create_recovery_delivery_anchor_key_revocation(
        anchor_id="anchor-main", revoked_key_id="anchor-key-v1",
        effective_sequence=4, issued_at="2026-12-13T00:00:00+00:00",
        reason_code="compromised", authority_key_id="recovery-authority-v1",
        recovery_authority_key=authority_key,
    )
    result = SQLiteInvitationRegistry.verify_recovery_delivery_validation_anchor_receipt_export_with_key_history_and_revocations(
        package, anchor_id="anchor-main", initial_key_id="anchor-key-v1",
        initial_key=anchor_key, rotations=[],
        revocations=[{"certificate": certificate, "authority_key": authority_key}],
        recovery_authority_keys={"recovery-authority-v1": authority_key},
        checkpoint_keys={"validation-checkpoint-v1": b"c" * 32},
        package_key=b"package-export-key-material-32-bytes",
        expected_package_key_id="receipt-export-v1",
    )
    assert result["verified"] is True
    assert result["verified_revocation_count"] == 1
    assert result["revoked_key_ids"] == ["anchor-key-v1"]


def test_validation_anchor_revocation_rejects_untrusted_recovery_authority(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    package = registry.export_recovery_delivery_validation_anchor_receipts(
        package_key=b"package-export-key-material-32-bytes", package_key_id="receipt-export-v1",
    )
    authority_key = b"independent-recovery-authority-key-32"
    certificate = SQLiteInvitationRegistry.create_recovery_delivery_anchor_key_revocation(
        anchor_id="anchor-main", revoked_key_id="anchor-key-v1",
        effective_sequence=4, issued_at="2026-12-13T00:00:00+00:00",
        reason_code="compromised", authority_key_id="recovery-authority-v1",
        recovery_authority_key=authority_key,
    )
    with pytest.raises(ValueError, match="not independently trusted"):
        SQLiteInvitationRegistry.verify_recovery_delivery_validation_anchor_receipt_export_with_key_history_and_revocations(
            package, anchor_id="anchor-main", initial_key_id="anchor-key-v1",
            initial_key=b"a" * 32, rotations=[],
            revocations=[{"certificate": certificate, "authority_key": authority_key}],
            recovery_authority_keys={},
            checkpoint_keys={}, package_key=b"package-export-key-material-32-bytes",
            expected_package_key_id="receipt-export-v1",
        )


def _build_recovery_history_package(tmp_path, *, include_pre_cutover=True, post_key_id="anchor-key-v2", post_key=None):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    checkpoint = registry.sign_recovery_delivery_validation_checkpoint(
        registry.create_recovery_delivery_validation_checkpoint(),
        key=b"c" * 32, key_id="validation-checkpoint-v1"
    )
    old_key = b"o" * 32
    replacement_key = post_key or b"r" * 32
    if include_pre_cutover:
        before = _make_validation_anchor_receipt(
            registry, checkpoint, sequence=1, receipt_id="recovery-before",
            nonce="recovery-before-nonce", key_id="anchor-key-v1", key=old_key,
        )
        registry.record_recovery_delivery_validation_anchor_receipt(
            before, receipt_key=old_key, expected_anchor_key_id="anchor-key-v1",
            checkpoint_envelope=checkpoint, checkpoint_key=b"c" * 32,
            expected_checkpoint_key_id="validation-checkpoint-v1",
        )
    after = _make_validation_anchor_receipt(
        registry, checkpoint, sequence=2, receipt_id="recovery-after",
        nonce="recovery-after-nonce", key_id=post_key_id, key=replacement_key,
    )
    registry.record_recovery_delivery_validation_anchor_receipt(
        after, receipt_key=replacement_key, expected_anchor_key_id=post_key_id,
        checkpoint_envelope=checkpoint, checkpoint_key=b"c" * 32,
        expected_checkpoint_key_id="validation-checkpoint-v1",
    )
    package = registry.export_recovery_delivery_validation_anchor_receipts(
        package_key=b"package-export-key-material-32-bytes",
        package_key_id="receipt-export-v1",
    )
    authority_key = b"independent-recovery-authority-key-32"
    revocation = SQLiteInvitationRegistry.create_recovery_delivery_anchor_key_revocation(
        anchor_id="anchor-main", revoked_key_id="anchor-key-v1",
        effective_sequence=2, issued_at="2026-12-13T00:00:00+00:00",
        reason_code="compromised", authority_key_id="recovery-authority-v1",
        recovery_authority_key=authority_key,
    )
    recovery = SQLiteInvitationRegistry.create_recovery_delivery_anchor_key_recovery(
        anchor_id="anchor-main", revoked_key_id="anchor-key-v1",
        replacement_key_id="anchor-key-v2", effective_sequence=2,
        issued_at="2026-12-13T00:01:00+00:00", reason_code="compromised",
        authority_key_id="recovery-authority-v1",
        recovery_authority_key=authority_key, replacement_key=replacement_key,
    )
    args = dict(
        anchor_id="anchor-main", initial_key_id="anchor-key-v1", initial_key=old_key,
        rotations=[], revocations=[{"certificate": revocation, "authority_key": authority_key}],
        recoveries=[{"certificate": recovery, "authority_key": authority_key,
                     "replacement_key": replacement_key}],
        recovery_authority_keys={"recovery-authority-v1": authority_key},
        checkpoint_keys={"validation-checkpoint-v1": b"c" * 32},
        package_key=b"package-export-key-material-32-bytes",
        expected_package_key_id="receipt-export-v1",
    )
    return registry, package, args, revocation, recovery, authority_key, old_key, replacement_key


def test_anchor_recovery_authorizes_replacement_and_preserves_pre_cutover_receipts(tmp_path):
    _, package, args, _, _, _, _, _ = _build_recovery_history_package(tmp_path)
    result = SQLiteInvitationRegistry.verify_recovery_delivery_validation_anchor_receipt_export_with_recovery_history(
        package, **args
    )
    assert result["verified"] is True
    assert result["receipt_count"] == 2
    assert result["verified_recovery_count"] == 1
    assert result["recovered_key_ids"] == ["anchor-key-v2"]
    assert result["verified_key_ids"] == ["anchor-key-v1", "anchor-key-v2"]


def test_anchor_recovery_rejects_revoked_key_after_cutover(tmp_path):
    _, package, args, _, _, _, old_key, _ = _build_recovery_history_package(tmp_path, include_pre_cutover=False)
    package["receipts"][0]["receipt"]["anchor_key_id"] = "anchor-key-v1"
    package["receipts"][0]["receipt"]["signature"] = hmac.new(
        old_key,
        SQLiteInvitationRegistry._canonical_recovery_delivery_validation_anchor_receipt_payload(
            {**package["receipts"][0]["receipt"], "signature": ""}
        ),
        hashlib.sha256,
    ).hexdigest()
    with pytest.raises(ValueError, match="recovery cutover"):
        SQLiteInvitationRegistry.verify_recovery_delivery_validation_anchor_receipt_export_with_recovery_history(
            package, **args
        )


def test_anchor_recovery_rejects_replacement_key_before_cutover(tmp_path):
    _, package, args, _, _, _, _, replacement_key = _build_recovery_history_package(tmp_path, include_pre_cutover=False)
    receipt = package["receipts"][0]["receipt"]
    receipt["anchor_sequence"] = 1
    receipt["signature"] = hmac.new(
        replacement_key,
        SQLiteInvitationRegistry._canonical_recovery_delivery_validation_anchor_receipt_payload(
            {**receipt, "signature": ""}
        ),
        hashlib.sha256,
    ).hexdigest()
    with pytest.raises(ValueError, match="recovery cutover"):
        SQLiteInvitationRegistry.verify_recovery_delivery_validation_anchor_receipt_export_with_recovery_history(
            package, **args
        )


def test_anchor_recovery_rejects_untrusted_authority_and_wrong_replacement_proof(tmp_path):
    _, package, args, _, recovery, _, _, _ = _build_recovery_history_package(tmp_path, include_pre_cutover=False)
    untrusted = dict(args)
    untrusted["recovery_authority_keys"] = {}
    with pytest.raises(ValueError, match="not independently trusted"):
        SQLiteInvitationRegistry.verify_recovery_delivery_validation_anchor_receipt_export_with_recovery_history(
            package, **untrusted
        )
    bad = dict(args)
    bad["recoveries"] = [{
        **args["recoveries"][0],
        "certificate": {**recovery, "replacement_signature": "0" * 64},
    }]
    with pytest.raises(ValueError, match="proof-of-possession"):
        SQLiteInvitationRegistry.verify_recovery_delivery_validation_anchor_receipt_export_with_recovery_history(
            package, **bad
        )
    wrong_key = dict(args)
    wrong_key["recoveries"] = [{
        **args["recoveries"][0], "replacement_key": b"x" * 32,
    }]
    with pytest.raises(ValueError, match="proof-of-possession"):
        SQLiteInvitationRegistry.verify_recovery_delivery_validation_anchor_receipt_export_with_recovery_history(
            package, **wrong_key
        )


def test_anchor_recovery_rejects_identity_mismatch_and_revocation_cutover_conflict(tmp_path):
    _, package, args, revocation, recovery, authority_key, _, _ = _build_recovery_history_package(
        tmp_path, include_pre_cutover=False
    )
    wrong_anchor = dict(args)
    wrong_anchor["recoveries"] = [{
        **args["recoveries"][0],
        "certificate": {**recovery, "anchor_id": "other-anchor"},
    }]
    with pytest.raises(ValueError, match="identity mismatch"):
        SQLiteInvitationRegistry.verify_recovery_delivery_validation_anchor_receipt_export_with_recovery_history(
            package, **wrong_anchor
        )
    wrong_cutover = dict(args)
    wrong_cutover["revocations"] = [{
        "certificate": SQLiteInvitationRegistry.create_recovery_delivery_anchor_key_revocation(
            anchor_id="anchor-main", revoked_key_id="anchor-key-v1",
            effective_sequence=3, issued_at="2026-12-13T00:00:00+00:00",
            reason_code="compromised", authority_key_id="recovery-authority-v1",
            recovery_authority_key=authority_key,
        ),
        "authority_key": authority_key,
    }]
    with pytest.raises(ValueError, match="cutover certificates conflict"):
        SQLiteInvitationRegistry.verify_recovery_delivery_validation_anchor_receipt_export_with_recovery_history(
            package, **wrong_cutover
        )


def test_anchor_recovery_rejects_duplicate_replay_and_missing_replacement_authorization(tmp_path):
    _, package, args, _, _, _, _, _ = _build_recovery_history_package(tmp_path, include_pre_cutover=False)
    duplicate = dict(args)
    duplicate["recoveries"] = args["recoveries"] * 2
    with pytest.raises(ValueError, match="duplicate or replayed recovery"):
        SQLiteInvitationRegistry.verify_recovery_delivery_validation_anchor_receipt_export_with_recovery_history(
            package, **duplicate
        )
    missing = dict(args)
    missing["recoveries"] = []
    with pytest.raises(ValueError, match="exactly one replacement authorization"):
        SQLiteInvitationRegistry.verify_recovery_delivery_validation_anchor_receipt_export_with_recovery_history(
            package, **missing
        )


def test_anchor_recovery_progression_uses_same_recovery_history(tmp_path):
    registry, candidate, args, _, _, _, _, _ = _build_recovery_history_package(tmp_path, include_pre_cutover=False)
    trusted = dict(candidate)
    trusted["receipts"] = []
    payload = {"format": trusted["format"], "receipts": []}
    canonical = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    ).encode("ascii")
    trusted["package_sha256"] = hashlib.sha256(canonical).hexdigest()
    trusted["package_signature"] = hmac.new(
        args["package_key"], canonical, hashlib.sha256
    ).hexdigest()
    result = SQLiteInvitationRegistry.verify_recovery_delivery_validation_anchor_receipt_export_progression_with_recovery_history(
        trusted, candidate, **args
    )
    assert result["verified"] is True
    assert result["advanced"] is True
    assert result["verified_recovery_count"] == 1
