import base64
import hashlib
import json
from datetime import datetime, timezone
from urllib.parse import parse_qs, quote, urlencode, urlsplit

import pytest

from PARMAR.connect.oauth import OAuthClientRegistration, OAuthClientRegistry
from PARMAR.connect.oauth_http import OAuthAuthorizationHTTPHandler, OAuthTokenHTTPHandler
from PARMAR.connect.sqlite_invitations import AuthorizationCodeError, SQLiteInvitationRegistry
from PARMAR.connect.tokens import OAuthTokenEndpoint

NOW = datetime(2026, 12, 12, tzinfo=timezone.utc)
ISSUER = "https://parmar.example"
RESOURCE = "https://parmar.example/mcp"
REDIRECT = "https://client.example/callback?tenant=acme"
VERIFIER = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
CHALLENGE = base64.urlsafe_b64encode(
    hashlib.sha256(VERIFIER.encode()).digest()
).rstrip(b"=").decode()
CLIENT = OAuthClientRegistration(
    client_id="trusted-mcp-client",
    redirect_uris=(REDIRECT,),
    allowed_scopes=frozenset({"connect.tools.read"}),
)
CLIENTS = OAuthClientRegistry((CLIENT,))
AUTH_PARAMS = {
    "response_type": "code",
    "client_id": CLIENT.client_id,
    "redirect_uri": REDIRECT,
    "scope": "connect.tools.read",
    "state": "state-value-with-adequate-entropy",
    "code_challenge": CHALLENGE,
    "code_challenge_method": "S256",
    "resource": RESOURCE,
}


@pytest.fixture
def registry(tmp_path):
    return SQLiteInvitationRegistry(tmp_path / "connect.sqlite3")


@pytest.fixture
def approved_request(registry):
    invitation = registry.create(
        owner_id="owner-1", scopes={"connect.tools.read"}, now=NOW
    )
    pending = registry.submit_request(
        invitation_token=invitation.token,
        client_id=CLIENT.client_id,
        client_name="Trusted MCP Client",
        requested_scopes={"connect.tools.read"},
        now=NOW,
    )
    return registry.decide(
        owner_id="owner-1",
        request_id=pending.request_id,
        decision="accept",
        approved_scopes={"connect.tools.read"},
        now=NOW,
    )


@pytest.fixture
def token_service(registry):
    return OAuthTokenEndpoint(
        registry=registry, clients=CLIENTS,
        issuer=ISSUER, resource=RESOURCE,
    )


def test_authorization_handler_issues_code_only_for_trusted_owner_approved_request(registry, approved_request):
    handler = OAuthAuthorizationHTTPHandler(
        registry=registry, clients=CLIENTS,
        authorization_endpoint=ISSUER + "/oauth/authorize",
        resource=RESOURCE,
    )
    response = handler.handle_get(
        AUTH_PARAMS, owner_id="owner-1",
        approved_request_id=approved_request.request_id,
    )
    assert response.status == 302
    location = urlsplit(response.headers["Location"])
    assert location.scheme == "https"
    assert location.netloc == "client.example"
    query = parse_qs(location.query)
    assert query["tenant"] == ["acme"]
    assert len(query["code"][0]) >= 40
    assert query["state"] == [AUTH_PARAMS["state"]]
    assert query["iss"] == [ISSUER]
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["Referrer-Policy"] == "no-referrer"
    assert response.body == b""


@pytest.mark.parametrize("owner_id,request_id,status", [
    (None, "approved", 401),
    ("owner-1", None, 403),
    ("attacker", "approved", 403),
])
def test_authorization_handler_requires_authenticated_owner_and_server_selected_approval(
    registry, approved_request, owner_id, request_id, status
):
    handler = OAuthAuthorizationHTTPHandler(
        registry=registry, clients=CLIENTS,
        authorization_endpoint=ISSUER + "/oauth/authorize",
        resource=RESOURCE,
    )
    selected = approved_request.request_id if request_id == "approved" else request_id
    response = handler.handle_get(
        AUTH_PARAMS, owner_id=owner_id, approved_request_id=selected
    )
    assert response.status == status


