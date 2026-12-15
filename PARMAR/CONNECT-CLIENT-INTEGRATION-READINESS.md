# PARMAR CONNECT client-integration readiness audit

Status: post-foundation implementation; external redemption route and an opt-in CIMD-to-OAuth client resolver exist on the feature branch. No production client integration is enabled or vendor-verified.

Audited baseline: CONNECT-150 closure at `1ad0ff6b830dd9773e16b59e01fb9f7e6b6635fc`
Implementation update: verified redemption adapter + HTTPS host context wiring, SSRF-resistant CIMD metadata fetch/validation/cache, and opt-in OAuth client resolution on the same feature branch. CIMD remains unadvertised and disabled by default.

## Executive finding

The repository now has an external invitation-redemption endpoint in `ConnectExternalHTTPAdapter`. When explicitly configured with a `SQLiteInvitationRegistry` and a trusted client-identity resolver, it accepts strict JSON redemption requests and derives the client identity only from a server-supplied transport context. `ConnectHTTPSHost` passes its direct TLS socket to the adapter; the owner browser-session resolver is not used for redemption.

This closes the previously identified missing route/adapter wiring at the code level. It does **not** establish a deployed mTLS trust configuration, mount or start a listener, provide a browser/client landing experience, or prove any external AI client compatible.

The accurate state is **opt-in external redemption capability with host wiring and regression coverage**, not a production-ready universal connector.

## Implementation update

- Added `POST /api/connect/redemptions` to the isolated external adapter. The route respects the issuer path prefix.
- Redemption requires exactly `invitation_id`, `invitation_token`, and `requested_scopes`; duplicate JSON members, unknown fields, duplicate scopes, malformed identifiers/tokens, non-JSON content, and oversized bodies fail closed.
- Client identity is obtained only by invoking the injected resolver with the direct connection context supplied by the HTTPS host. No client identity fields, browser cookies, or forwarded certificate headers are accepted.
- The registry binds invitation ID and token digest, enforces expiry and allowed scopes, and consumes the invitation transactionally once.
- The response creates a pending owner-inbox request. It explicitly reports `notification_delivery: not_configured`; no push notification is claimed.
- HTTPS host passes its TLS socket as a separate connection context. It does not pass owner browser-session context to redemption.
- Regression tests cover successful adapter redemption, owner inbox visibility, missing configuration, untrusted identity, malformed/duplicate JSON fields, wrong content type, replay, scope escalation, issuer path prefixes, and HTTPS-host socket forwarding.
- Added a real TLS client-certificate integration test using a generated test CA: the server requires a client certificate, verifies the chain, resolves the registered certificate fingerprint, extracts the token from the invitation URL fragment, redeems it, verifies owner approval, and rejects replay. Negative host tests reject absent and untrusted certificates; registry unit tests cover unregistered fingerprints. A separate real-HTTPS-host test now composes owner-approved OAuth authorization, PKCE code exchange, bearer-authenticated read-only MCP tool calls, and owner token-family revocation. This is test coverage only; no production CA or listener is configured.

## Verified implementation map

| Area | Current repository evidence | Readiness |
|---|---|---|
| Owner invitation creation | `web_routes.py` creates one-time invitations through `SQLiteInvitationRegistry`; owner routes use the authenticated PARMAR browser-session/CSRF pipeline. | Owner-side route implemented |
| Share-link handling | `invitation_links.py` stores the bearer secret in the URL fragment, not path/query. | Implemented; a compatible client must explicitly extract the fragment |
| Owner inbox and consent | `web_routes.py` exposes pending requests and accept/reject decisions; dashboard renders the inbox. | Owner-side flow implemented |
| External redemption | `ConnectExternalHTTPAdapter` exposes opt-in `POST /api/connect/redemptions` when registry and resolver are injected. | Implemented; not enabled by default |
| External client identity | `client_auth.py` defines direct TLS peer-certificate verification and a static fingerprint registry. | Resolver primitive; no production CA/registration operations configured |
| HTTPS host | `ConnectHTTPSHost` forwards the direct TLS socket to the adapter and remains explicitly opt-in. | Host wiring implemented; no listener is started or mounted by PARMAR |
| OAuth | Validation, code storage, token service, discovery metadata, HTTP handlers, and opt-in CIMD resolver exist. | Protocol building blocks; CIMD is disabled by default; no production endpoint activation |
| MCP | Read-only capability/status tools and a stateless Streamable HTTP adapter exist. | Protocol core; no live external client session verified |
| Client compatibility | `compatibility.py` accepts only evidence-backed verified descriptors. | No vendor/client is verified by default |
| Notifications | Owner dashboard refreshes the inbox through authenticated reads. | No push notification delivery |
| Runtime authority | Approval records are consent evidence; Runtime NO-GO remains. | No runtime activation |

