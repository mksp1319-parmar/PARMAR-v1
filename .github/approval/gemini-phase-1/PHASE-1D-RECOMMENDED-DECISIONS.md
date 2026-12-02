# PARMAR Phase 1D — Recommended Governance Decisions

**Status: REVIEW DRAFT — NO DECISION ADOPTED**

This document records assistant recommendations for the user's review. For
every item below:

- **Recommended by assistant:** Yes.
- **Pending user approval:** Yes.
- **Not yet formally adopted:** Yes.
- **Implementation authorized:** No.

This is not an appointment, approval record, or implementation authorization.
The Project Owner statement remains user-declared and independently
unverified. No legal entity or external organization is assumed. The Gemini
runtime and authenticated protected chat remain **NO-GO**.

This package is based on the [Phase 1C Governance Decision
Packet](./PHASE-1C-GOVERNANCE-DECISION-PACKET.md). It records recommendations
for review; it does not silently resolve any Phase 1C decision.

## 1. Recommended project-level governance decisions

| ID | Assistant recommendation | User approval | Formal adoption | Implementation |
|---|---|---|---|---|
| GOV-01 — Project Owner | Record the user as the **declared Project Owner** for PARMAR project-level governance, based on the user's explicit statement. Do not infer identity, legal ownership, company status, or external organizational authority. Independently verify identity attribution before granting a formal role. | Pending | Not adopted | Not authorized |
| GOV-02 — Product Owner | Permit the same user to hold `PRODUCT_OWNER` through a separate, scoped appointment record, if the user approves the personal-project model and formal governance support is later implemented. A different authorized verifier must co-sign procedural validity; the appointee cannot approve or activate their own appointment. Do not treat this recommendation as an appointment. | Pending | Not adopted | Not authorized |
| GOV-03 — Personal-project model | Use project-local governance; do not require an external organization or external organization owner unless the user later identifies an actual governing entity and chooses to rely on it. | Pending | Not adopted | Not authorized |
| GOV-04 — Appointment duration | Set a 12-month term, renewable only by an explicit renewal decision. Do not auto-renew. Renewal rechecks identity attribution, scope, conflicts, and authority basis. | Pending | Not adopted | Not authorized |
| GOV-05 — Identity attribution | Require an independent verifier to confirm that the declaration/appointment is attributable to the intended human. GitHub login/user ID alone verifies an account identity, not legal identity, project title, or organizational authority. | Pending | Not adopted | Not authorized |
| GOV-06 — Security and Operations | Require separate, independent Security and Operations decisions for their respective gates. Neither decision may be supplied by the Project Owner/Product Owner or substituted by the other. | Pending | Not adopted | Not authorized |
| GOV-07 — Legacy records | Preserve all v1 records unchanged; use non-destructive dual-read/single-write compatibility for any future v2 format. Do not rewrite prior role labels, review IDs, authorship, digests, or decisions. | Pending | Not adopted | Not authorized |
| GOV-08 — Evidence retention | Keep only necessary, non-sensitive evidence references, digests, identity IDs, and decision metadata in public repository records. Store sensitive identity evidence in a restricted location approved by the user; set retention/deletion rules before collecting it. | Pending | Not adopted | Not authorized |
| GOV-09 — Conflicts of interest | Require conflict disclosure at appointment and for each decision. Record an explicit “none declared” or the disclosed conflict. An unresolved material conflict blocks the affected decision; the conflicted person cannot waive their own conflict. | Pending | Not adopted | Not authorized |
| GOV-10 — Release Authority | Require a separate authorized Release Authority for every exact release scope. The Project Owner/Product Owner and implementer cannot self-approve release or waive missing gates. | Pending | Not adopted | Not authorized |

### Important relationship to Phase 1B

The Phase 1B mechanism proposal says an appointee cannot appoint themselves
to Product Owner. The Phase 1C packet proposes an alternative for a
personally-owned project: the Project Owner may create a separate PO
appointment for themselves, with independent identity/record verification
and all specialist gates preserved.

**GOV-02 recommends the Phase 1C alternative, but it does not supersede the
Phase 1B proposal unless the user explicitly approves GOV-02 and the
governance mechanism is formally updated and reviewed.** The appointee cannot
self-approve or activate the appointment: an authorized person distinct from
the appointee must co-sign procedural validity. That co-signature is not
Product Owner approval and does not satisfy any specialist gate. Until the
user decision, formal update, and independent co-signature exist, no
self-appointment is effective and the unresolved governance conflict remains
open.

## 2. Recommended Gemini programme decisions

These are product/governance recommendations only. Product Owner approval
cannot establish that controls are implemented or safe.

| ID | Assistant recommendation | User approval | Formal adoption | Implementation |
|---|---|---|---|---|
| GEM-01 — Provider scope | Gemini is the only external provider in the initial programme. Preserve existing non-Gemini adapter source, but block non-Gemini authorization, selection, routing, execution, and fallback in the Gemini programme. | Pending | Not adopted | Not authorized |
| GEM-02 — Free-only policy | Enforce strict **₹0 / Free Tier Only** as a programme requirement. No paid model/tier, billing activation, credits/top-up, automatic upgrade, paid fallback, hidden paid request, or silent provider/model switch. If actual project tier or billing state is unknown, external use stays disabled. | Pending | Not adopted | Not authorized |
| GEM-03 — Product scope | PARMAR Chats and VOKKI are in scope as consumers of one shared governed PARMAR AI engine. VOKKI remains PARMAR-controlled and may release only responses that pass its existing safety/release lifecycle. | Pending | Not adopted | Not authorized |
| GEM-04 — No fallback or relabeling | Provider failure, quota exhaustion, or ambiguous acknowledgement must be reported honestly. Do not silently switch provider/model or present Local Demo output as generated AI. Local Demo remains an explicitly distinguished local mode. | Pending | Not adopted | Not authorized |
| GEM-05 — Independent gates | Security and Operations approvals remain independent and mandatory. Privacy/Legal and Provider Compatibility remain independent reviews; Data Model review applies if schema/migration changes are confirmed. Product Owner approval cannot waive any gate. | Pending | Not adopted | Not authorized |
| GEM-06 — Runtime fence | Preserve `require_atomic_authorization_fence()` NO-GO. Do not enable external dispatch or authenticated protected chat until separately authorized implementation, complete required testing, independent reviews, and exact-scope technical authorization pass. | Pending | Not adopted | Not authorized |

