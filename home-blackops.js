/**
 * home-blackops.js
 * PARMAR — BLACK OPS Home Controller (Round 7: Final Acceptance & Blocker Closure)
 *
 * Responsibilities:
 * 1. Operational mode switching (Presence, Exploration, Mission)
 * 2. Universal command composer with hard 10,000-word enforcement
 * 3. Safe local file staging (+ button) with size/type checks & strict upload contract enforcement
 * 4. Browser SpeechRecognition dictation (Mic button) with graceful fallback
 * 5. Accessible detail modal & slide-out drawer (keyboard + Escape + focus return)
 * 6. Bridge-authenticated telemetry & strict correlation/acceptance validation
 */
(function () {
  "use strict";

  const MAX_WORDS = 10000;
  const MAX_FILE_BYTES = 10 * 1024 * 1024; // 10 MB per file safety cap
  const MAX_STAGED_FILES = 10;

  let currentMode = "presence";
  let verifiedBackendState = null;
  let lastPendingRequestId = null;
  let attachedFiles = [];
  let lastFocusedElement = null;
  let recognition = null;
  let isRecording = false;
  let listenersBound = false;
  let missingEmblemReported = false;

  const MODE_METADATA = {
    presence: {
      label: "Presence",
      brief: "Presence Mode — Direct operator supervision and readiness inspection.",
      scopeDetail: "Scope: Local Session · Human oversight active",
    },
    exploration: {
      label: "Exploration",
      brief: "Exploration Mode — Bounded discovery and context inspection without external execution.",
      scopeDetail: "Scope: Read-Only Discovery · Approval required for actions",
    },
    mission: {
      label: "Mission",
      brief: "Mission Mode — Structured multi-step task drafting gated behind explicit human authorization.",
      scopeDetail: "Scope: Gated Workflow · Policy baseline active",
    },
  };

  function escapeHTML(str) {
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function tokenizeWords(text) {
    const trimmed = text.trim();
    return trimmed ? trimmed.split(/\s+/) : [];
  }

  function truncateToMaxWords(text, maxWords) {
    const words = tokenizeWords(text);
    if (words.length <= maxWords) return text;
    let count = 0;
    let inWord = false;
    for (let i = 0; i < text.length; i++) {
      const isSpace = /\s/.test(text[i]);
      if (!isSpace && !inWord) {
        count++;
        if (count > maxWords) {
          return text.slice(0, i).trimEnd();
        }
        inWord = true;
      } else if (isSpace) {
        inWord = false;
      }
    }
    return text;
  }

  function formatBytes(bytes) {
    if (!Number.isFinite(bytes) || bytes < 0) return "0 B";
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  }

  function hasLiveBridge() {
    return Boolean(window.ParmarBridge && typeof window.ParmarBridge.sendCommand === "function");
  }

  function hasBridgeVerifier() {
    return Boolean(window.ParmarBridge && typeof window.ParmarBridge.verifyTelemetry === "function");
  }

  function hasUploadMethod() {
    return Boolean(window.ParmarBridge && typeof window.ParmarBridge.uploadFiles === "function");
  }

  /**
   * 1. Upload Verification & Contract Boundary:
   * - Capability flags (uploadContractVerified / capabilities.uploadFiles) NEVER prove
   *   that an upload endpoint is operational.
   * - Local upload-reference validation NEVER sets backend verification status.
   * - Upload operational verification requires:
   *     (a) ParmarBridge.uploadFiles function present, AND
   *     (b) Bridge-authenticated backend telemetry confirming upload_endpoint_verified === true
   *         (or connectivity.file_upload === true), AND
   *     (c) If ParmarBridge.verifyUploadResponse is provided, it must also authenticate upload results.
   */
  function hasDocumentedUploadContract() {
    if (!hasUploadMethod()) return false;
    return Boolean(
      verifiedBackendState?.health?.upload_endpoint_verified === true ||
        verifiedBackendState?.health?.connectivity?.file_upload === true
    );
  }

  function isUploadEndpointVerified() {
    return hasDocumentedUploadContract();
  }

  function hasAppRouter() {
    return Boolean(window.ParmarRouter && typeof window.ParmarRouter.navigate === "function");
  }

  function isCorrelationRequired() {
    return Boolean(
      window.ParmarBridge &&
        (window.ParmarBridge.supportsCorrelationId === true ||
          window.ParmarBridge.capabilities?.correlationId === true)
    );
  }

  /**
   * 2. Trusted Backend Telemetry Authentication:
   * - Never trusts `source: "backend"`, timestamps, or arbitrary event payloads as authentication.
   * - Requires `window.ParmarBridge.verifyTelemetry(payload) === true` (the bridge's
   *   cryptographic/session verifier) AND valid health structure (`status === "online"` or
   *   `connected === true`, plus a non-empty boolean `connectivity` map).
   * - If no trusted verification mechanism exists, telemetry is rejected and status stays unverified.
   */
  function validatePanelsTelemetry(payload) {
    if (!payload || typeof payload !== "object") {
      return { valid: false, reason: "Missing or non-object telemetry payload." };
    }

    if (!hasBridgeVerifier()) {
      return {
        valid: false,
        reason: "Trusted verification mechanism absent (ParmarBridge.verifyTelemetry not available).",
      };
    }

    let authenticated = false;
    try {
      authenticated = window.ParmarBridge.verifyTelemetry(payload) === true;
    } catch (err) {
      authenticated = false;
    }

    if (!authenticated) {
      return {
        valid: false,
        reason: "Telemetry failed ParmarBridge.verifyTelemetry authentication.",
      };
    }

    const health = payload.health;
    if (!health || typeof health !== "object") {
      return { valid: false, reason: "Missing health telemetry block." };
    }

    const statusOnline = health.status === "online" || health.connected === true;
    const connectivity = health.connectivity;
    const hasConnectivityMap =
      Boolean(connectivity) &&
      typeof connectivity === "object" &&
      !Array.isArray(connectivity) &&
      Object.keys(connectivity).length > 0 &&
      Object.values(connectivity).every((v) => typeof v === "boolean");

    if (!statusOnline || !hasConnectivityMap) {
      return {
        valid: false,
        reason: "Authenticated telemetry did not include an online status and boolean connectivity map.",
      };
    }

    return {
      valid: true,
      authenticated: true,
      reason: "Bridge-authenticated backend health telemetry verified.",
    };
  }

  /**
   * 2. Governance Trust Enforcement:
   * Requires bridge-authenticated telemetry AND explicit governance attestation fields
   * (`policy_gate === "enforced"`, `runtime_nogo_enforced === true`, and non-empty `attestation_id`).
   * Never claims RuntimeNoGo enforcement is active without authenticated backend evidence.
   */
  function isGovernanceEnforcementVerified(state) {
    if (!state || !state.health || typeof state.health !== "object") {
      return false;
    }
    const check = validatePanelsTelemetry(state);
    if (!check.valid || !check.authenticated) {
      return false;
    }

    const gov = state.health.governance;
    if (!gov || typeof gov !== "object") {
      return false;
    }

    const policyEnforced = gov.policy_gate === "enforced" && gov.runtime_nogo_enforced === true;
    const hasAttestationRef =
      typeof gov.attestation_id === "string" && gov.attestation_id.trim().length > 0;

    return Boolean(policyEnforced && hasAttestationRef);
  }

  function isProviderPolicyVerified(state) {
    if (!state || !state.health || typeof state.health !== "object") {
      return false;
    }
    const check = validatePanelsTelemetry(state);
    if (!check.valid || !check.authenticated) {
      return false;
    }
    return Boolean(
      state.health.policy?.gemini_only_enforced === true &&
        typeof state.health.policy?.attestation_id === "string" &&
        state.health.policy.attestation_id.trim().length > 0
    );
  }

  /**
   * 3. Command Response & Correlation Validation:
   * - Rejects null/non-object responses, failure flags, unaccepted statuses, or empty replies.
   * - When correlation is required (or expectedRequestId is provided), requires an exact
   *   non-empty string/number match on `request_id` / `correlation_id` / `requestId`.
   */
  function validateCommandResponse(response, expectedRequestId, requireCorrelation) {
    if (!response || typeof response !== "object") {
      return { ok: false, error: "Malformed or empty response from bridge." };
    }
    if (response.ok === false || response.success === false) {
      return {
        ok: false,
        error: String(response.error || response.detail || response.message || "Backend rejected command."),
      };
    }
    const status = typeof response.status === "string" ? response.status.toLowerCase() : "";
    if (["error", "failed", "rejected", "blocked", "unauthorized", "denied"].includes(status)) {
      return {
        ok: false,
        error: String(response.error || response.detail || response.reply || `Command status: ${status}`),
      };
    }

    const mustVerifyCorrelation = Boolean(requireCorrelation || expectedRequestId);
    if (mustVerifyCorrelation) {
      const respCorrelationId =
        response.request_id !== undefined
          ? response.request_id
          : response.correlation_id !== undefined
            ? response.correlation_id
            : response.requestId;

      if (typeof respCorrelationId !== "string" && typeof respCorrelationId !== "number") {
        return {
          ok: false,
          error: "Missing or malformed correlation ID in bridge response.",
        };
      }
      const normalizedRespId = String(respCorrelationId).trim();
      const normalizedExpectedId = String(expectedRequestId || "").trim();
      if (!normalizedRespId || !normalizedExpectedId || normalizedRespId !== normalizedExpectedId) {
        return {
          ok: false,
          error: `Correlation ID mismatch (expected "${normalizedExpectedId}", got "${normalizedRespId}").`,
        };
      }
    }

    const acceptedStatuses = ["completed", "queued_for_approval", "accepted", "ok"];
    const hasAcceptedStatus =
      acceptedStatuses.includes(status) || response.ok === true || response.success === true;
    const replyText = typeof response.reply === "string" ? response.reply.trim() : "";

    if (!hasAcceptedStatus || !replyText) {
      return {
        ok: false,
        error: "Bridge response did not confirm acceptance with a valid reply.",
      };
    }
    return {
      ok: true,
      status: status || "accepted",
      reply: replyText,
    };
  }

  /**
   * 1. Upload Response Validation (pure local structure check):
   * Validates exact count, non-empty unique reference IDs, absence of error flags,
   * and byte size match whenever `size` is returned. Never mutates backend verification state.
   */
  function validateUploadedReferences(uploadResult, stagedFiles) {
    const expectedCount = Array.isArray(stagedFiles) ? stagedFiles.length : Number(stagedFiles) || 0;
    if (!Array.isArray(uploadResult) || uploadResult.length !== expectedCount) {
      const got = Array.isArray(uploadResult) ? uploadResult.length : 0;
      return {
        valid: false,
        error: `Upload count mismatch (${got}/${expectedCount} files confirmed). Command aborted.`,
      };
    }

    const seenRefs = new Set();
    for (let i = 0; i < uploadResult.length; i++) {
      const item = uploadResult[i];
      if (!item || (typeof item !== "object" && typeof item !== "string")) {
        return { valid: false, error: `Malformed upload reference at index ${i}.` };
      }
      if (typeof item === "object" && (item.ok === false || item.error)) {
        return {
          valid: false,
          error: `Upload failed for item ${i}: ${String(item.error || "rejected")}`,
        };
      }
      const refId =
        typeof item === "string"
          ? item.trim()
          : String(item.id || item.file_id || item.ref || item.path || item.url || "").trim();

      if (!refId) {
        return { valid: false, error: `Missing reference identifier for uploaded file ${i}.` };
      }
      if (seenRefs.has(refId)) {
        return { valid: false, error: `Duplicate upload reference detected (${refId}).` };
      }
      if (
        typeof item === "object" &&
        item.size !== undefined &&
        Array.isArray(stagedFiles) &&
        stagedFiles[i]
      ) {
        if (typeof item.size !== "number" || item.size !== stagedFiles[i].size) {
          return {
            valid: false,
            error: `Uploaded byte-size mismatch for ${stagedFiles[i].name} (expected ${stagedFiles[i].size}, got ${item.size}).`,
          };
        }
      }
      seenRefs.add(refId);
    }

    return { valid: true, refs: uploadResult };
  }

  function setFeedback(message, level) {
    const feedbackEl = document.getElementById("composer-feedback");
    if (!feedbackEl) return;
    feedbackEl.textContent = message || "";
    feedbackEl.classList.remove("is-warn", "is-error");
    if (level === "warn") feedbackEl.classList.add("is-warn");
    if (level === "error") feedbackEl.classList.add("is-error");
  }

  function showNoticeStrip(label, message, isAlert) {
    const strip = document.getElementById("bo-output-strip");
    const labelEl = document.getElementById("bo-output-label");
    const bodyEl = document.getElementById("bo-output-body");
    if (!strip || !bodyEl) return;
    if (labelEl) labelEl.textContent = label || "SYSTEM NOTICE";
    bodyEl.textContent = message;
    strip.classList.toggle("is-alert", Boolean(isAlert));
    strip.hidden = false;
  }

  function syncSystemStatusUI() {
    const bridgeClientEl = document.getElementById("val-bridge-client");
    const backendHealthEl = document.getElementById("val-backend-health");
    const modulesSummaryEl = document.getElementById("val-modules-summary");
    const policyEl = document.getElementById("val-policy");
    const integrityEl = document.getElementById("val-integrity");
    const integritySubEl = document.getElementById("val-integrity-sub");
    const sysDot = document.getElementById("dot-system");

    const bridgeLoaded = hasLiveBridge();
    if (bridgeClientEl) {
      bridgeClientEl.textContent = bridgeLoaded
        ? hasBridgeVerifier()
          ? "Loaded (Verifier Present)"
          : "Loaded (No Verifier)"
        : "Absent";
    }

    if (!bridgeLoaded || !verifiedBackendState) {
      if (backendHealthEl) backendHealthEl.textContent = "Unverified";
      if (modulesSummaryEl) modulesSummaryEl.textContent = "Unverified";
      if (policyEl) policyEl.textContent = "Governance Enforcement Unverified";
      if (integrityEl) integrityEl.textContent = "Governance Enforcement Unverified";
      if (integritySubEl) {
        integritySubEl.textContent =
          "Bridge cryptographic/session verifier required · Policy-only UI baseline";
      }
      if (sysDot) sysDot.classList.add("is-warn");
      return;
    }

    if (backendHealthEl) {
      backendHealthEl.textContent = "Online (Bridge Authenticated)";
    }

    const connectivity = verifiedBackendState.health.connectivity || {};
    const totalMods = Object.keys(connectivity).length;
    const loadedMods = Object.values(connectivity).filter(Boolean).length;
    if (modulesSummaryEl) {
      modulesSummaryEl.textContent = `${loadedMods}/${totalMods} Reported Loaded`;
    }

    const govEnforced = isGovernanceEnforcementVerified(verifiedBackendState);
    if (policyEl) {
      policyEl.textContent = govEnforced
        ? "Enforced (Attested)"
        : "Governance Enforcement Unverified";
    }
    if (integrityEl) {
      integrityEl.textContent = govEnforced
        ? "Governance Enforcement Verified"
        : "Governance Enforcement Unverified";
    }
    if (integritySubEl) {
      integritySubEl.textContent = govEnforced
        ? "Authenticated backend attestation confirmed RuntimeNoGo & human-approval enforcement"
        : "Attestation absent · Active RuntimeNoGo enforcement unverified";
    }

    if (sysDot) {
      sysDot.classList.toggle("is-warn", !govEnforced);
    }
  }

  function buildRouteUnavailableHTML(routeName, routePath, details) {
    return `
      <p><strong>Route Target:</strong> <code>${escapeHTML(routePath)}</code></p>
      <p><strong>Router Contract:</strong> ${hasAppRouter() ? "window.ParmarRouter detected" : "window.ParmarRouter not mounted in standalone Home"}</p>
      <p><strong>Integration Status:</strong> Unavailable in standalone Home view (integration pending).</p>
      <p>${escapeHTML(details)}</p>
      <p>No synthetic destination page was fabricated. Mount the PARMAR application router to activate <strong>${escapeHTML(routeName)}</strong>.</p>
    `;
  }

  const PANEL_DEFINITIONS = {
    readiness: {
      kicker: "TELEMETRY // SYSTEM READINESS",
      title: "System Status & Readiness",
      render: (state) => {
        const bridgeStatus = hasLiveBridge()
          ? hasBridgeVerifier()
            ? "Loaded (verifyTelemetry available)"
            : "Loaded (verifyTelemetry missing — telemetry cannot be authenticated)"
          : "Absent (parmar-bridge.js not loaded)";
        if (!state || !state.health) {
          return `
            <p><strong>1. Bridge Client:</strong> ${bridgeStatus}</p>
            <p><strong>2. Backend Health:</strong> Unverified (no bridge-authenticated telemetry received)</p>
            <p><strong>3. Module Connectivity:</strong> Unverified</p>
            <p><strong>4. Governance Enforcement:</strong> Governance Enforcement Unverified</p>
          `;
        }
        const mods = state.health.connectivity || {};
        const rows = Object.entries(mods)
          .map(([k, ok]) => `<li><code>${escapeHTML(k)}</code>: <strong>${ok ? "Reported Loaded" : "Not Loaded"}</strong></li>`)
          .join("");
        const govEnforced = isGovernanceEnforcementVerified(state);
        return `
          <p><strong>1. Bridge Client:</strong> ${bridgeStatus}</p>
          <p><strong>2. Backend Health:</strong> Online (bridge-authenticated)</p>
          <p><strong>3. Governance Enforcement:</strong> ${govEnforced ? "Verified Attested" : "Governance Enforcement Unverified"}</p>
          <p><strong>4. Module Connectivity:</strong></p>
          <ul>${rows}</ul>
        `;
      },
    },
    oversight: {
      kicker: "GOVERNANCE // HUMAN AUTHORITY",
      title: "Human Oversight & Approvals",
      render: (state) => {
        const pending = state?.oversight?.pending_approvals || [];
        const govEnforced = isGovernanceEnforcementVerified(state);
        if (!pending.length) {
          return `
            <p><strong>Configured Policy:</strong> Human authority above AI authority; consequential external actions require explicit approval.</p>
            <p><strong>Governance Enforcement:</strong> ${
              govEnforced
                ? "Verified attested by bridge-authenticated backend telemetry."
                : "Governance Enforcement Unverified (authenticated backend attestation not confirmed)."
            }</p>
            <p><strong>Pending Approvals:</strong> 0 items awaiting decision${state ? "" : " (backend health unverified)"}.</p>
          `;
        }
        return pending
          .map((item) => {
            const id = escapeHTML(item.id);
            const mode = escapeHTML(String(item.mode || "auto").toUpperCase());
            const cmd = escapeHTML(item.command || "");
            return `
              <div style="border:1px solid rgba(168,192,180,0.2);padding:10px;border-radius:8px;margin-bottom:8px;">
                <div><strong>${mode}</strong> &middot; ${cmd}</div>
                <div style="margin-top:8px;display:flex;gap:8px;">
                  <button type="button" class="bo-modal-action-btn" data-approval-id="${id}" data-approval-decision="approve">Approve</button>
                  <button type="button" class="bo-modal-action-btn" data-approval-id="${id}" data-approval-decision="reject">Reject</button>
                </div>
              </div>`;
          })
          .join("");
      },
    },
    security: {
      kicker: "SECURITY // INTEGRITY & GOVERNANCE",
      title: "System Integrity & Governance Status",
      render: (state) => {
        const enforced = isGovernanceEnforcementVerified(state);
        return `
          <p><strong>Governance architecture:</strong> policy baseline represented in this UI.</p>
          <p><strong>Governance enforcement status:</strong> ${
            enforced
              ? "Verified active via bridge-authenticated backend attestation."
              : "Governance Enforcement Unverified (requires ParmarBridge.verifyTelemetry authentication and governance attestation)."
          }</p>
          <p><strong>External actions:</strong> require explicit human authorization.</p>
        `;
      },
    },
    connectivity: {
      kicker: "NETWORK // ENDPOINT STATUS",
      title: "Service & Provider Connectivity",
      render: (state) => {
        const providerVerified = isProviderPolicyVerified(state);
        const uploadState = isUploadEndpointVerified()
          ? "Verified by authenticated backend telemetry"
          : "Unverified / Blocked (backend upload endpoint not confirmed by authenticated telemetry)";
        return `
          <p><strong>Bridge Client:</strong> ${hasLiveBridge() ? "Loaded" : "Absent"}</p>
          <p><strong>Telemetry Verifier:</strong> ${hasBridgeVerifier() ? "Present" : "Absent"}</p>
          <p><strong>Backend Health:</strong> ${state ? "Online (bridge-authenticated)" : "Unverified"}</p>
          <p><strong>App Router:</strong> ${hasAppRouter() ? "window.ParmarRouter loaded" : "window.ParmarRouter missing"}</p>
          <p><strong>Upload Endpoint Status:</strong> ${uploadState}</p>
          <p><strong>Configured AI Provider Policy:</strong> Gemini-only (GEM-01 through GEM-06), ₹0-first, approval-gated before live calls.</p>
          <p><strong>Provider Policy Enforcement:</strong> ${
            providerVerified
              ? "Confirmed by bridge-authenticated backend attestation."
              : "Unverified (configured policy only; runtime enforcement not attested by backend)."
          }</p>
        `;
      },
    },
    vokki: {
      kicker: "DIGITAL HUMAN ECOSYSTEM // HYBRID SYSTEM",
      title: "VOKKI Stage — Integration Status",
      render: () => `
        <p><strong>3D Character Runtime:</strong> Not mounted in standalone Home (integration pending).</p>
        <p><strong>Architecture Target:</strong> Hybrid System preserving full-body humanoid rigging (head-to-toe) with waist-up framing in desktop VOKKI view, while leaving approved mobile VOKKI behavior untouched.</p>
        <ul>
          <li><strong>RIVEN:</strong> Character slot registered (verify <code>PARMAR/interface/static/assets/voki/riven/RIVEN.glb</code> in repository).</li>
          <li><strong>NYRA:</strong> Character slot registered (asset status unverified in standalone view).</li>
          <li><strong>ALTHEA:</strong> Character slot registered (asset status unverified in standalone view).</li>
        </ul>
      `,
    },
    aether: {
      kicker: "BROWSER // PARMAR AETHER",
      title: "AETHER Browser Environment",
      render: () =>
        buildRouteUnavailableHTML(
          "AETHER",
          "/aether",
          "Desktop Electron and Android offline-oriented browser runtimes are separate modules not mounted inside standalone Home."
        ),
    },
    workspace: {
      kicker: "SESSION // INTELLIGENCE SCOPE",
      title: "Workspace & Operational Mode",
      render: () => `
        <p><strong>Active Mode:</strong> ${escapeHTML(currentMode.toUpperCase())}</p>
        <p><strong>Composer Limit:</strong> Hard 10,000-word ceiling enforced on input and submission.</p>
        <p><strong>Local Staged Files:</strong> ${attachedFiles.length} file(s) staged in browser memory only (upload endpoint status: ${isUploadEndpointVerified() ? "verified" : "unverified"}).</p>
      `,
    },
    notifications: {
      kicker: "ALERTS // AUDIT & NOTIFICATIONS",
      title: "Notifications & Audit Trail",
      render: (state) => {
        const logs = state?.oversight?.recent_activity || [];
        if (!logs.length) {
          return "<p>No verified runtime audit events recorded in this session.</p>";
        }
        return `<ul>${logs
          .map((l) => `<li><code>${escapeHTML(l.source)}</code>: ${escapeHTML(l.detail)}</li>`)
          .join("")}</ul>`;
      },
    },
    profile: {
      kicker: "OPERATOR // AUTHORITY",
      title: "Operator Session",
      render: () => `
        <p><strong>Role:</strong> Project Owner / Human Oversight Authority</p>
        <p><strong>Configured Budget Policy:</strong> ₹0-first / Open-source preferred (UI policy baseline)</p>
      `,
    },
    chats: {
      kicker: "ROUTE // CHATS",
      title: "Chats Workspace",
      render: () =>
        buildRouteUnavailableHTML(
          "Chats",
          "/chats",
          "The dedicated Chats view (GEM-01–06 model selector, session history, and deep-teal message thread) is not mounted in standalone Home."
        ),
    },
    marketplace: {
      kicker: "ROUTE // MARKETPLACE",
      title: "PARMAR Marketplace",
      render: () =>
        buildRouteUnavailableHTML(
          "Marketplace",
          "/marketplace",
          "The Marketplace catalog is not connected in standalone Home. All external tools require explicit human authorization."
        ),
    },
    settings: {
      kicker: "SYSTEM // SETTINGS",
      title: "PARMAR Settings",
      render: () =>
        buildRouteUnavailableHTML(
          "Settings",
          "/settings",
          "The dedicated PARMAR Settings module is separate from Customize and is not mounted in standalone Home. No unverified settings panels are simulated here."
        ),
    },
    logout: {
      kicker: "SESSION // LOGOUT",
      title: "Operator Session Termination",
      render: () => `
        <p><strong>Auth Session:</strong> No server authentication session is active in standalone Home.</p>
        <p>You can clear local composer text and staged files below.</p>
        <button type="button" class="bo-modal-action-btn" id="confirm-local-clear-btn">Clear Local Session State</button>
      `,
    },
  };

  function openModal(panelKey, routePath) {
    const backdrop = document.getElementById("bo-modal-backdrop");
    const titleEl = document.getElementById("bo-modal-title");
    const kickerEl = document.getElementById("bo-modal-kicker");
    const bodyEl = document.getElementById("bo-modal-body");
    const closeBtn = document.getElementById("bo-modal-close");
    if (!backdrop || !titleEl || !bodyEl) return;

    lastFocusedElement = document.activeElement;

    const def = PANEL_DEFINITIONS[panelKey] || {
      kicker: "PARMAR // INTEGRATION PENDING",
      title: panelKey.replace(/-/g, " ").toUpperCase(),
      render: () =>
        buildRouteUnavailableHTML(
          panelKey.replace(/-/g, " "),
          routePath || `/${panelKey}`,
          "This Customize entrypoint is not mounted in standalone Home. Connect the corresponding PARMAR module to enable live controls."
        ),
    };

    if (kickerEl) kickerEl.textContent = def.kicker;
    titleEl.textContent = def.title;
    bodyEl.innerHTML = def.render(verifiedBackendState);
    backdrop.hidden = false;
    if (closeBtn) closeBtn.focus();
  }

  function closeModal() {
    const backdrop = document.getElementById("bo-modal-backdrop");
    if (!backdrop || backdrop.hidden) return;
    backdrop.hidden = true;
    if (lastFocusedElement && typeof lastFocusedElement.focus === "function") {
      lastFocusedElement.focus();
    }
  }

  function setDrawerOpen(open) {
    const drawer = document.getElementById("bo-drawer");
    const toggle = document.getElementById("drawer-toggle");
    if (!drawer) return;
    drawer.classList.toggle("is-open", open);
    drawer.setAttribute("aria-hidden", String(!open));
    if (toggle) toggle.setAttribute("aria-expanded", String(open));
  }

  function setMode(mode) {
    if (!MODE_METADATA[mode]) return;
    currentMode = mode;
    document.body.setAttribute("data-mode", mode);

    const meta = MODE_METADATA[mode];
    const label = document.getElementById("active-mode-label");
    const brief = document.getElementById("mode-brief-text");
    const scopeDetail = document.getElementById("val-scope-detail");

    if (label) label.textContent = meta.label;
    if (brief) brief.textContent = meta.brief;
    if (scopeDetail) scopeDetail.textContent = meta.scopeDetail;

    document.querySelectorAll("[data-set-mode]").forEach((btn) => {
      const active = btn.getAttribute("data-set-mode") === mode;
      btn.classList.toggle("is-active", active);
      if (btn.hasAttribute("aria-selected")) {
        btn.setAttribute("aria-selected", String(active));
      }
    });
  }

  function renderAttachments() {
    const bar = document.getElementById("bo-attachments-bar");
    if (!bar) return;
    if (!attachedFiles.length) {
      bar.innerHTML = "";
      bar.hidden = true;
      return;
    }
    bar.hidden = false;
    const statusTag = isUploadEndpointVerified()
      ? "Upload endpoint verified"
      : "Local only — upload unverified/blocked";
    bar.innerHTML = attachedFiles
      .map(
        (file, idx) => `
        <span class="bo-file-chip">
          <span>📎 ${escapeHTML(file.name)} (${escapeHTML(formatBytes(file.size))} &middot; ${escapeHTML(statusTag)})</span>
          <button type="button" data-remove-file="${idx}" aria-label="Remove ${escapeHTML(file.name)}">✕</button>
        </span>`
      )
      .join("");
  }

  function syncComposerState() {
    const input = document.getElementById("parmar-command-input");
    const wordDisplay = document.getElementById("word-count-display");
    const clearBtn = document.getElementById("clear-composer-btn");
    const sendBtn = document.getElementById("btn-send");
    if (!input) return;

    let words = tokenizeWords(input.value);
    if (words.length > MAX_WORDS) {
      input.value = truncateToMaxWords(input.value, MAX_WORDS);
      words = tokenizeWords(input.value);
      setFeedback(`Input capped at the ${MAX_WORDS.toLocaleString()}-word limit.`, "warn");
    }

    const count = words.length;
    if (wordDisplay) {
      wordDisplay.textContent = `${count.toLocaleString()} / ${MAX_WORDS.toLocaleString()} words`;
      wordDisplay.classList.toggle("is-near", count >= 9000 && count < MAX_WORDS);
      wordDisplay.classList.toggle("is-over", count >= MAX_WORDS);
    }

    const hasContent = count > 0 || attachedFiles.length > 0;
    if (clearBtn) clearBtn.hidden = !hasContent;
    if (sendBtn) sendBtn.disabled = !hasContent || count > MAX_WORDS;

    input.style.height = "auto";
    input.style.height = Math.min(input.scrollHeight, 140) + "px";
  }

  function clearComposer() {
    const input = document.getElementById("parmar-command-input");
    const fileInput = document.getElementById("parmar-file-input");
    attachedFiles = [];
    if (fileInput) fileInput.value = "";
    if (input) input.value = "";
    renderAttachments();
    syncComposerState();
    setFeedback("", "");
  }

  function setupBrandAssetChecks() {
    document.querySelectorAll('img[src="parmar-emblem.png"]').forEach((img) => {
      img.addEventListener("error", () => {
        img.classList.add("is-missing");
        img.alt = "MISSING: parmar-emblem.png";
        if (!missingEmblemReported) {
          missingEmblemReported = true;
          console.warn("[PARMAR] Official asset missing at relative path: parmar-emblem.png");
        }
      });
    });
  }

  function setupSpeechRecognition() {
    const micBtn = document.getElementById("btn-mic");
    const input = document.getElementById("parmar-command-input");
    if (!micBtn) return;

    const SpeechRecognitionAPI = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRecognitionAPI) {
      micBtn.title = "Speech recognition unavailable in this browser";
      micBtn.addEventListener("click", () => {
        setFeedback("Browser speech recognition is not supported on this device/browser.", "warn");
      });
      return;
    }

    recognition = new SpeechRecognitionAPI();
    recognition.continuous = false;
    recognition.interimResults = false;
    recognition.lang = document.documentElement.lang || "en-US";

    recognition.onstart = () => {
      isRecording = true;
      micBtn.classList.add("is-recording");
      micBtn.setAttribute("aria-pressed", "true");
      setFeedback("Listening for voice input...", "");
    };

    recognition.onresult = (event) => {
      const transcript = Array.from(event.results)
        .map((r) => r[0]?.transcript || "")
        .join(" ")
        .trim();
      if (transcript && input) {
        const spacer = input.value && !/\s$/.test(input.value) ? " " : "";
        input.value = input.value + spacer + transcript;
        syncComposerState();
        setFeedback("Voice transcript inserted.", "");
      }
    };

    recognition.onerror = (event) => {
      setFeedback(`Voice input stopped (${event.error || "unavailable"}).`, "warn");
    };

    recognition.onend = () => {
      isRecording = false;
      micBtn.classList.remove("is-recording");
      micBtn.setAttribute("aria-pressed", "false");
    };

    micBtn.addEventListener("click", () => {
      if (isRecording) {
        recognition.stop();
      } else {
        try {
          recognition.start();
        } catch (err) {
          setFeedback("Unable to start microphone capture.", "warn");
        }
      }
    });
  }

  function validateAndStageFiles(fileList) {
    const rejected = [];
    for (const file of fileList) {
      if (attachedFiles.length >= MAX_STAGED_FILES) {
        rejected.push(`${file.name} (max ${MAX_STAGED_FILES} files reached)`);
        continue;
      }
      if (file.size === 0) {
        rejected.push(`${file.name} (empty 0-byte file)`);
        continue;
      }
      if (file.size > MAX_FILE_BYTES) {
        rejected.push(`${file.name} (exceeds 10 MB limit)`);
        continue;
      }
      attachedFiles.push(file);
    }

    renderAttachments();
    syncComposerState();

    if (rejected.length) {
      setFeedback(`Rejected: ${rejected.join(", ")}.`, "error");
      return;
    }

    if (attachedFiles.length) {
      if (!isUploadEndpointVerified()) {
        setFeedback(
          `${attachedFiles.length} file(s) staged locally. Upload endpoint is unverified/unavailable; commands with attachments are blocked.`,
          "warn"
        );
      } else {
        setFeedback(`${attachedFiles.length} file(s) staged for verified binary upload.`, "");
      }
    }
  }

  async function handleCommandSubmit(e) {
    if (e) e.preventDefault();
    const input = document.getElementById("parmar-command-input");
    const sendBtn = document.getElementById("btn-send");
    if (!input) return;

    const rawText = input.value.trim();
    const words = tokenizeWords(rawText);

    if (!rawText && !attachedFiles.length) {
      setFeedback("Enter a command or stage a file before sending.", "warn");
      return;
    }

    if (words.length > MAX_WORDS) {
      setFeedback(`Command exceeds ${MAX_WORDS.toLocaleString()}-word maximum.`, "error");
      return;
    }

    // Block commands containing attachments unless the documented backend upload contract is verified
    if (attachedFiles.length > 0 && !isUploadEndpointVerified()) {
      setFeedback("File uploads are unverified/unavailable: command with attachments blocked.", "error");
      showNoticeStrip(
        "UPLOAD UNVERIFIED // COMMAND WITH ATTACHMENTS BLOCKED",
        `${attachedFiles.length} file(s) are staged in your browser only. Because no backend-verified file upload contract is active, actual file contents were NOT transferred and the command was blocked.`,
        true
      );
      return;
    }

    if (!hasLiveBridge()) {
      setFeedback("Backend bridge (parmar-bridge.js) is absent. Command was not dispatched.", "warn");
      showNoticeStrip(
        "BACKEND BRIDGE ABSENT // NOT DISPATCHED",
        `Validated locally in ${currentMode.toUpperCase()} mode (${words.length} words).
No backend service or parmar-bridge.js is connected, so no AI request or external action was executed.`,
        true
      );
      return;
    }

    if (sendBtn) sendBtn.disabled = true;
    input.disabled = true;
    setFeedback("Dispatching command to PARMAR bridge...", "");

    const requireCorrelation = isCorrelationRequired();
    const requestId = requireCorrelation
      ? `req_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`
      : null;
    lastPendingRequestId = requestId;

    try {
      let uploadedRefs = [];
      if (attachedFiles.length > 0) {
        const stagedSnapshot = attachedFiles.slice();
        const uploadResult = await window.ParmarBridge.uploadFiles(stagedSnapshot);
        const refCheck = validateUploadedReferences(uploadResult, stagedSnapshot);
        if (!refCheck.valid) {
          throw new Error(refCheck.error);
        }
        if (typeof window.ParmarBridge.verifyUploadResponse === "function") {
          const authOk = window.ParmarBridge.verifyUploadResponse(uploadResult) === true;
          if (!authOk) {
            throw new Error("Upload response failed bridge authenticity verification. Command aborted.");
          }
        }
        uploadedRefs = refCheck.refs;
      }

      const sendOptions = {
        mode: currentMode,
        context: uploadedRefs.length ? { attachments: uploadedRefs } : {},
      };
      if (requestId) {
        sendOptions.request_id = requestId;
      }

      const rawResponse = await window.ParmarBridge.sendCommand(rawText, sendOptions);
      const verdict = validateCommandResponse(rawResponse, requestId, requireCorrelation);
      if (!verdict.ok) {
        setFeedback(`Dispatch rejected: ${verdict.error}`, "error");
        showNoticeStrip("COMMAND REJECTED OR UNVERIFIED", verdict.error, true);
        return;
      }

      lastPendingRequestId = null;
      clearComposer();
      setFeedback(`Command accepted (${verdict.status}).`, "");
      showNoticeStrip(`PARMAR BRIDGE // ${verdict.status.toUpperCase()}`, verdict.reply, false);
    } catch (err) {
      const msg = err && err.message ? err.message : "Backend request failed.";
      setFeedback(`Dispatch failed: ${msg}`, "error");
      showNoticeStrip("BRIDGE DISPATCH ERROR", msg, true);
    } finally {
      input.disabled = false;
      syncComposerState();
      input.focus();
    }
  }

  document.addEventListener("DOMContentLoaded", () => {
    if (listenersBound) return;
    listenersBound = true;

    const form = document.getElementById("parmar-composer-form");
    const input = document.getElementById("parmar-command-input");
    const clearBtn = document.getElementById("clear-composer-btn");
    const plusBtn = document.getElementById("btn-plus");
    const fileInput = document.getElementById("parmar-file-input");
    const attachmentsBar = document.getElementById("bo-attachments-bar");
    const drawerToggle = document.getElementById("drawer-toggle");
    const drawerClose = document.getElementById("drawer-close");
    const modalBody = document.getElementById("bo-modal-body");
    const outputStrip = document.getElementById("bo-output-strip");
    const outputClose = document.getElementById("bo-output-close");

    setupBrandAssetChecks();
    setupSpeechRecognition();
    setMode("presence");
    syncComposerState();
    syncSystemStatusUI();

    // Drawer controls
    if (drawerToggle) {
      drawerToggle.addEventListener("click", () => {
        const drawer = document.getElementById("bo-drawer");
        setDrawerOpen(!drawer || !drawer.classList.contains("is-open"));
      });
    }
    if (drawerClose) {
      drawerClose.addEventListener("click", () => setDrawerOpen(false));
    }

    // Operational Mode switching
    document.querySelectorAll("[data-set-mode]").forEach((btn) => {
      btn.addEventListener("click", () => {
        setMode(btn.getAttribute("data-set-mode"));
      });
    });

    // Detail panels & Customize/Settings routes
    document.querySelectorAll("[data-panel]").forEach((el) => {
      const activate = () => {
        const panelKey = el.getAttribute("data-panel");
        const route = el.getAttribute("data-route");
        setDrawerOpen(false);
        if (hasAppRouter() && route) {
          window.ParmarRouter.navigate(route);
          return;
        }
        openModal(panelKey, route);
      };
      el.addEventListener("click", activate);
      el.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          activate();
        }
      });
    });

    // Primary navigation behavior
    document.querySelectorAll("[data-nav]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        const target = btn.getAttribute("data-nav");
        const route = btn.getAttribute("data-route");
        if (target === "home") {
          e.preventDefault();
          setDrawerOpen(false);
          closeModal();
          document.querySelectorAll(".bo-nav-pill").forEach((p) => {
            const isHome = p.getAttribute("data-nav") === "home";
            p.classList.toggle("is-active", isHome);
            if (isHome) p.setAttribute("aria-current", "page");
            else p.removeAttribute("aria-current");
          });
          window.scrollTo({ top: 0, behavior: "smooth" });
          return;
        }

        setDrawerOpen(false);
        if (hasAppRouter() && route) {
          window.ParmarRouter.navigate(route);
          return;
        }
        openModal(target, route);
      });
    });

    // Composer input, Enter/Shift+Enter, Clear
    if (input) {
      input.addEventListener("input", syncComposerState);
      input.addEventListener("keydown", (e) => {
        if (e.key === "Enter" && !e.shiftKey) {
          e.preventDefault();
          handleCommandSubmit(e);
        }
      });
    }

    if (form) {
      form.addEventListener("submit", handleCommandSubmit);
    }

    if (clearBtn) {
      clearBtn.addEventListener("click", () => {
        clearComposer();
        if (input) input.focus();
      });
    }

    // Plus button -> validated local file staging
    if (plusBtn && fileInput) {
      plusBtn.addEventListener("click", () => fileInput.click());
      fileInput.addEventListener("change", () => {
        const selected = Array.from(fileInput.files || []);
        if (selected.length) {
          validateAndStageFiles(selected);
        }
        fileInput.value = "";
      });
    }

    // Remove staged attachment chip
    if (attachmentsBar) {
      attachmentsBar.addEventListener("click", (e) => {
        const removeBtn = e.target.closest("[data-remove-file]");
        if (!removeBtn) return;
        const idx = Number(removeBtn.getAttribute("data-remove-file"));
        if (!Number.isNaN(idx)) {
          attachedFiles.splice(idx, 1);
          renderAttachments();
          syncComposerState();
          if (!attachedFiles.length) setFeedback("", "");
        }
      });
    }

    // Quick Action: New Chat (separate from primary nav)
    document.querySelectorAll('[data-action="new-chat"]').forEach((btn) => {
      btn.addEventListener("click", () => {
        const route = btn.getAttribute("data-route");
        if (hasAppRouter() && route) {
          window.ParmarRouter.navigate(route);
          return;
        }
        clearComposer();
        if (outputStrip) outputStrip.hidden = true;
        if (input) input.focus();
      });
    });

    // Modal delegated actions (approval buttons & local clear)
    if (modalBody) {
      modalBody.addEventListener("click", async (e) => {
        const localClear = e.target.closest("#confirm-local-clear-btn");
        if (localClear) {
          clearComposer();
          if (outputStrip) outputStrip.hidden = true;
          closeModal();
          setFeedback("Local composer state cleared.", "");
          return;
        }

        const approvalBtn = e.target.closest("[data-approval-id]");
        if (approvalBtn && window.ParmarBridge && typeof window.ParmarBridge.resolveApproval === "function") {
          const id = approvalBtn.getAttribute("data-approval-id");
          const decision = approvalBtn.getAttribute("data-approval-decision");
          approvalBtn.disabled = true;
          try {
            const res = await window.ParmarBridge.resolveApproval(id, decision);
            if (!res || res.ok === false || res.status === "error") {
              throw new Error(res?.error || "Approval decision was not confirmed by backend.");
            }
            openModal("oversight");
          } catch (err) {
            approvalBtn.disabled = false;
            setFeedback(err?.message || "Approval action failed.", "error");
          }
        }
      });
    }

    // Modal & notice dismissal
    document.getElementById("bo-modal-close")?.addEventListener("click", closeModal);
    document.getElementById("bo-modal-backdrop")?.addEventListener("click", (e) => {
      if (e.target.id === "bo-modal-backdrop") closeModal();
    });
    outputClose?.addEventListener("click", () => {
      if (outputStrip) outputStrip.hidden = true;
    });

    // Global keyboard shortcuts: Ctrl/Cmd + K and Escape
    document.addEventListener("keydown", (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        input?.focus();
      } else if (e.key === "Escape") {
        closeModal();
        setDrawerOpen(false);
      }
    });

    // Bridge-authenticated telemetry validation on parmar:panels-updated
    window.addEventListener("parmar:panels-updated", (e) => {
      const check = validatePanelsTelemetry(e.detail);
      if (!check.valid) {
        verifiedBackendState = null;
        syncSystemStatusUI();
        renderAttachments();
        console.warn("[PARMAR] Rejected unauthenticated panels telemetry:", check.reason);
        return;
      }
      verifiedBackendState = e.detail;
      syncSystemStatusUI();
      renderAttachments();
    });

    // Strict validation on external parmar:command-result events
    window.addEventListener("parmar:command-result", (e) => {
      const verdict = validateCommandResponse(e.detail, lastPendingRequestId, isCorrelationRequired());
      if (!verdict.ok) {
        showNoticeStrip("COMMAND REJECTED OR UNVERIFIED", verdict.error, true);
        return;
      }
      lastPendingRequestId = null;
      showNoticeStrip(`PARMAR BRIDGE // ${verdict.status.toUpperCase()}`, verdict.reply, false);
    });
  });

  // Expose pure validators for automated unit testing without altering runtime contracts
  window.__PARMAR_HOME_TEST_HOOKS__ = {
    validatePanelsTelemetry,
    isGovernanceEnforcementVerified,
    validateCommandResponse,
    validateUploadedReferences,
    truncateToMaxWords,
    tokenizeWords,
  };
})();
