import base64
import hashlib
import json
from urllib.parse import urlencode
import pytest

from PARMAR.connect.discovery import OAuthDiscovery
from PARMAR.connect.external_http import ConnectExternalHTTPAdapter
from PARMAR.connect.http import StreamableHTTPTransport
from PARMAR.connect.tokens import SQLiteAccessTokenResolver
from PARMAR.connect.oauth import OAuthClientRegistration, OAuthClientRegistry
from PARMAR.connect.oauth_http import OAuthAuthorizationHTTPHandler, OAuthTokenHTTPHandler
from PARMAR.connect.sqlite_invitations import SQLiteInvitationRegistry
from PARMAR.connect.tokens import OAuthTokenEndpoint

VERIFIER = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
CHALLENGE = base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).rstrip(b"=").decode()

ISSUER = "https://parmar.example"
RESOURCE = "https://parmar.example/mcp"
AUTH_PARAMS = {
    "response_type": "code",
    "resource": RESOURCE,
    "client_id": "test-client",
    "redirect_uri": "https://client.example/callback",
    "scope": "connect.tools.read",
    "state": "state-value-with-adequate-entropy",
    "code_challenge": CHALLENGE,
    "code_challenge_method": "S256",
}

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

def test_authorization_endpoint_requires_host_resolved_owner_and_approved_request(adapter):
    response = adapter.handle(
        "GET", "/oauth/authorize", b"", {}, query_string="client_id=test-client"
    )
    assert response is not None and response.status == 503
    assert json.loads(response.body)["error"] == "authorization_not_configured"


def test_authorization_endpoint_uses_only_trusted_host_context(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "auth-connect.sqlite3")
    invitation = registry.create(owner_id="owner-1", scopes={"connect.tools.read"})
    pending = registry.submit_request(
        invitation_token=invitation.token,
        client_id="test-client",
        client_name="Test Client",
        requested_scopes={"connect.tools.read"},
    )
    approved = registry.decide(
        owner_id="owner-1",
        request_id=pending.request_id,
        decision="accept",
        approved_scopes={"connect.tools.read"},
    )
    discovery = OAuthDiscovery(issuer=ISSUER, resource=RESOURCE, clients=CLIENTS)
    token_service = OAuthTokenEndpoint(
        registry=registry, clients=CLIENTS, issuer=ISSUER, resource=RESOURCE
    )
    authorization_handler = OAuthAuthorizationHTTPHandler(
        registry=registry, clients=CLIENTS,
        authorization_endpoint=ISSUER + "/oauth/authorize",
        resource=RESOURCE,
    )
    seen = []
    trusted_session = object()

    def resolve_host_context(context):
        seen.append(context)
        if context is not trusted_session:
            raise PermissionError("No trusted owner session")
        return "owner-1", approved.request_id

    adapter = ConnectExternalHTTPAdapter(
        discovery=discovery,
        token_handler=OAuthTokenHTTPHandler(endpoint=token_service),
        mcp_transport=StreamableHTTPTransport(),
        authorization_handler=authorization_handler,
        authorization_context_resolver=resolve_host_context,
    )
    from urllib.parse import urlsplit, parse_qs
    response = adapter.handle(
        "GET", "/oauth/authorize", b"", {},
        query_string=urlencode(AUTH_PARAMS),
        host_context=trusted_session,
    )
    assert response is not None and response.status == 302
    assert seen == [trusted_session]
    assert parse_qs(urlsplit(response.headers["Location"]).query)["state"] == [AUTH_PARAMS["state"]]


