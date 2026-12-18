import base64
import hashlib
import json
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from PARMAR.connect.http import StreamableHTTPTransport
from PARMAR.connect.mcp import MCP_PROTOCOL_VERSION
from PARMAR.connect.oauth import (
    OAuthClientRegistration,
    OAuthClientRegistry,
    validate_authorization_request,
)
from PARMAR.connect.sqlite_invitations import SQLiteInvitationRegistry
from PARMAR.connect.tokens import OAuthTokenEndpoint, SQLiteAccessTokenResolver

NOW = datetime(2026, 12, 18, 0, 0, tzinfo=timezone.utc)
ISSUER = "https://parmar.example"
RESOURCE = "https://parmar.example/mcp"
VERIFIER = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
CHALLENGE = base64.urlsafe_b64encode(
    hashlib.sha256(VERIFIER.encode()).digest()
).rstrip(b"=").decode()
CLIENT = OAuthClientRegistration(
    client_id="trusted-mcp-client",
    redirect_uris=("https://client.example/callback",),
    allowed_scopes=frozenset({"connect.tools.read"}),
)
CLIENTS = OAuthClientRegistry((CLIENT,))
ACCEPT = "application/json, text/event-stream"
HEADERS = {
    "Content-Type": "application/json",
    "Accept": ACCEPT,
    "MCP-Protocol-Version": MCP_PROTOCOL_VERSION,
}


@pytest.fixture
def registry(tmp_path):
    return SQLiteInvitationRegistry(tmp_path / "connect.sqlite3")


def issue_access_token(registry):
    invitation = registry.create(
        owner_id="owner-1",
        scopes={"connect.tools.read"},
        now=NOW,
    )
    pending = registry.submit_request(
        invitation_token=invitation.token,
        client_id=CLIENT.client_id,
        client_name="Trusted MCP Client",
        requested_scopes={"connect.tools.read"},
        now=NOW,
    )
    approved = registry.decide(
        owner_id="owner-1",
        request_id=pending.request_id,
        decision="accept",
        approved_scopes={"connect.tools.read"},
        now=NOW,
    )
    authorization_request = validate_authorization_request({
        "response_type": "code",
        "client_id": CLIENT.client_id,
        "redirect_uri": CLIENT.redirect_uris[0],
        "scope": "connect.tools.read",
        "state": "state-value-with-adequate-entropy",
        "code_challenge": CHALLENGE,
        "code_challenge_method": "S256",
        "resource": RESOURCE,
    }, clients=CLIENTS)
    code = registry.issue_authorization_code(
        owner_id="owner-1",
        request_id=approved.request_id,
        authorization_request=authorization_request,
        clients=CLIENTS,
        now=NOW,
    )
    endpoint = OAuthTokenEndpoint(
        registry=registry,
        clients=CLIENTS,
        issuer=ISSUER,
        resource=RESOURCE,
        access_ttl_seconds=900,
        refresh_ttl_seconds=3600,
    )
    response = endpoint.handle({
        "grant_type": "authorization_code",
        "client_id": CLIENT.client_id,
        "code": code,
        "redirect_uri": CLIENT.redirect_uris[0],
        "code_verifier": VERIFIER,
        "resource": RESOURCE,
    }, now=NOW + timedelta(seconds=1))
    assert response.status_code == 200
    return dict(response.body)


def rpc_call():
    return json.dumps({
        "jsonrpc": "2.0",
        "id": 7,
        "method": "tools/call",
        "params": {"name": "parmar.get_status", "arguments": {}},
    }).encode()


def test_full_mcp_initialize_discovery_and_revocation_lifecycle(registry):
    tokens = issue_access_token(registry)
    resolver = SQLiteAccessTokenResolver(
        registry=registry,
        clients=CLIENTS,
        issuer=ISSUER,
        resource=RESOURCE,
        clock=lambda: NOW + timedelta(seconds=2),
    )
    transport = StreamableHTTPTransport(
        authorization_resolver=resolver,
        clock=lambda: NOW + timedelta(seconds=2),
    )

    initialize = transport.handle_post(
        json.dumps({
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": CLIENT.client_id, "version": "1.0"},
            },
        }).encode(),
        {"Content-Type": "application/json", "Accept": ACCEPT},
    )
    assert initialize.status == 200
    initialized = json.loads(initialize.body)["result"]
    assert initialized["protocolVersion"] == MCP_PROTOCOL_VERSION

    listed = transport.handle_post(
        json.dumps({
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/list",
            "params": {},
        }).encode(),
        {**HEADERS},
    )
    assert listed.status == 200
    assert {tool["name"] for tool in json.loads(listed.body)["result"]["tools"]} == {
        "parmar.get_capabilities", "parmar.get_status"
    }

    authorized = transport.handle_post(
        rpc_call(),
        {**HEADERS, "Authorization": f"Bearer {tokens['access_token']}"},
    )
    assert authorized.status == 200
    assert json.loads(authorized.body)["result"]["isError"] is False

    with registry._connect() as db:
        family_id = db.execute(
            "SELECT family_id FROM connect_oauth_families"
        ).fetchone()["family_id"]
    assert registry.revoke_oauth_token_family(owner_id="owner-1", family_id=family_id)

    revoked = transport.handle_post(
        rpc_call(),
        {**HEADERS, "Authorization": f"Bearer {tokens['access_token']}"},
    )
    assert revoked.status == 401


