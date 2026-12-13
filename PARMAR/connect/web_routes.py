"""Owner routes and a fail-closed client redemption handler contract for CONNECT.

The host does not dispatch client redemption until verified authentication is
configured. Owner identity is never accepted from JSON.
"""
from __future__ import annotations

import json
import re
from typing import Callable

from PARMAR.connect.client_auth import VerifiedClientIdentity
from PARMAR.connect.invitation_links import build_invitation_url
from PARMAR.connect.invitations import (
    InvitationAlreadyUsed,
    InvitationError,
    InvitationExpired,
    InvitationNotFound,
    InvalidInvitation,
)
from PARMAR.connect.sqlite_invitations import SQLiteInvitationRegistry
from urllib.parse import urlsplit

_ID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$",
    re.IGNORECASE,
)


def _send(request, status: int, payload: dict[str, object]) -> None:
    body = json.dumps(payload, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    request.send_response(status)
    request.send_header("Content-Type", "application/json")
    request.send_header("Content-Length", str(len(body)))
    request.send_header("Cache-Control", "no-store")
    request.send_header("X-Content-Type-Options", "nosniff")
    request.end_headers()
    request.wfile.write(body)


def _owner_id(context: object) -> str:
    principal = getattr(context, "principal", None)
    user_id = getattr(principal, "user_id", None)
    if user_id is None:
        raise PermissionError
    return str(user_id)


def _public_request(record) -> dict[str, object]:
    return {
        "request_id": record.request_id,
        "invitation_id": record.invitation_id,
        "client": {"id": record.client_id, "name": record.client_name},
        "requested_scopes": sorted(record.requested_scopes),
        "status": record.status,
        "created_at": record.created_at.isoformat(),
    }


def _public_consent(record) -> dict[str, object]:
    return {
        "request_id": record.request_id,
        "client": {"id": record.client_id, "name": record.client_name},
        "approved_scopes": sorted(record.approved_scopes),
        "approved_at": record.decided_at.isoformat() if record.decided_at else None,
    }


def handle_connect_get(
    request: object,
    *,
    path: str,
    context: object,
    registry: SQLiteInvitationRegistry,
) -> bool:
    if path not in {"/api/connect/requests", "/api/connect/consents", "/api/connect/consent-revocations"}:
        return False
    try:
        owner = _owner_id(context)
        if path == "/api/connect/requests":
            records = registry.pending_for_owner(owner_id=owner)
        elif path == "/api/connect/consents":
            records = registry.approved_for_owner(owner_id=owner)
        else:
            records = registry.list_consent_revocation_events(owner_id=owner, limit=100)
    except PermissionError:
        request.send_error(401, "A trusted authenticated account session is required")
        return True
    except Exception:
        request.send_error(503, "CONNECT storage is unavailable")
        return True
    if path == "/api/connect/requests":
        _send(request, 200, {"requests": [_public_request(item) for item in records]})
    elif path == "/api/connect/consents":
        _send(request, 200, {"consents": [_public_consent(item) for item in records]})
    else:
        _send(request, 200, {"revocations": records})
    return True


def handle_connect_post(
    request: object,
    *,
    path: str,
    payload: dict[str, object],
    context: object,
    registry: SQLiteInvitationRegistry,
    public_base_url: str,
    client_identity_resolver: Callable[[object], VerifiedClientIdentity] | None = None,
) -> bool:
    if path == "/api/connect/redemptions":
        if set(payload) != {"invitation_id", "invitation_token", "requested_scopes"}:
            request.send_error(400, "Redemption requires invitation_id, invitation_token, and requested_scopes only")
            return True
        invitation_id = payload.get("invitation_id")
        invitation_token = payload.get("invitation_token")
        scopes = payload.get("requested_scopes")
        if not isinstance(invitation_id, str) or not _ID_RE.fullmatch(invitation_id):
            request.send_error(400, "Invitation identifier is invalid")
            return True
        if not isinstance(invitation_token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{32,256}", invitation_token):
            request.send_error(400, "Invitation secret is invalid")
            return True
        if not isinstance(scopes, list) or not scopes or any(not isinstance(item, str) for item in scopes):
            request.send_error(400, "Requested permissions must be a non-empty list of strings")
            return True
        if client_identity_resolver is None:
            request.send_error(503, "Verified client authentication is not configured")
            return True
        # Identity comes only from the server's direct TLS connection object.
        # Proxy-supplied certificate headers and request-body identities are ignored.
        connection = getattr(request, "connection", None)
        try:
            identity = client_identity_resolver(connection)
            if type(identity) is not VerifiedClientIdentity:
                raise PermissionError("Client identity was not issued by trusted authentication middleware")
        except Exception:
            request.send_error(401, "Client authentication failed")
            return True
        try:
            record = registry.submit_request(
                invitation_token=invitation_token,
                invitation_id=invitation_id,
                client_id=identity.client_id,
                client_name=identity.client_name,
                requested_scopes=scopes,
            )
        except InvitationNotFound:
            request.send_error(404, "Invitation is invalid or unavailable")
            return True
        except InvitationExpired:
            request.send_error(410, "Invitation has expired")
            return True
        except InvitationAlreadyUsed:
            request.send_error(409, "Invitation is no longer available")
            return True
        except InvitationError:
            request.send_error(400, "Invitation or requested permissions are invalid")
            return True
        except Exception:
            request.send_error(503, "CONNECT storage is unavailable")
            return True
        _send(request, 202, {
            "request_id": record.request_id,
            "status": "pending",
            "owner_inbox": "available",
            "notification_delivery": "not_configured",
        })
        return True

    if path == "/api/connect/invitations":
        try:
            owner = _owner_id(context)
        except PermissionError:
            request.send_error(401, "A trusted authenticated account session is required")
            return True
        if set(payload) - {"scopes", "ttl_seconds"}:
            request.send_error(400, "Unsupported invitation fields")
            return True
        scopes = payload.get("scopes", ["connect.tools.read"])
        ttl = payload.get("ttl_seconds", 600)
        if not isinstance(scopes, list) or any(not isinstance(item, str) for item in scopes):
            request.send_error(400, "Invitation scopes must be a list of strings")
            return True
        if isinstance(ttl, bool) or not isinstance(ttl, int):
            request.send_error(400, "Invitation lifetime must be an integer")
            return True
        if not public_base_url:
            request.send_error(503, "CONNECT public base URL is not configured")
            return True
        try:
            parsed_base = urlsplit(public_base_url)
            _ = parsed_base.port
        except ValueError:
            request.send_error(503, "CONNECT public base URL is invalid")
            return True
        if (
            parsed_base.scheme != "https"
            or not parsed_base.hostname
            or parsed_base.username is not None
            or parsed_base.password is not None
            or parsed_base.query
            or parsed_base.fragment
        ):
            request.send_error(503, "CONNECT public base URL is invalid")
            return True
        try:
            created = registry.create(owner_id=owner, scopes=scopes, ttl_seconds=ttl)
            link = build_invitation_url(public_base_url, created)
        except InvalidInvitation as error:
            request.send_error(400, str(error))
            return True
        except Exception:
            request.send_error(503, "CONNECT invitation storage is unavailable")
            return True
        _send(request, 201, {
            "invitation_id": created.invitation_id,
            "url": link,
            "expires_at": created.expires_at.isoformat(),
            "scopes": sorted(created.scopes),
            "client_redemption": "not_configured",
        })
        return True

    prefix = "/api/connect/requests/"
    suffix = "/decision"
    if path.startswith(prefix) and path.endswith(suffix):
        try:
            owner = _owner_id(context)
        except PermissionError:
            request.send_error(401, "A trusted authenticated account session is required")
            return True
        request_id = path[len(prefix):-len(suffix)]
        if not _ID_RE.fullmatch(request_id):
            request.send_error(404, "Connection request not found")
            return True
        if set(payload) - {"decision", "approved_scopes"}:
            request.send_error(400, "Unsupported decision fields")
            return True
        decision = payload.get("decision")
        scopes = payload.get("approved_scopes", [])
        if not isinstance(decision, str) or decision not in {"accept", "reject"}:
            request.send_error(400, "Decision must be accept or reject")
            return True
        if not isinstance(scopes, list) or any(not isinstance(item, str) for item in scopes):
            request.send_error(400, "Approved scopes must be a list of strings")
            return True
        if decision == "reject" and scopes:
            request.send_error(400, "Rejected requests cannot grant permissions")
            return True
        try:
            record = registry.decide(
                owner_id=owner,
                request_id=request_id,
                decision=decision,
                approved_scopes=scopes,
            )
        except InvitationNotFound:
            request.send_error(404, "Connection request not found")
            return True
        except (InvitationAlreadyUsed, InvitationExpired):
            request.send_error(409, "Connection request is no longer pending")
            return True
        except InvitationError:
            request.send_error(400, "Connection decision is invalid")
            return True
        except Exception:
            request.send_error(503, "CONNECT storage is unavailable")
            return True
        _send(request, 200, {"request": _public_request(record), "approved_scopes": sorted(record.approved_scopes)})
        return True

    consent_prefix = "/api/connect/consents/"
    consent_suffix = "/revoke"
    if path.startswith(consent_prefix) and path.endswith(consent_suffix):
        try:
            owner = _owner_id(context)
        except PermissionError:
            request.send_error(401, "A trusted authenticated account session is required")
            return True
        request_id = path[len(consent_prefix):-len(consent_suffix)]
        if not _ID_RE.fullmatch(request_id):
            request.send_error(404, "Approved consent not found")
            return True
        if set(payload) - {"reason_code"}:
            request.send_error(400, "Unsupported consent revocation fields")
            return True
        reason_code = payload.get("reason_code", "owner_revoked")
        if not isinstance(reason_code, str):
            request.send_error(400, "Revocation reason code is invalid")
            return True
        try:
            revoked = registry.revoke_consent(
                owner_id=owner, request_id=request_id, reason_code=reason_code,
            )
        except InvitationNotFound:
            request.send_error(404, "Approved consent not found")
            return True
        except InvalidInvitation:
            request.send_error(409, "Consent is not eligible for revocation")
            return True
        except Exception:
            request.send_error(503, "CONNECT storage is unavailable")
            return True
        _send(request, 200, {
            "revoked": True, "request_id": request_id,
            "already_revoked": not revoked,
        })
        return True

    revoke_prefix = "/api/connect/invitations/"
    revoke_suffix = "/revoke"
    if path.startswith(revoke_prefix) and path.endswith(revoke_suffix):
        try:
            owner = _owner_id(context)
        except PermissionError:
            request.send_error(401, "A trusted authenticated account session is required")
            return True
        invitation_id = path[len(revoke_prefix):-len(revoke_suffix)]
        if not _ID_RE.fullmatch(invitation_id):
            request.send_error(404, "Invitation not found")
            return True
        if payload:
            request.send_error(400, "Revocation accepts an empty JSON object only")
            return True
        try:
            registry.revoke_invitation(owner_id=owner, invitation_id=invitation_id)
        except InvitationNotFound:
            request.send_error(404, "Invitation not found")
            return True
        except InvitationAlreadyUsed:
            request.send_error(409, "Invitation is no longer pending")
            return True
        except Exception:
            request.send_error(503, "CONNECT storage is unavailable")
            return True
        _send(request, 200, {"revoked": True, "invitation_id": invitation_id})
        return True

    return False
