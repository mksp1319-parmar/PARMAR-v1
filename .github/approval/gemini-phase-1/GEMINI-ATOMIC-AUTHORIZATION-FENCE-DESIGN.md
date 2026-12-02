# PARMAR Gemini Enablement — Atomic Authorization Fence Design

**Phase:** 1 — governance and security design only
**Status:** Proposed design for independent review; not implemented or approved
**Capability:** One PARMAR-mediated Gemini text-generation request using the
existing `GeminiChatProvider` and exact model `gemini-3.5-flash-lite`.

## 1. Decision statement and current boundary

This design proposes security properties and a candidate architecture. It
does not select a production store/topology, implement a fence, authorize
provider calls, or change any runtime configuration. The authenticated chat
NO-GO in `PARMAR/safety/runtime_no_go.py` remains unconditional until a
supported implementation has passed the acceptance gates and an independent
Security review.

The current code keeps identity, session, approval, conversation, and other
state behind distinct repository/store interfaces and environment-selected
SQLite paths. The current repositories do not demonstrate one shared
transaction/unit-of-work that serializes current authorization, revocation,
approval consumption, and actual external dispatch. Existing execution-check
callbacks are not an authorization boundary: direct in-process callers can
supply their own callable. Therefore the proposed fence is **not currently
available** and the runtime remains NO-GO.

The current provider path and eligibility checks are separate from protected
chat authorization. Static Gemini free-policy metadata is not evidence of a
configured project's billing tier or quota. Local Demo stays a deterministic
non-AI mode and is not fallback.

### Existing configuration gates (informational; unchanged)

- `PARMAR_EXTERNAL_CHAT_ENABLED` — master external-chat switch; remains
  disabled.
- `PARMAR_EXTERNAL_CHAT_ALLOWED_PROVIDERS` — future reviewed allow-list is
  Gemini only.
- `PARMAR_EXTERNAL_CHAT_ALLOWED_CAPABILITIES` — future scope is
  `text_generation` only.
- `PARMAR_EXTERNAL_CHAT_ALLOW_SINGLE_PROVIDER` — single-provider gate; remains
  disabled.
- `PARMAR_CHAT_PROVIDER` — server-side selected provider; current default is
  `local-demo`.
- `PARMAR_GEMINI_MODEL` — exact allow-listed model is
  `gemini-3.5-flash-lite`.
- `GEMINI_API_KEY` — server-only secret; never put its value in documents,
  logs, browser traffic, or review evidence.
- `PARMAR_GEMINI_ENDPOINT` — optional endpoint override; none is approved in
  this phase.
- `PARMAR_VERIFIED_MULTI_MODEL_EXTERNAL_ENABLED` — must remain unset/false.

## 2. Security invariants

The implementation must prove all invariants below for the exact supported
deployment topology. If any cannot be enforced or tested, the operation stays
NO-GO.

1. **Trusted request binding:** authorization is derived from server-resolved
   identity/session/profile and current server policy, never caller-selected
   identity, provider, model, approval result, version, or Python callback.
2. **Purpose and data binding:** authorization is for one bounded text
   generation purpose and one exact provider/model/capability, with explicit
   external-data disclosure consent and a minimized data scope.
3. **Approval binding:** required human approvals are immutable, one-time,
   current, and bound to the exact request, principal, session/profile epoch,
   purpose, provider/model, data scope, policy version, and expiry. A generic
   "approved chat" or old approval does not authorize new or changed content.
4. **Revocation ordering:** dispatch and effective revocation have one
   authoritative linearization order. A revocation that commits first denies
   dispatch. A dispatch start that linearizes first is an already-started
   request; revocation waits for that start section to complete, then prevents
   all later starts. A response already in flight cannot be recalled by PARMAR.
5. **No post-revocation dispatch:** after revocation becomes effective, the
   trusted executor must start zero new Gemini calls. If the business/security
   requirement instead means Google must not process any already-started
   request after the user's revocation, that guarantee cannot be assumed
   without a verified provider cancellation/termination contract; keep NO-GO
   if that stronger meaning is required.
6. **Freshness and monotonic fencing:** every irreversible local effect and
   external egress start is checked by the actual host-owned executor against
   the latest durable security version and a monotonically increasing fence.
   Old workers/callbacks/tokens cannot authorize work.
7. **At-most-once dispatch attempt per request:** duplicate/replayed submissions
   map to the same durable request state and do not start a second provider
   call. The design makes no exactly-once claim about Google processing.
8. **Truthful ambiguity:** any failure after possible network handoff with
   unknown acknowledgement is an explicit unknown/ambiguous state. Do not
   automatically retry, switch provider, or claim completion.
9. **Fail-closed recovery:** crash, store/audit unavailability, uncertain
   restore epoch, stale configuration, or unsupported topology blocks provider
   egress and response release.
