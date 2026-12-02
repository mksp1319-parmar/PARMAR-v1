# PARMAR Phase 1E — Final Governance Decision Register

**Status: FOR USER REVIEW — NO DECISION ADOPTED; NO IMPLEMENTATION AUTHORIZED**

This register reconciles the [Phase 1C decision packet](./PHASE-1C-GOVERNANCE-DECISION-PACKET.md),
the [Phase 1D recommendations](./PHASE-1D-RECOMMENDED-DECISIONS.md), the
[governance mechanism design](./PROJECT-OWNER-PRODUCT-OWNER-GOVERNANCE-MECHANISM-DESIGN.md),
and the [owner/appointment draft](./OWNER-AUTHORITY-AND-PRODUCT-OWNER-APPOINTMENT-DRAFT.md).
All recommendations remain assistant proposals. The user has declared
ownership of PARMAR, but this declaration has not been independently
verified and does not by itself establish an active role or appoint anyone.
Gemini runtime and authenticated protected chat remain **NO-GO**.

## 1. Reconciliation findings

1. **Consistent:** Phase 1C and 1D both recommend personal-project governance,
   separate Project Owner and Product Owner records if co-held, independent
   identity attribution, separate specialist/release gates, non-destructive
   preservation of legacy records, and continued runtime NO-GO.
2. **Proposed supersession, not adopted:** Phase 1B's mechanism design says
   the nominee cannot appoint themselves and a Project Owner needs an explicit
   delegated appointment power. Phase 1C proposes a personal-project
   exception; Phase 1D recommends it in GOV-02. Neither document makes that
   change effective. It requires explicit user approval and a formally
   approved governance mechanism.
3. **Co-signature does not establish authority:** Phase 1D requires a
   different authorized verifier to co-sign procedural validity. This
   addresses attribution/process separation only. It does **not** establish
   that the user has authority to appoint themselves, convert a declaration
   into an appointment, or substitute for an authorized appointing decision.
   The governing rule, verifier's authority, and the legal effect of the
   co-signature remain unresolved.
4. **No factual approval implied:** the user's ownership statement is
   evidence that the user made a declaration, not independent evidence of
   identity or legal/project authority. It is not approval of the remaining
   recommendations.
5. **Gemini boundaries are proposals:** Phase 1C guardrails and Phase 1D
   GEM-01–GEM-06 consistently describe a Gemini-only, preserve-but-block,
   zero-paid programme with Chats/VOKKI and independent gates. They remain
   unadopted policy and do not prove technical enforcement, free-tier
   eligibility, or readiness.

## 2. Governance and authority decisions

For every row below: **Recommendation:** assistant recommendation only.
**Approval status:** pending user decision; not formally adopted.
**Implementation:** not authorized.

### 1. GOV-01 / D1 — Project Owner declaration and scope

- **Proposed wording:** “Record the user's statement as a declared Project
  Owner claim for PARMAR project-level governance only; infer no legal
  identity, legal ownership, company, or external organizational authority.
  Independently verify identity attribution before granting a formal role.”
- **Recommendation:** accept this limited, project-local framing.
- **Alternatives:** do not record a Project Owner claim; define a different
  project scope or governing authority.
- **Security/governance implications:** account or repository control is not
  independent identity or legal-authority evidence; the claim grants no
  permissions by itself.
- **Evidence required:** the user's attributable declaration; independently
  verified identity-to-account/session linkage; any evidence required by the
  ultimately approved project-level authority model.
- **Implementation depends on it:** yes, before formal role records or
  role-based permission changes.

### 2. GOV-02 / D1–D2 — Product Owner co-holding and appointment authority

- **Proposed wording:** “Permit the same person to hold Project Owner and
  Product Owner as separate scoped roles only if the user explicitly adopts
  the personal-project appointment route, the route is formally implemented,
  and an authorized person distinct from the appointee independently
  co-signs procedural validity. The appointee may not approve or activate
  their own appointment.”
