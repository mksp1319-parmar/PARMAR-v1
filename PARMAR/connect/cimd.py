"""Fail-closed CIMD URL and metadata-document validation primitives.

This module intentionally does not perform HTTP requests. Callers must use a
transport that pins the validated public IP address for the TLS connection;
ordinary URL openers are not safe for untrusted client_id values.
"""
from __future__ import annotations

import ipaddress
import json
import re
import socket
from dataclasses import dataclass
from typing import Callable
from urllib.parse import unquote, urlsplit

from .oauth import _valid_redirect_uri

MAX_CIMD_DOCUMENT_BYTES = 32_768
MAX_CIMD_REDIRECT_URIS = 20
MAX_CIMD_REDIRECT_URI_LENGTH = 2_048
MAX_CIMD_URL_LENGTH = 2_048
_HEX_ESCAPE = re.compile(r"%(?![0-9A-Fa-f]{2})")


class CIMDValidationError(ValueError):
    """Safe validation error for untrusted CIMD identifiers or documents."""


@dataclass(frozen=True)
class CIMDMetadataDocument:
    """Minimal validated metadata needed to identify a public OAuth client."""

    client_id: str
    redirect_uris: tuple[str, ...]
    client_name: str | None = None
    token_endpoint_auth_method: str = "none"


def validate_cimd_url(value: object) -> str:
    """Validate a canonical HTTPS client metadata URL before any network access."""
    if (
        not isinstance(value, str)
        or not value
        or len(value) > MAX_CIMD_URL_LENGTH
        or not value.isascii()
        or any(ord(char) <= 32 or ord(char) == 127 for char in value)
        or "\\" in value
        or _HEX_ESCAPE.search(value)
    ):
        raise CIMDValidationError("CIMD client_id must be a canonical HTTPS URL.")
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError as exc:
        raise CIMDValidationError("CIMD client_id URL is malformed.") from exc

    host = parsed.hostname
    if (
        parsed.scheme != "https"
        or not parsed.netloc
        or not host
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or host.endswith(".")
        or "%" in parsed.netloc
        or parsed.netloc.endswith(":")
        or (port is not None and not 1 <= port <= 65535)
    ):
        raise CIMDValidationError("CIMD client_id must be a canonical HTTPS URL.")

    try:
        ascii_host = host.encode("idna").decode("ascii").lower()
    except UnicodeError as exc:
        raise CIMDValidationError("CIMD client_id hostname is invalid.") from exc
    if ascii_host != host.lower():
        raise CIMDValidationError("CIMD hostname must use canonical ASCII IDNA form.")

    path = parsed.path or "/"
    decoded_path = unquote(path, errors="strict")
    if (
        not path.startswith("/")
        or any(ord(char) < 32 or ord(char) == 127 for char in decoded_path)
        or "\\" in decoded_path
        or any(segment in {".", ".."} for segment in decoded_path.split("/"))
    ):
        raise CIMDValidationError("CIMD client_id path is ambiguous or unsafe.")

    # Reject non-canonical authority spellings and explicit default ports.
    expected_host = f"[{ascii_host}]" if ":" in ascii_host else ascii_host
    expected_authority = expected_host if port in (None, 443) else f"{expected_host}:{port}"
    if parsed.netloc.lower() != expected_authority:
        raise CIMDValidationError("CIMD client_id authority is not canonical.")
    return value


def resolve_public_addresses(
    hostname: str,
    *,
    resolver: Callable[..., list[tuple]] = socket.getaddrinfo,
) -> tuple[str, ...]:
    """Resolve once and reject the hostname if any answer is not globally routable.

    A safe fetch transport must connect to one of these exact returned IPs,
    without performing another DNS lookup, while retaining TLS hostname checks.
    """
    if not isinstance(hostname, str) or not hostname:
        raise CIMDValidationError("CIMD hostname is invalid.")
    try:
        records = resolver(hostname, None, type=socket.SOCK_STREAM)
    except (OSError, socket.gaierror) as exc:
        raise CIMDValidationError("CIMD hostname could not be resolved safely.") from exc
    addresses: list[str] = []
    for record in records:
        try:
            raw = record[4][0]
            address = ipaddress.ip_address(raw)
        except (IndexError, TypeError, ValueError) as exc:
            raise CIMDValidationError("CIMD DNS response contains an invalid address.") from exc
        if not address.is_global:
            raise CIMDValidationError("CIMD hostname resolves to a non-public address.")
        normalized = str(address)
        if normalized not in addresses:
            addresses.append(normalized)
    if not addresses:
        raise CIMDValidationError("CIMD hostname has no usable public address.")
    return tuple(addresses)


def _reject_duplicate_members(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise CIMDValidationError("CIMD metadata contains duplicate JSON members.")
        result[key] = value
    return result


def _reject_json_constant(value: str) -> None:
    raise CIMDValidationError("CIMD metadata contains a non-standard JSON number.")


def parse_cimd_metadata(
    body: bytes,
    *,
    requested_client_id: str,
    content_type: str,
) -> CIMDMetadataDocument:
    """Parse a bounded JSON metadata document and enforce identity/redirect policy."""
    client_id = validate_cimd_url(requested_client_id)
    if not isinstance(body, bytes) or not 1 <= len(body) <= MAX_CIMD_DOCUMENT_BYTES:
        raise CIMDValidationError("CIMD metadata document is empty or too large.")
    if not isinstance(content_type, str):
        raise CIMDValidationError("CIMD metadata content type is invalid.")
    media_type = content_type.split(";", 1)[0].strip().lower()
    if media_type != "application/json":
        raise CIMDValidationError("CIMD metadata must use application/json.")
    try:
        text = body.decode("utf-8", errors="strict")
        document = json.loads(
            text,
            object_pairs_hook=_reject_duplicate_members,
            parse_constant=_reject_json_constant,
        )
    except CIMDValidationError:
        raise
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise CIMDValidationError("CIMD metadata is not valid UTF-8 JSON.") from exc

    if not isinstance(document, dict):
        raise CIMDValidationError("CIMD metadata must be a JSON object.")
    if document.get("client_id") != client_id:
        raise CIMDValidationError("CIMD document client_id does not match its requested URL.")

    redirect_uris = document.get("redirect_uris")
    if (
        not isinstance(redirect_uris, list)
        or not 1 <= len(redirect_uris) <= MAX_CIMD_REDIRECT_URIS
        or any(
            not isinstance(uri, str)
            or len(uri) > MAX_CIMD_REDIRECT_URI_LENGTH
            or not _valid_redirect_uri(uri)
            for uri in redirect_uris
        )
        or len(set(redirect_uris)) != len(redirect_uris)
    ):
        raise CIMDValidationError("CIMD redirect_uris must be a bounded, unique list of valid URIs.")

    client_name = document.get("client_name")
    if client_name is not None and (
        not isinstance(client_name, str)
        or not client_name
        or client_name != client_name.strip()
        or len(client_name) > 120
        or any(ord(char) < 32 or ord(char) == 127 for char in client_name)
    ):
        raise CIMDValidationError("CIMD client_name is invalid.")

    auth_method = document.get("token_endpoint_auth_method", "none")
    if auth_method != "none":
        raise CIMDValidationError("Only public CIMD clients using token_endpoint_auth_method=none are supported.")

    return CIMDMetadataDocument(
        client_id=client_id,
        redirect_uris=tuple(redirect_uris),
        client_name=client_name,
        token_endpoint_auth_method=auth_method,
    )
