import json
from datetime import datetime, timedelta, timezone

import pytest

from PARMAR.connect.http import (
    MAX_MCP_REQUEST_BYTES,
    StreamableHTTPTransport,
)
from PARMAR.connect.mcp import MCP_PROTOCOL_VERSION, AuthorizationContext


ACCEPT = "application/json, text/event-stream"
BASE_HEADERS = {
    "Content-Type": "application/json",
    "Accept": ACCEPT,
}
AUTH = AuthorizationContext(
    subject="verified-connect-client",
    scopes=frozenset({"connect.tools.read"}),
    owner_id="owner-1",
    client_id="verified-connect-client",
    issuer="https://parmar.example",
    resource="https://parmar.example/mcp",
    expires_at=__import__("datetime").datetime(2027, 1, 1, tzinfo=__import__("datetime").timezone.utc),
)


def request(method, request_id=1, params=None):
    message = {"jsonrpc": "2.0", "method": method}
    if request_id is not None:
        message["id"] = request_id
    if params is not None:
        message["params"] = params
    return json.dumps(message).encode("utf-8")


def transport(resolver=None):
    return StreamableHTTPTransport(authorization_resolver=resolver)


def post(client, body, headers=None):
    return client.handle_post(body, {**BASE_HEADERS, **(headers or {})})


def test_initialize_accepts_valid_streamable_http_post():
    response = post(transport(), request("initialize", params={
        "protocolVersion": MCP_PROTOCOL_VERSION,
        "capabilities": {},
        "clientInfo": {"name": "test-client", "version": "1"},
    }))
    assert response.status == 200
    payload = json.loads(response.body)
    assert payload["result"]["protocolVersion"] == MCP_PROTOCOL_VERSION
    assert response.headers["Cache-Control"] == "no-store"


def test_tools_list_requires_protocol_header_after_initialize():
    client = transport()
    response = post(client, request("tools/list"))
    assert response.status == 400
    response = post(client, request("tools/list"), {
        "MCP-Protocol-Version": MCP_PROTOCOL_VERSION,
    })
    assert response.status == 200


def test_tool_call_is_denied_without_auth_resolver():
    response = post(transport(), request("tools/call", params={
        "name": "parmar.get_status",
        "arguments": {},
    }), {"MCP-Protocol-Version": MCP_PROTOCOL_VERSION})
    assert response.status == 401
    assert response.headers["WWW-Authenticate"].startswith("Bearer ")


def test_tool_call_is_denied_without_bearer_token():
    client = transport(lambda _token: AUTH)
    response = post(client, request("tools/call", params={
        "name": "parmar.get_status",
        "arguments": {},
    }), {"MCP-Protocol-Version": MCP_PROTOCOL_VERSION})
    assert response.status == 401


def test_tool_call_resolves_server_verified_bearer_token():
    seen = []
    client = transport(lambda token: seen.append(token) or AUTH if token == "opaque-token" else None)
    response = post(client, request("tools/call", params={
        "name": "parmar.get_status",
        "arguments": {},
    }), {
        "MCP-Protocol-Version": MCP_PROTOCOL_VERSION,
        "Authorization": "Bearer opaque-token",
    })
    assert response.status == 200
    assert seen == ["opaque-token"]
    assert json.loads(response.body)["result"]["structuredContent"]["runtime_no_go"] == "preserved"



def test_tool_call_rejects_expired_authorization_context_at_http_boundary():
    expired = AuthorizationContext(
        subject=AUTH.subject,
        scopes=AUTH.scopes,
        owner_id=AUTH.owner_id,
        client_id=AUTH.client_id,
        issuer=AUTH.issuer,
        resource=AUTH.resource,
        expires_at=__import__("datetime").datetime(
            2000, 1, 1, tzinfo=__import__("datetime").timezone.utc
        ),
    )
    response = post(transport(lambda _token: expired), request("tools/call", params={
        "name": "parmar.get_status",
        "arguments": {},
    }), {
        "MCP-Protocol-Version": MCP_PROTOCOL_VERSION,
        "Authorization": "Bearer opaque-token",
    })
    assert response.status == 401
    assert response.headers["WWW-Authenticate"].startswith("Bearer ")


def test_tool_call_uses_one_clock_read_for_all_expiry_checks():
    base = datetime(2026, 12, 18, tzinfo=timezone.utc)
    clock_reads = []

    def advancing_clock():
        clock_reads.append(len(clock_reads))
        return base + timedelta(seconds=2 * len(clock_reads))

    authorization = AuthorizationContext(
        subject=AUTH.subject,
        scopes=AUTH.scopes,
        owner_id=AUTH.owner_id,
        client_id=AUTH.client_id,
        issuer=AUTH.issuer,
        resource=AUTH.resource,
        expires_at=base + timedelta(seconds=3),
    )
    client = StreamableHTTPTransport(
        authorization_resolver=lambda _token: authorization,
        clock=advancing_clock,
    )
    response = post(client, request("tools/call", params={
        "name": "parmar.get_status",
        "arguments": {},
    }), {
        "MCP-Protocol-Version": MCP_PROTOCOL_VERSION,
        "Authorization": "Bearer opaque-token",
    })

    assert response.status == 200
    assert json.loads(response.body)["result"]["isError"] is False
    assert len(clock_reads) == 1


