import base64
import hashlib
import shutil
import socket
import ssl
import subprocess
import threading
import json
from urllib.parse import urlsplit

import pytest

from PARMAR.connect.discovery import OAuthDiscovery
from PARMAR.connect.external_http import ConnectExternalHTTPAdapter
from PARMAR.connect.https_host import ConnectHTTPSHost, HostAuthorizationContext
from PARMAR.connect.http import StreamableHTTPTransport
from PARMAR.connect.oauth import OAuthClientRegistration, OAuthClientRegistry
from PARMAR.connect.oauth_http import OAuthTokenHTTPHandler
from PARMAR.connect.tokens import OAuthTokenEndpoint
from PARMAR.connect.sqlite_invitations import SQLiteInvitationRegistry


def make_adapter(tmp_path):
    clients = OAuthClientRegistry((
        OAuthClientRegistration(
            client_id="host-test",
            redirect_uris=("https://client.example/callback",),
            allowed_scopes=frozenset({"connect.tools.read"}),
        ),
    ))
    issuer = "https://parmar.example"
    registry = SQLiteInvitationRegistry(tmp_path / "host.sqlite3")
    discovery = OAuthDiscovery(
        issuer=issuer, resource=issuer + "/mcp", clients=clients
    )
    token_endpoint = OAuthTokenEndpoint(
        registry=registry, clients=clients,
        issuer=issuer, resource=issuer + "/mcp",
    )
    return ConnectExternalHTTPAdapter(
        discovery=discovery,
        token_handler=OAuthTokenHTTPHandler(endpoint=token_endpoint),
        mcp_transport=StreamableHTTPTransport(),
    )


def make_host(tmp_path, **overrides):
    values = {
        "tls_context": ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER),
        "adapter": make_adapter(tmp_path),
        "authorization_path": "/oauth/authorize",
        "owner_context_resolver": lambda _context: object(),
    }
    values.update(overrides)
    return ConnectHTTPSHost(**values)


def test_host_requires_server_side_tls_context(tmp_path):
    with pytest.raises(TypeError, match="server-side"):
        make_host(tmp_path, tls_context=ssl.create_default_context())


@pytest.mark.parametrize("timeout,limit", [
    (0, 4), (31, 4), (1, 0), (1, 129), (True, 4), (1, True),
])
def test_host_rejects_unsafe_timeout_or_connection_limits(tmp_path, timeout, limit):
    with pytest.raises(ValueError):
        make_host(
            tmp_path, socket_timeout_seconds=timeout, max_connections=limit
        )


def test_host_requires_server_owned_authorization_context_resolver(tmp_path):
    with pytest.raises(TypeError, match="trusted owner-session"):
        make_host(tmp_path, owner_context_resolver=None)


def test_plain_tcp_connection_is_closed_when_tls_handshake_fails(tmp_path):
    host = make_host(tmp_path, socket_timeout_seconds=0.2)
    server_side, client_side = socket.socketpair()
    try:
        host.handle_connection(server_side)
        assert server_side.fileno() == -1
    finally:
        client_side.close()


def test_host_rejects_an_already_wrapped_tls_socket(tmp_path):
    host = make_host(tmp_path)
    server_side, client_side = socket.socketpair()
    wrapped = ssl.create_default_context().wrap_socket(
        server_side, do_handshake_on_connect=False
    )
    try:
        with pytest.raises(TypeError, match="unwrapped TCP"):
            host.handle_connection(wrapped)
    finally:
        wrapped.close()
        client_side.close()


def test_authorization_path_must_be_a_path_not_a_query_string(tmp_path):
    with pytest.raises(ValueError, match="absolute URL path"):
        make_host(tmp_path, authorization_path="/oauth/authorize?owner=spoof")


def test_safe_host_log_does_not_include_request_path_or_query(tmp_path):
    from PARMAR.connect.host_boundary import (
        BoundedHTTPRequest, safe_connect_log_fields,
    )

    request = BoundedHTTPRequest(
        method="GET", path="/invite/secret-id", query_string="token=secret",
        headers={"authorization": "Bearer secret"}, body=b"",
    )
    fields = safe_connect_log_fields(request, 200)
    assert fields == {
        "method": "GET", "route": "external-connect",
        "status": 200, "body_bytes": 0,
    }
    assert "secret" not in repr(fields)


def test_response_writer_drops_invalid_or_duplicate_header_names():
    class FakeTLS:
        def __init__(self):
            self.payload = b""

        def sendall(self, payload):
            self.payload += payload

    connection = FakeTLS()
    ConnectHTTPSHost._write_response(
        connection, 200,
        {
            "Content-Type": "application/json",
            "Bad Header": "injected",
            "X-Good": "safe",
            "x-good": "duplicate",
            "X-Control": "bad\x01value",
            "X-CRLF": "safe\r\nInjected: yes",
            "Content-Length": "999",
        },
        b"{}",
    )
    head = connection.payload.split(b"\r\n\r\n", 1)[0].decode("latin-1")
    assert "Content-Type: application/json" in head
    assert "X-Good: safe" in head
    assert "Bad Header" not in head
    assert "duplicate" not in head
    assert "X-Control" not in head
    assert "Injected:" not in head
    assert "Content-Length: 2" in head
    assert "Content-Length: 999" not in head


@pytest.mark.parametrize("invalid_status", [99, 199, 600, -1, True, "302"])
def test_response_writer_replaces_invalid_status_and_discards_headers(invalid_status):
    class FakeTLS:
        def __init__(self):
            self.payload = b""

        def sendall(self, payload):
            self.payload += payload

    connection = FakeTLS()
    ConnectHTTPSHost._write_response(
        connection, invalid_status,
        {"Location": "https://attacker.example/steal", "X-Adapter": "untrusted"},
        b"adapter body",
    )
    head, body = connection.payload.split(b"\r\n\r\n", 1)
    assert head.startswith(b"HTTP/1.1 500 Internal Server Error")
    assert b"Location:" not in head
    assert b"X-Adapter:" not in head
    assert body == b'{"error":"internal_error"}'


def test_response_writer_replaces_non_bytes_body_and_discards_redirect_headers():
    class FakeTLS:
        def __init__(self):
            self.payload = b""

        def sendall(self, payload):
            self.payload += payload

    connection = FakeTLS()
    ConnectHTTPSHost._write_response(
        connection, 302,
        {"Location": "https://attacker.example/steal"},
        "not bytes",
    )
    head, body = connection.payload.split(b"\r\n\r\n", 1)
    assert head.startswith(b"HTTP/1.1 500 Internal Server Error")
    assert b"Location:" not in head
    assert body == b'{"error":"internal_error"}'


pytestmark_tls = pytest.mark.skipif(
    shutil.which("openssl") is None, reason="OpenSSL CLI is required"
)


def _run_openssl(*args):
    subprocess.run(args, check=True, capture_output=True, text=True)


@pytest.fixture
def server_certificate(tmp_path):
    key = tmp_path / "server.key"
    cert = tmp_path / "server.pem"
    _run_openssl(
        "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
        "-keyout", str(key), "-out", str(cert), "-subj", "/CN=localhost",
        "-days", "2", "-sha256", "-addext",
        "subjectAltName=DNS:localhost",
    )
    return cert, key


