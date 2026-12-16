"""Single-request, bounded HTTPS host lifecycle for PARMAR CONNECT.

The host is deliberately opt-in and is never started by PARMAR application
startup. The embedding process owns listener creation and network exposure.
"""
from __future__ import annotations

import math
import re
import socket
import ssl
import threading
import time
from dataclasses import dataclass
from collections.abc import Callable

from .external_http import ConnectExternalHTTPAdapter
from .host_boundary import (
    BoundedHTTPRequest,
    ConnectHostProtocolError,
    read_bounded_http_request,
    require_tls_connection,
    safe_connect_log_fields,
)

@dataclass(frozen=True)
class HostAuthorizationContext:
    """Bounded request plus the verified TLS connection for owner-session resolution."""

    request: BoundedHTTPRequest
    tls_socket: ssl.SSLSocket


HostContextResolver = Callable[[HostAuthorizationContext], object]
_HEADER_NAME = re.compile(r"^[!#$%&'*+.^_`|~0-9A-Za-z-]+$")
_RESERVED_RESPONSE_HEADERS = {"connection", "content-length", "transfer-encoding"}


class ConnectHTTPSHost:
    """Serve one bounded CONNECT request per accepted TLS socket.

    The caller must pass an accepted raw TCP socket from a dedicated listener.
    This class performs the TLS handshake, enforces timeouts/concurrency, reads
    exactly one request, dispatches to the external adapter, writes a close
    response, and closes the connection. It never creates or binds a listener.
    """

    def __init__(
        self,
        *,
        tls_context: ssl.SSLContext,
        adapter: ConnectExternalHTTPAdapter,
        authorization_path: str,
        owner_context_resolver: HostContextResolver,
        socket_timeout_seconds: float = 5.0,
        max_connections: int = 16,
        logger: Callable[[dict[str, object]], None] | None = None,
    ) -> None:
        if not isinstance(tls_context, ssl.SSLContext) or tls_context.protocol != ssl.PROTOCOL_TLS_SERVER:
            raise TypeError("A server-side SSLContext is required.")
        if type(adapter) is not ConnectExternalHTTPAdapter:
            raise TypeError("A configured ConnectExternalHTTPAdapter is required.")
        if not isinstance(authorization_path, str) or not authorization_path.startswith("/") or "?" in authorization_path:
            raise ValueError("authorization_path must be an absolute URL path.")
        if not callable(owner_context_resolver):
            raise TypeError("A trusted owner-session context resolver is required.")
        if isinstance(socket_timeout_seconds, bool) or not isinstance(socket_timeout_seconds, (int, float)) or not 0.1 <= socket_timeout_seconds <= 30:
            raise ValueError("socket_timeout_seconds must be between 0.1 and 30.")
        if isinstance(max_connections, bool) or not isinstance(max_connections, int) or not 1 <= max_connections <= 128:
            raise ValueError("max_connections must be between 1 and 128.")
        if logger is not None and not callable(logger):
            raise TypeError("logger must be callable.")
        self._tls_context = tls_context
        self._adapter = adapter
        self._authorization_path = authorization_path
        self._owner_context_resolver = owner_context_resolver
        self._timeout = float(socket_timeout_seconds)
        self._slots = threading.BoundedSemaphore(max_connections)
        self._lifecycle = threading.Condition()
        self._active_connections = 0
        self._shutdown_requested = False
        self._logger = logger

    def shutdown(self, *, wait: bool = True, timeout: float | None = None) -> bool:
        """Stop accepting work and optionally wait for active connections to drain.

        This does not own or close the embedding process's listener. A timed-out
        wait leaves active requests running; call shutdown again to wait later.
        """
        if not isinstance(wait, bool):
            raise TypeError("wait must be a boolean.")
        if timeout is not None and (
            isinstance(timeout, bool)
            or not isinstance(timeout, (int, float))
            or not math.isfinite(float(timeout))
            or timeout < 0
        ):
            raise ValueError("timeout must be a non-negative number or None.")
        deadline = None if timeout is None else time.monotonic() + float(timeout)
        with self._lifecycle:
            self._shutdown_requested = True
            if not wait:
                return self._active_connections == 0
            while self._active_connections:
                remaining = None if deadline is None else deadline - time.monotonic()
                if remaining is not None and remaining <= 0:
                    return False
                self._lifecycle.wait(remaining)
            return True

    def handle_connection(self, raw_socket: socket.socket) -> None:
        """Handle and close a single accepted raw TCP socket; errors fail closed."""
        if not isinstance(raw_socket, socket.socket) or isinstance(raw_socket, ssl.SSLSocket):
            raise TypeError("An accepted, unwrapped TCP socket is required.")
        with self._lifecycle:
            if self._shutdown_requested or not self._slots.acquire(blocking=False):
                raw_socket.close()
                return
            self._active_connections += 1
        tls_socket: ssl.SSLSocket | None = None
        request: BoundedHTTPRequest | None = None
        status = 400
        try:
            raw_socket.settimeout(self._timeout)
            tls_socket = self._tls_context.wrap_socket(
                raw_socket, server_side=True, do_handshake_on_connect=True
            )
            tls_socket.settimeout(self._timeout)
            require_tls_connection(tls_socket)
            stream = tls_socket.makefile("rb")
            try:
                request = read_bounded_http_request(stream)
            finally:
                stream.close()

            host_context = None
            if request.method == "GET" and request.path == self._authorization_path:
                # Only this browser authorization route receives the bounded request.
                # The trusted resolver may validate the PARMAR session cookie; caller-
                # supplied identity headers remain untrusted and must never be used.
                host_context = self._owner_context_resolver(
                    HostAuthorizationContext(request=request, tls_socket=tls_socket)
                )

            response = self._adapter.handle(
                request.method,
                request.path,
                request.body,
                request.headers,
                query_string=request.query_string,
                host_context=host_context,
                connection_context=tls_socket,
            )
            if response is None:
                status = 404
                payload = b'{"error":"not_found"}'
                response_headers = {"Content-Type": "application/json; charset=utf-8"}
            else:
                status = response.status
                payload = response.body
                response_headers = dict(response.headers)
            self._write_response(tls_socket, status, response_headers, payload)
        except ConnectHostProtocolError as exc:
            status = exc.status_code
            if tls_socket is not None:
                try:
                    self._write_response(
                        tls_socket, status,
                        {"Content-Type": "application/json; charset=utf-8"},
                        b'{"error":"invalid_request"}',
                    )
                except OSError:
                    pass
        except (TimeoutError, socket.timeout):
            status = 408
            if tls_socket is not None:
                try:
                    self._write_response(
                        tls_socket, 408,
                        {"Content-Type": "application/json; charset=utf-8"},
                        b'{"error":"request_timeout"}',
                    )
                except OSError:
                    pass
        except (ssl.SSLError, PermissionError, OSError, ValueError):
            status = 400
        except Exception:
            status = 500
            if tls_socket is not None:
                try:
                    self._write_response(
                        tls_socket, 500,
                        {"Content-Type": "application/json; charset=utf-8"},
                        b'{"error":"internal_error"}',
                    )
                except OSError:
                    pass
        finally:
            if request is not None and self._logger is not None:
                try:
                    self._logger(safe_connect_log_fields(request, status))
                except Exception:
                    pass
            if tls_socket is not None:
                try:
                    tls_socket.close()
                except OSError:
                    pass
            else:
                try:
                    raw_socket.close()
                except OSError:
                    pass
            self._slots.release()
            with self._lifecycle:
                self._active_connections -= 1
                self._lifecycle.notify_all()

    @staticmethod
    def _write_response(
        connection: ssl.SSLSocket,
        status: int,
        headers: dict[str, str],
        body: bytes,
    ) -> None:
        invalid_response = (
            not isinstance(status, int)
            or isinstance(status, bool)
            or not 200 <= status <= 599
            or not isinstance(body, bytes)
        )
        if invalid_response:
            # Never preserve a caller-supplied redirect or other metadata when
            # the response envelope itself is malformed.
            status = 500
            headers = {}
            body = b'{"error":"internal_error"}'
        reason = {
            200: "OK", 202: "Accepted", 302: "Found", 400: "Bad Request",
            401: "Unauthorized", 403: "Forbidden", 404: "Not Found",
            408: "Request Timeout", 413: "Content Too Large",
            431: "Request Header Fields Too Large",
            405: "Method Not Allowed", 406: "Not Acceptable",
            415: "Unsupported Media Type", 410: "Gone", 409: "Conflict",
            500: "Internal Server Error", 503: "Service Unavailable",
        }.get(status, "Response")
        safe_headers = {
            "Cache-Control": "no-store",
            "Connection": "close",
            "Content-Length": str(len(body)),
            "X-Content-Type-Options": "nosniff",
        }
        seen = {key.lower() for key in safe_headers}
        for key, value in headers.items():
            if not isinstance(key, str) or not isinstance(value, str):
                continue
            lowered = key.lower()
            if (
                not _HEADER_NAME.fullmatch(key)
                or lowered in _RESERVED_RESPONSE_HEADERS
                or lowered in seen
                or any((ord(char) < 32 and char != "\t") or ord(char) == 127 for char in value)
            ):
                continue
            try:
                value.encode("latin-1")
            except UnicodeEncodeError:
                continue
            safe_headers[key] = value
            seen.add(lowered)
        lines = [f"HTTP/1.1 {status} {reason}\r\n"]
        lines.extend(f"{key}: {value}\r\n" for key, value in safe_headers.items())
        lines.append("\r\n")
        connection.sendall("".join(lines).encode("latin-1") + body)
