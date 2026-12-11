# PARMAR CONNECT — Protocol and Invitation Foundation

## Scope

This milestone adds a provider-independent, versioned JSON message contract,
a read-only MCP JSON-RPC core, a stateless Streamable HTTP transport adapter,
and a process-local invitation/consent domain state machine. It does not mount
a public endpoint, start a listener, provide an OAuth authorization server,
or deliver push notifications.

## Invitation and consent lifecycle

\`PARMAR/connect/invitations.py\` implements the domain lifecycle:

1. An authenticated PARMAR user creates an invitation with an explicit scope
   allowlist and a short expiry (30–1,800 seconds; default 600 seconds).
2. A high-entropy, one-time token is returned once. Only its SHA-256 digest is
   retained by the registry.
3. A compatible, independently verified client redeems the token and submits
   a connection request. The requested scopes must be a subset of the
   invitation's scopes. Redemption consumes the invitation.
4. The request appears in the owner's pending-request inbox query.
5. The owner explicitly accepts a subset of the requested scopes or rejects
   the request. Decisions are final in this state machine.

The owner and client identities passed to this domain service must come from
trusted server-side authentication middleware. Never accept either identity
from an invitation URL, browser form, or unverified AI client payload.
The initial scope catalogue intentionally contains only
\`connect.tools.read\`; no memory, write, provider-inference, or consequential
action scopes are exposed.

**Important limitations:** \`InvitationRegistry\` is an in-memory reference
implementation for domain tests and integration work. It is not durable,
multi-process safe, or production storage. It does not itself send a mobile
notification, create a hosted URL, authenticate an AI client, issue OAuth
tokens, or establish an active MCP connection. Production requires a
transactional persistent repository, authenticated user/client routes,
notification delivery, OAuth authorization-code flow with PKCE where
applicable, and server-side token/grant validation. A user sharing a link
with ChatGPT/Claude/Gemini does not make that platform connect automatically:
the specific AI client must support an integration or tool flow that can
redeem the invitation and complete authorization.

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