def _serve_tls_request(host, server_side, client_side, request, ca_cert, client_certificate=None, client_key=None):
    failures = []

    def serve():
        try:
            host.handle_connection(server_side)
        except Exception as exc:
            failures.append(exc)

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    client_context = ssl.create_default_context(
        ssl.Purpose.SERVER_AUTH, cafile=str(ca_cert)
    )
    client_context.check_hostname = True
    client_context.minimum_version = ssl.TLSVersion.TLSv1_2
    if client_certificate is not None or client_key is not None:
        if client_certificate is None or client_key is None:
            raise ValueError("Both client certificate and key are required")
        client_context.load_cert_chain(str(client_certificate), str(client_key))
    response = b""
    try:
        with client_context.wrap_socket(client_side, server_hostname="localhost") as tls:
            tls.sendall(request)
            chunks = []
            while True:
                chunk = tls.recv(4096)
                if not chunk:
                    break
                chunks.append(chunk)
            response = b"".join(chunks)
    finally:
        thread.join(timeout=5)
    assert not thread.is_alive()
    assert not failures
    return response


def _attempt_tls_request(host, server_side, client_side, request, server_ca, client_certificate=None, client_key=None):
    failures = []

    def serve():
        try:
            host.handle_connection(server_side)
        except Exception as exc:
            failures.append(exc)

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    client_context = ssl.create_default_context(
        ssl.Purpose.SERVER_AUTH, cafile=str(server_ca)
    )
    client_context.check_hostname = True
    client_context.minimum_version = ssl.TLSVersion.TLSv1_2
    if client_certificate is not None:
        client_context.load_cert_chain(str(client_certificate), str(client_key))
    response = b""
    try:
        with client_context.wrap_socket(client_side, server_hostname="localhost") as tls:
            try:
                tls.sendall(request)
                while True:
                    chunk = tls.recv(4096)
                    if not chunk:
                        break
                    response += chunk
            except (ssl.SSLError, OSError):
                pass
    except (ssl.SSLError, OSError):
        pass
    finally:
        thread.join(timeout=5)
    assert not thread.is_alive()
    assert not failures
    return response


@pytestmark_tls
def test_real_tls_handshake_dispatches_discovery_through_external_adapter(
    tmp_path, server_certificate,
):
    cert, key = server_certificate
    server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_context.minimum_version = ssl.TLSVersion.TLSv1_2
    server_context.load_cert_chain(str(cert), str(key))
    logs = []
    host = make_host(tmp_path, tls_context=server_context, logger=logs.append)
    server_side, client_side = socket.socketpair()
    response = _serve_tls_request(
        host, server_side, client_side,
        b"GET /.well-known/oauth-authorization-server HTTP/1.1\r\n"
        b"Host: parmar.example\r\nConnection: close\r\n\r\n",
        cert,
    )
    assert response.startswith(b"HTTP/1.1 200 OK\r\n")
    assert b'"issuer":"https://parmar.example"' in response
    assert logs == [{
        "method": "GET", "route": "external-connect",
        "status": 200, "body_bytes": 0,
    }]


@pytestmark_tls
def test_real_tls_authorization_context_comes_from_host_resolver_not_headers(
    tmp_path, server_certificate,
):
    cert, key = server_certificate
    server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_context.load_cert_chain(str(cert), str(key))
    resolved = []

    def resolve(context):
        assert isinstance(context, HostAuthorizationContext)
        assert context.request.headers.get("cookie") == "__Host-parmar_session=browser-token"
        assert context.request.headers.get("x-parmar-owner") == "attacker"
        resolved.append((
            isinstance(context.tls_socket, ssl.SSLSocket),
            context.tls_socket.version(),
            context.request.path,
        ))
        return object()

    host = make_host(
        tmp_path, tls_context=server_context,
        owner_context_resolver=resolve,
    )
    server_side, client_side = socket.socketpair()
    response = _serve_tls_request(
        host, server_side, client_side,
        b"GET /oauth/authorize?owner=attacker HTTP/1.1\r\n"
        b"Host: parmar.example\r\n"
        b"X-Forwarded-For: 203.0.113.99\r\n"
        b"X-PARMAR-Owner: attacker\r\n"
        b"Cookie: __Host-parmar_session=browser-token\r\n\r\n",
        cert,
    )
    assert response.startswith(b"HTTP/1.1 503 Service Unavailable\r\n")
    assert len(resolved) == 1
    assert resolved[0][0] is True
    assert resolved[0][1] in {"TLSv1.2", "TLSv1.3"}
    assert resolved[0][2] == "/oauth/authorize"



@pytestmark_tls
def test_real_tls_request_timeout_returns_408(tmp_path, server_certificate):
    cert, key = server_certificate
    server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_context.load_cert_chain(str(cert), str(key))
    host = make_host(
        tmp_path, tls_context=server_context, socket_timeout_seconds=0.2
    )
    server_side, client_side = socket.socketpair()
    failures = []

    def serve():
        try:
            host.handle_connection(server_side)
        except Exception as exc:
            failures.append(exc)

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    client_context = ssl.create_default_context(
        ssl.Purpose.SERVER_AUTH, cafile=str(cert)
    )
    client_context.check_hostname = True
    client_context.minimum_version = ssl.TLSVersion.TLSv1_2
    with client_context.wrap_socket(client_side, server_hostname="localhost") as tls:
        tls.sendall(b"GET / HTTP/1.1\r\nHost: parmar.example\r\n")
        response = b""
        while True:
            chunk = tls.recv(4096)
            if not chunk:
                break
            response += chunk
    thread.join(timeout=5)
    assert not thread.is_alive()
    assert not failures
    assert response.startswith(b"HTTP/1.1 408 Request Timeout\r\n")


@pytestmark_tls
def test_connection_limit_closes_excess_socket_without_waiting(tmp_path):
    host = make_host(tmp_path, socket_timeout_seconds=0.3, max_connections=1)
    first_server, first_client = socket.socketpair()
    second_server, second_client = socket.socketpair()
    failures = []

    def serve_first():
        try:
            host.handle_connection(first_server)
        except Exception as exc:
            failures.append(exc)

    thread = threading.Thread(target=serve_first, daemon=True)
    thread.start()
    try:
        # The first connection owns the sole slot while blocked in TLS handshake.
        host.handle_connection(second_server)
        assert second_server.fileno() == -1
    finally:
        first_client.close()
        second_client.close()
        thread.join(timeout=5)
    assert not thread.is_alive()
    assert not failures



