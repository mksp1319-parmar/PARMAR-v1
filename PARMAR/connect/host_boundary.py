"""Socket-level safeguards for a future dedicated CONNECT HTTPS host.

This module deliberately does not create or mount a listener. The embedding
host must call require_tls_connection before reading and must pass the bounded
request to ConnectExternalHTTPAdapter. No forwarded identity is interpreted.
"""
from __future__ import annotations

import ipaddress
import re
import socket
import ssl
from dataclasses import dataclass
from typing import BinaryIO
from urllib.parse import unquote_to_bytes, urlsplit

MAX_CONNECT_HEADER_BYTES = 16_384
MAX_CONNECT_REQUEST_LINE_BYTES = 8_192
MAX_CONNECT_BODY_BYTES = 65_536
_HEADER_NAME = re.compile(r"^[!#$%&'*+.^_`|~0-9A-Za-z-]+$")
_METHOD_TOKEN = re.compile(r"^[A-Za-z0-9!#$%&'*+.^_`|~-]+$")


@dataclass(frozen=True)
class BoundedHTTPRequest:
    method: str
    path: str
    query_string: str
    headers: dict[str, str]
    body: bytes


class ConnectHostProtocolError(ValueError):
    """The raw HTTP request is malformed or exceeds a hard limit."""

    def __init__(self, message: str, *, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


def require_tls_connection(connection: object) -> ssl.SSLSocket:
    """Accept only a real, already-handshaken stdlib TLS socket."""
    if not isinstance(connection, ssl.SSLSocket):
        raise PermissionError("CONNECT external endpoints require a TLS socket.")
    if connection.fileno() < 0 or connection.version() is None:
        raise PermissionError("CONNECT TLS handshake is not established.")
    return connection


def _valid_host_authority(value: str) -> bool:
    """Validate DNS/IPv4 or bracketed IPv6 Host authority with optional port."""
    if not value or any(ord(char) <= 32 or ord(char) >= 127 for char in value):
        return False
    port_text: str | None = None
    if value.startswith("["):
        closing = value.find("]")
        if closing < 0:
            return False
        try:
            address = ipaddress.ip_address(value[1:closing])
        except ValueError:
            return False
        if not isinstance(address, ipaddress.IPv6Address):
            return False
        suffix = value[closing + 1:]
        if suffix:
            if not suffix.startswith(":"):
                return False
            port_text = suffix[1:]
    else:
        if value.count(":") > 1:
            return False
        hostname, separator, port = value.partition(":")
        if separator:
            port_text = port
        normalized = hostname[:-1] if hostname.endswith(".") else hostname
        if not normalized or len(normalized) > 253 or ".." in normalized:
            return False
        if any(not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", label) for label in normalized.split(".")):
            return False
    if port_text is not None:
        if not port_text.isascii() or not port_text.isdecimal():
            return False
        if not 1 <= int(port_text) <= 65535:
            return False
    return True

def read_bounded_http_request(stream: BinaryIO) -> BoundedHTTPRequest:
    """Read one origin-form HTTP/1.x request without unbounded body buffering.

    Transfer-Encoding/chunked requests, duplicate headers, folded headers,
    oversized headers/bodies, and ambiguous Content-Length are rejected.
    The caller is responsible for socket timeouts and TLS verification.
    """
    line = stream.readline(MAX_CONNECT_REQUEST_LINE_BYTES + 1)
    if len(line) > MAX_CONNECT_REQUEST_LINE_BYTES or not line.endswith(b"\r\n"):
        raise ConnectHostProtocolError("Invalid or oversized request line.")
    try:
        request_line = line[:-2].decode("ascii")
        method, target, version = request_line.split(" ")
    except (UnicodeDecodeError, ValueError) as exc:
        raise ConnectHostProtocolError("Malformed request line.") from exc
    if not _METHOD_TOKEN.fullmatch(method) or len(method) > 32 or version not in {"HTTP/1.0", "HTTP/1.1"}:
        raise ConnectHostProtocolError("Unsupported HTTP request line.")
    if not target.startswith("/") or target.startswith("//"):
        raise ConnectHostProtocolError("Only origin-form request targets are accepted.")
    # Reject raw controls before urlsplit: its normalization behavior can
    # otherwise erase selected control characters from untrusted targets.
    if any(ord(char) <= 32 or ord(char) == 127 for char in target):
        raise ConnectHostProtocolError("Control characters in request target are not allowed.")
    parsed_target = urlsplit(target)
    if parsed_target.scheme or parsed_target.netloc or parsed_target.fragment:
        raise ConnectHostProtocolError("Invalid request target.")
    if re.search(r"%(?![0-9A-Fa-f]{2})", target):
        raise ConnectHostProtocolError("Malformed percent-encoding in request target.")
    try:
        decoded_path = unquote_to_bytes(parsed_target.path).decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise ConnectHostProtocolError("Request path is not valid UTF-8.") from exc
    if (
        "\\\\" in parsed_target.path
        or "//" in parsed_target.path
        or "\\\\" in decoded_path
        or "//" in decoded_path
        or re.search(r"%(?:2f|5c|2e)", parsed_target.path, re.IGNORECASE)
        or any(ord(char) < 32 or ord(char) == 127 for char in decoded_path)
        or any(segment in {".", ".."} for segment in decoded_path.split("/"))
    ):
        raise ConnectHostProtocolError("Ambiguous or non-canonical request path.")

    headers: dict[str, str] = {}
    consumed = len(line)
    while True:
        remaining = MAX_CONNECT_HEADER_BYTES - consumed
        if remaining <= 0:
            raise ConnectHostProtocolError("HTTP headers are too large.", status_code=431)
        header_line = stream.readline(remaining + 1)
        consumed += len(header_line)
        if consumed > MAX_CONNECT_HEADER_BYTES or not header_line.endswith(b"\r\n"):
            raise ConnectHostProtocolError("Invalid or oversized HTTP headers.", status_code=431)
        if header_line == b"\r\n":
            break
        if header_line[:1] in {b" ", b"\t"} or b":" not in header_line:
            raise ConnectHostProtocolError("Malformed or folded HTTP header.")
        raw_name, raw_value = header_line[:-2].split(b":", 1)
        try:
            name = raw_name.decode("ascii").lower()
            value = raw_value.decode("latin-1").strip()
        except UnicodeDecodeError as exc:
            raise ConnectHostProtocolError("Malformed HTTP header.") from exc
        # RFC field values permit horizontal tab, but not other C0 controls
        # or DEL. Compare against the actual tab character, not "\\t".
        if any((ord(char) < 32 and char != "\t") or ord(char) == 127 for char in value):
            raise ConnectHostProtocolError("Control characters in HTTP header values are not allowed.")
        if not _HEADER_NAME.fullmatch(name) or name in headers:
            raise ConnectHostProtocolError("Invalid or duplicate HTTP header.")
        headers[name] = value

    host_value = headers.get("host")
    if version == "HTTP/1.1" and host_value is None:
        raise ConnectHostProtocolError("HTTP/1.1 requires a Host header.")
    if host_value is not None and not _valid_host_authority(host_value):
        raise ConnectHostProtocolError("Invalid HTTP Host authority.")
    if headers.get("transfer-encoding"):
        raise ConnectHostProtocolError("Transfer-Encoding is not supported.")
    raw_length = headers.get("content-length", "0")
    if not raw_length.isascii() or not raw_length.isdecimal():
        raise ConnectHostProtocolError("Invalid Content-Length.")
    if len(raw_length) > len(str(MAX_CONNECT_BODY_BYTES)):
        raise ConnectHostProtocolError("HTTP body is too large.", status_code=413)
    body_length = int(raw_length)
    if body_length > MAX_CONNECT_BODY_BYTES:
        raise ConnectHostProtocolError("HTTP body is too large.", status_code=413)
    body = stream.read(body_length)
    if not isinstance(body, bytes) or len(body) != body_length:
        raise ConnectHostProtocolError("Incomplete HTTP request body.")
    return BoundedHTTPRequest(
        method=method,
        path=parsed_target.path or "/",
        query_string=parsed_target.query,
        headers=headers,
        body=body,
    )


def safe_connect_log_fields(request: BoundedHTTPRequest, status: int) -> dict[str, object]:
    """Return a minimal log record without user-controlled paths or credentials."""
    return {
        "method": request.method,
        "route": "external-connect",
        "status": int(status),
        "body_bytes": len(request.body),
    }
