# PARMAR CONNECT — Protocol, Invitation, Storage, and Share-Link Foundation

## Scope

This milestone provides a provider-independent JSON contract, read-only MCP
core, stateless Streamable HTTP adapter, invitation/consent state machine,
transactional SQLite persistence, safe invitation URL formatting, and a
fail-closed client redemption handler contract. It does not configure client
authentication/OAuth, activate a public client connection, or deliver push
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
send a notification, authenticate an AI client, or grant access. The host application now provides an authenticated owner invitation-creation
route and an owner inbox/decision/revocation API. The browser dashboard is
implemented in `PARMAR/interface/static/connect-dashboard.js` and
`connect-dashboard.css`. It obtains a CSRF token from the current server-side
session, sends same-origin requests, and renders request content through safe
DOM text nodes. The dashboard does not implement client redemption or push
notifications. Do not log full copied invitation URLs; redact fragments in
client-side telemetry and support diagnostics.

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

## Owner-facing HTTP integration

`PARMAR/interface/futuristic_app.py` mounts these owner-side routes behind the
existing server-resolved session, canonical trusted-account check, same-origin
POST validation, and session CSRF validation:

- `POST /api/connect/invitations` — create a one-time invitation.
- `GET /api/connect/requests` — list pending requests for the signed-in owner.
- `POST /api/connect/requests/{request_id}/decision` — accept a requested
  permission subset or reject.
- `POST /api/connect/invitations/{invitation_id}/revoke` — revoke an unused link.

Configure `PARMAR_CONNECT_PUBLIC_BASE_URL` to the exact HTTPS PARMAR origin
before creating share links. The server never derives it from the request Host
header. `PARMAR_CONNECT_DB_PATH` optionally selects the private SQLite file;
otherwise the local default is `~/.local/share/parmar/connect/invitations.sqlite3`.
The database directory must be mode 0700 and the file mode 0600; symlinks are
rejected. Only sessions with a current canonical PARMAR account identity can use
these routes. Local development-auth identities are not accepted.

## CONNECT dashboard and client-side boundary

The `POST /api/connect/redemptions` handler contract now accepts an invitation
identifier, one-time invitation secret, and requested scopes, plus a separate
Bearer client credential. It calls only an injected server-side
`client_identity_resolver`; client ID/name fields supplied in JSON are rejected.
The resolver must verify issuer/signature, audience, expiry, revocation, client
registration/binding, and authentication method before returning
`VerifiedClientIdentity`. The SQLite redemption operation binds the invitation
identifier to the token digest, consumes the invitation transactionally, and
creates a pending owner request. The response contains no bearer or invitation
secret.

The host does not yet dispatch this redemption path: its existing browser POST
pipeline requires a PARMAR owner session and CSRF token, which must not be
reused as external-client authentication. The standalone handler returns 503
when no trusted resolver is injected. No OAuth authorization server,
registered client credential issuance, or provider-specific client verifier
exists yet. There is no push notification delivery; the owner inbox refreshes through an
authenticated read endpoint. Owner approval remains a consent record, not an
active MCP credential/session. Do not log Authorization headers, redemption
bodies, or full invitation URLs/fragments.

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


## OAuth 2.1 authorization foundation (CONNECT-23)

`PARMAR/connect/oauth.py` now provides a fail-closed foundation for a later
OAuth 2.1 authorization server:

- Static, pre-registered public clients only; dynamic client registration is
  not exposed.
- Exact redirect URI matching. HTTPS is required except native-app loopback
  redirects; wildcard and user-info redirect forms are rejected.
- Authorization-code response only. Implicit and password-style grants are
  not accepted by the request validator.
- PKCE is mandatory and only the S256 challenge method is accepted.
- Client scopes are allowlisted and each authorization request must stay
  within that client's registered scope set.
- A bounded state value is required; clients must generate it with suitable
  randomness and verify it on callback.
- PKCE verifier comparison uses SHA-256 and constant-time comparison.

At CONNECT-23, this was validation/configuration groundwork only. CONNECT-24
adds a separate transactional authorization-code storage primitive, described
below. Neither stage issues access or refresh tokens; this foundation does not implement
OAuth endpoints, discovery metadata, JWKS, signing-key management, token
revocation, refresh rotation, or client authentication. It does not mount a
route in the host application or activate CONNECT. No token-signing algorithm
or custom JWT format has been introduced. The existing `PyJWT[crypto]`
dependency is not used to imply that a complete OAuth server exists.

Before token issuance, the next implementation must adopt and pin a maintained
OAuth authorization-server library, add transactional one-time authorization
code storage and refresh-token rotation/reuse detection, bind tokens to the
PARMAR issuer/resource/client/scopes, and provide revocation plus key lifecycle
controls. These pieces require dedicated security review before any live route
is enabled. Runtime NO-GO and human consent remain unchanged.


## OAuth authorization-code persistence (CONNECT-24)

The SQLite CONNECT registry now stores short-lived authorization-code records
in the same private database as invitation and owner-consent records:

- A code can be issued only for an existing request whose status is
  `approved`; the owner identity must match the approved request.
- Issuance revalidates the authorization request against the trusted static
  client registry, exact redirect URI, mandatory PKCE S256, and the approved
  scope subset.
- Codes are high-entropy, single-use, and expire after 30–300 seconds
  (120 seconds by default). Only a SHA-256 digest is stored.
- The code is bound to request, owner, client, exact redirect URI, PKCE
  challenge, and approved scopes.
- Redemption uses `BEGIN IMMEDIATE`, checks client/redirect/PKCE, and changes
  the code to consumed atomically. Concurrent replay cannot redeem twice.
- Expired codes are marked terminal. Invalid client, redirect, or PKCE attempts
  do not consume a valid code.

This is a storage and grant-validation primitive only. No authorization or
token HTTP endpoint is mounted; no access/refresh tokens are issued; no signing
keys, JWKS, discovery metadata, token revocation, or refresh-token rotation are
implemented. A successful code redemption returns grant context only and is
not an authenticated MCP session. The external-client route remains disabled,
and Runtime NO-GO plus human approval boundaries remain unchanged.
