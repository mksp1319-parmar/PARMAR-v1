# P0 Protected-Write and Authorization-Caller Inventory

**Repository:** `mksp1319-parmar/PARMAR-v1`  
**Audited ref:** `c42e30d5c8958fe902948c945abb98a61de3b300`  
**Audit date:** 2026-12-11  
**Status:** Source inventory baseline; not a security approval and not authorization to enable runtime effects.

## 1. Executive finding

The current runtime NO-GO policy is an unconditional denial for five protected operation classes. The HTTP handler applies that denial to the currently identified authenticated chat, memory mutation, profile/workspace write, and session profile-selection routes. The ChatService also denies authenticated-memory retrieval and approved continuation paths.

However, the persistence repositories expose write-capable methods that do not themselves call the shared NO-GO/fence API. They enforce local validation, ownership predicates, SQLite transactions, or per-repository locks, but those are not one shared serialization point spanning current session/identity/consent/approval state and the consequential effect. Consequently, callers that reach those methods outside the guarded HTTP paths are not covered by the HTTP guard alone.

**Disposition:** keep `RuntimeNoGo` unconditional. Do not enable authenticated chat, memory mutation, profile/workspace writes, session profile selection, approval execution, or external provider dispatch on the strength of this inventory.

## 2. Runtime denial contract

Source: `PARMAR/safety/runtime_no_go.py`

- `UnfencedOperation` currently names:
  - `AUTHENTICATED_CHAT`
  - `APPROVED_CHAT_CONTINUATION`
  - `PROTECTED_MEMORY_MUTATION`
  - `PROFILE_WORKSPACE_WRITE`
  - `SESSION_PROFILE_SELECTION`
- `require_atomic_authorization_fence()` validates the enum type and always raises `RuntimeNoGo`; it does not conditionally allow an operation.
- The enum does not currently name a separate audit-write or conversation-write operation. Conversation persistence is presently coupled to authenticated chat/approved continuation paths, but the repositories remain directly callable.

This policy is a fail-closed runtime guard, not an atomic fence implementation.

## 3. HTTP route inventory and current guards

Source: `PARMAR/interface/futuristic_app.py`

| Route / flow | Protected effects | Current route-level control | Resulting repository/service calls |
|---|---|---|---|
| `POST /api/session/profile` | Active profile selection | Trusted account context, revalidation, then `SESSION_PROFILE_SELECTION` NO-GO | `IDENTITY_REPOSITORY.get_owned_profile`; `SESSION_MANAGER.select_profile` is after the denial and is not reached |
| `POST /api/identity/profiles` | Create profile | Trusted account context, revalidation, then `PROFILE_WORKSPACE_WRITE` NO-GO | `IDENTITY_REPOSITORY.create_profile` is after denial |
| `POST /api/identity/workspaces` | Create workspace + owner membership | Same profile/workspace NO-GO | `IDENTITY_REPOSITORY.create_workspace` is after denial |
| `POST /api/identity/workspaces/{id}/profiles/{id}` | Share profile to workspace | Trusted context, revalidation, then profile/workspace NO-GO | `IDENTITY_REPOSITORY.add_profile_to_workspace` is after denial |
| `POST /api/memory` | Grant/revoke consent, create/update/delete/clear memories | Trusted context, revalidation, then `PROTECTED_MEMORY_MUTATION` NO-GO | `set_consent`, `create_owned`, `update_owned`, `delete_owned`, `clear_owned` are after denial |
| Authenticated `POST /api/chat` | Conversation creation, provider-backed response, message persistence and optional memory retrieval | Trusted account + active profile checks, revalidation, then `AUTHENTICATED_CHAT` NO-GO | `CONVERSATION_REPOSITORY.create_for_message` or `get_owned`; ChatService; `MESSAGE_REPOSITORY.append_owned` |
| `POST /api/approval` | Approve/reject pending review; potentially continue chat/provider execution | Owner/session binding and profile checks; approval store lifecycle checks; approved path calls ChatService, which has `APPROVED_CHAT_CONTINUATION` NO-GO | `inspect`, decision application, `execute_approved_effect`, `respond_approved`; post-effect conversation append is present in route code but the ChatService denial prevents the approved provider continuation from proceeding |
| `POST /api/approval/cancel` | Cancel pending approval | Trusted account context + revalidation + owner/session-bound store operation | `PENDING_APPROVALS.cancel`; no external provider effect |
| Logout / session revocation | Revoke current server session | Session-cookie resolution and session manager path | `SESSION_MANAGER.revoke` / repository revoke path; this is a security-control operation and must remain available for revocation even while other effects are NO-GO |

