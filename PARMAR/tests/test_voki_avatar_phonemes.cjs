'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { phonemeAtSpeechBoundary } = require('../interface/static/voki-avatar.js');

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

test('word-boundary phoneme mapper handles soft c and g and rejects invalid input', () => {
  assert.equal(phonemeAtSpeechBoundary('city', 0), 'S');
  assert.equal(phonemeAtSpeechBoundary('gentle', 0), 'JH');
  assert.equal(phonemeAtSpeechBoundary('123', 0), null);
  assert.equal(phonemeAtSpeechBoundary('hello', -1), null);
  assert.equal(phonemeAtSpeechBoundary(null, 0), null);
});

test('Unicode word boundaries are accepted without crashing unsupported phoneme sets', () => {
  assert.equal(phonemeAtSpeechBoundary('नमस्ते', 0), null);
});
