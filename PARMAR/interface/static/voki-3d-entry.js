import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { VOKKIVisemeController } from './voki-viseme-controller.cjs';
import { VOKKIAnimationController } from './voki-animation-controller.cjs';

const CHARACTER_ASSETS = Object.freeze({
  RIVEN: '/static/assets/voki/riven/RIVEN.glb',
  NYRA: '/static/assets/voki/nyra/NYRA.glb',
  ALTHEA: '/static/assets/voki/althea/ALTHEA.glb',
});

class VOKKI3DRuntime {
  constructor({ host, canvas, assets = CHARACTER_ASSETS, activeCharacter = 'RIVEN' }) {
    this.host = host;
    this.canvas = canvas;
    this.assets = assets;
    this.activeCharacter = activeCharacter;
    this.characters = new Map();
    this.renderer = null;
    this.clock = new THREE.Clock();
    this.frame = 0;
    this.resizeObserver = null;
    this.disposed = false;
    this.motion = !window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    this.pointerTarget = { x: 0, y: 0 };
    this.pointerCurrent = { x: 0, y: 0 };
    this.eyeTrackingAvailable = false;
    this.blinkAvailable = false;
    this.onPointerMove = (event) => {
      const bounds = this.host.getBoundingClientRect();
      if (!bounds.width || !bounds.height) return;
      this.setGaze(
        ((event.clientX - bounds.left) / bounds.width - 0.5) * 2,
        (0.5 - (event.clientY - bounds.top) / bounds.height) * 2,
      );
    };
    this.onPointerLeave = () => this.setGaze(0, 0);
  }

  async start() {
    if (!this.host || !this.canvas || !window.matchMedia('(min-width: 901px)').matches || !('WebGLRenderingContext' in window)) return false;
    try {
      this.renderer = new THREE.WebGLRenderer({ canvas: this.canvas, alpha: true, antialias: true });
      this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.6));
      this.renderer.outputColorSpace = THREE.SRGBColorSpace;
      this.renderer.setClearColor(0x000000, 0);

      this.scene = new THREE.Scene();
      this.camera = new THREE.PerspectiveCamera(32, 1, 0.1, 100);
      this.camera.position.set(0, 1.42, 7.2);
      this.scene.add(new THREE.HemisphereLight(0xe8e2d8, 0x242326, 2.0));
      const key = new THREE.DirectionalLight(0xffe2c2, 2.5);
      key.position.set(-2, 4, 4);
      this.scene.add(key);
      const rim = new THREE.DirectionalLight(0xc5d8ff, 1.4);
      rim.position.set(2, 3, -3);
      this.scene.add(rim);

      const loader = new GLTFLoader();
      const results = await Promise.all(Object.entries(this.assets).map(async ([name, url]) => {
        try {
          const gltf = await loader.loadAsync(url);
          return { name, gltf };
        } catch (error) {
          console.warn(`VOKKI character ${name} is not available yet.`, error);
          return { name, error };
        }
      }));
      if (this.disposed) {
        this.renderer.dispose();
        return false;
      }

      for (const { name, gltf } of results) {
        if (!gltf?.scene) continue;
        const model = gltf.scene;
        const bounds = new THREE.Box3().setFromObject(model);
        const size = bounds.getSize(new THREE.Vector3());
        const center = bounds.getCenter(new THREE.Vector3());
        const scale = 1.95 / Math.max(size.y, 0.1);
        model.scale.setScalar(scale);
        model.position.set(0, -center.y * scale, 0);
        this.scene.add(model);

        const morphMeshes = [];
        model.traverse((object) => {
          if (!object.isMesh || !object.morphTargetDictionary || !object.morphTargetInfluences) return;
          const dictionary = object.morphTargetDictionary;
          morphMeshes.push({
            influences: object.morphTargetInfluences,
            gaze: {
              left: dictionary.look_left,
              right: dictionary.look_right,
              up: dictionary.look_up,
              down: dictionary.look_down,
            },
            blink: {
              left: dictionary.blink_left,
              right: dictionary.blink_right,
            },
          });
        });
        const hasGazeMorphs = morphMeshes.some(mesh => (
          Number.isInteger(mesh.gaze.left)
          && Number.isInteger(mesh.gaze.right)
          && Number.isInteger(mesh.gaze.up)
          && Number.isInteger(mesh.gaze.down)
        ));
        const hasBlinkMorphs = morphMeshes.some(mesh => (
          Number.isInteger(mesh.blink.left) && Number.isInteger(mesh.blink.right)
        ));
        const mixer = gltf.animations?.length ? new THREE.AnimationMixer(model) : null;
        const animation = mixer ? new VOKKIAnimationController({
          mixer,
          clips: gltf.animations,
          loopRepeat: THREE.LoopRepeat,
          loopOnce: THREE.LoopOnce,
        }) : null;
        animation?.play('idle', { fadeDuration: 0 });
        this.characters.set(name, {
          model,
          mixer,
          animation,
          baseScale: scale,
          targetX: 0,
          targetScale: 1,
          gltf,
          visemes: new VOKKIVisemeController(model),
          morphMeshes,
          hasGazeMorphs,
          hasBlinkMorphs,
          gazeX: 0,
          gazeY: 0,
          blinkTimer: 3.2 + this.characters.size * 0.7,
          blinkElapsed: 0,
          blinking: false,
        });
      }