**Important:** route ordering matters. The route checks occur before the corresponding protected repository/service write in the paths above. This establishes HTTP fail-closed behavior for those flows; it does not establish that every repository caller is guarded.

## 4. Repository write surfaces

### 4.1 Memory — `PARMAR/memories.py`

Both `InMemoryMemoryRepository` and `SQLiteMemoryRepository` implement these mutation methods:

- `set_consent(owner_user_id, granted)`
- `create_owned(owner_user_id, content)`
- `update_owned(memory_id, owner_user_id, content)`
- `delete_owned(memory_id, owner_user_id)`
- `clear_owned(owner_user_id)`

The SQLite implementation uses its own connection/transaction discipline and enforces owner scoping, consent for create/update, content validation and per-owner limits. Delete/clear are owner-scoped. None of these methods invokes `require_atomic_authorization_fence`. The in-memory implementation similarly uses a repository-local lock and local consent/ownership checks.

**Fence implication:** memory consent revocation/grant and every memory mutation must be serialized with identity/session revocation and any concurrent memory retrieval/provider-dispatch authorization decision. A route-only check cannot prevent a direct repository caller or a check/use race.

### 4.2 Conversations and messages — `PARMAR/conversations.py`

Both in-memory and SQLite repositories expose write methods:

- `create(owner_user_id, profile_id=None)`
- `create_for_message(owner_user_id, user_message, profile_id=None)`
- `delete_owned(conversation_id, owner_user_id, profile_id=None)`
- `append_owned(conversation_id, owner_user_id, messages, research=None, profile_id=None)`

SQLite operations use local database transactions and owner/profile predicates. These methods do not call the shared runtime fence.

Authenticated `/api/chat` creates/loads conversations and persists messages around ChatService execution. The approved-continuation route can append an assistant result after its execution path. These write operations therefore need a single authorization/effect contract with provider dispatch and release, not merely an isolated conversation transaction.

### 4.3 Sessions — `PARMAR/sessions.py`

Repository protocol and both in-memory/SQLite implementations expose write-capable operations:

- `create`, `create_identity`
- `resolve_and_touch` (session activity/expiry state update)
- `revoke`, `revoke_account`, `revoke_identity_evidence`
- `select_profile`
- `rotate`

The `SessionManager` wraps creation, rotation, revocation, identity-evidence revocation/supersession and profile selection. SQLite implementations use local transactions and session/evidence state checks. These are repository-level atomic operations, but are not shown to share one transaction/lock with memory, identity, approvals, conversation persistence, or provider dispatch.

**Fence implication:** revocation must be ordered against protected effects. Session revocation and identity-evidence revocation must never be blocked by the new fence; instead they must participate in the same monotonic authorization generation/serialization model so an effect cannot commit after revocation wins.

### 4.4 Identity, profiles and workspaces — `PARMAR/identity_store.py`

Write-capable operations identified:

- `_provision_account(account_identity)` via `TrustedInternalAccountProvisioner.provision_account()`
- `create_profile(user_id, name)`
- `create_workspace(user_id, name)` (creates workspace and OWNER membership in a local transaction)
- `add_profile_to_workspace(user_id, workspace_id, profile_id)` (checks owner/admin membership and profile ownership in a local transaction)

The public profile/workspace HTTP routes are NO-GO guarded before these methods. The repository methods themselves do not call the shared runtime fence. The account provisioner is an internal code interface, not an externally exposed route; its lifecycle/authority contract must be reviewed separately and it must not be promoted to an account-activation bypass.

### 4.5 Pending approvals — `PARMAR/interface/approvals.py`

In-memory and SQLite stores expose lifecycle writes including:

