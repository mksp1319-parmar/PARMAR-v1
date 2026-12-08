'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { VOKKIAnimationController } = require('../interface/static/voki-animation-controller.cjs');

function createMixer() {
  const actions = [];
  return {
    actions,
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

test('resolves available semantic character motions from actual GLB clips', () => {
  const mixer = createMixer();
  const controller = new VOKKIAnimationController({
    mixer,
    clips: ['Idle_Breathing', 'Greeting_Wave', 'Talking', 'Thinking', 'Nodding', 'Walking']
      .map(name => ({ name })),
    loopRepeat: 2201,
    loopOnce: 2200,
  });
  for (const intent of ['idle', 'greet', 'talk', 'think', 'nod', 'walk']) {
    assert.equal(controller.play(intent).played, true, intent);
  }
  assert.deepEqual(controller.getAvailability().intents, ['idle', 'greet', 'talk', 'think', 'nod', 'walk']);
  assert.equal(mixer.actions.length, 6);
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
