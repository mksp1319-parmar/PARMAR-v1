import * as THREE from 'three';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js';

// --- 1. WEBGL COMMAND HALL SCENE ---
const canvas = document.getElementById('command-hall-canvas');
const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, powerPreference: 'high-performance' });
renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
renderer.setSize(window.innerWidth, window.innerHeight);
renderer.toneMapping = THREE.ACESFilmicToneMapping;
renderer.toneMappingExposure = 1.15;

const scene = new THREE.Scene();
scene.background = new THREE.Color(0x030606);
scene.fog = new THREE.FogExp2(0x030707, 0.032);

const camera = new THREE.PerspectiveCamera(42, window.innerWidth / window.innerHeight, 0.1, 120);
camera.position.set(0, 0.55, 9.6);
camera.lookAt(0, 0.15, 0);

// Studio Environment Map for Metallic & Obsidian Reflections
function createStudioEnvMap() {
  const pmrem = new THREE.PMREMGenerator(renderer);
  const envScene = new THREE.Scene();
  envScene.background = new THREE.Color(0x070d0d);

  const strip1 = new THREE.Mesh(
    new THREE.PlaneGeometry(14, 3),
    new THREE.MeshBasicMaterial({ color: 0xffffff, side: THREE.DoubleSide })
  );
  strip1.position.set(0, 8, 5);
  strip1.rotation.x = Math.PI / 3;
  envScene.add(strip1);

  const warmStrip = new THREE.Mesh(
    new THREE.PlaneGeometry(10, 2.5),
    new THREE.MeshBasicMaterial({ color: 0xffb347, side: THREE.DoubleSide })
  );
  warmStrip.position.set(-5, -3, 4);
  envScene.add(warmStrip);

  const emeraldStrip = new THREE.Mesh(
    new THREE.PlaneGeometry(12, 2),
    new THREE.MeshBasicMaterial({ color: 0x34d399, side: THREE.DoubleSide })
  );
  emeraldStrip.position.set(6, 2, -4);
  envScene.add(emeraldStrip);

  return pmrem.fromScene(envScene).texture;
}
scene.environment = createStudioEnvMap();

// Lighting
const ambientLight = new THREE.AmbientLight(0x94a3b8, 0.55);
scene.add(ambientLight);

const keyLight = new THREE.SpotLight(0xffffff, 48, 30, Math.PI / 4, 0.6);
keyLight.position.set(4.5, 6.5, 7);
scene.add(keyLight);

const amberCoreLight = new THREE.PointLight(0xf59e0b, 14, 7);
amberCoreLight.position.set(0, 0.35, 0.3);
scene.add(amberCoreLight);

const pedestalLight = new THREE.PointLight(0x34d399, 18, 9);
pedestalLight.position.set(0, -1.7, 0.5);
scene.add(pedestalLight);

// --- 2. FRESNEL ATMOSPHERIC EARTH GLOBE ---
function createEarthTexture() {
  const c = document.createElement('canvas');
  c.width = 1024;
  c.height = 512;
  const ctx = c.getContext('2d');
  ctx.fillStyle = '#04090b';
  ctx.fillRect(0, 0, c.width, c.height);

  // Subtle continental landmasses
  ctx.fillStyle = '#0d1a1d';
  const blobs = [
    [240, 150, 95, 55], [295, 290, 58, 92], [510, 145, 72, 48],
    [535, 255, 68, 88], [665, 165, 125, 68], [785, 330, 56, 42]
  ];
  blobs.forEach(([x, y, rx, ry]) => {
    ctx.beginPath();
    ctx.ellipse(x, y, rx, ry, 0.15, 0, Math.PI * 2);
    ctx.fill();
  });

  // Golden city-light clusters
  for (let i = 0; i < 1600; i++) {
    const b = blobs[i % blobs.length];
    const angle = Math.random() * Math.PI * 2;
    const dist = Math.pow(Math.random(), 0.7);
    const x = b[0] + Math.cos(angle) * b[2] * dist;
    const y = b[1] + Math.sin(angle) * b[3] * dist;
    ctx.fillStyle = Math.random() > 0.35 ? 'rgba(251, 191, 36, 0.78)' : 'rgba(110, 231, 183, 0.45)';
    ctx.fillRect(x, y, 1.6, 1.6);
  }
  return new THREE.CanvasTexture(c);
}

const earthGroup = new THREE.Group();
earthGroup.position.set(0, -0.35, -4.8);
scene.add(earthGroup);

const earthGeo = new THREE.SphereGeometry(4.4, 64, 64);
const earthMat = new THREE.MeshStandardMaterial({
  map: createEarthTexture(),
  roughness: 0.75,
  metalness: 0.15
});
const earthMesh = new THREE.Mesh(earthGeo, earthMat);
earthGroup.add(earthMesh);

