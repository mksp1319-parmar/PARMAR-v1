"""One-time invitation and user-consent lifecycle for PARMAR CONNECT.

This in-memory registry is a deterministic domain foundation, not production
persistence or a notification delivery service. Production must supply durable,
transactional storage and authenticated routes around this state machine.
"""
from __future__ import annotations

import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Iterable

ALLOWED_SCOPES = frozenset({"connect.tools.read"})
DEFAULT_INVITATION_TTL_SECONDS = 600
MAX_INVITATION_TTL_SECONDS = 1800
_TOKEN_BYTES = 32


class InvitationError(ValueError):
    """Base class for safe invitation lifecycle errors."""


class InvitationNotFound(InvitationError):
    """Invitation or connection request does not exist or is not accessible."""


class InvitationExpired(InvitationError):
    """Invitation expired before it was redeemed."""


class InvitationAlreadyUsed(InvitationError):
    """Invitation was already redeemed or revoked."""


class InvalidInvitation(InvitationError):
    """Invitation input or requested permission is invalid."""


@dataclass(frozen=True)
class Invitation:
    invitation_id: str
    owner_id: str
    token_digest: str
    scopes: frozenset[str]
    created_at: datetime
    expires_at: datetime
    status: str = "pending"


@dataclass(frozen=True)
class ConnectionRequest:
    request_id: str
    invitation_id: str
    owner_id: str
    client_id: str
    client_name: str
    requested_scopes: frozenset[str]
    created_at: datetime
    status: str = "pending"
    approved_scopes: frozenset[str] = frozenset()
    decided_at: datetime | None = None


@dataclass(frozen=True)
class CreatedInvitation:
    invitation_id: str
    token: str
    expires_at: datetime
    scopes: frozenset[str]


