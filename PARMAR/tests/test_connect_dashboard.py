from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "interface" / "static"


def test_connect_dashboard_is_registered_as_workspace_view():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert 'id="section-connect"' in html
    assert 'data-section="connect"' in html
    assert 'href="/static/connect-dashboard.css"' in html
    assert 'src="/static/connect-dashboard.js"' in html
    assert 'id="connect-create-invitation"' in html
    assert 'id="connect-request-list"' in html


def test_marketplace_links_to_connect_without_adding_primary_navigation():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert 'data-section="connect">Open Connect</button>' in html
    primary_nav = html.split('<nav class="nav" aria-label="Primary navigation">', 1)[1].split("</nav>", 1)[0]
    assert 'data-section="connect"' not in primary_nav


def test_connect_dashboard_uses_authenticated_csrf_requests_and_safe_dom_rendering():
    script = (STATIC / "connect-dashboard.js").read_text(encoding="utf-8")
    assert "X-CSRF-Token" in script
    assert "credentials: 'same-origin'" in script
    assert "cache: 'no-store'" in script
    assert "textContent" in script
    assert "innerHTML" not in script
    assert "/api/connect/invitations" in script
    assert "/api/connect/requests" in script
    assert "/decision" in script
    assert "/revoke" in script


def test_dashboard_does_not_claim_client_redemption_or_push_notifications_are_live():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert "must explicitly redeem the invitation" in html
    assert "not automatically connect" in html
    assert "No mandatory paid AI API" in html
