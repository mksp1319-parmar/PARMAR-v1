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
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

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


class SQLiteInvitationRegistry(InvitationRegistry):
    """SQLite-backed, transactionally single-use invitation repository."""

    def __init__(self, database_path: str | Path) -> None:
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
            """)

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
