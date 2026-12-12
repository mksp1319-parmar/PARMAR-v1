"""Evidence-gated external client compatibility contracts for PARMAR CONNECT.

A descriptor is documentation/configuration, not proof of a live integration.
Only explicitly verified descriptors are considered compatible; no vendor is
marked verified by default and no provider-specific claim is inferred.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping

_CLIENT_ID = re.compile(r"^[a-z][a-z0-9._:-]{1,127}$")
_VERSION = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+ -]{0,63}$")
_EVIDENCE = re.compile(r"^https://[^\s]{1,1023}$")
_PROTOCOLS = frozenset({"mcp"})
_TRANSPORTS = frozenset({"streamable-http"})
_AUTH_METHODS = frozenset({"oauth2-authorization-code-pkce-s256", "mtls"})


class ClientCompatibilityError(ValueError):
    """Raised when a client compatibility descriptor violates policy."""


@dataclass(frozen=True)
class ClientCompatibility:
    """Immutable, evidence-gated statement of one tested client integration."""

    client_id: str
    display_name: str
    status: str
    protocols: tuple[str, ...]
    transports: tuple[str, ...]
    authentication_methods: tuple[str, ...]
    tested_version: str | None = None
    evidence_url: str | None = None
    verified_at: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.client_id, str) or not _CLIENT_ID.fullmatch(self.client_id):
            raise ClientCompatibilityError("client_id is invalid.")
        if (
            not isinstance(self.display_name, str)
            or not self.display_name.strip()
            or self.display_name != self.display_name.strip()
            or len(self.display_name) > 120
        ):
            raise ClientCompatibilityError("display_name is invalid.")
        if self.status not in {"unverified", "verified", "disabled"}:
            raise ClientCompatibilityError("status must be unverified, verified, or disabled.")
        for field_name, values, allowed in (
            ("protocols", self.protocols, _PROTOCOLS),
            ("transports", self.transports, _TRANSPORTS),
            ("authentication_methods", self.authentication_methods, _AUTH_METHODS),
        ):
            if type(values) is not tuple or len(set(values)) != len(values):
                raise ClientCompatibilityError(f"{field_name} must be a unique tuple.")
            if any(not isinstance(value, str) or value not in allowed for value in values):
                raise ClientCompatibilityError(f"{field_name} contains an unsupported value.")
        if self.status == "verified":
            if (
                not isinstance(self.tested_version, str)
                or not _VERSION.fullmatch(self.tested_version)
                or not isinstance(self.evidence_url, str)
                or not _EVIDENCE.fullmatch(self.evidence_url)
                or not isinstance(self.verified_at, str)
                or not self.verified_at.strip()
                or len(self.verified_at) > 64
            ):
                raise ClientCompatibilityError(
                    "Verified clients require a tested version, HTTPS evidence URL, and verification timestamp."
                )
            if not self.protocols or not self.transports or not self.authentication_methods:
                raise ClientCompatibilityError("Verified clients must declare tested protocol, transport, and auth.")
        elif any(value is not None for value in (self.tested_version, self.evidence_url, self.verified_at)):
            raise ClientCompatibilityError("Unverified or disabled clients cannot carry verification evidence.")


class ClientCompatibilityRegistry:
    """Immutable registry; only evidence-backed verified clients pass checks."""

    def __init__(self, clients: tuple[ClientCompatibility, ...]) -> None:
        if type(clients) is not tuple:
            raise TypeError("Client descriptors must be supplied as a tuple.")
        indexed: dict[str, ClientCompatibility] = {}
        for client in clients:
            if type(client) is not ClientCompatibility:
                raise TypeError("Only validated ClientCompatibility descriptors are accepted.")
            if client.client_id in indexed:
                raise ClientCompatibilityError("Duplicate client_id.")
            indexed[client.client_id] = client
        self._clients: Mapping[str, ClientCompatibility] = MappingProxyType(indexed)

    def get(self, client_id: str) -> ClientCompatibility | None:
        return self._clients.get(client_id)

    def all_clients(self) -> tuple[ClientCompatibility, ...]:
        return tuple(self._clients.values())

    def is_compatible(
        self,
        client_id: str,
        *,
        protocol: str,
        transport: str,
        authentication_method: str,
    ) -> bool:
        client = self.get(client_id)
        return bool(
            client is not None
            and client.status == "verified"
            and protocol in client.protocols
            and transport in client.transports
            and authentication_method in client.authentication_methods
        )
