from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from urllib.parse import urlencode
from uuid import uuid4

import pytest

from PARMAR.connect.https_host import HostAuthorizationContext
from PARMAR.connect.oauth import OAuthClientRegistration, OAuthClientRegistry
from PARMAR.connect.owner_session import PARMAROwnerSessionResolver
from PARMAR.connect.host_boundary import BoundedHTTPRequest
from PARMAR.connect.sqlite_invitations import SQLiteInvitationRegistry
from PARMAR.identity_contracts import AccountIdentity, AuthenticatedPrincipal, AuthenticationContext
from PARMAR.sessions import SESSION_COOKIE_NAME

CLIENT_ID = "owner-session-test"
RESOURCE = "https://parmar.example/mcp"
AUTH_PARAMS = {
    "response_type": "code",
    "resource": RESOURCE,
    "client_id": CLIENT_ID,
    "redirect_uri": "https://client.example/callback",
    "scope": "connect.tools.read",
    "state": "state-value-with-adequate-entropy",
    "code_challenge": "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk",
    "code_challenge_method": "S256",
}


def _principal(owner_id, *, expired=False):
    now = datetime.now(timezone.utc)
    authentication = AuthenticationContext(
        authenticated_at=now - timedelta(minutes=2),
        expires_at=now - timedelta(seconds=1) if expired else now + timedelta(minutes=5),
    )
    return AuthenticatedPrincipal(AccountIdentity(owner_id), authentication)


def _resolver(tmp_path, principal, *, consents=()):
    registry = SQLiteInvitationRegistry(tmp_path / "owner-session.sqlite3")
    for approved_scopes in consents:
        invitation = registry.create(
            owner_id=str(principal.account_identity.value),
            scopes=approved_scopes,
        )
        pending = registry.submit_request(
            invitation_token=invitation.token,
            client_id=CLIENT_ID,
            client_name="Test Client",
            requested_scopes=approved_scopes,
        )
        registry.decide(
            owner_id=str(principal.account_identity.value),
            request_id=pending.request_id,
            decision="accept",
            approved_scopes=approved_scopes,
        )
    sessions = SimpleNamespace(resolve_identity=lambda token: principal if token == "A" * 43 else None)
    clients = OAuthClientRegistry((
        OAuthClientRegistration(
            client_id=CLIENT_ID,
            redirect_uris=("https://client.example/callback",),
            allowed_scopes=frozenset({"connect.tools.read", "connect.profile.read"}),
        ),
    ))
    return PARMAROwnerSessionResolver(
        session_manager=sessions,
        registry=registry,
        clients=clients,
        authorization_path="/oauth/authorize",
    ), registry


def _context(*, cookie=True, query=None, headers=None, path="/oauth/authorize", method="GET"):
    request_headers = dict(headers or {})
    if cookie:
        request_headers.setdefault("cookie", f"{SESSION_COOKIE_NAME}={'A' * 43}")
    request = BoundedHTTPRequest(
        method=method,
        path=path,
        query_string=urlencode(AUTH_PARAMS) if query is None else query,
        headers=request_headers,
        body=b"",
    )
    return HostAuthorizationContext(request=request, tls_socket=None)


def test_resolves_only_current_session_and_unique_matching_owner_consent(tmp_path):
    principal = _principal(uuid4())
    resolver, registry = _resolver(tmp_path, principal, consents=({"connect.tools.read"},))
    records = registry.approved_for_owner(owner_id=str(principal.account_identity.value))
    assert len(records) == 1
    assert resolver(_context()) == (str(principal.account_identity.value), records[0].request_id)


def test_missing_or_invalid_session_cookie_fails_closed(tmp_path):
    resolver, _ = _resolver(tmp_path, _principal(uuid4()), consents=({"connect.tools.read"},))
    assert resolver(_context(cookie=False)) == (None, None)
    assert resolver(_context(headers={"cookie": f"{SESSION_COOKIE_NAME}=bad"})) == (None, None)


def test_duplicate_session_cookies_fail_closed(tmp_path):
    resolver, _ = _resolver(tmp_path, _principal(uuid4()), consents=({"connect.tools.read"},))
    cookie = f"{SESSION_COOKIE_NAME}={'A' * 43}; {SESSION_COOKIE_NAME}={'B' * 43}"
    assert resolver(_context(headers={"cookie": cookie})) == (None, None)


def test_expired_authenticated_principal_fails_closed(tmp_path):
    resolver, _ = _resolver(tmp_path, _principal(uuid4(), expired=True), consents=({"connect.tools.read"},))
    assert resolver(_context()) == (None, None)


def test_missing_or_mismatched_owner_consent_fails_closed(tmp_path):
    resolver, _ = _resolver(tmp_path, _principal(uuid4()), consents=())
    assert resolver(_context()) == (None, None)


def test_ambiguous_multiple_approvals_for_same_client_fail_closed(tmp_path):
    resolver, _ = _resolver(
        tmp_path, _principal(uuid4()),
        consents=({"connect.tools.read"}, {"connect.tools.read"}),
    )
    assert resolver(_context()) == (None, None)


def test_requested_scope_must_be_within_unique_approved_scopes(tmp_path):
    resolver, _ = _resolver(
        tmp_path, _principal(uuid4()), consents=({"connect.tools.read"},)
    )
    params = dict(AUTH_PARAMS, scope="connect.tools.read connect.profile.read")
    assert resolver(_context(query=urlencode(params))) == (None, None)


@pytest.mark.parametrize("path,method", [
    ("/api/connect/consents", "GET"),
    ("/oauth/authorize", "POST"),
])
def test_only_exact_authorization_get_route_is_accepted(tmp_path, path, method):
    resolver, _ = _resolver(tmp_path, _principal(uuid4()), consents=({"connect.tools.read"},))
    assert resolver(_context(path=path, method=method)) == (None, None)


def test_duplicate_or_extra_authorization_query_fields_fail_closed(tmp_path):
    resolver, _ = _resolver(tmp_path, _principal(uuid4()), consents=({"connect.tools.read"},))
    assert resolver(_context(query=urlencode(AUTH_PARAMS) + "&client_id=attacker")) == (None, None)
    assert resolver(_context(query=urlencode(dict(AUTH_PARAMS, request_id="attacker")))) == (None, None)


def test_untrusted_host_context_type_fails_closed(tmp_path):
    resolver, _ = _resolver(tmp_path, _principal(uuid4()), consents=({"connect.tools.read"},))
    assert resolver(object()) == (None, None)