@pytestmark_tls
@pytest.mark.parametrize("failure_kind", ["tls_handshake", "before_request", "partial_body"])
def test_client_disconnect_releases_connection_slot_and_host_remains_usable(
    tmp_path, server_certificate, failure_kind,
):
    cert, key = server_certificate
    server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_context.minimum_version = ssl.TLSVersion.TLSv1_2
    server_context.load_cert_chain(str(cert), str(key))
    host = make_host(
        tmp_path, tls_context=server_context,
        socket_timeout_seconds=1.0, max_connections=1,
    )
    server_side, client_side = socket.socketpair()
    failures = []

    def serve_disconnected_client():
        try:
            host.handle_connection(server_side)
        except Exception as exc:
            failures.append(exc)

    thread = threading.Thread(target=serve_disconnected_client, daemon=True)
    thread.start()
    if failure_kind == "tls_handshake":
        client_side.sendall(b"not a TLS record")
        client_side.close()
    else:
        client_context = ssl.create_default_context(
            ssl.Purpose.SERVER_AUTH, cafile=str(cert)
        )
        client_context.check_hostname = True
        client_context.minimum_version = ssl.TLSVersion.TLSv1_2
        tls_client = client_context.wrap_socket(
            client_side, server_hostname="localhost"
        )
        if failure_kind == "partial_body":
            tls_client.sendall(
                b"POST /mcp HTTP/1.1\r\n"
                b"Host: parmar.example\r\n"
                b"Content-Length: 5\r\n\r\nxx"
            )
        # Closing immediately after the handshake exercises EOF before a request.
        tls_client.close()

    thread.join(timeout=5)
    assert not thread.is_alive()
    assert not failures

    # max_connections=1: a successful follow-up proves the failed connection
    # released its semaphore slot and did not poison the host lifecycle.
    followup_server, followup_client = socket.socketpair()
    response = _serve_tls_request(
        host, followup_server, followup_client,
        b"GET /.well-known/oauth-authorization-server HTTP/1.1\r\n"
        b"Host: parmar.example\r\nConnection: close\r\n\r\n",
        cert,
    )
    assert response.startswith(b"HTTP/1.1 200 OK\r\n")

@pytestmark_tls
def test_repeated_authorization_resolver_failures_release_connection_accounting(
    tmp_path, server_certificate,
):
    cert, key = server_certificate
    server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_context.minimum_version = ssl.TLSVersion.TLSv1_2
    server_context.load_cert_chain(str(cert), str(key))
    resolver_calls = []

    def broken_resolver(_context):
        resolver_calls.append(True)
        raise RuntimeError("private resolver detail must not escape")

    host = make_host(
        tmp_path, tls_context=server_context,
        owner_context_resolver=broken_resolver,
        socket_timeout_seconds=1.0, max_connections=1,
    )
    for attempt in range(3):
        server_side, client_side = socket.socketpair()
        response = _serve_tls_request(
            host, server_side, client_side,
            b"GET /oauth/authorize?code=must-not-leak HTTP/1.1\r\n"
            b"Host: parmar.example\r\n\r\n",
            cert,
        )
        assert response.startswith(b"HTTP/1.1 500 Internal Server Error\r\n")
        assert b"private resolver detail" not in response
        assert host._active_connections == 0
        assert len(resolver_calls) == attempt + 1

        # The only semaphore slot must be reusable after every exception.
        assert host._slots.acquire(blocking=False)
        host._slots.release()

    # A normal request after repeated failures proves the host remains usable.
    followup_server, followup_client = socket.socketpair()
    followup = _serve_tls_request(
        host, followup_server, followup_client,
        b"GET /.well-known/oauth-authorization-server HTTP/1.1\r\n"
        b"Host: parmar.example\r\nConnection: close\r\n\r\n",
        cert,
    )
    assert followup.startswith(b"HTTP/1.1 200 OK\r\n")
    assert host._active_connections == 0

@pytestmark_tls
def test_shutdown_stops_new_connections_and_waits_for_active_request(
    tmp_path, server_certificate,
):
    cert, key = server_certificate
    server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_context.minimum_version = ssl.TLSVersion.TLSv1_2
    server_context.load_cert_chain(str(cert), str(key))
    resolver_entered = threading.Event()
    release_resolver = threading.Event()

    def blocking_resolver(_tls_socket):
        resolver_entered.set()
        assert release_resolver.wait(timeout=3)
        return object()

    host = make_host(
        tmp_path, tls_context=server_context,
        owner_context_resolver=blocking_resolver,
        socket_timeout_seconds=2.0, max_connections=1,
    )
    server_side, client_side = socket.socketpair()
    failures = []

    def serve():
        try:
            host.handle_connection(server_side)
        except Exception as exc:
            failures.append(exc)

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    client_context = ssl.create_default_context(
        ssl.Purpose.SERVER_AUTH, cafile=str(cert)
    )
    client_context.check_hostname = True
    client_context.minimum_version = ssl.TLSVersion.TLSv1_2
    tls_client = client_context.wrap_socket(client_side, server_hostname="localhost")
    tls_client.sendall(
        b"GET /oauth/authorize?code=private HTTP/1.1\r\n"
        b"Host: parmar.example\r\n\r\n"
    )
    assert resolver_entered.wait(timeout=3)

    assert host.shutdown(wait=False) is False
    # Repeated non-blocking shutdown remains idempotent while work is active.
    assert host.shutdown(wait=False) is False
    rejected_server, rejected_client = socket.socketpair()
    host.handle_connection(rejected_server)
    assert rejected_server.fileno() == -1

    assert host.shutdown(wait=True, timeout=0.01) is False
    release_resolver.set()
    response = b""
    while True:
        chunk = tls_client.recv(4096)
        if not chunk:
            break
        response += chunk
    tls_client.close()
    thread.join(timeout=5)

    assert not thread.is_alive()
    assert not failures
    assert response.startswith(b"HTTP/1.1 503 Service Unavailable\r\n")
    assert host.shutdown(wait=True, timeout=0.5) is True
    assert host.shutdown(wait=False) is True

    # Shutdown is idempotent and permanently rejects later accepted sockets.
    later_server, later_client = socket.socketpair()
    host.handle_connection(later_server)
    assert later_server.fileno() == -1
    later_client.close()


@pytest.mark.parametrize("timeout", [-0.1, float("inf"), float("-inf"), float("nan"), True])
def test_shutdown_rejects_invalid_timeouts(tmp_path, timeout):
    host = make_host(tmp_path)
    with pytest.raises(ValueError, match="timeout"):
        host.shutdown(timeout=timeout)


def test_shutdown_argument_validation_and_idle_completion(tmp_path):
    host = make_host(tmp_path)
    with pytest.raises(TypeError, match="wait"):
        host.shutdown(wait=1)
    assert host.shutdown(wait=True, timeout=0) is True
    assert host.shutdown(wait=False) is True


