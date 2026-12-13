import pytest

from PARMAR.connect.compatibility import (
    ClientCompatibility,
    ClientCompatibilityError,
    ClientCompatibilityRegistry,
)


def descriptor(**overrides):
    values = {
        "client_id": "sample.client",
        "display_name": "Sample Client",
        "status": "unverified",
        "protocols": ("mcp",),
        "transports": ("streamable-http",),
        "authentication_methods": ("oauth2-authorization-code-pkce-s256",),
    }
    values.update(overrides)
    return ClientCompatibility(**values)


def test_unverified_client_is_never_reported_compatible():
    registry = ClientCompatibilityRegistry((descriptor(),))
    assert not registry.is_compatible(
        "sample.client",
        protocol="mcp",
        transport="streamable-http",
        authentication_method="oauth2-authorization-code-pkce-s256",
    )


def test_verified_client_requires_version_evidence_and_timestamp():
    with pytest.raises(ClientCompatibilityError, match="require a tested version"):
        descriptor(status="verified")


def test_verified_client_matches_only_declared_capabilities():
    client = descriptor(
        status="verified",
        tested_version="1.2.3",
        evidence_url="https://example.org/ci/run/123",
        verified_at="2026-12-12T10:00:00Z",
    )
    registry = ClientCompatibilityRegistry((client,))
    assert registry.is_compatible(
        "sample.client",
        protocol="mcp",
        transport="streamable-http",
        authentication_method="oauth2-authorization-code-pkce-s256",
    )
    assert not registry.is_compatible(
        "sample.client",
        protocol="mcp",
        transport="streamable-http",
        authentication_method="mtls",
    )


@pytest.mark.parametrize("url", ["http://example.org/evidence", "https://", "not-a-url"])
def test_verified_client_rejects_non_https_or_invalid_evidence(url):
    with pytest.raises(ClientCompatibilityError):
        descriptor(
            status="verified",
            tested_version="1.2",
            evidence_url=url,
            verified_at="2026-12-12T10:00:00Z",
        )


def test_unverified_and_disabled_records_cannot_claim_evidence():
    with pytest.raises(ClientCompatibilityError, match="cannot carry verification evidence"):
        descriptor(evidence_url="https://example.org/evidence")


def test_registry_rejects_duplicate_ids_and_non_tuple_input():
    with pytest.raises(ClientCompatibilityError, match="Duplicate"):
        ClientCompatibilityRegistry((descriptor(), descriptor(display_name="Other")))
    with pytest.raises(TypeError):
        ClientCompatibilityRegistry([descriptor()])


@pytest.mark.parametrize(
    "client_id,display_name",
    [
        ("openai.chatgpt", "ChatGPT"),
        ("anthropic.claude", "Claude"),
    ],
)
def test_named_external_clients_stay_unverified_without_end_to_end_evidence(
    client_id, display_name
):
    # Protocol-level support in a vendor product is not evidence that PARMAR
    # has completed that vendor's OAuth registration and deployed-host flow.
    client = descriptor(
        client_id=client_id,
        display_name=display_name,
        status="unverified",
    )
    registry = ClientCompatibilityRegistry((client,))
    assert not registry.is_compatible(
        client_id,
        protocol="mcp",
        transport="streamable-http",
        authentication_method="oauth2-authorization-code-pkce-s256",
    )


def test_unknown_or_disabled_client_fails_closed():
    disabled = descriptor(status="disabled")
    registry = ClientCompatibilityRegistry((disabled,))
    assert registry.get("unknown.client") is None
    assert not registry.is_compatible(
        "sample.client",
        protocol="mcp",
        transport="streamable-http",
        authentication_method="oauth2-authorization-code-pkce-s256",
    )
