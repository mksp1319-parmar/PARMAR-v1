from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier
import base64
import hashlib

import pytest

from PARMAR.connect.oauth import OAuthAuthorizationRequest, OAuthClientRegistration, OAuthClientRegistry
from PARMAR.connect.sqlite_invitations import AuthorizationCodeError, SQLiteInvitationRegistry

NOW = datetime(2026, 12, 13, 0, 0, tzinfo=timezone.utc)
VERIFIER = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
CHALLENGE = base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode("ascii")).digest()).rstrip(b"=").decode("ascii")
ISSUER = "https://parmar.example"
RESOURCE = "https://parmar.example/mcp"
CLIENTS = OAuthClientRegistry((OAuthClientRegistration(
    client_id="rotation-client",
    redirect_uris=("https://client.example/callback",),
    allowed_scopes=frozenset({"connect.tools.read"}),
),))
AUTHORIZATION = OAuthAuthorizationRequest(
    client_id="rotation-client",
    redirect_uri="https://client.example/callback",
    scopes=frozenset({"connect.tools.read"}),
    state="rotation-state-with-adequate-entropy",
    code_challenge=CHALLENGE,
    resource=RESOURCE,
)


@pytest.fixture
def token_grant(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "connect-token-rotation.sqlite3")
    invitation = registry.create(owner_id="owner-1", scopes={"connect.tools.read"}, now=NOW)
    pending = registry.submit_request(
        invitation_token=invitation.token,
        client_id="rotation-client",
        client_name="Rotation Test Client",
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
        now=NOW,
    )
    tokens = registry.exchange_authorization_code(
        code=code,
        client_id="rotation-client",
        redirect_uri=AUTHORIZATION.redirect_uri,
        code_verifier=VERIFIER,
        issuer=ISSUER,
        resource=RESOURCE,
        now=NOW,
    )
    with registry._connect() as db:
        family_id = db.execute("SELECT family_id FROM connect_oauth_families").fetchone()["family_id"]
    return registry, family_id, tokens


def test_access_token_is_rejected_at_exact_expiry_boundary(token_grant):
    registry, _family_id, tokens = token_grant
    boundary = NOW + timedelta(seconds=tokens["expires_in"])
    assert registry.resolve_access_token(
        access_token=tokens["access_token"], issuer=ISSUER, resource=RESOURCE,
        now=boundary - timedelta(microseconds=1),
    ) is not None
    assert registry.resolve_access_token(
        access_token=tokens["access_token"], issuer=ISSUER, resource=RESOURCE,
        now=boundary,
    ) is None


def test_refresh_replay_revokes_family_and_every_descendant(token_grant):
    registry, family_id, tokens = token_grant
    rotated = registry.rotate_refresh_token(
        refresh_token=tokens["refresh_token"], client_id="rotation-client",
        issuer=ISSUER, resource=RESOURCE, now=NOW + timedelta(seconds=1),
    )
    with pytest.raises(AuthorizationCodeError, match="reuse"):
        registry.rotate_refresh_token(
            refresh_token=tokens["refresh_token"], client_id="rotation-client",
            issuer=ISSUER, resource=RESOURCE, now=NOW + timedelta(seconds=2),
        )
    assert registry.resolve_access_token(
        access_token=rotated["access_token"], issuer=ISSUER, resource=RESOURCE,
        now=NOW + timedelta(seconds=2),
    ) is None
    with registry._connect() as db:
        family = db.execute(
            "SELECT status FROM connect_oauth_families WHERE family_id=?", (family_id,)
        ).fetchone()
        access = db.execute(
            "SELECT DISTINCT status FROM connect_oauth_access_tokens WHERE family_id=?", (family_id,)
        ).fetchall()
        refresh = db.execute(
            "SELECT DISTINCT status FROM connect_oauth_refresh_tokens WHERE family_id=?", (family_id,)
        ).fetchall()
    assert family["status"] == "revoked"
    assert {row["status"] for row in access} == {"revoked"}
    assert {row["status"] for row in refresh} == {"revoked"}


def test_concurrent_refresh_rotation_allows_one_rotation_then_replay_revokes_family(token_grant):
    registry, family_id, tokens = token_grant
    barrier = Barrier(2)

    def rotate_once():
        barrier.wait(timeout=5)
        try:
            result = registry.rotate_refresh_token(
                refresh_token=tokens["refresh_token"], client_id="rotation-client",
                issuer=ISSUER, resource=RESOURCE, now=NOW + timedelta(seconds=1),
            )
            return ("rotated", result)
        except AuthorizationCodeError:
            return ("rejected", None)

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(lambda _index: rotate_once(), range(2)))

    assert sorted(result for result, _value in outcomes) == ["rejected", "rotated"]
    rotated = next(value for result, value in outcomes if result == "rotated")
    # Reuse detection is deliberately family-wide: the losing concurrent replay
    # invalidates the token returned by the winning rotation.
    assert registry.resolve_access_token(
        access_token=rotated["access_token"], issuer=ISSUER, resource=RESOURCE,
        now=NOW + timedelta(seconds=2),
    ) is None
    with registry._connect() as db:
        assert db.execute(
            "SELECT status FROM connect_oauth_families WHERE family_id=?", (family_id,)
        ).fetchone()["status"] == "revoked"


def test_family_expiry_marks_all_active_refresh_tokens_expired(token_grant):
    registry, family_id, tokens = token_grant
    with registry._connect() as db:
        db.execute(
            "UPDATE connect_oauth_families SET expires_at=? WHERE family_id=?",
            ((NOW + timedelta(seconds=5)).isoformat(), family_id),
        )
        db.execute(
            "UPDATE connect_oauth_refresh_tokens SET expires_at=? WHERE family_id=?",
            ((NOW + timedelta(seconds=5)).isoformat(), family_id),
        )
        db.commit()
    with pytest.raises(AuthorizationCodeError, match="expired"):
        registry.rotate_refresh_token(
            refresh_token=tokens["refresh_token"], client_id="rotation-client",
            issuer=ISSUER, resource=RESOURCE, now=NOW + timedelta(seconds=5),
        )
    with registry._connect() as db:
        statuses = db.execute(
            "SELECT DISTINCT status FROM connect_oauth_refresh_tokens WHERE family_id=?",
            (family_id,),
        ).fetchall()
    assert {row["status"] for row in statuses} == {"expired"}