## 3. Concise decision register

| Decision IDs | Recommendation status | Open user decision / blocker |
|---|---|---|
| GOV-01–GOV-03 | Recommended by assistant; pending user approval; not adopted; implementation not authorized | Confirm personal-project model, declared Project Owner scope, and separate Product Owner appointment model. GOV-02 would supersede Phase 1B's no-self-appointment proposal only if explicitly approved; any appointment still requires an authorized independent co-signature. |
| GOV-04 | Recommended by assistant; pending user approval; not adopted; implementation not authorized | Confirm 12-month term and explicit renewal/no auto-renewal. |
| GOV-05 | Recommended by assistant; pending user approval; not adopted; implementation not authorized | Confirm identity-verification method and designate a verifier through an authorized process. No verifier is named. |
| GOV-06, GOV-10, GEM-05 | Recommended by assistant; pending user approval; not adopted; implementation not authorized | Confirm independent Security, Operations, Privacy/Legal, Provider Compatibility, conditional Data Model, and separate Release Authority gates. Reviewer identities remain unassigned. |
| GOV-07 | Recommended by assistant; pending user approval; not adopted; implementation not authorized | Approve backward-compatibility and migration policy before any schema/validator work. |
| GOV-08 | Recommended by assistant; pending user approval; not adopted; implementation not authorized | Decide evidence location, authorized access, retention/deletion, and backup handling before sensitive data is collected. |
| GOV-09 | Recommended by assistant; pending user approval; not adopted; implementation not authorized | Confirm disclosure scope and conflict adjudication/recusal process. |
| GEM-01–GEM-04 | Recommended by assistant; pending user approval; not adopted; implementation not authorized | Confirm Gemini-only, adapter preservation/blocking, zero-paid, Chats/VOKKI, and no-fallback policy. Technical enforcement and current free-tier project status are not established by this decision. |
| GEM-06 | Recommended by assistant; pending user approval; not adopted; implementation not authorized | Runtime remains NO-GO. Only a separate, later, authorized technical decision may reconsider it after every required gate passes. |

## 4. Outstanding approval checklist

- [ ] User explicitly accepts, rejects, or edits each GOV-01–GOV-10 decision.
- [ ] User explicitly accepts, rejects, or edits each GEM-01–GEM-06 decision.
- [ ] Any acceptance of GOV-02 expressly resolves the Phase 1B/Phase 1C
      self-appointment proposal conflict; no implicit supersession.
- [ ] Verify identity attribution independently; do not treat repository
      ownership or a GitHub account as legal/organizational proof.
- [ ] Define who may serve as identity/record verifier, evidence that
      person's authority, and require a co-signature before any appointment
      becomes effective. Do not invent an authority or reviewer.
- [ ] Decide evidence store, access, retention, deletion, and conflict
      adjudication before collecting sensitive evidence.
- [ ] Obtain independent, attributable Security and Operations decisions;
      obtain the other applicable specialist reviews.
- [ ] Keep all formal decisions bound to the approved record workflow and
      exact reviewed artifacts. Current schemas do not support owner/PO
      appointments.
- [ ] Keep no appointments, approvals, or reviewer identities in registers
      until the governance mechanism is approved and compatible.
- [ ] Keep runtime **NO-GO** and external authorization disabled.

## 5. Implementation authorization checklist

No item below is authorized by this recommendation document.

1. Obtain explicit user dispositions for the decisions above and resolve
   GOV-02's Phase 1B conflict.
2. Approve an identity-attribution and independent-verification procedure
   that does not infer legal ownership.
3. Approve the record, retention, conflict, term, renewal, revocation, and
   separation-of-duties policies.
4. Only under separate authorization, implement versioned governance
   schemas, role definitions, appointment/decision records, register
   projection, validator behavior, tests, and CI workflow together. Preserve
   v1 records and all existing checks; do not weaken security controls.
5. Validate backward compatibility, expiry/revocation, conflict handling,
   independent identity, self-approval prevention, exact commit/digest
   binding, role separation, and fail-closed behavior.
6. After the mechanism is approved and verified, record any Project Owner
   declaration and separate Product Owner appointment. Require an authorized
   independent co-signature; the appointee cannot approve or activate their
   own appointment. Until then both remain proposals/claims, not active roles.
7. Obtain independent specialist approvals and complete the atomic fence,
   Gemini-only, zero-paid, privacy, provider-compatibility, Operations, and
   VOKKI/Chats acceptance gates.
8. Reconsider runtime NO-GO only through a separate exact-scope authorization
   after every mandatory gate passes. Live Gemini testing and release require
   additional explicit authorization.

## 6. Final status

**All listed decisions:** recommended by assistant; pending user approval;
not formally adopted; implementation not authorized.

**Appointments/approvals:** none created or recorded.

**Runtime:** **NO-GO**. No schema, validator, workflow, register, approval
record, application/test code, or provider configuration is changed by this
document. No live Gemini request is authorized.
