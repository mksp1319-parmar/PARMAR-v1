# CONNECT HTTPS host lifecycle (CONNECT-68)

Status: opt-in host class implemented; not started or mounted by PARMAR.

## What is implemented

`ConnectHTTPSHost` accepts one already-accepted TCP socket at a time and:

- Performs a server-side TLS handshake using an explicitly supplied server `SSLContext`.
- Applies a bounded socket timeout before handshake and during request/response I/O.
- Enforces a bounded concurrent-connection semaphore (configured maximum 1–128).
- Provides an idempotent graceful `shutdown(wait=True, timeout=None)` lifecycle: stops new accepted sockets, optionally waits for in-flight requests to drain, and returns `False` when a bounded wait expires without cancelling active requests. Shutdown timeouts must be finite, non-negative numbers (or `None` for an unbounded wait). The embedding process remains responsible for closing its listener.
- Parses exactly one HTTP/1.x origin-form request using the CONNECT-46 parser; transfer-encoding is rejected even if Content-Length is also present, and any pipelined bytes remain unparsed because the host closes the connection after this single dispatch. The parser validates percent-encoding, UTF-8 path bytes, and rejects encoded separators, backslashes, dot-segments, duplicate slashes, and malformed escapes before routing. Valid percent-encoded path text is preserved without rewriting. It also validates HTTP method tokens and exact request-line structure, accepts only HTTP/1.0 or HTTP/1.1, and rejects malformed spacing, unsupported versions, and control characters. It rejects raw control characters in request targets and header values (while permitting horizontal tab where HTTP field values allow it), validates Host authorities as DNS/IPv4 or bracketed IPv6 with an optional numeric port in range, and rejects malformed authority syntax before adapter dispatch.
- Resolves owner-session context only for the configured OAuth authorization path, using an injected host-owned resolver. The request headers and forwarded identity are not passed to that resolver.
- Dispatches through `ConnectExternalHTTPAdapter`, writes a `Connection: close` response, and closes the socket.
- Emits only a fixed route label in logs; raw request paths, query strings, authorization headers, and bodies are excluded. Logger failures do not change request authorization.
- Rejects already TLS-wrapped input sockets to prevent accidental double wrapping.
- OAuth redirect registrations require exact allowlisted URI matches; ambiguous syntax such as userinfo, backslashes, whitespace/control characters, fragments, empty ports, invalid ports, and wildcard hosts is rejected before authorization-code issuance.
- Authorization redirects parse the pre-registered redirect query strictly as UTF-8 form-style query data; malformed percent escapes, invalid UTF-8, duplicate parameter names, and decoded OAuth response-parameter collisions (`code`, `state`, `error`, `error_description`, including percent-encoded names) are rejected before issuing a code. Safe unique pre-existing query parameters are preserved when `code` and `state` are appended.
- Validates outbound response header names and values, drops duplicate/reserved/invalid headers, and owns framing headers (`Content-Length`, `Connection`, and `Transfer-Encoding`). Invalid response status codes or non-bytes bodies are replaced with a generic 500 response and the adapter-supplied headers are discarded, preventing malformed responses from retaining redirect metadata.
- Includes OpenSSL-backed TLS integration tests for certificate-verified discovery dispatch, server-owned authorization context resolution, request timeout responses, connection-capacity rejection, client disconnects during TLS handshake / before request / during a partial body, and post-failure connection-slot reuse, resolver-exception sanitization with connection-slot reuse, graceful shutdown/drain behavior, concurrent connection and shutdown-race draining across the configured capacity, full semaphore-slot recovery assertions, three repeated resolver-exception cycles with active-count checks, three repeated full-capacity saturation/release cycles with excess-socket rejection and full slot restoration, logger-exception isolation, real-TLS malformed duplicate-header / oversized-header / oversized-body rejection with bounded 400/431/413 responses and post-rejection slot reuse, finite timeout validation, repeated non-blocking shutdown idempotence before and after drain, closed accepted-socket cleanup with active-count/semaphore recovery, simulated TLS response-write disconnect with cleanup/log-status checks and successful follow-up request, and response-header and log-redaction tests, raw control-character rejection for request targets and header values, and permitted horizontal-tab handling. Unexpected resolver failures return a generic 500 response; exception details and authorization query values are not returned.

Parser failures map to bounded HTTP statuses (400, 408, 413, 431). TLS/transport errors fail closed. No exception details, query strings, authorization headers, request bodies, invitation secrets, or OAuth codes are logged.

## Embedding contract

The host application must create and bind a dedicated listener separately from the browser UI server, configure its certificate and TLS policy, accept sockets, and call `handle_connection`. It must supply a resolver that revalidates a current authenticated PARMAR owner session and returns only server-owned authorization context. It must not use this host's MCP bearer authentication as a browser login or use browser cookies to authenticate MCP calls.

## Not enabled

No listener is created here. The existing startup NO-GO for external listener and production mode remains intact. The class is not wired into `futuristic_app.py`; there is no public endpoint, deployment, or claim of ChatGPT/Claude/Gemini interoperability from this commit. Before any activation, the embedding host still needs certificate lifecycle, network policy, rate limiting, operational monitoring, a real owner-session resolver, complete authorization review, and independent governance approval.
