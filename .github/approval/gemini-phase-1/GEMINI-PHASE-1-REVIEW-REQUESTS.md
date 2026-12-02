# PARMAR Gemini Enablement — Phase 1 Review Request Drafts

**Status:** Drafts for nomination and review planning only. No reviewer is
appointed, no decision is requested from a named person, and no approval is
granted by this document.

**Scope boundary:** PARMAR-mediated Gemini text generation only, using the
existing `GeminiChatProvider` and exact currently allow-listed model
`gemini-3.5-flash-lite`. This is not authorization to enable Gemini, authenticated
chat, image input, search, tools, action execution, another provider/model,
paid billing, automatic retries, or fallback.

**Current stop state:** `require_atomic_authorization_fence` remains an
unconditional fail-closed guard for authenticated chat and related protected
operations. External authorization is fail-closed. The configured default
provider remains Local Demo unless changed through separately approved
configuration. These drafts do not alter any of those controls.

## Shared technical and privacy facts for reviewers

- The existing request path is VOKKI → `POST /api/chat` →
  `ChatService` → orchestration/router → `GeminiChatProvider` → PARMAR
  response-safety/release checks → VOKKI contract and renderer.
- Gemini's adapter posts to the Google Gemini Developer API `generateContent`
  endpoint using the server-side `GEMINI_API_KEY`. The key must never be
  included in a prompt, browser request, application response, log, audit
  record, review evidence, or screenshot.
- The adapter currently sends the sanitized current prompt (including recent
  text turns where supplied), a system instruction containing response
  preferences/custom instructions and PARMAR-provided policy/safety context,
  and retrieved user memory when present. Memory is marked untrusted. Images,
  search results, identity/session identifiers, and tool calls are outside
  this Gemini text-only request scope. Reviewers must verify the exact payload
  again against the reviewed commit.
- Sending prompt and included context to Google is an external disclosure.
  Content may contain personal, confidential, or sensitive information even
  after credential redaction. Scope must be minimized and disclosed to the
  user; do not send data until a reviewed purpose, data-class policy, notice,
  and applicable user consent are established. Google processing, retention,
  and use are subject to the applicable Google API terms and the project's
  actual billing/data-use tier; this package makes no legal determination.
