"""Fail-closed OAuth 2.1 client and authorization-request validation.

This module deliberately does not issue authorization codes or tokens, expose
HTTP endpoints, create sessions, or authorize CONNECT tool execution. It
establishes the static-client and PKCE S256 validation boundary for a later
standards-library-backed authorization server.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import re
from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping
from urllib.parse import urlsplit

from .invitations import ALLOWED_SCOPES

_CLIENT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_PKCE_CHALLENGE_RE = re.compile(r"^[A-Za-z0-9_-]{43}$")
_PKCE_VERIFIER_RE = re.compile(r"^[A-Za-z0-9._~-]{43,128}$")
_STATE_RE = re.compile(r"^[\x21-\x7e]{16,512}$")
_SCOPE_RE = re.compile(r"^[a-z][a-z0-9._:-]{0,63}$")
_AUTHORIZATION_FIELDS = frozenset({
    "response_type", "client_id", "redirect_uri", "scope", "state",
    "code_challenge", "code_challenge_method", "resource",
})


def _valid_client_id(value: object) -> bool:
    if isinstance(value, str) and _CLIENT_ID_RE.fullmatch(value):
        return True
    if isinstance(value, str) and value.startswith("https://"):
        try:
            from .cimd import validate_cimd_url
            return validate_cimd_url(value) == value
        except (ValueError, ImportError):
            return False
    return False


def _valid_https_identifier(value: object) -> bool:
    """Validate an absolute HTTPS identifier without userinfo or query data."""
    if (not isinstance(value, str) or not value or len(value) > 2048
        or any(ord(char) <= 32 or ord(char) == 127 for char in value)):
        return False
    try:
        parsed = urlsplit(value)
        _ = parsed.port
    except ValueError:
        return False
    # Empty delimiters ("?" / "#") and an empty explicit port are still
    # ambiguous identifier spellings even though urlsplit exposes empty values.
    return (
        parsed.scheme == "https" and bool(parsed.hostname)
        and parsed.username is None and parsed.password is None
        and not parsed.query and not parsed.fragment
        and "?" not in value and "#" not in value
        and not parsed.netloc.endswith(":")
        and not parsed.hostname.endswith(".")
        and not parsed.path.endswith(":")
        and "%" not in parsed.netloc
    )


def _valid_resource_identifier(value: object) -> bool:
    return _valid_https_identifier(value)


class OAuthAuthorizationError(ValueError):
    """Safe validation failure for an OAuth authorization request."""


def _valid_redirect_uri(value: object) -> bool:
    if not isinstance(value, str) or not value or len(value) > 2048:
        return False
    try:
        parsed = urlsplit(value)
        _ = parsed.port
    except ValueError:
        return False
    if (
        parsed.scheme not in {"https", "http"}
        or not parsed.netloc
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.fragment
        or "*" in parsed.hostname
        or "#" in value
        or "\\" in value
        or any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in value)
        or parsed.netloc.endswith(":")
        # Keep the authority unambiguous: encoded host delimiters and
        # DNS absolute-name spellings are not accepted as redirect hosts.
        or "%" in parsed.netloc
        or parsed.hostname.endswith(".")
        or not parsed.hostname.isascii()
    ):
        return False
    if parsed.scheme == "http":
        host = parsed.hostname.lower()
        if host not in {"localhost", "127.0.0.1", "::1"}:
            return False
    return True


@dataclass(frozen=True)
class OAuthClientRegistration:
    """A pre-registered OAuth public client; dynamic registration is disabled."""

    client_id: str
    redirect_uris: tuple[str, ...]
    allowed_scopes: frozenset[str]
    client_name: str = "Registered CONNECT client"
    token_endpoint_auth_method: str = "none"

    def __post_init__(self) -> None:
        if not _valid_client_id(self.client_id):
            raise ValueError("OAuth client_id is invalid.")
        if (
            type(self.redirect_uris) is not tuple
            or not self.redirect_uris
            or len(set(self.redirect_uris)) != len(self.redirect_uris)
            or any(not _valid_redirect_uri(uri) for uri in self.redirect_uris)
        ):
            raise ValueError("OAuth redirect URIs must be exact, unique HTTPS or loopback URIs.")
        if type(self.allowed_scopes) is not frozenset or not self.allowed_scopes:
            raise ValueError("OAuth client scopes must be a non-empty frozenset.")
        if any(not isinstance(scope, str) or not _SCOPE_RE.fullmatch(scope) for scope in self.allowed_scopes):
            raise ValueError("OAuth client scopes are invalid.")
        if not self.allowed_scopes.issubset(ALLOWED_SCOPES):
            raise ValueError("OAuth client requests scopes not currently exposed by CONNECT.")
        if (
            not isinstance(self.client_name, str)
            or not self.client_name.strip()
            or len(self.client_name) > 200
            or self.client_name.strip() != self.client_name
        ):
            raise ValueError("OAuth client_name is invalid.")
        if self.token_endpoint_auth_method != "none":
            raise ValueError("Only pre-registered public clients using token_endpoint_auth_method=none are supported.")


class OAuthClientRegistry:
    """Immutable allowlist of statically registered public OAuth clients."""

    def __init__(self, clients: tuple[OAuthClientRegistration, ...]) -> None:
        if type(clients) is not tuple:
            raise TypeError("OAuth clients must be supplied as a tuple.")
        indexed: dict[str, OAuthClientRegistration] = {}
        for client in clients:
            if type(client) is not OAuthClientRegistration:
                raise TypeError("Only validated OAuthClientRegistration values are accepted.")
            if client.client_id in indexed:
                raise ValueError("Duplicate OAuth client_id.")
            indexed[client.client_id] = client
        self._clients = MappingProxyType(indexed)

    def get(self, client_id: str) -> OAuthClientRegistration | None:
        return self._clients.get(client_id)

    def all_clients(self) -> tuple[OAuthClientRegistration, ...]:
        """Return immutable registered client records for static metadata."""
        return tuple(self._clients.values())


@dataclass(frozen=True)
class OAuthAuthorizationRequest:
    """Validated request values; not yet an authorization grant or consent."""

    client_id: str
    redirect_uri: str
    scopes: frozenset[str]
    state: str
    code_challenge: str
    code_challenge_method: str = "S256"
    resource: str = ""


def validate_authorization_request(
    value: object,
    *,
    clients: OAuthClientRegistry,
) -> OAuthAuthorizationRequest:
    """Validate OAuth 2.1 authorization-code request and mandatory PKCE S256."""
    if not isinstance(value, Mapping) or any(not isinstance(key, str) for key in value):
        raise OAuthAuthorizationError("Authorization request must be an object.")
    if set(value) != _AUTHORIZATION_FIELDS:
        raise OAuthAuthorizationError("Authorization request has missing or unsupported parameters.")

    response_type = value.get("response_type")
    client_id = value.get("client_id")
    redirect_uri = value.get("redirect_uri")
    scope_value = value.get("scope")
    state = value.get("state")
    challenge = value.get("code_challenge")
    method = value.get("code_challenge_method")
    resource = value.get("resource")

    if not _valid_resource_identifier(resource):
        raise OAuthAuthorizationError("Protected-resource identifier must be a canonical HTTPS URI.")

    if response_type != "code":
        raise OAuthAuthorizationError("Only the authorization-code response type is supported.")
    if not _valid_client_id(client_id):
        raise OAuthAuthorizationError("OAuth client is not registered.")
    client = clients.get(client_id)
    if client is None:
        raise OAuthAuthorizationError("OAuth client is not registered.")
    if not isinstance(redirect_uri, str) or redirect_uri not in client.redirect_uris:
        raise OAuthAuthorizationError("Redirect URI does not exactly match the registered client URI.")
    if not isinstance(state, str) or not _STATE_RE.fullmatch(state):
        raise OAuthAuthorizationError("A non-empty, bounded state value is required.")
    if method != "S256" or not isinstance(challenge, str) or not _PKCE_CHALLENGE_RE.fullmatch(challenge):
        raise OAuthAuthorizationError("PKCE S256 is mandatory; plain challenges are not supported.")
    if not isinstance(scope_value, str) or not scope_value or len(scope_value) > 2048:
        raise OAuthAuthorizationError("A valid scope parameter is required.")
    scope_items = scope_value.split(" ")
    if any(not item or not _SCOPE_RE.fullmatch(item) for item in scope_items):
        raise OAuthAuthorizationError("Scope syntax is invalid.")
    if len(set(scope_items)) != len(scope_items):
        raise OAuthAuthorizationError("Duplicate scopes are not allowed.")
    scopes = frozenset(scope_items)
    if not scopes.issubset(client.allowed_scopes):
        raise OAuthAuthorizationError("Requested scopes exceed the registered client's allowed scopes.")

    return OAuthAuthorizationRequest(
        client_id=client.client_id,
        redirect_uri=redirect_uri,
        scopes=scopes,
        state=state,
        code_challenge=challenge,
        resource=resource,
    )


def verify_pkce_s256(code_verifier: object, code_challenge: object) -> bool:
    """Constant-time verification of an RFC 7636 S256 code verifier."""
    if not isinstance(code_verifier, str) or not _PKCE_VERIFIER_RE.fullmatch(code_verifier):
        return False
    if not isinstance(code_challenge, str) or not _PKCE_CHALLENGE_RE.fullmatch(code_challenge):
        return False
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    expected = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return hmac.compare_digest(expected, code_challenge)
