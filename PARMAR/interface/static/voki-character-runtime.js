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
      this.mappings = mappings;
      this.meshes = [];
      root?.traverse?.((object) => {
        if (object.morphTargetDictionary && object.morphTargetInfluences) this.meshes.push(object);
      });
      this.values = new Map();
    }

    set(key, weight) {
      const targetNames = this.mappings[key];
      if (!targetNames) return false;
      const normalizedWeight = Math.max(0, Math.min(1, Number(weight)));
      if (!Number.isFinite(normalizedWeight)) throw new TypeError('Morph weight must be a finite number.');
      for (const targetName of targetNames) {
        let found = false;
        for (const mesh of this.meshes) {
          const index = mesh.morphTargetDictionary[targetName];
          if (index === undefined) continue;
          mesh.morphTargetInfluences[index] = normalizedWeight;
          found = true;
        }
        if (!found) return false;
      }
      this.values.set(key, normalizedWeight);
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
      this.gazeTargets = new Map();
      this.gazeCurrent = new Map();
      for (const key of this.gazeKeys) {
        if (!key.startsWith('blink')) {
          this.gazeTargets.set(key, 0);
          this.gazeCurrent.set(key, 0);
        }
      }
      this.blinkCountdown = 2.8;
      this.blinkElapsed = null;
      this.blinkDuration = 0.16;
      this.blinkCycle = 0;
    }

    update(deltaSeconds) {
      const delta = Math.max(0, Number(deltaSeconds) || 0);
      const gazeDamping = Math.min(1, delta * 12);
      for (const [key, target] of this.gazeTargets) {
        const current = this.gazeCurrent.get(key) || 0;
        const next = current + ((target - current) * gazeDamping);
        const settled = Math.abs(target - next) < 0.001 ? target : next;
        if (settled !== current) this.set(key, settled);
        this.gazeCurrent.set(key, settled);
      }
      if (!this.gazeKeys.has('blink')) return;
      if (this.blinkElapsed === null) {
        this.blinkCountdown -= delta;
        if (this.blinkCountdown > 0) return;
        this.blinkElapsed = Math.max(0, -this.blinkCountdown);
      } else {
        this.blinkElapsed += delta;
      }
      const progress = Math.min(1, this.blinkElapsed / this.blinkDuration);
      this.set('blink', Math.sin(Math.PI * progress));
      if (progress >= 1) {
        this.set('blink', 0);
        this.blinkElapsed = null;
        this.blinkCycle += 1;
        this.blinkCountdown = 3.2 + ((this.blinkCycle % 3) * 0.45);
      }
    }

    setExpression(name, intensity = 1) {
      for (const key of this.expressionKeys) this.set(key, 0);
      if (name === 'neutral' || name === 'unavailable' || name === null) {
        this.currentExpression = name;
        return true;
      }
      if (!this.expressionKeys.has(name)) return false;
      const applied = this.set(name, intensity);
      if (applied) this.currentExpression = name;
      return applied;
    }

    setGaze(direction, intensity = 1) {
      if (direction === 'center' || direction === 'neutral') {
        for (const key of this.gazeTargets.keys()) this.gazeTargets.set(key, 0);
        return true;
      }
      const key = this.gazeKeys.has(direction) ? direction : `look_${direction}`;
      if (!this.gazeKeys.has(key)) return false;
      if (key.startsWith('blink')) return this.set(key, intensity);
      const weight = Math.max(0, Math.min(1, Number(intensity)));
      if (!Number.isFinite(weight)) throw new TypeError('Gaze intensity must be a finite number.');
      for (const gazeKey of this.gazeTargets.keys()) {
        this.gazeTargets.set(gazeKey, gazeKey === key ? weight : 0);
      }
      return true;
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
      for (const key of this.visemeKeys) {
        if (key !== name) this.set(key, 0);
      }
      const applied = this.set(name, intensity);
      this.currentViseme = applied && intensity > 0 ? name : null;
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
    CharacterLifecycleManager,
    CharacterLoader,
    CharacterManifest,
    CharacterRegistry,
    CharacterSceneManager,
    ExpressionController,
    MorphTargetController,
    ResourceManager,
    VisemeController,
    localAssetPath,
  });
});