10. **PARMAR owns safety and release:** provider output is untrusted. PARMAR
    response-safety checks and the authoritative lifecycle/provider/approval/
    response-disposition contract must pass before any output is persisted
    as released or displayed as a generated answer in VOKKI.
11. **No other authority is delegated:** Gemini output cannot create consent,
    grant approval, change risk/permissions, or execute an action.
12. **No hidden fallback or charge:** routing is pinned to Gemini and the
    exact allow-listed model for this capability. No paid model, provider
    switching, multi-model mode, or automatic fallback is allowed.

## 3. Request-bound authorization object

The authorization grant is a server-created, short-lived, single-use record
managed by the trusted fence authority. It is not a bearer token accepted on
its own and is not a client-supplied boolean.

The record binds at minimum:

- opaque request ID and idempotency key scoped to authenticated principal;
- authenticated principal/account ID, active session ID, active profile ID,
  and the authoritative identity/session/profile security epoch(s);
- capability `text_generation`, purpose, and exact operation type;
- fixed provider ID `gemini` and exact model `gemini-3.5-flash-lite`;
- current external-authorization policy/configuration revision and free-policy
  decision revision;
- explicit consent receipt/version covering the exact external data classes
  and recipient (Google Gemini API); consent is current, revocable, and
  purpose-limited;
- minimized context manifest (current prompt, included recent text,
  preferences/system context, optional memory) and a keyed digest or other
  privacy-reviewed binding; do not persist raw prompt/context in fence/audit
  state by default;
- exact approval record ID/scope/version if the policy says a separate human
  approval is required; otherwise explicit `NOT_REQUIRED`, not an implied
  approval;
- creation time, expiry, state, and monotonically allocated fence value.

Before any effect, the server normalizes and validates request scope, computes
the binding, and confirms that client fields cannot override provider/model,
consent, identity, policy, or approval. If content or context changes, it is a
new request and needs new authorization. The current VOKKI UI request choice
is not itself authorization evidence.

### Human approval versus external-data consent

External-provider data-transfer consent and PARMAR human approval are
different decisions. Consent authorizes the scoped disclosure to Google; it
does not authorize a consequential action. An action approval, when required
by PARMAR policy, must bind to the exact action and request and be consumed
once. Gemini text generation alone cannot satisfy, infer, or broaden either
decision. Revocation of consent or approval invalidates every not-yet-started
request bound to it.

## 4. Candidate authority topology and ordering

### Required topology properties

Before implementation, Security and Operations must select and evidence one
supported topology that provides:

- one authoritative transaction/serialization authority for current account,
  session, profile, consent, approval, policy/security epochs, request
  idempotency, monotonic fencing, dispatch state, and local protected effects;
- a host-owned egress executor that alone possesses the Google credential and
  can initiate Gemini requests;
- a cross-process-safe serialization mechanism shared by dispatch start and
  revocation (a process-local mutex, optional callback, or stale cached check
  is insufficient);
- persistence and restore controls that prevent the fence counter or
  revocation epoch from moving backwards or revalidating stale grants;
- fail-closed behavior when any authority, audit sink, lock, storage, or
  topology participant is unavailable.

A single SQLite file name alone does not establish one transaction: separate
repository connections/commits are not automatically atomic. A database-backed
design must prove the deployed SQLite journal mode, filesystem, process count,
write ordering, lock behavior, backup/restore semantics, and migration model.
A different transactional coordinator may be proposed, but requires the same
proof. The current code does not establish which option is supported.

### Dispatch/revocation serialization

The exact dispatch-start linearization point must be defined by the executor
and verified at the boundary where request bytes are handed to the network
stack. Dispatch start and revocation acquire the same authoritative
serialization guard:

- If revocation serializes first, it increments the durable security epoch,
  marks consent/session/request authorization revoked, and commits. Any
  executor presenting an older epoch/fence must be rejected before egress.
- If dispatch start serializes first, the executor atomically verifies the
  current grant and epoch, consumes any one-time approval, records a unique
  dispatch-start state and monotonic fence, and crosses the egress-start
  boundary while holding the serialization guard. Revocation cannot become
  effective before that start boundary is completed; after it does become
  effective, no subsequent request may start.
- A call already started before effective revocation may still be processed
  by Google. PARMAR cannot retract that external processing without a
  verified provider cancellation guarantee. Its response is withheld if the
  request is no longer authorized/current at completion.
- If the supported runtime cannot enforce the guard through the egress-start
  boundary across all workers, it cannot claim the no-post-revocation property
  and remains NO-GO.

