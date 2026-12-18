import base64
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import hashlib
import hmac
import json
from datetime import datetime, timedelta, timezone

import pytest

from PARMAR.connect.http import StreamableHTTPTransport
from PARMAR.connect.mcp import MCP_PROTOCOL_VERSION
from PARMAR.connect.invitations import InvitationNotFound
from PARMAR.connect.oauth import (
    OAuthClientRegistration,
    OAuthClientRegistry,
    validate_authorization_request,
)
from PARMAR.connect.sqlite_invitations import AuthorizationCodeError, SQLiteInvitationRegistry
from PARMAR.connect.tokens import OAuthTokenEndpoint, SQLiteAccessTokenResolver

NOW = datetime(2026, 12, 18, 0, 0, tzinfo=timezone.utc)
RESOURCE = "https://parmar.example/mcp"
ISSUER = "https://parmar.example"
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


@pytest.fixture
def endpoint(registry):
    return OAuthTokenEndpoint(
        registry=registry,
        clients=CLIENTS,
        issuer=ISSUER,
        resource=RESOURCE,
        access_ttl_seconds=900,
        refresh_ttl_seconds=3600,
    )


def approved_request(registry):
    invitation = registry.create(owner_id="owner-1", scopes={"connect.tools.read"}, now=NOW)
    pending = registry.submit_request(
        invitation_token=invitation.token,
        client_id=CLIENT.client_id,
        client_name="Trusted MCP Client",
        requested_scopes={"connect.tools.read"},
        now=NOW,
    )
    return registry.decide(
        owner_id="owner-1",
        request_id=pending.request_id,
        decision="accept",
        approved_scopes={"connect.tools.read"},
        now=NOW,
    )


def issue_code(registry):
    approved = approved_request(registry)
    request = validate_authorization_request({
        "response_type": "code",
        "client_id": CLIENT.client_id,
        "redirect_uri": CLIENT.redirect_uris[0],
        "scope": "connect.tools.read",
        "state": "state-value-with-adequate-entropy",
        "code_challenge": CHALLENGE,
        "code_challenge_method": "S256",
        "resource": RESOURCE,
    }, clients=CLIENTS)
    code = registry.issue_authorization_code(
        owner_id="owner-1",
        request_id=approved.request_id,
        authorization_request=request,
        clients=CLIENTS,
        now=NOW,
    )
    return code


def code_form(code):
    return {
        "grant_type": "authorization_code",
        "client_id": CLIENT.client_id,
        "code": code,
        "redirect_uri": CLIENT.redirect_uris[0],
        "code_verifier": VERIFIER,
        "resource": RESOURCE,
    }


def test_authorization_code_exchange_issues_opaque_resource_bound_tokens(registry, endpoint):
    code = issue_code(registry)
    response = endpoint.handle(code_form(code), now=NOW + timedelta(seconds=1))
    assert response.status_code == 200
    body = dict(response.body)
    assert body["token_type"] == "Bearer"
    assert body["expires_in"] == 900
    assert body["resource"] == RESOURCE
    assert body["scope"] == "connect.tools.read"
    assert len(body["access_token"]) >= 40
    assert len(body["refresh_token"]) >= 60
    resolved = registry.resolve_access_token(
        access_token=body["access_token"],
        issuer=ISSUER,
        resource=RESOURCE,
        now=NOW + timedelta(seconds=2),
    )
    assert resolved["owner_id"] == "owner-1"
    assert resolved["client_id"] == CLIENT.client_id
    assert resolved["scopes"] == frozenset({"connect.tools.read"})
    assert registry.resolve_access_token(
        access_token=body["access_token"],
        issuer=ISSUER,
        resource="https://other.example/mcp",
        now=NOW + timedelta(seconds=2),
    ) is None
    assert registry.resolve_access_token(
        access_token=body["access_token"],
        issuer="https://attacker.example",
        resource=RESOURCE,
        now=NOW + timedelta(seconds=2),
    ) is None


def test_authorization_code_exchange_rolls_back_all_records_on_token_insert_failure(registry):
    code = issue_code(registry)
    with registry._connect() as db:
        db.execute("""
            CREATE TRIGGER fail_connect_refresh_insert
            BEFORE INSERT ON connect_oauth_refresh_tokens
            BEGIN
                SELECT RAISE(ABORT, 'injected refresh-token insert failure');
            END
        """)

    with pytest.raises(sqlite3.IntegrityError, match="injected refresh-token insert failure"):
        registry.exchange_authorization_code(
            code=code,
            client_id=CLIENT.client_id,
            redirect_uri=CLIENT.redirect_uris[0],
            code_verifier=VERIFIER,
            issuer=ISSUER,
            resource=RESOURCE,
            now=NOW + timedelta(seconds=1),
        )

    with registry._connect() as db:
        assert db.execute(
            "SELECT status FROM connect_oauth_codes"
        ).fetchone()["status"] == "issued"
        assert db.execute("SELECT COUNT(*) FROM connect_oauth_families").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM connect_oauth_access_tokens").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM connect_oauth_refresh_tokens").fetchone()[0] == 0
        db.execute("DROP TRIGGER fail_connect_refresh_insert")

    retry = registry.exchange_authorization_code(
        code=code,
        client_id=CLIENT.client_id,
        redirect_uri=CLIENT.redirect_uris[0],
        code_verifier=VERIFIER,
        issuer=ISSUER,
        resource=RESOURCE,
        now=NOW + timedelta(seconds=2),
    )
    assert retry["access_token"]
    assert retry["refresh_token"]
    with registry._connect() as db:
        assert db.execute(
            "SELECT status FROM connect_oauth_codes"
        ).fetchone()["status"] == "consumed"
        assert db.execute("SELECT COUNT(*) FROM connect_oauth_families").fetchone()[0] == 1
        assert db.execute("SELECT COUNT(*) FROM connect_oauth_access_tokens").fetchone()[0] == 1
        assert db.execute("SELECT COUNT(*) FROM connect_oauth_refresh_tokens").fetchone()[0] == 1


def test_only_token_digests_are_persisted(registry, endpoint):
    response = endpoint.handle(code_form(issue_code(registry)), now=NOW + timedelta(seconds=1))
    access = response.body["access_token"]
    refresh = response.body["refresh_token"]
    with registry._connect() as db:
        access_row = db.execute("SELECT * FROM connect_oauth_access_tokens").fetchone()
        refresh_row = db.execute("SELECT * FROM connect_oauth_refresh_tokens").fetchone()
    assert access not in repr(dict(access_row))
    assert refresh not in repr(dict(refresh_row))
    assert access_row["token_digest"] == hashlib.sha256(access.encode()).hexdigest()
    assert refresh_row["token_digest"] == hashlib.sha256(refresh.encode()).hexdigest()



def test_token_resolver_rejects_persisted_scope_outside_client_allowlist(
    registry, endpoint,
):
    issued = endpoint.handle(
        code_form(issue_code(registry)), now=NOW + timedelta(seconds=1)
    )
    assert issued.status_code == 200
    access = issued.body["access_token"]

    # The token resolver must not trust scope data merely because it is
    # present in the persisted grant: it must remain within the registered
    # client's independently configured allowlist.
    with registry._connect() as db:
        db.execute(
            "UPDATE connect_oauth_families SET scopes_json=?",
            (json.dumps(["profile.read"]),),
        )

    resolver = SQLiteAccessTokenResolver(
        registry=registry, clients=CLIENTS, issuer=ISSUER, resource=RESOURCE,
        clock=lambda: NOW + timedelta(seconds=2),
    )
    assert resolver.resolve(access) is None




@pytest.mark.parametrize("stored_scopes", [
    None,
    7,
    "connect.tools.read",
    ["connect.tools.read", "connect.tools.read"],
    [""],
    [{}],
])
def test_token_resolver_rejects_malformed_persisted_scope_records(
    registry, endpoint, stored_scopes,
):
    issued = endpoint.handle(
        code_form(issue_code(registry)), now=NOW + timedelta(seconds=1)
    )
    assert issued.status_code == 200
    with registry._connect() as db:
        db.execute(
            "UPDATE connect_oauth_families SET scopes_json=?",
            (json.dumps(stored_scopes),),
        )
    resolver = SQLiteAccessTokenResolver(
        registry=registry, clients=CLIENTS, issuer=ISSUER, resource=RESOURCE,
        clock=lambda: NOW + timedelta(seconds=2),
    )
    assert resolver.resolve(issued.body["access_token"]) is None



def test_code_replay_does_not_issue_second_token_pair(endpoint, registry):
    code = issue_code(registry)
    first = endpoint.handle(code_form(code), now=NOW + timedelta(seconds=1))
    second = endpoint.handle(code_form(code), now=NOW + timedelta(seconds=2))
    assert first.status_code == 200
    assert second.status_code == 400
    assert second.body["error"] == "invalid_grant"


def test_authorization_code_failed_binding_and_pkce_attempts_do_not_consume_code(endpoint, registry):
    code = issue_code(registry)

    wrong_redirect = endpoint.handle({
        **code_form(code), "redirect_uri": "https://attacker.example/callback",
    }, now=NOW + timedelta(seconds=1))
    assert wrong_redirect.status_code == 400
    assert wrong_redirect.body["error"] == "invalid_grant"

    wrong_verifier = endpoint.handle({
        **code_form(code), "code_verifier": VERIFIER + "x",
    }, now=NOW + timedelta(seconds=2))
    assert wrong_verifier.status_code == 400
    assert wrong_verifier.body["error"] == "invalid_grant"

    with registry._connect() as db:
        assert db.execute(
            "SELECT status FROM connect_oauth_codes"
        ).fetchone()["status"] == "issued"

    valid = endpoint.handle(code_form(code), now=NOW + timedelta(seconds=3))
    assert valid.status_code == 200
    with registry._connect() as db:
        assert db.execute(
            "SELECT status FROM connect_oauth_codes"
        ).fetchone()["status"] == "consumed"


def test_authorization_code_expiry_is_enforced_at_exact_boundary(endpoint, registry):
    code = issue_code(registry)
    expired = endpoint.handle(code_form(code), now=NOW + timedelta(seconds=120))
    assert expired.status_code == 400
    assert expired.body["error"] == "invalid_grant"
    with registry._connect() as db:
        assert db.execute(
            "SELECT status FROM connect_oauth_codes"
        ).fetchone()["status"] == "expired"

    replay = endpoint.handle(code_form(code), now=NOW + timedelta(seconds=121))
    assert replay.status_code == 400
    assert replay.body["error"] == "invalid_grant"


def test_authorization_code_rejects_malformed_persisted_scopes_without_consuming_code(registry, endpoint):
    code = issue_code(registry)
    with registry._connect() as db:
        db.execute("UPDATE connect_oauth_codes SET scopes_json=?", ("{",))

    response = endpoint.handle(code_form(code), now=NOW + timedelta(seconds=1))
    assert response.status_code == 400
    assert response.body["error"] == "invalid_grant"
    with registry._connect() as db:
        assert db.execute("SELECT status FROM connect_oauth_codes").fetchone()["status"] == "issued"
        assert db.execute("SELECT COUNT(*) AS count FROM connect_oauth_families").fetchone()["count"] == 0


def test_refresh_token_rotation_rejects_malformed_persisted_scopes_atomically(registry, endpoint):
    issued = endpoint.handle(code_form(issue_code(registry)), now=NOW + timedelta(seconds=1))
    old_access = issued.body["access_token"]
    old_refresh = issued.body["refresh_token"]
    with registry._connect() as db:
        db.execute("UPDATE connect_oauth_families SET scopes_json=?", ("{",))

    response = endpoint.handle({
        "grant_type": "refresh_token", "client_id": CLIENT.client_id,
        "refresh_token": old_refresh, "resource": RESOURCE,
    }, now=NOW + timedelta(seconds=2))
    assert response.status_code == 400
    assert response.body["error"] == "invalid_grant"
    assert registry.resolve_access_token(
        access_token=old_access, issuer=ISSUER, resource=RESOURCE,
        now=NOW + timedelta(seconds=3),
    ) is None  # The deliberately corrupted family remains unusable.
    with registry._connect() as db:
        assert db.execute("SELECT status FROM connect_oauth_refresh_tokens").fetchone()["status"] == "active"
        assert db.execute("SELECT status FROM connect_oauth_families").fetchone()["status"] == "active"
        assert db.execute("SELECT COUNT(*) AS count FROM connect_oauth_access_tokens").fetchone()["count"] == 1


def test_refresh_token_rotation_invalidates_previous_token(registry, endpoint):
    response = endpoint.handle(code_form(issue_code(registry)), now=NOW + timedelta(seconds=1))
    old_access = response.body["access_token"]
    old_refresh = response.body["refresh_token"]
    rotated = endpoint.handle({
        "grant_type": "refresh_token",
        "client_id": CLIENT.client_id,
        "refresh_token": old_refresh,
        "resource": RESOURCE,
    }, now=NOW + timedelta(seconds=2))
    assert rotated.status_code == 200
    assert rotated.body["refresh_token"] != old_refresh
    assert registry.resolve_access_token(
        access_token=old_access, issuer=ISSUER, resource=RESOURCE, now=NOW + timedelta(seconds=3)
    ) is not None
    with registry._connect() as db:
        old = db.execute(
            "SELECT status FROM connect_oauth_refresh_tokens WHERE token_digest=?",
            (hashlib.sha256(old_refresh.encode()).hexdigest(),),
        ).fetchone()
    assert old["status"] == "used"


def test_refresh_token_reuse_revokes_entire_token_family(registry, endpoint):
    response = endpoint.handle(code_form(issue_code(registry)), now=NOW + timedelta(seconds=1))
    old_access = response.body["access_token"]
    old_refresh = response.body["refresh_token"]
    rotated = endpoint.handle({
        "grant_type": "refresh_token",
        "client_id": CLIENT.client_id,
        "refresh_token": old_refresh,
        "resource": RESOURCE,
    }, now=NOW + timedelta(seconds=2))
    assert rotated.status_code == 200
    reuse = endpoint.handle({
        "grant_type": "refresh_token",
        "client_id": CLIENT.client_id,
        "refresh_token": old_refresh,
        "resource": RESOURCE,
    }, now=NOW + timedelta(seconds=3))
    assert reuse.status_code == 400
    assert reuse.body["error"] == "invalid_grant"
    assert registry.resolve_access_token(
        access_token=old_access, issuer=ISSUER, resource=RESOURCE, now=NOW + timedelta(seconds=4)
    ) is None
    assert registry.resolve_access_token(
        access_token=rotated.body["access_token"], issuer=ISSUER, resource=RESOURCE, now=NOW + timedelta(seconds=4)
    ) is None


def test_concurrent_refresh_replay_revokes_family_atomically(registry, endpoint):
    initial = endpoint.handle(code_form(issue_code(registry)), now=NOW + timedelta(seconds=1))
    old_refresh = initial.body["refresh_token"]
    gate = Barrier(2)

    def rotate():
        gate.wait(timeout=5)
        return endpoint.handle({
            "grant_type": "refresh_token",
            "client_id": CLIENT.client_id,
            "refresh_token": old_refresh,
            "resource": RESOURCE,
        }, now=NOW + timedelta(seconds=2))

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: rotate(), range(2)))

    assert sorted(response.status_code for response in responses) == [200, 400]
    successful = next(response for response in responses if response.status_code == 200)
    assert registry.resolve_access_token(
        access_token=successful.body["access_token"],
        issuer=ISSUER, resource=RESOURCE, now=NOW + timedelta(seconds=3),
    ) is None
    with registry._connect() as db:
        family = db.execute("SELECT family_id, status FROM connect_oauth_families").fetchone()
        assert family["status"] == "revoked"
        assert {
            row["status"] for row in db.execute(
                "SELECT status FROM connect_oauth_refresh_tokens WHERE family_id=?",
                (family["family_id"],),
            ).fetchall()
        } == {"revoked"}


def test_token_endpoint_rejects_unknown_client_wrong_resource_and_extra_fields(endpoint):
    unknown = endpoint.handle({
        "grant_type": "refresh_token",
        "client_id": "attacker",
        "refresh_token": "random",
        "resource": RESOURCE,
    }, now=NOW)
    assert unknown.status_code == 400
    assert unknown.body["error"] == "invalid_client"
    wrong_resource = endpoint.handle({
        "grant_type": "refresh_token",
        "client_id": CLIENT.client_id,
        "refresh_token": "random",
        "resource": "https://evil.example/mcp",
    }, now=NOW)
    assert wrong_resource.status_code == 400
    assert wrong_resource.body["error"] == "invalid_client"
    extra = endpoint.handle({
        "grant_type": "refresh_token",
        "client_id": CLIENT.client_id,
        "refresh_token": "random",
        "resource": RESOURCE,
        "client_secret": "must-not-be-accepted",
    }, now=NOW)
    assert extra.status_code == 400
    assert extra.body["error"] == "invalid_request"


@pytest.mark.parametrize("issuer,resource", [
    ("https://", RESOURCE),
    ("https://user:pass@parmar.example", RESOURCE),
    ("https://parmar.example?tenant=other", RESOURCE),
    (ISSUER, "https://parmar.example/mcp#fragment"),
    (ISSUER, "https://parmar.example:99999/mcp"),
    ("https://parmar.example?", RESOURCE),
    ("https://parmar.example#", RESOURCE),
    (ISSUER, "https://parmar.example/mcp:"),
    (ISSUER, "https://parmar.example./mcp"),
])
def test_token_endpoint_rejects_noncanonical_https_identifiers(registry, issuer, resource):
    with pytest.raises(ValueError, match="canonical HTTPS OAuth"):
        OAuthTokenEndpoint(
            registry=registry, clients=CLIENTS, issuer=issuer, resource=resource,
        )


@pytest.mark.parametrize("issuer,resource", [
    ("https://parmar.example?", RESOURCE),
    ("https://parmar.example#", RESOURCE),
    (ISSUER, "https://parmar.example/mcp:"),
    (ISSUER, "https://parmar.example./mcp"),
])
def test_sqlite_grant_services_reject_noncanonical_identifiers(registry, issuer, resource):
    code = issue_code(registry)
    with pytest.raises(AuthorizationCodeError, match="canonical HTTPS"):
        registry.exchange_authorization_code(
            code=code, client_id=CLIENT.client_id,
            redirect_uri=CLIENT.redirect_uris[0], code_verifier=VERIFIER,
            issuer=issuer, resource=resource, now=NOW + timedelta(seconds=1),
        )
    with pytest.raises(AuthorizationCodeError, match="Refresh-token request is invalid"):
        registry.rotate_refresh_token(
            refresh_token="untrusted-refresh-token", client_id=CLIENT.client_id,
            issuer=issuer, resource=resource, now=NOW + timedelta(seconds=1),
        )


def test_token_responses_are_never_cacheable(endpoint):
    response = endpoint.handle({"not": "a form"}, now=NOW)
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["Pragma"] == "no-cache"


def test_access_token_expiry_and_explicit_family_revocation(registry, endpoint):
    response = endpoint.handle(code_form(issue_code(registry)), now=NOW + timedelta(seconds=1))
    access = response.body["access_token"]
    resolved = registry.resolve_access_token(
        access_token=access, issuer=ISSUER, resource=RESOURCE, now=NOW + timedelta(seconds=2)
    )
    with registry._connect() as db:
        family_id = db.execute("SELECT family_id FROM connect_oauth_families").fetchone()["family_id"]
    assert registry.revoke_oauth_token_family(owner_id='wrong-owner', family_id=family_id) is False
    assert registry.revoke_oauth_token_family(owner_id='owner-1', family_id=family_id) is True
    assert registry.resolve_access_token(
        access_token=access, issuer=ISSUER, resource=RESOURCE, now=NOW + timedelta(seconds=3)
    ) is None


def test_owner_consent_revocation_immediately_invalidates_all_derived_tokens(registry, endpoint):
    code = issue_code(registry)
    response = endpoint.handle(code_form(code), now=NOW + timedelta(seconds=1))
    assert response.status_code == 200
    access = response.body["access_token"]
    refresh = response.body["refresh_token"]
    with registry._connect() as db:
        family = db.execute(
            "SELECT family_id, request_id FROM connect_oauth_families"
        ).fetchone()
        request_id = family["request_id"]
    assert request_id is not None

    assert registry.revoke_consent(
        owner_id="owner-1", request_id=request_id,
        reason_code="owner_withdrawn", now=NOW + timedelta(seconds=2),
    ) is True
    assert registry.resolve_access_token(
        access_token=access, issuer=ISSUER, resource=RESOURCE,
        now=NOW + timedelta(seconds=3),
    ) is None
    with pytest.raises(AuthorizationCodeError, match="revoked"):
        registry.rotate_refresh_token(
            refresh_token=refresh, client_id=CLIENT.client_id,
            issuer=ISSUER, resource=RESOURCE, now=NOW + timedelta(seconds=3),
        )
    with registry._connect() as db:
        assert db.execute(
            "SELECT status FROM connect_oauth_families WHERE family_id=?",
            (family["family_id"],),
        ).fetchone()["status"] == "revoked"
        assert {
            row["status"] for row in db.execute(
                "SELECT status FROM connect_oauth_access_tokens WHERE family_id=?",
                (family["family_id"],),
            ).fetchall()
        } == {"revoked"}
        assert {
            row["status"] for row in db.execute(
                "SELECT status FROM connect_oauth_refresh_tokens WHERE family_id=?",
                (family["family_id"],),
            ).fetchall()
        } == {"revoked"}


def test_consent_revocation_invalidates_unredeemed_authorization_code(registry, endpoint):
    code = issue_code(registry)
    with registry._connect() as db:
        request_id = db.execute(
            "SELECT request_id FROM connect_oauth_codes"
        ).fetchone()["request_id"]
    assert registry.revoke_consent(
        owner_id="owner-1", request_id=request_id, now=NOW + timedelta(seconds=1)
    ) is True
    response = endpoint.handle(code_form(code), now=NOW + timedelta(seconds=2))
    assert response.status_code == 400
    assert response.body["error"] == "invalid_grant"
    with registry._connect() as db:
        assert db.execute(
            "SELECT status FROM connect_oauth_codes"
        ).fetchone()["status"] == "revoked"


