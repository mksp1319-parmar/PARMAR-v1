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
            _metadata(redirect_uris=["http://attacker.example/callback"]),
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


class _Headers:
    def __init__(self, values):
        self._values = values

    def get_all(self, name, default=None):
        return self._values.get(name.lower(), default if default is not None else [])


class _Response:
    def __init__(self, *, status=200, body=b"", headers=None):
        self.status = status
        self.headers = _Headers(headers or {"content-type": ["application/json"]})
        self._body = body

    def read(self, limit):
        return self._body[:limit]


class _FakePinnedConnection:
    instances = []
    response = None

    def __init__(self, hostname, port, address, *, timeout, context):
        self.hostname = hostname
        self.port = port
        self.address = address
        self.timeout = timeout
        self.context = context
        self.request_args = None
        self.closed = False
        type(self).instances.append(self)

    def request(self, method, target, *, headers):
        self.request_args = (method, target, headers)

    def getresponse(self):
        return type(self).response

    def close(self):
        self.closed = True


def _public_resolver(host, port, *, type):
    return [_dns_record("93.184.216.34")]


def test_cimd_fetch_uses_validated_numeric_destination_and_hostname_tls(monkeypatch):
    from PARMAR.connect import cimd

    _FakePinnedConnection.instances = []
    _FakePinnedConnection.response = _Response(body=_metadata())
    monkeypatch.setattr(cimd, "_PinnedHTTPSConnection", _FakePinnedConnection)

    result = cimd.fetch_cimd_metadata(CLIENT_ID, resolver=_public_resolver)

    assert result.client_id == CLIENT_ID
    connection = _FakePinnedConnection.instances[0]
    assert connection.hostname == "client.example"
    assert connection.port == 443
    assert connection.address == "93.184.216.34"
    assert connection.timeout == 5.0
    assert connection.request_args[0:2] == ("GET", "/.well-known/oauth-client")
    assert connection.request_args[2]["Accept"] == "application/json"
    assert connection.request_args[2]["Accept-Encoding"] == "identity"
    assert connection.closed is True


def test_cimd_fetch_rejects_redirects_without_following_them(monkeypatch):
    from PARMAR.connect import cimd

    _FakePinnedConnection.instances = []
    _FakePinnedConnection.response = _Response(
        status=302,
        headers={
            "content-type": ["application/json"],
            "location": ["https://127.0.0.1/private"],
        },
    )
    monkeypatch.setattr(cimd, "_PinnedHTTPSConnection", _FakePinnedConnection)

    with pytest.raises(CIMDValidationError, match="redirects are not followed"):
        cimd.fetch_cimd_metadata(CLIENT_ID, resolver=_public_resolver)
    assert len(_FakePinnedConnection.instances) == 1
    assert _FakePinnedConnection.instances[0].closed is True


def test_cimd_fetch_rejects_oversized_and_ambiguous_http_framing(monkeypatch):
    from PARMAR.connect import cimd

    _FakePinnedConnection.instances = []
    _FakePinnedConnection.response = _Response(
        body=b"{}",
        headers={
            "content-type": ["application/json"],
            "content-length": ["2", "2"],
        },
    )
    monkeypatch.setattr(cimd, "_PinnedHTTPSConnection", _FakePinnedConnection)

    with pytest.raises(CIMDValidationError, match="ambiguous Content-Length"):
        cimd.fetch_cimd_metadata(CLIENT_ID, resolver=_public_resolver)


def test_cimd_fetch_rejects_non_public_dns_before_opening_connection(monkeypatch):
    from PARMAR.connect import cimd

    _FakePinnedConnection.instances = []

    def private_resolver(host, port, *, type):
        return [_dns_record("127.0.0.1")]

    monkeypatch.setattr(cimd, "_PinnedHTTPSConnection", _FakePinnedConnection)
    with pytest.raises(CIMDValidationError, match="non-public"):
        cimd.fetch_cimd_metadata(CLIENT_ID, resolver=private_resolver)
    assert _FakePinnedConnection.instances == []


