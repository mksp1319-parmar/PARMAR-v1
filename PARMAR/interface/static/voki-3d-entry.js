import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import * as Characters from './voki-character-runtime.js';

const CATALOG_URL = '/static/assets/voki/characters.json';

function measurePortraitBounds(THREE, model, clips) {
  const leftHand = model.getObjectByName('hand_l');
  const rightHand = model.getObjectByName('hand_r');
  const head = model.getObjectByName('head');
  if (!leftHand || !rightHand || !head) {
    const size = new THREE.Box3().setFromObject(model).getSize(new THREE.Vector3());
    return { top: 2.42, bottom: 0.52, horizontalRadius: size.x / 2, verified: false, samples: 0 };
  }

  const transforms = [];
  model.traverse((object) => {
    transforms.push({
      object,
      position: object.position.clone(),
      quaternion: object.quaternion.clone(),
      scale: object.scale.clone(),
      morphTargetInfluences: object.morphTargetInfluences
        ? [...object.morphTargetInfluences]
        : null,
    });
  });
  const restore = () => {
    for (const state of transforms) {
      state.object.position.copy(state.position);
      state.object.quaternion.copy(state.quaternion);
      state.object.scale.copy(state.scale);
      if (state.morphTargetInfluences && state.object.morphTargetInfluences) {
        state.morphTargetInfluences.forEach((value, index) => {
          state.object.morphTargetInfluences[index] = value;
        });
      }
    }
    model.updateWorldMatrix(true, true);
  };
  const mixer = new THREE.AnimationMixer(model);
  const left = new THREE.Vector3();
  const right = new THREE.Vector3();
  const headPosition = new THREE.Vector3();
  let bottom = Number.POSITIVE_INFINITY;
  let top = Number.NEGATIVE_INFINITY;
  let horizontalRadius = 0;
  let samples = 0;

  try {
    for (const clip of clips || []) {
      if (!Number.isFinite(clip.duration) || clip.duration <= 0) continue;
      restore();
      mixer.stopAllAction();
      const action = mixer.clipAction(clip);
      action.play();
      const sampleCount = Math.max(2, Math.min(48, Math.ceil(clip.duration * 12)));
      for (let index = 0; index <= sampleCount; index += 1) {
        mixer.setTime((clip.duration * index) / sampleCount);
        model.updateWorldMatrix(true, true);
        leftHand.getWorldPosition(left);
        rightHand.getWorldPosition(right);
        head.getWorldPosition(headPosition);
        bottom = Math.min(bottom, left.y, right.y);
        top = Math.max(top, headPosition.y, left.y, right.y);
        horizontalRadius = Math.max(horizontalRadius, Math.abs(left.x), Math.abs(right.x));
        samples += 1;
      }
    }
  } finally {
    mixer.stopAllAction();
    restore();
    mixer.uncacheRoot(model);
  }

  if (!Number.isFinite(bottom) || !Number.isFinite(top)) {
    model.updateWorldMatrix(true, true);
    leftHand.getWorldPosition(left);
    rightHand.getWorldPosition(right);
    head.getWorldPosition(headPosition);
    bottom = Math.min(left.y, right.y);
    top = Math.max(headPosition.y, left.y, right.y);
    horizontalRadius = Math.max(Math.abs(left.x), Math.abs(right.x));
    samples = 1;
  }
  return {
    top: top + 0.20,
    bottom: bottom - 0.18,
    horizontalRadius: horizontalRadius + 0.10,
    verified: true,
    samples,
  };
}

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
      this.camera = new THREE.OrthographicCamera(-1.2, 1.2, 0.71, -0.71, 0.1, 100);
      this.camera.position.set(0, 1.70, 8);
      this.camera.lookAt(0, 1.70, 0);
      this.portraitAspect = 2.35;
      this.portraitFrameHeight = 1.72;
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
      this.sceneManager.setMode('MULTI-CHARACTER');
      await Promise.all(catalog.characterIds.map((id) => this.loadCharacter(id)));
      await this.selectCharacter(this.characterId || defaultCharacter);
      this.resizeObserver = new ResizeObserver(() => this.resize());
      this.resizeObserver.observe(this.host);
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
    return { defaultCharacter, characterIds: catalog.characters.map(({ id }) => id) };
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
    model.userData.vokiLayoutWidth = Math.max(
      size.x * scale,
      portraitBounds.horizontalRadius * 2,
      0.1,
    );
    const sceneRecord = this.sceneManager.characters.get(id);
    if (sceneRecord) sceneRecord.baseX = model.position.x;

    const portraitBounds = measurePortraitBounds(THREE, model, gltf.animations);
    this.host.dataset[`character${id[0].toUpperCase()}${id.slice(1)}PortraitBounds`] = JSON.stringify(portraitBounds);
    const mixer = new THREE.AnimationMixer(model);
    const expression = new Characters.ExpressionController(model, {
      expressions: manifest.expressions,
      gaze: manifest.gaze,
    });
    const morphAudit = {
      expressions: expression.auditMappings(),
      gaze: expression.auditMappings(),
      visemes: new Characters.VisemeController(model, manifest.visemes).auditMappings(),
    };
    this.host.dataset[`character${id[0].toUpperCase()}${id.slice(1)}MorphAudit`] = JSON.stringify(morphAudit);
    const record = {
      manifest,
      gltf,
      animation: new Characters.AnimationController({
        mixer,
        clips: gltf.animations,
        mappings: manifest.animations,
      }),
      expression,
      blink: new Characters.BlinkController({ expression }),
      viseme: new Characters.VisemeController(model, manifest.visemes),
      lipSync: null,
      portraitBounds,
    };
    record.lipSync = new Characters.LipSyncTimelineController(record.viseme);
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
    const instance = await this.loadCharacter(id);
    if (!instance || this.disposed || generation !== this.selectionGeneration) return false;
    this.sceneManager.setMode('MULTI-CHARACTER');
    this.sceneManager.select(id);
    this.primarySpeakerId = id;
    this.host.dataset.avatarKind = 'trio-3d';
    this.host.dataset.avatarCharacter = id;
    this.host.closest('[data-voki-presence]')?.setAttribute('data-voki-trio', 'true');
    this.host.dataset.avatarAppearance = 'trio-3d';
    this.host.dataset.avatarPrimarySpeaker = id;
    this.updateCameraFraming();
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
    this.host.dataset.avatarPrimarySpeaker = id || '';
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
    const record = this.primaryRecord();
    record?.lipSync.cancel();
    record?.viseme.clear();
  }

  setLipSyncTimeline(cues) {
    const record = this.primaryRecord();
    if (!record) return false;
    return record.lipSync.setTimeline(cues);
  }

  syncLipSync(audioTimeSeconds) {
    const record = this.primaryRecord();
    return record ? record.lipSync.update(audioTimeSeconds) : null;
  }

  cancelLipSync() {
    const record = this.primaryRecord();
    if (!record) return false;
    record.lipSync.cancel();
    return true;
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
    record?.blink.dispose();
    record?.lipSync.cancel();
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
    this.host.dataset.avatarKind = 'trio-3d';
    this.host.dataset.avatarCharacter = this.primarySpeakerId;
    this.host.dataset.avatarAppearance = 'trio-3d';
    this.host.dataset.avatarPrimarySpeaker = this.primarySpeakerId || '';
    this.host.closest('[data-voki-presence]')?.setAttribute('data-voki-trio', 'true');
    this.resizeObserver?.observe(this.host);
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
    const groupWidth = Math.max(this.sceneManager.layoutWidth(), 2.8);
    const portraitBounds = [...this.records.values()].map(({ portraitBounds: bounds }) => bounds).filter(Boolean);
    const portraitBottom = portraitBounds.length
      ? Math.min(...portraitBounds.map(({ bottom }) => bottom))
      : 0.65;
    const portraitTop = portraitBounds.length
      ? Math.max(...portraitBounds.map(({ top }) => top))
      : 2.37;
    this.portraitFrameHeight = Math.max(1.45, portraitTop - portraitBottom);
    this.portraitCenterY = (portraitTop + portraitBottom) / 2;
    this.portraitAspect = Math.max(2.35, (groupWidth + 0.16) / this.portraitFrameHeight);
    const halfWidth = this.portraitAspect * this.portraitFrameHeight / 2;
    const halfHeight = this.portraitFrameHeight / 2;
    this.camera.left = -halfWidth;
    this.camera.right = halfWidth;
    this.camera.top = halfHeight;
    this.camera.bottom = -halfHeight;
    this.camera.position.set(0, this.portraitCenterY, 8);
    this.camera.lookAt(0, this.portraitCenterY, 0);
    this.camera.updateProjectionMatrix();
  }

  resize() {
    if (!this.renderer || !this.host) return;
    const hostWidth = Math.max(1, this.host.clientWidth);
    const hostHeight = Math.max(1, this.host.clientHeight);
    const aspect = Math.max(2.35, this.portraitAspect || 2.35);
    const width = Math.max(1, Math.min(hostWidth, hostHeight * aspect));
    const height = Math.max(1, width / aspect);
    this.canvas.style.minHeight = '0';
    this.canvas.style.position = 'absolute';
    this.canvas.style.left = '50%';
    this.canvas.style.top = '50%';
    this.canvas.style.width = `${width}px`;
    this.canvas.style.height = `${height}px`;
    this.canvas.style.transform = 'translate(-50%, -50%)';
    const pixelBudget = this.isSmallViewport ? 2_000_000 : 4_500_000;
    const pixelRatioLimit = Math.min(
      this.isSmallViewport ? 1.25 : 1.75,
      Math.sqrt(pixelBudget / (width * height)),
    );
    const pixelRatio = Math.max(0.75, Math.min(window.devicePixelRatio || 1, pixelRatioLimit));
    if (this.renderer.getPixelRatio() !== pixelRatio) this.renderer.setPixelRatio(pixelRatio);
    this.renderer.setSize(width, height, false);
    this.camera.aspect = aspect;
    this.camera.updateProjectionMatrix();
  }

  animate() {
    if (this.disposed || !this.renderer || !this.isActive) return;
    this.frame = requestAnimationFrame(() => this.animate());
    const delta = Math.min(this.clock.getDelta(), 0.05);
    for (const record of this.records.values()) {
      record.animation.update(delta);
      record.expression.update(delta);
      record.blink.update(delta);
    }
    this.renderer.render(this.scene, this.camera);
  }

  async disposeResources() {
    if (this.lifecycle) await this.lifecycle.unloadAll();
    for (const record of this.records.values()) {
      record.animation.dispose();
      record.blink.dispose();
    }
    this.records.clear();
  }

  async dispose() {
    if (this.disposed) return;
    this.disposed = true;
    this.pause();
    this.resizeObserver?.disconnect();
    this.canvas?.removeEventListener('webglcontextlost', this.onContextLost);
    await this.disposeResources();
    this.renderer?.dispose();
    this.renderer = null;
  }
}

