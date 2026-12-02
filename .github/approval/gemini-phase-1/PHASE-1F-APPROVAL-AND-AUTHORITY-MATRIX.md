# PARMAR Phase 1F — Approval and Authority Matrix

**Status: PREPARATION ONLY — no person is appointed and no approval is
recorded.**

This matrix supports the [owner decision capture](./PHASE-1F-OWNER-DECISION-CAPTURE.md).
It reconciles the Phase 1E list with the 16 formal decision IDs and the
unmapped Phase 1C D9 product-boundary decision, and distinguishes product
choices from appointments, specialist reviews, and release decisions.

## 1. Phase 1E response-item audit

There are **16 decision IDs**: GOV-01–GOV-10 and GEM-01–GEM-06. The Phase 1E
summary presented 17 response items by splitting some IDs and combining
others. Its coverage is present, but its cross-references are not fully
one-to-one:

| Phase 1E item | IDs shown | Audit finding | Phase 1F mapping |
|---|---|---|---|
| 1 | GOV-01 / D1 | **Incorrect D1 reference.** Phase 1C D1 is role co-holding, not the Project Owner declaration. | GOV-01 only |
| 2 | GOV-02 / D1 | D1 does concern co-holding; this repeats the GOV-02 decision started in item 2. | GOV-02 |
| 3 | GOV-02 / D2 | Correct appointment-authority issue; should be a sub-choice within GOV-02, not another GOV decision ID. | GOV-02 route A/B/C/D |
| 4–6 | GOV-03, GOV-04/D3, GOV-05 | GOV-03 and GOV-05 have no unique Phase 1C D-number; references are otherwise distinct. | GOV-03, GOV-04, GOV-05 |
| 7 | GOV-06 / D8 | D8 is reviewer independence. The Phase 1E item also asks specifically about Security/Operations. | GOV-06 |
| 8–10 | GOV-07/D7, GOV-08/D6, GOV-09/D5 | Correct cross-references. | GOV-07, GOV-08, GOV-09 |
| 11 | GOV-06 / D8 / GEM-05 | **Duplicate/overlapping response item.** It repeats GOV-06 and D8 while expanding the question to all specialist gates. | GEM-05 holds the broader specialist-gate policy; GOV-06 remains Security/Operations separation |
| 12 | D9 | **Unmapped legacy decision.** Product Owner authority boundaries are not a separate Phase 1D GOV ID and are not fully covered by GOV-02's appointment route. | Supplemental D9 section in Phase 1F |
| 13 | GOV-10 / D10 | D10 is Release Authority. | GOV-10 |
| 14 | GEM-01 | Unique. | GEM-01 |
| 15 | GEM-02 / GEM-04 | **Combined decision IDs.** Zero-paid policy and failure/fallback/Local Demo behavior are distinct choices and need separate responses. | GEM-02 and GEM-04 |
| 16–17 | GEM-03, GEM-06 | Unique. | GEM-03, GEM-06 |

**Coverage result:** the 17 response items cover the 16 formal GOV/GEM IDs,
but include duplicate mappings, a combined answer, and a D9 decision with no
GOV ID. The D1 reference for item 1 is wrong. Phase 1F captures each of the
16 formal IDs once and includes D9 as a separately labeled supplemental
decision. GOV-02's appointment-route selection is an internal sub-choice.

## 2. Decision authority and independent approval matrix

For every row, an owner response is a **policy choice only**. It does not by
itself appoint a role, create a specialist approval, authorize code/config
changes, enable Gemini, or authorize release.

| ID | Decision owner / category | Independent approval or verification required | Evidence and consequence | Does owner choice authorize implementation? |
|---|---|---|---|---|
| GOV-01 | User's declaration classification; Project Owner claim | Independent identity attribution before formal role status; authority verification is separate | Attributable declaration and verification record. Claim alone grants no authority. | No |
| GOV-02 | Appointment policy; Product Owner co-holding/route | Authorized appointment authority plus distinct authorized verifier; verifier cannot invent or supply appointing authority | Adopted authority rule, verifier scope/authority, identity, appointment scope/term/conflict and formal record. No appointment currently exists. | No |
| GOV-03 | User governance-model choice | Independent verification of any asserted authority basis; external body only if actually identified | Selected project-local or evidenced external route. Does not itself create root authority. | No |
| GOV-04 | User's appointment-term policy | Formal record process must enforce dates; independent validation before activation/renewal | Explicit bounded term and renewal rule. No auto-renewal. | No |
| GOV-05 | User's identity-verification policy | Yes—distinct, authorized verifier | Verification method and restricted evidence reference. GitHub ID proves account attribution only. | No |
| GOV-06 | User's Security/Operations separation policy | Yes—separate authorized Security reviewer and Operations reviewer decisions | Distinct, attributable gate records; neither substitutes for the other or product acceptance. | No |
| GOV-07 | User's legacy-record policy | Governance approval for schema/validator changes; Data Model review if actual data/schema scope requires it | Baseline records and versioned, non-destructive migration/cutover rules. | No |
| GOV-08 | User's evidence-handling policy | Privacy/Legal review as applicable; authorized access-control owner | Approved restricted store, access, retention, deletion, backup, and minimum-data rules. | No |
| GOV-09 | User's conflict policy | Independent authorized adjudicator when a material conflict needs resolution | Disclosure/recusal and recorded resolution; conflicted person cannot waive own conflict. | No |
| GOV-10 | User's release-separation policy | Yes—distinct, authorized Release Authority for exact scope | Passed prerequisite evidence and exact release decision. No blanket release. | No |
| Supplemental D9 | Product Owner authority boundary (Phase 1C; no Phase 1D GOV ID) | Formal governance approval of role scope; independent specialist gates remain separate for their subjects | Active appointment and approved scope required; PO decisions cannot certify or waive technical or independent gates. | No |
| GEM-01 | Product policy: single external provider | Independent Security and Provider Compatibility review; Operations verifies operational readiness separately | Enforceable Gemini-only selection, routing, execution, and no non-Gemini fallback. | No |
| GEM-02 | Product policy: zero-paid / Free Tier Only | Yes—Operations evidence for actual tier/billing/quota; Provider Compatibility model eligibility; Security enforcement review | Current authoritative model pricing/eligibility, project billing/tier evidence, quota controls, rejection tests. Policy alone does not prove $0/₹0 usage. | No |
| GEM-03 | Product policy: Chats/VOKKI scope | Security, Operations, and Privacy/Legal reviews as applicable; module acceptance evidence | Data-flow, safety/release behavior, Local Demo distinction, and module tests. | No |
| GEM-04 | Product policy: failures/no fallback | Security and Provider Compatibility; Operations recovery/failure review | Verified no silent switching, no misleading Local Demo output, honest errors, safe handling of ambiguous acknowledgement. | No |
| GEM-05 | Governance policy: specialist independence | Each applicable specialist must be separately authorized and decide within role; Security and Operations remain distinct | Independent Security, Operations, Privacy/Legal, Provider Compatibility; conditional Data Model; separate Release Authority. | No |
| GEM-06 | Runtime authorization boundary | Yes—independent Security and Operations plus other applicable reviews and separate technical authorization | Fence, regression/race/recovery evidence, exact-scope authorization; policy choices cannot lift NO-GO. | No |

