(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  root.PARMARVOKKICharacters = api;
})(typeof globalThis === 'object' ? globalThis : this, function () {
  const MODES = Object.freeze(['SOLO', 'MULTI-CHARACTER', 'HYBRID']);
  const VISEMES = Object.freeze([
    'sil', 'PP', 'FF', 'TH', 'DD', 'kk', 'CH', 'SS', 'nn', 'RR', 'aa', 'E', 'I', 'O', 'U',
  ]);
  const ASSET_ROOT = '/static/assets/voki/';
  const CHARACTER_ID = /^[a-z][a-z0-9-]{0,47}$/;

  function localAssetPath(value, label) {
    if (
      typeof value !== 'string'
      || !value.startsWith(ASSET_ROOT)
      || value.includes('..')
      || /[?#\\\s]/.test(value)
    ) {
      throw new TypeError(`${label} must be a local VOKKI asset path.`);
    }
    return value;
  }

  function normalizeMappings(value, label, allowedKeys) {
    if (!value || typeof value !== 'object' || Array.isArray(value)) {
      throw new TypeError(`${label} must be an object.`);
    }
    const mappings = {};
    for (const [key, targets] of Object.entries(value)) {
      if (allowedKeys && !allowedKeys.includes(key)) {
        throw new TypeError(`${label} contains an unsupported key: ${key}`);
      }
      const targetNames = Array.isArray(targets) ? targets : [targets];
      if (
        targetNames.length === 0
        || targetNames.some((target) => typeof target !== 'string' || !target.trim())
      ) {
        throw new TypeError(`${label}.${key} must name one or more morph targets.`);
      }
      mappings[key] = Object.freeze([...targetNames]);
    }
    return Object.freeze(mappings);
  }

  class CharacterManifest {
    constructor(value) {
      if (!value || typeof value !== 'object' || Array.isArray(value) || value.version !== 1) {
        throw new TypeError('Character manifest must use version 1.');
      }
      if (typeof value.id !== 'string' || !CHARACTER_ID.test(value.id)) {
        throw new TypeError('Character manifest has an invalid id.');
      }
      if (typeof value.name !== 'string' || !value.name.trim() || value.name.length > 80) {
        throw new TypeError('Character manifest has an invalid display name.');
      }
      this.version = 1;
      this.id = value.id;
      this.name = value.name.trim();
      this.asset = localAssetPath(value.asset, 'Character asset');
      this.animations = Object.freeze({ ...(value.animations || {}) });
      for (const [name, clip] of Object.entries(this.animations)) {
        if (typeof clip !== 'string' || !clip.trim()) {
          throw new TypeError(`Animation mapping "${name}" must name a clip.`);
        }
      }
      this.expressions = normalizeMappings(value.expressions || {}, 'Expressions');
      this.gaze = normalizeMappings(value.gaze || {}, 'Gaze');
      this.visemes = normalizeMappings(value.visemes || {}, 'Visemes', VISEMES);
      Object.freeze(this);
    }
  }

  class CharacterRegistry {
    constructor() {
      this.manifests = new Map();
    }

    register(value) {
      const manifest = value instanceof CharacterManifest ? value : new CharacterManifest(value);
      if (this.manifests.has(manifest.id)) {
        throw new Error(`Character "${manifest.id}" is already registered.`);
      }
      this.manifests.set(manifest.id, manifest);
      return manifest;
    }

    get(id) {
      const manifest = this.manifests.get(id);
      if (!manifest) throw new RangeError(`Character "${id}" is not registered.`);
      return manifest;
    }

    list() {
      return [...this.manifests.values()];
    }
  }

  class CharacterLoader {
    constructor(gltfLoader) {
      if (!gltfLoader || typeof gltfLoader.loadAsync !== 'function') {
        throw new TypeError('CharacterLoader requires a GLTF loader.');
      }
      this.gltfLoader = gltfLoader;
    }

    load(manifest) {
      if (!(manifest instanceof CharacterManifest)) {
        throw new TypeError('CharacterLoader requires a validated character manifest.');
      }
      return this.gltfLoader.loadAsync(manifest.asset);
    }
  }

  class ResourceManager {
    release(gltf) {
      const disposed = new Set();
      const closedImages = new Set();
      const dispose = (resource) => {
        if (!resource || disposed.has(resource)) return;
        disposed.add(resource);
        resource.dispose?.();
      };
      gltf?.scene?.traverse?.((object) => {
        dispose(object.geometry);
        const materials = Array.isArray(object.material) ? object.material : [object.material];
        for (const material of materials) {
          if (!material) continue;
          for (const value of Object.values(material)) {
            if (value?.isTexture) {
              const image = value.image;
              dispose(value);
              if (typeof image?.close === 'function' && !closedImages.has(image)) {
                closedImages.add(image);
                image.close();
              }
            }
          }
          dispose(material);
        }
      });
    }
  }

  class CharacterSceneManager {
    constructor(scene, spacing = 0.18) {
      if (!scene || typeof scene.add !== 'function' || typeof scene.remove !== 'function') {
        throw new TypeError('CharacterSceneManager requires a Three.js scene.');
      }
      if (!Number.isFinite(spacing) || spacing < 0) throw new TypeError('CharacterSceneManager spacing must be non-negative.');
      this.scene = scene;
      this.spacing = spacing;
      this.characters = new Map();
      this.mode = 'SOLO';
      this.primarySpeakerId = null;
    }

    add(id, root) {
      if (this.characters.has(id)) throw new Error(`Character "${id}" is already in the scene.`);
      const record = { root, baseX: root.position?.x || 0 };
      this.characters.set(id, record);
      this.scene.add(root);
      this.layout();
      this.applyVisibility();
      return record;
    }

    remove(id) {
      const record = this.characters.get(id);
      if (!record) return false;
      this.scene.remove(record.root);
      this.characters.delete(id);
      if (this.primarySpeakerId === id) this.primarySpeakerId = null;
      this.layout();
      this.applyVisibility();
      return true;
    }

    setMode(mode) {
      if (!MODES.includes(mode)) throw new TypeError(`Unsupported character mode: ${mode}`);
      this.mode = mode;
      this.applyVisibility();
      return mode;
    }

    select(id) {
      if (!this.characters.has(id)) throw new RangeError(`Character "${id}" is not loaded.`);
      this.primarySpeakerId = id;
      this.applyVisibility();
      return id;
    }

    setPrimarySpeaker(id) {
      if (id !== null && !this.characters.has(id)) {
        throw new RangeError(`Character "${id}" is not loaded.`);
      }
      this.primarySpeakerId = id;
      return this.primarySpeakerId;
    }

    layout() {
      const records = [...this.characters.values()];
      const widths = records.map(({ root }) => {
        const width = root?.userData?.vokiLayoutWidth;
        return Number.isFinite(width) && width > 0 ? width : this.spacing;
      });
      const totalWidth = widths.reduce((sum, width) => sum + width, 0)
        + Math.max(0, records.length - 1) * this.spacing;
      let cursor = -totalWidth / 2;
      records.forEach((record, index) => {
        if (record.root.position) {
          record.root.position.x = record.baseX + cursor + widths[index] / 2;
          cursor += widths[index] + this.spacing;
        }
      });
      return totalWidth;
    }

    layoutWidth() {
      const records = [...this.characters.values()];
      return records.reduce((sum, { root }) => {
        const width = root?.userData?.vokiLayoutWidth;
        return sum + (Number.isFinite(width) && width > 0 ? width : this.spacing);
      }, 0) + Math.max(0, records.length - 1) * this.spacing;
    }

    applyVisibility() {
      for (const [id, record] of this.characters) {
        record.root.visible = this.mode !== 'SOLO' || this.primarySpeakerId === id;
      }
    }
  }

  class CharacterLifecycleManager {
    constructor({ registry, loader, sceneManager, resourceManager, onLoaded = () => {}, onStateChange = () => {} }) {
      this.registry = registry;
      this.loader = loader;
      this.sceneManager = sceneManager;
      this.resourceManager = resourceManager;
      this.onLoaded = onLoaded;
      this.onStateChange = onStateChange;
      this.states = new Map();
      this.instances = new Map();
      this.generations = new Map();
      this.pending = new Map();
    }

    state(id, state) {
      this.states.set(id, state);
      this.onStateChange({ id, state });
    }

    load(id) {
      const existing = this.instances.get(id);
      if (existing) return Promise.resolve(existing);
      if (this.pending.has(id)) return this.pending.get(id);
      const manifest = this.registry.get(id);
      const generation = (this.generations.get(id) || 0) + 1;
      this.generations.set(id, generation);
      this.state(id, 'LOADING');
      const request = this.loader.load(manifest).then((gltf) => {
        if (this.generations.get(id) !== generation) {
          this.resourceManager.release(gltf);
          return null;
        }
        if (!gltf?.scene) {
          this.resourceManager.release(gltf);
          throw new Error(`Character "${id}" has no GLTF scene.`);
        }
        const instance = { manifest, gltf };
        try {
          this.sceneManager.add(id, gltf.scene);
          this.onLoaded({ id, ...instance });
          this.instances.set(id, instance);
        } catch (error) {
          this.sceneManager.remove(id);
          this.resourceManager.release(gltf);
          throw error;
        }
        this.state(id, 'LOADED');
        return instance;
      }).catch((error) => {
        if (this.generations.get(id) === generation) this.state(id, 'FAILED');
        throw error;
      }).finally(() => {
        if (this.pending.get(id) === request) this.pending.delete(id);
      });
      this.pending.set(id, request);
      return request;
    }

    async unload(id) {
      this.registry.get(id);
      this.generations.set(id, (this.generations.get(id) || 0) + 1);
      this.state(id, 'UNLOADING');
      const instance = this.instances.get(id);
      if (instance) {
        this.sceneManager.remove(id);
        this.instances.delete(id);
        this.resourceManager.release(instance.gltf);
      }
      this.state(id, 'UNLOADED');
      return Boolean(instance || this.pending.has(id));
    }

    async unloadAll() {
      await Promise.all(this.registry.list().map(({ id }) => this.unload(id)));
    }
  }

  class AnimationController {
    constructor({ mixer, clips, mappings = {} }) {
      this.mixer = mixer;
      this.clips = clips || [];
      this.mappings = mappings;
      this.activeAction = null;
    }

    play(name, fadeSeconds = 0.25) {
      const clipName = this.mappings[name] || name;
      const clip = this.clips.find((candidate) => candidate.name === clipName);
      if (!clip) return false;
      const action = this.mixer.clipAction(clip);
      if (this.activeAction === action) return true;
      this.activeAction?.fadeOut(fadeSeconds);
      action.reset().fadeIn(fadeSeconds).play();
      this.activeAction = action;
      return true;
    }

    update(deltaSeconds) {
      this.mixer.update(deltaSeconds);
    }

    dispose() {
      this.mixer.stopAllAction();
      this.activeAction = null;
    }
  }

  class MorphTargetController {
    constructor(root, mappings) {
      this.mappings = mappings;
      this.meshes = [];
      root?.traverse?.((object) => {
        if (object.morphTargetDictionary && object.morphTargetInfluences) this.meshes.push(object);
      });
      this.values = new Map();
    }

    auditMappings(keys = Object.keys(this.mappings)) {
      const report = {};
      for (const key of keys) {
        const configured = this.mappings[key];
        if (configured === undefined) continue;
        const names = Array.isArray(configured) ? configured : [configured];
        const available = names.filter((name) => this.meshes.some(
          (mesh) => mesh.morphTargetDictionary[name] !== undefined,
        ));
        report[key] = Object.freeze({
          configured: names.length,
          available: available.length,
          missing: names.filter((name) => !available.includes(name)),
          status: available.length === names.length ? 'AVAILABLE' : 'INCOMPLETE',
        });
      }
      return Object.freeze(report);
    }

    set(key, weight) {
      return this.setMany([[key, weight]]);
    }

    setMany(updates) {
      if (!Array.isArray(updates) || updates.length === 0) return false;
      const resolvedUpdates = [];
      const nextValues = new Map();
      for (const update of updates) {
        if (!Array.isArray(update) || update.length !== 2) return false;
        const [key, weight] = update;
        const targetNames = this.mappings[key];
        if (!targetNames) return false;
        const normalizedWeight = Math.max(0, Math.min(1, Number(weight)));
        if (!Number.isFinite(normalizedWeight)) {
          throw new TypeError('Morph weight must be a finite number.');
        }
        const normalizedTargets = Array.isArray(targetNames) ? targetNames : [targetNames];
        if (!normalizedTargets.length || normalizedTargets.some((name) => typeof name !== 'string' || !name)) return false;
        for (const targetName of new Set(normalizedTargets)) {
          const matches = [];
          for (const mesh of this.meshes) {
            const index = mesh.morphTargetDictionary[targetName];
            if (index === undefined) continue;
            matches.push({ mesh, index, weight: normalizedWeight });
          }
          if (matches.length === 0) return false;
          resolvedUpdates.push(...matches);
        }
        nextValues.set(key, normalizedWeight);
      }
      // Resolve every key and target before mutating any mesh so grouped updates are atomic.
      for (const { mesh, index, weight } of resolvedUpdates) {
        mesh.morphTargetInfluences[index] = weight;
      }
      for (const [key, weight] of nextValues) this.values.set(key, weight);
      return true;
    }

    clear() {
      for (const key of this.values.keys()) this.set(key, 0);
      this.values.clear();
    }
  }

  class ExpressionController extends MorphTargetController {
    constructor(root, { expressions = {}, gaze = {} } = {}) {
      super(root, { ...expressions, ...gaze });
      this.expressionKeys = new Set(Object.keys(expressions));
      this.gazeKeys = new Set(Object.keys(gaze));
      this.currentExpression = null;
      this.expressionTransition = null;
    }

    setExpression(name, intensity = 1) {
      const neutral = name === 'neutral' || name === 'unavailable' || name === null;
      if (!neutral && !this.expressionKeys.has(name)) return false;
      const updates = [...this.expressionKeys].map((key) => [key, !neutral && key === name ? intensity : 0]);
      const applied = updates.length === 0 ? neutral : this.setMany(updates);
      if (applied) {
        this.expressionTransition = null;
        this.currentExpression = name;
      }
      return applied;
    }

    transitionTo(name, durationSeconds = 0.22) {
      const neutral = name === 'neutral' || name === 'unavailable' || name === null;
      if (!neutral && !this.expressionKeys.has(name)) return false;
      const duration = Number(durationSeconds);
      if (!Number.isFinite(duration) || duration < 0) throw new TypeError('Expression transition duration must be a non-negative finite number.');
      if (duration === 0) return this.setExpression(name);

      const from = new Map();
      const to = new Map();
      for (const key of this.expressionKeys) {
        from.set(key, this.values.get(key) ?? 0);
        to.set(key, !neutral && key === name ? 1 : 0);
      }
      this.expressionTransition = {
        name: neutral ? name : name,
        duration,
        elapsed: 0,
        from,
        to,
      };
      return true;
    }

    update(deltaSeconds) {
      const transition = this.expressionTransition;
      if (!transition) return false;
      const delta = Number(deltaSeconds);
      if (!Number.isFinite(delta) || delta < 0) throw new TypeError('Expression delta must be a non-negative finite number.');
      transition.elapsed = Math.min(transition.duration, transition.elapsed + delta);
      const t = transition.elapsed / transition.duration;
      const eased = t * t * (3 - 2 * t);
      for (const key of this.expressionKeys) {
        const start = transition.from.get(key) ?? 0;
        const end = transition.to.get(key) ?? 0;
        this.set(key, start + (end - start) * eased);
      }
      if (t >= 1) {
        this.currentExpression = transition.name;
        this.expressionTransition = null;
      }
      return true;
    }

    setGaze(direction, intensity = 1) {
      const key = this.gazeKeys.has(direction) ? direction : `look_${direction}`;
      return this.gazeKeys.has(key) && this.set(key, intensity);
    }

    setBlink(intensity = 1) {
      if (!this.gazeKeys.has('blinkLeft') || !this.gazeKeys.has('blinkRight')) return false;
      return this.setMany([
        ['blinkLeft', intensity],
        ['blinkRight', intensity],
      ]);
    }
  }

  class BlinkController {
    constructor({ expression, random = Math.random, minInterval = 2.8, maxInterval = 5.4, duration = 0.18 } = {}) {
      if (!expression || typeof expression.setBlink !== 'function') {
        throw new TypeError('BlinkController requires an expression controller with setBlink().');
      }
      if (typeof random !== 'function' || !Number.isFinite(minInterval)
        || !Number.isFinite(maxInterval) || minInterval <= 0 || maxInterval < minInterval
        || !Number.isFinite(duration) || duration <= 0) {
        throw new TypeError('BlinkController timing configuration is invalid.');
      }
      this.expression = expression;
      this.random = random;
      this.minInterval = minInterval;
      this.maxInterval = maxInterval;
      this.duration = duration;
      this.blinkElapsed = null;
      this.nextBlink = this.nextInterval();
      this.disposed = false;
    }

    nextInterval() {
      const sample = Math.max(0, Math.min(1, Number(this.random()) || 0));
      return this.minInterval + sample * (this.maxInterval - this.minInterval);
    }

    update(deltaSeconds) {
      if (this.disposed) return false;
      const delta = Number(deltaSeconds);
      if (!Number.isFinite(delta) || delta < 0) throw new TypeError('Blink delta must be a non-negative finite number.');
      if (this.blinkElapsed === null) {
        this.nextBlink -= delta;
        if (this.nextBlink > 0) return false;
        this.blinkElapsed = 0;
      } else {
        this.blinkElapsed += delta;
      }

      const progress = Math.min(1, this.blinkElapsed / this.duration);
      const linearWeight = progress <= 0.5 ? progress * 2 : (1 - progress) * 2;
      const intensity = linearWeight * linearWeight * (3 - 2 * linearWeight);
      this.expression.setBlink(intensity);
      if (progress >= 1) {
        this.expression.setBlink(0);
        this.blinkElapsed = null;
        this.nextBlink = this.nextInterval();
      }
      return true;
    }

    dispose() {
      if (this.disposed) return;
      this.expression.setBlink(0);
      this.disposed = true;
    }
  }

  class LipSyncTimelineController {
    constructor(visemeController) {
      if (!visemeController || typeof visemeController.setViseme !== 'function'
        || typeof visemeController.clear !== 'function') {
        throw new TypeError('LipSyncTimelineController requires a viseme controller.');
      }
      this.visemeController = visemeController;
      this.cues = [];
      this.lastAudioTime = null;
    }

    setTimeline(cues) {
      if (!Array.isArray(cues) || cues.length > 10000) {
        throw new TypeError('Lip-sync cues must be an array of at most 10000 entries.');
      }
      const normalized = cues.map((cue, index) => {
        const time = Number(cue?.time);
        const viseme = cue?.viseme;
        const weight = cue?.weight === undefined ? 1 : Number(cue.weight);
        if (!Number.isFinite(time) || time < 0) {
          throw new TypeError(`Lip-sync cue ${index} has an invalid audio timestamp.`);
        }
        if (typeof viseme !== 'string' || !this.visemeController.visemeKeys.has(viseme)) {
          throw new TypeError(`Lip-sync cue ${index} references an unavailable viseme.`);
        }
        if (!Number.isFinite(weight) || weight < 0 || weight > 1) {
          throw new TypeError(`Lip-sync cue ${index} has an invalid weight.`);
        }
        return Object.freeze({ time, viseme, weight });
      }).sort((a, b) => a.time - b.time);
      for (let index = 1; index < normalized.length; index += 1) {
        if (normalized[index].time === normalized[index - 1].time) {
          throw new TypeError('Lip-sync cue timestamps must be unique.');
        }
      }
      this.cues = normalized;
      this.lastAudioTime = null;
      this.visemeController.clear();
      return this.cues.length;
    }

    update(audioTimeSeconds) {
      const time = Number(audioTimeSeconds);
      if (!Number.isFinite(time) || time < 0) {
        throw new TypeError('Audio playback time must be a non-negative finite number.');
      }
      this.lastAudioTime = time;
      let low = 0;
      let high = this.cues.length - 1;
      let active = -1;
      while (low <= high) {
        const middle = (low + high) >> 1;
        if (this.cues[middle].time <= time) {
          active = middle;
          low = middle + 1;
        } else {
          high = middle - 1;
        }
      }
      if (active < 0) {
        this.visemeController.clear();
        return null;
      }
      const cue = this.cues[active];
      this.visemeController.setViseme(cue.viseme, cue.weight);
      return cue.viseme;
    }

    cancel() {
      this.cues = [];
      this.lastAudioTime = null;
      this.visemeController.clear();
    }
  }

  class VisemeController extends MorphTargetController {
    constructor(root, mappings = {}) {
      super(root, mappings);
      this.currentViseme = null;
      this.visemeKeys = new Set(Object.keys(mappings));
    }

    setViseme(name, intensity = 1) {
      if (!this.visemeKeys.has(name)) return false;
      const updates = [...this.visemeKeys].map((key) => [key, key === name ? intensity : 0]);
      const applied = updates.length === 0 ? false : this.setMany(updates);
      if (applied) this.currentViseme = intensity > 0 ? name : null;
      return applied;
    }

    clear() {
      super.clear();
      this.currentViseme = null;
    }
  }

  return Object.freeze({
    ASSET_ROOT,
    MODES,
    VISEMES,
    AnimationController,
    BlinkController,
    CharacterLifecycleManager,
    CharacterLoader,
    CharacterManifest,
    CharacterRegistry,
    CharacterSceneManager,
    ExpressionController,
    LipSyncTimelineController,
    MorphTargetController,
    ResourceManager,
    VisemeController,
    localAssetPath,
  });
});
