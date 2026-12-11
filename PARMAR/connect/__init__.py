"""PARMAR CONNECT protocol contracts.

This package defines data validation only. It does not provide transport,
authentication, provider execution, or authorization.
"""

from .protocol import (
    PROTOCOL_VERSION,
    ProtocolValidationError,
    canonical_json,
    validate_request,
    validate_response,
)

__all__ = [
    "PROTOCOL_VERSION",
    "ProtocolValidationError",
    "canonical_json",
    "validate_request",
    "validate_response",
]