This serialization may delay revocation while the egress-start critical
section is reached. It must not hold an unbounded transaction over generation
or wait for the full model response. The transaction/lock design must be
tested under stalled DNS/TLS/connect/write and process crash conditions. If a
crash leaves it unknown whether bytes were sent, recovery records `UNKNOWN`
and never retries automatically.

The user-facing state must distinguish a revocation request that is still
waiting for an already-linearized egress-start section from an effective
revocation. The coordinator must prevent any later dispatch from overtaking
that revocation. An active provider request may continue after effective
revocation; its response is withheld. Do not claim that revocation cancels
Google-side processing already begun.

### Proposed state transitions

```text
RECEIVED
  -> REJECTED                         (invalid, unauthorized, stale, or no consent)
  -> AUTHORIZED                       (all current bindings verified)
  -> DISPATCH_START_COMMITTED         (unique fence and one-time approval consumed)
  -> IN_FLIGHT
  -> RESPONSE_RECEIVED                (provider acknowledgement/response known)
  -> VALIDATING
  -> RELEASED                         (current authorization + response safety pass)
  -> WITHHELD                         (safety fail/review, revoked, stale, or release error)

DISPATCH_START_COMMITTED / IN_FLIGHT
  -> UNKNOWN                          (crash/timeout after possible network handoff)

UNKNOWN
  -> RECONCILED_NOT_SENT              (only with reliable evidence no request was sent)
  -> RECONCILED_RESPONSE_KNOWN        (only with reliable provider/request evidence)
  -> CLOSED_UNKNOWN                   (otherwise; no retry and no generated answer claim)
```

State transitions are monotonic. `RELEASED` is terminal for the exact request;
revocation does not rewrite a previously released response but may revoke
future access according to product/privacy policy. A response arriving after
the request becomes revoked/stale is withheld and not made available to VOKKI.

## 5. End-to-end protocol

### A. Receive and validate (no provider egress)

1. Resolve the session cookie and principal from trusted server state. Reject
   missing, expired, revoked, disabled, mismatched, or unsupported identity.
2. Load current account/session/profile status and epochs from the selected
   authoritative source; do not trust browser claims.
3. Force provider/model server-side to the approved Gemini single-provider
   configuration. Verify exact capability/model/free-policy and that no
   multi-model or fallback route is eligible.
4. Validate request bounds and prompt/context; identify every data class
   proposed for egress and require current, request-scoped external disclosure
   consent. Do not send images or unapproved context.
5. Evaluate PARMAR request safety and approval policy locally. Provider output
   is never used to make this decision. If approval is required, require
   unexpired, unused approval bound to the exact request and context.
6. Verify audit/control state is writable and the selected topology is in its
   approved supported mode. Missing or uncertain evidence means deny.
7. Use the authoritative transaction to create/reserve the idempotent request
   and issue a short-lived request-bound grant with the current security
   epoch. Do not write an approval-consumed success or tell the user dispatch
   is authorized before the transaction commits.

### B. Commit dispatch start and call Gemini

1. The host-owned executor receives the opaque request ID and grant reference;
   it does not accept a provider, model, endpoint, API key, or authorization
   callback from the caller.
2. Immediately before egress, the executor performs a fresh authoritative
   check under the shared dispatch/revocation serialization mechanism:
   principal/session/profile current; consent and approval current; exact
   request binding unchanged; policy/config/model still approved; idempotency
   state still dispatchable; monotonic fence greater than any prior fence;
   audit/control available.
3. Atomically consume the single-use grant/approval and commit a unique
   `DISPATCH_START_COMMITTED` fence. The executor alone then hands the request
   to the Google HTTPS endpoint while ordered against revocation.
4. Send only the scoped text payload through the existing adapter. Keep the
   key server-side. Do not log request/response contents, API key, or sensitive
   exception details.
5. On known pre-egress denial, mark `NOT_SENT` and release no content. On known
   provider error, return an accurate normalized status. On any failure after
   possible handoff, record `UNKNOWN`; do not automatically retry, change
   provider/model, or claim no charge/no processing.

### C. Validate and release

1. Treat Google output as untrusted text; sanitize and apply current bounded
   PARMAR response-safety validation.
2. Re-read authorization/session/consent state after generation. If the
   session was revoked, account disabled, consent withdrawn, approval revoked,
   policy changed, audit unavailable, or response state cannot be committed,
   withhold output.
3. Persist only the minimum response/state needed under the authorized
   transaction and record content-free safety outcome. Do not persist unsafe
   or withheld provider content except where a separately reviewed retention
   requirement explicitly allows it.
4. Release only if provider status is `COMPLETED`, response safety is `PASS`,
   all current state checks pass, and the authoritative VOKKI contract agrees:
   lifecycle `RELEASED`, disposition `RELEASED`, provider `gemini`, and no
   pending/failed approval or enforcement state.