- **Recommendation:** do not activate an appointment under the current
  evidence. First decide whether this route is permissible and define its
  source of authority. Separate role records and all independent gates remain
  required if later approved.
- **Alternatives:** (a) require a distinct authorized appointing person/body;
  (b) require two-person substantive appointment approval; or (c) leave the
  Product Owner role vacant until an authority route is established.
- **Security/governance implications:** co-holding concentrates product
  authority. A procedural verifier cannot supply missing appointment
  authority or become an invented appointing authority. The nominee cannot
  be their own sole approver/verifier. This proposed exception would change
  Phase 1B's no-self-appointment rule only after explicit adoption and formal
  review.
- **Evidence required:** explicit user decision on the route; authoritative
  basis for the appointment power under that route; defined verifier role
  and verified authority; independent identity attribution; scoped,
  time-bounded appointment record, acceptance and conflict disclosure.
- **Implementation depends on it:** yes; it is a prerequisite to PO role
  schema, validator, workflow, and any appointment. No appointment is
  currently effective.

### 3. GOV-03 — Personal-project governance model

- **Proposed wording:** “Use project-local governance for PARMAR; do not
  presume an external organization or require its owner unless the user
  identifies an actual governing entity and elects to rely on it.”
- **Recommendation:** adopt this as the default decision route, without
  asserting legal ownership.
- **Alternatives:** identify and rely on a verified external governing
  organization; defer governance until an authority is established.
- **Security/governance implications:** a project-local route still needs
  explicit authority rules, independent verification, reviewer separation,
  and an auditable record mechanism.
- **Evidence required:** user's explicit choice; any project charter or
  authority source required by that choice.
- **Implementation depends on it:** yes, for deciding the root appointment
  authority and governance record workflow.

### 4. GOV-04 / D3 — Appointment duration and renewal

- **Proposed wording:** “Set the Product Owner appointment to 12 months;
  renewal requires an explicit decision and re-verification; do not
  auto-renew.”
- **Recommendation:** accept the bounded term and renewal check.
- **Alternatives:** shorter fixed term, project-phase term, or another
  explicitly bounded period.
- **Security/governance implications:** expiry limits stale authority;
  renewal must check identity, scope, authority, conflicts, and revocation
  status. No indefinite appointment.
- **Evidence required:** user-selected term and an approved time/expiry
  convention in the record workflow.
- **Implementation depends on it:** yes, before appointment schema and
  validator lifecycle rules.

### 5. GOV-05 — Independent identity attribution

- **Proposed wording:** “Require a verifier, distinct from the appointee, to
  verify attribution to the intended person. A GitHub login or immutable
  user ID establishes account identity only, not legal identity, project
  title, or organizational authority.”
- **Recommendation:** require independent verification and state its limits.
- **Alternatives:** use another approved identity-verification process or
  keep the claim/appointment pending until verification is possible.
- **Security/governance implications:** avoid self-verification and false
  authority claims; collect and expose only minimum necessary evidence.
- **Evidence required:** selected verification method, verifier identity and
  authority, outcome, scope/limitations, and restricted evidence reference.
- **Implementation depends on it:** yes, before formal status or permissions.

### 6. D4 — Revocation and replacement

- **Proposed wording:** “Allow the authorized appointing authority to revoke
  an appointment through an append-only, immediately effective revocation
  event; replacement is a new appointment, never an overwrite.”
- **Recommendation:** use append-only, fail-closed revocation and replacement.
- **Alternatives:** require a second authorized witness or designate another
  verified revocation authority.
- **Security/governance implications:** revocation must immediately remove
  effective role status without deleting history; uncertain or revoked
  authority denies action.
- **Evidence required:** explicit revocation authority, event format,
  effective ordering, and record-retention rule.
- **Implementation depends on it:** yes, before appointment lifecycle
  implementation.

### 7. GOV-09 / D5 — Conflicts of interest

