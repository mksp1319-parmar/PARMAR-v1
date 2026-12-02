# PARMAR Phase 1F — Owner Decision Capture

**Review copy only. No choice is preselected or approved.**

Reply to each of the 16 IDs with **Accept**, **Reject**, **Edit**, or
**Defer**. For **Edit**, provide replacement wording. For **Defer**, state
what evidence or authority is needed. A response here captures choices for
later formal recording; it does not create appointments, independent
approvals, implementation authority, or permission to enable runtime.

The [approval and authority matrix](./PHASE-1F-APPROVAL-AND-AUTHORITY-MATRIX.md)
explains each response's authority limits and prerequisites.

## Governance decisions

### 1. GOV-01 — Project Owner declaration

**Proposed wording:** “Record the user's statement as a declared Project
Owner claim for PARMAR project-level governance only. Do not infer legal
identity, legal ownership, a company, or external organizational authority.
The declaration alone grants no formal role or permission.”

- **Recommended choice:** Accept the limited, project-local record of the
  declaration, subject to independent identity attribution before formal
  role status.
- **Alternatives:** Do not record the claim; edit its scope or wording.
- **Consequences:** Acceptance acknowledges a user-declared claim only. It
  does not verify the person, establish authority, or appoint the user.
- **Independent approval/evidence:** Independent identity attribution is
  required before any formal role is granted; the verifier cannot create
  appointment authority.
- **Implementation authorized by this choice:** No.
- **Your response:** [Accept / Reject / Edit / Defer]

### 2. GOV-02 — Product Owner co-holding and appointment route

**Proposed wording:** “The Project Owner and Product Owner may be held by
the same person only as separate, scoped roles and only through an effective
appointment made under a formally authorized route. No person may approve
their own appointment.”

- **Recommended choice:** Do not activate an appointment now. Explicitly
  select the future appointment route below; require an authorized,
  independent verifier, with the verifier's function and authority defined.
- **Alternatives — select one route:**
  - **A. Personal-project route:** Explicitly adopt a rule allowing a
    verified Project Owner to appoint themselves Product Owner, with a
    distinct authorized verifier checking identity, scope, process, and
    record integrity. The verifier does not supply the appointing authority.
  - **B. Separate appointing authority:** Require a different, independently
    authorized person or body to make the Product Owner appointment. Record
    the evidence of that person's appointment power.
  - **C. Other documented route:** Describe the route and the authoritative
    basis for it.
  - **D. Defer / leave Product Owner vacant:** Do not establish an appointment
    route until authority and evidence are available.
- **Consequences:** Route A would explicitly supersede Phase 1B's
  no-self-appointment rule only after formal adoption and governance-system
  changes. A verifier's co-signature alone does not grant authority. Routes
  B/C require proof of the appointing authority. A selection does not appoint
  anyone.
- **Independent approval/evidence:** The appointment authority must be
  evidenced. Identity and process must be independently verified by a
  distinct, authorized person. Any later appointment requires its own
  attributable record and acceptance.
- **Implementation authorized by this choice:** No.
- **Your response / route:** [Accept A / Accept B / Accept C / Defer / Edit]
  [Authority evidence or replacement route]

### 3. GOV-03 — Personal-project governance

**Proposed wording:** “Use project-local governance for PARMAR. Do not
presume or require an external organization unless the user identifies an
actual governing entity and chooses to rely on it.”

- **Recommended choice:** Accept project-local governance without claiming
  legal ownership or external authority.
- **Alternatives:** Identify an actual external governing entity and
  evidence its authority; defer the governance model.
- **Consequences:** A project-local model still needs a defined root
  authority, verifiable appointment rules, and auditable records.
- **Independent approval/evidence:** Authority basis for the selected model
  must be independently checked; repository ownership alone is insufficient.
- **Implementation authorized by this choice:** No.
- **Your response:** [Accept / Reject / Edit / Defer]

### 4. GOV-04 — Appointment term

**Proposed wording:** “Set a Product Owner appointment term of 12 months.
Renewal requires an explicit decision and re-verification. Do not
auto-renew.”

- **Recommended choice:** Accept 12 months, explicit renewal, and no
  auto-renewal.
- **Alternatives:** Choose another bounded term or defer term selection.
- **Consequences:** A term limits stale authority; renewal must recheck
  identity, authority, scope, conflicts, and revocation status.