def test_authorization_endpoint_does_not_accept_approval_id_from_query(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "spoof-connect.sqlite3")
    discovery = OAuthDiscovery(issuer=ISSUER, resource=RESOURCE, clients=CLIENTS)
    token_service = OAuthTokenEndpoint(
        registry=registry, clients=CLIENTS, issuer=ISSUER, resource=RESOURCE
    )
    handler = OAuthAuthorizationHTTPHandler(
        registry=registry, clients=CLIENTS,
        authorization_endpoint=ISSUER + "/oauth/authorize",
        resource=RESOURCE,
    )
    adapter = ConnectExternalHTTPAdapter(
        discovery=discovery,
        token_handler=OAuthTokenHTTPHandler(endpoint=token_service),
        mcp_transport=StreamableHTTPTransport(),
        authorization_handler=handler,
        authorization_context_resolver=lambda _ctx: ("owner-1", "not-a-real-approved-request"),
    )
    response = adapter.handle(
        "GET", "/oauth/authorize", b"", {},
        query_string="client_id=test-client&request_id=attacker-selected",
        host_context=object(),
    )
    assert response is not None and response.status == 400


def test_external_adapter_full_owner_consent_oauth_mcp_and_revocation(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "full-lifecycle.sqlite3")
    invitation = registry.create(owner_id="owner-1", scopes={"connect.tools.read"})
    pending = registry.submit_request(
        invitation_token=invitation.token,
        client_id="test-client",
        client_name="Test Client",
        requested_scopes={"connect.tools.read"},
    )
    approved = registry.decide(
        owner_id="owner-1",
        request_id=pending.request_id,
        decision="accept",
        approved_scopes={"connect.tools.read"},
    )
    token_service = OAuthTokenEndpoint(
        registry=registry, clients=CLIENTS, issuer=ISSUER, resource=RESOURCE
    )
    authorization_handler = OAuthAuthorizationHTTPHandler(
        registry=registry, clients=CLIENTS,
        authorization_endpoint=ISSUER + "/oauth/authorize",
        resource=RESOURCE,
    )
    resolver = SQLiteAccessTokenResolver(
        registry=registry, clients=CLIENTS, issuer=ISSUER, resource=RESOURCE
    )
    transport = StreamableHTTPTransport(authorization_resolver=resolver)
    adapter = ConnectExternalHTTPAdapter(
        discovery=OAuthDiscovery(issuer=ISSUER, resource=RESOURCE, clients=CLIENTS),
        token_handler=OAuthTokenHTTPHandler(endpoint=token_service),
        mcp_transport=transport,
        authorization_handler=authorization_handler,
        authorization_context_resolver=lambda _ctx: ("owner-1", approved.request_id),
    )

    # Discovery is available without browser credentials.
    metadata = adapter.handle("GET", "/.well-known/oauth-authorization-server", b"", {})
    assert metadata is not None and metadata.status == 200

    # Authorization code is issued only from host-resolved owner/approval context.
    authorized = adapter.handle(
        "GET", "/oauth/authorize", b"", {},
        query_string=urlencode(AUTH_PARAMS), host_context=object(),
    )
    assert authorized is not None and authorized.status == 302
    from urllib.parse import parse_qs, urlsplit
    code = parse_qs(urlsplit(authorized.headers["Location"]).query)["code"][0]

    # Exchange code through the external token endpoint.
    form = urlencode({
        "grant_type": "authorization_code",
        "client_id": "test-client",
        "code": code,
        "redirect_uri": AUTH_PARAMS["redirect_uri"],
        "code_verifier": VERIFIER,
        "resource": RESOURCE,
    }).encode()
    token_response = adapter.handle(
        "POST", "/oauth/token", form,
        {"Content-Type": "application/x-www-form-urlencoded", "Content-Length": str(len(form))},
    )
    assert token_response is not None and token_response.status == 200
    access_token = json.loads(token_response.body)["access_token"]

    # MCP initialize and tools/call traverse the same external adapter.
    initialized = adapter.handle(
        "POST", "/mcp",
        json.dumps({
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-03-26", "capabilities": {},
                       "clientInfo": {"name": "test-client", "version": "1.0"}},
        }).encode(),
        {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"},
    )
    assert initialized is not None and initialized.status == 200

    call_body = json.dumps({
        "jsonrpc": "2.0", "id": 2, "method": "tools/call",
        "params": {"name": "parmar.get_status", "arguments": {}},
    }).encode()
    call_headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": "2025-03-26",
        "Authorization": "Bearer " + access_token,
    }
    successful = adapter.handle("POST", "/mcp", call_body, call_headers)
    assert successful is not None and successful.status == 200

    # Owner revocation invalidates the same token at the next request.
    with registry._connect() as db:
        family_id = db.execute("SELECT family_id FROM connect_oauth_families").fetchone()["family_id"]
    assert registry.revoke_oauth_token_family(owner_id="owner-1", family_id=family_id)
    revoked = adapter.handle("POST", "/mcp", call_body, call_headers)
    assert revoked is not None and revoked.status == 401