- Official Google AI Studio documentation checked 2026-12-01 lists
  `gemini-3.5-flash-lite` as stable and standard Free Tier text input/output
  as free. It lists Standard Paid Tier rates of USD $0.30 per million input
  tokens and $2.50 per million output tokens. Google says Free Tier content
  may be used to improve its products; model-level Free Tier eligibility is
  not proof of this project's billing tier, billing attachment, quota, key
  validity, or reachability. Quotas vary and are not guaranteed. The current
  official references are the
  [model page](https://ai.google.dev/gemini-api/docs/models/gemini-3.5-flash-lite),
  [pricing page](https://ai.google.dev/gemini-api/docs/pricing),
  [billing page](https://ai.google.dev/gemini-api/docs/billing), and
  [rate-limit page](https://ai.google.dev/gemini-api/docs/rate-limits).
  Operations must verify project-specific status before any later request.
- Failure behavior proposed for review: report the actual normalized
  authentication, quota/rate-limit, model, timeout, transport, or response
  failure; never expose credentials or unsafe raw diagnostics. Do not retry
  an ambiguous external request automatically. Do not switch provider/model,
  use a paid option, or present Local Demo as generated AI. Local Demo remains
  an explicitly labeled deterministic demo, not a fallback answer.
- Proposed security posture: server-owned identity and request binding; current
  consent and approval checks; authoritative revocation ordering; monotonic
  executor-enforced fences; idempotency; fail-closed storage/audit behavior;
  no provider egress before authorization; provider output treated as
  untrusted; PARMAR response-safety and authoritative release contract remain
  mandatory.
- Candidate evidence must be rebound to the exact reviewed commit and file
  digests under the existing `.github/approval/` process. These drafts and
  their current worktree are not formal approval records. The reviewer
  identity register and approval register were empty at inspection; no
  identities or approvals are supplied here.

### Current configuration gates (informational; do not change in Phase 1)

| Name | Existing role / Phase 1 constraint |
|---|---|
| `PARMAR_EXTERNAL_CHAT_ENABLED` | Master external-chat authorization; remains disabled. |
| `PARMAR_EXTERNAL_CHAT_ALLOWED_PROVIDERS` | Future exact allow-list must contain only `gemini`; not activated here. |
| `PARMAR_EXTERNAL_CHAT_ALLOWED_CAPABILITIES` | Future scope is only `text_generation`; not activated here. |
| `PARMAR_EXTERNAL_CHAT_ALLOW_SINGLE_PROVIDER` | Single-provider authorization gate; remains disabled. |
| `PARMAR_CHAT_PROVIDER` | Server-side provider selection; current default is `local-demo`. |
| `PARMAR_GEMINI_MODEL` | Adapter model setting; exact currently allow-listed value is `gemini-3.5-flash-lite`. |
| `GEMINI_API_KEY` | Server-side secret only. Its value is never requested or written in these artifacts. |
| `PARMAR_GEMINI_ENDPOINT` | Optional adapter endpoint override; no override is approved by this Phase 1 draft. |
| `PARMAR_VERIFIED_MULTI_MODEL_EXTERNAL_ENABLED` | Keep unset/false; multi-model behavior is outside scope. |

## Request A — Accountable Product Owner

**Recipient:** `[Nominate through the organization's authority process; do not
send to a placeholder or infer identity.]`

**Route status:** No Product Owner identity or appointment evidence is recorded.
The existing `.github/approval/` specialist identity and decision schemas do
not include Product Owner. Request A must not be sent as a formal approval
request until an organization-authorized appointing authority and independent
verification route are evidenced, and the formal decision-record mechanism is
approved. The proposed route is documented in
[`SPECIALIST-ONBOARDING.md`](../SPECIALIST-ONBOARDING.md#21-product-owner-decision-route-proposal-not-yet-authorized).

### Exact decision required

For each decision item below, return `APPROVED`, `REJECTED`, or
`NEEDS_CHANGES`, rationale, evidence, conflicts, conditions, and limitations.
These decisions establish product scope only; they do not authorize
implementation, configuration, runtime enablement, live generation, or
deployment.

### Decision scope and required review dimensions

| Required dimension | Draft scope for Product Owner decision |
|---|---|
| Scope | Decide whether the initial external AI programme is limited to Google Gemini as the sole authorized external provider, for text generation only using exact model `gemini-3.5-flash-lite`; this is product scope, not technical authorization. |
| Data sent / privacy implications | Current prompt and any included recent text turns, response preferences/custom instructions, PARMAR-supplied policy/safety context, and optional retrieved user memory may be sent to Google. Treat as external disclosure that may contain personal or confidential information. Define allowed/prohibited data and user notice/consent. |
| Free tier / quota | Decide whether policy is strictly ₹0 / Google Free Tier only, with no paid billing, paid model, credit purchase/top-up, paid fallback, or automatic tier change. Product approval cannot prove the actual Google project tier or quota; Operations must independently verify these. |
| Failure / fallback | No silent provider switching, no paid model, and no automatic retry after ambiguous egress. Present clear provider-specific status. Keep Local Demo visibly deterministic and never label it as Gemini/AI. |
| Security risks / mitigations | Risks include unintended data disclosure, consent/revocation races, replay/duplicate egress, prompt injection, unsafe output, misleading provider claims, and service denial from quota. Mitigate through narrow data scope, explicit consent, atomic fence, single-provider routing, response safety, release gating, and bounded operational monitoring. |
| Evidence required | Separate recorded outcomes for each proposed decision ID below, with exact scope, rationale, evidence, conflicts, conditions, and limitations; bind to reviewed commit/digests. PO decisions do not certify technical enforcement, legal acceptability, security, operations, or release readiness. |

#### Proposed Product Owner decision IDs (draft agenda only)

| Draft ID | Decision required |
|---|---|
| GPO-01 — Sole external provider | Approve/reject Gemini as the only external AI provider in the initial programme; explicitly exclude other vendors and provider switching. |
| GPO-02 — Preserve adapters, narrow authority | Approve/reject preservation of existing non-Gemini adapter source while requiring the Gemini programme to deny their authorization, selection, routing, execution, and fallback. This does not certify that technical controls enforce the policy. |
| GPO-03 — Zero-paid boundary | Approve/reject strict ₹0 / Free Tier Only: no paid model/tier, billing attachment, credit purchase/top-up, automatic upgrade, paid fallback, or automatic paid request. Confirm acceptance of the Free Tier's documented data-use condition; project billing/tier and quota must be separately verified by Operations. |
| GPO-04 — Chats and VOKKI | Decide scope and sequencing for the shared PARMAR engine, PARMAR Chats, then VOKKI as a PARMAR-governed consumer. Confirm that VOKKI may display only released responses and that Local Demo remains explicitly labelled and is never a fallback presented as generated AI. |
| GPO-05 — Later module priorities | Rank or defer Agent Studio, Workflow Builder, Knowledge Hub, Learning Workspace, Data & Analytics Studio, and approved Marketplace capabilities. Specify the user/product value and scope for each; require individual permissions, data boundaries, safety/approval controls, and acceptance evidence. Do not treat this decision as module integration approval. |
| GPO-06 — Users, data, notice, failures | Identify eligible users/use cases, allowed and prohibited data classes, context/memory inclusion, user notice and consent behavior, retention expectations, and user-facing quota/provider failure handling. Privacy/Legal must independently review legal and data-handling acceptability. |

### Proposed response form

For each decision ID: `APPROVED`, `REJECTED`, or `NEEDS_CHANGES`, with
rationale, exact scope, conditions, limitations, evidence links, decision
timestamp, authority basis, and conflicts. The organization must first approve
the attributable record route described in
[`SPECIALIST-ONBOARDING.md`](../SPECIALIST-ONBOARDING.md#21-product-owner-decision-route-proposal-not-yet-authorized);
until then, responses remain draft correspondence and must not be represented
as formal approvals. The current formal specialist schemas do not list
Product Owner.

## Request B — Independent Security Reviewer

**Recipient:** `[Nominate only after authority, affiliation, and independence
verification.]`

### Exact decision required

Decide whether the proposed request-bound atomic authorization fence and its
test/acceptance criteria are sufficient to permit a later, separately
implemented and reviewed Phase 2 to reconsider (not remove by this review)
the authenticated-chat NO-GO. Identify unresolved threats or conditions.

### Decision scope and required review dimensions

| Required dimension | Draft scope for Security decision |
|---|---|
| Scope | Gemini text generation only through PARMAR/VOKKI using the reviewed `GeminiChatProvider` and exact `gemini-3.5-flash-lite` model. No other external capability or provider. |
| Data sent / privacy implications | Review egress of prompt, bounded recent text, preferences/instructions, policy/safety context, and optional untrusted retrieved memory to Google. Confirm no secrets, identifiers, images, tools, or unrelated data are sent; assess disclosure, redaction limits, logging, and exfiltration risks. |
| Free tier / quota | Treat static FREE eligibility as non-authorizing metadata. Require independent project billing-tier/quota evidence; paid-project rates and changing limits are a security/abuse and cost-control risk. |
| Failure / fallback | No automatic retry after egress may have occurred; ambiguous acknowledgement becomes `UNKNOWN` and is withheld/quarantined. No paid fallback, model/provider switch, or Local Demo response represented as generated output. |
| Security risks / mitigations | Review spoofed caller callbacks, TOCTOU, stale session/identity/consent, approval replay, revocation races, cross-process writers, stale workers, restore/rollback fence reuse, duplicate calls, compromised logs/secrets, prompt injection, unsafe output, and denial-of-service. Require a host-owned egress executor and fail-closed runtime NO-GO for unsupported topology. |
| Evidence required | Threat model and trust-boundary diagram; selected supported topology and linearization semantics; proof that revocation and dispatch serialize; race/crash/recovery test results; actual-executor stale-fence rejection; zero-egress tests for denied paths; secret-redaction evidence; independent review of exact commit and digests; residual-risk disposition. Synthetic rehearsal alone is insufficient. |

### Proposed response form

`APPROVED`, `REJECTED`, or `NEEDS_CHANGES`, with rationale, conditions,
limitations, conflicts, exact commit/file digests, attributable GitHub review,
and residual-risk disposition through the existing formal governance process.
No approval is implied by this draft.

## Request C — Independent Provider Compatibility Reviewer

**Recipient:** `[Nominate only after provider-compatibility authority and
independence verification.]`

### Exact decision required

Decide whether the existing Gemini adapter's API/model request, response and
error handling are compatible with the proposed PARMAR contract for this exact
single-provider text-generation use, and specify any adapter or operational
conditions for a later isolated live test.

### Decision scope and required review dimensions

| Required dimension | Draft scope for Provider Compatibility decision |
|---|---|
| Scope | Google Gemini Developer API `generateContent`, PARMAR `GeminiChatProvider`, exact `gemini-3.5-flash-lite`; text input/output only. No other model, endpoint override, provider, or capability. |
| Data sent / privacy implications | Inspect the actual request body and headers: prompt/recent text, system instruction/preferences/policy context, optional untrusted memory, and server-side API credential header. Confirm no image, browser credential, identity/session ID, or tool invocation is added. Document Google API data-use/retention terms for the selected tier for Privacy/Legal review. |
| Free tier / quota | Verify official model/pricing documentation and current rate limits; do not treat repository metadata as a live project check. Require Operations to evidence Free Tier project, quota state, and billing safeguards. Paid Tier rates may apply otherwise. |
| Failure / fallback | Validate response parsing, authentication, rate/quota, model-not-found, malformed/empty output, timeout, transport, and ambiguous post-send timeout mapping. Require no automatic fallback or ambiguous retry; user-visible errors must not reveal secrets. |
| Security risks / mitigations | Risks include incorrect endpoint/model selection, key exposure, API key in URL/logs, redirect leakage, prompt/context over-sharing, response truncation/malformed candidates, retries that duplicate cost or disclosure, and provider-specific status changes. Require HTTPS, server-only header credential, redaction, bounded response/timeout, exact allow-list, and evidence against exact API behavior. |
| Evidence required | Adapter contract tests with network disabled; official API/model/pricing/terms references current at review; sanitized request-shape evidence; secret non-disclosure tests; status/error mapping tests; no-fallback tests; isolated non-sensitive one-request live evidence only after every gate and separate authorization; exact commit/digests. |

### Proposed response form

`APPROVED`, `REJECTED`, or `NEEDS_CHANGES`, naming the API surface, exact
model, accepted configuration, tested error classes, evidence, conditions,
and limitations. Existing Provider Compatibility materials cover OIDC and do
not constitute this Gemini review.

## Request D — Qualified Privacy/Legal Reviewer

**Recipient:** `[Organization must nominate a qualified reviewer for the
applicable jurisdiction(s); do not infer legal authority.]`

### Exact decision required

Decide whether the proposed user notice, consent, data minimization, Google
processing terms, retention, deletion, and data-class restrictions are
acceptable for sending the scoped VOKKI text/context to Google, or identify
required changes. State jurisdictional scope and legal assumptions.

### Decision scope and required review dimensions

| Required dimension | Draft scope for Privacy/Legal decision |
|---|---|
| Scope | Gemini text generation only; PARMAR/VOKKI to the Google Gemini Developer API; exact reviewed model `gemini-3.5-flash-lite`; no other provider/capability. |
| Data sent / privacy implications | Potentially user prompt, recent conversation text, custom instructions/preferences, policy/safety context, and optional retrieved memory. These may contain personal, confidential, regulated, or third-party data. Sanitization does not remove all personal data. Determine permitted classes, notice/consent, legal basis, processor terms, data location, retention/use, data-subject rights, and deletion/backup implications. |
| Free tier / quota | Free Tier eligibility is not legal or billing confirmation. Confirm the selected Google project's tier and applicable terms. Paid-project rates may apply; quotas are variable and not guaranteed. |
| Failure / fallback | No silent alternative recipient/provider or paid model. On missing/withdrawn consent, provider unavailability, quota, or ambiguous request status, withhold and report status; no automatic retry after possible egress. Local Demo remains distinct and does not masquerade as an external response. |
| Security risks / mitigations | Risks include cross-border disclosure, third-party data, hidden context inclusion, provider retention/training terms, unauthorized replay, stale consent after revocation, excess audit content, and disclosure through logs. Require data minimization, explicit notice/consent, consent version and revocation, no raw prompt/response in audit by default, retention/deletion policy, and contractual/technical controls. |
| Evidence required | Applicable jurisdiction and legal basis; reviewed Google terms/data-use provisions for actual project tier; data-flow and category inventory; proposed notice/consent and withdrawal UX; retention/deletion and incident procedures; controller/processor and cross-border disposition; audit/log minimization; exact commit/digests; explicit conditions/limitations. |

### Proposed response form

`APPROVED`, `REJECTED`, or `NEEDS_CHANGES`, with jurisdiction, legal basis,
terms reviewed, data classes, retention/deletion disposition, conditions,
limitations, and evidence. This draft is not legal advice or legal approval.

## Request E — Independent Operations Reviewer

**Recipient:** `[Nominate only after operations authority, topology scope, and
independence verification.]`

### Exact decision required

Decide whether a specific PARMAR deployment topology and runbook can enforce
the proposed authorization/egress ordering and operate Gemini text generation
within a verified Free Tier project without silent paid use or unsafe recovery.
If no topology has evidence, state NO-GO.

### Decision scope and required review dimensions

| Required dimension | Draft scope for Operations decision |
|---|---|
| Scope | One Gemini text-generation provider/model (`gemini-3.5-flash-lite`) in an isolated PARMAR/VOKKI environment; no production enablement, multi-provider mode, or deployment authorization. |
| Data sent / privacy implications | Operations must inventory prompt/recent text, preference/policy context, and optional memory egress; identify network egress, Google project, secret storage, logs/metrics/traces, retention, and support access. Never capture prompts, responses, key material, or user identifiers unnecessarily in telemetry. |
| Free tier / quota | Independently inspect the actual Google project billing tier, quota/rate limits, spend/billing controls and usage dashboard immediately before any separately approved live request. Repository FREE metadata is not evidence. Stop if project tier/quota is uncertain or paid-tier billing cannot be prevented/authorized. |
| Failure / fallback | Fail closed on storage/audit/control-plane outage. No automatic retry for unknown egress outcome; no provider/model fallback or billing-tier switch. Recover `UNKNOWN` by reconciliation/manual disposition, never by blindly resubmitting. Preserve Local Demo as separate labeled mode. |
| Security risks / mitigations | Risks include compromised or mis-scoped secret, outbound network route changes, concurrent processes bypassing a process-local lock, SQLite/WAL or backup restore rolling back fence counters, stale worker after restart, lost audit events, quota exhaustion and unsafe rollback. Require supported topology, secret rotation, egress allow-list, shared durable coordinator, all-writer control, backup/restore epoch handling, monitoring, disable runbook, and tested recovery. |
| Evidence required | Deployment topology and process/OS identities; file/database/network permissions; proof every provider call traverses the host-owned executor; Free Tier project/quota evidence without exposing key; rate/timeout and billing alerts; backup/restore and process-restart tests; incident/disable/reconciliation runbooks; monitoring fields that omit content/secrets; exact commit/digests. |

### Proposed response form

`APPROVED`, `REJECTED`, or `NEEDS_CHANGES`, naming the supported topology,
deployment boundary, quota/billing evidence, runbook, residual risks, and
conditions. No operations reviewer or deployment approval is currently
identified by this draft.

## Request F — Data Model Reviewer (conditional; issue only if schema changes)

**Recipient:** `[Do not issue unless the selected fence design requires
persistent schema or migration changes and an authorized Data Model reviewer is
nominated.]`

**Issuance condition:** The current design has not selected or proven a
transaction topology. A durable shared authorization/fence coordinator may
require new schema and migration work; if so, Data Model review is required
before implementation. If the final design demonstrably uses no schema change,
do not issue this request solely because it appears in this draft.

### Exact decision required

If schema changes are proposed, decide whether the durable request,
authorization epoch, revocation state, approval consumption, idempotency,
monotonic fencing, dispatch state, and recovery records have correct
constraints, transactions, migration/rollback behavior, and retention.

### Decision scope and required review dimensions

| Required dimension | Draft scope for Data Model decision |
|---|---|
| Scope | Persistence required only for Gemini text-generation request fencing and recovery; no unrelated account/schema redesign. |
| Data sent / privacy implications | Database records should store opaque IDs, required state/version/fence values, timestamps and content-free result codes. Avoid raw prompts, responses, API keys, or unnecessary personal data. If a keyed request digest is needed, review key lifecycle and dictionary-attack risk. Actual prompt/context still goes to Google only under approved consent. |
| Free tier / quota | Schema must not assume a quota is guaranteed or store provider selection that bypasses runtime free-policy checks. Record only the non-sensitive quota/billing decision needed for an auditable gate; paid provider/model use is out of scope. |
| Failure / fallback | Constraints and transaction semantics must prevent duplicate dispatch, stale retries, or state that looks successful after uncertain egress. Unknown states remain explicit and are never silently retried or converted to Local Demo/provider success. |
| Security risks / mitigations | Risks include sequence rollback on restore, uniqueness gaps, transaction split across repositories, stale rows/leases, replay, schema downgrade, WAL/backup inconsistency, unauthorized migration, and over-retention. Require DB constraints, supported isolation, monotonic generation/restore epoch, migration checksum/version, backup/restore tests, and explicit data minimization. |
| Evidence required | Chosen schema/topology; ERD/state transition model; uniqueness/FK/check constraints; migration/rollback/forward-recovery plan; concurrent independent-connection tests; restore/sequence continuity evidence; data inventory/retention; Operations and Security review; exact commit/digests. |

### Proposed response form

`APPROVED`, `REJECTED`, or `NEEDS_CHANGES`, with schema version, exact
migration artifacts, invariants, evidence, conditions, and limitations. No
schema change or Data Model approval is asserted by Phase 1.

## Governance handling for all drafts

1. Do not populate the reviewer identity register with a nominee until an
   authorized organization representative has verified identity, affiliation,
   role authority, and conflicts.
2. Do not place draft text or planning status into `.github/approval/records.json`.
   Only a reviewer-submitted, attributable decision tied to an exact GitHub
   APPROVED review and exact commit/digests can become a formal record.
3. Product Owner's product decision is distinct from specialist approvals.
   The present approval-record schema lists Security, Data Model, Operations,
   Privacy/Legal, Provider Compatibility, and Release Authority; it does not
   list Product Owner. The governance owner must specify an attributable PO
   decision route before treating one as formal evidence.
4. Existing OIDC review packages are not Gemini approvals. These new drafts
   are unbound candidates until reviewed, digest-bound, and submitted through
   the applicable governance controls.
5. Release Authority is intentionally not requested in Phase 1. Release,
   runtime authorization, live generation, and deployment remain separate
   later decisions.

## Exact independent-review action plan

This sequence is proposed for governance-owner execution; it does not name
reviewers or grant approval.

1. **Authorize the Product Owner route and appointment.** An organization
   owner, accountable executive, or governance body with documented
   appointment authority approves the proposed PO decision-record route. A
   separate organization owner/governance authority verifies the nominee
   against the organization's charter/delegation, appointment scope, term,
   identity, and conflicts. The repository administrator administers the
   repository process only unless its separate organizational authority is
   evidenced. If authority cannot be established, stop: do not infer a PO.
2. **Prepare the formal record mechanism.** After route approval, amend the
   existing schemas/role metadata/validator through a separately reviewed
   governance change to support Product Owner decisions without allowing them
   to satisfy specialist gates. Do not write to `records.json` until that
   mechanism is approved and the actual PO is verified. Bind the route change
   and decision artifacts to exact commits/digests.
3. **Product Owner decisions.** Obtain separate attributable decisions on the
   sole-provider boundary, preservation/blocking of non-Gemini adapters,
   strict ₹0 policy, Chats/VOKKI scope and order, future-module priorities,
   eligible users/data categories, notice/consent, and Local Demo/failure UX.
   The PO cannot attest that controls work or authorize a live request.
4. **Provider Compatibility decision.** Verify the exact adapter request
   shape, stable model ID, official API/model/pricing and error behavior as of
   review, text-only restrictions, and no-fallback contract. Record evidence
   against the reviewed source commit. Do not send a live request as part of
   this review.
5. **Privacy/Legal decision.** Review the exact minimized prompt/context
   inventory, official Google terms and Free Tier data-use statement, notice,
   consent/withdrawal, retention/deletion, jurisdiction, and prohibited data
   classes. Resolve any legal or policy conditions before implementation.
6. **Operations decision.** Select and evidence the supported deployment and
   egress topology, secret boundary, dedicated Free Tier project, unattached
   billing state, IAM restriction on billing/tier changes, quota/monitoring,
   disable behavior, and recovery runbooks. Budget alerts alone are not a
   hard spending limit. If project or billing state is unknown, record NO-GO.
7. **Independent Security decision.** Review the selected topology and the
   completed design, including all F-01–F-23 results, revocation ordering,
   executor-only egress, stale/replay/concurrency/recovery behavior, secrets,
   no-fallback, and release safety. Synthetic repository tests alone are not
   independent evidence. Any unresolved mandatory property remains NO-GO.
8. **Conditional Data Model review.** First decide whether the selected design
   requires persistent schema or migration changes. Only if confirmed, verify
   a Data Model reviewer and issue Request F before schema implementation.
   Otherwise do not request or imply Data Model approval.
9. **Bind decisions and preserve the stop state.** Bind each attributable
   outcome, evidence, and file digest to the exact reviewed commit using the
   existing approval process. Do not enter drafts into formal approval
   records. Any implementation, runtime authorization change, live test, and
   release/deployment require their own later authority and gate decisions.

### Phase 1 exit and current decision

**Current outcome: NO-GO.** No reviewer identities or formal approvals are
recorded; actual project billing/quota state is not verified; no live request
is authorized; the atomic authorization fence remains unconditional NO-GO.

**Single next required decision:** an organization owner/accountable
governance authority with evidenced appointment power must approve the Product
Owner decision route and name the separate authority that will verify the
nominee. No current repository artifact proves who holds that authority.
Until that decision is made, no nominee can be treated as the Gemini
programme's Product Owner and Request A cannot create formal approval evidence.