- **Independent approval/evidence:** The formally approved record process
  must validate expiry and renewal. This is not a reviewer approval.
- **Implementation authorized by this choice:** No.
- **Your response:** [Accept / Reject / Edit / Defer]

### 5. GOV-05 — Identity attribution

**Proposed wording:** “Require an independent verifier, distinct from the
person being verified, to confirm identity attribution. GitHub account
identity does not prove legal identity, project title, or organizational
authority.”

- **Recommended choice:** Accept independent identity attribution and state
  its limits.
- **Alternatives:** Select another documented, independent verification
  process; keep the claim or appointment pending.
- **Consequences:** No formal role becomes active without the approved
  verification result. Sensitive evidence must be protected.
- **Independent approval/evidence:** Yes—an authorized, distinct verifier
  and evidence of the verification method are required.
- **Implementation authorized by this choice:** No.
- **Your response:** [Accept / Reject / Edit / Defer]

### 6. GOV-06 — Security and Operations independence

**Proposed wording:** “Security and Operations make separate, mandatory
decisions for their respective gates. Neither decision may be supplied by
the Project Owner/Product Owner or substituted by the other.”

- **Recommended choice:** Accept separate Security and Operations gates.
- **Alternatives:** Keep the affected capability NO-GO until both independent
  decisions are available; propose stricter separation.
- **Consequences:** Product-policy acceptance cannot establish security or
  operational readiness.
- **Independent approval/evidence:** Yes—separately authorized Security and
  Operations reviewers must later provide attributable evidence. No reviewer
  is appointed by this choice.
- **Implementation authorized by this choice:** No.
- **Your response:** [Accept / Reject / Edit / Defer]

### 7. GOV-07 — Legacy record compatibility

**Proposed wording:** “Preserve existing v1 records unchanged. Any later
format must use a non-destructive, versioned compatibility and cutover
approach; do not rewrite historical authorship, review IDs, digests, or
decisions.”

- **Recommended choice:** Accept preservation and versioned compatibility.
- **Alternatives:** Keep new owner decisions in a separate ledger; propose
  another non-destructive migration route.
- **Consequences:** No historical records are rewritten; current records
  must be rechecked before implementation.
- **Independent approval/evidence:** Formal governance approval is needed
  before schema/validator/workflow changes. Data Model review is conditional
  on the actual schema or migration scope.
- **Implementation authorized by this choice:** No.
- **Your response:** [Accept / Reject / Edit / Defer]

### 8. GOV-08 — Evidence access and retention

**Proposed wording:** “Keep only necessary, non-sensitive evidence
references and decision metadata in public records. Store sensitive identity
evidence in a restricted location and define access, retention, deletion,
and backup rules before collecting it.”

- **Recommended choice:** Accept data minimization and restricted storage.
- **Alternatives:** Keep identity evidence entirely outside the repository or
  select another approved restricted system.
- **Consequences:** No sensitive identity material should be added to public
  repository history; evidence cannot be collected until handling rules are
  settled.
- **Independent approval/evidence:** Privacy/Legal review is required for
  applicable data handling; authorized access and retention rules must be
  documented.
- **Implementation authorized by this choice:** No.
- **Your response:** [Accept / Reject / Edit / Defer]

### 9. GOV-09 — Conflicts of interest

**Proposed wording:** “Require conflict disclosure at appointment and for
each decision. Record ‘none declared’ or the disclosure. An unresolved
material conflict blocks the affected decision; a person cannot waive their
own conflict.”

- **Recommended choice:** Accept disclosure, recusal, and independent
  resolution.
- **Alternatives:** Define narrower conflict categories or require an
  independent adjudicator for all conflicts.
- **Consequences:** A conflicted decision remains blocked until resolved by
  an authorized independent route.
- **Independent approval/evidence:** Yes when a conflict requires
  adjudication; the affected person cannot decide their own exception.
- **Implementation authorized by this choice:** No.
- **Your response:** [Accept / Reject / Edit / Defer]

### 10. GOV-10 — Release Authority

**Proposed wording:** “A separate authorized Release Authority approves
only the exact release scope after all required gates pass. The Project
Owner, Product Owner, and implementer cannot self-approve or waive a missing
gate.”

- **Recommended choice:** Accept a separate, exact-scope release decision.
- **Alternatives:** Use a separately authorized release board or defer
  release authority definition.
