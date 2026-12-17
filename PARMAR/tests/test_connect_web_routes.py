import io
import json
from types import SimpleNamespace

import pytest

from PARMAR.connect.client_auth import VerifiedClientIdentity
from PARMAR.connect.sqlite_invitations import SQLiteInvitationRegistry
from PARMAR.connect.web_routes import handle_connect_get, handle_connect_post


class FakeRequest:
    def __init__(self):
        self.status = None
        self.headers = {}
        self.body = io.BytesIO()
        self.wfile = self.body
        self.error = None
        self.connection = object()

    def send_response(self, status):
        self.status = status

    def send_header(self, name, value):
        self.headers[name] = value

    def end_headers(self):
        pass

    def send_error(self, status, message):
        self.status = status
        self.error = message


def context(owner="owner-1"):
    return SimpleNamespace(principal=SimpleNamespace(user_id=owner))


@pytest.fixture
def registry(tmp_path):
    return SQLiteInvitationRegistry(tmp_path / "connect.sqlite3")


def decode(request):
    return json.loads(request.body.getvalue())


def send(request, status, payload):
    request.body = io.BytesIO()
    handle_connect_post(
        request,
        path="/api/connect/invitations",
        payload=payload,
        context=context(),
        registry=registry,
        public_base_url="https://parmar.example",
    )
    return request


def test_owner_can_create_shareable_invitation(registry):
    request = FakeRequest()
    handled = handle_connect_post(
        request,
        path="/api/connect/invitations",
        payload={"scopes": ["connect.tools.read"], "ttl_seconds": 300},
        context=context(),
        registry=registry,
        public_base_url="https://parmar.example",
    )
    result = decode(request)
    assert handled is True
    assert request.status == 201
    assert result["url"].startswith("https://parmar.example/connect/invitations/")
    assert "#parmar-connect-token=" in result["url"]
    assert result["client_redemption"] == "not_configured"


def test_invitation_creation_requires_configured_public_base_url(registry):
    request = FakeRequest()
    handle_connect_post(
        request,
        path="/api/connect/invitations",
        payload={},
        context=context(),
        registry=registry,
        public_base_url="",
    )
    assert request.status == 503
    with registry._connect() as db:
        assert db.execute("SELECT COUNT(*) FROM connect_invitations").fetchone()[0] == 0


def test_owner_can_list_pending_requests_and_approve_scope_subset(registry):
    created = registry.create(owner_id="owner-1", scopes={"connect.tools.read"})
    pending = registry.submit_request(
        invitation_token=created.token,
        client_id="verified-client-1",
        client_name="Compatible AI Client",
        requested_scopes={"connect.tools.read"},
    )
    request = FakeRequest()
    assert handle_connect_get(
        request,
        path="/api/connect/requests",
        context=context(),
        registry=registry,
    )
    assert request.status == 200
    assert decode(request)["requests"][0]["request_id"] == pending.request_id

    decision = FakeRequest()
    handle_connect_post(
        decision,
        path=f"/api/connect/requests/{pending.request_id}/decision",
        payload={"decision": "accept", "approved_scopes": ["connect.tools.read"]},
        context=context(),
        registry=registry,
        public_base_url="https://parmar.example",
    )
    assert decision.status == 200
    assert decode(decision)["request"]["status"] == "approved"


def test_cross_owner_request_access_is_hidden(registry):
    created = registry.create(owner_id="owner-1", scopes={"connect.tools.read"})
    pending = registry.submit_request(
        invitation_token=created.token,
        client_id="verified-client-1",
        client_name="Compatible AI Client",
        requested_scopes={"connect.tools.read"},
    )
    request = FakeRequest()
    handle_connect_post(
        request,
        path=f"/api/connect/requests/{pending.request_id}/decision",
        payload={"decision": "reject"},
        context=context("owner-2"),
        registry=registry,
        public_base_url="https://parmar.example",
    )
    assert request.status == 404
    assert registry.pending_for_owner(owner_id="owner-1")


