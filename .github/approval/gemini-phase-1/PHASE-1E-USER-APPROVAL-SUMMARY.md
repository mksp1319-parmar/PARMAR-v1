# PARMAR Phase 1E — User Approval Summary

**For direct user review. No decision is adopted by this document.**

The [Final Decision Register](./PHASE-1E-FINAL-DECISION-REGISTER.md) reconciles
the Phase 1C and Phase 1D recommendations with the governance design and
appointment draft. The assistant recommendations below are **pending**;
implementation is **not authorized**. Runtime remains **NO-GO**.

## Decisions requiring your response

Please respond to each item with **Accept**, **Reject**, or **Edit: [your
wording]**. You may answer **Defer** where a decision depends on missing
authority or evidence. No response is treated as approval.

### Governance

1. **Project Owner declaration (GOV-01 / D1):** Record your statement as a
   project-local, declared Project Owner claim only; do not infer legal
   identity, legal ownership, a company, or external authority; require
   independent identity attribution before granting formal status.
2. **Project Owner/Product Owner co-holding (GOV-02 / D1):** Allow the same
   person to hold separate scoped roles only through an effective, separately
   recorded Product Owner appointment. Your response must address whether you
   approve a personal-project route that could allow the declared Project
   Owner to appoint themselves Product Owner.
3. **Appointment authority and co-signature (GOV-02 / D2):** Choose one:
   - **A.** A verified Project Owner may appoint a Product Owner under an
     explicitly adopted personal-project rule; a distinct authorized verifier
     co-signs identity/process validity only.
   - **B.** A distinct authorized person/body must approve the appointment;
     the co-signer may not be the only appointment authority.
   - **C.** Leave Product Owner vacant until a verifiable appointment
     authority and process are established.

   **Important:** Phase 1B prohibits self-appointment and requires delegated
   authority. Phases 1C/1D recommend a narrow personal-project alternative.
   The verifier's co-signature by itself does not establish appointment
   authority. Choosing A requires explicit adoption of the rule and formal
   governance changes; it does not activate an appointment.
4. **Personal-project governance (GOV-03):** Use PARMAR project-local
   governance unless you identify an actual external governing entity and
   choose to rely on it.
5. **Appointment term (GOV-04 / D3):** Use a 12-month term, explicit renewal,
   no auto-renewal, and re-verification at renewal.
6. **Identity attribution (GOV-05):** Require an independent verifier and
   treat GitHub identity as account attribution only—not legal identity or
   ownership proof.
7. **Security and Operations (GOV-06 / D8):** Keep their decisions mandatory,
   independent, separate from each other, and not substitutable by Product
   Owner decisions.
8. **Legacy records (GOV-07 / D7):** Preserve v1 records unchanged and use an
   explicitly approved, non-destructive compatibility/cutover approach.
9. **Evidence handling (GOV-08 / D6):** Minimize public evidence; choose
   restricted storage, access, retention, deletion, and backup rules before
   collecting sensitive material.
10. **Conflicts (GOV-09 / D5):** Require disclosure at appointment and per
    decision; unresolved material conflict blocks that decision and cannot
    be self-waived.
11. **Independent reviewer roles (GOV-06 / D8 / GEM-05):** Keep Security,
    Operations, Privacy/Legal, Provider Compatibility, conditional Data
    Model, and Release Authority as distinct decisions; specify any permitted
    non-conflicting multi-role service.
12. **Product Owner scope (D9):** Limit PO decisions to approved product
    policy and scope; do not let the PO certify or waive technical, security,
    privacy/legal, operations, provider, or release gates.
13. **Release Authority (GOV-10 / D10):** Require a separate authorized
    decision-maker for each exact release scope after prerequisites pass.

### Gemini programme

14. **Gemini-only (GEM-01):** Gemini is the only external provider in the
    initial programme; preserve non-Gemini adapter source code while blocking
    its authorization, selection, routing, execution, and fallback.
15. **Strict zero-paid and failure behavior (GEM-02 / GEM-04):** Require
    ₹0 / Free Tier Only; no paid/unknown models, billing activation, top-up,
    upgrade, paid fallback, silent provider/model switch, or misleading
    Local Demo output. Fail closed and report uncertainty honestly.
16. **Chats and VOKKI (GEM-03):** Include PARMAR Chats and VOKKI as consumers
    of one governed engine; preserve VOKKI safety/release checks and clearly
    distinguish Local Demo.
17. **Runtime NO-GO (GEM-06):** Keep the atomic authorization fence and
    protected chat at NO-GO until implementation, tests, independent reviews,
    and separate exact-scope technical authorization pass.

## Approval categories are separate

Your product-policy responses do not:

- independently verify or formally establish your Project Owner identity or
  authority;
- appoint you or anyone else as Product Owner or specialist reviewer;
- approve Security, Operations, Privacy/Legal, Provider Compatibility, or
  Data Model review;
- authorize a live Gemini request, paid use, runtime enablement, release, or
  deployment.

Those require their own authorized evidence and attributable records. No
reviewer is named or appointed here. Security and Operations remain
independent. Product Owner and Release Authority remain separate.

## Evidence and blockers still outstanding

- Independent identity-attribution method, verifier identity, and evidence
  that verifier is authorized for the narrow verification function.
- An adopted appointment-authority rule resolving Phase 1B versus the Phase
  1C/1D self-appointment proposal; procedural co-signature alone is
  insufficient.
- Approved appointment, conflict, revocation, retention, and record
  migration rules; current governance schemas and validator do not support
  Project Owner/Product Owner appointments.
- Authorized, independent reviewer nominations and separate approval records.
- Before any Gemini implementation or live request: current model/free-tier
  eligibility and project billing/quota evidence, technical zero-paid and
  Gemini-only enforcement, atomic-fence tests, and independent Security,
  Operations, Privacy/Legal, and Provider Compatibility reviews as applicable.

## Current status

- **User decisions:** pending.
- **Project Owner:** user-declared, not independently verified as an active
  formal role.
- **Product Owner:** no appointment exists.
- **Independent reviewers / Security / Operations:** unassigned or
  unapproved.
- **Gemini programme policies:** recommendations only; not adopted.
- **Implementation and live requests:** not authorized.
- **Runtime:** **NO-GO**.