def test_cimd_fetch_rejects_invalid_timeout_before_network(monkeypatch):
    from PARMAR.connect import cimd

    _FakePinnedConnection.instances = []
    monkeypatch.setattr(cimd, "_PinnedHTTPSConnection", _FakePinnedConnection)
    with pytest.raises(CIMDValidationError, match="timeout"):
        cimd.fetch_cimd_metadata(CLIENT_ID, resolver=_public_resolver, timeout=0)
    assert _FakePinnedConnection.instances == []



def test_pinned_https_connection_connects_to_numeric_ip_and_keeps_tls_hostname(monkeypatch):
    from PARMAR.connect.cimd import _PinnedHTTPSConnection

    calls = []
    raw_socket = object()
    wrapped_socket = object()

    class FakeContext:
        def wrap_socket(self, sock, *, server_hostname):
            calls.append(("tls", sock, server_hostname))
            return wrapped_socket

    def fake_create_connection(address, *, timeout):
        calls.append(("connect", address, timeout))
        return raw_socket

    monkeypatch.setattr("PARMAR.connect.cimd.socket.create_connection", fake_create_connection)
    connection = _PinnedHTTPSConnection(
        "client.example",
        443,
        "93.184.216.34",
        timeout=3.0,
        context=FakeContext(),
    )
    connection.connect()

    assert calls == [
        ("connect", ("93.184.216.34", 443), 3.0),
        ("tls", raw_socket, "client.example"),
    ]
    assert connection.sock is wrapped_socket


def test_pinned_https_connection_refuses_non_public_ip():
    from PARMAR.connect.cimd import _PinnedHTTPSConnection

    import ssl

    with pytest.raises(CIMDValidationError, match="not globally routable"):
        _PinnedHTTPSConnection(
            "client.example",
            443,
            "127.0.0.1",
            timeout=3.0,
            context=ssl.create_default_context(),
        )


def test_cimd_cache_hits_without_refetching_and_expires_by_ttl():
    from PARMAR.connect.cimd import CIMDMetadataCache

    now = [10.0]
    cache = CIMDMetadataCache(ttl_seconds=30, clock=lambda: now[0])
    document = parse_cimd_metadata(
        _metadata(), requested_client_id=CLIENT_ID, content_type="application/json"
    )
    calls = []

    def fetcher(client_id):
        calls.append(client_id)
        return document

    assert cache.get_or_fetch(CLIENT_ID, fetcher=fetcher) is document
    assert cache.get_or_fetch(CLIENT_ID, fetcher=fetcher) is document
    assert calls == [CLIENT_ID]
    now[0] = 40.0
    assert cache.get(CLIENT_ID) is None
    assert cache.get_or_fetch(CLIENT_ID, fetcher=fetcher) is document
    assert calls == [CLIENT_ID, CLIENT_ID]


def test_cimd_cache_is_bounded_and_evicts_least_recently_used():
    from PARMAR.connect.cimd import CIMDMetadataCache

    cache = CIMDMetadataCache(max_entries=2, ttl_seconds=60)
    docs = []
    for host in ("one.example", "two.example", "three.example"):
        client_id = f"https://{host}/.well-known/oauth-client"
        doc = parse_cimd_metadata(
            _metadata(client_id=client_id),
            requested_client_id=client_id,
            content_type="application/json",
        )
        docs.append(doc)
        cache.put(doc)
    assert len(cache) == 2
    assert cache.get(docs[0].client_id) is None
    assert cache.get(docs[1].client_id) is docs[1]
    assert cache.get(docs[2].client_id) is docs[2]


@pytest.mark.parametrize("kwargs", [
    {"max_entries": 0},
    {"max_entries": 129},
    {"ttl_seconds": 0},
    {"ttl_seconds": 301},
])
def test_cimd_cache_rejects_unbounded_capacity_or_ttl(kwargs):
    from PARMAR.connect.cimd import CIMDMetadataCache

    with pytest.raises(ValueError):
        CIMDMetadataCache(**kwargs)