window.PARMARVOKKI3D = Object.freeze({ ...Characters, VOKKI3DRuntime });


class PARMARHomeSpatialRuntime {
  constructor(host) {
    this.host = host;
    this.host.setAttribute('role', 'group');
    this.host.setAttribute('aria-label', 'VOKKI spatial intelligence visualization and PARMAR system controls');
    this.disposed = false;
    this.frame = 0;
    this.clock = new THREE.Clock();
    this.motionAllowed = !window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    this.isVisible = false;
    this.intersectionObserver = null;
    this.lifecycleObserver = null;
    this.workspaceObserver = null;
    this.settingsWorkspaceObserver = null;
    this.activeWorkspaceNodeId = null;
    this.onWorkspaceHistoryChange = () => this.syncActiveWorkspace();
    this.lifecycleState = 'UNKNOWN';
    this.pointer = new THREE.Vector2(0, 0);
    this.dragTarget = new THREE.Vector2(0, 0);
    this.draggingPointerId = null;
    this.lastDragPoint = null;
    this.pointerDownPoint = null;
    this.nodeMeshes = [];
    this.nodeReadouts = {
      lifecycle: {
        label: 'Lifecycle', selector: '#system-lifecycle-value',
        actionLabel: 'Open System Status', destination: { section: 'system' },
      },
      provider: {
        label: 'Provider', selector: '#system-provider-value',
        actionLabel: 'Open Network & Offline', destination: { settingsCategory: 'network-offline' },
      },
      session: {
        label: 'Session', selector: '#system-session-value',
        actionLabel: 'Open Security Settings', destination: { settingsCategory: 'security' },
      },
      aether: {
        label: 'AETHER', selector: '#system-aether-value',
        actionLabel: 'Open AETHER', destination: { section: 'aether' },
      },
    };
    this.selectedNodeId = null;
    this.selectionPanel = null;
    this.nodeControlGroup = null;
    this.nodeControlStyle = null;
    this.onDocumentVisibilityChange = () => this.syncActivity();
    this.onPointerDown = (event) => {
      if (event.button !== 0 || event.isPrimary === false) return;
      if (event.target?.closest?.('button, a, input, textarea, select, [role="button"]')) return;
      this.draggingPointerId = event.pointerId;
      this.pointerDownPoint = { x: event.clientX, y: event.clientY };
      this.lastDragPoint = { x: event.clientX, y: event.clientY };
      try { this.host.setPointerCapture(event.pointerId); } catch (_) {}
      this.host.dataset.spatialInteraction = 'dragging';
    };
    this.onPointerMove = (event) => {
      const rect = this.host.getBoundingClientRect();
      this.pointer.x = ((event.clientX - rect.left) / Math.max(1, rect.width) - 0.5) * 2;
      this.pointer.y = -((event.clientY - rect.top) / Math.max(1, rect.height) - 0.5) * 2;
      if (this.draggingPointerId !== event.pointerId || !this.lastDragPoint) return;
      const dx = event.clientX - this.lastDragPoint.x;
      const dy = event.clientY - this.lastDragPoint.y;
      this.dragTarget.y = Math.max(-1.1, Math.min(1.1, this.dragTarget.y + dx * 0.006));
      this.dragTarget.x = Math.max(-0.65, Math.min(0.65, this.dragTarget.x + dy * 0.006));
      this.lastDragPoint = { x: event.clientX, y: event.clientY };
    };
    this.onPointerEnd = (event) => {
      if (this.draggingPointerId !== event.pointerId) return;
      const start = this.pointerDownPoint;
      const distance = start ? Math.hypot(event.clientX - start.x, event.clientY - start.y) : Infinity;
      if (distance <= 9) this.selectNodeAt(event);
      this.draggingPointerId = null;
      this.pointerDownPoint = null;
      this.lastDragPoint = null;
      if (this.host.hasPointerCapture?.(event.pointerId)) {
        try { this.host.releasePointerCapture(event.pointerId); } catch (_) {}
      }
      this.host.dataset.spatialInteraction = 'idle';
    };
    this.mount();
  }

