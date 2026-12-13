"""Isolated external CONNECT HTTP route adapter.

External redemption is accepted only when a dedicated registry and trusted
transport-identity resolver are injected. The adapter never accepts client
identity from cookies, forwarded headers, or JSON request fields.
"""
from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping
from urllib.parse import urlsplit

from .client_auth import VerifiedClientIdentity
from .invitations import InvitationAlreadyUsed, InvitationError, InvitationExpired, InvitationNotFound
from .sqlite_invitations import SQLiteInvitationRegistry

from .discovery import OAuthDiscovery
from .http import HTTPResponse, StreamableHTTPTransport
from .oauth_http import OAuthAuthorizationHTTPHandler, OAuthTokenHTTPHandler

MAX_EXTERNAL_REQUEST_BYTES = 65_536
_INVITATION_ID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$",
    re.IGNORECASE,
)
_INVITATION_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{32,256}$")


def _unique_json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON member")
        result[key] = value
    return result


def _reject_json_constant(_value):
    raise ValueError("non-finite JSON number")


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
        redemption_registry: SQLiteInvitationRegistry | None = None,
        client_identity_resolver: Callable[[object], VerifiedClientIdentity] | None = None,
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
        if (redemption_registry is None) != (client_identity_resolver is None):
            raise ValueError("Redemption registry and trusted client identity resolver must be configured together.")
        if redemption_registry is not None and type(redemption_registry) is not SQLiteInvitationRegistry:
            raise TypeError("A configured SQLiteInvitationRegistry is required for redemption.")
        if client_identity_resolver is not None and not callable(client_identity_resolver):
            raise TypeError("A trusted client identity resolver is required.")
        self._redemption_registry = redemption_registry
        self._client_identity_resolver = client_identity_resolver
        self._mcp_transport = mcp_transport
        self._mcp_path = urlsplit(discovery.resource).path or "/"
        self._redemption_path = urlsplit(discovery.issuer).path.rstrip("/") + "/api/connect/redemptions"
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
        connection_context: object | None = None,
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
        if not isinstance(body, bytes):
            return self._json_response(400, {"error": "invalid_request"})
        if len(body) > MAX_EXTERNAL_REQUEST_BYTES:
            return self._json_response(413, {"error": "request_too_large"})
        normalized_headers: dict[str, str] = {}
        for key, value in headers.items():
            lowered = key.strip().lower()
            if lowered in normalized_headers:
                return self._json_response(400, {"error": "invalid_request"})
            normalized_headers[lowered] = value.strip()
        if normalized_headers.get("transfer-encoding"):
            return self._json_response(400, {"error": "invalid_request"})
        raw_length = normalized_headers.get("content-length")
        if raw_length is not None:
            if not raw_length.isascii() or not raw_length.isdecimal():
                return self._json_response(400, {"error": "invalid_request"})
            if len(raw_length) > len(str(MAX_EXTERNAL_REQUEST_BYTES)):
                return self._json_response(413, {"error": "request_too_large"})
            if int(raw_length) > MAX_EXTERNAL_REQUEST_BYTES:
                return self._json_response(413, {"error": "request_too_large"})
            if int(raw_length) != len(body):
                return self._json_response(400, {"error": "invalid_request"})

        if method == "GET" and path in self._documents:
            return self._json_response(200, self._documents[path])

        if path == self._redemption_path:
            if method != "POST":
                return self._json_response(405, {"error": "method_not_allowed"})
            if self._redemption_registry is None or self._client_identity_resolver is None:
                return self._json_response(503, {"error": "redemption_not_configured"})
            content_type = normalized_headers.get("content-type", "").split(";", 1)[0].strip().lower()
            if content_type != "application/json":
                return self._json_response(415, {"error": "unsupported_media_type"})
            try:
                payload = json.loads(
                    body.decode("utf-8"),
                    object_pairs_hook=_unique_json_object,
                    parse_constant=_reject_json_constant,
                )
            except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
                return self._json_response(400, {"error": "invalid_request"})
            if not isinstance(payload, dict) or set(payload) != {
                "invitation_id", "invitation_token", "requested_scopes"
            }:
                return self._json_response(400, {"error": "invalid_request"})
            invitation_id = payload.get("invitation_id")
            invitation_token = payload.get("invitation_token")
            scopes = payload.get("requested_scopes")
            if not isinstance(invitation_id, str) or not _INVITATION_ID_RE.fullmatch(invitation_id):
                return self._json_response(400, {"error": "invalid_request"})
            if not isinstance(invitation_token, str) or not _INVITATION_TOKEN_RE.fullmatch(invitation_token):
                return self._json_response(400, {"error": "invalid_request"})
            if (
                not isinstance(scopes, list)
                or not 1 <= len(scopes) <= 16
                or any(not isinstance(scope, str) or not scope or len(scope) > 128 for scope in scopes)
                or len(set(scopes)) != len(scopes)
            ):
                return self._json_response(400, {"error": "invalid_request"})
            try:
                identity = self._client_identity_resolver(connection_context)
                if type(identity) is not VerifiedClientIdentity:
                    raise PermissionError("Untrusted client identity result")
            except Exception:
                return self._json_response(401, {"error": "client_authentication_failed"})
            try:
                record = self._redemption_registry.submit_request(
                    invitation_id=invitation_id,
                    invitation_token=invitation_token,
                    client_id=identity.client_id,
                    client_name=identity.client_name,
                    requested_scopes=scopes,
                )
            except InvitationNotFound:
                return self._json_response(404, {"error": "invitation_unavailable"})
            except InvitationExpired:
                return self._json_response(410, {"error": "invitation_expired"})
            except InvitationAlreadyUsed:
                return self._json_response(409, {"error": "invitation_unavailable"})
            except InvitationError:
                return self._json_response(400, {"error": "invalid_request"})
            except Exception:
                return self._json_response(503, {"error": "redemption_unavailable"})
            return self._json_response(202, {
                "request_id": record.request_id,
                "status": "pending_owner_approval",
                "owner_inbox": "available",
                "notification_delivery": "not_configured",
            })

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
