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

  // Coarse English phoneme-to-viseme groups supported by the 15-shape face contract.
  // These are visual mouth-shape approximations, not acoustic phoneme recognition.
  const PHONEME_VISEMES = Object.freeze({
    P: 'PP', B: 'PP', M: 'PP',
    F: 'FF', V: 'FF',
    TH: 'TH',
    T: 'DD', D: 'DD',
    K: 'kk', G: 'kk', NG: 'kk',
    CH: 'CH', JH: 'CH', SH: 'CH',
    S: 'SS', Z: 'SS',
    N: 'nn',
    R: 'RR',
    AA: 'aa', AE: 'aa', AH: 'aa', AO: 'aa', AW: 'aa',
    EH: 'E', ER: 'E', EY: 'E',
    IH: 'I', IY: 'I',
    OW: 'O', OY: 'O',
    UH: 'U', UW: 'U',
  });

  function visemeForPhoneme(phoneme) {
    if (typeof phoneme !== 'string') return null;
    return PHONEME_VISEMES[phoneme.trim().toUpperCase()] || null;
  }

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
    constructor(scene, spacing = 0.95) {
      if (!scene || typeof scene.add !== 'function' || typeof scene.remove !== 'function') {
        throw new TypeError('CharacterSceneManager requires a Three.js scene.');
      }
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
      records.forEach((record, index) => {
        if (record.root.position) {
          record.root.position.x = record.baseX + (index - (records.length - 1) / 2) * this.spacing;
        }
      });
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
      this.mappings = Object.fromEntries(Object.entries(mappings || {}).map(([key, value]) => [
        key,
        Array.isArray(value) ? value.slice() : (typeof value === 'string' ? [value] : []),
      ]));
      this.meshes = [];
      root?.traverse?.((object) => {
        if (object.morphTargetDictionary && object.morphTargetInfluences) this.meshes.push(object);
      });
      this.values = new Map();
    }

    hasTarget(targetName) {
      return this.meshes.some((mesh) => Number.isInteger(mesh.morphTargetDictionary[targetName]));
    }

    getAvailability() {
      const available = [];
      const missing = {};
      for (const [key, targetNames] of Object.entries(this.mappings)) {
        const absent = targetNames.filter((targetName) => !this.hasTarget(targetName));
        if (absent.length) missing[key] = absent;
        else available.push(key);
      }
      return Object.freeze({
        available: Object.freeze(available),
        missing: Object.freeze(missing),
        complete: available.length === Object.keys(this.mappings).length,
      });
    }

    set(key, weight) {
      const targetNames = this.mappings[key];
      if (!targetNames || targetNames.some((targetName) => !this.hasTarget(targetName))) return false;
      const normalizedWeight = Math.max(0, Math.min(1, Number(weight)));
      if (!Number.isFinite(normalizedWeight)) throw new TypeError('Morph weight must be a finite number.');
      // Validate every target before mutating any mesh so partial face updates cannot occur.
      for (const targetName of targetNames) {
        for (const mesh of this.meshes) {
          const index = mesh.morphTargetDictionary[targetName];
          if (Number.isInteger(index)) mesh.morphTargetInfluences[index] = normalizedWeight;
        }
      }
      this.values.set(key, normalizedWeight);
      return true;
    }

    clear() {
      for (const key of this.values.keys()) this.set(key, 0);
      this.values.clear();
    }
  }

  class NaturalBlinkController {
    constructor(expression, {
      initialDelaySeconds = 2.4,
      minIntervalSeconds = 2.8,
      maxIntervalSeconds = 5.2,
      durationSeconds = 0.16,
      random = Math.random,
    } = {}) {
      if (!expression || typeof expression.setGaze !== 'function') {
        throw new TypeError('Natural blink controller requires an expression controller.');
      }
      if (typeof random !== 'function') throw new TypeError('Blink interval randomizer must be a function.');
      if (!(durationSeconds > 0) || !(minIntervalSeconds > 0) || maxIntervalSeconds < minIntervalSeconds) {
        throw new RangeError('Natural blink timing values are invalid.');
      }
      this.expression = expression;
      this.initialDelaySeconds = Math.max(0, initialDelaySeconds);
      this.minIntervalSeconds = minIntervalSeconds;
      this.maxIntervalSeconds = maxIntervalSeconds;
      this.durationSeconds = durationSeconds;
      this.random = random;
      this.elapsed = 0;
      this.blinkStartedAt = null;
      this.nextBlinkAt = this.initialDelaySeconds;
      this.disposed = false;
    }

    update(deltaSeconds) {
      if (this.disposed) return 0;
      const delta = Number(deltaSeconds);
      if (!Number.isFinite(delta) || delta < 0) throw new TypeError('Blink delta must be a non-negative finite number.');
      this.elapsed += Math.min(delta, 0.1);
      if (this.blinkStartedAt === null && this.elapsed >= this.nextBlinkAt) {
        // Anchor the blink to its scheduled start so the first frame includes
        // elapsed time instead of introducing a one-frame delay.
        this.blinkStartedAt = this.nextBlinkAt;
      }

      let weight = 0;
      if (this.blinkStartedAt !== null) {
        const progress = (this.elapsed - this.blinkStartedAt) / this.durationSeconds;
        if (progress >= 1) {
          this.blinkStartedAt = null;
          const jitter = Math.max(0, Math.min(1, Number(this.random()) || 0));
          this.nextBlinkAt = this.elapsed
            + this.minIntervalSeconds
            + (this.maxIntervalSeconds - this.minIntervalSeconds) * jitter;
        } else {
          weight = Math.sin(Math.PI * Math.max(0, progress));
        }
      }

      this.expression.setGaze('blinkLeft', weight);
      this.expression.setGaze('blinkRight', weight);
      return weight;
    }

    dispose() {
      if (this.disposed) return;
      this.expression.setGaze('blinkLeft', 0);
      this.expression.setGaze('blinkRight', 0);
      this.disposed = true;
    }
  }

  class ExpressionController extends MorphTargetController {
    constructor(root, { expressions = {}, gaze = {} } = {}) {
      super(root, { ...expressions, ...gaze });
      this.expressionKeys = new Set(Object.keys(expressions));
      this.gazeKeys = new Set(Object.keys(gaze));
      this.currentExpression = null;
    }

    getAvailability() {
      const base = super.getAvailability();
      const group = (keys) => ({
        available: Object.freeze(base.available.filter((key) => keys.has(key))),
        missing: Object.freeze(Object.fromEntries(
          Object.entries(base.missing).filter(([key]) => keys.has(key)),
        )),
      });
      return Object.freeze({
        expressions: Object.freeze(group(this.expressionKeys)),
        gaze: Object.freeze(group(this.gazeKeys)),
      });
    }

    setExpression(name, intensity = 1) {
      if (name === 'neutral' || name === 'unavailable' || name === null) {
        for (const key of this.expressionKeys) this.set(key, 0);
        this.currentExpression = name;
        return true;
      }
      if (!this.expressionKeys.has(name)) return false;
      if (!this.set(name, intensity)) return false;
      for (const key of this.expressionKeys) {
        if (key !== name) this.set(key, 0);
      }
      this.currentExpression = name;
      return true;
    }

    setGaze(direction, intensity = 1) {
      const key = this.gazeKeys.has(direction) ? direction : `look_${direction}`;
      if (!this.gazeKeys.has(key)) return false;
      const directionalKeys = ['left', 'right', 'up', 'down'];
      for (const other of directionalKeys) {
        if (other !== key && this.gazeKeys.has(other)) this.set(other, 0);
      }
      return this.set(key, intensity);
    }

    setGazeVector(horizontal = 0, vertical = 0, intensity = 1) {
      const x = Math.max(-1, Math.min(1, Number(horizontal)));
      const y = Math.max(-1, Math.min(1, Number(vertical)));
      const strength = Math.max(0, Math.min(1, Number(intensity)));
      if (![x, y, strength].every(Number.isFinite)) {
        throw new TypeError('Gaze vector values must be finite numbers.');
      }
      const requested = [];
      for (const direction of ['left', 'right', 'up', 'down']) {
        if (this.gazeKeys.has(direction)) this.set(direction, 0);
      }
      if (x < -0.02 && this.gazeKeys.has('left')) requested.push(this.set('left', -x * strength));
      if (x > 0.02 && this.gazeKeys.has('right')) requested.push(this.set('right', x * strength));
      if (y < -0.02 && this.gazeKeys.has('up')) requested.push(this.set('up', -y * strength));
      if (y > 0.02 && this.gazeKeys.has('down')) requested.push(this.set('down', y * strength));
      return requested.every(Boolean);
    }
  }

  class VisemeController extends MorphTargetController {
    constructor(root, mappings = {}) {
      // Generated GLBs carry their morph names in glTF targetNames. Discover
      // the standard speech shapes from the loaded model when a manifest has
      // not yet declared an explicit mapping for that viseme.
      const resolvedMappings = { ...mappings };
      root?.traverse?.((object) => {
        const dictionary = object?.morphTargetDictionary;
        if (!dictionary) return;
        for (const name of VISEMES) {
          const targetName = `viseme_${name}`;
          if (
            !Object.prototype.hasOwnProperty.call(resolvedMappings, name)
            && Number.isInteger(dictionary[targetName])
          ) {
            resolvedMappings[name] = targetName;
          }
        }
      });
      super(root, resolvedMappings);
      this.currentViseme = null;
      this.visemeKeys = new Set(Object.keys(resolvedMappings));
    }

    getAvailability() {
      const available = VISEMES.filter((name) => this.visemeKeys.has(name) && this.hasTarget(
        this.mappings[name][0],
      ));
      const missing = VISEMES.filter((name) => !available.includes(name));
      const missingTargets = Object.freeze(Object.fromEntries(missing.map((name) => [
        name,
        (this.mappings[name] || []).filter((targetName) => !this.hasTarget(targetName)),
      ])));
      return Object.freeze({
        available: Object.freeze(available),
        missing: Object.freeze(missing),
        missingTargets,
        complete: available.length === VISEMES.length,
      });
    }

    setViseme(name, intensity = 1) {
      if (!this.visemeKeys.has(name)) return false;
      // Apply the requested viseme before clearing the previous one. If the
      // target is missing, retain the current mouth shape instead of mutating
      // the face and then reporting a failed transition.
      const applied = this.set(name, intensity);
      if (!applied) return false;
      for (const key of this.visemeKeys) {
        if (key !== name) this.set(key, 0);
      }
      this.currentViseme = intensity > 0 ? name : null;
      return true;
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
    CharacterLifecycleManager,
    CharacterLoader,
    CharacterManifest,
    CharacterRegistry,
    CharacterSceneManager,
    ExpressionController,
    MorphTargetController,
    NaturalBlinkController,
    ResourceManager,
    VisemeController,
    localAssetPath,
    visemeForPhoneme,
  });
});
