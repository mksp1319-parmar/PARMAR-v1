# PARMAR CONNECT — Protocol Foundation

## Scope

This milestone adds a provider-independent, versioned JSON message contract,
a read-only MCP JSON-RPC core, and a stateless Streamable HTTP transport
adapter. It does not mount a public endpoint, start a listener, or provide a
production authorization server.

It does **not** implement:
- a mounted or externally reachable MCP endpoint;
- OAuth authorization-server endpoints, account linking, or token issuance;
- provider adapters, provider calls, or subscription access;
- memory access, consequential tool execution, task orchestration, or autonomous actions;
- server-initiated SSE streams or stateful MCP sessions.

## MCP core

\`PARMAR/connect/mcp.py\` handles the MCP initialize handshake, ping, tool
discovery, and read-only tool calls. It exposes only
\`parmar.get_capabilities\` and \`parmar.get_status\`. Tool calls require an
\`AuthorizationContext\` carrying the \`connect.tools.read\` scope. That context
must be constructed exclusively by trusted server-side authentication
middleware from verified credentials; never from request JSON or a browser
supplied identity.

## Streamable HTTP adapter

\`PARMAR/connect/http.py\` implements a stateless JSON-only HTTP adapter:

- POST requests require \`application/json\` and an Accept header allowing both
  \`application/json\` and \`text/event-stream\`.
- Requests are capped at 65,536 bytes, reject transfer-encoding, validate
  content length, reject malformed JSON/JSON-RPC envelopes, and reject
  non-finite JSON constants.
- The supported MCP protocol version is required on requests after initialize
  and echoed on corresponding responses.
- Browser Origin headers are denied unless an exact HTTP(S) origin is explicitly
  allowlisted at construction time; the default allowlist is empty.
- Tool calls require a Bearer credential resolved by a server-owned callback.
  No callback is configured by default, so tool calls return 401. Resolver
  failures return 503 and never grant access.
- Notifications return 202 with an empty body.
- GET and DELETE return 405: server-initiated SSE and stateful sessions are
  intentionally not implemented.

The adapter does not validate tokens itself. Its resolver must validate
credentials against server-owned authorization state and return an
\`AuthorizationContext\` only after identity, expiry, revocation, audience,
client binding, and granted scopes have been verified. Never construct that
context from request fields. The adapter is not yet mounted in
\`PARMARRequestHandler\`; no externally reachable CONNECT route is created by
this milestone.

## Request contract

A request carries a protocol version, request and client identifiers, a stable
task type, JSON-object payload, separately declared context and permission
scopes, an ISO-8601 deadline with timezone, and optional correlation and
idempotency identifiers.

The validator checks syntax and shape. It does not establish that the client
identifier is authentic or that any declared scope was granted. A future
gateway must derive the authenticated principal from server-side credentials
and compare requested scopes against server-owned grants.

## Response contract

A response carries a matching request identifier and protocol version, a
constrained lifecycle status, JSON-object result, provenance and usage, an
explicit human-approval indicator, and a structured error for failed responses.

External responses remain untrusted data. The response contract is not evidence
that a result is true, safe, authorized, or eligible for execution.

## Defensive validation

The implementation rejects unknown envelope fields, malformed identifiers,
duplicate scopes, unsupported protocol versions, naive timestamps, credential-
named payload fields, non-JSON values, non-finite numbers, excessive nesting,
oversized strings, excessive node counts, and oversized envelopes.

Canonical JSON serialization sorts object keys and uses compact separators.
This is deterministic serialization, not a cryptographic signature.

## Governance constraints

- Do not use protocol validators as an authorization decision.
- Do not add a provider call or external network request to this package.
- Do not expose credentials or private memory in message payloads.
- Keep provider pricing and authorization decisions separate.
- Preserve the existing Gemini-only Chats policy and ₹0/no-paid-fallback rule.
- Preserve the existing Runtime NO-GO gate and human approval boundaries.
- Treat current in-process plugin adapters as trusted code; this package does
  not sandbox them.
- No production activation is implied by adding this contract.