// Atmospheric Fresnel Rim
const atmosMat = new THREE.ShaderMaterial({
  transparent: true,
  blending: THREE.AdditiveBlending,
  side: THREE.BackSide,
  uniforms: { glowColor: { value: new THREE.Color(0x6ee7b7) } },
  vertexShader: `
    varying vec3 vNormal;
    void main() {
      vNormal = normalize(normalMatrix * normal);
      gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
    }
  `,
  fragmentShader: `
    uniform vec3 glowColor;
    varying vec3 vNormal;
    void main() {
      float intensity = pow(0.62 - dot(vNormal, vec3(0.0, 0.0, 1.0)), 3.2);
      gl_FragColor = vec4(glowColor, intensity * 0.85);
    }
  `
});
const atmosMesh = new THREE.Mesh(new THREE.SphereGeometry(4.65, 64, 64), atmosMat);
earthGroup.add(atmosMesh);

// --- 3. CONCEPT 01: THE SINGULARITY KNOT ---
class TrefoilKnotCurve extends THREE.Curve {
  constructor(scale = 1.0, offsetPhase = 0) {
    super();
    this.scale = scale;
    this.offsetPhase = offsetPhase;
  }
  getPoint(t, optionalTarget = new THREE.Vector3()) {
    const p = t * Math.PI * 2;
    const x = (Math.sin(p) + 2 * Math.sin(2 * p)) * 0.44 * this.scale;
    const y = (Math.cos(p) - 2 * Math.cos(2 * p)) * 0.44 * this.scale;
    const z = (-Math.sin(3 * p + this.offsetPhase)) * 0.34 * this.scale;
    return optionalTarget.set(x, y, z);
  }
}

const knotGroup = new THREE.Group();
knotGroup.position.set(0, 0.42, 0.25);
scene.add(knotGroup);

// Smoked Obsidian Crystal Body
const obsidianGeo = new THREE.TubeGeometry(new TrefoilKnotCurve(1.0), 260, 0.23, 36, true);
const obsidianMat = new THREE.MeshPhysicalMaterial({
  color: 0x090d10,
  metalness: 0.25,
  roughness: 0.06,
  clearcoat: 1.0,
  clearcoatRoughness: 0.04,
  reflectivity: 1.0
});
const obsidianMesh = new THREE.Mesh(obsidianGeo, obsidianMat);
knotGroup.add(obsidianMesh);

// Brushed Titanium-Silver Outer Spine Ribbon
const silverSpineGeo = new THREE.TubeGeometry(new TrefoilKnotCurve(1.045, 0.12), 260, 0.135, 28, true);
const silverSpineMat = new THREE.MeshStandardMaterial({
  color: 0xe2e8f0,
  metalness: 0.94,
  roughness: 0.18
});
const silverSpineMesh = new THREE.Mesh(silverSpineGeo, silverSpineMat);
knotGroup.add(silverSpineMesh);

// Burnished Warm Amber-Bronze Inner Filament
const amberCoreGeo = new THREE.TubeGeometry(new TrefoilKnotCurve(0.92, -0.15), 220, 0.055, 18, true);
const amberCoreMat = new THREE.MeshStandardMaterial({
  color: 0xf59e0b,
  emissive: 0xd97706,
  emissiveIntensity: 2.4,
  metalness: 0.6,
  roughness: 0.25
});
const amberCoreMesh = new THREE.Mesh(amberCoreGeo, amberCoreMat);
knotGroup.add(amberCoreMesh);

// --- 4. HOLOGRAPHIC PEDESTAL & COMMAND HALL FLOOR ---
const pedestalGroup = new THREE.Group();
pedestalGroup.position.set(0, -1.95, 0);
scene.add(pedestalGroup);

const ringRadii = [2.45, 1.95, 1.45];
ringRadii.forEach((r, idx) => {
  const ring = new THREE.Mesh(
    new THREE.CylinderGeometry(r, r + 0.12, 0.14, 64),
    new THREE.MeshStandardMaterial({ color: 0x111a1a, metalness: 0.85, roughness: 0.25 })
  );
  ring.position.y = idx * 0.12;
  pedestalGroup.add(ring);

  const glowRing = new THREE.Mesh(
    new THREE.TorusGeometry(r - 0.02, 0.015, 12, 80),
    new THREE.MeshBasicMaterial({ color: 0x6ee7b7 })
  );
  glowRing.rotation.x = Math.PI / 2;
  glowRing.position.y = idx * 0.12 + 0.075;
  pedestalGroup.add(glowRing);
});

