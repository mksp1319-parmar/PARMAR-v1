# PARMAR Project Owner / Product Owner Governance Mechanism

**Status: GOVERNANCE DESIGN PROPOSAL — NOT APPROVED OR IMPLEMENTED**

This design proposes a role and appointment mechanism for governance review.
No person is appointed, no approval is created, and no existing schema,
validator, workflow, identity register, approval record, or runtime control is
changed by this document. The Gemini runtime remains **NO-GO**.

The specifically requested `PHASE-1B-PROJECT-OWNER-PRODUCT-OWNER-GOVERNANCE-MECHANISM-DESIGN.md`
file is not present in the repository. This existing, detailed mechanism
design is used as the single primary artifact and is updated with the Phase 1K
design below; no duplicate Phase 1K planning document is created. The Phase 1K
recommendation is design-only and does not formally adopt the personal-project
appointment rule.

## 1. Existing system audit

Classification:

- **Verified** — directly confirmed in the current repository artifact.
- **Documented but unverified** — stated in a repository governance document,
  but not established as active external authority/control.
- **Missing** — no supporting record/behavior exists in the inspected files.
- **Proposed** — design choice in this document, not an accepted rule.

| Area | Finding | Classification / consequence |
|---|---|---|
| `approval-record.schema.json` | The record is a closed object (`additionalProperties: false`); role values are legacy title strings for Security, Data Model, Operations, Privacy/Legal, Provider Compatibility, and Release Authority. Records require a reviewer identity, evidence, conflicts, exact commit/file digests, an attributable GitHub review, a decision, and lifecycle status. | **Verified.** A Project Owner/Product Owner record is rejected by schema today. New record types require an explicit versioned schema. |
| `reviewer-identity-register.schema.json` | Closed format `parmar-specialist-reviewer-register-v1`; entries represent reviewers and have a flat list of allowed specialist/release role strings, one GitHub login and immutable user ID, affiliation, authority fields, and verification time. | **Verified.** It cannot express Project Owner appointments, scope, appointing authority, term, suspension, or revocation. |
| `reviewer-identity-register.json` | Current `reviewers` array is empty. | **Verified.** No one currently has a registered specialist role. |
| `records.json` | Current approval `records` array is empty. | **Verified.** There are no formal specialist approvals or records to migrate in this worktree. Recheck at implementation time. |
| `specialist-roles.json` | Defines six specialist/release roles and their separation or qualification requirements. No Project Owner or Product Owner role is defined. | **Verified.** Adding roles requires role metadata and validation changes, not merely a JSON enum edit. |
| `validate-specialist-approvals.py` role policy | `ALLOWED_ROLES` and reviewer-register parsing are hard-coded to the same six legacy strings and v1 register format. Role membership requires exact login, user ID, authority ID/basis, affiliation, and role match; the validator calls GitHub's Users API to verify login and immutable ID. | **Verified.** New codes require coordinated validator and schema changes. GitHub identity lookup does not prove legal identity, organizational delegation, or qualification. |
| Approval binding | The validator requires an actual matching GitHub review for the exact repository/PR/review ID/commit, checks PR/commit author identities, and verifies reviewed artifacts. A reviewer cannot approve their own implementation. It also checks supersession, expiry, decision/status, and artifact digests. | **Verified.** Preserve these controls for all new records. A user message or CODEOWNERS match alone is not a formal decision. |
| Protected-stage separation | `STAGE_REQUIREMENTS` is role-specific; the validator allocates distinct immutable reviewer IDs across required roles. Only current, unexpired `APPROVED` records with unchanged artifacts count. | **Verified.** PO decisions must never be accepted as a substitute for any reviewer role or stage gate. |
| GitHub Actions workflow | Local `parmar-specialist-approvals.yml` runs for pull requests and pushes to `main`, gives the job only `contents: read` and `pull-requests: read`, passes `github.token`, and runs the validator. | **Verified locally.** This does not prove the workflow is active remotely or branch/ruleset enforcement is enabled. The prior public audit reported no repo rulesets and could not inspect branch protection without authentication; recheck before implementation. |
| Appointment draft | `OWNER-AUTHORITY-AND-PRODUCT-OWNER-APPOINTMENT-DRAFT.md` records the user's declaration and a proposed, non-effective PO appointment. The Phase 1J capture states not to request repeat proof of Project Owner status. | **Verified.** It is a draft artifact, not an identity-register entry or approval record. Any future identity check is for attribution of a formal record, not a renewed ownership-proof request. |
| Action register | ACT-14 (route) and ACT-15 (identity/authority/appointment) are blocked. ACT-11 records only the unrelated PO-13 packaging disposition. | **Verified.** Neither ACT-11 nor repository owner status authorizes a Gemini appointment. |
| Onboarding policy | The onboarding proposal requires role-specific authority evidence, conflict disclosure, exact commit/digest binding, independent specialist review, and rejects inference from GitHub identity alone. | **Documented but unverified.** It is not itself an appointment or evidence that the route was adopted. |
| Governing authority | The user has declared Project Owner status for this personal project. No external organization is inferred. No formal owner-decision mechanism or adopted personal-project appointment rule is in the current records. | **Partly declared; formal rule missing.** The proposed project-local rule in §14 would be the source of limited appointment authority if formally adopted. Repository ownership or a verifier's signature is not that source. |

### Dependency and compatibility map

The current data path is:

`records.json` → `approval-record.schema.json` → `validate-specialist-approvals.py`
→ `reviewer-identity-register.json` and its schema → GitHub PR/review APIs
→ `STAGE_REQUIREMENTS` authorization.

The Actions workflow invokes the validator and supplies its read-only GitHub
token. The local ruleset proposal names the workflow's existing required check
context; changing the workflow/job name can silently invalidate that proposal
or any subsequently activated ruleset.

Consequently, a role addition must be coordinated across the record schema,
role registry, identity-register schema/format, validator's accepted role
mapping and stage logic, record lifecycle checks, tests, and CI. A role-only
edit would be incomplete. Current empty registers reduce migration risk but
do not remove the need for v1 compatibility or reinspection of the actual
records at implementation time.

## 2. Canonical proposed role model

Use the requested uppercase identifiers as canonical codes. Preserve existing
display labels as legacy aliases only during a controlled compatibility
period.

| Role ID | Class | Authority and boundary |
|---|---|---|
| `PROJECT_OWNER` | Project governance | Accountable for project-level stewardship under the adopted personal-project rule. May issue a separate, scoped Product Owner appointment only if the personal-project appointment rule has first been formally adopted. Does not approve specialist gates or release. |
| `PRODUCT_OWNER` | Product policy | Decides approved product scope, priorities, user-facing behavior, data-sharing expectations, and trade-offs within an active appointment. Cannot certify implementation, security, legal compliance, operations, provider compatibility, or release. |
| `GOVERNANCE_VERIFIER` | Limited record verification | Verifies appointment attribution and record facts under the adopted rule. Cannot grant appointment authority, approve product policy, or satisfy any specialist gate. |
| `SECURITY_REVIEWER` | Independent specialist | Independently assesses threat model, authorization/fence, isolation, secret handling, misuse, residual risk, and security acceptance. Must not be the PO for the same scope or approve own implementation. |
| `DATA_MODEL_REVIEWER` | Conditional independent specialist | Reviews identity/authorization data models, role/register schemas, and migrations when those structures change. A purely documentary JSON-schema proposal without a persisted model change does not alone trigger the gate; the Phase 1K role/identity projection design does require review. |
| `OPERATIONS_REVIEWER` | Independent specialist | Independently verifies topology, secret/project boundary, Free Tier/billing evidence, quota/runbooks, monitoring, recovery, and disable behavior. Must not be the PO for the same scope. |
| `PRIVACY_LEGAL_REVIEWER` | Independent qualified specialist | Reviews jurisdiction, lawful basis, data classes, disclosure, consent, retention, deletion, and applicable Google terms. Product preference is not legal approval. |
| `PROVIDER_COMPATIBILITY_REVIEWER` | Independent specialist | Verifies exact Gemini API/model/request/error contract, supported features, and no-fallback behavior. Does not establish project quota/billing state. |
| `RELEASE_AUTHORITY` | Separate release role | Approves only exact release/change scope after required gates. Must be distinct from the PO and from any author/implementer for that release decision. |