def test_authorization_handler_rejects_unapproved_or_wrong_client_request(registry, approved_request):
    handler = OAuthAuthorizationHTTPHandler(
        registry=registry, clients=CLIENTS,
        authorization_endpoint=ISSUER + "/oauth/authorize",
        resource=RESOURCE,
    )
    forged = dict(AUTH_PARAMS, client_id="other-client")
    response = handler.handle_get(
        forged, owner_id="owner-1",
        approved_request_id=approved_request.request_id,
    )
    assert response.status == 400
    assert "Location" not in response.headers


def test_authorization_handler_never_accepts_request_id_from_oauth_parameters(registry, approved_request):
    handler = OAuthAuthorizationHTTPHandler(
        registry=registry, clients=CLIENTS,
        authorization_endpoint=ISSUER + "/oauth/authorize",
        resource=RESOURCE,
    )
    params = dict(AUTH_PARAMS, request_id=approved_request.request_id)
    response = handler.handle_get(
        params, owner_id="owner-1",
        approved_request_id=approved_request.request_id,
    )
    assert response.status == 400



def test_authorization_query_parser_rejects_duplicate_and_malformed_parameters(registry, approved_request):
    handler = OAuthAuthorizationHTTPHandler(
        registry=registry, clients=CLIENTS,
        authorization_endpoint=ISSUER + "/oauth/authorize",
        resource=RESOURCE,
    )
    valid = urlencode(AUTH_PARAMS)
    duplicate = valid + "&client_id=attacker"
    malformed = valid + "&state=%ZZ"
    for raw in (duplicate, malformed):
        response = handler.handle_query_string(
            raw, owner_id="owner-1",
            approved_request_id=approved_request.request_id,
        )
        assert response.status == 400
        assert "Location" not in response.headers


def test_authorization_handler_refuses_untrusted_endpoint_configuration(registry):
    for url in (
        "http://parmar.example/oauth/authorize",
        "https://user:pass@parmar.example/oauth/authorize",
        "https://parmar.example/oauth/authorize?redirect=evil",
        "https://parmar.example/oauth/authorize#fragment",
    ):
        with pytest.raises(ValueError):
            OAuthAuthorizationHTTPHandler(
                registry=registry, clients=CLIENTS,
                authorization_endpoint=url,
                resource=RESOURCE,
            )


def test_authorization_code_is_bound_to_exact_resource(registry, approved_request):
    authorization = OAuthAuthorizationHTTPHandler(
        registry=registry, clients=CLIENTS,
        authorization_endpoint=ISSUER + "/oauth/authorize",
        resource=RESOURCE,
    ).handle_get(
        AUTH_PARAMS, owner_id="owner-1",
        approved_request_id=approved_request.request_id,
    )
    code = parse_qs(urlsplit(authorization.headers["Location"]).query)["code"][0]
    with pytest.raises(AuthorizationCodeError, match="protected-resource mismatch"):
        registry.exchange_authorization_code(
            code=code, client_id=CLIENT.client_id, redirect_uri=REDIRECT,
            code_verifier=VERIFIER, issuer=ISSUER,
            resource="https://attacker.example/mcp", now=NOW,
        )
    # A failed resource comparison must not consume the code.
    result = registry.exchange_authorization_code(
        code=code, client_id=CLIENT.client_id, redirect_uri=REDIRECT,
        code_verifier=VERIFIER, issuer=ISSUER, resource=RESOURCE, now=NOW,
    )
    assert result["resource"] == RESOURCE



def test_authorization_handler_rejects_resource_other_than_configured_resource(registry, approved_request):
    handler = OAuthAuthorizationHTTPHandler(
        registry=registry, clients=CLIENTS,
        authorization_endpoint=ISSUER + "/oauth/authorize",
        resource=RESOURCE,
    )
    wrong_target = dict(AUTH_PARAMS, resource="https://attacker.example/mcp")
    response = handler.handle_get(
        wrong_target, owner_id="owner-1",
        approved_request_id=approved_request.request_id,
    )
    assert response.status == 400
    assert json.loads(response.body)["error"] == "invalid_target"


def test_authorization_handler_rejects_noncanonical_configured_resource(registry):
    with pytest.raises(ValueError):
        OAuthAuthorizationHTTPHandler(
            registry=registry, clients=CLIENTS,
            authorization_endpoint=ISSUER + "/oauth/authorize",
            resource="http://parmar.example/mcp",
        )

