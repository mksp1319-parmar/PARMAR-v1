from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode
from uuid import UUID, uuid4
import ssl

import pytest

from PARMAR.connect.client_auth import MTLSClientRegistry, MutualTLSClientIdentityResolver, VerifiedClientIdentity
from PARMAR.connect.discovery import OAuthDiscovery
from PARMAR.connect.host_factory import create_parmar_connect_https_host
from PARMAR.connect.host_boundary import BoundedHTTPRequest
from PARMAR.connect.https_host import ConnectHTTPSHost, HostAuthorizationContext
from PARMAR.connect.http import StreamableHTTPTransport
from PARMAR.connect.oauth import OAuthClientRegistration, OAuthClientRegistry
from PARMAR.connect.oauth_http import OAuthAuthorizationHTTPHandler, OAuthTokenHTTPHandler
from PARMAR.connect.sqlite_invitations import SQLiteInvitationRegistry
from PARMAR.connect.tokens import OAuthTokenEndpoint
from PARMAR.identity_contracts import AccountIdentity, AuthenticatedPrincipal, AuthenticationContext
from PARMAR.sessions import SESSION_COOKIE_NAME

ISSUER = "https://parmar.example"
RESOURCE = "https://parmar.example/mcp"
CLIENT_ID = "factory-test-client"
VERIFIER_CHALLENGE = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
AUTH_PARAMS = {
    "response_type": "code",
    "resource": RESOURCE,
    "client_id": CLIENT_ID,
    "redirect_uri": "https://client.example/callback",
    "scope": "connect.tools.read",
    "state": "state-value-with-adequate-entropy",
    "code_challenge": VERIFIER_CHALLENGE,
    "code_challenge_method": "S256",
}


def test_factory_wires_current_owner_session_and_approved_consent_into_authorization(tmp_path):
    owner_id = str(uuid4())
    now = datetime.now(timezone.utc)
    principal = AuthenticatedPrincipal(
        AccountIdentity(UUID(owner_id)),
        AuthenticationContext(
            authenticated_at=now - timedelta(minutes=1),
            expires_at=now + timedelta(minutes=5),
        ),
    )

    registry = SQLiteInvitationRegistry(tmp_path / "factory-connect.sqlite3")
    invitation = registry.create(owner_id=owner_id, scopes={"connect.tools.read"})
    pending = registry.submit_request(
        invitation_token=invitation.token,
        client_id=CLIENT_ID,
        client_name="Factory Test Client",
        requested_scopes={"connect.tools.read"},
    )
    registry.decide(
        owner_id=owner_id,
        request_id=pending.request_id,
        decision="accept",
        approved_scopes={"connect.tools.read"},
    )

    clients = OAuthClientRegistry((
        OAuthClientRegistration(
            client_id=CLIENT_ID,
            redirect_uris=("https://client.example/callback",),
            allowed_scopes=frozenset({"connect.tools.read"}),
        ),
    ))
    discovery = OAuthDiscovery(issuer=ISSUER, resource=RESOURCE, clients=clients)
    token_service = OAuthTokenEndpoint(
        registry=registry, clients=clients, issuer=ISSUER, resource=RESOURCE
    )
    token_handler = OAuthTokenHTTPHandler(endpoint=token_service)
    authorization_handler = OAuthAuthorizationHTTPHandler(
        registry=registry,
        clients=clients,
        authorization_endpoint=discovery.authorization_endpoint,
        resource=RESOURCE,
    )
    sessions = type(
        "TrustedSessions",
        (),
        {"resolve_identity": lambda _self, token: principal if token == "A" * 43 else None},
    )()

    host = create_parmar_connect_https_host(
        tls_context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER),
        discovery=discovery,
        token_handler=token_handler,
        mcp_transport=StreamableHTTPTransport(),
        authorization_handler=authorization_handler,
        session_manager=sessions,
        registry=registry,
        clients=clients,
    )

    assert isinstance(host, ConnectHTTPSHost)
    assert host._active_connections == 0  # Factory constructs; it does not start a listener.

    request = BoundedHTTPRequest(
        method="GET",
        path="/oauth/authorize",
        query_string=urlencode(AUTH_PARAMS),
        headers={"cookie": f"{SESSION_COOKIE_NAME}={'A' * 43}"},
        body=b"",
    )
    verified_host_context = HostAuthorizationContext(request=request, tls_socket=None)
    response = host._adapter.handle(
        "GET",
        "/oauth/authorize",
        b"",
        request.headers,
        query_string=request.query_string,
        host_context=verified_host_context,
    )
    assert response is not None
    assert response.status == 302
    assert "Location" in response.headers


