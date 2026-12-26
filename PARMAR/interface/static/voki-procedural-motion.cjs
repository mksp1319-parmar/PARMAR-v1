'use strict';

const clamp = (value, min, max) => Math.max(min, Math.min(max, value));
const normalize = (name) => String(name || '').replace(/[^a-z]/gi, '').toLowerCase();

const BONE_ALIASES = Object.freeze({
  head: ['head'],
  neck: ['neck'],
  spine: ['spine', 'spine1', 'spine2', 'chest', 'upperchest'],
  leftArm: ['leftarm', 'leftupperarm', 'armleft', 'upperarml'],
  rightArm: ['rightarm', 'rightupperarm', 'armright', 'upperarmr'],
  leftForeArm: ['leftforearm', 'leftlowerarm', 'forearmleft', 'lowerarml'],
  rightForeArm: ['rightforearm', 'rightlowerarm', 'forearmright', 'lowerarmr'],
});

class VOKKIProceduralMotion {
  constructor(model) {
    this.bones = {};
    this.base = new Map();
    model?.traverse?.((node) => {
      if (!node?.isBone) return;
      const key = normalize(node.name);
      for (const [slot, aliases] of Object.entries(BONE_ALIASES)) {
        if (!this.bones[slot] && aliases.includes(key)) {
          this.bones[slot] = node;
          this.base.set(node, node.quaternion.clone());
        }
      }
    });
    this.intent = 'idle';
    this.elapsed = 0;
    this.duration = Infinity;
    this.available = Boolean(this.bones.head || this.bones.neck || this.bones.spine);
  }

  getAvailability() {
    const has = (...slots) => slots.every((slot) => Boolean(this.bones[slot]));
    const supportedIntents = ['idle', 'look', 'fidget', 'talk', 'listen', 'think', 'greet', 'wave', 'nod', 'gesture', 'celebrate']
      .filter((intent) => {
        if (['greet', 'wave'].includes(intent)) return has('rightArm', 'rightForeArm');
        if (intent === 'think') return has('head', 'leftArm', 'leftForeArm');
        if (['gesture', 'celebrate'].includes(intent)) return has('leftArm', 'rightArm');
        return this.available;
      });
    return {
      available: this.available,
      bones: Object.keys(this.bones).filter((key) => Boolean(this.bones[key])),
      supportedIntents,
    };
  }

  reset() {
    for (const [bone, quaternion] of this.base) bone.quaternion.copy(quaternion);
    this.intent = 'idle';
    this.elapsed = 0;
    this.duration = Infinity;
  }

  play(intent) {
    if (!this.getAvailability().supportedIntents.includes(intent)) return { played: false, reason: 'procedural_rig_unavailable', intent };
    this.intent = intent;
    this.elapsed = 0;
    this.duration = ['greet', 'wave', 'nod', 'celebrate'].includes(intent) ? 1.8 : Infinity;
    return { played: true, intent, source: 'procedural-rig', oneShot: Number.isFinite(this.duration) };
  }

  update(delta) {
    if (!this.available) return;
    this.elapsed += Math.max(0, Math.min(Number(delta) || 0, 0.05));
    if (this.elapsed >= this.duration) {
      this.intent = 'idle';
      this.elapsed = 0;
      this.duration = Infinity;
    }
    const t = this.elapsed;
    const wave = Math.sin(t * 5.2);
    const breath = Math.sin(t * 1.65);
    const pose = {};
    const put = (slot, x = 0, y = 0, z = 0) => { if (this.bones[slot]) pose[slot] = [x, y, z]; };
    switch (this.intent) {
      case 'talk': put('head', 0, Math.sin(t * 2.8) * 0.035, Math.sin(t * 4.1) * 0.018); put('spine', breath * 0.012, 0, 0); break;
      case 'listen': put('head', -0.10, 0, -0.07); put('neck', -0.035, 0, -0.025); break;
      case 'think': put('head', -0.16, 0.08, -0.08); put('leftArm', -0.22, 0, -0.32); put('leftForeArm', -0.35, 0, -0.12); break;
      case 'greet': case 'wave': put('rightArm', 0, 0, -1.05); put('rightForeArm', -0.25, 0, -0.35 + wave * 0.22); put('head', 0, 0, 0.04); break;
      case 'nod': put('head', Math.sin(Math.min(1, t / 0.9) * Math.PI * 3) * 0.16, 0, 0); break;
      case 'gesture': put('rightArm', -0.25, 0, -0.62); put('rightForeArm', -0.15, 0, -0.18); put('leftArm', -0.12, 0, 0.32); break;
      case 'celebrate': put('rightArm', 0, 0, -1.45); put('leftArm', 0, 0, 1.45); put('head', -0.08, 0, 0); break;
      case 'look': put('head', Math.sin(t * 0.7) * 0.07, Math.sin(t * 0.9) * 0.12, 0); break;
      case 'fidget': put('head', Math.sin(t * 1.7) * 0.025, Math.sin(t * 1.1) * 0.04, Math.sin(t * 2.2) * 0.025); put('spine', breath * 0.018, 0, 0); break;
      default: put('head', Math.sin(t * 0.45) * 0.018, 0, 0); put('spine', breath * 0.008, 0, 0);
    }
    const THREE = this.bones.head?.quaternion?.constructor;
    if (!THREE) return;
    for (const [slot, bone] of Object.entries(this.bones)) {
      if (!bone) continue;
      const [x, y, z] = pose[slot] || [0, 0, 0];
      const euler = { x, y, z };
      const Quaternion = bone.quaternion.constructor;
      const offset = new Quaternion().setFromEuler({ isEuler: true, _x: euler.x, _y: euler.y, _z: euler.z, _order: 'XYZ', _onChange() {} });
      bone.quaternion.copy(this.base.get(bone)).multiply(offset);
    }
  }

  dispose() {
    this.reset();
  }
}

module.exports = { VOKKIProceduralMotion, BONE_ALIASES };