  mount() {
    if (!this.host || !('WebGLRenderingContext' in window)) return false;
    try {
      this.canvas = document.createElement('canvas');
      this.canvas.className = 'home-spatial-canvas';
      this.canvas.setAttribute('aria-hidden', 'true');
      this.canvas.style.cssText = 'position:absolute;inset:0;width:100%;height:100%;z-index:1;pointer-events:none;opacity:.92';
      this.host.prepend(this.canvas);
      this.renderer = new THREE.WebGLRenderer({
        canvas: this.canvas,
        alpha: true,
        antialias: false,
        powerPreference: 'low-power',
        premultipliedAlpha: true,
      });
      this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.35));
      this.renderer.setClearColor(0x000000, 0);
      this.scene = new THREE.Scene();
      this.camera = new THREE.PerspectiveCamera(38, 1, 0.1, 40);
      this.camera.position.set(0, 0, 7.8);

      this.core = new THREE.Group();
      this.scene.add(this.core);
      const cyan = new THREE.MeshBasicMaterial({ color: 0x56c9ff, transparent: true, opacity: 0.72, wireframe: true });
      const pale = new THREE.MeshBasicMaterial({ color: 0xb5eaff, transparent: true, opacity: 0.34, wireframe: true });
      const glow = new THREE.MeshBasicMaterial({ color: 0x168ee8, transparent: true, opacity: 0.12 });
      this.lifecycleMaterials = { cyan, pale, glow };
      const shell = new THREE.Mesh(new THREE.IcosahedronGeometry(1.12, 2), cyan);
      const inner = new THREE.Mesh(new THREE.IcosahedronGeometry(0.72, 1), pale);
      const nucleus = new THREE.Mesh(new THREE.IcosahedronGeometry(0.34, 2), glow);
      this.core.add(shell, inner, nucleus);