def test_consent_revocation_is_owner_scoped_and_idempotent(registry):
    approved = approved_request(registry)
    with pytest.raises(InvitationNotFound):
        registry.revoke_consent(
            owner_id="attacker", request_id=approved.request_id, now=NOW + timedelta(seconds=1)
        )
    assert registry.revoke_consent(
        owner_id="owner-1", request_id=approved.request_id, now=NOW + timedelta(seconds=1)
    ) is True
    assert registry.revoke_consent(
        owner_id="owner-1", request_id=approved.request_id, now=NOW + timedelta(seconds=2)
    ) is False


def test_consent_revocation_appends_verifiable_audit_event(registry):
    approved = approved_request(registry)
    assert registry.revoke_consent(
        owner_id="owner-1", request_id=approved.request_id,
        reason_code="owner_withdrawn", now=NOW + timedelta(seconds=1),
    ) is True
    assert registry.verify_consent_revocation_history() is True
    events = registry.list_consent_revocation_events(owner_id="owner-1", limit=10)
    assert len(events) == 1
    event = events[0]
    assert event["request_id"] == approved.request_id
    assert event["owner_id"] == "owner-1"
    assert event["client_id"] == CLIENT.client_id
    assert event["revoked_scopes"] == ["connect.tools.read"]
    assert event["reason_code"] == "owner_withdrawn"
    assert event["previous_hash"] == "0" * 64
    assert len(event["event_hash"]) == 64


def test_consent_revocation_audit_chain_detects_tampering(registry):
    approved = approved_request(registry)
    registry.revoke_consent(
        owner_id="owner-1", request_id=approved.request_id,
        now=NOW + timedelta(seconds=1),
    )
    with registry._connect() as db:
        db.execute(
            "UPDATE connect_consent_revocation_events SET reason_code='altered' WHERE request_id=?",
            (approved.request_id,),
        )
    with pytest.raises(Exception, match="integrity failure"):
        registry.verify_consent_revocation_history()


def test_consent_revocation_audit_detects_revocation_record_mismatch(registry):
    approved = approved_request(registry)
    registry.revoke_consent(
        owner_id="owner-1", request_id=approved.request_id,
        now=NOW + timedelta(seconds=1),
    )
    with registry._connect() as db:
        db.execute(
            "UPDATE connect_consent_revocations SET reason_code='altered' WHERE request_id=?",
            (approved.request_id,),
        )
    with pytest.raises(Exception, match="does not match revocation records"):
        registry.verify_consent_revocation_history()


def test_consent_revocation_audit_list_is_bounded(registry):
    with pytest.raises(ValueError, match="between 1 and 500"):
        registry.list_consent_revocation_events(owner_id="owner-1", limit=0)
    with pytest.raises(ValueError, match="between 1 and 500"):
        registry.list_consent_revocation_events(owner_id="owner-1", limit=501)


def test_consent_revocation_checkpoint_is_deterministic_and_signed(registry):
    approved = approved_request(registry)
    registry.revoke_consent(
        owner_id="owner-1", request_id=approved.request_id,
        reason_code="owner_withdrawn", now=NOW + timedelta(seconds=1),
    )
    checkpoint = registry.create_consent_revocation_checkpoint()
    assert registry.verify_consent_revocation_checkpoint(checkpoint) is True
    key = b"consent-checkpoint-key-material-32-bytes!!"
    signed = registry.sign_consent_revocation_checkpoint(key=key, key_id="consent-anchor-v1")
    assert signed["checkpoint"] == checkpoint
    assert registry.verify_signed_consent_revocation_checkpoint(
        signed, key=key, expected_key_id="consent-anchor-v1"
    ) == checkpoint


def test_consent_revocation_checkpoint_rejects_tampering_and_wrong_key(registry):
    approved = approved_request(registry)
    registry.revoke_consent(
        owner_id="owner-1", request_id=approved.request_id,
        now=NOW + timedelta(seconds=1),
    )
    key = b"consent-checkpoint-key-material-32-bytes!!"
    signed = registry.sign_consent_revocation_checkpoint(key=key, key_id="anchor-a")
    forged = {**signed, "checkpoint": {**signed["checkpoint"], "head_hash": "f" * 64}}
    with pytest.raises(ValueError, match="digest mismatch"):
        registry.verify_signed_consent_revocation_checkpoint(
            forged, key=key, expected_key_id="anchor-a"
        )
    with pytest.raises(ValueError, match="signature verification failed"):
        registry.verify_signed_consent_revocation_checkpoint(
            signed, key=b"wrong-consent-checkpoint-key-material-32", expected_key_id="anchor-a"
        )


def test_consent_revocation_checkpoint_progression_accepts_exact_prefix(registry):
    approved = approved_request(registry)
    registry.revoke_consent(
        owner_id="owner-1", request_id=approved.request_id,
        now=NOW + timedelta(seconds=1),
    )
    key = b"consent-checkpoint-key-material-32-bytes!!"
    trusted = registry.sign_consent_revocation_checkpoint(key=key, key_id="anchor-a")
    approved_next = approved_request(registry)
    registry.revoke_consent(
        owner_id="owner-1", request_id=approved_next.request_id,
        now=NOW + timedelta(seconds=2),
    )
    candidate = registry.sign_consent_revocation_checkpoint(key=key, key_id="anchor-a")
    result = registry.verify_consent_revocation_checkpoint_progression(
        trusted_envelope=trusted, trusted_key=key, trusted_key_id="anchor-a",
        candidate_envelope=candidate, candidate_key=key, candidate_key_id="anchor-a",
    )
    assert result == {
        "trusted_event_count": 1, "candidate_event_count": 2,
        "advanced": True, "verified": True,
    }


def test_consent_revocation_checkpoint_progression_rejects_same_position_fork(registry, tmp_path):
    other = SQLiteInvitationRegistry(tmp_path / "other-connect.sqlite3")
    for target in (registry, other):
        approved = approved_request(target)
        target.revoke_consent(
            owner_id="owner-1", request_id=approved.request_id,
            now=NOW + timedelta(seconds=1),
        )
    key = b"consent-checkpoint-key-material-32-bytes!!"
    trusted = registry.sign_consent_revocation_checkpoint(key=key, key_id="anchor-a")
    fork = other.sign_consent_revocation_checkpoint(key=key, key_id="anchor-a")
    with pytest.raises(Exception, match="fork detected"):
        registry.verify_consent_revocation_checkpoint_progression(
            trusted_envelope=trusted, trusted_key=key, trusted_key_id="anchor-a",
            candidate_envelope=fork, candidate_key=key, candidate_key_id="anchor-a",
        )


def test_consent_revocation_checkpoint_progression_rejects_rollback(registry):
    approved = approved_request(registry)
    registry.revoke_consent(
        owner_id="owner-1", request_id=approved.request_id,
        now=NOW + timedelta(seconds=1),
    )
    key = b"consent-checkpoint-key-material-32-bytes!!"
    trusted = registry.sign_consent_revocation_checkpoint(key=key, key_id="anchor-a")
    older = {
        "format": "parmar-connect-consent-revocation-checkpoint-v1",
        "event_count": 0, "head_event_id": 0, "head_hash": "0" * 64,
    }
    older["checkpoint_sha256"] = hashlib.sha256(
        registry._canonical_consent_revocation_checkpoint_payload(older)
    ).hexdigest()
    candidate = {
        "format": "parmar-connect-signed-consent-revocation-checkpoint-v1",
        "key_id": "anchor-a", "checkpoint": older,
    }
    candidate["signature"] = hmac.new(
        key, registry._canonical_signed_consent_revocation_checkpoint(older, "anchor-a"),
        hashlib.sha256,
    ).hexdigest()
    with pytest.raises(Exception, match="rollback detected"):
        registry.verify_consent_revocation_checkpoint_progression(
            trusted_envelope=trusted, trusted_key=key, trusted_key_id="anchor-a",
            candidate_envelope=candidate, candidate_key=key, candidate_key_id="anchor-a",
        )


def make_consent_anchor_receipt(
    envelope, *, checkpoint_key, anchor_key=b"consent-anchor-key-material-32-bytes!!",
    anchor_key_id="consent-anchor", sequence=1, receipt_id="receipt-1", nonce="nonce-1",
):
    checkpoint = SQLiteInvitationRegistry.verify_signed_consent_revocation_checkpoint(
        envelope, key=checkpoint_key, expected_key_id="consent-checkpoint"
    )
    envelope_json = __import__("json").dumps(
        envelope, sort_keys=True, separators=(",", ":"),
        ensure_ascii=True, allow_nan=False,
    )
    payload = {
        "receipt_id": receipt_id,
        "nonce": nonce,
        "anchor_key_id": anchor_key_id,
        "anchor_sequence": sequence,
        "checkpoint_sha256": hashlib.sha256(envelope_json.encode("ascii")).hexdigest(),
        "checkpoint_head_hash": checkpoint["head_hash"],
        "checkpoint_event_count": checkpoint["event_count"],
        "issued_at": (NOW + timedelta(seconds=10 + sequence)).isoformat(),
    }
    return SQLiteInvitationRegistry.sign_consent_revocation_anchor_receipt(
        payload, key=anchor_key, key_id=anchor_key_id
    )


def test_consent_checkpoint_outbox_is_durable_and_idempotent(registry):
    approved = approved_request(registry)
    registry.revoke_consent(
        owner_id="owner-1", request_id=approved.request_id,
        now=NOW + timedelta(seconds=1),
    )
    key = b"consent-checkpoint-key-material-32-bytes!!"
    first = registry.enqueue_consent_revocation_checkpoint(
        checkpoint_key=key, checkpoint_key_id="consent-checkpoint"
    )
    second = registry.enqueue_consent_revocation_checkpoint(
        checkpoint_key=key, checkpoint_key_id="consent-checkpoint"
    )
    assert first["checkpoint_sha256"] == second["checkpoint_sha256"]
    assert first["status"] == second["status"] == "pending"
    assert len(registry.list_consent_revocation_checkpoint_outbox()) == 1
    item = registry.get_consent_revocation_checkpoint_outbox_item(first["checkpoint_sha256"])
    assert item["checkpoint_sha256"] == first["checkpoint_sha256"]
    assert item["checkpoint_envelope"]["key_id"] == "consent-checkpoint"
    with pytest.raises(KeyError, match="not found"):
        registry.get_consent_revocation_checkpoint_outbox_item("f" * 64)


def test_consent_anchor_receipt_is_verified_and_acknowledged_atomically(registry):
    approved = approved_request(registry)
    registry.revoke_consent(
        owner_id="owner-1", request_id=approved.request_id,
        now=NOW + timedelta(seconds=1),
    )
    checkpoint_key = b"consent-checkpoint-key-material-32-bytes!!"
    anchor_key = b"consent-anchor-key-material-32-bytes!!"
    envelope = registry.sign_consent_revocation_checkpoint(
        key=checkpoint_key, key_id="consent-checkpoint"
    )
    queued = registry.enqueue_consent_revocation_checkpoint(
        checkpoint_key=checkpoint_key, checkpoint_key_id="consent-checkpoint"
    )
    receipt = make_consent_anchor_receipt(envelope, checkpoint_key=checkpoint_key)
    result = registry.record_consent_revocation_anchor_receipt(
        receipt, receipt_key=anchor_key, expected_anchor_key_id="consent-anchor",
        checkpoint_key=checkpoint_key, expected_checkpoint_key_id="consent-checkpoint",
    )
    assert result["verified"] is True
    assert result["idempotent"] is False
    repeated = registry.record_consent_revocation_anchor_receipt(
        receipt, receipt_key=anchor_key, expected_anchor_key_id="consent-anchor",
        checkpoint_key=checkpoint_key, expected_checkpoint_key_id="consent-checkpoint",
    )
    assert repeated["idempotent"] is True
    assert registry.verify_consent_revocation_anchor_receipt_history()["receipt_count"] == 1
    assert registry.list_consent_revocation_checkpoint_outbox(status="acknowledged")[0][
        "checkpoint_sha256"
    ] == queued["checkpoint_sha256"]
    assert registry.list_consent_revocation_anchor_receipts()[0]["receipt_id"] == "receipt-1"


def test_consent_anchor_receipt_rejects_forgery_without_acknowledging(registry):
    approved = approved_request(registry)
    registry.revoke_consent(
        owner_id="owner-1", request_id=approved.request_id,
        now=NOW + timedelta(seconds=1),
    )
    checkpoint_key = b"consent-checkpoint-key-material-32-bytes!!"
    envelope = registry.sign_consent_revocation_checkpoint(
        key=checkpoint_key, key_id="consent-checkpoint"
    )
    registry.enqueue_consent_revocation_checkpoint(
        checkpoint_key=checkpoint_key, checkpoint_key_id="consent-checkpoint"
    )
    receipt = make_consent_anchor_receipt(envelope, checkpoint_key=checkpoint_key)
    forged = {**receipt, "signature": "0" * 64}
    with pytest.raises(ValueError, match="signature verification failed"):
        registry.record_consent_revocation_anchor_receipt(
            forged, receipt_key=b"consent-anchor-key-material-32-bytes!!",
            expected_anchor_key_id="consent-anchor", checkpoint_key=checkpoint_key,
            expected_checkpoint_key_id="consent-checkpoint",
        )
    assert len(registry.list_consent_revocation_checkpoint_outbox(status="pending")) == 1


def test_consent_anchor_receipt_history_detects_retained_envelope_tampering(registry):
    approved = approved_request(registry)
    registry.revoke_consent(
        owner_id="owner-1", request_id=approved.request_id,
        now=NOW + timedelta(seconds=1),
    )
    checkpoint_key = b"consent-checkpoint-key-material-32-bytes!!"
    envelope = registry.sign_consent_revocation_checkpoint(
        key=checkpoint_key, key_id="consent-checkpoint"
    )
    registry.enqueue_consent_revocation_checkpoint(
        checkpoint_key=checkpoint_key, checkpoint_key_id="consent-checkpoint"
    )
    receipt = make_consent_anchor_receipt(envelope, checkpoint_key=checkpoint_key)
    registry.record_consent_revocation_anchor_receipt(
        receipt, receipt_key=b"consent-anchor-key-material-32-bytes!!",
        expected_anchor_key_id="consent-anchor", checkpoint_key=checkpoint_key,
        expected_checkpoint_key_id="consent-checkpoint",
    )
    with registry._connect() as db:
        db.execute(
            "UPDATE connect_consent_revocation_anchor_receipts "
            "SET receipt_json='{}' WHERE receipt_id='receipt-1'"
        )
    with pytest.raises(Exception, match="evidence digest mismatch"):
        registry.verify_consent_revocation_anchor_receipt_history()


def test_consent_anchor_receipt_rejects_sequence_rollback(registry):
    checkpoint_key = b"consent-checkpoint-key-material-32-bytes!!"
    anchor_key = b"consent-anchor-key-material-32-bytes!!"
    first = approved_request(registry)
    registry.revoke_consent(
        owner_id="owner-1", request_id=first.request_id,
        now=NOW + timedelta(seconds=1),
    )
    envelope_one = registry.sign_consent_revocation_checkpoint(
        key=checkpoint_key, key_id="consent-checkpoint"
    )
    registry.enqueue_consent_revocation_checkpoint(
        checkpoint_key=checkpoint_key, checkpoint_key_id="consent-checkpoint"
    )
    receipt_one = make_consent_anchor_receipt(
        envelope_one, checkpoint_key=checkpoint_key, sequence=2,
        receipt_id="receipt-2", nonce="nonce-2",
    )
    registry.record_consent_revocation_anchor_receipt(
        receipt_one, receipt_key=anchor_key, expected_anchor_key_id="consent-anchor",
        checkpoint_key=checkpoint_key, expected_checkpoint_key_id="consent-checkpoint",
    )
    second = approved_request(registry)
    registry.revoke_consent(
        owner_id="owner-1", request_id=second.request_id,
        now=NOW + timedelta(seconds=2),
    )
    envelope_two = registry.sign_consent_revocation_checkpoint(
        key=checkpoint_key, key_id="consent-checkpoint"
    )
    registry.enqueue_consent_revocation_checkpoint(
        checkpoint_key=checkpoint_key, checkpoint_key_id="consent-checkpoint"
    )
    receipt_two = make_consent_anchor_receipt(
        envelope_two, checkpoint_key=checkpoint_key, sequence=1,
        receipt_id="receipt-1", nonce="nonce-1",
    )
    with pytest.raises(ValueError, match="sequence rollback"):
        registry.record_consent_revocation_anchor_receipt(
            receipt_two, receipt_key=anchor_key, expected_anchor_key_id="consent-anchor",
            checkpoint_key=checkpoint_key, expected_checkpoint_key_id="consent-checkpoint",
        )
    assert registry.verify_consent_revocation_anchor_receipt_history()["receipt_count"] == 1


def test_malformed_unicode_secrets_fail_closed_without_encoding_errors(registry, endpoint):
    bad_code = endpoint.handle(code_form("秘密"), now=NOW)
    assert bad_code.status_code == 400
    assert bad_code.body["error"] == "invalid_grant"
    bad_refresh = endpoint.handle({
        "grant_type": "refresh_token",
        "client_id": CLIENT.client_id,
        "refresh_token": "秘密",
        "resource": RESOURCE,
    }, now=NOW)
    assert bad_refresh.status_code == 400
    assert bad_refresh.body["error"] == "invalid_grant"
    assert registry.resolve_access_token(
        access_token="秘密", issuer=ISSUER, resource=RESOURCE, now=NOW
    ) is None


def test_access_token_expiry_is_enforced(registry, endpoint):
    response = endpoint.handle(code_form(issue_code(registry)), now=NOW + timedelta(seconds=1))
    assert response.status_code == 200
    assert registry.resolve_access_token(
        access_token=response.body["access_token"],
        issuer=ISSUER,
        resource=RESOURCE,
        now=NOW + timedelta(seconds=902),
    ) is None



@pytest.mark.parametrize(
    ("check_time", "expected_authenticated"),
    [
        (NOW + timedelta(seconds=901) - timedelta(microseconds=1), True),
        (NOW + timedelta(seconds=901), False),
    ],
)
def test_access_token_expiry_boundary_is_exclusive(
    registry, endpoint, check_time, expected_authenticated,
):
    issued = endpoint.handle(
        code_form(issue_code(registry)), now=NOW + timedelta(seconds=1)
    )
    assert issued.status_code == 200

    resolver = SQLiteAccessTokenResolver(
        registry=registry, clients=CLIENTS, issuer=ISSUER, resource=RESOURCE,
        clock=lambda: check_time,
    )
    authorization = resolver(issued.body["access_token"])
    assert (authorization is not None) is expected_authenticated
    if authorization is not None:
        assert authorization.expires_at == NOW + timedelta(seconds=901)


def test_refresh_token_expiry_is_enforced(endpoint):
    response = endpoint.handle(code_form(issue_code(endpoint._registry)), now=NOW + timedelta(seconds=1))
    assert response.status_code == 200
    expired = endpoint.handle({
        "grant_type": "refresh_token",
        "client_id": CLIENT.client_id,
        "refresh_token": response.body["refresh_token"],
        "resource": RESOURCE,
    }, now=NOW + timedelta(seconds=3602))
    assert expired.status_code == 400
    assert expired.body["error"] == "invalid_grant"


