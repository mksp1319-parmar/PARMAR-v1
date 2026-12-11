"""Verified external-client authentication contract for CONNECT redemption.

The resolver is supplied only by trusted server-side middleware. It must verify
the bearer credential's signature/issuer, audience, expiry, revocation, client
binding, and authentication method before returning a client identity.
"""
from __future__ import annotations

from dataclasses import dataclass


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