Project Owner and Product Owner may be held by the same person through
separate, scope-limited records. Under the proposed personal-project route,
an explicitly adopted governance rule—not a verifier—grants the Project
Owner authority to issue a separate Product Owner appointment to themselves.
The appointment remains ineffective until it is separately recorded,
accepted, independently verified for the prescribed facts, and valid under
the rule. The PO must not count toward Security, Operations, Privacy/Legal,
Provider Compatibility, Data Model, or Release Authority requirements. For
any stage requiring distinct reviewers, the validator must enforce distinct
immutable GitHub user IDs; at minimum, the PO, Security, and Operations IDs
must all differ for the Gemini authorization stage.

`specialist-roles.json` should become the canonical role-policy metadata
source, with fields for `id`, `display_name`, `class`, `required_authority`,
`scope`, `may_decide`, `must_not_decide`, `independence`, and
`appointment_rules`. The validator must load or validate against these
definitions rather than maintain a second drifting allow-list.

Proposed role-catalog shape (illustrative; no file is changed):

```json
{
  "format": "parmar-governance-roles-v2",
  "roles": [
    {
      "id": "PROJECT_OWNER",
      "display_name": "Project Owner",
      "class": "governance",
      "required_authority": "Declared Project Owner acting under the formally adopted personal-project rule, or another explicitly authorized route",
      "may_decide": ["project_stewardship", "delegated_role_appointments"],
      "must_not_decide": ["unscoped_appointment", "specialist_approval", "runtime_no_go_override"],
      "independence": ["appointee_must_not_be_sole_approver_or_verifier_of_own_appointment"],
      "appointment_rules": {
        "may_appoint": ["PRODUCT_OWNER"],
        "authority_rule_required": "PARMAR_PERSONAL_PROJECT_GOVERNANCE_V1",
        "self_appointment_allowed": true,
        "independent_verification_required": true,
        "may_cohold_with": ["PRODUCT_OWNER"]
      }
    },
    {
      "id": "PRODUCT_OWNER",
      "display_name": "Product Owner",
      "class": "product_policy",
      "required_authority": "Active, scope-limited appointment record",
      "may_decide": ["product_scope", "priorities", "user_experience", "data_sharing_policy"],
      "must_not_decide": ["security_acceptance", "operations_readiness", "privacy_legal_approval", "release", "runtime_no_go_override"],
      "independence": ["must_not_satisfy_any_independent_reviewer_role"],
      "appointment_rules": {
        "may_appoint": [],
        "delegation_required": false,
        "may_cohold_with": ["PROJECT_OWNER"]
      }
    },
    {
      "id": "GOVERNANCE_VERIFIER",
      "display_name": "Governance Verifier",
      "class": "limited_verification",
      "required_authority": "Explicit verification function under the adopted personal-project rule",
      "may_decide": ["appointment_record_fact_verification"],
      "must_not_decide": ["appoint_role", "adopt_authority_rule", "product_policy", "specialist_approval", "runtime_no_go_override"],
      "independence": ["distinct_from_appointee_and_implementation_authors"]
    },
    {
      "id": "SECURITY_REVIEWER",
      "display_name": "Security Reviewer",
      "class": "independent_review",
      "required_authority": "Verified independent security authority",
      "may_decide": ["security_review_scope"],
      "must_not_decide": ["product_policy", "operations_approval"],
      "independence": ["distinct_from_product_owner_and_implementation_authors"]
    },
    {
      "id": "DATA_MODEL_REVIEWER",
      "display_name": "Data Model Reviewer",
      "class": "conditional_independent_review",
      "required_authority": "Verified data/schema and migration authority",
      "may_decide": ["data_model_review_scope"],
      "must_not_decide": ["product_policy", "security_approval", "operations_approval"],
      "independence": ["required_only_when_persistent_schema_or_migration_changes"]
    },
    {
      "id": "OPERATIONS_REVIEWER",
      "display_name": "Operations Reviewer",
      "class": "independent_review",
      "required_authority": "Verified operational or infrastructure authority",
      "may_decide": ["operations_readiness_scope"],
      "must_not_decide": ["product_policy", "security_approval"],
      "independence": ["distinct_from_product_owner_and_security_reviewer"]
    },
    {
      "id": "PRIVACY_LEGAL_REVIEWER",
      "display_name": "Privacy/Legal Reviewer",
      "class": "independent_review",
      "required_authority": "Qualified reviewer authorized for the applicable jurisdiction and data scope",
      "may_decide": ["privacy_legal_review_scope"],
      "must_not_decide": ["product_policy", "security_approval", "operations_approval"],
      "independence": ["distinct_from_product_owner_for_the_reviewed_decision"]
    },
    {
      "id": "PROVIDER_COMPATIBILITY_REVIEWER",
      "display_name": "Provider Compatibility Reviewer",
      "class": "independent_review",
      "required_authority": "Verified provider/API protocol compatibility authority",
      "may_decide": ["provider_compatibility_scope"],
      "must_not_decide": ["product_policy", "operations_billing_evidence", "security_approval"],
      "independence": ["distinct_from_product_owner_for_the_reviewed_decision"]
    },
    {
      "id": "RELEASE_AUTHORITY",
      "display_name": "Release Authority",
      "class": "release",
      "required_authority": "Verified change-control and release authority",
      "may_decide": ["exact_release_scope"],
      "must_not_decide": ["waive_missing_gates", "blanket_release"],
      "independence": ["distinct_from_product_owner_and_implementation_authors"]
    }
  ]
}
```

## 3. Owner declaration and appointment lifecycle

### 3.1 Owner declaration and attribution

The user has declared Project Owner status for this personal project. Treat
that declaration as the owner baseline; do not ask the user to prove or
restate ownership. Do not infer legal title, an external organization, or
organizational authority from that declaration.

If a later formal record must identify who made an owner decision, verify
identity attribution to the authenticated account/session and bind the event
to its exact decision and artifact. This checks who made the record; it does
not reopen or adjudicate the ownership declaration. Do not require passwords,
API keys, or unnecessary personal identity documents. Keep any necessary
non-public evidence outside the repository and store only a restricted
reference or digest.

The declaration, formal adoption of the personal-project rule, and a
Product Owner appointment are separate records and decisions. A declaration
alone does not appoint a Product Owner, satisfy an independent review, or
authorize implementation or release.

### 3.2 Appointment issuer and bootstrap authority

For this personal project, the recommended authority source is a
project-local governance rule, not an assumed organization or external
appointing body:

