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


def _is_public_unicast(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Require globally routable unicast; is_global alone includes multicast."""
    return (
        address.is_global
        and not address.is_private
        and not address.is_loopback
        and not address.is_link_local
        and not address.is_multicast
        and not address.is_reserved
        and not address.is_unspecified
    )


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
        if not _is_public_unicast(address):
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


# Network fetching is deliberately isolated from the pure validation helpers.
# This transport connects to a previously validated numeric IP, while TLS SNI
# and certificate verification continue to use the original DNS hostname.
import http.client
import ssl


MAX_CIMD_CONNECT_TIMEOUT_SECONDS = 5.0
MAX_CIMD_READ_TIMEOUT_SECONDS = 5.0


class CIMDTransportError(CIMDValidationError):
    """The remote CIMD document could not be fetched safely."""


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """HTTPSConnection that never resolves the origin hostname during connect."""

    def __init__(
        self,
        hostname: str,
        port: int,
        pinned_address: str,
        *,
        timeout: float,
        context: ssl.SSLContext,
    ) -> None:
        super().__init__(hostname, port=port, timeout=timeout, context=context)
        address = ipaddress.ip_address(pinned_address)
        if not _is_public_unicast(address):
            raise CIMDValidationError("CIMD connection address is not globally routable.")
        self._pinned_address = str(address)

    def connect(self) -> None:
        if self._tunnel_host:
            raise CIMDTransportError("CIMD proxy tunnels are not supported.")
        raw_socket = socket.create_connection(
            (self._pinned_address, self.port),
            timeout=self.timeout,
        )
        try:
            self.sock = self._context.wrap_socket(
                raw_socket,
                server_hostname=self.host,
            )
        except Exception:
            raw_socket.close()
            raise


def fetch_cimd_metadata(
    client_id: str,
    *,
    resolver: Callable[..., list[tuple]] = socket.getaddrinfo,
    timeout: float = MAX_CIMD_CONNECT_TIMEOUT_SECONDS,
) -> CIMDMetadataDocument:
    """Fetch and validate a CIMD document without hostname re-resolution.

    Redirects, proxies, cookies, credentials, compression, and non-200
    responses are rejected. DNS is resolved once; each connection targets
    only a numeric address from that validated answer set, with normal TLS
    hostname and certificate verification retained.
    """
    canonical_url = validate_cimd_url(client_id)
    if (
        isinstance(timeout, bool)
        or not isinstance(timeout, (int, float))
        or not 0 < timeout <= MAX_CIMD_CONNECT_TIMEOUT_SECONDS
    ):
        raise CIMDTransportError("CIMD transport timeout is outside the permitted range.")

    parsed = urlsplit(canonical_url)
    hostname = parsed.hostname
    port = parsed.port or 443
    target = parsed.path or "/"
    addresses = resolve_public_addresses(hostname, resolver=resolver)
    context = ssl.create_default_context()
    last_error: Exception | None = None

    for address in addresses:
        connection = _PinnedHTTPSConnection(
            hostname,
            port,
            address,
            timeout=float(timeout),
            context=context,
        )
        try:
            connection.request(
                "GET",
                target,
                headers={
                    "Accept": "application/json",
                    "Accept-Encoding": "identity",
                    "Connection": "close",
                    "User-Agent": "PARMAR-CONNECT-CIMD/1",
                },
            )
            response = connection.getresponse()
            if response.status != 200:
                raise CIMDTransportError(
                    "CIMD endpoint must return HTTP 200; redirects are not followed."
                )
            content_types = response.headers.get_all("Content-Type", [])
            if len(content_types) != 1:
                raise CIMDTransportError("CIMD response must contain exactly one Content-Type header.")
            content_lengths = response.headers.get_all("Content-Length", [])
            if len(content_lengths) > 1:
                raise CIMDTransportError("CIMD response contains ambiguous Content-Length headers.")
            if content_lengths:
                raw_length = content_lengths[0].strip()
                if not raw_length.isascii() or not raw_length.isdecimal():
                    raise CIMDTransportError("CIMD response Content-Length is invalid.")
                if int(raw_length) > MAX_CIMD_DOCUMENT_BYTES:
                    raise CIMDTransportError("CIMD response exceeds the permitted size.")
            transfer_encodings = response.headers.get_all("Transfer-Encoding", [])
            if transfer_encodings and (
                len(transfer_encodings) != 1
                or transfer_encodings[0].strip().lower() != "chunked"
                or content_lengths
            ):
                raise CIMDTransportError("CIMD response transfer framing is ambiguous.")
            content_encodings = response.headers.get_all("Content-Encoding", [])
            if content_encodings and (
                len(content_encodings) != 1
                or content_encodings[0].strip().lower() != "identity"
            ):
                raise CIMDTransportError("Compressed CIMD responses are not supported.")
            body = response.read(MAX_CIMD_DOCUMENT_BYTES + 1)
            if len(body) > MAX_CIMD_DOCUMENT_BYTES:
                raise CIMDTransportError("CIMD response exceeds the permitted size.")
            if content_lengths and len(body) != int(content_lengths[0].strip()):
                raise CIMDTransportError("CIMD response body length does not match Content-Length.")
            return parse_cimd_metadata(
                body,
                requested_client_id=canonical_url,
                content_type=content_types[0],
            )
        except CIMDValidationError:
            raise
        except (OSError, ssl.SSLError, http.client.HTTPException, TimeoutError) as exc:
            last_error = exc
        finally:
            connection.close()

    raise CIMDTransportError("No validated CIMD destination completed a safe HTTPS request.") from last_error


# The cache is deliberately a transport/metadata optimization only. It does not
# register a client, grant scopes, or satisfy PARMAR owner-consent requirements.
from collections import OrderedDict
from threading import RLock
from time import monotonic


class CIMDMetadataCache:
    """Thread-safe bounded TTL cache for already validated CIMD documents."""

    def __init__(
        self,
        *,
        max_entries: int = 128,
        ttl_seconds: float = 300.0,
        clock: Callable[[], float] = monotonic,
    ) -> None:
        if isinstance(max_entries, bool) or not isinstance(max_entries, int) or not 1 <= max_entries <= 128:
            raise ValueError("CIMD cache capacity must be between 1 and 128 entries.")
        if (
            isinstance(ttl_seconds, bool)
            or not isinstance(ttl_seconds, (int, float))
            or not 0 < ttl_seconds <= 300
        ):
            raise ValueError("CIMD cache TTL must be greater than zero and at most 300 seconds.")
        if not callable(clock):
            raise TypeError("CIMD cache clock must be callable.")
        self._max_entries = max_entries
        self._ttl_seconds = float(ttl_seconds)
        self._clock = clock
        self._entries: OrderedDict[str, tuple[float, CIMDMetadataDocument]] = OrderedDict()
        self._lock = RLock()

    def __len__(self) -> int:
        with self._lock:
            self._purge_expired(self._clock())
            return len(self._entries)

    def _purge_expired(self, now: float) -> None:
        expired = [key for key, (expires, _) in self._entries.items() if expires <= now]
        for key in expired:
            self._entries.pop(key, None)

    def get(self, client_id: str) -> CIMDMetadataDocument | None:
        key = validate_cimd_url(client_id)
        now = self._clock()
        with self._lock:
            self._purge_expired(now)
            entry = self._entries.get(key)
            if entry is None:
                return None
            self._entries.move_to_end(key)
            return entry[1]

    def put(self, document: CIMDMetadataDocument) -> None:
        if type(document) is not CIMDMetadataDocument:
            raise TypeError("Only validated CIMD metadata documents may be cached.")
        key = validate_cimd_url(document.client_id)
        if (
            not document.redirect_uris
            or len(document.redirect_uris) > MAX_CIMD_REDIRECT_URIS
            or len(set(document.redirect_uris)) != len(document.redirect_uris)
            or any(not _valid_redirect_uri(uri) for uri in document.redirect_uris)
            or document.token_endpoint_auth_method != "none"
        ):
            raise CIMDValidationError("CIMD cache accepts only validated public-client metadata.")
        now = self._clock()
        with self._lock:
            self._purge_expired(now)
            self._entries[key] = (now + self._ttl_seconds, document)
            self._entries.move_to_end(key)
            while len(self._entries) > self._max_entries:
                self._entries.popitem(last=False)

    def get_or_fetch(
        self,
        client_id: str,
        *,
        fetcher: Callable[[str], CIMDMetadataDocument] = fetch_cimd_metadata,
    ) -> CIMDMetadataDocument:
        """Return a fresh cached document or fetch and cache a validated result."""
        key = validate_cimd_url(client_id)
        cached = self.get(key)
        if cached is not None:
            return cached
        if not callable(fetcher):
            raise TypeError("CIMD metadata fetcher must be callable.")
        document = fetcher(key)
        if type(document) is not CIMDMetadataDocument or document.client_id != key:
            raise CIMDValidationError("CIMD fetcher returned metadata for a different client identity.")
        self.put(document)
        return document


class OAuthClientResolver(__import__("PARMAR.connect.oauth", fromlist=["OAuthClientRegistry"]).OAuthClientRegistry):
    """Static-first OAuth client resolver with opt-in CIMD metadata lookup.

    CIMD supplies identity and exact redirect URIs only. Scope ceilings are
    deployment policy, and SQLite owner approval remains mandatory.
    """

    def __init__(
        self,
        *,
        static_clients,
        cimd_cache: CIMDMetadataCache,
        enabled: bool = False,
        allowed_scopes: frozenset[str],
        fetcher: Callable[[str], CIMDMetadataDocument] = fetch_cimd_metadata,
    ) -> None:
        from .oauth import OAuthClientRegistry
        from .invitations import ALLOWED_SCOPES

        if type(static_clients) is not OAuthClientRegistry:
            raise TypeError("A validated static OAuthClientRegistry is required.")
        if type(cimd_cache) is not CIMDMetadataCache:
            raise TypeError("A bounded CIMDMetadataCache is required.")
        if type(enabled) is not bool:
            raise TypeError("CIMD opt-in flag must be boolean.")
        if type(allowed_scopes) is not frozenset or not allowed_scopes or not allowed_scopes.issubset(ALLOWED_SCOPES):
            raise ValueError("CIMD scope ceiling must be a non-empty subset of CONNECT scopes.")
        if not callable(fetcher):
            raise TypeError("CIMD fetcher must be callable.")
        super().__init__(static_clients.all_clients())
        self._static_clients = static_clients
        self._cimd_cache = cimd_cache
        self._enabled = enabled
        self._allowed_scopes = allowed_scopes
        self._fetcher = fetcher

    def get(self, client_id: str):
        static = self._static_clients.get(client_id)
        if static is not None:
            return static
        if not self._enabled or not isinstance(client_id, str) or not client_id.startswith("https://"):
            return None
        try:
            document = self._cimd_cache.get_or_fetch(client_id, fetcher=self._fetcher)
            from .oauth import OAuthClientRegistration
            return OAuthClientRegistration(
                client_id=document.client_id,
                redirect_uris=document.redirect_uris,
                allowed_scopes=self._allowed_scopes,
                client_name=document.client_name or "CIMD public client",
                token_endpoint_auth_method=document.token_endpoint_auth_method,
            )
        except (CIMDValidationError, ValueError, TypeError):
            return None