- **Consequences:** No release follows from product-policy decisions or this
  capture document.
- **Independent approval/evidence:** Yes—a distinct, authorized Release
  Authority and passed prerequisite evidence are required for any release.
- **Implementation authorized by this choice:** No.
- **Your response:** [Accept / Reject / Edit / Defer]

### Supplemental decision D9 — Product Owner decision boundaries

**Status:** Phase 1C decision D9 has no dedicated GOV ID in Phase 1D. It is
captured separately here so it is not silently folded into the appointment
decision.

**Proposed wording:** “The Product Owner may decide product purpose, provider
policy, module scope and priorities, user experience, and user-facing
disclosure expectations within an active, approved appointment. The Product
Owner cannot decide or waive technical enforcement, billing status, security,
privacy/legal compliance, operations readiness, provider compatibility,
specialist approval, or release.”

- **Recommended choice:** Accept a bounded product-policy role; keep technical
  and independent gates outside Product Owner authority.
- **Alternatives:** Narrow the decision list further; assign selected product
  decisions to another authorized role; defer until the appointment route and
  role scope are established.
- **Consequences:** Product choices do not establish technical readiness or
  authorize an external request. The scope only becomes operative through an
  effective Product Owner appointment and formal decision process.
- **Independent approval/evidence:** Formal governance approval of role
  scope is required. Security, Operations, Privacy/Legal, Provider
  Compatibility, and Release Authority remain separate where applicable.
- **Implementation authorized by this choice:** No.
- **Your response:** [Accept / Reject / Edit / Defer]

## Gemini programme decisions

### 11. GEM-01 — Gemini-only external provider

**Proposed wording:** “Gemini is the only external provider in the initial
programme. Preserve non-Gemini adapter source code, but block non-Gemini
authorization, selection, routing, execution, and fallback.”

- **Recommended choice:** Accept the single-provider scope and preserve-but-
  block boundary.
- **Alternatives:** Keep all external providers disabled; consider another
  provider only through a later, separate decision.
- **Consequences:** Source code remains, but must not be selectable or
  executable under the initial programme.
- **Independent approval/evidence:** Security and Provider Compatibility
  review must later verify enforcement; Operations readiness is separate.
- **Implementation authorized by this choice:** No.
- **Your response:** [Accept / Reject / Edit / Defer]

### 12. GEM-02 — ₹0 / Free Tier Only

**Proposed wording:** “Require ₹0 / Free Tier Only. Reject paid or unknown
models and uncertain project billing/tier states. Do not activate billing,
top up, or upgrade.”

- **Recommended choice:** Accept strict zero-paid policy and fail closed
  when eligibility is unknown.
- **Alternatives:** Keep external generation disabled until eligibility is
  proven; no paid-mode alternative is proposed for this programme.
- **Consequences:** Policy acceptance is not evidence that Google's current
  pricing, project tier, billing attachment, or quota qualifies as free.
- **Independent approval/evidence:** Yes—Operations must verify actual
  project/billing/quota state; Provider Compatibility must verify model
  eligibility. Security reviews enforcement.
- **Implementation authorized by this choice:** No.
- **Your response:** [Accept / Reject / Edit / Defer]

### 13. GEM-03 — Chats and VOKKI scope

**Proposed wording:** “PARMAR Chats and VOKKI are in scope as consumers of
one governed PARMAR AI engine. VOKKI releases only responses that pass its
existing safety/release lifecycle. Local Demo remains clearly distinguished
from generated AI.”

- **Recommended choice:** Accept shared-engine scope, subject to module
  acceptance gates.
- **Alternatives:** Defer one or both modules; sequence one module first.
- **Consequences:** Neither module may bypass PARMAR authorization or
  mislabel Local Demo output.
- **Independent approval/evidence:** Security, Privacy/Legal, and Operations
  reviews apply to the actual data flow and release scope; separate test
  evidence is required.
- **Implementation authorized by this choice:** No.
- **Your response:** [Accept / Reject / Edit / Defer]

### 14. GEM-04 — Failure, fallback, and Local Demo distinction

**Proposed wording:** “Report provider failure, quota exhaustion, and
ambiguous acknowledgement honestly. Do not silently switch provider/model,
retry ambiguous work in a way that risks duplicate external execution, or
present Local Demo output as generated AI.”