@pytestmark_tls
def test_concurrent_connections_and_shutdown_race_drain_all_slots(
    tmp_path, server_certificate,
):
    cert, key = server_certificate
    server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_context.minimum_version = ssl.TLSVersion.TLSv1_2
    server_context.load_cert_chain(str(cert), str(key))

    connection_count = 4
    entered_count = 0
    entered_lock = threading.Lock()
    all_entered = threading.Event()
    release_resolvers = threading.Event()

    def blocking_resolver(_tls_socket):
        nonlocal entered_count
        with entered_lock:
            entered_count += 1
            if entered_count == connection_count:
                all_entered.set()
        assert release_resolvers.wait(timeout=5)
        return object()

    host = make_host(
        tmp_path, tls_context=server_context,
        owner_context_resolver=blocking_resolver,
        socket_timeout_seconds=3.0, max_connections=connection_count,
    )
    clients = []
    workers = []
    worker_failures = []

    request = (
        b"GET /oauth/authorize?code=private HTTP/1.1\r\n"
        b"Host: parmar.example\r\n\r\n"
    )

    def start_connection():
        server_side, client_side = socket.socketpair()

        def serve():
            try:
                host.handle_connection(server_side)
            except Exception as exc:
                worker_failures.append(exc)

        worker = threading.Thread(target=serve, daemon=True)
        worker.start()
        client_context = ssl.create_default_context(
            ssl.Purpose.SERVER_AUTH, cafile=str(cert)
        )
        client_context.check_hostname = True
        client_context.minimum_version = ssl.TLSVersion.TLSv1_2
        tls_client = client_context.wrap_socket(
            client_side, server_hostname="localhost"
        )
        tls_client.sendall(request)
        clients.append(tls_client)
        workers.append(worker)

    for _ in range(connection_count):
        start_connection()

    assert all_entered.wait(timeout=5)
    assert entered_count == connection_count

    # Shutdown races with concurrent request handlers; no later socket may enter.
    assert host.shutdown(wait=False) is False
    rejected_server, rejected_client = socket.socketpair()
    host.handle_connection(rejected_server)
    assert rejected_server.fileno() == -1

    shutdown_results = []
    shutdown_threads = [
        threading.Thread(
            target=lambda: shutdown_results.append(
                host.shutdown(wait=True, timeout=3.0)
            ),
            daemon=True,
        )
        for _ in range(2)
    ]
    for thread in shutdown_threads:
        thread.start()

    release_resolvers.set()
    responses = []
    for client in clients:
        response = b""
        while True:
            chunk = client.recv(4096)
            if not chunk:
                break
            response += chunk
        responses.append(response)
        client.close()

    for worker in workers:
        worker.join(timeout=5)
        assert not worker.is_alive()
    for thread in shutdown_threads:
        thread.join(timeout=5)
        assert not thread.is_alive()

    rejected_client.close()
    assert not worker_failures
    assert len(responses) == connection_count
    assert all(
        response.startswith(b"HTTP/1.1 503 Service Unavailable\r\n")
        for response in responses
    )
    assert shutdown_results == [True, True]
    assert host._active_connections == 0
    # Every configured semaphore slot must have been returned exactly once.
    acquired_slots = sum(
        1 for _ in range(connection_count)
        if host._slots.acquire(blocking=False)
    )
    assert acquired_slots == connection_count
    for _ in range(acquired_slots):
        host._slots.release()
    assert host.shutdown(wait=True, timeout=0) is True


@pytestmark_tls
def test_repeated_capacity_saturation_cycles_restore_all_host_resources(
    tmp_path, server_certificate,
):
    cert, key = server_certificate
    server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_context.minimum_version = ssl.TLSVersion.TLSv1_2
    server_context.load_cert_chain(str(cert), str(key))

    capacity = 2
    host = None
    cycle_events = []
    cycle_lock = threading.Lock()
    current_cycle = {"index": -1}

    def blocking_resolver(_tls_socket):
        with cycle_lock:
            event = cycle_events[current_cycle["index"]]
        assert event.wait(timeout=5)
        return object()

    host = make_host(
        tmp_path, tls_context=server_context,
        owner_context_resolver=blocking_resolver,
        socket_timeout_seconds=3.0, max_connections=capacity,
    )
    request = (
        b"GET /oauth/authorize?code=private HTTP/1.1\r\n"
        b"Host: parmar.example\r\n\r\n"
    )

    for cycle in range(3):
        release = threading.Event()
        cycle_events.append(release)
        current_cycle["index"] = cycle
        clients = []
        workers = []
        failures = []

        for _ in range(capacity):
            server_side, client_side = socket.socketpair()

            def serve(sock=server_side):
                try:
                    host.handle_connection(sock)
                except Exception as exc:
                    failures.append(exc)

            worker = threading.Thread(target=serve, daemon=True)
            worker.start()
            client_context = ssl.create_default_context(
                ssl.Purpose.SERVER_AUTH, cafile=str(cert)
            )
            client_context.check_hostname = True
            client_context.minimum_version = ssl.TLSVersion.TLSv1_2
            tls_client = client_context.wrap_socket(
                client_side, server_hostname="localhost"
            )
            tls_client.sendall(request)
            clients.append(tls_client)
            workers.append(worker)

        # Both slots are occupied inside the trusted resolver before saturation.
        for _ in range(100):
            if host._active_connections == capacity:
                break
            threading.Event().wait(0.01)
        assert host._active_connections == capacity

        excess_server, excess_client = socket.socketpair()
        host.handle_connection(excess_server)
        assert excess_server.fileno() == -1
        assert host._active_connections == capacity

        release.set()
        responses = []
        for client in clients:
            response = b""
            while True:
                chunk = client.recv(4096)
                if not chunk:
                    break
                response += chunk
            responses.append(response)
            client.close()

        for worker in workers:
            worker.join(timeout=5)
            assert not worker.is_alive()
        excess_client.close()

        assert not failures
        assert len(responses) == capacity
        assert all(
            response.startswith(b"HTTP/1.1 503 Service Unavailable\r\n")
            for response in responses
        )
        assert host._active_connections == 0

        # All capacity slots are restored after every saturation/release cycle.
        restored = sum(
            1 for _ in range(capacity)
            if host._slots.acquire(blocking=False)
        )
        assert restored == capacity
        for _ in range(restored):
            host._slots.release()

    assert host.shutdown(wait=True, timeout=0) is True


@pytestmark_tls
def test_logger_exception_does_not_break_connection_cleanup(
    tmp_path, server_certificate,
):
    cert, key = server_certificate
    server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_context.minimum_version = ssl.TLSVersion.TLSv1_2
    server_context.load_cert_chain(str(cert), str(key))

    def broken_logger(_fields):
        raise RuntimeError("logger failure must remain isolated")

    host = make_host(
        tmp_path, tls_context=server_context,
        logger=broken_logger, max_connections=1,
    )
    server_side, client_side = socket.socketpair()
    response = _serve_tls_request(
        host, server_side, client_side,
        b"GET /.well-known/oauth-authorization-server HTTP/1.1\r\n"
        b"Host: parmar.example\r\nConnection: close\r\n\r\n",
        cert,
    )
    assert response.startswith(b"HTTP/1.1 200 OK\r\n")
    assert host._active_connections == 0
    assert host._slots.acquire(blocking=False)
    host._slots.release()