def test_cimd_cache_rejects_fetcher_identity_mismatch():
    from PARMAR.connect.cimd import CIMDMetadataCache

    cache = CIMDMetadataCache()
    other_id = "https://other.example/.well-known/client"
    wrong = parse_cimd_metadata(
        _metadata(client_id=other_id),
        requested_client_id=other_id,
        content_type="application/json",
    )
    with pytest.raises(CIMDValidationError, match="different client identity"):
        cache.get_or_fetch(CLIENT_ID, fetcher=lambda _: wrong)
    assert len(cache) == 0


def test_cimd_cache_does_not_cache_fetch_failures():
    from PARMAR.connect.cimd import CIMDMetadataCache

    cache = CIMDMetadataCache()

    def fail(_):
        raise CIMDValidationError("fetch failed")

    with pytest.raises(CIMDValidationError, match="fetch failed"):
        cache.get_or_fetch(CLIENT_ID, fetcher=fail)
    assert len(cache) == 0


def test_cimd_oauth_resolver_is_disabled_by_default_and_static_clients_win():
    from PARMAR.connect.cimd import CIMDMetadataCache, OAuthClientResolver
    from PARMAR.connect.oauth import OAuthClientRegistration, OAuthClientRegistry
    from PARMAR.connect.invitations import ALLOWED_SCOPES

    static = OAuthClientRegistration(
        "known-static", ("https://static.example/cb",), frozenset({"connect.tools.read"})
    )
    registry = OAuthClientRegistry((static,))
    calls = []
    resolver = OAuthClientResolver(
        static_clients=registry,
        cimd_cache=CIMDMetadataCache(),
        allowed_scopes=frozenset({"connect.tools.read"}),
        fetcher=lambda client_id: calls.append(client_id),
    )
    assert resolver.get("known-static") is static
    assert resolver.get(CLIENT_ID) is None
    assert calls == []


def test_cimd_oauth_resolver_requires_explicit_opt_in_and_policy_scope_ceiling():
    from PARMAR.connect.cimd import CIMDMetadataCache, OAuthClientResolver
    from PARMAR.connect.oauth import OAuthClientRegistry
    from PARMAR.connect.invitations import ALLOWED_SCOPES

    doc = parse_cimd_metadata(
        _metadata(), requested_client_id=CLIENT_ID, content_type="application/json"
    )
    resolver = OAuthClientResolver(
        static_clients=OAuthClientRegistry(()),
        cimd_cache=CIMDMetadataCache(),
        enabled=True,
        allowed_scopes=frozenset({"connect.tools.read"}),
        fetcher=lambda _: doc,
    )
    client = resolver.get(CLIENT_ID)
    assert client is not None
    assert client.client_id == CLIENT_ID
    assert client.redirect_uris == doc.redirect_uris
    assert client.allowed_scopes == frozenset({"connect.tools.read"})


def test_cimd_oauth_resolver_rejects_bad_metadata_without_falling_back_to_trust():
    from PARMAR.connect.cimd import CIMDMetadataCache, OAuthClientResolver
    from PARMAR.connect.oauth import OAuthClientRegistry

    resolver = OAuthClientResolver(
        static_clients=OAuthClientRegistry(()),
        cimd_cache=CIMDMetadataCache(),
        enabled=True,
        allowed_scopes=frozenset({"connect.tools.read"}),
        fetcher=lambda _: (_ for _ in ()).throw(CIMDValidationError("untrusted")),
    )
    assert resolver.get(CLIENT_ID) is None


def test_cimd_client_id_is_accepted_only_as_canonical_https_url():
    from PARMAR.connect.oauth import OAuthClientRegistration

    registration = OAuthClientRegistration(
        CLIENT_ID, ("https://client.example/callback",),
        frozenset({"connect.tools.read"}),
    )
    assert registration.client_id == CLIENT_ID