- **Proposed wording:** “Require conflict disclosure at appointment and for
  each decision. Record ‘none declared’ or the disclosure. An unresolved
  material conflict blocks the affected decision; the conflicted person
  cannot waive their own conflict.”
- **Recommendation:** adopt mandatory disclosure and independent resolution.
- **Alternatives:** narrower defined conflict categories or an independent
  conflict adjudicator for all cases.
- **Security/governance implications:** prevents conflicted self-approval and
  unreviewed exceptions; role independence must be checked per decision.
- **Evidence required:** disclosure record, recusal/resolution procedure, and
  identity/authority of any adjudicator.
- **Implementation depends on it:** yes, for appointment and decision
  validation.

### 8. GOV-08 / D6 — Evidence access and retention

- **Proposed wording:** “Keep only necessary non-sensitive evidence
  references, digests, identity IDs, and decision metadata in public records.
  Store sensitive identity evidence in a restricted location; define access,
  retention, deletion, and backup handling before collection.”
- **Recommendation:** minimize public evidence and use restricted storage.
- **Alternatives:** keep identity records entirely outside Git, or use another
  explicitly approved access-controlled register.
- **Security/governance implications:** public Git history is durable;
  sensitive identity material must not be committed or exposed. Retention and
  deletion require an explicit policy.
- **Evidence required:** approved storage location, authorized access list,
  retention/deletion and backup policy, and privacy/legal review as
  applicable.
- **Implementation depends on it:** yes, before collecting or storing
  appointment evidence.

### 9. GOV-07 / D7 — Legacy approval records

- **Proposed wording:** “Preserve v1 records unchanged; support any later
  format non-destructively, with a defined compatibility period and
  cutover. Never rewrite historical authorship, review IDs, digests, or
  decisions.”
- **Recommendation:** preserve records and introduce versioned compatibility
  rather than destructive migration.
- **Alternatives:** freeze v1 and store new owner events in a separate
  ledger; use another approved superseding-event strategy.
- **Security/governance implications:** preserve audit integrity and prevent
  legacy records from being reinterpreted as new roles without explicit
  mapping.
- **Evidence required:** current baseline of records/registers before
  implementation; approved versioning, dual-read/single-write, and cutover
  policy.
- **Implementation depends on it:** yes, before schema, validator, register,
  or workflow changes.

### 10. GOV-06 / D8 / GEM-05 — Independent reviewer roles

- **Proposed wording:** “Security and Operations make separate mandatory
  decisions. Privacy/Legal and Provider Compatibility remain independent;
  Data Model review is required when schema/migration scope warrants it.
  Product Owner approval never substitutes for these gates.”
- **Recommendation:** keep each required gate independent and evidence-bound.
- **Alternatives:** require additional reviewers or keep the relevant scope
  NO-GO when an independent qualified reviewer is unavailable.
- **Security/governance implications:** role-specific independence and
  conflict checks must be enforced; a single person must not satisfy
  incompatible gates. No reviewer identities are currently assigned.
- **Evidence required:** authorized nominations, immutable identity and
  authority evidence, scope, conflict disclosures, and separate decision
  records; exact multi-role compatibility policy.
- **Implementation depends on it:** yes, for appointments, validator
  separation rules, and all later technical gates.

### 11. D9 — Product Owner decision boundaries

- **Proposed wording:** “The Product Owner may decide approved product
  purpose, provider policy, module scope/priorities, UX, and user-facing
  disclosure expectations, but may not certify technical enforcement,
  billing status, security, legal compliance, operations, provider
  compatibility, or release.”
- **Recommendation:** explicitly bound PO authority to product policy.
- **Alternatives:** narrower delegated scope or refer selected decisions to
  the Project Owner under an adopted process.
- **Security/governance implications:** a product decision cannot waive a
  gate or authorize an external request; technical and independent evidence
  remain mandatory.
- **Evidence required:** an effective scoped PO appointment and approved
  decision taxonomy.
- **Implementation depends on it:** yes, before authorizing a PO decision
  record or interpreting it as binding.

