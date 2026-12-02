# PARMAR Phase 1J — Owner Response Capture

**Capture status: DRAFT RESPONSES — NOT FORMALLY APPROVED**

This document consolidates the corrected owner response draft supplied in
conversation and the later explicit Section D response. It does not create
approval records, appointments, or implementation authorization.

## 1. Sources and status meanings

Prepared against:

- [Phase 1I consolidated decisions](./PHASE-1I-CONSOLIDATED-OWNER-DECISIONS.md)
- [Phase 1J owner input request](./PHASE-1J-OWNER-INPUT-REQUEST.md)
- [Phase 1F approval and authority matrix](./PHASE-1F-APPROVAL-AND-AUTHORITY-MATRIX.md)
- [Phase 1G owner review](./PHASE-1G-FINAL-OWNER-REVIEW.md)
- Current [approval record schema](../approval-record.schema.json),
  [reviewer identity register schema](../reviewer-identity-register.schema.json),
  [specialist roles](../specialist-roles.json), and
  [approval validator](../../scripts/validate-specialist-approvals.py)

Status labels used here:

- **DRAFT PROPOSED — NOT APPROVED:** Response wording supplied in the
  corrected draft. It is not converted into an approval.
- **ACCEPTED IN CONVERSATION — FORMAL RECORDING PENDING:** The user
  explicitly accepted this one supplemental preference in conversation.
  This is not formal Privacy/Legal or Security approval.
- **NOT AUTHORIZED:** No implementation, live request, billing change,
  runtime enablement, release, or deployment is permitted by this capture.

## 2. Owner baseline

- **Project Owner:** User, as declared. No repeat proof or re-confirmation
  is requested.
- **Project type:** Personal project, supplied by the user.
- **Proposed Product Owner:** User, through separate, scoped
  responsibilities and a formal appointment mechanism.
- **Security Reviewer and Operations Reviewer:** independent responsibilities.
- **Release Authority:** separate responsibility.

The declared Project Owner baseline is distinct from a formal appointment
record. No Product Owner or specialist appointment is created here.

## 3. Captured formal decision responses

All responses in this section are **DRAFT PROPOSED — NOT APPROVED**. They
remain preferences for the Project Owner's review and formal recording.

### 1. GOV-01 — Project Owner

- **Draft response:** ACCEPT.
- **Captured position:** User is the Project Owner of PARMAR. Do not reopen
  or repeatedly request proof of this declared ownership.
- **Status:** Project Owner declaration supplied; this draft is not a formal
  approval record.

### 2. GOV-02 — Product Owner appointment

- **Draft response:** ACCEPT — SUBJECT TO FORMALIZATION.
- **Captured position:** User prefers to hold both Project Owner and
  Product Owner responsibilities as separately documented roles with
  distinct scopes.
- The personal-project rule must explicitly authorize the appointment
  route. A distinct verifier may validate identity attribution, appointment
  scope, dates, conflicts, and record integrity; the verifier cannot grant
  appointment authority.
- **Status:** Preference for the personal-project route; no appointment is
  effective until the governance rule, compatible mechanism, and required
  record are established.

### 3. GOV-03 — Governance model

- **Draft response:** ACCEPT.
- **Captured position:** Use a personal-project governance model appropriate
  for PARMAR.
- **Status:** Draft preference; not formally adopted.

### 4. GOV-04 — Appointment duration

- **Draft response:** ACCEPT.
- **Captured position:** Proposed 12-month Product Owner term with renewal,
  subject to formal adoption.
- **Status:** Draft preference; no appointment or term is active.

### 5. GOV-05 — Identity and appointment verification

- **Draft response:** ACCEPT.
- **Captured position:** Independently verify identity attribution,
  appointment scope, dates, conflicts, and record integrity. Do not request
  passwords, API keys, or unnecessary sensitive identity documents.
- **Status:** Draft policy preference; no verifier is appointed.

### 6. GOV-06 — Independent reviews

- **Draft response:** ACCEPT.
- **Captured position:** Security and Operations reviews remain independent.
  Other specialist reviews are required where applicable. Project Owner or
  Product Owner approval cannot replace specialist approval.
