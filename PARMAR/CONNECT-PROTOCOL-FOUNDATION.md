# PARMAR CONNECT — Protocol, Invitation, Storage, and Share-Link Foundation

## Scope

This document tracks the provider-independent JSON contract, read-only MCP
core, stateless Streamable HTTP adapter, invitation/consent state machine,
transactional SQLite persistence, safe invitation URL formatting, and
incremental OAuth service foundations. No public client connection or push
notification delivery is activated.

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
when no trusted resolver is injected. CONNECT OAuth validation, code storage,
and an isolated opaque-token service exist, but there is no mounted OAuth
endpoint, external client verifier, or live client credential issuance route.
There is no push notification delivery; the owner inbox refreshes through an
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
below. CONNECT-25 adds an isolated opaque-token service described below. This foundation does not mount
OAuth endpoints, discovery metadata, JWKS, or external client authentication. It does not mount a
route in the host application or activate CONNECT. No token-signing algorithm
or custom JWT format has been introduced. The existing `PyJWT[crypto]`
dependency is not used; this stage deliberately avoids a custom JWT format.

Before live token endpoint activation, the implementation must complete protocol conformance review, add external-client authentication, and undergo independent security testing. The isolated service requires protocol conformance review, external-client
authentication, and independent security testing before any live route is
enabled. Runtime NO-GO and human consent remain unchanged.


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

CONNECT-24 added the code storage primitive only. CONNECT-25 now exchanges codes through an isolated opaque-token service, but no HTTP endpoint is mounted and no external-client route is enabled. Token issuance does not itself create an authenticated MCP session. Runtime NO-GO and human approval boundaries remain unchanged.


## OAuth opaque token lifecycle (CONNECT-25)

The token endpoint service in `PARMAR/connect/tokens.py` is a protocol
service, not a mounted HTTP route. It accepts a decoded form mapping and
supports only authorization-code exchange and refresh-token rotation for
pre-registered public clients.

- Access tokens and refresh tokens are high-entropy opaque bearer secrets;
  only SHA-256 digests are persisted. No JWT format or custom signing is used.
- Token families are bound to the configured canonical HTTPS issuer, exact
  resource identifier, client ID, owner consent, and approved scopes.
- Access tokens default to 15 minutes. Refresh tokens default to 30 days and
  are capped at 30 days. Lifetimes are configurable only within enforced bounds.
- Refresh tokens rotate on every successful refresh. Reuse of an already-used
  refresh token revokes the complete token family, including all descendant
  access and refresh tokens.
- Access-token resolution checks digest, active token/family status, expiry,
  issuer, and resource before returning the owner/client/scope grant context.
- Explicit owner-scoped family revocation invalidates every access and refresh token in it.
- Token responses set `Cache-Control: no-store` and `Pragma: no-cache`.

This remains an isolated service layer: no token HTTP route, OAuth discovery
metadata, JWKS, external client verifier, or MCP bearer-resolver wiring is
activated. The configured issuer/resource must be fixed by trusted host
configuration, never copied from an untrusted request Host header. The service
does not claim RFC 9207 issuer identification response support or complete
OAuth/OIDC conformance. Independent security review is required before routing
real client traffic. Runtime NO-GO and human approval boundaries remain intact.


## OAuth discovery metadata (CONNECT-26)

`PARMAR/connect/discovery.py` provides static, immutable discovery document
builders aligned with OAuth Authorization Server Metadata (RFC 8414) and
OAuth 2.0 Protected Resource Metadata (RFC 9728).

- Authorization-server metadata declares the configured issuer, fixed
  authorization/token endpoint URLs, authorization-code response type,
  authorization-code and refresh-token grants, public-client token endpoint
  authentication (`none`), PKCE S256, and the scopes actually allowlisted
  across statically registered clients.
- Protected-resource metadata declares the exact resource identifier, trusted
  authorization-server issuer, HTTP Authorization-header bearer transport,
  and supported scopes.
- Well-known metadata route paths are calculated using the issuer/resource
  path components required by the respective metadata specifications.
- Metadata objects and their array values are immutable. Endpoint paths are
  fixed local absolute paths; request Host headers and client-supplied endpoint
  values are never consulted.
- Unsupported or unimplemented features are not advertised: no dynamic client
  registration, implicit/password grant, JWKS, or revocation endpoint appears.

These are document builders only. No `/.well-known/*` HTTP route, OAuth
authorization page, token route, or resource-server bearer authentication is
mounted. The endpoint URLs are planned protocol identifiers, not proof that
the endpoints are reachable. The deployment owner must configure a stable
HTTPS issuer/resource before a compatible client can use discovery. Runtime
NO-GO, explicit owner consent, and no-paid-fallback rules remain unchanged.


## Resource-server authorization (CONNECT-27)

`PARMAR/connect/tokens.py` now provides `SQLiteAccessTokenResolver`, a server-side bridge from an opaque OAuth Bearer token to the MCP authorization context. It uses only the configured canonical HTTPS issuer/resource and the persisted token-family record:

- The access-token digest must resolve to an active token in an active family. Token and family expiry, issuer, resource, explicit revocation, and refresh reuse revocation are enforced by the SQLite registry on each request.
- The persisted client must still exist in the immutable static client registry, and every granted scope must remain within that client's current allowlist. Unknown clients, altered/invalid scope records, and malformed grant records fail closed.
- The resulting immutable MCP authorization context carries the verified owner ID, client ID, issuer, resource, scopes, and access-token expiry. Its subject must equal the registered client ID. No identity is accepted from JSON-RPC parameters, HTTP body fields, invitation URL, or browser input.
- The Streamable HTTP adapter can receive this resolver as its injected `authorization_resolver`. Missing/invalid Bearer credentials return 401; authorization infrastructure/storage failures return 503, never access.
- The resolver does not create an HTTP listener or mount the adapter. It does not expose additional tools, memory, provider execution, or consequential actions. The MCP tool surface remains read-only and scope-gated.

The new `PARMAR/tests/test_connect_resource_server.py` covers valid owner/client binding, wrong issuer/resource, token expiry, family revocation, refresh-token reuse, unregistered clients, altered scope grants, request identity spoofing, unsafe deployment configuration, and storage failure. This is a resource-server authorization foundation only; OAuth endpoint routing, public client authentication, production activation, and independent security review remain outstanding. Runtime NO-GO, human approval, and the ₹0/no-paid-fallback policy remain unchanged.


## OAuth HTTP endpoint contracts (CONNECT-28)

`PARMAR/connect/oauth_http.py` adds two strict embedding adapters:

- `OAuthAuthorizationHTTPHandler` validates the complete authorization-code request against the immutable static client registry, exact redirect URI, allowed scopes, state, and mandatory PKCE S256. It issues a short-lived, one-time authorization code only against an approved request selected by the authenticated host session, then redirects to the registered redirect URI with code and state. Existing redirect query values are preserved, but pre-existing OAuth response parameter names are rejected.
- `OAuthTokenHTTPHandler` accepts only bounded `application/x-www-form-urlencoded` POST bodies. It rejects duplicate headers/parameters, malformed percent encoding, invalid UTF-8, transfer encoding, content-length mismatches, oversized bodies, and Authorization headers. Public clients use the statically registered `none` token-endpoint authentication method and must prove possession through PKCE.
- Token responses remain `no-store`; errors do not expose codes, tokens, database paths, or internal exception details. The adapter delegates grant validation, single-use code consumption, token rotation, and family revocation to the existing token service and SQLite registry.

The authorization handler requires `owner_id` and `approved_request_id` supplied by trusted host-side session/consent state. Neither value is accepted from OAuth query parameters or client JSON. It is not a complete owner consent UI. Both handlers are unmounted contracts: no listener, authorization page, token route, discovery route, or production dispatch is enabled. The host must still implement a secure login/consent interaction, CSRF protection for browser authorization, endpoint rate limiting, and provider/client compatibility review before any route is mounted.

Tests: `PARMAR/tests/test_connect_oauth_http.py` exercises trusted owner/approval binding, exact redirect handling, safe query preservation, strict token form parsing, duplicate rejection, content limits, public-client authentication policy, code exchange, and safe error responses. Runtime NO-GO, explicit owner approval, read-only MCP scope, and ₹0/no-paid-fallback policy remain unchanged.


## Mutual-TLS external client identity (CONNECT-29)

`PARMAR/connect/client_auth.py` now provides `MTLSClientRegistry` and `MutualTLSClientIdentityResolver` for certificate-pinned client identity:

- A static registry maps SHA-256 fingerprints of client-certificate DER bytes to a validated `VerifiedClientIdentity`. Fingerprints are normalized and duplicate registrations rejected.
- The resolver accepts only a direct Python `ssl.SSLSocket`, requires the TLS context to use `CERT_REQUIRED`, requires a peer certificate returned by the TLS stack, hashes the DER certificate, and looks up the exact registered fingerprint.
- The redemption handler now passes only the direct server-side TLS connection object to the injected resolver. It no longer treats an arbitrary Bearer string as proof of external client identity. Identity fields in JSON remain rejected.
- Forwarded certificate headers, request payloads, bearer claims, and client-supplied IDs are not consulted. TLS must terminate directly in the trusted PARMAR server; a reverse proxy must not be trusted unless a separate authenticated proxy-to-app identity channel is designed and reviewed.
- Certificate-chain trust, certificate validity, client CA configuration, private-key custody, rotation/revocation operations, rate limiting, and handshake interoperability remain deployment responsibilities and require independent review.

This is a compatibility-gated mTLS option, not universal AI-client linking. A client that cannot present a registered client certificate cannot use this redemption path; do not silently fall back to unauthenticated identity, browser cookies, or an unverified Bearer token. The external redemption route remains unmounted. Tests in `PARMAR/tests/test_connect_mtls_client_auth.py` cover fingerprint binding and fail-closed non-TLS inputs; deployment handshake/CA conformance is still required. Runtime NO-GO, owner consent, and ₹0/no-paid-fallback policy remain unchanged.


## mTLS certificate lifecycle (CONNECT-30)

`PARMAR/connect/mtls_registry.py` adds `SQLiteMTLSClientRegistry`, a private file-backed lifecycle registry that can be injected into `MutualTLSClientIdentityResolver`:

- Registration stores a SHA-256 fingerprint of bounded DER certificate bytes, client identity, creation time, expiry, status, and rotation lineage. Raw certificate bytes and private keys are never stored.
- Registrations have an enforced 1–397 day lifetime (90 days by default). Resolution checks expiry on every lookup and persists the terminal `expired` state.
- Revocation is immediate and idempotent. A revoked certificate no longer resolves to a client identity.
- Rotation is transactional: it requires an active, unexpired source certificate and the same client ID, inserts the replacement, and revokes the old fingerprint in one SQLite transaction. Reuse of the same certificate or identity substitution is rejected.
- The registry database requires a private directory (mode 0700) and database file (mode 0600), rejects symlinks, uses SQLite transactions and a busy timeout, and preserves certificate history for audit review.
- `list_for_client` exposes registration metadata for a trusted owner/admin surface; no public management HTTP endpoints have been added.

