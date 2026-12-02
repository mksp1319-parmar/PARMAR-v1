# PARMAR Phase 1I — Consolidated Owner Decisions

**Decision session only. No response is preselected or approved. Protected
runtime remains NO-GO.**

This consolidates the
[Phase 1H intake](./PHASE-1H-DECISION-INTAKE-REPORT.md),
[Phase 1G owner review](./PHASE-1G-FINAL-OWNER-REVIEW.md), and
[Phase 1F authority matrix](./PHASE-1F-APPROVAL-AND-AUTHORITY-MATRIX.md).

## 1. Owner baseline and status

Use the following as the recommended governance baseline:

- **Project Owner:** User, as declared by the user. This session does not
  ask the user to repeat the declaration or provide external proof of project
  ownership.
- **Product Owner:** User, through a separate formal appointment and scoped
  responsibilities. No appointment record is created here.
- **Security Reviewer:** Independent.
- **Operations Reviewer:** Independent and separate from Security.
- **Release Authority:** Separate responsibility from Product Owner and
  implementer.

The declared Project Owner role and formal appointment records are distinct.
The Project Owner baseline does not itself create a Product Owner
appointment, independent review, implementation authorization, or release
authority.

## 2. How to respond

For each numbered decision, choose **Accept**, **Reject**, **Edit**, or
**Defer**. For GOV-02, select route **A, B, C, or D**. An answer records the
owner's choice for this decision session only. It is not, by itself:

- a formal approval record;
- an appointment of the Product Owner or any reviewer;
- Security, Operations, or other specialist approval;
- implementation authorization, provider activation, billing permission,
  live-request permission, release, or deployment.

“Recommended” means proposed by the assistant, not approved by the owner.
“Independent approval” means a separate decision by an authorized reviewer
for that reviewer's scope.

## 3. Governance decisions

### 1. GOV-01 — Record the Project Owner declaration

- **Recommended choice:** Record “Project Owner: User” as the user's
  declared, project-scoped role; do not infer a legal entity or external
  organization.
- **Plain meaning:** Preserve the user's stated role without turning it into
  an unsupported legal or organizational claim.
- **Alternatives:** Edit the scope/wording or do not make a repository record
  of the declaration.
- **Practical consequence:** The declaration does not itself create a
  Product Owner appointment or authorize implementation.
- **Independent approval:** Not required to state the declaration. Any
  formal appointment record still needs its own authorized process and
  verification of the appointment's identity, scope, dates, conflicts, and
  record integrity.
- **Decision authority:** The user can state and confirm their own
  declaration directly. No repeat ownership proof is requested.
- **Owner response:** `____________________` (Accept / Reject / Edit /
  Defer; wording: `____________________`)

### 2. GOV-02 — Product Owner co-holding and appointment route

- **Recommended choice:** Use the personal-project route: the user may also
  hold Product Owner through a separate formal appointment after the
  appointment mechanism is approved and implemented. An independent
  verifier checks identity, scope, dates, conflicts, and record integrity.
- **Plain meaning:** The Project Owner and Product Owner can be the same
  person in distinct roles, but this document does not appoint the user.
- **Alternatives:**
  - **A. Personal-project rule:** formally adopt a project rule allowing
    the Project Owner to appoint themselves Product Owner. The verifier
    checks procedure and evidence; the verifier does not grant authority.
  - **B. Separate appointing authority:** use a separately authorized
    appointing person/body, with its appointment power established through
    the project's formal governance process.
  - **C. Other documented route:** specify the route and how the
    appointment power is established.
  - **D. Defer:** leave the Product Owner role vacant.
- **Practical consequence:** Route A changes Phase 1B's no-self-appointment
  proposal only when the Project Owner formally adopts the rule and the
  record mechanism supports it. A verifier's co-signature cannot create
  appointment authority. No route selected here is itself an appointment.
- **Independent approval:** A distinct verifier is required for the
  appointment details. Security, Operations, and other reviewers remain
  independent and are not satisfied by this verification.
- **Decision authority:** The user can choose the preferred project policy
  route as Project Owner. Its effect depends on a compatible, formal
  appointment mechanism; the verifier cannot make it effective.