@pytest.mark.parametrize("payload", [
    {"decision": ["accept"], "approved_scopes": ["connect.tools.read"]},
    {"decision": "accept", "approved_scopes": ["admin"]},
    {"decision": "reject", "approved_scopes": ["connect.tools.read"]},
    {"decision": "accept", "client_id": "spoofed"},
])
def test_invalid_decision_payloads_fail_closed(registry, payload):
    created = registry.create(owner_id="owner-1", scopes={"connect.tools.read"})
    pending = registry.submit_request(
        invitation_token=created.token,
        client_id="verified-client-1",
        client_name="Compatible AI Client",
        requested_scopes={"connect.tools.read"},
    )
    request = FakeRequest()
    handle_connect_post(
        request,
        path=f"/api/connect/requests/{pending.request_id}/decision",
        payload=payload,
        context=context(),
        registry=registry,
        public_base_url="https://parmar.example",
    )
    assert request.status == 400
    assert registry.pending_for_owner(owner_id="owner-1")


def test_owner_can_revoke_pending_invitation(registry):
    created = registry.create(owner_id="owner-1", scopes={"connect.tools.read"})
    request = FakeRequest()
    handle_connect_post(
        request,
        path=f"/api/connect/invitations/{created.invitation_id}/revoke",
        payload={},
        context=context(),
        registry=registry,
        public_base_url="https://parmar.example",
    )
    assert request.status == 200
    assert decode(request)["revoked"] is True


def test_owner_can_list_and_revoke_active_approved_consent(registry):
    created = registry.create(owner_id="owner-1", scopes={"connect.tools.read"})
    pending = registry.submit_request(
        invitation_token=created.token,
        client_id="verified-client-1",
        client_name="Compatible AI Client",
        requested_scopes={"connect.tools.read"},
    )
    approved = registry.decide(
        owner_id="owner-1", request_id=pending.request_id,
        decision="accept", approved_scopes={"connect.tools.read"},
    )
    listing = FakeRequest()
    assert handle_connect_get(
        listing, path="/api/connect/consents", context=context(), registry=registry,
    )
    assert listing.status == 200
    assert decode(listing)["consents"][0]["request_id"] == approved.request_id

    revoke = FakeRequest()
    handle_connect_post(
        revoke,
        path=f"/api/connect/consents/{approved.request_id}/revoke",
        payload={"reason_code": "owner_withdrawn"},
        context=context(),
        registry=registry,
        public_base_url="https://parmar.example",
    )
    assert revoke.status == 200
    assert decode(revoke)["revoked"] is True
    assert decode(revoke)["already_revoked"] is False
    assert registry.approved_for_owner(owner_id="owner-1") == ()


def test_consent_revocation_route_is_owner_scoped(registry):
    created = registry.create(owner_id="owner-1", scopes={"connect.tools.read"})
    pending = registry.submit_request(
        invitation_token=created.token,
        client_id="verified-client-1",
        client_name="Compatible AI Client",
        requested_scopes={"connect.tools.read"},
    )
    approved = registry.decide(
        owner_id="owner-1", request_id=pending.request_id,
        decision="accept", approved_scopes={"connect.tools.read"},
    )
    request = FakeRequest()
    handle_connect_post(
        request,
        path=f"/api/connect/consents/{approved.request_id}/revoke",
        payload={},
        context=context("owner-2"),
        registry=registry,
        public_base_url="https://parmar.example",
    )
    assert request.status == 404
    assert len(registry.approved_for_owner(owner_id="owner-1")) == 1


def test_owner_can_read_own_consent_revocation_audit(registry):
    created = registry.create(owner_id="owner-1", scopes={"connect.tools.read"})
    pending = registry.submit_request(
        invitation_token=created.token,
        client_id="verified-client-1",
        client_name="Compatible AI Client",
        requested_scopes={"connect.tools.read"},
    )
    approved = registry.decide(
        owner_id="owner-1", request_id=pending.request_id,
        decision="accept", approved_scopes={"connect.tools.read"},
    )
    registry.revoke_consent(
        owner_id="owner-1", request_id=approved.request_id,
        reason_code="owner_withdrawn",
    )
    request = FakeRequest()
    assert handle_connect_get(
        request, path="/api/connect/consent-revocations",
        context=context(), registry=registry,
    )
    assert request.status == 200
    events = decode(request)["revocations"]
    assert len(events) == 1
    assert events[0]["owner_id"] == "owner-1"
    assert events[0]["request_id"] == approved.request_id
    assert events[0]["reason_code"] == "owner_withdrawn"

    foreign = FakeRequest()
    handle_connect_get(
        foreign, path="/api/connect/consent-revocations",
        context=context("owner-2"), registry=registry,
    )
    assert foreign.status == 200
    assert decode(foreign)["revocations"] == []


def test_unmatched_route_is_not_claimed(registry):
    assert not handle_connect_get(
        FakeRequest(),
        path="/api/connect/unknown",
        context=context(),
        registry=registry,
    )


