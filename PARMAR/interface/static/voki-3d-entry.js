import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import * as Characters from './voki-character-runtime.js';

const CATALOG_URL = '/static/assets/voki/characters.json';

class VOKKI3DRuntime {
  constructor({ host, canvas, characterId = null }) {
    this.host = host;
    this.canvas = canvas;
    this.characterId = characterId;
    this.renderer = null;
    this.clock = new THREE.Clock();
    this.frame = 0;
    this.isActive = true;
    this.resizeObserver = null;
    this.disposed = false;
    this.motion = !window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    this.records = new Map();
    this.registry = new Characters.CharacterRegistry();
    this.resourceManager = new Characters.ResourceManager();
    this.lifecycle = null;
    this.sceneManager = null;
    this.primarySpeakerId = null;
    this.selectionGeneration = 0;
    this.gazeTarget = new THREE.Vector2(0, 0);
    this.gazeCurrent = new THREE.Vector2(0, 0);
    this.onPointerMove = (event) => {
      if (this.isSmallViewport || event.pointerType === 'touch') return;
      const bounds = this.host.getBoundingClientRect();
      if (!bounds.width || !bounds.height) return;
      this.gazeTarget.set(
        THREE.MathUtils.clamp(((event.clientX - bounds.left) / bounds.width - 0.5) * 2, -1, 1),
        THREE.MathUtils.clamp(((event.clientY - bounds.top) / bounds.height - 0.5) * 2, -1, 1),
      );
    };
    this.onPointerLeave = () => this.gazeTarget.set(0, 0);
    this.onContextLost = (event) => {
      event.preventDefault();
      cancelAnimationFrame(this.frame);
      this.host.dataset.avatar3dStatus = 'unavailable';
      const status = this.host.querySelector('[data-voki-3d-status]');
      if (status) {
        status.hidden = false;
        status.dataset.state = 'unavailable';
        status.textContent = '3D rendering stopped because this device lost its graphics context. Reopen VOKKI to try again.';
      }
    };
  }

  async start() {
    if (!this.host || !this.canvas || !('WebGLRenderingContext' in window)) return false;
    try {
      const isSmallViewport = window.matchMedia('(max-width: 760px)').matches;
      this.renderer = new THREE.WebGLRenderer({
        canvas: this.canvas,
        alpha: true,
        antialias: !isSmallViewport,
        powerPreference: isSmallViewport ? 'low-power' : 'default',
      });
      this.isSmallViewport = isSmallViewport;
      this.renderer.outputColorSpace = THREE.SRGBColorSpace;
      this.renderer.setClearColor(0x000000, 0);
      this.scene = new THREE.Scene();
      this.camera = new THREE.PerspectiveCamera(30, 1, 0.1, 100);
      this.camera.position.set(0, 1.22, 4.9);
      this.camera.lookAt(0, 1.17, 0);
      this.scene.add(new THREE.HemisphereLight(0xe8e2d8, 0x242326, 1.7));
      const key = new THREE.DirectionalLight(0xf1d1ad, 2.3);
      key.position.set(-2, 4, 4);
      this.scene.add(key);
      const rim = new THREE.DirectionalLight(0xcbd1d2, 1.1);
      rim.position.set(2, 3, -3);
      this.scene.add(rim);
      this.canvas.addEventListener('webglcontextlost', this.onContextLost);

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
      await this.selectCharacter(this.characterId || defaultCharacter);
      this.resizeObserver = new ResizeObserver(() => this.resize());
      this.resizeObserver.observe(this.host);
      if (!this.isSmallViewport) {
        this.host.addEventListener('pointermove', this.onPointerMove, { passive: true });
        this.host.addEventListener('pointerleave', this.onPointerLeave, { passive: true });
      }
      this.resize();
      this.canvas.hidden = false;
      this.renderer.render(this.scene, this.camera);
      if (this.motion && this.isActive) this.animate();
      this.host.dataset.avatar3dStatus = 'ready';
      return true;
    } catch (error) {
      this.canvas.hidden = true;
      this.host.dataset.avatar3dStatus = 'unavailable';
      const status = this.host.querySelector('[data-voki-3d-status]');
      if (status) {
        status.hidden = false;
        status.dataset.state = 'unavailable';
        status.textContent = 'The local 3D character could not be loaded. Try opening VOKKI again.';
      }
      console.error('VOKKI 3D runtime unavailable.', error);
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
      blink: null,
      viseme: new Characters.VisemeController(model, manifest.visemes),
    };
    record.blink = new Characters.NaturalBlinkController(record.expression);
    this.records.set(id, record);
    record.animation.play('idle', 0);
    this.sceneManager.layout();
    this.updateCameraFraming();
  }

  async loadCharacter(id) {
    return this.lifecycle.load(id);
  }

  async selectCharacter(id) {
    const generation = ++this.selectionGeneration;
    const previousId = this.primarySpeakerId;
    const instance = await this.loadCharacter(id);
    if (!instance || this.disposed || generation !== this.selectionGeneration) return false;
    this.sceneManager.select(id);
    this.primarySpeakerId = id;
    this.host.dataset.avatarKind = `${id}-3d`;
    this.host.dataset.avatarCharacter = id;
    this.host.dataset.avatarAppearance = `${id}-3d`;
    this.updateCameraFraming();
    if (previousId && previousId !== id) await this.unloadCharacter(previousId);
    return true;
  }

