import json
import pytest

from PARMAR.connect.discovery import OAuthDiscovery
from PARMAR.connect.external_http import ConnectExternalHTTPAdapter
from PARMAR.connect.http import StreamableHTTPTransport
from PARMAR.connect.oauth import OAuthClientRegistration, OAuthClientRegistry
from PARMAR.connect.oauth_http import OAuthTokenHTTPHandler
from PARMAR.connect.sqlite_invitations import SQLiteInvitationRegistry
from PARMAR.connect.tokens import OAuthTokenEndpoint

ISSUER = "https://parmar.example"
RESOURCE = "https://parmar.example/mcp"
CLIENTS = OAuthClientRegistry((
    OAuthClientRegistration(
        client_id="test-client",
        redirect_uris=("https://client.example/callback",),
        allowed_scopes=frozenset({"connect.tools.read"}),
    ),
))


@pytest.fixture
def adapter(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "connect.sqlite3")
    discovery = OAuthDiscovery(issuer=ISSUER, resource=RESOURCE, clients=CLIENTS)
    token_service = OAuthTokenEndpoint(
        registry=registry, clients=CLIENTS, issuer=ISSUER, resource=RESOURCE
    )
    token_handler = OAuthTokenHTTPHandler(endpoint=token_service)
    # No resolver is configured here: MCP tool calls must fail closed.
    return ConnectExternalHTTPAdapter(
        discovery=discovery,
        token_handler=token_handler,
        mcp_transport=StreamableHTTPTransport(),
    )


def test_discovery_metadata_is_served_without_browser_session(adapter):
    response = adapter.handle(
        "GET", "/.well-known/oauth-authorization-server", b"", {}
    )
    assert response is not None and response.status == 200
    payload = json.loads(response.body)
    assert payload["issuer"] == ISSUER
    assert payload["code_challenge_methods_supported"] == ["S256"]
    assert response.headers["Cache-Control"] == "no-store"


def test_protected_resource_metadata_is_served(adapter):
    response = adapter.handle(
        "GET", "/.well-known/oauth-protected-resource/mcp", b"", {}
    )
    assert response is not None and response.status == 200
    assert json.loads(response.body)["resource"] == RESOURCE


def test_token_endpoint_is_separate_from_browser_csrf_and_rejects_invalid_grant(adapter):
    response = adapter.handle(
        "POST", "/oauth/token",
        b"grant_type=authorization_code&client_id=test-client&code=invalid&redirect_uri=https%3A%2F%2Fclient.example%2Fcallback&code_verifier=invalid&resource=https%3A%2F%2Fparmar.example%2Fmcp",
        {"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert response is not None and response.status == 400
    assert json.loads(response.body)["error"] == "invalid_grant"


def test_mcp_tools_call_without_verified_bearer_is_unauthorized(adapter):
    request = json.dumps({
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": "parmar.get_status", "arguments": {}},
    }).encode()
    response = adapter.handle(
        "POST", "/mcp", request,
        {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": "2025-03-26",
        },
    )
    assert response is not None and response.status == 401


def test_known_endpoint_rejects_wrong_method(adapter):
    response = adapter.handle("GET", "/oauth/token", b"", {})
    assert response is not None and response.status == 405


def test_unknown_path_is_left_for_host_router(adapter):
    assert adapter.handle("GET", "/api/session", b"", {}) is None

def test_token_route_preserves_issuer_path_prefix(tmp_path):
    issuer = "https://parmar.example/tenant"
    resource = "https://parmar.example/tenant/mcp"
    registry = SQLiteInvitationRegistry(tmp_path / "tenant-connect.sqlite3")
    discovery = OAuthDiscovery(issuer=issuer, resource=resource, clients=CLIENTS)
    endpoint = OAuthTokenEndpoint(
        registry=registry, clients=CLIENTS, issuer=issuer, resource=resource
    )
    adapter = ConnectExternalHTTPAdapter(
        discovery=discovery,
        token_handler=OAuthTokenHTTPHandler(endpoint=endpoint),
        mcp_transport=StreamableHTTPTransport(),
    )
    response = adapter.handle(
        "POST", "/tenant/oauth/token",
        b"grant_type=authorization_code&client_id=test-client&code=invalid&redirect_uri=https%3A%2F%2Fclient.example%2Fcallback&code_verifier=invalid&resource=https%3A%2F%2Fparmar.example%2Ftenant%2Fmcp",
        {"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert response is not None and response.status == 400
    assert adapter.handle("POST", "/oauth/token", b"", {}) is None