1. Define `PARMAR_PERSONAL_PROJECT_GOVERNANCE_V1`. If formally adopted by
   the declared Project Owner through an authenticated owner-decision
   mechanism, it explicitly authorizes that Project Owner to issue a
   separate `PRODUCT_OWNER` appointment to themselves for the rule's bounded
   PARMAR product-policy scope. This one-time bootstrap decision is based on
   the user's existing declaration; it does not require an external
   organization or renewed ownership proof.
2. The rule adoption is not the appointment. A later, separate appointment
   record must identify the Project Owner authority rule and adoption event,
   appointee, product scope, limits, term, conflict disclosure, acceptance,
   and revocation path.
3. An independent verifier, separate from the appointee and the Project
   Owner/Product Owner principal, verifies attribution, the cited adopted
   rule, scope, dates, conflict disclosure, acceptance, and record integrity.
   The verifier attests those facts only. They do not adopt the rule, grant
   appointment authority, choose the appointee, approve product policy, or
   replace any specialist.
4. The policy must define verifier eligibility and selection before use.
   No verifier is identified or appointed by this design. If an independent
   verifier is unavailable or cannot verify a required fact, the appointment
   remains ineffective.
5. If the owner does not formally adopt this route, the Product Owner role
   remains vacant unless a different, explicitly authorized route is
   established. Do not infer appointment authority from repository
   administration, CODEOWNERS, a verifier's signature, or an owner-response
   draft.

The rule is a recommendation, not an adopted policy. In particular,
GOV-02's Phase 1J response is **DRAFT PROPOSED — NOT APPROVED** and does not
activate this route.

### 3.3 Start, expiry, revocation, replacement

- An appointment is active only when the required approver and independent
  verifier decisions are attributable, all records are valid, `valid_from`
  has passed, `expires_at` is in the future, no revocation/suspension exists,
  and scope matches the action.
- `expires_at` is mandatory; no indefinite appointment. The policy owner must
  decide the maximum term. The Phase 1J draft proposes a 12-month term with
  renewal, but it is **not formally approved**. Renewal requires a new
  appointment event and fresh verification; there is no automatic renewal.
  Expiry immediately removes the appointment from the active-role projection.
- Revocation is a new, append-only `ROLE_REVOCATION` event with authority,
  reason, timestamp, affected appointment ID, and exact artifact binding.
  The current-state projection immediately treats the appointment as
  inactive; it must not wait for a scheduled review.
- Replacement is a new appointment record. Do not overwrite or delete the
  revoked/expired/superseded appointment. History retains decision, reason,
  conditions, and effective dates.
- When identity, authority, conflict status, or appointment evidence becomes
  doubtful, fail closed and suspend the role pending a new decision.

## 4. Proposed record and identity formats

These are design examples only. Bracketed values are placeholders. Do not
insert them into the current `records.json` or identity register.

### 4.1 Owner declaration JSON example

```json
{
  "record_type": "OWNER_DECLARATION",
  "declaration_id": "DECL-DRAFT-0001",
  "status": "DECLARED",
  "declarant": {
    "principal_id": "[assigned after identity verification]",
    "display_identity": "[not supplied]",
    "github_login": "[not supplied]",
    "github_user_id": null
  },
  "assertion": {
    "role_claimed": "PROJECT_OWNER",
    "statement": "I declare that I am the PARMAR Project Owner.",
    "scope": ["PARMAR project governance"],
    "basis": "[not supplied]"
  },
  "submitted_at": "[RFC3339 UTC timestamp]",
  "evidence_refs": [],
  "verification": {
    "verifier_principal_id": null,
    "authority_ref": null,
    "outcome": "PENDING",
    "verified_at": null,
    "limitations": ["Account attribution is not a claim about external legal title."]
  },
  "artifact_binding": {
    "repository": "mksp1319-parmar/PARMAR-v1",
    "commit_sha": "[40 lowercase hex characters]",
    "files": []
  }
}
```

The declaration example is not an approval or a Product Owner appointment.
Any identity verification is limited to attribution of the formal record;
it must not reopen the user's declared Project Owner status or attribute
unconfirmed wording as a quote.

### 4.2 Product Owner appointment record JSON example

```json
{
  "record_type": "ROLE_APPOINTMENT",
  "appointment_id": "APPT-DRAFT-0001",
  "role_id": "PRODUCT_OWNER",
  "principal_id": "[verified principal ID]",
  "appointing_authority": {
    "authority_id": "PARMAR_PERSONAL_PROJECT_GOVERNANCE_V1",
    "principal_id": "[authorized appointing principal]",
    "authority_basis_ref": "[formal rule-adoption event ID]",
    "appoint_roles": ["PRODUCT_OWNER"],
    "decision": "PENDING"
  },
  "independent_verification": {
    "verifier_principal_id": "[different authorized verifier]",
    "evidence_refs": ["[non-sensitive evidence ID and digest]"],
    "decision": "PENDING",
    "verified_at": null
  },
  "appointment": {
    "scope": [
      "Gemini-only initial external provider policy",
      "Preservation of non-Gemini adapter source with use blocked",
      "Strict ₹0 / Free Tier Only product requirement",
      "PARMAR Chats and VOKKI product scope and priority",
      "Future PARMAR module priorities",
      "Product behavior, privacy expectations, and user experience"
    ],
    "prohibited_authority": [
      "Security approval or waiver",
      "Operations/billing/quota approval",
      "Privacy/Legal approval",
      "Provider Compatibility approval",
      "Runtime NO-GO override",
      "Live request, paid billing, or release authorization"
    ],
    "valid_from": null,
    "expires_at": null,
    "conflicts": ["[declare actual conflicts or explicitly declare none]"],
    "conflict_disposition": "[pending appointing authority decision]",
    "accepted_by_appointee": false
  },
  "decision": "PENDING",
  "status": "DRAFT_NOT_EFFECTIVE",
  "supersedes": null,
  "revokes": null,
  "rationale": "[pending]",
  "artifact_binding": {
    "repository": "mksp1319-parmar/PARMAR-v1",
    "pull_request_number": null,
    "review_id": null,
    "commit_sha": "[40 lowercase hex characters]",
    "files": []
  }
}
```

This is not valid as a formal approval under today's schema. Production
appointment events must have non-null, schema-validated authority, identity,
decision, dates, evidence, commit/digests, and an attributable review. A
`PENDING`/draft entry never appears as an active role.

### 4.3 Proposed identity-register entry

```json
{
  "principal_id": "[stable opaque ID]",
  "github_login": "[verified GitHub login]",
  "github_user_id": 0,
  "verified_affiliation": "[verified affiliation or explicitly approved value]",
  "identity_evidence_ref": "[restricted evidence ID; no sensitive document content]",
  "verified_by": {
    "principal_id": "[authorized verifier ID]",
    "authority_ref": "[verifier authority record ID]",
    "verified_at": "[RFC3339 UTC timestamp]"
  },
  "role_assignments": [
    {
      "role_id": "PROJECT_OWNER",
      "appointment_id": "[active appointment record ID]",
      "authority_id": "[appointing authority ID]",
      "scope": ["PARMAR project governance"],
      "appoint_roles": ["PRODUCT_OWNER"],
      "valid_from": "[RFC3339 UTC timestamp]",
      "expires_at": "[RFC3339 UTC timestamp]",
      "status": "ACTIVE"
    },
    {
      "role_id": "PRODUCT_OWNER",
      "appointment_id": "[separate active appointment record ID]",
      "authority_id": "[appointing authority ID]",
      "scope": ["Gemini-first product policy"],
      "appoint_roles": [],
      "valid_from": "[RFC3339 UTC timestamp]",
      "expires_at": "[RFC3339 UTC timestamp]",
      "status": "ACTIVE"
    }
  ]
}
```

