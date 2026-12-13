"""Transactional SQLite persistence for PARMAR CONNECT invitations.

This is a storage adapter, not an HTTP route, notification service, or auth
system. Callers must supply owner/client identities verified by trusted
middleware. Database files must be stored in a private application data area.
"""
from __future__ import annotations

import json
import os
import sqlite3
import stat
import tempfile
import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable

from .oauth import (
    OAuthAuthorizationRequest,
    OAuthClientRegistry,
    validate_authorization_request,
    verify_pkce_s256,
)
from .invitations import (
    ConnectionRequest,
    CreatedInvitation,
    Invitation,
    InvitationAlreadyUsed,
    InvitationExpired,
    InvitationNotFound,
    InvitationRegistry,
    InvalidInvitation,
)


class AuthorizationCodeError(ValueError):
    """Authorization code is invalid, expired, or already consumed."""


class AuthorizationCodeAlreadyIssued(AuthorizationCodeError):
    """An unconsumed authorization code already exists for this consent."""


@dataclass(frozen=True)
class RedeemedAuthorizationCode:
    """Validated grant material; this is not an access token."""

    request_id: str
    owner_id: str
    client_id: str
    redirect_uri: str
    scopes: frozenset[str]


class SQLiteInvitationRegistry(InvitationRegistry):
    """SQLite-backed, transactionally single-use invitation repository."""

    def __init__(self, database_path: str | Path) -> None:
        super().__init__()
        self.database_path = str(database_path)
        if self.database_path == ":memory:":
            raise ValueError("A file-backed SQLite path is required for persistence.")
        path = Path(self.database_path).expanduser()
        if not path.is_absolute():
            path = Path.cwd() / path
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if stat.S_IMODE(path.parent.stat().st_mode) & 0o077:
            raise ValueError("CONNECT database directory must be private (mode 0700).")
        if path.is_symlink():
            raise ValueError("CONNECT database must not be a symbolic link.")
        if not path.exists():
            descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(descriptor)
        if not path.is_file():
            raise ValueError("CONNECT database path must be a regular file.")
        os.chmod(path, 0o600)
        self.database_path = str(path)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        path = Path(self.database_path)
        if path.is_symlink() or not path.is_file():
            raise OSError("CONNECT database file is unavailable.")
        connection = sqlite3.connect(
            self.database_path,
            timeout=10.0,
            isolation_level=None,
        )
        os.chmod(path, 0o600)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 10000")
        return connection

    def _initialize(self) -> None:
        with self._connect() as db:
            db.execute("PRAGMA journal_mode = WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS connect_backup_key_events (
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_type TEXT NOT NULL,
                    key_id TEXT NOT NULL,
                    occurred_at TEXT NOT NULL,
                    details_json TEXT NOT NULL,
                    previous_hash TEXT NOT NULL,
                    event_hash TEXT NOT NULL UNIQUE
                );
                CREATE INDEX IF NOT EXISTS idx_connect_backup_key_events_key
                    ON connect_backup_key_events(key_id, event_id);
                CREATE TABLE IF NOT EXISTS connect_backup_checkpoint_outbox (
                    checkpoint_sha256 TEXT PRIMARY KEY,
                    checkpoint_json TEXT NOT NULL,
                    status TEXT NOT NULL CHECK (status IN ('pending', 'acknowledged')),
                    attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
                    created_at TEXT NOT NULL,
                    last_attempt_at TEXT,
                    acknowledged_at TEXT,
                    receipt_id TEXT,
                    last_error_code TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_connect_backup_checkpoint_outbox_status
                    ON connect_backup_checkpoint_outbox(status, created_at);
                CREATE TABLE IF NOT EXISTS connect_backup_checkpoint_claims (
                    checkpoint_sha256 TEXT PRIMARY KEY,
                    claim_token TEXT NOT NULL,
                    lease_expires_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS connect_recovery_export_delivery_events (
                    delivery_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    export_sha256 TEXT NOT NULL UNIQUE,
                    envelope_sha256 TEXT NOT NULL,
                    receipt_id TEXT NOT NULL,
                    receipt_key_id TEXT NOT NULL,
                    acknowledged_at TEXT NOT NULL,
                    previous_hash TEXT NOT NULL,
                    event_hash TEXT NOT NULL UNIQUE
                );
                CREATE INDEX IF NOT EXISTS idx_connect_recovery_export_delivery_events_time
                    ON connect_recovery_export_delivery_events(acknowledged_at, delivery_id);
                CREATE TABLE IF NOT EXISTS connect_recovery_reports (
                    report_id TEXT PRIMARY KEY,
                    report_sha256 TEXT NOT NULL UNIQUE,
                    key_id TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    envelope_json TEXT NOT NULL,
                    previous_hash TEXT NOT NULL,
                    event_hash TEXT NOT NULL UNIQUE
                );
                CREATE INDEX IF NOT EXISTS idx_connect_recovery_reports_created
                    ON connect_recovery_reports(created_at, report_id);
                CREATE TABLE IF NOT EXISTS connect_recovery_report_verifications (
                    verification_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    report_sha256 TEXT NOT NULL,
                    key_id TEXT NOT NULL,
                    verified_at TEXT NOT NULL,
                    previous_hash TEXT NOT NULL,
                    event_hash TEXT NOT NULL UNIQUE
                );
                CREATE INDEX IF NOT EXISTS idx_connect_recovery_report_verifications_report
                    ON connect_recovery_report_verifications(report_sha256, verification_id);
                CREATE TABLE IF NOT EXISTS connect_backup_signing_keys (
                    key_id TEXT PRIMARY KEY,
                    status TEXT NOT NULL CHECK (status IN ('active', 'retired', 'revoked')),
                    created_at TEXT NOT NULL,
                    retired_at TEXT,
                    revoked_at TEXT
                );
                CREATE UNIQUE INDEX IF NOT EXISTS idx_connect_backup_one_active_key
                    ON connect_backup_signing_keys(status) WHERE status='active';
                CREATE TABLE IF NOT EXISTS connect_invitations (
                    invitation_id TEXT PRIMARY KEY,
                    owner_id TEXT NOT NULL,
                    token_digest TEXT NOT NULL UNIQUE,
                    scopes_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    status TEXT NOT NULL CHECK (
                        status IN ('pending', 'redeemed', 'expired', 'revoked')
                    )
                );
                CREATE INDEX IF NOT EXISTS idx_connect_inv_owner_status
                    ON connect_invitations(owner_id, status);
                CREATE TABLE IF NOT EXISTS connect_requests (
                    request_id TEXT PRIMARY KEY,
                    invitation_id TEXT NOT NULL UNIQUE
                        REFERENCES connect_invitations(invitation_id),
                    owner_id TEXT NOT NULL,
                    client_id TEXT NOT NULL,
                    client_name TEXT NOT NULL,
                    requested_scopes_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    status TEXT NOT NULL CHECK (
                        status IN ('pending', 'approved', 'rejected')
                    ),
                    approved_scopes_json TEXT NOT NULL DEFAULT '[]',
                    decided_at TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_connect_req_owner_status
                    ON connect_requests(owner_id, status, created_at);
                CREATE TABLE IF NOT EXISTS connect_oauth_codes (
                    code_id TEXT PRIMARY KEY,
                    request_id TEXT NOT NULL REFERENCES connect_requests(request_id),
                    owner_id TEXT NOT NULL,
                    client_id TEXT NOT NULL,
                    redirect_uri TEXT NOT NULL,
                    code_digest TEXT NOT NULL UNIQUE,
                    code_challenge TEXT NOT NULL,
                    scopes_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    status TEXT NOT NULL CHECK (
                        status IN ('issued', 'consumed', 'expired', 'revoked')
                    )
                );
                CREATE UNIQUE INDEX IF NOT EXISTS idx_connect_oauth_one_active_code
                    ON connect_oauth_codes(request_id) WHERE status='issued';
                CREATE INDEX IF NOT EXISTS idx_connect_oauth_owner_client
                    ON connect_oauth_codes(owner_id, client_id, status);
                CREATE TABLE IF NOT EXISTS connect_oauth_families (
                    family_id TEXT PRIMARY KEY,
                    owner_id TEXT NOT NULL,
                    client_id TEXT NOT NULL,
                    issuer TEXT NOT NULL,
                    resource TEXT NOT NULL,
                    scopes_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    status TEXT NOT NULL CHECK (status IN ('active', 'revoked'))
                );
                CREATE TABLE IF NOT EXISTS connect_oauth_access_tokens (
                    token_id TEXT PRIMARY KEY,
                    family_id TEXT NOT NULL REFERENCES connect_oauth_families(family_id),
                    token_digest TEXT NOT NULL UNIQUE,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    status TEXT NOT NULL CHECK (status IN ('active', 'revoked'))
                );
                CREATE INDEX IF NOT EXISTS idx_connect_oauth_access_digest
                    ON connect_oauth_access_tokens(token_digest, status);
                CREATE TABLE IF NOT EXISTS connect_oauth_refresh_tokens (
                    refresh_id TEXT PRIMARY KEY,
                    family_id TEXT NOT NULL REFERENCES connect_oauth_families(family_id),
                    token_digest TEXT NOT NULL UNIQUE,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    status TEXT NOT NULL CHECK (status IN ('active', 'used', 'revoked', 'expired'))
                );
                CREATE INDEX IF NOT EXISTS idx_connect_oauth_refresh_digest
                    ON connect_oauth_refresh_tokens(token_digest, status);
            """)

    @staticmethod
    def _append_backup_key_event(
        db: sqlite3.Connection, event_type: str, key_id: str,
        occurred_at: str, details: dict[str, object] | None = None,
    ) -> None:
        details_json = json.dumps(
            details or {}, sort_keys=True, separators=(",", ":"),
            ensure_ascii=True, allow_nan=False,
        )
        previous = db.execute(
            "SELECT event_hash FROM connect_backup_key_events ORDER BY event_id DESC LIMIT 1"
        ).fetchone()
        previous_hash = str(previous["event_hash"]) if previous else "0" * 64
        event = {
            "event_type": event_type, "key_id": key_id,
            "occurred_at": occurred_at, "details_json": details_json,
            "previous_hash": previous_hash,
        }
        event_hash = hashlib.sha256(
            json.dumps(event, sort_keys=True, separators=(",", ":")).encode("ascii")
        ).hexdigest()
        db.execute(
            """INSERT INTO connect_backup_key_events
            (event_type, key_id, occurred_at, details_json, previous_hash, event_hash)
            VALUES (?, ?, ?, ?, ?, ?)""",
            (event_type, key_id, occurred_at, details_json, previous_hash, event_hash),
        )

    @staticmethod
    def _recovery_report_record_hash(
        report_id: str, report_sha256: str, key_id: str,
        created_at: str, previous_hash: str,
    ) -> str:
        payload = {
            "report_id": report_id, "report_sha256": report_sha256,
            "key_id": key_id, "created_at": created_at,
            "previous_hash": previous_hash,
        }
        return hashlib.sha256(
            json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")
        ).hexdigest()

    def retain_signed_recovery_report(
        self, envelope: dict[str, object], key: bytes, expected_key_id: str,
        *, now: datetime | None = None,
    ) -> dict[str, object]:
        """Verify and retain a signed report in a tamper-evident local registry."""
        verified = self.verify_signed_recovery_validation_report(envelope, key, expected_key_id)
        canonical = self.serialize_recovery_validation_report(verified)
        report_digest = hashlib.sha256(canonical).hexdigest()
        envelope_json = json.dumps(
            envelope, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
        )
        timestamp = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute(
                "SELECT report_id, report_sha256, key_id, created_at, previous_hash, event_hash "
                "FROM connect_recovery_reports WHERE report_sha256=?", (report_digest,)
            ).fetchone()
            if existing is not None:
                db.commit()
                return {**dict(existing), "status": "already_retained"}
            head = db.execute(
                "SELECT event_hash FROM connect_recovery_reports ORDER BY rowid DESC LIMIT 1"
            ).fetchone()
            previous_hash = str(head["event_hash"]) if head else "0" * 64
            report_id = secrets.token_hex(16)
            event_hash = self._recovery_report_record_hash(
                report_id, report_digest, expected_key_id, timestamp, previous_hash
            )
            db.execute(
                """INSERT INTO connect_recovery_reports
                (report_id, report_sha256, key_id, created_at, envelope_json, previous_hash, event_hash)
                VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (report_id, report_digest, expected_key_id, timestamp, envelope_json, previous_hash, event_hash),
            )
            db.commit()
        return {
            "report_id": report_id, "report_sha256": report_digest,
            "key_id": expected_key_id, "created_at": timestamp,
            "previous_hash": previous_hash, "event_hash": event_hash,
            "status": "retained",
        }

    @staticmethod
    def _recovery_report_verification_hash(
        report_sha256: str, key_id: str, verified_at: str,
        previous_hash: str,
    ) -> str:
        payload = {
            "report_sha256": report_sha256, "key_id": key_id,
            "verified_at": verified_at, "previous_hash": previous_hash,
        }
        return hashlib.sha256(
            json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")
        ).hexdigest()

    def verify_retained_recovery_report(
        self, report_sha256: str, key: bytes, expected_key_id: str,
        *, now: datetime | None = None,
    ) -> dict[str, object]:
        """Verify a retained report with caller-supplied key and append success history."""
        if not isinstance(report_sha256, str) or len(report_sha256) != 64 or any(
            ch not in "0123456789abcdef" for ch in report_sha256
        ):
            raise ValueError("CONNECT recovery report digest is invalid.")
        self.verify_recovery_report_registry()
        with self._connect() as db:
            row = db.execute(
                "SELECT report_sha256, key_id, envelope_json FROM connect_recovery_reports "
                "WHERE report_sha256=?", (report_sha256,)
            ).fetchone()
        if row is None:
            raise ValueError("CONNECT retained recovery report was not found.")
        if row["key_id"] != expected_key_id:
            raise ValueError("CONNECT retained recovery report key ID mismatch.")
        envelope = json.loads(row["envelope_json"])
        report = self.verify_signed_recovery_validation_report(envelope, key, expected_key_id)
        canonical = self.serialize_recovery_validation_report(report)
        actual_digest = hashlib.sha256(canonical).hexdigest()
        if not hmac.compare_digest(actual_digest, report_sha256):
            raise ValueError("CONNECT retained recovery report digest mismatch.")
        verified_at = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            head = db.execute(
                "SELECT event_hash FROM connect_recovery_report_verifications "
                "ORDER BY verification_id DESC LIMIT 1"
            ).fetchone()
            previous_hash = str(head["event_hash"]) if head else "0" * 64
            event_hash = self._recovery_report_verification_hash(
                report_sha256, expected_key_id, verified_at, previous_hash
            )
            cursor = db.execute(
                """INSERT INTO connect_recovery_report_verifications
                (report_sha256, key_id, verified_at, previous_hash, event_hash)
                VALUES (?, ?, ?, ?, ?)""",
                (report_sha256, expected_key_id, verified_at, previous_hash, event_hash),
            )
            verification_id = int(cursor.lastrowid)
            db.commit()
        return {
            "report_sha256": report_sha256, "key_id": expected_key_id,
            "verified_at": verified_at, "verification_id": verification_id,
            "event_hash": event_hash, "status": "verified",
        }

    def verify_recovery_report_verification_history(self) -> bool:
        """Verify the append-only local chain of successful report verifications."""
        with self._connect() as db:
            rows = db.execute(
                "SELECT report_sha256, key_id, verified_at, previous_hash, event_hash "
                "FROM connect_recovery_report_verifications ORDER BY verification_id"
            ).fetchall()
        previous_hash = "0" * 64
        for row in rows:
            expected = self._recovery_report_verification_hash(
                row["report_sha256"], row["key_id"], row["verified_at"], previous_hash
            )
            if row["previous_hash"] != previous_hash or not hmac.compare_digest(
                row["event_hash"], expected
            ):
                raise sqlite3.DatabaseError("CONNECT recovery report verification history integrity failure.")
            previous_hash = row["event_hash"]
        return True

    def list_recovery_report_verification_events(
        self, *, limit: int = 100,
    ) -> list[dict[str, object]]:
        if type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError("CONNECT recovery verification history limit must be between 1 and 500.")
        with self._connect() as db:
            rows = db.execute(
                "SELECT verification_id, report_sha256, key_id, verified_at, previous_hash, event_hash "
                "FROM connect_recovery_report_verifications ORDER BY verification_id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    def verify_recovery_report_registry(self) -> bool:
        """Verify report registry ordering, canonical envelopes, and its hash chain."""
        with self._connect() as db:
            rows = db.execute(
                "SELECT report_id, report_sha256, key_id, created_at, envelope_json, previous_hash, event_hash "
                "FROM connect_recovery_reports ORDER BY rowid"
            ).fetchall()
        previous_hash = "0" * 64
        seen_digests: set[str] = set()
        for row in rows:
            if row["previous_hash"] != previous_hash:
                raise sqlite3.DatabaseError("CONNECT recovery report registry chain mismatch.")
            envelope = json.loads(row["envelope_json"])
            if not isinstance(envelope, dict) or envelope.get("format") != "parmar-connect-signed-recovery-report-v1":
                raise sqlite3.DatabaseError("CONNECT recovery report registry envelope is invalid.")
            report = envelope.get("report")
            if envelope.get("key_id") != row["key_id"]:
                raise sqlite3.DatabaseError("CONNECT recovery report registry key ID mismatch.")
            canonical = self.serialize_recovery_validation_report(report)
            embedded_digest = hashlib.sha256(canonical).hexdigest()
            if envelope.get("report_sha256") != embedded_digest:
                raise sqlite3.DatabaseError("CONNECT recovery report registry embedded digest mismatch.")
            signature = envelope.get("signature")
            if not isinstance(signature, str) or len(signature) != 64 or any(ch not in "0123456789abcdef" for ch in signature):
                raise sqlite3.DatabaseError("CONNECT recovery report registry signature encoding is invalid.")
            digest = hashlib.sha256(self.serialize_recovery_validation_report(report)).hexdigest()
            if digest != row["report_sha256"] or digest in seen_digests:
                raise sqlite3.DatabaseError("CONNECT recovery report registry digest mismatch.")
            expected_hash = self._recovery_report_record_hash(
                row["report_id"], digest, row["key_id"], row["created_at"], previous_hash
            )
            if not hmac.compare_digest(row["event_hash"], expected_hash):
                raise sqlite3.DatabaseError("CONNECT recovery report registry integrity failure.")
            seen_digests.add(digest)
            previous_hash = row["event_hash"]
        return True

    def export_recovery_report_registry(self) -> dict[str, object]:
        """Create a deterministic, read-only export with independently verifiable hashes."""
        self.verify_recovery_report_registry()
        self.verify_recovery_report_verification_history()
        with self._connect() as db:
            reports = db.execute(
                "SELECT report_id, report_sha256, key_id, created_at, envelope_json, "
                "previous_hash, event_hash FROM connect_recovery_reports ORDER BY rowid"
            ).fetchall()
            verifications = db.execute(
                "SELECT verification_id, report_sha256, key_id, verified_at, previous_hash, event_hash "
                "FROM connect_recovery_report_verifications ORDER BY verification_id"
            ).fetchall()
        payload: dict[str, object] = {
            "format": "parmar-connect-recovery-report-registry-export-v1",
            "reports": [
                {
                    "report_id": row["report_id"], "report_sha256": row["report_sha256"],
                    "key_id": row["key_id"], "created_at": row["created_at"],
                    "envelope": json.loads(row["envelope_json"]),
                    "previous_hash": row["previous_hash"], "event_hash": row["event_hash"],
                } for row in reports
            ],
            "verifications": [dict(row) for row in verifications],
        }
        canonical = json.dumps(
            payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
        ).encode("ascii")
        return {**payload, "export_sha256": hashlib.sha256(canonical).hexdigest()}

    @staticmethod
    def verify_recovery_report_registry_export(export: dict[str, object]) -> bool:
        """Verify a detached export without writing to or restoring any database."""
        if not isinstance(export, dict) or set(export) != {
            "format", "reports", "verifications", "export_sha256"
        } or export.get("format") != "parmar-connect-recovery-report-registry-export-v1":
            raise ValueError("CONNECT recovery registry export envelope is invalid.")
        reports = export.get("reports")
        verifications = export.get("verifications")
        if not isinstance(reports, list) or not isinstance(verifications, list):
            raise ValueError("CONNECT recovery registry export collections are invalid.")
        payload = {key: export[key] for key in ("format", "reports", "verifications")}
        canonical = json.dumps(
            payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
        ).encode("ascii")
        digest = hashlib.sha256(canonical).hexdigest()
        if not isinstance(export.get("export_sha256"), str) or not hmac.compare_digest(
            digest, export["export_sha256"]
        ):
            raise ValueError("CONNECT recovery registry export digest mismatch.")
        previous = "0" * 64
        seen: set[str] = set()
        report_digests: set[str] = set()
        for record in reports:
            if not isinstance(record, dict) or set(record) != {
                "report_id", "report_sha256", "key_id", "created_at",
                "envelope", "previous_hash", "event_hash"
            }:
                raise ValueError("CONNECT recovery registry report record is invalid.")
            if record["previous_hash"] != previous:
                raise ValueError("CONNECT recovery registry report chain mismatch.")
            envelope = record["envelope"]
            if not isinstance(envelope, dict) or envelope.get("format") != "parmar-connect-signed-recovery-report-v1":
                raise ValueError("CONNECT recovery registry report envelope is invalid.")
            if envelope.get("key_id") != record["key_id"]:
                raise ValueError("CONNECT recovery registry report key ID mismatch.")
            report_bytes = SQLiteInvitationRegistry.serialize_recovery_validation_report(envelope.get("report"))
            report_digest = hashlib.sha256(report_bytes).hexdigest()
            if report_digest != record["report_sha256"] or envelope.get("report_sha256") != report_digest:
                raise ValueError("CONNECT recovery registry report digest mismatch.")
            signature = envelope.get("signature")
            if not isinstance(signature, str) or len(signature) != 64 or any(
                char not in "0123456789abcdef" for char in signature
            ):
                raise ValueError("CONNECT recovery registry report signature encoding is invalid.")
            if report_digest in report_digests:
                raise ValueError("CONNECT recovery registry contains duplicate reports.")
            expected = SQLiteInvitationRegistry._recovery_report_record_hash(
                record["report_id"], report_digest, record["key_id"], record["created_at"], previous
            )
            if not isinstance(record["event_hash"], str) or not hmac.compare_digest(
                expected, record["event_hash"]
            ):
                raise ValueError("CONNECT recovery registry report event hash mismatch.")
            report_digests.add(report_digest)
            previous = record["event_hash"]
        previous = "0" * 64
        for record in verifications:
            if not isinstance(record, dict) or set(record) != {
                "verification_id", "report_sha256", "key_id", "verified_at",
                "previous_hash", "event_hash"
            }:
                raise ValueError("CONNECT recovery registry verification record is invalid.")
            if record["report_sha256"] not in report_digests or record["previous_hash"] != previous:
                raise ValueError("CONNECT recovery registry verification chain/reference mismatch.")
            expected = SQLiteInvitationRegistry._recovery_report_verification_hash(
                record["report_sha256"], record["key_id"], record["verified_at"], previous
            )
            if not isinstance(record["event_hash"], str) or not hmac.compare_digest(
                expected, record["event_hash"]
            ):
                raise ValueError("CONNECT recovery registry verification event hash mismatch.")
            previous = record["event_hash"]
        return True

    @staticmethod
    def _recovery_registry_export_anchor_fields(export: dict[str, object]) -> dict[str, object]:
        """Validate an export and derive the exact registry heads bound by its signature."""
        SQLiteInvitationRegistry.verify_recovery_report_registry_export(export)
        reports = export["reports"]
        verifications = export["verifications"]
        return {
            "export_sha256": export["export_sha256"],
            "report_count": len(reports),
            "verification_count": len(verifications),
            "report_head_hash": reports[-1]["event_hash"] if reports else "0" * 64,
            "verification_head_hash": verifications[-1]["event_hash"] if verifications else "0" * 64,
        }

    @staticmethod
    def _canonical_signed_recovery_registry_export_payload(
        key_id: str, export: dict[str, object], anchor_fields: dict[str, object]
    ) -> bytes:
        payload = {
            "format": "parmar-connect-signed-recovery-registry-export-v1",
            "key_id": key_id,
            "export": export,
            "anchor": anchor_fields,
        }
        try:
            return json.dumps(
                payload, sort_keys=True, separators=(",", ":"),
                ensure_ascii=True, allow_nan=False,
            ).encode("ascii")
        except (TypeError, ValueError, UnicodeError) as exc:
            raise ValueError("CONNECT recovery registry export cannot be signed.") from exc

    @staticmethod
    def sign_recovery_report_registry_export(
        export: dict[str, object], key: bytes, key_id: str
    ) -> dict[str, object]:
        """Authenticate a verified detached registry export for independent custody."""
        SQLiteInvitationRegistry._validate_backup_signing_inputs(key, key_id)
        anchor_fields = SQLiteInvitationRegistry._recovery_registry_export_anchor_fields(export)
        signature = hmac.new(
            key,
            SQLiteInvitationRegistry._canonical_signed_recovery_registry_export_payload(
                key_id, export, anchor_fields
            ),
            hashlib.sha256,
        ).hexdigest()
        return {
            "format": "parmar-connect-signed-recovery-registry-export-v1",
            "key_id": key_id,
            "export": export,
            "anchor": anchor_fields,
            "signature": signature,
        }

    @staticmethod
    def verify_signed_recovery_report_registry_export(
        envelope: dict[str, object], key: bytes, expected_key_id: str
    ) -> dict[str, object]:
        """Verify caller-key authentication and every chain in a detached export."""
        SQLiteInvitationRegistry._validate_backup_signing_inputs(key, expected_key_id)
        required = {"format", "key_id", "export", "anchor", "signature"}
        if not isinstance(envelope, dict) or set(envelope) != required:
            raise ValueError("CONNECT signed recovery registry export envelope is invalid.")
        if envelope["format"] != "parmar-connect-signed-recovery-registry-export-v1":
            raise ValueError("CONNECT signed recovery registry export format is unsupported.")
        key_id = SQLiteInvitationRegistry._backup_key_id(envelope["key_id"])
        if not hmac.compare_digest(key_id, expected_key_id):
            raise ValueError("CONNECT recovery registry export key ID mismatch.")
        export = envelope["export"]
        if not isinstance(export, dict):
            raise ValueError("CONNECT signed recovery registry export payload is invalid.")
        anchor_fields = SQLiteInvitationRegistry._recovery_registry_export_anchor_fields(export)
        if not isinstance(envelope["anchor"], dict) or set(envelope["anchor"]) != set(anchor_fields):
            raise ValueError("CONNECT recovery registry export anchor metadata is invalid.")
        for field, expected_value in anchor_fields.items():
            supplied = envelope["anchor"][field]
            if type(supplied) is not type(expected_value) or supplied != expected_value:
                raise ValueError("CONNECT recovery registry export anchor binding mismatch.")
        signature = envelope["signature"]
        if not isinstance(signature, str) or len(signature) != 64 or any(
            char not in "0123456789abcdef" for char in signature
        ):
            raise ValueError("CONNECT recovery registry export signature encoding is invalid.")
        expected_signature = hmac.new(
            key,
            SQLiteInvitationRegistry._canonical_signed_recovery_registry_export_payload(
                key_id, export, anchor_fields
            ),
            hashlib.sha256,
        ).hexdigest()
        if not hmac.compare_digest(signature, expected_signature):
            raise ValueError("CONNECT recovery registry export signature verification failed.")
        return export

    def list_retained_recovery_reports(self, *, limit: int = 100) -> list[dict[str, object]]:
        if type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError("CONNECT recovery report limit must be between 1 and 500.")
        with self._connect() as db:
            rows = db.execute(
                "SELECT report_id, report_sha256, key_id, created_at, previous_hash, event_hash "
                "FROM connect_recovery_reports ORDER BY rowid DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(row) for row in rows]

    def verify_backup_key_audit_chain(self) -> bool:
        """Verify local hash-chain consistency; this is not an external trust anchor."""
        with self._connect() as db:
            rows = db.execute(
                "SELECT event_type, key_id, occurred_at, details_json, previous_hash, event_hash "
                "FROM connect_backup_key_events ORDER BY event_id"
            ).fetchall()
        previous_hash = "0" * 64
        for row in rows:
            event = {
                "event_type": row["event_type"], "key_id": row["key_id"],
                "occurred_at": row["occurred_at"], "details_json": row["details_json"],
                "previous_hash": row["previous_hash"],
            }
            expected = hashlib.sha256(
                json.dumps(event, sort_keys=True, separators=(",", ":")).encode("ascii")
            ).hexdigest()
            if row["previous_hash"] != previous_hash or not hmac.compare_digest(
                row["event_hash"], expected
            ):
                raise sqlite3.DatabaseError("CONNECT backup key audit chain integrity failure.")
            previous_hash = row["event_hash"]
        return True

    def list_backup_key_audit_events(self, *, limit: int = 100) -> list[dict[str, object]]:
        if type(limit) is not int or not 1 <= limit <= 1000:
            raise ValueError("CONNECT backup audit event limit must be between 1 and 1000.")
        with self._connect() as db:
            rows = db.execute(
                "SELECT event_id, event_type, key_id, occurred_at, details_json, "
                "previous_hash, event_hash FROM connect_backup_key_events "
                "ORDER BY event_id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [
            {
                "event_id": row["event_id"], "event_type": row["event_type"],
                "key_id": row["key_id"], "occurred_at": row["occurred_at"],
                "details": json.loads(row["details_json"]),
                "previous_hash": row["previous_hash"], "event_hash": row["event_hash"],
            }
            for row in rows
        ]

    @staticmethod
    def _canonical_backup_key_checkpoint_payload(checkpoint: dict[str, object]) -> bytes:
        payload = {
            "format": checkpoint["format"],
            "event_count": checkpoint["event_count"],
            "head_event_id": checkpoint["head_event_id"],
            "head_hash": checkpoint["head_hash"],
        }
        return json.dumps(
            payload, sort_keys=True, separators=(",", ":"),
            ensure_ascii=True, allow_nan=False,
        ).encode("ascii")

    def create_backup_key_audit_checkpoint(self) -> dict[str, object]:
        """Export a digest-protected head checkpoint for independent retention."""
        self.verify_backup_key_audit_chain()
        with self._connect() as db:
            row = db.execute(
                "SELECT COUNT(*) AS event_count, "
                "COALESCE(MAX(event_id), 0) AS head_event_id "
                "FROM connect_backup_key_events"
            ).fetchone()
            head = db.execute(
                "SELECT event_hash FROM connect_backup_key_events "
                "ORDER BY event_id DESC LIMIT 1"
            ).fetchone()
        checkpoint: dict[str, object] = {
            "format": "parmar-connect-backup-audit-checkpoint-v1",
            "event_count": int(row["event_count"]),
            "head_event_id": int(row["head_event_id"]),
            "head_hash": str(head["event_hash"]) if head else "0" * 64,
        }
        checkpoint["checkpoint_sha256"] = hashlib.sha256(
            self._canonical_backup_key_checkpoint_payload(checkpoint)
        ).hexdigest()
        return checkpoint

    def verify_backup_key_audit_checkpoint(
        self, checkpoint: dict[str, object]
    ) -> bool:
        """Verify a locally retained audit prefix against an external checkpoint.

        Store the returned checkpoint outside this database in an independently
        controlled system. The digest detects corruption; external custody is
        what makes the checkpoint an independent trust anchor.
        """
        required = {
            "format", "event_count", "head_event_id", "head_hash",
            "checkpoint_sha256",
        }
        if not isinstance(checkpoint, dict) or set(checkpoint) != required:
            raise ValueError("CONNECT backup audit checkpoint shape is invalid.")
        if checkpoint["format"] != "parmar-connect-backup-audit-checkpoint-v1":
            raise ValueError("CONNECT backup audit checkpoint format is unsupported.")
        count = checkpoint["event_count"]
        head_id = checkpoint["head_event_id"]
        head_hash = checkpoint["head_hash"]
        digest = checkpoint["checkpoint_sha256"]
        if (
            type(count) is not int or count < 0
            or type(head_id) is not int or head_id < 0
            or not isinstance(head_hash, str) or len(head_hash) != 64
            or any(char not in "0123456789abcdef" for char in head_hash)
            or not isinstance(digest, str) or len(digest) != 64
            or any(char not in "0123456789abcdef" for char in digest)
            or (count == 0 and (head_id != 0 or head_hash != "0" * 64))
            or (count > 0 and head_id == 0)
        ):
            raise ValueError("CONNECT backup audit checkpoint fields are invalid.")
        expected_digest = hashlib.sha256(
            self._canonical_backup_key_checkpoint_payload(checkpoint)
        ).hexdigest()
        if not hmac.compare_digest(digest, expected_digest):
            raise ValueError("CONNECT backup audit checkpoint digest mismatch.")

        with self._connect() as db:
            rows = db.execute(
                "SELECT event_id, event_type, key_id, occurred_at, details_json, "
                "previous_hash, event_hash FROM connect_backup_key_events "
                "ORDER BY event_id LIMIT ?", (count,)
            ).fetchall()
        if len(rows) != count:
            raise sqlite3.DatabaseError("CONNECT backup audit checkpoint prefix is missing.")
        previous_hash = "0" * 64
        for row in rows:
            event = {
                "event_type": row["event_type"], "key_id": row["key_id"],
                "occurred_at": row["occurred_at"], "details_json": row["details_json"],
                "previous_hash": row["previous_hash"],
            }
            calculated = hashlib.sha256(
                json.dumps(event, sort_keys=True, separators=(",", ":")).encode("ascii")
            ).hexdigest()
            if row["previous_hash"] != previous_hash or not hmac.compare_digest(
                row["event_hash"], calculated
            ):
                raise sqlite3.DatabaseError("CONNECT backup audit checkpoint chain mismatch.")
            previous_hash = row["event_hash"]
        if count == 0:
            return True
        if (
            int(rows[-1]["event_id"]) != head_id
            or not hmac.compare_digest(previous_hash, head_hash)
        ):
            raise sqlite3.DatabaseError("CONNECT backup audit checkpoint head mismatch.")
        return True

    @staticmethod
    def _canonical_signed_backup_key_checkpoint_payload(checkpoint: dict[str, object], key_id: str) -> bytes:
        return json.dumps(
            {"format": "parmar-connect-signed-backup-audit-checkpoint-v1", "key_id": key_id, "checkpoint": checkpoint},
            sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False,
        ).encode("ascii")

    def sign_backup_key_audit_checkpoint(self, key: bytes, key_id: str) -> dict[str, object]:
        """Create an HMAC-authenticated checkpoint for independent custody."""
        if not isinstance(key, bytes) or len(key) < 32:
            raise ValueError("CONNECT backup checkpoint signing key must be at least 32 bytes.")
        key_id = self._backup_key_id(key_id)
        checkpoint = self.create_backup_key_audit_checkpoint()
        signature = hmac.new(key, self._canonical_signed_backup_key_checkpoint_payload(checkpoint, key_id), hashlib.sha256).hexdigest()
        return {"format": "parmar-connect-signed-backup-audit-checkpoint-v1", "key_id": key_id, "checkpoint": checkpoint, "signature": signature}

    def verify_signed_backup_key_audit_checkpoint(self, signed_checkpoint: dict[str, object], key: bytes, expected_key_id: str) -> dict[str, object]:
        """Authenticate an external checkpoint before it is used as a trust anchor."""
        if not isinstance(key, bytes) or len(key) < 32:
            raise ValueError("CONNECT backup checkpoint verification key must be at least 32 bytes.")
        expected_key_id = self._backup_key_id(expected_key_id)
        required = {"format", "key_id", "checkpoint", "signature"}
        if not isinstance(signed_checkpoint, dict) or set(signed_checkpoint) != required:
            raise ValueError("CONNECT signed backup checkpoint shape is invalid.")
        if signed_checkpoint["format"] != "parmar-connect-signed-backup-audit-checkpoint-v1":
            raise ValueError("CONNECT signed backup checkpoint format is unsupported.")
        key_id = self._backup_key_id(signed_checkpoint["key_id"])
        if not hmac.compare_digest(key_id, expected_key_id):
            raise ValueError("CONNECT backup checkpoint key ID mismatch.")
        checkpoint = signed_checkpoint["checkpoint"]
        if not isinstance(checkpoint, dict):
            raise ValueError("CONNECT signed backup checkpoint payload is invalid.")
        self.verify_backup_key_audit_checkpoint_shape(checkpoint)
        signature = signed_checkpoint["signature"]
        if not isinstance(signature, str) or len(signature) != 64 or any(ch not in "0123456789abcdef" for ch in signature):
            raise ValueError("CONNECT backup checkpoint signature is invalid.")
        expected = hmac.new(key, self._canonical_signed_backup_key_checkpoint_payload(checkpoint, key_id), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            raise ValueError("CONNECT backup checkpoint signature mismatch.")
        return dict(checkpoint)

    def verify_backup_key_audit_checkpoint_shape(self, checkpoint: dict[str, object]) -> bool:
        """Validate checkpoint structure and digest without requiring a local chain."""
        required = {"format", "event_count", "head_event_id", "head_hash", "checkpoint_sha256"}
        if not isinstance(checkpoint, dict) or set(checkpoint) != required:
            raise ValueError("CONNECT backup audit checkpoint shape is invalid.")
        if checkpoint["format"] != "parmar-connect-backup-audit-checkpoint-v1":
            raise ValueError("CONNECT backup audit checkpoint format is unsupported.")
        count, head_id = checkpoint["event_count"], checkpoint["head_event_id"]
        head_hash, digest = checkpoint["head_hash"], checkpoint["checkpoint_sha256"]
        if (type(count) is not int or count < 0 or type(head_id) is not int or head_id < 0 or
            not isinstance(head_hash, str) or len(head_hash) != 64 or any(ch not in "0123456789abcdef" for ch in head_hash) or
            not isinstance(digest, str) or len(digest) != 64 or any(ch not in "0123456789abcdef" for ch in digest) or
            (count == 0 and (head_id != 0 or head_hash != "0" * 64)) or (count > 0 and head_id == 0)):
            raise ValueError("CONNECT backup audit checkpoint fields are invalid.")
        expected = hashlib.sha256(self._canonical_backup_key_checkpoint_payload(checkpoint)).hexdigest()
        if not hmac.compare_digest(digest, expected):
            raise ValueError("CONNECT backup audit checkpoint digest mismatch.")
        return True
    @staticmethod
    def _verify_backup_audit_checkpoint_in_artifact(
        backup_path: str | Path, checkpoint: dict[str, object]
    ) -> bool:
        """Verify a checkpoint against audit rows inside the read-only backup."""
        required = {"format", "event_count", "head_event_id", "head_hash", "checkpoint_sha256"}
        if not isinstance(checkpoint, dict) or set(checkpoint) != required:
            raise ValueError("CONNECT backup audit checkpoint shape is invalid.")
        count, head_id = checkpoint["event_count"], checkpoint["head_event_id"]
        head_hash, digest = checkpoint["head_hash"], checkpoint["checkpoint_sha256"]
        if (
            checkpoint["format"] != "parmar-connect-backup-audit-checkpoint-v1"
            or type(count) is not int or count < 0
            or type(head_id) is not int or head_id < 0
            or not isinstance(head_hash, str) or len(head_hash) != 64
            or any(ch not in "0123456789abcdef" for ch in head_hash)
            or not isinstance(digest, str) or len(digest) != 64
            or any(ch not in "0123456789abcdef" for ch in digest)
            or (count == 0 and (head_id != 0 or head_hash != "0" * 64))
            or (count > 0 and head_id == 0)
        ):
            raise ValueError("CONNECT backup audit checkpoint fields are invalid.")
        expected = hashlib.sha256(
            SQLiteInvitationRegistry._canonical_backup_key_checkpoint_payload(checkpoint)
        ).hexdigest()
        if not hmac.compare_digest(digest, expected):
            raise ValueError("CONNECT backup audit checkpoint digest mismatch.")
        path = Path(backup_path).expanduser()
        uri = path.resolve().as_uri() + "?mode=ro"
        try:
            with sqlite3.connect(uri, uri=True, timeout=10.0) as db:
                schema_version = int(db.execute("PRAGMA user_version").fetchone()[0])
                if schema_version != 0:
                    raise sqlite3.DatabaseError(
                        f"CONNECT backup schema version {schema_version} is unsupported; expected 0."
                    )
                tables = {row[0] for row in db.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()}
                required_columns = {
                    "connect_backup_key_events": {
                        "event_id", "event_type", "key_id", "occurred_at", "details_json",
                        "previous_hash", "event_hash",
                    },
                    "connect_backup_signing_keys": {
                        "key_id", "status", "created_at", "retired_at", "revoked_at",
                    },
                    "connect_invitations": {
                        "invitation_id", "owner_id", "token_digest", "scopes_json",
                        "created_at", "expires_at", "status",
                    },
                    "connect_requests": {
                        "request_id", "invitation_id", "owner_id", "client_id", "client_name",
                        "requested_scopes_json", "created_at", "status", "approved_scopes_json", "decided_at",
                    },
                    "connect_oauth_codes": {
                        "code_id", "request_id", "owner_id", "client_id", "redirect_uri",
                        "code_digest", "code_challenge", "scopes_json", "created_at", "expires_at", "status",
                    },
                    "connect_oauth_families": {
                        "family_id", "owner_id", "client_id", "issuer", "resource",
                        "scopes_json", "created_at", "expires_at", "status",
                    },
                    "connect_oauth_access_tokens": {
                        "token_id", "family_id", "token_digest", "created_at", "expires_at", "status",
                    },
                    "connect_oauth_refresh_tokens": {
                        "refresh_id", "family_id", "token_digest", "created_at", "expires_at", "status",
                    },
                }
                missing_tables = set(required_columns) - tables
                if missing_tables:
                    raise sqlite3.DatabaseError(
                        "CONNECT backup schema is missing required tables: " + ", ".join(sorted(missing_tables))
                    )
                for table, expected_columns in required_columns.items():
                    actual_columns = {row[1] for row in db.execute(f'PRAGMA table_info("{table}")').fetchall()}
                    missing_columns = expected_columns - actual_columns
                    if missing_columns:
                        raise sqlite3.DatabaseError(
                            f"CONNECT backup table {table} is missing required columns: "
                            + ", ".join(sorted(missing_columns))
                        )
                rows = db.execute(
                    "SELECT event_id, event_type, key_id, occurred_at, details_json, "
                    "previous_hash, event_hash FROM connect_backup_key_events "
                    "ORDER BY event_id LIMIT ?", (count,)
                ).fetchall()
        except sqlite3.DatabaseError:
            raise
        if len(rows) != count:
            raise sqlite3.DatabaseError("CONNECT backup audit checkpoint prefix is missing from backup.")
        previous_hash = "0" * 64
        for row in rows:
            event = {
                "event_type": row[1], "key_id": row[2], "occurred_at": row[3],
                "details_json": row[4], "previous_hash": row[5],
            }
            calculated = hashlib.sha256(
                json.dumps(event, sort_keys=True, separators=(",", ":")).encode("ascii")
            ).hexdigest()
            if row[5] != previous_hash or not hmac.compare_digest(row[6], calculated):
                raise sqlite3.DatabaseError("CONNECT backup audit checkpoint chain mismatch.")
            previous_hash = row[6]
        if count and (int(rows[-1][0]) != head_id or not hmac.compare_digest(previous_hash, head_hash)):
            raise sqlite3.DatabaseError("CONNECT backup audit checkpoint head mismatch in backup.")
        return True
    def create_recovery_validation_report(
        self, backup_path: str | Path, backup_manifest: dict[str, object],
        backup_key: bytes, backup_key_id: str,
        signed_trusted_checkpoint: dict[str, object], checkpoint_key: bytes,
        checkpoint_key_id: str, candidate_checkpoint: dict[str, object]
    ) -> dict[str, object]:
        """Produce a non-mutating report for separately authenticated recovery evidence.

        The backup manifest authenticates the exact backup artifact. The signed
        trusted checkpoint is additionally verified against the audit rows inside
        that read-only backup, then candidate continuity is checked against this
        registry. No restore or live-path change is performed.
        """
        SQLiteInvitationRegistry.verify_signed_database_backup_manifest(
            backup_path, backup_manifest, backup_key, backup_key_id
        )
        trusted_checkpoint = self.verify_signed_backup_key_audit_checkpoint(
            signed_trusted_checkpoint, checkpoint_key, checkpoint_key_id
        )
        # Bind the independent trust anchor to the actual audit rows in this backup.
        self._verify_backup_audit_checkpoint_in_artifact(backup_path, trusted_checkpoint)
        audit = self.verify_backup_key_audit_recovery(
            candidate_checkpoint, signed_trusted_checkpoint, checkpoint_key, checkpoint_key_id
        )
        evidence = backup_manifest["evidence"]
        required_tables = (
            "connect_backup_key_events",
            "connect_backup_signing_keys",
            "connect_invitations",
            "connect_requests",
            "connect_oauth_codes",
            "connect_oauth_families",
            "connect_oauth_access_tokens",
            "connect_oauth_refresh_tokens",
        )
        table_inventory = tuple(evidence["tables"])
        return {
            "format": "parmar-connect-recovery-validation-report-v1",
            "status": "validated",
            "backup": {
                "sha256": evidence["sha256"],
                "size_bytes": evidence["size_bytes"],
                "integrity": evidence["integrity"],
                "foreign_keys": evidence["foreign_keys"],
                "manifest_key_id": backup_manifest["signature"]["key_id"],
            },
            "schema": {
                "user_version": evidence["schema_version"],
                "application_id": evidence["application_id"],
                "tables": table_inventory,
                "required_tables": required_tables,
                "required_tables_verified": set(required_tables).issubset(table_inventory),
                "required_columns_verified": True,
                "compatibility_profile": "parmar-connect-recovery-schema-v1",
            },
            "audit": {**audit, "trusted_checkpoint_in_backup": True},
            "restore_performed": False,
            "live_database_modified": False,
            "limitations": [
                "The trusted checkpoint is bound to the backup audit prefix; the candidate checkpoint represents the current registry and may be newer than the backup snapshot.",
                "The signed backup manifest and signed audit checkpoint must be retained as one independently protected recovery set.",
                "Restore remains a separate explicit operation to a new destination path.",
            ],
        }
    @staticmethod
    def serialize_recovery_validation_report(report: dict[str, object]) -> bytes:
        """Return deterministic canonical UTF-8 JSON for a validated recovery report."""
        if not isinstance(report, dict) or report.get("format") != "parmar-connect-recovery-validation-report-v1":
            raise ValueError("CONNECT recovery report format is invalid.")
        if report.get("status") != "validated":
            raise ValueError("CONNECT recovery report is not validated.")
        required = {"format", "status", "backup", "schema", "audit", "restore_performed", "live_database_modified", "limitations"}
        if set(report) != required:
            raise ValueError("CONNECT recovery report fields are incomplete or unexpected.")
        if report["restore_performed"] is not False or report["live_database_modified"] is not False:
            raise ValueError("CONNECT recovery report safety flags are invalid.")
        try:
            return json.dumps(
                report, sort_keys=True, separators=(",", ":"),
                ensure_ascii=True, allow_nan=False,
            ).encode("ascii")
        except (TypeError, ValueError, UnicodeError) as exc:
            raise ValueError("CONNECT recovery report cannot be canonically serialized.") from exc

    @staticmethod
    def _canonical_signed_recovery_report_payload(
        report: dict[str, object], key_id: str
    ) -> bytes:
        payload = {
            "format": "parmar-connect-signed-recovery-report-v1",
            "key_id": key_id,
            "report": report,
            "report_sha256": hashlib.sha256(
                SQLiteInvitationRegistry.serialize_recovery_validation_report(report)
            ).hexdigest(),
        }
        return json.dumps(
            payload, sort_keys=True, separators=(",", ":"),
            ensure_ascii=True, allow_nan=False,
        ).encode("ascii")

    @staticmethod
    def sign_recovery_validation_report(
        report: dict[str, object], key: bytes, key_id: str
    ) -> dict[str, object]:
        """Authenticate a deterministic recovery report with a caller-managed HMAC key."""
        SQLiteInvitationRegistry._validate_backup_signing_inputs(key, key_id)
        payload = SQLiteInvitationRegistry.serialize_recovery_validation_report(report)
        digest = hashlib.sha256(payload).hexdigest()
        signed_payload = SQLiteInvitationRegistry._canonical_signed_recovery_report_payload(report, key_id)
        signature = hmac.new(key, signed_payload, hashlib.sha256).hexdigest()
        return {
            "format": "parmar-connect-signed-recovery-report-v1",
            "key_id": key_id,
            "report": json.loads(payload.decode("ascii")),
            "report_sha256": digest,
            "signature": signature,
        }

    @staticmethod
    def verify_signed_recovery_validation_report(
        envelope: dict[str, object], key: bytes, expected_key_id: str
    ) -> dict[str, object]:
        """Verify report schema, canonical digest, key identity, and HMAC signature."""
        SQLiteInvitationRegistry._validate_backup_signing_inputs(key, expected_key_id)
        required = {"format", "key_id", "report", "report_sha256", "signature"}
        if not isinstance(envelope, dict) or set(envelope) != required:
            raise ValueError("CONNECT signed recovery report envelope is invalid.")
        if envelope["format"] != "parmar-connect-signed-recovery-report-v1":
            raise ValueError("CONNECT signed recovery report format is unsupported.")
        key_id = SQLiteInvitationRegistry._backup_key_id(envelope["key_id"])
        if not hmac.compare_digest(key_id, expected_key_id):
            raise ValueError("CONNECT recovery report key ID mismatch.")
        report = envelope["report"]
        canonical = SQLiteInvitationRegistry.serialize_recovery_validation_report(report)
        digest = hashlib.sha256(canonical).hexdigest()
        supplied_digest = envelope["report_sha256"]
        if not isinstance(supplied_digest, str) or len(supplied_digest) != 64 or any(ch not in "0123456789abcdef" for ch in supplied_digest):
            raise ValueError("CONNECT recovery report digest encoding is invalid.")
        if not hmac.compare_digest(supplied_digest, digest):
            raise ValueError("CONNECT recovery report digest mismatch.")
        signature = envelope["signature"]
        if not isinstance(signature, str) or len(signature) != 64 or any(ch not in "0123456789abcdef" for ch in signature):
            raise ValueError("CONNECT recovery report signature encoding is invalid.")
        signed_payload = SQLiteInvitationRegistry._canonical_signed_recovery_report_payload(report, key_id)
        expected_signature = hmac.new(key, signed_payload, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected_signature):
            raise ValueError("CONNECT recovery report signature verification failed.")
        return json.loads(canonical.decode("ascii"))

    def verify_backup_key_audit_recovery(
        self, candidate: dict[str, object], signed_trusted_checkpoint: dict[str, object],
        key: bytes, expected_key_id: str
    ) -> dict[str, object]:
        """Verify an externally anchored checkpoint and its local chain continuity.

        The caller retrieves the signed anchor from independent custody. Both the
        trusted prefix and candidate must exist in this local event chain; this
        establishes ancestry through the hash-chained rows rather than position alone.
        No remote I/O or database restore is performed.
        """
        trusted = self.verify_signed_backup_key_audit_checkpoint(
            signed_trusted_checkpoint, key, expected_key_id
        )
        self.verify_backup_key_audit_checkpoint_progress(candidate, trusted)
        self.verify_backup_key_audit_checkpoint(trusted)
        self.verify_backup_key_audit_checkpoint(candidate)
        return {
            "status": "verified",
            "trusted_checkpoint_sha256": trusted["checkpoint_sha256"],
            "candidate_checkpoint_sha256": candidate["checkpoint_sha256"],
            "candidate_event_count": candidate["event_count"],
            "candidate_head_event_id": candidate["head_event_id"],
        }
    def verify_backup_key_audit_checkpoint_progress(
        self, candidate: dict[str, object], trusted: dict[str, object]
    ) -> bool:
        """Reject rollback against an independently retrieved trusted checkpoint.

        This checks monotonic position and exact equality at the same position.
        It does not prove ancestry between two different checkpoint heads; callers
        must also verify the candidate against the local event chain and obtain
        the trusted checkpoint from independent custody.
        """
        required = {"format", "event_count", "head_event_id", "head_hash", "checkpoint_sha256"}

        def validate(value: dict[str, object]) -> tuple[int, int, str, str]:
            if not isinstance(value, dict) or set(value) != required:
                raise ValueError("CONNECT backup audit checkpoint shape is invalid.")
            if value["format"] != "parmar-connect-backup-audit-checkpoint-v1":
                raise ValueError("CONNECT backup audit checkpoint format is unsupported.")
            count, head_id = value["event_count"], value["head_event_id"]
            head_hash, digest = value["head_hash"], value["checkpoint_sha256"]
            if (
                type(count) is not int or count < 0
                or type(head_id) is not int or head_id < 0
                or not isinstance(head_hash, str) or len(head_hash) != 64
                or any(ch not in "0123456789abcdef" for ch in head_hash)
                or not isinstance(digest, str) or len(digest) != 64
                or any(ch not in "0123456789abcdef" for ch in digest)
                or (count == 0 and (head_id != 0 or head_hash != "0" * 64))
                or (count > 0 and head_id == 0)
            ):
                raise ValueError("CONNECT backup audit checkpoint fields are invalid.")
            expected = hashlib.sha256(
                self._canonical_backup_key_checkpoint_payload(value)
            ).hexdigest()
            if not hmac.compare_digest(digest, expected):
                raise ValueError("CONNECT backup audit checkpoint digest mismatch.")
            return count, head_id, head_hash, digest

        candidate_count, candidate_id, candidate_hash, candidate_digest = validate(candidate)
        trusted_count, trusted_id, trusted_hash, trusted_digest = validate(trusted)
        if candidate_count < trusted_count or candidate_id < trusted_id:
            raise sqlite3.DatabaseError("CONNECT backup audit checkpoint rollback detected.")
        if candidate_count == trusted_count:
            if (
                candidate_id != trusted_id
                or not hmac.compare_digest(candidate_hash, trusted_hash)
                or not hmac.compare_digest(candidate_digest, trusted_digest)
            ):
                raise sqlite3.DatabaseError("CONNECT backup audit checkpoint fork detected.")
            return True
        if candidate_id <= trusted_id:
            raise sqlite3.DatabaseError("CONNECT backup audit checkpoint position is invalid.")
        return True

    def enqueue_backup_key_audit_checkpoint(self) -> dict[str, object]:
        """Persist a checkpoint in a retry-safe outbox; performs no network I/O."""
        checkpoint = self.create_backup_key_audit_checkpoint()
        checkpoint_json = json.dumps(
            checkpoint, sort_keys=True, separators=(",", ":"),
            ensure_ascii=True, allow_nan=False,
        )
        digest = str(checkpoint["checkpoint_sha256"])
        timestamp = datetime.now(timezone.utc).isoformat()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                """INSERT OR IGNORE INTO connect_backup_checkpoint_outbox
                (checkpoint_sha256, checkpoint_json, status, attempts, created_at)
                VALUES (?, ?, 'pending', 0, ?)""",
                (digest, checkpoint_json, timestamp),
            )
            row = db.execute(
                "SELECT checkpoint_sha256, status, attempts, receipt_id "
                "FROM connect_backup_checkpoint_outbox WHERE checkpoint_sha256=?",
                (digest,),
            ).fetchone()
            db.commit()
        return dict(row)

    def enqueue_recovery_report_registry_export(
        self, signed_export: dict[str, object], key: bytes, key_id: str
    ) -> dict[str, object]:
        """Verify and enqueue a signed recovery export without performing network I/O."""
        export = self.verify_signed_recovery_report_registry_export(signed_export, key, key_id)
        digest = str(export["export_sha256"])
        envelope_json = json.dumps(
            signed_export, sort_keys=True, separators=(",", ":"),
            ensure_ascii=True, allow_nan=False,
        )
        timestamp = datetime.now(timezone.utc).isoformat()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                """INSERT OR IGNORE INTO connect_backup_checkpoint_outbox
                (checkpoint_sha256, checkpoint_json, status, attempts, created_at)
                VALUES (?, ?, 'pending', 0, ?)""",
                (digest, envelope_json, timestamp),
            )
            row = db.execute(
                "SELECT checkpoint_json, status, attempts, receipt_id "
                "FROM connect_backup_checkpoint_outbox WHERE checkpoint_sha256=?",
                (digest,),
            ).fetchone()
            if row is None or not hmac.compare_digest(row["checkpoint_json"], envelope_json):
                db.rollback()
                raise sqlite3.DatabaseError(
                    "CONNECT recovery export digest is already bound to a different outbox payload."
                )
            db.commit()
        return {
            "checkpoint_sha256": digest,
            "status": row["status"],
            "attempts": int(row["attempts"]),
            "receipt_id": row["receipt_id"],
        }

    def deliver_recovery_report_registry_export(
        self, signed_export: dict[str, object], key: bytes, key_id: str,
        transport: object, *, receipt_key: bytes, receipt_key_id: str
    ) -> dict[str, object]:
        """Deliver a verified signed export through the existing leased receipt lifecycle."""
        export = self.verify_signed_recovery_report_registry_export(signed_export, key, key_id)
        digest = str(export["export_sha256"])
        expected_json = json.dumps(
            signed_export, sort_keys=True, separators=(",", ":"),
            ensure_ascii=True, allow_nan=False,
        )
        with self._connect() as db:
            row = db.execute(
                "SELECT checkpoint_json FROM connect_backup_checkpoint_outbox "
                "WHERE checkpoint_sha256=?", (digest,)
            ).fetchone()
        if row is None:
            raise KeyError("CONNECT recovery registry export is not present in the outbox.")
        if not hmac.compare_digest(row["checkpoint_json"], expected_json):
            raise sqlite3.DatabaseError(
                "CONNECT recovery export outbox payload does not match the supplied signed export."
            )
        return self.deliver_backup_key_audit_checkpoint(
            digest, transport, receipt_key=receipt_key, receipt_key_id=receipt_key_id,
            _recovery_export=True,
        )

    @staticmethod
    def _checkpoint_receipt_payload(receipt: dict[str, object]) -> bytes:
        payload = {"receipt_id": receipt["receipt_id"], "checkpoint_sha256": receipt["checkpoint_sha256"], "idempotency_key": receipt["idempotency_key"], "key_id": receipt["key_id"]}
        return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii")

    def deliver_backup_key_audit_checkpoint(
        self, checkpoint_sha256: str, transport: object, *,
        receipt_key: bytes, receipt_key_id: str, _recovery_export: bool = False
    ) -> dict[str, object]:
        """Deliver with a SQLite lease; stale workers cannot acknowledge newer claims."""
        if type(_recovery_export) is not bool:
            raise TypeError("CONNECT recovery export delivery marker must be boolean.")
        if (
            not isinstance(checkpoint_sha256, str) or len(checkpoint_sha256) != 64
            or any(char not in "0123456789abcdef" for char in checkpoint_sha256)
        ):
            raise ValueError("CONNECT checkpoint delivery digest is invalid.")
        if not isinstance(receipt_key, bytes) or len(receipt_key) < 32:
            raise ValueError("CONNECT receipt verification key must contain at least 32 bytes.")
        receipt_key_id = self._backup_key_id(receipt_key_id)
        if not callable(getattr(transport, "store_checkpoint", None)):
            raise TypeError("CONNECT checkpoint transport must implement store_checkpoint.")

        now = datetime.now(timezone.utc)
        timestamp = now.isoformat()
        lease_expiry = (now + timedelta(minutes=5)).isoformat()
        claim_token = secrets.token_hex(32)
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT checkpoint_json, status, attempts FROM connect_backup_checkpoint_outbox "
                "WHERE checkpoint_sha256=?", (checkpoint_sha256,)
            ).fetchone()
            if row is None:
                db.rollback()
                raise KeyError("CONNECT checkpoint is not present in the outbox.")
            if row["status"] == "acknowledged":
                db.commit()
                return {
                    "status": "acknowledged", "checkpoint_sha256": checkpoint_sha256,
                    "receipt_id": self._outbox_receipt(checkpoint_sha256),
                    "attempts": int(row["attempts"]),
                }
            claim = db.execute(
                "SELECT lease_expires_at FROM connect_backup_checkpoint_claims "
                "WHERE checkpoint_sha256=?", (checkpoint_sha256,)
            ).fetchone()
            if claim is not None and datetime.fromisoformat(claim["lease_expires_at"]) > now:
                db.commit()
                return {
                    "status": "in_progress", "checkpoint_sha256": checkpoint_sha256,
                    "retry_after_seconds": max(1, int((datetime.fromisoformat(claim["lease_expires_at"]) - now).total_seconds())),
                }
            db.execute(
                """INSERT INTO connect_backup_checkpoint_claims
                   (checkpoint_sha256, claim_token, lease_expires_at) VALUES (?, ?, ?)
                   ON CONFLICT(checkpoint_sha256) DO UPDATE SET
                   claim_token=excluded.claim_token, lease_expires_at=excluded.lease_expires_at""",
                (checkpoint_sha256, claim_token, lease_expiry),
            )
            checkpoint = json.loads(row["checkpoint_json"])
            db.execute(
                "UPDATE connect_backup_checkpoint_outbox "
                "SET attempts=attempts+1, last_attempt_at=?, last_error_code=NULL "
                "WHERE checkpoint_sha256=? AND status='pending'",
                (timestamp, checkpoint_sha256),
            )
            db.commit()

        try:
            receipt = transport.store_checkpoint(checkpoint, idempotency_key=checkpoint_sha256)
            if not isinstance(receipt, dict):
                raise ValueError("invalid_receipt")
            receipt_id = receipt.get("receipt_id")
            if (
                not isinstance(receipt_id, str) or not receipt_id
                or len(receipt_id) > 256
                or any(ord(char) < 0x21 or ord(char) > 0x7e for char in receipt_id)
                or receipt.get("checkpoint_sha256") != checkpoint_sha256
                or receipt.get("idempotency_key") != checkpoint_sha256
                or receipt.get("key_id") != receipt_key_id
                or not isinstance(receipt.get("signature"), str)
            ):
                raise ValueError("invalid_receipt")
            expected_signature = hmac.new(
                receipt_key, self._checkpoint_receipt_payload(receipt), hashlib.sha256
            ).hexdigest()
            if not hmac.compare_digest(receipt["signature"], expected_signature):
                raise ValueError("invalid_receipt")
        except Exception as exc:
            error_code = "transport_error" if not isinstance(exc, ValueError) else "invalid_receipt"
            with self._connect() as db:
                db.execute("BEGIN IMMEDIATE")
                db.execute(
                    "UPDATE connect_backup_checkpoint_outbox SET last_error_code=? "
                    "WHERE checkpoint_sha256=? AND status='pending'",
                    (error_code, checkpoint_sha256),
                )
                db.execute(
                    "DELETE FROM connect_backup_checkpoint_claims WHERE checkpoint_sha256=? AND claim_token=?",
                    (checkpoint_sha256, claim_token),
                )
                db.commit()
            return {
                "status": "pending", "checkpoint_sha256": checkpoint_sha256,
                "error_code": error_code,
            }

        acknowledged_at = datetime.now(timezone.utc).isoformat()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            claim = db.execute(
                "SELECT claim_token FROM connect_backup_checkpoint_claims WHERE checkpoint_sha256=?",
                (checkpoint_sha256,),
            ).fetchone()
            if claim is None or not hmac.compare_digest(claim["claim_token"], claim_token):
                db.rollback()
                return {
                    "status": "stale_worker", "checkpoint_sha256": checkpoint_sha256,
                    "error_code": "claim_lost",
                }
            updated = db.execute(
                """UPDATE connect_backup_checkpoint_outbox
                   SET status='acknowledged', acknowledged_at=?, receipt_id=?,
                       last_error_code=NULL
                   WHERE checkpoint_sha256=? AND status='pending'""",
                (acknowledged_at, receipt_id, checkpoint_sha256),
            )
            if updated.rowcount == 1 and _recovery_export:
                envelope_json = db.execute(
                    "SELECT checkpoint_json FROM connect_backup_checkpoint_outbox WHERE checkpoint_sha256=?",
                    (checkpoint_sha256,),
                ).fetchone()["checkpoint_json"]
                envelope_digest = hashlib.sha256(envelope_json.encode("ascii")).hexdigest()
                previous = db.execute(
                    "SELECT event_hash FROM connect_recovery_export_delivery_events ORDER BY delivery_id DESC LIMIT 1"
                ).fetchone()
                previous_hash = str(previous["event_hash"]) if previous else "0" * 64
                event_fields = {
                    "export_sha256": checkpoint_sha256,
                    "envelope_sha256": envelope_digest,
                    "receipt_id": receipt_id,
                    "receipt_key_id": receipt_key_id,
                    "acknowledged_at": acknowledged_at,
                    "previous_hash": previous_hash,
                }
                event_hash = hashlib.sha256(json.dumps(
                    event_fields, sort_keys=True, separators=(",", ":"),
                    ensure_ascii=True, allow_nan=False,
                ).encode("ascii")).hexdigest()
                db.execute(
                    """INSERT INTO connect_recovery_export_delivery_events
                       (export_sha256, envelope_sha256, receipt_id, receipt_key_id,
                        acknowledged_at, previous_hash, event_hash)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (checkpoint_sha256, envelope_digest, receipt_id, receipt_key_id,
                     acknowledged_at, previous_hash, event_hash),
                )
            db.execute(
                "DELETE FROM connect_backup_checkpoint_claims WHERE checkpoint_sha256=? AND claim_token=?",
                (checkpoint_sha256, claim_token),
            )
            db.commit()
        if updated.rowcount != 1:
            return {
                "status": "stale_worker", "checkpoint_sha256": checkpoint_sha256,
                "error_code": "claim_lost",
            }
        return {
            "status": "acknowledged", "checkpoint_sha256": checkpoint_sha256,
            "receipt_id": receipt_id,
        }

    def _outbox_receipt(self, checkpoint_sha256: str) -> str | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT receipt_id FROM connect_backup_checkpoint_outbox "
                "WHERE checkpoint_sha256=?", (checkpoint_sha256,)
            ).fetchone()
        return str(row["receipt_id"]) if row and row["receipt_id"] else None

    @staticmethod
    def _recovery_export_delivery_event_hash(fields: dict[str, object]) -> str:
        return hashlib.sha256(json.dumps(
            fields, sort_keys=True, separators=(",", ":"),
            ensure_ascii=True, allow_nan=False,
        ).encode("ascii")).hexdigest()

    def verify_recovery_export_delivery_history(self) -> bool:
        """Verify the local hash chain linking accepted recovery-export receipts."""
        with self._connect() as db:
            rows = db.execute(
                """SELECT export_sha256, envelope_sha256, receipt_id, receipt_key_id,
                          acknowledged_at, previous_hash, event_hash
                   FROM connect_recovery_export_delivery_events ORDER BY delivery_id"""
            ).fetchall()
        previous_hash = "0" * 64
        seen_exports: set[str] = set()
        for row in rows:
            fields = {
                "export_sha256": row["export_sha256"],
                "envelope_sha256": row["envelope_sha256"],
                "receipt_id": row["receipt_id"],
                "receipt_key_id": row["receipt_key_id"],
                "acknowledged_at": row["acknowledged_at"],
                "previous_hash": row["previous_hash"],
            }
            if (
                fields["export_sha256"] in seen_exports
                or fields["previous_hash"] != previous_hash
                or not hmac.compare_digest(
                    str(row["event_hash"]), self._recovery_export_delivery_event_hash(fields)
                )
            ):
                raise sqlite3.DatabaseError(
                    "CONNECT recovery export delivery history integrity failure."
                )
            seen_exports.add(str(fields["export_sha256"]))
            previous_hash = str(row["event_hash"])
        return True

    def list_recovery_export_delivery_events(
        self, *, limit: int = 100
    ) -> list[dict[str, object]]:
        if type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError("CONNECT recovery export delivery limit must be between 1 and 500.")
        self.verify_recovery_export_delivery_history()
        with self._connect() as db:
            rows = db.execute(
                """SELECT export_sha256, envelope_sha256, receipt_id, receipt_key_id,
                          acknowledged_at, previous_hash, event_hash
                   FROM connect_recovery_export_delivery_events
                   ORDER BY delivery_id DESC LIMIT ?""",
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    @staticmethod
    def _canonical_recovery_export_delivery_checkpoint(checkpoint: dict[str, object]) -> bytes:
        return json.dumps(
            {key: checkpoint[key] for key in (
                "format", "event_count", "head_delivery_id", "head_hash"
            )},
            sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False,
        ).encode("ascii")

    def create_recovery_export_delivery_checkpoint(self) -> dict[str, object]:
        """Snapshot the accepted recovery-export receipt chain for external custody."""
        self.verify_recovery_export_delivery_history()
        with self._connect() as db:
            stats = db.execute(
                "SELECT COUNT(*) AS event_count, COALESCE(MAX(delivery_id), 0) AS head_id "
                "FROM connect_recovery_export_delivery_events"
            ).fetchone()
            head = db.execute(
                "SELECT event_hash FROM connect_recovery_export_delivery_events "
                "ORDER BY delivery_id DESC LIMIT 1"
            ).fetchone()
        checkpoint: dict[str, object] = {
            "format": "parmar-connect-recovery-export-delivery-checkpoint-v1",
            "event_count": int(stats["event_count"]),
            "head_delivery_id": int(stats["head_id"]),
            "head_hash": str(head["event_hash"]) if head else "0" * 64,
        }
        checkpoint["checkpoint_sha256"] = hashlib.sha256(
            self._canonical_recovery_export_delivery_checkpoint(checkpoint)
        ).hexdigest()
        return checkpoint

    @classmethod
    def verify_recovery_export_delivery_checkpoint_shape(
        cls, checkpoint: dict[str, object]
    ) -> bool:
        required = {"format", "event_count", "head_delivery_id", "head_hash", "checkpoint_sha256"}
        if not isinstance(checkpoint, dict) or set(checkpoint) != required:
            raise ValueError("CONNECT recovery delivery checkpoint shape is invalid.")
        count, head_id = checkpoint["event_count"], checkpoint["head_delivery_id"]
        head_hash, digest = checkpoint["head_hash"], checkpoint["checkpoint_sha256"]
        if (
            checkpoint["format"] != "parmar-connect-recovery-export-delivery-checkpoint-v1"
            or type(count) is not int or count < 0
            or type(head_id) is not int or head_id < 0
            or not isinstance(head_hash, str) or len(head_hash) != 64
            or any(ch not in "0123456789abcdef" for ch in head_hash)
            or not isinstance(digest, str) or len(digest) != 64
            or any(ch not in "0123456789abcdef" for ch in digest)
            or (count == 0 and (head_id != 0 or head_hash != "0" * 64))
            or (count > 0 and head_id == 0)
        ):
            raise ValueError("CONNECT recovery delivery checkpoint fields are invalid.")
        expected = hashlib.sha256(
            cls._canonical_recovery_export_delivery_checkpoint(checkpoint)
        ).hexdigest()
        if not hmac.compare_digest(digest, expected):
            raise ValueError("CONNECT recovery delivery checkpoint digest mismatch.")
        return True

    def verify_recovery_export_delivery_progression(
        self,
        trusted_envelope: dict[str, object],
        trusted_key: bytes,
        trusted_key_id: str,
        candidate_envelope: dict[str, object],
        candidate_key: bytes,
        candidate_key_id: str,
    ) -> dict[str, object]:
        """Reject rollback/fork against an independently retained signed checkpoint.

        The trusted checkpoint must be retained outside this database. The candidate
        must represent the current local head and extend the trusted prefix.
        """
        trusted = self.verify_signed_recovery_export_delivery_checkpoint(
            trusted_envelope, trusted_key, trusted_key_id
        )
        candidate = self.verify_signed_recovery_export_delivery_checkpoint(
            candidate_envelope, candidate_key, candidate_key_id
        )
        trusted_count = int(trusted["event_count"])
        candidate_count = int(candidate["event_count"])
        if candidate_count < trusted_count:
            raise sqlite3.DatabaseError("CONNECT recovery delivery checkpoint rollback detected.")
        if candidate_count == trusted_count and not hmac.compare_digest(
            str(candidate["head_hash"]), str(trusted["head_hash"])
        ):
            raise sqlite3.DatabaseError("CONNECT recovery delivery checkpoint fork detected.")
        self.verify_recovery_export_delivery_checkpoint(trusted)
        self.verify_recovery_export_delivery_checkpoint(candidate)
        if candidate_count > trusted_count:
            # The local prefix check above proves the candidate's chain includes
            # the trusted position only if the trusted head matches that prefix.
            with self._connect() as db:
                row = db.execute(
                    "SELECT event_hash FROM connect_recovery_export_delivery_events "
                    "ORDER BY delivery_id LIMIT 1 OFFSET ?", (trusted_count - 1,)
                ).fetchone() if trusted_count else None
            local_trusted_head = str(row["event_hash"]) if row else "0" * 64
            if not hmac.compare_digest(local_trusted_head, str(trusted["head_hash"])):
                raise sqlite3.DatabaseError("CONNECT recovery delivery checkpoint fork detected.")
        return {
            "trusted_event_count": trusted_count,
            "candidate_event_count": candidate_count,
            "advanced": candidate_count > trusted_count,
            "verified": True,
        }

    def verify_recovery_export_delivery_checkpoint(
        self, checkpoint: dict[str, object]
    ) -> bool:
        """Verify that this database still contains the externally anchored event prefix."""
        self.verify_recovery_export_delivery_checkpoint_shape(checkpoint)
        count = int(checkpoint["event_count"])
        with self._connect() as db:
            rows = db.execute(
                """SELECT delivery_id, export_sha256, envelope_sha256, receipt_id,
                          receipt_key_id, acknowledged_at, previous_hash, event_hash
                   FROM connect_recovery_export_delivery_events
                   ORDER BY delivery_id LIMIT ?""", (count,)
            ).fetchall()
        if len(rows) != count:
            raise sqlite3.DatabaseError("CONNECT recovery delivery checkpoint prefix is missing.")
        previous_hash = "0" * 64
        seen: set[str] = set()
        for row in rows:
            fields = {
                "export_sha256": row["export_sha256"],
                "envelope_sha256": row["envelope_sha256"],
                "receipt_id": row["receipt_id"],
                "receipt_key_id": row["receipt_key_id"],
                "acknowledged_at": row["acknowledged_at"],
                "previous_hash": row["previous_hash"],
            }
            if (
                fields["export_sha256"] in seen
                or fields["previous_hash"] != previous_hash
                or not hmac.compare_digest(
                    str(row["event_hash"]), self._recovery_export_delivery_event_hash(fields)
                )
            ):
                raise sqlite3.DatabaseError("CONNECT recovery delivery checkpoint chain mismatch.")
            seen.add(str(fields["export_sha256"]))
            previous_hash = str(row["event_hash"])
        if count and (
            int(rows[-1]["delivery_id"]) != checkpoint["head_delivery_id"]
            or not hmac.compare_digest(previous_hash, str(checkpoint["head_hash"]))
        ):
            raise sqlite3.DatabaseError("CONNECT recovery delivery checkpoint head mismatch.")
        return True

    @staticmethod
    def _canonical_signed_recovery_export_delivery_checkpoint(
        checkpoint: dict[str, object], key_id: str
    ) -> bytes:
        return json.dumps(
            {
                "format": "parmar-connect-signed-recovery-export-delivery-checkpoint-v1",
                "key_id": key_id, "checkpoint": checkpoint,
            },
            sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False,
        ).encode("ascii")

    def sign_recovery_export_delivery_checkpoint(
        self, key: bytes, key_id: str
    ) -> dict[str, object]:
        """HMAC-sign a delivery-history checkpoint; key custody stays with caller."""
        if not isinstance(key, bytes) or len(key) < 32:
            raise ValueError("CONNECT recovery delivery checkpoint key must be at least 32 bytes.")
        safe_key_id = self._backup_key_id(key_id)
        checkpoint = self.create_recovery_export_delivery_checkpoint()
        signature = hmac.new(
            key, self._canonical_signed_recovery_export_delivery_checkpoint(checkpoint, safe_key_id),
            hashlib.sha256,
        ).hexdigest()
        return {
            "format": "parmar-connect-signed-recovery-export-delivery-checkpoint-v1",
            "key_id": safe_key_id, "checkpoint": checkpoint, "signature": signature,
        }

    def verify_signed_recovery_export_delivery_checkpoint(
        self, envelope: dict[str, object], key: bytes, expected_key_id: str
    ) -> dict[str, object]:
        if not isinstance(key, bytes) or len(key) < 32:
            raise ValueError("CONNECT recovery delivery checkpoint key must be at least 32 bytes.")
        safe_key_id = self._backup_key_id(expected_key_id)
        if not isinstance(envelope, dict) or set(envelope) != {"format", "key_id", "checkpoint", "signature"}:
            raise ValueError("CONNECT signed recovery delivery checkpoint shape is invalid.")
        if envelope["format"] != "parmar-connect-signed-recovery-export-delivery-checkpoint-v1":
            raise ValueError("CONNECT signed recovery delivery checkpoint format is unsupported.")
        if not isinstance(envelope["key_id"], str) or not hmac.compare_digest(envelope["key_id"], safe_key_id):
            raise ValueError("CONNECT recovery delivery checkpoint key ID mismatch.")
        checkpoint = envelope["checkpoint"]
        if not isinstance(checkpoint, dict):
            raise ValueError("CONNECT recovery delivery checkpoint payload is invalid.")
        self.verify_recovery_export_delivery_checkpoint_shape(checkpoint)
        signature = envelope["signature"]
        if not isinstance(signature, str) or len(signature) != 64 or any(ch not in "0123456789abcdef" for ch in signature):
            raise ValueError("CONNECT recovery delivery checkpoint signature is invalid.")
        expected = hmac.new(
            key, self._canonical_signed_recovery_export_delivery_checkpoint(checkpoint, safe_key_id),
            hashlib.sha256,
        ).hexdigest()
        if not hmac.compare_digest(signature, expected):
            raise ValueError("CONNECT recovery delivery checkpoint signature verification failed.")
        return dict(checkpoint)

    def list_backup_key_audit_checkpoint_outbox(
        self, *, limit: int = 100
    ) -> list[dict[str, object]]:
        if type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError("CONNECT checkpoint outbox limit must be between 1 and 500.")
        with self._connect() as db:
            rows = db.execute(
                "SELECT checkpoint_sha256, status, attempts, created_at, "
                "last_attempt_at, acknowledged_at, receipt_id, last_error_code "
                "FROM connect_backup_checkpoint_outbox ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    @staticmethod
    def _backup_key_id(key_id: str) -> str:
        if (
            not isinstance(key_id, str)
            or not key_id
            or len(key_id) > 128
            or any(ord(char) < 0x21 or ord(char) > 0x7e for char in key_id)
        ):
            raise ValueError("CONNECT backup signing key ID is invalid.")
        return key_id

    def register_backup_signing_key(
        self, key_id: str, *, now: datetime | None = None
    ) -> dict[str, str]:
        """Register the sole active key ID; key material remains caller-owned."""
        key_id = self._backup_key_id(key_id)
        created_at = self._now(now).isoformat()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                existing = db.execute(
                    "SELECT status FROM connect_backup_signing_keys WHERE key_id=?",
                    (key_id,),
                ).fetchone()
                if existing is not None:
                    raise ValueError("CONNECT backup signing key ID already exists.")
                db.execute(
                    "INSERT INTO connect_backup_signing_keys "
                    "(key_id, status, created_at) VALUES (?, 'active', ?)",
                    (key_id, created_at),
                )
                self._append_backup_key_event(db, "key_registered", key_id, created_at)
                db.commit()
            except Exception:
                db.rollback()
                raise
        return {"key_id": key_id, "status": "active", "created_at": created_at, "retired_at": None, "revoked_at": None}

    def rotate_backup_signing_key(
        self, new_key_id: str, *, now: datetime | None = None
    ) -> dict[str, str]:
        """Atomically retire the active key ID and register its replacement."""
        new_key_id = self._backup_key_id(new_key_id)
        timestamp = self._now(now).isoformat()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                if db.execute(
                    "SELECT 1 FROM connect_backup_signing_keys WHERE key_id=?",
                    (new_key_id,),
                ).fetchone():
                    raise ValueError("CONNECT backup signing key ID already exists.")
                old = db.execute(
                    "SELECT key_id FROM connect_backup_signing_keys WHERE status='active'"
                ).fetchone()
                if old is None:
                    raise ValueError("No active CONNECT backup signing key to rotate.")
                db.execute(
                    "UPDATE connect_backup_signing_keys SET status='retired', retired_at=? "
                    "WHERE key_id=? AND status='active'",
                    (timestamp, old["key_id"]),
                )
                if db.execute("SELECT changes()").fetchone()[0] != 1:
                    raise ValueError("Active CONNECT backup signing key changed during rotation.")
                db.execute(
                    "INSERT INTO connect_backup_signing_keys "
                    "(key_id, status, created_at) VALUES (?, 'active', ?)",
                    (new_key_id, timestamp),
                )
                self._append_backup_key_event(db, "key_rotated_out", str(old["key_id"]), timestamp, {"replacement_key_id": new_key_id})
                self._append_backup_key_event(db, "key_rotated_in", new_key_id, timestamp, {"retired_key_id": str(old["key_id"])})
                db.commit()
            except Exception:
                db.rollback()
                raise
        return {
            "retired_key_id": str(old["key_id"]),
            "active_key_id": new_key_id,
            "rotated_at": timestamp,
        }

    def revoke_backup_signing_key(
        self, key_id: str, *, now: datetime | None = None
    ) -> bool:
        """Permanently revoke a registered key ID; never deletes its audit record."""
        key_id = self._backup_key_id(key_id)
        timestamp = self._now(now).isoformat()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT status FROM connect_backup_signing_keys WHERE key_id=?",
                (key_id,),
            ).fetchone()
            if row is None:
                db.rollback()
                return False
            if row["status"] == "revoked":
                db.commit()
                return True
            db.execute(
                "UPDATE connect_backup_signing_keys SET status='revoked', revoked_at=? "
                "WHERE key_id=? AND status IN ('active', 'retired')",
                (timestamp, key_id),
            )
            self._append_backup_key_event(db, "key_revoked", key_id, timestamp, {"reason": "operator_revocation"})
            db.commit()
        return True

    def respond_to_backup_key_compromise(
        self, compromised_key_id: str, replacement_key_id: str,
        *, now: datetime | None = None,
    ) -> dict[str, str]:
        """Atomically revoke a compromised key ID and register its replacement."""
        compromised = self._backup_key_id(compromised_key_id)
        replacement = self._backup_key_id(replacement_key_id)
        if compromised == replacement:
            raise ValueError("Compromised and replacement key IDs must differ.")
        timestamp = self._now(now).isoformat()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                old = db.execute(
                    "SELECT status FROM connect_backup_signing_keys WHERE key_id=?",
                    (compromised,),
                ).fetchone()
                if old is None or old["status"] == "revoked":
                    raise ValueError("Compromised CONNECT backup key is unknown or already revoked.")
                if db.execute(
                    "SELECT 1 FROM connect_backup_signing_keys WHERE key_id=?",
                    (replacement,),
                ).fetchone():
                    raise ValueError("Replacement CONNECT backup key ID already exists.")
                db.execute(
                    "UPDATE connect_backup_signing_keys SET status='revoked', revoked_at=? "
                    "WHERE key_id=? AND status IN ('active', 'retired')",
                    (timestamp, compromised),
                )
                db.execute(
                    "INSERT INTO connect_backup_signing_keys "
                    "(key_id, status, created_at) VALUES (?, 'active', ?)",
                    (replacement, timestamp),
                )
                self._append_backup_key_event(
                    db, "key_compromise_response", compromised, timestamp,
                    {"replacement_key_id": replacement, "old_key_status": old["status"]},
                )
                self._append_backup_key_event(
                    db, "replacement_key_activated", replacement, timestamp,
                    {"compromised_key_id": compromised},
                )
                db.commit()
            except Exception:
                db.rollback()
                raise
        return {
            "compromised_key_id": compromised,
            "replacement_key_id": replacement,
            "status": "replacement_active",
            "responded_at": timestamp,
        }

    def sign_registered_backup_manifest(
        self, backup_path: str | Path, key: bytes, key_id: str,
        *, now: datetime | None = None,
    ) -> dict[str, object]:
        """Sign only with a currently active registered key and audit the event."""
        key_id = self._backup_key_id(key_id)
        timestamp = self._now(now).isoformat()
        status = self.get_backup_signing_key_status(key_id)
        if status is None or status["status"] != "active":
            raise ValueError("CONNECT backup signing key is not active.")
        manifest = self.sign_database_backup_evidence(backup_path, key, key_id)
        backup_digest = str(manifest["evidence"]["sha256"])
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            current = db.execute(
                "SELECT status FROM connect_backup_signing_keys WHERE key_id=?",
                (key_id,),
            ).fetchone()
            if current is None or current["status"] != "active":
                db.rollback()
                raise ValueError("CONNECT backup signing key is no longer active.")
            self._append_backup_key_event(
                db, "backup_manifest_signed", key_id, timestamp,
                {"backup_sha256": backup_digest},
            )
            db.commit()
        return manifest

    def get_backup_signing_key_status(self, key_id: str) -> dict[str, str] | None:
        """Return non-secret lifecycle metadata for a registered signing key."""
        key_id = self._backup_key_id(key_id)
        with self._connect() as db:
            row = db.execute(
                "SELECT key_id, status, created_at, retired_at, revoked_at "
                "FROM connect_backup_signing_keys WHERE key_id=?",
                (key_id,),
            ).fetchone()
        return dict(row) if row is not None else None

    def verify_historical_backup_manifest(
        self, backup_path: str | Path, manifest: dict[str, object], key: bytes
    ) -> bool:
        """Verify with a registered active/retired key; revoked keys are rejected."""
        if not isinstance(manifest, dict) or not isinstance(manifest.get("signature"), dict):
            raise ValueError("CONNECT backup manifest is invalid.")
        key_id = manifest["signature"].get("key_id")
        key_id = self._backup_key_id(key_id)
        record = self.get_backup_signing_key_status(key_id)
        result = "rejected"
        try:
            if record is None or record["status"] == "revoked":
                raise ValueError("CONNECT backup signing key is unknown or revoked.")
            verified = self.verify_signed_database_backup_manifest(
                backup_path, manifest, key, key_id
            )
            result = "verified"
            return verified
        finally:
            timestamp = datetime.now(timezone.utc).isoformat()
            with self._connect() as db:
                db.execute("BEGIN IMMEDIATE")
                self._append_backup_key_event(
                    db, "backup_manifest_verification_" + result, key_id, timestamp,
                    {"backup_name": Path(backup_path).name[:255]},
                )
                db.commit()

    @staticmethod
    def validate_database_backup(backup_path: str | Path) -> None:
        """Validate a private, regular SQLite backup without modifying it."""
        path = Path(backup_path).expanduser()
        if path.is_symlink() or not path.is_file():
            raise ValueError("CONNECT backup must be a regular, non-symlink file.")
        if stat.S_IMODE(path.stat().st_mode) & 0o077:
            raise ValueError("CONNECT backup file permissions must be private (0600).")
        uri = path.resolve().as_uri() + "?mode=ro"
        try:
            with sqlite3.connect(uri, uri=True, timeout=10.0) as db:
                integrity = tuple(str(row[0]) for row in db.execute("PRAGMA quick_check").fetchall())
                if integrity != ("ok",):
                    raise sqlite3.DatabaseError(
                        "CONNECT backup quick_check failed: " + "; ".join(integrity[:8])
                    )
                foreign_keys = db.execute("PRAGMA foreign_key_check").fetchall()
                if foreign_keys:
                    summary = "; ".join(
                        f"{row[0]} rowid={row[1]} parent={row[2]} fk={row[3]}"
                        for row in foreign_keys[:8]
                    )
                    raise sqlite3.DatabaseError(
                        "CONNECT backup foreign-key check failed: " + summary
                    )
                tables = {
                    row[0] for row in db.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'"
                    ).fetchall()
                }
                required = {
                    "connect_invitations", "connect_requests", "connect_oauth_codes",
                    "connect_oauth_families", "connect_oauth_access_tokens",
                    "connect_oauth_refresh_tokens",
                }
                if not required.issubset(tables):
                    raise sqlite3.DatabaseError("CONNECT backup schema is incomplete.")
        except sqlite3.DatabaseError:
            raise

    @staticmethod
    def database_backup_evidence(backup_path: str | Path) -> dict[str, object]:
        """Return non-secret integrity evidence for a validated backup artifact."""
        path = Path(backup_path).expanduser()
        SQLiteInvitationRegistry.validate_database_backup(path)
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        uri = path.resolve().as_uri() + "?mode=ro"
        with sqlite3.connect(uri, uri=True, timeout=10.0) as db:
            schema_version = int(db.execute("PRAGMA user_version").fetchone()[0])
            application_id = int(db.execute("PRAGMA application_id").fetchone()[0])
            tables = tuple(sorted(
                row[0] for row in db.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                ).fetchall()
            ))
        file_stat = path.stat()
        return {
            "format": "parmar-connect-sqlite-backup-v1",
            "sha256": digest.hexdigest(),
            "size_bytes": file_stat.st_size,
            "created_at": datetime.fromtimestamp(
                file_stat.st_mtime, tz=timezone.utc
            ).isoformat(),
            "schema_version": schema_version,
            "application_id": application_id,
            "tables": tables,
            "integrity": "ok",
            "foreign_keys": "ok",
        }

    @staticmethod
    def verify_database_backup_evidence(
        backup_path: str | Path, expected_evidence: dict[str, object]
    ) -> bool:
        """Compare a backup against separately retained integrity evidence.

        Evidence is an integrity baseline, not a digital signature. Its origin
        must be protected by the operator's independent audit/storage system.
        """
        if not isinstance(expected_evidence, dict):
            raise ValueError("CONNECT backup evidence must be a mapping.")
        actual = SQLiteInvitationRegistry.database_backup_evidence(backup_path)
        required = {
            "format", "sha256", "size_bytes", "created_at", "schema_version",
            "application_id", "tables", "integrity", "foreign_keys",
        }
        if set(expected_evidence) != required:
            raise ValueError("CONNECT backup evidence fields are incomplete or unexpected.")
        expected_digest = expected_evidence.get("sha256")
        actual_digest = actual["sha256"]
        if not isinstance(expected_digest, str) or not hmac.compare_digest(
            expected_digest, str(actual_digest)
        ):
            raise ValueError("CONNECT backup SHA-256 evidence mismatch.")
        for key in required - {"sha256"}:
            expected_value = expected_evidence[key]
            actual_value = actual[key]
            if key == "tables":
                expected_value = tuple(expected_value) if isinstance(expected_value, (list, tuple)) else expected_value
            if expected_value != actual_value:
                raise ValueError(f"CONNECT backup evidence mismatch: {key}.")
        return True

    @staticmethod
    def _validate_backup_signing_inputs(key: bytes, key_id: str) -> None:
        if not isinstance(key, bytes) or len(key) < 32:
            raise ValueError("CONNECT backup signing key must contain at least 32 bytes.")
        if (
            not isinstance(key_id, str)
            or not key_id
            or len(key_id) > 128
            or any(ord(char) < 0x21 or ord(char) > 0x7e for char in key_id)
        ):
            raise ValueError("CONNECT backup signing key ID is invalid.")

    @staticmethod
    def _canonical_backup_manifest_payload(evidence: dict[str, object]) -> bytes:
        normalized = dict(evidence)
        if isinstance(normalized.get("tables"), tuple):
            normalized["tables"] = list(normalized["tables"])
        try:
            return json.dumps(
                normalized, sort_keys=True, separators=(",", ":"),
                ensure_ascii=True, allow_nan=False,
            ).encode("ascii")
        except (TypeError, ValueError, UnicodeError) as exc:
            raise ValueError("CONNECT backup evidence cannot be canonicalized.") from exc

    @staticmethod
    def sign_database_backup_evidence(
        backup_path: str | Path, key: bytes, key_id: str
    ) -> dict[str, object]:
        """Create an HMAC-SHA256 manifest; the caller owns key custody."""
        SQLiteInvitationRegistry._validate_backup_signing_inputs(key, key_id)
        evidence = SQLiteInvitationRegistry.database_backup_evidence(backup_path)
        payload = SQLiteInvitationRegistry._canonical_backup_manifest_payload(evidence)
        signature = hmac.new(key, payload, hashlib.sha256).hexdigest()
        return {
            "format": "parmar-connect-signed-backup-manifest-v1",
            "evidence": evidence,
            "signature": {
                "algorithm": "hmac-sha256",
                "key_id": key_id,
                "value": signature,
            },
        }

    @staticmethod
    def verify_signed_database_backup_manifest(
        backup_path: str | Path,
        manifest: dict[str, object],
        key: bytes,
        expected_key_id: str,
    ) -> bool:
        """Verify a manifest using a caller-supplied trusted key; no key is stored."""
        SQLiteInvitationRegistry._validate_backup_signing_inputs(key, expected_key_id)
        if not isinstance(manifest, dict) or set(manifest) != {
            "format", "evidence", "signature"
        }:
            raise ValueError("CONNECT signed backup manifest shape is invalid.")
        if manifest.get("format") != "parmar-connect-signed-backup-manifest-v1":
            raise ValueError("CONNECT signed backup manifest format is unsupported.")
        signature = manifest.get("signature")
        evidence = manifest.get("evidence")
        if not isinstance(signature, dict) or set(signature) != {
            "algorithm", "key_id", "value"
        }:
            raise ValueError("CONNECT backup signature metadata is invalid.")
        if signature.get("algorithm") != "hmac-sha256":
            raise ValueError("CONNECT backup signature algorithm is unsupported.")
        if signature.get("key_id") != expected_key_id:
            raise ValueError("CONNECT backup signing key ID mismatch.")
        supplied_signature = signature.get("value")
        if not isinstance(supplied_signature, str) or len(supplied_signature) != 64:
            raise ValueError("CONNECT backup signature encoding is invalid.")
        if not isinstance(evidence, dict):
            raise ValueError("CONNECT backup manifest evidence is invalid.")
        SQLiteInvitationRegistry.verify_database_backup_evidence(backup_path, evidence)
        payload = SQLiteInvitationRegistry._canonical_backup_manifest_payload(evidence)
        expected_signature = hmac.new(key, payload, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(supplied_signature, expected_signature):
            raise ValueError("CONNECT backup manifest signature verification failed.")
        return True

    def backup_database(self, destination: str | Path) -> Path:
        """Create a consistent SQLite snapshot; never overwrite an existing path."""
        target = Path(destination).expanduser()
        if not target.is_absolute():
            target = Path.cwd() / target
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if stat.S_IMODE(target.parent.stat().st_mode) & 0o077:
            raise ValueError("CONNECT backup directory must be private (mode 0700).")
        if target.is_symlink() or target.exists():
            raise FileExistsError("CONNECT backup destination already exists or is unsafe.")
        descriptor = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(descriptor)
        try:
            with self._connect() as source, sqlite3.connect(str(target), timeout=10.0) as backup:
                source.backup(backup)
            os.chmod(target, 0o600)
            self.validate_database_backup(target)
            return target
        except Exception:
            try:
                target.unlink()
            except OSError:
                pass
            raise

    @staticmethod
    def restore_database(backup_path: str | Path, destination: str | Path) -> Path:
        """Restore a validated snapshot to a new path; never replace an active database."""
        source = Path(backup_path).expanduser()
        target = Path(destination).expanduser()
        if not source.is_absolute():
            source = Path.cwd() / source
        if not target.is_absolute():
            target = Path.cwd() / target
        if source.is_symlink() or not source.is_file():
            raise ValueError("CONNECT backup must be a regular, non-symlink file.")
        if source.resolve() == target.resolve(strict=False):
            raise ValueError("CONNECT restore destination must differ from its backup.")
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if stat.S_IMODE(target.parent.stat().st_mode) & 0o077:
            raise ValueError("CONNECT restore directory must be private (mode 0700).")
        if target.is_symlink() or target.exists():
            raise FileExistsError("CONNECT restore destination already exists or is unsafe.")

        SQLiteInvitationRegistry.validate_database_backup(source)
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=".connect-restore-", suffix=".sqlite3", dir=str(target.parent)
        )
        temporary = Path(temporary_name)
        try:
            os.fchmod(descriptor, 0o600)
            os.close(descriptor)
            source_uri = source.resolve().as_uri() + "?mode=ro"
            with sqlite3.connect(source_uri, uri=True, timeout=10.0) as source_db:
                with sqlite3.connect(str(temporary), timeout=10.0) as target_db:
                    source_db.backup(target_db)
            os.chmod(temporary, 0o600)
            SQLiteInvitationRegistry.validate_database_backup(temporary)
            # Hard-link publication is atomic and fails if another file appeared.
            os.link(temporary, target)
            return target
        finally:
            try:
                os.close(descriptor)
            except OSError:
                pass
            try:
                temporary.unlink()
            except FileNotFoundError:
                pass

    def verify_database_integrity(self) -> None:
        """Raise DatabaseError if SQLite pages or persisted foreign keys are inconsistent.

        This is an explicit diagnostic; it does not repair, delete, or rewrite data.
        """
        with self._connect() as db:
            integrity_rows = db.execute("PRAGMA quick_check").fetchall()
            integrity_messages = tuple(str(row[0]) for row in integrity_rows)
            if integrity_messages != ("ok",):
                raise sqlite3.DatabaseError(
                    "CONNECT database quick_check failed: "
                    + "; ".join(integrity_messages[:8])
                )
            foreign_key_rows = db.execute("PRAGMA foreign_key_check").fetchall()
            if foreign_key_rows:
                summary = "; ".join(
                    f"{row[0]} rowid={row[1]} parent={row[2]} fk={row[3]}"
                    for row in foreign_key_rows[:8]
                )
                raise sqlite3.DatabaseError(
                    "CONNECT database foreign-key check failed: " + summary
                )

    @staticmethod
    def _dt(value: str | None) -> datetime | None:
        return datetime.fromisoformat(value) if value else None

    @staticmethod
    def _json_scopes(value: str) -> frozenset[str]:
        parsed = json.loads(value)
        if not isinstance(parsed, list) or any(not isinstance(x, str) for x in parsed):
            raise InvalidInvitation("Stored permission data is invalid.")
        return frozenset(parsed)

    @classmethod
    def _request(cls, row: sqlite3.Row) -> ConnectionRequest:
        return ConnectionRequest(
            request_id=row["request_id"],
            invitation_id=row["invitation_id"],
            owner_id=row["owner_id"],
            client_id=row["client_id"],
            client_name=row["client_name"],
            requested_scopes=cls._json_scopes(row["requested_scopes_json"]),
            created_at=cls._dt(row["created_at"]),
            status=row["status"],
            approved_scopes=cls._json_scopes(row["approved_scopes_json"]),
            decided_at=cls._dt(row["decided_at"]),
        )

    def create(
        self,
        *,
        owner_id: str,
        scopes: Iterable[str],
        ttl_seconds: int = 600,
        now: datetime | None = None,
    ) -> CreatedInvitation:
        # Reuse the domain validator/generator, then persist only the digest.
        generated = super().create(
            owner_id=owner_id,
            scopes=scopes,
            ttl_seconds=ttl_seconds,
            now=now,
        )
        invitation = self._invitations[generated.invitation_id]
        try:
            with self._connect() as db:
                db.execute(
                    """INSERT INTO connect_invitations
                    (invitation_id, owner_id, token_digest, scopes_json,
                     created_at, expires_at, status)
                    VALUES (?, ?, ?, ?, ?, ?, 'pending')""",
                    (
                        invitation.invitation_id,
                        invitation.owner_id,
                        invitation.token_digest,
                        json.dumps(sorted(invitation.scopes)),
                        invitation.created_at.isoformat(),
                        invitation.expires_at.isoformat(),
                    ),
                )
        finally:
            self._invitations.clear()
            self._token_index.clear()
        return generated

    def submit_request(
        self,
        *,
        invitation_token: str,
        client_id: str,
        client_name: str,
        requested_scopes: Iterable[str],
        invitation_id: str | None = None,
        now: datetime | None = None,
    ) -> ConnectionRequest:
        current = self._now(now)
        if not isinstance(invitation_token, str) or not invitation_token or len(invitation_token) > 256:
            raise InvalidInvitation("A valid invitation token is required.")
        digest = __import__("hashlib").sha256(invitation_token.encode("utf-8")).hexdigest()
        verified_client_id = self._identity(client_id, "client_id")
        safe_client_name = self._identity(client_name, "client_name")
        scopes = self._scopes(requested_scopes)

        import uuid
        request_id = str(uuid.uuid4())
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                invitation = db.execute(
                    "SELECT * FROM connect_invitations WHERE token_digest = ?",
                    (digest,),
                ).fetchone()
                if invitation is None:
                    raise InvitationNotFound("Invitation is invalid or unavailable.")
                if invitation_id is not None and invitation["invitation_id"] != self._identity(invitation_id, "invitation_id"):
                    raise InvitationNotFound("Invitation is invalid or unavailable.")
                if invitation["status"] != "pending":
                    raise InvitationAlreadyUsed("Invitation is no longer available.")
                expires_at = self._dt(invitation["expires_at"])
                if current >= expires_at:
                    db.execute(
                        "UPDATE connect_invitations SET status='expired' WHERE invitation_id=?",
                        (invitation["invitation_id"],),
                    )
                    # Persist the terminal expiry state before surfacing the error.
                    db.commit()
                    raise InvitationExpired("Invitation has expired.")
                invitation_scopes = self._json_scopes(invitation["scopes_json"])
                if not scopes.issubset(invitation_scopes):
                    raise InvalidInvitation("Requested permissions exceed the invitation's allowed scopes.")

                db.execute(
                    """INSERT INTO connect_requests
                    (request_id, invitation_id, owner_id, client_id, client_name,
                     requested_scopes_json, created_at, status, approved_scopes_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', '[]')""",
                    (
                        request_id,
                        invitation["invitation_id"],
                        invitation["owner_id"],
                        verified_client_id,
                        safe_client_name,
                        json.dumps(sorted(scopes)),
                        current.isoformat(),
                    ),
                )
                updated = db.execute(
                    """UPDATE connect_invitations SET status='redeemed'
                    WHERE invitation_id=? AND status='pending'""",
                    (invitation["invitation_id"],),
                )
                if updated.rowcount != 1:
                    raise InvitationAlreadyUsed("Invitation is no longer available.")
                row = db.execute(
                    "SELECT * FROM connect_requests WHERE request_id=?",
                    (request_id,),
                ).fetchone()
                db.commit()
                return self._request(row)
            except Exception:
                db.rollback()
                raise

    def pending_for_owner(
        self, *, owner_id: str, now: datetime | None = None
    ) -> tuple[ConnectionRequest, ...]:
        owner = self._identity(owner_id, "owner_id")
        self._now(now)
        with self._connect() as db:
            rows = db.execute(
                """SELECT * FROM connect_requests
                WHERE owner_id=? AND status='pending'
                ORDER BY created_at, request_id""",
                (owner,),
            ).fetchall()
        return tuple(self._request(row) for row in rows)

    def decide(
        self,
        *,
        owner_id: str,
        request_id: str,
        decision: str,
        approved_scopes: Iterable[str] = (),
        now: datetime | None = None,
    ) -> ConnectionRequest:
        owner = self._identity(owner_id, "owner_id")
        key = self._identity(request_id, "request_id")
        current = self._now(now)
        if decision not in {"accept", "reject"}:
            raise InvalidInvitation("Decision must be accept or reject.")
        granted = frozenset() if decision == "reject" else self._scopes(approved_scopes)

        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                row = db.execute(
                    "SELECT * FROM connect_requests WHERE request_id=? AND owner_id=?",
                    (key, owner),
                ).fetchone()
                if row is None:
                    raise InvitationNotFound("Connection request is unavailable.")
                if row["status"] != "pending":
                    raise InvitationAlreadyUsed("Connection request has already been decided.")
                requested = self._json_scopes(row["requested_scopes_json"])
                if decision == "accept" and (not granted or not granted.issubset(requested)):
                    raise InvalidInvitation("Approved permissions must be a non-empty subset of requested permissions.")
                status = "approved" if decision == "accept" else "rejected"
                db.execute(
                    """UPDATE connect_requests
                    SET status=?, approved_scopes_json=?, decided_at=?
                    WHERE request_id=? AND owner_id=? AND status='pending'""",
                    (status, json.dumps(sorted(granted)), current.isoformat(), key, owner),
                )
                updated = db.execute(
                    "SELECT * FROM connect_requests WHERE request_id=?",
                    (key,),
                ).fetchone()
                db.commit()
                return self._request(updated)
            except Exception:
                db.rollback()
                raise

    def revoke_invitation(self, *, owner_id: str, invitation_id: str) -> None:
        owner = self._identity(owner_id, "owner_id")
        key = self._identity(invitation_id, "invitation_id")
        with self._connect() as db:
            result = db.execute(
                """UPDATE connect_invitations SET status='revoked'
                WHERE invitation_id=? AND owner_id=? AND status='pending'""",
                (key, owner),
            )
            if result.rowcount != 1:
                row = db.execute(
                    "SELECT status FROM connect_invitations WHERE invitation_id=? AND owner_id=?",
                    (key, owner),
                ).fetchone()
                if row is None:
                    raise InvitationNotFound("Invitation is unavailable.")
                raise InvitationAlreadyUsed("Invitation is no longer pending.")


    def issue_authorization_code(
        self,
        *,
        owner_id: str,
        request_id: str,
        authorization_request: OAuthAuthorizationRequest,
        clients: OAuthClientRegistry,
        ttl_seconds: int = 120,
        now: datetime | None = None,
    ) -> str:
        """Issue a short-lived one-time code only for owner-approved consent."""
        owner = self._identity(owner_id, "owner_id")
        key = self._identity(request_id, "request_id")
        if type(authorization_request) is not OAuthAuthorizationRequest:
            raise AuthorizationCodeError("A validated OAuth authorization request is required.")
        if type(clients) is not OAuthClientRegistry:
            raise AuthorizationCodeError("A trusted static OAuth client registry is required.")
        try:
            validated = validate_authorization_request({
                "response_type": "code",
                "client_id": authorization_request.client_id,
                "redirect_uri": authorization_request.redirect_uri,
                "scope": " ".join(sorted(authorization_request.scopes)),
                "state": authorization_request.state,
                "code_challenge": authorization_request.code_challenge,
                "code_challenge_method": authorization_request.code_challenge_method,
            }, clients=clients)
        except (TypeError, ValueError) as exc:
            raise AuthorizationCodeError("OAuth authorization request is invalid.") from exc
        if type(ttl_seconds) is not int or not 30 <= ttl_seconds <= 300:
            raise AuthorizationCodeError("Authorization code lifetime must be 30–300 seconds.")
        current = self._now(now)
        expires = current + timedelta(seconds=ttl_seconds)
        raw_code = secrets.token_urlsafe(32)
        digest = hashlib.sha256(raw_code.encode("ascii")).hexdigest()
        code_id = secrets.token_urlsafe(18)

        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                request = db.execute(
                    "SELECT * FROM connect_requests WHERE request_id=? AND owner_id=?",
                    (key, owner),
                ).fetchone()
                if request is None or request["status"] != "approved":
                    raise AuthorizationCodeError("No approved connection request exists.")
                # Free the one-active-code slot only for codes already expired at
                # this transaction's trusted timestamp. BEGIN IMMEDIATE serializes
                # competing issuers and prevents stale issued rows blocking renewal.
                db.execute(
                    """UPDATE connect_oauth_codes
                    SET status='expired'
                    WHERE request_id=? AND status='issued' AND expires_at<=?""",
                    (key, current.isoformat()),
                )
                approved = self._json_scopes(request["approved_scopes_json"])
                if (
                    request["client_id"] != authorization_request.client_id
                    or not authorization_request.scopes
                    or not validated.scopes.issubset(approved)
                ):
                    raise AuthorizationCodeError("Authorization request exceeds the approved client grant.")
                db.execute(
                    """INSERT INTO connect_oauth_codes
                    (code_id, request_id, owner_id, client_id, redirect_uri,
                     code_digest, code_challenge, scopes_json, created_at,
                     expires_at, status)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'issued')""",
                    (
                        code_id, key, owner, authorization_request.client_id,
                        validated.redirect_uri, digest,
                        validated.code_challenge,
                        json.dumps(sorted(validated.scopes)),
                        current.isoformat(), expires.isoformat(),
                    ),
                )
                db.commit()
                return raw_code
            except sqlite3.IntegrityError as exc:
                db.rollback()
                raise AuthorizationCodeAlreadyIssued(
                    "An unconsumed authorization code already exists for this approval."
                ) from exc
            except Exception:
                db.rollback()
                raise

    def redeem_authorization_code(
        self,
        *,
        code: str,
        client_id: str,
        redirect_uri: str,
        code_verifier: str,
        now: datetime | None = None,
    ) -> RedeemedAuthorizationCode:
        """Atomically consume a code after exact client, redirect, and PKCE checks."""
        current = self._now(now)
        if not isinstance(code, str) or not code or len(code) > 256:
            raise AuthorizationCodeError("Authorization code is invalid.")
        safe_client = self._identity(client_id, "client_id")
        if not isinstance(redirect_uri, str) or not redirect_uri or len(redirect_uri) > 2048:
            raise AuthorizationCodeError("Authorization code is invalid.")
        digest = hashlib.sha256(code.encode("utf-8")).hexdigest()

        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                row = db.execute(
                    "SELECT * FROM connect_oauth_codes WHERE code_digest=?",
                    (digest,),
                ).fetchone()
                if row is None or row["status"] != "issued":
                    raise AuthorizationCodeError("Authorization code is invalid or already used.")
                expires_at = self._dt(row["expires_at"])
                if current >= expires_at:
                    db.execute(
                        "UPDATE connect_oauth_codes SET status='expired' WHERE code_id=? AND status='issued'",
                        (row["code_id"],),
                    )
                    db.commit()
                    raise AuthorizationCodeError("Authorization code has expired.")
                if row["client_id"] != safe_client or row["redirect_uri"] != redirect_uri:
                    raise AuthorizationCodeError("Authorization code is invalid.")
                if not verify_pkce_s256(code_verifier, row["code_challenge"]):
                    raise AuthorizationCodeError("Authorization code is invalid.")
                updated = db.execute(
                    """UPDATE connect_oauth_codes SET status='consumed'
                    WHERE code_id=? AND status='issued'""",
                    (row["code_id"],),
                )
                if updated.rowcount != 1:
                    raise AuthorizationCodeError("Authorization code is invalid or already used.")
                grant = RedeemedAuthorizationCode(
                    request_id=row["request_id"],
                    owner_id=row["owner_id"],
                    client_id=row["client_id"],
                    redirect_uri=row["redirect_uri"],
                    scopes=self._json_scopes(row["scopes_json"]),
                )
                db.commit()
                return grant
            except Exception:
                db.rollback()
                raise


    @staticmethod
    def _oauth_secret_digest(value: str) -> str:
        return hashlib.sha256(value.encode("utf-8")).hexdigest()

    def exchange_authorization_code(
        self,
        *,
        code: str,
        client_id: str,
        redirect_uri: str,
        code_verifier: str,
        issuer: str,
        resource: str,
        access_ttl_seconds: int = 900,
        refresh_ttl_seconds: int = 2592000,
        now: datetime | None = None,
    ) -> dict[str, object]:
        """Atomically consume a code and create opaque access/refresh tokens."""
        current = self._now(now)
        if not isinstance(code, str) or not code or len(code) > 256:
            raise AuthorizationCodeError("Authorization code is invalid.")
        safe_client = self._identity(client_id, "client_id")
        if not isinstance(redirect_uri, str) or not redirect_uri or len(redirect_uri) > 2048:
            raise AuthorizationCodeError("Authorization code is invalid.")
        if (
            not isinstance(issuer, str) or not issuer.startswith("https://") or len(issuer) > 2048
            or not isinstance(resource, str) or not resource.startswith("https://") or len(resource) > 2048
        ):
            raise AuthorizationCodeError("Canonical HTTPS issuer and resource identifiers are required.")
        if type(access_ttl_seconds) is not int or not 60 <= access_ttl_seconds <= 3600:
            raise AuthorizationCodeError("Access-token lifetime is outside policy.")
        if type(refresh_ttl_seconds) is not int or not 3600 <= refresh_ttl_seconds <= 2592000:
            raise AuthorizationCodeError("Refresh-token lifetime is outside policy.")

        code_digest = self._oauth_secret_digest(code)
        family_id = secrets.token_urlsafe(24)
        access_token = secrets.token_urlsafe(32)
        refresh_token = secrets.token_urlsafe(48)
        access_digest = self._oauth_secret_digest(access_token)
        refresh_digest = self._oauth_secret_digest(refresh_token)
        access_expiry = current + timedelta(seconds=access_ttl_seconds)
        refresh_expiry = current + timedelta(seconds=refresh_ttl_seconds)

        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                row = db.execute(
                    "SELECT * FROM connect_oauth_codes WHERE code_digest=?",
                    (code_digest,),
                ).fetchone()
                if row is None or row["status"] != "issued":
                    raise AuthorizationCodeError("Authorization code is invalid or already used.")
                if current >= self._dt(row["expires_at"]):
                    db.execute(
                        "UPDATE connect_oauth_codes SET status='expired' WHERE code_id=?",
                        (row["code_id"],),
                    )
                    db.commit()
                    raise AuthorizationCodeError("Authorization code has expired.")
                if row["client_id"] != safe_client or row["redirect_uri"] != redirect_uri:
                    raise AuthorizationCodeError("Authorization code is invalid.")
                if not verify_pkce_s256(code_verifier, row["code_challenge"]):
                    raise AuthorizationCodeError("Authorization code is invalid.")

                db.execute(
                    """INSERT INTO connect_oauth_families
                    (family_id, owner_id, client_id, issuer, resource, scopes_json,
                     created_at, expires_at, status)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'active')""",
                    (
                        family_id, row["owner_id"], row["client_id"], issuer, resource,
                        row["scopes_json"], current.isoformat(),
                        refresh_expiry.isoformat(),
                    ),
                )
                db.execute(
                    """INSERT INTO connect_oauth_access_tokens
                    (token_id, family_id, token_digest, created_at, expires_at, status)
                    VALUES (?, ?, ?, ?, ?, 'active')""",
                    (secrets.token_urlsafe(18), family_id, access_digest,
                     current.isoformat(), access_expiry.isoformat()),
                )
                db.execute(
                    """INSERT INTO connect_oauth_refresh_tokens
                    (refresh_id, family_id, token_digest, created_at, expires_at, status)
                    VALUES (?, ?, ?, ?, ?, 'active')""",
                    (secrets.token_urlsafe(18), family_id, refresh_digest,
                     current.isoformat(), refresh_expiry.isoformat()),
                )
                db.execute(
                    "UPDATE connect_oauth_codes SET status='consumed' WHERE code_id=? AND status='issued'",
                    (row["code_id"],),
                )
                if db.execute("SELECT changes()").fetchone()[0] != 1:
                    raise AuthorizationCodeError("Authorization code is invalid or already used.")
                db.commit()
                return {
                    "access_token": access_token,
                    "refresh_token": refresh_token,
                    "token_type": "Bearer",
                    "expires_in": access_ttl_seconds,
                    "scope": " ".join(sorted(self._json_scopes(row["scopes_json"]))),
                    "resource": resource,
                }
            except Exception:
                db.rollback()
                raise

    def rotate_refresh_token(
        self,
        *,
        refresh_token: str,
        client_id: str,
        issuer: str,
        resource: str,
        access_ttl_seconds: int = 900,
        now: datetime | None = None,
    ) -> dict[str, object]:
        """Rotate a refresh token; reuse of an old token revokes its entire family."""
        current = self._now(now)
        if not isinstance(refresh_token, str) or not refresh_token or len(refresh_token) > 256:
            raise AuthorizationCodeError("Refresh token is invalid.")
        safe_client = self._identity(client_id, "client_id")
        if (
            not isinstance(issuer, str) or not issuer.startswith("https://") or len(issuer) > 2048
            or not isinstance(resource, str) or not resource.startswith("https://") or len(resource) > 2048
        ):
            raise AuthorizationCodeError("Canonical HTTPS issuer and resource identifiers are required.")
        if type(access_ttl_seconds) is not int or not 60 <= access_ttl_seconds <= 3600:
            raise AuthorizationCodeError("Access-token lifetime is outside policy.")

        digest = self._oauth_secret_digest(refresh_token)
        next_access = secrets.token_urlsafe(32)
        next_refresh = secrets.token_urlsafe(48)
        next_access_digest = self._oauth_secret_digest(next_access)
        next_refresh_digest = self._oauth_secret_digest(next_refresh)
        access_expiry = current + timedelta(seconds=access_ttl_seconds)

        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                row = db.execute(
                    "SELECT * FROM connect_oauth_refresh_tokens WHERE token_digest=?",
                    (digest,),
                ).fetchone()
                if row is None:
                    raise AuthorizationCodeError("Refresh token is invalid.")
                family = db.execute(
                    "SELECT * FROM connect_oauth_families WHERE family_id=?",
                    (row["family_id"],),
                ).fetchone()
                if (
                    family is None or family["client_id"] != safe_client
                    or family["issuer"] != issuer or family["resource"] != resource
                ):
                    raise AuthorizationCodeError("Refresh token is invalid.")
                if row["status"] == "used":
                    db.execute(
                        "UPDATE connect_oauth_families SET status='revoked' WHERE family_id=?",
                        (row["family_id"],),
                    )
                    db.execute(
                        "UPDATE connect_oauth_access_tokens SET status='revoked' WHERE family_id=?",
                        (row["family_id"],),
                    )
                    db.execute(
                        "UPDATE connect_oauth_refresh_tokens SET status='revoked' WHERE family_id=?",
                        (row["family_id"],),
                    )
                    db.commit()
                    raise AuthorizationCodeError("Refresh-token reuse detected; token family revoked.")
                family_expiry = self._dt(family["expires_at"])
                if (
                    row["status"] != "active"
                    or family["status"] != "active"
                    or current >= self._dt(row["expires_at"])
                    or current >= family_expiry
                ):
                    if current >= family_expiry:
                        # The family lifetime is absolute: expire every still-live
                        # refresh descendant together, not just the presented token.
                        db.execute(
                            "UPDATE connect_oauth_refresh_tokens SET status='expired' WHERE family_id=? AND status='active'",
                            (row["family_id"],),
                        )
                    else:
                        db.execute(
                            "UPDATE connect_oauth_refresh_tokens SET status='expired' WHERE refresh_id=? AND status='active'",
                            (row["refresh_id"],),
                        )
                    db.commit()
                    raise AuthorizationCodeError("Refresh token has expired or been revoked.")

                remaining_family_seconds = int((family_expiry - current).total_seconds())
                if remaining_family_seconds < 60:
                    db.execute(
                        "UPDATE connect_oauth_refresh_tokens SET status='expired' WHERE family_id=? AND status='active'",
                        (row["family_id"],),
                    )
                    db.commit()
                    raise AuthorizationCodeError("Refresh-token family is too close to expiry.")

                effective_access_ttl = min(access_ttl_seconds, remaining_family_seconds)
                access_expiry = current + timedelta(seconds=effective_access_ttl)
                db.execute(
                    "UPDATE connect_oauth_refresh_tokens SET status='used' WHERE refresh_id=? AND status='active'",
                    (row["refresh_id"],),
                )
                if db.execute("SELECT changes()").fetchone()[0] != 1:
                    raise AuthorizationCodeError("Refresh token is invalid.")
                db.execute(
                    """INSERT INTO connect_oauth_access_tokens
                    (token_id, family_id, token_digest, created_at, expires_at, status)
                    VALUES (?, ?, ?, ?, ?, 'active')""",
                    (secrets.token_urlsafe(18), row["family_id"], next_access_digest,
                     current.isoformat(), access_expiry.isoformat()),
                )
                db.execute(
                    """INSERT INTO connect_oauth_refresh_tokens
                    (refresh_id, family_id, token_digest, created_at, expires_at, status)
                    VALUES (?, ?, ?, ?, ?, 'active')""",
                    (secrets.token_urlsafe(18), row["family_id"], next_refresh_digest,
                     current.isoformat(), family["expires_at"]),
                )
                db.commit()
                return {
                    "access_token": next_access,
                    "refresh_token": next_refresh,
                    "token_type": "Bearer",
                    "expires_in": effective_access_ttl,
                    "scope": " ".join(sorted(self._json_scopes(family["scopes_json"]))),
                    "resource": resource,
                }
            except Exception:
                db.rollback()
                raise

    def resolve_access_token(
        self,
        *,
        access_token: str,
        issuer: str,
        resource: str,
        now: datetime | None = None,
    ) -> dict[str, object] | None:
        """Resolve an opaque bearer token to active, resource-bound grant data."""
        current = self._now(now)
        if not isinstance(access_token, str) or not access_token or len(access_token) > 256:
            return None
        if (
            not isinstance(issuer, str) or not issuer.startswith("https://")
            or not isinstance(resource, str) or not resource.startswith("https://")
        ):
            return None
        digest = self._oauth_secret_digest(access_token)
        with self._connect() as db:
            row = db.execute(
                """SELECT a.*, f.owner_id, f.client_id, f.issuer, f.resource,
                          f.scopes_json, f.status AS family_status,
                          f.expires_at AS family_expires_at
                   FROM connect_oauth_access_tokens a
                   JOIN connect_oauth_families f ON f.family_id=a.family_id
                   WHERE a.token_digest=?""",
                (digest,),
            ).fetchone()
        if (
            row is None or row["status"] != "active"
            or row["family_status"] != "active"
            or row["issuer"] != issuer or row["resource"] != resource
            or current >= self._dt(row["expires_at"])
            or current >= self._dt(row["family_expires_at"])
        ):
            return None
        return {
            "owner_id": row["owner_id"],
            "client_id": row["client_id"],
            "issuer": row["issuer"],
            "resource": row["resource"],
            "scopes": self._json_scopes(row["scopes_json"]),
            "expires_at": self._dt(row["expires_at"]),
        }

    def revoke_oauth_token_family(self, *, owner_id: str, family_id: str) -> bool:
        """Revoke an owner's token family and all descendant access/refresh tokens."""
        owner = self._identity(owner_id, "owner_id")
        key = self._identity(family_id, "family_id")
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            family = db.execute(
                "SELECT family_id FROM connect_oauth_families WHERE family_id=? AND owner_id=?",
                (key, owner),
            ).fetchone()
            if family is None:
                db.rollback()
                return False
            db.execute("UPDATE connect_oauth_families SET status='revoked' WHERE family_id=?", (key,))
            db.execute("UPDATE connect_oauth_access_tokens SET status='revoked' WHERE family_id=?", (key,))
            db.execute("UPDATE connect_oauth_refresh_tokens SET status='revoked' WHERE family_id=?", (key,))
            db.commit()
        return True