5. VOKKI must render only that released contract. `REVIEW`, `BLOCK`,
   `UNCERTAIN`, `NOT_CHECKED`, provider error, stale state, unknown contract,
   or any contract mismatch means withhold. Never turn Local Demo into an
   external-success fallback.

## 6. Idempotency, replay, and fencing

- Require a server-generated request ID and client idempotency key bound to
  the authenticated principal and session. Reusing the same key with the same
  request binding returns the existing status/result; it never creates another
  provider call.
- Reusing a key with a different prompt/context digest, model, consent, or
  purpose is a conflict and is rejected without egress.
- Store a durable monotonic fence sequence in the authoritative coordinator.
  The executor checks the latest sequence and request state at the effect
  boundary; a stale queued job cannot call Gemini.
- Fences cannot reset on process restart, failover, backup restore, or
  migration. Recovery must advance a durable deployment/restore epoch or
  prove the sequence remains monotonic. If this cannot be proven, invalidate
  outstanding grants and keep dispatch disabled.
- An approval, consent receipt, fence, or request identifier is not reusable
  after consumption, expiry, revocation, context change, or policy-version
  change.
- Provider-side exactly-once behavior is not assumed. PARMAR's idempotency
  guarantees at most one initiation per request ID; an ambiguous external
  acknowledgement is never automatically repeated.

## 7. Crash recovery and ambiguous acknowledgements

Recovery examines durable state only; it does not infer a provider outcome
from an exception, missing local response, or browser disconnect.

| Crash/failure boundary | Durable state and recovery |
|---|---|
| Before request/grant transaction commit | No authorization exists. Retry must be a new request and revalidate all policy/consent. |
| After authorization commit, before dispatch-start commit | Grant is short-lived. Recovery revalidates current state; stale/expired grants are rejected and never sent. |
| During dispatch-start transaction | Atomic rollback means no dispatch permit; if commit outcome cannot be proven, treat as `UNKNOWN` and block duplicate dispatch. |
| After dispatch-start commit, before known network handoff | Cannot distinguish safely from a handoff after crash unless executor proves `NOT_SENT`; otherwise `UNKNOWN`, no auto retry. |
| During connect/write/response wait | `UNKNOWN` unless provider response/request identity establishes the result. Do not retry. |
| Response received, before local result commit | Reconcile only from authenticated durable evidence held by the executor; otherwise `UNKNOWN`. Do not issue another request. |
| Safety validation or release transaction fails | Withhold; never display a success-shaped response. Re-run local validation only on the same known response if safely retained and still authorized. |
| Revocation/account disable during in-flight generation | Mark future dispatch denied; when response arrives, revalidate and withhold. Existing request may still have been processed by Google. |
| Restore from backup or failover | Quiesce all old executors, validate store integrity/version, advance restore epoch or prove fence continuity, invalidate old grants, reconcile `IN_FLIGHT` as `UNKNOWN`; otherwise remain NO-GO. |

An ambiguous external acknowledgement is a user-visible unresolved provider
status. It is not a retry invitation. A later manual retry is a new request,
requires fresh consent/authorization, and is allowed only after Operations can
establish that the prior request was not sent, or after the user knowingly
accepts possible duplicate external processing and an independent policy
explicitly permits it. The default proposed policy is no retry while
acknowledgement remains ambiguous.

## 8. Required security test matrix

Each test must assert the security property and side-effect count/state, not
only an HTTP status or implementation-shaped source text. Race tests use
independent connections/processes and deterministic barriers/fault injection
at the relevant linearization point. Provider fakes count calls and capture
only sanitized request structure; no live Gemini request is part of this
matrix.