  setMode(mode) {
    const selectedMode = this.sceneManager.setMode(mode);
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

  setGazeVector(horizontal = 0, vertical = 0, intensity = 1) {
    return this.primaryRecord()?.expression.setGazeVector(horizontal, vertical, intensity) || false;
  }

  setViseme(name, intensity = 1) {
    return this.primaryRecord()?.viseme.setViseme(name, intensity) || false;
  }

  setPhoneme(phoneme, intensity = 1) {
    const viseme = Characters.visemeForPhoneme(phoneme);
    return viseme ? this.setViseme(viseme, intensity) : false;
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
    record?.blink?.dispose();
    record?.animation.dispose();
    const unloaded = await this.lifecycle.unload(id);
    this.records.delete(id);
    if (this.primarySpeakerId === id) {
      this.primarySpeakerId = null;
      this.host.dataset.avatarKind = 'unavailable';
      this.host.dataset.avatarCharacter = '';
      this.host.dataset.avatarAppearance = 'unavailable';
    }
    this.updateCameraFraming();
    return unloaded;
  }

  attachHost(host) {
    if (!host || this.disposed || !this.renderer) return false;
    if (this.host === host) {
      this.resume();
      return true;
    }
    const targetCanvas = host.querySelector('[data-voki-3d-canvas]');
    if (!targetCanvas) return false;

    this.pause();
    this.host.removeEventListener('pointermove', this.onPointerMove);
    this.host.removeEventListener('pointerleave', this.onPointerLeave);
    this.resizeObserver?.disconnect();
    if (this.canvas.parentElement === this.host) {
      const placeholder = this.host.ownerDocument.createElement('canvas');
      placeholder.className = this.canvas.className;
      placeholder.dataset.voki3dCanvasSlot = '';
      placeholder.setAttribute('aria-label', this.canvas.getAttribute('aria-label') || 'VOKKI 3D character');
      placeholder.hidden = true;
      this.canvas.replaceWith(placeholder);
    }
    targetCanvas.replaceWith(this.canvas);
    this.host = host;
    this.canvas.hidden = false;
    this.host.dataset.avatar3dStatus = 'ready';
    this.host.dataset.avatarKind = `${this.primarySpeakerId}-3d`;
    this.host.dataset.avatarCharacter = this.primarySpeakerId;
    this.host.dataset.avatarAppearance = `${this.primarySpeakerId}-3d`;
    this.resizeObserver?.observe(this.host);
    if (!this.isSmallViewport) {
      this.host.addEventListener('pointermove', this.onPointerMove, { passive: true });
      this.host.addEventListener('pointerleave', this.onPointerLeave, { passive: true });
    }
    this.gazeTarget.set(0, 0);
    this.gazeCurrent.set(0, 0);
    this.resume();
    return true;
  }

  pause() {
    this.isActive = false;
    if (this.frame) cancelAnimationFrame(this.frame);
    this.frame = 0;
  }

  resume() {
    if (this.disposed || !this.renderer) return false;
    this.isActive = true;
    this.resize();
    this.renderer.render(this.scene, this.camera);
    if (this.motion && !this.frame) this.animate();
    return true;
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
    const pixelBudget = this.isSmallViewport ? 2_000_000 : 4_500_000;
    const pixelRatioLimit = Math.min(
      this.isSmallViewport ? 1.25 : 1.75,
      Math.sqrt(pixelBudget / (width * height)),
    );
    const pixelRatio = Math.max(0.75, Math.min(window.devicePixelRatio || 1, pixelRatioLimit));
    if (this.renderer.getPixelRatio() !== pixelRatio) this.renderer.setPixelRatio(pixelRatio);
    this.renderer.setSize(width, height, false);
    this.camera.aspect = width / height;
    this.camera.updateProjectionMatrix();
  }

  animate() {
    if (this.disposed || !this.renderer || !this.isActive) return;
    this.frame = requestAnimationFrame(() => this.animate());
    const delta = Math.min(this.clock.getDelta(), 0.05);
    this.gazeCurrent.lerp(this.gazeTarget, 1 - Math.exp(-delta * 5));
    for (const record of this.records.values()) {
      record.animation.update(delta);
      record.blink?.update(delta);
      record.expression.setGazeVector(this.gazeCurrent.x, this.gazeCurrent.y, 0.42);
    }
    this.renderer.render(this.scene, this.camera);
  }

  async disposeResources() {
    if (this.lifecycle) await this.lifecycle.unloadAll();
    for (const record of this.records.values()) {
      record.blink?.dispose();
      record.animation.dispose();
    }
    this.records.clear();
  }

  async dispose() {
    if (this.disposed) return;
    this.disposed = true;
    this.pause();
    this.resizeObserver?.disconnect();
    this.host?.removeEventListener('pointermove', this.onPointerMove);
    this.host?.removeEventListener('pointerleave', this.onPointerLeave);
    this.canvas?.removeEventListener('webglcontextlost', this.onContextLost);
    await this.disposeResources();
    this.renderer?.dispose();
    this.renderer = null;
  }
}

window.PARMARVOKKI3D = Object.freeze({ ...Characters, VOKKI3DRuntime });