- `create`, `consume`, `approve_for_execution`, `complete_execution`, `cancel`
- SQLite additionally exposes `claim_execution_effect` and `execute_approved_effect`

The store checks token hashes, owner/session binding, decision/request binding, expiry, lifecycle transitions and integrity tags. SQLite uses conditional state updates/transactions to prevent duplicate claims/transitions. These controls are valuable local invariants, but do not by themselves prove atomicity with session revocation, identity status, active profile, memory consent, conversation persistence, provider dispatch, or response release.

The HTTP approval path performs current-context checks and delegates approved continuation to ChatService. ChatService's `respond_approved` and approved branch of `respond` call `require_atomic_authorization_fence(APPROVED_CHAT_CONTINUATION)`, which unconditionally denies before provider continuation. Keep this denial in place until a shared fence and independent approvals exist.

**Observed crash/exception window:** the SQLite `execute_approved_effect` method first calls `claim_execution_effect`, then checks authorization, invokes the supplied callback, and only after the callback returns calls `_complete_execution`. The callback is not enclosed in the same SQLite transaction as the claim/completion writes. If the callback raises (including the current `RuntimeNoGo` denial from approved ChatService continuation), the completion call is skipped; the approval can remain in `EXECUTING` with its execution claim. This is fail-closed against a second claim, but it is not a complete recovery protocol. Treat such records as indeterminate/reconciliation-required; never reset them to retryable or replay the callback automatically.

### 4.6 Audit / decision log — `PARMAR/audit/decision_logs.py`

The file-backed `DecisionLogManager.log_event` and specialized log methods append local audit records. This is an audit side effect, not an authorization grant. It is not a substitute for a durable, tamper-evident, transactionally linked effect record. Audit logging must be treated as a required evidence output of the future fence; do not allow a log append to be interpreted as proof that a protected action was authorized or completed.

## 5. Direct-caller and bypass coverage

The current source establishes these facts:

1. The repository protocols/classes are importable Python interfaces; their mutation methods are public methods on repository objects.
2. The route guards are in `PARMAR/interface/futuristic_app.py`; the underlying memory, conversation and identity repository methods do not import or call the shared NO-GO function.
3. ChatService denies the authenticated-memory and approved-continuation paths when those paths are invoked with the corresponding options.
4. Session and approval stores implement local transactional state changes, but no common atomic transaction spans them and provider effects.
5. Tests deliberately monkeypatch memory repository write methods to fail if the HTTP memory route reaches them under NO-GO. That verifies the guarded route does not call those methods; it does not prove direct calls are impossible.

This inventory is based on source inspection at the audited ref. It does **not** claim exhaustive dynamic call-graph coverage of every test, CLI, import consumer, plugin, or future extension. The targeted code-search evidence and caller classifications are recorded in §5A. A repository-wide static call-site/SQL-write scan and runtime instrumentation pass remain required before declaring the caller inventory complete.

## 5A. Caller classification evidence from repository code search

A targeted GitHub code-search pass was run for the principal repository mutation methods and approval/session lifecycle methods. Search results are useful discovery evidence, not a complete compiler-grade call graph; results may omit references because of indexing and query limitations.

