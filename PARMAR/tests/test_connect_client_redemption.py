from datetime import datetime, timezone

import pytest

from PARMAR.connect.client_auth import VerifiedClientIdentity
from PARMAR.connect.invitations import InvitationAlreadyUsed, InvitationNotFound
from PARMAR.connect.sqlite_invitations import SQLiteInvitationRegistry


NOW = datetime(2026, 12, 12, tzinfo=timezone.utc)


def test_verified_client_identity_requires_normalized_bounded_values():
    identity = VerifiedClientIdentity("registered-client", "Trusted Connector")
    assert identity.client_id == "registered-client"
    assert identity.client_name == "Trusted Connector"


@pytest.mark.parametrize(
    "client_id,client_name",
    [
        ("", "Trusted Connector"),
        (" registered-client", "Trusted Connector"),
        ("registered-client", ""),
        ("registered-client", " Trusted Connector"),
        ("x" * 201, "Trusted Connector"),
    ],
)
def test_verified_client_identity_rejects_invalid_values(client_id, client_name):
    with pytest.raises(ValueError):
        VerifiedClientIdentity(client_id, client_name)


def test_sqlite_redemption_binds_invitation_identifier_to_token(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "connect.sqlite3")
    invitation = registry.create(
        owner_id="owner-1",
        scopes={"connect.tools.read"},
        now=NOW,
    )
    import uuid

    with pytest.raises(InvitationNotFound):
        registry.submit_request(
            invitation_token=invitation.token,
            invitation_id=str(uuid.uuid4()),
            client_id="registered-client",
            client_name="Trusted Connector",
            requested_scopes={"connect.tools.read"},
            now=NOW,
        )

    assert registry.pending_for_owner(owner_id="owner-1", now=NOW) == ()


def test_sqlite_redemption_consumes_correct_invitation_and_persists_verified_identity(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "connect.sqlite3")
    invitation = registry.create(
        owner_id="owner-1",
        scopes={"connect.tools.read"},
        now=NOW,
    )
    request = registry.submit_request(
        invitation_token=invitation.token,
        invitation_id=invitation.invitation_id,
        client_id="registered-client",
        client_name="Trusted Connector",
        requested_scopes={"connect.tools.read"},
        now=NOW,
    )
    assert request.status == "pending"
    assert request.client_id == "registered-client"
    assert request.client_name == "Trusted Connector"
    with pytest.raises(InvitationAlreadyUsed):
        registry.submit_request(
            invitation_token=invitation.token,
            invitation_id=invitation.invitation_id,
            client_id="registered-client",
            client_name="Trusted Connector",
            requested_scopes={"connect.tools.read"},
            now=NOW,
        )