@pytestmark_tls
@pytest.mark.parametrize(
    "request,expected_status",
    [
        (
            b"GET / HTTP/1.1\r\nHost: parmar.example\r\n"
            b"Content-Length: 0\r\ncontent-length: 0\r\n\r\n",
            b"HTTP/1.1 400 Bad Request\r\n",
        ),
        (
            b"GET / HTTP/1.1\r\nHost: parmar.example\r\n"
            + b"X-Oversized: " + b"a" * 16_500 + b"\r\n\r\n",
            b"HTTP/1.1 431 Request Header Fields Too Large\r\n",
        ),
        (
            b"POST /mcp HTTP/1.1\r\nHost: parmar.example\r\n"
            b"Content-Length: 65537\r\n\r\n",
            b"HTTP/1.1 413 Content Too Large\r\n",
        ),
    ],
    ids=["duplicate-header", "oversized-header", "oversized-body"],
)
def test_real_tls_parser_rejections_return_bounded_status_and_release_slot(
    tmp_path, server_certificate, request, expected_status,
):
    cert, key = server_certificate
    server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_context.minimum_version = ssl.TLSVersion.TLSv1_2
    server_context.load_cert_chain(str(cert), str(key))
    host = make_host(
        tmp_path, tls_context=server_context,
        socket_timeout_seconds=1.0, max_connections=1,
    )

    server_side, client_side = socket.socketpair()
    response = _serve_tls_request(
        host, server_side, client_side, request, cert
    )
    assert response.startswith(expected_status)
    assert b"invalid_request" in response
    assert host._active_connections == 0

    # A rejected malformed request must not consume the only host slot.
    assert host._slots.acquire(blocking=False)
    host._slots.release()

    followup_server, followup_client = socket.socketpair()
    followup = _serve_tls_request(
        host, followup_server, followup_client,
        b"GET /.well-known/oauth-authorization-server HTTP/1.1\r\n"
        b"Host: parmar.example\r\nConnection: close\r\n\r\n",
        cert,
    )
    assert followup.startswith(b"HTTP/1.1 200 OK\r\n")
    assert host._active_connections == 0


def test_closed_accepted_socket_releases_connection_accounting_and_slot(tmp_path):
    host = make_host(tmp_path, max_connections=1)
    closed_server, peer = socket.socketpair()
    closed_server.close()

    # The accepted descriptor can be closed before the host starts handling it.
    # Its settimeout failure must still unwind both active-count and semaphore state.
    host.handle_connection(closed_server)
    assert host._active_connections == 0
    assert host._slots.acquire(blocking=False)
    host._slots.release()
    peer.close()

    assert host.shutdown(wait=True, timeout=0) is True


@pytestmark_tls
def test_response_write_disconnect_still_releases_connection_resources(
    tmp_path, server_certificate,
):
    cert, key = server_certificate
    server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_context.minimum_version = ssl.TLSVersion.TLSv1_2
    server_context.load_cert_chain(str(cert), str(key))
    logs = []
    write_attempted = threading.Event()
    host = make_host(
        tmp_path, tls_context=server_context,
        logger=logs.append, max_connections=1,
    )

    def broken_writer(_connection, _status, _headers, _body):
        write_attempted.set()
        raise BrokenPipeError("simulated peer disconnect during response write")

    # Deterministically exercise the same OSError path as TLS sendall() failure.
    host._write_response = broken_writer
    server_side, client_side = socket.socketpair()
    failures = []

    def serve():
        try:
            host.handle_connection(server_side)
        except Exception as exc:
            failures.append(exc)

    worker = threading.Thread(target=serve, daemon=True)
    worker.start()
    client_context = ssl.create_default_context(
        ssl.Purpose.SERVER_AUTH, cafile=str(cert)
    )
    client_context.check_hostname = True
    client_context.minimum_version = ssl.TLSVersion.TLSv1_2
    tls_client = client_context.wrap_socket(
        client_side, server_hostname="localhost"
    )
    tls_client.sendall(
        b"GET /.well-known/oauth-authorization-server HTTP/1.1\r\n"
        b"Host: parmar.example\r\nConnection: close\r\n\r\n"
    )
    # The peer disappears while the server is preparing its response.
    tls_client.close()
    assert write_attempted.wait(timeout=3)
    worker.join(timeout=5)

    assert not worker.is_alive()
    assert not failures
    assert host._active_connections == 0
    assert host._slots.acquire(blocking=False)
    host._slots.release()
    assert logs == [{
        "method": "GET", "route": "external-connect",
        "status": 400, "body_bytes": 0,
    }]

    # A failed response write must not poison the next accepted connection.
    host._write_response = ConnectHTTPSHost._write_response
    followup_server, followup_client = socket.socketpair()
    followup = _serve_tls_request(
        host, followup_server, followup_client,
        b"GET /.well-known/oauth-authorization-server HTTP/1.1\r\n"
        b"Host: parmar.example\r\nConnection: close\r\n\r\n",
        cert,
    )
    assert followup.startswith(b"HTTP/1.1 200 OK\r\n")
    assert host._active_connections == 0
    assert host.shutdown(wait=True, timeout=0) is True



@pytestmark_tls
def test_real_https_host_passes_direct_tls_socket_to_external_redemption_resolver(
    tmp_path, server_certificate,
):
    from PARMAR.connect.client_auth import VerifiedClientIdentity

    cert, key = server_certificate
    server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_context.minimum_version = ssl.TLSVersion.TLSv1_2
    server_context.load_cert_chain(str(cert), str(key))

    clients = OAuthClientRegistry((
        OAuthClientRegistration(
            client_id="host-redemption-client",
            redirect_uris=("https://client.example/callback",),
            allowed_scopes=frozenset({"connect.tools.read"}),
        ),
    ))
    issuer = "https://parmar.example"
    registry = SQLiteInvitationRegistry(tmp_path / "host-redemption.sqlite3")
    invitation = registry.create(
        owner_id="owner-host", scopes={"connect.tools.read"}
    )
    discovery = OAuthDiscovery(
        issuer=issuer, resource=issuer + "/mcp", clients=clients
    )
    token_endpoint = OAuthTokenEndpoint(
        registry=registry, clients=clients,
        issuer=issuer, resource=issuer + "/mcp",
    )
    observed = []

    def resolve_client(connection):
        observed.append(connection)
        if not isinstance(connection, ssl.SSLSocket):
            raise PermissionError("direct TLS socket required")
        return VerifiedClientIdentity(
            client_id="host-redemption-client",
            client_name="Host Redemption Test",
        )

    adapter = ConnectExternalHTTPAdapter(
        discovery=discovery,
        token_handler=OAuthTokenHTTPHandler(endpoint=token_endpoint),
        mcp_transport=StreamableHTTPTransport(),
        redemption_registry=registry,
        client_identity_resolver=resolve_client,
    )
    host = make_host(
        tmp_path, tls_context=server_context, adapter=adapter,
    )
    payload = json.dumps({
        "invitation_id": invitation.invitation_id,
        "invitation_token": invitation.token,
        "requested_scopes": ["connect.tools.read"],
    }).encode()
    request = (
        b"POST /api/connect/redemptions HTTP/1.1\r\n"
        b"Host: parmar.example\r\n"
        b"Content-Type: application/json\r\n"
        + f"Content-Length: {len(payload)}\r\n".encode()
        + b"Connection: close\r\n\r\n"
        + payload
    )
    server_side, client_side = socket.socketpair()
    response = _serve_tls_request(
        host, server_side, client_side, request, cert,
    )
    assert response.startswith(b"HTTP/1.1 202 Accepted\r\n")
    assert len(observed) == 1
    assert isinstance(observed[0], ssl.SSLSocket)
    pending = registry.pending_for_owner(owner_id="owner-host")
    assert len(pending) == 1
    assert pending[0].client_id == "host-redemption-client"



