"""Persistent lifecycle management and auditable operations for CONNECT mTLS certificates.

Provisioning must supply DER bytes obtained through an independently verified
certificate-enrolment process. This store does not parse or validate a CA chain.
The live TLS server remains responsible for chain, validity, and client-auth
verification before the peer certificate reaches the resolver.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import sqlite3
import stat
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import MappingProxyType
from typing import Mapping, Protocol

from .client_auth import VerifiedClientIdentity


@dataclass(frozen=True)
class AuditAnchor:
    sequence: int
    event_hash: str
    anchored_at: datetime
    source_id: str


@dataclass(frozen=True)
class AuditAnchorVerification:
    matches: bool
    anchored_sequence: int
    local_sequence: int
    unanchored_events: int
    reason: str


class AuditAnchorStore(Protocol):
    """Separately controlled append-only store; implementations must reject rollback/equivocation."""

    def publish(self, anchor: AuditAnchor) -> None: ...
    def latest(self) -> AuditAnchor | None: ...


@dataclass(frozen=True)
class MTLSCertificateRecord:
    fingerprint: str
    identity: VerifiedClientIdentity
    status: str
    created_at: datetime
    expires_at: datetime
    revoked_at: datetime | None
    rotated_from: str | None


@dataclass(frozen=True)
class MTLSAuditCheckpoint:
    """A head hash intended for storage by an independent append-only system."""

    sequence: int
    event_hash: str
    generated_at: datetime


@dataclass(frozen=True)
class MTLSIncidentRecord:
    incident_id: str
    severity: str
    client_id: str
    fingerprint: str | None
    reason_code: str
    description: str
    status: str
    opened_at: datetime
    opened_by: str
    resolved_at: datetime | None
    resolved_by: str | None
    resolution_summary: str | None


@dataclass(frozen=True)
class MTLSAuditEvent:
    sequence: int
    event_type: str
    fingerprint: str
    client_id: str
    occurred_at: datetime
    details: Mapping[str, str]
    previous_hash: str
    event_hash: str


class SQLiteMTLSClientRegistry:
    """Private SQLite registry with a hash-chained certificate lifecycle audit."""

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
            db.execute("""
                CREATE TABLE IF NOT EXISTS connect_mtls_incidents (
                    incident_id TEXT PRIMARY KEY,
                    severity TEXT NOT NULL CHECK(severity IN ('critical','high','medium','low')),
                    client_id TEXT NOT NULL, fingerprint TEXT,
                    reason_code TEXT NOT NULL CHECK(reason_code IN
                        ('compromise','key_loss','suspicious_activity','operator_action','other')),
                    description TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('open','resolved')),
                    opened_at TEXT NOT NULL, opened_by TEXT NOT NULL,
                    resolved_at TEXT, resolved_by TEXT, resolution_summary TEXT
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS connect_mtls_audit (
                    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_type TEXT NOT NULL,
                    fingerprint TEXT NOT NULL,
                    client_id TEXT NOT NULL,
                    occurred_at TEXT NOT NULL,
                    details_json TEXT NOT NULL,
                    previous_hash TEXT NOT NULL,
                    event_hash TEXT NOT NULL
                )
            """)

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

    @staticmethod
    def _audit_payload(sequence: int, event_type: str, fingerprint: str,
                       client_id: str, occurred_at: str, details_json: str,
                       previous_hash: str) -> str:
        payload = {
            "sequence": sequence,
            "event_type": event_type,
            "fingerprint": fingerprint,
            "client_id": client_id,
            "occurred_at": occurred_at,
            "details_json": details_json,
            "previous_hash": previous_hash,
        }
        return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)

    def _append_audit(self, db: sqlite3.Connection, *, event_type: str,
                      fingerprint: str, client_id: str, occurred_at: datetime,
                      details: Mapping[str, str] | None = None) -> None:
        """Append within the caller's existing write transaction."""
        safe_details = dict(details or {})
        if any(not isinstance(k, str) or not isinstance(v, str) for k, v in safe_details.items()):
            raise TypeError("Audit details must contain string keys and values.")
        details_json = json.dumps(safe_details, sort_keys=True, separators=(",", ":"))
        previous = db.execute(
            "SELECT event_hash FROM connect_mtls_audit ORDER BY sequence DESC LIMIT 1"
        ).fetchone()
        previous_hash = previous["event_hash"] if previous else "0" * 64
        timestamp = occurred_at.isoformat()
        cursor = db.execute(
            """INSERT INTO connect_mtls_audit
            (event_type,fingerprint,client_id,occurred_at,details_json,previous_hash,event_hash)
            VALUES (?,?,?,?,?,?,?)""",
            (event_type, fingerprint, client_id, timestamp, details_json, previous_hash, ""),
        )
        sequence = cursor.lastrowid
        canonical = self._audit_payload(sequence, event_type, fingerprint, client_id,
                                        timestamp, details_json, previous_hash)
        event_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        db.execute("UPDATE connect_mtls_audit SET event_hash=? WHERE sequence=?",
                   (event_hash, sequence))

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
                self._append_audit(db, event_type="certificate_registered",
                                   fingerprint=fingerprint, client_id=identity.client_id,
                                   occurred_at=current, details={"expires_at": expires.isoformat()})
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
                self._append_audit(db, event_type="certificate_rotated_out",
                                   fingerprint=old, client_id=identity.client_id,
                                   occurred_at=current, details={"replacement_fingerprint": new})
                self._append_audit(db, event_type="certificate_rotated_in",
                                   fingerprint=new, client_id=identity.client_id,
                                   occurred_at=current, details={"previous_fingerprint": old,
                                                                 "expires_at": expires.isoformat()})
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
            db.execute("BEGIN IMMEDIATE")
            try:
                row = db.execute(
                    "SELECT client_id,status FROM connect_mtls_certificates WHERE fingerprint=?",
                    (key,),
                ).fetchone()
                if row is None or row["status"] != "active":
                    db.commit()
                    return False
                db.execute(
                    """UPDATE connect_mtls_certificates SET status='revoked',revoked_at=?
                    WHERE fingerprint=? AND status='active'""",
                    (current.isoformat(), key),
                )
                self._append_audit(db, event_type="certificate_revoked",
                                   fingerprint=key, client_id=row["client_id"],
                                   occurred_at=current)
                db.commit()
                return True
            except Exception:
                db.rollback()
                raise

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
                    self._append_audit(db, event_type="certificate_expired",
                                       fingerprint=key, client_id=row["client_id"],
                                       occurred_at=current)
                    db.commit()
                    return None
                result = self._record(row).identity
                db.commit()
                return result
            except Exception:
                db.rollback()
                raise

    def list_audit_events(self, *, limit: int = 100) -> tuple[MTLSAuditEvent, ...]:
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000:
            raise ValueError("Audit event limit must be between 1 and 1000.")
        with self._connect() as db:
            rows = db.execute(
                "SELECT * FROM connect_mtls_audit ORDER BY sequence DESC LIMIT ?",
                (limit,),
            ).fetchall()
        events = []
        for row in reversed(rows):
            events.append(MTLSAuditEvent(
                sequence=row["sequence"],
                event_type=row["event_type"],
                fingerprint=row["fingerprint"],
                client_id=row["client_id"],
                occurred_at=datetime.fromisoformat(row["occurred_at"]),
                details=MappingProxyType(json.loads(row["details_json"])),
                previous_hash=row["previous_hash"],
                event_hash=row["event_hash"],
            ))
        return tuple(events)

    def verify_audit_chain(self) -> bool:
        """Detect edits or gaps in retained events; external anchoring is needed to detect tail truncation."""
        with self._connect() as db:
            rows = db.execute("SELECT * FROM connect_mtls_audit ORDER BY sequence").fetchall()
        previous_hash = "0" * 64
        expected_sequence = 1
        for row in rows:
            if row["sequence"] != expected_sequence or row["previous_hash"] != previous_hash:
                return False
            try:
                details = json.loads(row["details_json"])
                if not isinstance(details, dict) or any(
                    not isinstance(k, str) or not isinstance(v, str) for k, v in details.items()
                ):
                    return False
            except (TypeError, ValueError):
                return False
            canonical = self._audit_payload(
                row["sequence"], row["event_type"], row["fingerprint"],
                row["client_id"], row["occurred_at"], row["details_json"],
                row["previous_hash"],
            )
            actual = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
            if not hmac.compare_digest(actual, row["event_hash"]):
                return False
            previous_hash = actual
            expected_sequence += 1
        return True

    def create_audit_checkpoint(self, *, now: datetime | None = None) -> MTLSAuditCheckpoint:
        """Return the current audit head for storage outside this database.

        The caller must persist this checkpoint in an independently controlled,
        append-only system. A checkpoint stored only beside this database adds
        no protection against a privileged database rewrite.
        """
        generated_at = self._now(now)
        if not self.verify_audit_chain():
            raise ValueError("Cannot checkpoint an invalid audit chain.")
        with self._connect() as db:
            row = db.execute(
                "SELECT sequence,event_hash FROM connect_mtls_audit ORDER BY sequence DESC LIMIT 1"
            ).fetchone()
        if row is None:
            return MTLSAuditCheckpoint(0, "0" * 64, generated_at)
        return MTLSAuditCheckpoint(row["sequence"], row["event_hash"], generated_at)

    def verify_audit_checkpoint(self, checkpoint: MTLSAuditCheckpoint) -> bool:
        """Verify local history through an independently retained checkpoint."""
        if type(checkpoint) is not MTLSAuditCheckpoint:
            return False
        if (isinstance(checkpoint.sequence, bool) or not isinstance(checkpoint.sequence, int)
                or checkpoint.sequence < 0):
            return False
        if (not isinstance(checkpoint.event_hash, str)
                or len(checkpoint.event_hash) != 64
                or any(char not in "0123456789abcdef" for char in checkpoint.event_hash)):
            return False
        try:
            generated_at = self._now(checkpoint.generated_at)
        except (TypeError, ValueError):
            return False
        if not self.verify_audit_chain():
            return False
        if checkpoint.sequence == 0:
            return hmac.compare_digest(checkpoint.event_hash, "0" * 64)
        with self._connect() as db:
            row = db.execute(
                "SELECT event_hash,occurred_at FROM connect_mtls_audit WHERE sequence=?",
                (checkpoint.sequence,),
            ).fetchone()
        if row is None:
            return False
        try:
            event_time = datetime.fromisoformat(row["occurred_at"])
        except (TypeError, ValueError):
            return False
        if generated_at < event_time:
            return False
        return hmac.compare_digest(row["event_hash"], checkpoint.event_hash)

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


    @staticmethod
    def _operator_id(value: str) -> str:
        if not isinstance(value, str) or not value.strip() or value != value.strip() or len(value) > 200:
            raise ValueError("A trusted operator identifier is required.")
        return value

    @staticmethod
    def _incident_record(row: sqlite3.Row) -> MTLSIncidentRecord:
        return MTLSIncidentRecord(
            incident_id=row["incident_id"], severity=row["severity"], client_id=row["client_id"],
            fingerprint=row["fingerprint"], reason_code=row["reason_code"], description=row["description"],
            status=row["status"], opened_at=datetime.fromisoformat(row["opened_at"]),
            opened_by=row["opened_by"],
            resolved_at=datetime.fromisoformat(row["resolved_at"]) if row["resolved_at"] else None,
            resolved_by=row["resolved_by"], resolution_summary=row["resolution_summary"],
        )

    def emergency_revoke(self, *, actor_id: str, severity: str, reason_code: str,
                         description: str, client_id: str | None = None,
                         fingerprint: str | None = None, now: datetime | None = None) -> MTLSIncidentRecord:
        actor = self._operator_id(actor_id)
        if (client_id is None) == (fingerprint is None):
            raise ValueError("Specify exactly one client_id or certificate fingerprint.")
        if severity not in {"critical", "high", "medium", "low"}:
            raise ValueError("Incident severity is invalid.")
        if reason_code not in {"compromise", "key_loss", "suspicious_activity", "operator_action", "other"}:
            raise ValueError("Incident reason code is invalid.")
        if not isinstance(description, str) or not description.strip() or len(description.strip()) > 500:
            raise ValueError("Incident description must be 1–500 characters.")
        description = " ".join(description.split())
        if client_id is not None and (not isinstance(client_id, str) or not client_id.strip()
                or client_id != client_id.strip() or len(client_id) > 200):
            raise ValueError("Client identifier is invalid.")
        key = self._valid_fingerprint(fingerprint) if fingerprint is not None else None
        current, incident_id = self._now(now), str(uuid.uuid4())
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                if key:
                    rows = db.execute("SELECT fingerprint,client_id FROM connect_mtls_certificates WHERE fingerprint=? AND status='active'", (key,)).fetchall()
                    if not rows:
                        raise LookupError("No active certificate matches the incident target.")
                    target_client = rows[0]["client_id"]
                else:
                    target_client = client_id
                    rows = db.execute("SELECT fingerprint,client_id FROM connect_mtls_certificates WHERE client_id=? AND status='active'", (target_client,)).fetchall()
                db.execute("""INSERT INTO connect_mtls_incidents
                    (incident_id,severity,client_id,fingerprint,reason_code,description,status,opened_at,opened_by)
                    VALUES (?,?,?,?,?,?,'open',?,?)""",
                    (incident_id,severity,target_client,key,reason_code,description,current.isoformat(),actor))
                self._append_audit(db,event_type="security_incident_opened",
                    fingerprint=key or "0"*64,client_id=target_client,occurred_at=current,
                    details={"incident_id":incident_id,"severity":severity,"reason_code":reason_code,
                             "actor_id":actor,"description":description})
                for item in rows:
                    db.execute("UPDATE connect_mtls_certificates SET status='revoked',revoked_at=? WHERE fingerprint=? AND status='active'",
                               (current.isoformat(),item["fingerprint"]))
                    self._append_audit(db,event_type="certificate_emergency_revoked",
                        fingerprint=item["fingerprint"],client_id=target_client,occurred_at=current,
                        details={"incident_id":incident_id,"actor_id":actor,"reason_code":reason_code})
                result=db.execute("SELECT * FROM connect_mtls_incidents WHERE incident_id=?",(incident_id,)).fetchone()
                db.commit()
                return self._incident_record(result)
            except Exception:
                db.rollback()
                raise

    def list_incidents(self, *, status: str | None = None, limit: int = 100) -> tuple[MTLSIncidentRecord, ...]:
        if status not in {None,"open","resolved"}:
            raise ValueError("Incident status filter is invalid.")
        if isinstance(limit,bool) or not isinstance(limit,int) or not 1 <= limit <= 1000:
            raise ValueError("Incident limit must be between 1 and 1000.")
        with self._connect() as db:
            if status is None:
                rows=db.execute("SELECT * FROM connect_mtls_incidents ORDER BY opened_at DESC LIMIT ?",(limit,)).fetchall()
            else:
                rows=db.execute("SELECT * FROM connect_mtls_incidents WHERE status=? ORDER BY opened_at DESC LIMIT ?",(status,limit)).fetchall()
        return tuple(self._incident_record(row) for row in rows)

    def resolve_incident(self, *, incident_id: str, actor_id: str,
                         resolution_summary: str, now: datetime | None = None) -> MTLSIncidentRecord:
        actor=self._operator_id(actor_id)
        try:
            key=str(uuid.UUID(incident_id))
        except (TypeError,ValueError,AttributeError) as error:
            raise ValueError("Incident identifier is invalid.") from error
        if not isinstance(resolution_summary,str) or not resolution_summary.strip() or len(resolution_summary.strip()) > 500:
            raise ValueError("Resolution summary must be 1–500 characters.")
        summary=" ".join(resolution_summary.split())
        current=self._now(now)
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                row=db.execute("SELECT * FROM connect_mtls_incidents WHERE incident_id=?",(key,)).fetchone()
                if row is None:
                    raise LookupError("Incident not found.")
                if row["status"] != "open":
                    raise PermissionError("Incident is already resolved.")
                db.execute("""UPDATE connect_mtls_incidents SET status='resolved',resolved_at=?,
                    resolved_by=?,resolution_summary=? WHERE incident_id=? AND status='open'""",
                    (current.isoformat(),actor,summary,key))
                self._append_audit(db,event_type="security_incident_resolved",
                    fingerprint=row["fingerprint"] or "0"*64,client_id=row["client_id"],occurred_at=current,
                    details={"incident_id":key,"actor_id":actor,"resolution_summary":summary})
                updated=db.execute("SELECT * FROM connect_mtls_incidents WHERE incident_id=?",(key,)).fetchone()
                db.commit()
                return self._incident_record(updated)
            except Exception:
                db.rollback()
                raise


    @staticmethod
    def _validate_anchor(anchor: AuditAnchor) -> None:
        if type(anchor) is not AuditAnchor:
            raise TypeError("External audit store returned an invalid anchor record.")
        if isinstance(anchor.sequence, bool) or not isinstance(anchor.sequence, int) or anchor.sequence < 0:
            raise ValueError("Audit anchor sequence is invalid.")
        if not isinstance(anchor.event_hash, str) or len(anchor.event_hash) != 64:
            raise ValueError("Audit anchor hash is invalid.")
        if any(c not in "0123456789abcdef" for c in anchor.event_hash):
            raise ValueError("Audit anchor hash must be lowercase SHA-256 hex.")
        if not isinstance(anchor.source_id, str) or not anchor.source_id.strip() or len(anchor.source_id) > 200:
            raise ValueError("Audit anchor source identifier is invalid.")
        if not isinstance(anchor.anchored_at, datetime) or anchor.anchored_at.tzinfo is None or anchor.anchored_at.utcoffset() is None:
            raise ValueError("Audit anchor timestamp must be a timezone-aware datetime.")

    def publish_audit_anchor(self, store: AuditAnchorStore, *, source_id: str,
                             now: datetime | None = None) -> AuditAnchor:
        """Publish the current audit head to an independently operated append-only store.

        The external store must durably reject lower sequence numbers and conflicting
        hashes at an already anchored sequence. This method never writes an anchor
        back into the registry database.
        """
        if not isinstance(source_id, str) or not source_id.strip() or source_id != source_id.strip() or len(source_id) > 200:
            raise ValueError("A stable audit anchor source identifier is required.")
        current = self._now(now)
        with self._connect() as db:
            row = db.execute(
                "SELECT sequence,event_hash FROM connect_mtls_audit ORDER BY sequence DESC LIMIT 1"
            ).fetchone()
        anchor = AuditAnchor(
            sequence=row["sequence"] if row else 0,
            event_hash=row["event_hash"] if row else "0" * 64,
            anchored_at=current,
            source_id=source_id,
        )
        store.publish(anchor)
        latest = store.latest()
        self._validate_anchor(latest)
        if latest.sequence < anchor.sequence:
            raise RuntimeError("External audit store did not retain the published checkpoint.")
        if latest.sequence == anchor.sequence and (
            latest.event_hash != anchor.event_hash or latest.source_id != anchor.source_id
        ):
            raise RuntimeError("External audit store returned a conflicting checkpoint.")
        return anchor

    def verify_audit_anchor(self, store: AuditAnchorStore) -> AuditAnchorVerification:
        """Compare the latest independent checkpoint with the local retained chain."""
        anchor = store.latest()
        if anchor is None:
            return AuditAnchorVerification(False, 0, 0, 0, "no_external_anchor")
        self._validate_anchor(anchor)
        if not self.verify_audit_chain():
            with self._connect() as db:
                head = db.execute(
                    "SELECT sequence FROM connect_mtls_audit ORDER BY sequence DESC LIMIT 1"
                ).fetchone()
            local_sequence = head["sequence"] if head else 0
            return AuditAnchorVerification(
                False, anchor.sequence, local_sequence,
                max(0, local_sequence - anchor.sequence), "local_hash_chain_invalid"
            )
        with self._connect() as db:
            head = db.execute(
                "SELECT sequence FROM connect_mtls_audit ORDER BY sequence DESC LIMIT 1"
            ).fetchone()
            local_sequence = head["sequence"] if head else 0
            if anchor.sequence == 0:
                local_hash = "0" * 64
            elif anchor.sequence > local_sequence:
                return AuditAnchorVerification(
                    False, anchor.sequence, local_sequence, 0, "local_audit_truncated_before_anchor"
                )
            else:
                row = db.execute(
                    "SELECT event_hash FROM connect_mtls_audit WHERE sequence=?",
                    (anchor.sequence,),
                ).fetchone()
                if row is None:
                    return AuditAnchorVerification(
                        False, anchor.sequence, local_sequence, 0, "anchored_event_missing"
                    )
                local_hash = row["event_hash"]
        if not hmac.compare_digest(local_hash, anchor.event_hash):
            return AuditAnchorVerification(
                False, anchor.sequence, local_sequence,
                max(0, local_sequence - anchor.sequence), "anchored_hash_mismatch"
            )
        return AuditAnchorVerification(
            True, anchor.sequence, local_sequence,
            max(0, local_sequence - anchor.sequence),
            "verified_with_unanchored_tail" if local_sequence > anchor.sequence else "verified",
        )