`github_user_id: 0` is a placeholder, not a valid GitHub ID. The identity
register should be a deterministic projection of valid appointment events,
not an independently editable source of authority. If its projection does
not match the appointment ledger, validation fails closed. Project Owner and
Product Owner may appear on the same principal only through separate active
appointments; the same principal cannot be the appointee and sole verifier of
either appointment.

## 5. Record/schema design

### 5.1 Canonical role IDs and legacy names

New records use exactly the requested codes:

```text
PROJECT_OWNER
PRODUCT_OWNER
GOVERNANCE_VERIFIER
SECURITY_REVIEWER
DATA_MODEL_REVIEWER
OPERATIONS_REVIEWER
PRIVACY_LEGAL_REVIEWER
PROVIDER_COMPATIBILITY_REVIEWER
RELEASE_AUTHORITY
```

Map old strings only when reading legacy records:

```text
Security               -> SECURITY_REVIEWER
Data Model             -> DATA_MODEL_REVIEWER
Operations             -> OPERATIONS_REVIEWER
Privacy/Legal          -> PRIVACY_LEGAL_REVIEWER
Provider Compatibility -> PROVIDER_COMPATIBILITY_REVIEWER
Release Authority      -> RELEASE_AUTHORITY
```

No legacy string maps to `PROJECT_OWNER` or `PRODUCT_OWNER`. Reject unknown
values. New records must not write legacy role strings.

### 5.2 Versioned record schema proposal

1. Keep `approval-record.schema.json` as the strict closed v1 specialist
   schema. Add a separately versioned, strict v2 governance-record schema;
   do not widen or reinterpret the v1 role enum.
2. Preserve the existing specialist decision object and records as v1
   exactly, so historical records remain verifiable.
3. Add a v2 discriminated union for:
   - `OWNER_DECLARATION` and `AUTHORITY_RULE_ADOPTION` bootstrap events;
   - `ROLE_APPOINTMENT` / `ROLE_REVOCATION` lifecycle events;
   - `OWNER_DECISION` records with `role_id: PROJECT_OWNER` or
     `PRODUCT_OWNER`;
   - `SPECIALIST_DECISION` records with one of the reviewer role IDs;
   - `TECHNICAL_EVIDENCE_ACCEPTANCE`,
     `IMPLEMENTATION_AUTHORIZATION`, and `RELEASE_AUTHORIZATION` records.
4. Require rationale, evidence, actor identities, conflicts, conditions,
   limitations, decision, status, timestamp, exact commit and file SHA-256
   digests, and event-specific attribution. Preserve actual GitHub review
   binding for v1 and v2 specialist decisions. A v2 owner decision must bind
   to an authenticated owner-decision event; if the owner is the PR author,
   do not treat a self-review as valid—use a separately authenticated owner
   event and retain independent merge review. Add decision ID, scope, and
   supersession/revocation linkage without permitting silent edits.
5. Appointment events additionally require appointee principal, role,
   adopted authority-rule/event reference, issuer, scope, independent
   verifier attestation, acceptance, `valid_from`, mandatory `expires_at`,
   conflict declaration and disposition, and revocation/supersession links.
   The verifier attests the record facts; the verifier is not the appointing
   authority.
6. Product decisions are policy records only. They are never in
   `STAGE_REQUIREMENTS` and never count as a specialist review.
7. Keep strict v1 and v2 envelopes. The validator accepts the current v1
   envelope and proposed v2 envelope during migration; v2 writers emit only
   canonical role IDs. Reject unknown versions and mixed formats not defined
   by schema.

### 5.3 Identity-register schema proposal

- Introduce a versioned role-holder format (proposed
  `parmar-governance-role-register-v2`) with a `principals` array, stable
  opaque `principal_id`, verified GitHub account identity, affiliation
  evidence reference, verifier authority, and scoped `role_assignments`.
- Each role assignment includes canonical `role_id`, `appointment_id`,
  `authority_id`, scope, `appoint_roles`, start, mandatory expiry, and current
  state. The register is derived and checked against appointment/revocation
  records; no manual grant creates authority.
- Keep support for `parmar-specialist-reviewer-register-v1` as read-only
  compatibility during transition. Normalize legacy role strings in memory;
  do not rewrite historic entries or records merely to normalize display.
- Register update, appointment event, and verification happen in one reviewed
  governance PR. The validator rejects missing, expired, revoked,
  superseded, duplicate, or inconsistent assignments.

## 6. Validator change specification

Extend `validate-specialist-approvals.py` in place or extract a shared
governance validator while preserving the existing CLI and workflow check
context. Required behavior:

1. **Versioned parsing:** validate the current v1 envelope/records exactly as
   today; validate v2 via strict discriminated schemas. Reject extra
   properties, unknown versions, duplicate record IDs, duplicate principals,
   malformed timestamps, digest mismatch, dangling supersession/revocation,
   and illegal state transitions.
2. **Canonical authorization:** map legacy role names to canonical codes only
   in the v1 adapter; use canonical codes for all v2 writes and stage
   requirements. Do not infer appointment authority from `roles` strings.
3. **Appointment chain:** derive active roles only from approved,
   non-expired appointment events whose authority rule or delegation was
   active for the target role and scope at decision time, whose verifier is
   distinct and authorized, whose appointee accepted, and whose
   PR/review/commit/digests validate. For this personal-project route, the
   root authority is the separately adopted owner rule, bound to an
   attributable owner decision; do not require or infer an external
   organization. The verifier checks the record and attribution, not the
   owner's authority to adopt that rule.
4. **Bounded personal-project appointment:** permit the Project Owner and
   Product Owner to be the same principal only when the explicit
   personal-project rule is formally adopted and the separate appointment
   cites that rule. The appointee must differ from the independent verifier.
   The verifier cannot adopt the rule or grant appointment authority. Without
   the active rule, deny the appointment. No other self-appointment is
   permitted by this route.
5. **Current status:** evaluate `valid_from`, mandatory `expires_at`,
   suspension, revocation, and supersession using an injected UTC clock in
   tests. Uncertain time, invalid state, missing record, revoked delegation,
   or any mismatch denies.
6. **Derived register equality:** verify each active identity-register
   assignment matches the ledger's active appointments and is not granted by
   a stale flat role list. Fail closed on divergence.
7. **Decision authorization:** `OWNER_DECISION` requires an active,
   in-scope `PRODUCT_OWNER`; it cannot satisfy reviewer gates. A
   `SPECIALIST_DECISION` requires the exact active reviewer role, expected
   evidence and review. Restrict each role's possible decisions and target
   gates in `specialist-roles.json`.
8. **Separation of duties:** enforce distinct immutable GitHub user IDs for
   PO versus Security, Operations, Privacy/Legal, Provider Compatibility,
   Data Model when required, and Release Authority for the same protected
   scope. Preserve the existing distinct-reviewer matching algorithm across
   mandatory roles. `PROJECT_OWNER` and `PRODUCT_OWNER` may share an ID only
   as separately appointed roles.
9. **GitHub binding:** preserve current v1 specialist checks for account
   ID/login, PR repository/base, PR and commit authors, actual review
   state/ID/reviewer, reviewed commit SHA, required authors, and exact file
   digests. For v2 owner decisions, validate a separate authenticated owner
   event bound to the exact decision and artifacts; a PR review cannot be
   self-submitted by its author and cannot substitute for independent merge
   review. Appointment authority comes from the adopted owner rule, not from
   GitHub identity or an external authority assumed by the validator.