def test_cimd_oauth_full_path_requires_owner_approval_before_code_issuance(tmp_path):
    from PARMAR.connect.cimd import CIMDMetadataCache, OAuthClientResolver
    from PARMAR.connect.oauth import OAuthAuthorizationError, OAuthClientRegistry, validate_authorization_request
    from PARMAR.connect.sqlite_invitations import AuthorizationCodeError, SQLiteInvitationRegistry

    metadata = parse_cimd_metadata(
        _metadata(), requested_client_id=CLIENT_ID, content_type="application/json"
    )
    resolver = OAuthClientResolver(
        static_clients=OAuthClientRegistry(()),
        cimd_cache=CIMDMetadataCache(),
        enabled=True,
        allowed_scopes=frozenset({"connect.tools.read"}),
        fetcher=lambda _: metadata,
    )
    registry = SQLiteInvitationRegistry(tmp_path / "connect.sqlite3")
    invitation = registry.create(owner_id="owner-1", scopes={"connect.tools.read"})
    pending = registry.submit_request(
        invitation_token=invitation.token,
        invitation_id=invitation.invitation_id,
        client_id=CLIENT_ID,
        client_name="Example MCP Client",
        requested_scopes={"connect.tools.read"},
    )
    authorization_values = {
        "response_type": "code",
        "client_id": CLIENT_ID,
        "redirect_uri": "https://client.example/callback",
        "scope": "connect.tools.read",
        "state": "state-1234567890",
        "code_challenge": "A" * 43,
        "code_challenge_method": "S256",
        "resource": "https://parmar.example/mcp",
    }
    validated = validate_authorization_request(authorization_values, clients=resolver)

    with pytest.raises(AuthorizationCodeError, match="Owner approval"):
        registry.issue_authorization_code(
            owner_id="owner-1", request_id=pending.request_id,
            authorization_request=validated, clients=resolver,
        )

    with pytest.raises(OAuthAuthorizationError, match="Redirect URI"):
        validate_authorization_request(
            {**authorization_values, "redirect_uri": "https://attacker.example/callback"},
            clients=resolver,
        )

    registry.decide(
        owner_id="owner-1", request_id=pending.request_id,
        decision="accept", approved_scopes={"connect.tools.read"},
    )
    code = registry.issue_authorization_code(
        owner_id="owner-1", request_id=pending.request_id,
        authorization_request=validated, clients=resolver,
    )
    assert isinstance(code, str) and len(code) >= 32

    with pytest.raises(AuthorizationCodeError, match="already exists"):
        registry.issue_authorization_code(
            owner_id="owner-1", request_id=pending.request_id,
            authorization_request=validated, clients=resolver,
        )


def test_cimd_oauth_code_issuance_fails_after_owner_consent_revocation(tmp_path):
    from PARMAR.connect.cimd import CIMDMetadataCache, OAuthClientResolver
    from PARMAR.connect.oauth import OAuthClientRegistry, validate_authorization_request
    from PARMAR.connect.sqlite_invitations import AuthorizationCodeError, SQLiteInvitationRegistry

    metadata = parse_cimd_metadata(
        _metadata(), requested_client_id=CLIENT_ID, content_type="application/json"
    )
    resolver = OAuthClientResolver(
        static_clients=OAuthClientRegistry(()),
        cimd_cache=CIMDMetadataCache(),
        enabled=True,
        allowed_scopes=frozenset({"connect.tools.read"}),
        fetcher=lambda _: metadata,
    )
    registry = SQLiteInvitationRegistry(tmp_path / "revoked-consent.sqlite3")
    invitation = registry.create(owner_id="owner-2", scopes={"connect.tools.read"})
    request = registry.submit_request(
        invitation_token=invitation.token,
        invitation_id=invitation.invitation_id,
        client_id=CLIENT_ID,
        client_name="Example MCP Client",
        requested_scopes={"connect.tools.read"},
    )
    values = {
        "response_type": "code",
        "client_id": CLIENT_ID,
        "redirect_uri": "https://client.example/callback",
        "scope": "connect.tools.read",
        "state": "state-abcdefghijkl",
        "code_challenge": "B" * 43,
        "code_challenge_method": "S256",
        "resource": "https://parmar.example/mcp",
    }
    validated = validate_authorization_request(values, clients=resolver)
    registry.decide(
        owner_id="owner-2", request_id=request.request_id,
        decision="accept", approved_scopes={"connect.tools.read"},
    )
    assert registry.revoke_consent(owner_id="owner-2", request_id=request.request_id)
    with pytest.raises(AuthorizationCodeError, match="revoked"):
        registry.issue_authorization_code(
            owner_id="owner-2", request_id=request.request_id,
            authorization_request=validated, clients=resolver,
        )


