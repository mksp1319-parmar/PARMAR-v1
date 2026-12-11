# PARMAR CONNECT — Protocol Foundation

## Scope

This milestone adds a provider-independent, versioned JSON message contract for
PARMAR CONNECT requests and responses. It is a data-validation foundation only.

It does **not** implement:
- an MCP server or client;
- HTTP endpoints, streaming transport, or webhooks;
- OAuth, account linking, authentication, or authorization;
- provider adapters, provider calls, or subscription access;
- memory access, tool execution, task orchestration, or autonomous actions.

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

- Do not use these validators as an authorization decision.
- Do not add a provider call or external network request to this package.
- Do not expose credentials or private memory in message payloads.
- Keep provider pricing and authorization decisions separate.
- Preserve the existing Gemini-only Chats policy and ₹0/no-paid-fallback rule.
- Preserve the existing Runtime NO-GO gate and human approval boundaries.
- Treat current in-process plugin adapters as trusted code; this package does
  not sandbox them.
- No production activation is implied by adding this contract.
