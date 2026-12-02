# PARMAR Phase 1M — Gemini Integration Remediation and Implementation Roadmap

**Status:** Planning only — proposed roadmap, not implementation authorization.
**Runtime state:** NO-GO. **Implementation authorization:** NOT AUTHORIZED.
**Scope:** Google Gemini text generation as PARMAR's sole external AI provider, followed by VOKKI through the shared PARMAR AI Engine. This document does not authorize a live request, provider activation, billing change, release, or deployment.

## 1. Executive summary

PARMAR has reusable provider abstractions, a Local Demo mode, bounded text
context, response-safety validation, a VOKKI response contract, and offline
provider tests. It does not yet have a verified Gemini live integration:

- `GEMINI_API_KEY` is visible in the audit process, but no active PARMAR
  server process was identified and server-secret inheritance is unverified.
- A repository key-shaped literal scan found no hardcoded Google API key.
- The Gemini adapter exists, but external authorization is disabled and
  authenticated Chat is denied by an unconditional runtime NO-GO.
- Google's current model and pricing documentation identifies
  `gemini-3.5-flash-lite` as stable and lists standard Free Tier text
  input/output as free of charge. This is not project-specific evidence.
- Project billing tier, key project association, available quota, key validity,
  and reachability remain unknown.
- The correct remediation is not a provider switch or bypass. It is to keep
  the existing architecture, extend fail-closed configuration and readiness,
  implement the atomic host-owned authorization fence, preserve response
  safety, and obtain the required approvals before a separately authorized
  live test.

The proposed implementation order is:

1. Governance and key facts.
2. Credential and Free Tier evidence.
3. Gemini-only policy, configuration, and truthful readiness.
4. Host-owned atomic egress fence and request/approval binding.
5. Privacy, consent, context minimization, and data controls.
6. Shared Engine and Chat integration.
7. VOKKI integration and separated voice/presentation controls.
8. Independent reviews, live test, and release.

No implementation step may begin without its prerequisite authorization.

## 2. Current evidence and baseline

Primary evidence:

- [GEMINI-PROGRAMME-BASELINE-AUDIT.md](./GEMINI-PROGRAMME-BASELINE-AUDIT.md)
- [GEMINI-PHASE-1-REVIEW-REQUESTS.md](./GEMINI-PHASE-1-REVIEW-REQUESTS.md)
- [GEMINI-ATOMIC-AUTHORIZATION-FENCE-DESIGN.md](./GEMINI-ATOMIC-AUTHORIZATION-FENCE-DESIGN.md)
- [PHASE-1J-OWNER-RESPONSE-CAPTURE.md](./PHASE-1J-OWNER-RESPONSE-CAPTURE.md)
- [PROJECT-OWNER-PRODUCT-OWNER-GOVERNANCE-MECHANISM-DESIGN.md](./PROJECT-OWNER-PRODUCT-OWNER-GOVERNANCE-MECHANISM-DESIGN.md)
- [records.json](../records.json)
- [reviewer-identity-register.json](../reviewer-identity-register.json)
- [runtime_no_go.py](../../../PARMAR/safety/runtime_no_go.py)

The Phase 1J capture is explicitly a draft, not formal approval. Section D is
recorded as accepted in conversation, with formal recording pending. It does
not authorize external transmission. The approval registers contain no records
and no reviewers.

## 3. Working / incomplete / blocked matrix