### 12. GOV-10 / D10 — Release Authority

- **Proposed wording:** “A separate authorized Release Authority approves
  only the exact release scope after all required gates pass. Project Owner,
  Product Owner, and implementer cannot self-approve or waive missing gates.”
- **Recommendation:** keep release authorization separate and exact-scope.
- **Alternatives:** a separately authorized release board or other
  documented independent release process.
- **Security/governance implications:** prevents product or implementation
  authority from bypassing safety gates; no release is authorized here.
- **Evidence required:** release-authority appointment, exact artifact/scope,
  passed prerequisite evidence, and attributable release decision.
- **Implementation depends on it:** yes, before any release or deployment.

## 3. Gemini programme decisions

Each item is a product-policy recommendation only. **Recommendation:**
assistant recommendation. **Approval status:** pending; not adopted.
**Implementation:** not authorized.

### 13. GEM-01 — Gemini-only provider scope

- **Proposed wording:** “Gemini is the only external provider in the initial
  programme. Preserve non-Gemini adapter source code, but block non-Gemini
  authorization, selection, routing, execution, and fallback.”
- **Recommendation:** adopt single-provider authorization while preserving
  source code.
- **Alternatives:** defer external providers entirely; later propose another
  provider through a separate governance decision and review.
- **Security implications:** enforce at policy/configuration/dispatch
  boundaries; source-code presence must not make an adapter selectable.
- **Evidence required:** explicit user policy decision, reviewed enforcement
  tests, and independent Security and Provider Compatibility evidence.
- **Implementation depends on it:** yes, before provider-routing changes or
  live use.

### 14. GEM-02 / GEM-04 — Strict ₹0 / Free Tier Only; no paid or silent fallback

- **Proposed wording:** “Require ₹0 / Free Tier Only. Reject paid or unknown
  models/tier states. Do not activate billing, top up, upgrade, use paid
  fallback, retry ambiguously acknowledged work, silently switch provider or
  model, or present Local Demo output as generated AI. If eligibility,
  billing, quota, or acknowledgement is uncertain, fail closed and report
  the actual state.”
- **Recommendation:** accept a strict zero-paid policy and explicit failure
  behavior.
- **Alternatives:** keep external generation disabled until zero-paid
  eligibility is independently established; do not offer a paid-mode
  alternative in this programme decision.
- **Security/governance implications:** a policy statement is not proof of
  free-tier eligibility or zero billing. Quota exhaustion and ambiguous
  delivery must not cause fallback or duplicate external execution.
- **Evidence required:** authoritative current model eligibility/pricing,
  project tier and billing attachment state, quota/usage controls, safe
  rejection tests, and independent Operations review. No such evidence is
  established by Phase 1C/1D.
- **Implementation depends on it:** yes, before provider configuration or any
  live request.

### 15. GEM-03 — Chats and VOKKI product scope

- **Proposed wording:** “PARMAR Chats and VOKKI are in scope as consumers of
  one shared governed PARMAR AI engine. VOKKI remains PARMAR-controlled and
  releases only responses that pass its existing safety/release lifecycle;
  Local Demo remains clearly distinguished.”
- **Recommendation:** sequence a shared engine before module integration.
- **Alternatives:** defer either module or stage one module first under a
  separate user decision.
- **Security/governance implications:** no module may bypass PARMAR
  authorization or present demo output as real generation; VOKKI response
  release remains subject to its safety controls.
- **Evidence required:** explicit scope/priority decision, module-specific
  acceptance tests, and review of data flows and response-release boundaries.
- **Implementation depends on it:** yes, before module-specific integration.

### 16. GEM-06 — Runtime NO-GO and authorization fence

- **Proposed wording:** “Keep the atomic authorization fence and authenticated
  protected chat at NO-GO until separately authorized implementation,
  required tests, independent reviews, and exact-scope technical
  authorization all pass.”
- **Recommendation:** maintain NO-GO; policy approval alone cannot enable
  runtime behavior.
