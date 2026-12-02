# PARMAR Gemini-First Programme Baseline Audit

## Executive status

**Overall: NO-GO for external Gemini dispatch and authenticated VOKKI/Chat.**

This is a repository and offline-test baseline, not an approval, independent
security assessment, deployment assessment, or live-provider verification.
The existing Local Demo remains the default. The runtime authorization fence
still denies authenticated chat and other protected operations. No Gemini
request was made and no runtime authorization or provider configuration was
changed.

The Gemini adapter and a model/pricing record exist for the exact model
`gemini-3.5-flash-lite`. That record is not evidence that the actual Google
project is on the Free Tier, has quota, or is reachable. A presence-only check
found `GEMINI_API_KEY` in the audit process, and the readiness inventory marked
Gemini configured. No identifiable PARMAR server process was running in the
visible process namespace, so application-process access remains unverified.
The environment does not establish whether the value is newly rotated; the
previously exposed credential must still be treated as compromised and
revoked/replaced through Codespaces Secrets. No secret value was displayed,
logged, returned, or written to an artifact. Configuration inspection
instantiated the adapter in process memory but did not call generation. A scan
for Google API key-shaped literals in repository files found zero matches.

## Current gates and decisions

| Gate / decision | Current evidence | Status |
|---|---|---|
| Default provider | `PARMAR_CHAT_PROVIDER` defaults to `local-demo`; Local Demo is deterministic and is not conversational AI. | **LOCAL ONLY** |
| External provider authorization | In the audit environment, the selected provider is `local-demo`; Gemini readiness is `EXTERNAL_DISABLED` with `EXTERNAL_AUTH_REQUIRED`. `PARMAR_EXTERNAL_CHAT_ENABLED` and the complete server-side allow-lists must explicitly authorize single-provider use; malformed or missing settings deny. | **NO-GO** |
| Protected authenticated chat | `require_atomic_authorization_fence()` unconditionally raises for authenticated chat, approved continuation, protected memory mutation, profile/workspace write, and session/profile selection. | **NO-GO** |
| Gemini adapter configuration | Readiness reports `CONFIGURED`, model `gemini-3.5-flash-lite`, default Google endpoint, and `credential_configured: true` in the audit process. `enabled: false`; reachability is `NOT_CHECKED`. This does not establish that a running server inherited the key or that it is rotated/current. | **CONFIGURED IN AUDIT PROCESS ONLY** |
| Gemini model | Adapter default, current environment, and verification record use the exact model `gemini-3.5-flash-lite`, which Google's current model page lists as stable. The record cannot establish project billing tier, actual quota, key validity, or reachability. | **MODEL ALLOW-LISTED; NOT LIVE-VERIFIED** |
| Project Free Tier / quota | Project identity, billing attachment, eligibility, and active quota are not visible to this audit. Readiness currently emits `FREE_QUOTA_AVAILABLE` and `FREE_ALLOWED` from a static record, despite its caveat that project quota is unverified; these fields are not live evidence and must not be interpreted as a quota check. | **UNKNOWN / NOT VERIFIED** |
| Gemini-only programme boundary | Environment allow-list parsing accepts any external provider ID in the existing registry. It is not a Gemini-only policy. Existing OpenAI/Claude/HTTP adapter code is preserved, as previously directed. | **GAP — must be constrained and tested before any enablement** |
| Formal reviewers / approvals | `.github/approval/records.json` contains no records; `.github/approval/reviewer-identity-register.json` contains no reviewers. | **PENDING** |
| Product Owner decision route | `approval-record.schema.json`, `reviewer-identity-register.schema.json`, and `specialist-roles.json` enumerate specialist/release roles only; both registers are empty. Public GitHub metadata identifies a user-owned repository, not an organization. No repository evidence identifies the PARMAR appointing authority or an appointed Gemini Product Owner. | **BLOCKED — authority route and formal record support absent** |
| Data Model review | Required only if the approved fence needs a persistent schema change. No schema-change decision has been made. | **CONDITIONAL / PENDING** |
| Release Authority | Required for any later release/deployment decision; no such action is authorized by this audit. | **PENDING** |

Configuration names relevant to any future single-provider setup:

- Provider selection: `PARMAR_CHAT_PROVIDER`
- Gemini model and endpoint: `PARMAR_GEMINI_MODEL`,
  `PARMAR_GEMINI_ENDPOINT`
- Credential source: `GEMINI_API_KEY` (never copied into application output)
- External authorization: `PARMAR_EXTERNAL_CHAT_ENABLED`,
  `PARMAR_EXTERNAL_CHAT_ALLOWED_PROVIDERS`,
  `PARMAR_EXTERNAL_CHAT_ALLOWED_CAPABILITIES`,
  `PARMAR_EXTERNAL_CHAT_ALLOW_SINGLE_PROVIDER`

No values for these variables were changed. Approval to enable Gemini must be
explicit, attributable, limited to Gemini text generation, and separate from
approval to implement a fence or release protected chat. A Gemini-only policy
must reject an allow-list containing any additional provider; merely selecting
Gemini in the environment is insufficient.

## Product Owner route: governance audit

The current approval mechanism is a specialist decision process, not a
Product Owner appointment system:

- [`approval-record.schema.json`](../approval-record.schema.json) limits
  `role` to Security, Data Model, Operations, Privacy/Legal, Provider
  Compatibility, and Release Authority; its identity, artifact, exact GitHub
  review, commit, evidence, and conflict fields bind specialist decisions.
