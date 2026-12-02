# PARMAR Phase 1C — Governance Decision Packet

**Status: FOR USER REVIEW — DECISIONS NOT YET ADOPTED**

This packet proposes a project-level governance model for a personally owned
PARMAR project. The user has explicitly stated that they are PARMAR's Project
Owner. This is recorded as a user declaration, not independently verified
identity or legal/organizational evidence. This packet does not appoint anyone,
record approvals, change governance schemas, or authorize implementation.
Gemini runtime and authenticated protected chat remain **NO-GO**.

## 1. Governing assumptions and recommendation

Do not presume PARMAR belongs to an external organization or that an external
organization must appoint its Product Owner. The public GitHub repository
being under a user namespace is consistent with—but does not prove—a
personally owned project. A GitHub owner/CODEOWNER entry proves neither the
current user's identity nor ownership in every relevant sense.

### Recommended simplest defensible route

1. Treat the user's statement as a **declared Project Owner claim** for
   project-level governance, with no external legal entity or organizational
   authority inferred.
2. Verify that the declaration is attributable to the intended human by
   independently checking the user's verified GitHub identity (immutable user
   ID plus a separately confirmed identity-to-session/account link). State
   clearly that this verifies identity attribution only, not company
   ownership or legal title.
3. If the user confirms the governance model, allow the declared Project
   Owner to issue a **separate, narrowly scoped Product Owner appointment to
   themselves** for PARMAR product policy. This is an explicit self-
   appointment under the personally owned project model—not an inference from
   repository control. It becomes effective only when its record is reviewed
   and identity-attributed through the approved governance mechanism.
4. Require the appointment record to be verified by a different authorized
   person for identity, attribution, scope, dates, conflict declaration, and
   record integrity. The verifier attests those facts; they do not appoint the
   PO, endorse product policy, or approve technical gates.
5. Keep Security, Operations, Privacy/Legal, Provider Compatibility, any
   conditional Data Model review, and Release Authority as separate decisions
   by authorized independent reviewers. Product Owner approval cannot satisfy
   or waive them.
6. If no suitable independent verifier is available, retain the claim and
   appointment as **declared/pending**, not active; keep protected operations
   and Gemini disabled.

This avoids inventing an organization while retaining independent identity
and record verification. It does not claim that self-appointment is already
permitted under an adopted PARMAR governance policy; adopting this proposal
requires the explicit user decisions in §3 and later formal workflow support.

**Relationship to Phase 1B:** the earlier mechanism design says a candidate
cannot appoint themselves to Product Owner and requires an external/root
appointing authority. This Phase 1C packet proposes a narrower personal-project
alternative: a declared Project Owner may create a separate PO appointment
for themselves, subject to independent identity/record verification and all
specialist gates. This is a proposed policy change, not an implicit override.
It supersedes that earlier design constraint only if the user explicitly
approves D2 and the formal governance mechanism is later updated and reviewed.

## 2. Proposed governance records

### 2.1 Project Owner declaration

**Draft statement:** “I declare that I am the Project Owner of PARMAR for
project-level governance purposes.”

| Field | Proposed value / status |
|---|---|
| Declarant | User; legal/display identity not provided in this packet |
| Role claimed | `PROJECT_OWNER` |
| Scope | PARMAR project stewardship and the project-level authority expressly described in this packet |
| Source | User's explicit statement in the Phase 1C request |
| Identity verification | Pending independent attribution; declaration itself is not proof |
| Legal entity or company | None asserted or inferred |
| Status | `DECLARED_UNVERIFIED` until the user confirms the scope and an independent identity verifier attests attribution |

### 2.2 Separate Product Owner appointment

**Draft decision:** The declared Project Owner appoints the same person to
`PRODUCT_OWNER` for the scoped PARMAR product decisions in §4.

