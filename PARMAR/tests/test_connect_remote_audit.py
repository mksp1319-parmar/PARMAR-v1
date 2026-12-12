from datetime import datetime, timedelta, timezone
import json
import sqlite3

import pytest

from PARMAR.connect.mtls_registry import AuditAnchor
from PARMAR.connect.remote_audit import (
    RemoteAuditAnchorStore,
    RemoteAuditDeliveryFailed,
    RemoteAuditDeliveryPending,
    RemoteHTTPResponse,
    RetryPolicy,
)

NOW = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)
TOKEN = "test-only-bearer-token-123456"


class FakeTransport:
    def __init__(self):
        self.latest_anchor = None
        self.responses = []
        self.requests = []

    def request(self, **kwargs):
        self.requests.append(kwargs)
        if self.responses:
            return self.responses.pop(0)
        if kwargs["method"] == "GET" and kwargs["url"].endswith("/health"):
            return response(200, {"status": "ok"})
        if kwargs["method"] == "GET":
            if self.latest_anchor is None:
                return RemoteHTTPResponse(404, {}, b"")
            return response(200, self.latest_anchor)
        if kwargs["method"] == "PUT":
            payload = json.loads(kwargs["body"])
            self.latest_anchor = payload
            return response(201, payload)
        raise AssertionError("Unexpected method")


def response(status, payload):
    return RemoteHTTPResponse(
        status,
        {"Content-Type": "application/json"},
        json.dumps(payload).encode(),
    )


def make_store(tmp_path, transport=None, policy=None, token_provider=None):
    return RemoteAuditAnchorStore(
        endpoint_url="https://audit.example.test",
        source_id="parmar-mtls-prod",
        database_path=tmp_path / "private" / "outbox.sqlite3",
        transport=transport or FakeTransport(),
        bearer_token_provider=token_provider or (lambda: TOKEN),
        retry_policy=policy or RetryPolicy(max_attempts=3, base_delay_seconds=2, max_delay_seconds=8),
    )


def anchor(sequence=1, event_hash="a" * 64):
    return AuditAnchor(sequence, event_hash, NOW, "parmar-mtls-prod")


def test_successful_publish_and_remote_latest(tmp_path):
    transport = FakeTransport()
    store = make_store(tmp_path, transport)
    store.publish(anchor())
    record = store.get_delivery(1)
    assert record.status == "delivered"
    assert record.attempts == 1
    assert record.delivered_at is not None
    assert store.latest() == anchor()
    put = next(item for item in transport.requests if item["method"] == "PUT")
    assert put["allow_redirects"] is False
    assert put["timeout_seconds"] == 5.0
    assert put["headers"]["Idempotency-Key"] == record.idempotency_key


def test_transient_failure_is_durably_queued_then_retried(tmp_path):
    transport = FakeTransport()
    transport.responses = [response(503, {"error": "temporarily unavailable"})]
    store = make_store(tmp_path, transport)
    with pytest.raises(RemoteAuditDeliveryPending):
        store.publish(anchor())
    queued = store.get_delivery(1)
    assert queued.status == "pending"
    assert queued.attempts == 1
    assert queued.last_error_code == "http_503"
    assert queued.next_attempt_at is not None

    delivered = store.deliver_pending(now=queued.next_attempt_at + timedelta(seconds=1))
    assert delivered[0].status == "delivered"
    assert delivered[0].attempts == 2
    assert len([item for item in transport.requests if item["method"] == "PUT"]) == 2
    keys = [item["headers"]["Idempotency-Key"] for item in transport.requests if item["method"] == "PUT"]
    assert keys[0] == keys[1]


def test_duplicate_publish_is_idempotent(tmp_path):
    transport = FakeTransport()
    store = make_store(tmp_path, transport)
    store.publish(anchor())
    before = len(transport.requests)
    store.publish(anchor())
    assert len(transport.requests) == before
    assert len(store.list_deliveries()) == 1


def test_conflicting_hash_for_same_sequence_is_rejected(tmp_path):
    store = make_store(tmp_path)
    store.publish(anchor())
    with pytest.raises(ValueError):
        store.publish(anchor(event_hash="b" * 64))


def test_outbox_persists_without_credentials(tmp_path):
    db_path = tmp_path / "private" / "outbox.sqlite3"
    transport = FakeTransport()
    transport.responses = [response(503, {"error": "retry"})]
    store = make_store(tmp_path, transport)
    with pytest.raises(RemoteAuditDeliveryPending):
        store.publish(anchor())
    store_again = RemoteAuditAnchorStore(
        endpoint_url="https://audit.example.test",
        source_id="parmar-mtls-prod",
        database_path=db_path,
        transport=FakeTransport(),
        bearer_token_provider=lambda: TOKEN,
        retry_policy=RetryPolicy(max_attempts=3, base_delay_seconds=2, max_delay_seconds=8),
    )
    assert store_again.get_delivery(1).status == "pending"
    assert TOKEN.encode() not in db_path.read_bytes()


def test_endpoint_and_source_validation(tmp_path):
    for endpoint in (
        "http://audit.example.test",
        "https://user:pass@audit.example.test",
        "https://audit.example.test?token=secret",
        "https://audit.example.test/#fragment",
    ):
        with pytest.raises(ValueError):
            RemoteAuditAnchorStore(
                endpoint_url=endpoint,
                source_id="parmar",
                database_path=tmp_path / "x.sqlite3",
                transport=FakeTransport(),
                bearer_token_provider=lambda: TOKEN,
            )
    with pytest.raises(ValueError):
        RemoteAuditAnchorStore(
            endpoint_url="https://audit.example.test",
            source_id="../unsafe",
            database_path=tmp_path / "other" / "outbox.sqlite3",
            transport=FakeTransport(),
            bearer_token_provider=lambda: TOKEN,
        )


