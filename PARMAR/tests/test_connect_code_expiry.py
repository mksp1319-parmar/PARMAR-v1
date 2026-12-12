from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier
import base64
import hashlib

import pytest

from PARMAR.connect.oauth import (
    OAuthAuthorizationRequest,
    OAuthClientRegistration,
    OAuthClientRegistry,
)
from PARMAR.connect.sqlite_invitations import (
    AuthorizationCodeAlreadyIssued,
    AuthorizationCodeError,
    SQLiteInvitationRegistry,
)

NOW = datetime(2026, 12, 13, 0, 0, tzinfo=timezone.utc)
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
)


@pytest.fixture
def approved_grant(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "connect-code-expiry.sqlite3")
    invitation = registry.create(
        owner_id="owner-1",
        scopes={"connect.tools.read"},
        now=NOW,
    )
    pending = registry.submit_request(
        invitation_token=invitation.token,
        client_id="expiry-client",
        client_name="Expiry Test Client",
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
    return registry, approved.request_id


def test_expired_issued_code_does_not_block_reissue(approved_grant):
    registry, request_id = approved_grant
    first = registry.issue_authorization_code(
        owner_id="owner-1",
        request_id=request_id,
        authorization_request=AUTHORIZATION,
        clients=CLIENTS,
        ttl_seconds=30,
        now=NOW,
    )
    renewal_time = NOW + timedelta(seconds=31)
    second = registry.issue_authorization_code(
        owner_id="owner-1",
        request_id=request_id,
        authorization_request=AUTHORIZATION,
        clients=CLIENTS,
        ttl_seconds=120,
        now=renewal_time,
    )
    assert second != first

    with registry._connect() as db:
        rows = db.execute(
            "SELECT code_digest, status FROM connect_oauth_codes ORDER BY created_at, code_id"
        ).fetchall()
    assert [row["status"] for row in rows] == ["expired", "issued"]
    assert [row["code_digest"] for row in rows] == [
        hashlib.sha256(first.encode("ascii")).hexdigest(),
        hashlib.sha256(second.encode("ascii")).hexdigest(),
    ]


def test_expired_code_cannot_be_redeemed_after_reissue(approved_grant):
    registry, request_id = approved_grant
    first = registry.issue_authorization_code(
        owner_id="owner-1",
        request_id=request_id,
        authorization_request=AUTHORIZATION,
        clients=CLIENTS,
        ttl_seconds=30,
        now=NOW,
    )
    renewal_time = NOW + timedelta(seconds=31)
    second = registry.issue_authorization_code(
        owner_id="owner-1",
        request_id=request_id,
        authorization_request=AUTHORIZATION,
        clients=CLIENTS,
        ttl_seconds=120,
        now=renewal_time,
    )

    with pytest.raises(AuthorizationCodeError):
        registry.redeem_authorization_code(
            code=first,
            client_id="expiry-client",
            redirect_uri=AUTHORIZATION.redirect_uri,
            code_verifier=VERIFIER,
            now=renewal_time,
        )
    redeemed = registry.redeem_authorization_code(
        code=second,
        client_id="expiry-client",
        redirect_uri=AUTHORIZATION.redirect_uri,
        code_verifier=VERIFIER,
        now=renewal_time,
    )
    assert redeemed.request_id == request_id
    assert redeemed.client_id == "expiry-client"


def test_unexpired_issued_code_still_prevents_second_active_code(approved_grant):
    registry, request_id = approved_grant
    registry.issue_authorization_code(
        owner_id="owner-1",
        request_id=request_id,
        authorization_request=AUTHORIZATION,
        clients=CLIENTS,
        ttl_seconds=120,
        now=NOW,
    )
    with pytest.raises(AuthorizationCodeAlreadyIssued):
        registry.issue_authorization_code(
            owner_id="owner-1",
            request_id=request_id,
            authorization_request=AUTHORIZATION,
            clients=CLIENTS,
            ttl_seconds=120,
            now=NOW + timedelta(seconds=10),
        )


def test_concurrent_redemption_of_same_code_succeeds_exactly_once(approved_grant):
    registry, request_id = approved_grant
    code = registry.issue_authorization_code(
        owner_id="owner-1",
        request_id=request_id,
        authorization_request=AUTHORIZATION,
        clients=CLIENTS,
        ttl_seconds=120,
        now=NOW,
    )
    barrier = Barrier(2)

    def redeem_once():
        barrier.wait(timeout=5)
        try:
            grant = registry.redeem_authorization_code(
                code=code,
                client_id="expiry-client",
                redirect_uri=AUTHORIZATION.redirect_uri,
                code_verifier=VERIFIER,
                now=NOW + timedelta(seconds=1),
            )
            return ("redeemed", grant.request_id)
        except AuthorizationCodeError:
            return ("rejected", None)

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(lambda _index: redeem_once(), range(2)))

    assert sorted(result for result, _request in outcomes) == ["redeemed", "rejected"]
    assert next(request for result, request in outcomes if result == "redeemed") == request_id
