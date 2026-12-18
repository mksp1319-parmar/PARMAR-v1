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
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable

from .oauth import (
    OAuthAuthorizationRequest,
    OAuthClientRegistry,
    validate_authorization_request,
    _valid_https_identifier,
    _valid_resource_identifier,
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


def _validated_persisted_scopes(raw: object) -> list[str]:
    """Decode persisted OAuth scopes before any grant state is mutated."""
    try:
        scopes = json.loads(raw)
    except (TypeError, ValueError) as exc:
        raise AuthorizationCodeError("Persisted OAuth scopes are invalid.") from exc
    if (
        not isinstance(scopes, list)
        or not scopes
        or any(not isinstance(scope, str) or not scope.strip() for scope in scopes)
        or len(scopes) != len(set(scopes))
    ):
        raise AuthorizationCodeError("Persisted OAuth scopes are invalid.")
    return scopes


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
                CREATE TABLE IF NOT EXISTS connect_recovery_delivery_validation_anchor_receipts (
                    receipt_id TEXT PRIMARY KEY,
                    nonce TEXT NOT NULL UNIQUE,
                    anchor_key_id TEXT NOT NULL,
                    anchor_sequence INTEGER NOT NULL CHECK (anchor_sequence > 0),
                    checkpoint_sha256 TEXT NOT NULL,
                    checkpoint_head_hash TEXT NOT NULL,
                    checkpoint_report_count INTEGER NOT NULL CHECK (checkpoint_report_count >= 0),
                    issued_at TEXT NOT NULL,
                    previous_hash TEXT NOT NULL,
                    event_hash TEXT NOT NULL UNIQUE,
                    UNIQUE(anchor_key_id, anchor_sequence)
                );
                CREATE INDEX IF NOT EXISTS idx_connect_validation_anchor_receipts_time
                    ON connect_recovery_delivery_validation_anchor_receipts(issued_at, receipt_id);
                CREATE TABLE IF NOT EXISTS connect_recovery_delivery_validation_reports (
                    report_sha256 TEXT PRIMARY KEY,
                    key_id TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    report_json TEXT NOT NULL,
                    previous_hash TEXT NOT NULL,
                    event_hash TEXT NOT NULL UNIQUE
                );
                CREATE TABLE IF NOT EXISTS connect_recovery_delivery_validation_checkpoints (
                    checkpoint_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    checkpoint_json TEXT NOT NULL,
                    checkpoint_sha256 TEXT NOT NULL UNIQUE,
                    key_id TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS connect_recovery_delivery_validation_events (
                    validation_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    report_sha256 TEXT NOT NULL,
                    evidence_sha256 TEXT NOT NULL,
                    key_id TEXT NOT NULL,
                    validated_at TEXT NOT NULL,
                    previous_hash TEXT NOT NULL,
                    event_hash TEXT NOT NULL UNIQUE
                );
                CREATE INDEX IF NOT EXISTS idx_connect_recovery_delivery_validation_time
                    ON connect_recovery_delivery_validation_events(validated_at, validation_id);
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
                CREATE TABLE IF NOT EXISTS connect_authority_delegation_checkpoints (
                    checkpoint_sha256 TEXT PRIMARY KEY,
                    package_sha256 TEXT NOT NULL,
                    checkpoint_key_id TEXT NOT NULL,
                    checkpoint_json TEXT NOT NULL,
                    retained_at TEXT NOT NULL,
                    previous_hash TEXT NOT NULL,
                    event_hash TEXT NOT NULL UNIQUE
                );
                CREATE TABLE IF NOT EXISTS connect_authority_delegation_checkpoint_verifications (
                    verification_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    checkpoint_sha256 TEXT NOT NULL REFERENCES connect_authority_delegation_checkpoints(checkpoint_sha256),
                    package_sha256 TEXT NOT NULL,
                    verifier_key_id TEXT NOT NULL,
                    verified_at TEXT NOT NULL,
                    previous_hash TEXT NOT NULL,
                    event_hash TEXT NOT NULL UNIQUE
                );
                CREATE INDEX IF NOT EXISTS idx_connect_authority_delegation_checkpoint_verifications
                    ON connect_authority_delegation_checkpoint_verifications(checkpoint_sha256, verification_id);
                CREATE INDEX IF NOT EXISTS idx_connect_authority_delegation_checkpoints_time
                    ON connect_authority_delegation_checkpoints(retained_at, checkpoint_sha256);
                CREATE TABLE IF NOT EXISTS connect_authority_delegation_verification_exports (
                    export_sha256 TEXT PRIMARY KEY,
                    package_key_id TEXT NOT NULL,
                    export_json TEXT NOT NULL,
                    retained_at TEXT NOT NULL,
                    previous_hash TEXT NOT NULL,
                    event_hash TEXT NOT NULL UNIQUE
                );
                CREATE INDEX IF NOT EXISTS idx_connect_authority_delegation_verification_exports_time
                    ON connect_authority_delegation_verification_exports(retained_at, export_sha256);
                CREATE TABLE IF NOT EXISTS connect_authority_delegation_verification_anchor_receipts (
                    receipt_id TEXT PRIMARY KEY,
                    nonce TEXT NOT NULL UNIQUE,
                    anchor_key_id TEXT NOT NULL,
                    anchor_sequence INTEGER NOT NULL CHECK(anchor_sequence > 0),
                    checkpoint_sha256 TEXT NOT NULL,
                    checkpoint_head_hash TEXT NOT NULL,
                    checkpoint_export_count INTEGER NOT NULL CHECK(checkpoint_export_count >= 0),
                    issued_at TEXT NOT NULL,
                    receipt_json TEXT NOT NULL,
                    receipt_sha256 TEXT NOT NULL,
                    checkpoint_envelope_json TEXT,
                    previous_hash TEXT NOT NULL,
                    event_hash TEXT NOT NULL UNIQUE,
                    UNIQUE(anchor_key_id, anchor_sequence)
                );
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
                    resource TEXT,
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
                CREATE TABLE IF NOT EXISTS connect_consent_revocations (
                    request_id TEXT PRIMARY KEY REFERENCES connect_requests(request_id),
                    owner_id TEXT NOT NULL,
                    revoked_at TEXT NOT NULL,
                    reason_code TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_connect_consent_revocations_owner
                    ON connect_consent_revocations(owner_id, revoked_at);
                CREATE TABLE IF NOT EXISTS connect_consent_revocation_events (
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    request_id TEXT NOT NULL REFERENCES connect_requests(request_id),
                    owner_id TEXT NOT NULL,
                    client_id TEXT NOT NULL,
                    revoked_scopes_json TEXT NOT NULL,
                    occurred_at TEXT NOT NULL,
                    reason_code TEXT NOT NULL,
                    previous_hash TEXT NOT NULL,
                    event_hash TEXT NOT NULL UNIQUE
                );
                CREATE INDEX IF NOT EXISTS idx_connect_consent_revocation_events_owner
                    ON connect_consent_revocation_events(owner_id, event_id);
                CREATE TABLE IF NOT EXISTS connect_consent_revocation_checkpoint_outbox (
                    checkpoint_sha256 TEXT PRIMARY KEY,
                    checkpoint_envelope_json TEXT NOT NULL,
                    status TEXT NOT NULL CHECK (status IN ('pending', 'acknowledged')),
                    created_at TEXT NOT NULL,
                    acknowledged_at TEXT,
                    receipt_id TEXT UNIQUE
                );
                CREATE INDEX IF NOT EXISTS idx_connect_consent_checkpoint_outbox_status
                    ON connect_consent_revocation_checkpoint_outbox(status, created_at);
                CREATE TABLE IF NOT EXISTS connect_consent_revocation_anchor_receipts (
                    receipt_id TEXT PRIMARY KEY,
                    nonce TEXT NOT NULL UNIQUE,
                    anchor_key_id TEXT NOT NULL,
                    anchor_sequence INTEGER NOT NULL CHECK (anchor_sequence > 0),
                    checkpoint_sha256 TEXT NOT NULL REFERENCES connect_consent_revocation_checkpoint_outbox(checkpoint_sha256),
                    checkpoint_head_hash TEXT NOT NULL,
                    checkpoint_event_count INTEGER NOT NULL CHECK (checkpoint_event_count >= 0),
                    issued_at TEXT NOT NULL,
                    receipt_json TEXT NOT NULL,
                    receipt_sha256 TEXT NOT NULL,
                    previous_hash TEXT NOT NULL,
                    event_hash TEXT NOT NULL UNIQUE,
                    UNIQUE(anchor_key_id, anchor_sequence)
                );
                CREATE INDEX IF NOT EXISTS idx_connect_consent_anchor_receipts_key_sequence
                    ON connect_consent_revocation_anchor_receipts(anchor_key_id, anchor_sequence);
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
            oauth_code_columns = {row["name"] for row in db.execute("PRAGMA table_info(connect_oauth_codes)").fetchall()}
            if "resource" not in oauth_code_columns:
                db.execute("ALTER TABLE connect_oauth_codes ADD COLUMN resource TEXT")
            # Codes issued before resource binding cannot be safely redeemed under RFC 8707.
            db.execute("UPDATE connect_oauth_codes SET status='revoked' WHERE resource IS NULL AND status='issued'")
            family_columns = {row["name"] for row in db.execute("PRAGMA table_info(connect_oauth_families)").fetchall()}
            if "request_id" not in family_columns:
                db.execute("ALTER TABLE connect_oauth_families ADD COLUMN request_id TEXT REFERENCES connect_requests(request_id)")
            # Legacy token families predate the consent binding. Revoke them fail-closed:
            # an unbound bearer grant must never survive the migration as active.
            db.execute("UPDATE connect_oauth_families SET status='revoked' WHERE request_id IS NULL AND status='active'")
            db.execute(
                """UPDATE connect_oauth_access_tokens SET status='revoked'
                WHERE family_id IN (
                    SELECT family_id FROM connect_oauth_families
                    WHERE request_id IS NULL AND status='revoked'
                ) AND status='active'"""
            )
            db.execute(
                """UPDATE connect_oauth_refresh_tokens SET status='revoked'
                WHERE family_id IN (
                    SELECT family_id FROM connect_oauth_families
                    WHERE request_id IS NULL AND status='revoked'
                ) AND status IN ('active', 'used')"""
            )
            receipt_columns = {row["name"] for row in db.execute("PRAGMA table_info(connect_recovery_delivery_validation_anchor_receipts)").fetchall()}
            if "receipt_json" not in receipt_columns:
                db.execute("ALTER TABLE connect_recovery_delivery_validation_anchor_receipts ADD COLUMN receipt_json TEXT")
            if "checkpoint_envelope_json" not in receipt_columns:
                db.execute("ALTER TABLE connect_recovery_delivery_validation_anchor_receipts ADD COLUMN checkpoint_envelope_json TEXT")
            delegation_receipt_columns = {row["name"] for row in db.execute("PRAGMA table_info(connect_authority_delegation_verification_anchor_receipts)").fetchall()}
            if "checkpoint_envelope_json" not in delegation_receipt_columns:
                db.execute("ALTER TABLE connect_authority_delegation_verification_anchor_receipts ADD COLUMN checkpoint_envelope_json TEXT")


    @staticmethod
    def _stored_datetime(value: str) -> datetime:
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError("Stored CONNECT timestamp is not timezone-aware.")
        return parsed.astimezone(timezone.utc)

    @staticmethod
    def _secret_digest(value: object) -> str:
        if not isinstance(value, str) or not value or len(value) > 4096:
            raise AuthorizationCodeError("Credential is invalid.")
        try:
            encoded = value.encode("ascii")
        except UnicodeEncodeError as exc:
            raise AuthorizationCodeError("Credential is invalid.") from exc
        return hashlib.sha256(encoded).hexdigest()

    @staticmethod
    def _invitation_from_row(row: sqlite3.Row) -> Invitation:
        return Invitation(
            invitation_id=row["invitation_id"], owner_id=row["owner_id"],
            token_digest=row["token_digest"],
            scopes=frozenset(json.loads(row["scopes_json"])),
            created_at=SQLiteInvitationRegistry._stored_datetime(row["created_at"]),
            expires_at=SQLiteInvitationRegistry._stored_datetime(row["expires_at"]),
            status=row["status"],
        )

    @staticmethod
    def _request_from_row(row: sqlite3.Row) -> ConnectionRequest:
        return ConnectionRequest(
            request_id=row["request_id"], invitation_id=row["invitation_id"],
            owner_id=row["owner_id"], client_id=row["client_id"],
            client_name=row["client_name"],
            requested_scopes=frozenset(json.loads(row["requested_scopes_json"])),
            created_at=SQLiteInvitationRegistry._stored_datetime(row["created_at"]),
            status=row["status"],
            approved_scopes=frozenset(json.loads(row["approved_scopes_json"])),
            decided_at=(
                SQLiteInvitationRegistry._stored_datetime(row["decided_at"])
                if row["decided_at"] else None
            ),
        )

    def create(
        self, *, owner_id: str, scopes: Iterable[str],
        ttl_seconds: int = 600, now: datetime | None = None,
    ) -> CreatedInvitation:
        owner = self._identity(owner_id, "owner_id")
        granted = self._scopes(scopes)
        if isinstance(ttl_seconds, bool) or not isinstance(ttl_seconds, int) or not 30 <= ttl_seconds <= 1800:
            raise InvalidInvitation("Invitation lifetime must be between 30 and 1800 seconds.")
        created = self._now(now)
        token = secrets.token_urlsafe(32)
        digest = hashlib.sha256(token.encode("ascii")).hexdigest()
        invitation_id = str(uuid.uuid4())
        expires = created + timedelta(seconds=ttl_seconds)
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                """INSERT INTO connect_invitations
                (invitation_id, owner_id, token_digest, scopes_json, created_at, expires_at, status)
                VALUES (?, ?, ?, ?, ?, ?, 'pending')""",
                (invitation_id, owner, digest, json.dumps(sorted(granted)),
                 created.isoformat(), expires.isoformat()),
            )
            db.commit()
        return CreatedInvitation(invitation_id, token, expires, granted)

    def submit_request(
        self, *, invitation_token: str, client_id: str, client_name: str,
        requested_scopes: Iterable[str], invitation_id: str | None = None,
        now: datetime | None = None,
    ) -> ConnectionRequest:
        current = self._now(now)
        if not isinstance(invitation_token, str) or not invitation_token or len(invitation_token) > 256:
            raise InvalidInvitation("A valid invitation token is required.")
        try:
            digest = hashlib.sha256(invitation_token.encode("ascii")).hexdigest()
        except UnicodeEncodeError as exc:
            raise InvalidInvitation("A valid invitation token is required.") from exc
        client = self._identity(client_id, "client_id")
        name = self._identity(client_name, "client_name")
        scopes = self._scopes(requested_scopes)
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT * FROM connect_invitations WHERE token_digest=?", (digest,)
            ).fetchone()
            if row is None:
                db.rollback()
                raise InvitationNotFound("Invitation is invalid or unavailable.")
            if invitation_id is not None:
                try:
                    expected_invitation_id = self._identity(invitation_id, "invitation_id")
                except InvalidInvitation:
                    db.rollback()
                    raise InvitationNotFound("Invitation is invalid or unavailable.")
                if not hmac.compare_digest(row["invitation_id"], expected_invitation_id):
                    db.rollback()
                    raise InvitationNotFound("Invitation is invalid or unavailable.")
            if row["status"] != "pending":
                db.rollback()
                raise InvitationAlreadyUsed("Invitation is no longer available.")
            if current >= self._stored_datetime(row["expires_at"]):
                db.execute(
                    "UPDATE connect_invitations SET status='expired' WHERE invitation_id=? AND status='pending'",
                    (row["invitation_id"],),
                )
                db.commit()
                raise InvitationExpired("Invitation has expired.")
            allowed = frozenset(json.loads(row["scopes_json"]))
            if not scopes.issubset(allowed):
                db.rollback()
                raise InvalidInvitation("Requested permissions exceed the invitation's allowed scopes.")
            request_id = str(uuid.uuid4())
            db.execute(
                """INSERT INTO connect_requests
                (request_id, invitation_id, owner_id, client_id, client_name,
                 requested_scopes_json, created_at, status, approved_scopes_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', '[]')""",
                (request_id, row["invitation_id"], row["owner_id"], client, name,
                 json.dumps(sorted(scopes)), current.isoformat()),
            )
            changed = db.execute(
                "UPDATE connect_invitations SET status='redeemed' WHERE invitation_id=? AND status='pending'",
                (row["invitation_id"],),
            ).rowcount
            if changed != 1:
                db.rollback()
                raise InvitationAlreadyUsed("Invitation is no longer available.")
            db.commit()
            request_row = db.execute(
                "SELECT * FROM connect_requests WHERE request_id=?", (request_id,)
            ).fetchone()
        return self._request_from_row(request_row)

    def pending_for_owner(
        self, *, owner_id: str, now: datetime | None = None,
    ) -> tuple[ConnectionRequest, ...]:
        owner = self._identity(owner_id, "owner_id")
        self._now(now)
        with self._connect() as db:
            rows = db.execute(
                """SELECT * FROM connect_requests
                WHERE owner_id=? AND status='pending'
                ORDER BY created_at, request_id""", (owner,)
            ).fetchall()
        return tuple(self._request_from_row(row) for row in rows)

    def approved_for_owner(
        self, *, owner_id: str,
    ) -> tuple[ConnectionRequest, ...]:
        """List only active, owner-approved consents; revoked grants are excluded."""
        owner = self._identity(owner_id, "owner_id")
        with self._connect() as db:
            rows = db.execute(
                """SELECT r.* FROM connect_requests r
                LEFT JOIN connect_consent_revocations cr ON cr.request_id=r.request_id
                WHERE r.owner_id=? AND r.status='approved' AND cr.request_id IS NULL
                ORDER BY r.decided_at, r.request_id""",
                (owner,),
            ).fetchall()
        return tuple(self._request_from_row(row) for row in rows)

    def decide(
        self, *, owner_id: str, request_id: str, decision: str,
        approved_scopes: Iterable[str] = (), now: datetime | None = None,
    ) -> ConnectionRequest:
        owner = self._identity(owner_id, "owner_id")
        request_key = self._identity(request_id, "request_id")
        current = self._now(now)
        if decision not in {"accept", "reject"}:
            raise InvalidInvitation("Decision must be accept or reject.")
        granted = frozenset() if decision == "reject" else self._scopes(approved_scopes)
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT * FROM connect_requests WHERE request_id=? AND owner_id=?",
                (request_key, owner),
            ).fetchone()
            if row is None:
                db.rollback()
                raise InvitationNotFound("Connection request is unavailable.")
            if row["status"] != "pending":
                db.rollback()
                raise InvitationAlreadyUsed("Connection request has already been decided.")
            requested = frozenset(json.loads(row["requested_scopes_json"]))
            if decision == "accept" and (not granted or not granted.issubset(requested)):
                db.rollback()
                raise InvalidInvitation("Approved permissions must be a non-empty subset of requested permissions.")
            status = "approved" if decision == "accept" else "rejected"
            db.execute(
                """UPDATE connect_requests SET status=?, approved_scopes_json=?, decided_at=?
                WHERE request_id=? AND owner_id=? AND status='pending'""",
                (status, json.dumps(sorted(granted)), current.isoformat(), request_key, owner),
            )
            db.commit()
            updated = db.execute(
                "SELECT * FROM connect_requests WHERE request_id=?", (request_key,)
            ).fetchone()
        return self._request_from_row(updated)

    def revoke_invitation(self, *, owner_id: str, invitation_id: str) -> None:
        owner = self._identity(owner_id, "owner_id")
        key = self._identity(invitation_id, "invitation_id")
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT status FROM connect_invitations WHERE invitation_id=? AND owner_id=?",
                (key, owner),
            ).fetchone()
            if row is None:
                db.rollback()
                raise InvitationNotFound("Invitation is unavailable.")
            if row["status"] != "pending":
                db.rollback()
                raise InvitationAlreadyUsed("Invitation is no longer pending.")
            db.execute(
                "UPDATE connect_invitations SET status='revoked' WHERE invitation_id=? AND owner_id=? AND status='pending'",
                (key, owner),
            )
            db.commit()

    def issue_authorization_code(
        self, *, owner_id: str, request_id: str,
        authorization_request: OAuthAuthorizationRequest,
        clients: OAuthClientRegistry, ttl_seconds: int = 120,
        now: datetime | None = None,
    ) -> str:
        owner = self._identity(owner_id, "owner_id")
        request_key = self._identity(request_id, "request_id")
        current = self._now(now)
        if not isinstance(clients, OAuthClientRegistry) or type(authorization_request) is not OAuthAuthorizationRequest:
            raise AuthorizationCodeError("A validated OAuth authorization request is required.")
        if isinstance(ttl_seconds, bool) or not isinstance(ttl_seconds, int) or not 1 <= ttl_seconds <= 600:
            raise AuthorizationCodeError("Authorization-code lifetime is invalid.")
        client = clients.get(authorization_request.client_id)
        if (client is None or authorization_request.redirect_uri not in client.redirect_uris
            or not authorization_request.scopes
            or not authorization_request.scopes.issubset(client.allowed_scopes)
            or not _valid_resource_identifier(authorization_request.resource)):
            raise AuthorizationCodeError("OAuth authorization request is not registered.")
        code = secrets.token_urlsafe(32)
        digest = hashlib.sha256(code.encode("ascii")).hexdigest()
        code_id = str(uuid.uuid4())
        expires = current + timedelta(seconds=ttl_seconds)
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT * FROM connect_requests WHERE request_id=? AND owner_id=?",
                (request_key, owner),
            ).fetchone()
            if row is None or row["status"] != "approved":
                db.rollback()
                raise AuthorizationCodeError("Owner approval is required before issuing a code.")
            if db.execute(
                "SELECT 1 FROM connect_consent_revocations WHERE request_id=?",
                (request_key,),
            ).fetchone():
                db.rollback()
                raise AuthorizationCodeError("Owner consent has been revoked.")
            approved = frozenset(json.loads(row["approved_scopes_json"]))
            if (row["client_id"] != authorization_request.client_id
                or not authorization_request.scopes.issubset(approved)):
                db.rollback()
                raise AuthorizationCodeError("OAuth request does not match the approved consent.")
            active = db.execute(
                "SELECT 1 FROM connect_oauth_codes WHERE request_id=? AND status='issued'",
                (request_key,),
            ).fetchone()
            if active:
                db.rollback()
                raise AuthorizationCodeAlreadyIssued("An active authorization code already exists.")
            db.execute(
                """INSERT INTO connect_oauth_codes
                (code_id, request_id, owner_id, client_id, redirect_uri, code_digest,
                 code_challenge, resource, scopes_json, created_at, expires_at, status)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'issued')""",
                (code_id, request_key, owner, authorization_request.client_id,
                 authorization_request.redirect_uri, digest,
                 authorization_request.code_challenge, authorization_request.resource,
                 json.dumps(sorted(authorization_request.scopes)),
                 current.isoformat(), expires.isoformat()),
            )
            db.commit()
        return code

    def redeem_authorization_code(
        self, *, code: str, client_id: str, redirect_uri: str,
        code_verifier: str, resource: str, now: datetime | None = None,
    ) -> RedeemedAuthorizationCode:
        current = self._now(now)
        digest = self._secret_digest(code)
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT * FROM connect_oauth_codes WHERE code_digest=?", (digest,)
            ).fetchone()
            if row is None or row["status"] != "issued":
                db.rollback()
                raise AuthorizationCodeError("Authorization code is invalid or already consumed.")
            if current >= self._stored_datetime(row["expires_at"]):
                db.execute(
                    "UPDATE connect_oauth_codes SET status='expired' WHERE code_id=? AND status='issued'",
                    (row["code_id"],),
                )
                db.commit()
                raise AuthorizationCodeError("Authorization code expired.")
            if row["client_id"] != client_id or row["redirect_uri"] != redirect_uri:
                db.rollback()
                raise AuthorizationCodeError("Authorization code client or redirect URI mismatch.")
            if row["resource"] is None or row["resource"] != resource:
                db.rollback()
                raise AuthorizationCodeError("Authorization code protected-resource mismatch.")
            if not verify_pkce_s256(code_verifier, row["code_challenge"]):
                db.rollback()
                raise AuthorizationCodeError("Authorization code PKCE verification failed.")
            changed = db.execute(
                "UPDATE connect_oauth_codes SET status='consumed' WHERE code_id=? AND status='issued'",
                (row["code_id"],),
            ).rowcount
            if changed != 1:
                db.rollback()
                raise AuthorizationCodeError("Authorization code was already consumed.")
            db.commit()
        return RedeemedAuthorizationCode(
            request_id=row["request_id"], owner_id=row["owner_id"],
            client_id=row["client_id"], redirect_uri=row["redirect_uri"],
            scopes=frozenset(json.loads(row["scopes_json"])),
        )

    def exchange_authorization_code(
        self, *, code: str, client_id: str, redirect_uri: str,
        code_verifier: str, issuer: str, resource: str,
        access_ttl_seconds: int = 900, refresh_ttl_seconds: int = 2592000,
        now: datetime | None = None,
    ) -> dict[str, object]:
        current = self._now(now)
        if not _valid_https_identifier(issuer) or not _valid_https_identifier(resource):
            raise AuthorizationCodeError("OAuth issuer and resource must be canonical HTTPS identifiers.")
        if (isinstance(access_ttl_seconds, bool) or not isinstance(access_ttl_seconds, int)
            or not 60 <= access_ttl_seconds <= 3600
            or isinstance(refresh_ttl_seconds, bool) or not isinstance(refresh_ttl_seconds, int)
            or not 3600 <= refresh_ttl_seconds <= 2592000):
            raise AuthorizationCodeError("OAuth token lifetime is invalid.")
        # Keep code consumption and token-family creation in one SQLite transaction.
        code_digest = self._secret_digest(code)
        access = secrets.token_urlsafe(32)
        refresh = secrets.token_urlsafe(48)
        family_id, access_id, refresh_id = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())
        access_digest = hashlib.sha256(access.encode("ascii")).hexdigest()
        refresh_digest = hashlib.sha256(refresh.encode("ascii")).hexdigest()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT * FROM connect_oauth_codes WHERE code_digest=?", (code_digest,)
            ).fetchone()
            if row is None or row["status"] != "issued":
                db.rollback()
                raise AuthorizationCodeError("Authorization code is invalid or already consumed.")
            if current >= self._stored_datetime(row["expires_at"]):
                db.execute("UPDATE connect_oauth_codes SET status='expired' WHERE code_id=?", (row["code_id"],))
                db.commit()
                raise AuthorizationCodeError("Authorization code expired.")
            if row["client_id"] != client_id or row["redirect_uri"] != redirect_uri:
                db.rollback()
                raise AuthorizationCodeError("Authorization code client or redirect URI mismatch.")
            if row["resource"] is None or row["resource"] != resource:
                db.rollback()
                raise AuthorizationCodeError("Authorization code protected-resource mismatch.")
            if not verify_pkce_s256(code_verifier, row["code_challenge"]):
                db.rollback()
                raise AuthorizationCodeError("Authorization code PKCE verification failed.")
            if db.execute(
                "SELECT 1 FROM connect_consent_revocations WHERE request_id=?",
                (row["request_id"],),
            ).fetchone():
                db.rollback()
                raise AuthorizationCodeError("Owner consent has been revoked.")
            stored_scopes = _validated_persisted_scopes(row["scopes_json"])
            family_expiry = current + timedelta(seconds=refresh_ttl_seconds)
            access_expiry = min(current + timedelta(seconds=access_ttl_seconds), family_expiry)
            db.execute(
                "UPDATE connect_oauth_codes SET status='consumed' WHERE code_id=? AND status='issued'",
                (row["code_id"],),
            )
            db.execute(
                """INSERT INTO connect_oauth_families
                (family_id, owner_id, client_id, issuer, resource, scopes_json, created_at, expires_at, status, request_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'active', ?)""",
                (family_id, row["owner_id"], row["client_id"], issuer, resource,
                 row["scopes_json"], current.isoformat(), family_expiry.isoformat(), row["request_id"]),
            )
            db.execute(
                """INSERT INTO connect_oauth_access_tokens
                (token_id, family_id, token_digest, created_at, expires_at, status)
                VALUES (?, ?, ?, ?, ?, 'active')""",
                (access_id, family_id, access_digest, current.isoformat(), access_expiry.isoformat()),
            )
            db.execute(
                """INSERT INTO connect_oauth_refresh_tokens
                (refresh_id, family_id, token_digest, created_at, expires_at, status)
                VALUES (?, ?, ?, ?, ?, 'active')""",
                (refresh_id, family_id, refresh_digest, current.isoformat(), family_expiry.isoformat()),
            )
            db.commit()
        return {
            "access_token": access, "refresh_token": refresh,
            "token_type": "Bearer", "expires_in": max(0, int((access_expiry-current).total_seconds())),
            "scope": " ".join(stored_scopes), "resource": resource,
        }

    def rotate_refresh_token(
        self, *, refresh_token: str, client_id: str, issuer: str, resource: str,
        access_ttl_seconds: int = 900, now: datetime | None = None,
    ) -> dict[str, object]:
        current = self._now(now)
        digest = self._secret_digest(refresh_token)
        if (not isinstance(client_id, str) or not client_id
            or not _valid_https_identifier(issuer)
            or not _valid_https_identifier(resource)
            or isinstance(access_ttl_seconds, bool) or not isinstance(access_ttl_seconds, int)
            or not 60 <= access_ttl_seconds <= 3600):
            raise AuthorizationCodeError("Refresh-token request is invalid.")
        new_access, new_refresh = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                """SELECT rt.*, f.owner_id, f.client_id, f.issuer, f.resource,
                    f.scopes_json, f.expires_at AS family_expires_at, f.status AS family_status,
                    f.request_id, cr.request_id AS revoked_request_id
                FROM connect_oauth_refresh_tokens rt
                JOIN connect_oauth_families f ON f.family_id=rt.family_id
                LEFT JOIN connect_consent_revocations cr ON cr.request_id=f.request_id
                WHERE rt.token_digest=?""", (digest,)
            ).fetchone()
            if row is None:
                db.rollback()
                raise AuthorizationCodeError("Refresh token is invalid.")
            if row["revoked_request_id"] is not None:
                db.execute("UPDATE connect_oauth_families SET status='revoked' WHERE family_id=?", (row["family_id"],))
                db.execute("UPDATE connect_oauth_access_tokens SET status='revoked' WHERE family_id=?", (row["family_id"],))
                db.execute("UPDATE connect_oauth_refresh_tokens SET status='revoked' WHERE family_id=?", (row["family_id"],))
                db.commit()
                raise AuthorizationCodeError("Owner consent has been revoked.")
            if row["status"] == "used":
                db.execute("UPDATE connect_oauth_families SET status='revoked' WHERE family_id=?", (row["family_id"],))
                db.execute("UPDATE connect_oauth_access_tokens SET status='revoked' WHERE family_id=?", (row["family_id"],))
                db.execute("UPDATE connect_oauth_refresh_tokens SET status='revoked' WHERE family_id=?", (row["family_id"],))
                db.commit()
                raise AuthorizationCodeError("Refresh token reuse detected; token family revoked.")
            if row["status"] != "active" or row["family_status"] != "active":
                db.rollback()
                raise AuthorizationCodeError("Refresh token is invalid or revoked.")
            if (row["client_id"] != client_id or row["issuer"] != issuer or row["resource"] != resource):
                db.rollback()
                raise AuthorizationCodeError("Refresh token client, issuer, or resource mismatch.")
            family_expiry = self._stored_datetime(row["family_expires_at"])
            token_expiry = self._stored_datetime(row["expires_at"])
            stored_scopes = _validated_persisted_scopes(row["scopes_json"])
            if current >= family_expiry or current >= token_expiry:
                db.execute(
                    "UPDATE connect_oauth_families SET status='revoked' WHERE family_id=? AND status='active'",
                    (row["family_id"],),
                )
                db.execute(
                    "UPDATE connect_oauth_refresh_tokens SET status='expired' WHERE family_id=? AND status='active'",
                    (row["family_id"],),
                )
                db.commit()
                raise AuthorizationCodeError("Refresh token or token family expired.")
            remaining = (family_expiry-current).total_seconds()
            lifetime = min(access_ttl_seconds, int(remaining))
            if lifetime < 60:
                db.execute(
                    "UPDATE connect_oauth_refresh_tokens SET status='expired' WHERE family_id=? AND status='active'",
                    (row["family_id"],),
                )
                db.commit()
                raise AuthorizationCodeError("Insufficient family lifetime remains for a new access token.")
            access_expiry = current + timedelta(seconds=lifetime)
            new_access_id, new_refresh_id = str(uuid.uuid4()), str(uuid.uuid4())
            db.execute(
                "UPDATE connect_oauth_refresh_tokens SET status='used' WHERE refresh_id=? AND status='active'",
                (row["refresh_id"],),
            )
            db.execute(
                """INSERT INTO connect_oauth_access_tokens
                (token_id, family_id, token_digest, created_at, expires_at, status)
                VALUES (?, ?, ?, ?, ?, 'active')""",
                (new_access_id, row["family_id"], hashlib.sha256(new_access.encode("ascii")).hexdigest(),
                 current.isoformat(), access_expiry.isoformat()),
            )
            db.execute(
                """INSERT INTO connect_oauth_refresh_tokens
                (refresh_id, family_id, token_digest, created_at, expires_at, status)
                VALUES (?, ?, ?, ?, ?, 'active')""",
                (new_refresh_id, row["family_id"], hashlib.sha256(new_refresh.encode("ascii")).hexdigest(),
                 current.isoformat(), family_expiry.isoformat()),
            )
            db.commit()
        return {
            "access_token": new_access, "refresh_token": new_refresh,
            "token_type": "Bearer", "expires_in": lifetime,
            "scope": " ".join(stored_scopes), "resource": resource,
        }

    def resolve_access_token(
        self, *, access_token: str, issuer: str, resource: str,
        now: datetime | None = None,
    ) -> dict[str, object] | None:
        try:
            current = self._now(now)
            digest = self._secret_digest(access_token)
        except (AuthorizationCodeError, InvalidInvitation, TypeError):
            return None
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                """SELECT at.token_id, at.status AS token_status, at.expires_at AS token_expires_at,
                    f.family_id, f.owner_id, f.client_id, f.issuer, f.resource,
                    f.scopes_json, f.status AS family_status, f.expires_at AS family_expires_at,
                    f.request_id, cr.request_id AS revoked_request_id
                FROM connect_oauth_access_tokens at
                JOIN connect_oauth_families f ON f.family_id=at.family_id
                LEFT JOIN connect_consent_revocations cr ON cr.request_id=f.request_id
                WHERE at.token_digest=?""", (digest,)
            ).fetchone()
            if row is None:
                db.rollback()
                return None
            if (row["token_status"] != "active" or row["family_status"] != "active"
                or row["revoked_request_id"] is not None
                or row["issuer"] != issuer or row["resource"] != resource
                or current >= self._stored_datetime(row["token_expires_at"])
                or current >= self._stored_datetime(row["family_expires_at"])):
                db.commit()
                return None
            db.commit()
        try:
            stored_scopes = _validated_persisted_scopes(row["scopes_json"])
        except AuthorizationCodeError:
            return None
        return {
            "owner_id": row["owner_id"], "client_id": row["client_id"],
            "issuer": row["issuer"], "resource": row["resource"],
            "scopes": frozenset(stored_scopes),
            "expires_at": self._stored_datetime(row["token_expires_at"]),
        }

    @staticmethod
    def _consent_revocation_event_hash(
        *, request_id: str, owner_id: str, client_id: str,
        revoked_scopes_json: str, occurred_at: str, reason_code: str,
        previous_hash: str,
    ) -> str:
        payload = {
            "request_id": request_id, "owner_id": owner_id,
            "client_id": client_id, "revoked_scopes_json": revoked_scopes_json,
            "occurred_at": occurred_at, "reason_code": reason_code,
            "previous_hash": previous_hash,
        }
        canonical = json.dumps(
            payload, sort_keys=True, separators=(",", ":"),
            ensure_ascii=True, allow_nan=False,
        ).encode("ascii")
        return hashlib.sha256(canonical).hexdigest()

    def verify_consent_revocation_history(self) -> bool:
        """Verify the local append-only hash chain of consent revocations."""
        with self._connect() as db:
            rows = db.execute(
                """SELECT request_id, owner_id, client_id, revoked_scopes_json,
                occurred_at, reason_code, previous_hash, event_hash
                FROM connect_consent_revocation_events ORDER BY event_id"""
            ).fetchall()
            revocations = db.execute(
                """SELECT request_id, owner_id, revoked_at, reason_code
                FROM connect_consent_revocations"""
            ).fetchall()
        revocation_map = {row["request_id"]: row for row in revocations}
        previous_hash = "0" * 64
        seen_requests: set[str] = set()
        for row in rows:
            if row["request_id"] in seen_requests:
                raise sqlite3.DatabaseError("CONNECT consent revocation history contains a duplicate request.")
            try:
                scopes = json.loads(row["revoked_scopes_json"])
            except (TypeError, json.JSONDecodeError) as exc:
                raise sqlite3.DatabaseError("CONNECT consent revocation history has invalid scope data.") from exc
            if (
                not isinstance(scopes, list)
                or any(not isinstance(scope, str) for scope in scopes)
                or scopes != sorted(set(scopes))
            ):
                raise sqlite3.DatabaseError("CONNECT consent revocation history has invalid scope data.")
            revocation = revocation_map.get(row["request_id"])
            expected = self._consent_revocation_event_hash(
                request_id=row["request_id"], owner_id=row["owner_id"],
                client_id=row["client_id"], revoked_scopes_json=row["revoked_scopes_json"],
                occurred_at=row["occurred_at"], reason_code=row["reason_code"],
                previous_hash=previous_hash,
            )
            if row["previous_hash"] != previous_hash or not hmac.compare_digest(
                row["event_hash"], expected
            ):
                raise sqlite3.DatabaseError("CONNECT consent revocation history integrity failure.")
            previous_hash = row["event_hash"]
            seen_requests.add(row["request_id"])
        if len(revocation_map) != len(rows) or any(
            (revocation_map.get(row["request_id"]) is None)
            or revocation_map[row["request_id"]]["owner_id"] != row["owner_id"]
            or revocation_map[row["request_id"]]["revoked_at"] != row["occurred_at"]
            or revocation_map[row["request_id"]]["reason_code"] != row["reason_code"]
            for row in rows
        ):
            raise sqlite3.DatabaseError("CONNECT consent revocation history does not match revocation records.")
        return True

    def list_consent_revocation_events(
        self, *, owner_id: str, limit: int = 100,
    ) -> list[dict[str, object]]:
        owner = self._identity(owner_id, "owner_id")
        if type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError("CONNECT consent revocation history limit must be between 1 and 500.")
        self.verify_consent_revocation_history()
        with self._connect() as db:
            rows = db.execute(
                """SELECT event_id, request_id, owner_id, client_id, revoked_scopes_json,
                occurred_at, reason_code, previous_hash, event_hash
                FROM connect_consent_revocation_events
                WHERE owner_id=? ORDER BY event_id DESC LIMIT ?""",
                (owner, limit),
            ).fetchall()
        return [
            {
                "event_id": row["event_id"], "request_id": row["request_id"],
                "owner_id": row["owner_id"], "client_id": row["client_id"],
                "revoked_scopes": json.loads(row["revoked_scopes_json"]),
                "occurred_at": row["occurred_at"], "reason_code": row["reason_code"],
                "previous_hash": row["previous_hash"], "event_hash": row["event_hash"],
            }
            for row in rows
        ]

    @staticmethod
    def _canonical_consent_revocation_checkpoint_payload(checkpoint: dict[str, object]) -> bytes:
        return json.dumps(
            checkpoint, sort_keys=True, separators=(",", ":"),
            ensure_ascii=True, allow_nan=False,
        ).encode("ascii")

    def create_consent_revocation_checkpoint(self) -> dict[str, object]:
        """Create a deterministic checkpoint for independent custody of the revocation chain."""
        self.verify_consent_revocation_history()
        with self._connect() as db:
            row = db.execute(
                """SELECT COUNT(*) AS event_count, COALESCE(MAX(event_id), 0) AS head_event_id
                FROM connect_consent_revocation_events"""
            ).fetchone()
            head = db.execute(
                "SELECT event_hash FROM connect_consent_revocation_events ORDER BY event_id DESC LIMIT 1"
            ).fetchone()
        checkpoint = {
            "format": "parmar-connect-consent-revocation-checkpoint-v1",
            "event_count": int(row["event_count"]),
            "head_event_id": int(row["head_event_id"]),
            "head_hash": str(head["event_hash"]) if head else "0" * 64,
        }
        checkpoint["checkpoint_sha256"] = hashlib.sha256(
            self._canonical_consent_revocation_checkpoint_payload(checkpoint)
        ).hexdigest()
        return checkpoint

    @classmethod
    def verify_consent_revocation_checkpoint_shape(cls, checkpoint: dict[str, object]) -> bool:
        required = {"format", "event_count", "head_event_id", "head_hash", "checkpoint_sha256"}
        if not isinstance(checkpoint, dict) or set(checkpoint) != required:
            raise ValueError("CONNECT consent revocation checkpoint shape is invalid.")
        count, head_id = checkpoint["event_count"], checkpoint["head_event_id"]
        head_hash, digest = checkpoint["head_hash"], checkpoint["checkpoint_sha256"]
        if (
            checkpoint["format"] != "parmar-connect-consent-revocation-checkpoint-v1"
            or type(count) is not int or count < 0
            or type(head_id) is not int or head_id < 0
            or not isinstance(head_hash, str) or len(head_hash) != 64
            or any(ch not in "0123456789abcdef" for ch in head_hash)
            or not isinstance(digest, str) or len(digest) != 64
            or any(ch not in "0123456789abcdef" for ch in digest)
            or (count == 0 and (head_id != 0 or head_hash != "0" * 64))
            or (count > 0 and head_id == 0)
        ):
            raise ValueError("CONNECT consent revocation checkpoint fields are invalid.")
        payload = {key: checkpoint[key] for key in required if key != "checkpoint_sha256"}
        expected = hashlib.sha256(
            cls._canonical_consent_revocation_checkpoint_payload(payload)
        ).hexdigest()
        if not hmac.compare_digest(digest, expected):
            raise ValueError("CONNECT consent revocation checkpoint digest mismatch.")
        return True

    def verify_consent_revocation_checkpoint(self, checkpoint: dict[str, object]) -> bool:
        """Verify a checkpoint's event prefix against this local append-only history."""
        self.verify_consent_revocation_checkpoint_shape(checkpoint)
        self.verify_consent_revocation_history()
        count = int(checkpoint["event_count"])
        with self._connect() as db:
            rows = db.execute(
                """SELECT event_id, event_hash FROM connect_consent_revocation_events
                ORDER BY event_id LIMIT ?""", (count,)
            ).fetchall()
        if len(rows) != count:
            raise sqlite3.DatabaseError("CONNECT consent revocation checkpoint prefix is missing.")
        if count == 0:
            return True
        if (
            int(rows[-1]["event_id"]) != checkpoint["head_event_id"]
            or not hmac.compare_digest(str(rows[-1]["event_hash"]), str(checkpoint["head_hash"]))
        ):
            raise sqlite3.DatabaseError("CONNECT consent revocation checkpoint head mismatch.")
        return True

    @staticmethod
    def _canonical_signed_consent_revocation_checkpoint(
        checkpoint: dict[str, object], key_id: str
    ) -> bytes:
        return json.dumps(
            {
                "format": "parmar-connect-signed-consent-revocation-checkpoint-v1",
                "key_id": key_id, "checkpoint": checkpoint,
            },
            sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False,
        ).encode("ascii")

    def sign_consent_revocation_checkpoint(
        self, *, key: bytes, key_id: str
    ) -> dict[str, object]:
        """Sign a checkpoint with caller-held key material; no key is persisted."""
        if not isinstance(key, bytes) or len(key) < 32:
            raise ValueError("CONNECT consent checkpoint signing key must be at least 32 bytes.")
        safe_key_id = self._backup_key_id(key_id)
        checkpoint = self.create_consent_revocation_checkpoint()
        signature = hmac.new(
            key, self._canonical_signed_consent_revocation_checkpoint(checkpoint, safe_key_id),
            hashlib.sha256,
        ).hexdigest()
        return {
            "format": "parmar-connect-signed-consent-revocation-checkpoint-v1",
            "key_id": safe_key_id, "checkpoint": checkpoint, "signature": signature,
        }

    @classmethod
    def verify_signed_consent_revocation_checkpoint(
        cls, envelope: dict[str, object], *, key: bytes, expected_key_id: str
    ) -> dict[str, object]:
        if not isinstance(key, bytes) or len(key) < 32:
            raise ValueError("CONNECT consent checkpoint verification key must be at least 32 bytes.")
        safe_key_id = cls._backup_key_id(expected_key_id)
        if not isinstance(envelope, dict) or set(envelope) != {"format", "key_id", "checkpoint", "signature"}:
            raise ValueError("CONNECT signed consent checkpoint shape is invalid.")
        if envelope["format"] != "parmar-connect-signed-consent-revocation-checkpoint-v1":
            raise ValueError("CONNECT signed consent checkpoint format is unsupported.")
        if not isinstance(envelope["key_id"], str) or not hmac.compare_digest(envelope["key_id"], safe_key_id):
            raise ValueError("CONNECT consent checkpoint key ID mismatch.")
        checkpoint = envelope["checkpoint"]
        cls.verify_consent_revocation_checkpoint_shape(checkpoint)
        signature = envelope["signature"]
        if not isinstance(signature, str) or len(signature) != 64 or any(ch not in "0123456789abcdef" for ch in signature):
            raise ValueError("CONNECT consent checkpoint signature is invalid.")
        expected = hmac.new(
            key, cls._canonical_signed_consent_revocation_checkpoint(checkpoint, safe_key_id),
            hashlib.sha256,
        ).hexdigest()
        if not hmac.compare_digest(signature, expected):
            raise ValueError("CONNECT consent checkpoint signature verification failed.")
        return dict(checkpoint)

    def verify_consent_revocation_checkpoint_progression(
        self, *, trusted_envelope: dict[str, object], trusted_key: bytes,
        trusted_key_id: str, candidate_envelope: dict[str, object],
        candidate_key: bytes, candidate_key_id: str,
    ) -> dict[str, object]:
        """Reject rollback/forks and verify the independently trusted prefix locally."""
        trusted = self.verify_signed_consent_revocation_checkpoint(
            trusted_envelope, key=trusted_key, expected_key_id=trusted_key_id
        )
        candidate = self.verify_signed_consent_revocation_checkpoint(
            candidate_envelope, key=candidate_key, expected_key_id=candidate_key_id
        )
        trusted_count = int(trusted["event_count"])
        candidate_count = int(candidate["event_count"])
        if candidate_count < trusted_count:
            raise sqlite3.DatabaseError("CONNECT consent revocation checkpoint rollback detected.")
        if candidate_count == trusted_count and not hmac.compare_digest(
            str(candidate["head_hash"]), str(trusted["head_hash"])
        ):
            raise sqlite3.DatabaseError("CONNECT consent revocation checkpoint fork detected.")
        self.verify_consent_revocation_checkpoint(trusted)
        self.verify_consent_revocation_checkpoint(candidate)
        return {
            "trusted_event_count": trusted_count,
            "candidate_event_count": candidate_count,
            "advanced": candidate_count > trusted_count,
            "verified": True,
        }

    @staticmethod
    def _canonical_consent_anchor_receipt_payload(receipt: dict[str, object]) -> bytes:
        fields = (
            "receipt_id", "nonce", "anchor_key_id", "anchor_sequence",
            "checkpoint_sha256", "checkpoint_head_hash",
            "checkpoint_event_count", "issued_at",
        )
        if not isinstance(receipt, dict) or set(receipt) != set(fields) | {"signature"}:
            raise ValueError("CONNECT consent anchor receipt shape is invalid.")
        return json.dumps(
            {field: receipt[field] for field in fields},
            sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False,
        ).encode("ascii")

    @classmethod
    def sign_consent_revocation_anchor_receipt(
        cls, receipt: dict[str, object], *, key: bytes, key_id: str
    ) -> dict[str, object]:
        """Create a provider-neutral receipt signature; anchor key custody stays external."""
        if not isinstance(key, bytes) or len(key) < 32:
            raise ValueError("CONNECT consent anchor receipt key must be at least 32 bytes.")
        safe_key_id = cls._backup_key_id(key_id)
        if not isinstance(receipt, dict) or "signature" in receipt:
            raise ValueError("CONNECT consent anchor receipt payload is invalid.")
        payload = dict(receipt)
        if payload.get("anchor_key_id") != safe_key_id:
            raise ValueError("CONNECT consent anchor receipt key ID mismatch.")
        unsigned = {**payload, "signature": ""}
        canonical = cls._canonical_consent_anchor_receipt_payload(unsigned)
        return {
            **payload,
            "signature": hmac.new(key, canonical, hashlib.sha256).hexdigest(),
        }

    def enqueue_consent_revocation_checkpoint(
        self, *, checkpoint_key: bytes, checkpoint_key_id: str
    ) -> dict[str, object]:
        """Persist a verified signed checkpoint for explicit external delivery."""
        envelope = self.sign_consent_revocation_checkpoint(
            key=checkpoint_key, key_id=checkpoint_key_id
        )
        canonical = json.dumps(
            envelope, sort_keys=True, separators=(",", ":"),
            ensure_ascii=True, allow_nan=False,
        )
        digest = hashlib.sha256(canonical.encode("ascii")).hexdigest()
        created_at = datetime.now(timezone.utc).isoformat()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                """INSERT OR IGNORE INTO connect_consent_revocation_checkpoint_outbox
                (checkpoint_sha256, checkpoint_envelope_json, status, created_at)
                VALUES (?, ?, 'pending', ?)""",
                (digest, canonical, created_at),
            )
            row = db.execute(
                """SELECT checkpoint_envelope_json, status, created_at,
                          acknowledged_at, receipt_id
                FROM connect_consent_revocation_checkpoint_outbox
                WHERE checkpoint_sha256=?""", (digest,)
            ).fetchone()
            if row is None or not hmac.compare_digest(
                str(row["checkpoint_envelope_json"]), canonical
            ):
                db.rollback()
                raise sqlite3.DatabaseError(
                    "CONNECT consent checkpoint digest is bound to a different outbox payload."
                )
            db.commit()
        return {
            "checkpoint_sha256": digest,
            "status": row["status"],
            "created_at": row["created_at"],
            "acknowledged_at": row["acknowledged_at"],
            "receipt_id": row["receipt_id"],
        }

    def get_consent_revocation_checkpoint_outbox_item(
        self, checkpoint_sha256: str
    ) -> dict[str, object]:
        """Retrieve one signed, non-secret checkpoint envelope for caller-managed delivery."""
        if (
            not isinstance(checkpoint_sha256, str) or len(checkpoint_sha256) != 64
            or any(ch not in "0123456789abcdef" for ch in checkpoint_sha256)
        ):
            raise ValueError("CONNECT consent checkpoint outbox digest is invalid.")
        with self._connect() as db:
            row = db.execute(
                """SELECT checkpoint_envelope_json, status, created_at,
                          acknowledged_at, receipt_id
                FROM connect_consent_revocation_checkpoint_outbox
                WHERE checkpoint_sha256=?""", (checkpoint_sha256,)
            ).fetchone()
        if row is None:
            raise KeyError("CONNECT consent checkpoint outbox item was not found.")
        canonical = str(row["checkpoint_envelope_json"])
        actual_digest = hashlib.sha256(canonical.encode("ascii")).hexdigest()
        if not hmac.compare_digest(actual_digest, checkpoint_sha256):
            raise sqlite3.DatabaseError("CONNECT consent checkpoint outbox payload digest mismatch.")
        envelope = json.loads(canonical)
        if (
            not isinstance(envelope, dict)
            or set(envelope) != {"format", "key_id", "checkpoint", "signature"}
            or envelope.get("format") != "parmar-connect-signed-consent-revocation-checkpoint-v1"
        ):
            raise sqlite3.DatabaseError("CONNECT consent checkpoint outbox envelope shape is invalid.")
        self._backup_key_id(envelope["key_id"])
        self.verify_consent_revocation_checkpoint_shape(envelope["checkpoint"])
        signature = envelope["signature"]
        if (
            not isinstance(signature, str) or len(signature) != 64
            or any(ch not in "0123456789abcdef" for ch in signature)
        ):
            raise sqlite3.DatabaseError("CONNECT consent checkpoint outbox signature shape is invalid.")
        return {
            "checkpoint_sha256": checkpoint_sha256,
            "checkpoint_envelope": envelope,
            "status": row["status"],
            "created_at": row["created_at"],
            "acknowledged_at": row["acknowledged_at"],
            "receipt_id": row["receipt_id"],
        }

    def list_consent_revocation_checkpoint_outbox(
        self, *, status: str = "pending", limit: int = 100
    ) -> list[dict[str, object]]:
        if status not in {"pending", "acknowledged"}:
            raise ValueError("CONNECT consent checkpoint outbox status is invalid.")
        if type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError("CONNECT consent checkpoint outbox limit must be between 1 and 500.")
        with self._connect() as db:
            rows = db.execute(
                """SELECT checkpoint_sha256, status, created_at, acknowledged_at, receipt_id
                FROM connect_consent_revocation_checkpoint_outbox
                WHERE status=? ORDER BY created_at, checkpoint_sha256 LIMIT ?""",
                (status, limit),
            ).fetchall()
        return [dict(row) for row in rows]

    def record_consent_revocation_anchor_receipt(
        self, receipt: dict[str, object], *, receipt_key: bytes,
        expected_anchor_key_id: str, checkpoint_key: bytes,
        expected_checkpoint_key_id: str,
    ) -> dict[str, object]:
        """Verify a caller-supplied external receipt and atomically acknowledge its outbox item."""
        anchor_key_id = self._backup_key_id(expected_anchor_key_id)
        if not isinstance(receipt_key, bytes) or len(receipt_key) < 32:
            raise ValueError("CONNECT consent anchor receipt key must be at least 32 bytes.")
        payload_bytes = self._canonical_consent_anchor_receipt_payload(receipt)
        if receipt.get("anchor_key_id") != anchor_key_id:
            raise ValueError("CONNECT consent anchor receipt key ID mismatch.")
        signature = receipt.get("signature")
        expected_signature = hmac.new(receipt_key, payload_bytes, hashlib.sha256).hexdigest()
        if (
            not isinstance(signature, str) or len(signature) != 64
            or any(ch not in "0123456789abcdef" for ch in signature)
            or not hmac.compare_digest(signature, expected_signature)
        ):
            raise ValueError("CONNECT consent anchor receipt signature verification failed.")

        receipt_id, nonce = receipt.get("receipt_id"), receipt.get("nonce")
        sequence, issued_at = receipt.get("anchor_sequence"), receipt.get("issued_at")
        checkpoint_digest = receipt.get("checkpoint_sha256")
        head_hash, event_count = receipt.get("checkpoint_head_hash"), receipt.get("checkpoint_event_count")
        if (
            not isinstance(receipt_id, str) or not receipt_id or len(receipt_id) > 128
            or any(ord(ch) < 0x21 or ord(ch) > 0x7e for ch in receipt_id)
            or not isinstance(nonce, str) or not nonce or len(nonce) > 256
            or any(ord(ch) < 0x21 or ord(ch) > 0x7e for ch in nonce)
            or type(sequence) is not int or sequence < 1
            or not isinstance(issued_at, str) or not issued_at or len(issued_at) > 64
            or not isinstance(checkpoint_digest, str) or len(checkpoint_digest) != 64
            or any(ch not in "0123456789abcdef" for ch in checkpoint_digest)
            or not isinstance(head_hash, str) or len(head_hash) != 64
            or any(ch not in "0123456789abcdef" for ch in head_hash)
            or type(event_count) is not int or event_count < 0
        ):
            raise ValueError("CONNECT consent anchor receipt fields are invalid.")

        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            outbox = db.execute(
                """SELECT checkpoint_envelope_json, status, receipt_id
                FROM connect_consent_revocation_checkpoint_outbox
                WHERE checkpoint_sha256=?""", (checkpoint_digest,)
            ).fetchone()
            if outbox is None:
                db.rollback()
                raise KeyError("CONNECT consent checkpoint is not present in the delivery outbox.")
            envelope = json.loads(outbox["checkpoint_envelope_json"])
            checkpoint = self.verify_signed_consent_revocation_checkpoint(
                envelope, key=checkpoint_key,
                expected_key_id=expected_checkpoint_key_id,
            )
            envelope_digest = hashlib.sha256(
                outbox["checkpoint_envelope_json"].encode("ascii")
            ).hexdigest()
            if (
                not hmac.compare_digest(envelope_digest, checkpoint_digest)
                or checkpoint["head_hash"] != head_hash
                or checkpoint["event_count"] != event_count
            ):
                db.rollback()
                raise ValueError("CONNECT consent anchor receipt checkpoint binding mismatch.")
            if outbox["status"] == "acknowledged":
                stored = db.execute(
                    "SELECT receipt_json FROM connect_consent_revocation_anchor_receipts WHERE receipt_id=?",
                    (receipt_id,),
                ).fetchone() if outbox["receipt_id"] == receipt_id else None
                supplied_json = json.dumps(
                    receipt, sort_keys=True, separators=(",", ":"),
                    ensure_ascii=True, allow_nan=False,
                )
                if stored is not None and hmac.compare_digest(
                    str(stored["receipt_json"]), supplied_json
                ):
                    db.commit()
                    return {
                        "receipt_id": receipt_id, "checkpoint_sha256": checkpoint_digest,
                        "anchor_key_id": anchor_key_id, "anchor_sequence": sequence,
                        "verified": True, "idempotent": True,
                    }
                db.rollback()
                raise ValueError("CONNECT consent checkpoint already has a different accepted receipt.")

            latest = db.execute(
                """SELECT anchor_sequence FROM connect_consent_revocation_anchor_receipts
                WHERE anchor_key_id=? ORDER BY anchor_sequence DESC LIMIT 1""",
                (anchor_key_id,),
            ).fetchone()
            if latest is not None and sequence <= int(latest["anchor_sequence"]):
                db.rollback()
                raise ValueError("CONNECT consent anchor receipt replay or sequence rollback detected.")
            head = db.execute(
                "SELECT event_hash FROM connect_consent_revocation_anchor_receipts ORDER BY rowid DESC LIMIT 1"
            ).fetchone()
            previous_hash = str(head["event_hash"]) if head else "0" * 64
            receipt_json = json.dumps(
                receipt, sort_keys=True, separators=(",", ":"),
                ensure_ascii=True, allow_nan=False,
            )
            receipt_sha256 = hashlib.sha256(receipt_json.encode("ascii")).hexdigest()
            event_fields = {
                "receipt_id": receipt_id, "nonce": nonce,
                "anchor_key_id": anchor_key_id, "anchor_sequence": sequence,
                "checkpoint_sha256": checkpoint_digest,
                "checkpoint_head_hash": head_hash,
                "checkpoint_event_count": event_count,
                "issued_at": issued_at, "receipt_sha256": receipt_sha256,
                "previous_hash": previous_hash,
            }
            event_hash = hashlib.sha256(json.dumps(
                event_fields, sort_keys=True, separators=(",", ":"),
                ensure_ascii=True, allow_nan=False,
            ).encode("ascii")).hexdigest()
            db.execute(
                """INSERT INTO connect_consent_revocation_anchor_receipts
                (receipt_id, nonce, anchor_key_id, anchor_sequence, checkpoint_sha256,
                 checkpoint_head_hash, checkpoint_event_count, issued_at, receipt_json,
                 receipt_sha256, previous_hash, event_hash)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (receipt_id, nonce, anchor_key_id, sequence, checkpoint_digest,
                 head_hash, event_count, issued_at, receipt_json, receipt_sha256,
                 previous_hash, event_hash),
            )
            db.execute(
                """UPDATE connect_consent_revocation_checkpoint_outbox
                SET status='acknowledged', acknowledged_at=?, receipt_id=?
                WHERE checkpoint_sha256=? AND status='pending'""",
                (datetime.now(timezone.utc).isoformat(), receipt_id, checkpoint_digest),
            )
            db.commit()
        return {
            **event_fields, "event_hash": event_hash,
            "verified": True, "idempotent": False,
        }

    def verify_consent_revocation_anchor_receipt_history(self) -> dict[str, object]:
        """Verify receipt event links and their exact acknowledged outbox bindings."""
        with self._connect() as db:
            rows = db.execute(
                """SELECT receipt_id, nonce, anchor_key_id, anchor_sequence,
                          checkpoint_sha256, checkpoint_head_hash, checkpoint_event_count,
                          issued_at, receipt_json, receipt_sha256, previous_hash, event_hash
                FROM connect_consent_revocation_anchor_receipts ORDER BY rowid"""
            ).fetchall()
            outbox_rows = db.execute(
                """SELECT checkpoint_sha256, status, receipt_id
                FROM connect_consent_revocation_checkpoint_outbox"""
            ).fetchall()
        outbox = {row["checkpoint_sha256"]: row for row in outbox_rows}
        acknowledged_count = sum(1 for row in outbox_rows if row["status"] == "acknowledged")
        if acknowledged_count != len(rows):
            raise sqlite3.DatabaseError(
                "CONNECT consent anchor receipt history does not match acknowledged outbox records."
            )
        previous_hash = "0" * 64
        seen_ids, seen_nonces, last_sequences = set(), set(), {}
        for row in rows:
            item = dict(row)
            key_id, sequence = item["anchor_key_id"], int(item["anchor_sequence"])
            target = outbox.get(item["checkpoint_sha256"])
            if (
                item["receipt_id"] in seen_ids or item["nonce"] in seen_nonces
                or sequence <= last_sequences.get(key_id, 0)
                or item["previous_hash"] != previous_hash
                or target is None or target["status"] != "acknowledged"
                or target["receipt_id"] != item["receipt_id"]
            ):
                raise sqlite3.DatabaseError(
                    "CONNECT consent anchor receipt history integrity failure."
                )
            receipt = json.loads(item["receipt_json"])
            receipt_digest = hashlib.sha256(json.dumps(
                receipt, sort_keys=True, separators=(",", ":"),
                ensure_ascii=True, allow_nan=False,
            ).encode("ascii")).hexdigest()
            if not hmac.compare_digest(receipt_digest, str(item["receipt_sha256"])):
                raise sqlite3.DatabaseError(
                    "CONNECT consent anchor receipt evidence digest mismatch."
                )
            if (
                receipt.get("receipt_id") != item["receipt_id"]
                or receipt.get("nonce") != item["nonce"]
                or receipt.get("anchor_key_id") != key_id
                or receipt.get("anchor_sequence") != sequence
                or receipt.get("checkpoint_sha256") != item["checkpoint_sha256"]
                or receipt.get("checkpoint_head_hash") != item["checkpoint_head_hash"]
                or receipt.get("checkpoint_event_count") != item["checkpoint_event_count"]
                or receipt.get("issued_at") != item["issued_at"]
            ):
                raise sqlite3.DatabaseError(
                    "CONNECT consent anchor receipt evidence binding failure."
                )
            fields = {
                "receipt_id": item["receipt_id"], "nonce": item["nonce"],
                "anchor_key_id": key_id, "anchor_sequence": sequence,
                "checkpoint_sha256": item["checkpoint_sha256"],
                "checkpoint_head_hash": item["checkpoint_head_hash"],
                "checkpoint_event_count": item["checkpoint_event_count"],
                "issued_at": item["issued_at"], "receipt_sha256": item["receipt_sha256"],
                "previous_hash": item["previous_hash"],
            }
            expected = hashlib.sha256(json.dumps(
                fields, sort_keys=True, separators=(",", ":"),
                ensure_ascii=True, allow_nan=False,
            ).encode("ascii")).hexdigest()
            if not hmac.compare_digest(str(item["event_hash"]), expected):
                raise sqlite3.DatabaseError(
                    "CONNECT consent anchor receipt history integrity failure."
                )
            seen_ids.add(item["receipt_id"])
            seen_nonces.add(item["nonce"])
            last_sequences[key_id] = sequence
            previous_hash = item["event_hash"]
        return {"verified": True, "receipt_count": len(rows), "head_hash": previous_hash}

    def list_consent_revocation_anchor_receipts(
        self, *, limit: int = 100
    ) -> list[dict[str, object]]:
        if type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError("CONNECT consent anchor receipt limit must be between 1 and 500.")
        self.verify_consent_revocation_anchor_receipt_history()
        with self._connect() as db:
            rows = db.execute(
                """SELECT receipt_id, nonce, anchor_key_id, anchor_sequence,
                          checkpoint_sha256, checkpoint_head_hash, checkpoint_event_count,
                          issued_at, previous_hash, event_hash
                FROM connect_consent_revocation_anchor_receipts
                ORDER BY rowid DESC LIMIT ?""", (limit,)
            ).fetchall()
        return [dict(row) for row in rows]


    @staticmethod
    def _canonical_consent_anchor_receipt_export_payload(payload: dict[str, object]) -> bytes:
        return json.dumps(
            payload, sort_keys=True, separators=(",", ":"),
            ensure_ascii=True, allow_nan=False,
        ).encode("ascii")

    def export_consent_revocation_anchor_receipts(
        self, *, receipt_keys: dict[str, bytes], checkpoint_keys: dict[str, bytes],
        package_key: bytes, package_key_id: str,
    ) -> dict[str, object]:
        """Create a portable, signed export of receipt/checkpoint evidence and its full event chain."""
        if not isinstance(package_key, bytes) or len(package_key) < 32:
            raise ValueError("CONNECT receipt export package key must be at least 32 bytes.")
        safe_package_key_id = self._backup_key_id(package_key_id)
        self.verify_consent_revocation_anchor_receipt_history()
        with self._connect() as db:
            rows = db.execute(
                """SELECT r.receipt_id, r.nonce, r.anchor_key_id, r.anchor_sequence,
                          r.checkpoint_sha256, r.checkpoint_head_hash, r.checkpoint_event_count,
                          r.issued_at, r.receipt_json, r.receipt_sha256, r.previous_hash, r.event_hash,
                          o.checkpoint_envelope_json, o.status, o.receipt_id AS outbox_receipt_id
                   FROM connect_consent_revocation_anchor_receipts r
                   JOIN connect_consent_revocation_checkpoint_outbox o
                     ON o.checkpoint_sha256=r.checkpoint_sha256
                   ORDER BY r.rowid"""
            ).fetchall()
        records = []
        for row in rows:
            if row["status"] != "acknowledged" or row["outbox_receipt_id"] != row["receipt_id"]:
                raise sqlite3.DatabaseError("CONNECT receipt export found an unacknowledged outbox binding.")
            receipt = json.loads(row["receipt_json"])
            checkpoint_envelope = json.loads(row["checkpoint_envelope_json"])
            receipt_key = receipt_keys.get(str(row["anchor_key_id"]))
            checkpoint_key_id = checkpoint_envelope.get("key_id") if isinstance(checkpoint_envelope, dict) else None
            checkpoint_key = checkpoint_keys.get(checkpoint_key_id) if isinstance(checkpoint_key_id, str) else None
            if not isinstance(receipt_key, bytes) or len(receipt_key) < 32:
                raise ValueError("CONNECT receipt export requires the caller-held anchor verification key.")
            if not isinstance(checkpoint_key, bytes) or len(checkpoint_key) < 32:
                raise ValueError("CONNECT receipt export requires the caller-held checkpoint verification key.")
            receipt_signature = receipt.get("signature")
            expected_receipt_signature = hmac.new(
                receipt_key, self._canonical_consent_anchor_receipt_payload(receipt),
                hashlib.sha256,
            ).hexdigest()
            if not isinstance(receipt_signature, str) or not hmac.compare_digest(
                receipt_signature, expected_receipt_signature
            ):
                raise ValueError("CONNECT retained anchor receipt signature verification failed.")
            checkpoint = self.verify_signed_consent_revocation_checkpoint(
                checkpoint_envelope, key=checkpoint_key,
                expected_key_id=checkpoint_key_id,
            )
            if (
                receipt.get("checkpoint_sha256") != row["checkpoint_sha256"]
                or receipt.get("checkpoint_head_hash") != checkpoint["head_hash"]
                or receipt.get("checkpoint_event_count") != checkpoint["event_count"]
            ):
                raise ValueError("CONNECT retained receipt checkpoint binding mismatch.")
            records.append({
                "receipt": receipt,
                "checkpoint_envelope": checkpoint_envelope,
                "event": {
                    "receipt_id": row["receipt_id"], "nonce": row["nonce"],
                    "anchor_key_id": row["anchor_key_id"], "anchor_sequence": row["anchor_sequence"],
                    "checkpoint_sha256": row["checkpoint_sha256"],
                    "checkpoint_head_hash": row["checkpoint_head_hash"],
                    "checkpoint_event_count": row["checkpoint_event_count"],
                    "issued_at": row["issued_at"], "receipt_sha256": row["receipt_sha256"],
                    "previous_hash": row["previous_hash"], "event_hash": row["event_hash"],
                },
            })
        payload = {
            "format": "parmar-connect-consent-anchor-receipt-export-v1",
            "receipt_count": len(records),
            "head_hash": records[-1]["event"]["event_hash"] if records else "0" * 64,
            "receipts": records,
        }
        canonical = self._canonical_consent_anchor_receipt_export_payload(payload)
        if len(canonical) > 8 * 1024 * 1024:
            raise ValueError("CONNECT consent receipt export exceeds the 8 MiB portable limit.")
        digest = hashlib.sha256(canonical).hexdigest()
        signature = hmac.new(package_key, canonical, hashlib.sha256).hexdigest()
        return {
            **payload, "package_key_id": safe_package_key_id,
            "package_sha256": digest, "package_signature": signature,
        }

    @classmethod
    def verify_consent_revocation_anchor_receipt_export(
        cls, package: dict[str, object], *, receipt_keys: dict[str, bytes],
        checkpoint_keys: dict[str, bytes], package_key: bytes,
        expected_package_key_id: str,
    ) -> dict[str, object]:
        """Verify a portable receipt export offline using explicit caller-held key maps."""
        required = {
            "format", "receipt_count", "head_hash", "receipts",
            "package_key_id", "package_sha256", "package_signature",
        }
        if not isinstance(package, dict) or set(package) != required:
            raise ValueError("CONNECT consent receipt export envelope shape is invalid.")
        if package["format"] != "parmar-connect-consent-anchor-receipt-export-v1":
            raise ValueError("CONNECT consent receipt export format is unsupported.")
        if not isinstance(package_key, bytes) or len(package_key) < 32:
            raise ValueError("CONNECT receipt export package key must be at least 32 bytes.")
        safe_package_key_id = cls._backup_key_id(expected_package_key_id)
        if package["package_key_id"] != safe_package_key_id:
            raise ValueError("CONNECT receipt export package key ID mismatch.")
        if not isinstance(receipt_keys, dict) or not isinstance(checkpoint_keys, dict):
            raise ValueError("CONNECT receipt/checkpoint trust mappings are invalid.")
        payload = {key: package[key] for key in ("format", "receipt_count", "head_hash", "receipts")}
        canonical = cls._canonical_consent_anchor_receipt_export_payload(payload)
        if len(canonical) > 8 * 1024 * 1024:
            raise ValueError("CONNECT consent receipt export exceeds the 8 MiB portable limit.")
        digest = hashlib.sha256(canonical).hexdigest()
        if not isinstance(package["package_sha256"], str) or not hmac.compare_digest(
            digest, package["package_sha256"]
        ):
            raise ValueError("CONNECT consent receipt export digest mismatch.")
        expected_signature = hmac.new(package_key, canonical, hashlib.sha256).hexdigest()
        if not isinstance(package["package_signature"], str) or not hmac.compare_digest(
            expected_signature, package["package_signature"]
        ):
            raise ValueError("CONNECT consent receipt export package signature verification failed.")
        records = payload["receipts"]
        if not isinstance(records, list) or len(records) > 1000 or type(payload["receipt_count"]) is not int or payload["receipt_count"] != len(records):
            raise ValueError("CONNECT consent receipt export count or bounds are invalid.")
        previous_hash = "0" * 64
        seen_ids, seen_nonces, seen_checkpoints, last_sequences = set(), set(), set(), {}
        for record in records:
            if not isinstance(record, dict) or set(record) != {"receipt", "checkpoint_envelope", "event"}:
                raise ValueError("CONNECT consent receipt export record shape is invalid.")
            receipt, checkpoint_envelope, event = record["receipt"], record["checkpoint_envelope"], record["event"]
            event_fields = {
                "receipt_id", "nonce", "anchor_key_id", "anchor_sequence",
                "checkpoint_sha256", "checkpoint_head_hash", "checkpoint_event_count",
                "issued_at", "receipt_sha256", "previous_hash", "event_hash",
            }
            if not isinstance(event, dict) or set(event) != event_fields:
                raise ValueError("CONNECT consent receipt export event shape is invalid.")
            if not isinstance(receipt, dict) or not isinstance(checkpoint_envelope, dict):
                raise ValueError("CONNECT consent receipt/checkpoint evidence is invalid.")
            anchor_id = cls._backup_key_id(event["anchor_key_id"])
            receipt_key = receipt_keys.get(anchor_id)
            checkpoint_key_id = checkpoint_envelope.get("key_id")
            checkpoint_key_id = cls._backup_key_id(checkpoint_key_id)
            checkpoint_key = checkpoint_keys.get(checkpoint_key_id)
            if not isinstance(receipt_key, bytes) or len(receipt_key) < 32 or not isinstance(checkpoint_key, bytes) or len(checkpoint_key) < 32:
                raise ValueError("CONNECT receipt or checkpoint verification key is missing.")
            receipt_payload = cls._canonical_consent_anchor_receipt_payload(receipt)
            receipt_signature = receipt.get("signature")
            expected_receipt_signature = hmac.new(receipt_key, receipt_payload, hashlib.sha256).hexdigest()
            if receipt.get("anchor_key_id") != anchor_id or not isinstance(receipt_signature, str) or not hmac.compare_digest(receipt_signature, expected_receipt_signature):
                raise ValueError("CONNECT external anchor receipt signature verification failed.")
            checkpoint = cls.verify_signed_consent_revocation_checkpoint(
                checkpoint_envelope, key=checkpoint_key, expected_key_id=checkpoint_key_id
            )
            checkpoint_digest = hashlib.sha256(json.dumps(
                checkpoint_envelope, sort_keys=True, separators=(",", ":"),
                ensure_ascii=True, allow_nan=False,
            ).encode("ascii")).hexdigest()
            if (
                receipt.get("checkpoint_sha256") != checkpoint_digest
                or receipt.get("checkpoint_head_hash") != checkpoint["head_hash"]
                or receipt.get("checkpoint_event_count") != checkpoint["event_count"]
            ):
                raise ValueError("CONNECT receipt is not bound to its signed checkpoint.")
            receipt_json = json.dumps(receipt, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
            receipt_digest = hashlib.sha256(receipt_json.encode("ascii")).hexdigest()
            expected_event_fields = {
                "receipt_id": receipt.get("receipt_id"), "nonce": receipt.get("nonce"),
                "anchor_key_id": anchor_id, "anchor_sequence": receipt.get("anchor_sequence"),
                "checkpoint_sha256": checkpoint_digest,
                "checkpoint_head_hash": checkpoint["head_hash"],
                "checkpoint_event_count": checkpoint["event_count"],
                "issued_at": receipt.get("issued_at"), "receipt_sha256": receipt_digest,
                "previous_hash": previous_hash,
            }
            if any(event.get(key) != value for key, value in expected_event_fields.items()):
                raise ValueError("CONNECT receipt export event metadata mismatch.")
            receipt_id, nonce, sequence = event["receipt_id"], event["nonce"], event["anchor_sequence"]
            if (
                not isinstance(receipt_id, str) or not receipt_id or receipt_id in seen_ids
                or not isinstance(nonce, str) or not nonce or nonce in seen_nonces
                or type(sequence) is not int or sequence < 1
                or sequence <= last_sequences.get(anchor_id, 0)
                or checkpoint_digest in seen_checkpoints
                or event["previous_hash"] != previous_hash
            ):
                raise ValueError("CONNECT receipt export contains duplicate, replayed, or unordered evidence.")
            event_hash = hashlib.sha256(json.dumps(
                expected_event_fields, sort_keys=True, separators=(",", ":"),
                ensure_ascii=True, allow_nan=False,
            ).encode("ascii")).hexdigest()
            if not isinstance(event["event_hash"], str) or not hmac.compare_digest(event["event_hash"], event_hash):
                raise ValueError("CONNECT receipt export event hash-chain verification failed.")
            seen_ids.add(receipt_id); seen_nonces.add(nonce); seen_checkpoints.add(checkpoint_digest)
            last_sequences[anchor_id] = sequence
            previous_hash = event_hash
        expected_head = records[-1]["event"]["event_hash"] if records else "0" * 64
        if not isinstance(payload["head_hash"], str) or not hmac.compare_digest(payload["head_hash"], expected_head):
            raise ValueError("CONNECT receipt export head hash mismatch.")
        return {
            "verified": True, "receipt_count": len(records),
            "head_hash": expected_head, "package_sha256": digest,
        }

    @classmethod
    def verify_consent_revocation_anchor_receipt_export_with_key_history_and_revocations(
        cls, package: dict[str, object], *, anchor_id: str, initial_key_id: str,
        initial_key: bytes, rotations: list[dict[str, object]],
        revocations: list[dict[str, object]],
        recovery_authority_keys: dict[str, bytes],
        checkpoint_keys: dict[str, bytes], package_key: bytes,
        expected_package_key_id: str,
    ) -> dict[str, object]:
        """Verify consent receipt evidence against explicit rotation and revocation trust history."""
        safe_anchor = cls._backup_key_id(anchor_id)
        active_id = cls._backup_key_id(initial_key_id)
        if not isinstance(initial_key, bytes) or len(initial_key) < 32:
            raise ValueError("CONNECT initial trusted anchor key must be at least 32 bytes.")
        if not isinstance(rotations, list) or not isinstance(revocations, list):
            raise ValueError("CONNECT anchor trust history must use rotation and revocation lists.")
        if not isinstance(recovery_authority_keys, dict):
            raise ValueError("CONNECT recovery-authority trust mapping is invalid.")
        active_key = initial_key
        trusted_keys = {active_id: initial_key}
        seen_ids = {active_id}
        verified_rotations = []
        last_cutover = 0
        for item in rotations:
            if not isinstance(item, dict) or set(item) != {"rotation", "old_key", "new_key"}:
                raise ValueError("CONNECT consent anchor rotation entry shape is invalid.")
            cert = item["rotation"]
            if not isinstance(cert, dict):
                raise ValueError("CONNECT consent anchor rotation certificate is invalid.")
            old_id = cls._backup_key_id(cert.get("old_key_id"))
            new_id = cls._backup_key_id(cert.get("new_key_id"))
            sequence = cert.get("effective_sequence")
            if (
                cert.get("anchor_id") != safe_anchor or old_id != active_id
                or new_id in seen_ids or isinstance(sequence, bool)
                or not isinstance(sequence, int) or sequence <= last_cutover
            ):
                raise ValueError("CONNECT consent anchor rotation identity, replay, or cutover is invalid.")
            old_key, new_key = item["old_key"], item["new_key"]
            if not isinstance(old_key, bytes) or not hmac.compare_digest(old_key, active_key):
                raise ValueError("CONNECT consent anchor rotation does not continue the trusted key.")
            cls.verify_recovery_delivery_anchor_key_rotation(
                cert, old_key=old_key, new_key=new_key,
                expected_anchor_id=safe_anchor, expected_old_key_id=active_id,
                expected_new_key_id=new_id,
            )
            trusted_keys[new_id] = new_key
            seen_ids.add(new_id)
            verified_rotations.append({
                "old_key_id": active_id, "new_key_id": new_id,
                "effective_sequence": sequence,
            })
            active_id, active_key, last_cutover = new_id, new_key, sequence

        verified_revocations = []
        revoked_ids = set()
        last_revocation_cutover = 0
        for item in revocations:
            if not isinstance(item, dict) or set(item) != {"certificate", "authority_key"}:
                raise ValueError("CONNECT consent anchor revocation entry shape is invalid.")
            cert = item["certificate"]
            if not isinstance(cert, dict):
                raise ValueError("CONNECT consent anchor revocation certificate is invalid.")
            authority_id = cls._backup_key_id(cert.get("authority_key_id"))
            trusted_authority = recovery_authority_keys.get(authority_id)
            authority_key = item["authority_key"]
            if (
                not isinstance(trusted_authority, bytes)
                or not isinstance(authority_key, bytes)
                or not hmac.compare_digest(trusted_authority, authority_key)
            ):
                raise ValueError("CONNECT recovery authority is not independently trusted.")
            revoked_id = cls._backup_key_id(cert.get("revoked_key_id"))
            sequence = cert.get("effective_sequence")
            if (
                revoked_id in revoked_ids or revoked_id not in trusted_keys
                or isinstance(sequence, bool) or not isinstance(sequence, int)
                or sequence <= last_revocation_cutover
            ):
                raise ValueError("CONNECT consent anchor revocation identity, replay, or cutover is invalid.")
            verified = cls.verify_recovery_delivery_anchor_key_revocation(
                cert, recovery_authority_key=authority_key,
                expected_anchor_id=safe_anchor, expected_revoked_key_id=revoked_id,
                expected_authority_key_id=authority_id,
            )
            revoked_ids.add(revoked_id)
            last_revocation_cutover = sequence
            verified_revocations.append(verified)

        base = cls.verify_consent_revocation_anchor_receipt_export(
            package, receipt_keys=trusted_keys, checkpoint_keys=checkpoint_keys,
            package_key=package_key, expected_package_key_id=expected_package_key_id,
        )
        for entry in package["receipts"]:
            receipt = entry["receipt"]
            sequence = receipt["anchor_sequence"]
            expected_id = cls._backup_key_id(initial_key_id)
            for rotation in verified_rotations:
                if sequence >= rotation["effective_sequence"]:
                    expected_id = rotation["new_key_id"]
                else:
                    break
            if receipt["anchor_key_id"] != expected_id:
                raise ValueError("CONNECT consent receipt key ID violates the verified rotation cutover.")
            for revocation in verified_revocations:
                if (
                    receipt["anchor_key_id"] == revocation["revoked_key_id"]
                    and sequence >= revocation["effective_sequence"]
                ):
                    raise ValueError("CONNECT consent receipt uses a revoked key at or after its cutover.")
        return {
            **base, "anchor_id": safe_anchor,
            "verified_key_ids": list(trusted_keys),
            "verified_rotation_count": len(verified_rotations),
            "verified_revocation_count": len(verified_revocations),
            "revoked_key_ids": [item["revoked_key_id"] for item in verified_revocations],
        }

    @classmethod
    def verify_consent_revocation_anchor_receipt_export_with_recovery_history(
        cls, package: dict[str, object], *, anchor_id: str, initial_key_id: str,
        initial_key: bytes, rotations: list[dict[str, object]],
        revocations: list[dict[str, object]], recoveries: list[dict[str, object]],
        recovery_authority_keys: dict[str, bytes],
        checkpoint_keys: dict[str, bytes], package_key: bytes,
        expected_package_key_id: str,
        recovery_authority_histories: dict[str, object] | None = None,
        authority_recovery_keys: dict[str, bytes] | None = None,
        authority_recovery_delegations: list[dict[str, object]] | None = None,
        authority_recovery_delegation_revocations: list[dict[str, object]] | None = None,
    ) -> dict[str, object]:
        """Verify consent receipt evidence under anchor and authority key histories."""
        safe_anchor = cls._backup_key_id(anchor_id)
        active_id = cls._backup_key_id(initial_key_id)
        if not isinstance(initial_key, bytes) or len(initial_key) < 32:
            raise ValueError("CONNECT initial trusted anchor key must be at least 32 bytes.")
        if not all(isinstance(value, list) for value in (rotations, revocations, recoveries)):
            raise ValueError("CONNECT recovery key-history inputs must be lists.")
        if not isinstance(recovery_authority_keys, dict):
            raise ValueError("CONNECT recovery-authority trust mapping is invalid.")
        authority_timelines = cls._verified_consent_recovery_authority_histories(
            recovery_authority_keys, recovery_authority_histories or {},
            authority_recovery_keys or {}, authority_recovery_delegations or [],
            authority_recovery_delegation_revocations or [],
        )

        trusted_keys = {active_id: initial_key}
        seen_ids = {active_id}
        verified_revocations = {}
        events = []
        recovered_ids = set()
        verified_recoveries = []

        for item in revocations:
            if not isinstance(item, dict) or set(item) != {"certificate", "authority_key"}:
                raise ValueError("CONNECT recovery revocation entry shape is invalid.")
            cert = item["certificate"]
            if not isinstance(cert, dict):
                raise ValueError("CONNECT recovery revocation certificate is invalid.")
            authority_id = cls._backup_key_id(cert.get("authority_key_id"))
            authority_key = item["authority_key"]
            sequence = cert.get("effective_sequence")
            if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < 1:
                raise ValueError("CONNECT recovery revocation sequence is invalid.")
            trusted_authority = cls._consent_recovery_authority_key_at_sequence(
                authority_timelines, authority_id, sequence,
            )
            if not isinstance(authority_key, bytes) or not hmac.compare_digest(trusted_authority, authority_key):
                raise ValueError("CONNECT recovery authority key does not match the verified cutover history; it is not independently trusted.")
            revoked_id = cls._backup_key_id(cert.get("revoked_key_id"))
            if revoked_id in verified_revocations:
                raise ValueError("CONNECT duplicate or replayed recovery revocation detected.")
            verified = cls.verify_recovery_delivery_anchor_key_revocation(
                cert, recovery_authority_key=authority_key,
                expected_anchor_id=safe_anchor, expected_revoked_key_id=revoked_id,
                expected_authority_key_id=authority_id,
            )
            verified_revocations[revoked_id] = {
                "verified": verified, "authority_key": authority_key,
            }

        for item in recoveries:
            if not isinstance(item, dict) or set(item) != {
                "certificate", "authority_key", "replacement_key"
            }:
                raise ValueError("CONNECT recovery certificate entry shape is invalid.")
            cert = item["certificate"]
            if not isinstance(cert, dict):
                raise ValueError("CONNECT recovery certificate is invalid.")
            authority_id = cls._backup_key_id(cert.get("authority_key_id"))
            authority_key = item["authority_key"]
            sequence = cert.get("effective_sequence")
            if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < 1:
                raise ValueError("CONNECT recovery authorization sequence is invalid.")
            trusted_authority = cls._consent_recovery_authority_key_at_sequence(
                authority_timelines, authority_id, sequence,
            )
            if not isinstance(authority_key, bytes) or not hmac.compare_digest(trusted_authority, authority_key):
                raise ValueError("CONNECT recovery authority key does not match the verified cutover history.")
            revoked_id = cls._backup_key_id(cert.get("revoked_key_id"))
            replacement_id = cls._backup_key_id(cert.get("replacement_key_id"))
            revocation = verified_revocations.get(revoked_id)
            if revocation is None or revoked_id in recovered_ids:
                raise ValueError("CONNECT recovery requires one unique matching revocation certificate.")
            rev = revocation["verified"]
            if (
                rev["effective_sequence"] != cert.get("effective_sequence")
                or rev["authority_key_id"] != authority_id
                or rev["reason_code"] != cls._backup_key_id(cert.get("reason_code"))
                or not hmac.compare_digest(revocation["authority_key"], authority_key)
            ):
                raise ValueError("CONNECT recovery and revocation certificates conflict.")
            replacement_key = item["replacement_key"]
            verified = cls.verify_recovery_delivery_anchor_key_recovery(
                cert, recovery_authority_key=authority_key,
                replacement_key=replacement_key, expected_anchor_id=safe_anchor,
                expected_revoked_key_id=revoked_id,
                expected_replacement_key_id=replacement_id,
                expected_authority_key_id=authority_id,
            )
            recovered_ids.add(revoked_id)
            events.append((verified["effective_sequence"], "recovery", {
                "verified": verified, "replacement_key": replacement_key,
            }))

        if recovered_ids != set(verified_revocations):
            raise ValueError("CONNECT every recovery revocation must have exactly one replacement authorization.")

        for item in rotations:
            if not isinstance(item, dict) or set(item) != {"rotation", "old_key", "new_key"}:
                raise ValueError("CONNECT anchor rotation entry shape is invalid.")
            cert = item["rotation"]
            if not isinstance(cert, dict):
                raise ValueError("CONNECT anchor rotation certificate is invalid.")
            sequence = cert.get("effective_sequence")
            if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < 1:
                raise ValueError("CONNECT anchor rotation cutover is invalid.")
            events.append((sequence, "rotation", item))

        events.sort(key=lambda event: event[0])
        active_key = initial_key
        last_sequence = 0
        for sequence, kind, item in events:
            if sequence <= last_sequence:
                raise ValueError("CONNECT rotation/recovery cutovers must increase strictly.")
            if kind == "rotation":
                cert = item["rotation"]
                old_id = cls._backup_key_id(cert.get("old_key_id"))
                new_id = cls._backup_key_id(cert.get("new_key_id"))
                old_key, new_key = item["old_key"], item["new_key"]
                if cert.get("anchor_id") != safe_anchor or old_id != active_id:
                    raise ValueError("CONNECT rotation does not continue the active anchor identity.")
                if new_id in seen_ids:
                    raise ValueError("CONNECT rotation replacement key ID is duplicate or replayed.")
                if not isinstance(old_key, bytes) or not hmac.compare_digest(old_key, active_key):
                    raise ValueError("CONNECT rotation old key does not match active trusted key.")
                cls.verify_recovery_delivery_anchor_key_rotation(
                    cert, old_key=old_key, new_key=new_key,
                    expected_anchor_id=safe_anchor, expected_old_key_id=active_id,
                    expected_new_key_id=new_id,
                )
                active_id, active_key = new_id, new_key
            else:
                verified = item["verified"]
                revoked_id = verified["revoked_key_id"]
                replacement_id = verified["replacement_key_id"]
                if revoked_id != active_id:
                    raise ValueError("CONNECT emergency recovery must revoke the currently active key.")
                if replacement_id in seen_ids:
                    raise ValueError("CONNECT recovery replacement key ID is duplicate or replayed.")
                active_id = replacement_id
                active_key = item["replacement_key"]
                verified_recoveries.append({
                    "revoked_key_id": revoked_id,
                    "replacement_key_id": replacement_id,
                    "effective_sequence": sequence,
                    "authority_key_id": verified["authority_key_id"],
                })
            trusted_keys[active_id] = active_key
            seen_ids.add(active_id)
            last_sequence = sequence

        verified = cls.verify_consent_revocation_anchor_receipt_export(
            package, receipt_keys=trusted_keys, checkpoint_keys=checkpoint_keys,
            package_key=package_key, expected_package_key_id=expected_package_key_id,
        )
        for record in package["receipts"]:
            receipt = record["receipt"]
            sequence = receipt["anchor_sequence"]
            expected_id = cls._backup_key_id(initial_key_id)
            for cutover, kind, item in events:
                if sequence < cutover:
                    break
                expected_id = (
                    item["verified"]["replacement_key_id"]
                    if kind == "recovery"
                    else cls._backup_key_id(item["rotation"].get("new_key_id"))
                )
            if receipt["anchor_key_id"] != expected_id:
                raise ValueError("CONNECT consent receipt key ID violates rotation/recovery cutover.")
        return {
            **verified, "anchor_id": safe_anchor,
            "verified_key_ids": list(trusted_keys),
            "verified_rotation_count": sum(kind == "rotation" for _, kind, _ in events),
            "verified_revocation_count": len(verified_revocations),
            "verified_recovery_count": len(verified_recoveries),
            "recovered_key_ids": [item["replacement_key_id"] for item in verified_recoveries],
            "verified_recovery_authority_rotation_count": sum(
                len(rotations) for _initial, rotations in authority_timelines.values()
            ),
        }

    @classmethod
    def verify_consent_revocation_anchor_receipt_export_progression_with_recovery_history(
        cls, trusted_package: dict[str, object], candidate_package: dict[str, object], **trust,
    ) -> dict[str, object]:
        """Verify both portable exports under identical independently authorized recovery history."""
        trusted = cls.verify_consent_revocation_anchor_receipt_export_with_recovery_history(
            trusted_package, **trust
        )
        candidate = cls.verify_consent_revocation_anchor_receipt_export_with_recovery_history(
            candidate_package, **trust
        )
        trusted_records, candidate_records = trusted_package["receipts"], candidate_package["receipts"]
        if len(candidate_records) < len(trusted_records):
            raise ValueError("CONNECT consent receipt export rollback detected.")
        for index, record in enumerate(trusted_records):
            if candidate_records[index]["event"] != record["event"]:
                raise ValueError("CONNECT consent receipt export trusted-prefix mismatch or fork detected.")
        return {
            "verified": True, "trusted_receipt_count": trusted["receipt_count"],
            "candidate_receipt_count": candidate["receipt_count"],
            "advanced": candidate["receipt_count"] > trusted["receipt_count"],
            "trusted_prefix_head_hash": trusted["head_hash"],
            "candidate_head_hash": candidate["head_hash"],
            "candidate_package_sha256": candidate["package_sha256"],
            "verified_rotation_count": candidate["verified_rotation_count"],
            "verified_revocation_count": candidate["verified_revocation_count"],
            "verified_recovery_count": candidate["verified_recovery_count"],
            "verified_recovery_authority_rotation_count": candidate["verified_recovery_authority_rotation_count"],
            "recovered_key_ids": candidate["recovered_key_ids"],
        }

    @classmethod
    def verify_consent_revocation_anchor_receipt_export_progression_with_key_history(
        cls, trusted_package: dict[str, object], candidate_package: dict[str, object], *,
        anchor_id: str, initial_key_id: str, initial_key: bytes,
        rotations: list[dict[str, object]], revocations: list[dict[str, object]],
        recovery_authority_keys: dict[str, bytes],
        checkpoint_keys: dict[str, bytes], package_key: bytes,
        expected_package_key_id: str,
    ) -> dict[str, object]:
        """Apply one identical externally trusted key history to both receipt exports."""
        common = {
            "anchor_id": anchor_id, "initial_key_id": initial_key_id,
            "initial_key": initial_key, "rotations": rotations,
            "revocations": revocations,
            "recovery_authority_keys": recovery_authority_keys,
            "checkpoint_keys": checkpoint_keys, "package_key": package_key,
            "expected_package_key_id": expected_package_key_id,
        }
        trusted = cls.verify_consent_revocation_anchor_receipt_export_with_key_history_and_revocations(
            trusted_package, **common
        )
        candidate = cls.verify_consent_revocation_anchor_receipt_export_with_key_history_and_revocations(
            candidate_package, **common
        )
        trusted_records = trusted_package["receipts"]
        candidate_records = candidate_package["receipts"]
        if len(candidate_records) < len(trusted_records):
            raise ValueError("CONNECT consent receipt export rollback detected.")
        for index, record in enumerate(trusted_records):
            if candidate_records[index]["event"] != record["event"]:
                raise ValueError("CONNECT consent receipt export trusted-prefix mismatch or fork detected.")
        return {
            "verified": True, "trusted_receipt_count": trusted["receipt_count"],
            "candidate_receipt_count": candidate["receipt_count"],
            "advanced": candidate["receipt_count"] > trusted["receipt_count"],
            "trusted_prefix_head_hash": trusted["head_hash"],
            "candidate_head_hash": candidate["head_hash"],
            "candidate_package_sha256": candidate["package_sha256"],
            "verified_rotation_count": candidate["verified_rotation_count"],
            "verified_revocation_count": candidate["verified_revocation_count"],
            "verified_key_ids": candidate["verified_key_ids"],
        }

    @classmethod
    def verify_consent_revocation_anchor_receipt_export_progression(
        cls, trusted_package: dict[str, object], candidate_package: dict[str, object], *,
        receipt_keys: dict[str, bytes], checkpoint_keys: dict[str, bytes],
        package_key: bytes, expected_package_key_id: str,
    ) -> dict[str, object]:
        """Reject receipt-history rollback/forks and require the exact trusted event prefix."""
        trusted = cls.verify_consent_revocation_anchor_receipt_export(
            trusted_package, receipt_keys=receipt_keys, checkpoint_keys=checkpoint_keys,
            package_key=package_key, expected_package_key_id=expected_package_key_id,
        )
        candidate = cls.verify_consent_revocation_anchor_receipt_export(
            candidate_package, receipt_keys=receipt_keys, checkpoint_keys=checkpoint_keys,
            package_key=package_key, expected_package_key_id=expected_package_key_id,
        )
        trusted_records, candidate_records = trusted_package["receipts"], candidate_package["receipts"]
        if len(candidate_records) < len(trusted_records):
            raise ValueError("CONNECT consent receipt export rollback detected.")
        for index, record in enumerate(trusted_records):
            if candidate_records[index]["event"] != record["event"]:
                raise ValueError("CONNECT consent receipt export trusted-prefix mismatch or fork detected.")
        return {
            "verified": True, "trusted_receipt_count": trusted["receipt_count"],
            "candidate_receipt_count": candidate["receipt_count"],
            "advanced": candidate["receipt_count"] > trusted["receipt_count"],
            "trusted_prefix_head_hash": trusted["head_hash"],
            "candidate_head_hash": candidate["head_hash"],
            "candidate_package_sha256": candidate["package_sha256"],
        }

    def revoke_consent(
        self, *, owner_id: str, request_id: str,
        reason_code: str = "owner_revoked", now: datetime | None = None,
    ) -> bool:
        """Atomically revoke one approved consent and every credential derived from it."""
        owner = self._identity(owner_id, "owner_id")
        request_key = self._identity(request_id, "request_id")
        current = self._now(now)
        if (
            not isinstance(reason_code, str) or not reason_code or len(reason_code) > 64
            or not reason_code.isascii()
            or any(not (char.isalnum() or char in "._-") for char in reason_code)
        ):
            raise InvalidInvitation("Consent revocation reason code is invalid.")
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            request = db.execute(
                "SELECT status, client_id, approved_scopes_json FROM connect_requests WHERE request_id=? AND owner_id=?",
                (request_key, owner),
            ).fetchone()
            if request is None:
                db.rollback()
                raise InvitationNotFound("Approved consent is unavailable.")
            if request["status"] != "approved":
                db.rollback()
                raise InvalidInvitation("Only an approved consent can be revoked.")
            existing = db.execute(
                "SELECT 1 FROM connect_consent_revocations WHERE request_id=?",
                (request_key,),
            ).fetchone()
            if existing:
                db.rollback()
                return False
            db.execute(
                """INSERT INTO connect_consent_revocations
                (request_id, owner_id, revoked_at, reason_code) VALUES (?, ?, ?, ?)""",
                (request_key, owner, current.isoformat(), reason_code),
            )
            revoked_scopes_json = json.dumps(
                sorted(json.loads(request["approved_scopes_json"])),
                separators=(",", ":"), ensure_ascii=True, allow_nan=False,
            )
            head = db.execute(
                "SELECT event_hash FROM connect_consent_revocation_events ORDER BY event_id DESC LIMIT 1"
            ).fetchone()
            previous_hash = str(head["event_hash"]) if head else "0" * 64
            occurred_at = current.isoformat()
            event_hash = self._consent_revocation_event_hash(
                request_id=request_key, owner_id=owner, client_id=request["client_id"],
                revoked_scopes_json=revoked_scopes_json, occurred_at=occurred_at,
                reason_code=reason_code, previous_hash=previous_hash,
            )
            db.execute(
                """INSERT INTO connect_consent_revocation_events
                (request_id, owner_id, client_id, revoked_scopes_json, occurred_at,
                 reason_code, previous_hash, event_hash)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (request_key, owner, request["client_id"], revoked_scopes_json,
                 occurred_at, reason_code, previous_hash, event_hash),
            )
            db.execute(
                """UPDATE connect_oauth_codes SET status='revoked'
                WHERE request_id=? AND status='issued'""",
                (request_key,),
            )
            db.execute(
                "UPDATE connect_oauth_families SET status='revoked' WHERE request_id=?",
                (request_key,),
            )
            db.execute(
                """UPDATE connect_oauth_access_tokens SET status='revoked'
                WHERE family_id IN (SELECT family_id FROM connect_oauth_families WHERE request_id=?)""",
                (request_key,),
            )
            db.execute(
                """UPDATE connect_oauth_refresh_tokens SET status='revoked'
                WHERE family_id IN (SELECT family_id FROM connect_oauth_families WHERE request_id=?)""",
                (request_key,),
            )
            db.commit()
        return True

    def revoke_oauth_token_family(self, *, owner_id: str, family_id: str) -> bool:
        owner = self._identity(owner_id, "owner_id")
        family = self._identity(family_id, "family_id")
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT status FROM connect_oauth_families WHERE family_id=? AND owner_id=?",
                (family, owner),
            ).fetchone()
            if row is None or row["status"] != "active":
                db.rollback()
                return False
            db.execute("UPDATE connect_oauth_families SET status='revoked' WHERE family_id=?", (family,))
            db.execute("UPDATE connect_oauth_access_tokens SET status='revoked' WHERE family_id=?", (family,))
            db.execute("UPDATE connect_oauth_refresh_tokens SET status='revoked' WHERE family_id=?", (family,))
            db.commit()
        return True

    @staticmethod
    def _backup_key_id(value: str) -> str:
        """Validate a portable, non-secret CONNECT key identifier."""
        if (not isinstance(value, str) or not value or len(value) > 128
            or not value.isascii() or not value[0].isalnum()
            or any(not (char.isalnum() or char in "._:-") for char in value)):
            raise ValueError("CONNECT key identifier is invalid.")
        return value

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
                        "scopes_json", "created_at", "expires_at", "status", "request_id",
                    },
                    "connect_consent_revocations": {
                        "request_id", "owner_id", "revoked_at", "reason_code",
                    },
                    "connect_consent_revocation_events": {
                        "event_id", "request_id", "owner_id", "client_id",
                        "revoked_scopes_json", "occurred_at", "reason_code",
                        "previous_hash", "event_hash",
                    },
                    "connect_consent_revocation_checkpoint_outbox": {
                        "checkpoint_sha256", "checkpoint_envelope_json", "status",
                        "created_at", "acknowledged_at", "receipt_id",
                    },
                    "connect_consent_revocation_anchor_receipts": {
                        "receipt_id", "nonce", "anchor_key_id", "anchor_sequence",
                        "checkpoint_sha256", "checkpoint_head_hash", "checkpoint_event_count",
                        "issued_at", "receipt_json", "receipt_sha256", "previous_hash", "event_hash",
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

    @staticmethod
    def _canonical_recovery_delivery_handoff_payload(trusted_checkpoint, candidate_checkpoint, handoff_id):
        return json.dumps({
            "format": "parmar-connect-recovery-delivery-handoff-v1",
            "handoff_id": handoff_id,
            "trusted_checkpoint": trusted_checkpoint,
            "candidate_checkpoint": candidate_checkpoint,
        }, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii")

    def create_recovery_delivery_handoff(
        self, *, trusted_checkpoint, trusted_key, trusted_key_id, handoff_key, handoff_key_id
    ):
        """Create a portable, signed handoff from an independently retained anchor."""
        self.verify_signed_recovery_export_delivery_checkpoint(trusted_checkpoint, trusted_key, trusted_key_id)
        candidate = self.sign_recovery_export_delivery_checkpoint(handoff_key, handoff_key_id)
        progression = self.verify_recovery_export_delivery_progression(
            trusted_checkpoint, trusted_key, trusted_key_id, candidate, handoff_key, handoff_key_id
        )
        handoff_id = secrets.token_urlsafe(18)
        safe_key_id = self._backup_key_id(handoff_key_id)
        signature = hmac.new(
            handoff_key,
            self._canonical_recovery_delivery_handoff_payload(trusted_checkpoint, candidate, handoff_id),
            hashlib.sha256,
        ).hexdigest()
        return {
            "format": "parmar-connect-recovery-delivery-handoff-v1",
            "handoff_id": handoff_id, "key_id": safe_key_id,
            "trusted_checkpoint": trusted_checkpoint, "candidate_checkpoint": candidate,
            "progression": progression, "signature": signature,
        }

    @classmethod
    def verify_recovery_delivery_handoff(
        cls, handoff, *, trusted_key, trusted_key_id, handoff_key, expected_handoff_key_id
    ):
        """Portable signature and progression-metadata verifier; no source DB required."""
        required = {"format", "handoff_id", "key_id", "trusted_checkpoint",
                    "candidate_checkpoint", "progression", "signature"}
        if not isinstance(handoff, dict) or set(handoff) != required:
            raise ValueError("CONNECT recovery delivery handoff shape is invalid.")
        if handoff["format"] != "parmar-connect-recovery-delivery-handoff-v1":
            raise ValueError("CONNECT recovery delivery handoff format is unsupported.")
        handoff_id = handoff["handoff_id"]
        if not isinstance(handoff_id, str) or not 8 <= len(handoff_id) <= 128:
            raise ValueError("CONNECT recovery delivery handoff ID is invalid.")
        if not isinstance(trusted_key, bytes) or len(trusted_key) < 32:
            raise ValueError("CONNECT trusted checkpoint key must be at least 32 bytes.")
        if not isinstance(handoff_key, bytes) or len(handoff_key) < 32:
            raise ValueError("CONNECT handoff key must be at least 32 bytes.")
        safe_key_id = cls._backup_key_id(expected_handoff_key_id)
        if handoff["key_id"] != safe_key_id:
            raise ValueError("CONNECT recovery delivery handoff key ID mismatch.")
        trusted, candidate = handoff["trusted_checkpoint"], handoff["candidate_checkpoint"]
        if not isinstance(trusted, dict) or not isinstance(candidate, dict):
            raise ValueError("CONNECT recovery delivery handoff checkpoints are invalid.")
        trusted_cp = cls._verify_signed_recovery_export_delivery_checkpoint_payload(
            trusted, trusted_key, trusted_key_id
        )
        candidate_cp = cls._verify_signed_recovery_export_delivery_checkpoint_payload(
            candidate, handoff_key, safe_key_id
        )
        expected_progression = {
            "trusted_event_count": trusted_cp["event_count"],
            "candidate_event_count": candidate_cp["event_count"],
            "advanced": candidate_cp["event_count"] > trusted_cp["event_count"],
            "verified": True,
        }
        if handoff["progression"] != expected_progression or candidate_cp["event_count"] < trusted_cp["event_count"]:
            raise ValueError("CONNECT recovery delivery handoff progression mismatch.")
        payload = cls._canonical_recovery_delivery_handoff_payload(trusted, candidate, handoff_id)
        expected_signature = hmac.new(handoff_key, payload, hashlib.sha256).hexdigest()
        if not isinstance(handoff["signature"], str) or not hmac.compare_digest(handoff["signature"], expected_signature):
            raise ValueError("CONNECT recovery delivery handoff signature verification failed.")
        return {"handoff_id": handoff_id, **expected_progression}

    @staticmethod
    def _canonical_recovery_delivery_evidence_payload(evidence):
        return json.dumps(
            {key: evidence[key] for key in (
                "format", "handoff", "events"
            )},
            sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False,
        ).encode("ascii")

    def create_recovery_delivery_evidence_bundle(
        self, *, trusted_checkpoint, trusted_key, trusted_key_id,
        handoff_key, handoff_key_id,
    ):
        """Export the exact receipt-event prefix backing a signed recovery handoff."""
        handoff = self.create_recovery_delivery_handoff(
            trusted_checkpoint=trusted_checkpoint, trusted_key=trusted_key,
            trusted_key_id=trusted_key_id, handoff_key=handoff_key,
            handoff_key_id=handoff_key_id,
        )
        count = handoff["candidate_checkpoint"]["checkpoint"]["event_count"]
        with self._connect() as db:
            rows = db.execute(
                """SELECT delivery_id, export_sha256, envelope_sha256, receipt_id,
                          receipt_key_id, acknowledged_at, previous_hash, event_hash
                   FROM connect_recovery_export_delivery_events
                   ORDER BY delivery_id LIMIT ?""", (count,)
            ).fetchall()
        events = [{
            "delivery_id": int(row["delivery_id"]),
            "export_sha256": row["export_sha256"],
            "envelope_sha256": row["envelope_sha256"],
            "receipt_id": row["receipt_id"],
            "receipt_key_id": row["receipt_key_id"],
            "acknowledged_at": row["acknowledged_at"],
            "previous_hash": row["previous_hash"],
            "event_hash": row["event_hash"],
        } for row in rows]
        if len(events) != count:
            raise sqlite3.DatabaseError("CONNECT recovery delivery evidence prefix is incomplete.")
        evidence = {
            "format": "parmar-connect-recovery-delivery-evidence-v1",
            "handoff": handoff,
            "events": events,
        }
        evidence["signature"] = hmac.new(
            handoff_key, self._canonical_recovery_delivery_evidence_payload(evidence),
            hashlib.sha256,
        ).hexdigest()
        return evidence

    @classmethod
    def verify_recovery_delivery_evidence_bundle(
        cls, evidence, *, trusted_key, trusted_key_id, handoff_key, expected_handoff_key_id,
    ):
        """Verify portable signed handoff and every receipt event in its included prefix."""
        if not isinstance(evidence, dict) or set(evidence) != {"format", "handoff", "events", "signature"}:
            raise ValueError("CONNECT recovery delivery evidence shape is invalid.")
        if evidence["format"] != "parmar-connect-recovery-delivery-evidence-v1":
            raise ValueError("CONNECT recovery delivery evidence format is unsupported.")
        if not isinstance(handoff_key, bytes) or len(handoff_key) < 32:
            raise ValueError("CONNECT handoff key must be at least 32 bytes.")
        handoff_result = cls.verify_recovery_delivery_handoff(
            evidence["handoff"], trusted_key=trusted_key, trusted_key_id=trusted_key_id,
            handoff_key=handoff_key, expected_handoff_key_id=expected_handoff_key_id,
        )
        events = evidence["events"]
        if not isinstance(events, list) or len(events) != handoff_result["candidate_event_count"]:
            raise ValueError("CONNECT recovery delivery evidence event count mismatch.")
        previous_hash = "0" * 64
        seen_exports = set()
        previous_delivery_id = 0
        trusted_count = handoff_result["trusted_event_count"]
        trusted_head = evidence["handoff"]["trusted_checkpoint"]["checkpoint"]["head_hash"]
        candidate_checkpoint = evidence["handoff"]["candidate_checkpoint"]["checkpoint"]
        last_hash = "0" * 64
        last_delivery_id = 0
        event_fields = {
            "delivery_id", "export_sha256", "envelope_sha256", "receipt_id",
            "receipt_key_id", "acknowledged_at", "previous_hash", "event_hash",
        }
        for index, event in enumerate(events):
            if not isinstance(event, dict) or set(event) != event_fields:
                raise ValueError("CONNECT recovery delivery evidence event shape is invalid.")
            delivery_id = event["delivery_id"]
            if type(delivery_id) is not int or delivery_id <= previous_delivery_id:
                raise ValueError("CONNECT recovery delivery evidence IDs are not increasing.")
            fields = {key: event[key] for key in (
                "export_sha256", "envelope_sha256", "receipt_id",
                "receipt_key_id", "acknowledged_at", "previous_hash",
            )}
            if (
                not all(isinstance(value, str) and value for value in fields.values())
                or fields["previous_hash"] != previous_hash
                or not isinstance(event["event_hash"], str)
                or not hmac.compare_digest(
                    event["event_hash"], cls._recovery_export_delivery_event_hash(fields)
                )
                or fields["export_sha256"] in seen_exports
            ):
                raise ValueError("CONNECT recovery delivery evidence chain mismatch.")
            if index + 1 == trusted_count and not hmac.compare_digest(event["event_hash"], trusted_head):
                raise ValueError("CONNECT recovery delivery evidence trusted prefix mismatch.")
            seen_exports.add(fields["export_sha256"])
            previous_hash = event["event_hash"]
            last_hash = event["event_hash"]
            last_delivery_id = delivery_id
            previous_delivery_id = delivery_id
        if (
            last_delivery_id != candidate_checkpoint["head_delivery_id"]
            or not hmac.compare_digest(last_hash, candidate_checkpoint["head_hash"])
        ):
            raise ValueError("CONNECT recovery delivery evidence candidate head mismatch.")
        signature = evidence["signature"]
        expected_signature = hmac.new(
            handoff_key, cls._canonical_recovery_delivery_evidence_payload(evidence),
            hashlib.sha256,
        ).hexdigest()
        if not isinstance(signature, str) or not hmac.compare_digest(signature, expected_signature):
            raise ValueError("CONNECT recovery delivery evidence signature verification failed.")
        return {
            **handoff_result,
            "verified_event_count": len(events),
            "event_chain_verified": True,
            "verified": True,
        }

    @staticmethod
    def _canonical_recovery_delivery_validation_report(report):
        return json.dumps(
            {key: report[key] for key in (
                "format", "created_at", "evidence_sha256", "validation"
            )},
            sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False,
        ).encode("ascii")

    @staticmethod
    def _recovery_delivery_validation_event_hash(fields):
        return hashlib.sha256(json.dumps(
            fields, sort_keys=True, separators=(",", ":"),
            ensure_ascii=True, allow_nan=False,
        ).encode("ascii")).hexdigest()

    def create_recovery_delivery_validation_report(
        self, evidence, *, trusted_key, trusted_key_id, handoff_key, handoff_key_id,
    ):
        """Validate portable evidence, sign a concise report, and audit successful validation."""
        result = self.verify_recovery_delivery_evidence_bundle(
            evidence, trusted_key=trusted_key, trusted_key_id=trusted_key_id,
            handoff_key=handoff_key, expected_handoff_key_id=handoff_key_id,
        )
        evidence_bytes = self._canonical_recovery_delivery_evidence_payload(evidence)
        evidence_digest = hashlib.sha256(evidence_bytes).hexdigest()
        created_at = datetime.now(timezone.utc).isoformat()
        report = {
            "format": "parmar-connect-recovery-delivery-validation-report-v1",
            "created_at": created_at,
            "evidence_sha256": evidence_digest,
            "validation": result,
        }
        canonical = self._canonical_recovery_delivery_validation_report(report)
        report_digest = hashlib.sha256(canonical).hexdigest()
        safe_key_id = self._backup_key_id(handoff_key_id)
        signature = hmac.new(handoff_key, canonical, hashlib.sha256).hexdigest()
        envelope = {
            **report, "report_sha256": report_digest,
            "key_id": safe_key_id, "signature": signature,
        }
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            previous = db.execute(
                "SELECT event_hash FROM connect_recovery_delivery_validation_events "
                "ORDER BY validation_id DESC LIMIT 1"
            ).fetchone()
            previous_hash = str(previous["event_hash"]) if previous else "0" * 64
            fields = {
                "report_sha256": report_digest,
                "evidence_sha256": evidence_digest,
                "key_id": safe_key_id,
                "validated_at": created_at,
                "previous_hash": previous_hash,
            }
            event_hash = self._recovery_delivery_validation_event_hash(fields)
            db.execute(
                """INSERT INTO connect_recovery_delivery_validation_events
                   (report_sha256, evidence_sha256, key_id, validated_at, previous_hash, event_hash)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (report_digest, evidence_digest, safe_key_id, created_at, previous_hash, event_hash),
            )
            db.commit()
        return envelope

    @classmethod
    def verify_recovery_delivery_validation_report(cls, report, *, key, expected_key_id):
        required = {
            "format", "created_at", "evidence_sha256", "validation",
            "report_sha256", "key_id", "signature",
        }
        if not isinstance(report, dict) or set(report) != required:
            raise ValueError("CONNECT recovery delivery validation report shape is invalid.")
        if report["format"] != "parmar-connect-recovery-delivery-validation-report-v1":
            raise ValueError("CONNECT recovery delivery validation report format is unsupported.")
        if not isinstance(key, bytes) or len(key) < 32:
            raise ValueError("CONNECT recovery delivery validation key must be at least 32 bytes.")
        safe_key_id = cls._backup_key_id(expected_key_id)
        if report["key_id"] != safe_key_id:
            raise ValueError("CONNECT recovery delivery validation key ID mismatch.")
        for field in ("evidence_sha256", "report_sha256", "signature"):
            value = report[field]
            if not isinstance(value, str) or len(value) != 64 or any(ch not in "0123456789abcdef" for ch in value):
                raise ValueError("CONNECT recovery delivery validation digest is invalid.")
        validation = report["validation"]
        if not isinstance(validation, dict) or validation.get("verified") is not True or validation.get("event_chain_verified") is not True:
            raise ValueError("CONNECT recovery delivery validation result is invalid.")
        payload = {key: report[key] for key in (
            "format", "created_at", "evidence_sha256", "validation"
        )}
        canonical = cls._canonical_recovery_delivery_validation_report(payload)
        digest = hashlib.sha256(canonical).hexdigest()
        if not hmac.compare_digest(report["report_sha256"], digest):
            raise ValueError("CONNECT recovery delivery validation report digest mismatch.")
        expected = hmac.new(key, canonical, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(report["signature"], expected):
            raise ValueError("CONNECT recovery delivery validation report signature verification failed.")
        return {
            "report_sha256": digest,
            "evidence_sha256": report["evidence_sha256"],
            "key_id": safe_key_id,
            "verified": True,
        }

    def verify_recovery_delivery_validation_history(self):
        """Verify the append-only local hash chain of successful evidence validations."""
        with self._connect() as db:
            rows = db.execute(
                """SELECT report_sha256, evidence_sha256, key_id, validated_at,
                          previous_hash, event_hash
                   FROM connect_recovery_delivery_validation_events
                   ORDER BY validation_id"""
            ).fetchall()
        previous_hash = "0" * 64
        for row in rows:
            fields = {
                "report_sha256": row["report_sha256"],
                "evidence_sha256": row["evidence_sha256"],
                "key_id": row["key_id"],
                "validated_at": row["validated_at"],
                "previous_hash": row["previous_hash"],
            }
            if (
                fields["previous_hash"] != previous_hash
                or not hmac.compare_digest(
                    str(row["event_hash"]), self._recovery_delivery_validation_event_hash(fields)
                )
            ):
                raise sqlite3.DatabaseError("CONNECT recovery delivery validation history mismatch.")
            previous_hash = str(row["event_hash"])
        return True

    def list_recovery_delivery_validation_events(self, *, limit=100):
        if type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError("CONNECT recovery delivery validation limit must be between 1 and 500.")
        self.verify_recovery_delivery_validation_history()
        with self._connect() as db:
            rows = db.execute(
                """SELECT validation_id, report_sha256, evidence_sha256, key_id,
                          validated_at, previous_hash, event_hash
                   FROM connect_recovery_delivery_validation_events
                   ORDER BY validation_id DESC LIMIT ?""", (limit,)
            ).fetchall()
        return [dict(row) for row in rows]

    def retain_recovery_delivery_validation_report(self, report, *, key, expected_key_id):
        """Verify a report before atomically retaining its signed envelope and audit link."""
        verified = self.verify_recovery_delivery_validation_report(
            report, key=key, expected_key_id=expected_key_id
        )
        report_json = json.dumps(report, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
        report_digest = verified["report_sha256"]
        safe_key_id = self._backup_key_id(expected_key_id)
        created_at = str(report["created_at"])
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute(
                "SELECT report_json FROM connect_recovery_delivery_validation_reports WHERE report_sha256=?",
                (report_digest,),
            ).fetchone()
            if existing:
                if existing["report_json"] != report_json:
                    raise sqlite3.DatabaseError("CONNECT validation report digest collision.")
                db.commit()
                return {"report_sha256": report_digest, "retained": True, "idempotent": True}
            previous = db.execute(
                "SELECT event_hash FROM connect_recovery_delivery_validation_reports ORDER BY rowid DESC LIMIT 1"
            ).fetchone()
            previous_hash = str(previous["event_hash"]) if previous else "0" * 64
            fields = {
                "report_sha256": report_digest, "key_id": safe_key_id,
                "created_at": created_at, "previous_hash": previous_hash,
            }
            event_hash = self._recovery_delivery_validation_event_hash(fields)
            db.execute(
                """INSERT INTO connect_recovery_delivery_validation_reports
                   (report_sha256, key_id, created_at, report_json, previous_hash, event_hash)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (report_digest, safe_key_id, created_at, report_json, previous_hash, event_hash),
            )
            db.commit()
        return {"report_sha256": report_digest, "retained": True, "idempotent": False}

    def verify_recovery_delivery_validation_report_registry(self):
        """Verify retained-report envelopes, canonical digests, and the local registry chain."""
        with self._connect() as db:
            rows = db.execute(
                """SELECT report_sha256, key_id, created_at, report_json, previous_hash, event_hash
                   FROM connect_recovery_delivery_validation_reports ORDER BY rowid"""
            ).fetchall()
        previous_hash = "0" * 64
        seen = set()
        for row in rows:
            try:
                report = json.loads(row["report_json"])
            except (TypeError, json.JSONDecodeError) as exc:
                raise sqlite3.DatabaseError("CONNECT retained validation report JSON is invalid.") from exc
            if (
                row["report_sha256"] in seen or report.get("report_sha256") != row["report_sha256"]
                or report.get("key_id") != row["key_id"] or report.get("created_at") != row["created_at"]
                or row["previous_hash"] != previous_hash
            ):
                raise sqlite3.DatabaseError("CONNECT retained validation report registry mismatch.")
            fields = {
                "report_sha256": row["report_sha256"], "key_id": row["key_id"],
                "created_at": row["created_at"], "previous_hash": row["previous_hash"],
            }
            if not hmac.compare_digest(
                str(row["event_hash"]), self._recovery_delivery_validation_event_hash(fields)
            ):
                raise sqlite3.DatabaseError("CONNECT retained validation report hash chain mismatch.")
            seen.add(str(row["report_sha256"]))
            previous_hash = str(row["event_hash"])
        return True

    def list_retained_recovery_delivery_validation_reports(self, *, limit=100):
        if type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError("CONNECT retained validation report limit must be between 1 and 500.")
        self.verify_recovery_delivery_validation_report_registry()
        with self._connect() as db:
            rows = db.execute(
                """SELECT report_sha256, key_id, created_at, previous_hash, event_hash
                   FROM connect_recovery_delivery_validation_reports
                   ORDER BY rowid DESC LIMIT ?""", (limit,)
            ).fetchall()
        return [dict(row) for row in rows]

    def create_recovery_delivery_validation_checkpoint(self):
        """Create a deterministic checkpoint over the retained validation-report chain."""
        self.verify_recovery_delivery_validation_report_registry()
        with self._connect() as db:
            rows = db.execute(
                "SELECT report_sha256, event_hash FROM connect_recovery_delivery_validation_reports ORDER BY rowid"
            ).fetchall()
        head = str(rows[-1]["event_hash"]) if rows else "0" * 64
        checkpoint = {
            "format": "parmar-connect-recovery-delivery-validation-checkpoint-v1",
            "report_count": len(rows),
            "head_hash": head,
        }
        checkpoint["checkpoint_sha256"] = hashlib.sha256(json.dumps(
            checkpoint, sort_keys=True, separators=(",", ":"), ensure_ascii=True
        ).encode("ascii")).hexdigest()
        return checkpoint

    @classmethod
    def sign_recovery_delivery_validation_checkpoint(cls, checkpoint, *, key, key_id):
        if not isinstance(key, bytes) or len(key) < 32:
            raise ValueError("CONNECT validation checkpoint key must be at least 32 bytes.")
        safe_key_id = cls._backup_key_id(key_id)
        expected = cls._canonical_recovery_delivery_validation_checkpoint(checkpoint)
        signature = hmac.new(key, expected, hashlib.sha256).hexdigest()
        return {"format": "parmar-connect-signed-recovery-delivery-validation-checkpoint-v1",
                "key_id": safe_key_id, "checkpoint": checkpoint, "signature": signature}

    @staticmethod
    def _canonical_recovery_delivery_validation_checkpoint(checkpoint):
        required = {"format", "report_count", "head_hash", "checkpoint_sha256"}
        if not isinstance(checkpoint, dict) or set(checkpoint) != required:
            raise ValueError("CONNECT validation checkpoint shape is invalid.")
        payload = {key: checkpoint[key] for key in ("format", "report_count", "head_hash")}
        if payload["format"] != "parmar-connect-recovery-delivery-validation-checkpoint-v1":
            raise ValueError("CONNECT validation checkpoint format is unsupported.")
        if type(payload["report_count"]) is not int or payload["report_count"] < 0:
            raise ValueError("CONNECT validation checkpoint count is invalid.")
        if not isinstance(payload["head_hash"], str) or len(payload["head_hash"]) != 64:
            raise ValueError("CONNECT validation checkpoint head is invalid.")
        digest = hashlib.sha256(json.dumps(
            payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True
        ).encode("ascii")).hexdigest()
        if not hmac.compare_digest(str(checkpoint["checkpoint_sha256"]), digest):
            raise ValueError("CONNECT validation checkpoint digest mismatch.")
        return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")

    @classmethod
    def verify_signed_recovery_delivery_validation_checkpoint(cls, envelope, *, key, expected_key_id):
        if not isinstance(envelope, dict) or set(envelope) != {"format", "key_id", "checkpoint", "signature"}:
            raise ValueError("CONNECT signed validation checkpoint shape is invalid.")
        if envelope["format"] != "parmar-connect-signed-recovery-delivery-validation-checkpoint-v1":
            raise ValueError("CONNECT signed validation checkpoint format is unsupported.")
        safe_key_id = cls._backup_key_id(expected_key_id)
        if envelope["key_id"] != safe_key_id:
            raise ValueError("CONNECT validation checkpoint key ID mismatch.")
        canonical = cls._canonical_recovery_delivery_validation_checkpoint(envelope["checkpoint"])
        if not isinstance(key, bytes) or len(key) < 32:
            raise ValueError("CONNECT validation checkpoint key must be at least 32 bytes.")
        expected = hmac.new(key, canonical, hashlib.sha256).hexdigest()
        if not isinstance(envelope["signature"], str) or not hmac.compare_digest(envelope["signature"], expected):
            raise ValueError("CONNECT validation checkpoint signature verification failed.")
        return dict(envelope["checkpoint"])

    @classmethod
    def _verify_signed_recovery_delivery_validation_checkpoint_payload(
        cls, envelope, *, key, expected_key_id,
    ):
        """Compatibility wrapper used by detached anchor-receipt verification."""
        return cls.verify_signed_recovery_delivery_validation_checkpoint(
            envelope, key=key, expected_key_id=expected_key_id
        )

    def verify_recovery_delivery_validation_checkpoint(self, checkpoint):
        self.verify_recovery_delivery_validation_report_registry()
        with self._connect() as db:
            rows = db.execute(
                "SELECT report_sha256, event_hash FROM connect_recovery_delivery_validation_reports ORDER BY rowid"
            ).fetchall()
        if len(rows) != checkpoint["report_count"]:
            raise sqlite3.DatabaseError("CONNECT validation checkpoint report count mismatch.")
        head = str(rows[-1]["event_hash"]) if rows else "0" * 64
        if not hmac.compare_digest(head, checkpoint["head_hash"]):
            raise sqlite3.DatabaseError("CONNECT validation checkpoint head mismatch.")
        return True

    def verify_recovery_delivery_validation_checkpoint_progression(
        self, trusted_envelope, *, trusted_key, trusted_key_id,
        candidate_envelope, candidate_key, candidate_key_id,
    ):
        trusted = self.verify_signed_recovery_delivery_validation_checkpoint(
            trusted_envelope, key=trusted_key, expected_key_id=trusted_key_id
        )
        candidate = self.verify_signed_recovery_delivery_validation_checkpoint(
            candidate_envelope, key=candidate_key, expected_key_id=candidate_key_id
        )
        if candidate["report_count"] < trusted["report_count"]:
            raise sqlite3.DatabaseError("CONNECT validation checkpoint rollback detected.")
        if candidate["report_count"] == trusted["report_count"] and candidate["head_hash"] != trusted["head_hash"]:
            raise sqlite3.DatabaseError("CONNECT validation checkpoint fork detected.")
        self.verify_recovery_delivery_validation_checkpoint(candidate)
        with self._connect() as db:
            row = db.execute(
                "SELECT event_hash FROM connect_recovery_delivery_validation_reports ORDER BY rowid LIMIT 1 OFFSET ?",
                (trusted["report_count"] - 1,),
            ).fetchone() if trusted["report_count"] else None
        local_trusted_head = str(row["event_hash"]) if row else "0" * 64
        if not hmac.compare_digest(local_trusted_head, trusted["head_hash"]):
            raise sqlite3.DatabaseError("CONNECT validation checkpoint trusted prefix mismatch.")
        return {"trusted_report_count": trusted["report_count"],
                "candidate_report_count": candidate["report_count"],
                "advanced": candidate["report_count"] > trusted["report_count"],
                "verified": True}

    def export_recovery_delivery_validation_registry(self, *, checkpoint_key, checkpoint_key_id, package_key, package_key_id):
        """Export retained signed reports and their audit chain as a portable package."""
        checkpoint = self.create_recovery_delivery_validation_checkpoint()
        signed_checkpoint = self.sign_recovery_delivery_validation_checkpoint(
            checkpoint, key=checkpoint_key, key_id=checkpoint_key_id
        )
        self.verify_recovery_delivery_validation_report_registry()
        with self._connect() as db:
            rows = db.execute(
                """SELECT report_sha256, key_id, created_at, report_json, previous_hash, event_hash
                   FROM connect_recovery_delivery_validation_reports ORDER BY rowid"""
            ).fetchall()
        payload = {
            "format": "parmar-connect-recovery-delivery-validation-registry-export-v1",
            "checkpoint": signed_checkpoint,
            "reports": [
                {"report": json.loads(row["report_json"]), "previous_hash": row["previous_hash"],
                 "event_hash": row["event_hash"]}
                for row in rows
            ],
        }
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                               ensure_ascii=True, allow_nan=False).encode("ascii")
        safe_key_id = self._backup_key_id(package_key_id)
        signature = hmac.new(package_key, canonical, hashlib.sha256).hexdigest()
        return {**payload, "package_key_id": safe_key_id,
                "package_sha256": hashlib.sha256(canonical).hexdigest(),
                "package_signature": signature}

    @classmethod
    def verify_recovery_delivery_validation_registry_export(
        cls, package, *, report_keys, checkpoint_key, checkpoint_key_id,
        package_key, expected_package_key_id,
    ):
        """Verify a detached export and every retained report using caller-held keys."""
        required = {"format", "checkpoint", "reports", "package_key_id",
                    "package_sha256", "package_signature"}
        if not isinstance(package, dict) or set(package) != required:
            raise ValueError("CONNECT validation registry export shape is invalid.")
        if package["format"] != "parmar-connect-recovery-delivery-validation-registry-export-v1":
            raise ValueError("CONNECT validation registry export format is unsupported.")
        safe_package_key_id = cls._backup_key_id(expected_package_key_id)
        if package["package_key_id"] != safe_package_key_id:
            raise ValueError("CONNECT validation registry export key ID mismatch.")
        payload = {key: package[key] for key in ("format", "checkpoint", "reports")}
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                               ensure_ascii=True, allow_nan=False).encode("ascii")
        digest = hashlib.sha256(canonical).hexdigest()
        if not isinstance(package["package_sha256"], str) or not hmac.compare_digest(
            package["package_sha256"], digest
        ):
            raise ValueError("CONNECT validation registry export digest mismatch.")
        if not isinstance(package_key, bytes) or len(package_key) < 32:
            raise ValueError("CONNECT validation registry export key must be at least 32 bytes.")
        expected_signature = hmac.new(package_key, canonical, hashlib.sha256).hexdigest()
        if not isinstance(package["package_signature"], str) or not hmac.compare_digest(
            package["package_signature"], expected_signature
        ):
            raise ValueError("CONNECT validation registry export signature verification failed.")
        checkpoint = cls.verify_signed_recovery_delivery_validation_checkpoint(
            package["checkpoint"], key=checkpoint_key, expected_key_id=checkpoint_key_id
        )
        reports = package["reports"]
        if not isinstance(reports, list) or len(reports) != checkpoint["report_count"]:
            raise ValueError("CONNECT validation registry export report count mismatch.")
        previous_hash = "0" * 64
        seen = set()
        for item in reports:
            if not isinstance(item, dict) or set(item) != {"report", "previous_hash", "event_hash"}:
                raise ValueError("CONNECT validation registry export record is invalid.")
            report = item["report"]
            if not isinstance(report, dict):
                raise ValueError("CONNECT validation registry export report is invalid.")
            key_id = report.get("key_id")
            key = report_keys.get(key_id) if isinstance(report_keys, dict) else None
            if key is None:
                raise ValueError("CONNECT validation registry export is missing a report verification key.")
            verified = cls.verify_recovery_delivery_validation_report(
                report, key=key, expected_key_id=key_id
            )
            report_digest = verified["report_sha256"]
            if report_digest in seen or item["previous_hash"] != previous_hash:
                raise ValueError("CONNECT validation registry export chain is invalid.")
            fields = {
                "report_sha256": report_digest, "key_id": key_id,
                "created_at": report["created_at"], "previous_hash": previous_hash,
            }
            expected_event_hash = cls._recovery_delivery_validation_event_hash(fields)
            if not isinstance(item["event_hash"], str) or not hmac.compare_digest(
                item["event_hash"], expected_event_hash
            ):
                raise ValueError("CONNECT validation registry export event hash mismatch.")
            seen.add(report_digest)
            previous_hash = item["event_hash"]
        head = previous_hash if reports else "0" * 64
        if not hmac.compare_digest(head, checkpoint["head_hash"]):
            raise ValueError("CONNECT validation registry export checkpoint head mismatch.")
        return {"verified": True, "report_count": len(reports),
                "head_hash": head, "package_sha256": digest}

    @classmethod
    def verify_recovery_delivery_validation_registry_export_progression(
        cls, package, *, report_keys, checkpoint_key, checkpoint_key_id,
        package_key, expected_package_key_id, trusted_checkpoint_envelope,
        trusted_checkpoint_key, trusted_checkpoint_key_id,
    ):
        """Verify a portable candidate export extends an independently held trusted checkpoint."""
        candidate_result = cls.verify_recovery_delivery_validation_registry_export(
            package, report_keys=report_keys, checkpoint_key=checkpoint_key,
            checkpoint_key_id=checkpoint_key_id, package_key=package_key,
            expected_package_key_id=expected_package_key_id,
        )
        trusted = cls.verify_signed_recovery_delivery_validation_checkpoint(
            trusted_checkpoint_envelope, key=trusted_checkpoint_key,
            expected_key_id=trusted_checkpoint_key_id,
        )
        candidate = cls.verify_signed_recovery_delivery_validation_checkpoint(
            package["checkpoint"], key=checkpoint_key,
            expected_key_id=checkpoint_key_id,
        )
        trusted_count = trusted["report_count"]
        candidate_count = candidate["report_count"]
        if candidate_count < trusted_count:
            raise ValueError("CONNECT portable validation registry rollback detected.")
        if candidate_count == trusted_count and not hmac.compare_digest(
            candidate["head_hash"], trusted["head_hash"]
        ):
            raise ValueError("CONNECT portable validation registry fork detected.")
        reports = package["reports"]
        trusted_head = (
            reports[trusted_count - 1]["event_hash"] if trusted_count else "0" * 64
        )
        if not hmac.compare_digest(trusted_head, trusted["head_hash"]):
            raise ValueError("CONNECT portable validation registry trusted prefix mismatch.")
        return {
            **candidate_result,
            "trusted_report_count": trusted_count,
            "candidate_report_count": candidate_count,
            "advanced": candidate_count > trusted_count,
            "trusted_prefix_verified": True,
        }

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

    @classmethod
    def _verify_signed_recovery_export_delivery_checkpoint_payload(cls, envelope, key, expected_key_id):
        if not isinstance(key, bytes) or len(key) < 32:
            raise ValueError("CONNECT recovery delivery checkpoint key must be at least 32 bytes.")
        safe_key_id = cls._backup_key_id(expected_key_id)
        if not isinstance(envelope, dict) or set(envelope) != {"format", "key_id", "checkpoint", "signature"}:
            raise ValueError("CONNECT signed recovery delivery checkpoint shape is invalid.")
        if envelope["format"] != "parmar-connect-signed-recovery-export-delivery-checkpoint-v1":
            raise ValueError("CONNECT signed recovery delivery checkpoint format is unsupported.")
        if not isinstance(envelope["key_id"], str) or not hmac.compare_digest(envelope["key_id"], safe_key_id):
            raise ValueError("CONNECT recovery delivery checkpoint key ID mismatch.")
        checkpoint = envelope["checkpoint"]
        if not isinstance(checkpoint, dict):
            raise ValueError("CONNECT recovery delivery checkpoint payload is invalid.")
        cls.verify_recovery_export_delivery_checkpoint_shape(checkpoint)
        signature = envelope["signature"]
        if not isinstance(signature, str) or len(signature) != 64 or any(ch not in "0123456789abcdef" for ch in signature):
            raise ValueError("CONNECT recovery delivery checkpoint signature is invalid.")
        expected = hmac.new(key, cls._canonical_signed_recovery_export_delivery_checkpoint(checkpoint, safe_key_id), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            raise ValueError("CONNECT recovery delivery checkpoint signature verification failed.")
        return dict(checkpoint)

    def verify_signed_recovery_export_delivery_checkpoint(self, envelope, key, expected_key_id):
        return self._verify_signed_recovery_export_delivery_checkpoint_payload(envelope, key, expected_key_id)

    @staticmethod
    def _canonical_recovery_delivery_validation_anchor_receipt_payload(receipt):
        fields = ("receipt_id", "nonce", "anchor_key_id", "anchor_sequence",
                  "checkpoint_sha256", "checkpoint_head_hash",
                  "checkpoint_report_count", "issued_at")
        if not isinstance(receipt, dict) or set(receipt) != set(fields) | {"signature"}:
            raise ValueError("CONNECT external anchor receipt shape is invalid.")
        payload = {field: receipt[field] for field in fields}
        return json.dumps(payload, sort_keys=True, separators=(",", ":"),
                          ensure_ascii=True, allow_nan=False).encode("ascii")

    @classmethod
    def sign_recovery_delivery_validation_anchor_receipt(
        cls, receipt, *, key, key_id
    ):
        """Create a testable/provider-neutral receipt envelope; key custody stays external."""
        if not isinstance(key, bytes) or len(key) < 32:
            raise ValueError("CONNECT anchor receipt key must be at least 32 bytes.")
        safe_key_id = cls._backup_key_id(key_id)
        payload = dict(receipt)
        if "signature" in payload or payload.get("anchor_key_id") != safe_key_id:
            raise ValueError("CONNECT external anchor receipt key ID or shape is invalid.")
        unsigned = {**payload, "signature": ""}
        canonical = cls._canonical_recovery_delivery_validation_anchor_receipt_payload(unsigned)
        return {**payload, "signature": hmac.new(key, canonical, hashlib.sha256).hexdigest()}

    @staticmethod
    def _recovery_delivery_validation_anchor_receipt_event_hash(fields):
        return hashlib.sha256(json.dumps(
            fields, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
            allow_nan=False,
        ).encode("ascii")).hexdigest()

    def record_recovery_delivery_validation_anchor_receipt(
        self, receipt, *, receipt_key, expected_anchor_key_id,
        checkpoint_envelope, checkpoint_key, expected_checkpoint_key_id,
    ):
        """Verify and append a caller-supplied independent-anchor receipt exactly once."""
        safe_anchor_id = self._backup_key_id(expected_anchor_key_id)
        if not isinstance(receipt_key, bytes) or len(receipt_key) < 32:
            raise ValueError("CONNECT anchor receipt key must be at least 32 bytes.")
        payload_bytes = self._canonical_recovery_delivery_validation_anchor_receipt_payload(receipt)
        if receipt.get("anchor_key_id") != safe_anchor_id:
            raise ValueError("CONNECT external anchor receipt key ID mismatch.")
        signature = receipt.get("signature")
        expected_signature = hmac.new(receipt_key, payload_bytes, hashlib.sha256).hexdigest()
        if not isinstance(signature, str) or len(signature) != 64 or not hmac.compare_digest(signature, expected_signature):
            raise ValueError("CONNECT external anchor receipt signature verification failed.")
        checkpoint = self.verify_signed_recovery_delivery_validation_checkpoint(
            checkpoint_envelope, key=checkpoint_key,
            expected_key_id=expected_checkpoint_key_id,
        )
        checkpoint_canonical = json.dumps(
            checkpoint_envelope, sort_keys=True, separators=(",", ":"),
            ensure_ascii=True, allow_nan=False,
        ).encode("ascii")
        checkpoint_digest = hashlib.sha256(checkpoint_canonical).hexdigest()
        expected_fields = {
            "checkpoint_sha256": checkpoint_digest,
            "checkpoint_head_hash": checkpoint["head_hash"],
            "checkpoint_report_count": checkpoint["report_count"],
        }
        for field, expected in expected_fields.items():
            if receipt.get(field) != expected:
                raise ValueError("CONNECT external anchor receipt checkpoint binding mismatch.")
        receipt_id, nonce = receipt.get("receipt_id"), receipt.get("nonce")
        sequence, issued_at = receipt.get("anchor_sequence"), receipt.get("issued_at")
        if (not isinstance(receipt_id, str) or not receipt_id or len(receipt_id) > 128
            or not isinstance(nonce, str) or not nonce or len(nonce) > 256
            or isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < 1
            or not isinstance(issued_at, str) or not issued_at or len(issued_at) > 64):
            raise ValueError("CONNECT external anchor receipt fields are invalid.")
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            latest = db.execute(
                "SELECT anchor_sequence FROM connect_recovery_delivery_validation_anchor_receipts "
                "WHERE anchor_key_id=? ORDER BY anchor_sequence DESC LIMIT 1", (safe_anchor_id,)
            ).fetchone()
            if latest is not None and sequence <= int(latest["anchor_sequence"]):
                raise ValueError("CONNECT external anchor receipt replay or sequence rollback detected.")
            head = db.execute(
                "SELECT event_hash FROM connect_recovery_delivery_validation_anchor_receipts "
                "ORDER BY rowid DESC LIMIT 1"
            ).fetchone()
            previous_hash = str(head["event_hash"]) if head else "0" * 64
            event_fields = {
                "receipt_id": receipt_id, "nonce": nonce, "anchor_key_id": safe_anchor_id,
                "anchor_sequence": sequence, "checkpoint_sha256": checkpoint_digest,
                "checkpoint_head_hash": checkpoint["head_hash"],
                "checkpoint_report_count": checkpoint["report_count"],
                "issued_at": issued_at, "previous_hash": previous_hash,
            }
            event_hash = self._recovery_delivery_validation_anchor_receipt_event_hash(event_fields)
            db.execute(
                """INSERT INTO connect_recovery_delivery_validation_anchor_receipts
                   (receipt_id, nonce, anchor_key_id, anchor_sequence, checkpoint_sha256,
                    checkpoint_head_hash, checkpoint_report_count, issued_at, previous_hash,
                    event_hash, receipt_json, checkpoint_envelope_json)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (receipt_id, nonce, safe_anchor_id, sequence, checkpoint_digest,
                 checkpoint["head_hash"], checkpoint["report_count"], issued_at,
                 previous_hash, event_hash,
                 json.dumps(receipt, sort_keys=True, separators=(",", ":"), ensure_ascii=True),
                 json.dumps(checkpoint_envelope, sort_keys=True, separators=(",", ":"), ensure_ascii=True)),
            )
            db.commit()
        return {**event_fields, "event_hash": event_hash, "verified": True}

    def verify_recovery_delivery_validation_anchor_receipt_history(self):
        with self._connect() as db:
            rows = db.execute(
                """SELECT receipt_id, nonce, anchor_key_id, anchor_sequence, checkpoint_sha256,
                          checkpoint_head_hash, checkpoint_report_count, issued_at,
                          previous_hash, event_hash
                   FROM connect_recovery_delivery_validation_anchor_receipts ORDER BY rowid"""
            ).fetchall()
        previous_hash = "0" * 64
        seen_ids, seen_nonces, last_sequence = set(), set(), {}
        for row in rows:
            item = dict(row)
            key_id, sequence = item["anchor_key_id"], int(item["anchor_sequence"])
            if (item["receipt_id"] in seen_ids or item["nonce"] in seen_nonces
                or sequence <= last_sequence.get(key_id, 0)
                or item["previous_hash"] != previous_hash):
                raise sqlite3.DatabaseError("CONNECT external anchor receipt history integrity failure.")
            fields = {key: item[key] for key in (
                "receipt_id", "nonce", "anchor_key_id", "anchor_sequence",
                "checkpoint_sha256", "checkpoint_head_hash", "checkpoint_report_count",
                "issued_at", "previous_hash")}
            expected = self._recovery_delivery_validation_anchor_receipt_event_hash(fields)
            if not hmac.compare_digest(str(item["event_hash"]), expected):
                raise sqlite3.DatabaseError("CONNECT external anchor receipt history integrity failure.")
            seen_ids.add(item["receipt_id"]); seen_nonces.add(item["nonce"])
            last_sequence[key_id] = sequence
            previous_hash = item["event_hash"]
        return {"verified": True, "receipt_count": len(rows), "head_hash": previous_hash}

    def list_recovery_delivery_validation_anchor_receipts(self, *, limit=100):
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000:
            raise ValueError("CONNECT anchor receipt limit must be between 1 and 1000.")
        with self._connect() as db:
            rows = db.execute(
                """SELECT receipt_id, nonce, anchor_key_id, anchor_sequence, checkpoint_sha256,
                          checkpoint_head_hash, checkpoint_report_count, issued_at,
                          previous_hash, event_hash
                   FROM connect_recovery_delivery_validation_anchor_receipts
                   ORDER BY rowid DESC LIMIT ?""", (limit,)
            ).fetchall()
        return [dict(row) for row in rows]

    def export_recovery_delivery_validation_anchor_receipts(self, *, package_key, package_key_id):
        """Create a detached signed export of accepted receipt envelopes and checkpoints."""
        self.verify_recovery_delivery_validation_anchor_receipt_history()
        with self._connect() as db:
            rows = db.execute(
                """SELECT receipt_id, nonce, anchor_key_id, anchor_sequence, checkpoint_sha256,
                          checkpoint_head_hash, checkpoint_report_count, issued_at, previous_hash,
                          event_hash, receipt_json, checkpoint_envelope_json
                   FROM connect_recovery_delivery_validation_anchor_receipts ORDER BY rowid"""
            ).fetchall()
        if any(not row["receipt_json"] or not row["checkpoint_envelope_json"] for row in rows):
            raise ValueError("CONNECT anchor receipt history contains legacy rows without portable evidence.")
        payload = {
            "format": "parmar-connect-validation-anchor-receipt-export-v1",
            "receipts": [{
                "receipt": json.loads(row["receipt_json"]),
                "checkpoint": json.loads(row["checkpoint_envelope_json"]),
                "event": {key: row[key] for key in (
                    "receipt_id", "nonce", "anchor_key_id", "anchor_sequence",
                    "checkpoint_sha256", "checkpoint_head_hash", "checkpoint_report_count",
                    "issued_at", "previous_hash", "event_hash")},
            } for row in rows],
        }
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                               ensure_ascii=True, allow_nan=False).encode("ascii")
        safe_key_id = self._backup_key_id(package_key_id)
        if not isinstance(package_key, bytes) or len(package_key) < 32:
            raise ValueError("CONNECT receipt export key must be at least 32 bytes.")
        return {**payload, "package_key_id": safe_key_id,
                "package_sha256": hashlib.sha256(canonical).hexdigest(),
                "package_signature": hmac.new(package_key, canonical, hashlib.sha256).hexdigest()}

    @classmethod
    def verify_recovery_delivery_validation_anchor_receipt_export(
        cls, package, *, receipt_keys, checkpoint_keys, package_key, expected_package_key_id,
    ):
        """Verify detached receipt signatures, checkpoint bindings, replay constraints and chain."""
        required = {"format", "receipts", "package_key_id", "package_sha256", "package_signature"}
        if not isinstance(package, dict) or set(package) != required or package.get("format") != "parmar-connect-validation-anchor-receipt-export-v1":
            raise ValueError("CONNECT anchor receipt export shape is invalid.")
        safe_package_id = cls._backup_key_id(expected_package_key_id)
        if package.get("package_key_id") != safe_package_id:
            raise ValueError("CONNECT anchor receipt export key ID mismatch.")
        if not isinstance(package_key, bytes) or len(package_key) < 32:
            raise ValueError("CONNECT receipt export key must be at least 32 bytes.")
        payload = {key: package[key] for key in ("format", "receipts")}
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                               ensure_ascii=True, allow_nan=False).encode("ascii")
        digest = hashlib.sha256(canonical).hexdigest()
        signature = hmac.new(package_key, canonical, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(str(package.get("package_sha256", "")), digest) or not hmac.compare_digest(str(package.get("package_signature", "")), signature):
            raise ValueError("CONNECT anchor receipt export signature or digest verification failed.")
        if not isinstance(package["receipts"], list) or not isinstance(receipt_keys, dict) or not isinstance(checkpoint_keys, dict):
            raise ValueError("CONNECT anchor receipt export contents or keys are invalid.")
        previous_hash, seen_ids, seen_nonces, last_sequence = "0" * 64, set(), set(), {}
        for entry in package["receipts"]:
            if not isinstance(entry, dict) or set(entry) != {"receipt", "checkpoint", "event"}:
                raise ValueError("CONNECT anchor receipt export entry shape is invalid.")
            receipt, checkpoint_envelope, event = entry["receipt"], entry["checkpoint"], entry["event"]
            if not isinstance(receipt, dict) or not isinstance(checkpoint_envelope, dict) or not isinstance(event, dict):
                raise ValueError("CONNECT anchor receipt export entry is invalid.")
            anchor_id = cls._backup_key_id(receipt.get("anchor_key_id"))
            receipt_key = receipt_keys.get(anchor_id)
            checkpoint_id = cls._backup_key_id(checkpoint_envelope.get("key_id"))
            checkpoint_key = checkpoint_keys.get(checkpoint_id)
            if not isinstance(receipt_key, bytes) or len(receipt_key) < 32 or not isinstance(checkpoint_key, bytes) or len(checkpoint_key) < 32:
                raise ValueError("CONNECT anchor receipt export is missing a required verification key.")
            receipt_payload = cls._canonical_recovery_delivery_validation_anchor_receipt_payload(receipt)
            expected_receipt_sig = hmac.new(receipt_key, receipt_payload, hashlib.sha256).hexdigest()
            if not hmac.compare_digest(str(receipt.get("signature", "")), expected_receipt_sig):
                raise ValueError("CONNECT external anchor receipt signature verification failed.")
            checkpoint = cls._verify_signed_recovery_delivery_validation_checkpoint_payload(
                checkpoint_envelope, key=checkpoint_key, expected_key_id=checkpoint_id
            )
            checkpoint_digest = hashlib.sha256(json.dumps(
                checkpoint_envelope, sort_keys=True, separators=(",", ":"),
                ensure_ascii=True, allow_nan=False).encode("ascii")).hexdigest()
            if (receipt.get("checkpoint_sha256") != checkpoint_digest
                or receipt.get("checkpoint_head_hash") != checkpoint.get("head_hash")
                or receipt.get("checkpoint_report_count") != checkpoint.get("report_count")):
                raise ValueError("CONNECT external anchor receipt checkpoint binding mismatch.")
            expected_event = {
                "receipt_id": receipt["receipt_id"], "nonce": receipt["nonce"],
                "anchor_key_id": anchor_id, "anchor_sequence": receipt["anchor_sequence"],
                "checkpoint_sha256": checkpoint_digest, "checkpoint_head_hash": checkpoint["head_hash"],
                "checkpoint_report_count": checkpoint["report_count"], "issued_at": receipt["issued_at"],
                "previous_hash": previous_hash,
            }
            event_hash = cls._recovery_delivery_validation_anchor_receipt_event_hash(expected_event)
            if event != {**expected_event, "event_hash": event_hash}:
                raise ValueError("CONNECT portable anchor receipt history chain mismatch.")
            sequence = receipt["anchor_sequence"]
            if (receipt["receipt_id"] in seen_ids or receipt["nonce"] in seen_nonces
                or isinstance(sequence, bool) or not isinstance(sequence, int)
                or sequence <= last_sequence.get(anchor_id, 0)):
                raise ValueError("CONNECT portable anchor receipt replay or sequence rollback detected.")
            seen_ids.add(receipt["receipt_id"]); seen_nonces.add(receipt["nonce"])
            last_sequence[anchor_id] = sequence
            previous_hash = event_hash
        return {"verified": True, "receipt_count": len(package["receipts"]),
                "head_hash": previous_hash, "package_sha256": digest}

    @classmethod
    def verify_recovery_delivery_validation_anchor_receipt_export_progression(
        cls, trusted_package, candidate_package, *, receipt_keys, checkpoint_keys,
        package_key, expected_package_key_id,
    ):
        """Verify that a candidate portable receipt export extends an exact trusted prefix."""
        trusted = cls.verify_recovery_delivery_validation_anchor_receipt_export(
            trusted_package, receipt_keys=receipt_keys, checkpoint_keys=checkpoint_keys,
            package_key=package_key, expected_package_key_id=expected_package_key_id,
        )
        candidate = cls.verify_recovery_delivery_validation_anchor_receipt_export(
            candidate_package, receipt_keys=receipt_keys, checkpoint_keys=checkpoint_keys,
            package_key=package_key, expected_package_key_id=expected_package_key_id,
        )
        trusted_entries = trusted_package["receipts"]
        candidate_entries = candidate_package["receipts"]
        if len(candidate_entries) < len(trusted_entries):
            raise ValueError("CONNECT portable anchor receipt export rollback detected.")
        for index, trusted_entry in enumerate(trusted_entries):
            if candidate_entries[index]["event"] != trusted_entry["event"]:
                raise ValueError("CONNECT portable anchor receipt export trusted-prefix mismatch or fork detected.")
        return {
            "verified": True,
            "trusted_receipt_count": trusted["receipt_count"],
            "candidate_receipt_count": candidate["receipt_count"],
            "advanced": candidate["receipt_count"] > trusted["receipt_count"],
            "trusted_prefix_head_hash": trusted["head_hash"],
            "candidate_head_hash": candidate["head_hash"],
            "candidate_package_sha256": candidate["package_sha256"],
        }

    @staticmethod
    def _canonical_consent_recovery_authority_rotation_payload(certificate):
        fields = ("authority_id", "old_key_id", "new_key_id",
                  "effective_sequence", "issued_at")
        if not isinstance(certificate, dict) or set(certificate) != set(fields) | {
            "old_key_signature", "new_key_signature"
        }:
            raise ValueError("CONNECT recovery-authority rotation certificate shape is invalid.")
        payload = {field: certificate[field] for field in fields}
        return json.dumps(payload, sort_keys=True, separators=(",", ":"),
                          ensure_ascii=True, allow_nan=False).encode("ascii")

    @classmethod
    def create_consent_recovery_authority_rotation(
        cls, *, authority_id, old_key_id, new_key_id, effective_sequence,
        issued_at, old_key, new_key,
    ):
        """Create a dual-signed recovery-authority key cutover certificate."""
        safe_authority = cls._backup_key_id(authority_id)
        safe_old = cls._backup_key_id(old_key_id)
        safe_new = cls._backup_key_id(new_key_id)
        if safe_old == safe_new:
            raise ValueError("CONNECT recovery-authority replacement key ID must be new.")
        if isinstance(effective_sequence, bool) or not isinstance(effective_sequence, int) or effective_sequence < 1:
            raise ValueError("CONNECT recovery-authority cutover sequence is invalid.")
        if not isinstance(issued_at, str) or not issued_at or len(issued_at) > 64:
            raise ValueError("CONNECT recovery-authority rotation timestamp is invalid.")
        if any(not isinstance(key, bytes) or len(key) < 32 for key in (old_key, new_key)):
            raise ValueError("CONNECT recovery-authority keys must each contain at least 32 bytes.")
        payload = {
            "authority_id": safe_authority, "old_key_id": safe_old,
            "new_key_id": safe_new, "effective_sequence": effective_sequence,
            "issued_at": issued_at,
        }
        canonical = cls._canonical_consent_recovery_authority_rotation_payload({
            **payload, "old_key_signature": "", "new_key_signature": "",
        })
        return {
            **payload,
            "old_key_signature": hmac.new(old_key, canonical, hashlib.sha256).hexdigest(),
            "new_key_signature": hmac.new(new_key, canonical, hashlib.sha256).hexdigest(),
        }

    @classmethod
    def verify_consent_recovery_authority_rotation(
        cls, certificate, *, old_key, new_key, expected_authority_id,
        expected_old_key_id, expected_new_key_id,
    ):
        """Verify both sides of a recovery-authority key cutover."""
        canonical = cls._canonical_consent_recovery_authority_rotation_payload(certificate)
        expected = {
            "authority_id": cls._backup_key_id(expected_authority_id),
            "old_key_id": cls._backup_key_id(expected_old_key_id),
            "new_key_id": cls._backup_key_id(expected_new_key_id),
        }
        if any(certificate.get(field) != value for field, value in expected.items()):
            raise ValueError("CONNECT recovery-authority rotation identity mismatch.")
        if expected["old_key_id"] == expected["new_key_id"]:
            raise ValueError("CONNECT recovery-authority replacement key ID must be new.")
        if any(not isinstance(key, bytes) or len(key) < 32 for key in (old_key, new_key)):
            raise ValueError("CONNECT recovery-authority keys must each contain at least 32 bytes.")
        old_signature = hmac.new(old_key, canonical, hashlib.sha256).hexdigest()
        new_signature = hmac.new(new_key, canonical, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(str(certificate.get("old_key_signature", "")), old_signature):
            raise ValueError("CONNECT recovery-authority retiring-key signature failed.")
        if not hmac.compare_digest(str(certificate.get("new_key_signature", "")), new_signature):
            raise ValueError("CONNECT recovery-authority replacement-key proof failed.")
        sequence = certificate.get("effective_sequence")
        if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < 1:
            raise ValueError("CONNECT recovery-authority cutover sequence is invalid.")
        issued_at = certificate.get("issued_at")
        if not isinstance(issued_at, str) or not issued_at or len(issued_at) > 64:
            raise ValueError("CONNECT recovery-authority rotation timestamp is invalid.")
        return {**expected, "effective_sequence": sequence, "issued_at": issued_at,
                "verified": True}

    @staticmethod
    def _canonical_consent_recovery_authority_incident_payload(certificate, *, recovery=False):
        fields = ("authority_id", "revoked_key_id", "effective_sequence",
                  "issued_at", "reason_code", "recovery_authority_id")
        if recovery:
            fields = fields + ("replacement_key_id",)
        signatures = {"authority_signature", "replacement_signature"} if recovery else {"signature"}
        if not isinstance(certificate, dict) or set(certificate) != set(fields) | signatures:
            raise ValueError("CONNECT recovery-authority incident certificate shape is invalid.")
        payload = {field: certificate[field] for field in fields}
        return json.dumps(payload, sort_keys=True, separators=(",", ":"),
                          ensure_ascii=True, allow_nan=False).encode("ascii")

    @classmethod
    def create_consent_recovery_authority_revocation(
        cls, *, authority_id, revoked_key_id, effective_sequence, issued_at,
        reason_code, recovery_authority_id, recovery_authority_key,
    ):
        """Create an authority-key revocation signed by a separately trusted recovery authority."""
        payload = {
            "authority_id": cls._backup_key_id(authority_id),
            "revoked_key_id": cls._backup_key_id(revoked_key_id),
            "effective_sequence": effective_sequence, "issued_at": issued_at,
            "reason_code": cls._backup_key_id(reason_code),
            "recovery_authority_id": cls._backup_key_id(recovery_authority_id),
        }
        if payload["authority_id"] == payload["recovery_authority_id"]:
            raise ValueError("CONNECT authority recovery must use a distinct recovery authority.")
        if isinstance(effective_sequence, bool) or not isinstance(effective_sequence, int) or effective_sequence < 1:
            raise ValueError("CONNECT authority revocation sequence is invalid.")
        if not isinstance(issued_at, str) or not issued_at or len(issued_at) > 64:
            raise ValueError("CONNECT authority revocation timestamp is invalid.")
        if not isinstance(recovery_authority_key, bytes) or len(recovery_authority_key) < 32:
            raise ValueError("CONNECT independent recovery-authority key must contain at least 32 bytes.")
        canonical = cls._canonical_consent_recovery_authority_incident_payload(
            {**payload, "signature": ""})
        return {**payload, "signature": hmac.new(
            recovery_authority_key, canonical, hashlib.sha256).hexdigest()}

    @classmethod
    def create_consent_recovery_authority_recovery(
        cls, *, authority_id, revoked_key_id, replacement_key_id,
        effective_sequence, issued_at, reason_code, recovery_authority_id,
        recovery_authority_key, replacement_key,
    ):
        """Create independent authorization plus replacement-key possession proof."""
        payload = {
            "authority_id": cls._backup_key_id(authority_id),
            "revoked_key_id": cls._backup_key_id(revoked_key_id),
            "replacement_key_id": cls._backup_key_id(replacement_key_id),
            "effective_sequence": effective_sequence, "issued_at": issued_at,
            "reason_code": cls._backup_key_id(reason_code),
            "recovery_authority_id": cls._backup_key_id(recovery_authority_id),
        }
        if payload["authority_id"] == payload["recovery_authority_id"] or payload["revoked_key_id"] == payload["replacement_key_id"]:
            raise ValueError("CONNECT authority recovery identity is invalid.")
        if isinstance(effective_sequence, bool) or not isinstance(effective_sequence, int) or effective_sequence < 1:
            raise ValueError("CONNECT authority recovery sequence is invalid.")
        if not isinstance(issued_at, str) or not issued_at or len(issued_at) > 64:
            raise ValueError("CONNECT authority recovery timestamp is invalid.")
        if any(not isinstance(key, bytes) or len(key) < 32
               for key in (recovery_authority_key, replacement_key)):
            raise ValueError("CONNECT authority recovery and replacement keys must each contain at least 32 bytes.")
        canonical = cls._canonical_consent_recovery_authority_incident_payload(
            {**payload, "authority_signature": "", "replacement_signature": ""}, recovery=True)
        return {
            **payload,
            "authority_signature": hmac.new(recovery_authority_key, canonical, hashlib.sha256).hexdigest(),
            "replacement_signature": hmac.new(replacement_key, canonical, hashlib.sha256).hexdigest(),
        }

    @staticmethod
    def _canonical_consent_recovery_authority_delegation_payload(certificate):
        fields = ("issuer_authority_id", "issuer_key_id", "delegate_authority_id", "delegate_key_id", "authority_ids", "min_sequence", "max_sequence", "can_delegate", "issued_at")
        if not isinstance(certificate, dict) or set(certificate) != set(fields) | {"issuer_signature", "delegate_signature"}:
            raise ValueError("CONNECT authority delegation certificate shape is invalid.")
        return json.dumps({field: certificate[field] for field in fields}, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii")

    @classmethod
    def create_consent_recovery_authority_delegation(cls, *, issuer_authority_id, issuer_key_id, delegate_authority_id, delegate_key_id, authority_ids, min_sequence, max_sequence, can_delegate, issued_at, issuer_key, delegate_key):
        issuer, delegate = cls._backup_key_id(issuer_authority_id), cls._backup_key_id(delegate_authority_id)
        scope = [cls._backup_key_id(v) for v in authority_ids] if isinstance(authority_ids, list) else []
        if issuer == delegate or not scope or len(scope) > 32 or scope != sorted(set(scope)): raise ValueError("CONNECT authority delegation identity or scope is invalid.")
        if isinstance(min_sequence, bool) or not isinstance(min_sequence, int) or min_sequence < 1 or isinstance(max_sequence, bool) or not isinstance(max_sequence, int) or max_sequence < min_sequence: raise ValueError("CONNECT authority delegation sequence bounds are invalid.")
        if not isinstance(can_delegate, bool) or not isinstance(issued_at, str) or not issued_at or len(issued_at) > 64: raise ValueError("CONNECT authority delegation metadata is invalid.")
        if any(not isinstance(k, bytes) or len(k) < 32 for k in (issuer_key, delegate_key)): raise ValueError("CONNECT authority delegation keys must each contain at least 32 bytes.")
        payload = {"issuer_authority_id": issuer, "issuer_key_id": cls._backup_key_id(issuer_key_id), "delegate_authority_id": delegate, "delegate_key_id": cls._backup_key_id(delegate_key_id), "authority_ids": scope, "min_sequence": min_sequence, "max_sequence": max_sequence, "can_delegate": can_delegate, "issued_at": issued_at}
        canonical = cls._canonical_consent_recovery_authority_delegation_payload({**payload, "issuer_signature": "", "delegate_signature": ""})
        return {**payload, "issuer_signature": hmac.new(issuer_key, canonical, hashlib.sha256).hexdigest(), "delegate_signature": hmac.new(delegate_key, canonical, hashlib.sha256).hexdigest()}

    @staticmethod
    def _canonical_consent_recovery_authority_delegation_revocation_payload(certificate):
        fields = ("issuer_authority_id", "issuer_key_id", "delegate_authority_id", "delegate_key_id", "effective_sequence", "issued_at", "reason_code")
        if not isinstance(certificate, dict) or set(certificate) != set(fields) | {"signature"}: raise ValueError("CONNECT delegation revocation certificate shape is invalid.")
        return json.dumps({field: certificate[field] for field in fields}, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii")

    @classmethod
    def create_consent_recovery_authority_delegation_revocation(cls, *, issuer_authority_id, issuer_key_id, delegate_authority_id, delegate_key_id, effective_sequence, issued_at, reason_code, issuer_key):
        if not isinstance(issuer_key, bytes) or len(issuer_key) < 32: raise ValueError("CONNECT delegation revocation issuer key is invalid.")
        if isinstance(effective_sequence, bool) or not isinstance(effective_sequence, int) or effective_sequence < 1: raise ValueError("CONNECT delegation revocation sequence is invalid.")
        if not isinstance(issued_at, str) or not issued_at or len(issued_at) > 64: raise ValueError("CONNECT delegation revocation timestamp is invalid.")
        payload = {"issuer_authority_id": cls._backup_key_id(issuer_authority_id), "issuer_key_id": cls._backup_key_id(issuer_key_id), "delegate_authority_id": cls._backup_key_id(delegate_authority_id), "delegate_key_id": cls._backup_key_id(delegate_key_id), "effective_sequence": effective_sequence, "issued_at": issued_at, "reason_code": cls._backup_key_id(reason_code)}
        canonical = cls._canonical_consent_recovery_authority_delegation_revocation_payload({**payload, "signature": ""})
        return {**payload, "signature": hmac.new(issuer_key, canonical, hashlib.sha256).hexdigest()}

    @classmethod
    def _verified_consent_recovery_authority_delegations(cls, trusted_roots, delegations, revocations=None):
        if not isinstance(trusted_roots, dict) or not isinstance(delegations, list): raise ValueError("CONNECT authority delegation trust inputs are invalid.")
        roots = {cls._backup_key_id(k): v for k, v in trusted_roots.items()}
        if any(not isinstance(v, bytes) or len(v) < 32 for v in roots.values()): raise ValueError("CONNECT authority delegation root key is invalid.")
        resolved, grants, seen_key_ids = dict(roots), {}, set()
        for entry in delegations:
            if not isinstance(entry, dict) or set(entry) != {"certificate", "issuer_key", "delegate_key"}: raise ValueError("CONNECT authority delegation entry shape is invalid.")
            cert = entry["certificate"]; canonical = cls._canonical_consent_recovery_authority_delegation_payload(cert)
            issuer, delegate = cls._backup_key_id(cert["issuer_authority_id"]), cls._backup_key_id(cert["delegate_authority_id"])
            issuer_key_id, delegate_key_id = cls._backup_key_id(cert["issuer_key_id"]), cls._backup_key_id(cert["delegate_key_id"])
            issuer_key, delegate_key = entry["issuer_key"], entry["delegate_key"]
            if delegate in resolved or issuer == delegate: raise ValueError("CONNECT authority delegation cycle or identity reuse detected.")
            parent = grants.get(issuer)
            if parent is None:
                if issuer not in roots or not isinstance(issuer_key, bytes) or not hmac.compare_digest(roots[issuer], issuer_key): raise ValueError("CONNECT authority delegation issuer is not a trusted root.")
                depth = 1
            else:
                if not parent["can_delegate"] or issuer_key_id != parent["delegate_key_id"] or not isinstance(issuer_key, bytes) or not hmac.compare_digest(parent["key"], issuer_key): raise ValueError("CONNECT authority delegation exceeds parent delegation rights.")
                depth = parent["depth"] + 1
            scope = cert["authority_ids"]
            if not isinstance(scope, list) or not scope or len(scope) > 32 or any(not isinstance(v, str) for v in scope):
                raise ValueError("CONNECT authority delegation scope is malformed.")
            scope = [cls._backup_key_id(v) for v in scope]
            if scope != sorted(set(scope)):
                raise ValueError("CONNECT authority delegation scope must be unique and sorted.")
            low, high = cert["min_sequence"], cert["max_sequence"]
            if isinstance(low, bool) or not isinstance(low, int) or isinstance(high, bool) or not isinstance(high, int) or low < 1 or high < low or not isinstance(cert["can_delegate"], bool):
                raise ValueError("CONNECT authority delegation bounds or capability are invalid.")
            if depth > 4 or (parent is not None and (not set(scope).issubset(parent["scope"]) or low < parent["min"] or high > parent["max"])):
                raise ValueError("CONNECT authority delegation exceeds depth, scope, or sequence bounds.")
            if not isinstance(delegate_key, bytes) or len(delegate_key) < 32 or not isinstance(cert["issued_at"], str) or not cert["issued_at"] or len(cert["issued_at"]) > 64: raise ValueError("CONNECT authority delegation key or timestamp is invalid.")
            if not hmac.compare_digest(str(cert["issuer_signature"]), hmac.new(issuer_key, canonical, hashlib.sha256).hexdigest()): raise ValueError("CONNECT authority delegation issuer signature failed.")
            if not hmac.compare_digest(str(cert["delegate_signature"]), hmac.new(delegate_key, canonical, hashlib.sha256).hexdigest()): raise ValueError("CONNECT authority delegation proof of possession failed.")
            if delegate_key_id in seen_key_ids: raise ValueError("CONNECT authority delegation key ID replay detected.")
            seen_key_ids.add(delegate_key_id); resolved[delegate] = delegate_key
            grants[delegate] = {"key": delegate_key, "delegate_key_id": delegate_key_id, "scope": scope, "min": low, "max": high, "can_delegate": cert["can_delegate"], "depth": depth, "issuer_authority_id": issuer, "issuer_key_id": issuer_key_id}
        seen_revocations = set()
        for item in revocations or []:
            if not isinstance(item, dict) or set(item) != {"certificate", "issuer_key"}:
                raise ValueError("CONNECT delegation revocation entry shape is invalid.")
            cert = item["certificate"]
            canonical = cls._canonical_consent_recovery_authority_delegation_revocation_payload(cert)
            issuer = cls._backup_key_id(cert["issuer_authority_id"])
            delegate = cls._backup_key_id(cert["delegate_authority_id"])
            issuer_key_id = cls._backup_key_id(cert["issuer_key_id"])
            delegate_key_id = cls._backup_key_id(cert["delegate_key_id"])
            grant = grants.get(delegate)
            issuer_key = item["issuer_key"]
            if grant is None or delegate in seen_revocations:
                raise ValueError("CONNECT delegation revocation is unknown or duplicated.")
            if issuer != grant["issuer_authority_id"] or issuer_key_id != grant["issuer_key_id"] or delegate_key_id != grant["delegate_key_id"]:
                raise ValueError("CONNECT delegation revocation identity does not match its grant.")
            trusted_issuer_key = resolved.get(issuer)
            if not isinstance(issuer_key, bytes) or not isinstance(trusted_issuer_key, bytes) or not hmac.compare_digest(issuer_key, trusted_issuer_key):
                raise ValueError("CONNECT delegation revocation signer is not the grant issuer.")
            sequence = cert["effective_sequence"]
            if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < grant["min"] or sequence > grant["max"]:
                raise ValueError("CONNECT delegation revocation sequence is outside the grant lifetime.")
            issuer_grant = grants.get(issuer)
            if issuer_grant is not None and issuer_grant.get("revoked_at") is not None and sequence >= issuer_grant["revoked_at"]:
                raise ValueError("CONNECT delegation revocation signer was already revoked at this sequence.")
            if not isinstance(cert["issued_at"], str) or not cert["issued_at"] or len(cert["issued_at"]) > 64:
                raise ValueError("CONNECT delegation revocation timestamp is invalid.")
            expected = hmac.new(issuer_key, canonical, hashlib.sha256).hexdigest()
            if not hmac.compare_digest(str(cert["signature"]), expected):
                raise ValueError("CONNECT delegation revocation signature failed.")
            cls._backup_key_id(cert["reason_code"])
            grant["revoked_at"] = sequence
            seen_revocations.add(delegate)
        for delegate, grant in grants.items():
            issuer_grant = grants.get(grant["issuer_authority_id"])
            if issuer_grant is not None and issuer_grant.get("revoked_at") is not None:
                inherited = issuer_grant["revoked_at"]
                if grant.get("revoked_at") is not None and grant["revoked_at"] >= inherited:
                    raise ValueError("CONNECT descendant delegation was revoked by an issuer after that issuer lost authority.")
                if grant.get("revoked_at") is None or inherited < grant["revoked_at"]:
                    grant["revoked_at"] = inherited
        return resolved, grants

    @classmethod
    def create_consent_recovery_authority_delegation_evidence_export(cls, *, delegations, revocations=None, package_key_id, package_key):
        """Create a detached, key-material-free delegation evidence package."""
        if not isinstance(delegations, list) or len(delegations) > 256 or not isinstance(revocations or [], list) or len(revocations or []) > 256:
            raise ValueError("CONNECT delegation evidence export exceeds its record bounds.")
        if not isinstance(package_key, bytes) or len(package_key) < 32:
            raise ValueError("CONNECT delegation evidence export key must contain at least 32 bytes.")
        clean_delegations, clean_revocations = [], []
        for item in delegations:
            if not isinstance(item, dict) or set(item) != {"certificate", "issuer_key", "delegate_key"}: raise ValueError("CONNECT delegation evidence input is invalid.")
            cls._canonical_consent_recovery_authority_delegation_payload(item["certificate"])
            clean_delegations.append(item["certificate"])
        for item in revocations or []:
            if not isinstance(item, dict) or set(item) != {"certificate", "issuer_key"}: raise ValueError("CONNECT delegation revocation evidence input is invalid.")
            cls._canonical_consent_recovery_authority_delegation_revocation_payload(item["certificate"])
            clean_revocations.append(item["certificate"])
        payload = {"format": "parmar-connect-authority-delegation-evidence-v1",
                   "delegations": clean_delegations, "revocations": clean_revocations}
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii")
        if len(canonical) > 2 * 1024 * 1024: raise ValueError("CONNECT delegation evidence export exceeds its byte limit.")
        return {**payload, "package_key_id": cls._backup_key_id(package_key_id),
                "package_sha256": hashlib.sha256(canonical).hexdigest(),
                "package_signature": hmac.new(package_key, canonical, hashlib.sha256).hexdigest()}

    @classmethod
    def verify_consent_recovery_authority_delegation_evidence_export(cls, package, *, trusted_roots, authority_keys, package_key, expected_package_key_id):
        required = {"format", "delegations", "revocations", "package_key_id", "package_sha256", "package_signature"}
        if not isinstance(package, dict) or set(package) != required or package["format"] != "parmar-connect-authority-delegation-evidence-v1":
            raise ValueError("CONNECT delegation evidence package shape or format is invalid.")
        if package["package_key_id"] != cls._backup_key_id(expected_package_key_id): raise ValueError("CONNECT delegation evidence package key ID mismatch.")
        payload = {key: package[key] for key in ("format", "delegations", "revocations")}
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii")
        if len(canonical) > 2 * 1024 * 1024: raise ValueError("CONNECT delegation evidence package exceeds its byte limit.")
        if not isinstance(package_key, bytes) or len(package_key) < 32: raise ValueError("CONNECT delegation evidence package key is invalid.")
        if not isinstance(package["package_sha256"], str) or not hmac.compare_digest(package["package_sha256"], hashlib.sha256(canonical).hexdigest()): raise ValueError("CONNECT delegation evidence package digest mismatch.")
        if not isinstance(package["package_signature"], str) or not hmac.compare_digest(package["package_signature"], hmac.new(package_key, canonical, hashlib.sha256).hexdigest()): raise ValueError("CONNECT delegation evidence package signature failed.")
        if not isinstance(package["delegations"], list) or len(package["delegations"]) > 256 or not isinstance(package["revocations"], list) or len(package["revocations"]) > 256: raise ValueError("CONNECT delegation evidence record bounds are invalid.")
        roots = {cls._backup_key_id(k): v for k, v in trusted_roots.items()} if isinstance(trusted_roots, dict) else None
        keys = authority_keys if isinstance(authority_keys, dict) else None
        if roots is None or keys is None: raise ValueError("CONNECT delegation evidence trust mappings are invalid.")
        entries, resolved = [], dict(roots)
        for cert in package["delegations"]:
            cls._canonical_consent_recovery_authority_delegation_payload(cert)
            issuer_id = cls._backup_key_id(cert["issuer_authority_id"]); delegate_key_id = cls._backup_key_id(cert["delegate_key_id"])
            issuer_key = resolved.get(issuer_id)
            keyed_issuer = keys.get(cls._backup_key_id(cert["issuer_key_id"]))
            delegate_key = keys.get(delegate_key_id)
            if not isinstance(issuer_key, bytes) or not isinstance(delegate_key, bytes):
                raise ValueError("CONNECT delegation evidence is missing caller-held issuer or delegate keys.")
            if not isinstance(keyed_issuer, bytes) or not hmac.compare_digest(issuer_key, keyed_issuer):
                raise ValueError("CONNECT delegation evidence mismatches caller-held issuer or delegate keys.")
            entries.append({"certificate": cert, "issuer_key": issuer_key, "delegate_key": delegate_key})
            resolved[cls._backup_key_id(cert["delegate_authority_id"])] = delegate_key
        revoke_entries = []
        for cert in package["revocations"]:
            cls._canonical_consent_recovery_authority_delegation_revocation_payload(cert)
            issuer_id = cls._backup_key_id(cert["issuer_authority_id"]); issuer_key_id = cls._backup_key_id(cert["issuer_key_id"])
            issuer_key = resolved.get(issuer_id)
            keyed_issuer = keys.get(issuer_key_id)
            if not isinstance(issuer_key, bytes) or not isinstance(keyed_issuer, bytes) or not hmac.compare_digest(issuer_key, keyed_issuer):
                raise ValueError("CONNECT delegation revocation evidence is missing or mismatches its issuer key.")
            revoke_entries.append({"certificate": cert, "issuer_key": issuer_key})
        verified_keys, grants = cls._verified_consent_recovery_authority_delegations(roots, entries, revoke_entries)
        return {"valid": True, "delegation_count": len(entries), "revocation_count": len(revoke_entries),
                "authority_ids": sorted(grants), "active_authority_ids": sorted(k for k,v in grants.items() if v.get("revoked_at") is None),
                "revoked_authority_ids": sorted(k for k,v in grants.items() if v.get("revoked_at") is not None),
                "package_sha256": package["package_sha256"]}

    @classmethod
    def verify_consent_recovery_authority_delegation_evidence_progression(cls, trusted_package, candidate_package, *, trusted_roots, authority_keys, package_key, expected_package_key_id):
        trusted = cls.verify_consent_recovery_authority_delegation_evidence_export(trusted_package, trusted_roots=trusted_roots, authority_keys=authority_keys, package_key=package_key, expected_package_key_id=expected_package_key_id)
        candidate = cls.verify_consent_recovery_authority_delegation_evidence_export(candidate_package, trusted_roots=trusted_roots, authority_keys=authority_keys, package_key=package_key, expected_package_key_id=expected_package_key_id)
        for field in ("delegations", "revocations"):
            old, new = trusted_package[field], candidate_package[field]
            if len(new) < len(old) or new[:len(old)] != old: raise ValueError("CONNECT delegation evidence progression rollback or fork detected.")
        return {"valid": True, "trusted_sha256": trusted["package_sha256"], "candidate_sha256": candidate["package_sha256"],
                "delegation_count": candidate["delegation_count"], "revocation_count": candidate["revocation_count"]}


    @classmethod
    def create_consent_recovery_authority_delegation_checkpoint(
        cls, package, *, trusted_roots, authority_keys, package_key,
        expected_package_key_id, checkpoint_key_id, checkpoint_key,
    ):
        """Create an independently signed checkpoint over verified delegation evidence."""
        verified = cls.verify_consent_recovery_authority_delegation_evidence_export(
            package, trusted_roots=trusted_roots, authority_keys=authority_keys,
            package_key=package_key, expected_package_key_id=expected_package_key_id,
        )
        if not isinstance(checkpoint_key, bytes) or len(checkpoint_key) < 32:
            raise ValueError("CONNECT delegation checkpoint key must contain at least 32 bytes.")
        evidence = {"format": package["format"], "delegations": package["delegations"],
                    "revocations": package["revocations"]}
        evidence_bytes = json.dumps(evidence, sort_keys=True, separators=(",", ":"),
                                    ensure_ascii=True, allow_nan=False).encode("ascii")
        payload = {
            "format": "parmar-connect-authority-delegation-checkpoint-v1",
            "package_sha256": verified["package_sha256"],
            "evidence_sha256": hashlib.sha256(evidence_bytes).hexdigest(),
            "delegation_count": verified["delegation_count"],
            "revocation_count": verified["revocation_count"],
            "checkpoint_key_id": cls._backup_key_id(checkpoint_key_id),
        }
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                               ensure_ascii=True, allow_nan=False).encode("ascii")
        return {**payload, "checkpoint_sha256": hashlib.sha256(canonical).hexdigest(),
                "signature": hmac.new(checkpoint_key, canonical, hashlib.sha256).hexdigest()}

    @classmethod
    def verify_consent_recovery_authority_delegation_checkpoint(
        cls, package, checkpoint, *, trusted_roots, authority_keys, package_key,
        expected_package_key_id, checkpoint_key, expected_checkpoint_key_id,
    ):
        """Verify the detached package and its separately trusted checkpoint signature."""
        verified = cls.verify_consent_recovery_authority_delegation_evidence_export(
            package, trusted_roots=trusted_roots, authority_keys=authority_keys,
            package_key=package_key, expected_package_key_id=expected_package_key_id,
        )
        fields = {"format", "package_sha256", "evidence_sha256", "delegation_count",
                  "revocation_count", "checkpoint_key_id", "checkpoint_sha256", "signature"}
        if not isinstance(checkpoint, dict) or set(checkpoint) != fields:
            raise ValueError("CONNECT delegation checkpoint shape is invalid.")
        if checkpoint["format"] != "parmar-connect-authority-delegation-checkpoint-v1":
            raise ValueError("CONNECT delegation checkpoint format is invalid.")
        if checkpoint["checkpoint_key_id"] != cls._backup_key_id(expected_checkpoint_key_id):
            raise ValueError("CONNECT delegation checkpoint key ID mismatch.")
        if not isinstance(checkpoint_key, bytes) or len(checkpoint_key) < 32:
            raise ValueError("CONNECT delegation checkpoint verification key is invalid.")
        evidence = {"format": package["format"], "delegations": package["delegations"],
                    "revocations": package["revocations"]}
        evidence_bytes = json.dumps(evidence, sort_keys=True, separators=(",", ":"),
                                    ensure_ascii=True, allow_nan=False).encode("ascii")
        payload = {key: checkpoint[key] for key in (
            "format", "package_sha256", "evidence_sha256", "delegation_count",
            "revocation_count", "checkpoint_key_id")}
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                               ensure_ascii=True, allow_nan=False).encode("ascii")
        expected_digest = hashlib.sha256(canonical).hexdigest()
        expected_signature = hmac.new(checkpoint_key, canonical, hashlib.sha256).hexdigest()
        if (checkpoint["package_sha256"] != verified["package_sha256"]
            or checkpoint["evidence_sha256"] != hashlib.sha256(evidence_bytes).hexdigest()
            or checkpoint["delegation_count"] != verified["delegation_count"]
            or checkpoint["revocation_count"] != verified["revocation_count"]
            or not isinstance(checkpoint["checkpoint_sha256"], str)
            or not hmac.compare_digest(checkpoint["checkpoint_sha256"], expected_digest)
            or not isinstance(checkpoint["signature"], str)
            or not hmac.compare_digest(checkpoint["signature"], expected_signature)):
            raise ValueError("CONNECT delegation checkpoint binding or signature verification failed.")
        return {"valid": True, "checkpoint_sha256": expected_digest,
                "package_sha256": verified["package_sha256"],
                "delegation_count": verified["delegation_count"],
                "revocation_count": verified["revocation_count"]}

    @classmethod
    def verify_consent_recovery_authority_delegation_checkpoint_progression(
        cls, trusted_package, candidate_package, trusted_checkpoint, candidate_checkpoint,
        *, trusted_roots, authority_keys, package_key, expected_package_key_id,
        checkpoint_key, expected_checkpoint_key_id,
    ):
        """Reject checkpoint rollback/forks and require exact trusted evidence prefixes."""
        common = {"trusted_roots": trusted_roots, "authority_keys": authority_keys,
                  "package_key": package_key, "expected_package_key_id": expected_package_key_id,
                  "checkpoint_key": checkpoint_key,
                  "expected_checkpoint_key_id": expected_checkpoint_key_id}
        trusted = cls.verify_consent_recovery_authority_delegation_checkpoint(
            trusted_package, trusted_checkpoint, **common)
        candidate = cls.verify_consent_recovery_authority_delegation_checkpoint(
            candidate_package, candidate_checkpoint, **common)
        cls.verify_consent_recovery_authority_delegation_evidence_progression(
            trusted_package, candidate_package, trusted_roots=trusted_roots,
            authority_keys=authority_keys, package_key=package_key,
            expected_package_key_id=expected_package_key_id)
        if (candidate["delegation_count"] < trusted["delegation_count"]
            or candidate["revocation_count"] < trusted["revocation_count"]):
            raise ValueError("CONNECT delegation checkpoint rollback detected.")
        if (candidate["delegation_count"] == trusted["delegation_count"]
            and candidate["revocation_count"] == trusted["revocation_count"]
            and candidate["checkpoint_sha256"] != trusted["checkpoint_sha256"]):
            raise ValueError("CONNECT delegation checkpoint same-position fork detected.")
        return {"valid": True, "trusted_checkpoint_sha256": trusted["checkpoint_sha256"],
                "candidate_checkpoint_sha256": candidate["checkpoint_sha256"],
                "advanced": candidate["checkpoint_sha256"] != trusted["checkpoint_sha256"],
                "delegation_count": candidate["delegation_count"],
                "revocation_count": candidate["revocation_count"]}


    def retain_consent_recovery_authority_delegation_checkpoint(
        self, package, checkpoint, *, trusted_roots, authority_keys, package_key,
        expected_package_key_id, checkpoint_key, expected_checkpoint_key_id,
    ):
        """Verify then atomically retain an independently signed delegation checkpoint."""
        verified = self.verify_consent_recovery_authority_delegation_checkpoint(
            package, checkpoint, trusted_roots=trusted_roots, authority_keys=authority_keys,
            package_key=package_key, expected_package_key_id=expected_package_key_id,
            checkpoint_key=checkpoint_key, expected_checkpoint_key_id=expected_checkpoint_key_id,
        )
        checkpoint_json = json.dumps(checkpoint, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=True, allow_nan=False)
        digest = verified["checkpoint_sha256"]
        retained_at = datetime.now(timezone.utc).isoformat()
        key_id = self._backup_key_id(expected_checkpoint_key_id)
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute(
                "SELECT checkpoint_json FROM connect_authority_delegation_checkpoints WHERE checkpoint_sha256=?",
                (digest,),
            ).fetchone()
            if existing:
                if existing["checkpoint_json"] != checkpoint_json:
                    db.rollback()
                    raise sqlite3.DatabaseError("CONNECT delegation checkpoint digest collision.")
                db.commit()
                return {"checkpoint_sha256": digest, "retained": True, "idempotent": True}
            previous = db.execute(
                "SELECT event_hash FROM connect_authority_delegation_checkpoints ORDER BY rowid DESC LIMIT 1"
            ).fetchone()
            previous_hash = str(previous["event_hash"]) if previous else "0" * 64
            fields = {"checkpoint_sha256": digest, "package_sha256": verified["package_sha256"],
                      "checkpoint_key_id": key_id, "retained_at": retained_at,
                      "previous_hash": previous_hash}
            event_hash = hashlib.sha256(json.dumps(
                fields, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                allow_nan=False).encode("ascii")).hexdigest()
            db.execute(
                """INSERT INTO connect_authority_delegation_checkpoints
                   (checkpoint_sha256, package_sha256, checkpoint_key_id, checkpoint_json,
                    retained_at, previous_hash, event_hash)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (digest, verified["package_sha256"], key_id, checkpoint_json,
                 retained_at, previous_hash, event_hash),
            )
            db.commit()
        return {"checkpoint_sha256": digest, "retained": True, "idempotent": False}

    def verify_consent_recovery_authority_delegation_checkpoint_registry(self):
        """Check retained checkpoint envelopes, metadata bindings, and local append-only hash chain."""
        with self._connect() as db:
            rows = db.execute(
                """SELECT checkpoint_sha256, package_sha256, checkpoint_key_id,
                          checkpoint_json, retained_at, previous_hash, event_hash
                   FROM connect_authority_delegation_checkpoints ORDER BY rowid"""
            ).fetchall()
        previous_hash = "0" * 64
        seen = set()
        for row in rows:
            try:
                checkpoint = json.loads(row["checkpoint_json"])
            except (TypeError, json.JSONDecodeError) as exc:
                raise sqlite3.DatabaseError("CONNECT retained delegation checkpoint JSON is invalid.") from exc
            if (row["checkpoint_sha256"] in seen or checkpoint.get("checkpoint_sha256") != row["checkpoint_sha256"]
                or checkpoint.get("package_sha256") != row["package_sha256"]
                or checkpoint.get("checkpoint_key_id") != row["checkpoint_key_id"]
                or row["previous_hash"] != previous_hash
                or not isinstance(checkpoint.get("signature"), str)
                or len(checkpoint["signature"]) != 64
                or any(c not in "0123456789abcdef" for c in checkpoint["signature"])):
                raise sqlite3.DatabaseError("CONNECT retained delegation checkpoint registry metadata mismatch.")
            fields = {"checkpoint_sha256": row["checkpoint_sha256"],
                      "package_sha256": row["package_sha256"],
                      "checkpoint_key_id": row["checkpoint_key_id"],
                      "retained_at": row["retained_at"],
                      "previous_hash": row["previous_hash"]}
            expected = hashlib.sha256(json.dumps(
                fields, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                allow_nan=False).encode("ascii")).hexdigest()
            if not hmac.compare_digest(str(row["event_hash"]), expected):
                raise sqlite3.DatabaseError("CONNECT retained delegation checkpoint audit chain mismatch.")
            seen.add(str(row["checkpoint_sha256"]))
            previous_hash = str(row["event_hash"])
        return {"valid": True, "checkpoint_count": len(rows), "head_hash": previous_hash}

    def list_retained_consent_recovery_authority_delegation_checkpoints(self, *, limit=100):
        if type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError("CONNECT retained delegation checkpoint limit must be between 1 and 500.")
        self.verify_consent_recovery_authority_delegation_checkpoint_registry()
        with self._connect() as db:
            rows = db.execute(
                """SELECT checkpoint_sha256, package_sha256, checkpoint_key_id,
                          retained_at, previous_hash, event_hash
                   FROM connect_authority_delegation_checkpoints
                   ORDER BY rowid DESC LIMIT ?""", (limit,)
            ).fetchall()
        return [dict(row) for row in rows]


    def verify_and_record_consent_recovery_authority_delegation_checkpoint(
        self, package, checkpoint, *, trusted_roots, authority_keys, package_key,
        expected_package_key_id, checkpoint_key, expected_checkpoint_key_id,
        verifier_key_id,
    ):
        """Cryptographically verify a retained checkpoint, then append a success-only audit event."""
        verified = self.verify_consent_recovery_authority_delegation_checkpoint(
            package, checkpoint, trusted_roots=trusted_roots, authority_keys=authority_keys,
            package_key=package_key, expected_package_key_id=expected_package_key_id,
            checkpoint_key=checkpoint_key, expected_checkpoint_key_id=expected_checkpoint_key_id,
        )
        safe_verifier = self._backup_key_id(verifier_key_id)
        verified_at = datetime.now(timezone.utc).isoformat()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            retained = db.execute(
                "SELECT package_sha256 FROM connect_authority_delegation_checkpoints WHERE checkpoint_sha256=?",
                (verified["checkpoint_sha256"],),
            ).fetchone()
            if retained is None or not hmac.compare_digest(
                str(retained["package_sha256"]), str(verified["package_sha256"])
            ):
                db.rollback()
                raise sqlite3.DatabaseError("CONNECT delegation checkpoint is not retained in this registry.")
            previous = db.execute(
                "SELECT event_hash FROM connect_authority_delegation_checkpoint_verifications ORDER BY verification_id DESC LIMIT 1"
            ).fetchone()
            previous_hash = str(previous["event_hash"]) if previous else "0" * 64
            fields = {"checkpoint_sha256": verified["checkpoint_sha256"],
                      "package_sha256": verified["package_sha256"],
                      "verifier_key_id": safe_verifier, "verified_at": verified_at,
                      "previous_hash": previous_hash}
            event_hash = hashlib.sha256(json.dumps(
                fields, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                allow_nan=False).encode("ascii")).hexdigest()
            db.execute(
                """INSERT INTO connect_authority_delegation_checkpoint_verifications
                   (checkpoint_sha256, package_sha256, verifier_key_id, verified_at,
                    previous_hash, event_hash) VALUES (?, ?, ?, ?, ?, ?)""",
                (verified["checkpoint_sha256"], verified["package_sha256"], safe_verifier,
                 verified_at, previous_hash, event_hash),
            )
            db.commit()
        return {"verified": True, "checkpoint_sha256": verified["checkpoint_sha256"],
                "verification_event_hash": event_hash, "verifier_key_id": safe_verifier}

    def verify_consent_recovery_authority_delegation_checkpoint_verification_history(self):
        """Verify every successful verification event and its reference to a retained checkpoint."""
        with self._connect() as db:
            rows = db.execute(
                """SELECT v.verification_id, v.checkpoint_sha256, v.package_sha256,
                          v.verifier_key_id, v.verified_at, v.previous_hash, v.event_hash,
                          c.package_sha256 AS retained_package_sha256
                   FROM connect_authority_delegation_checkpoint_verifications v
                   LEFT JOIN connect_authority_delegation_checkpoints c
                     ON c.checkpoint_sha256=v.checkpoint_sha256
                   ORDER BY v.verification_id"""
            ).fetchall()
        previous_hash = "0" * 64
        for row in rows:
            if (row["retained_package_sha256"] is None
                or row["package_sha256"] != row["retained_package_sha256"]
                or row["previous_hash"] != previous_hash):
                raise sqlite3.DatabaseError("CONNECT delegation checkpoint verification history reference mismatch.")
            fields = {"checkpoint_sha256": row["checkpoint_sha256"],
                      "package_sha256": row["package_sha256"],
                      "verifier_key_id": row["verifier_key_id"],
                      "verified_at": row["verified_at"],
                      "previous_hash": row["previous_hash"]}
            expected = hashlib.sha256(json.dumps(
                fields, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                allow_nan=False).encode("ascii")).hexdigest()
            if not hmac.compare_digest(str(row["event_hash"]), expected):
                raise sqlite3.DatabaseError("CONNECT delegation checkpoint verification history hash mismatch.")
            previous_hash = str(row["event_hash"])
        return {"valid": True, "verification_count": len(rows), "head_hash": previous_hash}

    def list_consent_recovery_authority_delegation_checkpoint_verifications(
        self, *, checkpoint_sha256=None, limit=100,
    ):
        if type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError("CONNECT delegation checkpoint verification limit must be between 1 and 500.")
        if checkpoint_sha256 is not None and (
            not isinstance(checkpoint_sha256, str) or len(checkpoint_sha256) != 64
            or any(c not in "0123456789abcdef" for c in checkpoint_sha256)
        ):
            raise ValueError("CONNECT delegation checkpoint digest is invalid.")
        self.verify_consent_recovery_authority_delegation_checkpoint_verification_history()
        with self._connect() as db:
            if checkpoint_sha256 is None:
                rows = db.execute(
                    """SELECT verification_id, checkpoint_sha256, package_sha256,
                              verifier_key_id, verified_at, previous_hash, event_hash
                       FROM connect_authority_delegation_checkpoint_verifications
                       ORDER BY verification_id DESC LIMIT ?""", (limit,)
                ).fetchall()
            else:
                rows = db.execute(
                    """SELECT verification_id, checkpoint_sha256, package_sha256,
                              verifier_key_id, verified_at, previous_hash, event_hash
                       FROM connect_authority_delegation_checkpoint_verifications
                       WHERE checkpoint_sha256=? ORDER BY verification_id DESC LIMIT ?""",
                    (checkpoint_sha256, limit)
                ).fetchall()
        return [dict(row) for row in rows]


    def export_consent_recovery_authority_delegation_verification_history(
        self, *, package_key, package_key_id,
    ):
        """Export checkpoint envelopes and the verification-event chain without secret keys."""
        if not isinstance(package_key, bytes) or len(package_key) < 32:
            raise ValueError("CONNECT verification-history export key must be at least 32 bytes.")
        self.verify_consent_recovery_authority_delegation_checkpoint_registry()
        self.verify_consent_recovery_authority_delegation_checkpoint_verification_history()
        with self._connect() as db:
            checkpoints = db.execute(
                """SELECT checkpoint_sha256, package_sha256, checkpoint_key_id,
                          checkpoint_json FROM connect_authority_delegation_checkpoints
                   ORDER BY rowid"""
            ).fetchall()
            events = db.execute(
                """SELECT verification_id, checkpoint_sha256, package_sha256,
                          verifier_key_id, verified_at, previous_hash, event_hash
                   FROM connect_authority_delegation_checkpoint_verifications
                   ORDER BY verification_id"""
            ).fetchall()
        payload = {
            "format": "parmar-connect-authority-delegation-verification-history-export-v1",
            "checkpoints": [{"checkpoint_sha256": r["checkpoint_sha256"],
                "package_sha256": r["package_sha256"], "checkpoint_key_id": r["checkpoint_key_id"],
                "checkpoint": json.loads(r["checkpoint_json"])} for r in checkpoints],
            "verifications": [dict(r) for r in events],
        }
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                               ensure_ascii=True, allow_nan=False).encode("ascii")
        digest = hashlib.sha256(canonical).hexdigest()
        return {"format": payload["format"], "payload": payload,
                "export_sha256": digest, "package_key_id": self._backup_key_id(package_key_id),
                "signature": hmac.new(package_key, canonical, hashlib.sha256).hexdigest()}

    @classmethod
    def verify_consent_recovery_authority_delegation_verification_history_export(
        cls, export, *, package_key, expected_package_key_id, checkpoint_keys,
    ):
        """Offline verification of export integrity, checkpoint signatures, and event-chain continuity."""
        if not isinstance(export, dict) or set(export) != {
            "format", "payload", "export_sha256", "package_key_id", "signature"
        } or export["format"] != "parmar-connect-authority-delegation-verification-history-export-v1":
            raise ValueError("CONNECT delegation verification-history export envelope is invalid.")
        if export["package_key_id"] != cls._backup_key_id(expected_package_key_id):
            raise ValueError("CONNECT delegation verification-history export key ID mismatch.")
        if not isinstance(package_key, bytes) or len(package_key) < 32 or not isinstance(checkpoint_keys, dict):
            raise ValueError("CONNECT delegation verification-history trust keys are invalid.")
        payload = export["payload"]
        if not isinstance(payload, dict) or set(payload) != {"format", "checkpoints", "verifications"} or payload["format"] != export["format"]:
            raise ValueError("CONNECT delegation verification-history payload is invalid.")
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                               ensure_ascii=True, allow_nan=False).encode("ascii")
        digest = hashlib.sha256(canonical).hexdigest()
        if (not hmac.compare_digest(str(export["export_sha256"]), digest)
            or not isinstance(export["signature"], str)
            or not hmac.compare_digest(export["signature"], hmac.new(package_key, canonical, hashlib.sha256).hexdigest())):
            raise ValueError("CONNECT delegation verification-history export signature or digest is invalid.")
        checkpoint_map = {}
        for item in payload["checkpoints"]:
            if not isinstance(item, dict) or set(item) != {"checkpoint_sha256","package_sha256","checkpoint_key_id","checkpoint"}:
                raise ValueError("CONNECT delegation verification-history checkpoint entry is invalid.")
            cp=item["checkpoint"]; key_id=cls._backup_key_id(item["checkpoint_key_id"])
            key=checkpoint_keys.get(key_id)
            if not isinstance(key, bytes) or len(key)<32:
                raise ValueError("CONNECT delegation checkpoint verification key is missing.")
            fields={"format","package_sha256","evidence_sha256","delegation_count","revocation_count","checkpoint_key_id","checkpoint_sha256","signature"}
            if not isinstance(cp,dict) or set(cp)!=fields or cp["checkpoint_key_id"]!=key_id or cp["package_sha256"]!=item["package_sha256"]:
                raise ValueError("CONNECT retained delegation checkpoint binding is invalid.")
            signed_payload={k:cp[k] for k in ("format","package_sha256","evidence_sha256","delegation_count","revocation_count","checkpoint_key_id")}
            signed_bytes=json.dumps(signed_payload,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False).encode("ascii")
            cp_digest=hashlib.sha256(signed_bytes).hexdigest()
            if (not hmac.compare_digest(str(cp["checkpoint_sha256"]),cp_digest)
                or not hmac.compare_digest(str(item["checkpoint_sha256"]),cp_digest)
                or not isinstance(cp["signature"],str)
                or not hmac.compare_digest(cp["signature"],hmac.new(key,signed_bytes,hashlib.sha256).hexdigest())
                or cp_digest in checkpoint_map):
                raise ValueError("CONNECT retained delegation checkpoint signature or digest is invalid.")
            checkpoint_map[cp_digest]=item["package_sha256"]
        previous="0"*64; seen_ids=set()
        for row in payload["verifications"]:
            fields={"verification_id","checkpoint_sha256","package_sha256","verifier_key_id","verified_at","previous_hash","event_hash"}
            if not isinstance(row,dict) or set(row)!=fields or type(row["verification_id"]) is not int or row["verification_id"]<=0 or row["verification_id"] in seen_ids:
                raise ValueError("CONNECT delegation verification event shape or ID is invalid.")
            if row["previous_hash"]!=previous or checkpoint_map.get(row["checkpoint_sha256"])!=row["package_sha256"]:
                raise ValueError("CONNECT delegation verification event prefix or checkpoint binding is invalid.")
            event_fields={k:row[k] for k in ("checkpoint_sha256","package_sha256","verifier_key_id","verified_at","previous_hash")}
            event_bytes=json.dumps(event_fields,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False).encode("ascii")
            expected=hashlib.sha256(event_bytes).hexdigest()
            if not hmac.compare_digest(str(row["event_hash"]),expected):
                raise ValueError("CONNECT delegation verification event hash is invalid.")
            previous=row["event_hash"]; seen_ids.add(row["verification_id"])
        return {"valid":True,"checkpoint_count":len(checkpoint_map),
                "verification_count":len(seen_ids),"head_hash":previous,"export_sha256":digest}

    @classmethod
    def verify_consent_recovery_authority_delegation_verification_history_progression(
        cls, trusted_export, candidate_export, *, package_key, expected_package_key_id,
        checkpoint_keys,
    ):
        trusted=cls.verify_consent_recovery_authority_delegation_verification_history_export(
            trusted_export,package_key=package_key,expected_package_key_id=expected_package_key_id,
            checkpoint_keys=checkpoint_keys)
        candidate=cls.verify_consent_recovery_authority_delegation_verification_history_export(
            candidate_export,package_key=package_key,expected_package_key_id=expected_package_key_id,
            checkpoint_keys=checkpoint_keys)
        old=trusted_export["payload"]["verifications"]
        new=candidate_export["payload"]["verifications"]
        if len(new)<len(old) or new[:len(old)]!=old:
            raise ValueError("CONNECT delegation verification history rollback or fork detected.")
        return {"valid":True,"trusted_count":len(old),"candidate_count":len(new),
                "trusted_head":trusted["head_hash"],"candidate_head":candidate["head_hash"]}


    def retain_consent_recovery_authority_delegation_verification_history_export(
        self, export, *, package_key, expected_package_key_id, checkpoint_keys,
    ):
        """Validate and retain a portable verification-history export in a tamper-evident local registry."""
        verified=self.verify_consent_recovery_authority_delegation_verification_history_export(
            export,package_key=package_key,expected_package_key_id=expected_package_key_id,
            checkpoint_keys=checkpoint_keys)
        canonical=json.dumps(export,sort_keys=True,separators=(",",":"),
                             ensure_ascii=True,allow_nan=False)
        retained_at=datetime.now(timezone.utc).isoformat()
        key_id=self._backup_key_id(expected_package_key_id)
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            existing=db.execute(
                "SELECT export_json FROM connect_authority_delegation_verification_exports WHERE export_sha256=?",
                (verified["export_sha256"],)).fetchone()
            if existing is not None:
                if existing["export_json"]!=canonical:
                    db.rollback()
                    raise sqlite3.IntegrityError("CONNECT verification export digest collision.")
                db.commit()
                return {"retained":True,"idempotent":True,"export_sha256":verified["export_sha256"]}
            previous=db.execute(
                "SELECT event_hash FROM connect_authority_delegation_verification_exports ORDER BY rowid DESC LIMIT 1"
            ).fetchone()
            previous_hash=str(previous["event_hash"]) if previous else "0"*64
            fields={"export_sha256":verified["export_sha256"],"package_key_id":key_id,
                    "retained_at":retained_at,"previous_hash":previous_hash}
            event_hash=hashlib.sha256(json.dumps(fields,sort_keys=True,separators=(",",":"),
                ensure_ascii=True,allow_nan=False).encode("ascii")).hexdigest()
            db.execute("""INSERT INTO connect_authority_delegation_verification_exports
                (export_sha256,package_key_id,export_json,retained_at,previous_hash,event_hash)
                VALUES(?,?,?,?,?,?)""",(verified["export_sha256"],key_id,canonical,retained_at,
                previous_hash,event_hash))
            db.commit()
        return {"retained":True,"idempotent":False,"export_sha256":verified["export_sha256"],
                "event_hash":event_hash}

    def verify_consent_recovery_authority_delegation_verification_export_registry(self):
        with self._connect() as db:
            rows=db.execute("""SELECT export_sha256,package_key_id,export_json,retained_at,
                previous_hash,event_hash FROM connect_authority_delegation_verification_exports
                ORDER BY rowid""").fetchall()
        previous="0"*64
        seen=set()
        for row in rows:
            try:
                envelope=json.loads(row["export_json"])
                payload=envelope["payload"]
                canonical=json.dumps(payload,sort_keys=True,separators=(",",":"),
                    ensure_ascii=True,allow_nan=False).encode("ascii")
                digest=hashlib.sha256(canonical).hexdigest()
            except (TypeError,ValueError,KeyError) as exc:
                raise sqlite3.DatabaseError("CONNECT retained verification export is malformed.") from exc
            if (digest!=row["export_sha256"] or digest in seen
                or envelope.get("export_sha256")!=digest
                or envelope.get("package_key_id")!=row["package_key_id"]
                or row["previous_hash"]!=previous):
                raise sqlite3.DatabaseError("CONNECT verification export registry binding mismatch.")
            fields={"export_sha256":row["export_sha256"],"package_key_id":row["package_key_id"],
                    "retained_at":row["retained_at"],"previous_hash":row["previous_hash"]}
            expected=hashlib.sha256(json.dumps(fields,sort_keys=True,separators=(",",":"),
                ensure_ascii=True,allow_nan=False).encode("ascii")).hexdigest()
            if not hmac.compare_digest(str(row["event_hash"]),expected):
                raise sqlite3.DatabaseError("CONNECT verification export registry hash mismatch.")
            previous=row["event_hash"]; seen.add(digest)
        return {"valid":True,"export_count":len(rows),"head_hash":previous}

    def list_retained_consent_recovery_authority_delegation_verification_exports(self, *, limit=100):
        if type(limit) is not int or not 1<=limit<=500:
            raise ValueError("CONNECT retained verification export limit must be between 1 and 500.")
        self.verify_consent_recovery_authority_delegation_verification_export_registry()
        with self._connect() as db:
            rows=db.execute("""SELECT export_sha256,package_key_id,retained_at,previous_hash,event_hash
                FROM connect_authority_delegation_verification_exports
                ORDER BY rowid DESC LIMIT ?""",(limit,)).fetchall()
        return [dict(row) for row in rows]


    @staticmethod
    def _canonical_authority_delegation_verification_anchor_receipt_payload(receipt):
        fields={"receipt_id","nonce","anchor_key_id","anchor_sequence","checkpoint_sha256",
                "checkpoint_head_hash","checkpoint_export_count","issued_at"}
        if not isinstance(receipt,dict) or set(receipt)!=(fields|{"signature"}):
            raise ValueError("CONNECT delegation verification anchor receipt shape is invalid.")
        payload={key:receipt[key] for key in sorted(fields)}
        if (not isinstance(payload["receipt_id"],str) or not payload["receipt_id"]
            or not isinstance(payload["nonce"],str) or not payload["nonce"]
            or not isinstance(payload["anchor_key_id"],str) or not payload["anchor_key_id"]
            or type(payload["anchor_sequence"]) is not int or payload["anchor_sequence"]<1
            or type(payload["checkpoint_export_count"]) is not int or payload["checkpoint_export_count"]<0
            or not isinstance(payload["checkpoint_sha256"],str) or len(payload["checkpoint_sha256"])!=64
            or not isinstance(payload["checkpoint_head_hash"],str) or len(payload["checkpoint_head_hash"])!=64
            or not isinstance(payload["issued_at"],str) or not payload["issued_at"]):
            raise ValueError("CONNECT delegation verification anchor receipt fields are invalid.")
        return payload

    @classmethod
    def sign_consent_recovery_authority_delegation_verification_anchor_receipt(
        cls, *, receipt_id, nonce, anchor_key_id, anchor_sequence, checkpoint_envelope,
        issued_at, anchor_key,
    ):
        if not isinstance(anchor_key,bytes) or len(anchor_key)<32:
            raise ValueError("CONNECT delegation verification anchor key must be at least 32 bytes.")
        payload={"receipt_id":receipt_id,"nonce":nonce,"anchor_key_id":cls._backup_key_id(anchor_key_id),
            "anchor_sequence":anchor_sequence,"checkpoint_sha256":checkpoint_envelope["checkpoint"]["checkpoint_sha256"],
            "checkpoint_head_hash":checkpoint_envelope["checkpoint"]["head_hash"],
            "checkpoint_export_count":checkpoint_envelope["checkpoint"]["export_count"],"issued_at":issued_at}
        cls._canonical_authority_delegation_verification_anchor_receipt_payload({**payload,"signature":"0"*64})
        canonical=json.dumps(payload,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False).encode("ascii")
        return {**payload,"signature":hmac.new(anchor_key,canonical,hashlib.sha256).hexdigest()}

    @staticmethod
    def _canonical_delegation_verification_anchor_key_rotation_payload(certificate):
        fields={"format","old_key_id","new_key_id","activation_sequence","issued_at"}
        if not isinstance(certificate,dict) or set(certificate)!=(fields|{"old_key_signature","new_key_proof"}):
            raise ValueError("CONNECT anchor key rotation certificate shape is invalid.")
        payload={key:certificate[key] for key in sorted(fields)}
        if (payload["format"]!="parmar-connect-anchor-key-rotation-v1"
            or not isinstance(payload["old_key_id"],str) or not payload["old_key_id"]
            or not isinstance(payload["new_key_id"],str) or not payload["new_key_id"]
            or payload["old_key_id"]==payload["new_key_id"]
            or type(payload["activation_sequence"]) is not int or payload["activation_sequence"]<1
            or not isinstance(payload["issued_at"],str) or not payload["issued_at"]):
            raise ValueError("CONNECT anchor key rotation certificate fields are invalid.")
        for name in ("old_key_signature","new_key_proof"):
            value=certificate[name]
            if not isinstance(value,str) or len(value)!=64 or any(c not in "0123456789abcdef" for c in value):
                raise ValueError("CONNECT anchor key rotation proof encoding is invalid.")
        return payload

    @staticmethod
    def _canonical_delegation_verification_anchor_key_revocation_payload(certificate):
        fields={"format","revoked_key_id","replacement_key_id","recovery_authority_key_id",
            "effective_sequence","issued_at","reason_code"}
        if not isinstance(certificate,dict) or set(certificate)!=(fields|{"recovery_signature","replacement_key_proof"}):
            raise ValueError("CONNECT anchor key revocation certificate shape is invalid.")
        payload={key:certificate[key] for key in sorted(fields)}
        if (payload["format"]!="parmar-connect-anchor-key-revocation-v1"
            or any(not isinstance(payload[k],str) or not payload[k] for k in
                ("revoked_key_id","replacement_key_id","recovery_authority_key_id","issued_at","reason_code"))
            or payload["revoked_key_id"]==payload["replacement_key_id"]
            or type(payload["effective_sequence"]) is not int or payload["effective_sequence"]<1
            or payload["reason_code"] not in {"suspected_compromise","confirmed_compromise","lost_key","retired"}):
            raise ValueError("CONNECT anchor key revocation certificate fields are invalid.")
        for name in ("recovery_signature","replacement_key_proof"):
            value=certificate[name]
            if not isinstance(value,str) or len(value)!=64 or any(c not in "0123456789abcdef" for c in value):
                raise ValueError("CONNECT anchor key revocation proof encoding is invalid.")
        return payload

    @classmethod
    def sign_consent_recovery_authority_delegation_verification_anchor_key_revocation(
        cls, *, revoked_key_id, replacement_key_id, recovery_authority_key_id,
        effective_sequence, issued_at, reason_code, recovery_authority_key, replacement_key,
    ):
        """Create offline compromise-recovery evidence without requiring the revoked key."""
        if (not isinstance(recovery_authority_key,bytes) or len(recovery_authority_key)<32
            or not isinstance(replacement_key,bytes) or len(replacement_key)<32):
            raise ValueError("CONNECT anchor revocation requires recovery-authority and replacement keys.")
        payload={"format":"parmar-connect-anchor-key-revocation-v1",
            "revoked_key_id":cls._backup_key_id(revoked_key_id),
            "replacement_key_id":cls._backup_key_id(replacement_key_id),
            "recovery_authority_key_id":cls._backup_key_id(recovery_authority_key_id),
            "effective_sequence":effective_sequence,"issued_at":issued_at,"reason_code":reason_code}
        if (payload["revoked_key_id"]==payload["replacement_key_id"]
            or type(effective_sequence) is not int or effective_sequence<1
            or reason_code not in {"suspected_compromise","confirmed_compromise","lost_key","retired"}
            or not isinstance(issued_at,str) or not issued_at):
            raise ValueError("CONNECT anchor revocation identity, sequence, reason, or timestamp is invalid.")
        canonical=json.dumps(payload,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False).encode("ascii")
        return {**payload,
            "recovery_signature":hmac.new(recovery_authority_key,b"PARMAR-CONNECT-ANCHOR-REVOCATION\0"+canonical,hashlib.sha256).hexdigest(),
            "replacement_key_proof":hmac.new(replacement_key,b"PARMAR-CONNECT-ANCHOR-REVOCATION-POP\0"+canonical,hashlib.sha256).hexdigest()}

    @classmethod
    def verify_consent_recovery_authority_delegation_verification_anchor_key_revocation(
        cls, certificate, *, recovery_authority_key, replacement_key,
        expected_revoked_key_id, expected_replacement_key_id, expected_recovery_authority_key_id,
        minimum_effective_sequence=None,
    ):
        payload=cls._canonical_delegation_verification_anchor_key_revocation_payload(certificate)
        if (payload["revoked_key_id"]!=cls._backup_key_id(expected_revoked_key_id)
            or payload["replacement_key_id"]!=cls._backup_key_id(expected_replacement_key_id)
            or payload["recovery_authority_key_id"]!=cls._backup_key_id(expected_recovery_authority_key_id)
            or (minimum_effective_sequence is not None
                and payload["effective_sequence"]<minimum_effective_sequence)):
            raise ValueError("CONNECT anchor revocation trust identity or effective sequence is invalid.")
        if (not isinstance(recovery_authority_key,bytes) or len(recovery_authority_key)<32
            or not isinstance(replacement_key,bytes) or len(replacement_key)<32):
            raise ValueError("CONNECT anchor revocation requires both caller-held recovery keys.")
        canonical=json.dumps(payload,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False).encode("ascii")
        expected_recovery=hmac.new(recovery_authority_key,b"PARMAR-CONNECT-ANCHOR-REVOCATION\0"+canonical,hashlib.sha256).hexdigest()
        expected_replacement=hmac.new(replacement_key,b"PARMAR-CONNECT-ANCHOR-REVOCATION-POP\0"+canonical,hashlib.sha256).hexdigest()
        if (not hmac.compare_digest(certificate["recovery_signature"],expected_recovery)
            or not hmac.compare_digest(certificate["replacement_key_proof"],expected_replacement)):
            raise ValueError("CONNECT anchor revocation recovery authorization or replacement proof is invalid.")
        return {"valid":True,"revoked_key_id":payload["revoked_key_id"],
            "replacement_key_id":payload["replacement_key_id"],
            "recovery_authority_key_id":payload["recovery_authority_key_id"],
            "effective_sequence":payload["effective_sequence"],"reason_code":payload["reason_code"]}

    @staticmethod
    def _canonical_anchor_revocation_history_payload(value):
        return json.dumps(value, sort_keys=True, separators=(",", ":"),
                          ensure_ascii=True, allow_nan=False).encode("ascii")

    def retain_consent_recovery_authority_delegation_verification_anchor_key_revocation(
        self, certificate, *, recovery_authority_key, replacement_key,
        expected_revoked_key_id, expected_replacement_key_id,
        expected_recovery_authority_key_id, minimum_effective_sequence=None,
    ):
        """Verify and retain offline anchor revocation evidence in a local hash chain."""
        verified = self.verify_consent_recovery_authority_delegation_verification_anchor_key_revocation(
            certificate, recovery_authority_key=recovery_authority_key,
            replacement_key=replacement_key,
            expected_revoked_key_id=expected_revoked_key_id,
            expected_replacement_key_id=expected_replacement_key_id,
            expected_recovery_authority_key_id=expected_recovery_authority_key_id,
            minimum_effective_sequence=minimum_effective_sequence,
        )
        canonical = self._canonical_anchor_revocation_history_payload(certificate)
        digest = hashlib.sha256(canonical).hexdigest()
        with self._connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS connect_anchor_key_revocation_history (
                event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                certificate_sha256 TEXT NOT NULL UNIQUE,
                revoked_key_id TEXT NOT NULL UNIQUE,
                replacement_key_id TEXT NOT NULL UNIQUE,
                recovery_authority_key_id TEXT NOT NULL,
                effective_sequence INTEGER NOT NULL CHECK(effective_sequence > 0),
                certificate_json TEXT NOT NULL,
                retained_at TEXT NOT NULL,
                previous_hash TEXT NOT NULL,
                event_hash TEXT NOT NULL UNIQUE
            )""")
            existing = db.execute(
                "SELECT certificate_json FROM connect_anchor_key_revocation_history WHERE certificate_sha256=?",
                (digest,),
            ).fetchone()
            if existing:
                if existing["certificate_json"] != canonical.decode("ascii"):
                    raise ValueError("CONNECT anchor revocation digest collision detected.")
                return {"verified": True, "idempotent": True, "certificate_sha256": digest}
            conflict = db.execute(
                "SELECT certificate_sha256 FROM connect_anchor_key_revocation_history "
                "WHERE revoked_key_id=? OR replacement_key_id=?",
                (verified["revoked_key_id"], verified["replacement_key_id"]),
            ).fetchone()
            if conflict:
                raise ValueError("CONNECT duplicate revoked or replacement key identity detected.")
            previous = db.execute(
                "SELECT event_hash FROM connect_anchor_key_revocation_history ORDER BY event_id DESC LIMIT 1"
            ).fetchone()
            previous_hash = previous["event_hash"] if previous else "0" * 64
            prior = db.execute(
                "SELECT effective_sequence FROM connect_anchor_key_revocation_history "
                "WHERE recovery_authority_key_id=? ORDER BY event_id DESC LIMIT 1",
                (verified["recovery_authority_key_id"],),
            ).fetchone()
            if prior and verified["effective_sequence"] <= prior["effective_sequence"]:
                raise ValueError("CONNECT anchor revocation sequence rollback or replay detected.")
            retained_at = datetime.now(timezone.utc).isoformat()
            event = {
                "certificate_sha256": digest, "revoked_key_id": verified["revoked_key_id"],
                "replacement_key_id": verified["replacement_key_id"],
                "recovery_authority_key_id": verified["recovery_authority_key_id"],
                "effective_sequence": verified["effective_sequence"],
                "retained_at": retained_at, "previous_hash": previous_hash,
            }
            event_hash = hashlib.sha256(self._canonical_anchor_revocation_history_payload(event)).hexdigest()
            db.execute("""INSERT INTO connect_anchor_key_revocation_history
                (certificate_sha256, revoked_key_id, replacement_key_id,
                 recovery_authority_key_id, effective_sequence, certificate_json,
                 retained_at, previous_hash, event_hash)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (digest, verified["revoked_key_id"], verified["replacement_key_id"],
                 verified["recovery_authority_key_id"], verified["effective_sequence"],
                 canonical.decode("ascii"), retained_at, previous_hash, event_hash))
        return {"verified": True, "idempotent": False, "certificate_sha256": digest,
                "event_hash": event_hash}

    def verify_consent_recovery_authority_delegation_verification_anchor_key_revocation_history(
        self, *, recovery_authority_keys, replacement_keys,
    ):
        """Verify signatures, unique identities, monotonic authority sequences and the local event chain."""
        with self._connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS connect_anchor_key_revocation_history (
                event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                certificate_sha256 TEXT NOT NULL UNIQUE,
                revoked_key_id TEXT NOT NULL UNIQUE,
                replacement_key_id TEXT NOT NULL UNIQUE,
                recovery_authority_key_id TEXT NOT NULL,
                effective_sequence INTEGER NOT NULL CHECK(effective_sequence > 0),
                certificate_json TEXT NOT NULL,
                retained_at TEXT NOT NULL,
                previous_hash TEXT NOT NULL,
                event_hash TEXT NOT NULL UNIQUE
            )""")
            rows = db.execute("SELECT * FROM connect_anchor_key_revocation_history ORDER BY event_id").fetchall()
        previous_hash = "0" * 64
        seen_revoked, seen_replacements, last_sequence = set(), set(), {}
        for row in rows:
            cert = json.loads(row["certificate_json"])
            authority_id = cert.get("recovery_authority_key_id")
            revoked_id, replacement_id = cert.get("revoked_key_id"), cert.get("replacement_key_id")
            authority_key = recovery_authority_keys.get(authority_id)
            replacement_key = replacement_keys.get(replacement_id)
            self.verify_consent_recovery_authority_delegation_verification_anchor_key_revocation(
                cert, recovery_authority_key=authority_key, replacement_key=replacement_key,
                expected_revoked_key_id=revoked_id, expected_replacement_key_id=replacement_id,
                expected_recovery_authority_key_id=authority_id,
            )
            if revoked_id in seen_revoked or replacement_id in seen_replacements:
                raise ValueError("CONNECT anchor revocation history contains duplicate key identities.")
            if authority_id in last_sequence and cert["effective_sequence"] <= last_sequence[authority_id]:
                raise ValueError("CONNECT anchor revocation history sequence rollback detected.")
            if row["previous_hash"] != previous_hash:
                raise ValueError("CONNECT anchor revocation history chain link mismatch.")
            event = {
                "certificate_sha256": row["certificate_sha256"], "revoked_key_id": revoked_id,
                "replacement_key_id": replacement_id, "recovery_authority_key_id": authority_id,
                "effective_sequence": cert["effective_sequence"], "retained_at": row["retained_at"],
                "previous_hash": previous_hash,
            }
            digest = hashlib.sha256(self._canonical_anchor_revocation_history_payload(cert)).hexdigest()
            event_hash = hashlib.sha256(self._canonical_anchor_revocation_history_payload(event)).hexdigest()
            if (digest != row["certificate_sha256"] or row["effective_sequence"] != cert["effective_sequence"]
                or row["revoked_key_id"] != revoked_id
                or row["replacement_key_id"] != replacement_id
                or row["recovery_authority_key_id"] != authority_id
                or event_hash != row["event_hash"]):
                raise ValueError("CONNECT anchor revocation history evidence or event digest mismatch.")
            seen_revoked.add(revoked_id)
            seen_replacements.add(replacement_id)
            last_sequence[authority_id] = cert["effective_sequence"]
            previous_hash = event_hash
        return {"verified": True, "revocation_count": len(rows), "head_hash": previous_hash}

    def list_consent_recovery_authority_delegation_verification_anchor_key_revocations(
        self, *, limit=100, recovery_authority_keys, replacement_keys,
    ):
        if type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError("CONNECT anchor revocation history limit must be between 1 and 500.")
        self.verify_consent_recovery_authority_delegation_verification_anchor_key_revocation_history(
            recovery_authority_keys=recovery_authority_keys, replacement_keys=replacement_keys)
        with self._connect() as db:
            rows = db.execute("""SELECT certificate_sha256, revoked_key_id, replacement_key_id,
                recovery_authority_key_id, effective_sequence, retained_at, previous_hash, event_hash
                FROM connect_anchor_key_revocation_history ORDER BY event_id DESC LIMIT ?""",
                (limit,)).fetchall()
        return [dict(row) for row in rows]

    def export_consent_recovery_authority_delegation_verification_anchor_key_revocations(
        self, *, recovery_authority_keys, replacement_keys, package_key, package_key_id,
    ):
        if not isinstance(package_key, bytes) or len(package_key) < 32:
            raise ValueError("CONNECT revocation export package key must be at least 32 bytes.")
        safe_key_id = self._backup_key_id(package_key_id)
        verified = self.verify_consent_recovery_authority_delegation_verification_anchor_key_revocation_history(
            recovery_authority_keys=recovery_authority_keys, replacement_keys=replacement_keys)
        with self._connect() as db:
            rows = db.execute("SELECT * FROM connect_anchor_key_revocation_history ORDER BY event_id").fetchall()
        records = [{"certificate": json.loads(row["certificate_json"]),
                    "certificate_sha256": row["certificate_sha256"],
                    "retained_at": row["retained_at"], "previous_hash": row["previous_hash"],
                    "event_hash": row["event_hash"]} for row in rows]
        payload = {"format": "parmar-connect-anchor-revocation-history-export-v1",
                   "revocation_count": len(records), "head_hash": verified["head_hash"],
                   "revocations": records, "package_key_id": safe_key_id}
        canonical = self._canonical_anchor_revocation_history_payload(payload)
        digest = hashlib.sha256(canonical).hexdigest()
        signature = hmac.new(package_key, b"PARMAR-CONNECT-ANCHOR-REVOCATION-EXPORT\0" + canonical,
                             hashlib.sha256).hexdigest()
        return {**payload, "package_sha256": digest, "package_signature": signature}

    @classmethod
    def verify_consent_recovery_authority_delegation_verification_anchor_key_revocation_export(
        cls, package, *, recovery_authority_keys, replacement_keys, package_key,
        expected_package_key_id,
    ):
        required = {"format", "revocation_count", "head_hash", "revocations",
                    "package_key_id", "package_sha256", "package_signature"}
        if not isinstance(package, dict) or set(package) != required:
            raise ValueError("CONNECT anchor revocation export envelope shape is invalid.")
        payload = {key: package[key] for key in required - {"package_sha256", "package_signature"}}
        if (payload["format"] != "parmar-connect-anchor-revocation-history-export-v1"
            or payload["package_key_id"] != cls._backup_key_id(expected_package_key_id)
            or type(payload["revocation_count"]) is not int
            or not isinstance(payload["revocations"], list)
            or payload["revocation_count"] != len(payload["revocations"])
            or not isinstance(package["package_sha256"], str)
            or not isinstance(package["package_signature"], str)
            or not isinstance(package_key, bytes) or len(package_key) < 32):
            raise ValueError("CONNECT anchor revocation export metadata or trust key is invalid.")
        canonical = cls._canonical_anchor_revocation_history_payload(payload)
        digest = hashlib.sha256(canonical).hexdigest()
        signature = hmac.new(package_key, b"PARMAR-CONNECT-ANCHOR-REVOCATION-EXPORT\0" + canonical,
                             hashlib.sha256).hexdigest()
        if not hmac.compare_digest(digest, package["package_sha256"]) or not hmac.compare_digest(
            signature, package["package_signature"]):
            raise ValueError("CONNECT anchor revocation export digest or signature is invalid.")
        previous_hash = "0" * 64
        seen_revoked, seen_replacements, last_sequence = set(), set(), {}
        for item in payload["revocations"]:
            if not isinstance(item, dict) or set(item) != {
                "certificate", "certificate_sha256", "retained_at", "previous_hash", "event_hash"
            }:
                raise ValueError("CONNECT anchor revocation export record shape is invalid.")
            cert = item["certificate"]
            revoked_id, replacement_id, authority_id = (
                cert.get("revoked_key_id"), cert.get("replacement_key_id"),
                cert.get("recovery_authority_key_id"))
            cls.verify_consent_recovery_authority_delegation_verification_anchor_key_revocation(
                cert, recovery_authority_key=recovery_authority_keys.get(authority_id),
                replacement_key=replacement_keys.get(replacement_id),
                expected_revoked_key_id=revoked_id, expected_replacement_key_id=replacement_id,
                expected_recovery_authority_key_id=authority_id)
            if revoked_id in seen_revoked or replacement_id in seen_replacements:
                raise ValueError("CONNECT anchor revocation export duplicate key identity detected.")
            if authority_id in last_sequence and cert["effective_sequence"] <= last_sequence[authority_id]:
                raise ValueError("CONNECT anchor revocation export sequence rollback detected.")
            if item["previous_hash"] != previous_hash:
                raise ValueError("CONNECT anchor revocation export chain link mismatch.")
            cert_digest = hashlib.sha256(cls._canonical_anchor_revocation_history_payload(cert)).hexdigest()
            event = {"certificate_sha256": cert_digest, "revoked_key_id": revoked_id,
                     "replacement_key_id": replacement_id, "recovery_authority_key_id": authority_id,
                     "effective_sequence": cert["effective_sequence"], "retained_at": item["retained_at"],
                     "previous_hash": previous_hash}
            event_hash = hashlib.sha256(cls._canonical_anchor_revocation_history_payload(event)).hexdigest()
            if cert_digest != item["certificate_sha256"] or event_hash != item["event_hash"]:
                raise ValueError("CONNECT anchor revocation export event evidence mismatch.")
            seen_revoked.add(revoked_id)
            seen_replacements.add(replacement_id)
            last_sequence[authority_id] = cert["effective_sequence"]
            previous_hash = event_hash
        if previous_hash != payload["head_hash"]:
            raise ValueError("CONNECT anchor revocation export head hash mismatch.")
        return {"verified": True, "revocation_count": len(payload["revocations"]), "head_hash": previous_hash}

    @classmethod
    def verify_consent_recovery_authority_delegation_verification_anchor_key_revocation_export_progression(
        cls, trusted_package, candidate_package, **trust,
    ):
        trusted = cls.verify_consent_recovery_authority_delegation_verification_anchor_key_revocation_export(
            trusted_package, **trust)
        candidate = cls.verify_consent_recovery_authority_delegation_verification_anchor_key_revocation_export(
            candidate_package, **trust)
        old, new = trusted_package["revocations"], candidate_package["revocations"]
        if len(new) < len(old):
            raise ValueError("CONNECT anchor revocation export rollback detected.")
        for index, record in enumerate(old):
            if record != new[index]:
                raise ValueError("CONNECT anchor revocation export trusted prefix fork detected.")
        return {"verified": True, "trusted_count": trusted["revocation_count"],
                "candidate_count": candidate["revocation_count"], "rollback": False}

    @classmethod
    def sign_consent_recovery_authority_delegation_verification_anchor_key_rotation(
        cls, *, old_key_id, new_key_id, activation_sequence, issued_at, old_key, new_key,
    ):
        """Create a dual-proof offline anchor-key successor certificate."""
        if (not isinstance(old_key,bytes) or len(old_key)<32
            or not isinstance(new_key,bytes) or len(new_key)<32):
            raise ValueError("CONNECT anchor rotation keys must each be at least 32 bytes.")
        payload={"format":"parmar-connect-anchor-key-rotation-v1",
            "old_key_id":cls._backup_key_id(old_key_id),"new_key_id":cls._backup_key_id(new_key_id),
            "activation_sequence":activation_sequence,"issued_at":issued_at}
        if payload["old_key_id"]==payload["new_key_id"] or type(activation_sequence) is not int or activation_sequence<1:
            raise ValueError("CONNECT anchor key rotation identity or activation sequence is invalid.")
        canonical=json.dumps(payload,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False).encode("ascii")
        return {**payload,
            "old_key_signature":hmac.new(old_key,b"PARMAR-CONNECT-ANCHOR-ROTATION-AUTH\0"+canonical,hashlib.sha256).hexdigest(),
            "new_key_proof":hmac.new(new_key,b"PARMAR-CONNECT-ANCHOR-ROTATION-POP\0"+canonical,hashlib.sha256).hexdigest()}

    @classmethod
    def verify_consent_recovery_authority_delegation_verification_anchor_key_rotation(
        cls, certificate, *, old_key, new_key, expected_old_key_id, expected_new_key_id,
        expected_activation_sequence=None,
    ):
        payload=cls._canonical_delegation_verification_anchor_key_rotation_payload(certificate)
        if (payload["old_key_id"]!=cls._backup_key_id(expected_old_key_id)
            or payload["new_key_id"]!=cls._backup_key_id(expected_new_key_id)
            or (expected_activation_sequence is not None
                and payload["activation_sequence"]!=expected_activation_sequence)):
            raise ValueError("CONNECT anchor key rotation trust identity or cutover is invalid.")
        if (not isinstance(old_key,bytes) or len(old_key)<32
            or not isinstance(new_key,bytes) or len(new_key)<32):
            raise ValueError("CONNECT anchor key rotation requires both caller-held keys.")
        canonical=json.dumps(payload,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False).encode("ascii")
        old_expected=hmac.new(old_key,b"PARMAR-CONNECT-ANCHOR-ROTATION-AUTH\0"+canonical,hashlib.sha256).hexdigest()
        new_expected=hmac.new(new_key,b"PARMAR-CONNECT-ANCHOR-ROTATION-POP\0"+canonical,hashlib.sha256).hexdigest()
        if (not hmac.compare_digest(certificate["old_key_signature"],old_expected)
            or not hmac.compare_digest(certificate["new_key_proof"],new_expected)):
            raise ValueError("CONNECT anchor key rotation authorization or proof of possession is invalid.")
        return {"valid":True,"old_key_id":payload["old_key_id"],"new_key_id":payload["new_key_id"],
            "activation_sequence":payload["activation_sequence"],"issued_at":payload["issued_at"]}

    @classmethod
    def verify_consent_recovery_authority_delegation_verification_anchor_receipt_export_with_trust_history(
        cls, export, *, trusted_initial_key_id, anchor_keys, rotations, revocations,
        recovery_authority_keys, checkpoint_keys, package_key, expected_package_key_id,
    ):
        """Verify portable receipts against explicit rotation and independent revocation evidence.

        A key is valid from its rotation activation sequence until the next rotation
        cutover. A revocation is inclusive: receipts using the revoked key at or
        after its effective sequence are rejected. This function verifies evidence;
        it does not activate keys or mutate the registry.
        """
        base = cls.verify_consent_recovery_authority_delegation_verification_anchor_receipt_export(
            export, anchor_keys=anchor_keys, checkpoint_keys=checkpoint_keys,
            package_key=package_key, expected_package_key_id=expected_package_key_id)
        if not isinstance(revocations, list) or not isinstance(recovery_authority_keys, dict):
            raise ValueError("CONNECT anchor trust history inputs are invalid.")
        rotation_result = cls.verify_consent_recovery_authority_delegation_verification_anchor_key_rotation_chain(
            rotations, trusted_initial_key_id=trusted_initial_key_id, trusted_keys=anchor_keys)
        initial_id = cls._backup_key_id(trusted_initial_key_id)
        timeline = [(initial_id, 1)]
        timeline.extend((item["new_key_id"], item["activation_sequence"])
                        for item in rotation_result["timeline"])
        starts = {key_id: sequence for key_id, sequence in timeline}
        if len(starts) != len(timeline):
            raise ValueError("CONNECT anchor trust history reuses a key identity.")
        verified_revocations = []
        revoked_ids = set()
        replacement_ids = set()
        last_authority_sequence = {}
        for certificate in revocations:
            payload = cls._canonical_delegation_verification_anchor_key_revocation_payload(certificate)
            revoked_id = payload["revoked_key_id"]
            replacement_id = payload["replacement_key_id"]
            authority_id = payload["recovery_authority_key_id"]
            if revoked_id in revoked_ids or replacement_id in replacement_ids:
                raise ValueError("CONNECT anchor trust history contains duplicate revocation identities.")
            cls.verify_consent_recovery_authority_delegation_verification_anchor_key_revocation(
                certificate,
                recovery_authority_key=recovery_authority_keys.get(authority_id),
                replacement_key=anchor_keys.get(replacement_id),
                expected_revoked_key_id=revoked_id,
                expected_replacement_key_id=replacement_id,
                expected_recovery_authority_key_id=authority_id)
            if revoked_id not in starts:
                raise ValueError("CONNECT revocation targets a key outside the trusted rotation history.")
            if payload["effective_sequence"] < starts[revoked_id]:
                raise ValueError("CONNECT revocation predates the revoked key's trusted activation.")
            prior_sequence = last_authority_sequence.get(authority_id, 0)
            if payload["effective_sequence"] <= prior_sequence:
                raise ValueError("CONNECT revocation trust history sequence rollback detected.")
            last_authority_sequence[authority_id] = payload["effective_sequence"]
            revoked_ids.add(revoked_id)
            replacement_ids.add(replacement_id)
            verified_revocations.append(payload)
        revocations_by_key = {}
        for item in verified_revocations:
            revocations_by_key.setdefault(item["revoked_key_id"], []).append(item)
        records = export["payload"]["receipts"]
        for record in records:
            receipt = record["receipt"]
            fields = cls._canonical_authority_delegation_verification_anchor_receipt_payload(receipt)
            key_id = fields["anchor_key_id"]
            sequence = fields["anchor_sequence"]
            if key_id not in starts:
                raise ValueError("CONNECT anchor receipt uses a key outside the trusted rotation history.")
            next_cutovers = [start for candidate, start in timeline if start > starts[key_id]]
            if sequence < starts[key_id] or (next_cutovers and sequence >= min(next_cutovers)):
                raise ValueError("CONNECT anchor receipt sequence is outside its key's authorized rotation interval.")
            for revocation in revocations_by_key.get(key_id, []):
                if sequence >= revocation["effective_sequence"]:
                    raise ValueError("CONNECT anchor receipt uses a revoked key at or after its effective sequence.")
        return {**base, "trust_history_verified": True,
                "rotation_count": rotation_result["rotation_count"],
                "revocation_count": len(verified_revocations)}

    @staticmethod
    def _anchor_trust_policy_descriptor():
        return {
            "policy_id": "parmar-anchor-trust-strict",
            "version": "1.0.0",
            "rules": [
                "require-valid-package-signature",
                "require-valid-receipt-and-checkpoint-signatures",
                "require-trusted-rotation-chain",
                "enforce-rotation-activation-and-cutover",
                "require-independent-revocation-authority",
                "reject-revoked-key-at-or-after-effective-sequence",
                "fail-closed-on-missing-or-invalid-evidence",
            ],
        }

    @staticmethod
    def _canonical_anchor_trust_decision_payload(record):
        fields = {"format", "decision_id", "policy_id", "policy_version", "policy_ruleset_sha256", "decision_key_id",
                  "decision_sequence", "issued_at", "outcome", "reason_code",
                  "receipt_export_sha256", "rotation_evidence_sha256",
                  "revocation_evidence_sha256", "receipt_count",
                  "rotation_count", "revocation_count"}
        if not isinstance(record, dict) or set(record) != fields | {"signature"}:
            raise ValueError("CONNECT anchor trust decision record shape is invalid.")
        payload = {key: record[key] for key in sorted(fields)}
        if (payload["format"] != "parmar-connect-anchor-trust-decision-v1"
            or any(not isinstance(payload[k], str) or not payload[k] for k in
                   ("decision_id", "policy_id", "policy_version", "decision_key_id", "issued_at", "outcome", "reason_code"))
            or payload["outcome"] not in {"allow", "deny"}
            or type(payload["decision_sequence"]) is not int or payload["decision_sequence"] < 1
            or any(type(payload[k]) is not int or payload[k] < 0 for k in
                   ("receipt_count", "rotation_count", "revocation_count"))
            or any(not isinstance(payload[k], str) or len(payload[k]) != 64
                   or any(c not in "0123456789abcdef" for c in payload[k])
                   for k in ("receipt_export_sha256", "rotation_evidence_sha256", "revocation_evidence_sha256", "policy_ruleset_sha256"))):
            raise ValueError("CONNECT anchor trust decision record fields are invalid.")
        signature = record["signature"]
        if not isinstance(signature, str) or len(signature) != 64 or any(c not in "0123456789abcdef" for c in signature):
            raise ValueError("CONNECT anchor trust decision signature encoding is invalid.")
        return payload

    @classmethod
    def verify_consent_recovery_authority_delegation_verification_anchor_trust_decision(
        cls, record, *, decision_key, expected_decision_key_id,
    ):
        payload = cls._canonical_anchor_trust_decision_payload(record)
        if payload["decision_key_id"] != cls._backup_key_id(expected_decision_key_id):
            raise ValueError("CONNECT anchor trust decision signer identity mismatch.")
        if not isinstance(decision_key, bytes) or len(decision_key) < 32:
            raise ValueError("CONNECT anchor trust decision requires its caller-held signing key.")
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                               ensure_ascii=True, allow_nan=False).encode("ascii")
        expected = hmac.new(decision_key, b"PARMAR-CONNECT-ANCHOR-TRUST-DECISION\\0" + canonical,
                            hashlib.sha256).hexdigest()
        if not hmac.compare_digest(record["signature"], expected):
            raise ValueError("CONNECT anchor trust decision signature is invalid.")
        return {"verified": True, "outcome": payload["outcome"],
                "reason_code": payload["reason_code"], "decision_id": payload["decision_id"]}

    def evaluate_and_retain_consent_recovery_authority_delegation_verification_anchor_trust_decision(
        self, export, *, trusted_initial_key_id, anchor_keys, rotations, revocations,
        recovery_authority_keys, checkpoint_keys, package_key, expected_package_key_id,
        decision_id, policy_id, decision_key_id, decision_sequence, issued_at, decision_key, policy_version="1.0.0",
    ):
        """Evaluate portable anchor evidence and retain a signed allow/deny audit record."""
        if not isinstance(decision_key, bytes) or len(decision_key) < 32:
            raise ValueError("CONNECT anchor trust decision requires a caller-held signing key.")
        safe_decision_id = self._backup_key_id(decision_id)
        safe_policy_id = self._backup_key_id(policy_id)
        safe_decision_key_id = self._backup_key_id(decision_key_id)
        policy_descriptor = self._anchor_trust_policy_descriptor()
        if policy_version != policy_descriptor["version"]:
            raise ValueError("CONNECT anchor trust policy version is unsupported.")
        policy_ruleset_sha256 = hashlib.sha256(json.dumps(
            policy_descriptor, sort_keys=True, separators=(",", ":"),
            ensure_ascii=True, allow_nan=False).encode("ascii")).hexdigest()
        if type(decision_sequence) is not int or decision_sequence < 1 or not isinstance(issued_at, str) or not issued_at:
            raise ValueError("CONNECT anchor trust decision sequence or timestamp is invalid.")
        receipt_digest = hashlib.sha256(json.dumps(export, sort_keys=True, separators=(",", ":"),
                                                     ensure_ascii=True, allow_nan=False).encode("ascii")).hexdigest()
        rotation_digest = hashlib.sha256(json.dumps(rotations, sort_keys=True, separators=(",", ":"),
                                                     ensure_ascii=True, allow_nan=False).encode("ascii")).hexdigest()
        revocation_digest = hashlib.sha256(json.dumps(revocations, sort_keys=True, separators=(",", ":"),
                                                       ensure_ascii=True, allow_nan=False).encode("ascii")).hexdigest()
        evidence_snapshot = {
            "format": "parmar-connect-anchor-trust-evidence-v1",
            "trusted_initial_key_id": self._backup_key_id(trusted_initial_key_id),
            "expected_package_key_id": self._backup_key_id(expected_package_key_id),
            "export": export, "rotations": rotations, "revocations": revocations,
        }
        evidence_json = json.dumps(evidence_snapshot, sort_keys=True, separators=(",", ":"),
                                   ensure_ascii=True, allow_nan=False)
        outcome, reason_code = "allow", "trust_evidence_verified"
        counts = {"receipt_count": 0, "rotation_count": 0, "revocation_count": 0}
        try:
            result = self.verify_consent_recovery_authority_delegation_verification_anchor_receipt_export_with_trust_history(
                export, trusted_initial_key_id=trusted_initial_key_id, anchor_keys=anchor_keys,
                rotations=rotations, revocations=revocations,
                recovery_authority_keys=recovery_authority_keys, checkpoint_keys=checkpoint_keys,
                package_key=package_key, expected_package_key_id=expected_package_key_id)
            counts = {"receipt_count": result["receipt_count"],
                      "rotation_count": result["rotation_count"],
                      "revocation_count": result["revocation_count"]}
        except (ValueError, KeyError, TypeError):
            outcome, reason_code = "deny", "trust_evidence_verification_failed"
        payload = {
            "format": "parmar-connect-anchor-trust-decision-v1",
            "decision_id": safe_decision_id, "policy_id": safe_policy_id,
            "policy_version": policy_version, "policy_ruleset_sha256": policy_ruleset_sha256,
            "decision_key_id": safe_decision_key_id, "decision_sequence": decision_sequence,
            "issued_at": issued_at, "outcome": outcome, "reason_code": reason_code,
            "receipt_export_sha256": receipt_digest,
            "rotation_evidence_sha256": rotation_digest,
            "revocation_evidence_sha256": revocation_digest, **counts,
        }
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                               ensure_ascii=True, allow_nan=False).encode("ascii")
        record = {**payload, "signature": hmac.new(
            decision_key, b"PARMAR-CONNECT-ANCHOR-TRUST-DECISION\\0" + canonical,
            hashlib.sha256).hexdigest()}
        self._canonical_anchor_trust_decision_payload(record)
        with self._connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS connect_anchor_trust_decision_records (
                event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                decision_id TEXT NOT NULL UNIQUE,
                decision_key_id TEXT NOT NULL,
                decision_sequence INTEGER NOT NULL CHECK(decision_sequence > 0),
                record_json TEXT NOT NULL,
                evidence_json TEXT,
                previous_hash TEXT NOT NULL,
                event_hash TEXT NOT NULL UNIQUE
            )""")
            columns = {row["name"] for row in db.execute(
                "PRAGMA table_info(connect_anchor_trust_decision_records)").fetchall()}
            if "evidence_json" not in columns:
                db.execute("ALTER TABLE connect_anchor_trust_decision_records ADD COLUMN evidence_json TEXT")
            db.execute("BEGIN IMMEDIATE")
            prior = db.execute("SELECT decision_sequence FROM connect_anchor_trust_decision_records "
                               "WHERE decision_key_id=? ORDER BY event_id DESC LIMIT 1",
                               (safe_decision_key_id,)).fetchone()
            if prior and decision_sequence <= prior["decision_sequence"]:
                db.rollback()
                raise ValueError("CONNECT anchor trust decision sequence rollback or replay detected.")
            previous = db.execute("SELECT event_hash FROM connect_anchor_trust_decision_records "
                                  "ORDER BY event_id DESC LIMIT 1").fetchone()
            previous_hash = previous["event_hash"] if previous else "0" * 64
            record_json = json.dumps(record, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=True, allow_nan=False)
            event = {"decision_id": safe_decision_id, "decision_key_id": safe_decision_key_id,
                     "decision_sequence": decision_sequence,
                     "record_sha256": hashlib.sha256(record_json.encode("ascii")).hexdigest(),
                     "previous_hash": previous_hash}
            event_hash = hashlib.sha256(json.dumps(event, sort_keys=True, separators=(",", ":"),
                                                   ensure_ascii=True, allow_nan=False).encode("ascii")).hexdigest()
            db.execute("""INSERT INTO connect_anchor_trust_decision_records
                (decision_id, decision_key_id, decision_sequence, record_json, evidence_json, previous_hash, event_hash)
                VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (safe_decision_id, safe_decision_key_id, decision_sequence,
                 record_json, evidence_json, previous_hash, event_hash))
            db.commit()
        return {"decision": record, "event_hash": event_hash, "retained": True}

    def verify_consent_recovery_authority_delegation_verification_anchor_trust_decision_history(
        self, *, decision_keys,
    ):
        if not isinstance(decision_keys, dict):
            raise ValueError("CONNECT anchor trust decision key map is invalid.")
        with self._connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS connect_anchor_trust_decision_records (
                event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                decision_id TEXT NOT NULL UNIQUE,
                decision_key_id TEXT NOT NULL,
                decision_sequence INTEGER NOT NULL CHECK(decision_sequence > 0),
                record_json TEXT NOT NULL,
                evidence_json TEXT,
                previous_hash TEXT NOT NULL,
                event_hash TEXT NOT NULL UNIQUE
            )""")
            columns = {row["name"] for row in db.execute(
                "PRAGMA table_info(connect_anchor_trust_decision_records)").fetchall()}
            if "evidence_json" not in columns:
                db.execute("ALTER TABLE connect_anchor_trust_decision_records ADD COLUMN evidence_json TEXT")
            rows = db.execute("SELECT * FROM connect_anchor_trust_decision_records ORDER BY event_id").fetchall()
        previous_hash = "0" * 64
        last_sequences, last_issued_at, seen_ids = {}, {}, set()
        for row in rows:
            record = json.loads(row["record_json"])
            key_id = record["decision_key_id"]
            self.verify_consent_recovery_authority_delegation_verification_anchor_trust_decision(
                record, decision_key=decision_keys.get(key_id), expected_decision_key_id=key_id)
            if (record["decision_id"] in seen_ids
                or record["decision_sequence"] <= last_sequences.get(key_id, 0)
                or row["decision_id"] != record["decision_id"]
                or row["decision_key_id"] != key_id
                or row["decision_sequence"] != record["decision_sequence"]
                or row["previous_hash"] != previous_hash):
                raise ValueError("CONNECT anchor trust decision history identity, sequence, or chain mismatch.")
            event = {"decision_id": record["decision_id"], "decision_key_id": key_id,
                     "decision_sequence": record["decision_sequence"],
                     "record_sha256": hashlib.sha256(row["record_json"].encode("ascii")).hexdigest(),
                     "previous_hash": previous_hash}
            event_hash = hashlib.sha256(json.dumps(event, sort_keys=True, separators=(",", ":"),
                                                   ensure_ascii=True, allow_nan=False).encode("ascii")).hexdigest()
            if event_hash != row["event_hash"]:
                raise ValueError("CONNECT anchor trust decision history event hash mismatch.")
            seen_ids.add(record["decision_id"])
            last_sequences[key_id] = record["decision_sequence"]
            previous_hash = event_hash
        return {"verified": True, "decision_count": len(rows), "head_hash": previous_hash}

    @staticmethod
    def _canonical_anchor_trust_decision_retention_payload(event):
        fields = {"format", "event_id", "decision_id", "action", "retention_until",
                  "reason_code", "actor_key_id", "actor_sequence", "issued_at"}
        if not isinstance(event, dict) or set(event) != fields | {"signature"}:
            raise ValueError("CONNECT trust decision retention event shape is invalid.")
        payload = {key: event[key] for key in fields}
        if payload["format"] != "parmar-connect-anchor-trust-decision-retention-v1":
            raise ValueError("CONNECT trust decision retention event format is invalid.")
        SQLiteInvitationRegistry._backup_key_id(payload["event_id"])
        SQLiteInvitationRegistry._backup_key_id(payload["decision_id"])
        SQLiteInvitationRegistry._backup_key_id(payload["actor_key_id"])
        if payload["action"] not in {"retain", "hold", "release"}:
            raise ValueError("CONNECT trust decision retention action is invalid.")
        if type(payload["actor_sequence"]) is not int or payload["actor_sequence"] < 1:
            raise ValueError("CONNECT trust decision retention sequence is invalid.")
        if not isinstance(payload["reason_code"], str) or not payload["reason_code"] or len(payload["reason_code"]) > 96:
            raise ValueError("CONNECT trust decision retention reason is invalid.")
        for field in ("issued_at", "retention_until"):
            value = payload[field]
            if value is None and field == "retention_until":
                continue
            if not isinstance(value, str):
                raise ValueError("CONNECT trust decision retention timestamp is invalid.")
            try:
                parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError as exc:
                raise ValueError("CONNECT trust decision retention timestamp is invalid.") from exc
            if parsed.tzinfo is None or parsed.utcoffset() is None:
                raise ValueError("CONNECT trust decision retention timestamp must include a timezone.")
        if payload["action"] == "retain" and payload["retention_until"] is None:
            raise ValueError("CONNECT retain action requires a retention deadline.")
        if payload["action"] != "retain" and payload["retention_until"] is not None:
            raise ValueError("CONNECT hold/release events cannot alter the retention deadline.")
        if not isinstance(event["signature"], str) or len(event["signature"]) != 64:
            raise ValueError("CONNECT trust decision retention signature is invalid.")
        return payload

    def record_consent_recovery_authority_delegation_verification_anchor_trust_decision_retention_event(
        self, *, event_id, decision_id, action, retention_until, reason_code,
        actor_key_id, actor_sequence, issued_at, actor_key, actor_keys=None,
    ):
        """Append a signed retention/hold directive; never deletes decision evidence."""
        safe_event_id = self._backup_key_id(event_id)
        safe_decision_id = self._backup_key_id(decision_id)
        safe_actor_id = self._backup_key_id(actor_key_id)
        if not isinstance(actor_key, bytes) or len(actor_key) < 32:
            raise ValueError("CONNECT retention event requires a caller-held actor key.")
        payload = {
            "format": "parmar-connect-anchor-trust-decision-retention-v1",
            "event_id": safe_event_id, "decision_id": safe_decision_id,
            "action": action, "retention_until": retention_until,
            "reason_code": reason_code, "actor_key_id": safe_actor_id,
            "actor_sequence": actor_sequence, "issued_at": issued_at,
        }
        probe = {**payload, "signature": "0" * 64}
        self._canonical_anchor_trust_decision_retention_payload(probe)
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                               ensure_ascii=True, allow_nan=False).encode("ascii")
        event = {**payload, "signature": hmac.new(
            actor_key, b"PARMAR-CONNECT-ANCHOR-TRUST-DECISION-RETENTION\\0" + canonical,
            hashlib.sha256).hexdigest()}
        with self._connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS connect_anchor_trust_decision_retention_events (
                event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                directive_id TEXT NOT NULL UNIQUE,
                decision_id TEXT NOT NULL,
                actor_key_id TEXT NOT NULL,
                actor_sequence INTEGER NOT NULL CHECK(actor_sequence > 0),
                event_json TEXT NOT NULL,
                previous_hash TEXT NOT NULL,
                event_hash TEXT NOT NULL UNIQUE
            )""")
            if not db.execute("SELECT 1 FROM connect_anchor_trust_decision_records WHERE decision_id=?",
                              (safe_decision_id,)).fetchone():
                raise ValueError("CONNECT retention directive references an unknown trust decision.")
            db.execute("BEGIN IMMEDIATE")
            prior = db.execute("SELECT actor_sequence FROM connect_anchor_trust_decision_retention_events "
                               "WHERE actor_key_id=? ORDER BY event_id DESC LIMIT 1",
                               (safe_actor_id,)).fetchone()
            if prior and actor_sequence <= prior["actor_sequence"]:
                db.rollback()
                raise ValueError("CONNECT retention actor sequence rollback or replay detected.")
            prior_rows = db.execute(
                "SELECT * FROM connect_anchor_trust_decision_retention_events ORDER BY event_id"
            ).fetchall()
            trusted_actor_keys = dict(actor_keys) if isinstance(actor_keys, dict) else {}
            trusted_actor_keys.setdefault(safe_actor_id, actor_key)
            prior_history = []
            for prior_row in prior_rows:
                prior_event = json.loads(prior_row["event_json"])
                if (prior_row["directive_id"] != prior_event.get("event_id")
                    or prior_row["decision_id"] != prior_event.get("decision_id")
                    or prior_row["actor_key_id"] != prior_event.get("actor_key_id")
                    or prior_row["actor_sequence"] != prior_event.get("actor_sequence")):
                    db.rollback()
                    raise ValueError("CONNECT retention database metadata does not match signed directive.")
                prior_history.append({"event": prior_event, "previous_hash": prior_row["previous_hash"],
                                      "event_hash": prior_row["event_hash"]})
            self.verify_consent_recovery_authority_delegation_verification_anchor_trust_decision_retention_history(
                prior_history, actor_keys=trusted_actor_keys)
            prior_events = [item["event"] for item in prior_history
                            if item["event"]["decision_id"] == safe_decision_id]
            if prior_events:
                previous_issued = datetime.fromisoformat(
                    prior_events[-1]["issued_at"].replace("Z", "+00:00"))
                current_issued = datetime.fromisoformat(issued_at.replace("Z", "+00:00"))
                if current_issued < previous_issued:
                    db.rollback()
                    raise ValueError("CONNECT retention directive timestamp rollback detected.")
            held, prior_deadline = False, None
            for prior_event in prior_events:
                if prior_event["action"] == "retain":
                    prior_deadline = datetime.fromisoformat(
                        prior_event["retention_until"].replace("Z", "+00:00"))
                elif prior_event["action"] == "hold":
                    held = True
                elif prior_event["action"] == "release":
                    held = False
            if action == "retain" and prior_deadline is not None:
                proposed_deadline = datetime.fromisoformat(retention_until.replace("Z", "+00:00"))
                if proposed_deadline < prior_deadline:
                    db.rollback()
                    raise ValueError("CONNECT retention deadline cannot be shortened.")
            if action == "hold" and held:
                db.rollback()
                raise ValueError("CONNECT decision is already under legal hold.")
            if action == "release" and not held:
                db.rollback()
                raise ValueError("CONNECT decision has no active legal hold to release.")
            previous = db.execute("SELECT event_hash FROM connect_anchor_trust_decision_retention_events "
                                  "ORDER BY event_id DESC LIMIT 1").fetchone()
            previous_hash = previous["event_hash"] if previous else "0" * 64
            event_json = json.dumps(event, sort_keys=True, separators=(",", ":"),
                                    ensure_ascii=True, allow_nan=False)
            event_hash = hashlib.sha256(json.dumps({
                "directive_sha256": hashlib.sha256(event_json.encode("ascii")).hexdigest(),
                "previous_hash": previous_hash,
            }, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
               allow_nan=False).encode("ascii")).hexdigest()
            db.execute("""INSERT INTO connect_anchor_trust_decision_retention_events
                (directive_id, decision_id, actor_key_id, actor_sequence, event_json, previous_hash, event_hash)
                VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (safe_event_id, safe_decision_id, safe_actor_id, actor_sequence,
                 event_json, previous_hash, event_hash))
            db.commit()
        return {"event": event, "event_hash": event_hash, "retained": True}

    @classmethod
    def verify_consent_recovery_authority_delegation_verification_anchor_trust_decision_retention_history(
        cls, events, *, actor_keys,
    ):
        if not isinstance(events, list) or not isinstance(actor_keys, dict):
            raise ValueError("CONNECT retention history or actor key map is invalid.")
        previous_hash = "0" * 64
        last_sequences, seen_ids, last_issued_at = {}, set(), {}
        for item in events:
            if not isinstance(item, dict) or set(item) != {"event", "previous_hash", "event_hash"}:
                raise ValueError("CONNECT retention history entry shape is invalid.")
            event = item["event"]
            payload = cls._canonical_anchor_trust_decision_retention_payload(event)
            actor_id = payload["actor_key_id"]
            key = actor_keys.get(actor_id)
            if not isinstance(key, bytes) or len(key) < 32:
                raise ValueError("CONNECT retention history is missing a trusted actor key.")
            canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                                   ensure_ascii=True, allow_nan=False).encode("ascii")
            expected = hmac.new(key, b"PARMAR-CONNECT-ANCHOR-TRUST-DECISION-RETENTION\\0" + canonical,
                                hashlib.sha256).hexdigest()
            if not hmac.compare_digest(event["signature"], expected):
                raise ValueError("CONNECT retention event signature is invalid.")
            issued_at = datetime.fromisoformat(payload["issued_at"].replace("Z", "+00:00"))
            previous_issued = last_issued_at.get(payload["decision_id"])
            if (payload["event_id"] in seen_ids
                or payload["actor_sequence"] <= last_sequences.get(actor_id, 0)
                or (previous_issued is not None and issued_at < previous_issued)
                or item["previous_hash"] != previous_hash):
                raise ValueError("CONNECT retention history identity, sequence, timestamp, or chain mismatch.")
            event_json = json.dumps(event, sort_keys=True, separators=(",", ":"),
                                    ensure_ascii=True, allow_nan=False)
            event_hash = hashlib.sha256(json.dumps({
                "directive_sha256": hashlib.sha256(event_json.encode("ascii")).hexdigest(),
                "previous_hash": previous_hash,
            }, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
               allow_nan=False).encode("ascii")).hexdigest()
            if event_hash != item["event_hash"]:
                raise ValueError("CONNECT retention history event hash mismatch.")
            seen_ids.add(payload["event_id"])
            last_sequences[actor_id] = payload["actor_sequence"]
            last_issued_at[payload["decision_id"]] = issued_at
            previous_hash = event_hash
        return {"verified": True, "event_count": len(events), "head_hash": previous_hash}

    def list_consent_recovery_authority_delegation_verification_anchor_trust_decision_retention_events(
        self, *, actor_keys, limit=500,
    ):
        if type(limit) is not int or not 1 <= limit <= 5000:
            raise ValueError("CONNECT retention history limit is invalid.")
        with self._connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS connect_anchor_trust_decision_retention_events (
                event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                directive_id TEXT NOT NULL UNIQUE,
                decision_id TEXT NOT NULL,
                actor_key_id TEXT NOT NULL,
                actor_sequence INTEGER NOT NULL CHECK(actor_sequence > 0),
                event_json TEXT NOT NULL,
                previous_hash TEXT NOT NULL,
                event_hash TEXT NOT NULL UNIQUE
            )""")
            rows = db.execute("SELECT * FROM connect_anchor_trust_decision_retention_events ORDER BY event_id").fetchall()
        events = []
        for row in rows:
            event = json.loads(row["event_json"])
            if (row["directive_id"] != event.get("event_id")
                or row["decision_id"] != event.get("decision_id")
                or row["actor_key_id"] != event.get("actor_key_id")
                or row["actor_sequence"] != event.get("actor_sequence")):
                raise ValueError("CONNECT retention database metadata does not match signed directive.")
            events.append({"event": event, "previous_hash": row["previous_hash"],
                           "event_hash": row["event_hash"]})
        self.verify_consent_recovery_authority_delegation_verification_anchor_trust_decision_retention_history(
            events, actor_keys=actor_keys)
        if len(events) > limit:
            raise ValueError("CONNECT retention history limit would truncate verified history.")
        return events

    def get_consent_recovery_authority_delegation_verification_anchor_trust_decision_retention_status(
        self, decision_id, *, actor_keys, as_of,
    ):
        safe_id = self._backup_key_id(decision_id)
        try:
            instant = datetime.fromisoformat(as_of.replace("Z", "+00:00"))
        except (AttributeError, ValueError) as exc:
            raise ValueError("CONNECT retention evaluation timestamp is invalid.") from exc
        if instant.tzinfo is None or instant.utcoffset() is None:
            raise ValueError("CONNECT retention evaluation timestamp must include a timezone.")
        events = self.list_consent_recovery_authority_delegation_verification_anchor_trust_decision_retention_events(
            actor_keys=actor_keys, limit=5000)
        selected = [item["event"] for item in events if item["event"]["decision_id"] == safe_id]
        if not selected:
            return {"decision_id": safe_id, "status": "unclassified",
                    "held": False, "expiry_eligible": False}
        held, deadline = False, None
        for event in selected:
            if event["action"] == "retain":
                deadline = datetime.fromisoformat(event["retention_until"].replace("Z", "+00:00"))
            elif event["action"] == "hold":
                held = True
            elif event["action"] == "release":
                held = False
        expired = deadline is not None and datetime.fromisoformat(as_of.replace("Z", "+00:00")) >= deadline
        status = "legal_hold" if held else ("retention_expired" if expired else "retained")
        return {"decision_id": safe_id, "status": status, "held": held,
                "retention_until": deadline.isoformat() if deadline else None,
                "expiry_eligible": bool(expired and not held),
                "destructive_purge_performed": False}

    def export_consent_recovery_authority_delegation_verification_anchor_trust_decision_retention_history(
        self, *, actor_keys, package_key, package_key_id, limit=500,
    ):
        """Export verified signed retention directives without exporting authority keys."""
        if type(limit) is not int or not 1 <= limit <= 5000:
            raise ValueError("CONNECT retention export limit is invalid.")
        events = self.list_consent_recovery_authority_delegation_verification_anchor_trust_decision_retention_events(
            actor_keys=actor_keys, limit=limit)
        if not isinstance(package_key, bytes) or len(package_key) < 32:
            raise ValueError("CONNECT retention export requires a caller-held package key.")
        payload = {
            "format": "parmar-connect-anchor-trust-decision-retention-export-v1",
            "package_key_id": self._backup_key_id(package_key_id),
            "event_count": len(events),
            "head_hash": events[-1]["event_hash"] if events else "0" * 64,
            "events": events,
        }
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                               ensure_ascii=True, allow_nan=False).encode("ascii")
        return {**payload,
                "package_sha256": hashlib.sha256(canonical).hexdigest(),
                "signature": hmac.new(
                    package_key, b"PARMAR-CONNECT-RETENTION-EXPORT\\0" + canonical,
                    hashlib.sha256).hexdigest()}

    @classmethod
    def verify_consent_recovery_authority_delegation_verification_anchor_trust_decision_retention_history_export(
        cls, package, *, actor_keys, package_key, expected_package_key_id,
    ):
        fields = {"format", "package_key_id", "event_count", "head_hash", "events",
                  "package_sha256", "signature"}
        if not isinstance(package, dict) or set(package) != fields:
            raise ValueError("CONNECT retention export package shape is invalid.")
        payload = {key: package[key] for key in
                   ("format", "package_key_id", "event_count", "head_hash", "events")}
        if (payload["format"] != "parmar-connect-anchor-trust-decision-retention-export-v1"
            or payload["package_key_id"] != cls._backup_key_id(expected_package_key_id)
            or not isinstance(package_key, bytes) or len(package_key) < 32
            or type(payload["event_count"]) is not int or payload["event_count"] < 0
            or not isinstance(payload["events"], list)
            or len(payload["events"]) != payload["event_count"]):
            raise ValueError("CONNECT retention export identity or count is invalid.")
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                               ensure_ascii=True, allow_nan=False).encode("ascii")
        digest = hashlib.sha256(canonical).hexdigest()
        signature = hmac.new(package_key, b"PARMAR-CONNECT-RETENTION-EXPORT\\0" + canonical,
                             hashlib.sha256).hexdigest()
        if (not hmac.compare_digest(str(package["package_sha256"]), digest)
            or not hmac.compare_digest(str(package["signature"]), signature)):
            raise ValueError("CONNECT retention export package signature or digest is invalid.")
        verified = cls.verify_consent_recovery_authority_delegation_verification_anchor_trust_decision_retention_history(
            payload["events"], actor_keys=actor_keys)
        if verified["head_hash"] != payload["head_hash"]:
            raise ValueError("CONNECT retention export head hash mismatch.")
        return {"verified": True, "event_count": verified["event_count"],
                "head_hash": verified["head_hash"], "package_sha256": digest}

    @classmethod
    def verify_consent_recovery_authority_delegation_verification_anchor_trust_decision_retention_history_export_progression(
        cls, trusted_package, candidate_package, *, actor_keys, package_key,
        expected_package_key_id,
    ):
        trusted = cls.verify_consent_recovery_authority_delegation_verification_anchor_trust_decision_retention_history_export(
            trusted_package, actor_keys=actor_keys, package_key=package_key,
            expected_package_key_id=expected_package_key_id)
        candidate = cls.verify_consent_recovery_authority_delegation_verification_anchor_trust_decision_retention_history_export(
            candidate_package, actor_keys=actor_keys, package_key=package_key,
            expected_package_key_id=expected_package_key_id)
        trusted_events, candidate_events = trusted_package["events"], candidate_package["events"]
        if candidate["event_count"] < trusted["event_count"]:
            raise ValueError("CONNECT retention export rollback detected.")
        if candidate_events[:len(trusted_events)] != trusted_events:
            raise ValueError("CONNECT retention export trusted-prefix fork detected.")
        return {"verified": True, "progressed": candidate["event_count"] > trusted["event_count"],
                "event_count": candidate["event_count"], "head_hash": candidate["head_hash"]}

    def export_consent_recovery_authority_delegation_verification_anchor_trust_decision_history(
        self, *, decision_keys, package_key, package_key_id, limit=500,
    ):
        """Export a verified, signed portable snapshot of decisions and their retained evidence."""
        if type(limit) is not int or not 1 <= limit <= 5000:
            raise ValueError("CONNECT trust decision export limit is invalid.")
        history = self.verify_consent_recovery_authority_delegation_verification_anchor_trust_decision_history(
            decision_keys=decision_keys)
        if not isinstance(package_key, bytes) or len(package_key) < 32:
            raise ValueError("CONNECT trust decision export requires a caller-held package key.")
        safe_package_key_id = self._backup_key_id(package_key_id)
        with self._connect() as db:
            rows = db.execute(
                "SELECT * FROM connect_anchor_trust_decision_records ORDER BY event_id LIMIT ?",
                (limit,)).fetchall()
        records = []
        for row in rows:
            if not row["evidence_json"]:
                raise ValueError("CONNECT trust decision history contains a non-portable legacy record.")
            records.append({
                "decision": json.loads(row["record_json"]),
                "evidence": json.loads(row["evidence_json"]),
                "previous_hash": row["previous_hash"],
                "event_hash": row["event_hash"],
            })
        if len(records) != history["decision_count"]:
            raise ValueError("CONNECT trust decision export limit would truncate verified history.")
        payload = {
            "format": "parmar-connect-anchor-trust-decision-history-export-v1",
            "package_key_id": safe_package_key_id,
            "decision_count": len(records),
            "head_hash": history["head_hash"],
            "records": records,
        }
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                               ensure_ascii=True, allow_nan=False).encode("ascii")
        return {**payload,
                "package_sha256": hashlib.sha256(canonical).hexdigest(),
                "signature": hmac.new(
                    package_key, b"PARMAR-CONNECT-ANCHOR-TRUST-DECISION-EXPORT\\0" + canonical,
                    hashlib.sha256).hexdigest()}

    def replay_consent_recovery_authority_delegation_verification_anchor_trust_decision_with_portable_retention_evidence(
        self, decision_id, *, decision_history_export, retention_history_export,
        decision_keys, decision_history_package_key, expected_decision_history_package_key_id,
        retention_actor_keys, retention_package_key, expected_retention_package_key_id,
        as_of, trusted_initial_key_id, anchor_keys, recovery_authority_keys,
        checkpoint_keys, receipt_package_key, retention_policy_version="1.0.0",
    ):
        """Replay a decision only after portable decision and retention ledgers cross-bind."""
        safe_id = self._backup_key_id(decision_id)
        decision_history = self.verify_consent_recovery_authority_delegation_verification_anchor_trust_decision_history_export(
            decision_history_export, decision_keys=decision_keys,
            package_key=decision_history_package_key,
            expected_package_key_id=expected_decision_history_package_key_id)
        decision_records = decision_history_export["records"]
        selected = [item for item in decision_records
                    if item["decision"].get("decision_id") == safe_id]
        if len(selected) != 1:
            raise ValueError("CONNECT retention-aware replay requires exactly one signed decision record.")
        known_decisions = {item["decision"].get("decision_id") for item in decision_records}
        retention_history = self.verify_consent_recovery_authority_delegation_verification_anchor_trust_decision_retention_history_export(
            retention_history_export, actor_keys=retention_actor_keys,
            package_key=retention_package_key,
            expected_package_key_id=expected_retention_package_key_id)
        if any(item["event"].get("decision_id") not in known_decisions
               for item in retention_history_export["events"]):
            raise ValueError("CONNECT retention evidence references a decision absent from signed decision history.")
        with self._connect() as db:
            row = db.execute(
                "SELECT record_json, evidence_json FROM connect_anchor_trust_decision_records WHERE decision_id=?",
                (safe_id,)).fetchone()
        if row is None or not row["evidence_json"]:
            raise ValueError("CONNECT local replay record or evidence is unavailable.")
        local_record, local_evidence = json.loads(row["record_json"]), json.loads(row["evidence_json"])
        portable_record, portable_evidence = selected[0]["decision"], selected[0]["evidence"]
        canonical = lambda value: json.dumps(value, sort_keys=True, separators=(",", ":"),
                                             ensure_ascii=True, allow_nan=False)
        if canonical(local_record) != canonical(portable_record) or canonical(local_evidence) != canonical(portable_evidence):
            raise ValueError("CONNECT local decision record differs from signed portable history.")
        replay = self.replay_consent_recovery_authority_delegation_verification_anchor_trust_decision(
            safe_id, decision_keys=decision_keys, trusted_initial_key_id=trusted_initial_key_id,
            anchor_keys=anchor_keys, recovery_authority_keys=recovery_authority_keys,
            checkpoint_keys=checkpoint_keys, package_key=receipt_package_key)
        retention = self.get_consent_recovery_authority_delegation_verification_anchor_trust_decision_retention_status_from_export(
            retention_history_export, actor_keys=retention_actor_keys,
            package_key=retention_package_key,
            expected_package_key_id=expected_retention_package_key_id,
            decision_id=safe_id, as_of=as_of, policy_version=retention_policy_version)
        policy_binding = {
            "policy_id": retention["policy_id"],
            "policy_version": retention["policy_version"],
            "policy_ruleset_sha256": retention["policy_ruleset_sha256"],
        }
        verified_policy = self.verify_consent_recovery_authority_delegation_verification_anchor_trust_decision_retention_policy_binding(
            policy_binding, expected_policy_id="parmar-decision-retention",
            expected_policy_version=retention_policy_version)
        if (verified_policy["policy_ruleset_sha256"] != retention["policy_ruleset_sha256"]
            or retention["history_head_hash"] != retention_history["head_hash"]):
            raise ValueError("CONNECT end-to-end replay evidence or policy binding is inconsistent.")
        return {"verified": True, "decision_id": safe_id, "replay": replay,
                "retention": retention,
                "decision_history_sha256": decision_history["package_sha256"],
                "retention_history_sha256": retention_history["package_sha256"],
                "retention_policy_id": retention["policy_id"],
                "retention_policy_version": retention["policy_version"],
                "retention_policy_ruleset_sha256": retention["policy_ruleset_sha256"]}

    @classmethod
    def verify_consent_recovery_authority_delegation_verification_anchor_trust_decision_history_export(
        cls, package, *, decision_keys, package_key, expected_package_key_id,
    ):
        if not isinstance(package, dict):
            raise ValueError("CONNECT trust decision history export is invalid.")
        fields = {"format", "package_key_id", "decision_count", "head_hash", "records",
                  "package_sha256", "signature"}
        if set(package) != fields or package["format"] != "parmar-connect-anchor-trust-decision-history-export-v1":
            raise ValueError("CONNECT trust decision history export shape is invalid.")
        payload = {key: package[key] for key in
                   ("format", "package_key_id", "decision_count", "head_hash", "records")}
        if (payload["package_key_id"] != cls._backup_key_id(expected_package_key_id)
            or not isinstance(package_key, bytes) or len(package_key) < 32
            or type(payload["decision_count"]) is not int or payload["decision_count"] < 0
            or not isinstance(payload["records"], list)
            or len(payload["records"]) != payload["decision_count"]):
            raise ValueError("CONNECT trust decision history export identity or count is invalid.")
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                               ensure_ascii=True, allow_nan=False).encode("ascii")
        digest = hashlib.sha256(canonical).hexdigest()
        signature = hmac.new(package_key,
            b"PARMAR-CONNECT-ANCHOR-TRUST-DECISION-EXPORT\\0" + canonical,
            hashlib.sha256).hexdigest()
        if (not hmac.compare_digest(str(package["package_sha256"]), digest)
            or not hmac.compare_digest(str(package["signature"]), signature)):
            raise ValueError("CONNECT trust decision history export package signature or digest is invalid.")
        previous_hash = "0" * 64
        last_sequences, seen_ids = {}, set()
        for item in payload["records"]:
            if not isinstance(item, dict) or set(item) != {"decision", "evidence", "previous_hash", "event_hash"}:
                raise ValueError("CONNECT trust decision export record shape is invalid.")
            record, evidence = item["decision"], item["evidence"]
            key_id = record.get("decision_key_id") if isinstance(record, dict) else None
            cls.verify_consent_recovery_authority_delegation_verification_anchor_trust_decision(
                record, decision_key=decision_keys.get(key_id), expected_decision_key_id=key_id)
            if (not isinstance(evidence, dict)
                or set(evidence) != {"format", "trusted_initial_key_id", "expected_package_key_id",
                                     "export", "rotations", "revocations"}
                or evidence["format"] != "parmar-connect-anchor-trust-evidence-v1"):
                raise ValueError("CONNECT portable decision evidence envelope is invalid.")
            digest_fields = {
                "receipt_export_sha256": evidence["export"],
                "rotation_evidence_sha256": evidence["rotations"],
                "revocation_evidence_sha256": evidence["revocations"],
            }
            for field, value in digest_fields.items():
                value_digest = hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                    ensure_ascii=True, allow_nan=False).encode("ascii")).hexdigest()
                if record[field] != value_digest:
                    raise ValueError("CONNECT portable decision evidence digest mismatch.")
            if (record["decision_id"] in seen_ids
                or record["decision_sequence"] <= last_sequences.get(key_id, 0)
                or item["previous_hash"] != previous_hash):
                raise ValueError("CONNECT portable decision identity, sequence, or prefix mismatch.")
            record_json = json.dumps(record, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=True, allow_nan=False)
            event = {"decision_id": record["decision_id"], "decision_key_id": key_id,
                     "decision_sequence": record["decision_sequence"],
                     "record_sha256": hashlib.sha256(record_json.encode("ascii")).hexdigest(),
                     "previous_hash": previous_hash}
            event_hash = hashlib.sha256(json.dumps(event, sort_keys=True, separators=(",", ":"),
                ensure_ascii=True, allow_nan=False).encode("ascii")).hexdigest()
            if event_hash != item["event_hash"]:
                raise ValueError("CONNECT portable decision event hash mismatch.")
            seen_ids.add(record["decision_id"])
            last_sequences[key_id] = record["decision_sequence"]
            previous_hash = event_hash
        if previous_hash != payload["head_hash"]:
            raise ValueError("CONNECT portable decision history head hash mismatch.")
        return {"verified": True, "decision_count": len(payload["records"]),
                "head_hash": previous_hash, "package_sha256": digest}

    @classmethod
    def verify_consent_recovery_authority_delegation_verification_anchor_trust_decision_history_export_progression(
        cls, trusted_package, candidate_package, *, decision_keys, package_key,
        expected_package_key_id,
    ):
        trusted = cls.verify_consent_recovery_authority_delegation_verification_anchor_trust_decision_history_export(
            trusted_package, decision_keys=decision_keys, package_key=package_key,
            expected_package_key_id=expected_package_key_id)
        candidate = cls.verify_consent_recovery_authority_delegation_verification_anchor_trust_decision_history_export(
            candidate_package, decision_keys=decision_keys, package_key=package_key,
            expected_package_key_id=expected_package_key_id)
        trusted_records, candidate_records = trusted_package["records"], candidate_package["records"]
        if candidate["decision_count"] < trusted["decision_count"]:
            raise ValueError("CONNECT portable decision history rollback detected.")
        if candidate_records[:len(trusted_records)] != trusted_records:
            raise ValueError("CONNECT portable decision history trusted-prefix fork detected.")
        return {"verified": True, "progressed": candidate["decision_count"] > trusted["decision_count"],
                "decision_count": candidate["decision_count"], "head_hash": candidate["head_hash"]}

    def replay_consent_recovery_authority_delegation_verification_anchor_trust_decision(
        self, decision_id, *, decision_keys, trusted_initial_key_id, anchor_keys,
        recovery_authority_keys, checkpoint_keys, package_key,
    ):
        """Replay retained trust evidence using fresh caller-held keys; never trusts stored outcomes alone."""
        safe_id = self._backup_key_id(decision_id)
        with self._connect() as db:
            columns = {row["name"] for row in db.execute(
                "PRAGMA table_info(connect_anchor_trust_decision_records)").fetchall()}
            if "evidence_json" not in columns:
                raise ValueError("CONNECT trust decision predates replayable evidence retention.")
            row = db.execute("SELECT * FROM connect_anchor_trust_decision_records WHERE decision_id=?",
                             (safe_id,)).fetchone()
        if row is None or not row["evidence_json"]:
            raise ValueError("CONNECT trust decision has no retained replay evidence.")
        record = json.loads(row["record_json"])
        key_id = record["decision_key_id"]
        self.verify_consent_recovery_authority_delegation_verification_anchor_trust_decision(
            record, decision_key=decision_keys.get(key_id), expected_decision_key_id=key_id)
        policy_descriptor = self._anchor_trust_policy_descriptor()
        current_policy_digest = hashlib.sha256(json.dumps(
            policy_descriptor, sort_keys=True, separators=(",", ":"),
            ensure_ascii=True, allow_nan=False).encode("ascii")).hexdigest()
        if (record.get("policy_version") != policy_descriptor["version"]
            or record.get("policy_ruleset_sha256") != current_policy_digest):
            raise ValueError("CONNECT trust decision policy version or ruleset is not supported for replay.")
        evidence = json.loads(row["evidence_json"])
        if (not isinstance(evidence, dict)
            or set(evidence) != {"format", "trusted_initial_key_id", "expected_package_key_id",
                                 "export", "rotations", "revocations"}
            or evidence["format"] != "parmar-connect-anchor-trust-evidence-v1"):
            raise ValueError("CONNECT retained trust decision evidence envelope is invalid.")
        if self._backup_key_id(trusted_initial_key_id) != evidence["trusted_initial_key_id"]:
            raise ValueError("CONNECT trust decision replay trusted-root identity mismatch.")
        digests = {
            "receipt_export_sha256": hashlib.sha256(json.dumps(
                evidence["export"], sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                allow_nan=False).encode("ascii")).hexdigest(),
            "rotation_evidence_sha256": hashlib.sha256(json.dumps(
                evidence["rotations"], sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                allow_nan=False).encode("ascii")).hexdigest(),
            "revocation_evidence_sha256": hashlib.sha256(json.dumps(
                evidence["revocations"], sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                allow_nan=False).encode("ascii")).hexdigest(),
        }
        if any(record[name] != digest for name, digest in digests.items()):
            raise ValueError("CONNECT retained trust decision evidence digest mismatch.")
        replay_outcome, replay_reason = "allow", "trust_evidence_verified"
        replay_counts = {"receipt_count": 0, "rotation_count": 0, "revocation_count": 0}
        try:
            result = self.verify_consent_recovery_authority_delegation_verification_anchor_receipt_export_with_trust_history(
                evidence["export"], trusted_initial_key_id=evidence["trusted_initial_key_id"],
                anchor_keys=anchor_keys, rotations=evidence["rotations"],
                revocations=evidence["revocations"], recovery_authority_keys=recovery_authority_keys,
                checkpoint_keys=checkpoint_keys, package_key=package_key,
                expected_package_key_id=evidence["expected_package_key_id"])
            replay_counts = {"receipt_count": result["receipt_count"],
                             "rotation_count": result["rotation_count"],
                             "revocation_count": result["revocation_count"]}
        except (ValueError, KeyError, TypeError):
            replay_outcome, replay_reason = "deny", "trust_evidence_verification_failed"
        if (record["outcome"] != replay_outcome or record["reason_code"] != replay_reason
            or any(record[key] != value for key, value in replay_counts.items())):
            raise ValueError("CONNECT trust decision replay outcome does not match retained decision.")
        return {"verified": True, "decision_id": safe_id, "outcome": replay_outcome,
                "reason_code": replay_reason, **replay_counts}

    @classmethod
    def verify_consent_recovery_authority_delegation_verification_anchor_key_rotation_chain(
        cls, certificates, *, trusted_initial_key_id, trusted_keys,
    ):
        """Verify a strictly ordered successor chain using caller-designated trust keys."""
        if not isinstance(certificates,list) or not isinstance(trusted_keys,dict):
            raise ValueError("CONNECT anchor key rotation chain input is invalid.")
        current=cls._backup_key_id(trusted_initial_key_id)
        if not isinstance(trusted_keys.get(current),bytes) or len(trusted_keys[current])<32:
            raise ValueError("CONNECT anchor key rotation chain is missing its trusted initial key.")
        used={current}; last_sequence=0; timeline=[]
        for certificate in certificates:
            if not isinstance(certificate,dict):
                raise ValueError("CONNECT anchor key rotation chain contains an invalid certificate.")
            payload=cls._canonical_delegation_verification_anchor_key_rotation_payload(certificate)
            old_id=payload["old_key_id"]; new_id=payload["new_key_id"]; sequence=payload["activation_sequence"]
            if old_id!=current or new_id in used or sequence<=last_sequence:
                raise ValueError("CONNECT anchor key rotation chain contains a fork, reused key, or non-increasing cutover.")
            old_key=trusted_keys.get(old_id); new_key=trusted_keys.get(new_id)
            cls.verify_consent_recovery_authority_delegation_verification_anchor_key_rotation(
                certificate,old_key=old_key,new_key=new_key,expected_old_key_id=old_id,
                expected_new_key_id=new_id,expected_activation_sequence=sequence)
            timeline.append({"old_key_id":old_id,"new_key_id":new_id,"activation_sequence":sequence})
            current=new_id; used.add(new_id); last_sequence=sequence
        return {"valid":True,"active_key_id":current,"rotation_count":len(timeline),"timeline":timeline}

    def record_consent_recovery_authority_delegation_verification_anchor_receipt(
        self, receipt, *, anchor_key, expected_anchor_key_id, checkpoint_envelope,
        checkpoint_key, expected_checkpoint_key_id,
    ):
        payload=self._canonical_authority_delegation_verification_anchor_receipt_payload(receipt)
        anchor_id=self._backup_key_id(expected_anchor_key_id)
        if payload["anchor_key_id"]!=anchor_id or not isinstance(anchor_key,bytes) or len(anchor_key)<32:
            raise ValueError("CONNECT delegation verification anchor identity or key is invalid.")
        canonical=json.dumps(payload,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False).encode("ascii")
        if not isinstance(receipt["signature"],str) or not hmac.compare_digest(
            receipt["signature"],hmac.new(anchor_key,canonical,hashlib.sha256).hexdigest()):
            raise ValueError("CONNECT delegation verification anchor receipt signature is invalid.")
        cp=self.verify_signed_consent_recovery_authority_delegation_verification_export_registry_checkpoint(
            checkpoint_envelope,key=checkpoint_key,expected_key_id=expected_checkpoint_key_id)
        if (cp["checkpoint_sha256"]!=payload["checkpoint_sha256"]
            or cp["head_hash"]!=payload["checkpoint_head_hash"]
            or cp["export_count"]!=payload["checkpoint_export_count"]):
            raise ValueError("CONNECT delegation verification anchor receipt does not bind the supplied signed checkpoint.")
        receipt_json=json.dumps(receipt,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False)
        checkpoint_envelope_json=json.dumps(checkpoint_envelope,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False)
        checkpoint_envelope_digest=hashlib.sha256(checkpoint_envelope_json.encode("ascii")).hexdigest()
        receipt_digest=hashlib.sha256(receipt_json.encode("ascii")).hexdigest()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            prior=db.execute("""SELECT anchor_sequence,checkpoint_export_count,checkpoint_head_hash,checkpoint_sha256
                FROM connect_authority_delegation_verification_anchor_receipts
                WHERE anchor_key_id=? ORDER BY anchor_sequence DESC LIMIT 1""",(anchor_id,)).fetchone()
            if prior and payload["anchor_sequence"]<=prior["anchor_sequence"]:
                db.rollback()
                raise ValueError("CONNECT delegation verification anchor receipt sequence rollback or replay.")
            if prior and (payload["checkpoint_export_count"]<prior["checkpoint_export_count"]
                or (payload["checkpoint_export_count"]==prior["checkpoint_export_count"]
                    and (payload["checkpoint_head_hash"]!=prior["checkpoint_head_hash"]
                         or payload["checkpoint_sha256"]!=prior["checkpoint_sha256"]))
                or (payload["checkpoint_export_count"]>prior["checkpoint_export_count"]
                    and (payload["checkpoint_head_hash"]==prior["checkpoint_head_hash"]
                         or payload["checkpoint_sha256"]==prior["checkpoint_sha256"]))):
                db.rollback()
                raise ValueError("CONNECT delegation verification anchor receipt checkpoint rollback or same-position fork detected.")
            previous=db.execute("SELECT event_hash FROM connect_authority_delegation_verification_anchor_receipts ORDER BY rowid DESC LIMIT 1").fetchone()
            previous_hash=previous["event_hash"] if previous else "0"*64
            fields={**payload,"receipt_sha256":receipt_digest,
                "checkpoint_envelope_sha256":checkpoint_envelope_digest,"previous_hash":previous_hash}
            event_hash=hashlib.sha256(json.dumps(fields,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False).encode("ascii")).hexdigest()
            db.execute("""INSERT INTO connect_authority_delegation_verification_anchor_receipts
                (receipt_id,nonce,anchor_key_id,anchor_sequence,checkpoint_sha256,checkpoint_head_hash,
                 checkpoint_export_count,issued_at,receipt_json,receipt_sha256,checkpoint_envelope_json,previous_hash,event_hash)
                 VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (payload["receipt_id"],payload["nonce"],anchor_id,payload["anchor_sequence"],
                 payload["checkpoint_sha256"],payload["checkpoint_head_hash"],payload["checkpoint_export_count"],
                 payload["issued_at"],receipt_json,receipt_digest,checkpoint_envelope_json,previous_hash,event_hash))
            db.commit()
        return {"recorded":True,"receipt_id":payload["receipt_id"],"event_hash":event_hash,
                "checkpoint_sha256":cp["checkpoint_sha256"]}

    def verify_consent_recovery_authority_delegation_verification_anchor_receipt_history(self):
        with self._connect() as db:
            rows=db.execute("""SELECT * FROM connect_authority_delegation_verification_anchor_receipts ORDER BY rowid""").fetchall()
        previous="0"*64; ids=set(); nonces=set(); seq={}; checkpoints={}
        for row in rows:
            item=dict(row)
            prior_checkpoint=checkpoints.get(item["anchor_key_id"])
            if (item["receipt_id"] in ids or item["nonce"] in nonces
                or item["anchor_sequence"]<=seq.get(item["anchor_key_id"],0)
                or item["previous_hash"]!=previous
                or (prior_checkpoint and (
                    item["checkpoint_export_count"]<prior_checkpoint["export_count"]
                    or (item["checkpoint_export_count"]==prior_checkpoint["export_count"]
                        and (item["checkpoint_head_hash"]!=prior_checkpoint["head_hash"]
                             or item["checkpoint_sha256"]!=prior_checkpoint["checkpoint_sha256"]))
                    or (item["checkpoint_export_count"]>prior_checkpoint["export_count"]
                        and (item["checkpoint_head_hash"]==prior_checkpoint["head_hash"]
                             or item["checkpoint_sha256"]==prior_checkpoint["checkpoint_sha256"]))))):
                raise sqlite3.DatabaseError("CONNECT delegation verification anchor receipt history integrity failure.")
            receipt=json.loads(item["receipt_json"])
            digest=hashlib.sha256(json.dumps(receipt,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False).encode("ascii")).hexdigest()
            if not item["checkpoint_envelope_json"]:
                raise sqlite3.DatabaseError("CONNECT delegation verification anchor receipt is missing retained checkpoint evidence.")
            checkpoint_envelope=json.loads(item["checkpoint_envelope_json"])
            if (not isinstance(checkpoint_envelope,dict)
                or set(checkpoint_envelope)!={"format","key_id","checkpoint","signature"}
                or checkpoint_envelope.get("format")!="parmar-connect-signed-authority-delegation-verification-export-registry-checkpoint-v1"
                or not isinstance(checkpoint_envelope.get("signature"),str)
                or len(checkpoint_envelope["signature"])!=64):
                raise sqlite3.DatabaseError("CONNECT delegation verification anchor receipt checkpoint envelope is malformed.")
            checkpoint=checkpoint_envelope["checkpoint"]
            payload=self._canonical_authority_delegation_verification_anchor_receipt_payload(receipt)
            checkpoint_digest=hashlib.sha256(json.dumps(
                {k:checkpoint[k] for k in ("format","export_count","head_hash")},
                sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False).encode("ascii")).hexdigest() if isinstance(checkpoint,dict) and set(checkpoint)=={"format","export_count","head_hash","checkpoint_sha256"} else ""
            checkpoint_envelope_digest=hashlib.sha256(item["checkpoint_envelope_json"].encode("ascii")).hexdigest()
            fields={**payload,"receipt_sha256":item["receipt_sha256"],
                "checkpoint_envelope_sha256":checkpoint_envelope_digest,"previous_hash":item["previous_hash"]}
            expected=hashlib.sha256(json.dumps(fields,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False).encode("ascii")).hexdigest()
            if (not hmac.compare_digest(digest,item["receipt_sha256"])
                or payload["receipt_id"]!=item["receipt_id"] or payload["nonce"]!=item["nonce"]
                or payload["anchor_key_id"]!=item["anchor_key_id"]
                or payload["anchor_sequence"]!=item["anchor_sequence"]
                or payload["checkpoint_sha256"]!=item["checkpoint_sha256"]
                or payload["checkpoint_head_hash"]!=item["checkpoint_head_hash"]
                or payload["checkpoint_export_count"]!=item["checkpoint_export_count"]
                or not isinstance(checkpoint,dict) or checkpoint.get("checkpoint_sha256")!=checkpoint_digest
                or checkpoint.get("checkpoint_sha256")!=payload["checkpoint_sha256"]
                or checkpoint.get("head_hash")!=payload["checkpoint_head_hash"]
                or checkpoint.get("export_count")!=payload["checkpoint_export_count"]
                or not hmac.compare_digest(expected,item["event_hash"])):
                raise sqlite3.DatabaseError("CONNECT delegation verification anchor receipt evidence integrity failure.")
            previous=item["event_hash"]; ids.add(item["receipt_id"]); nonces.add(item["nonce"])
            seq[item["anchor_key_id"]]=item["anchor_sequence"]
            checkpoints[item["anchor_key_id"]]={"export_count":item["checkpoint_export_count"],
                "head_hash":item["checkpoint_head_hash"],"checkpoint_sha256":item["checkpoint_sha256"]}
        return {"valid":True,"receipt_count":len(rows),"head_hash":previous}


    def export_consent_recovery_authority_delegation_verification_anchor_receipts(
        self, *, anchor_keys, package_key, package_key_id,
    ):
        """Create a detached, signed export of independently signed anchor receipts."""
        if not isinstance(anchor_keys,dict) or not isinstance(package_key,bytes) or len(package_key)<32:
            raise ValueError("CONNECT anchor receipt export trust keys are invalid.")
        self.verify_consent_recovery_authority_delegation_verification_anchor_receipt_history()
        with self._connect() as db:
            rows=db.execute("SELECT * FROM connect_authority_delegation_verification_anchor_receipts ORDER BY rowid").fetchall()
        records=[]
        for row in rows:
            item=dict(row); key=anchor_keys.get(item["anchor_key_id"])
            if not isinstance(key,bytes) or len(key)<32:
                raise ValueError("CONNECT anchor receipt export is missing a caller-held anchor key.")
            receipt=json.loads(item["receipt_json"])
            payload=self._canonical_authority_delegation_verification_anchor_receipt_payload(receipt)
            canonical=json.dumps(payload,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False).encode("ascii")
            if not isinstance(receipt.get("signature"),str) or not hmac.compare_digest(receipt["signature"],hmac.new(key,canonical,hashlib.sha256).hexdigest()):
                raise ValueError("CONNECT anchor receipt export contains an invalid anchor signature.")
            if not item["checkpoint_envelope_json"]:
                raise ValueError("CONNECT anchor receipt export is missing retained signed checkpoint evidence.")
            checkpoint_envelope=json.loads(item["checkpoint_envelope_json"])
            checkpoint_envelope_json=json.dumps(checkpoint_envelope,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False)
            records.append({"receipt":receipt,"checkpoint_envelope":checkpoint_envelope,
                "checkpoint_envelope_sha256":hashlib.sha256(checkpoint_envelope_json.encode("ascii")).hexdigest(),
                "receipt_sha256":item["receipt_sha256"],"previous_hash":item["previous_hash"],"event_hash":item["event_hash"]})
        payload={"format":"parmar-connect-authority-delegation-verification-anchor-receipt-export-v1","receipts":records}
        canonical=json.dumps(payload,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False).encode("ascii")
        return {"format":payload["format"],"payload":payload,"export_sha256":hashlib.sha256(canonical).hexdigest(),
            "package_key_id":self._backup_key_id(package_key_id),"signature":hmac.new(package_key,canonical,hashlib.sha256).hexdigest()}

    @classmethod
    def verify_consent_recovery_authority_delegation_verification_anchor_receipt_export(
        cls, export, *, anchor_keys, checkpoint_keys, package_key, expected_package_key_id,
    ):
        if not isinstance(export,dict) or set(export)!={"format","payload","export_sha256","package_key_id","signature"}:
            raise ValueError("CONNECT anchor receipt export envelope is invalid.")
        if export["format"]!="parmar-connect-authority-delegation-verification-anchor-receipt-export-v1" or export["package_key_id"]!=cls._backup_key_id(expected_package_key_id):
            raise ValueError("CONNECT anchor receipt export identity is invalid.")
        if (not isinstance(anchor_keys,dict) or not isinstance(checkpoint_keys,dict)
            or not isinstance(package_key,bytes) or len(package_key)<32):
            raise ValueError("CONNECT anchor receipt export trust keys are invalid.")
        payload=export["payload"]
        if not isinstance(payload,dict) or set(payload)!={"format","receipts"} or payload["format"]!=export["format"] or not isinstance(payload["receipts"],list):
            raise ValueError("CONNECT anchor receipt export payload is invalid.")
        canonical=json.dumps(payload,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False).encode("ascii")
        digest=hashlib.sha256(canonical).hexdigest()
        if not hmac.compare_digest(str(export["export_sha256"]),digest) or not hmac.compare_digest(str(export["signature"]),hmac.new(package_key,canonical,hashlib.sha256).hexdigest()):
            raise ValueError("CONNECT anchor receipt export digest or package signature is invalid.")
        previous="0"*64; ids=set(); nonces=set(); seq={}; checkpoints={}
        for record in payload["receipts"]:
            if not isinstance(record,dict) or set(record)!={"receipt","checkpoint_envelope","checkpoint_envelope_sha256","receipt_sha256","previous_hash","event_hash"}:
                raise ValueError("CONNECT anchor receipt export record shape is invalid.")
            receipt=record["receipt"]; fields=cls._canonical_authority_delegation_verification_anchor_receipt_payload(receipt)
            checkpoint_envelope=record["checkpoint_envelope"]
            if not isinstance(checkpoint_envelope,dict):
                raise ValueError("CONNECT anchor receipt export checkpoint evidence is invalid.")
            checkpoint_key_id=checkpoint_envelope.get("key_id")
            checkpoint_key=checkpoint_keys.get(checkpoint_key_id)
            if not isinstance(checkpoint_key,bytes) or len(checkpoint_key)<32:
                raise ValueError("CONNECT anchor receipt export is missing a caller-held checkpoint key.")
            checkpoint=cls.verify_signed_consent_recovery_authority_delegation_verification_export_registry_checkpoint(
                checkpoint_envelope,key=checkpoint_key,expected_key_id=checkpoint_key_id)
            if (checkpoint["checkpoint_sha256"]!=fields["checkpoint_sha256"]
                or checkpoint["head_hash"]!=fields["checkpoint_head_hash"]
                or checkpoint["export_count"]!=fields["checkpoint_export_count"]):
                raise ValueError("CONNECT anchor receipt export checkpoint does not match its signed receipt.")
            key_id=fields["anchor_key_id"]; key=anchor_keys.get(key_id)
            if not isinstance(key,bytes) or len(key)<32:
                raise ValueError("CONNECT anchor receipt export is missing a caller-held anchor key.")
            signed=json.dumps(fields,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False).encode("ascii")
            if not isinstance(receipt.get("signature"),str) or not hmac.compare_digest(receipt["signature"],hmac.new(key,signed,hashlib.sha256).hexdigest()):
                raise ValueError("CONNECT anchor receipt export anchor signature is invalid.")
            receipt_json=json.dumps(receipt,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False)
            receipt_digest=hashlib.sha256(receipt_json.encode("ascii")).hexdigest()
            checkpoint_envelope_json=json.dumps(checkpoint_envelope,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False)
            checkpoint_envelope_digest=hashlib.sha256(checkpoint_envelope_json.encode("ascii")).hexdigest()
            event_fields={**fields,"receipt_sha256":record["receipt_sha256"],
                "checkpoint_envelope_sha256":record["checkpoint_envelope_sha256"],"previous_hash":record["previous_hash"]}
            event_hash=hashlib.sha256(json.dumps(event_fields,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False).encode("ascii")).hexdigest()
            prior_checkpoint=checkpoints.get(key_id)
            checkpoint_fork=(prior_checkpoint is not None and (
                fields["checkpoint_export_count"]<prior_checkpoint["export_count"]
                or (fields["checkpoint_export_count"]==prior_checkpoint["export_count"]
                    and (fields["checkpoint_head_hash"]!=prior_checkpoint["head_hash"]
                         or fields["checkpoint_sha256"]!=prior_checkpoint["checkpoint_sha256"]))
                or (fields["checkpoint_export_count"]>prior_checkpoint["export_count"]
                    and (fields["checkpoint_head_hash"]==prior_checkpoint["head_hash"]
                         or fields["checkpoint_sha256"]==prior_checkpoint["checkpoint_sha256"]))))
            if (not hmac.compare_digest(checkpoint_envelope_digest,str(record["checkpoint_envelope_sha256"]))
                or not hmac.compare_digest(receipt_digest,str(record["receipt_sha256"]))
                or fields["receipt_id"] in ids or fields["nonce"] in nonces
                or fields["anchor_sequence"]<=seq.get(key_id,0) or record["previous_hash"]!=previous
                or checkpoint_fork
                or not hmac.compare_digest(event_hash,str(record["event_hash"]))):
                raise ValueError("CONNECT anchor receipt export chain, replay, or evidence binding is invalid.")
            ids.add(fields["receipt_id"]); nonces.add(fields["nonce"]); seq[key_id]=fields["anchor_sequence"]
            checkpoints[key_id]={"export_count":fields["checkpoint_export_count"],
                "head_hash":fields["checkpoint_head_hash"],"checkpoint_sha256":fields["checkpoint_sha256"]}
            previous=record["event_hash"]
        return {"verified":True,"receipt_count":len(payload["receipts"]),"head_hash":previous,"export_sha256":digest}

    @classmethod
    def verify_consent_recovery_authority_delegation_verification_anchor_receipt_export_progression(
        cls, trusted_export, candidate_export, *, anchor_keys, checkpoint_keys, package_key, expected_package_key_id,
    ):
        trust={"anchor_keys":anchor_keys,"checkpoint_keys":checkpoint_keys,
            "package_key":package_key,"expected_package_key_id":expected_package_key_id}
        trusted=cls.verify_consent_recovery_authority_delegation_verification_anchor_receipt_export(trusted_export,**trust)
        candidate=cls.verify_consent_recovery_authority_delegation_verification_anchor_receipt_export(candidate_export,**trust)
        old=trusted_export["payload"]["receipts"]; new=candidate_export["payload"]["receipts"]
        if len(new)<len(old):
            raise ValueError("CONNECT anchor receipt export rollback detected.")
        for index,record in enumerate(old):
            if new[index]!=record:
                raise ValueError("CONNECT anchor receipt export trusted-prefix mismatch or fork detected.")
        return {"verified":True,"trusted_receipt_count":len(old),"candidate_receipt_count":len(new),
            "advanced":len(new)>len(old),"trusted_head_hash":trusted["head_hash"],"candidate_head_hash":candidate["head_hash"]}

    def list_consent_recovery_authority_delegation_verification_anchor_receipts(self,*,limit=100):
        if type(limit) is not int or not 1<=limit<=500:
            raise ValueError("CONNECT delegation verification anchor receipt limit must be between 1 and 500.")
        self.verify_consent_recovery_authority_delegation_verification_anchor_receipt_history()
        with self._connect() as db:
            rows=db.execute("""SELECT receipt_id,anchor_key_id,anchor_sequence,checkpoint_sha256,
                checkpoint_export_count,issued_at,previous_hash,event_hash
                FROM connect_authority_delegation_verification_anchor_receipts
                ORDER BY rowid DESC LIMIT ?""",(limit,)).fetchall()
        return [dict(row) for row in rows]

    def create_consent_recovery_authority_delegation_verification_export_registry_checkpoint(self):
        registry=self.verify_consent_recovery_authority_delegation_verification_export_registry()
        payload={"format":"parmar-connect-authority-delegation-verification-export-registry-checkpoint-v1",
                 "export_count":registry["export_count"],"head_hash":registry["head_hash"]}
        canonical=json.dumps(payload,sort_keys=True,separators=(",",":"),ensure_ascii=True,
                             allow_nan=False).encode("ascii")
        return {**payload,"checkpoint_sha256":hashlib.sha256(canonical).hexdigest()}

    @classmethod
    def sign_consent_recovery_authority_delegation_verification_export_registry_checkpoint(
        cls,checkpoint,*,key,key_id,
    ):
        if not isinstance(key,bytes) or len(key)<32:
            raise ValueError("CONNECT export-registry checkpoint key must be at least 32 bytes.")
        fields={"format","export_count","head_hash","checkpoint_sha256"}
        if not isinstance(checkpoint,dict) or set(checkpoint)!=fields:
            raise ValueError("CONNECT export-registry checkpoint shape is invalid.")
        payload={k:checkpoint[k] for k in ("format","export_count","head_hash")}
        canonical=json.dumps(payload,sort_keys=True,separators=(",",":"),ensure_ascii=True,
                             allow_nan=False).encode("ascii")
        digest=hashlib.sha256(canonical).hexdigest()
        if (payload["format"]!="parmar-connect-authority-delegation-verification-export-registry-checkpoint-v1"
            or type(payload["export_count"]) is not int or payload["export_count"]<0
            or not isinstance(payload["head_hash"],str) or len(payload["head_hash"])!=64
            or not hmac.compare_digest(str(checkpoint["checkpoint_sha256"]),digest)):
            raise ValueError("CONNECT export-registry checkpoint fields or digest are invalid.")
        return {"format":"parmar-connect-signed-authority-delegation-verification-export-registry-checkpoint-v1",
                "key_id":cls._backup_key_id(key_id),"checkpoint":checkpoint,
                "signature":hmac.new(key,canonical,hashlib.sha256).hexdigest()}

    @classmethod
    def verify_signed_consent_recovery_authority_delegation_verification_export_registry_checkpoint(
        cls,envelope,*,key,expected_key_id,
    ):
        if not isinstance(envelope,dict) or set(envelope)!={"format","key_id","checkpoint","signature"} or envelope["format"]!="parmar-connect-signed-authority-delegation-verification-export-registry-checkpoint-v1":
            raise ValueError("CONNECT signed export-registry checkpoint envelope is invalid.")
        if envelope["key_id"]!=cls._backup_key_id(expected_key_id):
            raise ValueError("CONNECT export-registry checkpoint key ID mismatch.")
        cp=envelope["checkpoint"]
        if not isinstance(cp,dict) or set(cp)!={"format","export_count","head_hash","checkpoint_sha256"}:
            raise ValueError("CONNECT export-registry checkpoint shape is invalid.")
        payload={k:cp[k] for k in ("format","export_count","head_hash")}
        canonical=json.dumps(payload,sort_keys=True,separators=(",",":"),ensure_ascii=True,
                             allow_nan=False).encode("ascii")
        digest=hashlib.sha256(canonical).hexdigest()
        if (payload["format"]!="parmar-connect-authority-delegation-verification-export-registry-checkpoint-v1"
            or type(payload["export_count"]) is not int or payload["export_count"]<0
            or not isinstance(payload["head_hash"],str) or len(payload["head_hash"])!=64
            or not hmac.compare_digest(str(cp["checkpoint_sha256"]),digest)
            or not isinstance(key,bytes) or len(key)<32
            or not isinstance(envelope["signature"],str)
            or not hmac.compare_digest(envelope["signature"],hmac.new(key,canonical,hashlib.sha256).hexdigest())):
            raise ValueError("CONNECT export-registry checkpoint signature or digest is invalid.")
        return dict(cp)

    @classmethod
    def verify_consent_recovery_authority_delegation_verification_export_registry_progression(
        cls,trusted_envelope,candidate_envelope,*,key,expected_key_id,
    ):
        trusted=cls.verify_signed_consent_recovery_authority_delegation_verification_export_registry_checkpoint(
            trusted_envelope,key=key,expected_key_id=expected_key_id)
        candidate=cls.verify_signed_consent_recovery_authority_delegation_verification_export_registry_checkpoint(
            candidate_envelope,key=key,expected_key_id=expected_key_id)
        if candidate["export_count"]<trusted["export_count"] or (
            candidate["export_count"]==trusted["export_count"] and candidate["head_hash"]!=trusted["head_hash"]):
            raise ValueError("CONNECT export-registry checkpoint rollback or fork detected.")
        return {"valid":True,"trusted_count":trusted["export_count"],
                "candidate_count":candidate["export_count"],"trusted_head":trusted["head_hash"],
                "candidate_head":candidate["head_hash"]}

    def create_consent_recovery_authority_delegation_verification_checkpoint(self):
        """Create a deterministic checkpoint over the successful verification-event chain."""
        history = self.verify_consent_recovery_authority_delegation_checkpoint_verification_history()
        checkpoint = {"format": "parmar-connect-authority-delegation-verification-checkpoint-v1",
                      "verification_count": history["verification_count"],
                      "head_hash": history["head_hash"]}
        canonical = json.dumps(checkpoint, sort_keys=True, separators=(",", ":"),
                               ensure_ascii=True, allow_nan=False).encode("ascii")
        return {**checkpoint, "checkpoint_sha256": hashlib.sha256(canonical).hexdigest()}

    @classmethod
    def sign_consent_recovery_authority_delegation_verification_checkpoint(
        cls, checkpoint, *, key, key_id,
    ):
        if not isinstance(key, bytes) or len(key) < 32:
            raise ValueError("CONNECT delegation verification checkpoint key must be at least 32 bytes.")
        fields = {"format", "verification_count", "head_hash", "checkpoint_sha256"}
        if not isinstance(checkpoint, dict) or set(checkpoint) != fields:
            raise ValueError("CONNECT delegation verification checkpoint shape is invalid.")
        payload = {k: checkpoint[k] for k in ("format", "verification_count", "head_hash")}
        if payload["format"] != "parmar-connect-authority-delegation-verification-checkpoint-v1" or type(payload["verification_count"]) is not int or payload["verification_count"] < 0 or not isinstance(payload["head_hash"], str) or len(payload["head_hash"]) != 64:
            raise ValueError("CONNECT delegation verification checkpoint fields are invalid.")
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                               ensure_ascii=True, allow_nan=False).encode("ascii")
        digest = hashlib.sha256(canonical).hexdigest()
        if not hmac.compare_digest(str(checkpoint["checkpoint_sha256"]), digest):
            raise ValueError("CONNECT delegation verification checkpoint digest mismatch.")
        return {"format": "parmar-connect-signed-authority-delegation-verification-checkpoint-v1",
                "key_id": cls._backup_key_id(key_id), "checkpoint": checkpoint,
                "signature": hmac.new(key, canonical, hashlib.sha256).hexdigest()}

    @classmethod
    def verify_signed_consent_recovery_authority_delegation_verification_checkpoint(
        cls, envelope, *, key, expected_key_id,
    ):
        if not isinstance(envelope, dict) or set(envelope) != {"format", "key_id", "checkpoint", "signature"} or envelope["format"] != "parmar-connect-signed-authority-delegation-verification-checkpoint-v1":
            raise ValueError("CONNECT signed delegation verification checkpoint shape is invalid.")
        if envelope["key_id"] != cls._backup_key_id(expected_key_id):
            raise ValueError("CONNECT delegation verification checkpoint key ID mismatch.")
        checkpoint = envelope["checkpoint"]
        payload_fields = {"format", "verification_count", "head_hash", "checkpoint_sha256"}
        if not isinstance(checkpoint, dict) or set(checkpoint) != payload_fields:
            raise ValueError("CONNECT delegation verification checkpoint shape is invalid.")
        payload = {k: checkpoint[k] for k in ("format", "verification_count", "head_hash")}
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                               ensure_ascii=True, allow_nan=False).encode("ascii")
        digest = hashlib.sha256(canonical).hexdigest()
        if (payload["format"] != "parmar-connect-authority-delegation-verification-checkpoint-v1"
            or type(payload["verification_count"]) is not int or payload["verification_count"] < 0
            or not isinstance(payload["head_hash"], str) or len(payload["head_hash"]) != 64
            or not hmac.compare_digest(str(checkpoint["checkpoint_sha256"]), digest)
            or not isinstance(key, bytes) or len(key) < 32
            or not isinstance(envelope["signature"], str)
            or not hmac.compare_digest(envelope["signature"], hmac.new(key, canonical, hashlib.sha256).hexdigest())):
            raise ValueError("CONNECT delegation verification checkpoint signature or digest is invalid.")
        return dict(checkpoint)

    @classmethod
    def _verified_consent_recovery_authority_histories(
        cls, initial_keys, histories, independent_recovery_keys=None,
        independent_recovery_delegations=None, independent_recovery_delegation_revocations=None,
    ):
        if not isinstance(initial_keys, dict) or not isinstance(histories, dict):
            raise ValueError("CONNECT recovery-authority trust histories are invalid.")
        independent_recovery_keys = independent_recovery_keys or {}
        if not isinstance(independent_recovery_keys, dict):
            raise ValueError("CONNECT independent authority-recovery trust mapping is invalid.")
        delegated_keys, delegated_grants = cls._verified_consent_recovery_authority_delegations(independent_recovery_keys, independent_recovery_delegations or [], independent_recovery_delegation_revocations or [])
        independent_recovery_keys = delegated_keys
        timelines = {}
        for authority_id, initial_key in initial_keys.items():
            safe_authority = cls._backup_key_id(authority_id)
            if not isinstance(initial_key, bytes) or len(initial_key) < 32:
                raise ValueError("CONNECT initial recovery-authority key is invalid.")
            history = histories.get(safe_authority)
            timeline = []
            if history is not None:
                if not isinstance(history, dict) or not {"initial_key_id", "rotations"} <= set(history) or set(history) - {
                    "initial_key_id", "rotations", "revocations", "recoveries"
                }:
                    raise ValueError("CONNECT recovery-authority history shape is invalid.")
                active_id = cls._backup_key_id(history["initial_key_id"])
                active_key = initial_key
                seen = {active_id}
                events = []
                revocations = {}
                recovered = set()
                for item in history.get("revocations", []):
                    if not isinstance(item, dict) or set(item) != {"certificate", "recovery_authority_key"}:
                        raise ValueError("CONNECT authority revocation entry shape is invalid.")
                    cert = item["certificate"]
                    if not isinstance(cert, dict):
                        raise ValueError("CONNECT authority revocation certificate is invalid.")
                    payload = cls._canonical_consent_recovery_authority_incident_payload(cert)
                    recovery_id = cls._backup_key_id(cert.get("recovery_authority_id"))
                    recovery_key = item["recovery_authority_key"]
                    trusted = independent_recovery_keys.get(recovery_id)
                    if recovery_id == safe_authority or not isinstance(trusted, bytes) or len(trusted) < 32 or not isinstance(recovery_key, bytes) or not hmac.compare_digest(trusted, recovery_key):
                        raise ValueError("CONNECT authority revocation signer is not independently trusted.")
                    if cert.get("authority_id") != safe_authority:
                        raise ValueError("CONNECT authority revocation targets another authority.")
                    grant = delegated_grants.get(recovery_id)
                    seq = cert.get("effective_sequence")
                    if isinstance(seq, bool) or not isinstance(seq, int) or seq < 1:
                        raise ValueError("CONNECT authority revocation sequence is invalid.")
                    if grant is not None and (safe_authority not in grant["scope"] or seq < grant["min"] or seq > grant["max"] or (grant.get("revoked_at") is not None and seq >= grant["revoked_at"])):
                        raise ValueError("CONNECT delegated authority is outside its target, sequence, or revocation scope.")
                    cls._backup_key_id(cert.get("revoked_key_id"))
                    cls._backup_key_id(cert.get("reason_code"))
                    revoked_id = cls._backup_key_id(cert.get("revoked_key_id"))
                    if revoked_id in revocations:
                        raise ValueError("CONNECT duplicate authority revocation detected.")
                    seq = cert.get("effective_sequence")
                    if isinstance(seq, bool) or not isinstance(seq, int) or seq < 1:
                        raise ValueError("CONNECT authority revocation sequence is invalid.")
                    issued_at = cert.get("issued_at")
                    if not isinstance(issued_at, str) or not issued_at or len(issued_at) > 64:
                        raise ValueError("CONNECT authority revocation timestamp is invalid.")
                    expected = hmac.new(recovery_key, payload, hashlib.sha256).hexdigest()
                    if not hmac.compare_digest(str(cert.get("signature", "")), expected):
                        raise ValueError("CONNECT authority revocation signature failed.")
                    revocations[revoked_id] = cert
                for item in history.get("recoveries", []):
                    if not isinstance(item, dict) or set(item) != {
                        "certificate", "recovery_authority_key", "replacement_key"
                    }:
                        raise ValueError("CONNECT authority recovery entry shape is invalid.")
                    cert = item["certificate"]
                    if not isinstance(cert, dict):
                        raise ValueError("CONNECT authority recovery certificate is invalid.")
                    payload = cls._canonical_consent_recovery_authority_incident_payload(cert, recovery=True)
                    recovery_id = cls._backup_key_id(cert.get("recovery_authority_id"))
                    recovery_key, replacement_key = item["recovery_authority_key"], item["replacement_key"]
                    trusted = independent_recovery_keys.get(recovery_id)
                    if recovery_id == safe_authority or not isinstance(trusted, bytes) or len(trusted) < 32 or not isinstance(recovery_key, bytes) or not hmac.compare_digest(trusted, recovery_key):
                        raise ValueError("CONNECT authority recovery signer is not independently trusted.")
                    if cert.get("authority_id") != safe_authority:
                        raise ValueError("CONNECT authority recovery targets another authority.")
                    grant = delegated_grants.get(recovery_id)
                    seq = cert.get("effective_sequence")
                    if grant is not None and (safe_authority not in grant["scope"] or isinstance(seq, bool) or not isinstance(seq, int) or seq < grant["min"] or seq > grant["max"] or (grant.get("revoked_at") is not None and seq >= grant["revoked_at"])):
                        raise ValueError("CONNECT delegated authority is outside its target, sequence, or revocation scope.")
                    revoked_id = cls._backup_key_id(cert.get("revoked_key_id"))
                    replacement_id = cls._backup_key_id(cert.get("replacement_key_id"))
                    cls._backup_key_id(cert.get("reason_code"))
                    issued_at = cert.get("issued_at")
                    if not isinstance(issued_at, str) or not issued_at or len(issued_at) > 64:
                        raise ValueError("CONNECT authority recovery timestamp is invalid.")
                    rev = revocations.get(revoked_id)
                    if rev is None or revoked_id in recovered:
                        raise ValueError("CONNECT authority recovery requires one unique matching revocation.")
                    if (rev.get("effective_sequence") != cert.get("effective_sequence")
                        or rev.get("reason_code") != cert.get("reason_code")
                        or rev.get("recovery_authority_id") != recovery_id):
                        raise ValueError("CONNECT authority recovery and revocation certificates conflict.")
                    if any(not isinstance(key, bytes) or len(key) < 32 for key in (recovery_key, replacement_key)):
                        raise ValueError("CONNECT authority recovery keys are invalid.")
                    if not hmac.compare_digest(str(cert.get("authority_signature", "")),
                        hmac.new(recovery_key, payload, hashlib.sha256).hexdigest()):
                        raise ValueError("CONNECT authority recovery authorization signature failed.")
                    if not hmac.compare_digest(str(cert.get("replacement_signature", "")),
                        hmac.new(replacement_key, payload, hashlib.sha256).hexdigest()):
                        raise ValueError("CONNECT authority replacement-key proof failed.")
                    recovered.add(revoked_id)
                    events.append((cert["effective_sequence"], "emergency", revoked_id, replacement_id, replacement_key))
                if recovered != set(revocations):
                    raise ValueError("CONNECT every authority revocation must have exactly one recovery.")
                for entry in history["rotations"]:
                    if not isinstance(entry, dict) or set(entry) != {"rotation", "old_key", "new_key"}:
                        raise ValueError("CONNECT recovery-authority rotation entry shape is invalid.")
                    cert = entry["rotation"]
                    if not isinstance(cert, dict):
                        raise ValueError("CONNECT recovery-authority rotation certificate is invalid.")
                    new_id = cls._backup_key_id(cert.get("new_key_id"))
                    sequence = cert.get("effective_sequence")
                    if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < 1:
                        raise ValueError("CONNECT recovery-authority rotation sequence is invalid.")
                    events.append((sequence, "rotation", entry))
                events.sort(key=lambda event: event[0])
                last_sequence = 0
                for event in events:
                    sequence, kind = event[0], event[1]
                    if sequence <= last_sequence:
                        raise ValueError("CONNECT recovery-authority incident cutovers must increase strictly.")
                    if kind == "rotation":
                        entry = event[2]
                        cert = entry["rotation"]
                        new_id = cls._backup_key_id(cert.get("new_key_id"))
                        old_key, new_key = entry["old_key"], entry["new_key"]
                        verified = cls.verify_consent_recovery_authority_rotation(
                            cert, old_key=old_key, new_key=new_key,
                            expected_authority_id=safe_authority,
                            expected_old_key_id=active_id, expected_new_key_id=new_id,
                        )
                        if new_id in seen or not isinstance(old_key, bytes) or not hmac.compare_digest(old_key, active_key):
                            raise ValueError("CONNECT recovery-authority rotation history is discontinuous or replays a key ID.")
                        active_id, active_key = new_id, new_key
                    else:
                        _seq, _kind, revoked_id, replacement_id, replacement_key = event
                        if revoked_id != active_id or replacement_id in seen:
                            raise ValueError("CONNECT emergency authority recovery must revoke the active key and use a new key ID.")
                        active_id, active_key = replacement_id, replacement_key
                    timeline.append((sequence, active_id, active_key))
                    seen.add(active_id)
                    last_sequence = sequence
            timelines[safe_authority] = (initial_key, timeline)
        if set(histories) - set(timelines):
            raise ValueError("CONNECT recovery-authority history contains an untrusted authority.")
        return timelines

    @staticmethod
    def _consent_recovery_authority_key_at_sequence(timelines, authority_id, sequence):
        entry = timelines.get(authority_id)
        if entry is None:
            raise ValueError("CONNECT recovery authority is not independently trusted.")
        key, rotations = entry
        for cutover, _key_id, replacement_key in rotations:
            if sequence < cutover:
                break
            key = replacement_key
        return key

    @staticmethod
    def _canonical_recovery_delivery_anchor_key_revocation_payload(certificate):
        fields = ("anchor_id", "revoked_key_id", "effective_sequence",
                  "issued_at", "reason_code", "authority_key_id")
        if not isinstance(certificate, dict) or set(certificate) != set(fields) | {"signature"}:
            raise ValueError("CONNECT anchor key-revocation certificate shape is invalid.")
        payload = {field: certificate[field] for field in fields}
        return json.dumps(payload, sort_keys=True, separators=(",", ":"),
                          ensure_ascii=True, allow_nan=False).encode("ascii")

    @classmethod
    def create_recovery_delivery_anchor_key_revocation(
        cls, *, anchor_id, revoked_key_id, effective_sequence, issued_at,
        reason_code, authority_key_id, recovery_authority_key,
    ):
        """Create an independently authorized revocation proof; no revoked-key signature is required."""
        safe_anchor = cls._backup_key_id(anchor_id)
        safe_revoked = cls._backup_key_id(revoked_key_id)
        safe_authority = cls._backup_key_id(authority_key_id)
        safe_reason = cls._backup_key_id(reason_code)
        if (isinstance(effective_sequence, bool) or not isinstance(effective_sequence, int)
            or effective_sequence < 1):
            raise ValueError("CONNECT anchor revocation effective sequence is invalid.")
        if not isinstance(issued_at, str) or not issued_at or len(issued_at) > 64:
            raise ValueError("CONNECT anchor revocation timestamp is invalid.")
        if not isinstance(recovery_authority_key, bytes) or len(recovery_authority_key) < 32:
            raise ValueError("CONNECT recovery-authority key must contain at least 32 bytes.")
        payload = {
            "anchor_id": safe_anchor, "revoked_key_id": safe_revoked,
            "effective_sequence": effective_sequence, "issued_at": issued_at,
            "reason_code": safe_reason, "authority_key_id": safe_authority,
        }
        canonical = cls._canonical_recovery_delivery_anchor_key_revocation_payload(
            {**payload, "signature": ""}
        )
        return {**payload, "signature": hmac.new(
            recovery_authority_key, canonical, hashlib.sha256
        ).hexdigest()}

    @classmethod
    def verify_recovery_delivery_anchor_key_revocation(
        cls, certificate, *, recovery_authority_key, expected_anchor_id,
        expected_revoked_key_id, expected_authority_key_id,
    ):
        """Verify an out-of-band recovery-authority revocation, independent of the compromised key."""
        canonical = cls._canonical_recovery_delivery_anchor_key_revocation_payload(certificate)
        expected = {
            "anchor_id": cls._backup_key_id(expected_anchor_id),
            "revoked_key_id": cls._backup_key_id(expected_revoked_key_id),
            "authority_key_id": cls._backup_key_id(expected_authority_key_id),
        }
        if any(certificate.get(field) != value for field, value in expected.items()):
            raise ValueError("CONNECT anchor key-revocation identity mismatch.")
        if not isinstance(recovery_authority_key, bytes) or len(recovery_authority_key) < 32:
            raise ValueError("CONNECT recovery-authority key must contain at least 32 bytes.")
        signature = hmac.new(recovery_authority_key, canonical, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(str(certificate.get("signature", "")), signature):
            raise ValueError("CONNECT anchor key-revocation authority signature verification failed.")
        sequence = certificate.get("effective_sequence")
        if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < 1:
            raise ValueError("CONNECT anchor revocation effective sequence is invalid.")
        issued_at = certificate.get("issued_at")
        if not isinstance(issued_at, str) or not issued_at or len(issued_at) > 64:
            raise ValueError("CONNECT anchor revocation timestamp is invalid.")
        reason = cls._backup_key_id(certificate.get("reason_code"))
        return {"verified": True, **expected, "effective_sequence": sequence,
                "issued_at": issued_at, "reason_code": reason}

    @classmethod
    def verify_recovery_delivery_validation_anchor_receipt_export_with_key_history_and_revocations(
        cls, package, *, anchor_id, initial_key_id, initial_key, rotations,
        revocations, recovery_authority_keys, checkpoint_keys, package_key,
        expected_package_key_id,
    ):
        """Verify normal key history plus independent-authority revocations.

        A revocation effective sequence is inclusive: receipts using that key
        at or after the sequence are rejected. Revocation does not trust a
        replacement key; that requires a separate recovery authorization.
        """
        safe_anchor = cls._backup_key_id(anchor_id)
        if not isinstance(revocations, list) or not isinstance(recovery_authority_keys, dict):
            raise ValueError("CONNECT anchor revocation trust inputs are invalid.")
        verified_revocations = []
        seen_revoked_ids = set()
        last_sequence = 0
        for item in revocations:
            if not isinstance(item, dict) or set(item) != {"certificate", "authority_key"}:
                raise ValueError("CONNECT anchor revocation entry shape is invalid.")
            certificate = item["certificate"]
            if not isinstance(certificate, dict):
                raise ValueError("CONNECT anchor revocation certificate is invalid.")
            authority_id = cls._backup_key_id(certificate.get("authority_key_id"))
            authority_key = item["authority_key"]
            trusted_authority_key = recovery_authority_keys.get(authority_id)
            if not isinstance(trusted_authority_key, bytes):
                raise ValueError("CONNECT recovery authority is not independently trusted.")
            if (not isinstance(authority_key, bytes)
                or not hmac.compare_digest(authority_key, trusted_authority_key)):
                raise ValueError("CONNECT recovery-authority key does not match trusted custody.")
            revoked_id = cls._backup_key_id(certificate.get("revoked_key_id"))
            if revoked_id in seen_revoked_ids:
                raise ValueError("CONNECT duplicate anchor key revocation detected.")
            result = cls.verify_recovery_delivery_anchor_key_revocation(
                certificate, recovery_authority_key=authority_key,
                expected_anchor_id=safe_anchor, expected_revoked_key_id=revoked_id,
                expected_authority_key_id=authority_id,
            )
            if result["effective_sequence"] <= last_sequence:
                raise ValueError("CONNECT anchor revocation sequence must increase strictly.")
            seen_revoked_ids.add(revoked_id)
            last_sequence = result["effective_sequence"]
            verified_revocations.append(result)

        if not isinstance(package, dict) or not isinstance(package.get("receipts"), list):
            raise ValueError("CONNECT anchor receipt export contents are invalid.")
        for entry in package["receipts"]:
            if not isinstance(entry, dict) or not isinstance(entry.get("receipt"), dict):
                raise ValueError("CONNECT anchor receipt export entry is invalid.")
            receipt = entry["receipt"]
            sequence, key_id = receipt.get("anchor_sequence"), receipt.get("anchor_key_id")
            if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < 1:
                raise ValueError("CONNECT receipt anchor sequence is invalid.")
            for revocation in verified_revocations:
                if key_id == revocation["revoked_key_id"] and sequence >= revocation["effective_sequence"]:
                    raise ValueError("CONNECT receipt uses a revoked anchor key at or after its revocation cutover.")
        result = cls.verify_recovery_delivery_validation_anchor_receipt_export_with_key_history(
            package, anchor_id=safe_anchor, initial_key_id=initial_key_id,
            initial_key=initial_key, rotations=rotations,
            checkpoint_keys=checkpoint_keys, package_key=package_key,
            expected_package_key_id=expected_package_key_id,
        )
        return {**result, "verified_revocation_count": len(verified_revocations),
                "revoked_key_ids": [item["revoked_key_id"] for item in verified_revocations]}



    @staticmethod
    def _canonical_recovery_delivery_anchor_key_recovery_payload(certificate):
        fields = (
            "anchor_id", "revoked_key_id", "replacement_key_id",
            "effective_sequence", "issued_at", "reason_code", "authority_key_id",
        )
        if not isinstance(certificate, dict) or set(certificate) != set(fields) | {
            "authority_signature", "replacement_signature"
        }:
            raise ValueError("CONNECT anchor key-recovery certificate shape is invalid.")
        payload = {field: certificate[field] for field in fields}
        return json.dumps(
            payload, sort_keys=True, separators=(",", ":"),
            ensure_ascii=True, allow_nan=False,
        ).encode("ascii")

    @classmethod
    def create_recovery_delivery_anchor_key_recovery(
        cls, *, anchor_id, revoked_key_id, replacement_key_id,
        effective_sequence, issued_at, reason_code, authority_key_id,
        recovery_authority_key, replacement_key,
    ):
        """Create independent-authority recovery proof plus replacement-key possession proof."""
        safe_anchor = cls._backup_key_id(anchor_id)
        safe_revoked = cls._backup_key_id(revoked_key_id)
        safe_replacement = cls._backup_key_id(replacement_key_id)
        safe_authority = cls._backup_key_id(authority_key_id)
        safe_reason = cls._backup_key_id(reason_code)
        if safe_revoked == safe_replacement:
            raise ValueError("CONNECT recovery replacement key must differ from the revoked key.")
        if (isinstance(effective_sequence, bool) or not isinstance(effective_sequence, int)
            or effective_sequence < 1):
            raise ValueError("CONNECT anchor recovery effective sequence is invalid.")
        if not isinstance(issued_at, str) or not issued_at or len(issued_at) > 64:
            raise ValueError("CONNECT anchor recovery timestamp is invalid.")
        if any(not isinstance(key, bytes) or len(key) < 32
               for key in (recovery_authority_key, replacement_key)):
            raise ValueError("CONNECT recovery authority and replacement keys must each contain at least 32 bytes.")
        payload = {
            "anchor_id": safe_anchor,
            "revoked_key_id": safe_revoked,
            "replacement_key_id": safe_replacement,
            "effective_sequence": effective_sequence,
            "issued_at": issued_at,
            "reason_code": safe_reason,
            "authority_key_id": safe_authority,
        }
        canonical = cls._canonical_recovery_delivery_anchor_key_recovery_payload({
            **payload, "authority_signature": "", "replacement_signature": "",
        })
        return {
            **payload,
            "authority_signature": hmac.new(
                recovery_authority_key, canonical, hashlib.sha256
            ).hexdigest(),
            "replacement_signature": hmac.new(
                replacement_key, canonical, hashlib.sha256
            ).hexdigest(),
        }

    @classmethod
    def verify_recovery_delivery_anchor_key_recovery(
        cls, certificate, *, recovery_authority_key, replacement_key,
        expected_anchor_id, expected_revoked_key_id,
        expected_replacement_key_id, expected_authority_key_id,
    ):
        """Verify independently authorized recovery and replacement-key possession."""
        canonical = cls._canonical_recovery_delivery_anchor_key_recovery_payload(certificate)
        expected = {
            "anchor_id": cls._backup_key_id(expected_anchor_id),
            "revoked_key_id": cls._backup_key_id(expected_revoked_key_id),
            "replacement_key_id": cls._backup_key_id(expected_replacement_key_id),
            "authority_key_id": cls._backup_key_id(expected_authority_key_id),
        }
        if any(certificate.get(field) != value for field, value in expected.items()):
            raise ValueError("CONNECT anchor key-recovery identity mismatch.")
        if expected["revoked_key_id"] == expected["replacement_key_id"]:
            raise ValueError("CONNECT recovery replacement key must differ from the revoked key.")
        if any(not isinstance(key, bytes) or len(key) < 32
               for key in (recovery_authority_key, replacement_key)):
            raise ValueError("CONNECT recovery authority and replacement keys must each contain at least 32 bytes.")
        authority_signature = hmac.new(
            recovery_authority_key, canonical, hashlib.sha256
        ).hexdigest()
        replacement_signature = hmac.new(
            replacement_key, canonical, hashlib.sha256
        ).hexdigest()
        if not hmac.compare_digest(
            str(certificate.get("authority_signature", "")), authority_signature
        ):
            raise ValueError("CONNECT anchor recovery authority signature verification failed.")
        if not hmac.compare_digest(
            str(certificate.get("replacement_signature", "")), replacement_signature
        ):
            raise ValueError("CONNECT anchor recovery replacement proof-of-possession verification failed.")
        sequence = certificate.get("effective_sequence")
        if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < 1:
            raise ValueError("CONNECT anchor recovery effective sequence is invalid.")
        issued_at = certificate.get("issued_at")
        if not isinstance(issued_at, str) or not issued_at or len(issued_at) > 64:
            raise ValueError("CONNECT anchor recovery timestamp is invalid.")
        reason = cls._backup_key_id(certificate.get("reason_code"))
        return {
            "verified": True, **expected,
            "effective_sequence": sequence, "issued_at": issued_at,
            "reason_code": reason,
        }

    @classmethod
    def verify_recovery_delivery_validation_anchor_receipt_export_with_recovery_history(
        cls, package, *, anchor_id, initial_key_id, initial_key,
        rotations, revocations, recoveries, recovery_authority_keys,
        checkpoint_keys, package_key, expected_package_key_id,
    ):
        """Verify normal rotations and independently authorized compromise recoveries.

        Each recovery must pair with a same-anchor, same-key, same-sequence
        revocation certificate. The recovery authority authorizes the new key;
        the replacement key separately proves possession. Effective sequence
        is inclusive and marks the first receipt that must use the replacement.
        """
        safe_anchor = cls._backup_key_id(anchor_id)
        active_id = cls._backup_key_id(initial_key_id)
        if not isinstance(initial_key, bytes) or len(initial_key) < 32:
            raise ValueError("CONNECT initial trusted anchor key must contain at least 32 bytes.")
        if not all(isinstance(value, list) for value in (rotations, revocations, recoveries)):
            raise ValueError("CONNECT recovery key-history inputs must be lists.")
        if not isinstance(recovery_authority_keys, dict):
            raise ValueError("CONNECT recovery-authority trust mapping is invalid.")

        trusted_keys = {active_id: initial_key}
        seen_ids = {active_id}
        events = []
        verified_revocations = {}
        verified_recoveries = []
        last_effective_sequence = 0

        for item in revocations:
            if not isinstance(item, dict) or set(item) != {"certificate", "authority_key"}:
                raise ValueError("CONNECT recovery revocation entry shape is invalid.")
            certificate = item["certificate"]
            if not isinstance(certificate, dict):
                raise ValueError("CONNECT recovery revocation certificate is invalid.")
            authority_id = cls._backup_key_id(certificate.get("authority_key_id"))
            authority_key = item["authority_key"]
            trusted_authority_key = recovery_authority_keys.get(authority_id)
            if (not isinstance(trusted_authority_key, bytes)
                or not isinstance(authority_key, bytes)
                or not hmac.compare_digest(authority_key, trusted_authority_key)):
                raise ValueError("CONNECT recovery authority is not independently trusted.")
            revoked_id = cls._backup_key_id(certificate.get("revoked_key_id"))
            if revoked_id in verified_revocations:
                raise ValueError("CONNECT duplicate or replayed recovery revocation detected.")
            verified = cls.verify_recovery_delivery_anchor_key_revocation(
                certificate, recovery_authority_key=authority_key,
                expected_anchor_id=safe_anchor, expected_revoked_key_id=revoked_id,
                expected_authority_key_id=authority_id,
            )
            verified_revocations[revoked_id] = {
                "certificate": certificate, "authority_key": authority_key,
                "verified": verified,
            }

        recovery_revoked_ids = set()
        for item in recoveries:
            if not isinstance(item, dict) or set(item) != {
                "certificate", "authority_key", "replacement_key"
            }:
                raise ValueError("CONNECT recovery certificate entry shape is invalid.")
            certificate = item["certificate"]
            if not isinstance(certificate, dict):
                raise ValueError("CONNECT recovery certificate is invalid.")
            authority_id = cls._backup_key_id(certificate.get("authority_key_id"))
            authority_key = item["authority_key"]
            trusted_authority_key = recovery_authority_keys.get(authority_id)
            if (not isinstance(trusted_authority_key, bytes)
                or not isinstance(authority_key, bytes)
                or not hmac.compare_digest(authority_key, trusted_authority_key)):
                raise ValueError("CONNECT recovery authority is not independently trusted.")
            revoked_id = cls._backup_key_id(certificate.get("revoked_key_id"))
            replacement_id = cls._backup_key_id(certificate.get("replacement_key_id"))
            if revoked_id in recovery_revoked_ids:
                raise ValueError("CONNECT duplicate or replayed recovery certificate detected.")
            revocation = verified_revocations.get(revoked_id)
            if revocation is None:
                raise ValueError("CONNECT recovery certificate has no matching trusted revocation.")
            revocation_payload = revocation["verified"]
            if (revocation_payload["effective_sequence"] != certificate.get("effective_sequence")
                or revocation_payload["authority_key_id"] != authority_id
                or revocation_payload["anchor_id"] != safe_anchor
                or revocation_payload["reason_code"] != cls._backup_key_id(certificate.get("reason_code"))):
                raise ValueError("CONNECT recovery and revocation cutover certificates conflict.")
            if not hmac.compare_digest(revocation["authority_key"], authority_key):
                raise ValueError("CONNECT recovery and revocation authority custody mismatch.")
            replacement_key = item["replacement_key"]
            verified = cls.verify_recovery_delivery_anchor_key_recovery(
                certificate, recovery_authority_key=authority_key,
                replacement_key=replacement_key, expected_anchor_id=safe_anchor,
                expected_revoked_key_id=revoked_id,
                expected_replacement_key_id=replacement_id,
                expected_authority_key_id=authority_id,
            )
            recovery_revoked_ids.add(revoked_id)
            events.append((verified["effective_sequence"], "recovery", {
                "certificate": certificate, "authority_key": authority_key,
                "replacement_key": replacement_key, "verified": verified,
            }))

        if recovery_revoked_ids != set(verified_revocations):
            raise ValueError("CONNECT every recovery revocation must have exactly one replacement authorization.")

        for item in rotations:
            if not isinstance(item, dict) or set(item) != {"rotation", "old_key", "new_key"}:
                raise ValueError("CONNECT anchor key-history entry shape is invalid.")
            rotation = item["rotation"]
            if not isinstance(rotation, dict):
                raise ValueError("CONNECT anchor key-history certificate is invalid.")
            sequence = rotation.get("effective_sequence")
            if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < 1:
                raise ValueError("CONNECT anchor key-history cutover sequence is invalid.")
            events.append((sequence, "rotation", item))

        events.sort(key=lambda event: event[0])
        for sequence, event_type, item in events:
            if sequence <= last_effective_sequence:
                raise ValueError("CONNECT recovery key-history cutover sequences must increase strictly.")
            if event_type == "rotation":
                rotation = item["rotation"]
                old_id = cls._backup_key_id(rotation.get("old_key_id"))
                new_id = cls._backup_key_id(rotation.get("new_key_id"))
                if rotation.get("anchor_id") != safe_anchor or old_id != active_id:
                    raise ValueError("CONNECT anchor key-history identity or continuity mismatch.")
                if new_id in seen_ids:
                    raise ValueError("CONNECT anchor key history contains a duplicate key ID or cycle.")
                old_key, new_key = item["old_key"], item["new_key"]
                if not isinstance(old_key, bytes) or not hmac.compare_digest(old_key, trusted_keys[active_id]):
                    raise ValueError("CONNECT anchor key history does not continue the active trusted key.")
                cls.verify_recovery_delivery_anchor_key_rotation(
                    rotation, old_key=old_key, new_key=new_key,
                    expected_anchor_id=safe_anchor, expected_old_key_id=active_id,
                    expected_new_key_id=new_id,
                )
            else:
                certificate = item["certificate"]
                revoked_id = item["verified"]["revoked_key_id"]
                replacement_id = item["verified"]["replacement_key_id"]
                if revoked_id != active_id:
                    raise ValueError("CONNECT recovery must revoke the currently active anchor key.")
                if replacement_id in seen_ids:
                    raise ValueError("CONNECT recovery replacement key ID is duplicate or replayed.")
                new_key = item["replacement_key"]
                trusted_keys[replacement_id] = new_key
                seen_ids.add(replacement_id)
                active_id = replacement_id
                last_effective_sequence = sequence
                verified_recoveries.append({
                    "revoked_key_id": revoked_id,
                    "replacement_key_id": replacement_id,
                    "effective_sequence": sequence,
                    "authority_key_id": item["verified"]["authority_key_id"],
                })
                continue
            trusted_keys[new_id] = new_key
            seen_ids.add(new_id)
            active_id = new_id
            last_effective_sequence = sequence

        if not isinstance(package, dict) or not isinstance(package.get("receipts"), list):
            raise ValueError("CONNECT anchor receipt export contents are invalid.")
        for entry in package["receipts"]:
            if not isinstance(entry, dict) or not isinstance(entry.get("receipt"), dict):
                raise ValueError("CONNECT anchor receipt export entry is invalid.")
            receipt = entry["receipt"]
            sequence = receipt.get("anchor_sequence")
            if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < 1:
                raise ValueError("CONNECT receipt anchor sequence is invalid.")
            expected_id = cls._backup_key_id(initial_key_id)
            for effective, event_type, event in events:
                if sequence < effective:
                    break
                expected_id = (
                    event["verified"]["replacement_key_id"]
                    if event_type == "recovery"
                    else cls._backup_key_id(event["rotation"].get("new_key_id"))
                )
            if receipt.get("anchor_key_id") != expected_id:
                raise ValueError("CONNECT receipt key ID violates the verified recovery cutover.")
        result = cls.verify_recovery_delivery_validation_anchor_receipt_export(
            package, receipt_keys=trusted_keys, checkpoint_keys=checkpoint_keys,
            package_key=package_key, expected_package_key_id=expected_package_key_id,
        )
        return {
            **result, "anchor_id": safe_anchor,
            "verified_key_ids": list(trusted_keys),
            "verified_rotation_count": sum(1 for _, kind, _ in events if kind == "rotation"),
            "verified_revocation_count": len(verified_revocations),
            "verified_recovery_count": len(verified_recoveries),
            "recovered_key_ids": [item["replacement_key_id"] for item in verified_recoveries],
            "verified_recoveries": verified_recoveries,
        }

    @classmethod
    def verify_recovery_delivery_validation_anchor_receipt_export_progression_with_recovery_history(
        cls, trusted_package, candidate_package, **trust,
    ):
        """Verify trusted and candidate exports under identical recovery key history."""
        trusted = cls.verify_recovery_delivery_validation_anchor_receipt_export_with_recovery_history(
            trusted_package, **trust
        )
        candidate = cls.verify_recovery_delivery_validation_anchor_receipt_export_with_recovery_history(
            candidate_package, **trust
        )
        trusted_entries = trusted_package["receipts"]
        candidate_entries = candidate_package["receipts"]
        if len(candidate_entries) < len(trusted_entries):
            raise ValueError("CONNECT portable anchor receipt export rollback detected.")
        for index, trusted_entry in enumerate(trusted_entries):
            if candidate_entries[index]["event"] != trusted_entry["event"]:
                raise ValueError("CONNECT portable anchor receipt export trusted-prefix mismatch or fork detected.")
        return {
            "verified": True,
            "trusted_receipt_count": trusted["receipt_count"],
            "candidate_receipt_count": candidate["receipt_count"],
            "advanced": candidate["receipt_count"] > trusted["receipt_count"],
            "trusted_prefix_head_hash": trusted["head_hash"],
            "candidate_head_hash": candidate["head_hash"],
            "candidate_package_sha256": candidate["package_sha256"],
            "verified_recovery_count": candidate["verified_recovery_count"],
            "recovered_key_ids": candidate["recovered_key_ids"],
        }

    @staticmethod
    def _canonical_recovery_delivery_anchor_key_rotation_payload(rotation):
        fields = ("anchor_id", "old_key_id", "new_key_id", "effective_sequence", "issued_at")
        if not isinstance(rotation, dict) or set(rotation) != set(fields) | {"old_signature", "new_signature"}:
            raise ValueError("CONNECT anchor key-rotation envelope shape is invalid.")
        payload = {field: rotation[field] for field in fields}
        return json.dumps(payload, sort_keys=True, separators=(",", ":"),
                          ensure_ascii=True, allow_nan=False).encode("ascii")

    @classmethod
    def verify_recovery_delivery_validation_anchor_receipt_export_with_key_history(
        cls, package, *, anchor_id, initial_key_id, initial_key, rotations,
        checkpoint_keys, package_key, expected_package_key_id,
    ):
        """Verify receipt signatures against an explicitly trusted, dual-signed key history.

        A rotation's effective_sequence is the first receipt sequence using its new key.
        """
        safe_anchor = cls._backup_key_id(anchor_id)
        active_id = cls._backup_key_id(initial_key_id)
        if not isinstance(initial_key, bytes) or len(initial_key) < 32:
            raise ValueError("CONNECT initial trusted anchor key must contain at least 32 bytes.")
        if not isinstance(rotations, list):
            raise ValueError("CONNECT anchor key history rotations must be a list.")
        active_key = initial_key
        trusted_keys = {active_id: initial_key}
        seen_ids = {active_id}
        last_effective_sequence = 0
        verified_rotations = []
        for item in rotations:
            if not isinstance(item, dict) or set(item) != {"rotation", "old_key", "new_key"}:
                raise ValueError("CONNECT anchor key history entry shape is invalid.")
            rotation = item["rotation"]
            if not isinstance(rotation, dict):
                raise ValueError("CONNECT anchor key history certificate is invalid.")
            old_id = cls._backup_key_id(rotation.get("old_key_id"))
            new_id = cls._backup_key_id(rotation.get("new_key_id"))
            if rotation.get("anchor_id") != safe_anchor or old_id != active_id:
                raise ValueError("CONNECT anchor key history identity or continuity mismatch.")
            if new_id in seen_ids:
                raise ValueError("CONNECT anchor key history contains a duplicate key ID or cycle.")
            effective = rotation.get("effective_sequence")
            if (isinstance(effective, bool) or not isinstance(effective, int)
                or effective <= last_effective_sequence):
                raise ValueError("CONNECT anchor key history cutover sequence is not strictly increasing.")
            old_key, new_key = item["old_key"], item["new_key"]
            if not isinstance(old_key, bytes) or not hmac.compare_digest(old_key, active_key):
                raise ValueError("CONNECT anchor key history does not continue the explicitly trusted key.")
            cls.verify_recovery_delivery_anchor_key_rotation(
                rotation, old_key=old_key, new_key=new_key,
                expected_anchor_id=safe_anchor, expected_old_key_id=active_id,
                expected_new_key_id=new_id,
            )
            trusted_keys[new_id] = new_key
            seen_ids.add(new_id)
            verified_rotations.append({
                "anchor_id": safe_anchor, "old_key_id": active_id,
                "new_key_id": new_id, "effective_sequence": effective,
            })
            active_id, active_key = new_id, new_key
            last_effective_sequence = effective

        if not isinstance(package, dict) or not isinstance(package.get("receipts"), list):
            raise ValueError("CONNECT anchor receipt export contents are invalid.")
        for entry in package["receipts"]:
            if not isinstance(entry, dict) or not isinstance(entry.get("receipt"), dict):
                raise ValueError("CONNECT anchor receipt export entry is invalid.")
            receipt = entry["receipt"]
            if cls._backup_key_id(receipt.get("anchor_key_id")) != safe_anchor:
                raise ValueError("CONNECT receipt belongs to a different anchor identity.")
            sequence = receipt.get("anchor_sequence")
            if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < 1:
                raise ValueError("CONNECT receipt anchor sequence is invalid.")
            expected_id = cls._backup_key_id(initial_key_id)
            for verified in verified_rotations:
                if sequence >= verified["effective_sequence"]:
                    expected_id = verified["new_key_id"]
                else:
                    break
            if receipt.get("anchor_key_id") != expected_id:
                raise ValueError("CONNECT receipt key ID violates the verified rotation cutover.")
        result = cls.verify_recovery_delivery_validation_anchor_receipt_export(
            package, receipt_keys=trusted_keys, checkpoint_keys=checkpoint_keys,
            package_key=package_key, expected_package_key_id=expected_package_key_id,
        )
        return {**result, "anchor_id": safe_anchor,
                "verified_key_ids": list(trusted_keys),
                "verified_rotation_count": len(verified_rotations)}

    @classmethod
    def verify_recovery_delivery_validation_anchor_receipt_export_progression_with_key_history(
        cls, trusted_package, candidate_package, *, anchor_id, initial_key_id,
        initial_key, rotations, checkpoint_keys, package_key, expected_package_key_id,
    ):
        """Verify both exports against the same caller-supplied rotation trust chain."""
        common = {
            "anchor_id": anchor_id, "initial_key_id": initial_key_id,
            "initial_key": initial_key, "rotations": rotations,
            "checkpoint_keys": checkpoint_keys, "package_key": package_key,
            "expected_package_key_id": expected_package_key_id,
        }
        trusted = cls.verify_recovery_delivery_validation_anchor_receipt_export_with_key_history(
            trusted_package, **common
        )
        candidate = cls.verify_recovery_delivery_validation_anchor_receipt_export_with_key_history(
            candidate_package, **common
        )
        trusted_entries = trusted_package["receipts"]
        candidate_entries = candidate_package["receipts"]
        if len(candidate_entries) < len(trusted_entries):
            raise ValueError("CONNECT portable anchor receipt export rollback detected.")
        for index, trusted_entry in enumerate(trusted_entries):
            if candidate_entries[index]["event"] != trusted_entry["event"]:
                raise ValueError("CONNECT portable anchor receipt export trusted-prefix mismatch or fork detected.")
        return {
            "verified": True, "trusted_receipt_count": trusted["receipt_count"],
            "candidate_receipt_count": candidate["receipt_count"],
            "advanced": candidate["receipt_count"] > trusted["receipt_count"],
            "trusted_prefix_head_hash": trusted["head_hash"],
            "candidate_head_hash": candidate["head_hash"],
            "candidate_package_sha256": candidate["package_sha256"],
            "verified_rotation_count": candidate["verified_rotation_count"],
            "verified_key_ids": candidate["verified_key_ids"],
        }

    @classmethod
    def create_recovery_delivery_anchor_key_rotation(
        cls, *, anchor_id, old_key_id, new_key_id, effective_sequence, issued_at,
        old_key, new_key,
    ):
        """Create dual-control proof binding old and replacement anchor keys."""
        safe_anchor = cls._backup_key_id(anchor_id)
        safe_old = cls._backup_key_id(old_key_id)
        safe_new = cls._backup_key_id(new_key_id)
        if safe_old == safe_new or not isinstance(effective_sequence, int) or isinstance(effective_sequence, bool) or effective_sequence < 1:
            raise ValueError("CONNECT anchor key-rotation identifiers or sequence are invalid.")
        if not isinstance(issued_at, str) or not issued_at or len(issued_at) > 64:
            raise ValueError("CONNECT anchor key-rotation timestamp is invalid.")
        if any(not isinstance(key, bytes) or len(key) < 32 for key in (old_key, new_key)):
            raise ValueError("CONNECT anchor rotation keys must each contain at least 32 bytes.")
        payload = {"anchor_id": safe_anchor, "old_key_id": safe_old, "new_key_id": safe_new,
                   "effective_sequence": effective_sequence, "issued_at": issued_at}
        canonical = cls._canonical_recovery_delivery_anchor_key_rotation_payload(
            {**payload, "old_signature": "", "new_signature": ""}
        )
        return {**payload,
                "old_signature": hmac.new(old_key, canonical, hashlib.sha256).hexdigest(),
                "new_signature": hmac.new(new_key, canonical, hashlib.sha256).hexdigest()}

    @classmethod
    def verify_recovery_delivery_anchor_key_rotation(
        cls, rotation, *, old_key, new_key, expected_anchor_id,
        expected_old_key_id, expected_new_key_id,
    ):
        """Verify dual-signed rotation proof; callers enforce sequence cutover and custody."""
        canonical = cls._canonical_recovery_delivery_anchor_key_rotation_payload(rotation)
        expected = {
            "anchor_id": cls._backup_key_id(expected_anchor_id),
            "old_key_id": cls._backup_key_id(expected_old_key_id),
            "new_key_id": cls._backup_key_id(expected_new_key_id),
        }
        if any(rotation.get(field) != value for field, value in expected.items()):
            raise ValueError("CONNECT anchor key-rotation identity mismatch.")
        if any(not isinstance(key, bytes) or len(key) < 32 for key in (old_key, new_key)):
            raise ValueError("CONNECT anchor rotation keys must each contain at least 32 bytes.")
        old_sig = hmac.new(old_key, canonical, hashlib.sha256).hexdigest()
        new_sig = hmac.new(new_key, canonical, hashlib.sha256).hexdigest()
        if (not hmac.compare_digest(str(rotation.get("old_signature", "")), old_sig)
            or not hmac.compare_digest(str(rotation.get("new_signature", "")), new_sig)):
            raise ValueError("CONNECT anchor key-rotation dual signature verification failed.")
        sequence = rotation.get("effective_sequence")
        if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < 1:
            raise ValueError("CONNECT anchor key-rotation effective sequence is invalid.")
        issued_at = rotation.get("issued_at")
        if not isinstance(issued_at, str) or not issued_at or len(issued_at) > 64:
            raise ValueError("CONNECT anchor key-rotation timestamp is invalid.")
        return {"verified": True, **expected, "effective_sequence": sequence,
                "issued_at": issued_at}

    @staticmethod
    def _anchor_trust_decision_retention_policy_descriptor(policy_version="1.0.0"):
        """Return the immutable, explicitly versioned retention evaluation rules."""
        if policy_version != "1.0.0":
            raise ValueError("CONNECT retention policy version is not supported.")
        return {
            "policy_id": "parmar-decision-retention",
            "version": "1.0.0",
            "rules": [
                "verify_complete_signed_retention_history_before_evaluation",
                "apply_only_directives_issued_at_or_before_as_of",
                "preserve_signed_ledger_order",
                "active_legal_hold_blocks_expiry_eligibility",
                "release_requires_a_previously_active_hold",
                "expiry_is_eligibility_only_never_destructive_purge",
                "invalid_or_missing_evidence_fails_closed",
            ],
        }

    @classmethod
    def verify_consent_recovery_authority_delegation_verification_anchor_trust_decision_retention_policy_binding(
        cls, policy_binding, *, expected_policy_id=None, expected_policy_version=None,
        expected_ruleset_sha256=None,
    ):
        """Independently verify an exported retention result's immutable policy identity."""
        if not isinstance(policy_binding, dict):
            raise ValueError("CONNECT retention policy binding is invalid.")
        required = {"policy_id", "policy_version", "policy_ruleset_sha256"}
        if set(policy_binding) != required:
            raise ValueError("CONNECT retention policy binding shape is invalid.")
        policy = cls._anchor_trust_decision_retention_policy_descriptor(
            policy_binding["policy_version"])
        canonical = json.dumps(policy, sort_keys=True, separators=(",", ":"),
                               ensure_ascii=True, allow_nan=False).encode("ascii")
        digest = hashlib.sha256(canonical).hexdigest()
        if (policy_binding["policy_id"] != policy["policy_id"]
            or not hmac.compare_digest(str(policy_binding["policy_ruleset_sha256"]), digest)
            or (expected_policy_id is not None and expected_policy_id != policy["policy_id"])
            or (expected_policy_version is not None and expected_policy_version != policy["version"])
            or (expected_ruleset_sha256 is not None
                and not hmac.compare_digest(str(expected_ruleset_sha256), digest))):
            raise ValueError("CONNECT retention policy binding does not match the trusted policy descriptor.")
        return {"verified": True, "policy_id": policy["policy_id"],
                "policy_version": policy["version"], "policy_ruleset_sha256": digest}

    @classmethod
    def get_consent_recovery_authority_delegation_verification_anchor_trust_decision_retention_status_from_export(
        cls, package, *, actor_keys, package_key, expected_package_key_id,
        decision_id, as_of, policy_version="1.0.0",
    ):
        """Evaluate portable retention evidence under a named, versioned policy."""
        policy = cls._anchor_trust_decision_retention_policy_descriptor(policy_version)
        policy_digest = hashlib.sha256(json.dumps(
            policy, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
            allow_nan=False).encode("ascii")).hexdigest()
        safe_id = cls._backup_key_id(decision_id)
        try:
            instant = datetime.fromisoformat(as_of.replace("Z", "+00:00"))
        except (AttributeError, ValueError) as exc:
            raise ValueError("CONNECT retention evaluation timestamp is invalid.") from exc
        if instant.tzinfo is None or instant.utcoffset() is None:
            raise ValueError("CONNECT retention evaluation timestamp must include a timezone.")
        verified = cls.verify_consent_recovery_authority_delegation_verification_anchor_trust_decision_retention_history_export(
            package, actor_keys=actor_keys, package_key=package_key,
            expected_package_key_id=expected_package_key_id,
        )
        selected = []
        for item in package["events"]:
            event = item["event"]
            if event["decision_id"] != safe_id:
                continue
            try:
                issued = datetime.fromisoformat(event["issued_at"].replace("Z", "+00:00"))
            except (AttributeError, ValueError) as exc:
                raise ValueError("CONNECT retention directive timestamp is invalid.") from exc
            if issued.tzinfo is None or issued.utcoffset() is None:
                raise ValueError("CONNECT retention directive timestamp must include a timezone.")
            if issued <= instant:
                selected.append(event)
        if not selected:
            return {"verified": True, "decision_id": safe_id, "status": "unclassified",
                    "held": False, "expiry_eligible": False,
                    "evaluated_directive_count": 0, "history_head_hash": verified["head_hash"],
                    "policy_id": policy["policy_id"], "policy_version": policy["version"],
                    "policy_ruleset_sha256": policy_digest}
        held, deadline = False, None
        for event in selected:
            if event["action"] == "retain":
                deadline = datetime.fromisoformat(event["retention_until"].replace("Z", "+00:00"))
            elif event["action"] == "hold":
                held = True
            elif event["action"] == "release":
                held = False
        expired = deadline is not None and instant >= deadline
        status = "legal_hold" if held else ("retention_expired" if expired else "retained")
        return {"verified": True, "decision_id": safe_id, "status": status,
                "held": held, "retention_until": deadline.isoformat() if deadline else None,
                "expiry_eligible": bool(expired and not held),
                "destructive_purge_performed": False,
                "evaluated_directive_count": len(selected),
                "history_head_hash": verified["head_hash"],
                "policy_id": policy["policy_id"], "policy_version": policy["version"],
                "policy_ruleset_sha256": policy_digest}