- **Owner response:** `____________________` (A / B / C / D / Edit;
  authority route: `____________________`)

### 3. GOV-03 — Personal-project governance

- **Recommended choice:** Use project-local governance; do not presume an
  external organization.
- **Plain meaning:** Govern PARMAR as a personal project unless the user
  chooses a different documented model.
- **Alternatives:** Edit the project-local model or defer to a different
  governance arrangement.
- **Practical consequence:** Appointment, decision, and release rules still
  need a formal, auditable mechanism.
- **Independent approval:** No specialist approval is required merely to
  state the governance preference. Formal appointments must follow the
  selected mechanism.
- **Decision authority:** The user can choose this project policy directly.
- **Owner response:** `____________________` (Accept / Reject / Edit /
  Defer; notes: `____________________`)

### 4. GOV-04 — Product Owner appointment term

- **Recommended choice:** 12 months; explicit renewal; no auto-renewal.
- **Plain meaning:** If appointed, the Product Owner role expires unless
  affirmatively renewed.
- **Alternatives:** Choose another bounded term or defer.
- **Practical consequence:** Renewal rechecks identity, scope, conflicts,
  appointment authority, and revocation status.
- **Independent approval:** Formal records must enforce the dates; a
  distinct verifier checks appointment details before activation/renewal.
- **Decision authority:** The user can choose the proposed term as
  governance policy; no appointment is activated by choosing it.
- **Owner response:** `____________________` (Accept / Reject / Edit /
  Defer; term: `____________________`)

### 5. GOV-05 — Independent appointment verification

- **Recommended choice:** Require a verifier distinct from the person being
  verified to check identity attribution and appointment details.
- **Plain meaning:** Verify that an appointment record is attributable and
  correctly scoped; this is not a request for repeated proof of project
  ownership.
- **Alternatives:** Select another documented independent verification
  method or keep the appointment pending.
- **Practical consequence:** No appointment becomes effective until required
  checks and records are complete.
- **Independent approval:** Yes. A verifier with authority for this limited
  verification function checks identity attribution, scope, dates, conflict
  declaration, and record integrity. The verifier does not appoint the
  Product Owner.
- **Decision authority:** The user can set the verification policy, but
  cannot independently verify their own appointment.
- **Owner response:** `____________________` (Accept / Reject / Edit /
  Defer; method: `____________________`)

### 6. GOV-06 — Independent Security and Operations

- **Recommended choice:** Require separate, mandatory Security and
  Operations decisions.
- **Plain meaning:** Security and Operations review different risks; neither
  replaces the other or the owner's product decision.
- **Alternatives:** Require stricter separation or keep the affected
  capability NO-GO until both independent decisions exist.
- **Practical consequence:** Owner or Product Owner approval alone cannot
  establish safe or operational readiness.
- **Independent approval:** Yes. Security and Operations must be separate,
  authorized reviewers with separate attributable decisions.
- **Decision authority:** The user can select the governance requirement;
  only the independent reviewers can approve their respective gates.
- **Owner response:** `____________________` (Accept / Reject / Edit /
  Defer; notes: `____________________`)

### 7. GOV-07 — Preserve legacy approval records

- **Recommended choice:** Preserve v1 records unchanged; use a versioned,
  non-destructive compatibility and cutover approach.
- **Plain meaning:** Do not rewrite historic people, decisions, review IDs,
  or digests to fit a new role system.
- **Alternatives:** Keep new owner decisions in a separate ledger or choose
  another non-destructive migration path.
- **Practical consequence:** Existing history remains intact; any future
  mechanism must explicitly support old and new records.
- **Independent approval:** Governance approval is required before schema,
  validator, or workflow changes. Data Model review applies if the actual
  change scope warrants it.
- **Decision authority:** The user can choose the preservation policy;
  implementation requires separate authorization and applicable review.
- **Owner response:** `____________________` (Accept / Reject / Edit /
  Defer; migration: `____________________`)

### 8. GOV-08 — Evidence access and retention

- **Recommended choice:** Keep public records minimal; store sensitive
  appointment evidence in an approved restricted location with defined
  access, retention, deletion, and backup rules.