| Field | Proposed value / status |
|---|---|
| Appointee | Same user as declarant; verified principal ID pending |
| Appointing authority | User acting under the personally owned project-level governance model, only if the user explicitly adopts this model |
| Role | `PRODUCT_OWNER`, separate appointment record from `PROJECT_OWNER` |
| Scope | Gemini-first product policy and PARMAR AI module product scope described in §4 |
| Independent verifier | Unassigned; must be a different person and may verify attribution/process only |
| Effective date | On approved record completion; not retroactive |
| Expiry | Recommended 12 months after effective date; requires user approval |
| Status | `PROPOSED / NOT EFFECTIVE` |

No Project Owner or Product Owner role is presently added to the formal
registers or accepted by the current schemas/validator. Do not copy this draft
as an approval record or manually activate the roles.

## 3. Decision register — choices for the user

Each recommended option is a proposal. A row is not adopted until the user
explicitly accepts or changes it and the resulting decision is recorded
through the later approved mechanism.

| ID | Decision and recommended option | Alternatives | Security/governance implications | Explicit user decision required |
|---|---|---|---|---|
| D1 | **Owner/PO co-holding:** allow the user to hold `PROJECT_OWNER` and `PRODUCT_OWNER` as separate appointments in a personally owned project. | Keep one role only; appoint another PO. | Co-holding reduces friction but concentrates product authority. Must not confer specialist or release authority. | Accept or reject co-holding and the separate-record requirement. |
| D2 | **Appointment authority and independent verification:** user declaration is the Project Owner claim; user may appoint self as PO only after expressly adopting the personal-project model. A different authorized verifier independently confirms identity attribution, source, scope, and record integrity—not substantive policy. If approved, this explicitly supersedes Phase 1B's proposed no-self-appointment rule for this personal-project scope only. | Require two-person approval of the appointment; leave PO vacant until a separate authority is identified. | GitHub identity is not proof of legal identity/title. The verifier must not become an invented appointing authority or substitute for reviewer approval. | Choose self-appointment with independent verification, two-person appointment approval, or no active appointment pending another route. Explicitly accept/reject the Phase 1B design change. |
| D3 | **Duration:** 12-month appointment term with reminder and renewal review; no automatic renewal. | Shorter term; fixed project phase; no expiry (not recommended). | Expiry bounds stale authority; renewal requires rechecking identity, scope, conflicts, and appointment status. | Approve the term or specify a different maximum duration. |
| D4 | **Revocation/replacement:** Project Owner may revoke their own PO delegation by append-only revocation record; an authorized independent verifier records/validates it. Replacement is a new appointment, never overwrite. | Require a second governance witness for revocation; specify another authorized revoker. | Immediate fail-closed effect; retain reason and timestamps. Do not allow revocation to delete prior decisions or approval evidence. | Approve who may revoke, effective timing, and replacement authority. |
| D5 | **Conflicts:** require disclosure at appointment and per decision; record “none declared” explicitly when applicable; unresolved material conflict blocks that decision. | Narrower conflict rules; independent conflict adjudicator for all cases. | Product Owner may be an implementer, but cannot approve own technical work or independent gate. A conflict cannot be silently waived by the person affected. | Approve disclosure scope and who resolves conflicts. |
| D6 | **Evidence access/retention:** store only identity IDs, evidence references/digests, verification outcome, and non-sensitive rationale in public records. Keep sensitive identity documents outside the repo in an access-controlled store. Retain decision/audit history append-only for the project's approved retention period. | Store no identity records in Git; use a restricted external register; specify a shorter/longer retention policy. | Public repository history is durable and broadly visible. Never publish government IDs, addresses, signatures, or private appointment documents. Legal retention and deletion need review. | Choose storage location, authorized access, retention duration, and deletion/backup rules. |
| D7 | **Legacy migration:** read existing v1 specialist records unchanged; normalize legacy labels in memory only; new records use canonical v2 role codes. Keep dual-read compatibility until an explicit cutover. | Freeze v1 and store PO events in a separate ledger; migrate records only through approved superseding events. | No rewriting history, digests, GitHub review IDs, or authors. Current registers are empty in inspected worktree, but recheck before implementation. | Approve versioned dual-read/single-write approach and cutover/retention policy. |
| D8 | **Independent reviewers:** Security, Operations, Privacy/Legal, Provider Compatibility, conditional Data Model, and Release Authority must be separately authorized; PO is never counted for these gates. Security and Operations remain distinct. | Require two reviewers in additional roles or keep all gates NO-GO until appointments exist. | Reviewer independence is risk-specific; exact role authority and conflicts must be verified. No names or approvals are supplied here. | Approve minimum separation and whether one reviewer may hold multiple non-conflicting specialist roles; do not combine PO with a gate reviewer for the same scope. |
| D9 | **Product Owner boundaries:** PO may decide product purpose, sole-provider policy, adapters preserved-but-blocked, zero-paid intent, Chats/VOKKI scope, module priorities, UX, and expected disclosure/consent. | Narrower decisions; refer specific product decisions to Project Owner. | Policy decision does not prove technical enforcement, billing status, legal compliance, safety, or live readiness. | Approve exact delegated decision list and escalation limits. |
| D10 | **Release Authority:** separate authorized person makes exact-scope release decision; neither Project Owner nor Product Owner may self-approve release. | Require separate release board/maintainer decision. | Prevents product/implementation authority from overriding outstanding gates. No deployment is authorized by this packet. | Approve distinct Release Authority and required prerequisites. |