## 3. Appointment authority conflict — required explicit choice

The source proposals disagree:

- **Phase 1B mechanism design:** the nominee cannot appoint themselves;
  Project Owner may appoint a Product Owner only when an active appointment
  explicitly delegates that power. Initial/root authority must be evidenced.
- **Phase 1C/1D recommendation:** proposes a personal-project exception
  allowing the declared Project Owner to make a separate Product Owner
  appointment, with an independent identity/process verifier.
- **Phase 1D co-signature:** requires a different authorized verifier to
  co-sign procedural validity.

These are not equivalent routes. A verifier can attest identity, evidence,
scope, or process only within their own authority. A verifier's signature
does not create the Project Owner's appointment power and is not automatically
a substantive appointment approval.

The owner must explicitly choose one route in GOV-02:

1. **Personal-project self-appointment rule:** adopt a new project-local rule
   that grants the verified Project Owner this narrow appointment power;
   specify who adopts that rule and how the independent verifier's authority
   is established. This is a formal change to Phase 1B and requires later
   governance-system review.
2. **Separate appointing authority:** identify a different person/body and
   provide authoritative evidence that it may appoint the Product Owner.
   The independent verifier remains distinct and does not replace that
   authority.
3. **Another documented route:** state the actual appointing authority,
   evidence basis, and distinct verification/approval functions.
4. **Defer:** leave the Product Owner role vacant and all dependent actions
   blocked until the authority is established.

**No route is approved or active.** The current appointment draft's
`[APPOINTING AUTHORITY NOT IDENTIFIED]` remains accurate. Repository
ownership, CODEOWNERS, a user declaration, or an identity verifier alone
cannot fill that gap.

## 4. Approval categories and sequence

1. **Project Owner declaration:** user's statement is a declaration only.
   Independent identity attribution and a separately defined authority
   policy are needed before formal role status.
2. **Product Owner appointment:** a separate decision and record under the
   approved authority route. It is not created by product-policy responses.
3. **Product policy:** the user may accept, reject, or edit the 16 proposals.
   Responses must later be recorded through an approved governance process;
   they do not enable runtime.
4. **Independent reviewer appointments:** Security, Operations,
   Privacy/Legal, Provider Compatibility, conditional Data Model, and Release
   Authority candidates require separate authority, identity, scope, and
   conflict checks. No names or appointments are supplied here.
5. **Security review:** separate threat/fence/security decision. It cannot
   be replaced by Product Owner or Operations approval.
6. **Operations review:** separate billing/tier/quota/topology/monitoring/
   recovery decision. It cannot be replaced by Product Owner or Security.
7. **Other specialist approvals:** Privacy/Legal, Provider Compatibility,
   and conditional Data Model decisions remain distinct and scope-specific.
8. **Release authorization:** a separate Release Authority decision for an
   exact change after mandatory gates pass. It is not implied by owner or
   specialist approval.
9. **Technical implementation authorization:** separate from all governance
   choices and reviews. No Phase 1F response grants it. Runtime remains
   NO-GO unless a future, explicit authorization follows successful gates.

## 5. Completion and acceptance checks

- GOV-01 through GOV-10: each has one response section.
- Phase 1C D9: separately captured as a supplemental decision because it
  has no dedicated Phase 1D GOV ID.
- GEM-01 through GEM-06: each has one response section.
- Phase 1E's 17 items: audited; the incorrect D1 mapping, duplicate/
  combined IDs, and unmapped D9 are identified above.
- Appointment route: explicit owner choice; verifier is not treated as an
  appointing authority.
- Reviewer independence: Security, Operations, other specialists, and
  Release Authority remain separate.
- Response status: no decision is preselected, approved, appointed, or
  recorded.
- Implementation/runtime: no implementation authority is granted; protected
  runtime remains **NO-GO**.