The registry accepts DER bytes only from a trusted provisioning process. It does not validate certificate chains, issue certificates, hold private keys, configure a CA, or implement a client self-service enrolment protocol. The TLS server must independently require client certificates, validate them against the configured CA, enforce certificate validity, and terminate TLS directly at the trusted PARMAR process. Proxy headers remain untrusted. Production CA provisioning, revocation distribution/CRL or OCSP strategy, key custody, audit retention, and real handshake interoperability still require deployment design and independent security review.

Tests in `PARMAR/tests/test_connect_mtls_registry.py` cover persistence, permissions, expiry, revocation, rotation atomicity, identity binding, malformed inputs, and unsafe storage paths. The mTLS resolver now accepts the persistent registry and rejects TLS versions below 1.2. This does not activate external redemption, mount OAuth/MCP routes, or change Runtime NO-GO, human consent, or the ₹0/no-paid-fallback policy.


## Real TLS handshake conformance (CONNECT-31)

`PARMAR/tests/test_connect_mtls_handshake.py` now creates ephemeral test-only CA, server, and client certificates with the OpenSSL CLI, starts a loopback TLS server that requires client certificates, and performs actual TLS handshakes using Python's `ssl` stack.

- A trusted client certificate signed by the configured test CA completes a TLS 1.2+ handshake and resolves only when its exact DER fingerprint is registered.
- A CA-valid but unregistered client certificate completes TLS authentication but is denied by the PARMAR identity registry.
- A client that presents no certificate is rejected by the TLS server because `CERT_REQUIRED` is enforced.
- The resolver checks the server-side `SSLObject` attached to the accepted `SSLSocket`, requires `CERT_REQUIRED`, verifies negotiated TLS 1.2 or TLS 1.3, and hashes the peer DER certificate. It does not inspect forwarded headers or bearer claims.

These are local test fixtures only; no test CA or private key is shipped as a production trust anchor. CI requires the OpenSSL CLI (available on the Ubuntu runner). The tests do not configure a production CA, validate a live external AI vendor, exercise CRL/OCSP revocation, or prove reverse-proxy termination safety. Production mTLS remains unmounted and NO-GO until CA/key operations, certificate status distribution, monitoring, rate limiting, and independent security review are complete.


## Certificate revocation and security operations (CONNECT-32)

The mTLS registry now records lifecycle operations in a dedicated SQLite audit table. Each event is linked to the preceding event by a SHA-256 hash chain:

- Successful certificate registration records the certificate fingerprint, client identifier, timestamp, and expiry.
- Rotation records separate old-certificate retirement and replacement-certificate registration events in the same transaction as the certificate state change.
- Explicit revocation records one event only when an active registration is actually revoked. Repeated revocation attempts remain idempotent and do not create misleading duplicate events.
- Expiry discovered during certificate resolution is persisted and audited once. A later lookup does not create another expiry event.
- list_audit_events(limit=...) returns bounded immutable event records. Event details contain metadata only; raw DER certificates, bearer tokens, private keys, and credentials are not stored.
- verify_audit_chain() checks sequence continuity, previous-event linkage, canonical event hashes, and event content. Tampering or deletion of an interior event is detected by tests.

**Security limitation:** a local hash chain is tamper-evident for retained records, not independently immutable. A privileged actor able to rewrite the database and recompute the entire chain, or truncate the tail, can defeat local-only verification. Production requires periodically anchoring the latest event hash to a separately controlled append-only or remote audit system, plus access monitoring, backup, retention, and incident-response procedures. No remote logging integration or management HTTP endpoint is enabled by this stage.

CRL/OCSP distribution and live TLS-stack certificate-status enforcement remain deployment responsibilities. The SQLite resolver's revocation is enforced when the application resolves a fingerprint, but it does not terminate an already-established TLS connection or dynamically push revocation state into an external TLS proxy. Production mTLS and external CONNECT redemption remain unmounted and NO-GO pending deployment architecture and independent security review. Runtime NO-GO, explicit owner consent, and ₹0/no-paid-fallback policy are unchanged.


## CONNECT-33 — Certificate incident response

The mTLS registry now supports persisted incident records and emergency revocation. An incident is opened with severity, reason code, bounded description, target client or exact certificate fingerprint, and an operator identifier supplied by trusted host-side authentication. The incident insert, audit event, and certificate state changes share one BEGIN IMMEDIATE transaction. Client-wide incidents revoke every active certificate for that client; fingerprint incidents revoke only the selected active certificate. Audit events are hash-chained with the lifecycle log.

Incidents can be listed with bounded results and resolved by a trusted operator with a bounded summary. Resolution changes incident status only; it never restores a certificate. Re-enrollment remains a separate verified process. No incident HTTP route, operator UI, paging, CRL/OCSP publication, or live TLS-session termination is enabled. Revocation denies future resolver lookups but does not terminate established TLS sessions. Operator role enforcement, external audit anchoring, alerting, runbooks, and independent security review remain outstanding. Runtime NO-GO and human approval remain unchanged.


## CONNECT-34 — Independent audit anchoring

The mTLS registry now exposes an external audit-anchor contract:

- `AuditAnchorStore` is an injected protocol with `publish(anchor)` and
  `latest()`. The registry does not implement a second local database and
  does not pretend a local copy is independent.
- `publish_audit_anchor` snapshots the current audit sequence and SHA-256
  head, then sends that checkpoint to the separately operated store. No
  anchor state or remote credentials are written into the mTLS SQLite file.
- The external implementation is required to durably enforce monotonic
  sequence progression, reject rollback, and reject a conflicting hash at
  an already anchored sequence. The registry verifies the returned latest
  checkpoint after publishing.
- `verify_audit_anchor` detects an externally anchored tail that has been
  truncated locally, a missing anchored event, or a rewritten anchored hash.
  It also reports the count of newer local events that have not yet been
  anchored. An unanchored tail is not represented as fully protected.
- The protocol carries only sequence, event hash, UTC timestamp, and stable
  source identifier. It carries no certificate bytes, tokens, private keys,
  or user payloads.

The tests use an in-memory fake store only to exercise the contract. This is
not a production remote store. No cloud vendor, remote endpoint, signing key,
network client, credential, retention policy, alerting, or operator dashboard
is configured. Production still requires a separately administered,
append-only/WORM or equivalent remote service, authenticated transport,
strong operator separation, durable monotonic-write semantics, backup and
retention policy, monitoring, and independent security review. A compromised
external anchor service or its administrators remain outside this local
verification guarantee. Runtime NO-GO and human approval remain unchanged.


## CONNECT-34 — Independent audit checkpointing

The mTLS registry now exposes `create_audit_checkpoint()` and
`verify_audit_checkpoint()`. A checkpoint records the current audit sequence,
head hash, and generation timestamp. An operator-controlled external system
must retain this value independently (for example, an append-only audit
platform with separate credentials and administrative ownership).

Verification checks the complete local hash chain and confirms that the
checkpointed sequence still exists with the same hash. This detects edits,
interior deletion, and tail truncation at or before the externally retained
checkpoint. Newer local events after the checkpoint are allowed. A checkpoint
created before any events has sequence zero and proves no historical coverage.

This stage does not transmit checkpoints, provision external credentials,
select a vendor, or claim immutable storage. Do not store the only checkpoint
beside the SQLite database: an attacker able to rewrite both could defeat the
control. Production requires independent retention, access separation,
monitoring, periodic checkpoint scheduling, recovery procedures, and security
review. Runtime NO-GO, external CONNECT redemption NO-GO, and human approval
boundaries remain unchanged.


## CONNECT-35 — Remote audit delivery adapter and reliability

