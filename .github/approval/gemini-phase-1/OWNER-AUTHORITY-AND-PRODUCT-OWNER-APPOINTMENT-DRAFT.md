# PARMAR Owner Declaration and Product Owner Appointment — Draft

**Status: NON-OPERATIVE DRAFT.** This records a user-declared ownership
assertion and proposes a Product Owner appointment. It does not independently
verify ownership, appoint the declarant, create an approval record, or
authorize Gemini implementation, runtime enablement, live requests, billing,
or release. Runtime remains **NO-GO**.

## 1. User declaration

The user stated in the current request, dated 2026-12-01:

> “they are PARMAR's owner.”

This is recorded as a **user-declared assertion only**. The conversation does
not identify the declarant by legal name, verified GitHub login/user ID,
employer, legal entity, company registration, or documented delegated
authority. No such facts or external evidence are inferred.

### Relevant repository evidence

The public GitHub repository
[`mksp1319-parmar/PARMAR-v1`](https://github.com/mksp1319-parmar/PARMAR-v1)
is under a GitHub **User** owner namespace. The public CODEOWNERS file uses
`@mksp1319-parmar` as a repository-owner fallback. This does not establish
that the current user is that account holder or that the account holder has
legal, organizational, or product-governance authority. The public
organization endpoint for that handle returned HTTP 404. No legal entity or
separate governing body was established by this check.

## 2. Proposed role assignment

| Role | Proposed holder | Status and boundary |
|---|---|---|
| PARMAR Project Owner | User | **User-declared; identity and authority not independently verified.** |
| PARMAR Product Owner | User | **Proposed only; not appointed or effective.** Effective only after the appointment authority, route, identity, scope, and formal record requirements below are satisfied. |
| Security Reviewer | Independent authorized reviewer | **Unassigned.** Must be separately nominated, authority-verified, conflict-checked, and independent of the PO and implementation authors for the applicable review. |
| Operations Reviewer | Independent authorized reviewer | **Unassigned.** Must make a separate operational decision; cannot be replaced by PO approval or Security approval. |
| Privacy/Legal Reviewer | Independent qualified reviewer | **Unassigned.** Must be assigned by an authorized organization/governance authority for the applicable jurisdiction and data scope. |
| Provider Compatibility Reviewer | Independent authorized reviewer | **Unassigned.** Must assess Gemini API/model compatibility and no-fallback behavior. |
| Release Authority | Separate authorized release decision-maker | **Unassigned.** Must be distinct from the Product Owner and make any release decision under the applicable governance rules. |

No reviewer is nominated by this draft. A candidate for Project Owner or
Product Owner may not self-verify their identity or appointment authority.

## 3. Proposed Product Owner decision scope

Subject to a verified appointment and formal decision route, the Product Owner
may make bounded product-policy decisions about:

1. Gemini as the only external AI provider in the initial programme.
2. Preserving existing non-Gemini adapter source while requiring the Gemini
   programme to block non-Gemini authorization, selection, routing, execution,
   and fallback.
3. Strict **₹0 / Free Tier Only** product requirements, including no paid
   model/tier, billing activation, credits/top-up, paid fallback, or automatic
   upgrade.
4. Product scope and sequencing for the shared PARMAR AI engine, PARMAR Chats,
   and VOKKI.
5. Priorities and scope for Agent Studio, Workflow Builder, Knowledge Hub,
   Learning Workspace, Data & Analytics Studio, and approved Marketplace
   capabilities.
6. User-facing behavior, eligible use cases, data-sharing expectations,
   consent/notice requirements, Local Demo distinction, error behavior, and
   user experience.

These are **decisions for the appointed PO**, not decisions made by this
draft. PO authority does not prove that controls are implemented and cannot:

- approve security sufficiency or waive any Security finding;
- approve operational topology, project tier, billing state, quota, or
  recovery readiness;
- replace Privacy/Legal or Provider Compatibility review;
- approve schema changes unless separately delegated and reviewed;
- remove or bypass `require_atomic_authorization_fence()` NO-GO;
- enable provider configuration, authorize a live request, activate paid
  billing, or approve release/deployment.

Security, Operations, Privacy/Legal, Provider Compatibility, and Release
decisions remain separate, attributable, and independently reviewed. Data
Model review is conditional on a confirmed schema or migration change.

## 4. Proposed appointment record (not submitted or effective)

The following is a draft record template. Bracketed values are intentionally
unfilled; they are not approvals or verified facts.

```yaml
draft_record_id: PARMAR-GEMINI-PO-APPOINTMENT-DRAFT-01
record_status: DRAFT_NOT_EFFECTIVE
declaration:
  declarant: "User (identity not independently verified)"
  statement: "they are PARMAR's owner"
  source: "User request in this session"
  declared_on: "2026-12-01"
  verification_status: USER_DECLARED_ONLY
  identity_evidence: "[NOT PROVIDED]"
  ownership_or_authority_evidence: "[NOT PROVIDED]"
proposed_appointment:
  project_owner: "User (proposed recognition; not independently verified)"
  product_owner: "User (proposed appointment; not effective)"
  appointing_authority: "[NOT IDENTIFIED]"
  authority_basis: "[NOT PROVIDED]"
  independent_verifier: "[NOT IDENTIFIED]"
  verified_identity:
    legal_or_display_identity: "[NOT PROVIDED]"
    github_login: "[NOT PROVIDED]"
    github_user_id: "[NOT PROVIDED]"
  scope: "PARMAR Gemini-first product-policy decisions only"
  effective_from: "[NOT SET]"
  expires_or_review_date: "[NOT SET]"
  conflicts: "[NOT DECLARED / NOT REVIEWED]"
proposed_decisions:
  - "Gemini-only initial external provider scope"
  - "Preserve non-Gemini adapter source; block its use in this programme"
  - "Strict ₹0 / Free Tier Only product policy"
  - "PARMAR Chats and VOKKI scope and priorities"
  - "Future module integration priorities"
  - "Product behavior, privacy expectations, and user experience"
authority_limits:
  - "Does not replace independent Security, Operations, Privacy/Legal, or Provider Compatibility review"
  - "Does not appoint specialist reviewers"
  - "Does not change runtime NO-GO, enable Gemini, authorize live requests, activate billing, or approve release"
formal_record_route:
  status: "NOT SUPPORTED BY CURRENT SPECIALIST SCHEMA"
  required_before_effective: "Governance-authorized role-specific workflow and validator support; exact-commit and artifact-digest binding"
appointment_decision:
  decision: "[PENDING AUTHORIZED APPOINTMENT AUTHORITY]"
  rationale: "[PENDING]"
  evidence: []
  conditions: []
  limitations: []
  github_review: "[PENDING FORMAL ROUTE]"
```

The current specialist record schema does not accept this draft as a formal
record. Do not copy it into `.github/approval/records.json`.

## 5. Evidence and formal action required

Before the proposed appointment can become effective, the authorized
governance process must obtain and preserve:

1. **Declarant identity:** verified identity and a reliable link between the
   current user and the person/account proposed for appointment. A GitHub login
   and immutable user ID may establish GitHub account identity only; they do
   not establish legal identity or organizational authority.
2. **Project ownership basis:** authoritative evidence of who owns or governs
   PARMAR and what “Project Owner” means. Use the applicable charter, signed
   delegation, ownership/transfer record, or other authoritative source.
   Do not assume a company exists or require company-registration evidence
   unless that is the actual governing structure.
3. **Appointment authority:** evidence that the appointing person/body has
   authority to appoint a Product Owner for this project and scope. The
   proposed candidate cannot be the sole verifier of their own authority.
4. **Decision-route authorization:** an authorized governance decision on the
   record mechanism, decision scope, term/review date, conflict process,
   revocation and supersession procedure.
5. **Formal workflow compatibility:** a separately reviewed change to the
   relevant role/schema/identity-register/validator/workflow definitions, if
   the governance authority selects the existing approval system. PO records
   must remain distinct from specialist approvals.
6. **Appointment decision:** a bound `APPROVED`, `REJECTED`, or
   `NEEDS_CHANGES` outcome, rationale, evidence references, conditions,
   limitations, conflict disposition, verified identity/authority, timestamp,
   and exact artifact commit/digests, submitted through the authorized route.
7. **Independent specialist nominations:** authority-verified candidates,
   scope/affiliation evidence, immutable GitHub identity, conflict disclosures,
   and distinct role decisions for Security, Operations, Privacy/Legal, and
   Provider Compatibility. Release Authority remains separate. No names are
   supplied or inferred here.

## 6. Current schema and validator compatibility

**Current result: incompatible with a formal Product Owner appointment record.**

- `approval-record.schema.json` has `additionalProperties: false` and limits
  `role` to Security, Data Model, Operations, Privacy/Legal, Provider
  Compatibility, and Release Authority.
- `reviewer-identity-register.schema.json` and the current
  `reviewer-identity-register.json` allow only those six roles; the register
  is empty.
- `specialist-roles.json` defines the six specialist/release authorities and
  does not define Project Owner or Product Owner.
- `validate-specialist-approvals.py` has a matching `ALLOWED_ROLES` set,
  checks the submitted reviewer against the role register and GitHub identity,
  requires an attributable GitHub `APPROVED` review bound to the exact PR and
  commit, checks the artifact digests, and assigns distinct reviewers for
  required specialist stages. A Product Owner value would currently be
  rejected; merely inserting a record or identity would fail validation.

No schema, validator, role metadata, identity register, approval record, or
workflow was changed. A future governance-authorized extension must define
Product Owner authority and role-specific record validation without allowing
the PO record to satisfy Security, Operations, Privacy/Legal, Provider
Compatibility, Data Model, or Release gates.

## 7. Dependency-ordered next steps

1. An authorized human identifies the governing entity and supplies
   authoritative evidence of who can approve the Product Owner route and
   appointment. This is the **next required decision**; repository ownership
   alone is insufficient.
2. A separate authorized verifier validates the user's identity, ownership
   basis, appointment authority, scope, term, and conflicts. If the evidence
   does not establish authority, record the result as `NEEDS_CHANGES` or
   `REJECTED`; do not appoint.
3. The authorized governance body approves the formal PO decision-record
   route. If it chooses the existing specialist approval system, approve and
   review the necessary schema/identity/validator/workflow changes in a
   separate governance change. Do not modify those files under this task.
4. Only after steps 1–3, record the Product Owner appointment in the approved
   system and then obtain the bounded Gemini product decisions.
5. Independently nominate and verify the specialist reviewers. Product
   decisions establish scope; they do not satisfy specialist gates.
6. Proceed to fence implementation and tests only after all required product,
   security, privacy, provider, and operations decisions are satisfied. Keep
   the runtime NO-GO until the separate technical authorization gate passes.

No reviewer is appointed, no Gemini PO approval is created, and no live
provider request or release is authorized by this draft.
