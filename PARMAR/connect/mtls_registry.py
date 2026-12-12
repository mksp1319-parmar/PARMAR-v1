"""Persistent lifecycle management for trusted CONNECT mTLS certificates.

Provisioning must supply DER bytes obtained through an independently verified
certificate-enrolment process. This store does not parse or validate a CA chain.
The live TLS server remains responsible for chain, validity, and client-auth
verification before the peer certificate reaches the resolver.
"""
from __future__ import annotations

import hashlib
import os
import sqlite3
import stat
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .client_auth import VerifiedClientIdentity


@dataclass(frozen=True)
class MTLSCertificateRecord:
    fingerprint: str
    identity: VerifiedClientIdentity
    status: str
    created_at: datetime
    expires_at: datetime
    revoked_at: datetime | None
    rotated_from: str | None


class SQLiteMTLSClientRegistry:
    """Private SQLite registry supporting registration, rotation and revocation."""

    def __init__(self, database_path: str | Path) -> None:
        path = Path(database_path).expanduser()
        if not path.is_absolute():
            path = Path.cwd() / path
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if stat.S_IMODE(path.parent.stat().st_mode) & 0o077:
            raise ValueError("mTLS registry directory must be private (mode 0700).")
        if path.is_symlink():
            raise ValueError("mTLS registry database must not be a symbolic link.")
        if not path.exists():
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(fd)
        if not path.is_file():
            raise ValueError("mTLS registry database must be a regular file.")
        os.chmod(path, 0o600)
        self.database_path = str(path)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        path = Path(self.database_path)
        if path.is_symlink() or not path.is_file():
            raise OSError("mTLS registry database is unavailable.")
        db = sqlite3.connect(self.database_path, timeout=10.0, isolation_level=None)
        os.chmod(path, 0o600)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA busy_timeout=10000")
        db.execute("PRAGMA foreign_keys=ON")
        return db

    def _initialize(self) -> None:
        with self._connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("""
                CREATE TABLE IF NOT EXISTS connect_mtls_certificates (
                    fingerprint TEXT PRIMARY KEY,
                    client_id TEXT NOT NULL,
                    client_name TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('active','revoked','expired')),
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    revoked_at TEXT,
                    rotated_from TEXT,
                    FOREIGN KEY(rotated_from) REFERENCES connect_mtls_certificates(fingerprint)
                )
            """)
            db.execute("""CREATE INDEX IF NOT EXISTS idx_connect_mtls_client_status
                          ON connect_mtls_certificates(client_id,status,expires_at)""")

    @staticmethod
    def fingerprint(certificate_der: bytes) -> str:
        if not isinstance(certificate_der, bytes) or not certificate_der or len(certificate_der) > 65536:
            raise ValueError("A bounded DER client certificate is required.")
        return hashlib.sha256(certificate_der).hexdigest()

    @staticmethod
    def _now(value: datetime | None) -> datetime:
        current = value or datetime.now(timezone.utc)
        if current.tzinfo is None or current.utcoffset() is None:
            raise ValueError("mTLS lifecycle timestamps must be timezone-aware.")
        return current.astimezone(timezone.utc)

    @staticmethod
    def _lifetime(ttl_days: int) -> int:
        if isinstance(ttl_days, bool) or not isinstance(ttl_days, int) or not 1 <= ttl_days <= 397:
            raise ValueError("Certificate registration lifetime must be 1–397 days.")
        return ttl_days

    @staticmethod
    def _record(row: sqlite3.Row) -> MTLSCertificateRecord:
        return MTLSCertificateRecord(
            fingerprint=row["fingerprint"],
            identity=VerifiedClientIdentity(row["client_id"], row["client_name"]),
            status=row["status"],
            created_at=datetime.fromisoformat(row["created_at"]),
            expires_at=datetime.fromisoformat(row["expires_at"]),
            revoked_at=datetime.fromisoformat(row["revoked_at"]) if row["revoked_at"] else None,
            rotated_from=row["rotated_from"],
        )

    def register(
        self,
        *,
        certificate_der: bytes,
        identity: VerifiedClientIdentity,
        ttl_days: int = 90,
        now: datetime | None = None,
    ) -> MTLSCertificateRecord:
        if type(identity) is not VerifiedClientIdentity:
            raise TypeError("A validated client identity is required.")
        current = self._now(now)
        expires = current + timedelta(days=self._lifetime(ttl_days))
        fingerprint = self.fingerprint(certificate_der)
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                db.execute(
                    """INSERT INTO connect_mtls_certificates
                    (fingerprint,client_id,client_name,status,created_at,expires_at)
                    VALUES (?,?,?,'active',?,?)""",
                    (fingerprint, identity.client_id, identity.client_name,
                     current.isoformat(), expires.isoformat()),
                )
                row = db.execute(
                    "SELECT * FROM connect_mtls_certificates WHERE fingerprint=?",
                    (fingerprint,),
                ).fetchone()
                db.commit()
                return self._record(row)
            except Exception:
                db.rollback()
                raise

    def rotate(
        self,
        *,
        old_fingerprint: str,
        new_certificate_der: bytes,
        identity: VerifiedClientIdentity,
        ttl_days: int = 90,
        now: datetime | None = None,
    ) -> MTLSCertificateRecord:
        old = self._valid_fingerprint(old_fingerprint)
        new = self.fingerprint(new_certificate_der)
        if old == new:
            raise ValueError("Rotation requires a different certificate.")
        if type(identity) is not VerifiedClientIdentity:
            raise TypeError("A validated client identity is required.")
        current = self._now(now)
        expires = current + timedelta(days=self._lifetime(ttl_days))
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                previous = db.execute(
                    "SELECT * FROM connect_mtls_certificates WHERE fingerprint=?",
                    (old,),
                ).fetchone()
                if previous is None or previous["status"] != "active" or datetime.fromisoformat(previous["expires_at"]) <= current:
                    raise PermissionError("The existing certificate is not active.")
                if previous["client_id"] != identity.client_id:
                    raise PermissionError("Certificate rotation cannot change client identity.")
                db.execute(
                    """INSERT INTO connect_mtls_certificates
                    (fingerprint,client_id,client_name,status,created_at,expires_at,rotated_from)
                    VALUES (?,?,?,'active',?,?,?)""",
                    (new, identity.client_id, identity.client_name, current.isoformat(),
                     expires.isoformat(), old),
                )
                db.execute(
                    """UPDATE connect_mtls_certificates SET status='revoked',revoked_at=?
                    WHERE fingerprint=? AND status='active'""",
                    (current.isoformat(), old),
                )
                row = db.execute(
                    "SELECT * FROM connect_mtls_certificates WHERE fingerprint=?",
                    (new,),
                ).fetchone()
                db.commit()
                return self._record(row)
            except Exception:
                db.rollback()
                raise

    @staticmethod
    def _valid_fingerprint(value: str) -> str:
        import re
        if not isinstance(value, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", value):
            raise ValueError("A SHA-256 certificate fingerprint is required.")
        return value.lower()

    def revoke(self, *, fingerprint: str, now: datetime | None = None) -> bool:
        key = self._valid_fingerprint(fingerprint)
        current = self._now(now)
        with self._connect() as db:
            changed = db.execute(
                """UPDATE connect_mtls_certificates SET status='revoked',revoked_at=?
                WHERE fingerprint=? AND status='active'""",
                (current.isoformat(), key),
            )
            return changed.rowcount == 1

    def resolve_fingerprint(
        self, fingerprint: str, *, now: datetime | None = None
    ) -> VerifiedClientIdentity | None:
        try:
            key = self._valid_fingerprint(fingerprint)
            current = self._now(now)
        except (TypeError, ValueError):
            return None
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                row = db.execute(
                    "SELECT * FROM connect_mtls_certificates WHERE fingerprint=?",
                    (key,),
                ).fetchone()
                if row is None or row["status"] != "active":
                    db.commit()
                    return None
                if datetime.fromisoformat(row["expires_at"]) <= current:
                    db.execute(
                        """UPDATE connect_mtls_certificates SET status='expired'
                        WHERE fingerprint=? AND status='active'""",
                        (key,),
                    )
                    db.commit()
                    return None
                result = self._record(row).identity
                db.commit()
                return result
            except Exception:
                db.rollback()
                raise

    def list_for_client(self, *, client_id: str) -> tuple[MTLSCertificateRecord, ...]:
        if not isinstance(client_id, str) or not client_id.strip():
            raise ValueError("A client identifier is required.")
        with self._connect() as db:
            rows = db.execute(
                """SELECT * FROM connect_mtls_certificates WHERE client_id=?
                ORDER BY created_at DESC,fingerprint""",
                (client_id,),
            ).fetchall()
        return tuple(self._record(row) for row in rows)
