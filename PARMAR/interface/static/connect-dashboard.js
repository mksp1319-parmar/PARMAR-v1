(() => {
  'use strict';
  const byId = (id) => document.getElementById(id);
  const ui = {
    create: byId('connect-create-invitation'), ttl: byId('connect-invite-ttl'),
    result: byId('connect-invite-result'), url: byId('connect-invite-url'),
    expiry: byId('connect-invite-expiry'), copy: byId('connect-copy-invitation'),
    revoke: byId('connect-revoke-invitation'), feedback: byId('connect-invite-feedback'),
    refresh: byId('connect-refresh-requests'), inbox: byId('connect-inbox-state'),
    list: byId('connect-request-list'),
    consentRefresh: byId('connect-refresh-consents'),
    consentState: byId('connect-consent-state'),
    consentList: byId('connect-consent-list'),
    revocationRefresh: byId('connect-refresh-revocations'),
    revocationState: byId('connect-revocation-history-state'),
    revocationList: byId('connect-revocation-history-list'),
  };
  if (!ui.create || !ui.inbox || !ui.list) return;
  let csrfToken = null, invitationId = null, busy = false;

  function feedback(message, tone) {
    ui.feedback.textContent = message;
    if (tone) ui.feedback.dataset.tone = tone;
    else delete ui.feedback.dataset.tone;
  }

  async function responseJson(response) {
    const type = response.headers.get('content-type') || '';
    if (!type.toLowerCase().includes('application/json')) {
      throw new Error(response.status === 401
        ? 'Sign in with an approved PARMAR account to use CONNECT.'
        : 'PARMAR returned an unexpected response (' + response.status + ').');
    }
    const data = await response.json();
    if (!response.ok) {
      throw new Error(typeof data.message === 'string' ? data.message
        : typeof data.error === 'string' ? data.error : 'Request failed (' + response.status + ').');
    }
    return data;
  }

  async function loadSession() {
    const response = await fetch('/api/session', {
      method: 'GET', credentials: 'same-origin', cache: 'no-store',
      headers: { Accept: 'application/json' },
    });
    const data = await responseJson(response);
    if (data.authenticated !== true || typeof data.csrf_token !== 'string') {
      csrfToken = null;
      throw new Error('Sign in with a trusted PARMAR account to manage connections.');
    }
    csrfToken = data.csrf_token;
  }

  async function api(path, options) {
    options = options || {};
    if (!csrfToken) await loadSession();
    const method = String(options.method || 'GET').toUpperCase();
    const headers = { Accept: 'application/json', ...(options.headers || {}) };
    if (!['GET', 'HEAD', 'OPTIONS'].includes(method)) {
      headers['Content-Type'] = 'application/json';
      headers['X-CSRF-Token'] = csrfToken;
    }
    const response = await fetch(path, {
      ...options, method, headers, credentials: 'same-origin',
      cache: 'no-store', redirect: 'error',
    });
    return responseJson(response);
  }

  function setBusy(value) {
    busy = value;
    ui.create.disabled = value || Boolean(invitationId);
    ui.refresh.disabled = value;
    if (ui.consentRefresh) ui.consentRefresh.disabled = value;
    if (ui.revocationRefresh) ui.revocationRefresh.disabled = value;
    ui.copy.disabled = value;
    ui.revoke.disabled = value;
  }

  function renderInboxState(title, detail) {
    ui.list.replaceChildren();
    ui.inbox.replaceChildren();
    const mark = document.createElement('span');
    mark.className = 'connect-inbox-mark';
    mark.setAttribute('aria-hidden', 'true');
    mark.textContent = '—';
    const heading = document.createElement('strong');
    heading.textContent = title;
    const description = document.createElement('p');
    description.textContent = detail;
    ui.inbox.append(mark, heading, description);
  }

  function renderRequests(records) {
    ui.list.replaceChildren();
    if (!records.length) {
      renderInboxState('No pending connection requests',
        'Your inbox is clear. Requests appear only after a compatible client completes verified invitation redemption.');
      return;
    }
    ui.inbox.replaceChildren();
    const count = document.createElement('strong');
    count.textContent = records.length + ' pending request' + (records.length === 1 ? '' : 's');
    const note = document.createElement('p');
    note.textContent = 'Review the client identity and requested scopes before granting access.';
    ui.inbox.append(count, note);

    for (const record of records) {
      const card = document.createElement('article');
      card.className = 'connect-request-card';
      const top = document.createElement('div');
      top.className = 'connect-request-top';
      const identity = document.createElement('div');
      const name = document.createElement('strong');
      name.textContent = typeof record.client?.name === 'string' ? record.client.name : 'Unidentified client';
      const clientId = document.createElement('small');
      clientId.textContent = typeof record.client?.id === 'string' ? record.client.id : 'Client identity unavailable';
      identity.append(name, document.createElement('br'), clientId);
      const state = document.createElement('small');
      state.textContent = 'PENDING';
      top.append(identity, state);

      const scopeGroup = document.createElement('div');
      scopeGroup.className = 'connect-request-scopes';
      const scopes = Array.isArray(record.requested_scopes)
        ? record.requested_scopes.filter((scope) => typeof scope === 'string') : [];
      for (const scope of scopes) {
        const chip = document.createElement('span');
        chip.textContent = scope;
        scopeGroup.append(chip);
      }
      const actions = document.createElement('div');
      actions.className = 'connect-request-actions';
      const accept = document.createElement('button');
      accept.type = 'button'; accept.dataset.decision = 'accept';
      accept.textContent = 'Approve selected permissions';
      const reject = document.createElement('button');
      reject.type = 'button'; reject.dataset.decision = 'reject';
      reject.textContent = 'Reject';
      actions.append(accept, reject);
      accept.addEventListener('click', () => { void decide(record, 'accept', scopes); });
      reject.addEventListener('click', () => { void decide(record, 'reject', []); });
      card.append(top, scopeGroup, actions);
      ui.list.append(card);
    }
  }

  async function refreshRequests() {
    if (busy) return;
    setBusy(true);
    renderInboxState('Loading connection requests', 'Checking the authenticated owner inbox.');
    try {
      const data = await api('/api/connect/requests');
      renderRequests(Array.isArray(data.requests) ? data.requests : []);
      const consentData = await api('/api/connect/consents');
      renderConsents(Array.isArray(consentData.consents) ? consentData.consents : []);
    } catch (error) {
      csrfToken = null;
      renderInboxState('Inbox unavailable', error.message || 'Could not load connection requests.');
    } finally {
      setBusy(false);
    }
  }

  function renderConsents(records) {
    if (!ui.consentList || !ui.consentState) return;
    ui.consentList.replaceChildren();
    ui.consentState.replaceChildren();
    const mark = document.createElement('span');
    mark.className = 'connect-inbox-mark';
    mark.setAttribute('aria-hidden', 'true');
    mark.textContent = records.length ? '✓' : '—';
    const heading = document.createElement('strong');
    heading.textContent = records.length
      ? records.length + ' active approved connection' + (records.length === 1 ? '' : 's')
      : 'No active approved connections';
    const detail = document.createElement('p');
    detail.textContent = records.length
      ? 'Revoking a consent immediately invalidates its authorization codes and access/refresh tokens.'
      : 'Approved clients will appear here. Revoked consents are excluded.';
    ui.consentState.append(mark, heading, detail);
    for (const record of records) {
      const card = document.createElement('article');
      card.className = 'connect-request-card';
      const top = document.createElement('div');
      top.className = 'connect-request-top';
      const identity = document.createElement('div');
      const name = document.createElement('strong');
      name.textContent = typeof record.client?.name === 'string' ? record.client.name : 'Unidentified client';
      const clientId = document.createElement('small');
      clientId.textContent = typeof record.client?.id === 'string' ? record.client.id : 'Client identity unavailable';
      identity.append(name, document.createElement('br'), clientId);
      const state = document.createElement('small');
      state.textContent = 'APPROVED';
      top.append(identity, state);
      const scopeGroup = document.createElement('div');
      scopeGroup.className = 'connect-request-scopes';
      const scopes = Array.isArray(record.approved_scopes)
        ? record.approved_scopes.filter((scope) => typeof scope === 'string') : [];
      for (const scope of scopes) {
        const chip = document.createElement('span');
        chip.textContent = scope;
        scopeGroup.append(chip);
      }
      const actions = document.createElement('div');
      actions.className = 'connect-request-actions';
      const revoke = document.createElement('button');
      revoke.type = 'button';
      revoke.textContent = 'Revoke access';
      revoke.addEventListener('click', () => { void revokeConsent(record); });
      actions.append(revoke);
      card.append(top, scopeGroup, actions);
      ui.consentList.append(card);
    }
  }

  async function refreshConsents() {
    if (!ui.consentList || busy) return;
    setBusy(true);
    ui.consentState.textContent = 'Loading approved connections…';
    try {
      const data = await api('/api/connect/consents');
      renderConsents(Array.isArray(data.consents) ? data.consents : []);
      const audit = await api('/api/connect/consent-revocations');
      renderRevocationHistory(Array.isArray(audit.revocations) ? audit.revocations : []);
    } catch (error) {
      csrfToken = null;
      ui.consentState.textContent = error.message || 'Approved connections are unavailable.';
    } finally {
      setBusy(false);
    }
  }

  function renderRevocationHistory(records) {
    if (!ui.revocationList || !ui.revocationState) return;
    ui.revocationList.replaceChildren();
    ui.revocationState.replaceChildren();
    const mark = document.createElement('span');
    mark.className = 'connect-inbox-mark';
    mark.setAttribute('aria-hidden', 'true');
    mark.textContent = records.length ? '↺' : '—';
    const heading = document.createElement('strong');
    heading.textContent = records.length
      ? records.length + ' consent revocation event' + (records.length === 1 ? '' : 's')
      : 'No consent revocations recorded';
    const detail = document.createElement('p');
    detail.textContent = 'The local audit chain is verified before events are displayed.';
    ui.revocationState.append(mark, heading, detail);
    for (const record of records) {
      const card = document.createElement('article');
      card.className = 'connect-request-card';
      const top = document.createElement('div');
      top.className = 'connect-request-top';
      const identity = document.createElement('div');
      const name = document.createElement('strong');
      name.textContent = typeof record.client_id === 'string' ? record.client_id : 'Unknown client';
      const requestId = document.createElement('small');
      requestId.textContent = 'Request: ' + String(record.request_id || 'unavailable');
      identity.append(name, document.createElement('br'), requestId);
      const state = document.createElement('small');
      state.textContent = 'REVOKED';
      top.append(identity, state);
      const reason = document.createElement('p');
      reason.textContent = 'Reason: ' + String(record.reason_code || 'unspecified');
      const timestamp = document.createElement('small');
      timestamp.textContent = 'Occurred: ' + String(record.occurred_at || 'unknown time');
      const scopes = document.createElement('p');
      scopes.textContent = 'Withdrawn scopes: ' + (
        Array.isArray(record.revoked_scopes) ? record.revoked_scopes.join(', ') : 'unavailable'
      );
      const digest = document.createElement('small');
      digest.textContent = 'Event SHA-256: ' + String(record.event_hash || 'unavailable');
      card.append(top, reason, timestamp, scopes, digest);
      ui.revocationList.append(card);
    }
  }

  async function refreshRevocationHistory() {
    if (!ui.revocationList || busy) return;
    setBusy(true);
    ui.revocationState.textContent = 'Verifying audit history…';
    try {
      const data = await api('/api/connect/consent-revocations');
      renderRevocationHistory(Array.isArray(data.revocations) ? data.revocations : []);
    } catch (error) {
      csrfToken = null;
      ui.revocationState.textContent = error.message || 'Revocation history is unavailable.';
    } finally {
      setBusy(false);
    }
  }

  async function revokeConsent(record) {
    if (busy || !record || typeof record.request_id !== 'string') return;
    if (!window.confirm('Revoke this client’s PARMAR access now? Its existing tokens will stop working.')) return;
    setBusy(true);
    try {
      await api('/api/connect/consents/' + encodeURIComponent(record.request_id) + '/revoke', {
        method: 'POST',
        body: JSON.stringify({ reason_code: 'owner_revoked' }),
      });
      feedback('Consent revoked. Existing authorization codes and tokens are invalidated.', 'success');
      const data = await api('/api/connect/consents');
      renderConsents(Array.isArray(data.consents) ? data.consents : []);
      const audit = await api('/api/connect/consent-revocations');
      renderRevocationHistory(Array.isArray(audit.revocations) ? audit.revocations : []);
    } catch (error) {
      csrfToken = null;
      ui.consentState.textContent = error.message || 'Consent could not be revoked.';
    } finally {
      setBusy(false);
    }
  }

  async function createInvitation() {
    if (busy) return;
    if (invitationId) {
      feedback('Revoke the current invitation before creating another one.', 'error');
      return;
    }
    setBusy(true);
    ui.result.hidden = true;
    feedback('Creating a one-time invitation…');
    try {
      const data = await api('/api/connect/invitations', {
        method: 'POST',
        body: JSON.stringify({ scopes: ['connect.tools.read'], ttl_seconds: Number(ui.ttl.value) }),
      });
      if (typeof data.url !== 'string' || typeof data.invitation_id !== 'string') {
        throw new Error('PARMAR did not return a valid invitation.');
      }
      invitationId = data.invitation_id;
      ui.url.value = data.url;
      ui.expiry.textContent = 'Expires ' + new Date(data.expires_at).toLocaleString() + ' · Single use · Read-only scope';
      ui.result.hidden = false;
      ui.revoke.hidden = false;
      feedback('Invitation created. Share it only with the intended compatible AI client.', 'success');
    } catch (error) {
      csrfToken = null;
      feedback(error.message || 'Invitation could not be created.', 'error');
    } finally {
      setBusy(false);
    }
  }

  async function revokeInvitation() {
    if (busy || !invitationId) return;
    setBusy(true);
    try {
      await api('/api/connect/invitations/' + encodeURIComponent(invitationId) + '/revoke', {
        method: 'POST', body: '{}',
      });
      invitationId = null;
      ui.result.hidden = true;
      ui.url.value = '';
      feedback('Invitation revoked. Its unused token can no longer be redeemed.', 'success');
    } catch (error) {
      csrfToken = null;
      feedback(error.message || 'Invitation could not be revoked.', 'error');
    } finally {
      setBusy(false);
    }
  }

  async function decide(record, decision, requestedScopes) {
    if (busy || !record || typeof record.request_id !== 'string') return;
    const permitted = decision === 'accept'
      ? requestedScopes.filter((scope) => scope === 'connect.tools.read') : [];
    if (decision === 'accept' && !permitted.length) {
      feedback('No currently supported permission is available to approve.', 'error');
      return;
    }
    setBusy(true);
    try {
      await api('/api/connect/requests/' + encodeURIComponent(record.request_id) + '/decision', {
        method: 'POST',
        body: JSON.stringify({ decision, approved_scopes: permitted }),
      });
      const data = await api('/api/connect/requests');
      renderRequests(Array.isArray(data.requests) ? data.requests : []);
    } catch (error) {
      csrfToken = null;
      renderInboxState('Decision not recorded', error.message || 'PARMAR could not save this decision.');
    } finally {
      setBusy(false);
    }
  }

  ui.create.addEventListener('click', () => { void createInvitation(); });
  ui.refresh.addEventListener('click', () => { void refreshRequests(); });
  if (ui.consentRefresh) ui.consentRefresh.addEventListener('click', () => { void refreshConsents(); });
  if (ui.revocationRefresh) ui.revocationRefresh.addEventListener('click', () => { void refreshRevocationHistory(); });
  ui.revoke.addEventListener('click', () => { void revokeInvitation(); });
  ui.copy.addEventListener('click', async () => {
    if (!ui.url.value) return;
    try {
      await navigator.clipboard.writeText(ui.url.value);
      feedback('Invitation link copied. The secret is held in the link fragment.', 'success');
    } catch (_error) {
      ui.url.focus(); ui.url.select();
      feedback('Clipboard access is unavailable. Copy the selected link manually.', 'error');
    }
  });
  void refreshRequests().then(() => refreshConsents()).then(() => refreshRevocationHistory());
})();