| ID | Property | Concrete test / adversarial setup | Required assertion |
|---|---|---|---|
| F-01 | Unconditional baseline denial | Invoke authenticated HTTP, service, continuation, and direct internal paths with current NO-GO and fake Gemini. | Denial occurs before provider call, approval consumption, or protected write; zero fake calls. |
| F-02 | Trusted request binding | Change principal, cookie/session, account, profile, purpose, provider, model, capability, context, consent version, or policy revision after grant creation. | Executor rejects stale/mismatched binding; zero calls and no approval consumption. |
| F-03 | No caller-supplied authorization | Call service with `lambda: True`, fabricated token, client `execution_allowed`, forged provider/model, and monkeypatched context where appropriate. | None can cross host-owned executor; no call unless authority store validates it. |
| F-04 | Consent and data minimization | Missing, denied, expired, withdrawn, wrong-recipient, wrong-purpose, or wrong-data-class consent; include images/extra context in request. | Deny before egress; image and excluded context never enter Gemini payload. |
| F-05 | Human approval binding | Use approval for another prompt, user, session/profile, action, provider/model, scope, or policy version; expire/replay it. | Reject before egress; one exact approval can be consumed once only. No generic chat approval becomes action authorization. |
| F-06 | Revocation wins race | Barrier two independent actors immediately before dispatch-start and revocation commit; run both commit orders repeatedly. | Revocation-first: zero calls. Effective revocation serializes after only a start that linearized first; thereafter zero additional calls. Verify no post-revocation start. |
| F-07 | Revocation while request in flight | Start one fake call, revoke consent/session/account before response; then release fake response. | No second call; response withheld and not displayed/released; revocation does not falsely claim to cancel already-started Google processing. |
| F-08 | Stale monotonic fence | Queue fence N, revoke/advance epoch to N+1, then release old worker to actual egress executor. | Executor rejects N; zero provider calls. Caller callback cannot override. |
| F-09 | Fence survives restart/restore | Restart process; restore older DB snapshot; simulate sequence rollback, failover, stale worker and changed deployment epoch. | Outstanding grants invalidated; no sequence reuse; any uncertain continuity keeps dispatch NO-GO. |
| F-10 | Idempotency and duplicates | Submit same key/content concurrently from multiple workers; repeat after timeout; reuse key with changed prompt/context. | Same binding maps to one request and at most one call; changed binding is conflict; ambiguous retry produces no second call. |
| F-11 | Approval consumption atomicity | Race two requests using same approval; crash around approval consume/dispatch commit. | At most one dispatch start; no consumed approval without durable state and no dispatch without consumed valid approval. |
| F-12 | Crash-before-dispatch recovery | Inject crash before/after grant transaction and during dispatch-start transaction. | Before committed permit: no call; transaction outcomes proven or state becomes blocked/unknown; stale grant never resumed blindly. |
| F-13 | Ambiguous external acknowledgement | Fake transport records bytes sent then raises timeout/reset; crash after send but before local acknowledgement. | State is `UNKNOWN`; zero automatic retries/fallback; response not represented as a result. |
| F-14 | Known pre-egress failure | DNS/config/consent/store/audit failure proven before handoff. | Mark not sent/denied; zero provider calls; surface normalized failure. |
| F-15 | Storage/audit/control outage | Fail coordinator, audit, lock, identity/session lookup, or policy read at each authorization boundary. | Fail closed before egress or release; no success-shaped fallback; zero calls when failure precedes start. |
| F-16 | Output safety and release | Fake Gemini returns clean, empty, oversized, sensitive, credential-like, injected, action-claiming, ambiguous, or unsupported-language output; validator raises/times out. | Only `PASS` + coherent current release contract is rendered. All other states withheld; Gemini cannot assert approval or execute actions. |
| F-17 | Revoke/stale after response | Revoke or bump security/policy epoch after provider response but before response persistence/release. | Response fails revalidation; no release/persistence as successful output. |
| F-18 | No provider/model switching | Simulate auth, quota, rate limit, 404/model, timeout, transport, malformed response, and provider unavailable. | Exactly one Gemini selection; no second provider/model and no Local Demo fallback presented as generated answer. |
| F-19 | Secret and telemetry hygiene | Inject a synthetic credential and sensitive marker in exception, prompt, provider body, and response. Inspect response/log/audit/metrics/test artifact capture. | No key or raw sensitive content in telemetry, errors, audit, browser payload, screenshots, or approval records. |
| F-20 | Anonymous Local Demo separation | Anonymous request attempts `provider=gemini`, `research`, forged authorization fields, or request replay. | Explicit deterministic Local Demo path only; zero external provider/search calls; UI labels it non-AI. |
| F-21 | External configuration and free policy | Missing/malformed auth flags, provider allow-list containing extras, model not exact allow-list, multi-model enabled, endpoint override, paid-only/unknown status. | Deny or reject configuration before provider call; no client override and no paid path. |
| F-22 | VOKKI contract integrity | Mismatch provider ID/status, lifecycle, response safety, disposition, request ID, approval, or release state. | VOKKI withholds output; only current, coherent Gemini released contract renders. |
| F-23 | Recovery/reconciliation | Restart with each durable state, stale approval, incomplete audit, unknown egress, duplicate callback, and missing response. | Monotonic state; no unknown-to-success inference; no auto retry; only exact evidence permits reconciliation. |

### Test execution requirements

- Keep all negative NO-GO tests permanently; do not rewrite them to succeed by
  disabling the guard or weakening expected assertions.
- Test actual transaction boundaries using independent connections and, where
  required, independent processes in the supported deployment topology.
- Include fault injection before/after every commit and provider handoff
  boundary, plus repeated deterministic race schedules.
- Verify fail-closed behavior on database busy/locked, disk full, I/O error,
  process death, audit failure, policy/config change, stale restore, and worker
  partition.