@pytest.mark.parametrize("body,headers,status", [
    (b"x" * 65_537, {}, 413),
    (b"abc", {"Content-Length": "2"}, 400),
    (b"abc", {"Content-Length": "3", "content-length": "3"}, 400),
    (b"abc", {"Transfer-Encoding": "chunked"}, 400),
    (b"abc", {"Content-Length": "+3"}, 400),
])
def test_external_adapter_rejects_ambiguous_or_oversized_http_framing(
    adapter, body, headers, status
):
    response = adapter.handle("POST", "/oauth/token", body, headers)
    assert response is not None and response.status == status


def test_external_adapter_rejects_non_bytes_body(adapter):
    response = adapter.handle("POST", "/oauth/token", "grant_type=invalid", {})
    assert response is not None and response.status == 400


@pytest.mark.parametrize("redirect_query", [
    "%63ode=attacker-value",
    "%73tate=attacker-value",
    "error=attacker-value",
    "error_description=attacker-value",
    "tenant=one&tenant=two",
    "tenant=%ZZ",
    "tenant=%FF",
])
def test_authorization_rejects_ambiguous_or_reserved_registered_redirect_queries(tmp_path, redirect_query):
    redirect_uri = "https://client.example/callback?" + redirect_query
    clients = OAuthClientRegistry((OAuthClientRegistration(
        client_id="query-client",
        redirect_uris=(redirect_uri,),
        allowed_scopes=frozenset({"connect.tools.read"}),
    ),))
    registry = SQLiteInvitationRegistry(tmp_path / "redirect-query.sqlite3")
    invitation = registry.create(owner_id="owner-1", scopes={"connect.tools.read"})
    pending = registry.submit_request(
        invitation_token=invitation.token,
        client_id="query-client",
        client_name="Query Client",
        requested_scopes={"connect.tools.read"},
    )
    approved = registry.decide(
        owner_id="owner-1",
        request_id=pending.request_id,
        decision="accept",
        approved_scopes={"connect.tools.read"},
    )
    handler = OAuthAuthorizationHTTPHandler(
        registry=registry,
        clients=clients,
        authorization_endpoint=ISSUER + "/oauth/authorize",
        resource=RESOURCE,
    )
    params = dict(AUTH_PARAMS)
    params.update(client_id="query-client", redirect_uri=redirect_uri)
    response = handler.handle_get(
        params, owner_id="owner-1", approved_request_id=approved.request_id
    )
    assert response.status == 400
    assert json.loads(response.body)["error"] == "invalid_request"


def test_authorization_preserves_safe_registered_redirect_query_parameters(tmp_path):
    redirect_uri = "https://client.example/callback?tenant=alpha&theme=dark"
    clients = OAuthClientRegistry((OAuthClientRegistration(
        client_id="query-client",
        redirect_uris=(redirect_uri,),
        allowed_scopes=frozenset({"connect.tools.read"}),
    ),))
    registry = SQLiteInvitationRegistry(tmp_path / "safe-redirect-query.sqlite3")
    invitation = registry.create(owner_id="owner-1", scopes={"connect.tools.read"})
    pending = registry.submit_request(
        invitation_token=invitation.token,
        client_id="query-client",
        client_name="Query Client",
        requested_scopes={"connect.tools.read"},
    )
    approved = registry.decide(
        owner_id="owner-1",
        request_id=pending.request_id,
        decision="accept",
        approved_scopes={"connect.tools.read"},
    )
    handler = OAuthAuthorizationHTTPHandler(
        registry=registry,
        clients=clients,
        authorization_endpoint=ISSUER + "/oauth/authorize",
        resource=RESOURCE,
    )
    params = dict(AUTH_PARAMS)
    params.update(client_id="query-client", redirect_uri=redirect_uri)
    response = handler.handle_get(
        params, owner_id="owner-1", approved_request_id=approved.request_id
    )
    assert response.status == 302
    from urllib.parse import parse_qs, urlsplit
    query = parse_qs(urlsplit(response.headers["Location"]).query)
    assert query["tenant"] == ["alpha"]
    assert query["theme"] == ["dark"]
    assert query["state"] == [AUTH_PARAMS["state"]]
    assert len(query["code"]) == 1


