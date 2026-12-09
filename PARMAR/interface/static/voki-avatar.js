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
      if (started) {
        this.runtime3D.setExpression(lifecycleExpressions[this.lifecycle]);
        const available = this.runtime3D.registry?.list?.().map(({ id, name }) => ({ id, name })) || [];
        this.root.dispatchEvent(new CustomEvent('voki:characters-ready', {
          bubbles: true, detail: { available },
        }));
      }
      return started;
    }

    setActiveCharacter(name) {
      const id = String(name || '').trim().toLowerCase();
      if (!id) return false;
      return this.runtime3D?.selectCharacter(id) || false;
    }

    setIdentity() {
      this.identity = resolveIdentity();
      this.root.dataset.avatarIdentity = this.identity.id;
      const activeCharacter = this.runtime3D?.primarySpeakerId;
      this.root.dataset.avatarKind = activeCharacter ? `${activeCharacter}-3d` : this.identity.kind;
      if (this.defaultImage) {
        this.defaultImage.src = this.identity.asset;
        this.defaultImage.hidden = false;
        this.root.dataset.avatarAppearance = activeCharacter ? `${activeCharacter}-3d` : 'reference-default';
      }
      return this.identity;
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
  }

  return {
    DEFAULT_VOKKI_IDENTITY,
    VOKKIAvatarPresentation,
    lifecycleExpressions,
  };
});
