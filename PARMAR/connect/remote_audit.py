"""Durable, provider-neutral delivery of CONNECT audit anchors.

This module deliberately contains no concrete HTTP client or cloud-vendor SDK.
The injected transport must enforce certificate validation, network egress policy,
timeouts, response-size limits, and redirect refusal.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import stat
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Mapping, Protocol
from urllib.parse import unquote, urlsplit

from .mtls_registry import AuditAnchor, AuditAnchorStore


class RemoteAuditError(RuntimeError):
    """Base class for safe, credential-free remote audit errors."""


class RemoteAuditDeliveryPending(RemoteAuditError):
    """The checkpoint is durably queued but not yet confirmed remotely."""


class RemoteAuditDeliveryFailed(RemoteAuditError):
    """The remote service permanently rejected a checkpoint."""


class RemoteAuditTransportError(RemoteAuditError):
    """The injected transport failed or returned an invalid response."""


@dataclass(frozen=True)
class RemoteHTTPResponse:
    status: int
    headers: Mapping[str, str]
    body: bytes


class RemoteAuditTransport(Protocol):
    def request(
        self,
        *,
        method: str,
        url: str,
        headers: Mapping[str, str],
        body: bytes | None,
        timeout_seconds: float,
        max_response_bytes: int,
        allow_redirects: bool,
    ) -> RemoteHTTPResponse: ...


class BearerTokenProvider(Protocol):
    def __call__(self) -> str: ...


@dataclass(frozen=True)
class RetryPolicy:
    max_attempts: int = 8
    base_delay_seconds: int = 2
    max_delay_seconds: int = 300

    def __post_init__(self) -> None:
        if isinstance(self.max_attempts, bool) or not isinstance(self.max_attempts, int) or not 1 <= self.max_attempts <= 20:
            raise ValueError("Retry max_attempts must be between 1 and 20.")
        if isinstance(self.base_delay_seconds, bool) or not isinstance(self.base_delay_seconds, int) or not 1 <= self.base_delay_seconds <= 60:
            raise ValueError("Retry base delay must be between 1 and 60 seconds.")
        if isinstance(self.max_delay_seconds, bool) or not isinstance(self.max_delay_seconds, int) or not self.base_delay_seconds <= self.max_delay_seconds <= 3600:
            raise ValueError("Retry maximum delay must be between base delay and 3600 seconds.")

    def delay_after(self, attempt: int) -> int:
        if isinstance(attempt, bool) or not isinstance(attempt, int) or attempt < 1:
            raise ValueError("Retry attempt must be a positive integer.")
        return min(self.max_delay_seconds, self.base_delay_seconds * (2 ** min(attempt - 1, 20)))


@dataclass(frozen=True)
class AuditDeliveryRecord:
    source_id: str
    sequence: int
    event_hash: str
    status: str
    attempts: int
    next_attempt_at: datetime | None
    last_error_code: str | None
    created_at: datetime
    updated_at: datetime
    delivered_at: datetime | None
    idempotency_key: str


class RemoteAuditAnchorStore(AuditAnchorStore):
    """HTTPS remote anchor store with a private SQLite retry outbox.

    The remote API contract is:
      PUT  /v1/sources/{source_id}/anchors/{sequence}
      GET  /v1/sources/{source_id}/anchors/latest
      GET  /health

    PUT must be monotonic and idempotent. It must reject rollback and conflicting
    hashes for an existing sequence, and return a JSON receipt containing
    source_id, sequence, event_hash, and anchored_at. The transport is trusted
    infrastructure and must use normal TLS certificate validation.
    """

    MAX_REQUEST_BYTES = 4096
    MAX_RESPONSE_BYTES = 16384
    TIMEOUT_SECONDS = 5.0

    def __init__(
        self,
        *,
        endpoint_url: str,
        source_id: str,
        database_path: str | Path,
        transport: RemoteAuditTransport,
        bearer_token_provider: BearerTokenProvider,
        retry_policy: RetryPolicy = RetryPolicy(),
    ) -> None:
        self.endpoint_url = self._validate_endpoint(endpoint_url)
        self.source_id = self._validate_source_id(source_id)
        if not callable(getattr(transport, "request", None)):
            raise TypeError("A trusted remote audit transport is required.")
        if not callable(bearer_token_provider):
            raise TypeError("A bearer-token provider is required.")
        self._transport = transport
        self._token_provider = bearer_token_provider
        self.retry_policy = retry_policy
        self.database_path = self._prepare_database(database_path)
        self._initialize()

    @staticmethod
    def _validate_endpoint(value: str) -> str:
        if not isinstance(value, str) or not value or len(value) > 2048:
            raise ValueError("A bounded HTTPS audit endpoint is required.")
        parsed = urlsplit(value)
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
            or any(ord(char) < 32 for char in value)
        ):
            raise ValueError("Audit endpoint must be HTTPS without userinfo, query, or fragment.")
        try:
            _ = parsed.port
        except ValueError as error:
            raise ValueError("Audit endpoint port is invalid.") from error
        decoded_path = unquote(parsed.path)
        if decoded_path.startswith("//") or any(part in {".", ".."} for part in decoded_path.split("/")):
            raise ValueError("Audit endpoint path is invalid.")
        return value.rstrip("/")

    @staticmethod
    def _validate_source_id(value: str) -> str:
        if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9._-]{1,128}", value):
            raise ValueError("Audit source identifier must use 1–128 safe characters.")
        return value

    @staticmethod
    def _prepare_database(database_path: str | Path) -> str:
        path = Path(database_path).expanduser()
        if not path.is_absolute():
            path = Path.cwd() / path
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if stat.S_IMODE(path.parent.stat().st_mode) & 0o077:
            raise ValueError("Remote audit outbox directory must be private (mode 0700).")
        if path.is_symlink():
            raise ValueError("Remote audit outbox must not be a symbolic link.")
        if not path.exists():
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(fd)
        if not path.is_file():
            raise ValueError("Remote audit outbox must be a regular file.")
        os.chmod(path, 0o600)
        return str(path)

    @staticmethod
    def _now(value: datetime | None) -> datetime:
        current = value or datetime.now(timezone.utc)
        if current.tzinfo is None or current.utcoffset() is None:
            raise ValueError("Remote audit timestamps must be timezone-aware.")
        return current.astimezone(timezone.utc)

    def _connect(self) -> sqlite3.Connection:
        path = Path(self.database_path)
        if path.is_symlink() or not path.is_file():
            raise OSError("Remote audit outbox is unavailable.")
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
                CREATE TABLE IF NOT EXISTS connect_remote_audit_outbox (
                    source_id TEXT NOT NULL,
                    sequence INTEGER NOT NULL CHECK(sequence >= 0),
                    event_hash TEXT NOT NULL,
                    anchored_at TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL UNIQUE,
                    status TEXT NOT NULL CHECK(status IN ('pending','delivered','failed')),
                    attempts INTEGER NOT NULL DEFAULT 0,
                    next_attempt_at TEXT,
                    last_error_code TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    delivered_at TEXT,
                    PRIMARY KEY(source_id, sequence)
                )
            """)
            db.execute("""
                CREATE INDEX IF NOT EXISTS idx_connect_remote_audit_due
                ON connect_remote_audit_outbox(status, next_attempt_at, created_at)
            """)

    @staticmethod
    def _validate_anchor(anchor: AuditAnchor) -> None:
        if type(anchor) is not AuditAnchor:
            raise TypeError("A valid audit anchor is required.")
        if isinstance(anchor.sequence, bool) or not isinstance(anchor.sequence, int) or anchor.sequence < 0:
            raise ValueError("Audit anchor sequence is invalid.")
        if not isinstance(anchor.event_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", anchor.event_hash):
            raise ValueError("Audit anchor must contain a lowercase SHA-256 hash.")
        if not isinstance(anchor.anchored_at, datetime) or anchor.anchored_at.tzinfo is None or anchor.anchored_at.utcoffset() is None:
            raise ValueError("Audit anchor timestamp must be timezone-aware.")
        RemoteAuditAnchorStore._validate_source_id(anchor.source_id)

    @staticmethod
    def _idempotency_key(anchor: AuditAnchor) -> str:
        material = f"{anchor.source_id}:{anchor.sequence}:{anchor.event_hash}".encode("utf-8")
        return hashlib.sha256(material).hexdigest()

    def _url(self, suffix: str) -> str:
        return f"{self.endpoint_url}/v1/sources/{self.source_id}/anchors{suffix}"

    def _headers(self, idempotency_key: str | None = None) -> dict[str, str]:
        try:
            token = self._token_provider()
        except Exception as error:
            raise RemoteAuditTransportError("Remote audit credentials are unavailable.") from error
        if not isinstance(token, str) or not 16 <= len(token) <= 8192 or any(ord(c) < 33 or ord(c) > 126 for c in token):
            raise RemoteAuditTransportError("Remote audit credentials are invalid.")
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        return headers

    def _request(self, *, method: str, url: str, body: bytes | None = None,
                 idempotency_key: str | None = None) -> RemoteHTTPResponse:
        if body is not None and len(body) > self.MAX_REQUEST_BYTES:
            raise RemoteAuditTransportError("Remote audit request exceeds the size limit.")
        try:
            response = self._transport.request(
                method=method,
                url=url,
                headers=self._headers(idempotency_key),
                body=body,
                timeout_seconds=self.TIMEOUT_SECONDS,
                max_response_bytes=self.MAX_RESPONSE_BYTES,
                allow_redirects=False,
            )
        except RemoteAuditError:
            raise
        except Exception as error:
            raise RemoteAuditTransportError("Remote audit transport failed.") from error
        if (
            type(response) is not RemoteHTTPResponse
            or type(response.status) is not int
            or not 100 <= response.status <= 599
            or not isinstance(response.headers, Mapping)
            or not isinstance(response.body, bytes)
        ):
            raise RemoteAuditTransportError("Remote audit transport returned an invalid response.")
        if len(response.body) > self.MAX_RESPONSE_BYTES:
            raise RemoteAuditTransportError("Remote audit response exceeds the size limit.")
        return response

    @staticmethod
    def _json_response(response: RemoteHTTPResponse) -> dict:
        if not isinstance(response.headers, Mapping):
            raise RemoteAuditTransportError("Remote audit service returned invalid headers.")
        content_type = next((v for k, v in response.headers.items() if isinstance(k, str) and k.lower() == "content-type"), "")
        if not isinstance(content_type, str) or "application/json" not in content_type.lower():
            raise RemoteAuditTransportError("Remote audit service returned a non-JSON response.")
        try:
            value = json.loads(response.body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise RemoteAuditTransportError("Remote audit service returned invalid JSON.") from error
        if not isinstance(value, dict):
            raise RemoteAuditTransportError("Remote audit service returned an invalid document.")
        return value

    def _decode_anchor(self, value: dict) -> AuditAnchor:
        try:
            anchor = AuditAnchor(
                sequence=value["sequence"],
                event_hash=value["event_hash"],
                anchored_at=datetime.fromisoformat(value["anchored_at"]),
                source_id=value["source_id"],
            )
        except (KeyError, TypeError, ValueError) as error:
            raise RemoteAuditTransportError("Remote audit receipt is incomplete.") from error
        try:
            self._validate_anchor(anchor)
        except (TypeError, ValueError) as error:
            raise RemoteAuditTransportError("Remote audit receipt is invalid.") from error
        if anchor.source_id != self.source_id:
            raise RemoteAuditTransportError("Remote audit receipt source does not match.")
        return anchor

    def publish(self, anchor: AuditAnchor) -> None:
        self._validate_anchor(anchor)
        if anchor.source_id != self.source_id:
            raise ValueError("Audit anchor source does not match this remote store.")
        now = self._now(None)
        key = self._idempotency_key(anchor)
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                existing = db.execute(
                    "SELECT * FROM connect_remote_audit_outbox WHERE source_id=? AND sequence=?",
                    (anchor.source_id, anchor.sequence),
                ).fetchone()
                if existing:
                    if existing["event_hash"] != anchor.event_hash:
                        raise ValueError("A conflicting hash already exists in the delivery outbox.")
                    if existing["status"] == "delivered":
                        db.commit()
                        return
                    if existing["status"] == "failed":
                        raise RemoteAuditDeliveryFailed("This checkpoint has a permanent delivery failure.")
                else:
                    db.execute("""
                        INSERT INTO connect_remote_audit_outbox
                        (source_id,sequence,event_hash,anchored_at,idempotency_key,status,
                         attempts,next_attempt_at,last_error_code,created_at,updated_at)
                        VALUES (?,?,?,?,?,'pending',0,?,NULL,?,?)
                    """, (
                        anchor.source_id, anchor.sequence, anchor.event_hash,
                        anchor.anchored_at.astimezone(timezone.utc).isoformat(), key,
                        now.isoformat(), now.isoformat(), now.isoformat(),
                    ))
                db.commit()
            except Exception:
                db.rollback()
                raise
        self.deliver_pending(limit=1, now=now)
        record = self.get_delivery(anchor.sequence)
        if record is None or record.status != "delivered":
            if record and record.status == "failed":
                raise RemoteAuditDeliveryFailed("Remote audit service permanently rejected the checkpoint.")
            raise RemoteAuditDeliveryPending("Checkpoint is safely queued for retry; remote confirmation is pending.")

    def latest(self) -> AuditAnchor | None:
        response = self._request(method="GET", url=self._url("/latest"))
        if response.status == 404:
            return None
        if response.status != 200:
            raise RemoteAuditTransportError(f"Remote audit latest lookup failed (HTTP {response.status}).")
        return self._decode_anchor(self._json_response(response))

    def _record(self, row: sqlite3.Row) -> AuditDeliveryRecord:
        return AuditDeliveryRecord(
            source_id=row["source_id"],
            sequence=row["sequence"],
            event_hash=row["event_hash"],
            status=row["status"],
            attempts=row["attempts"],
            next_attempt_at=datetime.fromisoformat(row["next_attempt_at"]) if row["next_attempt_at"] else None,
            last_error_code=row["last_error_code"],
            created_at=datetime.fromisoformat(row["created_at"]),
            updated_at=datetime.fromisoformat(row["updated_at"]),
            delivered_at=datetime.fromisoformat(row["delivered_at"]) if row["delivered_at"] else None,
            idempotency_key=row["idempotency_key"],
        )

    def get_delivery(self, sequence: int) -> AuditDeliveryRecord | None:
        if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < 0:
            raise ValueError("Delivery sequence is invalid.")
        with self._connect() as db:
            row = db.execute(
                "SELECT * FROM connect_remote_audit_outbox WHERE source_id=? AND sequence=?",
                (self.source_id, sequence),
            ).fetchone()
        return self._record(row) if row else None

    def list_deliveries(self, *, limit: int = 100) -> tuple[AuditDeliveryRecord, ...]:
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000:
            raise ValueError("Delivery list limit must be between 1 and 1000.")
        with self._connect() as db:
            rows = db.execute("""
                SELECT * FROM connect_remote_audit_outbox
                WHERE source_id=? ORDER BY sequence DESC LIMIT ?
            """, (self.source_id, limit)).fetchall()
        return tuple(self._record(row) for row in rows)

    def deliver_pending(self, *, limit: int = 100, now: datetime | None = None) -> tuple[AuditDeliveryRecord, ...]:
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000:
            raise ValueError("Delivery batch limit must be between 1 and 1000.")
        current = self._now(now)
        with self._connect() as db:
            rows = db.execute("""
                SELECT * FROM connect_remote_audit_outbox
                WHERE source_id=? AND status='pending' AND next_attempt_at<=?
                ORDER BY sequence LIMIT ?
            """, (self.source_id, current.isoformat(), limit)).fetchall()
        for row in rows:
            self._deliver_one(row, current)
        return tuple(record for record in (
            self.get_delivery(row["sequence"]) for row in rows
        ) if record is not None)

    def _deliver_one(self, row: sqlite3.Row, now: datetime) -> None:
        attempt = row["attempts"] + 1
        with self._connect() as db:
            db.execute("""
                UPDATE connect_remote_audit_outbox SET attempts=?,updated_at=?
                WHERE source_id=? AND sequence=? AND status='pending'
            """, (attempt, now.isoformat(), self.source_id, row["sequence"]))
        anchor = AuditAnchor(
            sequence=row["sequence"],
            event_hash=row["event_hash"],
            anchored_at=datetime.fromisoformat(row["anchored_at"]),
            source_id=row["source_id"],
        )
        payload = json.dumps({
            "source_id": anchor.source_id,
            "sequence": anchor.sequence,
            "event_hash": anchor.event_hash,
            "anchored_at": anchor.anchored_at.isoformat(),
        }, sort_keys=True, separators=(",", ":")).encode("utf-8")
        try:
            response = self._request(
                method="PUT",
                url=self._url(f"/{anchor.sequence}"),
                body=payload,
                idempotency_key=row["idempotency_key"],
            )
            if response.status in {408, 425, 429} or 500 <= response.status <= 599:
                self._schedule_retry(anchor.sequence, attempt, now, f"http_{response.status}")
                return
            if response.status not in {200, 201}:
                self._mark_failed(anchor.sequence, now, f"http_{response.status}")
                return
            receipt = self._decode_anchor(self._json_response(response))
            if (
                receipt.sequence != anchor.sequence
                or receipt.event_hash != anchor.event_hash
                or receipt.source_id != anchor.source_id
                or receipt.anchored_at.astimezone(timezone.utc) != anchor.anchored_at.astimezone(timezone.utc)
            ):
                self._mark_failed(anchor.sequence, now, "receipt_mismatch")
                return
            with self._connect() as db:
                db.execute("""
                    UPDATE connect_remote_audit_outbox
                    SET status='delivered',next_attempt_at=NULL,last_error_code=NULL,
                        delivered_at=?,updated_at=?
                    WHERE source_id=? AND sequence=? AND status='pending'
                """, (now.isoformat(), now.isoformat(), self.source_id, anchor.sequence))
        except RemoteAuditTransportError:
            self._schedule_retry(anchor.sequence, attempt, now, "transport_error")

    def _schedule_retry(self, sequence: int, attempt: int, now: datetime, error_code: str) -> None:
        with self._connect() as db:
            if attempt >= self.retry_policy.max_attempts:
                db.execute("""
                    UPDATE connect_remote_audit_outbox SET status='failed',next_attempt_at=NULL,
                        last_error_code=?,updated_at=?
                    WHERE source_id=? AND sequence=? AND status='pending'
                """, (error_code, now.isoformat(), self.source_id, sequence))
            else:
                due = now + timedelta(seconds=self.retry_policy.delay_after(attempt))
                db.execute("""
                    UPDATE connect_remote_audit_outbox SET next_attempt_at=?,last_error_code=?,updated_at=?
                    WHERE source_id=? AND sequence=? AND status='pending'
                """, (due.isoformat(), error_code, now.isoformat(), self.source_id, sequence))

    def _mark_failed(self, sequence: int, now: datetime, error_code: str) -> None:
        with self._connect() as db:
            db.execute("""
                UPDATE connect_remote_audit_outbox SET status='failed',next_attempt_at=NULL,
                    last_error_code=?,updated_at=?
                WHERE source_id=? AND sequence=? AND status='pending'
            """, (error_code, now.isoformat(), self.source_id, sequence))

    def health_check(self) -> bool:
        response = self._request(method="GET", url=f"{self.endpoint_url}/health")
        if response.status != 200:
            return False
        value = self._json_response(response)
        return value.get("status") == "ok"


class StandardLibraryHTTPSAuditTransport:
    """Direct HTTPS transport with DNS pinning and public-address enforcement.

    No environment proxy is used. Every resolved address must be globally
    routable; the chosen address is pinned for the TLS connection while the
    original hostname remains the TLS SNI and certificate-validation name.
    """

    def request(
        self,
        *,
        method: str,
        url: str,
        headers: Mapping[str, str],
        body: bytes | None,
        timeout_seconds: float,
        max_response_bytes: int,
        allow_redirects: bool,
    ) -> RemoteHTTPResponse:
        import http.client
        import ipaddress
        import socket
        import ssl

        parsed = urlsplit(url)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            raise RemoteAuditTransportError("Transport accepts HTTPS URLs only.")
        if parsed.query or parsed.fragment:
            raise RemoteAuditTransportError("Transport does not accept query strings or fragments.")
        if allow_redirects:
            raise RemoteAuditTransportError("Redirects must remain disabled.")
        if method not in {"GET", "PUT"}:
            raise RemoteAuditTransportError("Unsupported remote audit HTTP method.")
        if not 0 < timeout_seconds <= 10 or not 0 < max_response_bytes <= 65536:
            raise RemoteAuditTransportError("Transport limits are outside the permitted range.")
        if body is not None and len(body) > 4096:
            raise RemoteAuditTransportError("Remote audit request exceeds the size limit.")
        try:
            port = parsed.port or 443
            host = parsed.hostname
            addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
            resolved = []
            for item in addresses:
                address = item[4][0]
                ip = ipaddress.ip_address(address.split("%", 1)[0])
                if not ip.is_global:
                    raise RemoteAuditTransportError("Remote audit destination resolved to a non-public address.")
                if address not in resolved:
                    resolved.append(address)
            if not resolved:
                raise RemoteAuditTransportError("Remote audit destination did not resolve.")
            context = ssl.create_default_context()
            last_error = None
            response = None
            for address in resolved:
                connection = None
                try:
                    class PinnedHTTPSConnection(http.client.HTTPSConnection):
                        def connect(self_nonlocal):
                            raw = socket.create_connection((address, port), timeout=timeout_seconds)
                            self_nonlocal.sock = context.wrap_socket(raw, server_hostname=host)

                    connection = PinnedHTTPSConnection(host, port=port, timeout=timeout_seconds, context=context)
                    path = parsed.path or "/"
                    connection.request(method, path, body=body, headers=dict(headers))
                    incoming = connection.getresponse()
                    payload = incoming.read(max_response_bytes + 1)
                    if len(payload) > max_response_bytes:
                        raise RemoteAuditTransportError("Remote audit response exceeds the size limit.")
                    response = RemoteHTTPResponse(
                        status=incoming.status,
                        headers={key: value for key, value in incoming.getheaders()},
                        body=payload,
                    )
                    break
                except RemoteAuditTransportError:
                    raise
                except (OSError, ssl.SSLError, http.client.HTTPException) as error:
                    last_error = error
                finally:
                    if connection is not None:
                        connection.close()
            if response is None:
                raise RemoteAuditTransportError("Remote audit HTTPS request failed.") from last_error
            return response
        except RemoteAuditTransportError:
            raise
        except (OSError, ValueError) as error:
            raise RemoteAuditTransportError("Remote audit HTTPS request could not be completed.") from error


@dataclass(frozen=True)
class RemoteAuditSchedulerResult:
    checked: int
    delivered: int
    pending: int
    failed: int
    health_ok: bool | None


class RemoteAuditRetryScheduler:
    """Single-invocation scheduler hook for cron or a host-managed worker.

    This class creates no thread, timer, background process, or implicit
    network activity. The host decides when run_once() is invoked.
    """

    def __init__(self, store: RemoteAuditAnchorStore, *, batch_limit: int = 100) -> None:
        if not isinstance(store, RemoteAuditAnchorStore):
            raise TypeError("A RemoteAuditAnchorStore instance is required.")
        if isinstance(batch_limit, bool) or not isinstance(batch_limit, int) or not 1 <= batch_limit <= 1000:
            raise ValueError("Scheduler batch limit must be between 1 and 1000.")
        self.store = store
        self.batch_limit = batch_limit

    def run_once(self, *, now: datetime | None = None, check_health: bool = True) -> RemoteAuditSchedulerResult:
        records = self.store.deliver_pending(limit=self.batch_limit, now=now)
        health = self.store.health_check() if check_health else None
        return RemoteAuditSchedulerResult(
            checked=len(records),
            delivered=sum(record.status == "delivered" for record in records),
            pending=sum(record.status == "pending" for record in records),
            failed=sum(record.status == "failed" for record in records),
            health_ok=health,
        )