- **Status:** Draft policy preference; no reviewer or approval is recorded.

### 7. GOV-07 — Existing governance records

- **Draft response:** ACCEPT.
- **Captured position:** Preserve existing V1 governance records; use
  non-destructive, versioned migration and maintain historical traceability.
- **Status:** Draft policy preference; no schema, validator, or migration
  change is authorized.

### 8. GOV-08 — Evidence retention and access

- **Draft response:** MODIFY.
- **Captured position:** Use minimum necessary evidence, least-privilege
  access, and traceable changes. Do not choose a fixed retention period now.
  Propose a documented retention schedule for independent Privacy/Legal and
  Security review before formal adoption.
- **Status:** Draft modification; retention duration, access rules, and
  schedule remain pending.

### 9. GOV-09 — Conflicts of interest

- **Draft response:** ACCEPT.
- **Captured position:** Require conflict disclosure and independent review
  where a conflict exists.
- **Status:** Draft policy preference; no conflict adjudicator is appointed.

### 10. GOV-10 — Release Authority

- **Draft response:** ACCEPT.
- **Captured position:** Release Authority remains separate from Product
  Owner responsibilities. Product Owner approval alone cannot authorize a
  protected production release.
- **Status:** Draft policy preference; no Release Authority is appointed
  and no release is authorized.

### 11. GEM-01 — Sole initial external provider and adapter boundary

- **Draft response:** ACCEPT.
- **Captured position:** Gemini is the sole initial external AI provider.
  Preserve existing non-Gemini adapter source code, but block non-Gemini
  authorization, routing, execution, and fallback for this programme. Do not
  delete adapters.
- **Status:** Draft policy preference; provider controls are not enabled or
  independently verified.

### 12. GEM-02 — ₹0 / Free Tier Only

- **Draft response:** ACCEPT.
- **Captured position:** Strict ₹0 budget; only eligible Gemini Free Tier
  usage. No paid API use, paid fallback, automatic billing activation, or
  silent upgrade. If free quota is exhausted or unavailable, stop the
  request and show a clear explanation.
- Actual project eligibility, billing state, and quota require independent
  evidence. Free access is not unlimited.
- **Status:** Draft policy preference; no free-tier, billing, or quota fact
  is verified here.

### 13. GEM-03 — Chats, VOKKI, and future module scope

- **Draft response:** MODIFY.
- **Captured position:** Both PARMAR Chats and VOKKI are in scope. Proposed
  order:
  1. Establish the shared PARMAR AI Engine and its governance boundaries.
  2. Integrate and validate PARMAR Chats.
  3. Integrate VOKKI through the same governed engine.
  4. Validate voice, animation, facial expressions, and movement as separate
     capabilities.
- Long-term modules, each requiring individual owner review and
  authorization: AI Agent Studio; Visual Workflow Builder; Knowledge Hub;
  Learning Workspace; Data & Analytics Studio; Marketplace; API &
  Integrations; AETHER.
- Roadmap inclusion does not automatically authorize external AI access.
- **Status:** Draft scope and priority proposal; technical readiness and
  module reviews remain outstanding.

### 14. GEM-04 — Failure and provider switching

- **Draft response:** ACCEPT.
- **Captured position:** No paid fallback and no silent provider switching.
  If authorization, provider access, safety checks, or quota checks fail,
  stop safely and communicate the actual reason. Do not misrepresent failure
  as success or claim a provider is connected without evidence.
- **Status:** Draft policy preference; failure behavior is not independently
  verified.

### 15. GEM-05 — Independent specialist gates

- **Draft response:** ACCEPT.
- **Captured position:** Require applicable independent reviews, including
  Security and Operations. Obtain Privacy/Legal, Data Model, and Provider
  Compatibility reviews where required. Project Owner or Product Owner
  decisions cannot waive these gates.
- **Status:** Draft policy preference; no reviewer appointment or approval
  is recorded.

### 16. GEM-06 — Runtime activation boundary

- **Draft response:** ACCEPT.
- **Captured position:** Keep PARMAR runtime NO-GO for protected external
  operations until applicable governance, authorization, security,
  operations, provider, and technical evidence gates pass. No live Gemini
  activation before required approvals are recorded.