- **Plain meaning:** Do not place sensitive identity material in public
  repository history.
- **Alternatives:** Keep identity evidence entirely outside the repository
  or choose another restricted store.
- **Practical consequence:** Do not collect sensitive evidence until its
  handling rules are agreed.
- **Independent approval:** Privacy/Legal review as applicable; access
  controls and retention rules must be verified by the authorized owner of
  that storage process.
- **Decision authority:** The user can select the policy preference; legal
  adequacy and implemented access controls require separate evidence.
- **Owner response:** `____________________` (Accept / Reject / Edit /
  Defer; storage/rules: `____________________`)

### 9. GOV-09 — Conflicts of interest

- **Recommended choice:** Require disclosure at appointment and for each
  decision; unresolved material conflicts block that decision.
- **Plain meaning:** A person cannot approve their own conflict or waive a
  material conflict affecting their decision.
- **Alternatives:** Define narrower conflict categories or require an
  independent adjudicator for every conflict.
- **Practical consequence:** Affected decisions pause until an authorized,
  unconflicted route resolves the conflict.
- **Independent approval:** An independent adjudicator is required when a
  material conflict needs resolution.
- **Decision authority:** The user can choose the conflict policy; the
  conflicted person cannot decide their own exception.
- **Owner response:** `____________________` (Accept / Reject / Edit /
  Defer; process: `____________________`)

### 10. GOV-10 — Separate Release Authority

- **Recommended choice:** A separate authorized Release Authority approves
  each exact release scope after all required gates pass.
- **Plain meaning:** Product Owner, Project Owner, and implementer do not
  approve their own release or waive missing gates.
- **Alternatives:** Use an independently authorized release board or defer
  the release process definition.
- **Practical consequence:** No release follows automatically from product
  policy or a reviewer approval.
- **Independent approval:** Yes. A separate Release Authority and passed
  prerequisites are required for each release.
- **Decision authority:** The user can select the governance boundary but
  cannot self-approve a release under it.
- **Owner response:** `____________________` (Accept / Reject / Edit /
  Defer; route: `____________________`)

### Supplemental D9 — Product Owner decision boundaries

- **Recommended choice:** Limit Product Owner authority to product policy,
  scope, priorities, user experience, and disclosure expectations. The
  Product Owner cannot decide or waive technical, billing, security,
  privacy/legal, operations, provider compatibility, specialist, or release
  gates.
- **Plain meaning:** Product direction and independent assurance are
  different responsibilities.
- **Alternatives:** Narrow the scope further, assign selected decisions
  elsewhere, or defer until the appointment route is established.
- **Practical consequence:** Product policy cannot establish technical
  readiness or authorize external dispatch.
- **Independent approval:** Formal role-scope approval through the
  appointment mechanism; each specialist decides only their own gate.
- **Decision authority:** The user can set the proposed role boundary as
  Project Owner. The boundary does not activate a Product Owner role.
- **Owner response:** `____________________` (Accept / Reject / Edit /
  Defer; scope: `____________________`)

## 4. Gemini programme decisions

All GEM recommendations below are proposed owner choices, not adopted policy.
The user may state preferences, but no Product Owner appointment is active.

### 11. GEM-01 — Gemini as sole initial external provider

- **Recommended choice:** Use Gemini as the only external provider in the
  initial programme. Preserve non-Gemini adapter source but block its
  authorization, selection, routing, execution, and fallback.
- **Plain meaning:** Other adapters remain in source code but cannot run in
  this programme.
- **Alternatives:** Keep all external providers disabled; consider another
  provider only through a later, separate review.
- **Practical consequence:** Provider selection must be enforceably
  restricted; source presence does not permit execution.
- **Independent approval:** Security and Provider Compatibility review the
  controls; Operations readiness is separate.
- **Decision authority:** Product policy belongs to an active Product Owner.
  The user can express the proposed preference; formal adoption awaits the
  appointment/decision mechanism.
- **Owner response:** `____________________` (Accept / Reject / Edit /
  Defer; notes: `____________________`)

### 12. GEM-02 — Strict ₹0 / Free Tier Only

