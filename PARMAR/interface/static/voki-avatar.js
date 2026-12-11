(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  root.PARMARVOKKIAvatar = api;
})(typeof globalThis === 'object' ? globalThis : this, function () {
  const DEFAULT_VOKKI_IDENTITY = Object.freeze({
    id: 'vokki-local-default',
    kind: 'local-default',
    source: 'provided-reference',
    reference: 'Vokki-screen.png',
    sourceAsset: 'Vokki.png',
    sourceSha256: '11251171bb22a55749ba8f396f5a44e755bdeb7fdec752633a126e0855e096d4',
    asset: '/static/assets/voki/Vokki-screen.png',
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

  const ORTHOGRAPHIC_PHONEME_PAIRS = Object.freeze([
    ['th', 'TH'], ['ch', 'CH'], ['sh', 'SH'], ['zh', 'ZH'], ['ph', 'F'], ['ng', 'NG'],
    ['ee', 'IY'], ['ea', 'IY'], ['oo', 'UW'], ['ou', 'AW'], ['ow', 'AW'],
    ['ai', 'EY'], ['ay', 'EY'], ['oi', 'OY'], ['oy', 'OY'],
    ['er', 'ER'], ['ar', 'AA'], ['or', 'AO'], ['ur', 'ER'],
  ]);
  const INITIAL_PHONEMES = Object.freeze({
    a: 'AA', e: 'EH', i: 'IH', o: 'OW', u: 'UH',
    p: 'P', b: 'B', m: 'M', f: 'F', v: 'V',
    t: 'T', d: 'D', k: 'K', c: 'K', g: 'G', s: 'S', z: 'Z',
    n: 'N', l: 'L', r: 'R',
    j: 'JH', q: 'K', x: 'K',
  });

  function phonemeAtSpeechBoundary(spokenText, boundary, language = 'en-US') {
    if (typeof spokenText !== 'string' || !Number.isInteger(boundary) || boundary < 0) return null;
    if (typeof language !== 'string' || !/^en(?:-|$)/i.test(language.trim())) return null;
    const word = spokenText.slice(boundary).match(/^[\s\p{P}\p{S}]*([\p{L}]+)/u)?.[1]?.toLowerCase();
    if (!word) return null;
    for (const [letters, phoneme] of ORTHOGRAPHIC_PHONEME_PAIRS) {
      if (word.startsWith(letters)) return phoneme;
    }
    if (word.startsWith('c') && /[eiy]/.test(word[1] || '')) return 'S';
    if (word.startsWith('g') && /[eiy]/.test(word[1] || '')) return 'JH';
    return INITIAL_PHONEMES[word[0]] || null;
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
      this.initialize();
    }

    initialize() {
      this.root.dataset.avatarIdentity = this.identity.id;
      this.root.dataset.avatarKind = this.identity.kind;
      this.defaultImage = this.root.querySelector('[data-voki-default-image]');
      if (this.defaultImage) {
        this.defaultImage.src = this.identity.asset;
        this.defaultImage.hidden = false;
        this.root.dataset.avatarAppearance = 'reference-default';
      }
      this.setLifecycle('UNKNOWN');
      this.startDesktop3D();
    }

    async startDesktop3D() {
      if (!globalThis.PARMARVOKKI3D?.VOKKI3DRuntime || !this.root.matches('[data-voki-avatar-host]')) return false;
      const canvas = this.root.querySelector('[data-voki-3d-canvas]');
      if (!canvas) return false;
      this.runtime3D = new globalThis.PARMARVOKKI3D.VOKKI3DRuntime({ host: this.root, canvas });
      const started = await this.runtime3D.start();
      this.root.dispatchEvent(new CustomEvent('voki:characters-ready', { bubbles: true, detail: { available: this.runtime3D.getAvailableCharacters() } }));
      return started;
    }

    setActiveCharacter(name) {
      return this.runtime3D?.setActiveCharacter(name) || false;
    }

    setPhoneme(phoneme, intensity = 1, durationMs = 55) {
      return this.runtime3D?.setPhoneme(phoneme, intensity, durationMs) || false;
    }

    transitionViseme(name, intensity = 1, durationMs = 80) {
      return this.runtime3D?.transitionViseme(name, intensity, durationMs) || false;
    }

    clearViseme(durationMs = 0) {
      if (!this.runtime3D) return false;
      this.runtime3D.clearViseme(durationMs);
      return true;
    }

    getSpeechVisemeAvailability() {
      return this.runtime3D?.getSpeechVisemeAvailability() || null;
    }

    setSpeechState(state, boundary = null, spokenText = '', language = 'en-US') {
      if (!this.runtime3D) return false;
      const normalized = String(state || 'IDLE').toUpperCase();
      if (normalized === 'SPEAKING') {
        const talking = this.runtime3D.playAnimation('talk');
        if (!talking?.played) this.runtime3D.playAnimation('look');
        const phoneme = phonemeAtSpeechBoundary(spokenText, boundary, language);
        if (phoneme) this.runtime3D.setPhoneme(phoneme, 0.72, 95);
        return true;
      }
      if (['ENDED', 'CANCELLED', 'ERROR', 'IDLE'].includes(normalized)) {
        this.runtime3D.clearViseme(110);
        this.runtime3D.playAnimation('idle');
        return true;
      }
      if (normalized === 'QUEUED' || normalized === 'PAUSED') {
        this.runtime3D.clearViseme(100);
        this.runtime3D.playAnimation('look');
        return true;
      }
      if (normalized === 'LISTENING') {
        this.runtime3D.clearViseme(100);
        const listening = this.runtime3D.playAnimation('listen');
        if (!listening?.played) this.runtime3D.playAnimation('look');
        return true;
      }
      if (normalized === 'THINKING' || normalized === 'PROCESSING') {
        this.runtime3D.clearViseme(100);
        const thinking = this.runtime3D.playAnimation('think');
        if (!thinking?.played) this.runtime3D.playAnimation('look');
        return true;
      }
      return false;
    }

    setIdentity() {
      this.identity = resolveIdentity();
      this.root.dataset.avatarIdentity = this.identity.id;
      this.root.dataset.avatarKind = this.identity.kind;
      if (this.defaultImage) {
        this.defaultImage.src = this.identity.asset;
        this.defaultImage.hidden = false;
        this.root.dataset.avatarAppearance = 'reference-default';
      }
      return this.identity;
    }

    setLifecycle(lifecycleState) {
      const lifecycle = Object.hasOwn(lifecycleExpressions, lifecycleState)
        ? lifecycleState
        : 'UNKNOWN';
      const expression = lifecycleExpressions[lifecycle];
      this.lifecycle = lifecycle;
      this.runtime3D?.setLifecycleState(lifecycle);
      this.root.dataset.lifecycleState = lifecycle;
      this.root.dataset.expression = expression;
      this.root.setAttribute('aria-label', `VOKKI visual identity, ${expression.replaceAll('-', ' ')}`);
      return expression;
    }
  }

  return {
    DEFAULT_VOKKI_IDENTITY,
    VOKKIAvatarPresentation,
    lifecycleExpressions,
    phonemeAtSpeechBoundary,
  };
});