10. **Authority root:** the validator can compare event references, policy
    IDs, identity attribution, and review identities, but cannot independently
    establish legal title from a GitHub login. For this personal-project
    route, the root is the declared Project Owner's formally adopted
    governance-rule event, attributed to the owner and independently checked
    for record integrity. The verifier does not supply the authority. If the
    rule event is missing, unadopted, unverifiable, expired, or superseded,
    no Product Owner appointment is active.
11. **No runtime side effect:** governance validator is read-only. It must
    not load provider credentials, change environment variables, enable
    Gemini, call the provider, alter runtime NO-GO, or deploy.

## 7. GitHub Actions workflow specification

Update the existing
[`parmar-specialist-approvals.yml`](../../workflows/parmar-specialist-approvals.yml)
only after governance approval:

- Keep `pull_request` and `push` on `main` triggers and
  `contents: read` / `pull-requests: read` permissions. Add no write,
  administration, environment, secret, or provider permissions.
- Continue passing `github.token` explicitly; fail closed if absent or if the
  API cannot validate the referenced review/user.
- Extend the existing validation invocation to validate both governance
  appointment/decision records and existing specialist records.
- Preserve the current required status-check/job name
  `Validate formal specialist approval records` unless repository rulesets
  are authoritatively updated to require a replacement context. No check may
  become optional as part of this change.
- Ensure workflow concurrency prevents stale simultaneous validation from
  making a previously valid decision appear current; validate the PR's
  exact head commit and current artifact digests.
- Use no `pull_request_target`, privileged self-hosted runner, deployment
  environment, secret, or auto-merge path.
- Add workflow tests for PR, push, missing token, API outage, review mismatch,
  stale head, invalid appointment, and no permission escalation.
- Before relying on the check, an authorized administrator must verify the
  remote workflow, required status context, branch/ruleset protection,
  CODEOWNERS, reviewer permissions, and negative merge/push tests. A local
  workflow or ruleset proposal is not enforcement evidence.

## 8. Security and separation-of-duties matrix

| Principal/role | May decide | Must remain separate from | Cannot authorize |
|---|---|---|---|
| `PROJECT_OWNER` | Project stewardship and appointment delegation only within verified authority | Independent verifier of own appointment | Security/Operations/Privacy/Legal/Provider/Release gates; Gemini runtime override |
| `PRODUCT_OWNER` | Gemini product scope, zero-paid product requirement, Chats/VOKKI and module priorities, UX/data policy | Security, Operations, Privacy/Legal, Provider Compatibility, Data Model if required, Release Authority for same approval scope | Technical enforcement, legal acceptability, billing/quota verification, runtime NO-GO, live egress, paid billing, release |
| `SECURITY_REVIEWER` | Security risk and fence acceptance | PO and implementation authors; distinct IDs from other mandatory roles where required | Product policy or unilateral Operations decision |
| `OPERATIONS_REVIEWER` | Supported topology, operational controls, project tier/billing/quota evidence and runbook | PO and implementation authors; distinct ID from Security in protected stage | Security acceptance, product policy, runtime gate change alone |
| `PRIVACY_LEGAL_REVIEWER` | Scoped privacy/legal disposition | PO decision for same review; implementation authors as policy requires | Technical Security/Operations gate |
| `PROVIDER_COMPATIBILITY_REVIEWER` | Exact API/model/request/error compatibility | PO decision for same review and implementation authors | Proof of actual project billing/quota or security sufficiency |
| `DATA_MODEL_REVIEWER` | Schema/migration integrity when condition applies | PO and implementation authors for the same change | Application/security/operations approval |
| `RELEASE_AUTHORITY` | Exact release/change decision after prerequisites | Product Owner, implementer, and prior reviewer roles per approved policy | Waiving any prerequisite or issuing blanket approval |

Any conflict is disclosed. Unresolved conflict blocks that principal's
decision. A role assignment never implies authority in another role.

## 9. Backward compatibility and migration plan

1. **Baseline:** current identity and approval registers are empty in the
   inspected worktree. Recheck before any implementation; do not assume future
   state remains empty.
2. **Freeze v1:** retain copies/hashes of the current schemas, register,
   records, validator test fixtures, and required status context. Preserve all
   v1 record bytes/history; do not rewrite past approvals.
3. **Dual-reader, single-writer:** validator accepts v1 and v2; new governance
   records use v2 canonical role IDs only. v1 role strings normalize in memory.
4. **Add role policy and schema:** introduce the canonical role catalog,
   versioned identity schema and record discriminators; reject unknown role
   aliases and roles outside the registered scope.
5. **Build migration tooling:** provide dry-run inventory, deterministic
   transformation, before/after counts and ID/digest manifests, rollback
   instructions, and tests for interruption/idempotence. Do not perform
   migration in this design task.
6. **Retain old records:** if legacy records exist at implementation time,
   keep them verifiable under v1 validation; do not silently rewrite role names,
   author identities, review IDs, or artifact digests. Any formal conversion
   must be a separately approved superseding record with original preserved.
7. **Atomic review PR:** update schemas, role definitions, register format,
   validator, tests, workflow, docs, and the same required check context in a
   single reviewed change. Do not partially deploy the new role enum.
8. **Cutover:** accept v2 only after dual-version tests and exact-commit
   governance review pass. Keep v1 read support for the retention period
   chosen by governance; reject v1 writes after the explicit cutover date.
9. **Fail closed:** on migration mismatch, invalid root authority, unavailable
   GitHub review API, expired assignment, or record/register disagreement,
   deny role authorization and preserve runtime NO-GO.

## 10. Test and acceptance criteria

### Schema and migration

- Current v1 records and v1 empty register validate identically before and
  after change; every current record remains byte-for-byte recoverable.
- V2 examples validate; each missing required field, extra property, unknown
  role, wrong role class, invalid date, duplicate ID, invalid digest, and
  malformed reference fails.
- Legacy role aliases normalize only in v1; v2 rejects legacy names.
- Migration dry-run is deterministic, idempotent, interruption-safe, and
  produces matching record counts/digests. No migration starts if source
  state is uncertain.

### Appointment and identity

- A formal Product Owner appointment cannot be created by the owner
  declaration, GitHub owner/CODEOWNERS status, or a PR approval alone; it
  requires the adopted personal-project rule and a separate appointment.
  The user's declared Project Owner status is not reopened for ownership
  proof.
- Missing/unadopted authority rule, mismatched action attribution, expired
  authority, wrong target scope, appointee-as-verifier, same verifier/
  implementation principal, unresolved conflict, or missing acceptance is
  rejected. Test attribution separately from ownership.
- One principal may hold both Project Owner and Product Owner using distinct
  appointment IDs under the adopted rule. The appointee may be the authorized
  issuer only for this explicitly allowed route, but cannot be the verifier;
  that principal cannot approve their own independent review or release.
- Expired, revoked, suspended, superseded, or out-of-scope roles fail
  immediately; replacement preserves history.
- A manually edited identity-register entry not backed by a current
  appointment event fails closed.

### Decision and reviewer separation

- A Product Owner decision is recorded and auditable but never counts for
  Security, Operations, Privacy/Legal, Provider Compatibility, Data Model, or
  Release Authority.
- PO and independent reviewer user IDs differ for the Gemini protected stage;
  Security and Operations remain distinct where required.
- A user with PO only cannot approve provider config, actual billing/quota,
  runtime NO-GO changes, live requests, or release.
