import io
import json
from types import SimpleNamespace

import pytest

from PARMAR.connect.sqlite_invitations import SQLiteInvitationRegistry
from PARMAR.connect.web_routes import handle_connect_get, handle_connect_post


class FakeRequest:
    def __init__(self):
        self.status = None
        self.headers = {}
        self.body = io.BytesIO()
        self.wfile = self.body
        self.error = None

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