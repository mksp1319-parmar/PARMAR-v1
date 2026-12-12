"""Isolated external CONNECT HTTP route adapter.

This adapter keeps external OAuth token, discovery, and MCP requests separate
from browser-session/CSRF routes. It is an embedding boundary only: the host
must mount it on an HTTPS listener with its own TLS, request-size, and logging
controls. Invitation redemption and browser-mediated authorization are
intentionally not dispatched here.
"""
from __future__ import annotations

import json
from collections.abc import Mapping
from urllib.parse import urlsplit

from .discovery import OAuthDiscovery
from .http import HTTPResponse, StreamableHTTPTransport
from .oauth_http import OAuthTokenHTTPHandler


class ConnectExternalHTTPAdapter:
    """Dispatch only the external protocol endpoints, without browser cookies."""

    def __init__(
        self,
        *,
        discovery: OAuthDiscovery,
        token_handler: OAuthTokenHTTPHandler,
        mcp_transport: StreamableHTTPTransport,
    ) -> None:
        if type(discovery) is not OAuthDiscovery:
            raise TypeError("A trusted static OAuthDiscovery is required.")
        if type(token_handler) is not OAuthTokenHTTPHandler:
            raise TypeError("A configured OAuthTokenHTTPHandler is required.")
        if type(mcp_transport) is not StreamableHTTPTransport:
            raise TypeError("A configured StreamableHTTPTransport is required.")
        self._discovery = discovery
        self._token_handler = token_handler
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

        token_path = self._discovery.token_endpoint[len(self._discovery.issuer):]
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