@pytest.fixture
def trusted_client_certificate(tmp_path):
    ca_key = tmp_path / "client-ca.key"
    ca_cert = tmp_path / "client-ca.pem"
    client_key = tmp_path / "registered-client.key"
    client_csr = tmp_path / "registered-client.csr"
    client_cert = tmp_path / "registered-client.pem"
    _run_openssl(
        "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
        "-keyout", str(ca_key), "-out", str(ca_cert),
        "-subj", "/CN=PARMAR CONNECT Test Client CA",
        "-days", "2", "-sha256",
    )
    _run_openssl(
        "openssl", "req", "-newkey", "rsa:2048", "-nodes",
        "-keyout", str(client_key), "-out", str(client_csr),
        "-subj", "/CN=PARMAR CONNECT Registered Test Client",
    )
    _run_openssl(
        "openssl", "x509", "-req", "-in", str(client_csr),
        "-CA", str(ca_cert), "-CAkey", str(ca_key),
        "-CAcreateserial", "-out", str(client_cert),
        "-days", "2", "-sha256",
    )
    return ca_cert, client_cert, client_key


@pytestmark_tls
def test_real_mtls_redemption_link_fragment_owner_approval_and_replay(
    tmp_path, server_certificate, trusted_client_certificate,
):
    from PARMAR.connect.client_auth import (
        MTLSClientRegistry,
        MutualTLSClientIdentityResolver,
        VerifiedClientIdentity,
    )
    from PARMAR.connect.invitation_links import (
        build_invitation_url,
        extract_invitation_token_from_fragment,
    )

    server_cert, server_key = server_certificate
    client_ca, client_cert, client_key = trusted_client_certificate
    server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_context.minimum_version = ssl.TLSVersion.TLSv1_2
    server_context.load_cert_chain(str(server_cert), str(server_key))
    server_context.verify_mode = ssl.CERT_REQUIRED
    server_context.load_verify_locations(cafile=str(client_ca))

    certificate_der = ssl.PEM_cert_to_DER_cert(client_cert.read_text())
    fingerprint = hashlib.sha256(certificate_der).hexdigest()
    identity = VerifiedClientIdentity(
        client_id="verified-client-ca-test",
        client_name="Verified mTLS Test Client",
    )
    identity_resolver = MutualTLSClientIdentityResolver(
        MTLSClientRegistry(((fingerprint, identity),))
    )

    clients = OAuthClientRegistry((
        OAuthClientRegistration(
            client_id=identity.client_id,
            redirect_uris=("https://client.example/callback",),
            allowed_scopes=frozenset({"connect.tools.read"}),
        ),
    ))
    issuer = "https://parmar.example"
    registry = SQLiteInvitationRegistry(tmp_path / "mtls-lifecycle.sqlite3")
    invitation = registry.create(
        owner_id="mtls-owner", scopes={"connect.tools.read"}
    )
    share_url = build_invitation_url(issuer, invitation)
    invitation_token = extract_invitation_token_from_fragment(
        urlsplit(share_url).fragment
    )
    assert invitation_token == invitation.token
    assert "parmar-connect-token=" not in urlsplit(share_url).path
    assert "parmar-connect-token=" not in urlsplit(share_url).query

    discovery = OAuthDiscovery(
        issuer=issuer, resource=issuer + "/mcp", clients=clients
    )
    token_endpoint = OAuthTokenEndpoint(
        registry=registry, clients=clients,
        issuer=issuer, resource=issuer + "/mcp",
    )
    adapter = ConnectExternalHTTPAdapter(
        discovery=discovery,
        token_handler=OAuthTokenHTTPHandler(endpoint=token_endpoint),
        mcp_transport=StreamableHTTPTransport(),
        redemption_registry=registry,
        client_identity_resolver=identity_resolver,
    )
    host = make_host(
        tmp_path, tls_context=server_context, adapter=adapter,
    )
    payload = json.dumps({
        "invitation_id": invitation.invitation_id,
        "invitation_token": invitation_token,
        "requested_scopes": ["connect.tools.read"],
    }).encode()
    request = (
        b"POST /api/connect/redemptions HTTP/1.1\r\n"
        b"Host: parmar.example\r\n"
        b"Content-Type: application/json\r\n"
        + f"Content-Length: {len(payload)}\r\n".encode()
        + b"Connection: close\r\n\r\n"
        + payload
    )

    server_side, client_side = socket.socketpair()
    redeemed = _serve_tls_request(
        host, server_side, client_side, request, server_cert,
        client_certificate=client_cert, client_key=client_key,
    )
    assert redeemed.startswith(b"HTTP/1.1 202 Accepted\r\n")
    pending = registry.pending_for_owner(owner_id="mtls-owner")
    assert len(pending) == 1
    assert pending[0].client_id == identity.client_id
    assert pending[0].client_name == identity.client_name

    approved = registry.decide(
        owner_id="mtls-owner",
        request_id=pending[0].request_id,
        decision="accept",
        approved_scopes={"connect.tools.read"},
    )
    assert approved.status == "approved"
    assert approved.approved_scopes == frozenset({"connect.tools.read"})

    replay_server, replay_client = socket.socketpair()
    replay = _serve_tls_request(
        host, replay_server, replay_client, request, server_cert,
        client_certificate=client_cert, client_key=client_key,
    )
    assert replay.startswith(b"HTTP/1.1 409 Conflict\r\n")
    assert len(registry.pending_for_owner(owner_id="mtls-owner")) == 0
    assert len(registry.approved_for_owner(owner_id="mtls-owner")) == 1



