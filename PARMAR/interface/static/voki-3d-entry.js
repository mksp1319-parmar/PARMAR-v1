import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import * as Characters from './voki-character-runtime.js';

const CATALOG_URL = '/static/assets/voki/characters.json';

class VOKKI3DRuntime {
  constructor({ host, canvas }) {
    this.host = host;
    this.canvas = canvas;
    this.defaultImage = host?.querySelector('[data-voki-default-image]') || null;
    this.renderer = null;
    this.clock = new THREE.Clock();
    this.frame = 0;
    this.resizeObserver = null;
    this.disposed = false;
    this.motion = !window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    this.records = new Map();
    this.registry = new Characters.CharacterRegistry();
    this.resourceManager = new Characters.ResourceManager();
    this.lifecycle = null;
    this.sceneManager = null;
    this.primarySpeakerId = null;
    this.characterControl = null;
    this.modeControl = null;
  }

  async start() {
    if (!this.host || !this.canvas || !window.matchMedia('(min-width: 901px)').matches
      || !('WebGLRenderingContext' in window)) return false;
    try {
      this.renderer = new THREE.WebGLRenderer({ canvas: this.canvas, alpha: true, antialias: true });
      this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.75));
      this.renderer.outputColorSpace = THREE.SRGBColorSpace;
      this.renderer.setClearColor(0x000000, 0);
      this.scene = new THREE.Scene();
      this.camera = new THREE.PerspectiveCamera(30, 1, 0.1, 100);
      this.camera.position.set(0, 1.22, 4.9);
      this.scene.add(new THREE.HemisphereLight(0xe8e2d8, 0x242326, 2.0));
      const key = new THREE.DirectionalLight(0xffe2c2, 2.5);
      key.position.set(-2, 4, 4);
      this.scene.add(key);
      const rim = new THREE.DirectionalLight(0xc5d8ff, 1.4);
      rim.position.set(2, 3, -3);
      this.scene.add(rim);

      const catalog = await this.loadCatalog();
      this.sceneManager = new Characters.CharacterSceneManager(this.scene);
      this.lifecycle = new Characters.CharacterLifecycleManager({
        registry: this.registry,
        loader: new Characters.CharacterLoader(new GLTFLoader()),
        sceneManager: this.sceneManager,
        resourceManager: this.resourceManager,
        onLoaded: (character) => this.prepareCharacter(character),
        onStateChange: ({ id, state }) => {
          this.host.dataset[`character${id[0].toUpperCase()}${id.slice(1)}State`] = state.toLowerCase();
        },
      });

