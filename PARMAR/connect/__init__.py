"""PARMAR CONNECT protocol contracts.

This package defines data validation only. It does not provide transport,
authentication, provider execution, or authorization.
"""

from .mcp import AuthorizationContext, MCPProtocolError, PARMARMCPServer
from .protocol import (
    PROTOCOL_VERSION,
    ProtocolValidationError,
    canonical_json,
    validate_request,
    validate_response,
)

__all__ = [
    "AuthorizationContext",
    "MCPProtocolError",
    "PARMARMCPServer",
    "PROTOCOL_VERSION",
    "ProtocolValidationError",
    "canonical_json",
    "validate_request",
    "validate_response",
]
