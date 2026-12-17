"""Safe composition factory for the opt-in PARMAR CONNECT HTTPS host.

The factory wires owner-session authorization and, when explicitly supplied,
direct mutual-TLS client authentication for invitation redemption. It
constructs a host object only: it never creates a socket, binds a port, starts
a thread, or activates application startup.
"""
from __future__ import annotations

import ssl
from collections.abc import Callable
from urllib.parse import urlsplit

from .client_auth import MutualTLSClientIdentityResolver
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
    client_identity_resolver: MutualTLSClientIdentityResolver | None = None,
    socket_timeout_seconds: float = 5.0,
    max_connections: int = 16,
    logger: Callable[[dict[str, object]], None] | None = None,
) -> ConnectHTTPSHost:
    """Compose the HTTPS host, owner-session bridge, and optional mTLS redemption.

    The host first completes TLS and creates HostAuthorizationContext. The
    identity pass-through preserves that exact verified context; the adapter
    then invokes PARMAROwnerSessionResolver to derive the owner and unique
    approved request from the current PARMAR session and consent store.

    Invitation redemption is opt-in. When configured, the resolver must bind
    the direct TLS peer certificate to a registered client identity. The
    caller remains responsible for loading the intended client CA trust roots
    into the server SSLContext before constructing this host.
    """
    if type(tls_context) is not ssl.SSLContext or tls_context.protocol != ssl.PROTOCOL_TLS_SERVER:
        raise TypeError("A server-side SSLContext is required.")
    if type(discovery) is not OAuthDiscovery:
        raise TypeError("A trusted OAuthDiscovery is required.")
    if type(authorization_handler) is not OAuthAuthorizationHTTPHandler:
        raise TypeError("A configured OAuthAuthorizationHTTPHandler is required.")
    if type(clients) is not OAuthClientRegistry:
        raise TypeError("A static OAuthClientRegistry is required.")
    if type(registry) is not SQLiteInvitationRegistry:
        raise TypeError("A trusted SQLiteInvitationRegistry is required.")
    if client_identity_resolver is not None:
        if type(client_identity_resolver) is not MutualTLSClientIdentityResolver:
            raise TypeError("A MutualTLSClientIdentityResolver is required for redemption.")
        if tls_context.verify_mode != ssl.CERT_REQUIRED:
            raise ValueError("mTLS redemption requires TLS client-certificate verification.")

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
        redemption_registry=registry if client_identity_resolver is not None else None,
        client_identity_resolver=client_identity_resolver,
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