- **Recommended choice:** Require ₹0 / Free Tier Only; reject paid or unknown
  models and fail closed when project billing/tier eligibility is uncertain.
- **Plain meaning:** No billing activation, top-up, upgrade, paid model, or
  paid fallback is allowed by this proposed policy.
- **Alternatives:** Keep external generation disabled until zero-paid
  eligibility is evidenced. No paid-mode alternative is proposed.
- **Practical consequence:** A policy choice does not prove a model is
  eligible, quota is available, or usage will cost zero. Free quota is not
  assumed unlimited.
- **Independent approval:** Operations must verify actual project billing,
  tier, quota, and controls; Provider Compatibility verifies exact model
  eligibility; Security reviews rejection enforcement.
- **Decision authority:** The user can express the product-policy preference.
  Actual billing/quota readiness is not an owner preference and needs
  independent evidence.
- **Owner response:** `____________________` (Accept / Reject / Edit /
  Defer; notes: `____________________`)

### 13. GEM-03 — Chats, VOKKI, and future modules

- **Recommended choice:** Include PARMAR Chats and VOKKI as consumers of one
  governed engine; future modules are added only after individual review.
  Preserve VOKKI's safety/release lifecycle and Local Demo distinction.
- **Plain meaning:** No module bypasses PARMAR authorization or presents
  Local Demo as real generated output.
- **Alternatives:** Defer either module, stage one first, or defer future
  modules pending separate proposals.
- **Practical consequence:** Each module needs its own scope, data-flow,
  safety, and acceptance evidence.
- **Independent approval:** Security, Operations, and Privacy/Legal reviews
  apply as appropriate to the module; module acceptance tests are required.
- **Decision authority:** Product scope is a Product Owner decision. The
  user may state a preference; formal adoption awaits the Product Owner
  mechanism and applicable reviews.
- **Owner response:** `____________________` (Accept / Reject / Edit /
  Defer; sequence: `____________________`)

### 14. GEM-04 — No paid fallback or silent switching

- **Recommended choice:** Report failures honestly. Do not silently switch
  provider/model, use paid fallback, duplicate ambiguous external execution,
  or relabel Local Demo output as AI.
- **Plain meaning:** Failure or uncertainty stays visible as failure; no
  hidden provider or paid-model change.
- **Alternatives:** Keep external generation disabled or edit user-visible
  failure behavior without silent switching.
- **Practical consequence:** Quota exhaustion, network errors, or ambiguous
  acknowledgement do not produce a success-shaped fallback.
- **Independent approval:** Security and Provider Compatibility review the
  controls; Operations reviews failure and recovery behavior.
- **Decision authority:** Product policy can be proposed by the user; the
  implementation and safety of behavior require independent review.
- **Owner response:** `____________________` (Accept / Reject / Edit /
  Defer; notes: `____________________`)

### 15. GEM-05 — Independent specialist gates

- **Recommended choice:** Keep Security, Operations, Privacy/Legal, and
  Provider Compatibility decisions independent. Data Model review applies
  when the change scope warrants it. Product Owner approval cannot waive
  these gates.
- **Plain meaning:** Reviewers decide their own technical/operational/legal
  scope; Product Owner decides product policy only.
- **Alternatives:** Keep capability NO-GO until every applicable reviewer is
  available or require additional review.
- **Practical consequence:** Missing or failed applicable reviews block
  enablement. Release Authority remains separate.
- **Independent approval:** Yes. Each applicable authorized specialist
  must provide a separate, attributable decision. Security and Operations
  cannot be combined.
- **Decision authority:** The user can choose this governance requirement;
  only the relevant reviewers can approve their gates.
- **Owner response:** `____________________` (Accept / Reject / Edit /
  Defer; notes: `____________________`)

### 16. GEM-06 — No live activation before gates pass

- **Recommended choice:** Keep the atomic authorization fence and protected
  runtime NO-GO until separately authorized implementation, tests,
  independent reviews, and exact-scope technical authorization pass.
- **Plain meaning:** No owner response in this session turns on external
  dispatch or authenticated protected chat.
