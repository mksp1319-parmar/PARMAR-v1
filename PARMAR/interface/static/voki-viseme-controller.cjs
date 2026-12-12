'use strict';

const VISEME_NAMES = Object.freeze([
  'sil', 'PP', 'FF', 'TH', 'DD', 'kk', 'CH', 'SS', 'nn', 'RR', 'aa', 'E', 'I', 'O', 'U',
]);

function normalizeVisemeName(name) {
  if (typeof name !== 'string') return null;
  const normalized = name.startsWith('viseme_') ? name.slice(7) : name;
  return VISEME_NAMES.includes(normalized) ? normalized : null;
}

class VOKKIVisemeController {
  constructor(root) {
    this.meshes = [];
    this.currentViseme = null;
    root?.traverse?.((object) => {
      if (object?.isMesh && object.morphTargetDictionary && object.morphTargetInfluences) {
        this.meshes.push({
          dictionary: object.morphTargetDictionary,
          influences: object.morphTargetInfluences,
        });
      }
    });
    this.available = VISEME_NAMES.filter((name) => this.meshes.some(
      (mesh) => Number.isInteger(mesh.dictionary[`viseme_${name}`]),
    ));
  }

  getAvailability() {
    return Object.freeze({
      available: [...this.available],
      missing: VISEME_NAMES.filter((name) => !this.available.includes(name)),
      complete: this.available.length === VISEME_NAMES.length,
    });
  }

  set(name, intensity = 1) {
    const normalized = normalizeVisemeName(name);
    if (!normalized) return false;
    const weight = Number(intensity);
    if (!Number.isFinite(weight)) throw new TypeError('Viseme intensity must be a finite number.');
    const bounded = Math.max(0, Math.min(1, weight));
    const requestedTarget = `viseme_${normalized}`;
    const targetAvailable = this.meshes.some(
      (mesh) => Number.isInteger(mesh.dictionary[requestedTarget]),
    );
    // A missing requested shape must not clear the currently active mouth shape.
    if (!targetAvailable) return false;
    let applied = false;
    for (const candidate of VISEME_NAMES) {
      const target = `viseme_${candidate}`;
      for (const mesh of this.meshes) {
        const index = mesh.dictionary[target];
        if (!Number.isInteger(index)) continue;
        mesh.influences[index] = candidate === normalized ? bounded : 0;
        if (candidate === normalized) applied = true;
      }
    }
    this.currentViseme = applied && bounded > 0 ? normalized : null;
    return applied;
  }

  clear() {
    for (const name of VISEME_NAMES) {
      const target = `viseme_${name}`;
      for (const mesh of this.meshes) {
        const index = mesh.dictionary[target];
        if (Number.isInteger(index)) mesh.influences[index] = 0;
      }
    }
    this.currentViseme = null;
  }
}

module.exports = { VISEME_NAMES, VOKKIVisemeController, normalizeVisemeName };
