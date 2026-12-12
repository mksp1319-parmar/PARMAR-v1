"""Isolated external CONNECT HTTP route adapter.

This adapter keeps external OAuth token, discovery, and MCP requests separate
from browser-session/CSRF routes. It is an embedding boundary only: the host
must mount it on an HTTPS listener with its own TLS, request-size, and logging
controls. Invitation redemption is intentionally not dispatched here;
OAuth authorization is available only when a trusted host-context resolver
and owner authorization handler are explicitly injected.
"""
from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from urllib.parse import urlsplit

from .discovery import OAuthDiscovery
from .http import HTTPResponse, StreamableHTTPTransport
from .oauth_http import OAuthAuthorizationHTTPHandler, OAuthTokenHTTPHandler


class ConnectExternalHTTPAdapter:
    """Dispatch only the external protocol endpoints, without browser cookies."""

    def __init__(
        self,
        *,
        discovery: OAuthDiscovery,
        token_handler: OAuthTokenHTTPHandler,
        mcp_transport: StreamableHTTPTransport,
        authorization_handler: OAuthAuthorizationHTTPHandler | None = None,
        authorization_context_resolver: Callable[[object], tuple[str | None, str | None]] | None = None,
    ) -> None:
        if type(discovery) is not OAuthDiscovery:
            raise TypeError("A trusted static OAuthDiscovery is required.")
        if type(token_handler) is not OAuthTokenHTTPHandler:
            raise TypeError("A configured OAuthTokenHTTPHandler is required.")
        if type(mcp_transport) is not StreamableHTTPTransport:
            raise TypeError("A configured StreamableHTTPTransport is required.")
        self._discovery = discovery
        self._token_handler = token_handler
        if (authorization_handler is None) != (authorization_context_resolver is None):
            raise ValueError("Authorization handler and trusted context resolver must be configured together.")
        if authorization_handler is not None and type(authorization_handler) is not OAuthAuthorizationHTTPHandler:
            raise TypeError("A configured OAuthAuthorizationHTTPHandler is required.")
        if authorization_context_resolver is not None and not callable(authorization_context_resolver):
            raise TypeError("A trusted authorization context resolver is required.")
        self._authorization_handler = authorization_handler
        self._authorization_context_resolver = authorization_context_resolver
        self._mcp_transport = mcp_transport
        self._mcp_path = urlsplit(discovery.resource).path or "/"
        self._documents = {
            discovery.authorization_server_metadata_path: discovery.authorization_server_metadata(),
            discovery.protected_resource_metadata_path: discovery.protected_resource_metadata(),
        }

    @staticmethod
    def _json_response(status: int, payload: Mapping[str, object]) -> HTTPResponse:
        body = json.dumps(
            dict(payload), ensure_ascii=True, allow_nan=False, separators=(",", ":")
        ).encode("utf-8")
        return HTTPResponse(
            status=status,
            headers={
                "Cache-Control": "no-store",
                "Pragma": "no-cache",
                "X-Content-Type-Options": "nosniff",
                "Content-Type": "application/json; charset=utf-8",
            },
            body=body,
        )

    def handle(
        self,
        method: str,
        path: str,
        body: bytes,
        headers: Mapping[str, str],
        *,
        query_string: str = "",
        host_context: object | None = None,
    ) -> HTTPResponse | None:
        """Return a protocol response for a known endpoint, else None.

        path must be the already parsed URL path, excluding query and fragment.
        No cookie, browser session, forwarded identity, or request-body identity
        is used to authenticate MCP calls.
        """
        if not isinstance(method, str) or not isinstance(path, str):
            return None
        if not isinstance(headers, Mapping) or any(
            not isinstance(key, str) or not isinstance(value, str)
            for key, value in headers.items()
        ):
            return self._json_response(400, {"error": "invalid_request"})

        if method == "GET" and path in self._documents:
            return self._json_response(200, self._documents[path])

        authorization_path = urlsplit(self._discovery.authorization_endpoint).path
        if path == authorization_path:
            if method != "GET":
                return self._json_response(405, {"error": "method_not_allowed"})
            if self._authorization_handler is None or self._authorization_context_resolver is None:
                return self._json_response(503, {"error": "authorization_not_configured"})
            try:
                owner_id, approved_request_id = self._authorization_context_resolver(host_context)
            except Exception:
                return self._json_response(401, {"error": "login_required"})
            return self._authorization_handler.handle_query_string(
                query_string,
                owner_id=owner_id,
                approved_request_id=approved_request_id,
            )

        token_path = urlsplit(self._discovery.token_endpoint).path
        if path == token_path:
            if method != "POST":
                return self._json_response(405, {"error": "method_not_allowed"})
            result = self._token_handler.handle_post(body, headers)
            return HTTPResponse(status=result.status, headers=result.headers, body=result.body)

        if path == self._mcp_path:
            if method != "POST":
                return self._json_response(405, {"error": "method_not_allowed"})
            return self._mcp_transport.handle_post(body, headers)

        return None
