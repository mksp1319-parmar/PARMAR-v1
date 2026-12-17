import pytest

from PARMAR.connect.mcp import (
    MCP_PROTOCOL_VERSION,
    AuthorizationContext,
    MCPProtocolError,
    PARMARMCPServer,
)


@pytest.fixture
def server():
    return PARMARMCPServer()


@pytest.fixture
def authorized():
    return AuthorizationContext(
        subject="verified-client-1",
        scopes=frozenset({"connect.tools.read"}),
        owner_id="owner-1",
        client_id="verified-client-1",
        issuer="https://parmar.example",
        resource="https://parmar.example/mcp",
        expires_at=__import__("datetime").datetime(2027, 1, 1, tzinfo=__import__("datetime").timezone.utc),
    )


def rpc(method, request_id=1, params=None):
    message = {"jsonrpc": "2.0", "method": method}
    if request_id is not None:
        message["id"] = request_id
    if params is not None:
        message["params"] = params
    return message


def test_initialize_returns_supported_mcp_protocol(server):
    response = server.handle(rpc("initialize", params={
        "protocolVersion": MCP_PROTOCOL_VERSION,
        "capabilities": {},
        "clientInfo": {"name": "test-client", "version": "1"},
    }))
    assert response["result"]["protocolVersion"] == MCP_PROTOCOL_VERSION
    assert response["result"]["serverInfo"]["name"] == "parmar-connect"


def test_initialize_rejects_unsupported_protocol_version(server):
    response = server.handle(rpc("initialize", params={
        "protocolVersion": "unsupported",
        "capabilities": {},
        "clientInfo": {"name": "test-client", "version": "1"},
    }))
    assert response["error"]["code"] == -32602


def test_tools_list_exposes_only_two_read_only_tools(server):
    response = server.handle(rpc("tools/list"))
    names = [tool["name"] for tool in response["result"]["tools"]]
    assert names == ["parmar.get_capabilities", "parmar.get_status"]
    assert all(tool["inputSchema"]["additionalProperties"] is False for tool in response["result"]["tools"])


@pytest.mark.parametrize("tool_name", ["parmar.get_capabilities", "parmar.get_status"])
def test_tool_calls_require_server_verified_authentication(server, tool_name):
    response = server.handle(rpc("tools/call", params={
        "name": tool_name,
        "arguments": {},
    }))
    assert response["result"]["isError"] is True
    assert response["result"]["structuredContent"]["code"] == "AUTHENTICATION_REQUIRED"



def test_tool_calls_reject_expired_server_verified_authorization(server):
    expired = AuthorizationContext(
        subject="verified-client-1",
        scopes=frozenset({"connect.tools.read"}),
        owner_id="owner-1",
        client_id="verified-client-1",
        issuer="https://parmar.example",
        resource="https://parmar.example/mcp",
        expires_at=__import__("datetime").datetime(
            2000, 1, 1, tzinfo=__import__("datetime").timezone.utc
        ),
    )
    response = server.handle(
        rpc("tools/call", params={"name": "parmar.get_status", "arguments": {}}),
        authorization=expired,
    )
    assert response["result"]["isError"] is True
    assert response["result"]["structuredContent"]["code"] == "AUTHENTICATION_REQUIRED"


def test_tool_calls_require_read_only_scope(server):
    response = server.handle(
        rpc("tools/call", params={"name": "parmar.get_status", "arguments": {}}),
        authorization=AuthorizationContext("verified-client-1", frozenset({"profile.read"}), "owner-1", "verified-client-1", "https://parmar.example", "https://parmar.example/mcp", __import__("datetime").datetime(2027, 1, 1, tzinfo=__import__("datetime").timezone.utc)),
    )
    assert response["result"]["structuredContent"]["code"] == "AUTHORIZATION_DENIED"


def test_capabilities_tool_returns_no_memory_or_execution_access(server, authorized):
    response = server.handle(
        rpc("tools/call", params={"name": "parmar.get_capabilities", "arguments": {}}),
        authorization=authorized,
    )
    payload = response["result"]["structuredContent"]
    assert payload["memory_access"] == "not_exposed"
    assert payload["provider_execution"] == "not_exposed"
    assert payload["consequential_actions"] == "not_exposed"


def test_status_tool_reports_external_transport_and_providers_disabled(server, authorized):
    response = server.handle(
        rpc("tools/call", params={"name": "parmar.get_status", "arguments": {}}),
        authorization=authorized,
    )
    payload = response["result"]["structuredContent"]
    assert payload["external_http_transport"] == "not_configured"
    assert payload["provider_execution"] == "disabled"
    assert payload["runtime_no_go"] == "preserved"
    assert payload["production_activation"] == "not_authorized"


def test_unknown_tools_and_arguments_fail_closed(server, authorized):
    unknown = server.handle(
        rpc("tools/call", params={"name": "parmar.execute", "arguments": {}}),
        authorization=authorized,
    )
    extra = server.handle(
        rpc("tools/call", params={"name": "parmar.get_status", "arguments": {"workspace": "all"}}),
        authorization=authorized,
    )
    assert unknown["result"]["structuredContent"]["code"] == "UNKNOWN_TOOL"
    assert extra["result"]["structuredContent"]["code"] == "INVALID_ARGUMENTS"


def test_notifications_return_no_response(server):
    assert server.handle(rpc("notifications/initialized", request_id=None)) is None
    assert server.handle(rpc("notifications/progress", request_id=None)) is None


def test_invalid_json_rpc_and_request_ids_are_rejected(server):
    with pytest.raises(MCPProtocolError):
        server.handle({"jsonrpc": "1.0", "method": "ping", "id": 1})
    with pytest.raises(MCPProtocolError):
        server.handle({"jsonrpc": "2.0", "method": "ping", "id": True})


def test_initialize_requires_object_client_info(server):
    response = server.handle(rpc("initialize", params={
        "protocolVersion": MCP_PROTOCOL_VERSION,
        "capabilities": {},
        "clientInfo": "untrusted",
    }))
    assert response["error"]["code"] == -32602


@pytest.mark.parametrize("field,value", [
    ("issuer", "https://"),
    ("issuer", "https://user:pass@parmar.example"),
    ("issuer", "https://parmar.example?tenant=other"),
    ("resource", "https://parmar.example/mcp#fragment"),
    ("resource", "https://parmar.example:99999/mcp"),
    ("issuer", "https://parmar.example?"),
    ("issuer", "https://parmar.example#"),
    ("resource", "https://parmar.example/mcp:"),
    ("resource", "https://parmar.example./mcp"),
])
def test_authorization_context_rejects_noncanonical_https_identifiers(field, value):
    kwargs = {
        "subject": "client", "scopes": frozenset({"connect.tools.read"}),
        "owner_id": "owner", "client_id": "client",
        "issuer": "https://parmar.example", "resource": "https://parmar.example/mcp",
        "expires_at": __import__("datetime").datetime(2027, 1, 1, tzinfo=__import__("datetime").timezone.utc),
    }
    kwargs[field] = value
    with pytest.raises(ValueError, match="canonical HTTPS"):
        AuthorizationContext(**kwargs)


def test_authorization_context_rejects_untrusted_scope_container():
    with pytest.raises(TypeError):
        AuthorizationContext("client", {"connect.tools.read"}, "owner", "client", "https://parmar.example", "https://parmar.example/mcp", __import__("datetime").datetime(2027, 1, 1, tzinfo=__import__("datetime").timezone.utc))