      this.rings = [];
      for (let i = 0; i < 3; i += 1) {
        const ring = new THREE.Mesh(
          new THREE.TorusGeometry(1.48 + i * 0.22, 0.006 + i * 0.001, 5, 112),
          new THREE.MeshBasicMaterial({ color: i === 1 ? 0x9adfff : 0x3caeff, transparent: true, opacity: 0.46 - i * 0.08 }),
        );
        ring.rotation.set(0.7 + i * 0.42, 0.25 + i * 0.35, i * 0.8);
        this.core.add(ring);
        this.rings.push(ring);
      }

      const particleCount = 160;
      const positions = new Float32Array(particleCount * 3);
      for (let i = 0; i < particleCount; i += 1) {
        const radius = 1.7 + Math.random() * 1.35;
        const angle = Math.random() * Math.PI * 2;
        positions[i * 3] = Math.cos(angle) * radius;
        positions[i * 3 + 1] = (Math.random() - 0.5) * 3.2;
        positions[i * 3 + 2] = Math.sin(angle) * radius * 0.45;
      }
      const particleGeometry = new THREE.BufferGeometry();
      particleGeometry.setAttribute('position', new THREE.BufferAttribute(positions, 3));
      this.particles = new THREE.Points(
        particleGeometry,
        new THREE.PointsMaterial({ color: 0x8bd8ff, size: 0.018, transparent: true, opacity: 0.7, sizeAttenuation: true }),
      );
      this.core.add(this.particles);
      this.mountSpatialNodes();

