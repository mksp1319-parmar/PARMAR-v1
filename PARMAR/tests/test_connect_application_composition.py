from datetime import datetime, timedelta, timezone
import ssl
from urllib.parse import urlencode
from uuid import UUID, uuid4

import pytest

from PARMAR.connect.host_factory import create_parmar_connect_https_host
from PARMAR.connect.host_boundary import BoundedHTTPRequest
from PARMAR.connect.https_host import HostAuthorizationContext
from PARMAR.connect.oauth import OAuthClientRegistration, OAuthClientRegistry
from PARMAR.connect.sqlite_invitations import SQLiteInvitationRegistry
from PARMAR.identity_contracts import AccountIdentity, AuthenticatedPrincipal, AuthenticationContext
from PARMAR.sessions import InMemorySessionRepository, SESSION_COOKIE_NAME, SessionManager, SessionPolicy
from PARMAR.interface import futuristic_app


ISSUER = "https://parmar.example"
RESOURCE = "https://parmar.example/mcp"
CLIENT_ID = "application-composition-client"
CHALLENGE = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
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