- Existing synthetic atomic rehearsal tests are useful reference tests only;
  they do not prove the production runtime topology.
- No live provider test may be used to replace these offline security tests.

## 9. Dependency and implementation sequence

This sequence is proposed for a future, separately authorized phase. It is not
an instruction to start implementation now.

| Order | Work item | Depends on | Exit evidence / gate |
|---|---|---|---|
| 1 | Freeze Phase 1 scope and keep external authorization/runtime NO-GO unchanged. | None | Worktree/config diff confirms documentation-only changes; no credentials or runtime settings modified. |
| 2 | Product Owner decides purpose, eligible data classes, user notice/consent, default Local Demo behavior, and retention expectations. | 1 | Attributable, scoped PO decision; no inferred approval. |
| 3 | Privacy/Legal reviews Google terms/tier, applicable jurisdictions, data minimization, consent, retention, deletion, and cross-border handling. | Data-flow and proposed PO policy | Explicit legal disposition; unresolved data class means NO-GO. |
| 4 | Provider Compatibility reviews exact model/API payload and error contract; Operations independently verifies supported topology, secret handling, Free Tier project/quota and recovery constraints. | Scope/data inventory | Attributable reviews and evidence; no live call at this stage. |
| 5 | Security selects/approves atomic ordering semantics and threat model; Operations agrees the same supported executor/topology. Decide whether strict no-post-revocation start semantics can be enforced. | 2–4 | Independent Security and Operations design decisions; otherwise retain NO-GO. |
| 6 | Decide durable state layout and migration requirements. If persistent schema changes are required, obtain Data Model review before any migration/implementation. | 5 | Approved schema/topology and migration/restore design, or documented no-schema-change rationale. |
| 7 | Implement fence only after prior design gates; preserve runtime NO-GO until the code and tests are reviewed. | 2–6 | Phase 2 code on a reviewable commit; exact files/digests; no production flags enabled. |
| 8 | Run F-01–F-23 tests and existing provider/readiness/orchestration/HTTP/approval/response-safety/VOKKI suites. | 7 | All mandatory tests pass; no unexplained failures; failure evidence recorded. |
| 9 | Independent Security re-review exact implementation, topology, test evidence, residual risk, and negative controls. | 8 | Formal exact-commit Security approval and satisfied conditions; runtime NO-GO remains until separately authorized gate change. |
| 10 | Separate exact-scope provider/configuration and Operations readiness decision; verify Free Tier project and quota immediately before an isolated non-sensitive live request. | 3–9 | Separate approvals, test consent, budget guard, egress evidence; no fallback or repeat on ambiguity. |
| 11 | A later authorized live acceptance checks one real response through PARMAR and VOKKI contract/rendering; Release Authority separately approves any exact release/deployment. | 10 | Genuine provider evidence and visible release; no deployment from this Phase 1 package. |

Product Owner approval is not substitute for Security, Provider Compatibility,
Privacy/Legal, Operations, conditional Data Model, or Release Authority review.
No approval is implied by sequence position or workflow success.

## 10. Explicit GO / NO-GO criteria

### Phase 1 design status

- **Current result: NO-GO for authenticated Gemini dispatch and for changing
  runtime authorization.**
- Phase 1 may be called complete as a *drafting deliverable* only after the
  review requests, design, test matrix, dependency sequence, and stop criteria
  are preserved as reviewable documentation. Formal reviewer decisions still
  require an exact review commit and bound file digests.
- Phase 1 completion is not approval to implement, configure, send a live
  request, or deploy.

### Minimum GO to begin a later implementation phase

All must be true:

1. Product Owner has made the exact product/data/consent decision through an
   attributable process.
2. Privacy/Legal has resolved applicable data classes, Google terms, notice,
   consent, retention, deletion, and jurisdiction.
3. Provider Compatibility has verified the exact API/model/request/error
   contract and no-fallback behavior.
4. Operations and Security have selected and independently approved a
   supported authority topology and precise revocation/dispatch linearization
   semantics, including zero new egress starts after effective revocation.
5. If any schema/migration change is necessary, Data Model has approved that
   exact design before implementation.
6. Reviewer identities, conflicts, GitHub controls, exact commit/digests, and
   formal records satisfy the existing governance process. Drafts alone do
   not satisfy this gate.
7. Scope remains one Gemini provider, text-generation only, exact allowed
   model, and no paid provider/model, auto fallback, or multi-model mode.

If any requirement is unresolved, implementation remains blocked or must be
limited to offline test scaffolding that cannot invoke a provider and does not
weaken the runtime NO-GO.

### Minimum GO to reconsider runtime NO-GO

All of the following are independently required: implementation of the
approved fence; complete F-01–F-23 evidence on the supported topology;
independent Security re-review; Operations recovery/quota/billing readiness;
current privacy/consent and Provider Compatibility approvals; exact-commit
governance records; and an explicit authorized change to the runtime gate
reviewed as a separate source change. This design itself does not authorize
that change.