- **Alternatives:** None for immediate activation. Reconsideration requires
  a future decision after required evidence and approvals.
- **Practical consequence:** No live Gemini request, release, or deployment
  is authorized by this decision session.
- **Independent approval:** Security, Operations, and other applicable
  specialists must pass their own gates; technical authorization is
  separate.
- **Decision authority:** The user may reaffirm the policy preference.
  Runtime changes require separate technical authorization and cannot
  override independent gates.
- **Owner response:** `____________________` (Accept / Reject / Edit /
  Defer; notes: `____________________`)

## 5. Decisions the owner can make directly

Within the proposed Project Owner baseline, the user may state choices on
project governance and policy: GOV-01, GOV-03, GOV-04, GOV-06–GOV-10, D9,
and GEM-01–GEM-06. These responses remain preferences until recorded by an
authorized process. Product-policy decisions under GEM-01–GEM-04 require an
active Product Owner role for formal adoption.

GOV-02 is a route choice only, not an appointment. GOV-05 can set a
verification policy but cannot provide the independent verification itself.
No Project Owner, Product Owner, or release role is created by this document.

## 6. Independent approval and evidence required

- **Product Owner appointment:** the selected authority route, approved
  formal record mechanism, and distinct verification of appointment
  identity, scope, dates, conflicts, and record integrity. No repeat proof
  of project ownership is requested.
- **Security:** independent review of authorization fence, Gemini-only and
  zero-paid enforcement, and failure/egress controls.
- **Operations:** independent evidence for project billing/tier, quota,
  monitoring, recovery, disable behavior, and operating readiness.
- **Provider Compatibility:** current model/API compatibility, model
  eligibility, and no-fallback/error behavior.
- **Privacy/Legal:** applicable data transfers, notice/consent, retention,
  deletion, and terms.
- **Data Model:** conditional review if approved work changes relevant
  schemas or migrations.
- **Release Authority:** separate, authorized exact-scope decision after
  required reviews; no role is assigned here.

Independent reviewers make their own decisions. Owner preferences and
Product Owner approval do not substitute for them.

## 7. Formal mechanism dependencies and blockers

- Existing governance schemas/validator do not support formal Project Owner
  or Product Owner appointment records. No schema, validator, workflow,
  register, or approval-record change is authorized by this session.
- The personal-project self-appointment rule is recommended but not adopted.
  Its authority must come from an explicit Project Owner governance decision
  and a formally approved mechanism—not from a verifier's signature.
- The verifier only attests identity and appointment details within an
  authorized verification function.
- Current model free-tier eligibility, project billing state, and quota are
  not verified. No unlimited free quota is claimed.
- Independent reviewer identities, decisions, and release authorization
  remain outstanding.
- Runtime remains **NO-GO**. No live request, billing change, provider
  configuration, release, or deployment is authorized.

## 8. Exact response fields

Complete each field once. Use **Accept**, **Reject**, **Edit** plus
replacement wording, or **Defer** plus the missing dependency. GOV-02 must
select A/B/C/D. Empty fields remain unanswered.

```text
GOV-01: ____________________
GOV-02 route (A/B/C/D/Edit): ____________________
GOV-03: ____________________
GOV-04: ____________________
GOV-05: ____________________
GOV-06: ____________________
GOV-07: ____________________
GOV-08: ____________________
GOV-09: ____________________
GOV-10: ____________________
D9: ____________________
GEM-01: ____________________
GEM-02: ____________________
GEM-03: ____________________
GEM-04: ____________________
GEM-05: ____________________
GEM-06: ____________________
```

These are owner responses, not approval records. A response does not appoint
anyone or authorize implementation.

## 9. Current status

- **Owner baseline:** Project Owner is User, as declared. No repeat
  ownership proof requested.
- **Product Owner:** User is the recommended proposed holder, subject to a
  separate formal appointment mechanism; no appointment exists.
- **Decision status:** all recommendations remain unapproved; all 17
  response fields are blank.
- **Independent approvals:** outstanding and separate.
- **Implementation authorization:** none.
- **Runtime:** **NO-GO**.

Stop here and wait for the Project Owner's explicit decisions. Do not begin
Phase 2 automatically.