- **Alternatives:** none within this decision packet. Any later reconsideration
  requires a separate exact-scope decision after gates pass.
- **Security implications:** prevents governance recommendations from
  becoming an authorization bypass. No live Gemini request is approved.
- **Evidence required:** complete fence and concurrency/recovery evidence,
  required automated tests, independent Security and Operations decisions,
  Privacy/Legal and Provider Compatibility evidence, verified zero-paid
  state, and separate technical authorization.
- **Implementation depends on it:** all runtime/provider implementation and
  enablement remain blocked.

## 4. Approval types — distinct and outstanding

1. **User product-policy decisions:** GOV-01–GOV-10 and GEM-01–GEM-06 require
   explicit user dispositions. A decision about policy does not itself
   create an appointment or technical permission.
2. **Project Owner declaration:** the user statement is present as a
   declaration only. Independent identity attribution and any formal
   authority verification remain pending.
3. **Product Owner appointment:** no appointment exists. It requires a
   resolved appointment authority, distinct verifier/co-signer under an
   approved process, formal compatible records, scope, term, conflict
   disposition, and appointment acceptance.
4. **Independent reviewer appointments:** none are made. Each required
   reviewer needs a separately authorized nomination, qualification/identity
   verification, scope, independence and conflict checks, and formal record.
5. **Security approval:** absent; cannot be replaced by product-policy
   acceptance or the identity verifier's co-signature.
6. **Operations approval:** absent; independently verifies billing/tier,
   quota, topology, monitoring, recovery, and disable readiness.
7. **Release authorization:** absent; must be a separate exact-scope decision
   after all mandatory gates pass.

## 5. Remaining blockers and evidence checklist

- [ ] User gives an explicit disposition for each numbered decision
      (accept, reject, or edit); no silence or prior recommendation counts as
      approval.
- [ ] Resolve whether a declared Project Owner can appoint themselves to
      Product Owner in a personal-project model; specify the actual source of
      appointment authority.
- [ ] Define whether the independent co-signature attests only identity and
      procedure or is a substantive appointment approval; verify the
      co-signer's authority. It cannot alone cure missing appointing authority.
- [ ] Independently verify identity attribution and the limited scope of any
      Project Owner claim; do not infer legal ownership.
- [ ] Approve appointment lifecycle, term, renewal, revocation, conflicts,
      evidence access/retention, and legacy-record compatibility.
- [ ] Establish a compatible, formally approved decision-record mechanism
      before creating role appointments or formal approvals.
- [ ] Nominate and verify independent reviewers; Security and Operations
      remain separate. Provider Compatibility, Privacy/Legal, conditional
      Data Model, and Release Authority remain unassigned.
- [ ] Before any live-provider work, independently verify Gemini model/free
      eligibility, actual Google project billing/tier state, quota controls,
      and enforceable rejection of paid/unknown configurations.
- [ ] Complete Gemini-only and atomic-fence implementation/tests and required
      independent reviews under separate authorization.
- [ ] Keep runtime **NO-GO**. No live request, billing change, release, or
      deployment is authorized by this register.

## 6. Implementation dependency order

1. User decides/revises the numbered policy proposals.
2. Resolve and evidence the Project Owner and Product Owner authority route;
   complete independent identity/process verification.
3. Approve the record, role, lifecycle, conflict, retention, and legacy
   compatibility rules.
4. Separately authorize and implement schemas, role metadata, registers,
   validator, workflow, and focused governance tests; preserve v1 history.
5. Only after formal support exists, record any Project Owner status and
   separate Product Owner appointment through the approved route.
6. Separately nominate/verify reviewers and obtain independent policy,
   security, privacy, provider, and operations decisions.
7. Under a new implementation authorization, implement and verify the
   Gemini-only engine, zero-paid controls, atomic fence, Chats/VOKKI scope,
   and safety/release contracts.
8. Reconsider runtime NO-GO only through a separate exact-scope technical
   authorization. A live request and any release require further distinct
   authorization.