| Caller class | Observed locations | Classification / treatment |
|---|---|---|
| HTTP production handler | `PARMAR/interface/futuristic_app.py` | Production entry point. Protected route guards precede the guarded writes in the current audited flow. |
| Repository unit tests | `PARMAR/tests/test_memories.py`, `test_conversations.py`, `test_identity_store.py`, `test_sessions.py` | Test-only direct repository calls used to validate persistence, ownership, validation and lifecycle invariants. These prove the methods are callable in-process; they are not production HTTP bypass evidence. |
| HTTP integration fixtures | `PARMAR/tests/test_memory_http.py`, `test_identity_http.py`, `test_session_http.py`, `test_conversation_http.py`, `test_approval_persistence.py`, `test_approval_integrity.py`, `test_http_security.py` | Test setup seeds repositories and sessions directly before exercising HTTP behavior. Preserve these as test-only fixtures; ensure test configuration cannot be imported as a production authority path. |
| Development authentication | `PARMAR/tests/test_development_auth.py` and development-auth implementation | Development-only profile creation/selection and memory seeding are present. Verify the development-auth implementation is unreachable/disabled in production configuration and that its repositories cannot be mistaken for production trusted stores. |
| Internal account provisioning | `PARMAR/identity_store.py::TrustedInternalAccountProvisioner.provision_account` and private repository provisioning method | Internal provisioning interface; no public enrollment route was identified by the targeted search. Keep it restricted to trusted bootstrap/provisioning callers and audit its production construction sites. |
| Keycloak E2E bootstrap | `PARMAR/tests/keycloak_e2e_bootstrap.py`, `PARMAR/tests/test_keycloak_e2e_bootstrap.py` | Explicit test-only deterministic account bootstrap. Must remain test-scoped and must not be imported by the production application. |
| Approval HTTP execution | `PARMAR/interface/futuristic_app.py` -> `PENDING_APPROVALS.execute_approved_effect` | Production approval route delegates to store callback. SQLite callback executes after claim transaction and before completion transaction; this is the critical indeterminate crash window. |
| Audit consumers | `PARMAR/interface/dashboard.py`, `PARMAR/phone/phone_awareness.py`, `PARMAR/safety/enforcement_gate.py`, `PARMAR/interface/futuristic_app.py` | Multiple local event producers call `DecisionLogManager.log_event` or a wrapper. These are audit/event writes, not protected business authorization grants; persistence topology and tamper evidence still need review. |

### What this search does and does not prove

- It confirms production handler references and several direct test/setup references for the named methods.
- It surfaces development and test bootstrap code paths that need explicit environment separation.
- It does not prove that every dynamically imported module, alias, wrapper, SQL statement, migration, script, or optional feature has been enumerated.
- It does not establish production reachability or non-reachability for every test/development helper; that requires configuration and import-graph verification.
- No code changes were made to add guards to repositories in this pass. Doing so without first defining the common authorization transaction and the revocation/effect ordering could create inconsistent or deadlocking partial controls.

## 5B. Persistence topology and cross-store atomicity

The source already has a dedicated feasibility and SQLite durability evidence report. This inventory records the implications for the P0 fence and links those reports rather than treating the separate stores as one transaction.

| Store | Default file / override | Relevant data | Source-level observations |
|---|---|---|---|
| Sessions | `~/.local/share/parmar/sessions.sqlite3` / `PARMAR_SESSION_DB_PATH` | Sessions, identity evidence, revocation and selected-profile state | Per-operation SQLite connections; write transactions; per-repository-object lock; signed session/evidence records |
| Identity | `~/.local/share/parmar/identity.sqlite3` / `PARMAR_IDENTITY_DB_PATH` | Accounts, profiles, workspaces and memberships | Per-operation connections; multi-statement operations use write transactions; profile creation is a single autocommit insert |
| Approvals | `~/.local/share/parmar/approvals.sqlite3` / `PARMAR_APPROVAL_DB_PATH` | Pending approval lifecycle and execution claims | Per-operation connections; write transactions; HMAC-protected payloads |
| Conversations/messages | `~/.local/share/parmar/conversations.sqlite3` / `PARMAR_CONVERSATION_DB_PATH` | Conversations, messages and research metadata | Conversation and message repositories share this database instance/file |
| Memory | `~/.local/share/parmar/memories.sqlite3` / `PARMAR_MEMORY_DB_PATH` | Memory records and consent | Separate per-operation connection/transactions |
| OIDC state | `~/.local/share/parmar/oidc-state.sqlite3` / `PARMAR_OIDC_STATE_DB_PATH` | OIDC login state/nonce transaction state | Separate SQLite store; source explicitly sets WAL and FULL synchronous during initialization |
| Decision/audit log | `PARMAR/audit/decision_log.jsonl` by default; constructor accepts a path | Sanitized JSONL decision/event records | File append path, not part of any SQLite transaction |

### Cross-store consequences

