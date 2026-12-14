"""Strict, unmounted HTTP contracts for PARMAR CONNECT OAuth endpoints.

These handlers are embedding adapters only. They do not start a listener,
create browser sessions, authenticate owners, or activate production routes.
The host must supply owner identity and the selected approved request from
its trusted session/consent UI; neither may come from OAuth query parameters.
"""
from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Mapping
from types import MappingProxyType
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .http import HTTPResponse
from .oauth import OAuthAuthorizationError, OAuthClientRegistry, _valid_resource_identifier, validate_authorization_request
from .sqlite_invitations import AuthorizationCodeError, SQLiteInvitationRegistry
from .tokens import OAuthTokenEndpoint

MAX_OAUTH_TOKEN_BODY_BYTES = 16_384


def _response(status: int, payload: object, *, headers: Mapping[str, str] | None = None) -> HTTPResponse:
    base = {
        "Cache-Control": "no-store",
        "Pragma": "no-cache",
        "X-Content-Type-Options": "nosniff",
        "Content-Type": "application/json; charset=utf-8",
    }
    if headers:
        base.update(headers)
    body = json.dumps(payload, ensure_ascii=True, allow_nan=False, separators=(",", ":")).encode("utf-8")
    return HTTPResponse(status=status, headers=MappingProxyType(base), body=body)


class OAuthAuthorizationHTTPHandler:
    """Issue a code only after a trusted owner session selects an approved request."""

    def __init__(
        self,
        *,
        registry: SQLiteInvitationRegistry,
        clients: OAuthClientRegistry,
        authorization_endpoint: str,
        resource: str,
    ) -> None:
        if type(registry) is not SQLiteInvitationRegistry or type(clients) is not OAuthClientRegistry:
            raise TypeError("Trusted SQLite storage and static OAuth clients are required.")
        parsed = urlsplit(authorization_endpoint) if isinstance(authorization_endpoint, str) else None
        try:
            if parsed is not None:
                _ = parsed.port
        except ValueError:
            parsed = None
        if (
            parsed is None or parsed.scheme != "https" or not parsed.hostname
            or parsed.username is not None or parsed.password is not None
            or parsed.query or parsed.fragment
        ):
            raise ValueError("Authorization endpoint must be a canonical HTTPS URL.")
        self._registry = registry
        self._clients = clients
        if not _valid_resource_identifier(resource):
            raise ValueError("Protected-resource identifier must be a canonical HTTPS URI.")
        self._endpoint = authorization_endpoint
        self._issuer = f"{parsed.scheme}://{parsed.netloc}"
        self._resource = resource

    def handle_query_string(
        self,
        query_string: str,
        *,
        owner_id: str | None,
        approved_request_id: str | None,
    ) -> HTTPResponse:
        """Parse raw query data without accepting duplicate or malformed parameters."""
        if not isinstance(query_string, str) or not query_string or len(query_string) > 8192:
            return _response(400, {"error": "invalid_request"})
        if re.search(r"%(?![0-9A-Fa-f]{2})", query_string):
            return _response(400, {"error": "invalid_request"})
        try:
            pairs = parse_qsl(
                query_string,
                keep_blank_values=True,
                strict_parsing=True,
                encoding="utf-8",
                errors="strict",
                max_num_fields=16,
            )
            if not pairs or len({key for key, _ in pairs}) != len(pairs):
                return _response(400, {"error": "invalid_request"})
            params = dict(pairs)
        except (UnicodeDecodeError, ValueError):
            return _response(400, {"error": "invalid_request"})
        return self.handle_get(
            params,
            owner_id=owner_id,
            approved_request_id=approved_request_id,
        )

    def handle_get(
        self,
        params: object,
        *,
        owner_id: str | None,
        approved_request_id: str | None,
    ) -> HTTPResponse:
        """Create a short-lived code and redirect; owner/request IDs are trusted host context."""
        if not isinstance(owner_id, str) or not owner_id.strip():
            return _response(401, {"error": "login_required"})
        if not isinstance(approved_request_id, str) or not approved_request_id.strip():
            return _response(403, {"error": "owner_consent_required"})
        if not isinstance(params, Mapping) or any(
            not isinstance(key, str) or not isinstance(value, str)
            for key, value in params.items()
        ):
            return _response(400, {"error": "invalid_request"})
        try:
            authorization = validate_authorization_request(params, clients=self._clients)
        except OAuthAuthorizationError:
            return _response(400, {"error": "invalid_request"})
        if authorization.resource != self._resource:
            return _response(400, {"error": "invalid_target"})
        redirect = urlsplit(authorization.redirect_uri)
        try:
            if re.search(r"%(?![0-9A-Fa-f]{2})", redirect.query):
                raise ValueError("Malformed redirect query encoding.")
            query = parse_qsl(
                redirect.query,
                keep_blank_values=True,
                strict_parsing=True,
                encoding="utf-8",
                errors="strict",
                max_num_fields=32,
            ) if redirect.query else []
            names = [key for key, _ in query]
            if len(set(names)) != len(names):
                raise ValueError("Duplicate redirect query parameter.")
            if any(key in {"code", "state", "iss", "error", "error_description"} for key in names):
                raise ValueError("Redirect query collides with OAuth response parameters.")
        except (UnicodeDecodeError, ValueError):
            return _response(400, {"error": "invalid_request"})
        try:
            code = self._registry.issue_authorization_code(
                owner_id=owner_id,
                request_id=approved_request_id,
                authorization_request=authorization,
                clients=self._clients,
            )
        except (AuthorizationCodeError, ValueError):
            return _response(403, {"error": "access_denied"})
        except (OSError, RuntimeError, sqlite3.Error):
            return _response(503, {"error": "temporarily_unavailable"})

        query.extend((("code", code), ("state", authorization.state), ("iss", self._issuer)))
        location = urlunsplit((
            redirect.scheme,
            redirect.netloc,
            redirect.path,
            urlencode(query),
            "",
        ))
        return HTTPResponse(
            status=302,
            headers=MappingProxyType({
                "Location": location,
                "Cache-Control": "no-store",
                "Pragma": "no-cache",
                "Referrer-Policy": "no-referrer",
                "X-Content-Type-Options": "nosniff",
            }),
            body=b"",
        )


