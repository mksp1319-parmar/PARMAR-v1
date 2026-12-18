'use strict';

const VISEME_NAMES = Object.freeze([
  'sil', 'PP', 'FF', 'TH', 'DD', 'kk', 'CH', 'SS', 'nn', 'RR', 'aa', 'E', 'I', 'O', 'U',
]);

const PHONEME_TO_VISEME = Object.freeze({
  SIL: 'sil', SP: 'sil', PAU: 'sil',
  P: 'PP', B: 'PP', M: 'PP',
  F: 'FF', V: 'FF',
  TH: 'TH', DH: 'TH',
  T: 'DD', D: 'DD',
  K: 'kk', G: 'kk', NG: 'kk',
  CH: 'CH', JH: 'CH', SH: 'CH', ZH: 'CH',
  S: 'SS', Z: 'SS',
  N: 'nn', L: 'nn',
  R: 'RR', ER: 'RR',
  AA: 'aa', AE: 'aa', AH: 'aa', AO: 'aa', AW: 'aa', AY: 'aa',
  EH: 'E', EY: 'E',
  IH: 'I', IY: 'I',
  OW: 'O', OY: 'O',
  UH: 'U', UW: 'U',
});

function normalizeVisemeName(name) {
  if (typeof name !== 'string') return null;
  const normalized = name.startsWith('viseme_') ? name.slice(7) : name;
  return VISEME_NAMES.includes(normalized) ? normalized : null;
}

function normalizePhoneme(name) {
  if (typeof name !== 'string') return null;
  const normalized = name.trim().toUpperCase().replace(/[0-2]$/, '');
  return PHONEME_TO_VISEME[normalized] || null;
}

class VOKKIVisemeController {
  constructor(root) {
    this.meshes = [];
    this.currentViseme = null;
    this.weights = Object.fromEntries(VISEME_NAMES.map((name) => [name, 0]));
    this.startWeights = { ...this.weights };
    this.targetWeights = { ...this.weights };
    this.transitionElapsed = 0;
    this.transitionDuration = 0;
    root?.traverse?.((object) => {
      if (object?.isMesh && object.morphTargetDictionary && object.morphTargetInfluences) {
        this.meshes.push({
          dictionary: object.morphTargetDictionary,
          influences: object.morphTargetInfluences,
        });
      }
    });
    // The canonical 15-state contract is 14 phonetic morphs plus silence.
    // Silence is the neutral zero-weight mouth pose and need not be a GLB morph.
    this.available = VISEME_NAMES.filter((name) => name === 'sil' || this.meshes.some(
      (mesh) => Number.isInteger(mesh.dictionary[`viseme_${name}`]),
    ));
  }

  getAvailability() {
    return Object.freeze({
      available: [...this.available],
      missing: VISEME_NAMES.filter((name) => !this.available.includes(name)),
      complete: this.available.length === VISEME_NAMES.length,
      supportedPhonemes: Object.keys(PHONEME_TO_VISEME).filter(
        (phoneme) => this.available.includes(PHONEME_TO_VISEME[phoneme]),
      ),
    });
  }

  writeWeights(weights) {
    for (const name of this.available) {
      const target = `viseme_${name}`;
      const weight = Math.max(0, Math.min(1, Number(weights[name]) || 0));
      for (const mesh of this.meshes) {
        const index = mesh.dictionary[target];
        if (Number.isInteger(index)) mesh.influences[index] = weight;
      }
      this.weights[name] = weight;
    }
    const active = this.available
      .filter((name) => this.weights[name] > 0.05)
      .sort((a, b) => this.weights[b] - this.weights[a]);
    this.currentViseme = active[0] || null;
  }

  set(name, intensity = 1) {
    const normalized = normalizeVisemeName(name);
    if (!normalized) return false;
    const weight = Number(intensity);
    if (!Number.isFinite(weight)) throw new TypeError('Viseme intensity must be a finite number.');
    if (!this.available.includes(normalized)) return false;
    const next = Object.fromEntries(VISEME_NAMES.map((candidate) => [candidate, 0]));
    next[normalized] = Math.max(0, Math.min(1, weight));
    this.startWeights = { ...next };
    this.targetWeights = { ...next };
    this.transitionElapsed = 0;
    this.transitionDuration = 0;
    this.writeWeights(next);
    return true;
  }

  setPhoneme(phoneme, intensity = 1, durationMs = 55) {
    const viseme = normalizePhoneme(phoneme);
    return viseme ? this.transitionTo(viseme, intensity, durationMs) : false;
  }

  transitionTo(name, intensity = 1, durationMs = 80) {
    const normalized = normalizeVisemeName(name);
    if (!normalized || !this.available.includes(normalized)) return false;
    const weight = Number(intensity);
    const duration = Number(durationMs);
    if (!Number.isFinite(weight)) throw new TypeError('Viseme intensity must be a finite number.');
    if (!Number.isFinite(duration)) throw new TypeError('Viseme transition duration must be a finite number.');
    this.startWeights = { ...this.weights };
    this.targetWeights = Object.fromEntries(VISEME_NAMES.map((candidate) => [candidate, 0]));
    this.targetWeights[normalized] = Math.max(0, Math.min(1, weight));
    this.transitionElapsed = 0;
    this.transitionDuration = Math.max(0, Math.min(1000, duration)) / 1000;
    if (this.transitionDuration === 0) this.writeWeights(this.targetWeights);
    return true;
  }

  update(deltaSeconds) {
    const delta = Number(deltaSeconds);
    if (!Number.isFinite(delta) || delta < 0) return false;
    if (this.transitionDuration <= 0) return false;
    this.transitionElapsed = Math.min(this.transitionDuration, this.transitionElapsed + delta);
    const linear = this.transitionElapsed / this.transitionDuration;
    const eased = linear * linear * (3 - 2 * linear);
    const frame = {};
    for (const name of VISEME_NAMES) {
      frame[name] = this.startWeights[name]
        + (this.targetWeights[name] - this.startWeights[name]) * eased;
    }
    this.writeWeights(frame);
    if (linear >= 1) {
      this.transitionDuration = 0;
      this.startWeights = { ...this.targetWeights };
      return true;
    }
    return true;
  }

  clear(durationMs = 0) {
    const duration = Number(durationMs);
    if (!Number.isFinite(duration)) throw new TypeError('Viseme transition duration must be a finite number.');
    if (duration > 0) {
      this.startWeights = { ...this.weights };
      this.targetWeights = Object.fromEntries(VISEME_NAMES.map((name) => [name, 0]));
      this.transitionElapsed = 0;
      this.transitionDuration = Math.min(1000, duration) / 1000;
      return;
    }
    this.startWeights = Object.fromEntries(VISEME_NAMES.map((name) => [name, 0]));
    this.targetWeights = { ...this.startWeights };
    this.transitionElapsed = 0;
    this.transitionDuration = 0;
    this.writeWeights(this.targetWeights);
  }
}

module.exports = {
  VISEME_NAMES,
  PHONEME_TO_VISEME,
  VOKKIVisemeController,
  normalizeVisemeName,
  normalizePhoneme,
};