def test_invalid_or_missing_token_fails_closed_and_is_not_persisted(tmp_path):
    transport = FakeTransport()
    store = make_store(tmp_path, transport, token_provider=lambda: "short")
    with pytest.raises(RemoteAuditDeliveryPending):
        store.publish(anchor())
    record = store.get_delivery(1)
    assert record.status == "pending"
    assert record.last_error_code == "transport_error"
    assert not any("Authorization" in request["headers"] for request in transport.requests)


def test_remote_receipt_mismatch_is_permanent_failure(tmp_path):
    transport = FakeTransport()
    transport.responses = [response(201, {
        "source_id": "parmar-mtls-prod",
        "sequence": 1,
        "event_hash": "f" * 64,
        "anchored_at": NOW.isoformat(),
    })]
    store = make_store(tmp_path, transport)
    with pytest.raises(RemoteAuditDeliveryFailed):
        store.publish(anchor())
    record = store.get_delivery(1)
    assert record.status == "failed"
    assert record.last_error_code == "receipt_mismatch"


def test_retry_budget_exhaustion_marks_failed(tmp_path):
    transport = FakeTransport()
    transport.responses = [response(503, {}), response(503, {})]
    store = make_store(
        tmp_path, transport,
        policy=RetryPolicy(max_attempts=2, base_delay_seconds=1, max_delay_seconds=2),
    )
    with pytest.raises(RemoteAuditDeliveryPending):
        store.publish(anchor())
    queued = store.get_delivery(1)
    result = store.deliver_pending(now=queued.next_attempt_at + timedelta(seconds=1))
    assert result[0].status == "failed"
    assert result[0].attempts == 2
    assert result[0].next_attempt_at is None


def test_health_check_and_bounded_batch_validation(tmp_path):
    store = make_store(tmp_path)
    assert store.health_check() is True
    with pytest.raises(ValueError):
        store.deliver_pending(limit=0)
    with pytest.raises(ValueError):
        store.list_deliveries(limit=1001)


def test_transport_contract_sets_no_redirect_and_bounds_response(tmp_path):
    transport = FakeTransport()
    store = make_store(tmp_path, transport)
    store.health_check()
    request = transport.requests[-1]
    assert request["max_response_bytes"] == store.MAX_RESPONSE_BYTES
    assert request["allow_redirects"] is False
    assert request["headers"]["Authorization"] == f"Bearer {TOKEN}"


def test_scheduler_reports_delivery_health_and_failures(tmp_path):
    from PARMAR.connect.remote_audit import RemoteAuditRetryScheduler

    transport = FakeTransport()
    store = make_store(tmp_path, transport)
    store.publish(anchor())
    scheduler = RemoteAuditRetryScheduler(store, batch_limit=5)
    result = scheduler.run_once(now=NOW + timedelta(seconds=10), check_health=True)
    assert result.checked == 0
    assert result.delivered == 0
    assert result.pending == 0
    assert result.failed == 0
    assert result.health_ok is True


def test_scheduler_retries_due_pending_checkpoint(tmp_path):
    from PARMAR.connect.remote_audit import RemoteAuditRetryScheduler

    transport = FakeTransport()
    transport.responses = [response(503, {"error": "retry"})]
    store = make_store(tmp_path, transport)
    with pytest.raises(RemoteAuditDeliveryPending):
        store.publish(anchor())
    due = store.get_delivery(1).next_attempt_at
    result = RemoteAuditRetryScheduler(store).run_once(
        now=due + timedelta(seconds=1), check_health=False
    )
    assert result.checked == 1
    assert result.delivered == 1
    assert result.pending == 0
    assert result.failed == 0
    assert result.health_ok is None


def test_standard_transport_rejects_redirect_opt_in_and_http():
    from PARMAR.connect.remote_audit import (
        RemoteAuditTransportError,
        StandardLibraryHTTPSAuditTransport,
    )

    transport = StandardLibraryHTTPSAuditTransport()
    with pytest.raises(RemoteAuditTransportError):
        transport.request(
            method="GET", url="http://example.test/health", headers={},
            body=None, timeout_seconds=2, max_response_bytes=1024,
            allow_redirects=False,
        )
    with pytest.raises(RemoteAuditTransportError):
        transport.request(
            method="GET", url="https://example.test/health", headers={},
            body=None, timeout_seconds=2, max_response_bytes=1024,
            allow_redirects=True,
        )


def test_standard_transport_rejects_private_dns_results(monkeypatch):
    import socket
    from PARMAR.connect.remote_audit import (
        RemoteAuditTransportError,
        StandardLibraryHTTPSAuditTransport,
    )

    monkeypatch.setattr(
        socket, "getaddrinfo",
        lambda *args, **kwargs: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))],
    )
    with pytest.raises(RemoteAuditTransportError):
        StandardLibraryHTTPSAuditTransport().request(
            method="GET", url="https://audit.example.test/health", headers={},
            body=None, timeout_seconds=2, max_response_bytes=1024,
            allow_redirects=False,
        )