@pytest.mark.parametrize("base_url", [
    "http://parmar.example",
    "https://user:pass@parmar.example",
    "https://parmar.example?token=secret",
    "https://parmar.example/#fragment",
])
def test_invalid_public_base_url_does_not_create_invitation(registry, base_url):
    request = FakeRequest()
    handle_connect_post(
        request,
        path="/api/connect/invitations",
        payload={},
        context=context(),
        registry=registry,
        public_base_url=base_url,
    )
    assert request.status == 503
    with registry._connect() as db:
        assert db.execute("SELECT COUNT(*) FROM connect_invitations").fetchone()[0] == 0


def redeem(registry, created, *, resolver, payload_overrides=None):
    request = FakeRequest()
    payload = {
        "invitation_id": created.invitation_id,
        "invitation_token": created.token,
        "requested_scopes": ["connect.tools.read"],
    }
    payload.update(payload_overrides or {})
    handled = handle_connect_post(
        request,
        path="/api/connect/redemptions",
        payload=payload,
        context=context(),
        registry=registry,
        public_base_url="https://parmar.example",
        client_identity_resolver=resolver,
    )
    assert handled is True
    return request


def test_client_redemption_fails_closed_when_verified_auth_is_not_configured(registry):
    created = registry.create(owner_id="owner-1", scopes={"connect.tools.read"})
    request = redeem(registry, created, resolver=None)
    assert request.status == 503
    assert registry.pending_for_owner(owner_id="owner-1") == ()


def test_client_redemption_passes_only_direct_tls_connection_to_resolver(registry):
    created = registry.create(owner_id="owner-1", scopes={"connect.tools.read"})
    seen = []
    request = redeem(
        registry, created,
        resolver=lambda connection: seen.append(connection) or VerifiedClientIdentity("client-1", "Verified Client"),
    )
    assert request.status == 202
    assert len(seen) == 1
    assert seen[0] is request.connection


def test_client_redemption_uses_only_server_verified_client_identity(registry):
    created = registry.create(owner_id="owner-1", scopes={"connect.tools.read"})
    seen = []
    request = redeem(
        registry, created,
        resolver=lambda connection: seen.append(connection) or VerifiedClientIdentity("registered-client-7", "Trusted AI Connector"),
        payload_overrides={"client_id": "attacker-controlled", "client_name": "Fake Client"},
    )
    assert request.status == 400
    assert seen == []


def test_client_redemption_creates_owner_request_from_verified_identity(registry):
    created = registry.create(owner_id="owner-1", scopes={"connect.tools.read"})
    seen = []
    request = redeem(
        registry, created,
        resolver=lambda connection: seen.append(connection) or VerifiedClientIdentity("registered-client-7", "Trusted AI Connector"),
    )
    assert request.status == 202
    assert seen == [request.connection]
    body = decode(request)
    assert body["status"] == "pending"
    assert body["owner_inbox"] == "available"
    assert body["notification_delivery"] == "not_configured"
    pending = registry.pending_for_owner(owner_id="owner-1")
    assert len(pending) == 1
    assert pending[0].client_id == "registered-client-7"
    assert pending[0].client_name == "Trusted AI Connector"


def test_client_redemption_rejects_invitation_id_token_mismatch(registry):
    created = registry.create(owner_id="owner-1", scopes={"connect.tools.read"})
    import uuid
    request = redeem(
        registry, created,
        resolver=lambda _connection: VerifiedClientIdentity("registered-client-7", "Trusted AI Connector"),
        payload_overrides={"invitation_id": str(uuid.uuid4())},
    )
    assert request.status == 404
    assert registry.pending_for_owner(owner_id="owner-1") == ()


def test_client_redemption_does_not_expose_invitation_secret_in_response(registry):
    created = registry.create(owner_id="owner-1", scopes={"connect.tools.read"})
    request = redeem(
        registry, created,
        resolver=lambda _connection: VerifiedClientIdentity("registered-client-7", "Trusted AI Connector"),
    )
    response = request.body.getvalue()
    assert created.token.encode() not in response
    assert b"Authorization" not in response



def test_client_redemption_rejects_unverified_resolver_result(registry):
    created = registry.create(owner_id="owner-1", scopes={"connect.tools.read"})
    request = redeem(registry, created, resolver=lambda _connection: {"client_id": "spoofed"})
    assert request.status == 401
    assert registry.pending_for_owner(owner_id="owner-1") == ()


