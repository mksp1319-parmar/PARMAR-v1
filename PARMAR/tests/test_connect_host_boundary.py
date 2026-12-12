from io import BytesIO
import socket

import pytest

from PARMAR.connect.host_boundary import (
    MAX_CONNECT_BODY_BYTES,
    BoundedHTTPRequest,
    ConnectHostProtocolError,
    read_bounded_http_request,
    require_tls_connection,
    safe_connect_log_fields,
)


def test_reads_origin_form_request_with_bounded_body():
    raw = (
        b"POST /mcp?access_token=secret HTTP/1.1\r\n"
        b"Host: parmar.example\r\n"
        b"Content-Type: application/json\r\n"
        b"Content-Length: 2\r\n\r\n{}"
    )
    request = read_bounded_http_request(BytesIO(raw))
    assert request.method == "POST"
    assert request.path == "/mcp"
    assert request.query_string == "access_token=secret"
    assert request.headers["host"] == "parmar.example"
    assert request.body == b"{}"


@pytest.mark.parametrize("raw", [
    b"POST /mcp HTTP/1.1\r\nContent-Length: 1\r\ncontent-length: 1\r\n\r\nx",
    b"POST /mcp HTTP/1.1\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n",
    b"POST /mcp HTTP/1.1\r\nContent-Length: +1\r\n\r\nx",
    b"POST http://evil.example/mcp HTTP/1.1\r\nHost: evil.example\r\n\r\n",
    b"POST /mcp HTTP/1.1\r\n X-Folded: yes\r\n\r\n",
])
def test_rejects_ambiguous_http_framing_and_targets(raw):
    with pytest.raises(ConnectHostProtocolError):
        read_bounded_http_request(BytesIO(raw))


def test_rejects_oversized_body_before_reading_it():
    raw = (
        b"POST /mcp HTTP/1.1\r\nContent-Length: "
        + str(MAX_CONNECT_BODY_BYTES + 1).encode()
        + b"\r\n\r\n"
    )
    with pytest.raises(ConnectHostProtocolError, match="too large"):
        read_bounded_http_request(BytesIO(raw))


def test_rejects_incomplete_body():
    raw = b"POST /mcp HTTP/1.1\r\nContent-Length: 4\r\n\r\n{}"
    with pytest.raises(ConnectHostProtocolError, match="Incomplete"):
        read_bounded_http_request(BytesIO(raw))


def test_log_fields_never_include_query_or_authorization():
    request = BoundedHTTPRequest(
        method="GET", path="/oauth/authorize", query_string="code=secret",
        headers={"authorization": "Bearer secret"}, body=b"",
    )
    fields = safe_connect_log_fields(request, 302)
    assert fields == {
        "method": "GET", "route": "external-connect",
        "status": 302, "body_bytes": 0,
    }
    assert "secret" not in repr(fields)


def test_plain_socket_is_not_accepted_as_external_tls_connection():
    left, right = socket.socketpair()
    try:
        with pytest.raises(PermissionError, match="TLS socket"):
            require_tls_connection(left)
    finally:
        left.close()
        right.close()


def test_oversized_body_error_carries_http_413_status():
    raw = (
        b"POST /mcp HTTP/1.1\r\nHost: parmar.example\r\nContent-Length: "
        + str(MAX_CONNECT_BODY_BYTES + 1).encode()
        + b"\r\n\r\n"
    )
    with pytest.raises(ConnectHostProtocolError) as caught:
        read_bounded_http_request(BytesIO(raw))
    assert caught.value.status_code == 413


@pytest.mark.parametrize(
    "target",
    [
        b"/mcp\x00admin",
        b"/mcp\x09admin",
        b"/mcp\x7fadmin",
    ],
)
def test_rejects_raw_control_characters_in_request_target(target):
    raw = b"GET " + target + b" HTTP/1.1\r\nHost: parmar.example\r\n\r\n"
    with pytest.raises(ConnectHostProtocolError, match="Control characters"):
        read_bounded_http_request(BytesIO(raw))


@pytest.mark.parametrize(
    "value",
    [
        b"parmar\x00.example",
        b"parmar\x01.example",
        b"parmar\x7f.example",
    ],
)
def test_rejects_control_characters_in_http_header_values(value):
    raw = b"GET / HTTP/1.1\r\nHost: " + value + b"\r\n\r\n"
    with pytest.raises(ConnectHostProtocolError, match="Control characters"):
        read_bounded_http_request(BytesIO(raw))