def test_valid_persisted_grant_authorizes_mcp_and_binds_owner_client(registry):
    tokens = issue_access_token(registry)
    resolver = SQLiteAccessTokenResolver(
        registry=registry,
        clients=CLIENTS,
        issuer=ISSUER,
        resource=RESOURCE,
        clock=lambda: NOW + timedelta(seconds=2),
    )
    context = resolver(tokens["access_token"])
    assert context is not None
    assert context.owner_id == "owner-1"
    assert context.client_id == CLIENT.client_id
    assert context.subject == CLIENT.client_id
    assert context.scopes == frozenset({"connect.tools.read"})
    assert context.issuer == ISSUER
    assert context.resource == RESOURCE

    transport = StreamableHTTPTransport(
        authorization_resolver=resolver,
        clock=lambda: NOW + timedelta(seconds=2),
    )
    response = transport.handle_post(
        rpc_call(),
        {**HEADERS, "Authorization": f"Bearer {tokens['access_token']}"},
    )
    assert response.status == 200
    payload = json.loads(response.body)
    assert payload["result"]["structuredContent"]["runtime_no_go"] == "preserved"


def test_wrong_issuer_or_resource_cannot_resolve_token(registry):
    access = issue_access_token(registry)["access_token"]
    wrong_issuer = SQLiteAccessTokenResolver(
        registry=registry, clients=CLIENTS,
        issuer="https://attacker.example", resource=RESOURCE,
        clock=lambda: NOW + timedelta(seconds=2),
    )
    wrong_resource = SQLiteAccessTokenResolver(
        registry=registry, clients=CLIENTS,
        issuer=ISSUER, resource="https://attacker.example/mcp",
        clock=lambda: NOW + timedelta(seconds=2),
    )
    assert wrong_issuer(access) is None
    assert wrong_resource(access) is None


def test_expired_access_token_is_rejected(registry):
    access = issue_access_token(registry)["access_token"]
    resolver = SQLiteAccessTokenResolver(
        registry=registry, clients=CLIENTS, issuer=ISSUER, resource=RESOURCE,
        clock=lambda: NOW + timedelta(seconds=902),
    )
    assert resolver(access) is None


def test_revoked_token_family_is_rejected(registry):
    access = issue_access_token(registry)["access_token"]
    with registry._connect() as db:
        family_id = db.execute(
            "SELECT family_id FROM connect_oauth_families"
        ).fetchone()["family_id"]
    assert registry.revoke_oauth_token_family(
        owner_id="owner-1", family_id=family_id
    )
    resolver = SQLiteAccessTokenResolver(
        registry=registry, clients=CLIENTS, issuer=ISSUER, resource=RESOURCE,
        clock=lambda: NOW + timedelta(seconds=2),
    )
    assert resolver(access) is None


def test_refresh_token_reuse_revokes_access_tokens_seen_by_resolver(registry):
    tokens = issue_access_token(registry)
    endpoint = OAuthTokenEndpoint(
        registry=registry, clients=CLIENTS, issuer=ISSUER, resource=RESOURCE
    )
    form = {
        "grant_type": "refresh_token",
        "client_id": CLIENT.client_id,
        "refresh_token": tokens["refresh_token"],
        "resource": RESOURCE,
    }
    rotated = endpoint.handle(form, now=NOW + timedelta(seconds=2))
    assert rotated.status_code == 200
    reused = endpoint.handle(form, now=NOW + timedelta(seconds=3))
    assert reused.status_code == 400
    resolver = SQLiteAccessTokenResolver(
        registry=registry, clients=CLIENTS, issuer=ISSUER, resource=RESOURCE,
        clock=lambda: NOW + timedelta(seconds=4),
    )
    assert resolver(tokens["access_token"]) is None
    assert resolver(rotated.body["access_token"]) is None