\`PARMAR/connect/remote_audit.py\` adds \`RemoteAuditAnchorStore\`, a provider-neutral adapter implementing the CONNECT-34 \`AuditAnchorStore\` contract. It does not select or bundle a cloud vendor, SDK, or HTTP implementation.

- The configured service contract uses HTTPS \`PUT\` for a source/sequence checkpoint, \`GET\` for the latest checkpoint, and a health endpoint. The service must durably enforce monotonic sequence progression, reject rollback, and reject a different hash for an already anchored sequence.
- A checkpoint is first written to a separate private SQLite outbox. The outbox records the source, sequence, hash, idempotency key, delivery state, attempt count, next retry time, safe error code, and delivery timestamps. It does not store bearer credentials, certificate material, private keys, or request authorization headers.
- Delivery uses a stable SHA-256 idempotency key derived from source ID, sequence, and event hash. A retry repeats the same key, allowing the remote service to safely deduplicate a request whose response was lost.
- Only HTTPS endpoints without embedded user information, query strings, or fragments are accepted. The injected transport is explicitly instructed to disable redirects, use a five-second timeout, and enforce request/response byte limits. The transport implementation remains responsible for normal TLS certificate validation, DNS/IP egress controls, and honoring those limits.
- Bearer credentials are obtained for each request through an injected provider and remain outside the outbox. The adapter never logs or persists the credential. Missing or invalid credentials fail closed and leave a bounded retry record.
- Transient transport failures and HTTP 408/425/429/5xx responses are retried using a bounded exponential backoff. Permanent HTTP rejection or a mismatched remote receipt marks the item failed; it is never reported as delivered. Delivery records can be inspected through bounded list/get methods.
- \`publish()\` returns only after a matching remote receipt is confirmed. If delivery is temporarily unavailable, it raises a pending result while preserving the checkpoint in the outbox. A caller-controlled scheduler/operator must invoke \`deliver_pending()\` when retry times arrive; this stage does not create a background worker or timer.

Tests use a deterministic fake transport only. No live HTTP request, production remote store, vendor account, endpoint, credential, scheduler, alerting integration, or operator dashboard is configured. The remote API must independently implement durable monotonic writes and idempotency. The injected transport must be security-reviewed before deployment; merely passing \`allow_redirects=False\` to an untrusted transport is not a proof that redirects or unsafe network destinations are blocked. Runtime NO-GO, explicit human approval, read-only MCP scope, and the ₹0/no-paid-fallback policy remain unchanged.


## CONNECT-36 — Hardened HTTPS transport and retry scheduler hook

PARMAR/connect/remote_audit.py now includes StandardLibraryHTTPSAuditTransport and RemoteAuditRetryScheduler.

- The standard-library transport uses Python's default certificate-verifying TLS context, sends the original hostname as TLS SNI/certificate-validation name, resolves DNS before connecting, pins the selected resolved address for the socket, and rejects any DNS answer that is not globally routable. It does not use environment-configured HTTP proxies.
- Only HTTPS GET/PUT are supported. Redirect following must remain disabled; the transport rejects redirect opt-in. Requests use bounded timeouts and response reads stop at the configured byte limit plus one byte, so oversized responses fail closed.
- DNS pinning closes the ordinary resolve-then-connect rebinding gap for the selected address. This public-IP policy intentionally excludes private-network and local test endpoints; a production deployment must still apply outbound firewall/egress allowlists and monitor DNS and certificate changes.
- RemoteAuditRetryScheduler.run_once() is a host-invoked, bounded batch hook. It reports checked/delivered/pending/failed counts and an optional health result. It does not create a daemon, thread, timer, cron job, or hidden network activity. A host scheduler must explicitly invoke it and provide operational alerting.
- Tests use mocked DNS and fake HTTP transports. No real remote endpoint, cloud vendor, credential, or production scheduler has been provisioned.

CI on the prior CONNECT-35 revision failed: the workflow reported 63 failures and 8 errors across the existing CONNECT suite, including SQLite invitation registry, mTLS handshake, and audit-checkpoint tests. This is not a passing baseline and must be triaged before declaring CONNECT CI green. The failure list includes tests outside the new remote-audit module; do not attribute the entire failure set to CONNECT-35/36 without per-test isolation. Runtime NO-GO and explicit human approval remain unchanged.


## CONNECT-41 — Evidence-gated client compatibility registry

`PARMAR/connect/compatibility.py` defines immutable compatibility descriptors
and a fail-closed registry. A client is considered compatible only when its
status is explicitly `verified`, a tested client version, HTTPS evidence URL,
and verification timestamp are present, and the requested MCP protocol,
Streamable HTTP transport, and authentication method are all explicitly
listed. Unknown, unverified, disabled, or mismatched clients fail closed.

No ChatGPT, Claude, Gemini, or other vendor profile is pre-populated or claimed
as supported. A descriptor must be added only after an actual integration test
against a named client version and a retained evidence artifact. The registry
does not authenticate clients, issue credentials, mount HTTP routes, or change
Runtime NO-GO. Its evidence fields are operator assertions and must be reviewed;
they are not cryptographic proof of a vendor's behavior.


## CONNECT-42 — isolated external HTTP route adapter

`PARMAR/connect/external_http.py` adds `ConnectExternalHTTPAdapter`, a host-embeddable dispatcher for the OAuth discovery documents, OAuth token endpoint, and stateless MCP Streamable HTTP resource endpoint. It routes these protocol paths independently of PARMAR browser-session and CSRF handling. Unknown paths are returned to the host router. MCP tool calls continue to require a server-resolved bearer token; an adapter constructed without a token resolver fails closed. The MCP path is derived from the configured protected-resource URI.

This is not mounted in `PARMARRequestHandler` and does not start a listener. The host must provide a dedicated HTTPS route boundary, enforce TLS and request-size limits, avoid logging credentials, and configure trusted OAuth clients and token resolution. Invitation redemption and the browser-mediated authorization endpoint remain outside this adapter: redemption requires a separately configured client-authentication boundary, while authorization requires a trusted owner session and explicit consent. No ChatGPT, Claude, Gemini, or other external client is claimed compatible by this change. Runtime NO-GO and human approval remain unchanged.

`PARMAR/tests/test_connect_external_http.py` covers discovery responses, token rejection, unauthenticated MCP tool-call denial, method restrictions, and delegation of unknown paths to the host router.


## CONNECT-43 — trusted owner authorization dispatch

The external HTTP adapter can now optionally dispatch the OAuth authorization endpoint when both an `OAuthAuthorizationHTTPHandler` and a trusted host-context resolver are injected. The host passes its opaque request/session context separately from URL parameters; the resolver must derive the authenticated owner and already-approved connection request from that trusted context. The raw OAuth query is parsed with the existing strict duplicate/malformed-parameter checks, and approval/request identifiers supplied by the client are never used as authority. If the handler/resolver pair is absent, the authorization endpoint returns `503 authorization_not_configured`; configuring only one half is rejected at construction.

This remains an embedding contract, not a mounted route. The host must implement authenticated browser-session validation, CSRF/state protections appropriate to its authorization flow, a clear owner consent experience, and selection of the exact owner-approved request. The adapter does not itself create a login session or consent UI. The owner approval record must already exist in persistent storage. Runtime NO-GO remains unchanged.


## CONNECT-44 — external adapter lifecycle conformance

Added an adapter-level end-to-end test that exercises the same external HTTP dispatcher across public OAuth discovery, trusted-host owner authorization using an already-approved request, authorization-code exchange, MCP initialization, authenticated `parmar.get_status` tool invocation, and owner-initiated token-family revocation. The final request with the revoked bearer token must fail with HTTP 401. This test uses local SQLite and in-process protocol handlers; it is not evidence of a deployed HTTPS listener or a live ChatGPT, Claude, or Gemini integration. Runtime NO-GO and human governance requirements remain unchanged.


## CONNECT-45 — shared external HTTP framing guard

The external dispatcher now applies a common 65,536-byte body ceiling before endpoint dispatch, rejects non-byte bodies, duplicate case-insensitive headers, Transfer-Encoding, malformed Content-Length, and declared/actual length mismatches. This provides a consistent second-line framing check for discovery, authorization, token, and MCP paths. The actual HTTP server must still enforce limits while reading from the socket; this adapter receives an already-buffered body and cannot prevent a host from buffering an oversized request before dispatch.

Host integration remains deliberately unmounted. The current UI startup code explicitly rejects externally reachable listener mode and production startup until the complete authentication and route-authorization boundary is independently verified. CONNECT must not bypass that NO-GO by reusing the browser listener or weakening startup checks. A dedicated HTTPS host with bounded socket reads, TLS validation, safe logs, trusted owner-session context, and a reviewed consent flow is still required.


## CONNECT-98 — recovery export delivery checkpoints

The recovery-export receipt history now exposes a deterministic delivery checkpoint containing the event count, last delivery ID, chain head, and SHA-256 digest. Verification checks the complete locally retained prefix against that checkpoint, including the receipt linkage and hash-chain continuity. The checkpoint can be HMAC-signed with a caller-managed key and independently verified before use. Signing keys are never persisted by CONNECT.

The signed checkpoint is an exportable trust-anchor artifact, not proof that independent custody has already been configured. Operators must retain it outside the PARMAR database under separate administrative control. The local chain remains tamper-evident rather than immutable; no external service, scheduler, network delivery, listener, or automatic anchor publication is enabled. Runtime NO-GO, owner consent, and the ₹0/no-paid-fallback policy remain unchanged. Tests cover signed round-trip, valid prefix verification, tamper detection, and wrong-key rejection.


## CONNECT-99 — monotonic external delivery checkpoint verification

Added progression verification for two caller-supplied HMAC-signed delivery checkpoints. The trusted checkpoint represents an independently retained prior anchor; the candidate must not move to a lower event count, must not present a different head at the same position, and must extend the exact trusted prefix in the local event chain. Both checkpoint signatures and their local chain prefixes are verified before success.

This detects rollback and same-position forks relative to the trusted checkpoint supplied by the operator. It does not create independent custody automatically: the trusted signed checkpoint must be retained outside the PARMAR database, and its key must remain under separate control. A fully rolled-back database cannot prove its own missing later history without that external artifact. No network service, automatic anchoring, listener, or background worker is introduced. Runtime NO-GO and owner approval requirements remain unchanged. Regression tests cover valid extension, rollback rejection, and same-position fork rejection.


## CONNECT-100 — portable recovery delivery handoff

Added a portable handoff envelope packaging an independently retained trusted checkpoint, the current signed delivery checkpoint, monotonic progression metadata, a unique handoff identifier, and an outer HMAC signature. A separate verifier validates both checkpoint signatures and the envelope signature using caller-supplied keys without requiring access to the source database. The source registry verifies local prefix continuity before producing the handoff.

This is a signed evidence package, not a database restore artifact or automated trust service. Keys remain caller-managed; the trusted checkpoint must be retained independently. Portable signature verification validates integrity and claimed progression metadata, but cannot independently prove event-history continuity without the corresponding event evidence. No import, restore, listener, network worker, or automatic external custody is enabled. Runtime NO-GO and human approval remain unchanged. Regression tests cover portable verification and tamper/wrong-key rejection.


## CONNECT-101 — portable receipt-event evidence bundle

Added a deterministic evidence-bundle payload containing the signed recovery handoff and the exact receipt-event prefix supporting its candidate checkpoint. Each event carries only the hash-chain metadata required for independent verification: delivery ID, export/envelope digests, receipt identifiers, acknowledgement time, previous hash, and event hash. No signing keys or raw export payloads are included.

The portable verifier checks the trusted and candidate checkpoint signatures, outer handoff signature, bundle signature, strict event schema, increasing delivery IDs, duplicate-export rejection, every event hash and previous-hash link, the trusted checkpoint prefix head, and the candidate checkpoint head. This allows a recipient with the caller-held keys to verify the included receipt-history chain without the source database. It does not establish the truth of the external receipt beyond the recorded receipt metadata and its prior authenticated acceptance. No import, restore, network service, listener, or automatic worker is enabled. Runtime NO-GO and owner approval remain unchanged. Tests cover a valid full evidence bundle and event tampering.


## CONNECT-102 — independent validation reports and audit history

Added a signed validation report for each successfully verified portable delivery-evidence bundle. The report binds the evidence SHA-256, verification result, timestamp, key ID, canonical report digest, and HMAC signature. A separate verifier checks the report shape, digest, key ID, and signature without the source database.

Successful report creation appends a dedicated SQLite hash-chained validation event containing report/evidence digests, key ID, and timestamp. The history can be integrity-checked and listed with a bounded limit. Failed evidence validation creates no success audit event. The local chain is tamper-evident, not immutable; it still requires independent backup/custody for stronger assurance. No network service, listener, automatic worker, restore, or runtime activation is introduced. Runtime NO-GO and owner approval requirements remain unchanged.


## CONNECT-103 — validation report retention and anchored recovery

Added an idempotent SQLite retention registry for signed delivery-validation reports. Retention verifies the report HMAC and canonical digest before storing the signed envelope, and links records through a local hash chain. Bounded listing and registry integrity verification are available.

Added deterministic validation-report checkpoints, caller-key HMAC signing/verification, local checkpoint verification, and monotonic progression checks against an independently retained trusted checkpoint. The trusted prefix is compared against the exact local chain position; rollback and same-position fork are rejected. Checkpoints are not automatically published or independently immutable. Local retention and audit remain subject to the same SQLite custody boundary; keys and external anchors remain caller-managed. No network, worker, import, restore, listener, or runtime activation is enabled. Runtime NO-GO remains unchanged.


## CONNECT-104 — portable signed validation-registry export

Added a read-only export package containing the retained signed validation reports, their linked hash-chain evidence, and a signed checkpoint. The package itself is digest-bound and HMAC-signed with caller-managed key material.

The offline verifier checks the package digest/signature, verifies the independently signed checkpoint, verifies every report using an explicit caller-supplied key-ID-to-key mapping, reconstructs the retention event chain, rejects duplicate reports, and confirms the final chain head against the checkpoint. It requires no source database and performs no import or restore. Missing report keys fail closed. Export does not publish itself or establish independent custody; the checkpoint and keys must be retained independently by the owner. No network, worker, listener, or runtime activation is enabled. Runtime NO-GO remains unchanged.


## CONNECT-105 — independent-anchor continuity verification

Added an offline progression verifier for portable validation-registry exports. It verifies the package and every retained report first, then verifies a separately supplied trusted checkpoint and the package's candidate checkpoint with their respective caller-held keys. It rejects candidate rollback, same-position forks, and any mismatch between the trusted checkpoint head and the exact report-chain prefix in the portable package. Successful verification reports whether the candidate advanced and confirms the trusted prefix.

The trusted checkpoint must be held independently of the export/source database; a package cannot establish its own trust anchor. No network publication, replay cache, import, restore, worker, listener, or runtime activation is introduced. Runtime NO-GO remains unchanged.

## CONNECT-106 — replay-resistant external validation-anchor receipts

Added a provider-neutral receipt acceptance boundary for signed validation-registry checkpoints. A receipt binds its unique receipt ID, nonce, external anchor key ID and monotonic sequence to the exact SHA-256 digest, report count, and chain head of a caller-supplied signed checkpoint. Receipt authenticity is checked with a caller-supplied HMAC key; the key is never stored. SQLite uniqueness constraints reject duplicate receipt IDs, nonces, and per-anchor sequence numbers, while an immediate transaction enforces strictly increasing sequence progression. Accepted receipts are appended to a dedicated hash-chained history with bounded listing and integrity verification.

This is a protocol and local evidence ledger only. No independent anchor service is implemented or contacted, and a locally generated test receipt is not evidence of external publication. A real anchor operator must issue and retain receipts independently, protect its signing key, and define its sequence/nonce semantics. The local hash chain remains tamper-evident, not immutable. No network, worker, listener, import, restore, or runtime activation is enabled. Runtime NO-GO and owner approval boundaries remain unchanged.

## CONNECT-107 — portable external-anchor receipt evidence

Accepted anchor receipts now retain their original signed receipt envelope and the exact signed checkpoint envelope they acknowledge. A read-only export packages those envelopes with the corresponding local receipt-event hash-chain evidence and signs the canonical package using a separate caller-managed export key. A detached verifier checks the package digest/signature, every external receipt HMAC, every checkpoint signature, exact checkpoint digest/head/count binding, unique receipt IDs/nonces, monotonic per-anchor sequences, and the complete event-chain prefix without opening the source database.

Existing databases are upgraded additively with nullable evidence columns. Older receipt rows that predate portable-envelope retention are deliberately excluded from export rather than represented as independently verifiable evidence. Receipt, checkpoint, and package keys remain caller-held and are never exported or persisted. This verifier proves cryptographic consistency of supplied evidence; it does not prove that a real external anchor service exists or that a receipt was independently published. No network, worker, listener, import, restore, or runtime activation is enabled. Runtime NO-GO and owner approval boundaries remain unchanged.

## CONNECT-108 — portable anchor-receipt progression verification

Added an offline progression verifier for two independently retained, signed portable anchor-receipt exports. Both packages and every embedded external receipt/checkpoint signature are verified first. The candidate must contain at least the trusted receipt count and preserve every exact trusted event at the same prefix position; shorter exports are rejected as rollback, and changed prefix events are rejected as a fork. The result reports whether the candidate advanced and exposes the verified prefix/candidate heads.

This establishes continuity only relative to a trusted export retained independently by the operator. It does not create a remote replay cache, prove an anchor operator's real-world identity, or establish that a receipt was published unless the receipt issuer is independently trusted. No network, worker, listener, import, restore, or runtime activation is introduced. Runtime NO-GO and owner approval boundaries remain unchanged. Regression tests cover valid extension, rollback, and prefix-fork rejection.

## CONNECT-109 — dual-signed external anchor key rotation proofs

Added a portable key-rotation certificate binding one anchor identity, the retiring key ID, replacement key ID, effective receipt sequence, and issuance timestamp. The certificate requires signatures from both the retiring and replacement keys; offline verification checks both signatures and the expected anchor/key identities. This provides cryptographic continuity evidence for a cooperative rotation.

The certificate is a proof format, not an active key registry or automatic cutover mechanism. Operators must retain the old verification key, independently authenticate the anchor identity, enforce the effective sequence when validating receipts, and distribute the replacement key securely. Compromised-key recovery may require an independently trusted recovery authority because a compromised old key cannot safely authorize itself. No keys are stored; no automatic key replacement, network, worker, listener, or runtime activation is introduced. Runtime NO-GO and owner approval boundaries remain unchanged.


## CONNECT-110 — receipt verification across authenticated key rotation

Added detached receipt-export verification against a caller-supplied anchor key history. The first key is explicitly trusted by the caller; each subsequent rotation certificate must be dual-signed by the active retiring key and replacement key, preserve the same anchor identity, continue the immediately preceding key ID/key bytes, and introduce a never-before-used key ID. Effective receipt sequences must increase strictly. The effective sequence is inclusive: it is the first sequence that must use the replacement key. Receipts before that boundary use the prior key; receipts at or after it must use the new key. Unknown anchors, discontinuous histories, duplicate IDs/cycles, invalid signatures, and key IDs on the wrong side of a cutover fail closed.

The progression verifier applies the exact same supplied key history to both trusted and candidate exports before checking exact event-prefix continuity. Key bytes remain caller-supplied and are never stored or included in evidence packages. The initial key and each rotation certificate still require independent trust/custody decisions; dual HMAC signatures prove possession of both supplied keys, not real-world anchor identity or non-repudiation. Recovery after compromise of the retiring key requires a separate independently trusted recovery authority. This is offline verification only: no external anchor service, key publication, network, listener, worker, import, restore, or runtime activation is introduced. Runtime NO-GO and owner approval boundaries remain unchanged.


## CONNECT-111 — independent-authority anchor key revocation proofs

Added a canonical HMAC-signed anchor-key revocation certificate binding the anchor ID, revoked key ID, inclusive effective receipt sequence, issuance timestamp, reason code, and independently trusted recovery-authority key ID. Unlike cooperative rotation, this certificate does not require a signature from the revoked key, so a compromised key cannot veto its own revocation. Offline verification checks the authority signature and exact anchor/key/authority identities.

Added receipt-export verification that applies the existing rotation history and then rejects any receipt signed by a revoked key at or after its effective sequence. Revocation certificates must use caller-supplied authority keys whose IDs and key bytes are independently trusted; duplicate revocations and non-increasing revocation sequences fail closed. No recovery-authority key or anchor key is persisted.

This is revocation evidence, not a live revocation service or automatic replacement-key trust. A replacement key must be authorized through a separate recovery procedure and independently distributed; a certificate cannot establish its own authority identity. HMAC demonstrates possession of the configured authority key, not non-repudiation. No network, listener, worker, import, restore, external anchor service, or runtime activation is introduced. Runtime NO-GO and owner approval boundaries remain unchanged.


## CONNECT-112 — independently authorized replacement-key recovery

Added a portable anchor-key recovery certificate for compromise scenarios where the retiring key cannot safely authorize its successor. The certificate binds the anchor ID, revoked key ID, replacement key ID, inclusive effective receipt sequence, issuance timestamp, reason code, and recovery-authority key ID. It carries two independent HMAC proofs over the same canonical payload: one from a caller-trusted recovery authority and one from the replacement key to prove possession.

Added combined offline receipt-export verification across normal dual-signed rotations and emergency recoveries. Every recovery must pair with exactly one independently verified revocation certificate for the same anchor, revoked key, authority, and exact cutover sequence. The revoked key must be the active key immediately before cutover; replacement IDs cannot be reused; all rotation/recovery cutovers must increase strictly. Receipts before the cutover retain the prior key, while the cutover sequence and later receipts must use the replacement key. A progression verifier applies the identical trust history to trusted and candidate exports before checking the exact receipt-event prefix.

Recovery-authority and replacement keys remain caller-supplied and are never persisted or exported. This is offline proof verification, not a recovery service, key publication mechanism, or automatic trust store. HMAC proves possession of configured shared secrets; the authority identity and trust root must be authenticated independently by the operator, and HMAC does not provide asymmetric non-repudiation. No network, worker, listener, import, restore, external anchor service, or runtime activation is introduced. Runtime NO-GO and human approval boundaries remain unchanged. Regression tests cover successful recovery, pre/post-cutover key enforcement, untrusted authority, invalid replacement proof, identity/cutover mismatch, replay, and progression.


## CONNECT-113 — durable invitation and OAuth persistence repair

Restored the SQLite-backed invitation and consent operations on `SQLiteInvitationRegistry`: create, token-digest-only redemption, owner-scoped pending requests and decisions, invitation revocation, and persisted expiry transitions. Client redemption now optionally binds the invitation UUID to the presented token; the verified client identity still comes only from the trusted direct-connection resolver. The public redemption route supplies both values, so an identifier/token mismatch fails as unavailable without consuming the invitation.

Restored the persistent OAuth authorization-code lifecycle: issuance requires a persisted owner-approved request and a statically registered client/redirect URI; codes are random one-time credentials stored only as SHA-256 digests; redemption checks client, exact redirect URI, expiry, and PKCE S256 under an immediate SQLite transaction. Authorization-code exchange atomically consumes the code and creates an opaque access/refresh token family. Refresh rotation is single-use, reuse revokes the family and descendants, and token resolution binds issuer, resource, owner, client, scopes, and exact expiry. Credential digests—not raw bearer secrets—are persisted.

The access-token resolver now returns the complete persisted grant contract required by the trusted MCP resource-server adapter. Expired access credentials fail closed without writing an unsupported `expired` state into the access-token table; its schema permits only `active` and `revoked`. Refresh credentials retain their explicit `expired` state.

CI now separately runs the invitation/OAuth persistence regression set and the broader CONNECT contract suite. On the validated CONNECT-113 source commit, the dedicated invitation/OAuth suite passed (50 tests), and the full CONNECT protocol contract test step completed successfully. Python module compilation, dashboard JavaScript syntax, remote audit tests, and targeted recovery evidence tests also passed. This is test evidence only: the HTTPS host remains unmounted, no background worker or external client connection is enabled, and runtime NO-GO/human approval boundaries remain unchanged.


## CONNECT-114 — durable consent revocation and immediate credential invalidation

Added a persistent `connect_consent_revocations` record keyed by the owner-approved connection request, with owner, UTC revocation timestamp, and bounded reason code. `revoke_consent()` is owner-scoped and transactionally idempotent: only an approved consent can be revoked; a repeated request returns false and an unknown/foreign owner is indistinguishable as unavailable. The same SQLite `BEGIN IMMEDIATE` transaction revokes any unredeemed authorization codes and every access/refresh token family derived from that consent.

OAuth token families now retain the originating approved request ID. Existing databases are upgraded additively with a nullable `request_id` column; newly issued families always bind it. Any legacy active token family that cannot be linked to a specific approved request is revoked fail-closed during migration, along with its active/used descendants, rather than preserving an untraceable bearer grant. Authorization-code issuance and exchange reject revoked consent, access-token resolution independently checks the revocation record, and refresh rotation rejects/revokes a family after consent withdrawal. This closes the gap between revoking a dashboard consent and invalidating already-issued bearer credentials. Backup schema validation now requires the revocation table and request binding column.

Regression coverage verifies immediate access-token denial, refresh-token denial and family invalidation, unredeemed-code revocation, owner isolation, and idempotent repeated revocation. No HTTP listener, notification worker, external client session, or runtime activation is introduced. Revocation remains an owner-authorized storage operation behind the existing authenticated route boundary; runtime NO-GO and human approval requirements remain unchanged.

The owner API now exposes `GET /api/connect/consents` and `POST /api/connect/consents/{request_id}/revoke`, both using the trusted authenticated owner session and existing CSRF boundary. The Connect dashboard includes an active-approved-connections inventory and an explicit confirmation before revocation; after approval or revocation, the list refreshes from the persisted owner-scoped registry. The invitation-revocation control remains separate and only affects unused invitation links.


## CONNECT-115 — consent revocation audit history

Every successful consent withdrawal now appends a separate `connect_consent_revocation_events` record inside the same `BEGIN IMMEDIATE` transaction that records the revocation and invalidates authorization codes/token families. Each event binds the approved request ID, authenticated owner/actor ID, client ID, exact revoked scope set, UTC occurrence time, bounded reason code, previous event hash, and canonical SHA-256 event hash. Repeated revocation remains idempotent and does not create duplicate audit events.

`verify_consent_revocation_history()` verifies the complete local event chain and cross-checks every event against the durable revocation ledger; it rejects missing/duplicate events, ledger mismatches, malformed scope data, broken links, or modified event content. `list_consent_revocation_events(owner_id, limit)` verifies the chain before returning a bounded, owner-scoped history; `GET /api/connect/consent-revocations` exposes that history only to the authenticated owner. The Connect dashboard also displays the verified owner-scoped revocation timeline, including client ID, request ID, reason, timestamp, withdrawn scopes, and event digest; owners can refresh this history independently. The audit API returns no other owner's events.
 Backup schema validation includes the new event table. The local chain is tamper-evident, not independently immutable: an administrator able to rewrite the database can rewrite local history, so independent anchoring remains a separate future control. No external service, background worker, notification delivery, or runtime activation is introduced.


## CONNECT-116 — independently signed consent revocation checkpoints

`create_consent_revocation_checkpoint()` emits a deterministic checkpoint containing the revocation-event count, head event ID, head hash, and canonical SHA-256 digest. `sign_consent_revocation_checkpoint(key, key_id)` wraps it in an HMAC-SHA256 envelope using caller-held key bytes; the key is never persisted. The detached signature verifier validates the exact envelope shape, key ID, checkpoint digest, and signature. `verify_consent_revocation_checkpoint()` additionally verifies the local event chain and confirms the checkpoint head still exists in the local prefix.

`verify_consent_revocation_checkpoint_progression()` verifies independently signed trusted and candidate checkpoints, rejects count rollback and same-position forks, and confirms both trusted and candidate prefixes against the local chain before reporting advancement. The signed checkpoint can be exported to an independently controlled custody system, but this milestone does not implement or claim a remote anchor service, delivery worker, network call, immutable storage, or automatic retention. HMAC proves possession of a shared secret, not non-repudiation or identity. External custody and key rotation/revocation remain operator responsibilities. Runtime activation and listener mounting remain disabled.


## CONNECT-117 — consent checkpoint outbox and authenticated anchor receipts

`enqueue_consent_revocation_checkpoint(checkpoint_key, checkpoint_key_id)` creates a signed consent-revocation checkpoint and persists its canonical envelope in a digest-keyed SQLite outbox. Repeated enqueue of the same checkpoint is idempotent. `list_consent_revocation_checkpoint_outbox(status, limit)` returns bounded delivery metadata, while `get_consent_revocation_checkpoint_outbox_item(checkpoint_sha256)` returns one digest-checked signed envelope for the caller to transmit. Neither method exposes secret key material. The outbox is a durable handoff queue only: no network transport, scheduler, or background worker is started by this milestone.

An independently operated anchor may return a receipt binding a unique receipt ID, nonce, anchor key ID, strictly increasing per-anchor sequence, exact signed checkpoint-envelope digest, checkpoint head hash/count, and issue time. `sign_consent_revocation_anchor_receipt()` provides a provider-neutral HMAC test/adapter helper; `record_consent_revocation_anchor_receipt()` verifies the receipt signature and checkpoint signature/binding, rejects replay or sequence rollback, then atomically stores the receipt evidence and acknowledges the matching outbox item. Receipt records retain the signed envelope, its SHA-256 digest, and a local hash-chain event. `verify_consent_revocation_anchor_receipt_history()` cross-checks receipt evidence against acknowledged outbox rows; bounded listing verifies the local chain first.

The receipt acceptance API is caller-invoked and expects an independently obtained receipt plus caller-supplied verification keys. It does not create an external anchor account/service or contact a vendor. HMAC is shared-secret possession proof, not public-key non-repudiation. The local receipt chain is tamper-evident but not independently immutable; independently retained anchor receipts/checkpoints remain necessary for protection against database-wide rewrite. No HTTP listener mounting, background delivery, notification, or runtime activation is introduced.


## CONNECT-118 — portable consent-revocation anchor receipt evidence

Added a read-only portable export of the complete accepted consent-revocation anchor receipt history. Each record carries the original signed receipt, its exact signed checkpoint envelope, and the corresponding local receipt-event chain fields. The package binds a deterministic SHA-256 digest, receipt count, chain head, package key ID, and caller-managed HMAC signature. Export first verifies the local receipt history and its acknowledged-outbox bindings; it is bounded to 1,000 receipts and 8 MiB.

The detached verifier requires explicit caller-supplied receipt-key and checkpoint-key mappings plus the package verification key. It verifies package integrity/signature, every receipt HMAC, every checkpoint HMAC, exact receipt-to-checkpoint digest/head/count binding, unique receipt IDs/nonces/checkpoint envelopes, per-anchor monotonic sequence, and the complete local event hash chain. A trusted-versus-candidate verifier rejects rollback and requires every trusted event to match the exact candidate prefix, preventing same-position forks and rewritten history.

No key material is exported or persisted by this feature. HMAC demonstrates possession of caller-configured shared secrets, not asymmetric non-repudiation or real-world identity. The export is offline evidence only: no external anchor service, network transport, background worker, import, restore, HTTP route, or runtime activation is introduced. The local chain remains tamper-evident rather than independently immutable; external custody of signed packages remains necessary. Runtime NO-GO and human approval boundaries remain unchanged.


## CONNECT-119 — consent receipt verification with independent key history and revocation

Added detached verification of consent-revocation receipt exports against an explicit anchor trust history. The initial anchor key is caller-designated as trusted. Each subsequent key rotation must continue the immediately active key ID and key bytes, use a never-reused replacement ID, and carry the existing dual HMAC proof from both retiring and replacement keys. The effective sequence is inclusive: receipts at or after cutover must use the replacement key.

The same verifier accepts independently authorized key-revocation certificates. Each certificate is verified against an explicitly supplied recovery-authority key mapping; the supplied authority key must exactly match the caller's independently trusted key bytes. Revocation does not require the compromised key's signature, is effective inclusively, and rejects receipts signed by the revoked key at or after cutover. A revocation does not automatically trust a replacement key; that key must enter through a separately verified rotation/recovery authorization. Unknown authorities, invalid signatures, duplicate revocations, unknown key IDs, discontinuous rotations, duplicate key IDs/cycles, and invalid cutover ordering fail closed.

A progression verifier applies the exact same caller-supplied rotation and revocation history to both trusted and candidate exports before enforcing the exact trusted event prefix. Regression coverage includes accepted dual-signed rotation with future revocation, effective revocation rejection, untrusted recovery authority rejection, and same-history progression verification.

All anchor, replacement, checkpoint, package, and recovery-authority key bytes remain caller-held. HMAC remains shared-secret possession evidence, not asymmetric non-repudiation or proof of real-world identity. No key is stored, no external provider is contacted, and no network worker, listener, import, restore, or runtime activation is introduced. Runtime NO-GO and human approval boundaries remain unchanged.


## CONNECT-120 — emergency anchor-key recovery for consent receipt exports

Added a consent-receipt-specific detached verifier that composes the existing normal dual-signed rotation proof, independently authorized revocation certificate, and emergency replacement-key recovery certificate. Each recovery must pair with exactly one revocation for the same anchor, revoked key, authority, reason, and exact inclusive cutover sequence. The recovery authority key must match the caller's independently trusted authority mapping, and the replacement key must prove possession. Recovery must revoke the currently active key; the replacement key ID cannot have appeared earlier in the trust history.

Normal rotations and emergency recoveries are merged into one strictly increasing cutover timeline. The verifier rejects duplicate/replayed revocations or recoveries, missing or extra recovery authorizations, mismatched certificates, unknown authorities, invalid old-key continuity, replacement-key proof failures, reused key IDs, and receipts that use a key on the wrong side of a cutover. The candidate/trusted progression verifier applies the identical recovery history to both packages and then enforces the exact trusted event prefix.

Regression tests cover a valid emergency recovery with a pre-cutover receipt and a post-cutover receipt signed by the replacement key, plus missing/mismatched revocation evidence. All keys remain caller-held; no key is persisted or exported. HMAC remains shared-secret possession evidence, not asymmetric non-repudiation or independent proof of identity. No network, service, listener, worker, import, restore, or runtime activation is added. Runtime NO-GO and human approval boundaries remain unchanged.


## CONNECT-121 — adversarial consent-recovery timeline verification

Expanded regression coverage for emergency recovery trust-history boundaries. Tests now reject a recovery/revocation targeting a key that never became active, duplicate revocation certificates, a recovery authority whose supplied key differs from the independently trusted mapping, and a replacement key that cannot prove possession. A positive mixed-history case verifies a cooperative dual-signed rotation followed by an independently authorized emergency recovery at a later inclusive sequence.

These checks exercise the detached verifier only. No production trust root, anchor identity, key material, external provider, network worker, listener, or runtime behavior is configured by the tests. HMAC remains shared-secret possession proof, not asymmetric non-repudiation. CI results must be checked independently; local source edits or queued workflows are not evidence of a passing test run. Runtime NO-GO and human approval boundaries remain unchanged.


## CONNECT-122 — recovery-authority trust-root rotation and multi-authority verification

Added a separate recovery-authority key-history layer for consent-revocation receipt evidence. An authority rotation certificate binds the stable authority identity, retiring and replacement key IDs, inclusive effective sequence, issue time, and independent HMAC signatures from both the retiring and replacement keys. Verification rejects malformed certificates, wrong authority/key identities, invalid signatures, key-ID reuse, discontinuous old-key custody, and non-increasing cutovers.

The consent-recovery verifier now accepts optional caller-supplied authority histories in addition to the initial independently trusted authority-key mapping. For each anchor revocation/recovery certificate, it resolves the authority key active at that certificate's effective sequence. A certificate signed by a retired authority key after cutover fails closed. Multiple distinct recovery authorities can authorize separate sequential anchor-key recoveries in one trust timeline; each authority has its own independently supplied initial root and optional rotation history. The progression verifier applies the same authority and anchor histories to both trusted and candidate packages before checking the exact receipt-event prefix.

Authority histories and key bytes remain caller-supplied; no keys are stored, published, or automatically trusted. This is an offline HMAC shared-secret proof model, not asymmetric non-repudiation, a public trust directory, or proof of real-world identity. No network, listener, worker, external anchor service, import, restore, or runtime activation is introduced. Tests cover a rotated authority followed by a second independent authority, progression under the same history, rejection of a retired authority key after cutover, and dual-signature proof enforcement. Runtime NO-GO and human approval boundaries remain unchanged.


## CONNECT-123 — recovery-authority revocation and emergency replacement chain

Extended recovery-authority histories with an emergency compromise path. An authority-key revocation certificate is signed by a separately trusted recovery authority and binds the affected authority identity, revoked key ID, inclusive sequence, issue time, reason, and recovery-authority identity. A paired emergency replacement certificate is signed by that independent authority and separately proves possession of the replacement key. The revoked authority key is not needed to authorize its own revocation.

The verifier requires exactly one matching recovery for each authority revocation, matching authority/revoked-key/sequence/reason/recovery-root identities, and rejects duplicate or replayed revocations, untrusted recovery roots, invalid signatures, missing replacement proof, non-active-key revocation, key-ID reuse, and non-increasing or discontinuous incident cutovers. Authority rotations and emergency replacements are merged into one strictly ordered timeline; later ordinary rotations must continue from the emergency replacement key. CONNECT-122's per-authority trust-root rotation remains supported, as do multiple distinct recovery authorities for anchor-level recoveries.

Independent recovery-root keys and authority histories are supplied by the caller and are never persisted or exported. This remains an offline HMAC shared-secret model, not asymmetric non-repudiation or proof of real-world identity. No network, listener, worker, external anchor service, import, restore, or runtime activation is introduced. Human approval and Runtime NO-GO boundaries remain unchanged.


## CONNECT-124 — bounded multi-level recovery-authority delegation

Added offline authority delegation certificates with a dual HMAC proof: the issuer authorizes the grant and the delegate proves possession of its replacement key. Each grant binds a stable issuer/delegate identity and key ID, an explicit sorted set of target authority IDs, inclusive minimum/maximum sequence bounds, issue time, and whether onward delegation is permitted.

The verifier resolves an ordered delegation tree from caller-designated trusted roots. A child can only be issued by a previously verified delegate with onward-delegation permission; child scope and sequence bounds must be subsets of the parent grant. Cycles, reused authority identities/key IDs, unknown issuers, invalid signatures/proof of possession, scope escalation, sequence escalation, and depth greater than four fail closed. Delegated authority signatures are accepted only for a target authority and sequence inside the delegated grant. Directly trusted recovery roots remain backward compatible.

All keys remain caller-held; this is an offline HMAC shared-secret proof model, not PKI, asymmetric non-repudiation, or proof of real-world identity. No delegation registry, network service, worker, listener, import, restore, or runtime activation is introduced. Runtime NO-GO and human approval boundaries remain unchanged.


## CONNECT-125 — delegation revocation and bounded trust lifetime

Added issuer-signed delegation revocation certificates binding the exact issuer authority/key, delegate authority/key, inclusive effective sequence, issue time, and reason code. Only the direct issuer key that created a delegation can revoke it. The verifier rejects unknown or duplicate revocations, issuer/key mismatch, invalid signatures, and revocation cutovers outside the grant's sequence lifetime. A revoked delegate cannot authorize authority-recovery events at or after the inclusive revocation sequence; pre-cutover use remains valid. Existing grant maximum sequence remains a hard expiry boundary.

The CONNECT-124 dual-proof delegation and depth/scope restrictions remain in force. Revocation is evaluated offline from caller-supplied evidence; no key material is persisted and no external service, scheduler, worker, listener, or runtime activation is introduced. HMAC remains a shared-secret proof model, not asymmetric non-repudiation. Human approval and Runtime NO-GO remain unchanged.


CONNECT-125 additionally propagates an issuer's revocation cutover to every descendant grant, so a child cannot outlive a revoked parent. A revoked delegate also cannot issue a later revocation against its own child at or after its own cutover. The effective revocation sequence is inclusive throughout the hierarchy.


## CONNECT-126 — portable delegation evidence and offline continuity

Added a detached, HMAC-signed delegation evidence package containing the original signed delegation and revocation certificates only. The export omits issuer/delegate key material and enforces bounded record counts and a 2 MiB canonical payload limit. Offline verification requires caller-supplied trusted root keys, authority-key mappings, and the package verification key; it reconstructs the ordered chain and verifies issuer signatures, delegate proof-of-possession, scope/depth/sequence constraints, and issuer-signed revocations. The result reports active and revoked delegate identities without exposing keys.

A progression verifier checks both packages cryptographically and requires the candidate's delegation and revocation lists to preserve the exact trusted prefixes, rejecting rollback and forks. The format is portable evidence, not a trust anchor by itself: keys remain externally caller-held, HMAC is shared-secret authentication rather than asymmetric non-repudiation, and no network, import, restore, worker, listener, or runtime activation is added. Human approval and Runtime NO-GO remain unchanged.


## CONNECT-127 — independently signed delegation checkpoints and rollback continuity

Added a detached checkpoint over a cryptographically verified CONNECT-126 delegation evidence package. The checkpoint binds the package digest, canonical evidence digest, delegation/revocation counts, and an explicit checkpoint key ID; its HMAC signature is created and verified with a separately caller-held key. Verification re-checks the underlying package and all delegation/revocation signatures before accepting the checkpoint, so the checkpoint cannot substitute for the original trust evidence.

A trusted-versus-candidate progression verifier validates both independently signed checkpoints, re-verifies both evidence packages, requires exact trusted prefixes for grants and revocations, and rejects count rollback or same-position checkpoint forks. Checkpoint signing keys are never exported or persisted. This is an offline checkpoint format: external custody is still required for meaningful rollback resistance, HMAC is shared-secret authentication rather than asymmetric non-repudiation, and no remote anchor service, network, worker, listener, import, restore, or runtime activation is introduced. Runtime NO-GO and human approval boundaries remain unchanged.


## CONNECT-128 — Delegation checkpoint retention registry and audit history

Added a private SQLite registry for independently signed CONNECT-127 delegation checkpoints. Retention verifies the full portable evidence package and checkpoint signatures before writing; the checkpoint digest is the idempotency key, and conflicting content for an existing digest fails closed. Each retained record binds package digest, checkpoint key ID, timestamp, previous event hash, and a deterministic SHA-256 audit event hash.

Added read-only registry integrity verification and bounded metadata listing. Verification checks envelope metadata, signature encoding, unique checkpoint digests, and the complete local append-only hash chain. HMAC authenticity still requires caller-held checkpoint keys; the local chain is tamper-evident, not immutable or independently anchored. No raw keys, network delivery, background worker, import/restore, listener, or runtime activation is introduced. Runtime NO-GO and human approval boundaries remain unchanged.


## CONNECT-129 — Delegation checkpoint verification history

Added an append-only SQLite history for successful cryptographic verification of retained delegation checkpoints. A verification event is recorded only after the portable evidence package, checkpoint signature, key IDs, and retained registry binding all validate. Events bind checkpoint/package digests, reviewer key ID, timestamp, previous hash, and event hash in one transaction.

Added full-chain and retained-checkpoint reference verification, bounded metadata listing, deterministic verification-history checkpoints, and caller-key HMAC signing/verification. Failed verification does not create a success event. The audit chain is local and tamper-evident, not immutable; external custody is still required. No keys are persisted, and no network, worker, listener, import/restore, or runtime activation is introduced. Runtime NO-GO remains in force.


## CONNECT-130 — Portable verification-history export and continuity

Added a read-only portable export containing retained signed delegation checkpoint envelopes and the append-only successful-verification event chain. The export is canonicalized, SHA-256 digested, and HMAC-signed with a caller-held export key. Detached verification checks the export signature, every retained checkpoint signature using caller-supplied checkpoint-key mappings, checkpoint/package bindings, event hashes, and the complete event chain. Trusted-versus-candidate progression rejects rollback and any changed trusted event prefix.

Important boundary: the portable package proves integrity and continuity of recorded verification events and retained checkpoint signatures; it does not independently replay the original delegation evidence verification because original evidence packages and their trust mappings are not stored in this registry. HMAC remains shared-secret authentication, not asymmetric non-repudiation. No keys are exported, and no network, worker, import/restore, listener, or runtime activation is added. Runtime NO-GO remains.


## CONNECT-131 — Verification export retention registry and independent checkpoint

Added a dedicated SQLite registry for portable verification-history exports. Each retained export is re-verified against caller-held package and checkpoint keys before insertion; the canonical signed envelope is retained with a digest-keyed idempotency key and append-only local hash-chain event. Added full registry integrity checks and bounded metadata listing.

Added deterministic export-registry checkpoints and caller-held HMAC signing/verification, plus trusted-versus-candidate monotonic checkpoint comparison that rejects count rollback and same-position forks. HMAC remains shared-secret authentication; local hash chains are tamper-evident, not immutable. No secret keys are stored, and no network delivery, worker, import/restore, listener, or runtime activation is introduced. Runtime NO-GO remains.


## CONNECT-132 — Independent registry anchor receipts

Added an independent-anchor receipt contract for signed delegation verification-export registry checkpoints. Receipts bind the exact checkpoint digest, registry head, export count, anchor identity, monotonic sequence, nonce, receipt ID, and issue time. The external anchor key signs the receipt; the checkpoint signature is separately verified using its caller-held key before persistence.

Receipts are retained in SQLite with unique receipt IDs/nonces and per-anchor sequence constraints, plus a local append-only hash chain, integrity verification, and bounded listing. This is a local receipt-recording foundation, not a live external anchor service: no outbound network, scheduler, background worker, or runtime activation. HMAC uses shared-secret keys and is not asymmetric non-repudiation. Runtime NO-GO remains.


### CONNECT-133 — Portable independent-anchor receipt evidence

Extended CONNECT-132 receipts to require the actual signed registry checkpoint envelope during recording. The checkpoint is independently verified and compared field-for-field with the receipt binding; a caller cannot manufacture a checkpoint signature from a digest/head/count claim. Added an adversarial regression test for a forged checkpoint signature.

CONNECT-133 extends the independent registry anchor receipt lifecycle with a portable evidence export. The export contains retained signed receipt envelopes and the local receipt event-chain prefix, then signs the canonical package with a caller-managed package key. Offline verification checks the package digest/signature, each receipt's independent anchor HMAC, receipt digest bindings, uniqueness and per-anchor monotonic sequence, and the full event hash chain. A progression verifier compares trusted and candidate exports and rejects rollback or any change to the trusted prefix. No keys are exported or persisted; no external network, worker, import, restore, or runtime activation is introduced.



### CONNECT-134 — Portable anchor receipt evidence with original signed checkpoints

Extended independent-anchor receipt retention to preserve the exact signed registry-checkpoint envelope that the receipt attests to. The checkpoint envelope is stored alongside the receipt and its canonical digest is included in the local append-only event hash, so later changes to the retained checkpoint evidence are detectable. Existing databases are upgraded additively; legacy receipt rows without checkpoint evidence fail closed for history verification and export rather than being represented as complete evidence.

Portable exports now include both the independently signed anchor receipt and its original signed checkpoint envelope. Detached verification requires caller-supplied anchor-key and checkpoint-key mappings, verifies both HMAC signatures, and checks that the signed checkpoint digest, registry head, and export count exactly match the anchor receipt. The progression verifier applies the same explicit trust mappings to both snapshots before checking the exact trusted event prefix. Regression coverage includes missing checkpoint keys, forged checkpoint signatures, and validly signed but mismatched checkpoint/receipt bindings.

All key bytes remain caller-held and are neither stored nor exported. HMAC remains shared-secret authentication, not asymmetric non-repudiation or proof of real-world identity. This remains an offline evidence format: no external network, anchor service, worker, import, restore, listener, or runtime activation is introduced. Runtime NO-GO and human approval boundaries remain unchanged.



### CONNECT-135 — Independent anchor checkpoint trust continuity

Independent-anchor receipt processing now tracks each anchor key ID's last attested registry checkpoint. A later receipt must advance the anchor sequence and must not roll the checkpoint export count backward. At an unchanged export count, the checkpoint head and digest must remain identical; at a higher export count, both must advance to a different head and digest. This rejects same-position signed forks as well as checkpoint rollback, even if the conflicting checkpoint and receipt each carry valid HMAC signatures.

The same per-anchor continuity rules are enforced at receipt admission, retained local history verification, and detached portable-export verification. The checks are scoped per anchor key ID, so independent anchors retain independent histories. The implementation does not require sequence numbers to begin at one or be gapless, preserving compatibility with anchors whose first retained receipt starts after earlier out-of-band history. Regression coverage creates a validly signed conflicting checkpoint at the same registry position and confirms that it cannot be appended.

This is a consistency check over caller-trusted HMAC keys, not an independent proof of anchor operator identity or a replacement for external key custody. No network, external anchor service, automatic key rotation, import, restore, or runtime activation is introduced. Runtime NO-GO and human approval boundaries remain unchanged.


### CONNECT-136 — Dual-proof independent-anchor key rotation

Added an offline anchor-key successor certificate binding the old and new key IDs, an explicit activation sequence, and issue time. The old key authorizes the transition and the replacement key separately proves possession; the two HMAC proofs use domain-separated inputs. Verification requires both caller-held keys and exact expected identities, with an optional exact cutover assertion.

Added a rotation-chain verifier that starts only from a caller-designated trusted key, requires each successor to be the current key's explicitly authorized next key, rejects key-ID reuse and forks, and requires strictly increasing activation sequences. No key bytes are stored or exported, and no automatic key discovery, revocation, network service, import, restore, or runtime activation is introduced. This remains an offline shared-secret HMAC model, not asymmetric non-repudiation or proof of real-world identity. The rotation certificate is trust evidence only; it does not itself activate a key in the receipt registry. Runtime NO-GO and human approval boundaries remain unchanged.


### CONNECT-137 — Independent recovery-authority anchor-key revocation

Added an offline revocation certificate for a compromised, lost, or retired anchor key. The certificate identifies the revoked key, its proposed replacement, an independently designated recovery-authority key, an effective sequence, issue time, and a constrained reason code. The recovery authority signs the revocation and the replacement key separately proves possession. Verification requires caller-supplied recovery and replacement keys plus exact expected key identities; it supports a caller-imposed minimum effective sequence.

The revoked anchor key is deliberately not required to authorize its own compromise response. The recovery-authority key must already be trusted out of band by the verifier. This certificate is evidence only: it does not mutate receipt history, activate the replacement, establish a live revocation feed, or retroactively rewrite signed records. Existing receipt verification must be combined with the verified revocation evidence by a higher-level policy before accepting future receipts. HMAC remains a shared-secret mechanism, not asymmetric non-repudiation. No keys are persisted or exported; no network, automatic discovery, import, restore, or runtime activation is introduced. Runtime NO-GO and human approval boundaries remain unchanged.


### CONNECT-138 — Offline anchor-key revocation history, audit chain, and portable continuity

Added a local SQLite retention registry for independently signed anchor-key revocation certificates. Admission verifies the recovery-authority signature and replacement-key proof using caller-held keys, then records the canonical certificate digest in an append-only, hash-linked event history. Duplicate certificate retention is idempotent; conflicting revoked/replacement identities and non-increasing effective sequences for the same recovery authority fail closed. A bounded listing API verifies the complete retained history before returning metadata.

Added a detached, package-key-signed export containing the original revocation certificates and the complete event-chain prefix. Offline verification re-checks each recovery-authority signature and replacement proof, canonical certificate digest, unique identities, per-authority sequence progression, event links, and final head. A trusted-versus-candidate verifier requires the exact trusted prefix and rejects rollback or forks.

All recovery-authority, replacement, and package keys remain caller-supplied; no key bytes are persisted or exported. This is tamper-evident local evidence plus portable HMAC-authenticated continuity, not immutable storage, asymmetric non-repudiation, or proof of real-world identity. Retention does not activate replacement keys, mutate anchor trust, or automatically enforce revocation. No network, worker, listener, import, restore, or runtime activation is introduced. Runtime NO-GO and human approval boundaries remain unchanged.


### CONNECT-139 — Revocation-aware anchor trust-history verification

Added an offline verifier that composes the portable signed anchor-receipt export verifier with the explicitly trusted dual-proof anchor-key rotation chain and independent recovery-authority revocation certificates. Receipt key IDs must belong to the trusted rotation timeline and each receipt sequence must fall inside that key's activation interval. Revocation is inclusive: a receipt using a revoked key at or after the certificate's effective sequence is rejected. Revocation certificates must target a key in the caller-designated rotation history and verify against caller-held recovery-authority and replacement keys.

The verifier rejects duplicate revocation identities, unknown revoked-key targets, untrusted rotation keys, and receipts outside their key's authorized interval. It returns evidence-verification results only; it does not mutate the registry, activate replacement keys, create a live revocation feed, or automatically change runtime policy. The verifier relies on explicit caller trust inputs and HMAC shared-secret keys; it is not asymmetric non-repudiation or proof of real-world identity. No network, worker, import, restore, or runtime activation is introduced. Runtime NO-GO and human approval boundaries remain unchanged.


### CONNECT-140 — Signed anchor-trust policy decision records and audit outcomes

Added a policy-evaluation wrapper that verifies portable anchor receipt exports against the caller-designated rotation and revocation trust history, then emits a signed allow/deny decision record. Records bind a policy identifier, unique decision identifier, signer key identifier, monotonic signer sequence, issue time, stable outcome/reason code, SHA-256 digests of the receipt export and supplied rotation/revocation evidence, and evidence counts. Verification failures are recorded as an explicit deny outcome rather than being represented as successful trust verification.

Decision records are signed with a caller-held HMAC key and retained in a local append-only SQLite event chain. History verification checks each decision signature, signer identity, unique decision ID, per-signer monotonic sequence, record binding, and event-chain continuity. Decision keys are never persisted or exported. The record is an auditable policy result, not a runtime authorization token; retention does not activate keys, grant external access, or bypass the human approval boundary. HMAC is shared-secret evidence, not asymmetric non-repudiation or proof of real-world identity. No network, worker, import, restore, or runtime activation is introduced. Runtime NO-GO remains unchanged.


### CONNECT-141 — Retained trust-evidence snapshots and offline decision replay

Decision retention now stores a canonical evidence snapshot beside each signed decision: the portable receipt export, ordered rotation certificates, revocation certificates, trusted initial key identifier, and expected package signer identifier. The snapshot contains evidence and public identifiers only; caller-held HMAC keys are never persisted. Existing decision databases are upgraded additively with a nullable evidence column, so historical rows remain readable but are explicitly non-replayable when no snapshot exists.

Added an offline replay operation that loads the retained decision and evidence, verifies the decision signature, checks the caller-designated trusted root and all three evidence digests against the signed record, then re-runs the rotation/revocation-aware receipt verifier using fresh caller-supplied trust keys. Replay compares the newly derived allow/deny result, reason code, and evidence counts with the retained signed decision. Altered evidence, missing trust material, changed trust root, or a replay result that differs from the signed decision fails closed. Replay does not rewrite records or authorize runtime actions. This remains a local evidence audit capability, not immutable storage, asymmetric non-repudiation, or real-world identity proof. Runtime NO-GO and human approval boundaries remain unchanged.


CONNECT-141 also versions the strict anchor-trust policy as `1.0.0` and binds every decision to a SHA-256 digest of its explicit ruleset (package/receipt/checkpoint signature validation, trusted rotation continuity, activation/cutover enforcement, independent revocation validation, and fail-closed handling). Unsupported policy versions are rejected rather than silently interpreted using newer rules. Replay checks the recorded policy version and ruleset digest against the verifier's supported descriptor before re-evaluation. This makes policy drift detectable; it does not claim that an old decision automatically remains valid under a future policy.


### CONNECT-142 — Portable signed decision-history export and trusted-prefix verification

Added a bounded portable export for the complete retained trust-decision history. Export first verifies the local decision signatures and append-only event chain, rejects legacy decision rows without replay evidence, then packages each signed decision with its retained evidence snapshot and event-chain links. The package binds the ordered record count and history head and is signed with a caller-held package HMAC key; export never includes signing keys.

The detached verifier validates package identity, digest and signature, every decision signature, evidence-envelope shape, receipt/rotation/revocation evidence digests, per-signer sequence monotonicity, unique decision identifiers, event-chain links, and the final head hash. The progression verifier independently verifies both packages, rejects rollback, and requires the candidate to preserve the complete trusted record prefix byte-for-byte at the decoded record level. The export limit is bounded and cannot silently truncate a history.

This is portable integrity evidence under caller-trusted shared HMAC keys, not asymmetric non-repudiation, immutable storage, or real-world identity proof. It does not execute policy actions, activate trust keys, or alter the runtime approval boundary. Runtime NO-GO remains unchanged.


### CONNECT-143 — Decision Evidence Retention Governance & Lifecycle Controls

Added a separate append-only retention-directive ledger for signed trust decisions. A caller-held lifecycle authority key signs each directive; the record binds the target decision, directive ID, action, actor key ID and monotonic actor sequence, issue timestamp, reason code, and (for a retain action) a timezone-qualified retention deadline. SQLite stores only signed directive evidence and its hash-chain links; it never stores the signing key.

Supported actions are `retain`, `hold`, and `release`. Retention deadlines cannot be shortened by a later directive. A legal hold cannot be duplicated, and a release requires an active hold. The offline history verifier checks directive signatures, actor identity/sequence, unique IDs, and the complete append-only event chain. The status evaluator distinguishes unclassified, retained, legal-hold, and retention-expired records, and reports expiry eligibility without deleting anything.

This milestone deliberately introduces no purge, compaction, automatic deletion, or evidence mutation. Expiry eligibility is a governance signal only; any future destruction process would require a separately approved policy, authorization boundary, and independently auditable workflow. The controls do not activate runtime authorization or change the existing Runtime NO-GO boundary.


### CONNECT-144 — Portable Retention Evidence Export & Independent Verification

Added a bounded portable export for the complete signed decision-retention directive ledger. Export verifies the retained directive signatures and local append-only hash chain before packaging the event envelopes, previous-hash links, ordered count, and ledger head. The package is authenticated with a caller-held HMAC package key and explicit package key ID. Neither actor keys nor package keys are serialized.

The detached verifier checks package shape, expected package-key identity, package digest and signature, each directive signature using caller-supplied actor-key mappings, per-actor sequence monotonicity, directive uniqueness, event-chain continuity, and the final head hash. A progression verifier validates both trusted and candidate exports, rejects rollback, and requires the candidate to preserve the complete trusted event prefix before accepting append-only extension. Export limits are bounded and reject truncation.

This is offline integrity evidence under caller-trusted shared HMAC keys, not asymmetric non-repudiation or immutable external storage. It does not import or restore history, alter retention directives, purge evidence, or activate runtime authorization. Expiry remains an eligibility signal only; Runtime NO-GO and human approval boundaries are unchanged.

### CONNECT-145 — Detached retention-status evaluation from portable evidence

Added a read-only retention-status evaluator that consumes the CONNECT-144 portable retention export directly. It first verifies the package signature, package identity, every signed directive, actor sequence, and complete event hash chain using caller-supplied trust keys; only then does it evaluate one decision's status at a timezone-qualified caller-supplied instant.

The evaluator applies only directives issued at or before the requested evaluation instant, preserving the signed ledger order. It reports unclassified, retained, legal-hold, or retention-expired status and explicitly reports that no destructive purge occurred. It does not need access to the originating SQLite database and does not mutate, import, restore, delete, or activate anything. Missing/invalid trust material or malformed timestamps fail closed. Runtime NO-GO and human approval boundaries remain unchanged.



### CONNECT-146 — Retention-aware Replay with Cross-bound Portable Evidence

Added a read-only replay operation that composes the signed portable decision-history package with the independently signed portable retention-event package. It verifies both package signatures and complete ledgers, requires the requested decision to appear exactly once in the signed decision history, and rejects any retention directive whose target is absent from that signed decision set.

Before replay, the operation compares the local retained decision and evidence snapshot byte-canonically (canonical JSON) with the selected signed portable record. It then replays the trust decision using fresh caller-held trust keys and evaluates retention status at the caller-supplied timezone-qualified instant from the portable retention package. The result reports replay outcome and retention status separately; legal hold or expiry does not silently rewrite the historical decision or grant runtime authority.

This operation is an audit/replay composition only. It does not purge, restore, import, mutate retention history, or activate runtime authorization. HMAC trust remains shared-secret evidence, not asymmetric non-repudiation. Runtime NO-GO and human approval boundaries remain unchanged.

### CONNECT-146 — Retention directive temporal consistency

Hardened the retention ledger so directives for the same decision cannot be appended with an issued-at timestamp earlier than that decision's previous directive. The append path checks this before inserting, and the detached history verifier independently enforces the same per-decision non-decreasing timestamp rule in addition to actor sequence and hash-chain checks.

This closes a temporal backdating gap in CONNECT-145's as-of evaluator: a later appended directive can no longer claim an earlier issue time and silently rewrite a previously evaluated historical state. The as-of evaluator continues to include only directives issued at or before the requested instant. This is timestamp consistency under caller-trusted signed directives, not trusted time-stamping or proof of wall-clock truth. Runtime NO-GO, no-purge behavior, and human approval boundaries remain unchanged.



### CONNECT-147 — Versioned Retention Policy & Deterministic Historical Evaluation

Introduced the explicitly versioned `parmar-decision-retention` policy descriptor (version `1.0.0`). Portable retention-status evaluation now binds its result to the policy identifier, version, and SHA-256 digest of the canonical ruleset. Unsupported versions fail closed rather than silently inheriting current behavior. Retention-aware decision replay propagates the selected retention-policy version and returns the same policy binding alongside the replay and retention outcomes.

The v1.0.0 rules require full signed-history verification, apply only directives issued at or before the requested timezone-qualified instant, preserve signed ledger order, keep active legal holds from becoming expiry-eligible, require a prior hold before release, and treat expiry strictly as an eligibility signal (never an automatic purge). This is deterministic policy identification for the currently supported ruleset, not a claim that old records carry a separately signed policy snapshot or that timestamps prove trusted wall-clock time.

During verification hardening, corrected the retention-history verifier's per-decision chronology accumulator initialization so signed history validation can enforce non-decreasing directive timestamps without an uninitialized-state failure. Regression coverage exercises portable policy binding and rejection of unsupported versions. No deletion, import, restore, runtime activation, or policy-based automatic action was added; Runtime NO-GO and human approval boundaries remain unchanged.


### CONNECT-148 — Independent Retention Policy Binding Verification

Added a detached verifier for the policy binding returned by portable retention evaluation and retention-aware replay. Auditors can verify the policy ID, supported version, and canonical ruleset SHA-256 against the locally trusted policy descriptor, and optionally pin expected policy ID, version, and digest. A modified digest, unsupported version, or mismatch with caller-pinned expectations fails closed. This lets an offline reviewer independently validate which supported ruleset produced a retention status instead of trusting the status fields alone.

The verifier is deliberately not a policy migration engine. Only policy version `1.0.0` is currently supported; it does not relabel old decisions, invent historical policy snapshots, or silently upgrade evidence. Cross-version migration remains blocked until a separately reviewed successor descriptor and explicit migration rules exist. No database mutation, deletion, import, restore, network access, or runtime activation was added. Runtime NO-GO and human approval boundaries remain unchanged.


### CONNECT-149 — End-to-end Decision, Retention & Policy Evidence Consistency Audit

Hardened the portable retention-aware decision replay so it does not merely return policy metadata: it independently re-verifies the returned policy binding against the trusted v1.0.0 descriptor, pins the expected policy identity/version, and cross-checks the retention evaluation's history head against the already verified portable retention package head. Any mismatch fails closed before a verified replay result is returned. Regression coverage checks the independently verified end-to-end policy binding and rejects unsupported policy versions through the full replay entry point.

The composed audit now has three separately verified evidence layers: signed decision-history package and retained evidence snapshot; signed retention-directive package and append-only event chain; and the retention-policy identifier/version/ruleset digest. It still relies on caller-held HMAC keys and the caller-designated trust roots, so this is not asymmetric non-repudiation, trusted timestamping, or proof of real-world identity. The audit is read-only: no deletion, import, restore, runtime activation, or automatic enforcement. Runtime NO-GO and human approval boundaries remain unchanged.


### CONNECT-150 — Protocol Foundation Closure & Acceptance Handoff

The CONNECT-131 through CONNECT-150 evidence-governance milestone series is now implemented on `parmar/connect-protocol-foundation`. The completed scope includes portable signed decision evidence, retention directives and portable retention history, offline decision replay, versioned retention-policy identification, detached policy-binding verification, and end-to-end decision/retention/policy consistency checks. The final regression addition rejects malformed policy-binding envelopes (null and unexpected fields) as well as altered digests and unsupported policy versions.

**Acceptance boundary:** this milestone closes the offline evidence and audit foundation only. It does not certify a production-ready universal AI-client connector, an active MCP session, external identity proof, immutable external storage, trusted timestamping, or non-repudiation. HMAC remains caller-managed shared-secret authentication. A copied invitation URL alone cannot connect an AI client; the client must implement a compatible integration and the user must explicitly approve the request and its scopes. Provider-specific compatibility and live connection behavior require separate integration and acceptance work.

**Security gates remain:** no secret keys are stored/exported; no automatic deletion or purge; no import/restore; no background worker or external anchor service; no runtime activation; no silent provider fallback or paid fallback. Authenticated chat and protected runtime operations remain blocked by the existing Runtime NO-GO gate pending the separately required shared atomic fence and governance approvals. Human review remains mandatory. This closure is not authorization to merge, deploy, or enable production runtime behavior.

**Final verification status:** source and regression changes are committed to the feature branch. GitHub Actions acceptance workflows must complete successfully against the final commit before this series can be called CI-verified. Queued or pending workflows are not passing evidence. No merge to `main` or deployment is performed by this milestone.
