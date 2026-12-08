'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const {
  SPEECH_LANGUAGES,
  recognitionLanguage,
  speechLanguageLocale,
} = require('../interface/static/voki-speech.js');

test('VOKKI exposes the 31 MOSS-TTS v1.5 language identifiers', () => {
  assert.equal(Object.keys(SPEECH_LANGUAGES).length, 31);
  for (const code of [
    'zh', 'yue', 'en', 'ar', 'cs', 'da', 'nl', 'fi', 'fr', 'de',
    'el', 'he', 'hi', 'hu', 'it', 'ja', 'ko', 'mk', 'ms', 'fa',
    'pl', 'pt', 'ro', 'ru', 'es', 'sw', 'sv', 'tl', 'th', 'tr', 'vi',
  ]) {
    assert.ok(SPEECH_LANGUAGES[code], `missing language: ${code}`);
    assert.equal(typeof SPEECH_LANGUAGES[code].name, 'string');
    assert.equal(typeof SPEECH_LANGUAGES[code].locale, 'string');
  }
});

test('language lookup accepts language codes and locale identifiers', () => {
  assert.equal(recognitionLanguage('hi'), 'hi-IN');
  assert.equal(recognitionLanguage('yue'), 'yue-HK');
  assert.equal(speechLanguageLocale('ZH'), 'zh-CN');
  assert.equal(speechLanguageLocale('fr-FR'), 'fr-FR');
  assert.equal(speechLanguageLocale('unsupported'), null);
  assert.equal(speechLanguageLocale(null), null);
});

test('language registry and entries are immutable', () => {
  assert.ok(Object.isFrozen(SPEECH_LANGUAGES));
  assert.ok(Object.isFrozen(SPEECH_LANGUAGES.hi));
});