def test_unregistered_client_or_scope_escalation_in_persisted_grant_fails_closed(registry):
    access = issue_access_token(registry)["access_token"]
    unregistered_client = OAuthClientRegistry(())
    resolver = SQLiteAccessTokenResolver(
        registry=registry, clients=unregistered_client,
        issuer=ISSUER, resource=RESOURCE,
        clock=lambda: NOW + timedelta(seconds=2),
    )
    assert resolver(access) is None

    with registry._connect() as db:
        db.execute(
            "UPDATE connect_oauth_families SET scopes_json=?",
            (json.dumps(["connect.tools.admin"]),),
        )
    resolver = SQLiteAccessTokenResolver(
        registry=registry, clients=CLIENTS,
        issuer=ISSUER, resource=RESOURCE,
        clock=lambda: NOW + timedelta(seconds=2),
    )
    assert resolver(access) is None


def test_request_payload_cannot_spoof_owner_or_client_identity(registry):
    tokens = issue_access_token(registry)
    resolver = SQLiteAccessTokenResolver(
        registry=registry, clients=CLIENTS, issuer=ISSUER, resource=RESOURCE,
        clock=lambda: NOW + timedelta(seconds=2),
    )
    transport = StreamableHTTPTransport(
        authorization_resolver=resolver,
        clock=lambda: NOW + timedelta(seconds=2),
    )
    forged = json.dumps({
        "jsonrpc": "2.0",
        "id": 8,
        "method": "tools/call",
        "params": {
            "name": "parmar.get_status",
            "arguments": {"owner_id": "victim", "client_id": "admin"},
        },
        "owner_id": "victim",
        "client_id": "admin",
    }).encode()
    response = transport.handle_post(
        forged, {**HEADERS, "Authorization": f"Bearer {tokens['access_token']}"}
    )
    assert response.status == 400
    assert b"victim" not in response.body


def test_storage_failure_returns_service_unavailable_not_access(registry, monkeypatch):
    access = issue_access_token(registry)["access_token"]
    resolver = SQLiteAccessTokenResolver(
        registry=registry, clients=CLIENTS, issuer=ISSUER, resource=RESOURCE,
        clock=lambda: NOW + timedelta(seconds=2),
    )
    def unavailable(**_kwargs):
        raise sqlite3.OperationalError("private database detail")
    monkeypatch.setattr(registry, "resolve_access_token", unavailable)
    transport = StreamableHTTPTransport(
        authorization_resolver=resolver,
        clock=lambda: NOW + timedelta(seconds=2),
    )
    response = transport.handle_post(
        rpc_call(), {**HEADERS, "Authorization": f"Bearer {access}"}
    )
    assert response.status == 503
    assert b"private database detail" not in response.body


@pytest.mark.parametrize("issuer,resource", [
    ("http://parmar.example", RESOURCE),
    (ISSUER, "https://user:pass@parmar.example/mcp"),
    (ISSUER + "?host=evil", RESOURCE),
])
def test_resolver_rejects_unsafe_trusted_configuration(registry, issuer, resource):
    with pytest.raises(ValueError):
        SQLiteAccessTokenResolver(
            registry=registry, clients=CLIENTS, issuer=issuer, resource=resource
        )


def test_expired_access_token_is_rejected_by_http_tool_transport(registry):
    access = issue_access_token(registry)["access_token"]
    resolver = SQLiteAccessTokenResolver(
        registry=registry,
        clients=CLIENTS,
        issuer=ISSUER,
        resource=RESOURCE,
        clock=lambda: NOW + timedelta(seconds=902),
    )
    transport = StreamableHTTPTransport(
        authorization_resolver=resolver,
        clock=lambda: NOW + timedelta(seconds=2),
    )
    response = transport.handle_post(
        rpc_call(),
        {**HEADERS, "Authorization": f"Bearer {access}"},
    )
    assert response.status == 401
    assert b"valid CONNECT bearer credential" in response.body


def test_wrong_resource_access_token_is_rejected_by_http_tool_transport(registry):
    access = issue_access_token(registry)["access_token"]
    resolver = SQLiteAccessTokenResolver(
        registry=registry,
        clients=CLIENTS,
        issuer=ISSUER,
        resource="https://attacker.example/mcp",
        clock=lambda: NOW + timedelta(seconds=2),
    )
    transport = StreamableHTTPTransport(
        authorization_resolver=resolver,
        clock=lambda: NOW + timedelta(seconds=2),
    )
    response = transport.handle_post(
        rpc_call(),
        {**HEADERS, "Authorization": f"Bearer {access}"},
    )
    assert response.status == 401
    assert b"valid CONNECT bearer credential" in response.body

