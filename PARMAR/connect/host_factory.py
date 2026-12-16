"""Safe composition factory for the opt-in PARMAR CONNECT HTTPS host.

The factory wires the real PARMAR owner-session resolver into the external
OAuth authorization adapter. It constructs a host object only: it never
creates a socket, binds a port, starts a thread, or activates application
startup.
"""
from __future__ import annotations

import ssl
from collections.abc import Callable

from .discovery import OAuthDiscovery
from .external_http import ConnectExternalHTTPAdapter
from .https_host import ConnectHTTPSHost
from .http import StreamableHTTPTransport
from .oauth_http import OAuthAuthorizationHTTPHandler, OAuthTokenHTTPHandler
from .owner_session import PARMAROwnerSessionResolver
from .oauth import OAuthClientRegistry
from .sqlite_invitations import SQLiteInvitationRegistry


def create_parmar_connect_https_host(
    *,
    tls_context: ssl.SSLContext,
    discovery: OAuthDiscovery,
    token_handler: OAuthTokenHTTPHandler,
    mcp_transport: StreamableHTTPTransport,
    authorization_handler: OAuthAuthorizationHTTPHandler,
    session_manager: object,
    registry: SQLiteInvitationRegistry,
    clients: OAuthClientRegistry,
    socket_timeout_seconds: float = 5.0,
    max_connections: int = 16,
    logger: Callable[[dict[str, object]], None] | None = None,
) -> ConnectHTTPSHost:
    """Compose the HTTPS host, external adapter, and live owner-session bridge.

    The host first completes TLS and creates HostAuthorizationContext. The
    identity pass-through below preserves that exact verified context; the
    adapter then invokes PARMAROwnerSessionResolver to derive the owner and
    unique approved request from the current PARMAR session and consent store.
    """
    if type(discovery) is not OAuthDiscovery:
        raise TypeError("A trusted OAuthDiscovery is required.")
    if type(authorization_handler) is not OAuthAuthorizationHTTPHandler:
        raise TypeError("A configured OAuthAuthorizationHTTPHandler is required.")
    if type(clients) is not OAuthClientRegistry:
        raise TypeError("A static OAuthClientRegistry is required.")
    if type(registry) is not SQLiteInvitationRegistry:
        raise TypeError("A trusted SQLiteInvitationRegistry is required.")

    from urllib.parse import urlsplit

    authorization_path = urlsplit(discovery.authorization_endpoint).path
    owner_session_resolver = PARMAROwnerSessionResolver(
        session_manager=session_manager,
        registry=registry,
        clients=clients,
        authorization_path=authorization_path,
    )
    adapter = ConnectExternalHTTPAdapter(
        discovery=discovery,
        token_handler=token_handler,
        mcp_transport=mcp_transport,
        authorization_handler=authorization_handler,
        authorization_context_resolver=owner_session_resolver,
    )
    return ConnectHTTPSHost(
        tls_context=tls_context,
        adapter=adapter,
        authorization_path=authorization_path,
        # HTTPS host invokes this only after TLS verification. Preserve the
        # HostAuthorizationContext for the adapter's trusted resolver.
        owner_context_resolver=lambda context: context,
        socket_timeout_seconds=socket_timeout_seconds,
        max_connections=max_connections,
        logger=logger,
    )