      this.host.addEventListener('pointerdown', this.onPointerDown);
      this.host.addEventListener('pointermove', this.onPointerMove, { passive: true });
      this.host.addEventListener('pointerup', this.onPointerEnd);
      this.host.addEventListener('pointercancel', this.onPointerEnd);
      this.lifecycleObserver = new MutationObserver(() => this.setLifecycleState(document.body.dataset.vokiState || 'UNKNOWN'));
      this.lifecycleObserver.observe(document.body, { attributes: true, attributeFilter: ['data-voki-state'] });
      this.setLifecycleState(document.body.dataset.vokiState || 'UNKNOWN');
      this.resizeObserver = new ResizeObserver(() => this.resize());
      this.resizeObserver.observe(this.host);
      if ('IntersectionObserver' in window) {
        this.intersectionObserver = new IntersectionObserver((entries) => {
          this.isVisible = entries.some(entry => entry.isIntersecting && entry.intersectionRatio > 0);
          this.syncActivity();
        }, { threshold: [0, 0.05] });
        this.intersectionObserver.observe(this.host);
      } else {
        this.isVisible = true;
      }
      document.addEventListener('visibilitychange', this.onDocumentVisibilityChange);
      this.resize();
      this.host.dataset.spatialEngine = 'webgl-ready';
      this.syncActivity();
      return true;
    } catch (_) {
      this.host.dataset.spatialEngine = 'fallback';
      this.dispose();
      return false;
    }
  }

  mountSpatialNodes() {
    this.raycaster = new THREE.Raycaster();
    this.selectionPanel = document.createElement('div');
    this.selectionPanel.className = 'home-spatial-readout';
    this.selectionPanel.setAttribute('role', 'region');
    this.selectionPanel.setAttribute('aria-label', 'Selected PARMAR system node details');
    this.selectionPanel.setAttribute('aria-live', 'polite');
    this.selectionPanel.style.cssText = [
      'position:absolute', 'top:10px', 'left:10px', 'z-index:4',
      'display:none', 'grid-template-columns:minmax(0,1fr)', 'gap:6px',
      'width:min(260px,calc(100% - 20px))', 'max-height:calc(100% - 20px)', 'overflow:auto',
      'padding:12px 14px', 'border:1px solid rgba(128,199,239,.38)', 'border-radius:14px',
      'background:rgba(5,13,23,.94)', 'backdrop-filter:blur(16px)',
      'box-shadow:0 12px 32px rgba(0,0,0,.34)', 'color:#e7f5ff',
      'font:500 12px/1.5 system-ui,sans-serif', 'pointer-events:auto',
    ].join(';');
    this.readoutTitle = document.createElement('span');
    this.readoutTitle.style.cssText = 'color:#8fcff2;font-size:10px;letter-spacing:.12em;text-transform:uppercase';
    this.readoutValue = document.createElement('strong');
    this.readoutValue.style.cssText = 'font-size:14px;font-weight:650;overflow-wrap:anywhere';
    this.readoutDescription = document.createElement('p');
    this.readoutDescription.style.cssText = 'margin:2px 0;color:rgba(225,239,250,.82);font-size:12px;line-height:1.5';
    this.readoutSource = document.createElement('span');
    this.readoutSource.style.cssText = 'color:#9bb5c8;font-size:10px;letter-spacing:.04em';
    this.readoutAction = document.createElement('button');
    this.readoutAction.type = 'button';
    this.readoutAction.textContent = 'Open System Status';
    this.readoutAction.setAttribute('aria-label', 'Open the PARMAR System Status page');
    this.readoutAction.style.cssText = [
      'justify-self:start', 'margin-top:3px', 'padding:7px 10px',
      'border:1px solid rgba(143,207,242,.42)', 'border-radius:9px',
      'background:rgba(36,74,98,.42)', 'color:#e7f5ff',
      'font:600 11px/1.3 system-ui,sans-serif', 'cursor:pointer',
    ].join(';');
    this.readoutAction.addEventListener('click', () => {
      if (!this.navigateToNodeDestination(this.selectedNodeId)) {
        this.readoutSource.textContent = 'Destination unavailable in this build.';
        this.readoutAction.disabled = true;
      }
    });
    this.selectionPanel.append(
      this.readoutTitle, this.readoutValue, this.readoutDescription, this.readoutSource, this.readoutAction,
    );
    this.host.append(this.selectionPanel);

    this.nodeControlStyle = document.createElement('style');
    this.nodeControlStyle.textContent = [
      '.home-spatial-node-controls{position:absolute;z-index:4;left:50%;bottom:10px;transform:translateX(-50%);display:flex;flex-wrap:wrap;justify-content:center;gap:6px;width:calc(100% - 20px);pointer-events:auto}',
      '.home-spatial-node-control{min-height:34px;padding:7px 10px;border:1px solid rgba(143,207,242,.38);border-radius:999px;background:rgba(5,13,23,.88);color:#e7f5ff;font:600 11px/1.2 system-ui,sans-serif;cursor:pointer;backdrop-filter:blur(12px)}',
      '.home-spatial-node-control[aria-pressed="true"]{border-color:#9bdcff;background:rgba(34,83,112,.94);box-shadow:0 0 0 1px rgba(155,220,255,.2)}',
      '.home-spatial-node-control[data-workspace-active="true"]{border-color:rgba(98,214,196,.9);box-shadow:0 0 0 1px rgba(98,214,196,.25),0 0 16px rgba(98,214,196,.16)}',
      '.home-spatial-node-control::after{content:attr(data-status-glyph);display:inline-block;margin-left:6px;font-size:9px;vertical-align:1px}',
      '.home-spatial-node-control:focus-visible,.home-spatial-readout button:focus-visible{outline:3px solid #f2c58e;outline-offset:3px}',
      '@media(max-width:420px){.home-spatial-node-controls{gap:4px}.home-spatial-node-control{min-height:32px;padding:6px 8px;font-size:10px}}',
    ].join('');
    this.host.append(this.nodeControlStyle);
    this.nodeControlGroup = document.createElement('div');
    this.nodeControlGroup.className = 'home-spatial-node-controls';
    this.nodeControlGroup.setAttribute('role', 'group');
    this.nodeControlGroup.setAttribute('aria-label', 'Select a system status detail');
    this.host.append(this.nodeControlGroup);

    if ('MutationObserver' in window) {
      this.workspaceObserver = new MutationObserver(() => this.syncActiveWorkspace());
      this.workspaceObserver.observe(document.body, { attributes: true, attributeFilter: ['data-active-section'] });
      const settingsNavigation = document.getElementById('settings-category-nav');
      if (settingsNavigation) {
        this.settingsWorkspaceObserver = new MutationObserver(() => this.syncActiveWorkspace());
        this.settingsWorkspaceObserver.observe(settingsNavigation, {
          subtree: true, attributes: true, attributeFilter: ['aria-current'],
        });
      }
    }
    window.addEventListener('popstate', this.onWorkspaceHistoryChange);

    const statusGrid = document.querySelector('.system-status-grid');
    if (statusGrid && 'MutationObserver' in window) {
      this.statusObserver = new MutationObserver(() => this.refreshNodeReadouts());
      this.statusObserver.observe(statusGrid, { subtree: true, childList: true, characterData: true });
    }

    const definitions = [
      { id:'lifecycle', position:[-1.82,1.16,0.08], color:0x75cfff },
      { id:'provider', position:[1.82,1.16,0.08], color:0xb7dfff },
      { id:'session', position:[-1.82,-1.16,0.08], color:0x78d9ca },
      { id:'aether', position:[1.82,-1.16,0.08], color:0xd9b47c },
    ];
    for (const definition of definitions) {
      const material = new THREE.MeshBasicMaterial({ color:definition.color, transparent:true, opacity:0.92 });
      const node = new THREE.Mesh(new THREE.SphereGeometry(0.105, 18, 14), material);
      node.position.set(...definition.position);
      node.userData.nodeId = definition.id;
      const halo = new THREE.Mesh(
        new THREE.TorusGeometry(0.16, 0.008, 6, 28),
        new THREE.MeshBasicMaterial({ color:definition.color, transparent:true, opacity:0.55 }),
      );
      halo.position.copy(node.position);
      halo.userData.spatialNodeHalo = definition.id;
      node.userData.baseColor = definition.color;
      node.userData.haloMaterial = halo.material;
      this.core.add(node, halo);
      this.nodeMeshes.push(node);
      const readout = this.nodeReadouts[definition.id];
      const control = document.createElement('button');
      control.type = 'button';
      control.className = 'home-spatial-node-control';
      control.textContent = readout.label;
      control.setAttribute('aria-label', `Show ${readout.label} system status details`);
      control.setAttribute('aria-pressed', 'false');
      control.dataset.statusState = 'unknown';
      control.dataset.statusGlyph = '?';
      control.addEventListener('click', () => this.selectNodeById(definition.id));
      this.nodeControlGroup.append(control);
      if (!this.nodeControls) this.nodeControls = new Map();
      this.nodeControls.set(definition.id, control);
    }
    this.syncActiveWorkspace();
  }

  syncActiveWorkspace() {
    const section = document.body?.dataset.activeSection || 'home';
    let activeNodeId = null;
    if (section === 'system') activeNodeId = 'lifecycle';
    else if (section === 'aether') activeNodeId = 'aether';
    else if (section === 'settings') {
      const activeCategory = document.querySelector(
        '#settings-category-nav .settings-category[data-settings-category][aria-current="page"]',
      )?.dataset.settingsCategory;
      if (activeCategory === 'network-offline') activeNodeId = 'provider';
      else if (activeCategory === 'security') activeNodeId = 'session';
    }
    this.activeWorkspaceNodeId = activeNodeId;
    this.host.dataset.spatialActiveWorkspace = activeNodeId || 'none';
    for (const [id, control] of this.nodeControls || []) {
      const active = id === activeNodeId;
      control.dataset.workspaceActive = String(active);
      control.setAttribute('aria-current', active ? 'true' : 'false');
    }
    this.refreshNodeVisualStates();
  }

  refreshNodeReadouts() {
    for (const [id, definition] of Object.entries(this.nodeReadouts)) {
      const source = document.querySelector(definition.selector);
      const value = source?.textContent?.trim() || 'Unavailable';
      const control = this.nodeControls?.get(id);
      control?.setAttribute('aria-label', `Show ${definition.label} system status details. Current value: ${value}`);
      if (this.selectedNodeId === id && this.selectionPanel) {
        const statusItem = source?.closest('.system-status-item');
        this.readoutValue.textContent = value;
        this.readoutDescription.textContent = statusItem?.querySelector('p')?.textContent?.trim()
          || 'No description is available in System Status.';
      }
    }
    this.refreshNodeVisualStates();
  }

  refreshNodeVisualStates() {
    const palette = {
      active: { color: 0x62d6c4, glyph: '✓', label: 'active state' },
      attention: { color: 0xe8bd78, glyph: '!', label: 'attention state' },
      blocked: { color: 0xef8585, glyph: '×', label: 'blocked state' },
      neutral: { color: 0x83bfe0, glyph: '·', label: 'neutral state' },
      unknown: { color: 0x9aa9b8, glyph: '?', label: 'unknown state' },
    };
    for (const [id, definition] of Object.entries(this.nodeReadouts)) {
      const raw = document.querySelector(definition.selector)?.textContent?.trim() || '';
      const value = raw.toLowerCase();
      let state = 'unknown';
      if (!raw || /unavailable|not assessed|unknown|not configured/.test(value)) {
        state = 'unknown';
      } else if (/blocked|withheld|failed|rejected|denied|error/.test(value)) {
        state = 'blocked';
      } else if (/waiting for human|risk check|unverified|pending|restricted|disabled|offline|anonymous|local demo/.test(value)) {
        state = 'attention';
      } else if (id === 'lifecycle' && /^(idle|thinking|analyzing|listening|response safety|released|enforcement allowed|provider)$/.test(value)) {
        state = value === 'idle' ? 'neutral' : 'active';
      } else if (id === 'session' && /authenticated session/.test(value) && !/unverified/.test(value)) {
        state = 'active';
      } else if (id === 'aether' && /connected|running|ready|available/.test(value)) {
        state = 'active';
      } else if (id === 'provider') {
        state = 'neutral';
      } else {
        state = 'neutral';
      }
      const visual = palette[state];
      const node = this.nodeMeshes.find(item => item.userData.nodeId === id);
      if (node) {
        node.material.color.setHex(visual.color);
        const workspaceActive = this.activeWorkspaceNodeId === id;
        node.material.opacity = this.selectedNodeId === id ? 1 : workspaceActive ? 0.96 : state === 'attention' ? 0.9 : 0.78;
        node.scale.setScalar(this.selectedNodeId === id ? 1.42 : workspaceActive ? 1.28 : state === 'attention' ? 1.12 : 1);
        node.userData.statusState = state;
        node.userData.haloMaterial?.color?.setHex(visual.color);
        if (node.userData.haloMaterial) node.userData.haloMaterial.opacity = this.selectedNodeId === id ? 0.9 : workspaceActive ? 0.78 : 0.48;
      }
      const control = this.nodeControls?.get(id);
      control?.setAttribute('data-status-state', state);
      control?.setAttribute('data-status-glyph', visual.glyph);
      control?.setAttribute('aria-label', `Show ${definition.label} system status details. Current value: ${raw || 'Unavailable'}. Visual classification: ${visual.label}.${this.activeWorkspaceNodeId === id ? ' Currently active workspace.' : ''}`);
    }
  }

  selectNodeAt(event) {
    if (!this.camera || !this.raycaster || !this.nodeMeshes.length) return false;
    const rect = this.host.getBoundingClientRect();
    if (!rect.width || !rect.height) return false;
    const point = new THREE.Vector2(
      ((event.clientX - rect.left) / rect.width) * 2 - 1,
      -((event.clientY - rect.top) / rect.height) * 2 + 1,
    );
    this.scene.updateMatrixWorld(true);
    this.raycaster.setFromCamera(point, this.camera);
    const hit = this.raycaster.intersectObjects(this.nodeMeshes, false)[0]?.object;
    if (!hit) return false;
    return this.selectNodeById(hit.userData.nodeId);
  }

  getNodeDestinationControls(id) {
    const definition = this.nodeReadouts[id];
    if (!definition?.destination) return null;
    if (definition.destination.settingsCategory) {
      return {
        sectionButton: document.querySelector('.nav-item[data-section="settings"]'),
        categoryButton: document.getElementById(`settings-tab-${definition.destination.settingsCategory}`),
      };
    }
    return {
      sectionButton: document.querySelector(`.nav-item[data-section="${definition.destination.section}"]`),
      categoryButton: null,
    };
  }

  navigateToNodeDestination(id) {
    const definition = this.nodeReadouts[id];
    const controls = this.getNodeDestinationControls(id);
    if (!definition || !controls?.sectionButton || (definition.destination.settingsCategory && !controls.categoryButton)) {
      return false;
    }
    controls.sectionButton.click();
    if (controls.categoryButton) controls.categoryButton.click();
    const destination = definition.destination.settingsCategory
      ? `settings:${definition.destination.settingsCategory}`
      : definition.destination.section;
    this.host.dataset.spatialNavigationTarget = destination;
    this.host.dispatchEvent(new CustomEvent('parmar-home-spatial-node-navigation', {
      bubbles: true, detail: { id, label: definition.label, destination },
    }));
    return true;
  }

  selectNodeById(id) {
    const definition = this.nodeReadouts[id];
    if (!definition || !this.selectionPanel) return false;
    const source = document.querySelector(definition.selector);
    const statusItem = source?.closest('.system-status-item');
    const description = statusItem?.querySelector('p')?.textContent?.trim()
      || 'No description is available in System Status.';
    const value = source?.textContent?.trim() || 'Unavailable';
    this.selectedNodeId = id;
    this.refreshNodeVisualStates();
    for (const [nodeId, control] of this.nodeControls || []) {
      control.setAttribute('aria-pressed', String(nodeId === id));
    }
    this.refreshNodeReadouts();
    this.readoutTitle.textContent = definition.label;
    this.readoutValue.textContent = value;
    this.readoutDescription.textContent = description;
    this.readoutSource.textContent = 'Source: PARMAR System Status';
    this.readoutAction.textContent = definition.actionLabel;
    this.readoutAction.setAttribute('aria-label', `${definition.actionLabel} for ${definition.label}`);
    this.readoutAction.disabled = !this.getNodeDestinationControls(id)?.sectionButton
      || Boolean(definition.destination.settingsCategory && !this.getNodeDestinationControls(id)?.categoryButton);
    this.readoutAction.hidden = this.readoutAction.disabled;
    this.selectionPanel.style.display = 'grid';
    this.host.dataset.spatialSelectedNode = id;
    this.host.dispatchEvent(new CustomEvent('parmar-home-spatial-node-selected', {
      bubbles: true, detail: { id, label: definition.label, value },
    }));
    return true;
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
    const delta = Math.min(this.clock.getDelta(), 0.04);
    if (this.motionAllowed) {
      this.core.rotation.y += delta * 0.12;
      this.core.rotation.y += (this.dragTarget.y - this.core.rotation.y) * Math.min(1, delta * 3.2);
      this.core.rotation.x += (this.dragTarget.x - this.core.rotation.x) * Math.min(1, delta * 3.2);
      this.core.rotation.z += (this.pointer.x * 0.06 - this.core.rotation.z) * Math.min(1, delta * 1.5);
      this.rings.forEach((ring, index) => { ring.rotation.z += delta * (index % 2 ? -0.08 : 0.06); });
      this.particles.rotation.y -= delta * 0.025;
    }
    this.renderer.render(this.scene, this.camera);
  }

  dispose() {
    this.disposed = true;
    cancelAnimationFrame(this.frame);
    this.resizeObserver?.disconnect();
    this.intersectionObserver?.disconnect();
    this.lifecycleObserver?.disconnect();
    this.statusObserver?.disconnect();
    this.workspaceObserver?.disconnect();
    this.settingsWorkspaceObserver?.disconnect();
    window.removeEventListener('popstate', this.onWorkspaceHistoryChange);
    document.removeEventListener('visibilitychange', this.onDocumentVisibilityChange);
    this.host?.removeEventListener('pointerdown', this.onPointerDown);
    this.host?.removeEventListener('pointermove', this.onPointerMove);
    this.host?.removeEventListener('pointerup', this.onPointerEnd);
    this.host?.removeEventListener('pointercancel', this.onPointerEnd);
    this.selectionPanel?.remove();
    this.nodeControlGroup?.remove();
    this.nodeControlStyle?.remove();
    this.nodeControls?.clear();
    this.renderer?.dispose();
    this.scene?.traverse((object) => {
      object.geometry?.dispose?.();
      if (Array.isArray(object.material)) object.material.forEach((material) => material.dispose());
      else object.material?.dispose?.();
    });
    this.canvas?.remove();
  }
}

function mountPARMARHomeSpatial() {
  const host = document.querySelector('#section-home .home-voki-presence');
  if (!host || host.dataset.homeSpatialMounted === 'true') return;
  host.dataset.homeSpatialMounted = 'true';
  if (host.matches('[data-voki-avatar-host]')) {
    host.dataset.spatialEngine = 'shared-character-canvas';
    return;
  }
  if (!('WebGLRenderingContext' in window)) {
    host.dataset.spatialEngine = 'fallback';
    return;
  }
  const runtime = new PARMARHomeSpatialRuntime(host);
  if (runtime.renderer) window.PARMARHomeSpatial = runtime;
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', mountPARMARHomeSpatial, { once: true });
} else {
  mountPARMARHomeSpatial();
}