- Conflict, rejection, `NEEDS_CHANGES`, supersession, revocation, and expiry
  remain visible and cannot be overwritten into an approved state.

### GitHub workflow and unchanged safety boundary

- Actual PR reviewer identity/state, repository, branch, head commit, commit
  authors, and artifact digests must match; stale review/head or missing
  token/API failure denies.
- Required status check remains required; workflow permissions remain
  read-only; no secrets or provider credentials are available to the job.
- Legacy specialist gate tests still pass, including distinct role assignment.
- Governance tests prove no provider call, environment change, automatic
  billing change, merge/deploy, or modification of
  `require_atomic_authorization_fence()` behavior.
- End-to-end acceptance confirms Gemini remains disabled and authenticated
  chat remains NO-GO until separate technical and governance gates pass.

## 11. Gemini programme compatibility

The role system must be able to record, but cannot implement or enable, these
product decisions:

- The PO may decide Gemini is the sole initial external provider and that
  existing non-Gemini adapter source is preserved while use is blocked.
- The PO may set strict ₹0 / Free Tier Only policy. Operations independently
  verifies actual project tier, billing attachment, quota, IAM restrictions,
  and disable controls; Security separately evaluates enforcement.
- The PO may set shared-engine → PARMAR Chats → VOKKI scope and decide future
  module priorities. No module is reported integrated before its own
  implementation and acceptance.
- The PO may decide product-side data disclosure, user notice/consent, and
  UX, subject to independent Privacy/Legal and Security review.
- No PO, Project Owner, appointment, product decision, or specialist approval
  automatically clears the runtime NO-GO. A separate exact-scope technical
  authorization decision remains mandatory.

## 12. Dependency-ordered implementation plan

1. **Authority source decision:** formally decide whether to adopt the
   project-local rule that grants the declared Project Owner limited
   authority to issue a separate Product Owner appointment to themselves.
   The existing Phase 1J response is draft-only. Do not infer an external
   organization or request repeat ownership proof.
2. **Role-policy approval:** decide canonical role codes, allowed delegation
   paths, separation-of-duties, scope model, conflict handling, appointment
   expiry maximum, revocation authority, retention, and project-owner/product-
   owner co-holding.
3. **Security/governance design review:** independent Security and Operations
   review the bootstrap, appointment, revocation, CI trust model, and
   fail-closed behavior. Privacy/Legal reviews identity-attribution evidence
   storage. Data Model reviews the governance schema changes. Provider
   Compatibility reviews later Gemini API/model integration, not the
   governance appointment mechanism. These decisions are separate.
4. **Schema/validator implementation:** add versioned schemas, canonical role
   metadata, v1/v2 parsing, appointment/decision validation, identity
   projection, and tests; preserve current role-stage requirements and all
   existing checks.
5. **Workflow/branch protection:** keep the existing status context; validate
   the exact PR head with read-only permissions. An authorized administrator
   separately confirms remote required checks/CODEOWNERS/branch protection and
   performs negative enforcement tests.
6. **Appointment:** after the rule and v2 record mechanism are formally
   approved, record the separate Product Owner appointment, acceptance, and
   independent verification. Attribute the owner decision without
   re-adjudicating the user's declared ownership. If one person holds both
   roles, preserve separate scopes, event IDs, and lifecycle.
7. **Independent specialist nominations:** nominate and verify Security,
   Operations, Privacy/Legal, Provider Compatibility, and conditional Data
   Model reviewers. Keep Release Authority separate. Do not fabricate or
   auto-populate identities.
8. **Product decisions:** record the bounded Gemini-only, adapter-preservation,
   ₹0, Chats/VOKKI, future-module, privacy expectation, and UX decisions under
   the active PO appointment.
9. **Technical programme gates:** implement the atomic authorization fence
   and Gemini-only/zero-paid controls only after approval; execute all
   required F-01–F-23 and module-specific tests; obtain independent Security
   re-review and Operations readiness. Runtime remains NO-GO until a separate
   authorized change passes.
10. **Release:** a distinct Release Authority makes an exact-scope decision
    only after all prior evidence and gates are current. No release, live API
    call, paid billing, or deployment is authorized by this design.

## 13. Decisions still requiring authorized human approval

1. **Formal adoption of the personal-project rule:** decide whether to adopt
   `PARMAR_PERSONAL_PROJECT_GOVERNANCE_V1`, which would grant the declared
   Project Owner authority to issue a separate Product Owner appointment to
   themselves. GOV-02 is still a draft response; no appointment authority is
   active.
2. **Owner-decision attribution:** preserve the user's Project Owner
   declaration without requesting repeat ownership proof. Define how a future
   formal owner decision is bound to the authenticated user/account and exact
   artifacts; this is identity attribution, not legal-title verification.
3. **Independent verifier procedure:** approve eligibility, selection,
   evidence limits, and fail-closed handling if no verifier is available. No
   verifier is identified or appointed.
4. **Term and lifecycle:** formally decide whether to adopt the proposed
   12-month term, renewal, expiry, suspension, revocation authority, and
   conflict-disposition rules. GOV-04 remains a draft response.
5. **Evidence retention and access:** decide a schedule and access model after
   independent Privacy/Legal and Security review. GOV-08 and the accepted-
   in-conversation Section D preference do not establish that schedule.
6. **Versioned record design:** approve exact record types, schema versions,
   canonical role catalog, identity projection, audit and migration approach.
   The design specifies a proposed direction, not an authorized change.
7. **Independent review and implementation authority:** Security, Operations,
   Privacy/Legal, and Data Model review are required as applicable; no
   specialist is appointed and no implementation authorization is recorded.
   Provider Compatibility and Release Authority remain separate for later
   Gemini/provider and release decisions.

The Phase 1J capture marks GOV/GEM/D9 responses as **DRAFT PROPOSED — NOT APPROVED**.
Section D alone is **ACCEPTED IN CONVERSATION — FORMAL RECORDING PENDING** and
is not Privacy/Legal or Security approval. Until the required rule and record
mechanism are formally adopted, no Product Owner appointment or authority is
active. Preserve the existing Gemini runtime **NO-GO**.

## 14. Phase 1K — Governance formalization design update

This section is the latest design recommendation for the personal-project
appointment route. Where it differs from an earlier proposal in this
document, it supersedes only that proposed design—not any adopted policy.
It remains a recommendation, not an adopted governance rule.

### 14.1 Evidence and document crosswalk

- The exact Phase 1B filename stated in the task was not found. This existing
  mechanism-design artifact is therefore maintained as the single primary
  design rather than creating a duplicate Phase 1K document.
- [Phase 1C](./PHASE-1C-GOVERNANCE-DECISION-PACKET.md) proposed a
  personal-project alternative to the earlier no-self-appointment position;
  that alternative was not adopted by the packet itself.
- [Phase 1I](./PHASE-1I-CONSOLIDATED-OWNER-DECISIONS.md) and the
  [Phase 1J response capture](./PHASE-1J-OWNER-RESPONSE-CAPTURE.md) preserve
  GOV/GEM/D9 responses as draft proposals, not formal approvals. The user has
  declared Project Owner status and personal-project context; do not ask for
  repeated proof. Section D is accepted in conversation with formal recording
  pending.
- `records.json` has no records and `reviewer-identity-register.json` has no
  reviewers. Their current v1 schemas are closed and do not support owner
  appointments. `specialist-roles.json` and the validator recognize only the
  six specialist/release roles.
