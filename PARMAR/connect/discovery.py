"""Static OAuth authorization-server and protected-resource discovery metadata.

Pure metadata builders only: this module does not mount HTTP routes, perform
redirects, authenticate clients, or activate the CONNECT runtime.
"""
from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping
from urllib.parse import urlsplit

from .oauth import OAuthClientRegistry


class OAuthDiscoveryError(ValueError):
    """Safe validation error for static OAuth discovery configuration."""


def _canonical_https_url(value: object, label: str) -> str:
    if not isinstance(value, str) or not value or len(value) > 2048:
        raise OAuthDiscoveryError(f"A canonical HTTPS {label} is required.")
    try:
        parsed = urlsplit(value)
        _ = parsed.port
    except ValueError as exc:
        raise OAuthDiscoveryError(f"The HTTPS {label} is invalid.") from exc
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or any(ord(char) < 33 for char in value)
        or parsed.hostname.endswith(".")
    ):
        raise OAuthDiscoveryError(f"The HTTPS {label} is invalid.")
    return value.rstrip("/") if parsed.path in {"", "/"} else value.rstrip("/")


@dataclass(frozen=True)
class OAuthDiscoveryDocument:
    """Immutable authorization-server and protected-resource metadata."""

    authorization_server: Mapping[str, object]
    protected_resource: Mapping[str, object]


class OAuthDiscovery:
    """Build RFC 8414 and RFC 9728 metadata from trusted static configuration."""

    def __init__(
        self,
        *,
        issuer: str,
        resource: str,
        clients: OAuthClientRegistry,
        authorization_path: str = "/oauth/authorize",
        token_path: str = "/oauth/token",
    ) -> None:
        self.issuer = _canonical_https_url(issuer, "issuer")
        self.resource = _canonical_https_url(resource, "resource")
        if type(clients) is not OAuthClientRegistry:
            raise TypeError("A static OAuth client registry is required.")
        self.clients = clients
        self.authorization_endpoint = self._endpoint(authorization_path)
        self.token_endpoint = self._endpoint(token_path)

    def _endpoint(self, path: str) -> str:
        if (
            not isinstance(path, str)
            or not path.startswith("/")
            or path.startswith("//")
            or "?" in path
            or "#" in path
            or "\\" in path
            or any(ord(char) < 33 for char in path)
        ):
            raise OAuthDiscoveryError("OAuth endpoint paths must be fixed absolute paths.")
        return self.issuer + path

    @staticmethod
    def _document(value: dict[str, object]) -> Mapping[str, object]:
        return MappingProxyType(value)

    @staticmethod
    def _well_known_path(base_url: str, suffix: str) -> str:
        path = urlsplit(base_url).path.rstrip("/")
        return f"/.well-known/{suffix}{path}"

    @property
    def authorization_server_metadata_path(self) -> str:
        return self._well_known_path(self.issuer, "oauth-authorization-server")

    @property
    def protected_resource_metadata_path(self) -> str:
        return self._well_known_path(self.resource, "oauth-protected-resource")

    def authorization_server_metadata(self) -> Mapping[str, object]:
        scopes = tuple(sorted({
            scope
            for client in self.clients.all_clients()
            for scope in client.allowed_scopes
        }))
        return self._document({
            "issuer": self.issuer,
            "authorization_endpoint": self.authorization_endpoint,
            "token_endpoint": self.token_endpoint,
            "response_types_supported": ("code",),
            "response_modes_supported": ("query",),
            "grant_types_supported": ("authorization_code", "refresh_token"),
            "token_endpoint_auth_methods_supported": ("none",),
            "code_challenge_methods_supported": ("S256",),
            "authorization_response_iss_parameter_supported": True,
            "scopes_supported": scopes,
        })

    def protected_resource_metadata(self) -> Mapping[str, object]:
        scopes = tuple(sorted({
            scope
            for client in self.clients.all_clients()
            for scope in client.allowed_scopes
        }))
        return self._document({
            "resource": self.resource,
            "authorization_servers": (self.issuer,),
            "bearer_methods_supported": ("header",),
            "scopes_supported": scopes,
        })

    def documents(self) -> OAuthDiscoveryDocument:
        return OAuthDiscoveryDocument(
            authorization_server=self.authorization_server_metadata(),
            protected_resource=self.protected_resource_metadata(),
        )
