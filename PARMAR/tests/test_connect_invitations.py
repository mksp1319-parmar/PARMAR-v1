from datetime import datetime, timedelta, timezone

import pytest

from PARMAR.connect.invitations import (
    InvitationAlreadyUsed,
    InvitationExpired,
    InvitationNotFound,
    InvitationRegistry,
    InvalidInvitation,
)

NOW = datetime(2026, 12, 12, 0, 0, tzinfo=timezone.utc)


@pytest.fixture
def registry():
    return InvitationRegistry()


def create(registry, **kwargs):
    return registry.create(owner_id="user-1", scopes={"connect.tools.read"}, now=NOW, **kwargs)


def submit(registry, token, **kwargs):
    return registry.submit_request(
        invitation_token=token,
        client_id="verified-client-1",
        client_name="Example AI Client",
        requested_scopes={"connect.tools.read"},
        now=NOW,
        **kwargs,
    )


def test_create_returns_one_time_token_and_expiry(registry):
    created = create(registry)
    assert created.token
    assert created.expires_at == NOW + timedelta(seconds=600)
    assert created.scopes == frozenset({"connect.tools.read"})


def test_only_token_digest_is_retained(registry):
    created = create(registry)
    assert created.token not in repr(registry._invitations.values())
    assert len(next(iter(registry._invitations.values())).token_digest) == 64


def test_invitation_token_creates_pending_request(registry):
    created = create(registry)
    request = submit(registry, created.token)
    assert request.status == "pending"
    assert request.owner_id == "user-1"
    assert request.client_name == "Example AI Client"
    assert registry.pending_for_owner(owner_id="user-1", now=NOW) == (request,)


def test_invitation_is_single_use(registry):
    created = create(registry)
    submit(registry, created.token)
    with pytest.raises(InvitationAlreadyUsed):
        submit(registry, created.token)


def test_expired_invitation_is_rejected(registry):
    created = create(registry)
    with pytest.raises(InvitationExpired):
        registry.submit_request(
            invitation_token=created.token,
            client_id="client-1",
            client_name="AI",
            requested_scopes={"connect.tools.read"},
            now=created.expires_at,
        )


def test_unknown_token_is_rejected(registry):
    with pytest.raises(InvitationNotFound):
        submit(registry, "not-a-real-token")


def test_requested_scope_cannot_exceed_invitation(registry):
    created = create(registry)
    with pytest.raises(InvalidInvitation):
        registry.submit_request(
            invitation_token=created.token,
            client_id="client-1",
            client_name="AI",
            requested_scopes={"connect.tools.write"},
            now=NOW,
        )


def test_unavailable_scope_cannot_be_invited(registry):
    with pytest.raises(InvalidInvitation):
        registry.create(owner_id="user-1", scopes={"admin"}, now=NOW)


def test_user_accepts_only_requested_scope(registry):
    created = create(registry)
    request = submit(registry, created.token)
    approved = registry.decide(
        owner_id="user-1",
        request_id=request.request_id,
        decision="accept",
        approved_scopes={"connect.tools.read"},
        now=NOW,
    )
    assert approved.status == "approved"
    assert approved.approved_scopes == frozenset({"connect.tools.read"})
    assert approved.decided_at == NOW


def test_user_can_reject_request(registry):
    created = create(registry)
    request = submit(registry, created.token)
    rejected = registry.decide(
        owner_id="user-1",
        request_id=request.request_id,
        decision="reject",
        now=NOW,
    )
    assert rejected.status == "rejected"
    assert not rejected.approved_scopes


def test_other_user_cannot_view_or_decide_request(registry):
    created = create(registry)
    request = submit(registry, created.token)
    assert registry.pending_for_owner(owner_id="user-2", now=NOW) == ()
    with pytest.raises(InvitationNotFound):
        registry.decide(
            owner_id="user-2",
            request_id=request.request_id,
            decision="accept",
            approved_scopes={"connect.tools.read"},
            now=NOW,
        )


def test_decision_is_final(registry):
    created = create(registry)
    request = submit(registry, created.token)
    registry.decide(
        owner_id="user-1",
        request_id=request.request_id,
        decision="reject",
        now=NOW,
    )
    with pytest.raises(InvitationAlreadyUsed):
        registry.decide(
            owner_id="user-1",
            request_id=request.request_id,
            decision="accept",
            approved_scopes={"connect.tools.read"},
            now=NOW,
        )


@pytest.mark.parametrize("ttl", [True, 29, 1801, 1.5])
def test_invalid_invitation_lifetime_is_rejected(registry, ttl):
    with pytest.raises(InvalidInvitation):
        registry.create(
            owner_id="user-1",
            scopes={"connect.tools.read"},
            ttl_seconds=ttl,
            now=NOW,
        )


def test_naive_timestamps_are_rejected(registry):
    with pytest.raises(InvalidInvitation):
        registry.create(
            owner_id="user-1",
            scopes={"connect.tools.read"},
            now=datetime(2026, 12, 12),
        )


def test_approval_requires_nonempty_subset_of_requested_scopes(registry):
    created = create(registry)
    request = submit(registry, created.token)
    with pytest.raises(InvalidInvitation):
        registry.decide(
            owner_id="user-1",
            request_id=request.request_id,
            decision="accept",
            approved_scopes=set(),
            now=NOW,
        )


def test_revoked_invitation_cannot_be_redeemed(registry):
    created = create(registry)
    registry.revoke_invitation(owner_id="user-1", invitation_id=created.invitation_id)
    with pytest.raises(InvitationAlreadyUsed):
        submit(registry, created.token)