- The local specialist approval workflow is read-only and validates the
  existing specialist register. Its presence does not establish remote branch
  protection or formal owner-decision support.
- [ACTION-REGISTER.md](../ACTION-REGISTER.md) still marks ACT-14 and ACT-15
  blocked. [SPECIALIST-ONBOARDING.md](../SPECIALIST-ONBOARDING.md) describes
  an organization-based nomination route. Neither document establishes an
  organization for this personal project or adopts the rule proposed here.
- No governance schema, validator, workflow, register, application code, or
  runtime behavior is changed by Phase 1K.

### 14.2 Recommended authority rule and personal-project route

Proposed rule text:

> **PARMAR personal-project appointment rule:** Once formally adopted by the
> user through an authenticated owner-decision record, based on their
> existing Project Owner declaration, the Project Owner may issue a separate
> appointment naming themselves as Product Owner for the explicitly listed
> PARMAR product-policy scope. The appointment must be accepted by the
> appointee, independently verified for
> the required record facts, time-limited, conflict-disclosed, and
> revocable. It grants no specialist-review, implementation-gate, runtime,
> billing, or release authority.

The rule's formal owner adoption—not repository control, an external
organization, or the verifier—grants the limited appointment authority. The
one-time bootstrap adoption is attributable to the user's existing Project
Owner declaration and does not require renewed ownership proof. The verifier
checks account/event attribution and record facts, not ownership or legal
title. Adoption of the rule and issuance of a Product Owner appointment are
separate events. The Phase 1J
GOV-02 response is only **DRAFT PROPOSED — NOT APPROVED**, so this authority
does not exist yet. If the owner does not formally adopt this rule, leave the
Product Owner role vacant unless another explicitly authorized route is
established. Do not infer an external organization, legal entity, or
organizational appointment power.

Represent Project Owner and Product Owner as separate scoped roles even when
one person holds both:

| Role | Decision scope | Explicit exclusions |
|---|---|---|
| `PROJECT_OWNER` | Project-local governance and, only after adopting the proposed rule, issuing or revoking a separate Product Owner appointment. | Cannot satisfy independent specialist review, technical evidence acceptance, or Release Authority; cannot override a NO-GO. |
| `PRODUCT_OWNER` | Product purpose, priorities, module scope, UX, user-facing product policy, and provider-policy proposals within the active appointment. | Cannot approve Security, Operations, Privacy/Legal, Data Model, Provider Compatibility, implementation authorization, billing, runtime activation, or release. |
| `GOVERNANCE_VERIFIER` | Verify attribution, cited authority-rule event, scope, dates, disclosed conflicts, acceptance, and record integrity for the appointment. | Cannot adopt the rule, appoint, approve product choices, waive a failed check, or act as an independent specialist by virtue of verification. |
| Independent reviewers | Make their own scoped Security, Operations, Privacy/Legal, Data Model (when applicable), Provider Compatibility, and Release Authority decisions. | Cannot substitute one review for another or infer owner authority. |

### 14.3 Appointment lifecycle and audit requirements

1. **Owner baseline:** retain the user's Project Owner declaration without
   requesting repeat ownership evidence. For a future machine-readable
   decision, attribute the event to the authenticated account/session; this
   is record attribution, not legal-title verification.
2. **Rule adoption:** record the exact policy ID/version, owner decision,
   scope, effective time, artifact commit/digests, and immutable event ID.
   The rule is inactive until its formal adoption event is valid and an
   independent verifier has attested owner-event attribution and record
   integrity. That attestation does not grant authority.
3. **Appointment issue:** create a distinct `ROLE_APPOINTMENT` event citing
   the active policy adoption event. Include appointee principal, role,
   bounded scope and exclusions, issuer, effective time, mandatory expiry,
   conflict disclosure/disposition, appointee acceptance, evidence
   references, exact artifact binding, and supersession link if renewing.
4. **Independent verification:** a different principal records a bounded
   `VERIFIED` or `NOT_VERIFIED` attestation. The verifier checks only the
   criteria in the rule; the Project Owner's rule is the authority. Missing
   evidence, unavailable verifier, mismatch, or conflict with the rule leaves
   the appointment inactive.
5. **Term and renewal:** the proposed term is 12 months with renewal, as in
   draft GOV-04; it is not formally adopted. If approved, set a mandatory
   expiry and no auto-renewal. Renewal is a new appointment with fresh
   acceptance and verification; the prior record remains immutable.
6. **Revocation and expiry:** the Project Owner may revoke their Product
   Owner appointment under the adopted rule using an append-only event with
   appointment ID, reason, actor, timestamp, and artifact binding. Revocation
   takes effect immediately in the authorization projection; verification
   records integrity but cannot delay or veto revocation. Expiry is automatic.
   Replacement requires a new appointment; do not overwrite or delete history.
7. **Conflict handling:** disclose conflicts at appointment and for each
   material decision. The intended dual role is allowed only by the adopted
   personal-project rule and is not an exception to independent review.
   Unresolved material conflicts block the affected decision. A Product
   Owner who authored implementation cannot approve the independent review
   or release of that implementation.
8. **Audit integrity:** store append-only events with stable IDs, UTC
   timestamps, exact commit and file digests, prior-event digest, and explicit
   `supersedes`/`revokes` links. Build active-role state as a deterministic
   projection; never hand-edit an active grant. Keep sensitive identity
   documents outside the public repository and retain only minimum necessary
   evidence references. A broken chain, duplicate ID, fork, stale snapshot,
   or projection mismatch fails closed.

### 14.4 Decision and authorization states

These are distinct record types and gates. There is no automatic transition
from one state to the next:

| State | Meaning | Required authority/evidence | Does not imply |
|---|---|---|---|
| 1. Owner preference | An expressed proposal, including the Phase 1J draft. | Attributable source; clearly marked proposed or accepted-in-conversation. | Formal owner approval, appointment, review, or implementation. |
| 2. Formal owner approval | A formal, exact-scope owner decision. | Active owner authority, explicit outcome, decision ID, rationale, timestamp, exact artifact binding. | Product Owner appointment or specialist approval. |
| 3. Appointment authorization | A role is active for its scope and term. | Adopted authority rule, separate appointment event, appointee acceptance, required independent verification, valid term, no revocation. | Authority in any other role. |
| 4. Independent specialist approval | A specialist accepts/rejects/requests changes within their remit. | Separately authorized reviewer, conflict check, evidence and exact review binding. | Another specialist's approval or technical evidence acceptance. |
| 5. Technical evidence acceptance | Required implementation evidence is accepted for a bounded scope. | Relevant independent reviewers' evidence and test results tied to exact artifacts. | Permission to implement or release. |
| 6. Implementation authorization | A separate decision permits only the specified implementation scope. | Explicit authorized decision after required owner decisions, specialist gates, and evidence acceptance. | Release authorization or runtime activation outside that scope. |
| 7. Release authorization | A separate decision permits the exact reviewed release. | Independent Release Authority and all current prerequisites for exact artifacts and target. | Blanket future releases, paid use, or a waiver of missing gates. |

Owner preferences, formal owner approvals, appointments, specialist approvals,
technical evidence, implementation authorization, and release authorization
must use distinct status fields/events. The validator must not infer one from
another, from a PR merge, CODEOWNERS match, repository permission, or a
successful workflow.

### 14.5 Versioned schema and validator evolution

Preserve the current v1 representation; do not widen its closed role enum or
reinterpret old records in place. Proposed future additions, subject to
separate authorization:

