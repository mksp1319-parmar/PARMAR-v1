import base64
import hashlib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest

from PARMAR.connect.invitations import InvitationAlreadyUsed
from PARMAR.connect.oauth import (
    OAuthAuthorizationRequest,
    OAuthClientRegistration,
    OAuthClientRegistry,
    validate_authorization_request,
)
from PARMAR.connect.sqlite_invitations import (
    AuthorizationCodeAlreadyIssued,
    AuthorizationCodeError,
    SQLiteInvitationRegistry,
)

NOW = datetime(2026, 12, 12, 0, 0, tzinfo=timezone.utc)
VERIFIER = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
CHALLENGE = base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).rstrip(b"=").decode()
CLIENT = OAuthClientRegistration(
    client_id="trusted-mcp-client",
    redirect_uris=("https://client.example/callback",),
    allowed_scopes=frozenset({"connect.tools.read"}),
)
CLIENTS = OAuthClientRegistry((CLIENT,))


@pytest.fixture
def registry(tmp_path):
    return SQLiteInvitationRegistry(tmp_path / "connect.sqlite3")


def approved_request(registry):
    invitation = registry.create(
        owner_id="owner-1",
        scopes={"connect.tools.read"},
        now=NOW,
    )
    pending = registry.submit_request(
        invitation_token=invitation.token,
        client_id=CLIENT.client_id,
        client_name="Trusted MCP Client",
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
    return approved


def authorization_request():
    return validate_authorization_request({
        "response_type": "code",
        "client_id": CLIENT.client_id,
        "redirect_uri": CLIENT.redirect_uris[0],
        "scope": "connect.tools.read",
        "state": "state-value-with-adequate-entropy",
        "code_challenge": CHALLENGE,
        "code_challenge_method": "S256",
        "resource": "https://parmar.example/mcp",
    }, clients=CLIENTS)


def issue(registry, request):
    return registry.issue_authorization_code(
        owner_id="owner-1",
        request_id=request.request_id,
        authorization_request=authorization_request(),
        clients=CLIENTS,
        now=NOW,
    )


def redeem(registry, code, **overrides):
    values = {
        "code": code,
        "client_id": CLIENT.client_id,
        "redirect_uri": CLIENT.redirect_uris[0],
        "code_verifier": VERIFIER,
        "resource": "https://parmar.example/mcp",
        "now": NOW + timedelta(seconds=1),
    }
    values.update(overrides)
    return registry.redeem_authorization_code(**values)


def test_code_can_only_be_issued_after_explicit_owner_approval(registry):
    invitation = registry.create(owner_id="owner-1", scopes={"connect.tools.read"}, now=NOW)
    pending = registry.submit_request(
        invitation_token=invitation.token,
        client_id=CLIENT.client_id,
        client_name="Trusted MCP Client",
        requested_scopes={"connect.tools.read"},
        now=NOW,
    )
    with pytest.raises(AuthorizationCodeError):
        registry.issue_authorization_code(
            owner_id="owner-1",
            request_id=pending.request_id,
            authorization_request=authorization_request(),
            clients=CLIENTS,
            now=NOW,
        )


def test_issued_code_stores_only_digest_and_is_bound_to_approved_grant(registry):
    approved = approved_request(registry)
    code = issue(registry, approved)
    with registry._connect() as db:
        row = db.execute("SELECT * FROM connect_oauth_codes").fetchone()
    assert row["code_digest"] == hashlib.sha256(code.encode()).hexdigest()
    assert code not in repr(dict(row))
    assert row["client_id"] == CLIENT.client_id
    assert row["request_id"] == approved.request_id
    assert row["resource"] == "https://parmar.example/mcp"
    assert row["status"] == "issued"


def test_code_issuance_rejects_forged_unregistered_redirect_object(registry):
    approved = approved_request(registry)
    forged = OAuthAuthorizationRequest(
        client_id=CLIENT.client_id,
        redirect_uri="https://attacker.example/callback",
        scopes=frozenset({"connect.tools.read"}),
        state="state-value-with-adequate-entropy",
        code_challenge=CHALLENGE,
        resource="https://parmar.example/mcp",
    )
    with pytest.raises(AuthorizationCodeError):
        registry.issue_authorization_code(
            owner_id="owner-1",
            request_id=approved.request_id,
            authorization_request=forged,
            clients=CLIENTS,
            now=NOW,
        )


def test_active_code_cannot_be_issued_twice_for_same_consent(registry):
    approved = approved_request(registry)
    issue(registry, approved)
    with pytest.raises(AuthorizationCodeAlreadyIssued):
        issue(registry, approved)


@pytest.mark.parametrize("field,value", [
    ("client_id", "attacker-client"),
    ("redirect_uri", "https://attacker.example/callback"),
    ("code_verifier", "incorrect-verifier-that-is-long-enough-to-pass-shape-check"),
])
def test_wrong_client_redirect_or_pkce_does_not_redeem_code(registry, field, value):
    approved = approved_request(registry)
    code = issue(registry, approved)
    with pytest.raises(AuthorizationCodeError):
        redeem(registry, code, **{field: value})
    grant = redeem(registry, code)
    assert grant.client_id == CLIENT.client_id


def test_code_redemption_requires_exact_protected_resource(registry):
    approved = approved_request(registry)
    code = issue(registry, approved)
    with pytest.raises(AuthorizationCodeError, match="protected-resource mismatch"):
        redeem(registry, code, resource="https://attacker.example/mcp")
    grant = redeem(registry, code)
    assert grant.request_id == approved.request_id


def test_legacy_unbound_issued_codes_are_revoked_on_reopen(registry, tmp_path):
    approved = approved_request(registry)
    code = issue(registry, approved)
    with registry._connect() as db:
        db.execute("UPDATE connect_oauth_codes SET resource=NULL WHERE code_digest=?",
                   (hashlib.sha256(code.encode()).hexdigest(),))
    reopened = SQLiteInvitationRegistry(registry.database_path)
    with reopened._connect() as db:
        row = db.execute("SELECT status FROM connect_oauth_codes").fetchone()
    assert row["status"] == "revoked"


def test_successful_redemption_is_single_use_and_returns_only_grant_context(registry):
    approved = approved_request(registry)
    code = issue(registry, approved)
    grant = redeem(registry, code)
    assert grant.request_id == approved.request_id
    assert grant.owner_id == "owner-1"
    assert grant.scopes == frozenset({"connect.tools.read"})
    assert not hasattr(grant, "access_token")
    with pytest.raises(AuthorizationCodeError):
        redeem(registry, code)
    with registry._connect() as db:
        row = db.execute("SELECT status FROM connect_oauth_codes").fetchone()
    assert row["status"] == "consumed"


def test_code_expiry_is_persisted(registry):
    approved = approved_request(registry)
    code = issue(registry, approved)
    with pytest.raises(AuthorizationCodeError, match="expired"):
        redeem(registry, code, now=NOW + timedelta(seconds=120))
    with registry._connect() as db:
        row = db.execute("SELECT status FROM connect_oauth_codes").fetchone()
    assert row["status"] == "expired"


def test_wrong_owner_cannot_issue_code(registry):
    approved = approved_request(registry)
    with pytest.raises(AuthorizationCodeError):
        registry.issue_authorization_code(
            owner_id="another-owner",
            request_id=approved.request_id,
            authorization_request=authorization_request(),
            clients=CLIENTS,
            now=NOW,
        )


def test_parallel_code_redemption_has_exactly_one_winner(registry):
    approved = approved_request(registry)
    code = issue(registry, approved)

    def attempt():
        try:
            return redeem(registry, code).request_id
        except AuthorizationCodeError:
            return "rejected"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: attempt(), range(2)))
    assert sum(result != "rejected" for result in results) == 1
