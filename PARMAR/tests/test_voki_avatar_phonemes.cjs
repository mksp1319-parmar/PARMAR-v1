'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { VOKKIAvatarPresentation, phonemeAtSpeechBoundary } = require('../interface/static/voki-avatar.js');

test('word-boundary phoneme mapper recognizes common English consonant digraphs', () => {
  const cases = [
    ['think', 'TH'], ['chair', 'CH'], ['ship', 'SH'], ['phone', 'F'],
    ['ngoma', 'NG'], ['judge', 'JH'], ['cat', 'K'],
  ];
  for (const [word, expected] of cases) {
    assert.equal(phonemeAtSpeechBoundary(word, 0), expected, word);
  }
});

test('word-boundary phoneme mapper recognizes common vowel teams', () => {
  const cases = [
    ['eel', 'IY'], ['each', 'IY'], ['ooze', 'UW'], ['out', 'AW'],
    ['owl', 'AW'], ['aim', 'EY'], ['oil', 'OY'], ['oy', 'OY'],
    ['er', 'ER'], ['art', 'AA'], ['or', 'AO'], ['urn', 'ER'],
  ];
  for (const [word, expected] of cases) {
    assert.equal(phonemeAtSpeechBoundary(word, 0), expected, word);
  }
});

test('word-boundary phoneme mapper reads the word at the supplied text offset', () => {
  assert.equal(phonemeAtSpeechBoundary('Hello, this is VOKKI', 7), 'TH');
  assert.equal(phonemeAtSpeechBoundary('PARMAR says hello', 7), 'S');
});

test('word-boundary phoneme mapper skips speech-event whitespace and punctuation', () => {
  assert.equal(phonemeAtSpeechBoundary('Hello,   think again', 6), 'TH');
  assert.equal(phonemeAtSpeechBoundary('Hello... chair', 5), 'CH');
  assert.equal(phonemeAtSpeechBoundary('  ship', 0), 'SH');
});

test('word-boundary phoneme mapper handles soft c and g and rejects invalid input', () => {
  assert.equal(phonemeAtSpeechBoundary('city', 0), 'S');
  assert.equal(phonemeAtSpeechBoundary('gentle', 0), 'JH');
  assert.equal(phonemeAtSpeechBoundary('123', 0), null);
  assert.equal(phonemeAtSpeechBoundary('hello', -1), null);
  assert.equal(phonemeAtSpeechBoundary(null, 0), null);
});

test('Unicode word boundaries are accepted without crashing unsupported phoneme sets', () => {
  assert.equal(phonemeAtSpeechBoundary('नमस्ते', 0), null);
  assert.equal(phonemeAtSpeechBoundary('bonjour', 0, 'fr-FR'), null);
  assert.equal(phonemeAtSpeechBoundary('नमस्ते', 0, 'hi-IN'), null);
});

test('desktop speech presentation prefers talk animation and falls back to look', () => {
  const root = { dataset: {}, querySelector: () => null, setAttribute: () => {} };
  const presentation = new VOKKIAvatarPresentation({ root });
  const calls = [];
  presentation.runtime3D = {
    playAnimation(intent) {
      calls.push(intent);
      return { played: intent === 'look' };
    },
    setPhoneme(phoneme, intensity, durationMs) {
      calls.push({ phoneme, intensity, durationMs });
      return true;
    },
    clearViseme(durationMs) { calls.push({ clear: durationMs }); },
  };
  assert.equal(presentation.setSpeechState('SPEAKING', 0, 'think'), true);
  assert.deepEqual(calls, [
    'talk',
    'look',
    { phoneme: 'TH', intensity: 0.72, durationMs: 95 },
  ]);
  calls.length = 0;
  assert.equal(presentation.setSpeechState('ENDED'), true);
  assert.deepEqual(calls, [{ clear: 110 }, 'idle']);
});

test('non-English speech keeps talk animation but does not guess English phonemes', () => {
  const root = { dataset: {}, querySelector: () => null, setAttribute: () => {} };
  const presentation = new VOKKIAvatarPresentation({ root });
  const calls = [];
  presentation.runtime3D = {
    playAnimation(intent) { calls.push(intent); return { played: true }; },
    setPhoneme(phoneme) { calls.push(phoneme); return true; },
    clearViseme() {},
  };
  assert.equal(presentation.setSpeechState('SPEAKING', 0, 'नमस्ते', 'hi-IN'), true);
  assert.deepEqual(calls, ['talk']);
});

test('desktop VOKKI uses attentive and thinking animations for non-speaking states', () => {
  const root = { dataset: {}, querySelector: () => null, setAttribute: () => {} };
  const presentation = new VOKKIAvatarPresentation({ root });
  const calls = [];
  presentation.runtime3D = {
    playAnimation(intent) { calls.push(intent); return { played: ['listen', 'think'].includes(intent) }; },
    clearViseme(durationMs) { calls.push({ clear: durationMs }); },
  };
  assert.equal(presentation.setSpeechState('LISTENING'), true);
  assert.equal(presentation.setSpeechState('THINKING'), true);
  assert.equal(presentation.setSpeechState('PROCESSING'), true);
  assert.deepEqual(calls, [
    { clear: 100 }, 'listen',
    { clear: 100 }, 'think',
    { clear: 100 }, 'think',
  ]);
});
