'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { VOKKIAnimationController } = require('../interface/static/voki-animation-controller.cjs');

function createMixer() {
  const actions = [];
  const listeners = new Map();
  return {
    actions,
    listeners,
    addEventListener(name, listener) {
      if (!listeners.has(name)) listeners.set(name, new Set());
      listeners.get(name).add(listener);
    },
    removeEventListener(name, listener) { listeners.get(name)?.delete(listener); },
    dispatchEvent(event) { for (const listener of listeners.get(event.type) || []) listener(event); },
    clipAction(clip) {
      const action = {
        clip,
        calls: [],
        reset() { this.calls.push('reset'); return this; },
        setLoop(mode, repetitions) { this.calls.push(['setLoop', mode, repetitions]); return this; },
        fadeIn(seconds) { this.calls.push(['fadeIn', seconds]); return this; },
        crossFadeFrom(previous, seconds, warp) { this.calls.push(['crossFadeFrom', previous.clip.name, seconds, warp]); return this; },
        play() { this.calls.push('play'); return this; },
        stop() { this.calls.push('stop'); return this; },
      };
      actions.push(action);
      return action;
    },
  };
}

test('maps only real generated GLB clips to available character motions', () => {
  const mixer = createMixer();
  const actualGeneratedClips = [
    'idle', 'walk', 'run', 'idle_look', 'idle_breathe', 'idle_fidget',
    'walk_back', 'strafe_left', 'strafe_right', 'jump', 'fall', 'land',
  ].map(name => ({ name }));
  const controller = new VOKKIAnimationController({
    mixer,
    clips: actualGeneratedClips,
    loopRepeat: 2201,
    loopOnce: 2200,
  });
  for (const intent of ['idle', 'walk', 'run', 'look', 'fidget', 'jump', 'fall', 'land']) {
    assert.equal(controller.play(intent).played, true, intent);
  }
  assert.deepEqual(controller.getAvailability().intents,
    ['idle', 'walk', 'run', 'look', 'fidget', 'jump', 'fall', 'land']);
  for (const intent of ['greet', 'wave', 'talk', 'listen', 'think', 'nod', 'gesture', 'celebrate']) {
    assert.equal(controller.play(intent).played, false, intent);
  }
  assert.equal(mixer.actions.length, 8);
});

test('cross-fades between clips and uses one-shot playback for greetings', () => {
  const mixer = createMixer();
  const controller = new VOKKIAnimationController({
    mixer,
    clips: [{ name: 'Idle' }, { name: 'Wave_Greeting' }],
    loopRepeat: 2201,
    loopOnce: 2200,
  });
  controller.play('idle');
  const wave = controller.play('wave');
  assert.equal(wave.oneShot, true);
  assert.ok(mixer.actions[1].calls.some(call => Array.isArray(call) && call[0] === 'crossFadeFrom'));
  assert.ok(mixer.actions[1].calls.some(call => Array.isArray(call) && call[0] === 'setLoop' && call[1] === 2200));
});

test('returns to idle after a one-shot gesture finishes and ignores stale completions', () => {
  const mixer = createMixer();
  const controller = new VOKKIAnimationController({
    mixer,
    clips: [{ name: 'Idle' }, { name: 'Wave_Greeting' }],
    loopRepeat: 2201,
    loopOnce: 2200,
  });
  controller.play('idle');
  controller.play('wave');
  const waveAction = mixer.actions[1];
  mixer.dispatchEvent({ type: 'finished', action: mixer.actions[0] });
  assert.equal(controller.getAvailability().currentIntent, 'wave');
  mixer.dispatchEvent({ type: 'finished', action: waveAction });
  assert.equal(controller.getAvailability().currentIntent, 'idle');
  assert.equal(mixer.actions.length, 2);
  controller.dispose();
  assert.equal((mixer.listeners.get('finished') || new Set()).size, 0);
});

test('does not invent unavailable clips or silently substitute another action', () => {
  const mixer = createMixer();
  const controller = new VOKKIAnimationController({ mixer, clips: [{ name: 'Idle' }] });
  const result = controller.play('wave');
  assert.equal(result.played, false);
  assert.equal(result.reason, 'clip_not_found');
  assert.deepEqual(result.available, ['idle']);
  assert.equal(mixer.actions.length, 0);
});

test('rejects unknown intents and disposes all created actions', () => {
  const mixer = createMixer();
  const controller = new VOKKIAnimationController({ mixer, clips: [{ name: 'Idle' }] });
  assert.equal(controller.play('dance').reason, 'unsupported_intent');
  controller.play('idle');
  controller.dispose();
  assert.ok(mixer.actions[0].calls.includes('stop'));
  assert.equal(controller.getAvailability().currentIntent, null);
});
