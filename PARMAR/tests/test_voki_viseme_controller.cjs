'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { VISEME_NAMES, VOKKIVisemeController } = require('../interface/static/voki-viseme-controller.cjs');

function makeFace(names = VISEME_NAMES) {
  const dictionary = Object.fromEntries(names.map((name, index) => [`viseme_${name}`, index]));
  const influences = names.map(() => 0);
  const mesh = { isMesh: true, morphTargetDictionary: dictionary, morphTargetInfluences: influences };
  return {
    influences,
    root: { traverse(callback) { callback(mesh); } },
  };
}

test('viseme controller detects 14 phonetic morphs plus the neutral silence state', () => {
  const face = makeFace();
  const controller = new VOKKIVisemeController(face.root);
  assert.deepEqual(controller.getAvailability().available, VISEME_NAMES);
  assert.equal(controller.getAvailability().complete, true);
  assert.deepEqual(controller.getAvailability().missing, []);
});

test('viseme controller accepts canonical and prefixed names and clamps weights', () => {
  const face = makeFace();
  const controller = new VOKKIVisemeController(face.root);
  assert.equal(controller.set('PP', 1.7), true);
  assert.equal(face.influences[1], 1);
  assert.equal(controller.currentViseme, 'PP');
  assert.equal(controller.set('viseme_FF', 0.4), true);
  assert.equal(face.influences[1], 0);
  assert.equal(face.influences[2], 0.4);
  assert.equal(controller.currentViseme, 'FF');
});

test('viseme controller treats silence as neutral without requiring a silence morph', () => {
  const phoneticNames = VISEME_NAMES.filter((name) => name !== 'sil');
  const face = makeFace(phoneticNames);
  const controller = new VOKKIVisemeController(face.root);
  assert.equal(controller.getAvailability().complete, true);
  assert.deepEqual(controller.getAvailability().available, VISEME_NAMES);
  assert.deepEqual(controller.getAvailability().missing, []);
  assert.equal(controller.set('PP', 1), true);
  assert.equal(controller.set('sil', 1), true);
  assert.ok(face.influences.every((weight) => weight === 0));
  assert.equal(controller.currentViseme, 'sil');
});

test('viseme controller reports genuinely missing phonetic shapes', () => {
  const face = makeFace(['PP', 'aa']);
  const controller = new VOKKIVisemeController(face.root);
  assert.equal(controller.getAvailability().complete, false);
  assert.deepEqual(controller.getAvailability().missing, VISEME_NAMES.filter((name) => !['sil', 'PP', 'aa'].includes(name)));
  assert.equal(controller.set('TH', 1), false);
});

test('viseme controller rejects unknown names and non-finite weights', () => {
  const face = makeFace();
  const controller = new VOKKIVisemeController(face.root);
  assert.equal(controller.set('smile', 1), false);
  assert.throws(() => controller.set('PP', Number.NaN), /finite number/);
});

test('clear resets every available speech morph', () => {
  const face = makeFace();
  const controller = new VOKKIVisemeController(face.root);
  controller.set('PP', 0.8);
  controller.clear();
  assert.ok(face.influences.every((weight) => weight === 0));
  assert.equal(controller.currentViseme, null);
});

test('viseme transitions cross-fade instead of snapping between mouth shapes', () => {
  const face = makeFace();
  const controller = new VOKKIVisemeController(face.root);
  assert.equal(controller.set('PP', 1), true);
  assert.equal(controller.transitionTo('FF', 1, 100), true);
  assert.equal(controller.update(0.05), true);
  assert.ok(Math.abs(face.influences[1] - 0.5) < 1e-9);
  assert.ok(Math.abs(face.influences[2] - 0.5) < 1e-9);
  controller.update(0.05);
  assert.equal(face.influences[1], 0);
  assert.equal(face.influences[2], 1);
  assert.equal(controller.currentViseme, 'FF');
});

test('ARPABET phonemes map to timed viseme transitions', () => {
  const face = makeFace();
  const controller = new VOKKIVisemeController(face.root);
  assert.equal(controller.setPhoneme('B', 1, 100), true);
  controller.update(0.05);
  assert.ok(Math.abs(face.influences[1] - 0.5) < 1e-9);
  assert.equal(controller.setPhoneme('IY1', 1, 0), true);
  assert.equal(face.influences[12], 1);
  assert.equal(controller.setPhoneme('unknown', 1), false);
});

test('timed clear fades the current viseme to neutral', () => {
  const face = makeFace();
  const controller = new VOKKIVisemeController(face.root);
  controller.set('aa', 1);
  controller.clear(100);
  controller.update(0.05);
  assert.ok(Math.abs(face.influences[10] - 0.5) < 1e-9);
  controller.update(0.05);
  assert.equal(face.influences[10], 0);
  assert.equal(controller.currentViseme, null);
});
