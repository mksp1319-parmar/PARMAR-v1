'use strict';

const INTENTS = Object.freeze({
  idle: [/idle|stand|breath|rest/i],
  greet: [/greet|hello|welcome/i],
  wave: [/wave|挥手/i],
  talk: [/talk|speak|conversation/i],
  listen: [/listen|attentive|hear/i],
  think: [/think|ponder|consider/i],
  nod: [/nod|agree|yes/i],
  gesture: [/gesture|explain|present|point/i],
  walk: [/^walk$|walk_back|step|locomotion/i],
  run: [/^run$/i],
  look: [/idle_look|look_around|look/i],
  fidget: [/idle_fidget|fidget/i],
  jump: [/^jump$/i],
  fall: [/^fall$/i],
  land: [/^land$/i],
  celebrate: [/celebrat|cheer|victory|success/i],
});

class VOKKIAnimationController {
  constructor({ mixer, clips = [], loopRepeat, loopOnce }) {
    if (!mixer || typeof mixer.clipAction !== 'function') {
      throw new TypeError('A valid animation mixer is required.');
    }
    this.mixer = mixer;
    this.clips = Array.isArray(clips) ? clips.filter(clip => clip && typeof clip.name === 'string') : [];
    this.loopRepeat = loopRepeat;
    this.loopOnce = loopOnce;
    this.actions = new Map();
    this.current = null;
    this.currentIntent = null;
    this.oneShotIntents = new Set(['greet', 'wave', 'nod', 'celebrate']);
    this.onMixerFinished = (event) => {
      if (!event?.action || event.action !== this.current || !this.oneShotIntents.has(this.currentIntent)) return;
      this.play('idle');
    };
    this.mixer.addEventListener?.('finished', this.onMixerFinished);
  }

  resolve(intent) {
    const patterns = INTENTS[intent];
    if (!patterns) return null;
    return this.clips.find(clip => patterns.some(pattern => pattern.test(clip.name))) || null;
  }

  play(intent, options = {}) {
    const clip = this.resolve(intent);
    if (!clip) {
      return {
        played: false,
        reason: INTENTS[intent] ? 'clip_not_found' : 'unsupported_intent',
        intent,
        available: this.getAvailability().intents,
      };
    }
    const fadeDuration = Number.isFinite(options.fadeDuration)
      ? Math.max(0, Math.min(options.fadeDuration, 2))
      : 0.24;
    let action = this.actions.get(clip);
    if (!action) {
      action = this.mixer.clipAction(clip);
      this.actions.set(clip, action);
    }
    const previous = this.current;
    if (previous === action && !options.restart) {
      return { played: true, intent, clipName: clip.name, unchanged: true };
    }
    action.reset?.();
    const oneShot = this.oneShotIntents.has(intent);
    if (typeof action.setLoop === 'function' && this.loopRepeat !== undefined && this.loopOnce !== undefined) {
      action.setLoop(oneShot ? this.loopOnce : this.loopRepeat, oneShot ? 1 : Infinity);
    }
    if (oneShot) action.clampWhenFinished = true;
    if (previous && previous !== action && typeof action.crossFadeFrom === 'function') {
      action.crossFadeFrom(previous, fadeDuration, false);
    } else if (typeof action.fadeIn === 'function') {
      action.fadeIn(fadeDuration);
    }
    action.play?.();
    this.current = action;
    this.currentIntent = intent;
    return { played: true, intent, clipName: clip.name, oneShot, fadeDuration };
  }

  getAvailability() {
    const intents = Object.keys(INTENTS).filter(intent => Boolean(this.resolve(intent)));
    return {
      available: this.clips.length > 0,
      clipCount: this.clips.length,
      clips: this.clips.map(clip => clip.name),
      intents,
      missingIntents: Object.keys(INTENTS).filter(intent => !intents.includes(intent)),
      currentIntent: this.currentIntent,
    };
  }

  dispose() {
    this.mixer.removeEventListener?.('finished', this.onMixerFinished);
    for (const action of this.actions.values()) action.stop?.();
    this.actions.clear();
    this.current = null;
    this.currentIntent = null;
  }
}

module.exports = { INTENTS, VOKKIAnimationController };