def _consent_receipt_export_fixture(registry, *, suffix="a"):
    approved = approved_request(registry)
    registry.revoke_consent(owner_id="owner-1", request_id=approved.request_id)
    checkpoint_key = b"c" * 32
    receipt_key = b"r" * 32
    package_key = b"p" * 32
    checkpoint_key_id = "consent-checkpoint-key"
    anchor_key_id = "independent-anchor-key"
    package_key_id = "consent-export-key"
    outbox = registry.enqueue_consent_revocation_checkpoint(
        checkpoint_key=checkpoint_key, checkpoint_key_id=checkpoint_key_id
    )
    item = registry.get_consent_revocation_checkpoint_outbox_item(outbox["checkpoint_sha256"])
    envelope = item["checkpoint_envelope"]
    checkpoint = envelope["checkpoint"]
    envelope_digest = hashlib.sha256(
        __import__("json").dumps(envelope, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    ).hexdigest()
    receipt = {
        "receipt_id": f"receipt-{suffix}", "nonce": f"nonce-{suffix}",
        "anchor_key_id": anchor_key_id, "anchor_sequence": 1,
        "checkpoint_sha256": envelope_digest,
        "checkpoint_head_hash": checkpoint["head_hash"],
        "checkpoint_event_count": checkpoint["event_count"],
        "issued_at": "2026-12-13T00:00:00+00:00",
    }
    signed_receipt = registry.sign_consent_revocation_anchor_receipt(
        receipt, key=receipt_key, key_id=anchor_key_id
    )
    registry.record_consent_revocation_anchor_receipt(
        signed_receipt, receipt_key=receipt_key, expected_anchor_key_id=anchor_key_id,
        checkpoint_key=checkpoint_key, expected_checkpoint_key_id=checkpoint_key_id,
    )
    keys = {
        "receipt_keys": {anchor_key_id: receipt_key},
        "checkpoint_keys": {checkpoint_key_id: checkpoint_key},
        "package_key": package_key, "package_key_id": package_key_id,
    }
    return keys


def test_consent_anchor_receipt_export_is_signed_and_detached_verifiable(registry):
    keys = _consent_receipt_export_fixture(registry)
    package = registry.export_consent_revocation_anchor_receipts(
        receipt_keys=keys["receipt_keys"], checkpoint_keys=keys["checkpoint_keys"],
        package_key=keys["package_key"], package_key_id=keys["package_key_id"],
    )
    assert SQLiteInvitationRegistry.verify_consent_revocation_anchor_receipt_export(
        package, receipt_keys=keys["receipt_keys"], checkpoint_keys=keys["checkpoint_keys"],
        package_key=keys["package_key"], expected_package_key_id=keys["package_key_id"],
    )["receipt_count"] == 1


def test_consent_anchor_receipt_export_detects_tampering_and_wrong_key(registry):
    keys = _consent_receipt_export_fixture(registry)
    package = registry.export_consent_revocation_anchor_receipts(
        receipt_keys=keys["receipt_keys"], checkpoint_keys=keys["checkpoint_keys"],
        package_key=keys["package_key"], package_key_id=keys["package_key_id"],
    )
    altered = __import__("copy").deepcopy(package)
    altered["receipts"][0]["event"]["nonce"] = "altered"
    with pytest.raises(ValueError):
        SQLiteInvitationRegistry.verify_consent_revocation_anchor_receipt_export(
            altered, receipt_keys=keys["receipt_keys"], checkpoint_keys=keys["checkpoint_keys"],
            package_key=keys["package_key"], expected_package_key_id=keys["package_key_id"],
        )
    with pytest.raises(ValueError):
        SQLiteInvitationRegistry.verify_consent_revocation_anchor_receipt_export(
            package, receipt_keys=keys["receipt_keys"], checkpoint_keys=keys["checkpoint_keys"],
            package_key=b"x" * 32, expected_package_key_id=keys["package_key_id"],
        )


def test_consent_anchor_receipt_export_progression_requires_exact_prefix(registry):
    keys = _consent_receipt_export_fixture(registry, suffix="first")
    trusted = registry.export_consent_revocation_anchor_receipts(
        receipt_keys=keys["receipt_keys"], checkpoint_keys=keys["checkpoint_keys"],
        package_key=keys["package_key"], package_key_id=keys["package_key_id"],
    )
    # A second independently acknowledged checkpoint extends the same receipt history.
    checkpoint_key = keys["checkpoint_keys"]["consent-checkpoint-key"]
    second_approved = approved_request(registry)
    registry.revoke_consent(owner_id="owner-1", request_id=second_approved.request_id)
    second_outbox = registry.enqueue_consent_revocation_checkpoint(
        checkpoint_key=checkpoint_key, checkpoint_key_id="consent-checkpoint-key"
    )
    second_item = registry.get_consent_revocation_checkpoint_outbox_item(second_outbox["checkpoint_sha256"])
    envelope = second_item["checkpoint_envelope"]
    checkpoint = envelope["checkpoint"]
    envelope_digest = hashlib.sha256(
        __import__("json").dumps(envelope, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    ).hexdigest()
    receipt = registry.sign_consent_revocation_anchor_receipt({
        "receipt_id": "receipt-second", "nonce": "nonce-second",
        "anchor_key_id": "independent-anchor-key", "anchor_sequence": 2,
        "checkpoint_sha256": envelope_digest, "checkpoint_head_hash": checkpoint["head_hash"],
        "checkpoint_event_count": checkpoint["event_count"],
        "issued_at": "2026-12-13T00:01:00+00:00",
    }, key=keys["receipt_keys"]["independent-anchor-key"], key_id="independent-anchor-key")
    registry.record_consent_revocation_anchor_receipt(
        receipt, receipt_key=keys["receipt_keys"]["independent-anchor-key"],
        expected_anchor_key_id="independent-anchor-key", checkpoint_key=checkpoint_key,
        expected_checkpoint_key_id="consent-checkpoint-key",
    )
    candidate = registry.export_consent_revocation_anchor_receipts(
        receipt_keys=keys["receipt_keys"], checkpoint_keys=keys["checkpoint_keys"],
        package_key=keys["package_key"], package_key_id=keys["package_key_id"],
    )
    result = SQLiteInvitationRegistry.verify_consent_revocation_anchor_receipt_export_progression(
        trusted, candidate, receipt_keys=keys["receipt_keys"], checkpoint_keys=keys["checkpoint_keys"],
        package_key=keys["package_key"], expected_package_key_id=keys["package_key_id"],
    )
    assert result["advanced"] is True
    with pytest.raises(ValueError):
        SQLiteInvitationRegistry.verify_consent_revocation_anchor_receipt_export_progression(
            candidate, trusted, receipt_keys=keys["receipt_keys"], checkpoint_keys=keys["checkpoint_keys"],
            package_key=keys["package_key"], expected_package_key_id=keys["package_key_id"],
        )


def test_consent_anchor_receipt_export_supports_empty_history_and_fails_closed_on_missing_key(registry):
    package_key = b"p" * 32
    package = registry.export_consent_revocation_anchor_receipts(
        receipt_keys={}, checkpoint_keys={}, package_key=package_key,
        package_key_id="empty-export-key",
    )
    assert SQLiteInvitationRegistry.verify_consent_revocation_anchor_receipt_export(
        package, receipt_keys={}, checkpoint_keys={}, package_key=package_key,
        expected_package_key_id="empty-export-key",
    )["receipt_count"] == 0
    with pytest.raises(ValueError):
        SQLiteInvitationRegistry.verify_consent_revocation_anchor_receipt_export(
            package, receipt_keys={}, checkpoint_keys={}, package_key=package_key,
            expected_package_key_id="different-export-key",
        )


def test_consent_receipt_export_accepts_dual_signed_rotation_and_future_revocation(registry):
    keys = _consent_receipt_export_fixture(registry, suffix="history")
    package = registry.export_consent_revocation_anchor_receipts(
        receipt_keys=keys["receipt_keys"], checkpoint_keys=keys["checkpoint_keys"],
        package_key=keys["package_key"], package_key_id=keys["package_key_id"],
    )
    old_key = keys["receipt_keys"]["independent-anchor-key"]
    new_key = b"n" * 32
    rotation = SQLiteInvitationRegistry.create_recovery_delivery_anchor_key_rotation(
        anchor_id="consent-anchor", old_key_id="independent-anchor-key",
        new_key_id="replacement-anchor-key", effective_sequence=2,
        issued_at="2026-12-13T00:02:00+00:00", old_key=old_key, new_key=new_key,
    )
    authority_key = b"a" * 32
    revocation = SQLiteInvitationRegistry.create_recovery_delivery_anchor_key_revocation(
        anchor_id="consent-anchor", revoked_key_id="independent-anchor-key",
        effective_sequence=2, issued_at="2026-12-13T00:03:00+00:00",
        reason_code="planned_rotation", authority_key_id="recovery-authority",
        recovery_authority_key=authority_key,
    )
    result = SQLiteInvitationRegistry.verify_consent_revocation_anchor_receipt_export_with_key_history_and_revocations(
        package, anchor_id="consent-anchor", initial_key_id="independent-anchor-key",
        initial_key=old_key,
        rotations=[{"rotation": rotation, "old_key": old_key, "new_key": new_key}],
        revocations=[{"certificate": revocation, "authority_key": authority_key}],
        recovery_authority_keys={"recovery-authority": authority_key},
        checkpoint_keys=keys["checkpoint_keys"], package_key=keys["package_key"],
        expected_package_key_id=keys["package_key_id"],
    )
    assert result["verified"] is True
    assert result["verified_rotation_count"] == 1
    assert result["verified_revocation_count"] == 1


def test_consent_receipt_export_rejects_effective_revocation_and_untrusted_authority(registry):
    keys = _consent_receipt_export_fixture(registry, suffix="revoked")
    package = registry.export_consent_revocation_anchor_receipts(
        receipt_keys=keys["receipt_keys"], checkpoint_keys=keys["checkpoint_keys"],
        package_key=keys["package_key"], package_key_id=keys["package_key_id"],
    )
    authority_key = b"a" * 32
    certificate = SQLiteInvitationRegistry.create_recovery_delivery_anchor_key_revocation(
        anchor_id="consent-anchor", revoked_key_id="independent-anchor-key",
        effective_sequence=1, issued_at="2026-12-13T00:03:00+00:00",
        reason_code="compromised", authority_key_id="recovery-authority",
        recovery_authority_key=authority_key,
    )
    kwargs = {
        "anchor_id": "consent-anchor", "initial_key_id": "independent-anchor-key",
        "initial_key": keys["receipt_keys"]["independent-anchor-key"],
        "rotations": [],
        "revocations": [{"certificate": certificate, "authority_key": authority_key}],
        "recovery_authority_keys": {"recovery-authority": authority_key},
        "checkpoint_keys": keys["checkpoint_keys"], "package_key": keys["package_key"],
        "expected_package_key_id": keys["package_key_id"],
    }
    with pytest.raises(ValueError, match="revoked key"):
        SQLiteInvitationRegistry.verify_consent_revocation_anchor_receipt_export_with_key_history_and_revocations(
            package, **kwargs
        )
    kwargs["recovery_authority_keys"] = {"recovery-authority": b"x" * 32}
    with pytest.raises(ValueError, match="not independently trusted"):
        SQLiteInvitationRegistry.verify_consent_revocation_anchor_receipt_export_with_key_history_and_revocations(
            package, **kwargs
        )


def test_consent_receipt_export_progression_uses_same_key_history(registry):
    keys = _consent_receipt_export_fixture(registry, suffix="progression")
    package = registry.export_consent_revocation_anchor_receipts(
        receipt_keys=keys["receipt_keys"], checkpoint_keys=keys["checkpoint_keys"],
        package_key=keys["package_key"], package_key_id=keys["package_key_id"],
    )
    result = SQLiteInvitationRegistry.verify_consent_revocation_anchor_receipt_export_progression_with_key_history(
        package, package, anchor_id="consent-anchor",
        initial_key_id="independent-anchor-key",
        initial_key=keys["receipt_keys"]["independent-anchor-key"],
        rotations=[], revocations=[], recovery_authority_keys={},
        checkpoint_keys=keys["checkpoint_keys"], package_key=keys["package_key"],
        expected_package_key_id=keys["package_key_id"],
    )
    assert result["verified"] is True
    assert result["advanced"] is False


def test_consent_receipt_export_verifies_independent_recovery_cutover(registry):
    keys = _consent_receipt_export_fixture(registry, suffix="before-recovery")
    authority_key = b"z" * 32
    replacement_key = b"y" * 32
    replacement_id = "recovered-anchor-key"

    second_approved = approved_request(registry)
    registry.revoke_consent(owner_id="owner-1", request_id=second_approved.request_id)
    outbox = registry.enqueue_consent_revocation_checkpoint(
        checkpoint_key=keys["checkpoint_keys"]["consent-checkpoint-key"],
        checkpoint_key_id="consent-checkpoint-key",
    )
    item = registry.get_consent_revocation_checkpoint_outbox_item(outbox["checkpoint_sha256"])
    checkpoint_envelope = item["checkpoint_envelope"]
    checkpoint = checkpoint_envelope["checkpoint"]
    checkpoint_digest = hashlib.sha256(
        __import__("json").dumps(
            checkpoint_envelope, sort_keys=True, separators=(",", ":"), ensure_ascii=True
        ).encode("ascii")
    ).hexdigest()
    recovery = SQLiteInvitationRegistry.create_recovery_delivery_anchor_key_recovery(
        anchor_id="consent-anchor", revoked_key_id="independent-anchor-key",
        replacement_key_id=replacement_id, effective_sequence=2,
        issued_at="2026-12-13T00:04:00+00:00", reason_code="compromised",
        authority_key_id="recovery-authority", recovery_authority_key=authority_key,
        replacement_key=replacement_key,
    )
    revocation = SQLiteInvitationRegistry.create_recovery_delivery_anchor_key_revocation(
        anchor_id="consent-anchor", revoked_key_id="independent-anchor-key",
        effective_sequence=2, issued_at="2026-12-13T00:04:00+00:00",
        reason_code="compromised", authority_key_id="recovery-authority",
        recovery_authority_key=authority_key,
    )
    signed_receipt = registry.sign_consent_revocation_anchor_receipt({
        "receipt_id": "receipt-after-recovery", "nonce": "nonce-after-recovery",
        "anchor_key_id": replacement_id, "anchor_sequence": 2,
        "checkpoint_sha256": checkpoint_digest,
        "checkpoint_head_hash": checkpoint["head_hash"],
        "checkpoint_event_count": checkpoint["event_count"],
        "issued_at": "2026-12-13T00:04:01+00:00",
    }, key=replacement_key, key_id=replacement_id)
    registry.record_consent_revocation_anchor_receipt(
        signed_receipt, receipt_key=replacement_key,
        expected_anchor_key_id=replacement_id,
        checkpoint_key=keys["checkpoint_keys"]["consent-checkpoint-key"],
        expected_checkpoint_key_id="consent-checkpoint-key",
    )
    package = registry.export_consent_revocation_anchor_receipts(
        receipt_keys={
            "independent-anchor-key": keys["receipt_keys"]["independent-anchor-key"],
            replacement_id: replacement_key,
        },
        checkpoint_keys=keys["checkpoint_keys"],
        package_key=keys["package_key"], package_key_id=keys["package_key_id"],
    )
    result = SQLiteInvitationRegistry.verify_consent_revocation_anchor_receipt_export_with_recovery_history(
        package, anchor_id="consent-anchor",
        initial_key_id="independent-anchor-key",
        initial_key=keys["receipt_keys"]["independent-anchor-key"],
        rotations=[],
        revocations=[{"certificate": revocation, "authority_key": authority_key}],
        recoveries=[{
            "certificate": recovery, "authority_key": authority_key,
            "replacement_key": replacement_key,
        }],
        recovery_authority_keys={"recovery-authority": authority_key},
        checkpoint_keys=keys["checkpoint_keys"], package_key=keys["package_key"],
        expected_package_key_id=keys["package_key_id"],
    )
    assert result["verified"] is True
    assert result["verified_recovery_count"] == 1
    assert result["recovered_key_ids"] == [replacement_id]
    progression = SQLiteInvitationRegistry.verify_consent_revocation_anchor_receipt_export_progression_with_recovery_history(
        package, package, anchor_id="consent-anchor",
        initial_key_id="independent-anchor-key",
        initial_key=keys["receipt_keys"]["independent-anchor-key"],
        rotations=[],
        revocations=[{"certificate": revocation, "authority_key": authority_key}],
        recoveries=[{
            "certificate": recovery, "authority_key": authority_key,
            "replacement_key": replacement_key,
        }],
        recovery_authority_keys={"recovery-authority": authority_key},
        checkpoint_keys=keys["checkpoint_keys"], package_key=keys["package_key"],
        expected_package_key_id=keys["package_key_id"],
    )
    assert progression["verified"] is True
    assert progression["verified_recovery_count"] == 1


def test_consent_receipt_export_recovery_requires_matching_revocation_and_replacement_proof(registry):
    keys = _consent_receipt_export_fixture(registry, suffix="bad-recovery")
    package = registry.export_consent_revocation_anchor_receipts(
        receipt_keys=keys["receipt_keys"], checkpoint_keys=keys["checkpoint_keys"],
        package_key=keys["package_key"], package_key_id=keys["package_key_id"],
    )
    authority_key = b"z" * 32
    replacement_key = b"y" * 32
    recovery = SQLiteInvitationRegistry.create_recovery_delivery_anchor_key_recovery(
        anchor_id="consent-anchor", revoked_key_id="independent-anchor-key",
        replacement_key_id="recovered-anchor-key", effective_sequence=2,
        issued_at="2026-12-13T00:04:00+00:00", reason_code="compromised",
        authority_key_id="recovery-authority", recovery_authority_key=authority_key,
        replacement_key=replacement_key,
    )
    trust = {
        "anchor_id": "consent-anchor", "initial_key_id": "independent-anchor-key",
        "initial_key": keys["receipt_keys"]["independent-anchor-key"], "rotations": [],
        "revocations": [], "recoveries": [{
            "certificate": recovery, "authority_key": authority_key,
            "replacement_key": replacement_key,
        }],
        "recovery_authority_keys": {"recovery-authority": authority_key},
        "checkpoint_keys": keys["checkpoint_keys"], "package_key": keys["package_key"],
        "expected_package_key_id": keys["package_key_id"],
    }
    with pytest.raises(ValueError, match="matching revocation"):
        SQLiteInvitationRegistry.verify_consent_revocation_anchor_receipt_export_with_recovery_history(
            package, **trust
        )
    trust["revocations"] = [{
        "certificate": SQLiteInvitationRegistry.create_recovery_delivery_anchor_key_revocation(
            anchor_id="consent-anchor", revoked_key_id="independent-anchor-key",
            effective_sequence=3, issued_at="2026-12-13T00:04:00+00:00",
            reason_code="compromised", authority_key_id="recovery-authority",
            recovery_authority_key=authority_key,
        ), "authority_key": authority_key,
    }]
    with pytest.raises(ValueError, match="conflict"):
        SQLiteInvitationRegistry.verify_consent_revocation_anchor_receipt_export_with_recovery_history(
            package, **trust
        )


def test_consent_receipt_recovery_rejects_revocation_before_key_becomes_active(registry):
    keys = _consent_receipt_export_fixture(registry, suffix="inactive-revoke")
    package = registry.export_consent_revocation_anchor_receipts(
        receipt_keys=keys["receipt_keys"], checkpoint_keys=keys["checkpoint_keys"],
        package_key=keys["package_key"], package_key_id=keys["package_key_id"],
    )
    authority = b"a" * 32
    replacement = b"b" * 32
    revocation = SQLiteInvitationRegistry.create_recovery_delivery_anchor_key_revocation(
        anchor_id="consent-anchor", revoked_key_id="never-active-key",
        effective_sequence=2, issued_at="2026-12-13T00:05:00+00:00",
        reason_code="compromised", authority_key_id="authority-1",
        recovery_authority_key=authority,
    )
    recovery = SQLiteInvitationRegistry.create_recovery_delivery_anchor_key_recovery(
        anchor_id="consent-anchor", revoked_key_id="never-active-key",
        replacement_key_id="replacement-1", effective_sequence=2,
        issued_at="2026-12-13T00:05:00+00:00", reason_code="compromised",
        authority_key_id="authority-1", recovery_authority_key=authority,
        replacement_key=replacement,
    )
    with pytest.raises(ValueError, match="currently active"):
        SQLiteInvitationRegistry.verify_consent_revocation_anchor_receipt_export_with_recovery_history(
            package, anchor_id="consent-anchor", initial_key_id="independent-anchor-key",
            initial_key=keys["receipt_keys"]["independent-anchor-key"], rotations=[],
            revocations=[{"certificate": revocation, "authority_key": authority}],
            recoveries=[{"certificate": recovery, "authority_key": authority,
                         "replacement_key": replacement}],
            recovery_authority_keys={"authority-1": authority},
            checkpoint_keys=keys["checkpoint_keys"], package_key=keys["package_key"],
            expected_package_key_id=keys["package_key_id"],
        )


def test_consent_receipt_recovery_rejects_duplicate_revocation_and_untrusted_authority(registry):
    keys = _consent_receipt_export_fixture(registry, suffix="duplicate-revoke")
    package = registry.export_consent_revocation_anchor_receipts(
        receipt_keys=keys["receipt_keys"], checkpoint_keys=keys["checkpoint_keys"],
        package_key=keys["package_key"], package_key_id=keys["package_key_id"],
    )
    authority = b"a" * 32
    replacement = b"b" * 32
    revocation = SQLiteInvitationRegistry.create_recovery_delivery_anchor_key_revocation(
        anchor_id="consent-anchor", revoked_key_id="independent-anchor-key",
        effective_sequence=2, issued_at="2026-12-13T00:05:00+00:00",
        reason_code="compromised", authority_key_id="authority-1",
        recovery_authority_key=authority,
    )
    recovery = SQLiteInvitationRegistry.create_recovery_delivery_anchor_key_recovery(
        anchor_id="consent-anchor", revoked_key_id="independent-anchor-key",
        replacement_key_id="replacement-1", effective_sequence=2,
        issued_at="2026-12-13T00:05:00+00:00", reason_code="compromised",
        authority_key_id="authority-1", recovery_authority_key=authority,
        replacement_key=replacement,
    )
    args = {
        "anchor_id": "consent-anchor", "initial_key_id": "independent-anchor-key",
        "initial_key": keys["receipt_keys"]["independent-anchor-key"], "rotations": [],
        "recoveries": [{"certificate": recovery, "authority_key": authority,
                        "replacement_key": replacement}],
        "recovery_authority_keys": {"authority-1": authority},
        "checkpoint_keys": keys["checkpoint_keys"], "package_key": keys["package_key"],
        "expected_package_key_id": keys["package_key_id"],
    }
    duplicate = {"certificate": revocation, "authority_key": authority}
    with pytest.raises(ValueError, match="duplicate"):
        SQLiteInvitationRegistry.verify_consent_revocation_anchor_receipt_export_with_recovery_history(
            package, revocations=[duplicate, duplicate], **args
        )
    with pytest.raises(ValueError, match="not independently trusted"):
        SQLiteInvitationRegistry.verify_consent_revocation_anchor_receipt_export_with_recovery_history(
            package, revocations=[duplicate], **{**args, "recovery_authority_keys": {"authority-1": b"c" * 32}}
        )


def test_consent_receipt_recovery_rejects_wrong_replacement_proof(registry):
    keys = _consent_receipt_export_fixture(registry, suffix="wrong-replacement")
    package = registry.export_consent_revocation_anchor_receipts(
        receipt_keys=keys["receipt_keys"], checkpoint_keys=keys["checkpoint_keys"],
        package_key=keys["package_key"], package_key_id=keys["package_key_id"],
    )
    authority = b"a" * 32
    replacement = b"b" * 32
    revocation = SQLiteInvitationRegistry.create_recovery_delivery_anchor_key_revocation(
        anchor_id="consent-anchor", revoked_key_id="independent-anchor-key",
        effective_sequence=2, issued_at="2026-12-13T00:05:00+00:00",
        reason_code="compromised", authority_key_id="authority-1",
        recovery_authority_key=authority,
    )
    recovery = SQLiteInvitationRegistry.create_recovery_delivery_anchor_key_recovery(
        anchor_id="consent-anchor", revoked_key_id="independent-anchor-key",
        replacement_key_id="replacement-1", effective_sequence=2,
        issued_at="2026-12-13T00:05:00+00:00", reason_code="compromised",
        authority_key_id="authority-1", recovery_authority_key=authority,
        replacement_key=replacement,
    )
    with pytest.raises(ValueError, match="proof-of-possession"):
        SQLiteInvitationRegistry.verify_consent_revocation_anchor_receipt_export_with_recovery_history(
            package, anchor_id="consent-anchor", initial_key_id="independent-anchor-key",
            initial_key=keys["receipt_keys"]["independent-anchor-key"], rotations=[],
            revocations=[{"certificate": revocation, "authority_key": authority}],
            recoveries=[{"certificate": recovery, "authority_key": authority,
                         "replacement_key": b"x" * 32}],
            recovery_authority_keys={"authority-1": authority},
            checkpoint_keys=keys["checkpoint_keys"], package_key=keys["package_key"],
            expected_package_key_id=keys["package_key_id"],
        )


def test_consent_receipt_recovery_accepts_sequential_rotation_then_recovery(registry):
    keys = _consent_receipt_export_fixture(registry, suffix="rotation-recovery")
    package = registry.export_consent_revocation_anchor_receipts(
        receipt_keys=keys["receipt_keys"], checkpoint_keys=keys["checkpoint_keys"],
        package_key=keys["package_key"], package_key_id=keys["package_key_id"],
    )
    first_key = keys["receipt_keys"]["independent-anchor-key"]
    intermediate_key = b"m" * 32
    replacement_key = b"n" * 32
    authority = b"o" * 32
    rotation = SQLiteInvitationRegistry.create_recovery_delivery_anchor_key_rotation(
        anchor_id="consent-anchor", old_key_id="independent-anchor-key",
        new_key_id="intermediate-key", effective_sequence=2,
        issued_at="2026-12-13T00:05:00+00:00",
        old_key=first_key, new_key=intermediate_key,
    )
    revocation = SQLiteInvitationRegistry.create_recovery_delivery_anchor_key_revocation(
        anchor_id="consent-anchor", revoked_key_id="intermediate-key",
        effective_sequence=3, issued_at="2026-12-13T00:06:00+00:00",
        reason_code="compromised", authority_key_id="authority-1",
        recovery_authority_key=authority,
    )
    recovery = SQLiteInvitationRegistry.create_recovery_delivery_anchor_key_recovery(
        anchor_id="consent-anchor", revoked_key_id="intermediate-key",
        replacement_key_id="recovered-key", effective_sequence=3,
        issued_at="2026-12-13T00:06:00+00:00", reason_code="compromised",
        authority_key_id="authority-1", recovery_authority_key=authority,
        replacement_key=replacement_key,
    )
    result = SQLiteInvitationRegistry.verify_consent_revocation_anchor_receipt_export_with_recovery_history(
        package, anchor_id="consent-anchor", initial_key_id="independent-anchor-key",
        initial_key=first_key,
        rotations=[{"rotation": rotation, "old_key": first_key, "new_key": intermediate_key}],
        revocations=[{"certificate": revocation, "authority_key": authority}],
        recoveries=[{"certificate": recovery, "authority_key": authority,
                     "replacement_key": replacement_key}],
        recovery_authority_keys={"authority-1": authority},
        checkpoint_keys=keys["checkpoint_keys"], package_key=keys["package_key"],
        expected_package_key_id=keys["package_key_id"],
    )
    assert result["verified"] is True
    assert result["verified_rotation_count"] == 1
    assert result["verified_recovery_count"] == 1


def test_consent_receipt_recovery_rejects_conflicting_same_sequence_cutovers(registry):
    keys = _consent_receipt_export_fixture(registry, suffix="same-cutover")
    package = registry.export_consent_revocation_anchor_receipts(
        receipt_keys=keys["receipt_keys"], checkpoint_keys=keys["checkpoint_keys"],
        package_key=keys["package_key"], package_key_id=keys["package_key_id"],
    )
    first_key = keys["receipt_keys"]["independent-anchor-key"]
    intermediate_key = b"m" * 32
    replacement_key = b"n" * 32
    authority = b"o" * 32
    rotation = SQLiteInvitationRegistry.create_recovery_delivery_anchor_key_rotation(
        anchor_id="consent-anchor", old_key_id="independent-anchor-key",
        new_key_id="intermediate-key", effective_sequence=2,
        issued_at="2026-12-13T00:05:00+00:00",
        old_key=first_key, new_key=intermediate_key,
    )
    revocation = SQLiteInvitationRegistry.create_recovery_delivery_anchor_key_revocation(
        anchor_id="consent-anchor", revoked_key_id="independent-anchor-key",
        effective_sequence=2, issued_at="2026-12-13T00:05:00+00:00",
        reason_code="compromised", authority_key_id="authority-1",
        recovery_authority_key=authority,
    )
    recovery = SQLiteInvitationRegistry.create_recovery_delivery_anchor_key_recovery(
        anchor_id="consent-anchor", revoked_key_id="independent-anchor-key",
        replacement_key_id="recovered-key", effective_sequence=2,
        issued_at="2026-12-13T00:05:00+00:00", reason_code="compromised",
        authority_key_id="authority-1", recovery_authority_key=authority,
        replacement_key=replacement_key,
    )
    with pytest.raises(ValueError, match="increase strictly"):
        SQLiteInvitationRegistry.verify_consent_revocation_anchor_receipt_export_with_recovery_history(
            package, anchor_id="consent-anchor", initial_key_id="independent-anchor-key",
            initial_key=first_key,
            rotations=[{"rotation": rotation, "old_key": first_key, "new_key": intermediate_key}],
            revocations=[{"certificate": revocation, "authority_key": authority}],
            recoveries=[{"certificate": recovery, "authority_key": authority,
                         "replacement_key": replacement_key}],
            recovery_authority_keys={"authority-1": authority},
            checkpoint_keys=keys["checkpoint_keys"], package_key=keys["package_key"],
            expected_package_key_id=keys["package_key_id"],
        )


def test_consent_receipt_recovery_supports_rotated_and_multiple_authorities(registry):
    keys = _consent_receipt_export_fixture(registry, suffix="multi-authority")
    package = registry.export_consent_revocation_anchor_receipts(
        receipt_keys=keys["receipt_keys"], checkpoint_keys=keys["checkpoint_keys"],
        package_key=keys["package_key"], package_key_id=keys["package_key_id"],
    )
    authority_one_old = b"a" * 32
    authority_one_new = b"b" * 32
    authority_two = b"d" * 32
    first_replacement = b"e" * 32
    second_replacement = b"f" * 32
    authority_rotation = SQLiteInvitationRegistry.create_consent_recovery_authority_rotation(
        authority_id="recovery-authority-one", old_key_id="authority-one-root-v1",
        new_key_id="authority-one-root-v2", effective_sequence=2,
        issued_at="2026-12-13T00:10:00+00:00",
        old_key=authority_one_old, new_key=authority_one_new,
    )
    first_revocation = SQLiteInvitationRegistry.create_recovery_delivery_anchor_key_revocation(
        anchor_id="consent-anchor", revoked_key_id="independent-anchor-key",
        effective_sequence=2, issued_at="2026-12-13T00:11:00+00:00",
        reason_code="compromised", authority_key_id="recovery-authority-one",
        recovery_authority_key=authority_one_new,
    )
    first_recovery = SQLiteInvitationRegistry.create_recovery_delivery_anchor_key_recovery(
        anchor_id="consent-anchor", revoked_key_id="independent-anchor-key",
        replacement_key_id="intermediate-anchor-key", effective_sequence=2,
        issued_at="2026-12-13T00:11:00+00:00", reason_code="compromised",
        authority_key_id="recovery-authority-one",
        recovery_authority_key=authority_one_new, replacement_key=first_replacement,
    )
    second_revocation = SQLiteInvitationRegistry.create_recovery_delivery_anchor_key_revocation(
        anchor_id="consent-anchor", revoked_key_id="intermediate-anchor-key",
        effective_sequence=3, issued_at="2026-12-13T00:12:00+00:00",
        reason_code="second-compromise", authority_key_id="recovery-authority-two",
        recovery_authority_key=authority_two,
    )
    second_recovery = SQLiteInvitationRegistry.create_recovery_delivery_anchor_key_recovery(
        anchor_id="consent-anchor", revoked_key_id="intermediate-anchor-key",
        replacement_key_id="final-anchor-key", effective_sequence=3,
        issued_at="2026-12-13T00:12:00+00:00", reason_code="second-compromise",
        authority_key_id="recovery-authority-two",
        recovery_authority_key=authority_two, replacement_key=second_replacement,
    )
    trust = {
        "anchor_id": "consent-anchor", "initial_key_id": "independent-anchor-key",
        "initial_key": keys["receipt_keys"]["independent-anchor-key"], "rotations": [],
        "revocations": [
            {"certificate": first_revocation, "authority_key": authority_one_new},
            {"certificate": second_revocation, "authority_key": authority_two},
        ],
        "recoveries": [
            {"certificate": first_recovery, "authority_key": authority_one_new,
             "replacement_key": first_replacement},
            {"certificate": second_recovery, "authority_key": authority_two,
             "replacement_key": second_replacement},
        ],
        "recovery_authority_keys": {
            "recovery-authority-one": authority_one_old,
            "recovery-authority-two": authority_two,
        },
        "recovery_authority_histories": {
            "recovery-authority-one": {
                "initial_key_id": "authority-one-root-v1",
                "rotations": [{
                    "rotation": authority_rotation,
                    "old_key": authority_one_old, "new_key": authority_one_new,
                }],
            },
        },
        "checkpoint_keys": keys["checkpoint_keys"], "package_key": keys["package_key"],
        "expected_package_key_id": keys["package_key_id"],
    }
    result = SQLiteInvitationRegistry.verify_consent_revocation_anchor_receipt_export_with_recovery_history(
        package, **trust
    )
    assert result["verified"] is True
    assert result["verified_recovery_count"] == 2
    assert result["verified_recovery_authority_rotation_count"] == 1
    assert result["recovered_key_ids"] == ["intermediate-anchor-key", "final-anchor-key"]
    progression = SQLiteInvitationRegistry.verify_consent_revocation_anchor_receipt_export_progression_with_recovery_history(
        package, package, **trust
    )
    assert progression["verified"] is True
    assert progression["verified_recovery_authority_rotation_count"] == 1


def test_consent_receipt_recovery_rejects_retired_authority_key_after_cutover(registry):
    keys = _consent_receipt_export_fixture(registry, suffix="retired-authority")
    package = registry.export_consent_revocation_anchor_receipts(
        receipt_keys=keys["receipt_keys"], checkpoint_keys=keys["checkpoint_keys"],
        package_key=keys["package_key"], package_key_id=keys["package_key_id"],
    )
    old_authority = b"a" * 32
    new_authority = b"b" * 32
    replacement = b"c" * 32
    rotation = SQLiteInvitationRegistry.create_consent_recovery_authority_rotation(
        authority_id="authority-rotated", old_key_id="root-v1", new_key_id="root-v2",
        effective_sequence=2, issued_at="2026-12-13T00:13:00+00:00",
        old_key=old_authority, new_key=new_authority,
    )
    revocation = SQLiteInvitationRegistry.create_recovery_delivery_anchor_key_revocation(
        anchor_id="consent-anchor", revoked_key_id="independent-anchor-key",
        effective_sequence=2, issued_at="2026-12-13T00:14:00+00:00",
        reason_code="compromised", authority_key_id="authority-rotated",
        recovery_authority_key=old_authority,
    )
    recovery = SQLiteInvitationRegistry.create_recovery_delivery_anchor_key_recovery(
        anchor_id="consent-anchor", revoked_key_id="independent-anchor-key",
        replacement_key_id="new-anchor-key", effective_sequence=2,
        issued_at="2026-12-13T00:14:00+00:00", reason_code="compromised",
        authority_key_id="authority-rotated", recovery_authority_key=old_authority,
        replacement_key=replacement,
    )
    with pytest.raises(ValueError, match="does not match the verified cutover history"):
        SQLiteInvitationRegistry.verify_consent_revocation_anchor_receipt_export_with_recovery_history(
            package, anchor_id="consent-anchor", initial_key_id="independent-anchor-key",
            initial_key=keys["receipt_keys"]["independent-anchor-key"], rotations=[],
            revocations=[{"certificate": revocation, "authority_key": old_authority}],
            recoveries=[{"certificate": recovery, "authority_key": old_authority,
                         "replacement_key": replacement}],
            recovery_authority_keys={"authority-rotated": old_authority},
            recovery_authority_histories={"authority-rotated": {
                "initial_key_id": "root-v1",
                "rotations": [{"rotation": rotation, "old_key": old_authority,
                               "new_key": new_authority}],
            }},
            checkpoint_keys=keys["checkpoint_keys"], package_key=keys["package_key"],
            expected_package_key_id=keys["package_key_id"],
        )


def test_consent_recovery_authority_rotation_requires_both_key_proofs():
    old_key, new_key = b"g" * 32, b"h" * 32
    certificate = SQLiteInvitationRegistry.create_consent_recovery_authority_rotation(
        authority_id="authority-x", old_key_id="root-x1", new_key_id="root-x2",
        effective_sequence=5, issued_at="2026-12-13T00:15:00+00:00",
        old_key=old_key, new_key=new_key,
    )
    verified = SQLiteInvitationRegistry.verify_consent_recovery_authority_rotation(
        certificate, old_key=old_key, new_key=new_key,
        expected_authority_id="authority-x", expected_old_key_id="root-x1",
        expected_new_key_id="root-x2",
    )
    assert verified["verified"] is True
    with pytest.raises(ValueError, match="replacement-key proof"):
        SQLiteInvitationRegistry.verify_consent_recovery_authority_rotation(
            certificate, old_key=old_key, new_key=b"z" * 32,
            expected_authority_id="authority-x", expected_old_key_id="root-x1",
            expected_new_key_id="root-x2",
        )


def test_consent_recovery_authority_compromise_uses_independent_emergency_root(registry):
    keys = _consent_receipt_export_fixture(registry, suffix="authority-emergency")
    package = registry.export_consent_revocation_anchor_receipts(
        receipt_keys=keys["receipt_keys"], checkpoint_keys=keys["checkpoint_keys"],
        package_key=keys["package_key"], package_key_id=keys["package_key_id"],
    )
    compromised = b"i" * 32
    emergency_root = b"j" * 32
    replacement_authority = b"k" * 32
    replacement_anchor = b"l" * 32
    authority_revocation = SQLiteInvitationRegistry.create_consent_recovery_authority_revocation(
        authority_id="anchor-recovery-authority", revoked_key_id="authority-v1",
        effective_sequence=2, issued_at="2026-12-13T00:20:00+00:00",
        reason_code="authority-compromised", recovery_authority_id="independent-root",
        recovery_authority_key=emergency_root,
    )
    authority_recovery = SQLiteInvitationRegistry.create_consent_recovery_authority_recovery(
        authority_id="anchor-recovery-authority", revoked_key_id="authority-v1",
        replacement_key_id="authority-v2", effective_sequence=2,
        issued_at="2026-12-13T00:20:00+00:00", reason_code="authority-compromised",
        recovery_authority_id="independent-root", recovery_authority_key=emergency_root,
        replacement_key=replacement_authority,
    )
    anchor_revocation = SQLiteInvitationRegistry.create_recovery_delivery_anchor_key_revocation(
        anchor_id="consent-anchor", revoked_key_id="independent-anchor-key",
        effective_sequence=3, issued_at="2026-12-13T00:21:00+00:00",
        reason_code="anchor-compromised", authority_key_id="anchor-recovery-authority",
        recovery_authority_key=replacement_authority,
    )
    anchor_recovery = SQLiteInvitationRegistry.create_recovery_delivery_anchor_key_recovery(
        anchor_id="consent-anchor", revoked_key_id="independent-anchor-key",
        replacement_key_id="anchor-v2", effective_sequence=3,
        issued_at="2026-12-13T00:21:00+00:00", reason_code="anchor-compromised",
        authority_key_id="anchor-recovery-authority",
        recovery_authority_key=replacement_authority, replacement_key=replacement_anchor,
    )
    result = SQLiteInvitationRegistry.verify_consent_revocation_anchor_receipt_export_with_recovery_history(
        package, anchor_id="consent-anchor", initial_key_id="independent-anchor-key",
        initial_key=keys["receipt_keys"]["independent-anchor-key"], rotations=[],
        revocations=[{"certificate": anchor_revocation, "authority_key": replacement_authority}],
        recoveries=[{"certificate": anchor_recovery, "authority_key": replacement_authority,
                     "replacement_key": replacement_anchor}],
        recovery_authority_keys={"anchor-recovery-authority": compromised},
        recovery_authority_histories={"anchor-recovery-authority": {
            "initial_key_id": "authority-v1", "rotations": [],
            "revocations": [{"certificate": authority_revocation,
                             "recovery_authority_key": emergency_root}],
            "recoveries": [{"certificate": authority_recovery,
                            "recovery_authority_key": emergency_root,
                            "replacement_key": replacement_authority}],
        }},
        authority_recovery_keys={"independent-root": emergency_root},
        checkpoint_keys=keys["checkpoint_keys"], package_key=keys["package_key"],
        expected_package_key_id=keys["package_key_id"],
    )
    assert result["verified"] is True
    assert result["verified_recovery_count"] == 1
    assert result["recovered_key_ids"] == ["anchor-v2"]


def test_consent_recovery_authority_emergency_recovery_rejects_untrusted_root(registry):
    keys = _consent_receipt_export_fixture(registry, suffix="authority-untrusted")
    package = registry.export_consent_revocation_anchor_receipts(
        receipt_keys=keys["receipt_keys"], checkpoint_keys=keys["checkpoint_keys"],
        package_key=keys["package_key"], package_key_id=keys["package_key_id"],
    )
    compromised, root, replacement = b"m" * 32, b"n" * 32, b"o" * 32
    revocation = SQLiteInvitationRegistry.create_consent_recovery_authority_revocation(
        authority_id="authority-z", revoked_key_id="authority-z-v1",
        effective_sequence=2, issued_at="2026-12-13T00:22:00+00:00",
        reason_code="compromised", recovery_authority_id="root-z",
        recovery_authority_key=root,
    )
    recovery = SQLiteInvitationRegistry.create_consent_recovery_authority_recovery(
        authority_id="authority-z", revoked_key_id="authority-z-v1",
        replacement_key_id="authority-z-v2", effective_sequence=2,
        issued_at="2026-12-13T00:22:00+00:00", reason_code="compromised",
        recovery_authority_id="root-z", recovery_authority_key=root,
        replacement_key=replacement,
    )
    with pytest.raises(ValueError, match="not independently trusted"):
        SQLiteInvitationRegistry.verify_consent_revocation_anchor_receipt_export_with_recovery_history(
            package, anchor_id="consent-anchor", initial_key_id="independent-anchor-key",
            initial_key=keys["receipt_keys"]["independent-anchor-key"], rotations=[],
            revocations=[], recoveries=[],
            recovery_authority_keys={"authority-z": compromised},
            recovery_authority_histories={"authority-z": {
                "initial_key_id": "authority-z-v1", "rotations": [],
                "revocations": [{"certificate": revocation, "recovery_authority_key": root}],
                "recoveries": [{"certificate": recovery, "recovery_authority_key": root,
                                "replacement_key": replacement}],
            }},
            authority_recovery_keys={},
            checkpoint_keys=keys["checkpoint_keys"], package_key=keys["package_key"],
            expected_package_key_id=keys["package_key_id"],
        )


def test_consent_recovery_authority_revocation_requires_exactly_one_replacement():
    root = b"q" * 32
    revoked = SQLiteInvitationRegistry.create_consent_recovery_authority_revocation(
        authority_id="authority-a", revoked_key_id="authority-a-v1",
        effective_sequence=4, issued_at="2026-12-13T00:23:00+00:00",
        reason_code="compromised", recovery_authority_id="root-a",
        recovery_authority_key=root,
    )
    assert revoked["authority_id"] == "authority-a"
    with pytest.raises(ValueError, match="distinct recovery authority"):
        SQLiteInvitationRegistry.create_consent_recovery_authority_revocation(
            authority_id="authority-a", revoked_key_id="authority-a-v1",
            effective_sequence=4, issued_at="2026-12-13T00:23:00+00:00",
            reason_code="compromised", recovery_authority_id="authority-a",
            recovery_authority_key=root,
        )


def test_consent_recovery_authority_delegation_supports_bounded_multilevel_chain():
    root, first, second = b"r" * 32, b"s" * 32, b"t" * 32
    first_cert = SQLiteInvitationRegistry.create_consent_recovery_authority_delegation(
        issuer_authority_id="root-authority", issuer_key_id="root-v1",
        delegate_authority_id="delegate-one", delegate_key_id="delegate-one-v1",
        authority_ids=["authority-target", "delegate-two"],
        min_sequence=5, max_sequence=20, can_delegate=True,
        issued_at="2026-12-13T01:00:00+00:00", issuer_key=root, delegate_key=first,
    )
    second_cert = SQLiteInvitationRegistry.create_consent_recovery_authority_delegation(
        issuer_authority_id="delegate-one", issuer_key_id="delegate-one-v1",
        delegate_authority_id="delegate-two", delegate_key_id="delegate-two-v1",
        authority_ids=["authority-target"], min_sequence=7, max_sequence=15,
        can_delegate=False, issued_at="2026-12-13T01:01:00+00:00",
        issuer_key=first, delegate_key=second,
    )
    keys, grants = SQLiteInvitationRegistry._verified_consent_recovery_authority_delegations(
        {"root-authority": root},
        [{"certificate": first_cert, "issuer_key": root, "delegate_key": first},
         {"certificate": second_cert, "issuer_key": first, "delegate_key": second}],
    )
    assert keys["delegate-two"] == second
    assert grants["delegate-two"]["scope"] == ["authority-target"]
    assert grants["delegate-two"]["min"] == 7
    assert grants["delegate-two"]["max"] == 15
    assert grants["delegate-two"]["depth"] == 2


def test_consent_recovery_authority_delegation_rejects_scope_escalation():
    root, first, second = b"u" * 32, b"v" * 32, b"w" * 32
    parent = SQLiteInvitationRegistry.create_consent_recovery_authority_delegation(
        issuer_authority_id="root-scope", issuer_key_id="root-v1",
        delegate_authority_id="delegate-scope", delegate_key_id="delegate-v1",
        authority_ids=["authority-allowed"], min_sequence=3, max_sequence=12,
        can_delegate=True, issued_at="2026-12-13T01:02:00+00:00",
        issuer_key=root, delegate_key=first,
    )
    child = SQLiteInvitationRegistry.create_consent_recovery_authority_delegation(
        issuer_authority_id="delegate-scope", issuer_key_id="delegate-v1",
        delegate_authority_id="child-scope", delegate_key_id="child-v1",
        authority_ids=["authority-forbidden"], min_sequence=4, max_sequence=10,
        can_delegate=False, issued_at="2026-12-13T01:03:00+00:00",
        issuer_key=first, delegate_key=second,
    )
    with pytest.raises(ValueError, match="scope"):
        SQLiteInvitationRegistry._verified_consent_recovery_authority_delegations(
            {"root-scope": root},
            [{"certificate": parent, "issuer_key": root, "delegate_key": first},
             {"certificate": child, "issuer_key": first, "delegate_key": second}],
        )


def test_consent_recovery_authority_delegation_rejects_wrong_delegate_proof():
    root, delegate = b"x" * 32, b"y" * 32
    cert = SQLiteInvitationRegistry.create_consent_recovery_authority_delegation(
        issuer_authority_id="root-proof", issuer_key_id="root-v1",
        delegate_authority_id="delegate-proof", delegate_key_id="delegate-v1",
        authority_ids=["authority-proof"], min_sequence=1, max_sequence=8,
        can_delegate=False, issued_at="2026-12-13T01:04:00+00:00",
        issuer_key=root, delegate_key=delegate,
    )
    with pytest.raises(ValueError, match="proof of possession"):
        SQLiteInvitationRegistry._verified_consent_recovery_authority_delegations(
            {"root-proof": root},
            [{"certificate": cert, "issuer_key": root, "delegate_key": b"z" * 32}],
        )


def test_consent_recovery_authority_delegation_revocation_is_issuer_signed_and_inclusive():
    root, delegate = b"R" * 32, b"D" * 32
    grant = SQLiteInvitationRegistry.create_consent_recovery_authority_delegation(
        issuer_authority_id="root-revoke", issuer_key_id="root-v1",
        delegate_authority_id="delegate-revoke", delegate_key_id="delegate-v1",
        authority_ids=["authority-revoke"], min_sequence=2, max_sequence=20,
        can_delegate=True, issued_at="2026-12-13T02:00:00+00:00",
        issuer_key=root, delegate_key=delegate,
    )
    revoke = SQLiteInvitationRegistry.create_consent_recovery_authority_delegation_revocation(
        issuer_authority_id="root-revoke", issuer_key_id="root-v1",
        delegate_authority_id="delegate-revoke", delegate_key_id="delegate-v1",
        effective_sequence=10, issued_at="2026-12-13T02:01:00+00:00",
        reason_code="key_compromise", issuer_key=root,
    )
    keys, grants = SQLiteInvitationRegistry._verified_consent_recovery_authority_delegations(
        {"root-revoke": root},
        [{"certificate": grant, "issuer_key": root, "delegate_key": delegate}],
        [{"certificate": revoke, "issuer_key": root}],
    )
    assert keys["delegate-revoke"] == delegate
    assert grants["delegate-revoke"]["revoked_at"] == 10


def test_consent_recovery_authority_delegation_revocation_rejects_wrong_issuer():
    root, delegate, impostor = b"A" * 32, b"B" * 32, b"C" * 32
    grant = SQLiteInvitationRegistry.create_consent_recovery_authority_delegation(
        issuer_authority_id="root-wrong", issuer_key_id="root-v1",
        delegate_authority_id="delegate-wrong", delegate_key_id="delegate-v1",
        authority_ids=["authority-wrong"], min_sequence=1, max_sequence=9,
        can_delegate=False, issued_at="2026-12-13T02:02:00+00:00",
        issuer_key=root, delegate_key=delegate,
    )
    revoke = SQLiteInvitationRegistry.create_consent_recovery_authority_delegation_revocation(
        issuer_authority_id="root-wrong", issuer_key_id="root-v1",
        delegate_authority_id="delegate-wrong", delegate_key_id="delegate-v1",
        effective_sequence=5, issued_at="2026-12-13T02:03:00+00:00",
        reason_code="key_compromise", issuer_key=root,
    )
    with pytest.raises(ValueError, match="signer"):
        SQLiteInvitationRegistry._verified_consent_recovery_authority_delegations(
            {"root-wrong": root},
            [{"certificate": grant, "issuer_key": root, "delegate_key": delegate}],
            [{"certificate": revoke, "issuer_key": impostor}],
        )


def test_consent_recovery_authority_delegation_revocation_rejects_duplicate_and_out_of_grant_cutover():
    root, delegate = b"E" * 32, b"F" * 32
    grant = SQLiteInvitationRegistry.create_consent_recovery_authority_delegation(
        issuer_authority_id="root-dup", issuer_key_id="root-v1",
        delegate_authority_id="delegate-dup", delegate_key_id="delegate-v1",
        authority_ids=["authority-dup"], min_sequence=3, max_sequence=8,
        can_delegate=False, issued_at="2026-12-13T02:04:00+00:00",
        issuer_key=root, delegate_key=delegate,
    )
    revoke = SQLiteInvitationRegistry.create_consent_recovery_authority_delegation_revocation(
        issuer_authority_id="root-dup", issuer_key_id="root-v1",
        delegate_authority_id="delegate-dup", delegate_key_id="delegate-v1",
        effective_sequence=9, issued_at="2026-12-13T02:05:00+00:00",
        reason_code="key_compromise", issuer_key=root,
    )
    entry = {"certificate": revoke, "issuer_key": root}
    with pytest.raises(ValueError, match="lifetime"):
        SQLiteInvitationRegistry._verified_consent_recovery_authority_delegations(
            {"root-dup": root},
            [{"certificate": grant, "issuer_key": root, "delegate_key": delegate}],
            [entry],
        )


def test_consent_recovery_authority_parent_revocation_cascades_to_descendants():
    root, first, second = b"G" * 32, b"H" * 32, b"I" * 32
    parent = SQLiteInvitationRegistry.create_consent_recovery_authority_delegation(
        issuer_authority_id="root-cascade", issuer_key_id="root-v1",
        delegate_authority_id="delegate-parent", delegate_key_id="parent-v1",
        authority_ids=["authority-cascade"], min_sequence=1, max_sequence=20,
        can_delegate=True, issued_at="2026-12-13T02:06:00+00:00",
        issuer_key=root, delegate_key=first,
    )
    child = SQLiteInvitationRegistry.create_consent_recovery_authority_delegation(
        issuer_authority_id="delegate-parent", issuer_key_id="parent-v1",
        delegate_authority_id="delegate-child", delegate_key_id="child-v1",
        authority_ids=["authority-cascade"], min_sequence=2, max_sequence=18,
        can_delegate=False, issued_at="2026-12-13T02:07:00+00:00",
        issuer_key=first, delegate_key=second,
    )
    revoke = SQLiteInvitationRegistry.create_consent_recovery_authority_delegation_revocation(
        issuer_authority_id="root-cascade", issuer_key_id="root-v1",
        delegate_authority_id="delegate-parent", delegate_key_id="parent-v1",
        effective_sequence=10, issued_at="2026-12-13T02:08:00+00:00",
        reason_code="key_compromise", issuer_key=root,
    )
    _keys, grants = SQLiteInvitationRegistry._verified_consent_recovery_authority_delegations(
        {"root-cascade": root},
        [{"certificate": parent, "issuer_key": root, "delegate_key": first},
         {"certificate": child, "issuer_key": first, "delegate_key": second}],
        [{"certificate": revoke, "issuer_key": root}],
    )
    assert grants["delegate-parent"]["revoked_at"] == 10
    assert grants["delegate-child"]["revoked_at"] == 10


def test_consent_delegation_evidence_export_verifies_without_exporting_keys():
    root, delegate, package_key = b"J" * 32, b"K" * 32, b"L" * 32
    cert = SQLiteInvitationRegistry.create_consent_recovery_authority_delegation(
        issuer_authority_id="root-portable", issuer_key_id="root-portable-v1",
        delegate_authority_id="delegate-portable", delegate_key_id="delegate-portable-v1",
        authority_ids=["authority-portable"], min_sequence=1, max_sequence=12,
        can_delegate=False, issued_at="2026-12-13T03:00:00+00:00",
        issuer_key=root, delegate_key=delegate,
    )
    package = SQLiteInvitationRegistry.create_consent_recovery_authority_delegation_evidence_export(
        delegations=[{"certificate": cert, "issuer_key": root, "delegate_key": delegate}],
        package_key_id="portable-package-v1", package_key=package_key,
    )
    assert "issuer_key" not in package["delegations"][0]
    assert "delegate_key" not in package["delegations"][0]
    result = SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_evidence_export(
        package, trusted_roots={"root-portable": root},
        authority_keys={"root-portable-v1": root, "delegate-portable-v1": delegate},
        package_key=package_key, expected_package_key_id="portable-package-v1",
    )
    assert result["valid"] is True
    assert result["delegation_count"] == 1
    assert result["active_authority_ids"] == ["delegate-portable"]


def test_consent_delegation_evidence_export_rejects_tampering_and_missing_keys():
    root, delegate, package_key = b"M" * 32, b"N" * 32, b"O" * 32
    cert = SQLiteInvitationRegistry.create_consent_recovery_authority_delegation(
        issuer_authority_id="root-tamper", issuer_key_id="root-tamper-v1",
        delegate_authority_id="delegate-tamper", delegate_key_id="delegate-tamper-v1",
        authority_ids=["authority-tamper"], min_sequence=1, max_sequence=9,
        can_delegate=False, issued_at="2026-12-13T03:01:00+00:00",
        issuer_key=root, delegate_key=delegate,
    )
    package = SQLiteInvitationRegistry.create_consent_recovery_authority_delegation_evidence_export(
        delegations=[{"certificate": cert, "issuer_key": root, "delegate_key": delegate}],
        package_key_id="portable-package-v2", package_key=package_key,
    )
    tampered = dict(package)
    tampered["delegations"] = []
    with pytest.raises(ValueError, match="digest"):
        SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_evidence_export(
            tampered, trusted_roots={"root-tamper": root},
            authority_keys={"root-tamper-v1": root, "delegate-tamper-v1": delegate},
            package_key=package_key, expected_package_key_id="portable-package-v2",
        )
    with pytest.raises(ValueError, match="missing caller-held"):
        SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_evidence_export(
            package, trusted_roots={"root-tamper": root},
            authority_keys={"root-tamper-v1": root},
            package_key=package_key, expected_package_key_id="portable-package-v2",
        )

    with pytest.raises(ValueError, match="mismatches caller-held"):
        SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_evidence_export(
            package, trusted_roots={"root-tamper": root},
            authority_keys={"root-tamper-v1": b"Z" * 32, "delegate-tamper-v1": delegate},
            package_key=package_key, expected_package_key_id="portable-package-v2",
        )


def test_consent_delegation_evidence_progression_rejects_rollback_and_accepts_revocation_append():
    root, delegate, package_key = b"P" * 32, b"Q" * 32, b"S" * 32
    cert = SQLiteInvitationRegistry.create_consent_recovery_authority_delegation(
        issuer_authority_id="root-progress", issuer_key_id="root-progress-v1",
        delegate_authority_id="delegate-progress", delegate_key_id="delegate-progress-v1",
        authority_ids=["authority-progress"], min_sequence=1, max_sequence=15,
        can_delegate=False, issued_at="2026-12-13T03:02:00+00:00",
        issuer_key=root, delegate_key=delegate,
    )
    entry = {"certificate": cert, "issuer_key": root, "delegate_key": delegate}
    revoke = SQLiteInvitationRegistry.create_consent_recovery_authority_delegation_revocation(
        issuer_authority_id="root-progress", issuer_key_id="root-progress-v1",
        delegate_authority_id="delegate-progress", delegate_key_id="delegate-progress-v1",
        effective_sequence=8, issued_at="2026-12-13T03:03:00+00:00",
        reason_code="key_compromise", issuer_key=root,
    )
    old = SQLiteInvitationRegistry.create_consent_recovery_authority_delegation_evidence_export(
        delegations=[entry], package_key_id="portable-progress-v1", package_key=package_key,
    )
    new = SQLiteInvitationRegistry.create_consent_recovery_authority_delegation_evidence_export(
        delegations=[entry], revocations=[{"certificate": revoke, "issuer_key": root}],
        package_key_id="portable-progress-v1", package_key=package_key,
    )
    kwargs = dict(trusted_roots={"root-progress": root},
                  authority_keys={"root-progress-v1": root, "delegate-progress-v1": delegate},
                  package_key=package_key, expected_package_key_id="portable-progress-v1")
    result = SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_evidence_progression(old, new, **kwargs)
    assert result["valid"] is True
    with pytest.raises(ValueError, match="rollback or fork"):
        SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_evidence_progression(new, old, **kwargs)


def test_consent_delegation_checkpoint_binds_verified_evidence_and_external_key():
    root, delegate, package_key, checkpoint_key = b"U"*32, b"V"*32, b"W"*32, b"X"*32
    cert = SQLiteInvitationRegistry.create_consent_recovery_authority_delegation(
        issuer_authority_id="root-checkpoint", issuer_key_id="root-checkpoint-v1",
        delegate_authority_id="delegate-checkpoint", delegate_key_id="delegate-checkpoint-v1",
        authority_ids=["authority-checkpoint"], min_sequence=1, max_sequence=18,
        can_delegate=False, issued_at="2026-12-13T04:00:00+00:00",
        issuer_key=root, delegate_key=delegate,
    )
    package = SQLiteInvitationRegistry.create_consent_recovery_authority_delegation_evidence_export(
        delegations=[{"certificate": cert, "issuer_key": root, "delegate_key": delegate}],
        package_key_id="checkpoint-package-v1", package_key=package_key)
    trust = dict(trusted_roots={"root-checkpoint": root},
                 authority_keys={"root-checkpoint-v1": root, "delegate-checkpoint-v1": delegate},
                 package_key=package_key, expected_package_key_id="checkpoint-package-v1")
    checkpoint = SQLiteInvitationRegistry.create_consent_recovery_authority_delegation_checkpoint(
        package, **trust, checkpoint_key_id="external-anchor-v1", checkpoint_key=checkpoint_key)
    verified = SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_checkpoint(
        package, checkpoint, **trust, checkpoint_key=checkpoint_key,
        expected_checkpoint_key_id="external-anchor-v1")
    assert verified["valid"] is True
    tampered = dict(checkpoint)
    tampered["revocation_count"] = 1
    with pytest.raises(ValueError, match="binding or signature"):
        SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_checkpoint(
            package, tampered, **trust, checkpoint_key=checkpoint_key,
            expected_checkpoint_key_id="external-anchor-v1")


def test_consent_delegation_checkpoint_progression_rejects_rollback_and_accepts_append():
    root, delegate, package_key, checkpoint_key = b"Y"*32, b"Z"*32, b"a"*32, b"b"*32
    cert = SQLiteInvitationRegistry.create_consent_recovery_authority_delegation(
        issuer_authority_id="root-cp-progress", issuer_key_id="root-cp-progress-v1",
        delegate_authority_id="delegate-cp-progress", delegate_key_id="delegate-cp-progress-v1",
        authority_ids=["authority-cp-progress"], min_sequence=1, max_sequence=20,
        can_delegate=False, issued_at="2026-12-13T04:01:00+00:00",
        issuer_key=root, delegate_key=delegate)
    entry={"certificate":cert,"issuer_key":root,"delegate_key":delegate}
    revoke=SQLiteInvitationRegistry.create_consent_recovery_authority_delegation_revocation(
        issuer_authority_id="root-cp-progress", issuer_key_id="root-cp-progress-v1",
        delegate_authority_id="delegate-cp-progress", delegate_key_id="delegate-cp-progress-v1",
        effective_sequence=10, issued_at="2026-12-13T04:02:00+00:00",
        reason_code="key_compromise", issuer_key=root)
    old=SQLiteInvitationRegistry.create_consent_recovery_authority_delegation_evidence_export(
        delegations=[entry],package_key_id="cp-progress-v1",package_key=package_key)
    new=SQLiteInvitationRegistry.create_consent_recovery_authority_delegation_evidence_export(
        delegations=[entry],revocations=[{"certificate":revoke,"issuer_key":root}],
        package_key_id="cp-progress-v1",package_key=package_key)
    trust=dict(trusted_roots={"root-cp-progress":root},
               authority_keys={"root-cp-progress-v1":root,"delegate-cp-progress-v1":delegate},
               package_key=package_key,expected_package_key_id="cp-progress-v1")
    def cp(pkg):
        return SQLiteInvitationRegistry.create_consent_recovery_authority_delegation_checkpoint(
            pkg,**trust,checkpoint_key_id="independent-cp-v1",checkpoint_key=checkpoint_key)
    old_cp,new_cp=cp(old),cp(new)
    result=SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_checkpoint_progression(
        old,new,old_cp,new_cp,**trust,checkpoint_key=checkpoint_key,
        expected_checkpoint_key_id="independent-cp-v1")
    assert result["valid"] is True and result["advanced"] is True
    with pytest.raises(ValueError,match="rollback or fork|rollback"):
        SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_checkpoint_progression(
            new,old,new_cp,old_cp,**trust,checkpoint_key=checkpoint_key,
            expected_checkpoint_key_id="independent-cp-v1")


def test_consent_delegation_checkpoint_registry_retains_idempotently_and_verifies_chain(tmp_path):
    root, delegate, package_key, checkpoint_key = b"c"*32, b"d"*32, b"e"*32, b"f"*32
    cert=SQLiteInvitationRegistry.create_consent_recovery_authority_delegation(
        issuer_authority_id="root-registry",issuer_key_id="root-registry-v1",
        delegate_authority_id="delegate-registry",delegate_key_id="delegate-registry-v1",
        authority_ids=["authority-registry"],min_sequence=1,max_sequence=22,
        can_delegate=False,issued_at="2026-12-13T05:00:00+00:00",
        issuer_key=root,delegate_key=delegate)
    package=SQLiteInvitationRegistry.create_consent_recovery_authority_delegation_evidence_export(
        delegations=[{"certificate":cert,"issuer_key":root,"delegate_key":delegate}],
        package_key_id="registry-package-v1",package_key=package_key)
    kwargs=dict(trusted_roots={"root-registry":root},
        authority_keys={"root-registry-v1":root,"delegate-registry-v1":delegate},
        package_key=package_key,expected_package_key_id="registry-package-v1",
        checkpoint_key=checkpoint_key,expected_checkpoint_key_id="registry-anchor-v1")
    checkpoint=SQLiteInvitationRegistry.create_consent_recovery_authority_delegation_checkpoint(
        package,**{k:v for k,v in kwargs.items() if k not in ("checkpoint_key","expected_checkpoint_key_id")},
        checkpoint_key_id="registry-anchor-v1",checkpoint_key=checkpoint_key)
    registry=SQLiteInvitationRegistry(str(tmp_path/"delegation-registry.db"))
    first=registry.retain_consent_recovery_authority_delegation_checkpoint(package,checkpoint,**kwargs)
    second=registry.retain_consent_recovery_authority_delegation_checkpoint(package,checkpoint,**kwargs)
    assert first["idempotent"] is False and second["idempotent"] is True
    audit=registry.verify_consent_recovery_authority_delegation_checkpoint_registry()
    assert audit["valid"] is True and audit["checkpoint_count"] == 1
    listed=registry.list_retained_consent_recovery_authority_delegation_checkpoints()
    assert len(listed)==1 and listed[0]["checkpoint_sha256"]==first["checkpoint_sha256"]


def test_consent_delegation_checkpoint_registry_rejects_bad_signature_and_limit(tmp_path):
    root, delegate, package_key, checkpoint_key = b"g"*32, b"h"*32, b"i"*32, b"j"*32
    cert=SQLiteInvitationRegistry.create_consent_recovery_authority_delegation(
        issuer_authority_id="root-registry-bad",issuer_key_id="root-registry-bad-v1",
        delegate_authority_id="delegate-registry-bad",delegate_key_id="delegate-registry-bad-v1",
        authority_ids=["authority-registry-bad"],min_sequence=1,max_sequence=22,
        can_delegate=False,issued_at="2026-12-13T05:01:00+00:00",
        issuer_key=root,delegate_key=delegate)
    package=SQLiteInvitationRegistry.create_consent_recovery_authority_delegation_evidence_export(
        delegations=[{"certificate":cert,"issuer_key":root,"delegate_key":delegate}],
        package_key_id="registry-bad-package-v1",package_key=package_key)
    common=dict(trusted_roots={"root-registry-bad":root},
        authority_keys={"root-registry-bad-v1":root,"delegate-registry-bad-v1":delegate},
        package_key=package_key,expected_package_key_id="registry-bad-package-v1")
    checkpoint=SQLiteInvitationRegistry.create_consent_recovery_authority_delegation_checkpoint(
        package,**common,checkpoint_key_id="registry-bad-anchor-v1",checkpoint_key=checkpoint_key)
    registry=SQLiteInvitationRegistry(str(tmp_path/"delegation-registry-bad.db"))
    forged=dict(checkpoint); forged["signature"]="0"*64
    with pytest.raises(ValueError,match="signature verification failed"):
        registry.retain_consent_recovery_authority_delegation_checkpoint(
            package,forged,**common,checkpoint_key=checkpoint_key,
            expected_checkpoint_key_id="registry-bad-anchor-v1")
    with pytest.raises(ValueError,match="limit"):
        registry.list_retained_consent_recovery_authority_delegation_checkpoints(limit=0)


def test_consent_delegation_checkpoint_verification_history_and_signed_checkpoint(tmp_path):
    root, delegate, package_key, checkpoint_key, history_key = b"k"*32,b"l"*32,b"m"*32,b"n"*32,b"o"*32
    cert=SQLiteInvitationRegistry.create_consent_recovery_authority_delegation(
        issuer_authority_id="root-verification-history",issuer_key_id="root-verification-history-v1",
        delegate_authority_id="delegate-verification-history",delegate_key_id="delegate-verification-history-v1",
        authority_ids=["authority-verification-history"],min_sequence=1,max_sequence=24,
        can_delegate=False,issued_at="2026-12-13T06:00:00+00:00",issuer_key=root,delegate_key=delegate)
    package=SQLiteInvitationRegistry.create_consent_recovery_authority_delegation_evidence_export(
        delegations=[{"certificate":cert,"issuer_key":root,"delegate_key":delegate}],
        package_key_id="verification-history-package-v1",package_key=package_key)
    common=dict(trusted_roots={"root-verification-history":root},
        authority_keys={"root-verification-history-v1":root,"delegate-verification-history-v1":delegate},
        package_key=package_key,expected_package_key_id="verification-history-package-v1",
        checkpoint_key=checkpoint_key,expected_checkpoint_key_id="verification-history-anchor-v1")
    checkpoint=SQLiteInvitationRegistry.create_consent_recovery_authority_delegation_checkpoint(
        package,**{k:v for k,v in common.items() if k not in ("checkpoint_key","expected_checkpoint_key_id")},
        checkpoint_key_id="verification-history-anchor-v1",checkpoint_key=checkpoint_key)
    registry=SQLiteInvitationRegistry(str(tmp_path/"verification-history.db"))
    registry.retain_consent_recovery_authority_delegation_checkpoint(package,checkpoint,**common)
    event=registry.verify_and_record_consent_recovery_authority_delegation_checkpoint(
        package,checkpoint,**common,verifier_key_id="independent-reviewer-v1")
    assert event["verified"] is True
    history=registry.verify_consent_recovery_authority_delegation_checkpoint_verification_history()
    assert history["valid"] is True and history["verification_count"]==1
    listed=registry.list_consent_recovery_authority_delegation_checkpoint_verifications(
        checkpoint_sha256=checkpoint["checkpoint_sha256"])
    assert len(listed)==1 and listed[0]["verifier_key_id"]=="independent-reviewer-v1"
    unsigned=registry.create_consent_recovery_authority_delegation_verification_checkpoint()
    signed=registry.sign_consent_recovery_authority_delegation_verification_checkpoint(
        unsigned,key=history_key,key_id="verification-history-signing-v1")
    verified=registry.verify_signed_consent_recovery_authority_delegation_verification_checkpoint(
        signed,key=history_key,expected_key_id="verification-history-signing-v1")
    assert verified["verification_count"]==1


def test_consent_delegation_verification_history_records_only_success(tmp_path):
    root, delegate, package_key, checkpoint_key = b"p"*32,b"q"*32,b"r"*32,b"s"*32
    cert=SQLiteInvitationRegistry.create_consent_recovery_authority_delegation(
        issuer_authority_id="root-verification-fail",issuer_key_id="root-verification-fail-v1",
        delegate_authority_id="delegate-verification-fail",delegate_key_id="delegate-verification-fail-v1",
        authority_ids=["authority-verification-fail"],min_sequence=1,max_sequence=24,
        can_delegate=False,issued_at="2026-12-13T06:01:00+00:00",issuer_key=root,delegate_key=delegate)
    package=SQLiteInvitationRegistry.create_consent_recovery_authority_delegation_evidence_export(
        delegations=[{"certificate":cert,"issuer_key":root,"delegate_key":delegate}],
        package_key_id="verification-fail-package-v1",package_key=package_key)
    common=dict(trusted_roots={"root-verification-fail":root},
        authority_keys={"root-verification-fail-v1":root,"delegate-verification-fail-v1":delegate},
        package_key=package_key,expected_package_key_id="verification-fail-package-v1",
        checkpoint_key=checkpoint_key,expected_checkpoint_key_id="verification-fail-anchor-v1")
    checkpoint=SQLiteInvitationRegistry.create_consent_recovery_authority_delegation_checkpoint(
        package,**{k:v for k,v in common.items() if k not in ("checkpoint_key","expected_checkpoint_key_id")},
        checkpoint_key_id="verification-fail-anchor-v1",checkpoint_key=checkpoint_key)
    registry=SQLiteInvitationRegistry(str(tmp_path/"verification-fail.db"))
    registry.retain_consent_recovery_authority_delegation_checkpoint(package,checkpoint,**common)
    forged=dict(checkpoint); forged["signature"]="0"*64
    with pytest.raises(ValueError,match="signature verification failed"):
        registry.verify_and_record_consent_recovery_authority_delegation_checkpoint(
            package,forged,**common,verifier_key_id="reviewer-v1")
    history=registry.verify_consent_recovery_authority_delegation_checkpoint_verification_history()
    assert history["verification_count"]==0 and history["valid"] is True


def test_consent_delegation_verification_history_portable_export_and_progression(tmp_path):
    root, delegate, package_key, checkpoint_key, history_key = b"t"*32,b"u"*32,b"v"*32,b"w"*32,b"x"*32
    cert=SQLiteInvitationRegistry.create_consent_recovery_authority_delegation(
        issuer_authority_id="root-portable-history",issuer_key_id="root-portable-history-v1",
        delegate_authority_id="delegate-portable-history",delegate_key_id="delegate-portable-history-v1",
        authority_ids=["authority-portable-history"],min_sequence=1,max_sequence=24,
        can_delegate=False,issued_at="2026-12-13T06:02:00+00:00",issuer_key=root,delegate_key=delegate)
    package=SQLiteInvitationRegistry.create_consent_recovery_authority_delegation_evidence_export(
        delegations=[{"certificate":cert,"issuer_key":root,"delegate_key":delegate}],
        package_key_id="portable-history-package-v1",package_key=package_key)
    args=dict(trusted_roots={"root-portable-history":root},
        authority_keys={"root-portable-history-v1":root,"delegate-portable-history-v1":delegate},
        package_key=package_key,expected_package_key_id="portable-history-package-v1",
        checkpoint_key=checkpoint_key,expected_checkpoint_key_id="portable-history-anchor-v1")
    checkpoint=SQLiteInvitationRegistry.create_consent_recovery_authority_delegation_checkpoint(
        package,**{k:v for k,v in args.items() if k not in ("checkpoint_key","expected_checkpoint_key_id")},
        checkpoint_key_id="portable-history-anchor-v1",checkpoint_key=checkpoint_key)
    registry=SQLiteInvitationRegistry(str(tmp_path/"portable-history.db"))
    registry.retain_consent_recovery_authority_delegation_checkpoint(package,checkpoint,**args)
    registry.verify_and_record_consent_recovery_authority_delegation_checkpoint(
        package,checkpoint,**args,verifier_key_id="portable-reviewer-v1")
    older=registry.export_consent_recovery_authority_delegation_verification_history(
        package_key=history_key,package_key_id="portable-history-export-v1")
    registry.verify_and_record_consent_recovery_authority_delegation_checkpoint(
        package,checkpoint,**args,verifier_key_id="portable-reviewer-v2")
    newer=registry.export_consent_recovery_authority_delegation_verification_history(
        package_key=history_key,package_key_id="portable-history-export-v1")
    keys={"portable-history-anchor-v1":checkpoint_key}
    result=registry.verify_consent_recovery_authority_delegation_verification_history_progression(
        older,newer,package_key=history_key,expected_package_key_id="portable-history-export-v1",
        checkpoint_keys=keys)
    assert result["valid"] and result["candidate_count"]==2
    forged=dict(newer); forged["signature"]="0"*64
    with pytest.raises(ValueError,match="signature or digest"):
        registry.verify_consent_recovery_authority_delegation_verification_history_export(
            forged,package_key=history_key,expected_package_key_id="portable-history-export-v1",
            checkpoint_keys=keys)


def test_consent_delegation_verification_export_registry_and_checkpoint(tmp_path):
    root,delegate,pkg,cpkey,exportkey,anchor=b"y"*32,b"z"*32,b"1"*32,b"2"*32,b"3"*32,b"4"*32
    cert=SQLiteInvitationRegistry.create_consent_recovery_authority_delegation(
        issuer_authority_id="root-registry-131",issuer_key_id="root-registry-131-v1",
        delegate_authority_id="delegate-registry-131",delegate_key_id="delegate-registry-131-v1",
        authority_ids=["authority-registry-131"],min_sequence=1,max_sequence=24,
        can_delegate=False,issued_at="2026-12-14T00:00:00+00:00",issuer_key=root,delegate_key=delegate)
    package=SQLiteInvitationRegistry.create_consent_recovery_authority_delegation_evidence_export(
        delegations=[{"certificate":cert,"issuer_key":root,"delegate_key":delegate}],
        package_key_id="registry-131-package-v1",package_key=pkg)
    args=dict(trusted_roots={"root-registry-131":root},
        authority_keys={"root-registry-131-v1":root,"delegate-registry-131-v1":delegate},
        package_key=pkg,expected_package_key_id="registry-131-package-v1",
        checkpoint_key=cpkey,expected_checkpoint_key_id="registry-131-anchor-v1")
    cp=SQLiteInvitationRegistry.create_consent_recovery_authority_delegation_checkpoint(
        package,**{k:v for k,v in args.items() if k not in ("checkpoint_key","expected_checkpoint_key_id")},
        checkpoint_key_id="registry-131-anchor-v1",checkpoint_key=cpkey)
    reg=SQLiteInvitationRegistry(str(tmp_path/"registry-131.db"))
    reg.retain_consent_recovery_authority_delegation_checkpoint(package,cp,**args)
    reg.verify_and_record_consent_recovery_authority_delegation_checkpoint(
        package,cp,**args,verifier_key_id="reviewer-131")
    exported=reg.export_consent_recovery_authority_delegation_verification_history(
        package_key=exportkey,package_key_id="registry-131-export-v1")
    retained=reg.retain_consent_recovery_authority_delegation_verification_history_export(
        exported,package_key=exportkey,expected_package_key_id="registry-131-export-v1",
        checkpoint_keys={"registry-131-anchor-v1":cpkey})
    assert retained["retained"] and not retained["idempotent"]
    duplicate=reg.retain_consent_recovery_authority_delegation_verification_history_export(
        exported,package_key=exportkey,expected_package_key_id="registry-131-export-v1",
        checkpoint_keys={"registry-131-anchor-v1":cpkey})
    assert duplicate["idempotent"]
    assert reg.verify_consent_recovery_authority_delegation_verification_export_registry()["export_count"]==1
    assert len(reg.list_retained_consent_recovery_authority_delegation_verification_exports())==1
    signed=reg.sign_consent_recovery_authority_delegation_verification_export_registry_checkpoint(
        reg.create_consent_recovery_authority_delegation_verification_export_registry_checkpoint(),
        key=anchor,key_id="registry-131-anchor-checkpoint-v1")
    checked=reg.verify_signed_consent_recovery_authority_delegation_verification_export_registry_checkpoint(
        signed,key=anchor,expected_key_id="registry-131-anchor-checkpoint-v1")
    assert checked["export_count"]==1


def test_consent_delegation_verification_export_anchor_receipt_lifecycle(tmp_path):
    anchor_key=b"anchor-receipt-132-key-material-32bytes"
    checkpoint_key=b"registry-checkpoint-132-key-material"
    registry=SQLiteInvitationRegistry(str(tmp_path/"anchor-receipt-132.db"))
    # Empty export registry has a valid deterministic checkpoint.
    cp=registry.create_consent_recovery_authority_delegation_verification_export_registry_checkpoint()
    signed=registry.sign_consent_recovery_authority_delegation_verification_export_registry_checkpoint(
        cp,key=checkpoint_key,key_id="registry-checkpoint-132")
    receipt=registry.sign_consent_recovery_authority_delegation_verification_anchor_receipt(
        receipt_id="anchor-receipt-132",nonce="anchor-nonce-132",anchor_key_id="independent-anchor-132",
        anchor_sequence=1,checkpoint_envelope=signed,issued_at="2026-12-14T00:00:00+00:00",anchor_key=anchor_key)
    result=registry.record_consent_recovery_authority_delegation_verification_anchor_receipt(
        receipt,anchor_key=anchor_key,expected_anchor_key_id="independent-anchor-132",
        checkpoint_envelope=signed,checkpoint_key=checkpoint_key,expected_checkpoint_key_id="registry-checkpoint-132")
    assert result["recorded"] is True
    assert registry.verify_consent_recovery_authority_delegation_verification_anchor_receipt_history()["receipt_count"]==1
    assert len(registry.list_consent_recovery_authority_delegation_verification_anchor_receipts())==1
    with pytest.raises(ValueError,match="rollback or replay"):
        registry.record_consent_recovery_authority_delegation_verification_anchor_receipt(
            receipt,anchor_key=anchor_key,expected_anchor_key_id="independent-anchor-132",
            checkpoint_envelope=signed,checkpoint_key=checkpoint_key,expected_checkpoint_key_id="registry-checkpoint-132")

    # A validly signed checkpoint at the same registry count but with a different
    # head is a fork, even when the anchor signs the conflicting receipt.
    fork_checkpoint=dict(cp)
    fork_checkpoint["head_hash"]="f"*64
    fork_canonical=json.dumps({k:fork_checkpoint[k] for k in ("format","export_count","head_hash")},
                              sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False).encode("ascii")
    fork_checkpoint["checkpoint_sha256"]=hashlib.sha256(fork_canonical).hexdigest()
    fork_signed=registry.sign_consent_recovery_authority_delegation_verification_export_registry_checkpoint(
        fork_checkpoint,key=checkpoint_key,key_id="registry-checkpoint-132")
    fork_receipt=registry.sign_consent_recovery_authority_delegation_verification_anchor_receipt(
        receipt_id="anchor-receipt-132-fork",nonce="anchor-nonce-132-fork",
        anchor_key_id="independent-anchor-132",anchor_sequence=2,
        checkpoint_envelope=fork_signed,issued_at="2026-12-14T00:01:00+00:00",anchor_key=anchor_key)
    with pytest.raises(ValueError,match="same-position fork"):
        registry.record_consent_recovery_authority_delegation_verification_anchor_receipt(
            fork_receipt,anchor_key=anchor_key,expected_anchor_key_id="independent-anchor-132",
            checkpoint_envelope=fork_signed,checkpoint_key=checkpoint_key,
            expected_checkpoint_key_id="registry-checkpoint-132")

    exported=registry.export_consent_recovery_authority_delegation_verification_anchor_receipts(
        anchor_keys={"independent-anchor-132":anchor_key},
        package_key=b"anchor-export-package-key-material-32",
        package_key_id="anchor-export-package")
    package_key=b"anchor-export-package-key-material-32"
    assert exported["payload"]["receipts"][0]["checkpoint_envelope"] == signed
    checkpoint_keys={"registry-checkpoint-132":checkpoint_key}
    verified=SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_verification_anchor_receipt_export(
        exported,anchor_keys={"independent-anchor-132":anchor_key},checkpoint_keys=checkpoint_keys,
        package_key=package_key,expected_package_key_id="anchor-export-package")
    assert verified["receipt_count"]==1
    assert SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_verification_anchor_receipt_export_progression(
        exported,exported,anchor_keys={"independent-anchor-132":anchor_key},checkpoint_keys=checkpoint_keys,
        package_key=package_key,expected_package_key_id="anchor-export-package")["verified"] is True

    with pytest.raises(ValueError,match="missing a caller-held checkpoint key"):
        SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_verification_anchor_receipt_export(
            exported,anchor_keys={"independent-anchor-132":anchor_key},checkpoint_keys={},
            package_key=package_key,expected_package_key_id="anchor-export-package")

    def resign_package(candidate):
        canonical=json.dumps(candidate["payload"],sort_keys=True,separators=(",",":"),
                             ensure_ascii=True,allow_nan=False).encode("ascii")
        candidate["export_sha256"]=hashlib.sha256(canonical).hexdigest()
        candidate["signature"]=hmac.new(package_key,canonical,hashlib.sha256).hexdigest()
        return candidate

    tampered=json.loads(json.dumps(exported))
    tampered["payload"]["receipts"][0]["checkpoint_envelope"]["signature"]="0"*64
    with pytest.raises(ValueError,match="signature or digest is invalid"):
        SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_verification_anchor_receipt_export(
            resign_package(tampered),anchor_keys={"independent-anchor-132":anchor_key},
            checkpoint_keys=checkpoint_keys,package_key=package_key,
            expected_package_key_id="anchor-export-package")

    mismatched=json.loads(json.dumps(exported))
    checkpoint=mismatched["payload"]["receipts"][0]["checkpoint_envelope"]["checkpoint"]
    checkpoint["head_hash"]="f"*64
    checkpoint_payload={k:checkpoint[k] for k in ("format","export_count","head_hash")}
    checkpoint_canonical=json.dumps(checkpoint_payload,sort_keys=True,separators=(",",":"),
                                    ensure_ascii=True,allow_nan=False).encode("ascii")
    checkpoint["checkpoint_sha256"]=hashlib.sha256(checkpoint_canonical).hexdigest()
    mismatched["payload"]["receipts"][0]["checkpoint_envelope"]=registry.sign_consent_recovery_authority_delegation_verification_export_registry_checkpoint(
        checkpoint,key=checkpoint_key,key_id="registry-checkpoint-132")
    with pytest.raises(ValueError,match="does not match its signed receipt"):
        SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_verification_anchor_receipt_export(
            resign_package(mismatched),anchor_keys={"independent-anchor-132":anchor_key},
            checkpoint_keys=checkpoint_keys,package_key=package_key,
            expected_package_key_id="anchor-export-package")

def test_consent_delegation_verification_anchor_rejects_untrusted_checkpoint_binding(tmp_path):
    registry=SQLiteInvitationRegistry(str(tmp_path/"anchor-receipt-binding.db"))
    checkpoint_key=b"checkpoint-binding-key-material-32bytes"
    anchor_key=b"anchor-binding-key-material-32bytes!!"
    cp=registry.create_consent_recovery_authority_delegation_verification_export_registry_checkpoint()
    signed=registry.sign_consent_recovery_authority_delegation_verification_export_registry_checkpoint(
        cp,key=checkpoint_key,key_id="checkpoint-binding")
    receipt=registry.sign_consent_recovery_authority_delegation_verification_anchor_receipt(
        receipt_id="receipt-binding",nonce="nonce-binding",anchor_key_id="anchor-binding",
        anchor_sequence=1,checkpoint_envelope=signed,issued_at="2026-12-14T00:01:00+00:00",
        anchor_key=anchor_key)
    tampered=dict(signed); tampered["signature"]="0"*64
    with pytest.raises(ValueError,match="signature or digest is invalid"):
        registry.record_consent_recovery_authority_delegation_verification_anchor_receipt(
            receipt,anchor_key=anchor_key,expected_anchor_key_id="anchor-binding",
            checkpoint_envelope=tampered,checkpoint_key=checkpoint_key,
            expected_checkpoint_key_id="checkpoint-binding")


def test_connect_136_anchor_key_rotation_requires_dual_proof_and_ordered_trust(tmp_path):
    old_key=b"connect-136-old-anchor-key-material-32"
    new_key=b"connect-136-new-anchor-key-material-32"
    third_key=b"connect-136-third-anchor-key-material"
    rotate=SQLiteInvitationRegistry.sign_consent_recovery_authority_delegation_verification_anchor_key_rotation(
        old_key_id="anchor-key-v1",new_key_id="anchor-key-v2",activation_sequence=12,
        issued_at="2026-12-14T00:00:00+00:00",old_key=old_key,new_key=new_key)
    verified=SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_verification_anchor_key_rotation(
        rotate,old_key=old_key,new_key=new_key,expected_old_key_id="anchor-key-v1",
        expected_new_key_id="anchor-key-v2",expected_activation_sequence=12)
    assert verified["valid"] is True

    tampered=dict(rotate)
    tampered["old_key_signature"]="0"*64
    with pytest.raises(ValueError,match="authorization or proof"):
        SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_verification_anchor_key_rotation(
            tampered,old_key=old_key,new_key=new_key,expected_old_key_id="anchor-key-v1",
            expected_new_key_id="anchor-key-v2")
    with pytest.raises(ValueError,match="both caller-held keys"):
        SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_verification_anchor_key_rotation(
            rotate,old_key=old_key,new_key=None,expected_old_key_id="anchor-key-v1",
            expected_new_key_id="anchor-key-v2")
    with pytest.raises(ValueError,match="cutover is invalid"):
        SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_verification_anchor_key_rotation(
            rotate,old_key=old_key,new_key=new_key,expected_old_key_id="anchor-key-v1",
            expected_new_key_id="anchor-key-v2",expected_activation_sequence=13)

    second=SQLiteInvitationRegistry.sign_consent_recovery_authority_delegation_verification_anchor_key_rotation(
        old_key_id="anchor-key-v2",new_key_id="anchor-key-v3",activation_sequence=25,
        issued_at="2026-12-14T00:05:00+00:00",old_key=new_key,new_key=third_key)
    trust={"anchor-key-v1":old_key,"anchor-key-v2":new_key,"anchor-key-v3":third_key}
    chain=SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_verification_anchor_key_rotation_chain(
        [rotate,second],trusted_initial_key_id="anchor-key-v1",trusted_keys=trust)
    assert chain["active_key_id"]=="anchor-key-v3"
    assert chain["rotation_count"]==2

    with pytest.raises(ValueError,match="fork, reused key, or non-increasing"):
        SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_verification_anchor_key_rotation_chain(
            [second],trusted_initial_key_id="anchor-key-v1",trusted_keys=trust)
    with pytest.raises(ValueError,match="fork, reused key, or non-increasing"):
        SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_verification_anchor_key_rotation_chain(
            [rotate,rotate],trusted_initial_key_id="anchor-key-v1",trusted_keys=trust)
    with pytest.raises(ValueError,match="trusted initial key"):
        SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_verification_anchor_key_rotation_chain(
            [rotate],trusted_initial_key_id="anchor-key-v1",trusted_keys={})


def test_connect_137_anchor_key_revocation_uses_independent_recovery_authority(tmp_path):
    recovery_key=b"connect-137-independent-recovery-authority-key"
    replacement_key=b"connect-137-new-anchor-key-material-32"
    certificate=SQLiteInvitationRegistry.sign_consent_recovery_authority_delegation_verification_anchor_key_revocation(
        revoked_key_id="anchor-key-compromised",replacement_key_id="anchor-key-recovered",
        recovery_authority_key_id="offline-recovery-authority",effective_sequence=41,
        issued_at="2026-12-14T00:00:00+00:00",reason_code="confirmed_compromise",
        recovery_authority_key=recovery_key,replacement_key=replacement_key)
    verified=SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_verification_anchor_key_revocation(
        certificate,recovery_authority_key=recovery_key,replacement_key=replacement_key,
        expected_revoked_key_id="anchor-key-compromised",
        expected_replacement_key_id="anchor-key-recovered",
        expected_recovery_authority_key_id="offline-recovery-authority",
        minimum_effective_sequence=41)
    assert verified["valid"] is True
    assert verified["revoked_key_id"]=="anchor-key-compromised"
    assert verified["effective_sequence"]==41

    # The compromised anchor key is intentionally neither required nor accepted.
    with pytest.raises(ValueError,match="both caller-held recovery keys"):
        SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_verification_anchor_key_revocation(
            certificate,recovery_authority_key=None,replacement_key=replacement_key,
            expected_revoked_key_id="anchor-key-compromised",
            expected_replacement_key_id="anchor-key-recovered",
            expected_recovery_authority_key_id="offline-recovery-authority")

    tampered=dict(certificate)
    tampered["recovery_signature"]="0"*64
    with pytest.raises(ValueError,match="authorization or replacement proof"):
        SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_verification_anchor_key_revocation(
            tampered,recovery_authority_key=recovery_key,replacement_key=replacement_key,
            expected_revoked_key_id="anchor-key-compromised",
            expected_replacement_key_id="anchor-key-recovered",
            expected_recovery_authority_key_id="offline-recovery-authority")
    with pytest.raises(ValueError,match="trust identity or effective sequence"):
        SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_verification_anchor_key_revocation(
            certificate,recovery_authority_key=recovery_key,replacement_key=replacement_key,
            expected_revoked_key_id="anchor-key-compromised",
            expected_replacement_key_id="anchor-key-recovered",
            expected_recovery_authority_key_id="untrusted-recovery-authority")
    with pytest.raises(ValueError,match="trust identity or effective sequence"):
        SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_verification_anchor_key_revocation(
            certificate,recovery_authority_key=recovery_key,replacement_key=replacement_key,
            expected_revoked_key_id="anchor-key-compromised",
            expected_replacement_key_id="anchor-key-recovered",
            expected_recovery_authority_key_id="offline-recovery-authority",
            minimum_effective_sequence=42)
    with pytest.raises(ValueError,match="reason"):
        SQLiteInvitationRegistry.sign_consent_recovery_authority_delegation_verification_anchor_key_revocation(
            revoked_key_id="anchor-key-compromised",replacement_key_id="anchor-key-recovered",
            recovery_authority_key_id="offline-recovery-authority",effective_sequence=41,
            issued_at="2026-12-14T00:00:00+00:00",reason_code="unknown",
            recovery_authority_key=recovery_key,replacement_key=replacement_key)


def test_connect_138_anchor_revocation_history_export_and_progression(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "connect-138.db")
    authority = b"connect-138-recovery-authority-key-0001"
    replacement_one = b"connect-138-replacement-anchor-key-0001"
    replacement_two = b"connect-138-replacement-anchor-key-0002"

    def certificate(revoked, replacement, sequence):
        return SQLiteInvitationRegistry.sign_consent_recovery_authority_delegation_verification_anchor_key_revocation(
            revoked_key_id=revoked, replacement_key_id=replacement,
            recovery_authority_key_id="offline-recovery-root",
            effective_sequence=sequence, issued_at=f"2026-12-14T00:00:{sequence:02d}+00:00",
            reason_code="confirmed_compromise", recovery_authority_key=authority,
            replacement_key=replacement_one if replacement == "anchor-replacement-1" else replacement_two)

    first = certificate("anchor-compromised-1", "anchor-replacement-1", 10)
    second = certificate("anchor-compromised-2", "anchor-replacement-2", 20)
    trust_authorities = {"offline-recovery-root": authority}
    trust_replacements = {"anchor-replacement-1": replacement_one,
                          "anchor-replacement-2": replacement_two}
    kwargs = {"recovery_authority_keys": trust_authorities,
              "replacement_keys": trust_replacements}

    retained = registry.retain_consent_recovery_authority_delegation_verification_anchor_key_revocation(
        first, recovery_authority_key=authority, replacement_key=replacement_one,
        expected_revoked_key_id="anchor-compromised-1",
        expected_replacement_key_id="anchor-replacement-1",
        expected_recovery_authority_key_id="offline-recovery-root")
    assert retained["verified"] is True and retained["idempotent"] is False
    duplicate = registry.retain_consent_recovery_authority_delegation_verification_anchor_key_revocation(
        first, recovery_authority_key=authority, replacement_key=replacement_one,
        expected_revoked_key_id="anchor-compromised-1",
        expected_replacement_key_id="anchor-replacement-1",
        expected_recovery_authority_key_id="offline-recovery-root")
    assert duplicate["idempotent"] is True

    package_key = b"connect-138-portable-package-signing-key-0001"
    trust = {**kwargs, "package_key": package_key,
             "expected_package_key_id": "offline-package-key"}
    # Capture the trusted prefix from the same registry before appending the
    # second revocation. Separate registries have distinct recorded_at values
    # and therefore cannot represent an identical signed history prefix.
    prefix = registry.export_consent_recovery_authority_delegation_verification_anchor_key_revocations(
        **kwargs, package_key=package_key, package_key_id="offline-package-key")

    registry.retain_consent_recovery_authority_delegation_verification_anchor_key_revocation(
        second, recovery_authority_key=authority, replacement_key=replacement_two,
        expected_revoked_key_id="anchor-compromised-2",
        expected_replacement_key_id="anchor-replacement-2",
        expected_recovery_authority_key_id="offline-recovery-root")
    assert registry.verify_consent_recovery_authority_delegation_verification_anchor_key_revocation_history(
        **kwargs)["revocation_count"] == 2
    assert len(registry.list_consent_recovery_authority_delegation_verification_anchor_key_revocations(
        limit=10, **kwargs)) == 2

    full = registry.export_consent_recovery_authority_delegation_verification_anchor_key_revocations(
        **kwargs, package_key=package_key, package_key_id="offline-package-key")
    assert SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_verification_anchor_key_revocation_export(
        full, **trust)["revocation_count"] == 2

    progression = SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_verification_anchor_key_revocation_export_progression(
        prefix, full, **trust)
    assert progression["verified"] is True
    assert progression["candidate_count"] == 2

    tampered = dict(full)
    tampered["head_hash"] = "f" * 64
    with pytest.raises(ValueError, match="digest or signature"):
        SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_verification_anchor_key_revocation_export(
            tampered, **trust)

    missing_key = dict(kwargs)
    missing_key["replacement_keys"] = {"anchor-replacement-1": replacement_one}
    with pytest.raises(ValueError):
        SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_verification_anchor_key_revocation_export(
            full, **{**missing_key, "package_key": package_key,
                     "expected_package_key_id": "offline-package-key"})

    rollback = dict(prefix)
    with pytest.raises(ValueError, match="rollback"):
        SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_verification_anchor_key_revocation_export_progression(
            full, rollback, **trust)


def test_connect_138_retained_revocation_metadata_tampering_fails_closed(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "connect-138-tamper.db")
    authority = b"connect-138-tamper-authority-key-0000001"
    replacement = b"connect-138-tamper-replacement-key-000001"
    cert = SQLiteInvitationRegistry.sign_consent_recovery_authority_delegation_verification_anchor_key_revocation(
        revoked_key_id="tampered-anchor-old", replacement_key_id="tampered-anchor-new",
        recovery_authority_key_id="tamper-recovery-root", effective_sequence=7,
        issued_at="2026-12-14T00:07:00+00:00", reason_code="lost_key",
        recovery_authority_key=authority, replacement_key=replacement)
    registry.retain_consent_recovery_authority_delegation_verification_anchor_key_revocation(
        cert, recovery_authority_key=authority, replacement_key=replacement,
        expected_revoked_key_id="tampered-anchor-old",
        expected_replacement_key_id="tampered-anchor-new",
        expected_recovery_authority_key_id="tamper-recovery-root")
    with registry._connect() as db:
        db.execute("UPDATE connect_anchor_key_revocation_history SET revoked_key_id=?",
                   ("substituted-anchor-id",))
    with pytest.raises(ValueError, match="evidence or event digest mismatch"):
        registry.verify_consent_recovery_authority_delegation_verification_anchor_key_revocation_history(
            recovery_authority_keys={"tamper-recovery-root": authority},
            replacement_keys={"tampered-anchor-new": replacement})


def test_connect_139_anchor_receipts_obey_rotation_and_revocation_cutovers(tmp_path):
    registry = SQLiteInvitationRegistry(str(tmp_path / "connect-139.db"))
    anchor_key = b"connect-139-initial-anchor-key-material-0001"
    replacement_key = b"connect-139-replacement-anchor-key-0001"
    checkpoint_key = b"connect-139-checkpoint-key-material-000001"
    recovery_key = b"connect-139-recovery-authority-key-000001"
    package_key = b"connect-139-package-signing-key-material-0001"

    checkpoint = registry.create_consent_recovery_authority_delegation_verification_export_registry_checkpoint()
    signed_checkpoint = registry.sign_consent_recovery_authority_delegation_verification_export_registry_checkpoint(
        checkpoint, key=checkpoint_key, key_id="connect-139-checkpoint")
    receipt = registry.sign_consent_recovery_authority_delegation_verification_anchor_receipt(
        receipt_id="connect-139-receipt-1", nonce="connect-139-nonce-1",
        anchor_key_id="connect-139-anchor-v1", anchor_sequence=1,
        checkpoint_envelope=signed_checkpoint, issued_at="2026-12-14T01:00:00+00:00",
        anchor_key=anchor_key)
    registry.record_consent_recovery_authority_delegation_verification_anchor_receipt(
        receipt, anchor_key=anchor_key, expected_anchor_key_id="connect-139-anchor-v1",
        checkpoint_envelope=signed_checkpoint, checkpoint_key=checkpoint_key,
        expected_checkpoint_key_id="connect-139-checkpoint")
    exported = registry.export_consent_recovery_authority_delegation_verification_anchor_receipts(
        anchor_keys={"connect-139-anchor-v1": anchor_key},
        package_key=package_key, package_key_id="connect-139-package")
    rotation = SQLiteInvitationRegistry.sign_consent_recovery_authority_delegation_verification_anchor_key_rotation(
        old_key_id="connect-139-anchor-v1", new_key_id="connect-139-anchor-v2",
        activation_sequence=5, issued_at="2026-12-14T01:00:30+00:00",
        old_key=anchor_key, new_key=replacement_key)
    trust = {
        "trusted_initial_key_id": "connect-139-anchor-v1",
        "anchor_keys": {"connect-139-anchor-v1": anchor_key,
                        "connect-139-anchor-v2": replacement_key},
        "rotations": [rotation],
        "recovery_authority_keys": {"connect-139-recovery-root": recovery_key},
        "checkpoint_keys": {"connect-139-checkpoint": checkpoint_key},
        "package_key": package_key,
        "expected_package_key_id": "connect-139-package",
    }
    future_revocation = SQLiteInvitationRegistry.sign_consent_recovery_authority_delegation_verification_anchor_key_revocation(
        revoked_key_id="connect-139-anchor-v1", replacement_key_id="connect-139-anchor-v2",
        recovery_authority_key_id="connect-139-recovery-root", effective_sequence=2,
        issued_at="2026-12-14T01:01:00+00:00", reason_code="suspected_compromise",
        recovery_authority_key=recovery_key, replacement_key=replacement_key)
    accepted = SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_verification_anchor_receipt_export_with_trust_history(
        exported, revocations=[future_revocation], **trust)
    assert accepted["trust_history_verified"] is True
    assert accepted["revocation_count"] == 1

    immediate_revocation = SQLiteInvitationRegistry.sign_consent_recovery_authority_delegation_verification_anchor_key_revocation(
        revoked_key_id="connect-139-anchor-v1", replacement_key_id="connect-139-anchor-v2",
        recovery_authority_key_id="connect-139-recovery-root", effective_sequence=1,
        issued_at="2026-12-14T01:02:00+00:00", reason_code="confirmed_compromise",
        recovery_authority_key=recovery_key, replacement_key=replacement_key)
    with pytest.raises(ValueError, match="revoked key"):
        SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_verification_anchor_receipt_export_with_trust_history(
            exported, revocations=[immediate_revocation], **trust)

    unknown_target = SQLiteInvitationRegistry.sign_consent_recovery_authority_delegation_verification_anchor_key_revocation(
        revoked_key_id="not-in-trust-chain", replacement_key_id="connect-139-anchor-v2",
        recovery_authority_key_id="connect-139-recovery-root", effective_sequence=1,
        issued_at="2026-12-14T01:03:00+00:00", reason_code="lost_key",
        recovery_authority_key=recovery_key, replacement_key=replacement_key)
    with pytest.raises(ValueError, match="outside the trusted rotation history"):
        SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_verification_anchor_receipt_export_with_trust_history(
            exported, revocations=[unknown_target], **trust)

    premature_revocation = SQLiteInvitationRegistry.sign_consent_recovery_authority_delegation_verification_anchor_key_revocation(
        revoked_key_id="connect-139-anchor-v2", replacement_key_id="connect-139-anchor-v1",
        recovery_authority_key_id="connect-139-recovery-root", effective_sequence=4,
        issued_at="2026-12-14T01:04:00+00:00", reason_code="lost_key",
        recovery_authority_key=recovery_key, replacement_key=anchor_key)
    with pytest.raises(ValueError, match="predates the revoked key"):
        SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_verification_anchor_receipt_export_with_trust_history(
            exported, revocations=[premature_revocation], **trust)


def test_connect_140_signed_trust_decisions_retain_allow_and_deny_outcomes(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "connect-140.db")
    anchor_key = b"connect-140-anchor-key-material-00000001"
    checkpoint_key = b"connect-140-checkpoint-key-material-0001"
    package_key = b"connect-140-package-key-material-0000001"
    decision_key = b"connect-140-decision-signing-key-0000001"
    checkpoint = registry.create_consent_recovery_authority_delegation_verification_export_registry_checkpoint()
    signed_checkpoint = registry.sign_consent_recovery_authority_delegation_verification_export_registry_checkpoint(
        checkpoint, key=checkpoint_key, key_id="connect-140-checkpoint")
    receipt = registry.sign_consent_recovery_authority_delegation_verification_anchor_receipt(
        receipt_id="connect-140-receipt", nonce="connect-140-nonce",
        anchor_key_id="connect-140-anchor", anchor_sequence=1,
        checkpoint_envelope=signed_checkpoint, issued_at="2026-12-14T02:00:00+00:00",
        anchor_key=anchor_key)
    registry.record_consent_recovery_authority_delegation_verification_anchor_receipt(
        receipt, anchor_key=anchor_key, expected_anchor_key_id="connect-140-anchor",
        checkpoint_envelope=signed_checkpoint, checkpoint_key=checkpoint_key,
        expected_checkpoint_key_id="connect-140-checkpoint")
    export = registry.export_consent_recovery_authority_delegation_verification_anchor_receipts(
        anchor_keys={"connect-140-anchor": anchor_key},
        package_key=package_key, package_key_id="connect-140-package")
    common = {
        "export": export, "trusted_initial_key_id": "connect-140-anchor",
        "anchor_keys": {"connect-140-anchor": anchor_key}, "rotations": [],
        "recovery_authority_keys": {}, "checkpoint_keys": {"connect-140-checkpoint": checkpoint_key},
        "package_key": package_key, "expected_package_key_id": "connect-140-package",
        "policy_id": "anchor-trust-policy-v1", "decision_key_id": "offline-decision-authority",
        "decision_key": decision_key,
    }
    allowed = registry.evaluate_and_retain_consent_recovery_authority_delegation_verification_anchor_trust_decision(
        **common, revocations=[], decision_id="decision-allow-1", decision_sequence=1,
        issued_at="2026-12-14T02:01:00+00:00")
    assert allowed["retained"] is True
    assert allowed["decision"]["outcome"] == "allow"
    assert allowed["decision"]["policy_version"] == "1.0.0"
    assert len(allowed["decision"]["policy_ruleset_sha256"]) == 64
    with pytest.raises(ValueError, match="policy version is unsupported"):
        registry.evaluate_and_retain_consent_recovery_authority_delegation_verification_anchor_trust_decision(
            **common, revocations=[], decision_id="unsupported-policy-version",
            decision_sequence=3, issued_at="2026-12-14T02:01:30+00:00",
            policy_version="2.0.0")
    assert SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_verification_anchor_trust_decision(
        allowed["decision"], decision_key=decision_key,
        expected_decision_key_id="offline-decision-authority")["verified"] is True

    denied = registry.evaluate_and_retain_consent_recovery_authority_delegation_verification_anchor_trust_decision(
        **common, revocations=[{"malformed": True}], decision_id="decision-deny-2",
        decision_sequence=2, issued_at="2026-12-14T02:02:00+00:00")
    assert denied["decision"]["outcome"] == "deny"
    assert denied["decision"]["reason_code"] == "trust_evidence_verification_failed"
    history = registry.verify_consent_recovery_authority_delegation_verification_anchor_trust_decision_history(
        decision_keys={"offline-decision-authority": decision_key})
    assert history["verified"] is True and history["decision_count"] == 2

    replay_trust = {
        "decision_keys": {"offline-decision-authority": decision_key},
        "trusted_initial_key_id": "connect-140-anchor",
        "anchor_keys": {"connect-140-anchor": anchor_key},
        "recovery_authority_keys": {},
        "checkpoint_keys": {"connect-140-checkpoint": checkpoint_key},
        "package_key": package_key,
    }
    replayed = registry.replay_consent_recovery_authority_delegation_verification_anchor_trust_decision(
        "decision-allow-1", **replay_trust)
    assert replayed["verified"] is True and replayed["outcome"] == "allow"
    replayed_deny = registry.replay_consent_recovery_authority_delegation_verification_anchor_trust_decision(
        "decision-deny-2", **replay_trust)
    assert replayed_deny["verified"] is True and replayed_deny["outcome"] == "deny"

    trusted_package = registry.export_consent_recovery_authority_delegation_verification_anchor_trust_decision_history(
        decision_keys={"offline-decision-authority": decision_key},
        package_key=package_key, package_key_id="decision-history-package")
    verified_package = SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_verification_anchor_trust_decision_history_export(
        trusted_package, decision_keys={"offline-decision-authority": decision_key},
        package_key=package_key, expected_package_key_id="decision-history-package")
    assert verified_package["verified"] is True and verified_package["decision_count"] == 2
    retention_key = b"connect-142-retention-authority-key-00001"
    retention_keys = {"retention-authority": retention_key}
    registry.record_consent_recovery_authority_delegation_verification_anchor_trust_decision_retention_event(
        event_id="retention-set-1", decision_id="decision-allow-1", action="retain",
        retention_until="2027-01-01T00:00:00+00:00", reason_code="standard_audit_retention",
        actor_key_id="retention-authority", actor_sequence=1,
        issued_at="2026-12-14T02:04:00+00:00", actor_key=retention_key)
    with pytest.raises(ValueError, match="cannot be shortened"):
        registry.record_consent_recovery_authority_delegation_verification_anchor_trust_decision_retention_event(
            event_id="retention-shorten-rejected", decision_id="decision-allow-1", action="retain",
            retention_until="2026-12-20T00:00:00+00:00", reason_code="invalid_shortening",
            actor_key_id="retention-authority", actor_sequence=2,
            issued_at="2026-12-14T02:04:30+00:00", actor_key=retention_key)
    registry.record_consent_recovery_authority_delegation_verification_anchor_trust_decision_retention_event(
        event_id="retention-hold-1", decision_id="decision-allow-1", action="hold",
        retention_until=None, reason_code="legal_review", actor_key_id="retention-authority",
        actor_sequence=3, issued_at="2026-12-14T02:05:00+00:00", actor_key=retention_key)
    held_status = registry.get_consent_recovery_authority_delegation_verification_anchor_trust_decision_retention_status(
        "decision-allow-1", actor_keys=retention_keys, as_of="2028-01-01T00:00:00+00:00")
    assert held_status["status"] == "legal_hold" and held_status["expiry_eligible"] is False
    registry.record_consent_recovery_authority_delegation_verification_anchor_trust_decision_retention_event(
        event_id="retention-release-1", decision_id="decision-allow-1", action="release",
        retention_until=None, reason_code="review_completed", actor_key_id="retention-authority",
        actor_sequence=4, issued_at="2028-01-02T00:00:00+00:00", actor_key=retention_key)
    expired_status = registry.get_consent_recovery_authority_delegation_verification_anchor_trust_decision_retention_status(
        "decision-allow-1", actor_keys=retention_keys, as_of="2028-01-03T00:00:00+00:00")
    assert expired_status["expiry_eligible"] is True
    assert expired_status["destructive_purge_performed"] is False
    retention_events = registry.list_consent_recovery_authority_delegation_verification_anchor_trust_decision_retention_events(
        actor_keys=retention_keys)
    assert SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_verification_anchor_trust_decision_retention_history(
        retention_events, actor_keys=retention_keys)["event_count"] == 3
    tampered_retention = [dict(item) for item in retention_events]
    tampered_retention[0] = {**tampered_retention[0], "event": {**tampered_retention[0]["event"], "reason_code": "tampered"}}
    with pytest.raises(ValueError):
        SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_verification_anchor_trust_decision_retention_history(
            tampered_retention, actor_keys=retention_keys)
    retention_trusted = registry.export_consent_recovery_authority_delegation_verification_anchor_trust_decision_retention_history(
        actor_keys=retention_keys, package_key=package_key,
        package_key_id="retention-history-package")
    retention_verified = SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_verification_anchor_trust_decision_retention_history_export(
        retention_trusted, actor_keys=retention_keys, package_key=package_key,
        expected_package_key_id="retention-history-package")
    assert retention_verified["verified"] is True and retention_verified["event_count"] == 3
    retention_aware_replay = registry.replay_consent_recovery_authority_delegation_verification_anchor_trust_decision_with_portable_retention_evidence(
        "decision-allow-1", decision_history_export=trusted_package,
        retention_history_export=retention_trusted,
        decision_keys={"offline-decision-authority": decision_key},
        decision_history_package_key=package_key,
        expected_decision_history_package_key_id="decision-history-package",
        retention_actor_keys=retention_keys, retention_package_key=package_key,
        expected_retention_package_key_id="retention-history-package",
        as_of="2027-01-02T00:00:00+00:00",
        trusted_initial_key_id="connect-140-anchor",
        anchor_keys={"connect-140-anchor": anchor_key},
        recovery_authority_keys={},
        checkpoint_keys={"connect-140-checkpoint": checkpoint_key},
        receipt_package_key=package_key)
    assert retention_aware_replay["verified"] is True
    assert retention_aware_replay["replay"]["outcome"] == "allow"
    assert retention_aware_replay["retention"]["status"] == "legal_hold"
    assert retention_aware_replay["retention_policy_id"] == "parmar-decision-retention"
    assert retention_aware_replay["retention_policy_version"] == "1.0.0"
    assert len(retention_aware_replay["retention_policy_ruleset_sha256"]) == 64
    verified_replay_policy = SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_verification_anchor_trust_decision_retention_policy_binding(
        {"policy_id": retention_aware_replay["retention_policy_id"],
         "policy_version": retention_aware_replay["retention_policy_version"],
         "policy_ruleset_sha256": retention_aware_replay["retention_policy_ruleset_sha256"]},
        expected_policy_id="parmar-decision-retention",
        expected_policy_version="1.0.0")
    assert verified_replay_policy["verified"] is True
    with pytest.raises(ValueError, match="policy version is not supported"):
        registry.replay_consent_recovery_authority_delegation_verification_anchor_trust_decision_with_portable_retention_evidence(
            "decision-allow-1", decision_history_export=trusted_package,
            retention_history_export=retention_trusted,
            decision_keys={"offline-decision-authority": decision_key},
            decision_history_package_key=package_key,
            expected_decision_history_package_key_id="decision-history-package",
            retention_actor_keys=retention_keys, retention_package_key=package_key,
            expected_retention_package_key_id="retention-history-package",
            as_of="2027-01-02T00:00:00+00:00",
            trusted_initial_key_id="connect-140-anchor",
            anchor_keys={"connect-140-anchor": anchor_key},
            recovery_authority_keys={},
            checkpoint_keys={"connect-140-checkpoint": checkpoint_key},
            receipt_package_key=package_key, retention_policy_version="99.0.0")
    altered_decision_package = dict(trusted_package)
    altered_decision_package["head_hash"] = "f" * 64
    with pytest.raises(ValueError, match="package signature or digest is invalid"):
        registry.replay_consent_recovery_authority_delegation_verification_anchor_trust_decision_with_portable_retention_evidence(
            "decision-allow-1", decision_history_export=altered_decision_package,
            retention_history_export=retention_trusted,
            decision_keys={"offline-decision-authority": decision_key},
            decision_history_package_key=package_key,
            expected_decision_history_package_key_id="decision-history-package",
            retention_actor_keys=retention_keys, retention_package_key=package_key,
            expected_retention_package_key_id="retention-history-package",
            as_of="2027-01-02T00:00:00+00:00",
            trusted_initial_key_id="connect-140-anchor",
            anchor_keys={"connect-140-anchor": anchor_key},
            recovery_authority_keys={},
            checkpoint_keys={"connect-140-checkpoint": checkpoint_key},
            receipt_package_key=package_key)
    portable_held = SQLiteInvitationRegistry.get_consent_recovery_authority_delegation_verification_anchor_trust_decision_retention_status_from_export(
        retention_trusted, actor_keys=retention_keys, package_key=package_key,
        expected_package_key_id="retention-history-package",
        decision_id="decision-allow-1", as_of="2027-01-02T00:00:00+00:00")
    assert portable_held["status"] == "legal_hold"
    assert portable_held["expiry_eligible"] is False
    assert portable_held["policy_id"] == "parmar-decision-retention"
    assert portable_held["policy_version"] == "1.0.0"
    assert len(portable_held["policy_ruleset_sha256"]) == 64
    policy_binding = {
        "policy_id": portable_held["policy_id"],
        "policy_version": portable_held["policy_version"],
        "policy_ruleset_sha256": portable_held["policy_ruleset_sha256"],
    }
    verified_policy = SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_verification_anchor_trust_decision_retention_policy_binding(
        policy_binding, expected_policy_id="parmar-decision-retention",
        expected_policy_version="1.0.0",
        expected_ruleset_sha256=portable_held["policy_ruleset_sha256"])
    assert verified_policy["verified"] is True
    with pytest.raises(ValueError, match="policy binding shape is invalid"):
        SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_verification_anchor_trust_decision_retention_policy_binding(
            {**policy_binding, "untrusted_extra": True})
    with pytest.raises(ValueError, match="policy binding is invalid"):
        SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_verification_anchor_trust_decision_retention_policy_binding(
            None)
    altered_policy_binding = {**policy_binding, "policy_ruleset_sha256": "0" * 64}
    with pytest.raises(ValueError, match="does not match the trusted policy descriptor"):
        SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_verification_anchor_trust_decision_retention_policy_binding(
            altered_policy_binding)
    with pytest.raises(ValueError, match="does not match the trusted policy descriptor"):
        SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_verification_anchor_trust_decision_retention_policy_binding(
            policy_binding, expected_policy_version="2.0.0")
    with pytest.raises(ValueError, match="policy version is not supported"):
        SQLiteInvitationRegistry.get_consent_recovery_authority_delegation_verification_anchor_trust_decision_retention_status_from_export(
            retention_trusted, actor_keys=retention_keys, package_key=package_key,
            expected_package_key_id="retention-history-package",
            decision_id="decision-allow-1", as_of="2027-01-02T00:00:00+00:00",
            policy_version="99.0.0")
    portable_before_hold = SQLiteInvitationRegistry.get_consent_recovery_authority_delegation_verification_anchor_trust_decision_retention_status_from_export(
        retention_trusted, actor_keys=retention_keys, package_key=package_key,
        expected_package_key_id="retention-history-package",
        decision_id="decision-allow-1", as_of="2026-12-14T02:04:45+00:00")
    assert portable_before_hold["status"] == "retained"
    assert portable_before_hold["held"] is False
    portable_expired = SQLiteInvitationRegistry.get_consent_recovery_authority_delegation_verification_anchor_trust_decision_retention_status_from_export(
        retention_trusted, actor_keys=retention_keys, package_key=package_key,
        expected_package_key_id="retention-history-package",
        decision_id="decision-allow-1", as_of="2028-01-03T00:00:00+00:00")
    assert portable_expired["status"] == "retention_expired"
    assert portable_expired["expiry_eligible"] is True
    portable_unclassified = SQLiteInvitationRegistry.get_consent_recovery_authority_delegation_verification_anchor_trust_decision_retention_status_from_export(
        retention_trusted, actor_keys=retention_keys, package_key=package_key,
        expected_package_key_id="retention-history-package",
        decision_id="not-in-export", as_of="2028-01-03T00:00:00+00:00")
    assert portable_unclassified["status"] == "unclassified"
    with pytest.raises(ValueError, match="must include a timezone"):
        SQLiteInvitationRegistry.get_consent_recovery_authority_delegation_verification_anchor_trust_decision_retention_status_from_export(
            retention_trusted, actor_keys=retention_keys, package_key=package_key,
            expected_package_key_id="retention-history-package",
            decision_id="decision-allow-1", as_of="2028-01-03T00:00:00")
    with pytest.raises(ValueError, match="missing a trusted actor key"):
        SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_verification_anchor_trust_decision_retention_history_export(
            retention_trusted, actor_keys={}, package_key=package_key,
            expected_package_key_id="retention-history-package")
    registry.record_consent_recovery_authority_delegation_verification_anchor_trust_decision_retention_event(
        event_id="retention-set-2", decision_id="decision-deny-2", action="retain",
        retention_until="2027-06-01T00:00:00+00:00", reason_code="standard_audit_retention",
        actor_key_id="retention-authority", actor_sequence=5,
        issued_at="2026-12-14T02:06:00+00:00", actor_key=retention_key)
    with pytest.raises(ValueError, match="timestamp rollback"):
        registry.record_consent_recovery_authority_delegation_verification_anchor_trust_decision_retention_event(
            event_id="retention-backdated", decision_id="decision-deny-2", action="hold",
            retention_until=None, reason_code="backdated_hold",
            actor_key_id="retention-authority", actor_sequence=6,
            issued_at="2026-12-14T02:05:59+00:00", actor_key=retention_key)
    retention_candidate = registry.export_consent_recovery_authority_delegation_verification_anchor_trust_decision_retention_history(
        actor_keys=retention_keys, package_key=package_key,
        package_key_id="retention-history-package")
    retention_progression = SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_verification_anchor_trust_decision_retention_history_export_progression(
        retention_trusted, retention_candidate, actor_keys=retention_keys,
        package_key=package_key, expected_package_key_id="retention-history-package")
    assert retention_progression["verified"] is True and retention_progression["progressed"] is True
    tampered_retention_package = dict(retention_candidate)
    tampered_retention_package["head_hash"] = "f" * 64
    with pytest.raises(ValueError, match="package signature or digest is invalid"):
        SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_verification_anchor_trust_decision_retention_history_export(
            tampered_retention_package, actor_keys=retention_keys, package_key=package_key,
            expected_package_key_id="retention-history-package")

    third = registry.evaluate_and_retain_consent_recovery_authority_delegation_verification_anchor_trust_decision(
        **common, revocations=[], decision_id="decision-allow-3", decision_sequence=3,
        issued_at="2026-12-14T02:03:00+00:00")
    assert third["decision"]["outcome"] == "allow"
    candidate_package = registry.export_consent_recovery_authority_delegation_verification_anchor_trust_decision_history(
        decision_keys={"offline-decision-authority": decision_key},
        package_key=package_key, package_key_id="decision-history-package")
    progression = SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_verification_anchor_trust_decision_history_export_progression(
        trusted_package, candidate_package,
        decision_keys={"offline-decision-authority": decision_key},
        package_key=package_key, expected_package_key_id="decision-history-package")
    assert progression["verified"] is True and progression["progressed"] is True
    tampered_package = dict(candidate_package)
    tampered_package["head_hash"] = "f" * 64
    with pytest.raises(ValueError, match="signature or digest is invalid"):
        SQLiteInvitationRegistry.verify_consent_recovery_authority_delegation_verification_anchor_trust_decision_history_export(
            tampered_package, decision_keys={"offline-decision-authority": decision_key},
            package_key=package_key, expected_package_key_id="decision-history-package")

    with registry._connect() as db:
        db.execute("UPDATE connect_anchor_trust_decision_records SET decision_sequence=9 WHERE decision_id=?",
                   ("decision-allow-1",))
    with pytest.raises(ValueError, match="identity, sequence, or chain mismatch"):
        registry.verify_consent_recovery_authority_delegation_verification_anchor_trust_decision_history(
            decision_keys={"offline-decision-authority": decision_key})


def test_connect_141_decision_replay_rejects_altered_retained_evidence(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "connect-141-tamper.db")
    anchor_key = b"connect-141-anchor-key-material-00000001"
    checkpoint_key = b"connect-141-checkpoint-key-material-0001"
    package_key = b"connect-141-package-key-material-0000001"
    decision_key = b"connect-141-decision-signing-key-0000001"
    checkpoint = registry.create_consent_recovery_authority_delegation_verification_export_registry_checkpoint()
    signed_checkpoint = registry.sign_consent_recovery_authority_delegation_verification_export_registry_checkpoint(
        checkpoint, key=checkpoint_key, key_id="connect-141-checkpoint")
    receipt = registry.sign_consent_recovery_authority_delegation_verification_anchor_receipt(
        receipt_id="connect-141-receipt", nonce="connect-141-nonce",
        anchor_key_id="connect-141-anchor", anchor_sequence=1,
        checkpoint_envelope=signed_checkpoint, issued_at="2026-12-14T03:00:00+00:00",
        anchor_key=anchor_key)
    registry.record_consent_recovery_authority_delegation_verification_anchor_receipt(
        receipt, anchor_key=anchor_key, expected_anchor_key_id="connect-141-anchor",
        checkpoint_envelope=signed_checkpoint, checkpoint_key=checkpoint_key,
        expected_checkpoint_key_id="connect-141-checkpoint")
    export = registry.export_consent_recovery_authority_delegation_verification_anchor_receipts(
        anchor_keys={"connect-141-anchor": anchor_key},
        package_key=package_key, package_key_id="connect-141-package")
    registry.evaluate_and_retain_consent_recovery_authority_delegation_verification_anchor_trust_decision(
        export, trusted_initial_key_id="connect-141-anchor",
        anchor_keys={"connect-141-anchor": anchor_key}, rotations=[], revocations=[],
        recovery_authority_keys={}, checkpoint_keys={"connect-141-checkpoint": checkpoint_key},
        package_key=package_key, expected_package_key_id="connect-141-package",
        decision_id="connect-141-decision", policy_id="anchor-policy-v1",
        decision_key_id="connect-141-authority", decision_sequence=1,
        issued_at="2026-12-14T03:01:00+00:00", decision_key=decision_key)
    with registry._connect() as db:
        db.execute("UPDATE connect_anchor_trust_decision_records SET evidence_json=? WHERE decision_id=?",
                   ('{"format":"parmar-connect-anchor-trust-evidence-v1","export":{},"rotations":[],"revocations":[],"trusted_initial_key_id":"connect-141-anchor","expected_package_key_id":"connect-141-package"}',
                    "connect-141-decision"))
    with pytest.raises(ValueError, match="evidence digest mismatch"):
        registry.replay_consent_recovery_authority_delegation_verification_anchor_trust_decision(
            "connect-141-decision",
            decision_keys={"connect-141-authority": decision_key},
            trusted_initial_key_id="connect-141-anchor",
            anchor_keys={"connect-141-anchor": anchor_key}, recovery_authority_keys={},
            checkpoint_keys={"connect-141-checkpoint": checkpoint_key}, package_key=package_key)

def test_concurrent_authorization_code_exchange_and_consent_revocation_leave_no_live_tokens(
    registry, endpoint,
):
    code = issue_code(registry)
    with registry._connect() as db:
        request_id = db.execute(
            "SELECT request_id FROM connect_oauth_codes"
        ).fetchone()["request_id"]

    gate = Barrier(2)

    def exchange():
        gate.wait(timeout=5)
        return endpoint.handle(code_form(code), now=NOW + timedelta(seconds=1))

    def revoke():
        gate.wait(timeout=5)
        return registry.revoke_consent(
            owner_id="owner-1", request_id=request_id,
            reason_code="owner_withdrawn", now=NOW + timedelta(seconds=1),
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        exchange_future = pool.submit(exchange)
        revoke_future = pool.submit(revoke)
        response = exchange_future.result(timeout=15)
        assert revoke_future.result(timeout=15) is True

    # SQLite BEGIN IMMEDIATE serializes the two writers. Either revocation wins
    # and exchange fails, or exchange wins and revocation revokes its new tokens.
    assert response.status_code in {200, 400}
    if response.status_code == 400:
        assert response.body["error"] == "invalid_grant"
    else:
        assert registry.resolve_access_token(
            access_token=response.body["access_token"],
            issuer=ISSUER, resource=RESOURCE, now=NOW + timedelta(seconds=2),
        ) is None
        with pytest.raises(AuthorizationCodeError, match="revoked"):
            registry.rotate_refresh_token(
                refresh_token=response.body["refresh_token"],
                client_id=CLIENT.client_id, issuer=ISSUER, resource=RESOURCE,
                now=NOW + timedelta(seconds=2),
            )

    with registry._connect() as db:
        assert db.execute(
            "SELECT status FROM connect_oauth_codes"
        ).fetchone()["status"] in {"revoked", "consumed"}
        assert db.execute(
            "SELECT COUNT(*) FROM connect_consent_revocations WHERE request_id=?",
            (request_id,),
        ).fetchone()[0] == 1
        assert db.execute(
            """SELECT COUNT(*) FROM connect_oauth_families
            WHERE request_id=? AND status='active'""",
            (request_id,),
        ).fetchone()[0] == 0
        assert db.execute(
            """SELECT COUNT(*) FROM connect_oauth_access_tokens
            WHERE status='active' AND family_id IN (
                SELECT family_id FROM connect_oauth_families WHERE request_id=?
            )""",
            (request_id,),
        ).fetchone()[0] == 0
        assert db.execute(
            """SELECT COUNT(*) FROM connect_oauth_refresh_tokens
            WHERE status='active' AND family_id IN (
                SELECT family_id FROM connect_oauth_families WHERE request_id=?
            )""",
            (request_id,),
        ).fetchone()[0] == 0

def test_concurrent_refresh_rotation_and_consent_revocation_leave_no_live_tokens(
    registry, endpoint,
):
    initial = endpoint.handle(code_form(issue_code(registry)), now=NOW + timedelta(seconds=1))
    assert initial.status_code == 200
    old_refresh = initial.body["refresh_token"]
    with registry._connect() as db:
        family = db.execute(
            "SELECT family_id, request_id FROM connect_oauth_families"
        ).fetchone()
    request_id, family_id = family["request_id"], family["family_id"]
    gate = Barrier(2)

    def rotate():
        gate.wait(timeout=5)
        return endpoint.handle({
            "grant_type": "refresh_token",
            "client_id": CLIENT.client_id,
            "refresh_token": old_refresh,
            "resource": RESOURCE,
        }, now=NOW + timedelta(seconds=2))

    def revoke():
        gate.wait(timeout=5)
        return registry.revoke_consent(
            owner_id="owner-1", request_id=request_id,
            reason_code="owner_withdrawn", now=NOW + timedelta(seconds=2),
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        rotate_future = pool.submit(rotate)
        revoke_future = pool.submit(revoke)
        response = rotate_future.result(timeout=15)
        assert revoke_future.result(timeout=15) is True

    # If rotation commits first, the subsequent revocation must revoke both
    # the old and newly issued credentials. If revocation wins, rotation fails.
    assert response.status_code in {200, 400}
    if response.status_code == 400:
        assert response.body["error"] == "invalid_grant"
    else:
        assert registry.resolve_access_token(
            access_token=response.body["access_token"],
            issuer=ISSUER, resource=RESOURCE, now=NOW + timedelta(seconds=3),
        ) is None
        with pytest.raises(AuthorizationCodeError, match="revoked"):
            registry.rotate_refresh_token(
                refresh_token=response.body["refresh_token"],
                client_id=CLIENT.client_id, issuer=ISSUER, resource=RESOURCE,
                now=NOW + timedelta(seconds=3),
            )

    with registry._connect() as db:
        assert db.execute(
            "SELECT status FROM connect_oauth_families WHERE family_id=?",
            (family_id,),
        ).fetchone()["status"] == "revoked"
        assert {
            row["status"] for row in db.execute(
                "SELECT status FROM connect_oauth_access_tokens WHERE family_id=?",
                (family_id,),
            ).fetchall()
        } == {"revoked"}
        assert {
            row["status"] for row in db.execute(
                "SELECT status FROM connect_oauth_refresh_tokens WHERE family_id=?",
                (family_id,),
            ).fetchall()
        } == {"revoked"}
        assert db.execute(
            "SELECT COUNT(*) FROM connect_oauth_refresh_tokens WHERE family_id=? AND status='active'",
            (family_id,),
        ).fetchone()[0] == 0

def test_concurrent_access_token_resolution_and_consent_revocation_obey_commit_order(
    registry, endpoint,
):
    issued = endpoint.handle(code_form(issue_code(registry)), now=NOW + timedelta(seconds=1))
    assert issued.status_code == 200
    access = issued.body["access_token"]
    with registry._connect() as db:
        family = db.execute(
            "SELECT family_id, request_id FROM connect_oauth_families"
        ).fetchone()
    family_id, request_id = family["family_id"], family["request_id"]
    gate = Barrier(2)

    def resolve():
        gate.wait(timeout=5)
        return registry.resolve_access_token(
            access_token=access, issuer=ISSUER, resource=RESOURCE,
            now=NOW + timedelta(seconds=2),
        )

    def revoke():
        gate.wait(timeout=5)
        return registry.revoke_consent(
            owner_id="owner-1", request_id=request_id,
            reason_code="owner_withdrawn", now=NOW + timedelta(seconds=2),
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        resolve_future = pool.submit(resolve)
        revoke_future = pool.submit(revoke)
        resolution = resolve_future.result(timeout=15)
        assert revoke_future.result(timeout=15) is True

    # A resolution that acquires the SQLite write lock first may complete
    # before revocation. Once revocation commits, every subsequent resolution
    # must fail and the persisted credential family must be revoked.
    assert resolution is None or resolution["owner_id"] == "owner-1"
    assert registry.resolve_access_token(
        access_token=access, issuer=ISSUER, resource=RESOURCE,
        now=NOW + timedelta(seconds=3),
    ) is None
    with registry._connect() as db:
        assert db.execute(
            "SELECT status FROM connect_oauth_families WHERE family_id=?",
            (family_id,),
        ).fetchone()["status"] == "revoked"
        assert db.execute(
            "SELECT status FROM connect_oauth_access_tokens WHERE family_id=?",
            (family_id,),
        ).fetchone()["status"] == "revoked"
        assert db.execute(
            "SELECT COUNT(*) FROM connect_consent_revocations WHERE request_id=?",
            (request_id,),
        ).fetchone()[0] == 1

def test_mcp_bearer_route_rejects_token_immediately_after_consent_revocation(
    registry, endpoint,
):
    issued = endpoint.handle(
        code_form(issue_code(registry)), now=NOW + timedelta(seconds=1)
    )
    assert issued.status_code == 200
    access = issued.body["access_token"]
    with registry._connect() as db:
        request_id = db.execute(
            "SELECT request_id FROM connect_oauth_families"
        ).fetchone()["request_id"]

    resolver = SQLiteAccessTokenResolver(
        registry=registry, clients=CLIENTS, issuer=ISSUER, resource=RESOURCE,
        clock=lambda: NOW + timedelta(seconds=2),
    )
    transport = StreamableHTTPTransport(
        authorization_resolver=resolver,
        clock=lambda: NOW + timedelta(seconds=2),
    )
    body = json.dumps({
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": "parmar.get_status", "arguments": {}},
    }).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": MCP_PROTOCOL_VERSION,
        "Authorization": f"Bearer {access}",
    }

    before = transport.handle_post(body, headers)
    assert before.status == 200
    assert json.loads(before.body)["result"]["isError"] is False

    assert registry.revoke_consent(
        owner_id="owner-1", request_id=request_id,
        reason_code="owner_withdrawn", now=NOW + timedelta(seconds=3),
    ) is True

    after = transport.handle_post(body, headers)
    assert after.status == 401
    assert after.headers["WWW-Authenticate"].startswith("Bearer ")
    assert b"owner-1" not in after.body

def test_mcp_bearer_route_fails_closed_when_token_storage_is_unavailable(
    registry, endpoint, monkeypatch,
):
    issued = endpoint.handle(
        code_form(issue_code(registry)), now=NOW + timedelta(seconds=1)
    )
    assert issued.status_code == 200
    access = issued.body["access_token"]
    resolver = SQLiteAccessTokenResolver(
        registry=registry, clients=CLIENTS, issuer=ISSUER, resource=RESOURCE,
        clock=lambda: NOW + timedelta(seconds=2),
    )

    def unavailable(**_kwargs):
        raise sqlite3.OperationalError("simulated token database outage")

    monkeypatch.setattr(registry, "resolve_access_token", unavailable)
    transport = StreamableHTTPTransport(
        authorization_resolver=resolver,
        clock=lambda: NOW + timedelta(seconds=2),
    )
    body = json.dumps({
        "jsonrpc": "2.0", "id": 7, "method": "tools/call",
        "params": {"name": "parmar.get_status", "arguments": {}},
    }).encode("utf-8")
    response = transport.handle_post(body, {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": MCP_PROTOCOL_VERSION,
        "Authorization": f"Bearer {access}",
    })

    assert response.status == 503
    assert b"simulated token database outage" not in response.body
    assert b"owner-1" not in response.body
    assert json.loads(response.body) == {
        "error": "CONNECT authorization is unavailable."
    }