### Concise unresolved-decision register

| Decision IDs | Status | Blocker |
|---|---|---|
| D1–D10 | **Pending user decision** | This packet offers recommendations but does not record acceptance. |
| Identity attribution | **Missing evidence** | No verified human identity-to-GitHub/session linkage is included. |
| Independent verifier | **Unassigned** | No identity or authority is known; do not fabricate one. |
| Formal record mechanism | **Incompatible today** | Existing schemas and validator do not support owner/appointment records or requested role codes. |
| Specialist approvals | **Missing** | No reviewers are appointed and no decisions are recorded. |
| Gemini/atomic fence | **NO-GO** | Runtime authorization fence remains unconditional NO-GO; no policy decision can waive it. |

## 4. Product Owner decision boundaries

If appointed, the Product Owner may decide product policy only within the
approved scope:

- Gemini is the only external provider in the initial programme.
- Preserve existing non-Gemini adapter source while blocking its selection,
  authorization, routing, execution, and fallback in the Gemini programme.
- Strict ₹0 / Free Tier Only as product policy: no paid model/tier, billing
  activation, credit/top-up, paid fallback, or automatic upgrade.
- Shared PARMAR engine, then PARMAR Chats and VOKKI integration priorities.
- Future module priority and product scope, with each module separately
  authorized, implemented, and verified.
- Product behavior, user-facing disclosure/consent expectations, Local Demo
  distinction, failure handling, and UX.

The PO does not decide whether controls are technically sufficient. Operations
must separately verify Google project tier, billing attachment, quota, IAM,
monitoring, and operational readiness. Security independently reviews the
authorization fence and no-egress-after-revocation properties. Privacy/Legal
reviews applicable data handling and terms. Provider Compatibility reviews
the exact Gemini API/model contract. Release Authority separately approves
any release. No role may silently switch provider or model, create paid usage,
or bypass the current NO-GO.

## 5. Security and separation matrix