// Volumetric Containment Cylinder
const holoCylinder = new THREE.Mesh(
  new THREE.CylinderGeometry(1.38, 1.38, 1.35, 48, 1, true),
  new THREE.MeshBasicMaterial({
    color: 0x34d399,
    transparent: true,
    opacity: 0.11,
    side: THREE.DoubleSide,
    blending: THREE.AdditiveBlending
  })
);
holoCylinder.position.y = 0.85;
pedestalGroup.add(holoCylinder);

// Wet-Mirror Grid Floor
const floorMesh = new THREE.Mesh(
  new THREE.PlaneGeometry(50, 50),
  new THREE.MeshStandardMaterial({ color: 0x050a0a, metalness: 0.9, roughness: 0.18 })
);
floorMesh.rotation.x = -Math.PI / 2;
floorMesh.position.y = -2.02;
scene.add(floorMesh);

const gridHelper = new THREE.GridHelper(40, 48, 0x1f4d42, 0x0d221e);
gridHelper.position.y = -2.01;
scene.add(gridHelper);

// Architectural Server Towers
const towerGeo = new THREE.BoxGeometry(1.2, 11, 2.2);
const towerMat = new THREE.MeshStandardMaterial({ color: 0x070d0d, metalness: 0.7, roughness: 0.35 });
for (let i = 0; i < 6; i++) {
  const z = -2 - i * 2.6;
  [-6.8, 6.8].forEach((x) => {
    const tower = new THREE.Mesh(towerGeo, towerMat);
    tower.position.set(x, 2.5, z);
    scene.add(tower);
  });
}

// Post-Processing Selective Bloom
const composer = new EffectComposer(renderer);
composer.addPass(new RenderPass(scene, camera));
const bloomPass = new UnrealBloomPass(new THREE.Vector2(window.innerWidth, window.innerHeight), 0.55, 0.65, 0.78);
composer.addPass(bloomPass);

// --- 5. INTELLIGENCE ORB & VOKKI WAVEFORM CANVASES ---
const orbCanvas = document.getElementById('orb-canvas');
const orbCtx = orbCanvas ? orbCanvas.getContext('2d') : null;
const orbWaveCanvas = document.getElementById('orb-wave');
const orbWaveCtx = orbWaveCanvas ? orbWaveCanvas.getContext('2d') : null;
const vokkiWaveCanvas = document.getElementById('vokki-wave');
const vokkiWaveCtx = vokkiWaveCanvas ? vokkiWaveCanvas.getContext('2d') : null;

const orbPoints = [];
for (let i = 0; i < 420; i++) {
  const phi = Math.acos(-1 + (2 * i) / 420);
  const theta = Math.sqrt(420 * Math.PI) * phi;
  orbPoints.push({ phi, theta });
}

function drawIntelligenceOrb(t) {
  if (!orbCtx) return;
  const w = orbCanvas.width;
  const h = orbCanvas.height;
  const cx = w / 2;
  const cy = h / 2;
  const r = 74;
  orbCtx.clearRect(0, 0, w, h);

  // Outer orbital rings
  orbCtx.strokeStyle = 'rgba(110, 231, 183, 0.25)';
  orbCtx.lineWidth = 1;
  orbCtx.beginPath();
  orbCtx.ellipse(cx, cy, r + 24, 24, -0.32, 0, Math.PI * 2);
  orbCtx.stroke();

  // Dot-matrix globe
  orbPoints.forEach((pt) => {
    const lon = pt.theta + t * 0.55;
    const x3 = Math.sin(pt.phi) * Math.cos(lon);
    const y3 = Math.cos(pt.phi);
    const z3 = Math.sin(pt.phi) * Math.sin(lon);
    if (z3 > -0.15) {
      const alpha = (z3 + 0.15) / 1.15;
      orbCtx.fillStyle = `rgba(226, 232, 240, ${0.15 + alpha * 0.75})`;
      orbCtx.fillRect(cx + x3 * r, cy + y3 * r, 1.8, 1.8);
    }
  });
}