def test_allows_horizontal_tab_in_optional_header_value():
    raw = (
        b"GET / HTTP/1.1\r\nHost: parmar.example\r\n"
        b"X-Optional: left\tright\r\n\r\n"
    )
    request = read_bounded_http_request(BytesIO(raw))
    assert request.headers["x-optional"] == "left\tright"

@pytest.mark.parametrize(
    "host",
    [
        "parmar.example",
        "localhost",
        "parmar.example:443",
        "127.0.0.1:8443",
        "[2001:db8::1]:443",
    ],
)
def test_accepts_valid_http_host_authorities(host):
    raw = f"GET / HTTP/1.1\r\nHost: {host}\r\n\r\n".encode("ascii")
    request = read_bounded_http_request(BytesIO(raw))
    assert request.headers["host"] == host


@pytest.mark.parametrize(
    "host",
    [
        "",
        "parmar.example:",
        "parmar.example:0",
        "parmar.example:65536",
        "parmar.example:abc",
        "parmar.example/path",
        "user@parmar.example",
        "parmar..example",
        "-bad.example",
        "bad-.example",
        "2001:db8::1",
        "[not-ipv6]",
        "[2001:db8::1",
        "[2001:db8::1]extra",
        "parmar.example,evil.example",
    ],
)
def test_rejects_malformed_http_host_authorities(host):
    raw = f"GET / HTTP/1.1\r\nHost: {host}\r\n\r\n".encode("ascii")
    with pytest.raises(ConnectHostProtocolError, match="Host authority"):
        read_bounded_http_request(BytesIO(raw))


def test_parser_consumes_only_one_request_and_leaves_pipeline_unparsed():
    second_request = b"GET /oauth/authorize?code=must-not-dispatch HTTP/1.1\r\nHost: parmar.example\r\n\r\n"
    raw = (
        b"POST /mcp HTTP/1.1\r\n"
        b"Host: parmar.example\r\n"
        b"Content-Length: 2\r\n\r\n"
        b"{}" + second_request
    )
    stream = BytesIO(raw)
    request = read_bounded_http_request(stream)
    assert request.method == "POST"
    assert request.path == "/mcp"
    assert request.body == b"{}"
    # The host closes this socket after dispatch; a pipelined second request
    # remains unread and can never be dispatched on the same connection.
    assert stream.read() == second_request


def test_rejects_transfer_encoding_even_when_content_length_is_also_present():
    raw = (
        b"POST /mcp HTTP/1.1\r\n"
        b"Host: parmar.example\r\n"
        b"Transfer-Encoding: chunked\r\n"
        b"Content-Length: 2\r\n\r\n{}"
    )
    with pytest.raises(ConnectHostProtocolError, match="Transfer-Encoding"):
        read_bounded_http_request(BytesIO(raw))


@pytest.mark.parametrize("request_line", [
    b"GET  / HTTP/1.1",
    b"GET /  HTTP/1.1",
    b"GET / HTTP/2.0",
    b"GET / HTTP/1.1 EXTRA",
    b"GET /bad\x00path HTTP/1.1",
    b"BAD\x01METHOD / HTTP/1.1",
])
def test_rejects_malformed_http_request_lines(request_line):
    raw = request_line + b"\r\nHost: parmar.example\r\n\r\n"
    with pytest.raises(ConnectHostProtocolError):
        read_bounded_http_request(BytesIO(raw))


def test_accepts_valid_extension_method_token_for_adapter_policy():
    raw = b"m-search /mcp HTTP/1.1\r\nHost: parmar.example\r\n\r\n"
    request = read_bounded_http_request(BytesIO(raw))
    assert request.method == "m-search"
    assert request.path == "/mcp"


@pytest.mark.parametrize("target", [
    b"/mcp%",
    b"/mcp%2",
    b"/mcp%GG",
    b"/mcp%2fadmin",
    b"/mcp%5Cadmin",
    b"/mcp%2e%2e/admin",
    b"/mcp/../admin",
    b"/mcp/./admin",
    b"/mcp//admin",
    b"/mcp\\\\admin",
    b"/mcp%00admin",
    b"/mcp%FF",
])
def test_rejects_malformed_or_ambiguous_encoded_paths(target):
    raw = b"GET " + target + b" HTTP/1.1\\r\\nHost: parmar.example\\r\\n\\r\\n"
    with pytest.raises(ConnectHostProtocolError):
        read_bounded_http_request(BytesIO(raw))


def test_preserves_valid_percent_encoded_path_without_route_rewriting():
    raw = b"GET /mcp/items%20one HTTP/1.1\\r\\nHost: parmar.example\\r\\n\\r\\n"
    request = read_bounded_http_request(BytesIO(raw))
    assert request.path == "/mcp/items%20one"
