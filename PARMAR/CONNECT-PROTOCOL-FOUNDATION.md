# PARMAR CONNECT — Protocol, Invitation, and Storage Foundation

## Scope

This milestone provides a provider-independent JSON contract, read-only MCP
core, stateless Streamable HTTP adapter, invitation/consent domain state
machine, and transactional SQLite persistence adapter. It does not mount a
public endpoint, start a listener, provide OAuth, or deliver push notifications.

## Invitation lifecycle

\`PARMAR/connect/invitations.py\` defines the domain state machine:

1. An authenticated PARMAR user creates an invitation with explicit scopes
   and a short expiry (30–1,800 seconds; default 600 seconds).
2. A high-entropy one-time token is returned once; only its SHA-256 digest is
   stored.
3. An independently authenticated compatible client redeems the invitation
   and submits a connection request. Requested scopes cannot exceed invitation
   scopes. Redemption is single-use.
4. The owner can list pending requests and explicitly accept a subset of
   requested scopes or reject. Decisions are final.

Only \`connect.tools.read\` is currently available. No memory, write,
provider-inference, or consequential-action scope is exposed.

## SQLite persistence adapter

\`PARMAR/connect/sqlite_invitations.py\` provides a file-backed SQLite
implementation. It persists invitation and request records, stores only
invitation token digests, enables foreign-key enforcement, uses a busy timeout
and WAL journaling, and redeems invitations under \`BEGIN IMMEDIATE\` so
concurrent attempts cannot both consume the same invitation. Approval/rejection
is also transactionally final and owner-scoped.

The database path must be selected by the host application and placed in a
private application data directory with restrictive filesystem permissions
and appropriate backup/retention controls. This adapter is not automatically
wired to PARMAR's user database, does not create authenticated routes, and
does not itself send notifications. Production deployment still requires
host-level identity verification, transactional migration/backup policy,
rate limiting, monitoring, and security review.

## Critical integration boundary

The owner and client identities passed to these services must originate from
trusted server-side authentication middleware. Never accept identities from
an invitation URL, browser form, or unverified AI-client payload. Sharing an
invitation link with ChatGPT/Claude/Gemini does not make that platform connect
automatically: the particular client must support an integration or tool flow
that can redeem the invitation and complete authorization.

The in-memory \`InvitationRegistry\` remains available for isolated domain
tests. Use \`SQLiteInvitationRegistry\` for durable local integration tests
and host integration; do not treat this alone as production authorization.

## MCP and HTTP foundations

\`PARMAR/connect/mcp.py\` implements initialize, ping, tool discovery, and
read-only calls to \`parmar.get_capabilities\` and \`parmar.get_status\`.
Tool calls require a server-verified \`AuthorizationContext\` with
\`connect.tools.read\`.

\`PARMAR/connect/http.py\` provides a stateless JSON-only POST adapter:
65,536-byte cap, content negotiation, protocol-version checks, Origin
allowlisting, and a server-owned bearer resolver. With no resolver configured,
tool calls return 401. GET/SSE and stateful sessions are disabled. The adapter
is not mounted in \`PARMARRequestHandler\`; no public route is created.

## Governance

- Preserve Gemini-only Chats and the ₹0/no-paid-fallback policy.
- No provider API calls, credential reuse, or subscription circumvention.
- Preserve Runtime NO-GO and human approval boundaries.
- No production activation is implied by these foundations.
