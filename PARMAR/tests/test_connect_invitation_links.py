from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

import pytest

from PARMAR.connect.invitation_links import (
    build_invitation_url,
    extract_invitation_token_from_fragment,
)
from PARMAR.connect.invitations import CreatedInvitation, InvalidInvitation

NOW = datetime(2026, 12, 12, tzinfo=timezone.utc)


def invitation():
    return CreatedInvitation(
        invitation_id="123e4567-e89b-42d3-a456-426614174000",
        token="A" * 43,
        expires_at=NOW + timedelta(minutes=10),
        scopes=frozenset({"connect.tools.read"}),
    )


def test_share_link_places_secret_only_in_fragment():
    link = build_invitation_url("https://parmar.example/", invitation())
    parsed = urlsplit(link)
    assert parsed.scheme == "https"
    assert parsed.path.endswith("/connect/invitations/123e4567-e89b-42d3-a456-426614174000")
    assert parsed.query == ""
    assert "A" * 43 not in parsed.path
    assert "A" * 43 not in parsed.query
    assert extract_invitation_token_from_fragment(parsed.fragment) == "A" * 43


@pytest.mark.parametrize("base_url", [
    "http://parmar.example",
    "https://user:pass@parmar.example",
    "https://parmar.example?token=leak",
    "https://parmar.example/#old",
    "javascript:alert(1)",
    "https://",
])
def test_unsafe_base_urls_are_rejected(base_url):
    with pytest.raises(InvalidInvitation):
        build_invitation_url(base_url, invitation())


def test_invalid_invitation_identity_or_token_is_rejected():
    bad_id = CreatedInvitation("not-an-id", "A" * 43, NOW, frozenset({"connect.tools.read"}))
    bad_token = CreatedInvitation(
        "123e4567-e89b-42d3-a456-426614174000",
        "token with spaces",
        NOW,
        frozenset({"connect.tools.read"}),
    )
    with pytest.raises(InvalidInvitation):
        build_invitation_url("https://parmar.example", bad_id)
    with pytest.raises(InvalidInvitation):
        build_invitation_url("https://parmar.example", bad_token)


def test_fragment_parser_rejects_query_style_or_extra_parameters():
    with pytest.raises(InvalidInvitation):
        extract_invitation_token_from_fragment("token=" + "A" * 43)
    with pytest.raises(InvalidInvitation):
        extract_invitation_token_from_fragment("#parmar-connect-token=" + "A" * 43 + "&scope=admin")


def test_fragment_parser_rejects_malformed_token():
    with pytest.raises(InvalidInvitation):
        extract_invitation_token_from_fragment("#parmar-connect-token=short")