| Role | Permitted decision | Must not substitute for |
|---|---|---|
| `PROJECT_OWNER` | Project governance within declared and verified project scope; PO delegation only if expressly approved | Independent identity verifier, Security/Operations gate, legal authority, or Release Authority |
| `PRODUCT_OWNER` | Product scope, priorities, user experience, data-transfer policy, and product acceptance criteria | Security, Operations/billing, Privacy/Legal, Provider Compatibility, Data Model (if required), or Release decisions |
| `SECURITY_REVIEWER` | Security and atomic-fence assessment | Product policy or Operations readiness |
| `OPERATIONS_REVIEWER` | Topology, billing/quota evidence, disable/recovery readiness | Security acceptance or product scope |
| `PRIVACY_LEGAL_REVIEWER` | Scoped privacy/legal disposition | Product preference or technical security testing |
| `PROVIDER_COMPATIBILITY_REVIEWER` | API/model/request/error compatibility | Billing/quota proof or Security acceptance |
| `DATA_MODEL_REVIEWER` | Schema/migration assessment when required | Product policy, Security, or Operations |
| `RELEASE_AUTHORITY` | Exact release decision after all required gates pass | Waiver of missing gates or blanket authorization |

## 6. Gemini programme guardrails

This decision packet preserves the following as mandatory programme
constraints, not matters a PO can waive:

1. Gemini-only external-provider scope for the initial programme; preserve
   other adapter code but block its authorization/execution/fallback.
2. Strict ₹0 / Free Tier Only; if actual project/billing state is uncertain,
   keep external use disabled. No paid fallback, upgrade, top-up, or hidden
   requests.
3. PARMAR remains the governance layer. Chats and VOKKI consume one shared
   governed engine; VOKKI releases only responses that pass PARMAR's safety
   and release contract. Local Demo stays explicitly distinct.
4. Independent Security and Operations reviews are mandatory. Privacy/Legal
   and Provider Compatibility reviews remain independent. Data Model review
   is conditional on confirmed schema/migration changes.
5. The atomic authorization fence and runtime NO-GO remain in force until
   separately approved technical implementation, tests, independent review,
   and exact-scope authorization pass.
6. No live Gemini request or release is authorized by this packet.

## 7. Dependency-ordered implementation authorization checklist

This is a future checklist, not execution authorization.

1. **User decision:** explicitly accept/reject D1–D10; revise any recommended
   option as desired. Keep all unaccepted rows pending.
2. **Identity attribution:** verify the user's identity link independently;
   record that this is not legal-ownership verification. Do not require an
   external organization where none exists.
3. **Formal governance design approval:** authorize the role codes, appointment
   model, verifier function, term, revocation, conflict, retention, and
   migration policy. Resolve whether the Project Owner may make the scoped
   self-appointment.
4. **Governance schema/validator/workflow implementation:** only after
   approval, update versioned schemas, role metadata, appointment ledger,
   identity projection, validator, tests, and CI workflow together. Preserve
   legacy specialist records and current check names/permissions.
5. **Bootstrap records:** after formal support exists, record the
   Project Owner declaration/identity verification, then a separate Product
   Owner appointment; independently verify attribution, scope, term, and
   conflicts. If verifier is unavailable, do not activate.
6. **Independent specialist nominations:** nominate and verify Security,
   Operations, Privacy/Legal, Provider Compatibility, conditional Data Model,
   and separate Release Authority. Preserve role separation.
7. **Product decisions:** record the PO's Gemini-only, adapter-preservation,
   ₹0, Chats/VOKKI, future-module, privacy expectation, and UX decisions.
8. **Technical authorization gates:** implement and test the atomic fence and
   Gemini-only/zero-paid controls; complete F-01–F-23 and required regression
   evidence; obtain independent Security re-review and Operations readiness.
9. **Live request consideration:** only after all governance, security,
   privacy, provider, operations, and runtime authorization gates are GO,
   obtain separate user authorization for a minimal live request. No
   automatic fallback or retry on ambiguous delivery.
10. **Release:** a distinct Release Authority approves only the exact reviewed
    change after all prerequisites pass. Deployment remains separately
    authorized.

### Current authorization status

**NO-GO.** No decisions in this packet have been approved, no appointment is
effective, no reviewer is assigned, no schema/validator/workflow change is
authorized, and no live Gemini request, paid use, runtime change, or release
is permitted. Existing workspace changes remain untouched.