- The five core repositories (sessions, identity, approvals, conversations and memory) use separate database files and independent repository connections. Their local transactions cannot provide one atomic commit spanning current identity/session/consent/approval state and a protected effect.
- Each repository object has its own in-process `threading.RLock`; that lock does not coordinate other repository objects or independent processes.
- The existing durability evidence report records that the core repositories do not set/verify SQLite `journal_mode` or `synchronous` values. Do not infer WAL, FULL synchronous, power-loss durability, or multi-process safety for these stores.
- The OIDC state store is an exception for journal/synchronous configuration (WAL/FULL at initialization), but it remains a separate store and does not create atomicity with the five core repositories.
- The JSONL decision log is a separate file side effect. Its append is not transactionally committed with a database write or provider effect; do not use its presence alone as proof of successful authorization/effect completion.
- A shared authorization fence cannot be implemented by simply wrapping the existing per-repository locks. It needs an explicitly selected common authority/transaction boundary, a migration/cutover plan, and a crash-consistent outbox/effect protocol.

**Existing repository evidence:** `PARMAR/PARMAR-SHARED-AUTHORITY-FEASIBILITY-REPORT.md` and `PARMAR/PARMAR-SQLITE-DURABILITY-EVIDENCE-REPORT.md` already document the store paths, connection/transaction setup, missing effective durability profile, and unmeasured filesystem/process behavior. Their findings remain prerequisites; this inventory does not supersede them.

## 6. Required shared-fence boundary (design constraints, not implementation approval)

The implementation design must provide one serialization/commit boundary that binds, at minimum:

- trusted account identity and current account status;
- session ID, identity evidence and monotonic revocation/session generation;
- active profile and resource ownership;
- memory consent state for memory access/mutation;
- approval token, decision ID, request fingerprint, approval binding and one-time execution claim;
- operation/resource/action and idempotency/replay identity;
- provider authorization and the exact provider/model allowed by the owner's free-tier/no-paid-fallback policy;
- conversation/message persistence and response-release disposition;
- durable audit evidence and recovery state.

The boundary must make revocation-vs-effect ordering explicit. A stale authorization snapshot must not authorize a later write or dispatch. A crash or timeout after a provider dispatch attempt must remain indeterminate (for example, `UNKNOWN` / reconciliation required) and must not trigger automatic retry or silent provider fallback. Provider dispatch and output release remain separate guarded effects.

No provider network call is permitted as part of this inventory work.

## 7. Independent gates and no-go conditions

Before implementation can be activated, obtain the required independent Security, Data Model, Operations, Privacy/Legal, Provider Compatibility and Release Authority reviews, plus the explicit action-register approvals applicable to the specific effect. The inventory does not grant or imply any approval.

Until then:

- `RuntimeNoGo` remains unconditional.
- Do not enable authenticated provider chat or approved continuation.
- Do not enable protected memory writes or profile/workspace writes.
- Do not enable session profile selection through the UI.
- Do not execute pending approvals or dispatch Gemini/provider requests.
- Keep logout, revocation, emergency stop and safe read-only inspection available.

## 8. Next verification work

1. Complete a repository-wide static call-site/SQL-write scan for all listed mutation methods, aliases, wrappers and SQL write statements, including tests, scripts and non-HTTP entry points; verify production import/configuration separation for development-auth and test bootstrap helpers.
2. Map every call site to an explicit trust boundary and classify it as production, development-only, test-only or migration-only.
3. Extend the approval crash-window review to SQLite's callback executor and the in-memory lifecycle separately. Existing persistence tests cover completion-audit failure after callback and cancellation after execution starts, but add/verify process termination after claim/before dispatch, dispatch timeout, successful provider return/before completion commit, and response persistence/release. Define durable UNKNOWN/reconciliation states and an operator reconciliation procedure; never automatically replay an indeterminate callback.
4. Produce a transaction/topology map for the separate SQLite stores and file-backed audit log; document durability, locking, process boundaries and backup/restore.
5. Add negative tests proving direct protected calls cannot bypass the eventual shared fence. Keep the current unconditional NO-GO tests.
6. Only after the above evidence and independent approvals, implement the fence behind a default-deny feature gate and run race/revocation/replay/crash-recovery tests.

---

**Audit rating — source inventory maturity: 7/10.** Core write surfaces and primary HTTP/service callers are mapped, and targeted search has classified several test/development callers. Exhaustive static call-site coverage, approval crash-window recovery design, storage-topology proof and independent specialist approvals remain outstanding.
