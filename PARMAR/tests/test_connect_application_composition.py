import base64
import hashlib
import json
from datetime import datetime, timedelta, timezone
import ssl
from urllib.parse import parse_qs, quote, urlencode, urlsplit
from uuid import UUID, uuid4

import pytest

from PARMAR.connect.host_boundary import BoundedHTTPRequest
from PARMAR.connect.http import MCP_PROTOCOL_VERSION
from PARMAR.connect.https_host import HostAuthorizationContext
from PARMAR.connect.oauth import OAuthClientRegistration, OAuthClientRegistry
from PARMAR.connect.sqlite_invitations import SQLiteInvitationRegistry
from PARMAR.identity_contracts import AccountIdentity, AuthenticatedPrincipal, AuthenticationContext
from PARMAR.sessions import InMemorySessionRepository, SESSION_COOKIE_NAME, SessionManager, SessionPolicy
from PARMAR.interface import futuristic_app


ISSUER = "https://parmar.example"
RESOURCE = "https://parmar.example/mcp"
CLIENT_ID = "application-composition-client"
VERIFIER = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
CHALLENGE = base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).rstrip(b"=").decode()
AUTH_PARAMS = {
    "response_type": "code",
    "resource": RESOURCE,
    "client_id": CLIENT_ID,
    "redirect_uri": "https://client.example/callback",
    "scope": "connect.tools.read",
    "state": "application-state-value-with-entropy",
    "code_challenge": CHALLENGE,
    "code_challenge_method": "S256",
}


def test_application_composition_uses_live_app_session_and_connect_consent_store(
    tmp_path, monkeypatch
):
    now = datetime.now(timezone.utc)
    owner_id = str(uuid4())
    principal = AuthenticatedPrincipal(
        AccountIdentity(UUID(owner_id)),
        AuthenticationContext(
            authenticated_at=now - timedelta(minutes=1),
            expires_at=now + timedelta(minutes=10),
        ),
    )

    # Use the application's actual SessionManager type; stub only its identity
    # lookup so this test does not need an external identity provider.
    sessions = SessionManager(
        InMemorySessionRepository(),
        SessionPolicy(idle_timeout_seconds=300, absolute_timeout_seconds=3600),
    )
    monkeypatch.setattr(
        sessions,
        "resolve_identity",
        lambda token: principal if token == "A" * 43 else None,
    )
    monkeypatch.setattr(futuristic_app, "SESSION_MANAGER", sessions)

    registry = SQLiteInvitationRegistry(tmp_path / "application-connect.sqlite3")
    monkeypatch.setattr(
        futuristic_app, "_connect_invitation_registry", lambda: registry
    )
    invitation = registry.create(
        owner_id=owner_id,
        scopes={"connect.tools.read"},
        now=now,
    )
    pending = registry.submit_request(
        invitation_token=invitation.token,
        client_id=CLIENT_ID,
        client_name="Application Composition Client",
        requested_scopes={"connect.tools.read"},
        now=now,
    )
    approved = registry.decide(
        owner_id=owner_id,
        request_id=pending.request_id,
        decision="accept",
        approved_scopes={"connect.tools.read"},
        now=now,
    )

    clients = OAuthClientRegistry((
        OAuthClientRegistration(
            client_id=CLIENT_ID,
            redirect_uris=("https://client.example/callback",),
            allowed_scopes=frozenset({"connect.tools.read"}),
        ),
    ))
    host = futuristic_app.create_application_connect_https_host(
        tls_context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER),
        issuer=ISSUER,
        resource=RESOURCE,
        clients=clients,
    )

    request = BoundedHTTPRequest(
        method="GET",
        path="/oauth/authorize",
        query_string=urlencode(AUTH_PARAMS),
        headers={"cookie": f"{SESSION_COOKIE_NAME}={'A' * 43}"},
        body=b"",
    )
    response = host._adapter.handle(
        "GET",
        "/oauth/authorize",
        b"",
        request.headers,
        query_string=request.query_string,
        host_context=HostAuthorizationContext(request=request, tls_socket=None),
    )

    assert response is not None
    assert response.status == 302
    assert "Location" in response.headers
    assert host._active_connections == 0
    assert registry.approved_for_owner(owner_id=owner_id)[0].request_id == approved.request_id

    # Continue through PKCE exchange and the application's bearer-token resolver.
    code = parse_qs(urlsplit(response.headers["Location"]).query)["code"][0]
    token_form = (
        "grant_type=authorization_code"
        "&client_id=" + CLIENT_ID
        + "&code=" + code
        + "&redirect_uri=" + quote(AUTH_PARAMS["redirect_uri"], safe="")
        + "&code_verifier=" + VERIFIER
        + "&resource=" + quote(RESOURCE, safe="")
    ).encode()
    token_response = host._adapter.handle(
        "POST",
        "/oauth/token",
        token_form,
        {
            "content-type": "application/x-www-form-urlencoded",
            "content-length": str(len(token_form)),
        },
    )
    assert token_response is not None
    assert token_response.status == 200
    access_token = json.loads(token_response.body)["access_token"]
    token_record = registry.resolve_access_token(
        access_token=access_token, issuer=ISSUER, resource=RESOURCE
    )
    assert token_record is not None, "issued OAuth access token did not resolve in app registry"
    resolved_context = host._adapter._mcp_transport._authorization_resolver(access_token)
    assert resolved_context is not None, "application MCP bearer resolver rejected issued token"

    rpc_body = json.dumps({
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "parmar.get_status", "arguments": {}},
    }).encode()
    mcp_headers = {
        "authorization": "Bearer " + access_token,
        "content-type": "application/json",
        "accept": "application/json, text/event-stream",
        "mcp-protocol-version": MCP_PROTOCOL_VERSION,
        "content-length": str(len(rpc_body)),
    }
    mcp_response = host._adapter.handle("POST", "/mcp", rpc_body, mcp_headers)
    assert mcp_response.status == 200
    status = json.loads(mcp_response.body)["result"]["structuredContent"]
    assert status["runtime_no_go"] == "preserved"
    assert status["provider_execution"] == "disabled"

    assert registry.revoke_consent(
        owner_id=owner_id,
        request_id=approved.request_id,
        now=datetime.now(timezone.utc),
    ) is True
    revoked_response = host._adapter.handle("POST", "/mcp", rpc_body, mcp_headers)
    assert revoked_response.status == 401


def test_application_composition_fails_closed_without_app_session_manager(monkeypatch):
    monkeypatch.setattr(futuristic_app, "SESSION_MANAGER", None)
    clients = OAuthClientRegistry((
        OAuthClientRegistration(
            client_id=CLIENT_ID,
            redirect_uris=("https://client.example/callback",),
            allowed_scopes=frozenset({"connect.tools.read"}),
        ),
    ))

    with pytest.raises(RuntimeError, match="session manager"):
        futuristic_app.create_application_connect_https_host(
            tls_context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER),
            issuer=ISSUER,
            resource=RESOURCE,
            clients=clients,
        )
