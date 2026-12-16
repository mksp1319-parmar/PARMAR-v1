"""Resolve CONNECT OAuth authorization from a live PARMAR browser session.

This is an opt-in adapter dependency only. It does not mount routes or start a
listener. The HTTPS host must call it only with HostAuthorizationContext after
completing its TLS handshake; request identity and approval IDs are never read
from query parameters, forwarded headers, or request bodies.
"""
from __future__ import annotations

import re
from http.cookies import CookieError, SimpleCookie
from urllib.parse import parse_qsl

from PARMAR.identity_contracts import AuthenticatedPrincipal, authentication_is_current
from PARMAR.sessions import SESSION_COOKIE_NAME
from .https_host import HostAuthorizationContext
from .oauth import OAuthAuthorizationError, OAuthClientRegistry, validate_authorization_request
from .sqlite_invitations import SQLiteInvitationRegistry

_SESSION_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{43}$")


class PARMAROwnerSessionResolver:
    """Bind one OAuth authorization request to one current session and consent.

    If zero or multiple active consents match the registered OAuth client and
    requested scopes, resolution fails closed. A UI must not silently choose
    between multiple owner approvals.
    """

    def __init__(
        self,
        *,
        session_manager: object,
        registry: SQLiteInvitationRegistry,
        clients: OAuthClientRegistry,
        authorization_path: str,
    ) -> None:
        if not callable(getattr(session_manager, "resolve_identity", None)):
            raise TypeError("A trusted PARMAR SessionManager is required.")
        if type(registry) is not SQLiteInvitationRegistry:
            raise TypeError("A trusted SQLiteInvitationRegistry is required.")
        if type(clients) is not OAuthClientRegistry:
            raise TypeError("A static OAuthClientRegistry is required.")
        if (
            not isinstance(authorization_path, str)
            or not authorization_path.startswith("/")
            or "?" in authorization_path
            or "#" in authorization_path
        ):
            raise ValueError("authorization_path must be an absolute URL path.")
        self._sessions = session_manager
        self._registry = registry
        self._clients = clients
        self._authorization_path = authorization_path

    @staticmethod
    def _session_token(headers: object) -> str | None:
        if not isinstance(headers, dict):
            return None
        raw_cookie = headers.get("cookie")
        if not isinstance(raw_cookie, str) or not raw_cookie or len(raw_cookie) > 8192:
            return None
        # The __Host- session cookie is a single, unquoted base64url token.
        # Reject duplicates before SimpleCookie can collapse them.
        cookie_parts = [part.strip() for part in raw_cookie.split(";")]
        matches = [
            part for part in cookie_parts
            if part.partition("=")[0].strip() == SESSION_COOKIE_NAME
        ]
        if len(matches) != 1:
            return None
        parsed = SimpleCookie()
        try:
            parsed.load(raw_cookie)
        except CookieError:
            return None
        morsel = parsed.get(SESSION_COOKIE_NAME)
        if morsel is None or not _SESSION_TOKEN_RE.fullmatch(morsel.value):
            return None
        return morsel.value

    def __call__(self, host_context: object) -> tuple[str | None, str | None]:
        """Return server-owned owner/request IDs, or (None, None) on any failure."""
        try:
            if type(host_context) is not HostAuthorizationContext:
                return None, None
            request = host_context.request
            if (
                request.method != "GET"
                or request.path != self._authorization_path
                or not isinstance(request.query_string, str)
                or not request.query_string
                or len(request.query_string) > 8192
            ):
                return None, None

            token = self._session_token(request.headers)
            if token is None:
                return None, None
            principal = self._sessions.resolve_identity(token)
            if (
                type(principal) is not AuthenticatedPrincipal
                or not authentication_is_current(principal.authentication)
            ):
                return None, None

            if re.search(r"%(?![0-9A-Fa-f]{2})", request.query_string):
                return None, None
            pairs = parse_qsl(
                request.query_string,
                keep_blank_values=True,
                strict_parsing=True,
                encoding="utf-8",
                errors="strict",
                max_num_fields=16,
            )
            if not pairs or len({key for key, _ in pairs}) != len(pairs):
                return None, None
            params = dict(pairs)
            authorization = validate_authorization_request(
                params, clients=self._clients
            )

            # The account UUID is server-derived from the authenticated principal.
            # CONNECT owner routes use the same UUID-backed user ID as owner_id.
            owner_id = str(principal.account_identity.value)
            approved = self._registry.approved_for_owner(owner_id=owner_id)
            matches = [
                record for record in approved
                if record.client_id == authorization.client_id
                and authorization.scopes.issubset(record.approved_scopes)
            ]
            if len(matches) != 1:
                return None, None
            return owner_id, matches[0].request_id
        except Exception:
            # Storage failures, malformed requests, and stale sessions deny access.
            return None, None
