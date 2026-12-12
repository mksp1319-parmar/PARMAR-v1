"""PARMAR CONNECT protocol, transport, invitation, OAuth, and storage foundations."""
from .compatibility import ClientCompatibility, ClientCompatibilityError, ClientCompatibilityRegistry
from .client_auth import (
    MTLSClientRegistry,
    MutualTLSClientIdentityResolver,
    VerifiedClientIdentity,
)
from .discovery import OAuthDiscovery, OAuthDiscoveryDocument, OAuthDiscoveryError
from .http import HTTPResponse, StreamableHTTPTransport
from .external_http import ConnectExternalHTTPAdapter
from .invitation_links import build_invitation_url, extract_invitation_token_from_fragment
from .invitations import (
    ConnectionRequest,
    CreatedInvitation,
    InvitationAlreadyUsed,
    InvitationError,
    InvitationExpired,
    InvitationNotFound,
    InvitationRegistry,
    InvalidInvitation,
)
from .mtls_registry import (AuditAnchor, AuditAnchorStore, AuditAnchorVerification, MTLSAuditCheckpoint, MTLSAuditEvent, MTLSCertificateRecord, MTLSIncidentRecord, SQLiteMTLSClientRegistry)
from .mcp import AuthorizationContext, MCPProtocolError, PARMARMCPServer
from .oauth_http import OAuthAuthorizationHTTPHandler, OAuthTokenHTTPHandler
from .oauth import (
    OAuthAuthorizationError,
    OAuthAuthorizationRequest,
    OAuthClientRegistration,
    OAuthClientRegistry,
    validate_authorization_request,
    verify_pkce_s256,
)
from .remote_audit import (
    AuditDeliveryRecord,
    RemoteAuditAnchorStore,
    RemoteAuditDeliveryFailed,
    RemoteAuditDeliveryPending,
    RemoteAuditTransportError,
    RemoteHTTPResponse,
    RemoteAuditRetryScheduler,
    RemoteAuditSchedulerResult,
    StandardLibraryHTTPSAuditTransport,
    RetryPolicy,
)
from .protocol import (
    PROTOCOL_VERSION,
    ProtocolValidationError,
    canonical_json,
    validate_request,
    validate_response,
)
from .tokens import OAuthTokenEndpoint, OAuthTokenEndpointResponse, SQLiteAccessTokenResolver
from .sqlite_invitations import (
    AuthorizationCodeAlreadyIssued,
    AuthorizationCodeError,
    RedeemedAuthorizationCode,
    SQLiteInvitationRegistry,
)

__all__ = [
    "AuditAnchor",
    "AuditAnchorStore",
    "AuditAnchorVerification",
    "AuditDeliveryRecord",
    "AuthorizationContext",
    "AuthorizationCodeAlreadyIssued",
    "AuthorizationCodeError",
    "ClientCompatibility",
    "ClientCompatibilityError",
    "ClientCompatibilityRegistry",
    "ConnectionRequest",
    "ConnectExternalHTTPAdapter",
    "CreatedInvitation",
    "HTTPResponse",
    "InvitationAlreadyUsed",
    "InvitationError",
    "InvitationExpired",
    "InvitationNotFound",
    "InvitationRegistry",
    "InvalidInvitation",
    "MCPProtocolError",
    "MTLSAuditCheckpoint",
    "MTLSAuditEvent",
    "MTLSCertificateRecord",
    "MTLSIncidentRecord",
    "SQLiteMTLSClientRegistry",
    "MTLSClientRegistry",
    "MutualTLSClientIdentityResolver",
    "OAuthAuthorizationError",
    "OAuthDiscovery",
    "OAuthDiscoveryDocument",
    "OAuthDiscoveryError",
    "OAuthAuthorizationRequest",
    "OAuthClientRegistration",
    "OAuthClientRegistry",
    "OAuthAuthorizationHTTPHandler",
    "OAuthTokenHTTPHandler",
    "OAuthTokenEndpoint",
    "OAuthTokenEndpointResponse",
    "PARMARMCPServer",
    "PROTOCOL_VERSION",
    "RedeemedAuthorizationCode",
    "RemoteAuditAnchorStore",
    "RemoteAuditDeliveryFailed",
    "RemoteAuditDeliveryPending",
    "RemoteAuditTransportError",
    "RemoteHTTPResponse",
    "RemoteAuditRetryScheduler",
    "RemoteAuditSchedulerResult",
    "StandardLibraryHTTPSAuditTransport",
    "RetryPolicy",
    "ProtocolValidationError",
    "SQLiteAccessTokenResolver",
    "SQLiteInvitationRegistry",
    "StreamableHTTPTransport",
    "VerifiedClientIdentity",
    "build_invitation_url",
    "canonical_json",
    "extract_invitation_token_from_fragment",
    "validate_request",
    "validate_response",
    "validate_authorization_request",
    "verify_pkce_s256",
]
