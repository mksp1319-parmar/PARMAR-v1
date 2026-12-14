import pytest

from PARMAR.connect.discovery import OAuthDiscovery, OAuthDiscoveryError
from PARMAR.connect.oauth import OAuthClientRegistration, OAuthClientRegistry


def registry():
    return OAuthClientRegistry((
        OAuthClientRegistration(
            client_id="parmar-test-client",
            redirect_uris=("https://client.example/callback",),
            allowed_scopes=frozenset({"connect.tools.read"}),
        ),
    ))


def test_authorization_server_metadata_is_standards_shaped_and_truthful():
    discovery = OAuthDiscovery(
        issuer="https://parmar.example",
        resource="https://parmar.example/mcp",
        clients=registry(),
    )
    metadata = discovery.authorization_server_metadata()
    assert metadata["issuer"] == "https://parmar.example"
    assert metadata["authorization_endpoint"] == "https://parmar.example/oauth/authorize"
    assert metadata["token_endpoint"] == "https://parmar.example/oauth/token"
    assert metadata["response_types_supported"] == ("code",)
    assert metadata["grant_types_supported"] == ("authorization_code", "refresh_token")
    assert metadata["token_endpoint_auth_methods_supported"] == ("none",)
    assert metadata["code_challenge_methods_supported"] == ("S256",)
    assert metadata["authorization_response_iss_parameter_supported"] is True
    assert metadata["scopes_supported"] == ("connect.tools.read",)
    assert "revocation_endpoint" not in metadata
    assert "jwks_uri" not in metadata
    assert "registration_endpoint" not in metadata
    assert "client_id_metadata_document_supported" not in metadata


def test_protected_resource_metadata_is_resource_and_issuer_bound():
    discovery = OAuthDiscovery(
        issuer="https://parmar.example",
        resource="https://parmar.example/mcp",
        clients=registry(),
    )
    metadata = discovery.protected_resource_metadata()
    assert metadata == {
        "resource": "https://parmar.example/mcp",
        "authorization_servers": ("https://parmar.example",),
        "bearer_methods_supported": ("header",),
        "scopes_supported": ("connect.tools.read",),
    }


def test_well_known_paths_support_issuer_and_resource_path_components():
    discovery = OAuthDiscovery(
        issuer="https://parmar.example/tenant",
        resource="https://parmar.example/api/mcp",
        clients=registry(),
    )
    assert discovery.authorization_server_metadata_path == (
        "/.well-known/oauth-authorization-server/tenant"
    )
    assert discovery.protected_resource_metadata_path == (
        "/.well-known/oauth-protected-resource/api/mcp"
    )


def test_discovery_metadata_is_immutable():
    discovery = OAuthDiscovery(
        issuer="https://parmar.example",
        resource="https://parmar.example/mcp",
        clients=registry(),
    )
    metadata = discovery.authorization_server_metadata()
    with pytest.raises(TypeError):
        metadata["issuer"] = "https://attacker.example"
    with pytest.raises(AttributeError):
        metadata["scopes_supported"].append("admin")


@pytest.mark.parametrize("issuer", [
    "http://parmar.example",
    "https://user:password@parmar.example",
    "https://parmar.example?host=evil",
    "https://parmar.example#fragment",
    "https://parmar.example:bad",
    "https://parmar.example./",
])
def test_noncanonical_or_unsafe_issuer_is_rejected(issuer):
    with pytest.raises(OAuthDiscoveryError):
        OAuthDiscovery(issuer=issuer, resource="https://parmar.example/mcp", clients=registry())


@pytest.mark.parametrize("path", [
    "https://evil.example/oauth/token",
    "//evil.example/token",
    "/oauth/token?redirect=https://evil.example",
    "/oauth/token#fragment",
    "/oauth\\token",
    "/oauth token",
])
def test_discovery_endpoint_paths_cannot_be_overridden_or_injected(path):
    with pytest.raises(OAuthDiscoveryError):
        OAuthDiscovery(
            issuer="https://parmar.example",
            resource="https://parmar.example/mcp",
            clients=registry(),
            token_path=path,
        )


def test_metadata_does_not_advertise_dynamic_registration_or_unsupported_flows():
    discovery = OAuthDiscovery(
        issuer="https://parmar.example",
        resource="https://parmar.example/mcp",
        clients=registry(),
    )
    metadata = discovery.authorization_server_metadata()
    assert "implicit" not in metadata["grant_types_supported"]
    assert "password" not in metadata["grant_types_supported"]
    assert "registration_endpoint" not in metadata