| Area | State | Repository evidence |
|---|---|---|
| Local Demo | Working / explicitly local | [providers.py](../../../PARMAR/chat/providers.py) defines `LocalDemoProvider`; `ChatRouter` defaults to `local-demo` and disables fallback. |
| Gemini adapter | Working offline | [providers.py](../../../PARMAR/chat/providers.py) constructs the Gemini `generateContent` request and returns normalized text candidates. |
| Gemini environment model | Working / not live-verified | Default model is `gemini-3.5-flash-lite` in [providers.py](../../../PARMAR/chat/providers.py); no live call proves project/model access. |
| Provider registry and router | Working / general | [providers.py](../../../PARMAR/chat/providers.py), [router.py](../../../PARMAR/chat/router.py), and [orchestration.py](../../../PARMAR/chat/orchestration.py) support explicit providers and no fallback. |
| External authorization | Blocked | [readiness.py](../../../PARMAR/chat/readiness.py) defaults external authorization to deny and requires server allow-lists. |
| Gemini-only isolation | Incomplete | The existing allow-list parser accepts a general external-provider set. It must have a Gemini-only programme boundary. |
| Free/paid policy | Incomplete | [readiness.py](../../../PARMAR/chat/readiness.py) contains static model/pricing metadata and currently has an assumed quota state. This is not project evidence. |
| 429 and provider errors | Incomplete | [providers.py](../../../PARMAR/chat/providers.py) uses response text to classify quota; spend-rate and free-quota 429 responses are ambiguous. |
| Atomic authorization fence | Blocked | [runtime_no_go.py](../../../PARMAR/safety/runtime_no_go.py) unconditionally denies protected operations. |
| Context and memory | Working foundations | [context.py](../../../PARMAR/chat/context.py) and [memories.py](../../../PARMAR/memories.py) provide bounds, redaction, consent and owner scoping. |
| External disclosure consent | Blocked | No provider-specific external-processing notice, consent, and data-class gate is evidenced. |
| Response safety/release | Working foundations | [response_safety.py](../../../PARMAR/chat/response_safety.py) validates untrusted output and [voki_contract.py](../../../PARMAR/interface/voki_contract.py) controls release facts. |
| Authenticated Chat | Blocked | [futuristic_app.py](../../../PARMAR/interface/futuristic_app.py) reaches `AUTHENTICATED_CHAT` NO-GO before provider dispatch. |
| Anonymous Chat/VOKKI | Working as Local Demo | Browser and server paths pin anonymous requests to Local Demo. |
| VOKKI text contract | Working / provider-independent | [voki-interface.js](../../../PARMAR/interface/static/voki-interface.js) and [voki_contract.py](../../../PARMAR/interface/voki_contract.py) release only passing provider output. |
| VOKKI voice input/output | Working foundations, separate | [voki-speech.js](../../../PARMAR/interface/static/voki-speech.js) uses browser on-device recognition and speech synthesis only after explicit controls. |
| VOKKI expression/animation | Working presentation only | [voki-avatar.js](../../../PARMAR/interface/static/voki-avatar.js) maps lifecycle states to bundled-portrait expressions. |
| VOKKI 3D movement | Not evidenced | No Gemini or 3D movement implementation is evidenced. |
| Live Gemini | Not evidenced | No live generation request was attempted or verified. |
| Formal reviews/approvals | Blocked | Approval and reviewer registers are empty; no independent decision records are present. |

## 4. Phase 1M-A — API key security remediation unit

### Required implementation behavior

- Treat the previously exposed key as compromised until owner-side revocation
  evidence is provided.
- Keep the new key only in Codespaces Secrets or a separately approved server
  secret store.
- Read only `GEMINI_API_KEY` in [providers.py](../../../PARMAR/chat/providers.py)
  and never accept a key from browser payloads or query strings.
- Ensure the server process receives the secret through the process
  environment or an approved secret-injection mechanism.
- Never hardcode, print, log, copy, screenshot, persist to audit records, or
  include credentials in exceptions.
- Apply response and exception redaction without serializing secrets.
- Keep `GEMINI_API_KEY` out of `/api/providers` and all public readiness
  payloads.

### Evidence/verification

- Owner action is required: revoke the exposed key and replace it as a
  Codespaces Secret. These operations are outside this planning task.
- Future implementation should verify only boolean presence and secret source,
  never secret value.
- Server startup evidence must show that the provider process can read the
  replacement key, with no server, log, or report disclosure.
- Source scan, test fixtures, logs, audit payloads, and metrics must contain
  placeholders only.
- `GEMINI_API_KEY` leakage tests must cover exceptions, 401/403 responses,
  timeout exceptions, candidate text, audit logs, and VOKKI/Chat JSON.

### Exact files likely affected

- [providers.py](../../../PARMAR/chat/providers.py)
- [readiness.py](../../../PARMAR/chat/readiness.py)
- [.devcontainer/devcontainer.json](../../../.devcontainer/devcontainer.json), only if secret/process inheritance configuration actually requires a change
- [test_chat_http_provider.py](../../../PARMAR/tests/test_chat_http_provider.py)
- [test_vendor_chat_providers.py](../../../PARMAR/tests/test_vendor_chat_providers.py)
- [test_provider_readiness.py](../../../PARMAR/tests/test_provider_readiness.py)