class InvitationRegistry:
    """Process-local reference implementation; never use as production storage."""

    def __init__(self) -> None:
        self._invitations: dict[str, Invitation] = {}
        self._token_index: dict[str, str] = {}
        self._requests: dict[str, ConnectionRequest] = {}

    @staticmethod
    def _now(value: datetime | None) -> datetime:
        current = value if value is not None else datetime.now(timezone.utc)
        if not isinstance(current, datetime) or current.tzinfo is None or current.utcoffset() is None:
            raise InvalidInvitation("A timezone-aware timestamp is required.")
        return current.astimezone(timezone.utc)

    @staticmethod
    def _identity(value: str, label: str) -> str:
        if not isinstance(value, str) or not value.strip() or len(value) > 200:
            raise InvalidInvitation(f"{label} must be a non-empty string of at most 200 characters.")
        return value.strip()

    @staticmethod
    def _scopes(values: Iterable[str]) -> frozenset[str]:
        if isinstance(values, (str, bytes)):
            raise InvalidInvitation("Scopes must be an iterable of scope strings.")
        try:
            result = frozenset(values)
        except TypeError as exc:
            raise InvalidInvitation("Scopes must be an iterable of scope strings.") from exc
        if not result or any(not isinstance(item, str) for item in result):
            raise InvalidInvitation("At least one valid scope is required.")
        if not result.issubset(ALLOWED_SCOPES):
            raise InvalidInvitation("One or more requested scopes are not currently available.")
        return result

    def create(
        self,
        *,
        owner_id: str,
        scopes: Iterable[str],
        ttl_seconds: int = DEFAULT_INVITATION_TTL_SECONDS,
        now: datetime | None = None,
    ) -> CreatedInvitation:
        owner = self._identity(owner_id, "owner_id")
        granted_scopes = self._scopes(scopes)
        if isinstance(ttl_seconds, bool) or not isinstance(ttl_seconds, int):
            raise InvalidInvitation("Invitation lifetime must be an integer.")
        if not 30 <= ttl_seconds <= MAX_INVITATION_TTL_SECONDS:
            raise InvalidInvitation("Invitation lifetime must be between 30 and 1800 seconds.")

        created_at = self._now(now)
        token = secrets.token_urlsafe(_TOKEN_BYTES)
        digest = hashlib.sha256(token.encode("ascii")).hexdigest()
        invitation_id = str(uuid.uuid4())
        expires_at = created_at + timedelta(seconds=ttl_seconds)
        self._invitations[invitation_id] = Invitation(
            invitation_id=invitation_id,
            owner_id=owner,
            token_digest=digest,
            scopes=granted_scopes,
            created_at=created_at,
            expires_at=expires_at,
        )
        self._token_index[digest] = invitation_id
        # The raw token is returned once; only its digest is retained.
        return CreatedInvitation(invitation_id, token, expires_at, granted_scopes)

    def submit_request(
        self,
        *,
        invitation_token: str,
        client_id: str,
        client_name: str,
        requested_scopes: Iterable[str],
        now: datetime | None = None,
    ) -> ConnectionRequest:
        current = self._now(now)
        if not isinstance(invitation_token, str) or not invitation_token or len(invitation_token) > 256:
            raise InvalidInvitation("A valid invitation token is required.")
        digest = hashlib.sha256(invitation_token.encode("utf-8")).hexdigest()
        invitation_id = self._token_index.get(digest)
        invitation = self._invitations.get(invitation_id or "")
        if invitation is None:
            raise InvitationNotFound("Invitation is invalid or unavailable.")
        if invitation.status != "pending":
            raise InvitationAlreadyUsed("Invitation is no longer available.")
        if current >= invitation.expires_at:
            self._invitations[invitation.invitation_id] = Invitation(
                **{**invitation.__dict__, "status": "expired"}
            )
            raise InvitationExpired("Invitation has expired.")

        verified_client_id = self._identity(client_id, "client_id")
        safe_client_name = self._identity(client_name, "client_name")
        scopes = self._scopes(requested_scopes)
        if not scopes.issubset(invitation.scopes):
            raise InvalidInvitation("Requested permissions exceed the invitation's allowed scopes.")

        request_id = str(uuid.uuid4())
        request = ConnectionRequest(
            request_id=request_id,
            invitation_id=invitation.invitation_id,
            owner_id=invitation.owner_id,
            client_id=verified_client_id,
            client_name=safe_client_name,
            requested_scopes=scopes,
            created_at=current,
        )
        self._requests[request_id] = request
        self._invitations[invitation.invitation_id] = Invitation(
            **{**invitation.__dict__, "status": "redeemed"}
        )
        return request

    def pending_for_owner(
        self, *, owner_id: str, now: datetime | None = None
    ) -> tuple[ConnectionRequest, ...]:
        owner = self._identity(owner_id, "owner_id")
        current = self._now(now)
        return tuple(sorted(
            (request for request in self._requests.values()
             if request.owner_id == owner and request.status == "pending"),
            key=lambda item: (item.created_at, item.request_id),
        ))

    def decide(
        self,
        *,
        owner_id: str,
        request_id: str,
        decision: str,
        approved_scopes: Iterable[str] = (),
        now: datetime | None = None,
    ) -> ConnectionRequest:
        owner = self._identity(owner_id, "owner_id")
        current = self._now(now)
        request_key = self._identity(request_id, "request_id")
        request = self._requests.get(request_key)
        if request is None or request.owner_id != owner:
            raise InvitationNotFound("Connection request is unavailable.")
        if request.status != "pending":
            raise InvitationAlreadyUsed("Connection request has already been decided.")
        if decision not in {"accept", "reject"}:
            raise InvalidInvitation("Decision must be accept or reject.")

        if decision == "reject":
            granted = frozenset()
            status = "rejected"
        else:
            granted = self._scopes(approved_scopes)
            if not granted or not granted.issubset(request.requested_scopes):
                raise InvalidInvitation("Approved permissions must be a non-empty subset of requested permissions.")
            status = "approved"

        updated = ConnectionRequest(
            request_id=request.request_id,
            invitation_id=request.invitation_id,
            owner_id=request.owner_id,
            client_id=request.client_id,
            client_name=request.client_name,
            requested_scopes=request.requested_scopes,
            created_at=request.created_at,
            status=status,
            approved_scopes=granted,
            decided_at=current,
        )
        self._requests[request_key] = updated
        return updated

    def revoke_invitation(self, *, owner_id: str, invitation_id: str) -> None:
        owner = self._identity(owner_id, "owner_id")
        key = self._identity(invitation_id, "invitation_id")
        invitation = self._invitations.get(key)
        if invitation is None or invitation.owner_id != owner:
            raise InvitationNotFound("Invitation is unavailable.")
        if invitation.status != "pending":
            raise InvitationAlreadyUsed("Invitation is no longer pending.")
        self._invitations[key] = Invitation(
            **{**invitation.__dict__, "status": "revoked"}
        )
