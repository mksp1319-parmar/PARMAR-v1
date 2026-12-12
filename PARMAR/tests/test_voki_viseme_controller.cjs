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

test('viseme controller detects the complete 15-shape speech contract', () => {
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

test('viseme controller reports missing shapes without inventing morph targets', () => {
  const face = makeFace(['sil', 'PP', 'aa']);
  const controller = new VOKKIVisemeController(face.root);
  assert.equal(controller.getAvailability().complete, false);
  assert.deepEqual(controller.getAvailability().missing, VISEME_NAMES.filter((name) => !['sil', 'PP', 'aa'].includes(name)));
  assert.equal(controller.set('TH', 1), false);
});

test('unavailable viseme leaves the currently active mouth shape unchanged', () => {
  const face = makeFace(['PP']);
  const controller = new VOKKIVisemeController(face.root);
  assert.equal(controller.set('PP', 0.65), true);
  assert.equal(controller.set('TH', 1), false);
  assert.equal(face.influences[0], 0.65);
  assert.equal(controller.currentViseme, 'PP');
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