@pytestmark_tls
@pytest.mark.parametrize("client_certificate_mode", ["absent", "untrusted"])
def test_mtls_host_rejects_absent_or_untrusted_client_certificates(
    tmp_path, server_certificate, trusted_client_certificate,
    client_certificate_mode,
):
    from PARMAR.connect.client_auth import (
        MTLSClientRegistry,
        MutualTLSClientIdentityResolver,
        VerifiedClientIdentity,
    )

    server_cert, server_key = server_certificate
    client_ca, _trusted_cert, _trusted_key = trusted_client_certificate
    server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_context.minimum_version = ssl.TLSVersion.TLSv1_2
    server_context.load_cert_chain(str(server_cert), str(server_key))
    server_context.verify_mode = ssl.CERT_REQUIRED
    server_context.load_verify_locations(cafile=str(client_ca))

    identity = VerifiedClientIdentity("mtls-deny-test", "mTLS Deny Test")
    resolver = MutualTLSClientIdentityResolver(
        MTLSClientRegistry((("0" * 64, identity),))
    )
    clients = OAuthClientRegistry((
        OAuthClientRegistration(
            client_id=identity.client_id,
            redirect_uris=("https://client.example/callback",),
            allowed_scopes=frozenset({"connect.tools.read"}),
        ),
    ))
    registry = SQLiteInvitationRegistry(tmp_path / f"mtls-{client_certificate_mode}.sqlite3")
    invitation = registry.create(
        owner_id="mtls-deny-owner", scopes={"connect.tools.read"}
    )
    token_endpoint = OAuthTokenEndpoint(
        registry=registry, clients=clients,
        issuer="https://parmar.example",
        resource="https://parmar.example/mcp",
    )
    adapter = ConnectExternalHTTPAdapter(
        discovery=OAuthDiscovery(
            issuer="https://parmar.example",
            resource="https://parmar.example/mcp",
            clients=clients,
        ),
        token_handler=OAuthTokenHTTPHandler(endpoint=token_endpoint),
        mcp_transport=StreamableHTTPTransport(),
        redemption_registry=registry,
        client_identity_resolver=resolver,
    )
    host = make_host(tmp_path, tls_context=server_context, adapter=adapter)
    payload = json.dumps({
        "invitation_id": invitation.invitation_id,
        "invitation_token": invitation.token,
        "requested_scopes": ["connect.tools.read"],
    }).encode()
    request = (
        b"POST /api/connect/redemptions HTTP/1.1\r\n"
        b"Host: parmar.example\r\n"
        b"Content-Type: application/json\r\n"
        + f"Content-Length: {len(payload)}\r\n".encode()
        + b"Connection: close\r\n\r\n"
        + payload
    )
    client_cert = server_cert if client_certificate_mode == "untrusted" else None
    client_key = server_key if client_certificate_mode == "untrusted" else None
    server_side, client_side = socket.socketpair()
    response = _attempt_tls_request(
        host, server_side, client_side, request, server_cert,
        client_certificate=client_cert, client_key=client_key,
    )
    assert response == b""
    assert registry.pending_for_owner(owner_id="mtls-deny-owner") == ()
    assert host._active_connections == 0
    assert host.shutdown(wait=True, timeout=0) is True