def test_token_http_handler_exchanges_code_with_strict_form_and_no_cache(registry, approved_request, token_service):
    authorization = OAuthAuthorizationHTTPHandler(
        registry=registry, clients=CLIENTS,
        authorization_endpoint=ISSUER + "/oauth/authorize",
        resource=RESOURCE,
    ).handle_get(
        AUTH_PARAMS, owner_id="owner-1",
        approved_request_id=approved_request.request_id,
    )
    code = parse_qs(urlsplit(authorization.headers["Location"]).query)["code"][0]
    handler = OAuthTokenHTTPHandler(endpoint=token_service)
    form = (
        "grant_type=authorization_code"
        "&client_id=" + CLIENT.client_id
        + "&code=" + code
        + "&redirect_uri=" + quote(REDIRECT, safe="")
        + "&code_verifier=" + VERIFIER
        + "&resource=" + quote(RESOURCE, safe="")
    ).encode()
    response = handler.handle_post(form, {
        "Content-Type": "application/x-www-form-urlencoded",
        "Content-Length": str(len(form)),
    })
    assert response.status == 200
    body = json.loads(response.body)
    assert body["token_type"] == "Bearer"
    assert body["resource"] == RESOURCE
    assert body["scope"] == "connect.tools.read"
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["Pragma"] == "no-cache"


@pytest.mark.parametrize("body,headers,status", [
    (b"grant_type=refresh_token&grant_type=authorization_code", {"Content-Type": "application/x-www-form-urlencoded"}, 400),
    (b"grant_type", {"Content-Type": "application/x-www-form-urlencoded"}, 400),
    (b"grant_type=%FF", {"Content-Type": "application/x-www-form-urlencoded"}, 400),
    (b"grant_type=refresh_token", {"Content-Type": "text/plain"}, 415),
    (b"grant_type=refresh_token", {"Content-Type": "application/x-www-form-urlencoded", "Authorization": "Bearer forbidden"}, 400),
    (b"grant_type=refresh_token", {"Content-Type": "application/x-www-form-urlencoded", "Transfer-Encoding": "chunked"}, 400),
    (b"grant_type=refresh_token", {"Content-Type": "application/x-www-form-urlencoded", "Content-Length": "99"}, 400),
])
def test_token_http_handler_rejects_malformed_or_ambiguous_requests(
    registry, token_service, body, headers, status
):
    response = OAuthTokenHTTPHandler(endpoint=token_service).handle_post(body, headers)
    assert response.status == status
    assert b"forbidden" not in response.body


def test_token_http_handler_enforces_body_limit_and_duplicate_headers(token_service):
    handler = OAuthTokenHTTPHandler(endpoint=token_service, max_body_bytes=64)
    oversized = handler.handle_post(
        b"x" * 65, {"Content-Type": "application/x-www-form-urlencoded"}
    )
    assert oversized.status == 413
    duplicate = handler.handle_post(
        b"grant_type=refresh_token",
        {"Content-Type": "application/x-www-form-urlencoded", "content-type": "text/plain"},
    )
    assert duplicate.status == 400