def test_factory_rejects_mismatched_registry_and_client_dependencies(tmp_path):
    clients = OAuthClientRegistry((
        OAuthClientRegistration(
            client_id=CLIENT_ID,
            redirect_uris=("https://client.example/callback",),
            allowed_scopes=frozenset({"connect.tools.read"}),
        ),
    ))
    registry = SQLiteInvitationRegistry(tmp_path / "factory-mismatch.sqlite3")
    discovery = OAuthDiscovery(issuer=ISSUER, resource=RESOURCE, clients=clients)
    token_service = OAuthTokenEndpoint(
        registry=registry, clients=clients, issuer=ISSUER, resource=RESOURCE
    )
    authorization_handler = OAuthAuthorizationHTTPHandler(
        registry=registry,
        clients=clients,
        authorization_endpoint=discovery.authorization_endpoint,
        resource=RESOURCE,
    )
    import pytest

    with pytest.raises(TypeError):
        create_parmar_connect_https_host(
            tls_context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER),
            discovery=discovery,
            token_handler=OAuthTokenHTTPHandler(endpoint=token_service),
            mcp_transport=StreamableHTTPTransport(),
            authorization_handler=authorization_handler,
            session_manager=object(),
            registry=registry,
            clients=object(),
        )



def test_factory_wires_mtls_redemption_only_with_required_client_certificate_verification(
    tmp_path, monkeypatch
):
    owner_id = str(uuid4())
    registry = SQLiteInvitationRegistry(tmp_path / "factory-redemption.sqlite3")
    invitation = registry.create(
        owner_id=owner_id,
        scopes={"connect.tools.read"},
    )
    clients = OAuthClientRegistry((
        OAuthClientRegistration(
            client_id=CLIENT_ID,
            redirect_uris=("https://client.example/callback",),
            allowed_scopes=frozenset({"connect.tools.read"}),
        ),
    ))
    discovery = OAuthDiscovery(issuer=ISSUER, resource=RESOURCE, clients=clients)
    token_service = OAuthTokenEndpoint(
        registry=registry, clients=clients, issuer=ISSUER, resource=RESOURCE
    )
    token_handler = OAuthTokenHTTPHandler(endpoint=token_service)
    authorization_handler = OAuthAuthorizationHTTPHandler(
        registry=registry,
        clients=clients,
        authorization_endpoint=discovery.authorization_endpoint,
        resource=RESOURCE,
    )
    resolver = MutualTLSClientIdentityResolver(MTLSClientRegistry(()))
    monkeypatch.setattr(
        MutualTLSClientIdentityResolver,
        "__call__",
        lambda _self, _connection: VerifiedClientIdentity(CLIENT_ID, "Factory Test Client"),
    )

    sessions = type(
        "TrustedSessions",
        (),
        {"resolve_identity": lambda _self, _token: None},
    )()
    tls_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    with pytest.raises(ValueError, match="client-certificate verification"):
        create_parmar_connect_https_host(
            tls_context=tls_context,
            discovery=discovery,
            token_handler=token_handler,
            mcp_transport=StreamableHTTPTransport(),
            authorization_handler=authorization_handler,
            session_manager=sessions,
            registry=registry,
            clients=clients,
            client_identity_resolver=resolver,
        )

    tls_context.verify_mode = ssl.CERT_REQUIRED
    host = create_parmar_connect_https_host(
        tls_context=tls_context,
        discovery=discovery,
        token_handler=token_handler,
        mcp_transport=StreamableHTTPTransport(),
        authorization_handler=authorization_handler,
        session_manager=sessions,
        registry=registry,
        clients=clients,
        client_identity_resolver=resolver,
    )

    import json

    body = json.dumps({
        "invitation_id": invitation.invitation_id,
        "invitation_token": invitation.token,
        "requested_scopes": ["connect.tools.read"],
    }).encode("utf-8")
    response = host._adapter.handle(
        "POST",
        "/api/connect/redemptions",
        body,
        {"content-type": "application/json", "content-length": str(len(body))},
        connection_context=object(),
    )
    assert response is not None
    assert response.status == 202
    pending = registry.pending_for_owner(owner_id=owner_id)
    assert len(pending) == 1
    assert pending[0].client_id == CLIENT_ID
    assert pending[0].client_name == "Factory Test Client"


def test_factory_rejects_non_mtls_redemption_resolver(tmp_path):
    clients = OAuthClientRegistry((
        OAuthClientRegistration(
            client_id=CLIENT_ID,
            redirect_uris=("https://client.example/callback",),
            allowed_scopes=frozenset({"connect.tools.read"}),
        ),
    ))
    registry = SQLiteInvitationRegistry(tmp_path / "factory-invalid-resolver.sqlite3")
    discovery = OAuthDiscovery(issuer=ISSUER, resource=RESOURCE, clients=clients)
    token_service = OAuthTokenEndpoint(
        registry=registry, clients=clients, issuer=ISSUER, resource=RESOURCE
    )
    authorization_handler = OAuthAuthorizationHTTPHandler(
        registry=registry,
        clients=clients,
        authorization_endpoint=discovery.authorization_endpoint,
        resource=RESOURCE,
    )

    import pytest

    with pytest.raises(TypeError, match="MutualTLSClientIdentityResolver"):
        create_parmar_connect_https_host(
            tls_context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER),
            discovery=discovery,
            token_handler=OAuthTokenHTTPHandler(endpoint=token_service),
            mcp_transport=StreamableHTTPTransport(),
            authorization_handler=authorization_handler,
            session_manager=object(),
            registry=registry,
            clients=clients,
            client_identity_resolver=lambda _connection: VerifiedClientIdentity(
                CLIENT_ID, "Untrusted Resolver"
            ),
        )