class OAuthTokenHTTPHandler:
    """Strict application/x-www-form-urlencoded adapter for the OAuth token service."""

    def __init__(
        self,
        *,
        endpoint: OAuthTokenEndpoint,
        max_body_bytes: int = MAX_OAUTH_TOKEN_BODY_BYTES,
    ) -> None:
        if type(endpoint) is not OAuthTokenEndpoint:
            raise TypeError("A trusted OAuthTokenEndpoint service is required.")
        if type(max_body_bytes) is not int or not 1 <= max_body_bytes <= MAX_OAUTH_TOKEN_BODY_BYTES:
            raise ValueError("Token request body limit is outside policy.")
        self._endpoint = endpoint
        self._max_body_bytes = max_body_bytes

    @staticmethod
    def _headers(headers: object) -> dict[str, str] | None:
        if not isinstance(headers, Mapping):
            return None
        normalized: dict[str, str] = {}
        for key, value in headers.items():
            if not isinstance(key, str) or not isinstance(value, str):
                return None
            key = key.strip().lower()
            if key in normalized:
                return None
            normalized[key] = value.strip()
        return normalized

    def handle_post(self, body: bytes, headers: object) -> HTTPResponse:
        normalized = self._headers(headers)
        if normalized is None:
            return _response(400, {"error": "invalid_request"})
        if "authorization" in normalized:
            # Only the explicitly registered public-client auth method "none" is supported.
            return _response(400, {"error": "invalid_client"})
        if not isinstance(body, bytes):
            return _response(400, {"error": "invalid_request"})
        if len(body) > self._max_body_bytes:
            return _response(413, {"error": "request_too_large"})
        if normalized.get("transfer-encoding"):
            return _response(400, {"error": "invalid_request"})
        content_length = normalized.get("content-length")
        if content_length is not None:
            if not content_length.isascii() or not content_length.isdecimal():
                return _response(400, {"error": "invalid_request"})
            if len(content_length) > len(str(self._max_body_bytes)) or int(content_length) > self._max_body_bytes:
                return _response(413, {"error": "request_too_large"})
            if int(content_length) != len(body):
                return _response(400, {"error": "invalid_request"})
        if normalized.get("content-type", "").split(";", 1)[0].strip().lower() != "application/x-www-form-urlencoded":
            return _response(415, {"error": "unsupported_media_type"})
        try:
            decoded = body.decode("utf-8")
            if re.search(r"%(?![0-9A-Fa-f]{2})", decoded):
                raise ValueError("Malformed percent-encoding.")
            pairs = parse_qsl(
                decoded,
                keep_blank_values=True,
                strict_parsing=True,
                encoding="utf-8",
                errors="strict",
                max_num_fields=16,
            )
            if not decoded or not pairs or len({key for key, _ in pairs}) != len(pairs):
                raise ValueError("Missing or duplicate form parameters.")
            form = dict(pairs)
        except (UnicodeDecodeError, ValueError, RecursionError):
            return _response(400, {"error": "invalid_request"})
        try:
            result = self._endpoint.handle(form)
        except Exception:
            return _response(503, {"error": "temporarily_unavailable"})
        return _response(result.status_code, dict(result.body), headers=result.headers)