## Remaining integration blockers

### 1. Production transport identity and trust provisioning

The HTTPS-host integration test now exercises a real TLS client-certificate handshake against a generated test CA and the production `MutualTLSClientIdentityResolver`. It proves the test certificate chain and registered fingerprint are checked in the test environment. It does **not** establish a production client CA, certificate issuance/rotation/revocation operations, vendor identity, or deployed mTLS configuration. The resolver requires a direct server-side TLS socket, TLS 1.2/1.3, `CERT_REQUIRED`, a verified peer certificate, and a registered certificate fingerprint.

Still required: deliberate client CA trust configuration, certificate issuance/rotation/revocation operations, fingerprint registration, secure deployment configuration, and a real certificate-authenticated integration test. No forwarded-header identity mode may be added as a fallback.

### 2. Client-side invitation redemption experience

The invitation secret is placed in the URL fragment. Fragments are not sent to the server automatically. A compatible client integration must extract `parmar-connect-token` from the fragment and submit the invitation ID, secret, and requested scopes to the redemption endpoint. Opening or pasting the URL alone is not sufficient.

No client-specific landing page, browser helper, or supported AI-client flow is claimed yet.

### 3. Dedicated host deployment and lifecycle

`ConnectHTTPSHost` is an opt-in, single-request host component. It does not create or bind a listener and is not started by PARMAR application startup. Deployment still needs an explicitly authorized embedding process, TLS configuration, listener lifecycle, rate limiting, operational monitoring, and security review. This implementation has not enabled any network listener.

### 4. OAuth and MCP end-to-end composition

The owner approval record is not itself a live credential or authenticated MCP session. The composed HTTPS-host test covers owner-approved authorization, PKCE, token exchange, bearer-authenticated read-only MCP tool calls, and owner token-family revocation. The existing lower-level test suite separately covers authorization-code single-use/replay and expiry, access-token exact-expiry rejection, refresh-token rotation/reuse (including family-wide revocation), refresh-family expiry, and consent revocation of derived credentials.

The HTTPS-host composition test now exercises wrong-client and wrong-resource token requests, authorization-code replay, missing bearer credentials, expired bearer credentials, owner-revoked bearer credentials, refresh-token rotation, and refresh-token replay with successor-family invalidation through the host router. Scope-denial behavior remains covered at the MCP protocol-core layer by a dedicated test using a verified context without the required read scope; the host integration test does not yet mint a separate wrong-scope token family. The CONNECT protocol workflow passed on feature-branch commit `6d03321ba0943bcc94806e9d365b97651b8ad7c6`, including the HTTPS-host test suite. Visual acceptance, JavaScript, and Mobile Home workflows for that commit are still pending. Runtime actions remain outside this scope.

### 5. Per-client compatibility verification

No compatibility is inferred across ChatGPT, Claude, Gemini, or other products. Each client and version needs a documented supported integration mechanism and reproducible end-to-end test. Only then may an evidence-backed `verified` compatibility descriptor be added.

### Official-protocol preflight (documentation review, not an integration test)