| Current artifact | Proposed evolution |
|---|---|
| `approval-record.schema.json` and `records.json` | Keep as the immutable/read-only v1 specialist-record path. Add `governance-record-v2.schema.json` and `governance-records-v2.json` for a closed, versioned union of owner declarations/decisions, rule adoption, role appointment/revocation, specialist decision, technical-evidence acceptance, implementation authorization, and release authorization. |
| `reviewer-identity-register.schema.json` and `reviewer-identity-register.json` | Keep as the v1 specialist identity path. Add a v2 principal/role projection schema and register containing stable `principal_id`, immutable account attribution, scoped `role_assignments`, `appointment_id`, authority-rule reference, start/expiry, and derived state. The projection is checked against the append-only v2 events and cannot grant authority by itself. For the owner, record only account/event attribution; reviewer affiliation requirements do not imply identity-document collection. |
| `specialist-roles.json` | Version the role catalog and use canonical IDs: `PROJECT_OWNER`, `PRODUCT_OWNER`, `GOVERNANCE_VERIFIER`, `SECURITY_REVIEWER`, `OPERATIONS_REVIEWER`, `PRIVACY_LEGAL_REVIEWER`, `DATA_MODEL_REVIEWER`, `PROVIDER_COMPATIBILITY_REVIEWER`, `RELEASE_AUTHORITY`. Keep the six current display strings as read-only v1 aliases only. Each v2 role defines class, scope, permitted/prohibited decisions, appointment source, and separation rules. |
| `validate-specialist-approvals.py` | Evolve to a dual-reader/single-writer validator: preserve exact v1 behavior; strictly validate v2 types and authority chains; derive role state from events; reject unknown versions, extra fields, invalid transitions, duplicate IDs, stale or forked event chains, scope mismatch, expired/revoked appointments, missing verifier, and identity/digest mismatch. Keep owner decisions out of specialist `STAGE_REQUIREMENTS`. |
| `parmar-specialist-approvals.yml` | Keep its read-only permissions and existing required check name. Validate both versions against the exact PR head; no secrets, writes, provider credentials, or runtime side effects. Remote enforcement must be separately evidenced. |

Every v2 record has an explicit `schema_version`, `event_id`, `event_type`,
principal/actor identities, scope, outcome, UTC event time, evidence
references, exact commit and SHA-256 file bindings, conflict/condition/
limitation fields, and immutable event linkage. An owner event must carry an
authenticated-channel event ID, immutable actor attribution, a unique
anti-replay nonce, and the exact decision/artifact digest. The channel must
support owner authentication without treating the PR author as their own
GitHub reviewer; Security and Operations must review the selected channel
before implementation. Appointment events additionally carry the
authority-rule adoption ID, issuer authority, appointee acceptance, mandatory
`valid_from`/`expires_at`, verifier result, and `supersedes` or `revokes`
linkage. `GOVERNANCE_VERIFIER` is a constrained verification function, not an
appointment authority or substitute specialist role.

### 14.6 Backward compatibility and fail-closed behavior

- Read existing v1 records unchanged; write new records only in the approved
  v2 format after cutover. Map v1 display labels to canonical IDs in memory
  only. Never rewrite historical decisions, reviewers, GitHub review IDs,
  commit SHAs, or digests.
- Reinspect the v1 registers immediately before implementation. They are
  empty now, but future records must not be assumed absent.
- Validate the event ledger and derived role projection from one consistent
  commit snapshot. Reject a stale head, missing parent event, duplicate or
  reordered event, unresolved fork, digest mismatch, or unavailable required
  identity/review API.
- Revocation and expiry remove role authority before evaluating an action.
  Any unresolved status, failed verification, missing gate, or stale
  projection denies authorization and preserves runtime NO-GO.
- The validator remains read-only. It must not import provider credentials,
  send a provider request, change billing/configuration, modify
  [`runtime_no_go.py`](../../../PARMAR/safety/runtime_no_go.py), or authorize
  deployment.

### 14.7 Threat cases and required tests

| Threat/failure | Required test and expected result |
|---|---|
| Draft GOV-02, D9, or Section D is mistaken for formal approval | Draft capture and accepted-in-conversation preference never create a formal owner approval, appointment, or transmission authorization. |
| Self-appointment attempted before rule adoption, or with a different rule/scope | Reject and keep Product Owner inactive. |
| Verifier signature is treated as granting appointment authority | Reject: verifier can attest only listed facts; only the separately adopted rule grants the limited authority. |
| User's declared Project Owner status is reopened as a demand for ownership proof | No proof request is generated. Formal event attribution is tested separately and does not decide legal title. |
| Appointee verifies their own appointment, duplicate account, or verifier is the implementation author | Reject due to principal/immutable-ID separation. |
| Appointment expires, is revoked, or its authority rule is superseded | Immediately derive inactive state; stale or concurrent snapshots cannot authorize. |
| Out-of-order/replayed/forked events or hand-edited role projection | Reject the event chain/projection; no active role is inferred. |
| Scope escalation from Product Owner to Security, Operations, privacy, billing, runtime, or release | Reject; product decisions never satisfy those role gates. |
| Conflict is omitted or unresolved | Reject/hold the affected owner decision; do not silently waive the conflict. |
| GitHub API, artifact digest, clock, schema, or migration evidence is unavailable | Fail closed; preserve v1 and NO-GO. |
| V1 role alias appears in a v2 record or v2 role appears in a v1 record | Reject; aliases are accepted only by the read-only v1 adapter. |
| Governance check has write permissions or a runtime side effect | Workflow/security test fails; keep read-only token and assert no provider/config/runtime calls. |

Additionally test the existing v1 empty registers and representative historical
fixtures, duplicate/superseding/revocation links, exact PR/review/commit
binding, author/reviewer separation, expiry boundaries with an injected UTC
clock, interrupted migration dry-runs, deterministic projection rebuild,
concurrent/stale-head validation, and unchanged required check context.
Testing must prove that no owner or verifier record clears
`require_atomic_authorization_fence()` or calls the Gemini provider.

### 14.8 Independent review and implementation prerequisites

Before any later schema/validator implementation:

1. The owner must formally decide whether to adopt the proposed personal
   project rule and the separate appointment mechanism. The Phase 1J draft is
   not that decision.
2. Obtain independent **Security** review of authority-chain trust,
   tamper/replay resistance, fail-closed validation, role separation, and
   runtime boundary; and independent **Operations** review of record storage,
   recovery, expiry/revocation handling, and CI enforcement.
3. Obtain **Data Model** review because the proposed work changes governance
   schemas and role/identity projections. Obtain **Privacy/Legal** review of
   identity attribution, evidence minimization, access, and retention.
   **Provider Compatibility** review is additionally required for later
   Gemini API/model integration, not as a substitute for governance reviews.
4. Keep Release Authority separate; it is required only for a separately
   authorized release after the relevant gates. No person is appointed here.
5. Only after explicit authorization, implement versioned artifacts, validator
   support, tests, and CI together in one reviewable change. Reinspect v1
   state first, preserve history, and verify remote protections.
6. Separately record owner preferences as formal decisions, the appointment,
   independent specialist decisions, technical evidence acceptance, exact
   implementation authorization, and—if ever applicable—release authorization.
   None follows automatically from this design.

**Phase 1K outcome: DESIGN ONLY.** The personal-project self-appointment route
is recommended but not adopted; owner responses remain at their captured
statuses; no appointment, formal approval, implementation authorization,
Gemini activation, or release is created. Protected runtime remains
**NO-GO**.
