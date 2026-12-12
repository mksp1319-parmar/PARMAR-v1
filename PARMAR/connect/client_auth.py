"""Verified external-client identity contracts for CONNECT redemption.

The mTLS resolver binds a direct, CA-verified TLS peer certificate to a static
client registration. It never trusts forwarded certificate headers or claims.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class VerifiedClientIdentity:
    """Identity emitted by a trusted client-authentication resolver."""

    client_id: str
    client_name: str

    def __post_init__(self) -> None:
        for field_name, value in (("client_id", self.client_id), ("client_name", self.client_name)):
            if not isinstance(value, str) or not value.strip() or len(value) > 200:
                raise ValueError(f"Verified {field_name} is invalid.")
            if value != value.strip():
                raise ValueError(f"Verified {field_name} must be normalized.")


class CertificateIdentityRegistry(Protocol):
    """Trusted lookup contract implemented by in-memory and persistent stores."""

    def resolve_fingerprint(self, fingerprint: str) -> VerifiedClientIdentity | None:
        ...


class MTLSClientRegistry:
    """Immutable allowlist binding verified TLS client certificates to identities."""

    def __init__(self, registrations: tuple[tuple[str, VerifiedClientIdentity], ...]) -> None:
        import re
        from types import MappingProxyType

        if type(registrations) is not tuple:
            raise TypeError("mTLS registrations must be supplied as a tuple.")
        indexed: dict[str, VerifiedClientIdentity] = {}
        for fingerprint, identity in registrations:
            if (
                not isinstance(fingerprint, str)
                or not re.fullmatch(r"[0-9a-fA-F]{64}", fingerprint)
                or type(identity) is not VerifiedClientIdentity
            ):
                raise ValueError("mTLS certificate registration is invalid.")
            normalized = fingerprint.lower()
            if normalized in indexed:
                raise ValueError("Duplicate mTLS certificate fingerprint.")
            indexed[normalized] = identity
        self._registrations = MappingProxyType(indexed)

    def resolve_fingerprint(self, fingerprint: str) -> VerifiedClientIdentity | None:
        if not isinstance(fingerprint, str):
            return None
        return self._registrations.get(fingerprint.lower())


class MutualTLSClientIdentityResolver:
    """Resolve client identity only from a verified TLS peer certificate.

    The HTTP server must terminate TLS directly, require client certificates,
    and validate the chain against a deliberately configured client CA.
    Forwarded certificate headers and bearer claims are never inspected.
    """

    def __init__(self, registry: CertificateIdentityRegistry) -> None:
        import ssl

        if not callable(getattr(registry, "resolve_fingerprint", None)):
            raise TypeError("A trusted certificate registry is required.")
        self._registry = registry
        self._ssl = ssl

    def __call__(self, connection: object) -> VerifiedClientIdentity:
        if not isinstance(connection, self._ssl.SSLSocket):
            raise PermissionError("A direct TLS client connection is required.")
        ssl_object = getattr(connection, "_sslobj", None)
        if getattr(ssl_object, "server_side", False) is not True:
            raise PermissionError("The peer certificate must come from a server-side TLS connection.")
        if connection.context.verify_mode != self._ssl.CERT_REQUIRED:
            raise PermissionError("TLS client certificate verification is not required.")
        if connection.version() not in {"TLSv1.2", "TLSv1.3"}:
            raise PermissionError("A supported TLS protocol version is required.")
        certificate = connection.getpeercert(binary_form=True)
        metadata = connection.getpeercert()
        if not isinstance(certificate, bytes) or not certificate or not metadata:
            raise PermissionError("A verified TLS client certificate is required.")
        import hashlib

        fingerprint = hashlib.sha256(certificate).hexdigest()
        identity = self._registry.resolve_fingerprint(fingerprint)
        if identity is None:
            raise PermissionError("TLS client certificate is not registered.")
        return identity