- **Status:** Draft owner preference consistent with current NO-GO; no
  runtime change is authorized.

### 17. Supplemental D9 — Product Owner authority

- **Draft response:** ACCEPT — SUBJECT TO FORMAL APPOINTMENT.
- **Captured proposed scope:** Product purpose and direction; priorities
  and roadmap; module scope and sequencing; user experience and product
  behavior; proposed provider policy and product constraints; user-facing
  disclosures and consent expectations.
- **Excluded authority:** Waiving Security or Operations approval;
  overriding Privacy/Legal; approving paid use contrary to an adopted
  zero-paid policy; bypassing compatibility or technical safety checks;
  overriding specialist decisions; granting Release Authority or alone
  authorizing protected releases.
- **Status:** Draft role-boundary preference. It does not appoint a Product
  Owner or enable Gemini. Formal role scope depends on the appointment
  mechanism.

## 4. Supplemental Section D — data and privacy preference

**Status: ACCEPTED IN CONVERSATION — FORMAL RECORDING PENDING.**

The user explicitly accepted this as a supplemental owner preference:

1. Send only the minimum data necessary to Gemini.
2. Never transmit API keys, passwords, or unnecessary sensitive data.
3. Provide appropriate disclosure and obtain consent before external
   processing.
4. Keep data local when external processing is unnecessary or unauthorized.
5. Provide user-facing memory and data controls.
6. Define retention and access rules separately, subject to independent
   Privacy/Legal and Security review.

This is not formal Privacy/Legal or Security approval and does not authorize
external data transmission. Detailed retention/access policy remains pending
GOV-08 and the required independent reviews.

## 5. Separate authorization categories

- **Owner preferences:** The draft responses above and the accepted
  supplemental Section D preference. They are not all formal owner approvals.
- **Formal owner approvals:** None recorded. GOV and GEM responses other
  than Section D remain draft proposals. Section D is accepted in
  conversation, with formal recording pending.
- **Appointments:** None created. In particular, GOV-02 is a preference
  subject to formalization, not an effective Product Owner appointment.
- **Specialist approvals:** None recorded. Security, Operations,
  Privacy/Legal, Data Model where applicable, Provider Compatibility, and
  Release Authority remain separate.
- **Technical evidence:** Not established by this capture. Model eligibility,
  billing/quota, tests, privacy controls, and runtime fence evidence remain
  required as applicable.
- **Implementation authorization:** **NOT AUTHORIZED.**

## 6. Current governance record mechanism and blockers

- The approval register
  [`records.json`](../records.json) is empty; the
  [reviewer identity register](../reviewer-identity-register.json) is empty.
- The formal [approval record schema](../approval-record.schema.json) and
  [reviewer identity schema](../reviewer-identity-register.schema.json)
  support specialist/release roles, not Project Owner or Product Owner
  appointment records.
- The [validator](../../scripts/validate-specialist-approvals.py) has a
  fixed allowed-role set for Security, Data Model, Operations, Privacy/Legal,
  Provider Compatibility, and Release Authority. Formal owner/PO records
  cannot currently be recorded through that mechanism.
- The personal-project appointment rule must be formally authorized through
  the owner governance process and supported by a compatible mechanism. An
  independent verifier checks the appointment record; the verifier does not
  grant appointment authority.
- GOV-08 retention/access details remain pending formal policy and separate
  Privacy/Legal and Security review.
- Gemini model eligibility, actual free-tier quota, and project billing
  configuration remain unverified. No unlimited free quota is assumed.
- Independent reviewer appointments, technical evidence, and exact-scope
  authorization remain outstanding.

## 7. Implementation boundary

The corrected draft states **NOT AUTHORIZED**. This capture does not authorize:

- governance schema, validator, workflow, register, or approval-record
  changes;
- specialist appointments;
- provider or billing configuration changes;
- live Gemini requests or external routing;
- runtime activation or protected production operations;
- staging, committing, pushing, merging, release, or deployment.

Preserve all existing work and safety protections. Protected runtime remains
**NO-GO**. Stop here and await further explicit owner authorization.
