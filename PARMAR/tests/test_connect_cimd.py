import json
import socket

import pytest

from PARMAR.connect.cimd import (
    CIMDValidationError,
    MAX_CIMD_DOCUMENT_BYTES,
    parse_cimd_metadata,
    resolve_public_addresses,
    validate_cimd_url,
)

CLIENT_ID = "https://client.example/.well-known/oauth-client"


@pytest.mark.parametrize("url", [
    "http://client.example/metadata",
    "https://",
    "https://user@client.example/metadata",
    "https://user:pass@client.example/metadata",
    "https://client.example/metadata#fragment",
    "https://client.example/metadata?next=https://evil.example",
    "https://client.example.:443/metadata",
    "https://client.example:/metadata",
    "https://client.example:99999/metadata",
    "https://client.example/%2e%2e/private",
    "https://client.example/a\\\\b",
    "https://client.example/%zz",
    "https://client.example/white space",
    "https://client.example:443/metadata",
])
def test_cimd_url_rejects_unsafe_or_noncanonical_values(url):
    with pytest.raises(CIMDValidationError):
        validate_cimd_url(url)


def test_cimd_url_accepts_canonical_https_url():
    assert validate_cimd_url(CLIENT_ID) == CLIENT_ID
    assert validate_cimd_url("https://client.example:8443/metadata") == (
        "https://client.example:8443/metadata"
    )


def _dns_record(address):
    family = socket.AF_INET6 if ":" in address else socket.AF_INET
    sockaddr = (address, 443, 0, 0) if family == socket.AF_INET6 else (address, 443)
    return (family, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", sockaddr)


@pytest.mark.parametrize("address", [
    "127.0.0.1",
    "10.0.0.8",
    "169.254.169.254",
    "192.168.1.1",
    "::1",
    "fc00::1",
    "fe80::1",
    "224.0.0.1",
])
def test_dns_resolution_rejects_non_public_addresses(address):
    def resolver(host, port, *, type):
        return [_dns_record(address)]

    with pytest.raises(CIMDValidationError, match="non-public"):
        resolve_public_addresses("client.example", resolver=resolver)


def test_dns_resolution_rejects_mixed_public_and_private_answers():
    def resolver(host, port, *, type):
        return [_dns_record("93.184.216.34"), _dns_record("10.0.0.8")]

    with pytest.raises(CIMDValidationError, match="non-public"):
        resolve_public_addresses("client.example", resolver=resolver)


def test_dns_resolution_returns_only_deduplicated_public_addresses():
    def resolver(host, port, *, type):
        return [
            _dns_record("93.184.216.34"),
            _dns_record("93.184.216.34"),
            _dns_record("2606:2800:220:1:248:1893:25c8:1946"),
        ]

    assert resolve_public_addresses("client.example", resolver=resolver) == (
        "93.184.216.34",
        "2606:2800:220:1:248:1893:25c8:1946",
    )


def _metadata(**overrides):
    value = {
        "client_id": CLIENT_ID,
        "client_name": "Example MCP Client",
        "redirect_uris": ["https://client.example/callback"],
        "token_endpoint_auth_method": "none",
    }
    value.update(overrides)
    return json.dumps(value).encode("utf-8")


def test_cimd_metadata_parses_identity_and_public_redirects():
    parsed = parse_cimd_metadata(
        _metadata(),
        requested_client_id=CLIENT_ID,
        content_type="application/json; charset=utf-8",
    )
    assert parsed.client_id == CLIENT_ID
    assert parsed.client_name == "Example MCP Client"
    assert parsed.redirect_uris == ("https://client.example/callback",)
    assert parsed.token_endpoint_auth_method == "none"


@pytest.mark.parametrize("body,content_type", [
    (b'{"client_id":"x","client_id":"y","redirect_uris":["https://client.example/callback"]}', "application/json"),
    (b'{"client_id":NaN,"redirect_uris":["https://client.example/callback"]}', "application/json"),
    (b'{"client_id":', "application/json"),
    (b'{"client_id":"x","redirect_uris":["https://client.example/callback"]}', "text/html"),
    (b'{"client_id":"x","redirect_uris":["https://client.example/callback"]}', "application/jsonp"),
])
def test_cimd_metadata_rejects_duplicate_invalid_or_wrong_media_type(body, content_type):
    with pytest.raises(CIMDValidationError):
        parse_cimd_metadata(
            body,
            requested_client_id=CLIENT_ID,
            content_type=content_type,
        )


def test_cimd_metadata_rejects_identity_mismatch_and_invalid_redirects():
    with pytest.raises(CIMDValidationError, match="does not match"):
        parse_cimd_metadata(
            _metadata(client_id="https://attacker.example/client"),
            requested_client_id=CLIENT_ID,
            content_type="application/json",
        )
    with pytest.raises(CIMDValidationError, match="redirect_uris"):
        parse_cimd_metadata(
            _metadata(redirect_uris=["https://attacker.example/callback"]),
            requested_client_id=CLIENT_ID,
            content_type="application/json",
        )


def test_cimd_metadata_rejects_private_auth_methods_and_duplicate_redirects():
    with pytest.raises(CIMDValidationError, match="public CIMD"):
        parse_cimd_metadata(
            _metadata(token_endpoint_auth_method="client_secret_post"),
            requested_client_id=CLIENT_ID,
            content_type="application/json",
        )
    with pytest.raises(CIMDValidationError, match="redirect_uris"):
        parse_cimd_metadata(
            _metadata(redirect_uris=[
                "https://client.example/callback",
                "https://client.example/callback",
            ]),
            requested_client_id=CLIENT_ID,
            content_type="application/json",
        )


def test_cimd_metadata_enforces_document_size_and_redirect_count_limits():
    with pytest.raises(CIMDValidationError, match="too large"):
        parse_cimd_metadata(
            b" " * (MAX_CIMD_DOCUMENT_BYTES + 1),
            requested_client_id=CLIENT_ID,
            content_type="application/json",
        )
    with pytest.raises(CIMDValidationError, match="redirect_uris"):
        parse_cimd_metadata(
            _metadata(redirect_uris=[
                f"https://client.example/callback/{index}" for index in range(21)
            ]),
            requested_client_id=CLIENT_ID,
            content_type="application/json",
        )
