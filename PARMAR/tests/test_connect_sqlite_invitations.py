from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import pytest

from PARMAR.connect.invitations import InvitationAlreadyUsed, InvitationNotFound
from PARMAR.connect.sqlite_invitations import SQLiteInvitationRegistry

NOW = datetime(2026, 12, 12, 0, 0, tzinfo=timezone.utc)


@pytest.fixture
def registry(tmp_path):
    return SQLiteInvitationRegistry(tmp_path / "connect.sqlite3")


def create(registry):
    return registry.create(owner_id="owner-1", scopes={"connect.tools.read"}, now=NOW)


def redeem(registry, token):
    return registry.submit_request(
        invitation_token=token,
        client_id="verified-client",
        client_name="AI Client",
        requested_scopes={"connect.tools.read"},
        now=NOW,
    )


def test_in_memory_database_is_rejected_as_non_persistent():
    with pytest.raises(ValueError):
        SQLiteInvitationRegistry(":memory:")


def test_invitation_survives_registry_restart(tmp_path):
    path = tmp_path / "connect.sqlite3"
    created = create(SQLiteInvitationRegistry(path))
    second = SQLiteInvitationRegistry(path)
    request = redeem(second, created.token)
    assert request.status == "pending"
    assert second.pending_for_owner(owner_id="owner-1", now=NOW) == (request,)


def test_only_token_digest_is_persisted(registry):
    created = create(registry)
    with registry._connect() as db:
        row = db.execute(
            "SELECT token_digest FROM connect_invitations WHERE invitation_id=?",
            (created.invitation_id,),
        ).fetchone()
    assert row["token_digest"] != created.token
    assert len(row["token_digest"]) == 64


def test_parallel_redemption_is_single_use(registry):
    created = create(registry)

    def attempt():
        try:
            return redeem(registry, created.token).request_id
        except InvitationAlreadyUsed:
            return "already-used"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: attempt(), range(2)))
    assert sum(value != "already-used" for value in results) == 1


def test_approval_persists_and_is_owner_scoped(registry, tmp_path):
    created = create(registry)
    request = redeem(registry, created.token)
    reopened = SQLiteInvitationRegistry(tmp_path / "connect.sqlite3")
    approved = reopened.decide(
        owner_id="owner-1",
        request_id=request.request_id,
        decision="accept",
        approved_scopes={"connect.tools.read"},
        now=NOW,
    )
    assert approved.status == "approved"
    with pytest.raises(InvitationNotFound):
        reopened.decide(
            owner_id="different-owner",
            request_id=request.request_id,
            decision="reject",
            now=NOW,
        )


def test_rejected_request_cannot_be_reapproved(registry):
    created = create(registry)
    request = redeem(registry, created.token)
    registry.decide(owner_id="owner-1", request_id=request.request_id, decision="reject", now=NOW)
    with pytest.raises(InvitationAlreadyUsed):
        registry.decide(
            owner_id="owner-1",
            request_id=request.request_id,
            decision="accept",
            approved_scopes={"connect.tools.read"},
            now=NOW,
        )


def test_database_does_not_store_raw_invitation_token(registry):
    created = create(registry)
    with registry._connect() as db:
        rows = db.execute("SELECT * FROM connect_invitations").fetchall()
    assert created.token not in repr([dict(row) for row in rows])



def test_expired_invitation_state_is_persisted(registry):
    from datetime import timedelta
    from PARMAR.connect.invitations import InvitationExpired

    created = create(registry)
    with pytest.raises(InvitationExpired):
        registry.submit_request(
            invitation_token=created.token,
            client_id="verified-client",
            client_name="AI Client",
            requested_scopes={"connect.tools.read"},
            now=created.expires_at,
        )
    with registry._connect() as db:
        row = db.execute(
            "SELECT status FROM connect_invitations WHERE invitation_id=?",
            (created.invitation_id,),
        ).fetchone()
    assert row["status"] == "expired"