def test_cimd_oauth_code_issuance_rechecks_current_redirect_and_approved_scopes(tmp_path):
    import base64
    import hashlib
    from dataclasses import replace

    from PARMAR.connect.cimd import CIMDMetadataCache, OAuthClientResolver
    from PARMAR.connect.oauth import OAuthClientRegistry, validate_authorization_request
    from PARMAR.connect.sqlite_invitations import AuthorizationCodeError, SQLiteInvitationRegistry

    original = parse_cimd_metadata(
        _metadata(), requested_client_id=CLIENT_ID, content_type="application/json"
    )
    changed = parse_cimd_metadata(
        _metadata(redirect_uris=["https://new-client.example/callback"]),
        requested_client_id=CLIENT_ID,
        content_type="application/json",
    )
    original_resolver = OAuthClientResolver(
        static_clients=OAuthClientRegistry(()),
        cimd_cache=CIMDMetadataCache(),
        enabled=True,
        allowed_scopes=frozenset({"connect.tools.read"}),
        fetcher=lambda _: original,
    )
    changed_resolver = OAuthClientResolver(
        static_clients=OAuthClientRegistry(()),
        cimd_cache=CIMDMetadataCache(),
        enabled=True,
        allowed_scopes=frozenset({"connect.tools.read"}),
        fetcher=lambda _: changed,
    )
    registry = SQLiteInvitationRegistry(tmp_path / "metadata-binding.sqlite3")
    invitation = registry.create(owner_id="owner-3", scopes={"connect.tools.read"})
    request = registry.submit_request(
        invitation_token=invitation.token,
        invitation_id=invitation.invitation_id,
        client_id=CLIENT_ID,
        client_name="Example MCP Client",
        requested_scopes={"connect.tools.read"},
    )
    verifier = "parmar-cimd-verifier-123456789012345678901234"
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode("ascii")).digest()
    ).rstrip(b"=").decode("ascii")
    values = {
        "response_type": "code",
        "client_id": CLIENT_ID,
        "redirect_uri": "https://client.example/callback",
        "scope": "connect.tools.read",
        "state": "state-metadata-check-123",
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "resource": "https://parmar.example/mcp",
    }
    validated = validate_authorization_request(values, clients=original_resolver)
    registry.decide(
        owner_id="owner-3", request_id=request.request_id,
        decision="accept", approved_scopes={"connect.tools.read"},
    )

    with pytest.raises(AuthorizationCodeError, match="not registered"):
        registry.issue_authorization_code(
            owner_id="owner-3", request_id=request.request_id,
            authorization_request=validated, clients=changed_resolver,
        )

    escalated = replace(validated, scopes=frozenset({"connect.tools.write"}))
    with pytest.raises(AuthorizationCodeError, match="not registered"):
        registry.issue_authorization_code(
            owner_id="owner-3", request_id=request.request_id,
            authorization_request=escalated, clients=original_resolver,
        )

    code = registry.issue_authorization_code(
        owner_id="owner-3", request_id=request.request_id,
        authorization_request=validated, clients=original_resolver,
    )
    assert isinstance(code, str) and len(code) >= 32
    redeemed = registry.redeem_authorization_code(
        code=code,
        client_id=CLIENT_ID,
        redirect_uri="https://client.example/callback",
        code_verifier=verifier,
        resource="https://parmar.example/mcp",
    )
    assert redeemed.client_id == CLIENT_ID
    assert redeemed.redirect_uri == "https://client.example/callback"
    assert redeemed.scopes == frozenset({"connect.tools.read"})
    with pytest.raises(AuthorizationCodeError, match="invalid or already consumed"):
        registry.redeem_authorization_code(
            code=code,
            client_id=CLIENT_ID,
            redirect_uri="https://client.example/callback",
            code_verifier=verifier,
            resource="https://parmar.example/mcp",
        )


