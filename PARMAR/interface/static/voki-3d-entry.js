import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';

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

        const mixer = gltf.animations?.length ? new THREE.AnimationMixer(model) : null;
        const idle = gltf.animations?.find(clip => /idle_breathe|idle/i.test(clip.name)) || gltf.animations?.[0];
        if (mixer && idle) mixer.clipAction(idle).play();
        this.characters.set(name, {
          model,
          mixer,
          baseScale: scale,
          targetX: 0,
          targetScale: 1,
          gltf,
        });
      }

      if (!this.characters.size) throw new Error('No VOKKI 3D character assets could be loaded.');
      if (!this.characters.has(this.activeCharacter)) this.activeCharacter = this.characters.keys().next().value;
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

  setActiveCharacter(name) {
    if (!this.characters.has(name) || this.disposed) return false;
    this.activeCharacter = name;
    this.layoutCharacters();
    this.host.dataset.activeCharacter = name;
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
    const delta = Math.min(this.clock.getDelta(), 0.05);
    for (const item of this.characters.values()) {
      item.mixer?.update(delta);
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
    for (const item of this.characters.values()) item.mixer?.stopAllAction();
    this.renderer?.dispose();
    this.characters.clear();
  }
}

window.PARMARVOKKI3D = Object.freeze({ VOKKI3DRuntime, CHARACTER_ASSETS });