| Client | Officially documented connection path | PARMAR gap | Current claim |
|---|---|---|---|
| ChatGPT | Custom remote MCP server; streaming HTTP; OAuth; documented CIMD/DCR client-registration choices. See [OpenAI custom MCP server guide](https://developers.openai.com/api/docs/guides/custom-mcp-server). | PARMAR currently supports only pre-registered public OAuth clients; its authorization-server metadata deliberately omits a registration endpoint. No ChatGPT CIMD/DCR client registration has been implemented or tested, and no public production host is deployed. | Unverified |
| Claude | Custom remote MCP connector over remote MCP; OAuth client identity can use Claude's published identity, DCR, or a pre-registered client. Remote endpoint must be publicly reachable over HTTPS port 443. See [Claude remote MCP connector guide](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp). | PARMAR has no deployed public HTTPS host, production trust configuration, or Claude-specific OAuth client-registration flow/redirect registration. | Unverified |

A regression test explicitly keeps the named ChatGPT and Claude descriptors unverified until vendor-specific end-to-end evidence exists. The official documentation review above is not evidence that either vendor has connected successfully to PARMAR.


No compatibility is inferred across ChatGPT, Claude, Gemini, or other products. Each client and version needs a documented supported integration mechanism and reproducible end-to-end test. Only then may an evidence-backed `verified` compatibility descriptor be added.

## MCP authorization specification delta (2026-07-28)

The current MCP authorization specification changes the registration priority: pre-registration first, Client ID Metadata Documents (CIMD) for new client/server relationships, and Dynamic Client Registration (DCR) only as a backward-compatibility fallback. DCR is deprecated for new implementations in this specification revision. See the [MCP authorization tutorial](https://github.com/modelcontextprotocol/modelcontextprotocol/blob/main/docs/docs/2026-07-28/tutorials/security/authorization.mdx) and [authorization specification](https://github.com/modelcontextprotocol/modelcontextprotocol/blob/main/docs/specification/2026-07-28/basic/authorization/index.mdx).

This changes the next integration target. PARMAR must not add or advertise DCR merely to make the older integration path appear complete. CIMD is the standards-aligned candidate, but it is **not implemented**.

### Concrete conformance gaps found in the current branch

| Requirement / capability | Current code evidence | Status |
|---|---|---|
| Authorization request resource binding | Authorization request validation requires an HTTPS `resource`; the authorization HTTP handler now additionally compares it to the exact host-configured protected-resource identifier before issuing a code. Code exchange and token resolution independently enforce the same resource. | Implemented; regression-tested |
| Authorization response issuer identification | Authorization redirect returns `code`, `state`, and the configured issuer as RFC 9207 `iss`; the authorization-server metadata advertises `authorization_response_iss_parameter_supported: true`. | Implemented; regression-tested |
| Discovery: CIMD support | Authorization-server metadata does not publish `client_id_metadata_document_supported`. | Not implemented; correctly not advertised |
| Discovery: issuer response parameter | Metadata publishes `authorization_response_iss_parameter_supported: true`, matching the actual authorization response. | Implemented; regression-tested |
| CIMD client metadata resolution | Static pre-registered client allowlist only; no HTTPS metadata-document fetch, validation, or cache. | Not implemented |
| DCR | No registration endpoint; metadata omits `registration_endpoint`. | Not implemented and not selected for new development |

The MCP 2026-07-28 security guidance also requires resource-indicator audience binding, HTTPS authorization-server endpoints, exact redirect matching, PKCE S256, and careful SSRF defenses if the authorization server fetches client metadata. See [MCP authorization security considerations](https://github.com/modelcontextprotocol/modelcontextprotocol/blob/main/docs/specification/2026-07-28/basic/authorization/security-considerations.mdx).

### CIMD security boundary implemented; operational controls still required

- Treat a client metadata URL as untrusted input; do not fetch it until a dedicated SSRF-resistant fetcher is designed and tested.
- Require HTTPS and strict URL parsing; reject userinfo, fragments, malformed ports, unsupported schemes, and ambiguous encodings.
- Resolve and validate destination addresses against loopback, private, link-local, multicast, reserved, and other non-public ranges; defend against DNS rebinding by binding validation to the actual connection destination.
- Do not follow redirects by default; if a future standards requirement makes redirects necessary, revalidate every hop and destination.
- Enforce response byte limits, connection/read timeouts, JSON content validation, duplicate-member rejection, bounded metadata fields, and bounded cache lifetimes.
- Validate the document's client identity and redirect URI set; continue exact redirect URI matching at authorization time.
- Do not fetch or render optional client-supplied logo, policy, terms, or website URLs as part of registration.
- Keep client identity distinct from owner consent: CIMD identifies a client; it does not grant scopes, approve an owner request, or bypass PARMAR's invitation and consent flow.
- Keep the existing immutable static registry path working until CIMD has dedicated tests and explicit compatibility evidence.

No CIMD support flag, registration endpoint, or new client compatibility claim should be added until the corresponding behavior is implemented and independently tested.

## Next safe implementation order

1. Design CIMD behind an opt-in, unmounted adapter only after the SSRF-resistant metadata-fetch boundary, strict document validation, cache policy, and abuse controls have dedicated threat-model review and tests. Do not advertise CIMD until it is operational.
2. Keep DCR disabled for new development unless a named legacy client demonstrably requires it; if ever added, treat it as a separately reviewed compatibility fallback, not the default registration mechanism.
3. Identify one named client and version, verify its official supported MCP/OAuth connection mechanism, then build a reproducible end-to-end compatibility test before adding any verified descriptor.
4. Complete independent TLS/CA, OAuth, secret-handling, rate-limit, audit-retention, monitoring, and account-authorization review before any production listener or runtime activation.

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
- No listener, OAuth endpoint, or MCP runtime is activated by this implementation.
- Runtime NO-GO and human approval boundaries remain unchanged.
- No secrets are stored in this document.
- No merge to `main` or deployment.
