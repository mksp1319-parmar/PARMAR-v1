"""Stateless MCP Streamable HTTP transport primitives for PARMAR CONNECT.

This module does not start a listener or authenticate credentials itself.
A host must supply a trusted bearer-token resolver backed by server-side
credential validation. The default configuration denies every tool call.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Mapping
from urllib.parse import urlsplit

from .mcp import (
    MCP_PROTOCOL_VERSION,
    AuthorizationContext,
    MCPProtocolError,
    PARMARMCPServer,
)

MAX_MCP_REQUEST_BYTES = 65_536
_BEARER_TOKEN_RE = re.compile(r"^[A-Za-z0-9\-._~+/]+=*$")


@dataclass(frozen=True)
class HTTPResponse:
    """Small immutable HTTP response value for an embedding HTTP server."""

    status: int
    headers: Mapping[str, str]
    body: bytes = b""


AuthorizationResolver = Callable[[str], AuthorizationContext | None]


class StreamableHTTPTransport:
    """Stateless JSON-only MCP HTTP adapter; no listener, sessions, or SSE."""

    def __init__(
        self,
        *,
        server: PARMARMCPServer | None = None,
        authorization_resolver: AuthorizationResolver | None = None,
        max_request_bytes: int = MAX_MCP_REQUEST_BYTES,
        allowed_origins: frozenset[str] = frozenset(),
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        if clock is not None and not callable(clock):
            raise TypeError("clock must be callable.")
        if isinstance(max_request_bytes, bool) or not isinstance(max_request_bytes, int):
            raise TypeError("max_request_bytes must be an integer.")
        if not 1 <= max_request_bytes <= MAX_MCP_REQUEST_BYTES:
            raise ValueError("max_request_bytes must be between 1 and the hard limit.")
        if authorization_resolver is not None and not callable(authorization_resolver):
            raise TypeError("authorization_resolver must be callable.")
        if type(allowed_origins) is not frozenset or any(
            not self._is_valid_origin(origin) for origin in allowed_origins
        ):
            raise TypeError("allowed_origins must be a frozenset of exact HTTP(S) origins.")
        self._server = server or PARMARMCPServer()
        self._authorization_resolver = authorization_resolver
        self._max_request_bytes = max_request_bytes
        self._allowed_origins = allowed_origins
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    def handle_post(
        self,
        body: bytes,
        headers: Mapping[str, str],
    ) -> HTTPResponse:
        """Process one MCP JSON-RPC POST without trusting request-supplied identity."""
        normalized = self._normalize_headers(headers)
        if not isinstance(body, bytes):
            return self._response(400, {"error": "Request body must be bytes."})
        if len(body) > self._max_request_bytes:
            return self._response(413, {"error": "MCP request body is too large."})

        origin = normalized.get("origin")
        if origin is not None and origin not in self._allowed_origins:
            return self._response(403, {"error": "Request Origin is not allowed."})

        transfer_encoding = normalized.get("transfer-encoding")
        if transfer_encoding:
            return self._response(400, {"error": "Transfer-Encoding is not supported by this adapter."})

        content_length = normalized.get("content-length")
        if content_length is not None:
            if not content_length.isascii() or not content_length.isdecimal():
                return self._response(400, {"error": "Invalid Content-Length."})
            if len(content_length) > len(str(self._max_request_bytes)):
                return self._response(413, {"error": "MCP request body is too large."})
            if int(content_length) > self._max_request_bytes:
                return self._response(413, {"error": "MCP request body is too large."})
            if int(content_length) != len(body):
                return self._response(400, {"error": "Content-Length does not match the received body."})

        if normalized.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
            return self._response(415, {"error": "MCP POST requires application/json."})
        if not self._accepts_required_types(normalized.get("accept", "")):
            return self._response(
                406,
                {"error": "Accept must allow application/json and text/event-stream."},
            )

        try:
            message = json.loads(
                body.decode("utf-8"),
                parse_constant=lambda value: (_ for _ in ()).throw(
                    ValueError(f"Invalid JSON constant: {value}")
                ),
            )
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError, RecursionError):
            return self._json_rpc_error(400, None, -32700, "Parse error.")
        if not isinstance(message, dict) or any(not isinstance(key, str) for key in message):
            return self._json_rpc_error(400, None, -32600, "Invalid Request.")
        if set(message) - {"jsonrpc", "method", "id", "params"}:
            return self._json_rpc_error(400, message.get("id"), -32600, "Invalid Request.")
        if isinstance(message.get("id"), bool) or (
            "id" in message and not isinstance(message.get("id"), (str, int))
        ):
            return self._json_rpc_error(400, None, -32600, "Invalid Request.")

        method = message.get("method")
        if not isinstance(method, str) or not method:
            return self._json_rpc_error(400, message.get("id"), -32600, "Invalid Request.")

        request_protocol = normalized.get("mcp-protocol-version")
        if method != "initialize" and request_protocol != MCP_PROTOCOL_VERSION:
            return self._response(
                400,
                {"error": "A supported MCP-Protocol-Version header is required."},
            )

        # One trusted timestamp governs every expiry decision in this request.
        request_time = self._clock()
        authorization = None
        if method == "tools/call":
            token = self._bearer_token(normalized.get("authorization"))
            if token is None or self._authorization_resolver is None:
                return self._unauthorized()
            try:
                authorization = self._authorization_resolver(token)
            except Exception:
                # Authentication infrastructure failures must never become access.
                return self._response(503, {"error": "CONNECT authorization is unavailable."})
            if (
                not isinstance(authorization, AuthorizationContext)
                or not authorization.authenticated
                or authorization.expires_at <= request_time
            ):
                return self._unauthorized()

        try:
            result = self._server.handle(
                message, authorization=authorization, now=request_time
            )
        except MCPProtocolError:
            return self._json_rpc_error(400, message.get("id"), -32600, "Invalid Request.")
        except Exception:
            return self._response(500, {"error": "MCP request could not be processed."})

        if result is None:
            return self._response(202, None, protocol_header=request_protocol)

        return self._response(200, result, protocol_header=request_protocol)

    def handle_get(self, headers: Mapping[str, str] | None = None) -> HTTPResponse:
        """SSE server streams are not implemented; GET is deliberately unavailable."""
        return self._response(
            405,
            {"error": "Server-initiated SSE streams are not configured."},
            extra_headers={"Allow": "POST"},
        )

    def handle_delete(self, headers: Mapping[str, str] | None = None) -> HTTPResponse:
        """Session termination is not applicable because this transport is stateless."""
        return self._response(
            405,
            {"error": "MCP sessions are not configured."},
            extra_headers={"Allow": "POST"},
        )

    @staticmethod
    def _is_valid_origin(origin: object) -> bool:
        if not isinstance(origin, str):
            return False
        try:
            parsed = urlsplit(origin)
            _ = parsed.port
        except ValueError:
            return False
        return (
            parsed.scheme in {"http", "https"}
            and bool(parsed.hostname)
            and parsed.username is None
            and parsed.password is None
            and parsed.path == ""
            and not parsed.query
            and not parsed.fragment
        )

    @staticmethod
    def _normalize_headers(headers: Mapping[str, str]) -> dict[str, str]:
        if not isinstance(headers, Mapping):
            return {}
        normalized: dict[str, str] = {}
        for key, value in headers.items():
            if not isinstance(key, str) or not isinstance(value, str):
                continue
            lowered = key.strip().lower()
            if lowered in normalized:
                normalized[lowered] = ""
            else:
                normalized[lowered] = value.strip()
        return normalized

    @staticmethod
    def _accepts_required_types(value: str) -> bool:
        accepted: set[str] = set()
        for item in value.split(","):
            parts = [part.strip() for part in item.split(";")]
            media_type = parts[0].lower()
            quality = 1.0
            for parameter in parts[1:]:
                if parameter.lower().startswith("q="):
                    try:
                        quality = float(parameter[2:])
                    except ValueError:
                        quality = 0.0
                    break
            if 0.0 < quality <= 1.0:
                accepted.add(media_type)
        return {"application/json", "text/event-stream"}.issubset(accepted)

    @staticmethod
    def _bearer_token(value: str | None) -> str | None:
        if not isinstance(value, str) or not value.startswith("Bearer "):
            return None
        token = value[7:].strip()
        if not token or not _BEARER_TOKEN_RE.fullmatch(token):
            return None
        return token

    def _unauthorized(self) -> HTTPResponse:
        return self._response(
            401,
            {"error": "A valid CONNECT bearer credential is required."},
            extra_headers={"WWW-Authenticate": 'Bearer realm="parmar-connect"'},
        )

    @staticmethod
    def _json_rpc_error(
        status: int,
        request_id: str | int | None,
        code: int,
        message: str,
    ) -> HTTPResponse:
        payload = {
            "jsonrpc": "2.0",
            "id": request_id,
            "error": {"code": code, "message": message},
        }
        return StreamableHTTPTransport._response(status, payload)

    @staticmethod
    def _response(
        status: int,
        payload: object,
        *,
        protocol_header: str | None = None,
        extra_headers: Mapping[str, str] | None = None,
    ) -> HTTPResponse:
        headers = {
            "Cache-Control": "no-store",
            "Pragma": "no-cache",
            "X-Content-Type-Options": "nosniff",
            "Vary": "Accept",
        }
        body = b""
        if payload is not None:
            body = json.dumps(
                payload,
                ensure_ascii=False,
                allow_nan=False,
                separators=(",", ":"),
            ).encode("utf-8")
            headers["Content-Type"] = "application/json; charset=utf-8"
        if protocol_header == MCP_PROTOCOL_VERSION:
            headers["MCP-Protocol-Version"] = MCP_PROTOCOL_VERSION
        if extra_headers:
            headers.update(extra_headers)
        return HTTPResponse(status=status, headers=headers, body=body)