@pytestmark_tls
def test_https_host_composes_oauth_pkce_bearer_mcp_and_owner_revocation(
    tmp_path, server_certificate,
):
    from urllib.parse import parse_qs, urlencode, urlsplit

    from PARMAR.connect.oauth import OAuthClientRegistration, OAuthClientRegistry
    from PARMAR.connect.oauth_http import OAuthAuthorizationHTTPHandler
    from PARMAR.connect.tokens import SQLiteAccessTokenResolver

    cert, key = server_certificate
    server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_context.minimum_version = ssl.TLSVersion.TLSv1_2
    server_context.load_cert_chain(str(cert), str(key))

    issuer = "https://parmar.example"
    resource = issuer + "/mcp"
    client_id = "https-host-oauth-client"
    redirect_uri = "https://client.example/callback"
    verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode()).digest()
    ).rstrip(b"=").decode()
    params = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "scope": "connect.tools.read",
        "state": "host-integration-state-with-sufficient-entropy",
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    clients = OAuthClientRegistry((
        OAuthClientRegistration(
            client_id=client_id,
            redirect_uris=(redirect_uri,),
            allowed_scopes=frozenset({"connect.tools.read"}),
        ),
    ))
    registry = SQLiteInvitationRegistry(tmp_path / "https-oauth-mcp.sqlite3")
    invitation = registry.create(
        owner_id="https-owner", scopes={"connect.tools.read"}
    )
    pending = registry.submit_request(
        invitation_id=invitation.invitation_id,
        invitation_token=invitation.token,
        client_id=client_id,
        client_name="HTTPS OAuth MCP Test",
        requested_scopes={"connect.tools.read"},
    )
    approved = registry.decide(
        owner_id="https-owner",
        request_id=pending.request_id,
        decision="accept",
        approved_scopes={"connect.tools.read"},
    )

    token_service = OAuthTokenEndpoint(
        registry=registry, clients=clients, issuer=issuer, resource=resource
    )
    authorization_handler = OAuthAuthorizationHTTPHandler(
        registry=registry, clients=clients,
        authorization_endpoint=issuer + "/oauth/authorize",
        resource=resource,
    )
    access_resolver = SQLiteAccessTokenResolver(
        registry=registry, clients=clients, issuer=issuer, resource=resource
    )
    transport = StreamableHTTPTransport(authorization_resolver=access_resolver)
    owner_context = object()
    adapter = ConnectExternalHTTPAdapter(
        discovery=OAuthDiscovery(issuer=issuer, resource=resource, clients=clients),
        token_handler=OAuthTokenHTTPHandler(endpoint=token_service),
        mcp_transport=transport,
        authorization_handler=authorization_handler,
        authorization_context_resolver=lambda context: (
            ("https-owner", approved.request_id)
            if context is owner_context else (None, None)
        ),
    )
    host = make_host(
        tmp_path, tls_context=server_context, adapter=adapter,
        owner_context_resolver=lambda _context: owner_context,
    )

    def request(method, path, body=b"", headers=None):
        headers = dict(headers or {})
        headers.setdefault("Host", "parmar.example")
        headers.setdefault("Connection", "close")
        headers.setdefault("Content-Length", str(len(body)))
        header_bytes = b"".join(
            f"{name}: {value}\r\n".encode("ascii")
            for name, value in headers.items()
        )
        raw = (
            f"{method} {path} HTTP/1.1\r\n".encode("ascii")
            + header_bytes + b"\r\n" + body
        )
        server_side, client_side = socket.socketpair()
        return _serve_tls_request(
            host, server_side, client_side, raw, cert,
        )

    def split_response(raw):
        head, body = raw.split(b"\r\n\r\n", 1)
        lines = head.decode("latin-1").split("\r\n")
        status = int(lines[0].split(" ", 2)[1])
        headers = {}
        for line in lines[1:]:
            name, value = line.split(":", 1)
            headers[name.lower()] = value.strip()
        return status, headers, body

    auth_response = request(
        "GET", "/oauth/authorize?" + urlencode(params)
    )
    auth_status, auth_headers, _ = split_response(auth_response)
    assert auth_status == 302
    authorization_query = parse_qs(urlsplit(auth_headers["location"]).query)
    assert authorization_query["state"] == [params["state"]]
    code = authorization_query["code"][0]

    token_form = urlencode({
        "grant_type": "authorization_code",
        "client_id": client_id,
        "code": code,
        "redirect_uri": redirect_uri,
        "code_verifier": verifier,
        "resource": resource,
    }).encode()
    token_raw = request(
        "POST", "/oauth/token", token_form,
        {"Content-Type": "application/x-www-form-urlencoded"},
    )
    token_status, _token_headers, token_body = split_response(token_raw)
    assert token_status == 200
    initial_tokens = json.loads(token_body)
    access_token = initial_tokens["access_token"]
    refresh_token = initial_tokens["refresh_token"]

    # The public token endpoint must reject client/resource substitution and
    # an authorization-code replay at the actual HTTPS host boundary.
    wrong_client_form = urlencode({
        "grant_type": "authorization_code",
        "client_id": "unregistered-client",
        "code": code,
        "redirect_uri": redirect_uri,
        "code_verifier": verifier,
        "resource": resource,
    }).encode()
    wrong_client_raw = request(
        "POST", "/oauth/token", wrong_client_form,
        {"Content-Type": "application/x-www-form-urlencoded"},
    )
    wrong_client_status, _headers, wrong_client_body = split_response(wrong_client_raw)
    assert wrong_client_status == 400
    assert json.loads(wrong_client_body)["error"] == "invalid_client"

    wrong_resource_form = urlencode({
        "grant_type": "authorization_code",
        "client_id": client_id,
        "code": code,
        "redirect_uri": redirect_uri,
        "code_verifier": verifier,
        "resource": "https://attacker.example/mcp",
    }).encode()
    wrong_resource_raw = request(
        "POST", "/oauth/token", wrong_resource_form,
        {"Content-Type": "application/x-www-form-urlencoded"},
    )
    wrong_resource_status, _headers, wrong_resource_body = split_response(wrong_resource_raw)
    assert wrong_resource_status == 400
    assert json.loads(wrong_resource_body)["error"] == "invalid_client"

    replay_raw = request(
        "POST", "/oauth/token", token_form,
        {"Content-Type": "application/x-www-form-urlencoded"},
    )
    replay_status, _headers, replay_body = split_response(replay_raw)
    assert replay_status == 400
    assert json.loads(replay_body)["error"] == "invalid_grant"

    initialize = json.dumps({
        "jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": client_id, "version": "1.0"},
        },
    }).encode()
    initialize_raw = request(
        "POST", "/mcp", initialize,
        {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": "2025-03-26",
        },
    )
    initialize_status, _initialize_headers, _initialize_body = split_response(initialize_raw)
    assert initialize_status == 200

    call = json.dumps({
        "jsonrpc": "2.0", "id": 2, "method": "tools/call",
        "params": {"name": "parmar.get_status", "arguments": {}},
    }).encode()
    bearer_headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": "2025-03-26",
        "Authorization": "Bearer " + access_token,
    }
    call_raw = request("POST", "/mcp", call, bearer_headers)
    call_status, _call_headers, call_body = split_response(call_raw)
    assert call_status == 200
    assert b"error" not in call_body.lower()

    # Exercise refresh-token rotation through the same real HTTPS host router.
    refresh_form = urlencode({
        "grant_type": "refresh_token",
        "client_id": client_id,
        "refresh_token": refresh_token,
        "resource": resource,
    }).encode()
    refresh_raw = request(
        "POST", "/oauth/token", refresh_form,
        {"Content-Type": "application/x-www-form-urlencoded"},
    )
    refresh_status, _refresh_headers, refresh_body = split_response(refresh_raw)
    assert refresh_status == 200
    rotated_tokens = json.loads(refresh_body)
    assert rotated_tokens["refresh_token"] != refresh_token
    assert rotated_tokens["access_token"] != access_token

    rotated_bearer_headers = {
        **bearer_headers,
        "Authorization": "Bearer " + rotated_tokens["access_token"],
    }
    rotated_call_raw = request("POST", "/mcp", call, rotated_bearer_headers)
    rotated_call_status, _headers, rotated_call_body = split_response(rotated_call_raw)
    assert rotated_call_status == 200
    assert b"error" not in rotated_call_body.lower()

    # Use a separate approved family to prove refresh-token replay is rejected
    # at the HTTPS boundary and invalidates the successor access credential.
    replay_invitation = registry.create(
        owner_id="https-owner", scopes={"connect.tools.read"}
    )
    replay_pending = registry.submit_request(
        invitation_id=replay_invitation.invitation_id,
        invitation_token=replay_invitation.token,
        client_id=client_id,
        client_name="HTTPS OAuth Replay Test",
        requested_scopes={"connect.tools.read"},
    )
    replay_approved = registry.decide(
        owner_id="https-owner",
        request_id=replay_pending.request_id,
        decision="accept",
        approved_scopes={"connect.tools.read"},
    )
    replay_params = {
        **params,
        "state": "host-refresh-replay-state-with-sufficient-entropy",
    }
    replay_auth_raw = request(
        "GET", "/oauth/authorize?" + urlencode(replay_params)
    )
    replay_auth_status, replay_auth_headers, _body = split_response(replay_auth_raw)
    assert replay_auth_status == 302
    replay_auth_query = parse_qs(urlsplit(replay_auth_headers["location"]).query)
    assert replay_auth_query["state"] == [replay_params["state"]]
    replay_code = replay_auth_query["code"][0]
    replay_code_form = urlencode({
        "grant_type": "authorization_code",
        "client_id": client_id,
        "code": replay_code,
        "redirect_uri": redirect_uri,
        "code_verifier": verifier,
        "resource": resource,
    }).encode()
    replay_code_raw = request(
        "POST", "/oauth/token", replay_code_form,
        {"Content-Type": "application/x-www-form-urlencoded"},
    )
    replay_code_status, _headers, replay_code_body = split_response(replay_code_raw)
    assert replay_code_status == 200
    replay_initial_tokens = json.loads(replay_code_body)

    replay_refresh_form = urlencode({
        "grant_type": "refresh_token",
        "client_id": client_id,
        "refresh_token": replay_initial_tokens["refresh_token"],
        "resource": resource,
    }).encode()
    replay_refresh_raw = request(
        "POST", "/oauth/token", replay_refresh_form,
        {"Content-Type": "application/x-www-form-urlencoded"},
    )
    replay_refresh_status, _headers, replay_refresh_body = split_response(replay_refresh_raw)
    assert replay_refresh_status == 200
    replay_rotated_tokens = json.loads(replay_refresh_body)

    reused_refresh_raw = request(
        "POST", "/oauth/token", replay_refresh_form,
        {"Content-Type": "application/x-www-form-urlencoded"},
    )
    reused_refresh_status, _headers, reused_refresh_body = split_response(reused_refresh_raw)
    assert reused_refresh_status == 400
    assert json.loads(reused_refresh_body)["error"] == "invalid_grant"
    replayed_family_call = request(
        "POST", "/mcp", call,
        {
            **bearer_headers,
            "Authorization": "Bearer " + replay_rotated_tokens["access_token"],
        },
    )
    replayed_family_status, _headers, _body = split_response(replayed_family_call)
    assert replayed_family_status == 401

    missing_bearer_raw = request(
        "POST", "/mcp", call,
        {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": "2025-03-26",
        },
    )
    missing_bearer_status, _headers, _body = split_response(missing_bearer_raw)
    assert missing_bearer_status == 401

    with registry._connect() as db:
        family_id = db.execute(
            "SELECT family_id FROM connect_oauth_families"
        ).fetchone()["family_id"]
        # Deterministically move the persisted credential past its expiry so
        # the HTTPS-host request exercises the real resolver's expiry check.
        db.execute(
            "UPDATE connect_oauth_access_tokens SET expires_at=? WHERE family_id=?",
            ("2000-01-01T00:00:00+00:00", family_id),
        )
        db.commit()
    expired_raw = request("POST", "/mcp", call, rotated_bearer_headers)
    expired_status, _expired_headers, _expired_body = split_response(expired_raw)
    assert expired_status == 401

    assert registry.revoke_oauth_token_family(
        owner_id="https-owner", family_id=family_id
    )
    revoked_raw = request("POST", "/mcp", call, rotated_bearer_headers)
    revoked_status, _revoked_headers, _revoked_body = split_response(revoked_raw)
    assert revoked_status == 401
