import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';

class VOKKI3DRuntime {
  constructor({ host, canvas, assetUrl = '/static/assets/voki/riven/RIVEN.glb' }) {
    this.host = host; this.canvas = canvas; this.assetUrl = assetUrl;
    this.renderer = null; this.mixer = null; this.model = null; this.clock = new THREE.Clock();
    this.frame = 0; this.resizeObserver = null; this.disposed = false;
    this.motion = !window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  }
  async start() {
    if (!this.host || !this.canvas || !window.matchMedia('(min-width: 901px)').matches || !('WebGLRenderingContext' in window)) return false;
    try {
      this.renderer = new THREE.WebGLRenderer({ canvas: this.canvas, alpha: true, antialias: true });
      this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.75));
      this.renderer.outputColorSpace = THREE.SRGBColorSpace;
      this.renderer.setClearColor(0x000000, 0);
      const scene = new THREE.Scene();
      const camera = new THREE.PerspectiveCamera(30, 1, 0.1, 100);
      camera.position.set(0, 1.45, 4.8);
      scene.add(new THREE.HemisphereLight(0xe8e2d8, 0x242326, 2.0));
      const key = new THREE.DirectionalLight(0xffe2c2, 2.5); key.position.set(-2, 4, 4); scene.add(key);
      const rim = new THREE.DirectionalLight(0xc5d8ff, 1.4); rim.position.set(2, 3, -3); scene.add(rim);
      const gltf = await new GLTFLoader().loadAsync(this.assetUrl);
      if (this.disposed) { this.renderer.dispose(); return false; }
      this.model = gltf.scene;
      const bounds = new THREE.Box3().setFromObject(this.model);
      const size = bounds.getSize(new THREE.Vector3());
      const center = bounds.getCenter(new THREE.Vector3());
      this.model.position.sub(center);
      const scale = 2.35 / Math.max(size.y, 0.1);
      this.model.scale.setScalar(scale);
      this.model.position.y = -center.y * scale;
      scene.add(this.model);
      camera.position.set(0, 1.22, 4.9); camera.lookAt(0, 1.05, 0);
      if (gltf.animations?.length) {
        this.mixer = new THREE.AnimationMixer(this.model);
        const idle = gltf.animations.find(a => /idle_breathe|idle/i.test(a.name)) || gltf.animations[0];
        this.mixer.clipAction(idle).play();
      }
      this.scene = scene; this.camera = camera;
      this.resizeObserver = new ResizeObserver(() => this.resize());
      this.resizeObserver.observe(this.host); this.resize();
      this.canvas.hidden = false;
      this.host.dataset.avatarKind = 'riven-3d';
      this.host.dataset.avatarAppearance = 'riven-3d';
      this.renderer.render(this.scene, this.camera);
      if (this.motion) this.animate();
      return true;
    } catch (error) {
      this.canvas.hidden = true;
      this.host.dataset.avatarKind = 'local-default';
      this.host.dataset.avatar3dStatus = 'unavailable';
      console.warn('VOKKI 3D model unavailable; preserving reference avatar.', error);
      this.renderer?.dispose(); this.renderer = null;
      return false;
    }
  }
  resize() {
    if (!this.renderer || !this.host) return;
    const w = Math.max(1, this.host.clientWidth), h = Math.max(1, this.host.clientHeight);
    this.renderer.setSize(w, h, false); this.camera.aspect = w / h; this.camera.updateProjectionMatrix();
  }
  animate() {
    if (this.disposed || !this.renderer) return;
    this.frame = requestAnimationFrame(() => this.animate());
    this.mixer?.update(Math.min(this.clock.getDelta(), 0.05));
    this.renderer.render(this.scene, this.camera);
  }
  dispose() {
    this.disposed = true; cancelAnimationFrame(this.frame); this.resizeObserver?.disconnect();
    this.mixer?.stopAllAction(); this.renderer?.dispose();
  }
}
window.PARMARVOKKI3D = Object.freeze({ VOKKI3DRuntime });
