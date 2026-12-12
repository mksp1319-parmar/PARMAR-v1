import socket
import ssl

import pytest

from PARMAR.connect.discovery import OAuthDiscovery
from PARMAR.connect.external_http import ConnectExternalHTTPAdapter
from PARMAR.connect.https_host import ConnectHTTPSHost
from PARMAR.connect.http import StreamableHTTPTransport
from PARMAR.connect.oauth import OAuthClientRegistration, OAuthClientRegistry
from PARMAR.connect.oauth_http import OAuthTokenHTTPHandler
from PARMAR.connect.tokens import OAuthTokenEndpoint
from PARMAR.connect.sqlite_invitations import SQLiteInvitationRegistry


def make_adapter(tmp_path):
    clients = OAuthClientRegistry((
        OAuthClientRegistration(
            client_id="host-test",
            redirect_uris=("https://client.example/callback",),
            allowed_scopes=frozenset({"connect.tools.read"}),
        ),
    ))
    issuer = "https://parmar.example"
    registry = SQLiteInvitationRegistry(tmp_path / "host.sqlite3")
    discovery = OAuthDiscovery(
        issuer=issuer, resource=issuer + "/mcp", clients=clients
    )
    token_endpoint = OAuthTokenEndpoint(
        registry=registry, clients=clients,
        issuer=issuer, resource=issuer + "/mcp",
    )
    return ConnectExternalHTTPAdapter(
        discovery=discovery,
        token_handler=OAuthTokenHTTPHandler(endpoint=token_endpoint),
        mcp_transport=StreamableHTTPTransport(),
    )


def make_host(tmp_path, **overrides):
    values = {
        "tls_context": ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER),
        "adapter": make_adapter(tmp_path),
        "authorization_path": "/oauth/authorize",
        "owner_context_resolver": lambda _tls: object(),
    }
    values.update(overrides)
    return ConnectHTTPSHost(**values)


def test_host_requires_server_side_tls_context(tmp_path):
    with pytest.raises(TypeError, match="server-side"):
        make_host(tmp_path, tls_context=ssl.create_default_context())


@pytest.mark.parametrize("timeout,limit", [
    (0, 4), (31, 4), (1, 0), (1, 129), (True, 4), (1, True),
])
def test_host_rejects_unsafe_timeout_or_connection_limits(tmp_path, timeout, limit):
    with pytest.raises(ValueError):
        make_host(
            tmp_path, socket_timeout_seconds=timeout, max_connections=limit
        )


def test_host_requires_server_owned_authorization_context_resolver(tmp_path):
    with pytest.raises(TypeError, match="trusted owner-session"):
        make_host(tmp_path, owner_context_resolver=None)


def test_plain_tcp_connection_is_closed_when_tls_handshake_fails(tmp_path):
    host = make_host(tmp_path, socket_timeout_seconds=0.2)
    server_side, client_side = socket.socketpair()
    try:
        host.handle_connection(server_side)
        assert server_side.fileno() == -1
    finally:
        client_side.close()


def test_authorization_path_must_be_a_path_not_a_query_string(tmp_path):
    with pytest.raises(ValueError, match="absolute URL path"):
        make_host(tmp_path, authorization_path="/oauth/authorize?owner=spoof")