### Absolute NO-GO conditions

Any caller-controlled callback/token as authorization; transaction split
without an enforceable serialization boundary; process-local-only locks;
unproven revocation ordering; stale fence acceptance; sequence rollback or
restore uncertainty; audit/store/control outage; missing/revoked consent;
unbound/replayed approval; ambiguous external acknowledgement; automatic retry
or fallback; model/provider mismatch; uncertain paid billing/quota; leaked
credential/data; failing response-safety/release contract; missing independent
review; or unverified deployment topology.

## 11. Phase 1 disposition and next authorized action

The current deliverables are proposals for review. No reviewer is named, no
approval is recorded, no schema/topology is selected, no runtime setting is
changed, and no Gemini request is authorized.

The formal approval schema and specialist identity register do not include a
Product Owner role, and the current identity/decision registers are empty.
Existing Product Owner decisions for other policy areas do not appoint a
Gemini programme owner or establish authority over this scope. A repository
administrator's permissions alone do not prove product-policy authority.

The next action is for an organization owner, accountable executive, or
governance body with documented appointment authority to approve a Product
Owner decision route and authorize a nominee. A separate authorized
organization/governance verifier must verify identity, scope, term, and
conflicts against the organization's authoritative appointment/delegation
record. Before any Gemini Product Owner decision is treated as formal, the
organization must approve a record mechanism that binds the verified PO
identity, authority, decision, conflicts, evidence, and exact artifact
commit/digests, while keeping PO decisions separate from specialist approvals.
The proposed mechanism is described in
[`SPECIALIST-ONBOARDING.md`](../SPECIALIST-ONBOARDING.md#21-product-owner-decision-route-proposal-not-yet-authorized).

After that route is authorized, obtain the separate scoped Product Owner
decisions and independent Security, Provider Compatibility, Privacy/Legal,
and Operations decisions; bind each to the exact reviewed artifacts. Nominate
a Data Model reviewer only if the selected design confirms schema or
migration changes. Keep all existing NO-GO and provider-disabled controls in
force throughout.

## 12. Gemini-only authorization and routing design

**Status:** Proposed requirement only. No configuration or runtime behavior
has been changed.

Preserve all existing non-Gemini adapter source code. For the initial
Gemini-first authorization scope, however, no non-Gemini external provider may
be selectable, authorized, routed, executed, or used as fallback.

### Enforcement points

1. **Configuration validation:** while external generation is disabled,
   missing/malformed settings continue to deny. Before a future enablement,
   the policy must require the exact provider set `{"gemini"}`, exact
   capability set `{"text_generation"}`, and single-provider mode. Reject an
   allow-list with extra providers rather than accepting a broad registry
   subset. Keep verified-multi-model disabled.
2. **Server selection:** only server-owned configuration selects `gemini`.
   A client-supplied provider/model/endpoint/mode cannot widen the policy. An
   explicit request for another external provider or model is rejected before
   adapter construction/dispatch; it is not silently rewritten to Gemini or
   Local Demo.
3. **Shared routing and execution:** every PARMAR AI module must use the
   shared PARMAR engine. The Gemini-first execution policy validates provider
   ID, model ID, capability, mode, and policy revision again at the actual
   egress boundary. The egress boundary accepts only `gemini` plus the exact
   approved model. Existing OpenAI/Claude/HTTP adapter classes remain in the
   repository but are not authorized through this path.
4. **No bypass route:** direct service, plugin, test-injection, and alternate
   orchestration paths must not be able to initiate external requests outside
   the host-owned egress boundary. That boundary alone may obtain/use the
   Gemini credential. The supported trust topology must be selected by
   Security and Operations; an in-process boundary does not defend against
   arbitrary compromised Python code in the same process.
5. **No fallback:** a Gemini auth, quota, rate, model, timeout, transport,
   malformed-response, or safety failure returns the corresponding failure
   state. It never routes to another provider/model, Local Demo, a plugin, or
   a multi-model comparison. Local Demo remains available only as an explicit
   separately labeled local mode.

### Required denial cases

Future offline acceptance tests must assert zero external adapter calls when:
the configured or requested provider is not Gemini; the model is unknown,
paid, aliased, or differs from the exact approved ID; the capability is not
text generation; multi-model/verified mode is requested; the client supplies
provider/endpoint/model overrides; authorization is absent or malformed; a
Gemini request fails; or routing/planning is unavailable. Test each registered
external provider ID, and include direct service and module entry points.
These cases do not authorize a live request.

## 13. Zero-paid policy and current provider evidence

The official Google AI Studio documentation was checked on 2026-12-01:

- The [Gemini 3.5 Flash-Lite model page](https://ai.google.dev/gemini-api/docs/models/gemini-3.5-flash-lite)
  identifies `gemini-3.5-flash-lite` as stable. Standard Free Tier text input
  and output are listed as free of charge; Standard Paid Tier prices are USD
  $0.30 per million input tokens and $2.50 per million output tokens.
- The [pricing page](https://ai.google.dev/gemini-api/docs/pricing) states
  Free Tier content is used to improve Google's products. The model's Free
  Tier table does not include context caching or Google Search/Maps grounding.
- The [billing page](https://ai.google.dev/gemini-api/docs/billing) describes
  Free projects separately from paid tiers, which require a linked billing
  account. The [rate-limit page](https://ai.google.dev/gemini-api/docs/rate-limits)
  says actual limits depend on project/model/tier, vary over time, and are not
  guaranteed.

This is model-level published eligibility evidence only. It does not show
which Google project owns a PARMAR key, that the project is Free Tier, that
billing is unattached, or that it has quota. No zero-paid operation or project
status is currently verified.

### Application and project controls required before enablement

| Control | Required policy | Failure behavior |
|---|---|---|
| Provider | Only `gemini` in authorization, server routing, and the host-owned egress executor. Preserve other adapters but reject them in this programme. | Fail closed before any external adapter call. |
| Model | Exact ID `gemini-3.5-flash-lite`; no aliases, `latest`, unknown IDs, endpoint-provided model substitution, or client override. Use current official model/pricing evidence bound to a review date. | Mark ineligible/unknown and do not call provider. |
| API mode and payload | Standard interactive `generateContent`, text-only input/output. No tools/function declarations, code execution, computer use, grounding, caching, Batch, Flex, Priority, images, audio, video, or files. | Reject unsupported request features before dispatch. |
| Google project | Operations verifies a dedicated project is on the Free Tier, the API key is bound to that project, and no billing account/paid tier is attached. Restrict permission to link billing or change tier and document the authorized operators. | Keep external authorization disabled if project state or access control cannot be evidenced. |
| Spend monitoring | Usage and billing dashboards may be monitoring evidence only. Budget alerts are not hard spending caps and cannot substitute for an unattached billing account or enforceable control. | Treat any unexpected billing/tier signal as immediate disable-and-investigate. |
| Runtime policy | Check the approved project/provider/model/mode facts before egress; do not trust a stale startup snapshot. Configuration or policy revision drift invalidates pending grants. | Fail closed and require a new Operations review. |
| Quota/rate exhaustion | Distinguish provider-confirmed quota exhaustion from generic rate limiting where the response permits; surface a clear status. | No automatic retry, no paid path, no provider/model change, and no Local Demo fallback. An explicit later user retry must be a new authorized request after quota is confirmed available. |

If Google requires a billing link or paid-tier activation to use the selected
model/project, or if Operations cannot prevent such a transition, the strict
zero-paid requirement is not met and Gemini stays disabled. Quota exhaustion
must never be treated as permission to upgrade, buy credits, enable auto-reload,
retry automatically, or switch providers.

The current provider adapter treats a 429 body containing `resource_exhausted`
as Free Tier quota exhaustion. Google's rate-limit documentation also uses
`429 RESOURCE_EXHAUSTED` for a spend-based rate limit. Before implementation
can pass Provider Compatibility review, error normalization must distinguish
provider-confirmed quota exhaustion from generic rate/spend limits using
verified structured details; a broad substring or generic 429 must not assert
that free quota is exhausted. This is a known implementation gap, not an
authorization to change code in this design phase.

### Re-review and test exit gate

Provider Compatibility must verify the exact standard text request/response
contract and the current model/pricing/source evidence. Privacy/Legal and the
Product Owner must decide whether Free Tier data-use terms and the exact prompt
context are acceptable. Operations must provide project-tier, billing-link,
IAM, quota/rate-limit, monitoring, and disable-runbook evidence without
disclosing the API key. Security must independently review the enforcement
boundary, client override denial, no-fallback behavior, secret isolation, and
all F-01–F-23 evidence on the selected topology.

Required offline tests include exact provider/model/capability allow-list
rejection, all non-Gemini registry IDs denied with zero calls, unknown/paid
model and mode denial, client overrides rejected, no multi-model mode,
provider failures with no fallback, quotas/rate limits normalized without
overclaiming, unsupported tool/multimodal payload rejection, billing/project
state unknown causing NO-GO, and no secret in errors/logs/audits. These tests
must use network-disabled fakes and do not establish Google project state.

Until every review and evidence gate is satisfied, retain both
`require_atomic_authorization_fence()` NO-GO and disabled external
authorization. This design does not authorize implementation, configuration,
or a live request.
