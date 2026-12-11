"""PARMAR CONNECT protocol, MCP core, and fail-closed HTTP adapter.

These components do not start a listener or provide production authentication.
"""

from .http import HTTPResponse, StreamableHTTPTransport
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
    "HTTPResponse",
    "MCPProtocolError",
    "PARMARMCPServer",
    "PROTOCOL_VERSION",
    "ProtocolValidationError",
    "StreamableHTTPTransport",
    "canonical_json",
    "validate_request",
    "validate_response",
]