@pytest.mark.parametrize("query_string", [
    "response_type=code&response_type=code",
    "response_type=code&client_id=%ZZ",
    "response_type=code&client_id=%FF",
    "response_type=code&",
])
def test_authorization_query_parser_rejects_duplicate_or_malformed_encoding(tmp_path, query_string):
    registry = SQLiteInvitationRegistry(tmp_path / "strict-auth-query.sqlite3")
    handler = OAuthAuthorizationHTTPHandler(
        registry=registry,
        clients=CLIENTS,
        authorization_endpoint=ISSUER + "/oauth/authorize",
        resource=RESOURCE,
    )
    response = handler.handle_query_string(
        query_string, owner_id="owner-1", approved_request_id="approved-request"
    )
    assert response.status == 400
    assert json.loads(response.body)["error"] == "invalid_request"



def _redemption_payload(invitation_id, token, scopes=None):
    return json.dumps({
        "invitation_id": invitation_id,
        "invitation_token": token,
        "requested_scopes": scopes or ["connect.tools.read"],
    }).encode("utf-8")


def test_external_redemption_requires_explicit_transport_identity_configuration(adapter):
    response = adapter.handle(
        "POST", "/api/connect/redemptions", b"{}",
        {"Content-Type": "application/json"},
    )
    assert response is not None and response.status == 503
    assert json.loads(response.body)["error"] == "redemption_not_configured"


def test_external_redemption_uses_verified_transport_identity_and_creates_owner_inbox_request(tmp_path):
    from PARMAR.connect.client_auth import VerifiedClientIdentity

    registry = SQLiteInvitationRegistry(tmp_path / "redemption.sqlite3")
    invitation = registry.create(owner_id="owner-1", scopes={"connect.tools.read"})
    discovery = OAuthDiscovery(issuer=ISSUER, resource=RESOURCE, clients=CLIENTS)
    token_service = OAuthTokenEndpoint(
        registry=registry, clients=CLIENTS, issuer=ISSUER, resource=RESOURCE
    )
    trusted_connection = object()
    seen = []

    def resolve_identity(connection):
        seen.append(connection)
        if connection is not trusted_connection:
            raise PermissionError("untrusted transport")
        return VerifiedClientIdentity(client_id="test-client", client_name="Test Client")

    redemption_adapter = ConnectExternalHTTPAdapter(
        discovery=discovery,
        token_handler=OAuthTokenHTTPHandler(endpoint=token_service),
        mcp_transport=StreamableHTTPTransport(),
        redemption_registry=registry,
        client_identity_resolver=resolve_identity,
    )
    response = redemption_adapter.handle(
        "POST", "/api/connect/redemptions",
        _redemption_payload(invitation.invitation_id, invitation.token),
        {"Content-Type": "application/json", "Content-Length": str(len(_redemption_payload(invitation.invitation_id, invitation.token)))},
        connection_context=trusted_connection,
    )
    assert response is not None and response.status == 202
    payload = json.loads(response.body)
    assert payload["status"] == "pending_owner_approval"
    assert payload["notification_delivery"] == "not_configured"
    assert seen == [trusted_connection]
    pending = registry.pending_for_owner(owner_id="owner-1")
    assert len(pending) == 1
    assert pending[0].client_id == "test-client"
    assert pending[0].client_name == "Test Client"
    assert pending[0].request_id == payload["request_id"]