**Current status:** Key security remains BLOCKED until owner-side revocation
and replacement evidence, and server-process inheritance evidence, exist.

## 5. Phase 1M-B — ₹0 Free Tier enforcement unit

Google-wide evidence checked from official documentation:

- [Gemini model/pricing page](https://ai.google.dev/gemini-api/docs/pricing)
  provides model-level eligibility and paid/free prices.
- [Gemini 3.5 Flash-Lite model page](https://ai.google.dev/gemini-api/docs/models/gemini-3.5-flash-lite)
  lists `gemini-3.5-flash-lite` as stable.
- [Billing page](https://ai.google.dev/gemini-api/docs/billing) explains Free
  versus linked-billing Paid tiers and tier setup.
- [Rate-limits page](https://ai.google.dev/gemini-api/docs/rate-limits)
  establishes project-specific RPM/TPM/RPD limits and a spend-based
  `429 RESOURCE_EXHAUSTED` possibility for paid tiers.
- [Gemini API terms](https://ai.google.dev/gemini-api/terms) describe unpaid
  versus paid data use and restrictions.

The implementation roadmap must not infer project billing or quota from these
pages. ₹0 enforcement requires independently evidenced project configuration
before activation.

### Required policy controls

- Exact project association and key provenance.
- Isolated Google project with no linked billing account or approved paid tier.
- Auto-reload disabled and no prepay/postpay credit setup.
- No paid model or paid-only API consumption mode.
- Exact model allow-list: only `gemini-3.5-flash-lite`.
- Standard interactive text-only `generateContent` only.
- No tools, grounding, caching, Batch, Flex, Priority, images, audio, video,
  documents, or future paid modes unless separately approved.
- No automatic retry or provider/model switch.
- No automatic billing activation, credit top-up, tier change, or paid fallback.
- A 429 must remain ambiguous unless independently classified as genuine
  Free Tier quota exhaustion.
- Exhaustion or unavailable quota must return a clear stop state.
- Readiness must never report static `FREE_QUOTA_AVAILABLE` as a live fact.

### Correctness target

[readiness.py](../../../PARMAR/chat/readiness.py) should distinguish:

1. configuration presence,
2. external authorization,
3. Free Tier record/model eligibility,
4. project-specific billing evidence,
5. current quota evidence,
6. key validity,
7. reachability,
8. actual readiness.

No one of these fields should imply another.

**Current status:** ₹0 policy is owner-proposed only. Project billing/quota
eligibility is UNKNOWN/BLOCKED.

## 6. Phase 1M-C — Provider and shared engine remediation unit

### Provider adapter corrections

Likely implementation surfaces:

- [providers.py](../../../PARMAR/chat/providers.py)
- [readiness.py](../../../PARMAR/chat/readiness.py)
- [router.py](../../../PARMAR/chat/router.py)
- [orchestration.py](../../../PARMAR/chat/orchestration.py)
- [service.py](../../../PARMAR/chat/service.py)
- [futuristic_app.py](../../../PARMAR/interface/futuristic_app.py)
- [PARMAR/README.md](../../../PARMAR/README.md)

Recommended corrections:

- Preserve existing `LocalDemoProvider`, HTTP, OpenAI, Claude, and generic
  adapters; do not delete or rewrite unrelated providers.
- Add a programme-level Gemini-only deny rule independent of existing generic
  provider authorization.
- Reject unknown provider names, unknown models, endpoint overrides outside an
  approved exact list, tools, images, and unsupported consumption modes.
- Replace broad `resource_exhausted` string classification with structured
  provider-compatible parsing that preserves authentication, 402/billing,
  403/permission, 404/model, 429/rate-limit/quota, timeout, transport,
  malformed response, and response-blocked categories.
- Keep no automatic retry after a response might have been sent. A timeout or
  lost acknowledgement must become a reconciliation/UNKNOWN state.
- Keep redirects disabled and bound endpoint, timeout, and response size.
- Keep request cancellation explicit and tie it to the authorization epoch.
- Expose only sanitized status/error metadata to Chat/VOKKI and logs.
- Keep `fallback_allowed=False` and return provider failures rather than
  substituting Local Demo or another provider.
- Remove static quota assumptions from public readiness; readiness should be
  `NOT_EVIDENCED`, `CONFIGURED`, `AUTHORIZED`, `LIVE_READY`, or another
  explicit state grounded in evidence.

Existing architecture can be safely extended: one adapter and the shared
orchestrator should remain the provider path. A duplicate Gemini client or
separate VOKKI provider path must not be added.

**Current status:** Gemini adapter and router foundations work offline, but
Gemini-only, live project readiness, exact error classification, and atomic
egress are incomplete.

## 7. Phase 1M-D — Security, privacy, and consent unit

Likely implementation surfaces:

- [context.py](../../../PARMAR/chat/context.py)
- [memories.py](../../../PARMAR/memories.py)
- [service.py](../../../PARMAR/chat/service.py)
- [futuristic_app.py](../../../PARMAR/interface/futuristic_app.py)
- [response_safety.py](../../../PARMAR/chat/response_safety.py)
- [runtime_no_go.py](../../../PARMAR/safety/runtime_no_go.py)
- [app.js](../../../PARMAR/interface/static/app.js)
- [voki-interface.js](../../../PARMAR/interface/static/voki-interface.js)
- [chat-presentation.js](../../../PARMAR/interface/static/chat-presentation.js)

Implementation design requirements:

1. Display external-processing disclosure before first external dispatch.
2. Obtain explicit, attributable, revocable consent for the exact data scope
   and recipient. Consent withdrawal must prevent future provider calls.
3. Send only the current prompt, minimum necessary bounded recent text,
   approved response preferences, and explicitly authorized memory.
4. Never send credentials, passwords, private keys, session/identity tokens,
   browser data, unrelated memory, image/video/audio/file data, or tools
   unless separately approved.
5. Keep memory and conversation consent independent. Recent conversation
   inclusion requires its own data-disclosure decision.
6. Revalidate consent immediately before dispatch and at post-response release.
7. Preserve local-only behavior when consent or external authorization is absent.
8. Mark provider context and retrieved content untrusted.
9. Add provider-recipient, purpose, data category, and consent version to
   request-bound authorization metadata, not to public/provider responses.
10. Define and implement retention, access, deletion, audit, backup, and
    incident procedures before live use.
11. Record audit metadata only, with no prompt text, response text, secret,
    personal identifier, or raw provider payload.
12. Keep provider output subject to [response_safety.py](../../../PARMAR/chat/response_safety.py)
    and the existing VOKKI release contract.

Google data implications to surface:

- Free/Unpaid Services may use submitted content and responses to improve
  Google products and may include human processing.
- Google terms prohibit sensitive, confidential, or personal information in
  Unpaid Services.
- EEA, Switzerland, and UK availability and Paid-Service restrictions require
  Privacy/Legal jurisdiction analysis.
- Paid status changes the applicable data-use terms and must not be activated
  by this programme.

**Current status:** General preferences exist, but formal Privacy/Legal
approval and provider-specific consent/notice are BLOCKED.

## 8. Phase 1M-E — PARMAR Chats implementation unit

Current lifecycle:

`Browser POST /api/chat -> identity/request validation -> request safety ->
authenticated NO-GO or anonymous Local Demo -> ChatService -> orchestrator ->
provider -> response safety -> authoritative Chat/VOKKI response contract`

Relevant HTTP handling:

- [futuristic_app.py](../../../PARMAR/interface/futuristic_app.py),
  `/api/chat`
- [service.py](../../../PARMAR/chat/service.py)
- [orchestration.py](../../../PARMAR/chat/orchestration.py)
- [router.py](../../../PARMAR/chat/router.py)
- [context.py](../../../PARMAR/chat/context.py)
- [response_safety.py](../../../PARMAR/chat/response_safety.py)
- [conversations.py](../../../PARMAR/conversations.py)
- [memories.py](../../../PARMAR/memories.py)

Implementation plan:

1. Replace the unconditional authenticated NO-GO with a real host-owned fence
   only after formal Security approval.
2. Bind identity, session/profile, exact prompt hash or request ID, data scope,
   consent version, provider/model/capability, approval state, policy version,
   monotonic epoch, and cancellation state into one authorization grant.
3. Serialize revocation and dispatch. No external call may begin after
   revocation linearizes first.
4. Construct a text-only sanitized context only after consent and authorization.
5. Preserve request approval and one-time approval consumption.
6. Dispatch only to `gemini` and exact `gemini-3.5-flash-lite`.
7. Normalize authentication, quota, rate-limit, billing, model, timeout,
   transport, malformed-output, and response-safety outcomes.
8. Revalidate authorization after provider work and before persistence/release.
9. Persist only released assistant output and approved research metadata.
10. Preserve anonymous Chat's explicit Local Demo behavior.
11. Do not expose a provider/model selector that bypasses server authorization.

Offline test locations:

- [test_chat_service.py](../../../PARMAR/tests/test_chat_service.py)
- [test_chat_orchestration.py](../../../PARMAR/tests/test_chat_orchestration.py)
- [test_chat_http_provider.py](../../../PARMAR/tests/test_chat_http_provider.py)
- [test_vendor_chat_providers.py](../../../PARMAR/tests/test_vendor_chat_providers.py)
- [test_conversation_http.py](../../../PARMAR/tests/test_conversation_http.py)
- [test_approval_integrity.py](../../../PARMAR/tests/test_approval_integrity.py)
- [test_memory_http.py](../../../PARMAR/tests/test_memory_http.py)
- [test_memories.py](../../../PARMAR/tests/test_memories.py)
- [test_response_safety.py](../../../PARMAR/tests/test_response_safety.py)
- [test_chat_presentation.cjs](../../../PARMAR/tests/test_chat_presentation.cjs)

## 9. Phase 1M-F — VOKKI implementation unit

VOKKI must remain one governed consumer of the shared Chat/AI Engine. It must
not have a separate Gemini credential or provider implementation.

1. **Gemini text intelligence**
   - Same `/api/chat` request, engine, provider policy, consent, authorization,
     response safety, and release contract as Chat.
   - VOKKI request payload continues to set `assistant_surface: "voki"`.
   - No provider response may be displayed or spoken unless the VOKKI contract
     is coherently `RELEASED`, provider `COMPLETED`, and safety `PASS`.

2. **Voice input**
   - Keep browser-confirmed on-device speech recognition.
   - A Talk action remains explicit.
   - No cloud recognition fallback.
   - Route the final transcript through normal `/api/chat` safety and consent
     checks.
   - Preserve permission denial, cancellation, language-pack, timeout, and stale
     request behavior.

3. **Voice output**
   - Keep browser speech synthesis as presentation output.
   - Speech may start only for a released response.
   - Preserve mute, pause, cancellation, hidden-page, and overlap controls.

4. **Expression and animation**
   - Preserve the bundled canonical VOKKI identity.
   - Existing lifecycle-expression mapping is presentation state, not generated
     facial animation.
   - Any later dynamic expression requires its own asset, consent, safety, and
     real-device acceptance review.

5. **3D movement**
   - No 3D or movement implementation is current.
   - It is not in scope for Gemini text integration.
   - A separate design and approval must define authorized animation assets,
     motion bounds, accessibility, real-device performance, and failure behavior.

Relevant surfaces:

- [voki-interface.js](../../../PARMAR/interface/static/voki-interface.js)
- [voki-speech.js](../../../PARMAR/interface/static/voki-speech.js)
- [voki-avatar.js](../../../PARMAR/interface/static/voki-avatar.js)
- [voki_contract.py](../../../PARMAR/interface/voki_contract.py)
- [voki.py](../../../PARMAR/interface/voki.py)
- [futuristic_app.py](../../../PARMAR/interface/futuristic_app.py)

Relevant tests:

- [test_voki_interface.js](../../../PARMAR/tests/test_voki_interface.js)
- [test_voki_state.js](../../../PARMAR/tests/test_voki_state.js)
- [test_voki_contract.py](../../../PARMAR/tests/test_voki_contract.py)
- [voki.spec.cjs](../../../PARMAR/interface/visual-tests/voki.spec.cjs)

**Current status:** Text contract and voice presentation foundations exist;
genuine Gemini text, real audio acceptance, expression generation, and 3D
movement are not proven.

## 10. Phase 1M-G — Governance and release gates

Required independent decisions:

| Gate | Required evidence |
|---|---|
| Formal owner/Product Owner route | Adopted personal-project rule or separate appointing authority; formal scoped appointment and term; no self-granted independent approvals. |
| Security | Independent approved atomic-fence design, topology, race/recovery tests, zero-egress proof, secret handling, and residual risk disposition. |
| Privacy/Legal | Jurisdiction, user notice and consent, external data classes, Google unpaid/paid terms, retention, access, deletion, data-subject rights, and regional restrictions. |
| Operations | Rotated-key handling, server secret inheritance, isolated Free Tier project, no linked billing/paid top-up, quota/rate controls, monitoring, disable procedure, backup/restore, and incident runbook. |
| Provider Compatibility | Exact Gemini endpoint/model/request/response/error behavior, exact model allow-list, ambiguous 429 handling, cancellation/reconciliation, no-fallback behavior. |
| Data Model | Conditional if durable authorization, consent, audit, or egress state changes schema or migration behavior. |
| Release Authority | Exact implementation commit/digests, passed gates, live test evidence if authorized, rollback/disable evidence, and exact release scope. |
| Technical evidence acceptance | Independent evidence that offline tests, actual-executor races, crash recovery, live test scope, and VOKKI acceptance pass. |

No gate may be marked passed based on planning documents or owner preference.
Product Owner or Project Owner approval cannot waive specialist gates.

## 11. Dependency and implementation sequence

The following sequence has no timings or percentages:

1. Project Owner preference formalization and appointment route decision.
2. Formal appointment mechanism and legacy record compatibility decision.
3. Owner and specialist review package completion.
4. Rotated secret and server inheritance evidence.
5. Operations evidence for isolated Free Tier project, no billing attachment,
   active quota, and disable controls.
6. Privacy/Legal consent/data/retention decision.
7. Provider Compatibility review of exact API/error behavior.
8. Independent Security approval of the proposed atomic egress fence.
9. Conditional Data Model review if persistence changes are proposed.
10. Implement only the narrow governance/configuration changes already approved.
11. Implement host-owned atomic egress and Gemini-only policy.
12. Implement Chat consent/context/provider integration.
13. Implement VOKKI integration through the shared engine only.
14. Execute offline unit, provider, authorization, consent, race, recovery,
    Chat, VOKKI, and regression tests.
15. Obtain technical evidence acceptance and Security re-review.
16. Obtain a separate explicit authorization for one minimal, non-sensitive,
    controlled Gemini live request.
17. Verify the live response and VOKKI release display/speech contract.
18. Obtain separate Release Authority authorization for any release.

Any failed prerequisite must stop the sequence. It must not be bypassed or
reinterpreted as a different gate.

## 12. Test and acceptance strategy

### Offline simulation

Offline tests must not contact Google and must use fake transport or injected
providers:

- Secret/source/serialization redaction.
- Missing/expired/invalid key.
- Exact model accepted; unknown, paid, preview, or override models rejected.
- Exact Gemini-only allow-list; OpenAI/Claude/generic providers denied.
- External authorization missing/malformed/disabled/partial deny behavior.
- Static record cannot prove live readiness or quota.
- 401/403 authentication.
- 402/billing required.
- 403 permission.
- 404 model not found.
- 429 rate-limit versus quota-exhausted versus spend-limit ambiguity.
- 5xx/503/504 and transport/timeout behavior.
- Malformed, empty, oversized, blocked, or candidate-missing output.
- No redirect following and bounded response size.
- No automatic retry or provider/model switch.
- Cancellation and stale result rejection.
- Revocation before dispatch, during dispatch, after output, and before release.
- Concurrent duplicate/approval consumption.
- Crash before dispatch and ambiguous acknowledgement recovery.
- Restart/restore stale worker and monotonic epoch rejection.
- Consent revoked or changed before dispatch.
- Memory and recent-message boundaries.
- Response safety with genuine candidate text fixtures.
- Chat and VOKKI same-engine release.
- Browser stale requests, single-flight, hidden page, and speech cancellation.

### Controlled live verification

Live verification is not authorized in this roadmap. It may occur only after
all governance, Operations, Privacy/Legal, Security, Provider Compatibility,
Data Model where applicable, and a separate live-request authorization are
complete.

The first live test should be one minimal, non-sensitive text prompt with:

- exact approved model,
- approved Free Tier project,
- no paid mode or tools,
- server-held rotated key,
- user explicit consent,
- request-bound authorization,
- no fallback or retry,
- redacted logs/audit,
- genuine response verification through the existing PARMAR safety and VOKKI
  release contracts.

The live test must distinguish actual provider generation from Local Demo.

### Real-device and browser acceptance

Perform desktop/mobile browser acceptance, microphone permission on supported
browsers, on-device language availability, speech synthesis, mute/pause/cancel,
hidden-page behavior, keyboard and stale-request behavior, and provider-failure
presentation. Do not claim voice, facial animation, or 3D capability beyond
what each test proves.

## 13. Security and privacy risks

- Revoked key or pre-existing compromised key.
- Server secret inheritance or hardcoded/redirect/log leakage.
- Project accidentally linked to billing or prepay/postpay billing.
- Static Free Tier quota status misreported as live.
- Ambiguous 429 misclassified as exhausted Free quota or ignored.
- Non-Gemini routing or silent provider fallback.
- Paid model or endpoint override.
- External disclosure before consent or under revoked consent.
- Sensitive personal/confidential data sent to Unpaid Services.
- Revocation race with provider dispatch or response release.
- Approval replay or duplicate Gemini request after timeout/crash.
- Egress acknowledged ambiguously.
- Stale worker or restored epoch reuses authorization.
- Prompt injection or provider output falsely claims approval/action.
- Provider response withheld or incorrectly displayed/speech-synthesized.
- Audit records expose prompts, credentials, or personal data.
- Local Demo or transport waiting presented as generated AI.

## 14. Independent review requirements

- Security Reviewer
- Operations Reviewer
- Privacy/Legal Reviewer
- Provider Compatibility Reviewer
- Data Model Reviewer, only if schema/persistence changes are required
- Release Authority
- Formal Project Owner/Product Owner appointment route as applicable

No reviewer identity or approval is created by this roadmap.

## 15. Release gates

Protected external Gemini activation requires all of the following:

- formal governance and appointment mechanism;
- Project Owner/product scope decision;
- independently approved data/consent/retention policy;
- independently evidenced isolated Free Tier project and no paid configuration;
- rotated key and server-secret evidence;
- Gemini-only provider isolation;
- atomic authorization fence passed against actual executor topology;
- all mandatory tests passed;
- provider compatibility and error classification accepted;
- response safety and VOKKI release accepted;
- separate live-request authorization and evidence if a live test is pursued;
- separate Release Authority authorization for deployment.

If any fact is unavailable or evidence is stale, preserve NO-GO.

## 16. Definition of Done

The integration is Done only when:

- one external AI provider, Gemini, is the sole authorized external provider;
- only exact `gemini-3.5-flash-lite` text generation is allowed;
- no paid fallback, silent provider switch, billing activation, or paid mode
  exists;
- the key is rotated, server-held, and redacted;
- readiness reflects real evidence, not static quota assumptions;
- consent and minimum-context controls pass independent review;
- the atomic fence has passed actual topology/race/crash/zero-egress tests;
- Chat and VOKKI use the same governed engine;
- Local Demo is visibly and structurally distinct;
- VOKKI displays/speaks only authoritative released responses;
- voice, expression, and 3D claims are supported only by their respective tests;
- all independent gates and Release Authority are recorded;
- a controlled live response is genuine and verified, if authorized;
- runtime NO-GO is removed only by the separately authorized implementation
  process, never by weakening or bypassing [runtime_no_go.py](../../../PARMAR/safety/runtime_no_go.py).

## 17. Project Owner decisions required

The roadmap does not decide:

- the formal Product Owner appointment route;
- the 12-month appointment term or renewal policy;
- the exact notice/consent and allowed data classes;
- acceptable retention/access policy after Privacy/Legal and Security review;
- whether an isolated Google Free Tier project may be used;
- the authorized user-visible scope and sequence for Chats and VOKKI;
- whether one minimal live Gemini test is explicitly authorized;
- whether to proceed to production or deployment.

These remain OPEN and require attributable human decisions or independent
reviews as applicable.

## 18. Final planning status

**No implementation, test execution, live Gemini request, key rotation,
billing change, provider activation, approval-record creation, reviewer
appointment, staging, commit, push, merge, or deployment occurred during Phase
1M planning.**

The exact remaining external blockers are key revocation/replacement evidence,
project-specific Free Tier/billing/quota evidence, formal governance and
reviewer approvals, the atomic egress fence, privacy/consent controls, and
separately authorized live and release decisions.