- [`reviewer-identity-register.schema.json`](../reviewer-identity-register.schema.json)
  has the same role boundary. The current
  [`reviewer-identity-register.json`](../reviewer-identity-register.json)
  contains no identities, and [`records.json`](../records.json) contains no
  decisions.
- [`specialist-roles.json`](../specialist-roles.json) defines required
  specialist authorities and separation, but no Product Owner appointment
  authority or product-decision role.
- [`SPECIALIST-ONBOARDING.md`](../SPECIALIST-ONBOARDING.md) says an
  organization administrator or accountable authority verifies specialist
  authority. [`ACTION-REGISTER.md`](../ACTION-REGISTER.md) assigns
  organization-level nomination/teams work to an Organization Owner
  (ACT-04). Neither establishes which actual person/body has Product Owner
  appointment authority for Gemini.
- ACT-11 is complete for the narrow PO-13 packaging phrase disposition.
  Existing Product Owner decisions in the account-binding framework are also
  bounded to that identity-policy scope. Neither names nor appoints a Gemini
  programme Product Owner, establishes a reusable product-decision route, or
  grants authority over Gemini, billing, security, operations, or release.
- No legitimate individual or authority can be identified from repository
  evidence alone. A repository administrator has technical governance
  permissions, but that is not proof of product-policy appointment power.

### GitHub governance evidence (public, checked 2026-12-01)

- `GET /repos/mksp1319-parmar/PARMAR-v1` returned HTTP 200: repository is
  public, default branch `main`, and owner object `type: User`.
- `GET /users/mksp1319-parmar` returned HTTP 200 with account type `User`.
  `GET /orgs/mksp1319-parmar` returned HTTP 404. Thus no GitHub Organization
  identity was verified for this owner namespace. This does not establish
  whether a separate legal/organizational governance structure exists.
- `GET /repos/mksp1319-parmar/PARMAR-v1/rulesets` returned HTTP 200 with zero
  repository rulesets. The local
  [ruleset proposal](../../governance-ruleset.json) is not active remote evidence.
- The remote `main` branch `.github/CODEOWNERS` returned HTTP 200 and assigns
  protected paths to `@mksp1319-parmar`, a repository-owner fallback. It does
  not name independent specialist teams.
- Branch-protection, collaborator-permissions, and organization-team queries
  returned HTTP 401 without authentication. Their settings and role
  memberships are **not verified**. No permission level or individual
  administrator identity is inferred.

The GitHub facts verify only the public repository/account namespace and
visible repository configuration. They do not prove that the account holder
has Product Owner appointment authority, nor identify the legal entity,
governance body, delegation, or accountable executive for PARMAR.

### Proposed route (awaiting authorized human decision)

1. An organization owner, accountable executive, or governance body with
   explicit charter/delegation authority nominates the Product Owner and
   authorizes the route. A separate organization owner/governance authority
   verifies the appointment, exact scope, term, and conflicts from an
   authoritative organizational record. Neither the candidate nor a
   repository administrator acting only in that technical capacity can
   self-appoint or self-verify.
2. The organization approves a formal record mechanism before using the PO
   decision. Proposal: extend the existing approval workflow/schema and
   validator with a distinct `Product Owner` role, preserving exact commit and
   digest binding, verified identity/authority, evidence, decision, conflict,
   conditions, expiry/revocation, and supersession fields. Do not treat PO
   decisions as specialist approvals. Until that governance change is
   approved, no chat message, unbound document, PR comment, or task instruction
   should be recorded as a formal Gemini PO approval.
3. Keep the PO independent from authorship/approval of their own decision
   artifact. Record conflicts and resolution; unresolved conflict blocks
   reliance. Security and Operations decisions remain independently
   attributable and required; PO approval cannot replace, override, or waive
   either.
4. Preserve every decision including `REJECTED` and `NEEDS_CHANGES`. Bind
   each scope and result to exact artifacts/digests; later material changes
   require a superseding decision, not overwriting history.

The exact required PO decision list and the ordered, independent review
sequence are in
[`GEMINI-PHASE-1-REVIEW-REQUESTS.md`](GEMINI-PHASE-1-REVIEW-REQUESTS.md).
This proposed route does not amend the schemas/registers, appoint anyone,
change runtime authorization, or authorize implementation or a live request.

## Current official model and pricing evidence

The official Google AI Studio documentation was checked on 2026-12-01:

- The [Gemini 3.5 Flash-Lite model page](https://ai.google.dev/gemini-api/docs/models/gemini-3.5-flash-lite)
  identifies `gemini-3.5-flash-lite` as stable. Standard Free Tier text input
  and output are listed as free of charge; the Standard Paid Tier is listed at
  USD $0.30 per million input tokens and USD $2.50 per million output tokens.
- Google's [pricing page](https://ai.google.dev/gemini-api/docs/pricing)
  describes Free Tier access as limited to certain models and states that Free
  Tier content is used to improve Google's products. The model page marks
  context caching and Google Search/Maps grounding unavailable in its Free
  Tier table. The model supports additional paid or tool-enabled modes that
  are outside PARMAR's text-only scope.
- Google's [billing documentation](https://ai.google.dev/gemini-api/docs/billing)
  distinguishes Free projects from paid tiers, which require a linked billing
  account. Google's [rate-limit documentation](https://ai.google.dev/gemini-api/docs/rate-limits)
  says limits vary by model/project/tier and actual capacity is not guaranteed;
  limits are per project, some Free projects require verification, and
  `429 RESOURCE_EXHAUSTED` can also mean a spend-based rate limit.
- Google's [Gemini API Additional Terms](https://ai.google.dev/gemini-api/terms)
  say unpaid-Service inputs and outputs may be used to improve Google products
  and may be reviewed by humans; they explicitly say not to submit sensitive,
  confidential, or personal information to Unpaid Services. PARMAR's current
  credential-pattern redaction and bounded context handling do not establish
  that arbitrary user messages or conversation history are free of those
  data classes. External-processing notice/consent and a reviewed data scope
  are absent. The terms also require use in an available region and limit API
  clients for users in the EEA, Switzerland, or UK to Paid Services; the
  project's and intended users' region eligibility has not been verified.

This verifies the **published model-level eligibility and pricing statement**
for standard Free Tier text generation as of the check date. It does **not**
verify PARMAR's actual Google project, key-to-project association, billing
attachment, current quota, access approval, or zero-paid operation. Project
evidence from Operations is still required. No paid billing setting was
changed, and no Gemini request was made. The audit process's configured
credential could not be tied to a Google project or verified as the newly
rotated key.

**Adapter error-mapping caution:** current provider code treats a 429 body
containing `resource_exhausted` as Free Tier quota exhaustion. Google's
rate-limit documentation also identifies `429 RESOURCE_EXHAUSTED` for a
spend-based rate limit. Therefore this broad string match is not sufficient
evidence that free quota was exhausted and could mislabel a different limit.
The adapter maps 401/403 to a sanitized authentication error and network or
timeout failures to normalized request errors; other non-429 statuses,
including a model-not-found 404, are currently collapsed into a generic
provider error. No live authentication, quota, network, or model error was
observed. Provider Compatibility must require ambiguous 429/model errors to
remain accurately categorized; correcting this behavior is future
implementation work, not changed in this audit.

The proposed zero-paid gate is: one Operations-verified, isolated Free Tier
project; no linked billing account or paid-tier activation; authority controls
that prevent linking billing or changing tier without a new review; one
server-held key belonging to that project; exact `gemini-3.5-flash-lite`
allow-list; standard interactive text-only `generateContent`; and no
grounding, tools/function calling, caching, Batch, Flex, Priority, images,
audio, video, or files. Budget alerts are monitoring, not a hard spend cap.
If the project state cannot be verified or changed, external authorization
must remain disabled. The Free Tier data-use condition is a Privacy/Legal and
Product Owner decision, not an engineering assumption.

At runtime, an unknown/paid model, unsupported consumption mode, additional
provider, missing project evidence, or invalid configuration must be rejected
before adapter invocation. Quota exhaustion must produce a clear normalized
status and no automatic retry, provider/model switch, or Local Demo fallback.
Only an error response that identifies quota exhaustion may be called
`FREE_TIER_QUOTA_EXHAUSTED`; an ambiguous 429/rate-limit response must remain a
rate-limit/unknown provider error rather than being misreported as exhausted
free quota.

## Request path and current behavior

The implemented code path, if all controls were later satisfied, is:

`VOKKI interface` → `POST /api/chat` → PARMAR request/session handling →
`ChatService` → shared orchestration and provider routing →
`GeminiChatProvider` → Gemini `generateContent` → normalized candidate →
PARMAR safety/release contract → VOKKI rendering.

Relevant implementation: [`voki-interface.js`](../../../PARMAR/interface/static/voki-interface.js),
[`app.js`](../../../PARMAR/interface/static/app.js),
[`futuristic_app.py`](../../../PARMAR/interface/futuristic_app.py),
[`service.py`](../../../PARMAR/chat/service.py),
[`orchestration.py`](../../../PARMAR/chat/orchestration.py),
[`readiness.py`](../../../PARMAR/chat/readiness.py), and
[`providers.py`](../../../PARMAR/chat/providers.py).

That is a code-path description, **not an executed Gemini request**. The
current default is `local-demo`; anonymous Chat/VOKKI is explicitly pinned to
that deterministic notice. Authenticated VOKKI adds `provider: "gemini"` to
`POST /api/chat`, but the server's unconditional atomic-fence NO-GO rejects
authenticated chat before conversation creation, request analysis, or provider
execution. VOKKI displays and speaks only a completed response with a
`RELEASED` lifecycle, `PASS` response-safety result, and `RELEASED`
disposition. No real Gemini response has been generated, displayed, or spoken.

The Gemini adapter sends text-only `generateContent` requests with the key in
the `x-goog-api-key` header, uses the documented `v1beta/models/{model}:generateContent`
path, bounds response size, rejects redirects, and does not log the key. It
redacts the credential from returned text. The adapter does not provide voice
generation: VOKKI's microphone path uses browser-confirmed on-device speech
recognition and its read-aloud path uses browser speech synthesis. The avatar
is a bundled static portrait with PARMAR-lifecycle-driven presentation states;
no Gemini-generated facial animation or movement path is present.

## Technical readiness matrix

| Component | State | Evidence and limitation |
|---|---|---|
| Gemini adapter | **WORKING OFFLINE** | Exact configured model and default endpoint are recognized; the adapter constructs `generateContent` text requests, uses the Google API-key header, and has fake-transport tests. No live reachability/authentication was tested. |
| Model metadata | **WORKING, MODEL-ONLY** | Exact `gemini-3.5-flash-lite` model is in the reviewed record and Google's current model page lists it as stable. This says nothing about the configured project's access or quota. |
| Free Tier / zero-paid enforcement | **INCOMPLETE** | Published standard Free Tier text prices are zero, but billing/project state and quota are unknown. Static `FREE_QUOTA_AVAILABLE`/`FREE_ALLOWED` fields do not verify current quota or prevent a paid-project configuration. |
| External authorization | **BLOCKED** | Current policy reports `EXTERNAL_DISABLED` / `EXTERNAL_AUTH_REQUIRED`. Missing/malformed settings fail closed. |
| Shared PARMAR engine / egress boundary | **INCOMPLETE / BLOCKED** | Chat service, orchestration, request review, response safety, and release contracts exist; there is no host-owned atomic egress executor or complete request-bound authorization fence. `runtime_no_go.py` remains an unconditional denial for protected chat. |
| PARMAR Chats external generation | **BLOCKED** | Anonymous HTTP Chat is explicitly pinned to Local Demo; authenticated provider Chat is rejected by the atomic-fence NO-GO before provider execution. |
| VOKKI external generation | **BLOCKED** | VOKKI posts to `/api/chat` and has a tested response contract, but its authenticated Gemini request is rejected at the same backend fence. No genuine provider result has been displayed. |
| VOKKI voice and avatar | **INCOMPLETE, SEPARATE FROM GEMINI** | Local, user-triggered browser speech recognition and browser speech synthesis exist with release gating; support is platform-dependent. The avatar uses a bundled portrait and lifecycle presentation states, not generated voice, facial animation, or movement. |
| Gemini-only provider isolation | **BLOCKED** | The runtime registry and authorization parser still accept other external adapter IDs. There is no programme-wide static Gemini-only allow-list. Invalid provider selection does not silently fall back, and anonymous Local Demo is an explicit route, not a provider fallback. |
| External data consent/privacy | **BLOCKED** | No provider-specific external-processing consent/notice or data-class gate was found. Bounded context and credential filtering do not satisfy Google's Unpaid Services restriction on sensitive, confidential, or personal data. |
| Genuine Gemini/VOKKI response | **NOT TESTED / BLOCKED** | No live generation request was attempted, as required for this audit. Actual response and VOKKI rendering of genuine Gemini output remain unverified. |

The trust-boundary limitation documented in
[`SECURITY-TRUST-BOUNDARY.md`](../../../PARMAR/SECURITY-TRUST-BOUNDARY.md)
also remains relevant: an in-process caller can supply an `execution_check`
callback such as `lambda: True`; that callback is not independent
authorization. A host-owned egress executor and the approved atomic fence
design are required before protected external dispatch.

## Atomic authorization fence: F-01–F-23 inventory

The 23 IDs in
[`GEMINI-ATOMIC-AUTHORIZATION-FENCE-DESIGN.md`](GEMINI-ATOMIC-AUTHORIZATION-FENCE-DESIGN.md)
are proposed acceptance cases, not an existing named or completed suite. In
this matrix:

- **Proposed** means the requirement appears in the design.
- **Implemented** is scoped to the property in that F case; a neighboring
  component does not count as an implemented egress-fence property.
- **Executed/Passed** describes the named tests from the earlier baseline
  run (367 Python and 85 JavaScript tests passed). That earlier result is
  historical; the current Phase 1L rerun and its one unrelated manifest
  failure are reported in the next section. All runs were offline and are not
  an independent review.
- **Failed** records a current mapped-test failure; historical assertion drift
  is noted where relevant.
- **Partial/Missing** names the unproven part. “Synthetic” means local SQLite,
  fake-provider, or source-assertion evidence only—not independent
  production-topology security proof.

| ID | Proposed | Implemented | Executed | Passed | Failed | Partial / missing coverage; exact test evidence |
|---|---|---|---|---|---|---|
| F-01 Baseline denial | Yes | Partial: runtime NO-GO and route/service denial exist | Yes | Yes | None current | `PARMAR/tests/test_approval_integrity.py::test_approved_chat_no_go_precedes_approval_execution_claim`; `PARMAR/tests/test_approval_integrity.py::test_approved_chat_runtime_no_go_blocks_provider_dispatch`; `PARMAR/tests/test_chat_service.py::test_direct_service_calls_cannot_bypass_unfenced_protected_operations`. Fake-provider/NO-GO tests; no single all-entry-point egress-executor acceptance case. |
| F-02 Trusted request binding | Yes | Partial: session/profile/approval binding exists, no request-bound egress grant | Yes | Yes | None current | `PARMAR/tests/test_session_http.py::test_unknown_or_tampered_persistent_cookie_is_never_authenticated`; `PARMAR/tests/test_conversation_http.py::test_client_cannot_override_conversation_owner`; `PARMAR/tests/test_approval_integrity.py::test_approval_is_bound_to_original_request_and_consumed_once`. No provider/model/context/consent/policy-version grant binding. |
| F-03 No caller-supplied authorization | Yes | Missing: no host-owned egress boundary | Yes, for adjacent checks | Yes, for adjacent checks | None current | `PARMAR/tests/test_chat_service.py::test_external_chat_requires_trusted_execution_revalidation_before_dispatch`; `PARMAR/tests/test_chat_service.py::test_direct_service_calls_cannot_bypass_unfenced_protected_operations`. These do not prove an unforgeable executor; [`SECURITY-TRUST-BOUNDARY.md`](../../../PARMAR/SECURITY-TRUST-BOUNDARY.md) explicitly says a direct in-process caller can supply a callable. |
| F-04 Consent/data minimization | Yes | Partial: memory/context controls exist; external Gemini disclosure consent is absent | Yes | Yes, for adjacent checks | None current | `PARMAR/tests/test_conversation_http.py::test_revoked_consent_and_anonymous_chat_receive_no_authenticated_memory`; `PARMAR/tests/test_conversation_http.py::test_authenticated_chat_ignores_browser_and_irrelevant_saved_memory`; `PARMAR/tests/test_chat_service.py::test_recent_conversation_is_bounded_redacted_and_role_allow_listed`. No recipient/purpose/data-class egress-consent or multimodal exclusion test. |
| F-05 Human approval binding | Yes | Partial: PARMAR approval is bound/one-use; no atomic tie to provider dispatch | Yes | Yes | None current | `PARMAR/tests/test_approval_integrity.py::test_approval_is_bound_to_original_request_and_consumed_once`; `PARMAR/tests/test_approval_integrity.py::test_approval_for_one_review_cannot_be_used_for_another_request`; `PARMAR/tests/test_approval_integrity.py::test_concurrent_approval_consumption_succeeds_only_once`. No transaction binds approval to actual Gemini dispatch start. |
| F-06 Revocation wins race | Yes | Partial: local protected-effect ordering only | Yes | Yes | None current | `PARMAR/tests/test_account_binding_atomic_rehearsal.py::test_protected_local_effect_is_serialized_before_or_denied_after_disable`; `PARMAR/tests/test_account_binding_atomic_rehearsal.py::test_concurrent_protected_effect_and_disable_have_a_single_database_order`. Synthetic SQLite/local effects; no provider-handoff serialization evidence. |
| F-07 Revocation in flight | Yes | Missing: no authorized in-flight external request | Yes | Yes, for NO-GO assertion | None current | `PARMAR/tests/test_approval_integrity.py::test_identity_revocation_during_provider_call_withholds_later_release`. Despite its name, the test asserts current runtime NO-GO and `provider_calls == []`; it does not start a provider call or prove in-flight revocation behavior. |
| F-08 Stale monotonic fence | Yes | Partial: synthetic outbox lease epoch only | Yes | Yes | None current | `PARMAR/tests/test_account_binding_atomic_rehearsal.py::test_expired_outbox_lease_fences_old_worker_and_retry_is_idempotent`; `PARMAR/tests/test_account_binding_atomic_rehearsal.py::test_fenced_outbox_update_rolls_back_inserted_effect`. Synthetic worker/outbox tests; no stale-generation check at a Gemini egress executor. |
| F-09 Restart/restore continuity | Yes | Missing: no monotonic egress fence/restore epoch | Adjacent test only | Adjacent test passed | None current | Adjacent only: `PARMAR/tests/test_session_http.py::test_persistent_session_cookie_resolves_after_server_state_reinitialization`. No test for egress counter rollback, stale worker after restore, failover, or epoch advance. |
| F-10 Idempotency/duplicates | Yes | Partial: outbox and approval idempotency only | Yes | Yes | None current | `PARMAR/tests/test_account_binding_atomic_rehearsal.py::test_expired_outbox_lease_fences_old_worker_and_retry_is_idempotent`; `PARMAR/tests/test_approval_integrity.py::test_owner_can_cancel_pending_approval_idempotently_and_replay_stays_denied`. No duplicate Gemini request/timeout deduplication test. |
| F-11 Approval-consumption atomicity | Yes | Partial: single-use approval state, no dispatch transaction | Yes | Yes | None current | `PARMAR/tests/test_approval_integrity.py::test_concurrent_approval_consumption_succeeds_only_once`; `PARMAR/tests/test_approval_integrity.py::test_approval_is_bound_to_original_request_and_consumed_once`; local transaction analogue `PARMAR/tests/test_account_binding_atomic_rehearsal.py::test_disable_is_one_transaction_for_epoch_session_approval_audit_and_outbox`. No durable atomic approval-to-egress transition. |
| F-12 Crash-before-dispatch recovery | Yes | Partial: synthetic outbox recovery only | Yes | Yes | None current | `PARMAR/tests/test_account_binding_atomic_rehearsal.py::test_delivery_crash_rolls_back_effect_and_completion_then_retry_succeeds`; `PARMAR/tests/test_account_binding_atomic_rehearsal.py::test_fenced_outbox_update_rolls_back_inserted_effect`. Synthetic local effects; no provider permit/handoff recovery. |
| F-13 Ambiguous external acknowledgement | Yes | Missing: no durable `UNKNOWN` egress state or no-retry reconciliation | No direct test | No direct pass | None current | No test simulates bytes handed to a provider followed by lost acknowledgement/crash. Adjacent transport test `PARMAR/tests/test_chat_http_provider.py::test_timeout_and_network_errors_are_normalized` does not prove whether bytes were sent. |
| F-14 Known pre-egress failure | Yes | Partial: config/network errors normalized; no durable sent/not-sent evidence | Yes | Yes | Historical assertion drift corrected | `PARMAR/tests/test_chat_http_provider.py::test_http_errors_are_normalized_without_returning_credentials`; `PARMAR/tests/test_chat_http_provider.py::test_timeout_and_network_errors_are_normalized`; `PARMAR/tests/test_chat_http_provider.py::test_missing_configuration_raises_safely_and_router_fails_closed`; `PARMAR/tests/test_chat_http_provider.py::test_blocked_or_approval_required_request_never_opens_http_connection`. Tests use fake transport. The initial service assertion expected generic unavailable for HTTP 401; it now matches the explicit authentication status. |
| F-15 Coordinator/audit/policy outage | Yes | Partial: selected storage failures deny before provider; no fence coordinator | Yes | Yes | None current | `PARMAR/tests/test_conversation_http.py::test_storage_unavailable_does_not_create_conversation_or_call_chat_provider`; `PARMAR/tests/test_chat_service.py::test_unavailable_durable_memory_fails_closed_before_provider`; `PARMAR/tests/test_approval_integrity.py::test_approved_chat_fails_closed_when_approval_state_cannot_be_checked`. No shared fence/audit/lock outage matrix. |
| F-16 Output safety/release | Yes | Partial: safety validators and release contract exist; no live Gemini release | Yes | Yes | None current | `PARMAR/tests/test_response_safety.py::test_invalid_empty_and_oversized_output_is_blocked`; `PARMAR/tests/test_response_safety.py::test_action_directive_is_reviewed_not_authorized`; `PARMAR/tests/test_voki_contract.py::test_release_requires_completed_provider_output_and_response_safety_pass`; `PARMAR/tests/test_voki_interface.js::"a non-PASS provider response is withheld even if the response includes candidate text"`. Fakes/contracts only; no genuine Gemini response. |
| F-17 Revocation after response, before release | Yes | Partial: callback recheck after provider; no durable policy-epoch release check | Yes | Yes | None current | `PARMAR/tests/test_chat_service.py::test_execution_authorization_is_rechecked_after_provider_before_release`. In-process fake-provider check; does not test approved Gemini dispatch, durable epoch, or persistence/release race. |
| F-18 No provider/model switching | Yes | Partial: explicit failure/no-fallback paths exist; no complete Gemini-only error matrix | Yes | Yes | None current | `PARMAR/tests/test_chat_orchestration.py::test_unavailable_explicit_provider_does_not_fall_back`; `PARMAR/tests/test_chat_orchestration.py::test_external_guard_rejects_whole_candidate_set_without_local_fallback`; `PARMAR/tests/test_provider_readiness.py::test_gemini_readiness_keeps_missing_key_and_unknown_model_blocked`. Does not enforce the whole application as Gemini-only; some tests exercise generic providers. |
| F-19 Secret/telemetry hygiene | Yes | Partial: selected response/audit redaction tests exist | Yes | Yes | None current | `PARMAR/tests/test_chat_service.py::test_provider_prompt_and_context_do_not_expose_credentials`; `PARMAR/tests/test_chat_service.py::test_provider_response_credentials_are_sanitized_before_returning`; `PARMAR/tests/test_chat_service.py::test_validator_output_is_audited_without_prompt_or_response_text`; `PARMAR/tests/test_response_safety.py::test_response_validation_audit_contains_only_allowlisted_metadata`. No end-to-end browser/log/metrics/artifact audit. |
| F-20 Anonymous Local Demo separation | Yes | Partial: anonymous local path is tested, but not the complete adversarial matrix | Yes | Yes | None current | `PARMAR/tests/test_session_http.py::test_forged_cookie_and_anonymous_post_remain_local_demo`; `PARMAR/tests/test_chat_service.py::test_local_default_provider_routing_is_deterministic`; `PARMAR/tests/test_chat_service.py::test_local_demo_discloses_that_it_does_not_generate_conversational_answers`; `PARMAR/tests/test_conversation_http.py::test_local_demo_chat_remains_ephemeral_and_preserves_browser_context`. No consolidated forged-provider/research/replay zero-egress acceptance case. |
| F-21 External config/free policy | Yes | Partial: exact-model metadata and generic auth/free-policy gates exist; Gemini-only env policy is missing | Yes | Yes | None current | `PARMAR/tests/test_provider_readiness.py::test_gemini_free_tier_readiness_keeps_configuration_authorization_and_reachability_distinct`; `PARMAR/tests/test_provider_readiness.py::test_gemini_readiness_keeps_missing_key_and_unknown_model_blocked`; `PARMAR/tests/test_provider_readiness.py::test_external_authorization_environment_builds_only_explicit_single_provider_allowlist`; `PARMAR/tests/test_provider_readiness.py::test_external_authorization_alone_does_not_override_paid_provider_policy`. The allow-list test explicitly accepts both `openai` and `gemini`; project billing/quota is not tested. |
| F-22 VOKKI contract integrity | Yes | Partial: VOKKI contract/render gates exist; no real Gemini contract | Yes | Yes | Historical source-pattern assertions corrected | `PARMAR/tests/test_voki_contract.py::test_release_requires_completed_provider_output_and_response_safety_pass`; `PARMAR/tests/test_voki_interface.js::"VOKKI sends through the chat API and releases only a passing response"`; `PARMAR/tests/test_voki_interface.js::"a non-RELEASED lifecycle cannot display or speak a candidate response"`. The three prior failures in `test_voki_state.js` were source-pattern assertions that looked for behavior inline in `bindEvents()`; updated assertions follow `startNewChat()`. Still no browser/live Gemini acceptance. |
| F-23 Recovery/reconciliation | Yes | Partial: local approval/outbox recovery only | Yes | Yes | None current | `PARMAR/tests/test_account_binding_atomic_rehearsal.py::test_delivery_crash_rolls_back_effect_and_completion_then_retry_succeeds`; `PARMAR/tests/test_account_binding_atomic_rehearsal.py::test_expired_outbox_lease_fences_old_worker_and_retry_is_idempotent`; `PARMAR/tests/test_session_http.py::test_persistent_logout_remains_revoked_after_manager_restart`. Synthetic/local persistence; no Gemini egress `UNKNOWN` reconciliation or external-ack recovery. |

No independent security review has been completed for any row. Passing tests
are repository test evidence, not independent review evidence. No F-ID
acceptance suite exists, and no F-01–F-23 case is complete as proposed against
a real host-owned Gemini egress executor and supported deployment topology.

## Module maturity snapshot

This is a bounded baseline, not a claim that the full ecosystem is integrated.

| Module | Current state | Gemini/shared-engine evidence |
|---|---|---|
| PARMAR Chats | Existing interface/service and local path; protected authenticated provider path remains NO-GO. | **Blocked** |
| VOKKI | Existing chat contract, UI, local speech controls, and release-gated rendering; real provider response not verified. | **Blocked** |
| Agent Studio | Draft/limited foundation; no approved shared Gemini integration established. | **Planned / blocked** |
| Workflow Builder | Draft-only workflow foundation; no approved Gemini execution integration established. | **Planned / blocked** |
| Knowledge Hub | Browser/local-scoped functionality; no governed external Gemini integration established. | **Partial / not integrated** |
| Learning Workspace | Browser/local-scoped functionality; no governed external Gemini integration established. | **Partial / not integrated** |
| Data & Analytics Studio | No dedicated shared-engine AI integration evidenced. | **Not integrated** |
| Marketplace | Discovery/install capability is unavailable; no approved AI-assisted Marketplace capability evidenced. | **Not integrated** |
| Future modules | No evidence of shared-engine consumption or acceptance. | **Not tested** |

## Offline test results

The following scoped suites were executed offline during this Phase 1L
recheck; provider tests use fake/injected transports and did not contact Google:

- Core Python provider/Chat/VOKKI contracts:
  `python -m pytest -q PARMAR/tests/test_provider_readiness.py PARMAR/tests/test_vendor_chat_providers.py PARMAR/tests/test_chat_http_provider.py PARMAR/tests/test_chat_orchestration.py PARMAR/tests/test_chat_service.py PARMAR/tests/test_voki_contract.py`
  — **203 passed, 0 failed, 0 skipped**.
- Broader Python authorization, session, response-safety, and governance
  regression selection:
  `python -m pytest -q PARMAR/tests/test_provider_readiness.py PARMAR/tests/test_vendor_chat_providers.py PARMAR/tests/test_chat_http_provider.py PARMAR/tests/test_chat_orchestration.py PARMAR/tests/test_chat_service.py PARMAR/tests/test_conversation_http.py PARMAR/tests/test_approval_integrity.py PARMAR/tests/test_session_http.py PARMAR/tests/test_response_safety.py PARMAR/tests/test_voki_contract.py PARMAR/tests/test_account_binding_atomic_rehearsal.py PARMAR/tests/test_specialist_approval_validator.py`
  — **366 passed, 1 failed, 0 skipped**. The failure is
  `test_activation_and_review_packages_are_complete`: the pre-existing
  modified `.github/approval/ACTION-REGISTER.md` and
  `.github/approval/SPECIALIST-ONBOARDING.md` no longer match their recorded
  digests in `.github/approval/review-artifact-manifest.json`. Both files were
  already modified in the worktree before this audit. This governance-manifest
  mismatch is unrelated to Gemini and was not changed.
- VOKKI JavaScript:
  `node --test PARMAR/tests/test_voki_interface.js PARMAR/tests/test_voki_state.js`
  — **85 passed, 0 failed, 0 skipped**.

### Review of the two test-only changes

- [`test_chat_http_provider.py`](../../../PARMAR/tests/test_chat_http_provider.py):
  changing the response assertion to `PROVIDER_AUTHENTICATION_FAILED` is
  accurate for the test's fake HTTP 401. The adapter maps 401/403 to
  `ProviderAuthenticationError`, and orchestration deliberately returns the
  sanitized authentication-specific status. The key-redaction assertion
  remains. This proves response normalization with a fake transport only; it
  does not prove live Google authentication or server-process credential
  access.
- [`test_voki_state.js`](../../../PARMAR/tests/test_voki_state.js): moving
  assertions from inline code in `bindEvents()` to `startNewChat()` matches the
  existing event binding (`bindEvents()` registers `startNewChat()`). The
  concern is test strength: these checks inspect source text and handler
  wiring, not a browser interaction/state transition. They should not be
  counted as independent runtime or security evidence.

The initial run exposed one outdated expectation that mapped an HTTP 401 to
generic unavailability instead of the existing sanitized
`PROVIDER_AUTHENTICATION_FAILED` status, plus three VOKKI tests that searched
for `startNewChat()` behavior inline in `bindEvents()` after that behavior had
been extracted into its own function. The tests were corrected to assert the
existing contracts. No runtime implementation was changed. The full repository
test suite, browser visual acceptance, mobile/real-device behavior, real audio,
and live Gemini generation were **not tested**.

## Outstanding security, privacy, and operations gaps

1. No appointed independent reviewer identities or formal approvals are
   recorded. The Product Owner decision route is not represented in the
   current approval role schema.
2. No approved data-category/consent/notice/retention policy establishes what
   may be sent to Google. Free Tier terms prohibit submitting sensitive,
   confidential, or personal information. Current messages, recent
   conversation context, and consented memory may contain such data; no
   external-provider-specific notice/consent gate currently controls dispatch.
   Do not send private memory, files, images, or conversation history until
   independently reviewed and explicitly authorized.
3. No independent proof establishes that the actual Google project is Free
   Tier, that the selected model has available quota, or that paid usage is
   impossible for the configured project.
   Readiness currently emits a static `FREE_QUOTA_AVAILABLE` status despite
   lacking project/quota evidence. The existing 429 string matching may also
   conflate a spend-based `RESOURCE_EXHAUSTED` response with exhausted Free
   Tier quota; this requires Provider Compatibility review and focused tests
   before any later enablement.
4. No host-owned atomic egress executor, monotonic fence, or tested
   revocation-vs-dispatch linearization exists. The runtime guard must remain
   NO-GO.
5. Generic provider authorization is not inherently Gemini-only. Preserve
   existing adapter code, but constrain future authorization and routing to
   the one approved Gemini provider/model and text-generation capability.
6. External acknowledgement ambiguity, cross-process concurrency, restart and
   restore recovery, and comprehensive zero-egress tests remain unproven.
7. Independent Security re-review, Provider Compatibility review,
   Privacy/Legal review, Operations readiness review, and conditional Data
   Model review are outstanding.

## Safe sequence and acceptance criteria

1. Obtain the attributable Product Owner decision and the required
   independent reviewer identities through the existing governance process.
   Record decisions in the formal register only after the actual authorities
   decide.
2. Obtain scoped Provider Compatibility, Privacy/Legal, and Operations
   decisions. Operations must independently establish Free Tier project and
   billing controls, quota/rate constraints, supported deployment topology,
   secret handling, and disable/recovery procedures.
3. Have independent Security approve the atomic fence trust boundary and
   ordering semantics. Decide whether persistent schema changes are necessary;
   obtain Data Model review if so.
4. Only after those approvals, implement a host-owned egress executor and
   Gemini-only authorization enforcement while leaving runtime NO-GO in
   place. Preserve Local Demo and all existing adapters, but prohibit
   non-Gemini routing for this programme.
5. Build the **shared PARMAR AI engine** as the sole governed client of that
   executor: exact Gemini/model/capability policy, text-only request
   validation, consent/context minimization, response normalization, safety
   release, quota/error handling, cancellation semantics, audit/usage metadata,
   and no fallback. Keep generation separate from memory writes, tools,
   authorization, and consequential actions.
6. Integrate **PARMAR Chats** as the first thin consumer of the shared engine.
   Preserve Local Demo as an explicit separate mode; test authenticated
   request binding, context, multilingual behavior, errors, retries only as
   new authorized requests, and response-safety release. Keep runtime NO-GO
   active until its separate gate is met.
7. Integrate **VOKKI** through the same chat contract after the shared engine
   and Chats contracts pass. Preserve the existing VOKKI identity and
   release lifecycle; add browser-level desktop/mobile checks and only claim
   voice capabilities that have been independently tested. Do not create a
   second Gemini path.
8. Enable **future modules individually** only after their own permissions,
   data classes, tool/action boundaries, and human-approval requirements are
   approved. Agent Studio, Workflow Builder, Knowledge Hub, Learning
   Workspace, Data & Analytics Studio, Marketplace, and later modules must
   each consume the shared interface and receive module-specific tests; do
   not report ecosystem-wide integration before that evidence exists.
9. Implement and execute F-01–F-23 using the supported topology, including
   independent-process race tests, crash/restore tests, actual-executor stale
   fence rejection, ambiguous-ack behavior, secret redaction, and zero-egress
   assertions. Require all tests to pass before independent Security
   re-review.
10. Obtain a separate explicit authorization for one minimal, non-sensitive
    live request only after every governance, privacy, Operations, provider,
    fence, and test gate is GO. Verify the genuine response through PARMAR's
    release contract and VOKKI rendering. Do not retry an ambiguous request or
    switch providers/models.
11. Keep deployment/release separately blocked pending Release Authority
    approval and the release evidence.

**GO criteria for a future isolated live test:** attributable scoped approvals;
verified Free Tier project and exact model eligibility; Gemini-only policy;
approved consent/data scope; host-owned atomic executor and independently
reviewed topology; all mandatory F-01–F-23 and existing regression suites
passing; no unresolved ambiguous egress; user-authorized minimal request; and
safe secret-free evidence.

**Current decision: NO-GO.** Runtime remains NO-GO and implementation
authorization remains NOT AUTHORIZED. No approval or failed test can be
bypassed to reach a live response.

## Changes and boundaries

Updated only `GEMINI-PROGRAMME-BASELINE-AUDIT.md` for this Phase 1L recheck.
The review-request and atomic-fence design documents remain existing drafts
and were not changed in this phase.

Prior baseline test-only changes reviewed (not changed during this continuation):

- `PARMAR/tests/test_chat_http_provider.py`
- `PARMAR/tests/test_voki_state.js`

This Phase 1L recheck changed documentation only. No application or test
source, provider, UI, authorization, privacy, environment, approval-register,
or runtime configuration was changed. No secret value was printed, logged,
copied, or recorded. No live request, staging, commit, push, merge, or
deployment was performed.