def test_external_redemption_rejects_untrusted_identity_and_does_not_consume_invitation(tmp_path):
    from PARMAR.connect.client_auth import VerifiedClientIdentity

    registry = SQLiteInvitationRegistry(tmp_path / "redemption-untrusted.sqlite3")
    invitation = registry.create(owner_id="owner-1", scopes={"connect.tools.read"})
    adapter_with_resolver = ConnectExternalHTTPAdapter(
        discovery=OAuthDiscovery(issuer=ISSUER, resource=RESOURCE, clients=CLIENTS),
        token_handler=OAuthTokenHTTPHandler(endpoint=OAuthTokenEndpoint(
            registry=registry, clients=CLIENTS, issuer=ISSUER, resource=RESOURCE
        )),
        mcp_transport=StreamableHTTPTransport(),
        redemption_registry=registry,
        client_identity_resolver=lambda _connection: (_ for _ in ()).throw(PermissionError()),
    )
    body = _redemption_payload(invitation.invitation_id, invitation.token)
    response = adapter_with_resolver.handle(
        "POST", "/api/connect/redemptions", body,
        {"Content-Type": "application/json", "Content-Length": str(len(body))},
        connection_context=object(),
    )
    assert response is not None and response.status == 401
    assert registry.pending_for_owner(owner_id="owner-1") == ()
    # A trusted resolver can still redeem the same invitation after failed auth.
    valid_adapter = ConnectExternalHTTPAdapter(
        discovery=OAuthDiscovery(issuer=ISSUER, resource=RESOURCE, clients=CLIENTS),
        token_handler=OAuthTokenHTTPHandler(endpoint=OAuthTokenEndpoint(
            registry=registry, clients=CLIENTS, issuer=ISSUER, resource=RESOURCE
        )),
        mcp_transport=StreamableHTTPTransport(),
        redemption_registry=registry,
        client_identity_resolver=lambda _connection: VerifiedClientIdentity(
            client_id="test-client", client_name="Test Client"
        ),
    )
    accepted = valid_adapter.handle(
        "POST", "/api/connect/redemptions", body,
        {"Content-Type": "application/json", "Content-Length": str(len(body))},
        connection_context=object(),
    )
    assert accepted is not None and accepted.status == 202


@pytest.mark.parametrize("payload", [
    b'{"invitation_id":"x","invitation_id":"y","invitation_token":"x","requested_scopes":["connect.tools.read"]}',
    b'{"invitation_id":"x","invitation_token":"x","requested_scopes":["connect.tools.read"],"client_id":"spoof"}',
    b'{"invitation_id":"x","invitation_token":"x","requested_scopes":["connect.tools.read","connect.tools.read"]}',
])
def test_external_redemption_rejects_duplicate_unknown_or_duplicate_scope_fields(tmp_path, payload):
    registry = SQLiteInvitationRegistry(tmp_path / "redemption-invalid-payload.sqlite3")
    adapter_with_redemption = ConnectExternalHTTPAdapter(
        discovery=OAuthDiscovery(issuer=ISSUER, resource=RESOURCE, clients=CLIENTS),
        token_handler=OAuthTokenHTTPHandler(endpoint=OAuthTokenEndpoint(
            registry=registry, clients=CLIENTS, issuer=ISSUER, resource=RESOURCE
        )),
        mcp_transport=StreamableHTTPTransport(),
        redemption_registry=registry,
        client_identity_resolver=lambda _connection: (_ for _ in ()).throw(
            AssertionError("identity must not be resolved for malformed payloads")
        ),
    )
    response = adapter_with_redemption.handle(
        "POST", "/api/connect/redemptions", payload,
        {"Content-Type": "application/json", "Content-Length": str(len(payload))},
        connection_context=object(),
    )
    assert response is not None and response.status == 400


def test_external_redemption_rejects_wrong_content_type_when_configured(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "redemption-content-type.sqlite3")
    adapter_with_redemption = ConnectExternalHTTPAdapter(
        discovery=OAuthDiscovery(issuer=ISSUER, resource=RESOURCE, clients=CLIENTS),
        token_handler=OAuthTokenHTTPHandler(endpoint=OAuthTokenEndpoint(
            registry=registry, clients=CLIENTS, issuer=ISSUER, resource=RESOURCE
        )),
        mcp_transport=StreamableHTTPTransport(),
        redemption_registry=registry,
        client_identity_resolver=lambda _connection: None,
    )
    response = adapter_with_redemption.handle(
        "POST", "/api/connect/redemptions", b"{}",
        {"Content-Type": "text/plain", "Content-Length": "2"},
    )
    assert response is not None and response.status == 415



