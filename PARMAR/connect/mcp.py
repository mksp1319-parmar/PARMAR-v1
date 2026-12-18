"""Transport-agnostic, read-only MCP server core for PARMAR CONNECT.

An HTTP transport must authenticate the caller and construct AuthorizationContext
from server-verified credentials. Never populate it from client-supplied JSON.
This module deliberately does not open sockets or execute provider/tool actions.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Mapping

from .oauth import _valid_https_identifier

MCP_PROTOCOL_VERSION = "2025-03-26"
SERVER_INFO = {"name": "parmar-connect", "version": "0.1.0"}
SERVER_CAPABILITIES = {"tools": {"listChanged": False}}
_REQUIRED_TOOL_SCOPE = "connect.tools.read"

_TOOL_DEFINITIONS = (
    {
        "name": "parmar.get_capabilities",
        "description": "List public, currently exposed PARMAR CONNECT capabilities. Does not grant access.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "parmar.get_status",
        "description": "Return non-sensitive CONNECT protocol and activation status.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
)


@dataclass(frozen=True)
class AuthorizationContext:
    """Identity and scopes created only by a trusted authentication middleware."""

    subject: str
    scopes: frozenset[str]
    owner_id: str
    client_id: str
    issuer: str
    resource: str
    expires_at: datetime
    authenticated: bool = True

    def __post_init__(self) -> None:
        if not isinstance(self.subject, str) or not self.subject.strip():
            raise ValueError("A verified subject is required.")
        for value, label in (
            (self.owner_id, "owner_id"),
            (self.client_id, "client_id"),
            (self.issuer, "issuer"),
            (self.resource, "resource"),
        ):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"A verified {label} is required.")
        if self.subject != self.client_id:
            raise ValueError("The verified subject must match the registered client.")
        if not _valid_https_identifier(self.issuer) or not _valid_https_identifier(self.resource):
            raise ValueError("Verified issuer and resource must be canonical HTTPS identifiers.")
        if not isinstance(self.expires_at, datetime) or self.expires_at.tzinfo is None:
            raise ValueError("A timezone-aware access-token expiry is required.")
        if type(self.scopes) is not frozenset or any(
            not isinstance(scope, str) for scope in self.scopes
        ):
            raise TypeError("Verified scopes must be a frozenset of strings.")
        if not isinstance(self.authenticated, bool):
            raise TypeError("authenticated must be a boolean.")


class MCPProtocolError(ValueError):
    """Raised for malformed MCP or JSON-RPC requests."""


class PARMARMCPServer:
    """Minimal read-only MCP protocol core; no network or provider execution."""

    def handle(
        self,
        message: object,
        *,
        authorization: AuthorizationContext | None = None,
        now: datetime | None = None,
    ) -> dict[str, object] | None:
        request = self._mapping(message, "message")
        if request.get("jsonrpc") != "2.0":
            raise MCPProtocolError("jsonrpc must be '2.0'.")
        method = request.get("method")
        if not isinstance(method, str) or not method:
            raise MCPProtocolError("method must be a non-empty string.")

        is_notification = "id" not in request
        request_id = request.get("id")
        if not is_notification and (
            isinstance(request_id, bool)
            or not isinstance(request_id, (str, int))
        ):
            raise MCPProtocolError("id must be a string or integer.")

        params = request.get("params", {})
        if not isinstance(params, Mapping):
            raise MCPProtocolError("params must be an object.")

        if method == "notifications/initialized":
            if not is_notification:
                return self._error(request_id, -32600, "Notifications must not include an id.")
            return None
        if method == "ping":
            return None if is_notification else self._result(request_id, {})
        if method == "initialize":
            if is_notification:
                return None
            version = params.get("protocolVersion")
            if version != MCP_PROTOCOL_VERSION:
                return self._error(request_id, -32602, "Unsupported MCP protocol version.")
            client_info = params.get("clientInfo")
            if not isinstance(client_info, Mapping):
                return self._error(request_id, -32602, "clientInfo must be an object.")
            return self._result(request_id, {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": SERVER_CAPABILITIES,
                "serverInfo": SERVER_INFO,
                "instructions": (
                    "Read-only public discovery tools only. Tool calls require a "
                    "server-verified connect.tools.read authorization scope."
                ),
            })
        if method == "tools/list":
            if is_notification:
                return None
            if set(params) - {"cursor"}:
                return self._error(request_id, -32602, "Unsupported tools/list parameters.")
            if "cursor" in params:
                return self._error(request_id, -32602, "Pagination is not available.")
            return self._result(request_id, {"tools": list(_TOOL_DEFINITIONS)})
        if method == "tools/call":
            if is_notification:
                return None
            return self._call_tool(request_id, params, authorization, now=now)
        if method.startswith("notifications/"):
            return None if is_notification else self._error(
                request_id, -32600, "Notifications must not include an id."
            )
        if is_notification:
            return None
        return self._error(request_id, -32601, "Method not found.")

    def _call_tool(
        self,
        request_id: str | int,
        params: Mapping[str, object],
        authorization: AuthorizationContext | None,
        *,
        now: datetime | None = None,
    ) -> dict[str, object]:
        if set(params) != {"name", "arguments"}:
            return self._error(request_id, -32602, "tools/call requires name and arguments.")
        name = params.get("name")
        arguments = params.get("arguments")
        if not isinstance(name, str) or not isinstance(arguments, Mapping):
            return self._error(request_id, -32602, "Invalid tool name or arguments.")
        if arguments:
            return self._tool_error(request_id, "INVALID_ARGUMENTS", "This read-only tool accepts no arguments.")
        if (
            authorization is None
            or not authorization.authenticated
            or authorization.expires_at <= (now if now is not None else datetime.now(timezone.utc))
        ):
            return self._tool_error(request_id, "AUTHENTICATION_REQUIRED", "A verified client identity is required.")
        if _REQUIRED_TOOL_SCOPE not in authorization.scopes:
            return self._tool_error(request_id, "AUTHORIZATION_DENIED", "The required read-only scope was not granted.")

        if name == "parmar.get_capabilities":
            payload = {
                "protocol": "PARMAR CONNECT",
                "protocol_version": "1",
                "mcp_protocol_version": MCP_PROTOCOL_VERSION,
                "tools": ["parmar.get_capabilities", "parmar.get_status"],
                "access": "public_read_only_discovery",
                "provider_execution": "not_exposed",
                "memory_access": "not_exposed",
                "consequential_actions": "not_exposed",
            }
        elif name == "parmar.get_status":
            payload = {
                "protocol_core": "available",
                "external_http_transport": "not_configured",
                "oauth_authorization": "not_configured",
                "provider_execution": "disabled",
                "runtime_no_go": "preserved",
                "production_activation": "not_authorized",
            }
        else:
            return self._tool_error(request_id, "UNKNOWN_TOOL", "The requested tool is not exposed.")

        return self._result(request_id, {
            "content": [{"type": "text", "text": json.dumps(payload, sort_keys=True)}],
            "structuredContent": payload,
            "isError": False,
        })

    @staticmethod
    def _mapping(value: object, label: str) -> Mapping[str, object]:
        if not isinstance(value, Mapping) or any(not isinstance(key, str) for key in value):
            raise MCPProtocolError(f"{label} must be an object with string keys.")
        return value

    @staticmethod
    def _result(request_id: str | int, result: Mapping[str, object]) -> dict[str, object]:
        return {"jsonrpc": "2.0", "id": request_id, "result": dict(result)}

    @staticmethod
    def _error(request_id: str | int, code: int, message: str) -> dict[str, object]:
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "error": {"code": code, "message": message},
        }

    @classmethod
    def _tool_error(cls, request_id: str | int, code: str, message: str) -> dict[str, object]:
        return cls._result(request_id, {
            "content": [{"type": "text", "text": message}],
            "structuredContent": {"code": code, "message": message},
            "isError": True,
        })