def test_token_http_handler_returns_safe_invalid_grant_for_bad_credentials(token_service):
    response = OAuthTokenHTTPHandler(endpoint=token_service).handle_post(
        b"grant_type=refresh_token&client_id=trusted-mcp-client&refresh_token=bad&resource=https%3A%2F%2Fparmar.example%2Fmcp",
        {"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert response.status == 400
    assert json.loads(response.body)["error"] == "invalid_grant"


def test_external_adapter_end_to_end_redemption_approval_oauth_mcp_and_revocation(tmp_path):
    """Exercise the full in-process protocol path without opening a network listener."""
    from datetime import datetime, timezone

    current = datetime.now(timezone.utc)
    from PARMAR.connect.client_auth import VerifiedClientIdentity
    from PARMAR.connect.discovery import OAuthDiscovery
    from PARMAR.connect.external_http import ConnectExternalHTTPAdapter
    from PARMAR.connect.mcp import AuthorizationContext, PARMARMCPServer
    from PARMAR.connect.http import MCP_PROTOCOL_VERSION, StreamableHTTPTransport

    registry = SQLiteInvitationRegistry(tmp_path / "connect-e2e.sqlite3")
    invitation = registry.create(
        owner_id="owner-1", scopes={"connect.tools.read"}, now=current
    )
    discovery = OAuthDiscovery(issuer=ISSUER, resource=RESOURCE, clients=CLIENTS)
    authorization_handler = OAuthAuthorizationHTTPHandler(
        registry=registry,
        clients=CLIENTS,
        authorization_endpoint=discovery.authorization_endpoint,
        resource=RESOURCE,
    )
    token_service = OAuthTokenEndpoint(
        registry=registry, clients=CLIENTS, issuer=ISSUER, resource=RESOURCE
    )

    def resolve_bearer(token):
        resolved = registry.resolve_access_token(
            access_token=token, issuer=ISSUER, resource=RESOURCE, now=current
        )
        if resolved is None:
            return None
        return AuthorizationContext(
            subject=resolved["client_id"],
            scopes=resolved["scopes"],
            owner_id=resolved["owner_id"],
            client_id=resolved["client_id"],
            issuer=resolved["issuer"],
            resource=resolved["resource"],
            expires_at=resolved["expires_at"],
        )

    transport = StreamableHTTPTransport(
        server=PARMARMCPServer(), authorization_resolver=resolve_bearer
    )
    adapter = ConnectExternalHTTPAdapter(
        discovery=discovery,
        token_handler=OAuthTokenHTTPHandler(endpoint=token_service),
        mcp_transport=transport,
        authorization_handler=authorization_handler,
        authorization_context_resolver=lambda _host: ("owner-1", approved.request_id),
        redemption_registry=registry,
        client_identity_resolver=lambda _connection: VerifiedClientIdentity(
            CLIENT.client_id, "Trusted MCP Client"
        ),
    )

    # Step 1: redeem a single-use invitation using the transport-verified identity.
    redemption_body = json.dumps({
        "invitation_id": invitation.invitation_id,
        "invitation_token": invitation.token,
        "requested_scopes": ["connect.tools.read"],
    }).encode()
    redemption = adapter.handle(
        "POST", "/api/connect/redemptions", redemption_body,
        {"Content-Type": "application/json", "Content-Length": str(len(redemption_body))},
        connection_context=object(),
    )
    assert redemption.status == 202
    request_id = json.loads(redemption.body)["request_id"]

    # Step 2: the owner approves only the requested read-only scope.
    approved = registry.decide(
        owner_id="owner-1",
        request_id=request_id,
        decision="accept",
        approved_scopes={"connect.tools.read"},
        now=current,
    )

    # Step 3: trusted owner context selects that approval for OAuth authorization.
    authorization_query = urlencode(AUTH_PARAMS)
    authorization = adapter.handle(
        "GET", "/oauth/authorize", b"", {},
        query_string=authorization_query,
        host_context=object(),
    )
    assert authorization.status == 302
    code = parse_qs(urlsplit(authorization.headers["Location"]).query)["code"][0]

    # Step 4: exchange the one-time code with the matching PKCE verifier.
    token_form = (
        "grant_type=authorization_code"
        "&client_id=" + CLIENT.client_id
        + "&code=" + code
        + "&redirect_uri=" + quote(REDIRECT, safe="")
        + "&code_verifier=" + VERIFIER
        + "&resource=" + quote(RESOURCE, safe="")
    ).encode()
    token_response = adapter.handle(
        "POST", "/oauth/token", token_form,
        {"Content-Type": "application/x-www-form-urlencoded",
         "Content-Length": str(len(token_form))},
    )
    assert token_response.status == 200
    access_token = json.loads(token_response.body)["access_token"]

    # Step 5: the issued bearer token authorizes the read-only MCP status tool.
    rpc_body = json.dumps({
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": "parmar.get_status", "arguments": {}},
    }).encode()
    mcp_headers = {
        "Authorization": "Bearer " + access_token,
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": MCP_PROTOCOL_VERSION,
        "Content-Length": str(len(rpc_body)),
    }
    mcp_response = adapter.handle("POST", "/mcp", rpc_body, mcp_headers)
    assert mcp_response.status == 200
    status = json.loads(mcp_response.body)["result"]["structuredContent"]
    assert status["runtime_no_go"] == "preserved"
    assert status["provider_execution"] == "disabled"

    # Step 6: owner revocation invalidates the issued access token immediately.
    assert registry.revoke_consent(
        owner_id="owner-1", request_id=approved.request_id, now=current
    ) is True
    revoked_response = adapter.handle("POST", "/mcp", rpc_body, mcp_headers)
    assert revoked_response.status == 401