def test_external_redemption_is_single_use_and_scope_escalation_fails_closed(tmp_path):
    from PARMAR.connect.client_auth import VerifiedClientIdentity

    registry = SQLiteInvitationRegistry(tmp_path / "redemption-single-use.sqlite3")
    adapter = ConnectExternalHTTPAdapter(
        discovery=OAuthDiscovery(issuer=ISSUER, resource=RESOURCE, clients=CLIENTS),
        token_handler=OAuthTokenHTTPHandler(endpoint=OAuthTokenEndpoint(
            registry=registry, clients=CLIENTS, issuer=ISSUER, resource=RESOURCE
        )),
        mcp_transport=StreamableHTTPTransport(),
        redemption_registry=registry,
        client_identity_resolver=lambda _connection: VerifiedClientIdentity(
            client_id="test-client", client_name="Test Client"
        ),
    )
    invitation = registry.create(owner_id="owner-1", scopes={"connect.tools.read"})
    body = _redemption_payload(invitation.invitation_id, invitation.token)
    headers = {
        "Content-Type": "application/json",
        "Content-Length": str(len(body)),
    }
    first = adapter.handle(
        "POST", "/api/connect/redemptions", body, headers,
        connection_context=object(),
    )
    replay = adapter.handle(
        "POST", "/api/connect/redemptions", body, headers,
        connection_context=object(),
    )
    assert first is not None and first.status == 202
    assert replay is not None and replay.status == 409
    assert len(registry.pending_for_owner(owner_id="owner-1")) == 1

    second_invitation = registry.create(
        owner_id="owner-2", scopes={"connect.tools.read"}
    )
    escalation_body = _redemption_payload(
        second_invitation.invitation_id,
        second_invitation.token,
        ["connect.tools.write"],
    )
    escalation = adapter.handle(
        "POST", "/api/connect/redemptions", escalation_body,
        {"Content-Type": "application/json", "Content-Length": str(len(escalation_body))},
        connection_context=object(),
    )
    assert escalation is not None and escalation.status == 400
    assert registry.pending_for_owner(owner_id="owner-2") == ()


def test_external_redemption_preserves_issuer_path_prefix(tmp_path):
    from PARMAR.connect.client_auth import VerifiedClientIdentity

    issuer = "https://parmar.example/tenant"
    resource = issuer + "/mcp"
    registry = SQLiteInvitationRegistry(tmp_path / "redemption-tenant.sqlite3")
    invitation = registry.create(owner_id="tenant-owner", scopes={"connect.tools.read"})
    clients = CLIENTS
    adapter = ConnectExternalHTTPAdapter(
        discovery=OAuthDiscovery(issuer=issuer, resource=resource, clients=clients),
        token_handler=OAuthTokenHTTPHandler(endpoint=OAuthTokenEndpoint(
            registry=registry, clients=clients, issuer=issuer, resource=resource
        )),
        mcp_transport=StreamableHTTPTransport(),
        redemption_registry=registry,
        client_identity_resolver=lambda _connection: VerifiedClientIdentity(
            client_id="test-client", client_name="Test Client"
        ),
    )
    body = _redemption_payload(invitation.invitation_id, invitation.token)
    response = adapter.handle(
        "POST", "/tenant/api/connect/redemptions", body,
        {"Content-Type": "application/json", "Content-Length": str(len(body))},
        connection_context=object(),
    )
    assert response is not None and response.status == 202
    assert len(registry.pending_for_owner(owner_id="tenant-owner")) == 1
    assert adapter.handle(
        "POST", "/api/connect/redemptions", body,
        {"Content-Type": "application/json", "Content-Length": str(len(body))},
        connection_context=object(),
    ) is None