def test_client_redemption_rejects_resolver_failure_without_leaking_details(registry):
    created = registry.create(owner_id="owner-1", scopes={"connect.tools.read"})

    def failed(_connection):
        raise RuntimeError("private verifier internals")

    request = redeem(registry, created, resolver=failed)
    assert request.status == 401
    assert "private verifier internals" not in (request.error or "")


def test_client_redemption_is_single_use_and_replay_is_denied(registry):
    created = registry.create(owner_id="owner-1", scopes={"connect.tools.read"})
    resolver = lambda _connection: VerifiedClientIdentity("registered-client-7", "Trusted AI Connector")
    first = redeem(registry, created, resolver=resolver)
    second = redeem(registry, created, resolver=resolver)
    assert first.status == 202
    assert second.status == 409
    assert len(registry.pending_for_owner(owner_id="owner-1")) == 1


def test_client_redemption_cannot_escalate_requested_scopes(registry):
    created = registry.create(owner_id="owner-1", scopes={"connect.tools.read"})
    request = redeem(
        registry, created,
        resolver=lambda _connection: VerifiedClientIdentity("registered-client-7", "Trusted AI Connector"),
        payload_overrides={"requested_scopes": ["connect.tools.read", "connect.tools.write"]},
    )
    assert request.status == 400
    assert registry.pending_for_owner(owner_id="owner-1") == ()


@pytest.mark.parametrize("path", [
    "/api/connect/requests",
    "/api/connect/consents",
    "/api/connect/consent-revocations",
])
def test_application_get_dispatcher_mounts_all_owner_read_endpoints(monkeypatch, path):
    from PARMAR.interface import futuristic_app

    registry = object()
    trusted_context = object()
    calls = []

    monkeypatch.setattr(
        futuristic_app, "_reject_client_identity",
        lambda _request, _parsed: False,
    )

    def resolve_context(request):
        request.request_context = trusted_context
        return True

    monkeypatch.setattr(futuristic_app, "_resolve_request_context", resolve_context)
    monkeypatch.setattr(
        futuristic_app, "_has_trusted_account_context",
        lambda context: context is trusted_context,
    )
    monkeypatch.setattr(
        futuristic_app, "_connect_invitation_registry",
        lambda: registry,
    )

    def dispatch(request, *, path, context, registry):
        calls.append((path, context, registry))
        return True

    monkeypatch.setattr(futuristic_app, "handle_connect_get", dispatch)
    request = SimpleNamespace(
        path=path,
        send_error=lambda status, message: pytest.fail(
            f"Unexpected application rejection: {status} {message}"
        ),
    )

    futuristic_app.PARMARRequestHandler.do_GET(request)

    assert calls == [(path, trusted_context, registry)]


def test_application_post_dispatcher_mounts_owner_consent_revocation(monkeypatch):
    from PARMAR.interface import futuristic_app

    path = "/api/connect/consents/123e4567-e89b-42d3-a456-426614174000/revoke"
    payload = {"reason_code": "owner_revoked"}
    body = json.dumps(payload).encode("utf-8")
    registry = object()
    trusted_context = object()
    calls = []

    monkeypatch.setattr(
        futuristic_app, "_reject_client_identity",
        lambda *_args: False,
    )
    monkeypatch.setattr(
        futuristic_app, "_unsafe_request_origin_is_valid",
        lambda _request: True,
    )

    def resolve_context(request):
        request.request_context = trusted_context
        return True

    monkeypatch.setattr(futuristic_app, "_resolve_request_context", resolve_context)
    monkeypatch.setattr(futuristic_app, "_require_csrf", lambda *_args: True)
    monkeypatch.setattr(
        futuristic_app, "_has_trusted_account_context",
        lambda context: context is trusted_context,
    )
    monkeypatch.setattr(
        futuristic_app, "_connect_invitation_registry",
        lambda: registry,
    )

    def dispatch(request, *, path, payload, context, registry, public_base_url):
        calls.append((path, payload, context, registry))
        return True

    monkeypatch.setattr(futuristic_app, "handle_connect_post", dispatch)
    request = SimpleNamespace(
        path=path,
        headers={
            "Content-Length": str(len(body)),
            "Content-Type": "application/json",
        },
        rfile=io.BytesIO(body),
        send_error=lambda status, message: pytest.fail(
            f"Unexpected application rejection: {status} {message}"
        ),
    )

    futuristic_app.PARMARRequestHandler.do_POST(request)

    assert calls == [(path, payload, trusted_context, registry)]
