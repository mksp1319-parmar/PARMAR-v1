# CONNECT dedicated HTTPS host boundary

Status: host primitives only; no listener is mounted or enabled.

## Required embedding sequence

1. Bind a dedicated external CONNECT listener separately from the browser UI server.
2. Configure a server-owned `ssl.SSLContext` and complete the TLS handshake before parsing HTTP.
3. Pass the accepted connection through `require_tls_connection`; plaintext sockets are rejected.
4. Set bounded socket read timeouts at the host layer, then call `read_bounded_http_request` on the TLS stream.
5. Pass the resulting method, path, query string, headers, and body to `ConnectExternalHTTPAdapter`.
6. Resolve owner authorization context only from the existing server-side authenticated owner session and the server-side approved consent request. Never derive either value from query parameters, request bodies, cookies presented to MCP, or forwarded headers.
7. Emit only `safe_connect_log_fields`; do not log query strings, authorization headers, invitation tokens, OAuth codes, or request bodies.

## Enforced by these primitives

- Real stdlib `ssl.SSLSocket` required; plaintext sockets fail closed.
- HTTP request line limited to 8 KiB; aggregate headers limited to 16 KiB.
- Request body limited to 65,536 bytes and read only after validated Content-Length.
- HTTP/1.1 requires Host.
- Duplicate headers, folded headers, Transfer-Encoding, malformed Content-Length, absolute-form targets, and incomplete bodies are rejected.
- Log projection omits query strings and all headers.

## Explicit non-goals and deployment gate

This is not a complete production HTTP server. The embedding host still owns certificate/key provisioning, TLS protocol/cipher policy, socket timeouts, connection concurrency limits, network exposure policy, response writing, request-smuggling regression testing, and operational monitoring. The parser intentionally does not support chunked transfer encoding, keep-alive pipelining, multipart bodies, or SSE.

The existing PARMAR startup NO-GO for `external_listener` and production mode remains unchanged. Do not mount or enable this adapter until external authentication, trusted PARMAR Account ID resolution, full route authorization, and governance approvals are independently verified. This commit does not activate runtime or create vendor compatibility.
