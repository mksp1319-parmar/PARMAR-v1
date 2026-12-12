(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  root.PARMARVOKKIAvatar = api;
})(typeof globalThis === 'object' ? globalThis : this, function () {
  const DEFAULT_VOKKI_IDENTITY = Object.freeze({
    id: 'vokki-local-default',
    kind: '3d-character',
    source: 'local-character-catalog',
    reference: 'characters.json',
    sourceAsset: 'riven/RIVEN.glb',
    asset: '/static/assets/voki/riven/RIVEN.glb',
  });
  const lifecycleExpressions = Object.freeze({
    UNKNOWN: 'unavailable',
    IDLE: 'neutral',
    THINKING: 'focused',
    LISTENING: 'attentive',
    ANALYZING: 'verifying',
    RISK_CHECK: 'verifying',
    WAITING_FOR_HUMAN: 'approval-required',
    ENFORCEMENT_ALLOWED: 'verifying',
    PROVIDER: 'responding',
    RESPONSE_SAFETY: 'verifying',
    RELEASED: 'resolved',
    WITHHELD: 'cautious',
    PROVIDER_FAILED: 'recovery',
    BLOCKED: 'cautious',
  });

  const englishPhonemes = Object.freeze([
    [/^(?:think|th)/, 'TH'], [/^(?:chair|ch)/, 'CH'], [/^(?:ship|sh)/, 'SH'],
    [/^ph/, 'F'], [/^ng/, 'NG'], [/^(?:judge|j)/, 'JH'],
    [/^(?:eel|each|ee|ea)/, 'IY'], [/^(?:ooze|oo)/, 'UW'],
    [/^(?:out|owl|ou|ow)/, 'AW'], [/^(?:aim|ai|ay)/, 'EY'],
    [/^(?:oil|oy)/, 'OY'], [/^(?:er|urn|ir|ur)/, 'ER'],
    [/^art/, 'AA'], [/^(?:or|ore|oar)/, 'AO'],
    [/^[cs](?=[eiy])/, 'S'], [/^g(?=[eiy])/, 'JH'],
    [/^[ckq]/, 'K'], [/^[b]/, 'B'], [/^[d]/, 'D'], [/^[f]/, 'F'],
    [/^[g]/, 'G'], [/^[h]/, 'HH'], [/^[j]/, 'JH'], [/^[l]/, 'L'],
    [/^[m]/, 'M'], [/^[n]/, 'N'], [/^[p]/, 'P'], [/^[r]/, 'R'],
    [/^[s]/, 'S'], [/^[t]/, 'T'], [/^[v]/, 'V'], [/^[w]/, 'W'],
    [/^[y]/, 'Y'], [/^[z]/, 'Z'], [/^[aei]/, 'AE'], [/^[ou]/, 'AH'],
  ]);

  function phonemeAtSpeechBoundary(text, offset, locale = 'en-US') {
    if (typeof text !== 'string' || !Number.isInteger(offset) || offset < 0 || offset >= text.length) return null;
    if (typeof locale !== 'string' || !/^en(?:-|$)/i.test(locale)) return null;
    const tail = text.slice(offset);
    const match = tail.match(/[\p{L}]+/u);
    if (!match || !/^[\x00-\x7F]+$/.test(match[0])) return null;
    const word = match[0].toLowerCase();
    for (const [pattern, phoneme] of englishPhonemes) {
      if (pattern.test(word)) return phoneme;
    }
    return null;
  }

  let selectedCharacterId = 'riven';
  let sharedRuntime = null;
  let sharedRuntimeStartPromise = null;

  function activateSharedRuntime(host, canvas, characterId) {
    if (sharedRuntimeStartPromise) {
      return sharedRuntimeStartPromise.then((runtime) => {
        if (!runtime) return null;
        if (runtime.host === host) runtime.resume();
        else if (!runtime.attachHost(host)) return null;
        return runtime;
      });
    }

    if (sharedRuntime) {
      if (sharedRuntime.host === host) sharedRuntime.resume();
      else if (!sharedRuntime.attachHost(host)) return Promise.resolve(null);
      return Promise.resolve(sharedRuntime);
    }

    if (!globalThis.PARMARVOKKI3D?.VOKKI3DRuntime) return Promise.resolve(null);
    const runtime = new globalThis.PARMARVOKKI3D.VOKKI3DRuntime({
      host,
      canvas,
      characterId,
    });
    sharedRuntime = runtime;
    const startPromise = runtime.start().then((started) => {
      if (started) return runtime;
      if (sharedRuntime === runtime) sharedRuntime = null;
      return null;
    }).catch((error) => {
      if (sharedRuntime === runtime) sharedRuntime = null;
      throw error;
    }).finally(() => {
      if (sharedRuntimeStartPromise === startPromise) sharedRuntimeStartPromise = null;
    });
    sharedRuntimeStartPromise = startPromise;
    return startPromise.then((activeRuntime) => {
      if (!activeRuntime || activeRuntime.host === host || activeRuntime.attachHost(host)) return activeRuntime;
      return null;
    });
  }

  function resolveIdentity() {
    return DEFAULT_VOKKI_IDENTITY;
  }

  class VOKKIAvatarPresentation {
    constructor({
      root: element,
    } = {}) {
      if (!element) throw new TypeError('VOKKI avatar presentation requires a root element.');
      this.root = element;
      this.identity = resolveIdentity();
      this.lifecycle = 'UNKNOWN';
      this.runtime3D = null;
      this.startPromise = null;
      this.isVisible = !('IntersectionObserver' in globalThis);
      this.initialize();
    }

    initialize() {
      this.root.dataset.avatarIdentity = this.identity.id;
      this.root.dataset.avatarKind = 'loading';
      this.root.dataset.avatarAppearance = 'loading';
      this.status = this.root.querySelector('[data-voki-3d-status]');
      this.setStatus('loading', 'Preparing local 3D character…');
      this.setLifecycle('UNKNOWN');
      if ('IntersectionObserver' in globalThis) {
        this.visibilityObserver = new IntersectionObserver((entries) => {
          this.isVisible = entries.some((entry) => entry.isIntersecting);
          if (this.isVisible) this.startDesktop3D();
          else this.stopDesktop3D();
        });
        this.visibilityObserver.observe(this.root);
      } else {
        this.startDesktop3D();
      }
    }

    startDesktop3D() {
      if (this.runtime3D) {
        const resumed = this.runtime3D.host === this.root
          ? this.runtime3D.resume()
          : this.runtime3D.attachHost(this.root);
        return Promise.resolve(resumed);
      }
      if (this.startPromise) return this.startPromise;
      if (!globalThis.PARMARVOKKI3D?.VOKKI3DRuntime
        || !this.root.matches?.('[data-voki-avatar-host]')) {
        this.root.dataset.avatar3dStatus = 'unavailable';
        this.setStatus('unavailable', 'The local 3D character renderer is unavailable.');
        return Promise.resolve(false);
      }
      const canvas = this.root.querySelector('[data-voki-3d-canvas]');
      if (!canvas) {
        this.root.dataset.avatar3dStatus = 'unavailable';
        this.setStatus('unavailable', 'The 3D character presentation could not be created.');
        return Promise.resolve(false);
      }
      const start = activateSharedRuntime(this.root, canvas, selectedCharacterId).then((runtime) => {
        if (!runtime || runtime.disposed) {
          this.root.dataset.avatar3dStatus = 'unavailable';
          this.setStatus('unavailable', 'The local 3D character could not be rendered on this device.');
          return false;
        }
        if (!this.isVisible) {
          if (runtime.host === this.root) runtime.pause();
          return false;
        }
        this.runtime3D = runtime;
        if (runtime.host !== this.root) return false;
        selectedCharacterId = runtime.primarySpeakerId || selectedCharacterId;
        runtime.setExpression(lifecycleExpressions[this.lifecycle]);
        this.root.dataset.avatar3dStatus = 'ready';
        this.setStatus('ready', '');
        const available = runtime.registry?.list?.().map(({ id, name }) => ({ id, name })) || [];
        this.root.dispatchEvent(new CustomEvent('voki:characters-ready', {
          bubbles: true, detail: { available },
        }));
        return true;
      }).catch((error) => {
        this.root.dataset.avatar3dStatus = 'unavailable';
        this.setStatus('unavailable', 'The local 3D character could not be loaded. Try opening VOKKI again.');
        console.error('VOKKI 3D character initialization failed.', error);
        return false;
      }).finally(() => {
        if (this.startPromise === start) this.startPromise = null;
      });
      this.startPromise = start;
      return start;
    }

    stopDesktop3D() {
      const runtime = this.runtime3D
        || (sharedRuntime?.host === this.root ? sharedRuntime : null);
      if (!runtime) return;
      this.runtime3D = null;
      this.root.dataset.avatar3dStatus = 'idle';
      this.setStatus('idle', '3D presentation paused while off screen.');
      if (runtime.host === this.root) runtime.pause();
    }

    setStatus(state, message) {
      if (!this.status) return;
      this.status.dataset.state = state;
      this.status.textContent = message;
      this.status.hidden = state === 'ready';
    }

    async setActiveCharacter(name) {
      const id = String(name || '').trim().toLowerCase();
      if (!id) return false;
      const selected = await (this.runtime3D?.selectCharacter(id) || false);
      if (selected) selectedCharacterId = id;
      return selected;
    }

    setIdentity() {
      this.identity = resolveIdentity();
      this.root.dataset.avatarIdentity = this.identity.id;
      const activeCharacter = this.runtime3D?.primarySpeakerId;
      this.root.dataset.avatarKind = activeCharacter ? `${activeCharacter}-3d` : 'loading';
      this.root.dataset.avatarAppearance = activeCharacter ? `${activeCharacter}-3d` : 'loading';
      return this.identity;
    }

    setSpeechState(state, offset = 0, text = '', locale = 'en-US') {
      const speechState = String(state || '').toUpperCase();
      if (speechState === 'SPEAKING') {
        const talk = this.runtime3D?.playAnimation?.('talk');
        if (!talk?.played) this.runtime3D?.playAnimation?.('look');
        const phoneme = phonemeAtSpeechBoundary(text, offset, locale);
        if (phoneme) this.runtime3D?.setPhoneme?.(phoneme, 0.72, 95);
        return true;
      }
      if (speechState === 'ENDED' || speechState === 'IDLE') {
        this.runtime3D?.clearViseme?.(110);
        this.runtime3D?.playAnimation?.('idle');
        return true;
      }
      return false;
    }

    setLifecycle(lifecycleState) {
      const lifecycle = Object.hasOwn(lifecycleExpressions, lifecycleState)
        ? lifecycleState
        : 'UNKNOWN';
      const expression = lifecycleExpressions[lifecycle];
      this.lifecycle = lifecycle;
      this.root.dataset.lifecycleState = lifecycle;
      this.root.dataset.expression = expression;
      this.root.setAttribute('aria-label', `VOKKI visual identity, ${expression.replaceAll('-', ' ')}`);
      this.runtime3D?.setExpression(expression);
      return expression;
    }

    dispose() {
      this.visibilityObserver?.disconnect();
      this.stopDesktop3D();
    }
  }

  return {
    DEFAULT_VOKKI_IDENTITY,
    VOKKIAvatarPresentation,
    phonemeAtSpeechBoundary,
    lifecycleExpressions,
  };
});
