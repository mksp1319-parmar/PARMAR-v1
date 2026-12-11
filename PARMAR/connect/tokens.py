"""Fail-closed OAuth 2.1 token endpoint service (not an HTTP route).

Uses opaque, random bearer credentials stored only as SHA-256 digests. The
host must supply its canonical issuer/resource identifiers and trusted client
allowlist. This module does not mount routes or execute MCP tools.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import sqlite3
from types import MappingProxyType
from typing import Mapping

from .oauth import OAuthClientRegistry
from .sqlite_invitations import AuthorizationCodeError, SQLiteInvitationRegistry


@dataclass(frozen=True)
class OAuthTokenEndpointResponse:
    status_code: int
    body: Mapping[str, object]
    headers: Mapping[str, str]


class OAuthTokenEndpoint:
    """Token endpoint protocol service for pre-registered public PKCE clients."""

    def __init__(
        self,
        *,
        registry: SQLiteInvitationRegistry,
        clients: OAuthClientRegistry,
        issuer: str,
        resource: str,
        access_ttl_seconds: int = 900,
        refresh_ttl_seconds: int = 2592000,
    ) -> None:
        if type(registry) is not SQLiteInvitationRegistry:
            raise TypeError("A trusted SQLite CONNECT registry is required.")
        if type(clients) is not OAuthClientRegistry:
            raise TypeError("A static OAuth client registry is required.")
        for value, label in ((issuer, "issuer"), (resource, "resource")):
            if not isinstance(value, str) or not value.startswith("https://") or len(value) > 2048:
                raise ValueError(f"A canonical HTTPS OAuth {label} is required.")
        if type(access_ttl_seconds) is not int or not 60 <= access_ttl_seconds <= 3600:
            raise ValueError("Access-token lifetime must be 60–3600 seconds.")
        if type(refresh_ttl_seconds) is not int or not 3600 <= refresh_ttl_seconds <= 2592000:
            raise ValueError("Refresh-token lifetime must be 3600–2592000 seconds.")
        self._registry = registry
        self._clients = clients
        self._issuer = issuer
        self._resource = resource
        self._access_ttl = access_ttl_seconds
        self._refresh_ttl = refresh_ttl_seconds

    @staticmethod
    def _response(status: int, body: dict[str, object]) -> OAuthTokenEndpointResponse:
        return OAuthTokenEndpointResponse(
            status_code=status,
            body=MappingProxyType(body),
            headers=MappingProxyType({
                "Cache-Control": "no-store",
                "Pragma": "no-cache",
                "Content-Type": "application/json",
            }),
        )

    def handle(
        self,
        form: object,
        *,
        now: datetime | None = None,
    ) -> OAuthTokenEndpointResponse:
        """Process a decoded form body; duplicate form keys must be rejected upstream."""
        if not isinstance(form, Mapping) or any(
            not isinstance(key, str) or not isinstance(value, str)
            or len(key) > 64 or len(value) > 4096
            for key, value in form.items()
        ):
            return self._response(400, {"error": "invalid_request"})
        grant_type = form.get("grant_type")
        client_id = form.get("client_id")
        resource = form.get("resource")
        if (
            not isinstance(client_id, str)
            or self._clients.get(client_id) is None
            or resource != self._resource
        ):
            return self._response(400, {"error": "invalid_client"})

        try:
            if grant_type == "authorization_code":
                if set(form) != {
                    "grant_type", "client_id", "code", "redirect_uri",
                    "code_verifier", "resource",
                }:
                    return self._response(400, {"error": "invalid_request"})
                result = self._registry.exchange_authorization_code(
                    code=form["code"],
                    client_id=client_id,
                    redirect_uri=form["redirect_uri"],
                    code_verifier=form["code_verifier"],
                    issuer=self._issuer,
                    resource=self._resource,
                    access_ttl_seconds=self._access_ttl,
                    refresh_ttl_seconds=self._refresh_ttl,
                    now=now,
                )
            elif grant_type == "refresh_token":
                if set(form) != {"grant_type", "client_id", "refresh_token", "resource"}:
                    return self._response(400, {"error": "invalid_request"})
                result = self._registry.rotate_refresh_token(
                    refresh_token=form["refresh_token"],
                    client_id=client_id,
                    issuer=self._issuer,
                    resource=self._resource,
                    access_ttl_seconds=self._access_ttl,
                    now=now,
                )
            else:
                return self._response(400, {"error": "unsupported_grant_type"})
        except AuthorizationCodeError:
            return self._response(400, {"error": "invalid_grant"})
        except (OSError, RuntimeError, sqlite3.Error):
            return self._response(503, {"error": "temporarily_unavailable"})

        return self._response(200, result)
