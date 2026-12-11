"""Safe share-link formatting for PARMAR CONNECT invitations.

The bearer invitation secret is carried in the URL fragment, not the path or
query. Browsers do not send fragments in HTTP requests or Referer headers.
A compatible client must explicitly extract and redeem the fragment through
an authenticated integration; merely opening the URL does not connect it.
"""
from __future__ import annotations

import re
from urllib.parse import quote, urlsplit, urlunsplit

from .invitations import CreatedInvitation, InvalidInvitation

_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{32,256}$")
_INVITATION_ID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$",
    re.IGNORECASE,
)


def build_invitation_url(
    base_url: str,
    invitation: CreatedInvitation,
) -> str:
    """Build an HTTPS share URL without putting its bearer secret in query/path."""
    if not isinstance(base_url, str):
        raise InvalidInvitation("A configured HTTPS PARMAR base URL is required.")
    try:
        parsed = urlsplit(base_url)
        _ = parsed.port
    except ValueError as exc:
        raise InvalidInvitation("The PARMAR base URL is invalid.") from exc

    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise InvalidInvitation("The PARMAR base URL must be HTTPS without credentials, query, or fragment.")
    if not isinstance(invitation, CreatedInvitation):
        raise InvalidInvitation("A valid newly-created invitation is required.")
    if not _INVITATION_ID_RE.fullmatch(invitation.invitation_id):
        raise InvalidInvitation("Invitation identifier is invalid.")
    if not isinstance(invitation.token, str) or not _TOKEN_RE.fullmatch(invitation.token):
        raise InvalidInvitation("Invitation secret is invalid.")

    base_path = parsed.path.rstrip("/")
    path = f"{base_path}/connect/invitations/{quote(invitation.invitation_id, safe='')}"
    fragment = f"parmar-connect-token={quote(invitation.token, safe='')}"
    return urlunsplit((parsed.scheme, parsed.netloc, path, "", fragment))


def extract_invitation_token_from_fragment(fragment: str) -> str:
    """Parse a copied fragment in a client integration; never accept query tokens."""
    if not isinstance(fragment, str):
        raise InvalidInvitation("Invitation fragment is invalid.")
    value = fragment[1:] if fragment.startswith("#") else fragment
    prefix = "parmar-connect-token="
    if not value.startswith(prefix) or "&" in value:
        raise InvalidInvitation("Invitation fragment is invalid.")
    token = value[len(prefix):]
    if not _TOKEN_RE.fullmatch(token):
        raise InvalidInvitation("Invitation fragment is invalid.")
    return token