def test_cimd_resolver_flows_through_token_exchange_refresh_and_mcp_auth(tmp_path):
    import base64
    import hashlib
    from datetime import datetime, timezone

    from PARMAR.connect.cimd import CIMDMetadataCache, OAuthClientResolver
    from PARMAR.connect.oauth import OAuthClientRegistry, validate_authorization_request
    from PARMAR.connect.sqlite_invitations import SQLiteInvitationRegistry
    from PARMAR.connect.tokens import OAuthTokenEndpoint, SQLiteAccessTokenResolver

    issuer = "https://parmar.example"
    resource = "https://parmar.example/mcp"
    now = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)
    metadata = parse_cimd_metadata(
        _metadata(), requested_client_id=CLIENT_ID, content_type="application/json"
    )
    resolver = OAuthClientResolver(
        static_clients=OAuthClientRegistry(()),
        cimd_cache=CIMDMetadataCache(),
        enabled=True,
        allowed_scopes=frozenset({"connect.tools.read"}),
        fetcher=lambda _: metadata,
    )
    registry = SQLiteInvitationRegistry(tmp_path / "cimd-token-path.sqlite3")
    invitation = registry.create(owner_id="owner-token", scopes={"connect.tools.read"}, now=now)
    pending = registry.submit_request(
        invitation_token=invitation.token,
        invitation_id=invitation.invitation_id,
        client_id=CLIENT_ID,
        client_name="CIMD MCP Client",
        requested_scopes={"connect.tools.read"},
        now=now,
    )
    approved = registry.decide(
        owner_id="owner-token",
        request_id=pending.request_id,
        decision="accept",
        approved_scopes={"connect.tools.read"},
        now=now,
    )
    verifier = "parmar-cimd-token-verifier-12345678901234567890"
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode("ascii")).digest()
    ).rstrip(b"=").decode("ascii")
    authorization = validate_authorization_request({
        "response_type": "code",
        "client_id": CLIENT_ID,
        "redirect_uri": "https://client.example/callback",
        "scope": "connect.tools.read",
        "state": "cimd-token-state-123456789",
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "resource": resource,
    }, clients=resolver)
    code = registry.issue_authorization_code(
        owner_id="owner-token",
        request_id=approved.request_id,
        authorization_request=authorization,
        clients=resolver,
        now=now,
    )
    endpoint = OAuthTokenEndpoint(
        registry=registry, clients=resolver, issuer=issuer, resource=resource,
        access_ttl_seconds=900, refresh_ttl_seconds=3600,
    )
    access_resolver = SQLiteAccessTokenResolver(
        registry=registry, clients=resolver, issuer=issuer, resource=resource,
    )
    exchanged = endpoint.handle({
        "grant_type": "authorization_code",
        "client_id": CLIENT_ID,
        "code": code,
        "redirect_uri": "https://client.example/callback",
        "code_verifier": verifier,
        "resource": resource,
    }, now=now)
    assert exchanged.status_code == 200
    first_access = exchanged.body["access_token"]
    first_refresh = exchanged.body["refresh_token"]
    context = access_resolver.resolve(first_access, now=now)
    assert context is not None
    assert context.client_id == CLIENT_ID
    assert context.scopes == frozenset({"connect.tools.read"})

    rotated = endpoint.handle({
        "grant_type": "refresh_token",
        "client_id": CLIENT_ID,
        "refresh_token": first_refresh,
        "resource": resource,
    }, now=now.replace(second=1))
    assert rotated.status_code == 200
    assert rotated.body["refresh_token"] != first_refresh
    assert access_resolver.resolve(first_access, now=now.replace(second=2)) is not None

    assert registry.revoke_consent(owner_id="owner-token", request_id=approved.request_id)
    assert access_resolver.resolve(rotated.body["access_token"], now=now.replace(second=3)) is None
    rejected_refresh = endpoint.handle({
        "grant_type": "refresh_token",
        "client_id": CLIENT_ID,
        "refresh_token": rotated.body["refresh_token"],
        "resource": resource,
    }, now=now.replace(second=4))
    assert rejected_refresh.status_code == 400
    assert rejected_refresh.body["error"] == "invalid_grant"