function drawWaveform(ctx, w, h, t, ampScale = 1) {
  if (!ctx) return;
  ctx.clearRect(0, 0, w, h);
  ctx.strokeStyle = '#34d399';
  ctx.lineWidth = 1.5;
  ctx.beginPath();
  for (let x = 0; x < w; x++) {
    const env = Math.sin((x / w) * Math.PI);
    const y = h / 2 + Math.sin(x * 0.18 + t * 6) * Math.cos(x * 0.07 - t * 3) * (h * 0.38) * env * ampScale;
    if (x === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  }
  ctx.stroke();
}

// --- 6. ANIMATION LOOP ---
const clock = new THREE.Clock();
let pointerX = 0;
let pointerY = 0;

window.addEventListener('pointermove', (e) => {
  pointerX = (e.clientX / window.innerWidth) * 2 - 1;
  pointerY = -(e.clientY / window.innerHeight) * 2 + 1;
});

function animate() {
  requestAnimationFrame(animate);
  const t = clock.getElapsedTime();

  // Subtle levitation & iconic front-facing breathing tilt
  knotGroup.position.y = 0.42 + Math.sin(t * 1.4) * 0.065;
  knotGroup.rotation.y = Math.sin(t * 0.55) * 0.08 + pointerX * 0.14;
  knotGroup.rotation.x = Math.cos(t * 0.45) * 0.04 - pointerY * 0.08;

  earthMesh.rotation.y = t * 0.035;
  camera.position.x += (pointerX * 0.35 - camera.position.x) * 0.04;
  camera.position.y += (0.55 + pointerY * 0.2 - camera.position.y) * 0.04;
  camera.lookAt(0, 0.15, 0);

  drawIntelligenceOrb(t);
  drawWaveform(orbWaveCtx, 90, 22, t, 1.0);
  drawWaveform(vokkiWaveCtx, 240, 22, t, 1.1);

  composer.render();
}
animate();

window.addEventListener('resize', () => {
  camera.aspect = window.innerWidth / window.innerHeight;
  camera.updateProjectionMatrix();
  renderer.setSize(window.innerWidth, window.innerHeight);
  composer.setSize(window.innerWidth, window.innerHeight);
});

// --- 7. HUD INTERACTIVITY & MOBILE DRAWER ---
let toastTimer = null;
let corrCounter = 1;

window.triggerHudToast = function (message) {
  const toast = document.getElementById('hud-toast');
  const corrEl = document.getElementById('toast-corr');
  const msgEl = document.getElementById('toast-msg');
  corrEl.textContent = `PMR-CORR-${String(corrCounter++).padStart(4, '0')}`;
  msgEl.textContent = message;
  toast.classList.add('visible');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toast.classList.remove('visible'), 3600);
};

window.focusComposer = function () {
  document.getElementById('composer-input').focus();
};

window.resetHomeView = function () {
  pointerX = 0;
  pointerY = 0;
  triggerHudToast('Home Surface centered on Singularity Knot.');
};

const personas = [
  'Companion • Guide • Assistant',
  'RIVEN • Tactical Risk Mediator',
  'NYRA • Predictive Synthesis',
  'ALTHEA • Human Oversight Guard'
];
let personaIdx = 0;
window.cycleVokkiPersona = function () {
  personaIdx = (personaIdx + 1) % personas.length;
  document.getElementById('vokki-roles').textContent = personas[personaIdx];
  triggerHudToast(`VOKKI Stage switched: ${personas[personaIdx]}`);
};

// Navigation Pill & Drawer Listeners
document.querySelectorAll('[data-nav]').forEach((btn) => {
  btn.addEventListener('click', () => {
    const target = btn.getAttribute('data-nav');
    document.querySelectorAll('[data-nav]').forEach((el) => {
      el.classList.toggle('active', el.getAttribute('data-nav') === target);
    });
    closeDrawer();
    if (target === 'Home') {
      resetHomeView();
    } else {
      triggerHudToast(`${target} bridge signal armed on Home Surface.`);
    }
  });
});

// Composer Word Counter & Submit
const composerInput = document.getElementById('composer-input');
const wordCounter = document.getElementById('word-counter');

composerInput.addEventListener('input', () => {
  const words = composerInput.value.trim() ? composerInput.value.trim().split(/\s+/).length : 0;
  wordCounter.textContent = `${words.toLocaleString()} / 10,000w`;
  wordCounter.style.color = words > 10000 ? '#f87171' : '#64748b';
});

document.getElementById('home-composer').addEventListener('submit', (e) => {
  e.preventDefault();
  const text = composerInput.value.trim();
  if (!text) return;
  const words = text.split(/\s+/).length;
  if (words > 10000) {
    triggerHudToast('Blocked: Exceeds 10,000-word governance cap.');
    return;
  }
  triggerHudToast(`Dispatched (${words}w): "${text.slice(0, 44)}${text.length > 44 ? '...' : ''}"`);
  composerInput.value = '';
  wordCounter.textContent = '0 / 10,000w';
});

document.getElementById('file-picker').addEventListener('change', (e) => {
  const file = e.target.files[0];
  if (file) triggerHudToast(`Attached "${file.name}" (${Math.ceil(file.size / 1024)} KB)`);
});

// Mobile Drawer Controls
const drawer = document.getElementById('mobile-drawer');
const backdrop = document.getElementById('mobile-drawer-backdrop');

window.closeDrawer = function () {
  drawer.classList.remove('open');
  backdrop.classList.remove('open');
};

document.getElementById('mobile-menu-btn').addEventListener('click', () => {
  drawer.classList.add('open');
  backdrop.classList.add('open');
});

document.getElementById('drawer-close-btn').addEventListener('click', closeDrawer);
backdrop.addEventListener('click', closeDrawer);