      const defaultCharacter = catalog.defaultCharacter;
      await this.selectCharacter(defaultCharacter);
      this.createControls();
      this.resizeObserver = new ResizeObserver(() => this.resize());
      this.resizeObserver.observe(this.host);
      this.resize();
      this.canvas.hidden = false;
      this.renderer.render(this.scene, this.camera);
      if (this.motion) this.animate();
      this.host.dataset.avatar3dStatus = 'ready';
      return true;
    } catch (error) {
      this.canvas.hidden = true;
      this.host.dataset.avatarKind = 'local-default';
      this.host.dataset.avatar3dStatus = 'unavailable';
      this.removeControls();
      console.warn('VOKKI 3D runtime unavailable; preserving the reference avatar.', error);
      await this.disposeResources();
      this.renderer?.dispose();
      this.renderer = null;
      return false;
    }
  }

  async loadCatalog() {
    const response = await fetch(CATALOG_URL, { credentials: 'same-origin', cache: 'force-cache' });
    if (!response.ok) throw new Error(`Character catalog request failed (${response.status}).`);
    const catalog = await response.json();
    if (catalog?.version !== 1 || !Array.isArray(catalog.characters) || !catalog.characters.length) {
      throw new TypeError('VOKKI character catalog is invalid or empty.');
    }
    for (const entry of catalog.characters) {
      const manifestPath = Characters.localAssetPath(entry?.manifest, 'Character manifest');
      const manifestResponse = await fetch(manifestPath, { credentials: 'same-origin', cache: 'force-cache' });
      if (!manifestResponse.ok) {
        throw new Error(`Character manifest request failed (${manifestResponse.status}).`);
      }
      const manifest = this.registry.register(await manifestResponse.json());
      if (entry.id && entry.id !== manifest.id) throw new Error('Character catalog id does not match its manifest.');
    }
    const defaultCharacter = catalog.defaultCharacter;
    this.registry.get(defaultCharacter);
    return { defaultCharacter };
  }

  prepareCharacter({ id, manifest, gltf }) {
    const model = gltf.scene;
    model.updateWorldMatrix(true, true);
    const bounds = new THREE.Box3().setFromObject(model);
    const size = bounds.getSize(new THREE.Vector3());
    const center = bounds.getCenter(new THREE.Vector3());
    const scale = 2.35 / Math.max(size.y, 0.1);
    model.scale.setScalar(scale);
    model.position.set(-center.x * scale, -bounds.min.y * scale, -center.z * scale);

    const mixer = new THREE.AnimationMixer(model);
    const record = {
      manifest,
      gltf,
      animation: new Characters.AnimationController({
        mixer,
        clips: gltf.animations,
        mappings: manifest.animations,
      }),
      expression: new Characters.ExpressionController(model, {
        expressions: manifest.expressions,
        gaze: manifest.gaze,
      }),
      viseme: new Characters.VisemeController(model, manifest.visemes),
    };
    this.records.set(id, record);
    record.animation.play('idle', 0);
    this.sceneManager.layout();
    this.updateCameraFraming();
  }

  async loadCharacter(id) {
    return this.lifecycle.load(id);
  }

  async selectCharacter(id) {
    const instance = await this.loadCharacter(id);
    if (!instance || this.disposed) return false;
    this.sceneManager.select(id);
    this.primarySpeakerId = id;
    this.host.dataset.avatarKind = `${id}-3d`;
    this.host.dataset.avatarCharacter = id;
    this.host.dataset.avatarAppearance = `${id}-3d`;
    if (this.characterControl) this.characterControl.value = id;
    this.updateCameraFraming();
    return true;
  }

  setMode(mode) {
    const selectedMode = this.sceneManager.setMode(mode);
    if (this.modeControl) this.modeControl.value = selectedMode;
    this.updateCameraFraming();
    return selectedMode;
  }

  setPrimarySpeaker(id) {
    this.sceneManager.setPrimarySpeaker(id);
    this.primarySpeakerId = id;
    return id;
  }

  setExpression(name, intensity = 1) {
    return this.primaryRecord()?.expression.setExpression(name, intensity) || false;
  }

  setGaze(direction, intensity = 1) {
    return this.primaryRecord()?.expression.setGaze(direction, intensity) || false;
  }

  setViseme(name, intensity = 1) {
    return this.primaryRecord()?.viseme.setViseme(name, intensity) || false;
  }

  clearViseme() {
    this.primaryRecord()?.viseme.clear();
  }

  playAnimation(name, fadeSeconds) {
    return this.primaryRecord()?.animation.play(name, fadeSeconds) || false;
  }

  primaryRecord() {
    return this.primarySpeakerId ? this.records.get(this.primarySpeakerId) || null : null;
  }

  async unloadCharacter(id) {
    const record = this.records.get(id);
    record?.animation.dispose();
    const unloaded = await this.lifecycle.unload(id);
    this.records.delete(id);
    if (this.primarySpeakerId === id) {
      this.primarySpeakerId = null;
      this.host.dataset.avatarKind = 'local-default';
      this.host.dataset.avatarCharacter = '';
      this.host.dataset.avatarAppearance = 'reference-default';
      if (this.defaultImage) this.defaultImage.hidden = false;
    }
    this.updateCameraFraming();
    return unloaded;
  }

  createControls() {
    if (this.registry.list().length < 2 || !this.host?.ownerDocument) return;
    const documentObject = this.host.ownerDocument;
    const controls = documentObject.createElement('div');
    controls.dataset.vokiCharacterControls = '';
    controls.setAttribute('role', 'group');
    controls.setAttribute('aria-label', 'VOKKI character controls');
    Object.assign(controls.style, {
      position: 'absolute',
      zIndex: '4',
      bottom: '0.5rem',
      left: '50%',
      display: 'flex',
      gap: '0.4rem',
      transform: 'translateX(-50%)',
    });

    const characterLabel = documentObject.createElement('label');
    characterLabel.textContent = 'Character ';
    this.characterControl = documentObject.createElement('select');
    this.characterControl.setAttribute('aria-label', 'Select VOKKI character');
    for (const manifest of this.registry.list()) {
      const option = documentObject.createElement('option');
      option.value = manifest.id;
      option.textContent = manifest.name;
      this.characterControl.append(option);
    }
    this.characterControl.value = this.primarySpeakerId;
    this.characterControl.addEventListener('change', () => {
      this.selectCharacter(this.characterControl.value).catch((error) => {
        console.error('VOKKI character selection failed.', error);
      });
    });
    characterLabel.append(this.characterControl);

    const modeLabel = documentObject.createElement('label');
    modeLabel.textContent = 'Mode ';
    this.modeControl = documentObject.createElement('select');
    this.modeControl.setAttribute('aria-label', 'Select VOKKI character mode');
    for (const mode of Characters.MODES) {
      const option = documentObject.createElement('option');
      option.value = mode;
      option.textContent = mode;
      this.modeControl.append(option);
    }
    this.modeControl.addEventListener('change', () => this.setMode(this.modeControl.value));
    modeLabel.append(this.modeControl);
    controls.append(characterLabel, modeLabel);
    this.host.append(controls);
    this.controls = controls;
  }

  removeControls() {
    this.controls?.remove();
    this.controls = null;
    this.characterControl = null;
    this.modeControl = null;
  }

  updateCameraFraming() {
    if (!this.camera || !this.sceneManager) return;
    const visibleCount = [...this.sceneManager.characters.values()]
      .filter(({ root }) => root.visible).length;
    this.camera.fov = visibleCount > 1 ? Math.min(55, 30 + visibleCount * 5) : 30;
    this.camera.updateProjectionMatrix();
  }

  resize() {
    if (!this.renderer || !this.host) return;
    const width = Math.max(1, this.host.clientWidth);
    const height = Math.max(1, this.host.clientHeight);
    this.renderer.setSize(width, height, false);
    this.camera.aspect = width / height;
    this.camera.updateProjectionMatrix();
  }

  animate() {
    if (this.disposed || !this.renderer) return;
    this.frame = requestAnimationFrame(() => this.animate());
    const delta = Math.min(this.clock.getDelta(), 0.05);
    for (const record of this.records.values()) record.animation.update(delta);
    this.renderer.render(this.scene, this.camera);
  }

  async disposeResources() {
    if (this.lifecycle) await this.lifecycle.unloadAll();
    for (const record of this.records.values()) record.animation.dispose();
    this.records.clear();
  }

  async dispose() {
    if (this.disposed) return;
    this.disposed = true;
    cancelAnimationFrame(this.frame);
    this.resizeObserver?.disconnect();
    this.removeControls();
    await this.disposeResources();
    this.renderer?.dispose();
    this.renderer = null;
  }
}

window.PARMARVOKKI3D = Object.freeze({ ...Characters, VOKKI3DRuntime });