- **Recommended choice:** Accept explicit failure reporting and no silent
  fallback or relabeling.
- **Alternatives:** Keep external generation disabled; propose a different
  user-visible failure behavior without silent switching.
- **Consequences:** Failed or uncertain external calls remain failures; no
  paid fallback or simulated success is allowed.
- **Independent approval/evidence:** Security and Provider Compatibility
  review the controls; Operations reviews failure and recovery behavior.
- **Implementation authorized by this choice:** No.
- **Your response:** [Accept / Reject / Edit / Defer]

### 15. GEM-05 — Independent specialist gates

**Proposed wording:** “Security, Operations, Privacy/Legal, and Provider
Compatibility decisions remain independent. Data Model review is required
when the approved change scope warrants it. Product Owner approval cannot
waive or satisfy these gates.”

- **Recommended choice:** Accept these separate, evidence-bound gates.
- **Alternatives:** Keep capability NO-GO until every applicable independent
  reviewer is available; require additional reviewers.
- **Consequences:** Reviewer appointments and reviews remain future,
  separate actions. Data Model applicability depends on confirmed change
  scope.
- **Independent approval/evidence:** Yes—each applicable authorized
  specialist must make a separate attributable decision; Security and
  Operations cannot be combined.
- **Implementation authorized by this choice:** No.
- **Your response:** [Accept / Reject / Edit / Defer]

### 16. GEM-06 — Runtime NO-GO

**Proposed wording:** “Preserve the atomic authorization fence NO-GO. Do
not enable external dispatch or authenticated protected chat until separately
authorized implementation, required testing, independent reviews, and
exact-scope technical authorization pass.”

- **Recommended choice:** Keep NO-GO.
- **Alternatives:** None in this capture. Reconsideration requires a new
  decision after all stated gates pass.
- **Consequences:** No external dispatch, live Gemini request, protected-chat
  enablement, release, or deployment is authorized by a response here.
- **Independent approval/evidence:** Yes—Security, Operations, and other
  applicable independent reviews plus technical authorization are required
  before reconsideration.
- **Implementation authorized by this choice:** No.
- **Your response:** [Accept / Reject / Edit / Defer]

## Approval categories — separate decisions

- **Project Owner declaration:** a claim, not identity or authority proof.
- **Product Owner appointment:** requires a resolved authority route and a
  separate formal appointment; no appointment is made here.
- **Product policy:** the 16 choices above; acceptance does not satisfy
  independent gates.
- **Security and Operations:** separate independent reviews; neither is
  recorded or approved here.
- **Other specialist approvals:** Privacy/Legal, Provider Compatibility,
  conditional Data Model, and independent reviewer appointments remain
  separate.
- **Release authorization:** separate exact-scope decision by an authorized
  Release Authority; absent here.

## Response form

Copy and complete without leaving any item implicit:

```text
GOV-01: [Accept / Reject / Edit / Defer] — [optional wording/evidence]
GOV-02: [A / B / C / D / Edit] — [authority route/evidence]
GOV-03: [Accept / Reject / Edit / Defer] — [optional notes]
GOV-04: [Accept / Reject / Edit / Defer] — [term]
GOV-05: [Accept / Reject / Edit / Defer] — [verification method]
GOV-06: [Accept / Reject / Edit / Defer] — [optional notes]
GOV-07: [Accept / Reject / Edit / Defer] — [migration option]
GOV-08: [Accept / Reject / Edit / Defer] — [storage/retention choice]
GOV-09: [Accept / Reject / Edit / Defer] — [conflict route]
GOV-10: [Accept / Reject / Edit / Defer] — [release route]
D9 (supplemental): [Accept / Reject / Edit / Defer] — [scope changes]
GEM-01: [Accept / Reject / Edit / Defer] — [optional notes]
GEM-02: [Accept / Reject / Edit / Defer] — [optional notes]
GEM-03: [Accept / Reject / Edit / Defer] — [module sequence]
GEM-04: [Accept / Reject / Edit / Defer] — [optional notes]
GEM-05: [Accept / Reject / Edit / Defer] — [optional notes]
GEM-06: [Accept / Reject / Edit / Defer] — [optional notes]
```

**Current status:** all choices are unanswered, pending, and not adopted.
No appointments or approvals are created. Implementation is not authorized.
Protected runtime remains **NO-GO**.
