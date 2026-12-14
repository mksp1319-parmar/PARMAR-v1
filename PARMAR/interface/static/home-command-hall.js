import * as THREE from 'three';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js';

function initializeCommandHall() {
// --- 1. WEBGL COMMAND HALL SCENE ---
const canvas = document.getElementById('command-hall-canvas');
const root = canvas?.closest('.parmar-command-hall');
if (!canvas || !root) return;
let renderer;
try {
  renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true, powerPreference: 'high-performance' });
} catch (error) {
  root.classList.add('webgl-unavailable');
  root.dataset.sceneStatus = 'webgl-unavailable';
  console.warn('PARMAR Home 3D scene unavailable; keeping workspace controls active.', error);
  return;
}
const bounds = root.getBoundingClientRect();
const sceneWidth = Math.max(1, bounds.width);
const sceneHeight = Math.max(1, bounds.height);
renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.5));
renderer.setSize(sceneWidth, sceneHeight, false);
renderer.toneMapping = THREE.ACESFilmicToneMapping;
renderer.toneMappingExposure = 1.15;
renderer.toneMapping = THREE.ACESFilmicToneMapping;
renderer.toneMappingExposure = 1.15;

const scene = new THREE.Scene();
scene.background = new THREE.Color(0x030606);
scene.fog = new THREE.FogExp2(0x030707, 0.032);

const camera = new THREE.PerspectiveCamera(42, sceneWidth / sceneHeight, 0.1, 120);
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
const bloomPass = new UnrealBloomPass(new THREE.Vector2(sceneWidth, sceneHeight), 0.55, 0.65, 0.78);
composer.addPass(bloomPass);


const orbCanvas = document.getElementById('orb-canvas');
const orbCtx = orbCanvas?.getContext('2d') || null;
const orbWaveCanvas = document.getElementById('orb-wave');
const orbWaveCtx = orbWaveCanvas?.getContext('2d') || null;
const vokkiWaveCanvas = document.getElementById('vokki-wave');
const vokkiWaveCtx = vokkiWaveCanvas?.getContext('2d') || null;

const orbPoints = [];
for (let i = 0; i < 420; i++) {
  const phi = Math.acos(-1 + (2 * i) / 420);
  const theta = Math.sqrt(420 * Math.PI) * phi;
  orbPoints.push({ phi, theta });
}
function drawIntelligenceOrb(t) {
  if (!orbCtx || !orbCanvas) return;
  const w=orbCanvas.width, h=orbCanvas.height, cx=w/2, cy=h/2, r=74;
  orbCtx.clearRect(0,0,w,h);
  orbCtx.strokeStyle='rgba(110,231,183,.25)'; orbCtx.lineWidth=1;
  orbCtx.beginPath(); orbCtx.ellipse(cx,cy,r+24,24,-.32,0,Math.PI*2); orbCtx.stroke();
  orbPoints.forEach(pt=>{
    const lon=pt.theta+t*.55, x3=Math.sin(pt.phi)*Math.cos(lon), y3=Math.cos(pt.phi), z3=Math.sin(pt.phi)*Math.sin(lon);
    if(z3>-.15){const alpha=(z3+.15)/1.15;orbCtx.fillStyle='rgba(226,232,240,'+(.15+alpha*.75)+')';orbCtx.fillRect(cx+x3*r,cy+y3*r,1.8,1.8);}
  });
}
function drawWaveform(ctx,w,h,t,amp=1) {
  if(!ctx)return;
  ctx.clearRect(0,0,w,h);ctx.strokeStyle='#34d399';ctx.lineWidth=1.5;ctx.beginPath();
  for(let x=0;x<w;x++){const env=Math.sin((x/w)*Math.PI);const y=h/2+Math.sin(x*.18+t*6)*Math.cos(x*.07-t*3)*(h*.38)*env*amp;if(x===0)ctx.moveTo(x,y);else ctx.lineTo(x,y);}
  ctx.stroke();
}
const clock = new THREE.Clock();
let pointerX=0,pointerY=0,frame=0;
root.addEventListener('pointermove',event=>{
  const rect=root.getBoundingClientRect();
  pointerX=((event.clientX-rect.left)/Math.max(1,rect.width))*2-1;
  pointerY=-((event.clientY-rect.top)/Math.max(1,rect.height))*2+1;
},{passive:true});
function animate(){
  frame=requestAnimationFrame(animate);
  if(document.hidden || document.body.dataset.activeSection!=='home') return;
  const t=clock.getElapsedTime();
  knotGroup.position.y=.42+Math.sin(t*1.4)*.065;
  knotGroup.rotation.y=Math.sin(t*.55)*.08+pointerX*.14;
  knotGroup.rotation.x=Math.cos(t*.45)*.04-pointerY*.08;
  earthMesh.rotation.y=t*.035;
  camera.position.x+=(pointerX*.35-camera.position.x)*.04;
  camera.position.y+=(.55+pointerY*.2-camera.position.y)*.04;
  camera.lookAt(0,.15,0);
  drawIntelligenceOrb(t);drawWaveform(orbWaveCtx,90,22,t,1);drawWaveform(vokkiWaveCtx,240,22,t,1.1);
  composer.render();
}
function resizeScene(){
  const rect=root.getBoundingClientRect(),w=Math.max(1,rect.width),h=Math.max(1,rect.height);
  camera.aspect=w/h;camera.updateProjectionMatrix();renderer.setSize(w,h,false);composer.setSize(w,h);
}
const resizeObserver = typeof ResizeObserver==='function' ? new ResizeObserver(resizeScene) : null;
resizeObserver?.observe(root);
window.addEventListener('resize',resizeScene,{passive:true});
document.addEventListener('visibilitychange',()=>{if(!document.hidden)resizeScene();});
document.getElementById('home-command-recenter')?.addEventListener('click',()=>{pointerX=0;pointerY=0;});
root.querySelectorAll('[data-command-new-chat]').forEach(button=>button.addEventListener('click',()=>{
  document.getElementById('home-command-menu')?.setAttribute('hidden','');
  document.getElementById('home-command-plus')?.setAttribute('aria-expanded','false');
  document.getElementById('sidebar-new-chat-button')?.click();
}));
root.querySelectorAll('[data-command-route]').forEach(button=>button.addEventListener('click',()=>{
  const section=button.getAttribute('data-command-route');
  const nav=document.querySelector('.nav-item[data-section="'+section+'"]');
  nav?.click();
}));
animate();
}
if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded',initializeCommandHall,{once:true});
else initializeCommandHall();
