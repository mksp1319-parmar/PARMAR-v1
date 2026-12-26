'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { VOKKIProceduralMotion } = require('../interface/static/voki-procedural-motion.cjs');

class Quaternion {
  constructor(x = 0, y = 0, z = 0) { this.x = x; this.y = y; this.z = z; }
  clone() { return new Quaternion(this.x, this.y, this.z); }
  copy(other) { this.x = other.x; this.y = other.y; this.z = other.z; return this; }
  multiply(other) { this.x += other.x; this.y += other.y; this.z += other.z; return this; }
  setFromEuler(euler) { this.x = euler._x; this.y = euler._y; this.z = euler._z; return this; }
}
function makeRig(names = ['Head', 'Neck', 'Spine', 'LeftArm', 'RightArm', 'LeftForeArm', 'RightForeArm']) {
  const bones = names.map((name) => ({ name, isBone: true, quaternion: new Quaternion() }));
  return { bones, traverse(callback) { bones.forEach(callback); } };
}

test('procedural VOKKI motion animates rig bones for missing talk/wave intents', () => {
  const rig = makeRig();
  const motion = new VOKKIProceduralMotion(rig);
  assert.equal(motion.getAvailability().available, true);
  assert.equal(motion.play('talk').played, true);
  motion.update(0.04);
  assert.notDeepEqual(rig.bones[0].quaternion, new Quaternion());
  assert.equal(motion.play('wave').source, 'procedural-rig');
  motion.update(0.04);
  assert.notDeepEqual(rig.bones.find((bone) => bone.name === 'RightArm').quaternion, new Quaternion());
});

test('procedural VOKKI motion restores the base pose on dispose', () => {
  const rig = makeRig();
  const motion = new VOKKIProceduralMotion(rig);
  motion.play('celebrate');
  motion.update(0.04);
  motion.dispose();
  for (const bone of rig.bones) assert.deepEqual(bone.quaternion, new Quaternion());
});

test('procedural VOKKI motion rejects unsupported intents and incomplete rigs', () => {
  const motion = new VOKKIProceduralMotion(makeRig(['LeftArm']));
  assert.equal(motion.play('wave').played, false);
  assert.equal(motion.play('unknown').played, false);
});

test('procedural intent availability requires the bones that motion actually uses', () => {
  const headOnly = new VOKKIProceduralMotion(makeRig(['Head']));
  assert.equal(headOnly.getAvailability().supportedIntents.includes('wave'), false);
  assert.equal(headOnly.getAvailability().supportedIntents.includes('talk'), true);
  assert.equal(headOnly.play('wave').played, false);
});

test('reset returns all rig bones to their captured base pose', () => {
  const rig = makeRig();
  const motion = new VOKKIProceduralMotion(rig);
  motion.play('talk');
  motion.update(0.04);
  motion.reset();
  for (const bone of rig.bones) assert.deepEqual(bone.quaternion, new Quaternion());
  assert.equal(motion.intent, 'idle');
});