      if (!this.characters.size) throw new Error('No VOKKI 3D character assets could be loaded.');
      if (!this.characters.has(this.activeCharacter)) this.activeCharacter = this.characters.keys().next().value;
      this.eyeTrackingAvailable = [...this.characters.values()].every(item => item.hasGazeMorphs);
      this.blinkAvailable = [...this.characters.values()].every(item => item.hasBlinkMorphs);
      const visemeReports = [...this.characters.values()].map(item => item.visemes.getAvailability());
      this.host.dataset.speechVisemes = visemeReports.length && visemeReports.every(report => report.complete) ? 'complete' : 'incomplete';
      this.host.dataset.speechVisemeCount = String(visemeReports.length ? Math.min(...visemeReports.map(report => report.available.length)) : 0);
      this.host.addEventListener('pointermove', this.onPointerMove, { passive: true });
      this.host.addEventListener('pointerleave', this.onPointerLeave, { passive: true });
      this.host.dataset.eyeTracking = this.eyeTrackingAvailable ? 'cursor-gaze-active' : 'unavailable';
      this.host.dataset.naturalBlink = this.blinkAvailable ? 'active' : 'unavailable';
      this.host.dataset.characterAnimation = [...this.characters.values()].every(item => item.animation?.getAvailability().available)
        ? 'available' : 'partial';
      this.layoutCharacters();
      this.camera.lookAt(0, 1.05, 0);
      this.resizeObserver = new ResizeObserver(() => this.resize());
      this.resizeObserver.observe(this.host);
      this.resize();
      this.canvas.hidden = false;
      this.host.dataset.avatarKind = 'vokki-world-3d';
      this.host.dataset.avatarAppearance = 'vokki-world-3d';
      this.host.dataset.activeCharacter = this.activeCharacter;
      this.renderer.render(this.scene, this.camera);
      if (this.motion) this.animate();
      return true;
    } catch (error) {
      this.canvas.hidden = true;
      this.host.dataset.avatarKind = 'local-default';
      this.host.dataset.avatar3dStatus = 'unavailable';
      console.warn('VOKKI 3D world unavailable; preserving reference avatar.', error);
      this.renderer?.dispose();
      this.renderer = null;
      return false;
    }
  }

  layoutCharacters() {
    const others = [...this.characters.keys()].filter(name => name !== this.activeCharacter);
    const order = [others[0], this.activeCharacter, others[1]].filter(Boolean);
    const slots = order.length === 3 ? [-1.42, 0, 1.42] : order.length === 2 ? [-0.82, 0.82] : [0];
    order.forEach((name, index) => {
      const item = this.characters.get(name);
      item.targetX = slots[index];
      item.targetScale = name === this.activeCharacter ? 1.08 : 0.82;
    });
    if (!this.motion) {
      for (const item of this.characters.values()) {
        item.model.position.x = item.targetX;
        item.model.scale.setScalar(item.baseScale * item.targetScale);
      }
      if (this.renderer && this.scene && this.camera) this.renderer.render(this.scene, this.camera);
    }
  }

  getAvailableCharacters() {
    return [...this.characters.keys()];
  }

  setGaze(x = 0, y = 0) {
    if (this.disposed) return false;
    this.pointerTarget.x = THREE.MathUtils.clamp(Number(x) || 0, -1, 1);
    this.pointerTarget.y = THREE.MathUtils.clamp(Number(y) || 0, -1, 1);
    return true;
  }

  applyMorph(meshes, channel, name, value) {
    for (const mesh of meshes) {
      const index = mesh[channel][name];
      if (Number.isInteger(index)) mesh.influences[index] = value;
    }
  }

  updateFacialMotion(item, delta) {
    if (!this.motion) return;
    const smoothing = 1 - Math.exp(-delta * 5);
    item.gazeX += (this.pointerTarget.x - item.gazeX) * smoothing;
    item.gazeY += (this.pointerTarget.y - item.gazeY) * smoothing;
    if (item.hasGazeMorphs) {
      this.applyMorph(item.morphMeshes, 'gaze', 'left', Math.max(0, -item.gazeX) * 0.42);
      this.applyMorph(item.morphMeshes, 'gaze', 'right', Math.max(0, item.gazeX) * 0.42);
      this.applyMorph(item.morphMeshes, 'gaze', 'up', Math.max(0, item.gazeY) * 0.34);
      this.applyMorph(item.morphMeshes, 'gaze', 'down', Math.max(0, -item.gazeY) * 0.34);
    }
    if (!item.hasBlinkMorphs) return;
    item.blinkTimer -= delta;
    if (!item.blinking && item.blinkTimer <= 0) {
      item.blinking = true;
      item.blinkElapsed = 0;
      item.blinkTimer = 3.4 + ((this.characters.size + item.blinkTimer * 1000) % 1900) / 1000;
    }
    let blinkWeight = 0;
    if (item.blinking) {
      item.blinkElapsed += delta;
      const progress = Math.min(1, item.blinkElapsed / 0.16);
      blinkWeight = Math.sin(progress * Math.PI);
      if (progress >= 1) item.blinking = false;
    }
    this.applyMorph(item.morphMeshes, 'blink', 'left', blinkWeight);
    this.applyMorph(item.morphMeshes, 'blink', 'right', blinkWeight);
  }

  setViseme(name, intensity = 1) {
    if (this.disposed) return false;
    const item = this.characters.get(this.activeCharacter);
    return item?.visemes.set(name, intensity) || false;
  }

  clearViseme() {
    const item = this.characters.get(this.activeCharacter);
    item?.visemes.clear();
  }

  getSpeechVisemeAvailability(name = this.activeCharacter) {
    return this.characters.get(name)?.visemes.getAvailability() || null;
  }

  setActiveCharacter(name) {
    if (!this.characters.has(name) || this.disposed) return false;
    this.activeCharacter = name;
    this.layoutCharacters();
    this.host.dataset.activeCharacter = name;
    this.playAnimation('idle', name);
    return true;
  }

  playAnimation(intent, character = this.activeCharacter) {
    if (this.disposed) return { played: false, reason: 'disposed' };
    const item = this.characters.get(character);
    if (!item?.animation) return { played: false, reason: 'character_or_animation_unavailable' };
    const result = item.animation.play(intent);
    this.host.dataset.characterAnimation = result.played ? intent : 'unavailable';
    this.host.dataset.characterAnimationClip = result.clipName || '';
    return result;
  }

  getAnimationAvailability(character = this.activeCharacter) {
    return this.characters.get(character)?.animation?.getAvailability() || {
      available: false,
      clips: [],
    };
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
    for (const item of this.characters.values()) {
      item.mixer?.update(delta);
      this.updateFacialMotion(item, delta);
      item.model.position.x += (item.targetX - item.model.position.x) * Math.min(1, delta * 5);
      const target = item.baseScale * item.targetScale;
      const current = item.model.scale.x;
      const next = current + (target - current) * Math.min(1, delta * 4);
      item.model.scale.setScalar(next);
    }
    this.renderer.render(this.scene, this.camera);
  }

  dispose() {
    this.disposed = true;
    cancelAnimationFrame(this.frame);
    this.resizeObserver?.disconnect();
    this.host?.removeEventListener('pointermove', this.onPointerMove);
    this.host?.removeEventListener('pointerleave', this.onPointerLeave);
    for (const item of this.characters.values()) item.animation?.dispose();
    for (const item of this.characters.values()) item.mixer?.stopAllAction();
    this.renderer?.dispose();
    this.characters.clear();
  }
}

window.PARMARVOKKI3D = Object.freeze({ VOKKI3DRuntime, CHARACTER_ASSETS });
