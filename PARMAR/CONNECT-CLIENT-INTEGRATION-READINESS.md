# PARMAR CONNECT client-integration readiness audit

Status: post-foundation engineering audit; no client integration is enabled.

Audited branch: `parmar/connect-protocol-foundation`
Audited HEAD: `1ad0ff6b830dd9773e16b59e01fb9f7e6b6635fc`

## Executive finding

The repository contains substantial offline protocol, invitation, consent, OAuth, MCP, HTTPS-host, and audit primitives. It does **not** yet provide an end-to-end external AI-client connection. A copied invitation URL does not create a connection, and no vendor/client is currently evidenced as verified.

The current state is best described as **owner-side invitation and consent UI plus unmounted external protocol building blocks**, not a production-ready universal connector.

## Verified implementation map

| Area | Current repository evidence | Readiness |
|---|---|---|
| Owner invitation creation | `web_routes.py` creates one-time invitations in `SQLiteInvitationRegistry`; owner routes are reached through the authenticated PARMAR browser-session/CSRF pipeline in `futuristic_app.py`. | Implemented for owner-side local route |
| Share-link handling | `invitation_links.py` puts the bearer secret in the URL fragment, not path/query. | Implemented; client must explicitly extract fragment |
| Owner inbox and consent | `web_routes.py` exposes pending requests and accept/reject decisions; dashboard renders the inbox. | Owner-side UI path exists |
| External client identity | `client_auth.py` defines a direct TLS peer-certificate resolver and static fingerprint registry. | Primitive only; no deployment identity registry or live client verified |
| Client redemption | `web_routes.py` contains a redemption handler contract requiring a trusted `VerifiedClientIdentity`. | **Not reachable from the current host dispatch** |
| OAuth | Validation, code storage, token service, discovery metadata, and HTTP handlers exist. | Building blocks; no production endpoint activation |
| MCP | Read-only capability/status tools and a stateless Streamable HTTP adapter exist. | Protocol core only; no live authenticated client session |
| Dedicated HTTPS host | `ConnectHTTPSHost` can serve one bounded request per accepted TLS socket. | Opt-in primitive; no listener is started or mounted by PARMAR |
| Client compatibility | `compatibility.py` accepts only evidence-backed verified descriptors. | Registry contract only; no vendor/client is verified by default |
| Notifications | Owner dashboard refreshes the inbox through authenticated reads. | No push notification delivery |
| Runtime authority | Approval records are consent evidence; Runtime NO-GO remains. | No runtime activation |

## Concrete integration blockers

### 1. Redemption handler is not connected to a reachable route

`futuristic_app.py` dispatches CONNECT browser POST requests only for invitation creation and request/invitation subpaths. It does not route `/api/connect/redemptions` into `handle_connect_post`. The redemption branch inside `web_routes.py` therefore remains unreachable through the current browser host.

This is intentional from a trust perspective: the browser-session/CSRF path must not be reused as external-client authentication. The missing work is a separate external redemption endpoint that accepts only a server-verified client identity and never accepts client ID/name from JSON.

### 2. The external protocol adapter deliberately omits redemption

`ConnectExternalHTTPAdapter` dispatches discovery documents, OAuth authorization/token requests, and MCP POSTs. It explicitly does not dispatch invitation redemption. A future endpoint must be separately injected and must use the direct authenticated transport context, not browser cookies, forwarded certificate headers, or request-body identity.

### 3. No user-facing invitation landing/redeem flow exists on the external host

The generated invitation secret is in the URL fragment. Fragments are not sent to the server automatically. A compatible client integration must extract the fragment and submit the invitation ID, secret, and requested scopes through the separately authenticated redemption flow. Opening or pasting the URL alone is not sufficient.

### 4. mTLS identity is a primitive, not a deployed trust configuration

The resolver requires a direct server-side TLS socket, a TLS 1.2/1.3 peer certificate, `CERT_REQUIRED`, and a registered certificate fingerprint. The repository does not thereby establish a production client CA, certificate issuance/rotation process, vendor identity, or a running listener.

### 5. OAuth approval is not an active MCP connection

The owner approval record can authorize a bounded scope and an authorization-code flow can be built from it. That approval record alone is not a live credential, authenticated MCP session, or permission to execute PARMAR runtime actions. Tool access remains read-only discovery/status under the current scope.

## Safe implementation order

1. **External redemption contract:** add a dedicated, unmounted handler with strict JSON schema, invitation-ID/token binding, one-time transactional consumption, direct transport identity injection, and generic failure responses. Do not add browser-cookie or forwarded-identity fallback.
2. **Host wiring tests:** prove the dedicated HTTPS host passes the actual TLS connection only to the mTLS resolver, rejects absent/unregistered certificates, and never routes redemption through owner-session context.
3. **Invitation lifecycle integration tests:** create link → extract fragment → redeem once → owner inbox sees request → owner approves/rejects → replay fails. Keep notification status explicitly `not_configured`.
4. **OAuth/MCP conformance:** test discovery, authorization code, PKCE, token expiry/replay/revocation, and read-only MCP calls through the composed adapter using test certificates and caller-owned keys.
5. **Per-client verification:** test one named client/version end-to-end. Only then add an evidence-backed `verified` compatibility descriptor. Repeat separately for each client; do not infer compatibility across ChatGPT, Claude, Gemini, or other products.
6. **Independent security and governance review:** review TLS/CA operations, OAuth threat model, secret handling, rate limiting, audit retention, monitoring, and account authorization before any production listener or runtime activation.

## Acceptance criteria for a real client connection

- A supported client can extract the invitation fragment and redeem it over the dedicated HTTPS endpoint.
- Client identity is cryptographically verified by server-side middleware and bound to a registered client.
- Invitation is single-use, expires, and is transactionally bound to its identifier and secret digest.
- The owner receives a pending request and explicitly approves a least-privilege scope subset.
- OAuth authorization and PKCE bind the approved owner, client, redirect URI, and scopes.
- A bearer token is validated server-side and produces an authorization context that cannot be supplied by the client.
- MCP discovery and read-only tool calls succeed through the dedicated host.
- Replays, expired credentials, revoked credentials, unregistered clients, scope escalation, and missing owner consent fail closed.
- A tested client/version has reproducible evidence before being marked compatible.

## Preserved constraints

- No universal client-compatibility claim.
- No automatic connection from copying or opening a URL.
- No API-key scraping, cookie/session reuse, private provider endpoints, or subscription circumvention.
- No paid fallback or silent provider routing; preserve Gemini-only Chats and the ₹0/no-paid-fallback policy.
- No background notification service is claimed.
- No listener, OAuth endpoint, or MCP runtime is activated by this audit.
- Runtime NO-GO and human approval boundaries remain unchanged.
- No secrets are stored in this document.
- No merge to `main` or deployment.
