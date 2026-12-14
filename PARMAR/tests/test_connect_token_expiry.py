from datetime import datetime, timedelta, timezone
import base64
import hashlib

import pytest

from PARMAR.connect.oauth import (
    OAuthAuthorizationRequest,
    OAuthClientRegistration,
    OAuthClientRegistry,
)
from PARMAR.connect.sqlite_invitations import (
    AuthorizationCodeError,
    SQLiteInvitationRegistry,
)
from PARMAR.connect.tokens import SQLiteAccessTokenResolver

NOW = datetime(2026, 12, 13, 0, 0, tzinfo=timezone.utc)
ISSUER = "https://parmar.example"
RESOURCE = "https://parmar.example/mcp"
VERIFIER = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
CHALLENGE = base64.urlsafe_b64encode(
    hashlib.sha256(VERIFIER.encode("ascii")).digest()
).rstrip(b"=").decode("ascii")
CLIENTS = OAuthClientRegistry((OAuthClientRegistration(
    client_id="expiry-client",
    redirect_uris=("https://client.example/callback",),
    allowed_scopes=frozenset({"connect.tools.read"}),
),))
AUTHORIZATION = OAuthAuthorizationRequest(
    client_id="expiry-client",
    redirect_uri="https://client.example/callback",
    scopes=frozenset({"connect.tools.read"}),
    state="state-value-with-adequate-entropy",
    code_challenge=CHALLENGE,
    resource=RESOURCE,
)


def create_token_family(tmp_path, *, refresh_ttl_seconds=3600):
    registry = SQLiteInvitationRegistry(tmp_path / "connect-token-expiry.sqlite3")
    invitation = registry.create(
        owner_id="owner-1", scopes={"connect.tools.read"}, now=NOW
    )
    pending = registry.submit_request(
        invitation_token=invitation.token,
        client_id="expiry-client",
        client_name="Expiry Client",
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
    code = registry.issue_authorization_code(
        owner_id="owner-1",
        request_id=approved.request_id,
        authorization_request=AUTHORIZATION,
        clients=CLIENTS,
        ttl_seconds=120,
        now=NOW,
    )
    tokens = registry.exchange_authorization_code(
        code=code,
        client_id="expiry-client",
        redirect_uri=AUTHORIZATION.redirect_uri,
        code_verifier=VERIFIER,
        issuer=ISSUER,
        resource=RESOURCE,
        access_ttl_seconds=900,
        refresh_ttl_seconds=refresh_ttl_seconds,
        now=NOW,
    )
    resolver = SQLiteAccessTokenResolver(
        registry=registry, clients=CLIENTS, issuer=ISSUER, resource=RESOURCE
    )
    return registry, resolver, tokens


def test_access_token_is_rejected_at_exact_expiry(tmp_path):
    registry, resolver, tokens = create_token_family(tmp_path)
    assert resolver.resolve(tokens["access_token"], now=NOW + timedelta(seconds=899))
    assert resolver.resolve(tokens["access_token"], now=NOW + timedelta(seconds=900)) is None


def test_refresh_rotation_caps_access_lifetime_to_family_expiry(tmp_path):
    registry, resolver, tokens = create_token_family(tmp_path)
    rotated_at = NOW + timedelta(seconds=3500)
    rotated = registry.rotate_refresh_token(
        refresh_token=tokens["refresh_token"],
        client_id="expiry-client",
        issuer=ISSUER,
        resource=RESOURCE,
        access_ttl_seconds=900,
        now=rotated_at,
    )
    assert rotated["expires_in"] == 100
    assert resolver.resolve(
        rotated["access_token"], now=rotated_at + timedelta(seconds=99)
    ) is not None
    assert resolver.resolve(
        rotated["access_token"], now=rotated_at + timedelta(seconds=100)
    ) is None


def test_family_expiry_marks_all_active_refresh_descendants_expired(tmp_path):
    registry, resolver, tokens = create_token_family(tmp_path)
    rotated_at = NOW + timedelta(seconds=3500)
    rotated = registry.rotate_refresh_token(
        refresh_token=tokens["refresh_token"],
        client_id="expiry-client",
        issuer=ISSUER,
        resource=RESOURCE,
        access_ttl_seconds=900,
        now=rotated_at,
    )
    family_expiry = NOW + timedelta(seconds=3600)
    with pytest.raises(AuthorizationCodeError):
        registry.rotate_refresh_token(
            refresh_token=rotated["refresh_token"],
            client_id="expiry-client",
            issuer=ISSUER,
            resource=RESOURCE,
            access_ttl_seconds=900,
            now=family_expiry,
        )
    with registry._connect() as db:
        rows = db.execute(
            "SELECT status FROM connect_oauth_refresh_tokens ORDER BY created_at"
        ).fetchall()
        active = db.execute(
            "SELECT COUNT(*) AS count FROM connect_oauth_refresh_tokens WHERE status='active'"
        ).fetchone()["count"]
    assert [row["status"] for row in rows] == ["used", "expired"]
    assert active == 0
    assert resolver.resolve(
        rotated["access_token"], now=family_expiry
    ) is None


def test_refresh_rotation_refuses_less_than_minimum_access_lifetime(tmp_path):
    registry, _resolver, tokens = create_token_family(tmp_path)
    with pytest.raises(AuthorizationCodeError):
        registry.rotate_refresh_token(
            refresh_token=tokens["refresh_token"],
            client_id="expiry-client",
            issuer=ISSUER,
            resource=RESOURCE,
            access_ttl_seconds=900,
            now=NOW + timedelta(seconds=3541),
        )
    with registry._connect() as db:
        active = db.execute(
            "SELECT COUNT(*) AS count FROM connect_oauth_refresh_tokens WHERE status='active'"
        ).fetchone()["count"]
    assert active == 0
