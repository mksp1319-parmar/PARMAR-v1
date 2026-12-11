# PARMAR CONNECT — Protocol, Invitation, Storage, and Share-Link Foundation

## Scope

This milestone provides a provider-independent JSON contract, read-only MCP
core, stateless Streamable HTTP adapter, invitation/consent state machine,
transactional SQLite persistence, and safe invitation URL formatter. It does
not mount a public endpoint, start a listener, provide OAuth, or deliver
notifications.

## Invitation lifecycle

An authenticated PARMAR user creates a short-lived invitation with explicit
scopes (30–1,800 seconds; default 600 seconds). A high-entropy one-time token
is returned once; only its SHA-256 digest is stored. An independently
authenticated compatible client redeems the invitation and submits a request.
Requested scopes cannot exceed invitation scopes. The owner explicitly accepts
a subset or rejects; decisions are final. Only \`connect.tools.read\` is
currently available.

## Safe share links

\`PARMAR/connect/invitation_links.py\` builds HTTPS invitation URLs using a
configured PARMAR base URL. The invitation identifier is in the path, while
the one-time bearer secret is carried in the URL fragment, never in the path
or query. Browsers do not send fragments in HTTP requests or Referer headers.
The helper rejects non-HTTPS bases, credentials, pre-existing query/fragments,
malformed invitation IDs, and malformed tokens.

The fragment parser is intended for a compatible AI client/connector that
explicitly receives the copied link and redeems the invitation through its
supported integration. Merely opening the link does not create a connection,
send a notification, authenticate an AI client, or grant access. The host
application must still implement an authenticated invitation-creation route,
a landing/hand-off experience, client verification, and a request-redemption
route. Do not log full copied invitation URLs; redact fragments in client-side
telemetry and support diagnostics.

## SQLite persistence adapter

\`PARMAR/connect/sqlite_invitations.py\` persists invitation and request
records in a file-backed SQLite database, stores only token digests, enables
foreign-key enforcement, uses a busy timeout and WAL, and redeems invitations
under \`BEGIN IMMEDIATE\` so concurrent attempts cannot both consume one link.
Approval/rejection is transactionally final and owner-scoped.

The database path must be selected by the host application in a private
application data directory with restrictive filesystem permissions and
appropriate backup/retention controls. It is not wired to PARMAR's user
database, does not create authenticated routes, and does not send notifications.

## Critical trust boundary

Owner and client identities must come from trusted server-side authentication
middleware. Never accept identities from the invitation URL, browser form, or
unverified AI-client payload. Sharing a link with ChatGPT/Claude/Gemini does
not make that platform connect automatically: the specific client must support
a connector/tool flow that can read the invitation and complete authorization.

## MCP and HTTP foundations

\`PARMAR/connect/mcp.py\` implements initialize, ping, tool discovery, and
read-only calls to \`parmar.get_capabilities\` and \`parmar.get_status\`.
Tool calls require a server-verified \`AuthorizationContext\` with
\`connect.tools.read\`.

\`PARMAR/connect/http.py\` provides a stateless JSON-only POST adapter with
request-size/content negotiation/protocol checks, Origin allowlisting, and a
server-owned bearer resolver. Without a resolver, tool calls return 401.
GET/SSE and stateful sessions are disabled. The adapter is not mounted in
\`PARMARRequestHandler\`; no public route is created.

## Governance

- Preserve Gemini-only Chats and the ₹0/no-paid-fallback policy.
- No provider API calls, credential reuse, or subscription circumvention.
- Preserve Runtime NO-GO and human approval boundaries.
- No production activation is implied by these foundations.