def test_invalid_bearer_token_is_not_passed_to_resolver():
    seen = []
    client = transport(lambda token: seen.append(token) or AUTH)
    response = post(client, request("tools/call", params={
        "name": "parmar.get_status",
        "arguments": {},
    }), {
        "MCP-Protocol-Version": MCP_PROTOCOL_VERSION,
        "Authorization": "Basic secret",
    })
    assert response.status == 401
    assert seen == []


def test_auth_resolver_failure_fails_closed():
    def broken(_token):
        raise RuntimeError("sensitive internal detail")
    response = post(transport(broken), request("tools/call", params={
        "name": "parmar.get_status",
        "arguments": {},
    }), {
        "MCP-Protocol-Version": MCP_PROTOCOL_VERSION,
        "Authorization": "Bearer opaque-token",
    })
    assert response.status == 503
    assert b"sensitive internal detail" not in response.body


@pytest.mark.parametrize("headers,status", [
    ({"Content-Type": "text/plain"}, 415),
    ({"Accept": "application/json"}, 406),
    ({"Accept": "text/event-stream"}, 406),
    ({"Transfer-Encoding": "chunked"}, 400),
    ({"Content-Length": "NaN"}, 400),
])
def test_http_headers_are_validated(headers, status):
    response = post(transport(), request("ping"), headers)
    assert response.status == status


def test_content_length_must_match_body():
    response = post(transport(), request("ping"), {"Content-Length": "1"})
    assert response.status == 400


def test_oversized_body_is_rejected_before_parsing():
    response = post(transport(), b" " * (MAX_MCP_REQUEST_BYTES + 1))
    assert response.status == 413


@pytest.mark.parametrize("body", [
    b"{",
    b'{"jsonrpc":"2.0","method":"ping","id":NaN}',
    b"[]",
    b'"not-an-object"',
])
def test_invalid_json_rpc_payloads_are_rejected(body):
    response = post(transport(), body)
    assert response.status == 400
    assert json.loads(response.body)["error"]["code"] in {-32700, -32600}


def test_notification_returns_202_without_body():
    response = post(transport(), request("notifications/initialized", request_id=None), {
        "MCP-Protocol-Version": MCP_PROTOCOL_VERSION,
    })
    assert response.status == 202
    assert response.body == b""


def test_browser_origin_is_denied_unless_exactly_allowlisted():
    denied = post(transport(), request("ping"), {"Origin": "https://untrusted.example"})
    assert denied.status == 403
    allowed_client = StreamableHTTPTransport(allowed_origins=frozenset({"https://parmar.example"}))
    allowed = post(allowed_client, request("ping"), {"Origin": "https://parmar.example", "MCP-Protocol-Version": MCP_PROTOCOL_VERSION})
    assert allowed.status == 200


def test_accept_quality_zero_does_not_count_as_supported_media_type():
    response = post(transport(), request("ping"), {
        "Accept": "application/json;q=0, text/event-stream;q=1",
    })
    assert response.status == 406


def test_origin_allowlist_rejects_non_origin_urls():
    with pytest.raises(TypeError):
        StreamableHTTPTransport(allowed_origins=frozenset({"https://parmar.example/path"}))


def test_oversized_content_length_is_rejected_without_integer_overflow():
    response = post(transport(), b"", {"Content-Length": "9" * 5000})
    assert response.status == 413


def test_unknown_json_rpc_envelope_fields_are_rejected():
    body = json.dumps({"jsonrpc": "2.0", "method": "ping", "id": 1, "authorization": "Bearer leaked"}).encode()
    response = post(transport(), body)
    assert response.status == 400
    assert json.loads(response.body)["error"]["code"] == -32600


def test_get_and_delete_are_disabled_without_session_or_sse_support():
    client = transport()
    get_response = client.handle_get()
    delete_response = client.handle_delete()
    assert get_response.status == 405
    assert get_response.headers["Allow"] == "POST"
    assert delete_response.status == 405
    assert delete_response.headers["Allow"] == "POST"


def test_protocol_header_is_echoed_for_post_initialize_requests():
    response = post(transport(), request("ping"), {
        "MCP-Protocol-Version": MCP_PROTOCOL_VERSION,
    })
    assert response.status == 200
    assert response.headers["MCP-Protocol-Version"] == MCP_PROTOCOL_VERSION
