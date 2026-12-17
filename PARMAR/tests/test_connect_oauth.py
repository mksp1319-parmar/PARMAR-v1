import base64
import hashlib

import pytest

from PARMAR.connect.invitations import ALLOWED_SCOPES
from PARMAR.connect.oauth import (
    OAuthAuthorizationError,
    OAuthClientRegistration,
    OAuthClientRegistry,
    validate_authorization_request,
    verify_pkce_s256,
)


VERIFIER = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
CHALLENGE = base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).rstrip(b"=").decode()
CLIENT = OAuthClientRegistration(
    client_id="trusted-mcp-client",
    redirect_uris=("https://client.example/callback",),
    allowed_scopes=frozenset({"connect.tools.read"}),
    client_name="Trusted MCP Client",
)
REGISTRY = OAuthClientRegistry((CLIENT,))


def authorization_request(**overrides):
    request = {
        "response_type": "code",
        "client_id": CLIENT.client_id,
        "redirect_uri": CLIENT.redirect_uris[0],
        "scope": "connect.tools.read",
        "state": "state-value-with-adequate-entropy",
        "code_challenge": CHALLENGE,
        "code_challenge_method": "S256",
        "resource": "https://parmar.example/mcp",
    }
    request.update(overrides)
    return request


def test_registered_public_client_and_exact_redirect_are_accepted():
    result = validate_authorization_request(authorization_request(), clients=REGISTRY)
    assert result.client_id == CLIENT.client_id
    assert result.redirect_uri == CLIENT.redirect_uris[0]
    assert result.scopes == frozenset({"connect.tools.read"})
    assert result.code_challenge_method == "S256"
    assert result.resource == "https://parmar.example/mcp"


@pytest.mark.parametrize("redirect_uri", [
    "https://client.example/other",
    "https://client.example/callback/",
    "https://attacker.example/callback",
    "https://client.example@attacker.example/callback",
])
def test_redirect_uri_must_exactly_match_registered_value(redirect_uri):
    with pytest.raises(OAuthAuthorizationError):
        validate_authorization_request(authorization_request(redirect_uri=redirect_uri), clients=REGISTRY)


def test_unknown_client_and_implicit_response_type_are_rejected():
    with pytest.raises(OAuthAuthorizationError):
        validate_authorization_request(authorization_request(client_id="unknown"), clients=REGISTRY)
    with pytest.raises(OAuthAuthorizationError):
        validate_authorization_request(authorization_request(response_type="token"), clients=REGISTRY)


@pytest.mark.parametrize("method", ["plain", "S512", "", None])
def test_pkce_requires_s256(method):
    with pytest.raises(OAuthAuthorizationError):
        validate_authorization_request(authorization_request(code_challenge_method=method), clients=REGISTRY)


def test_missing_or_weak_state_is_rejected():
    with pytest.raises(OAuthAuthorizationError):
        validate_authorization_request(authorization_request(state="short"), clients=REGISTRY)


def test_duplicate_or_escalated_scopes_are_rejected():
    with pytest.raises(OAuthAuthorizationError):
        validate_authorization_request(authorization_request(scope="connect.tools.read connect.tools.read"), clients=REGISTRY)
    with pytest.raises(OAuthAuthorizationError):
        validate_authorization_request(authorization_request(scope="connect.tools.read connect.memory.read"), clients=REGISTRY)


def test_missing_or_non_https_resource_is_rejected():
    for value in (None, "http://parmar.example/mcp", "https://parmar.example/mcp?x=1", "https://user@parmar.example/mcp"):
        request = authorization_request()
        if value is None:
            request.pop("resource")
        else:
            request["resource"] = value
        with pytest.raises(OAuthAuthorizationError):
            validate_authorization_request(request, clients=REGISTRY)


def test_unknown_parameters_are_rejected():
    request = authorization_request()
    request["prompt"] = "none"
    with pytest.raises(OAuthAuthorizationError):
        validate_authorization_request(request, clients=REGISTRY)


def test_client_registration_rejects_remote_http_redirects_and_wildcards():
    with pytest.raises(ValueError):
        OAuthClientRegistration("bad-http", ("http://client.example/callback",), ALLOWED_SCOPES)
    with pytest.raises(ValueError):
        OAuthClientRegistration("bad-wildcard", ("https://*.example/callback",), ALLOWED_SCOPES)


@pytest.mark.parametrize("redirect_uri", [
    "https://client.example:/callback",
    "https://client.example\\@attacker.example/callback",
    "https://client.example/callback\\..\\evil",
    "https://client.example/call back",
    "https://client.example/callback\t",
    "https://client.example/callback\x7f",
    "https://client.example/callback#fragment",
    "https://user:pass@client.example/callback",
    "https://client.example:99999/callback",
])
def test_client_registration_rejects_ambiguous_or_unsafe_redirect_uri_syntax(redirect_uri):
    with pytest.raises(ValueError):
        OAuthClientRegistration(
            "unsafe-client", (redirect_uri,), frozenset({"connect.tools.read"})
        )


@pytest.mark.parametrize("redirect_uri", [
    "https://client.example./callback",
    "https://client%2eexample/callback",
    "https://clïent.example/callback",
    "https://client.example:/callback",
])
def test_client_registration_rejects_ambiguous_redirect_authorities(redirect_uri):
    with pytest.raises(ValueError, match="redirect URIs"):
        OAuthClientRegistration(
            "ambiguous-client", (redirect_uri,), frozenset({"connect.tools.read"})
        )


def test_loopback_http_redirect_is_permitted_for_native_public_clients():
    client = OAuthClientRegistration(
        "native-client",
        ("http://127.0.0.1:43123/callback",),
        frozenset({"connect.tools.read"}),
    )
    assert client.redirect_uris[0].startswith("http://127.0.0.1:")


def test_duplicate_client_registration_is_rejected():
    with pytest.raises(ValueError):
        OAuthClientRegistry((CLIENT, CLIENT))


def test_pkce_s256_verifier_matches_and_is_constant_time_safe():
    assert verify_pkce_s256(VERIFIER, CHALLENGE) is True
    assert verify_pkce_s256(VERIFIER + "x", CHALLENGE) is False
    assert verify_pkce_s256("short", CHALLENGE) is False
    assert verify_pkce_s256(VERIFIER, "not-a-challenge") is False
    assert verify_pkce_s256(VERIFIER, CHALLENGE + "x") is False


def test_authorization_request_is_validation_only_not_a_grant():
    result = validate_authorization_request(authorization_request(), clients=REGISTRY)
    assert not hasattr(result, "authorization_code")
    assert not hasattr(result, "access_token")
