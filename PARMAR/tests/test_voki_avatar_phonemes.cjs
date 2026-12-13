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

test('Hindi Devanagari speech boundaries map to supported mouth phonemes', () => {
  const cases = [
    ['नमस्ते', 'N'], ['भारत', 'B'], ['कमल', 'K'],
    ['शुभ', 'SH'], ['फूल', 'F'], ['मेरा', 'M'],
    ['आकाश', 'AA'], ['इधर', 'IH'], ['ऊपर', 'UW'],
  ];
  for (const [word, expected] of cases) {
    assert.equal(phonemeAtSpeechBoundary(word, 0, 'hi-IN'), expected, word);
  }
  assert.equal(phonemeAtSpeechBoundary('  भारत', 0, 'hi-IN'), 'B');
});

test('Hindi matras select their vowel viseme on the same grapheme cluster', () => {
  const cases = [
    ['भा', 'AA'], ['कि', 'IH'], ['की', 'IY'], ['कु', 'UH'],
    ['कू', 'UW'], ['के', 'EH'], ['कै', 'EY'], ['को', 'OW'],
    ['कौ', 'AW'], ['कृ', 'ER'],
  ];
  for (const [word, expected] of cases) {
    assert.equal(phonemeAtSpeechBoundary(word, 0, 'hi-IN'), expected, word);
  }
});

test('Hindi mapper keeps consonant poses for inherent vowels and conjunct clusters', () => {
  assert.equal(phonemeAtSpeechBoundary('भ', 0, 'hi-IN'), 'B');
  assert.equal(phonemeAtSpeechBoundary('क्ष', 0, 'hi-IN'), 'K');
  assert.equal(phonemeAtSpeechBoundary('अंक', 0, 'hi-IN'), 'AA');
  assert.equal(phonemeAtSpeechBoundary('  भा', 0, 'hi-IN'), 'AA');
});

test('unsupported non-English Latin phoneme sets remain safely unmapped', () => {
  assert.equal(phonemeAtSpeechBoundary('bonjour', 0, 'fr-FR'), null);
});

test('desktop speech presentation keeps talk animation when runtime returns true', () => {
  const root = { dataset: {}, querySelector: () => null, setAttribute: () => {} };
  const presentation = new VOKKIAvatarPresentation({ root });
  const calls = [];
  presentation.runtime3D = {
    playAnimation(intent) {
      calls.push(intent);
      return intent === 'talk';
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
    { phoneme: 'TH', intensity: 0.72, durationMs: 95 },
  ]);
  calls.length = 0;
  assert.equal(presentation.setSpeechState('ENDED'), true);
  assert.deepEqual(calls, [{ clear: 110 }, 'idle']);
});

test('desktop speech presentation falls back to look when talk animation is unavailable', () => {
  const root = { dataset: {}, querySelector: () => null, setAttribute: () => {} };
  const presentation = new VOKKIAvatarPresentation({ root });
  const calls = [];
  presentation.runtime3D = {
    playAnimation(intent) {
      calls.push(intent);
      return false;
    },
    clearViseme(durationMs) { calls.push({ clear: durationMs }); },
  };
  assert.equal(presentation.setSpeechState('SPEAKING'), true);
  assert.deepEqual(calls, ['talk', 'look', { clear: 80 }]);
});

test('unsupported non-English speech keeps talk animation but clears guessed phonemes', () => {
  const root = { dataset: {}, querySelector: () => null, setAttribute: () => {} };
  const presentation = new VOKKIAvatarPresentation({ root });
  const calls = [];
  presentation.runtime3D = {
    playAnimation(intent) { calls.push(intent); return true; },
    setPhoneme(phoneme) { calls.push(phoneme); return true; },
    clearViseme(durationMs) { calls.push({ clear: durationMs }); },
  };
  assert.equal(presentation.setSpeechState('SPEAKING', 0, 'bonjour', 'fr-FR'), true);
  assert.deepEqual(calls, ['talk', { clear: 80 }]);
});
