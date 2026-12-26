import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { VOKKIVisemeController } from './voki-viseme-controller.cjs';
import { VOKKIAnimationController } from './voki-animation-controller.cjs';
import { VOKKIProceduralMotion } from './voki-procedural-motion.cjs';

const CHARACTER_ASSETS = Object.freeze({
  RIVEN: '/static/assets/voki/riven/RIVEN.glb',
  NYRA: '/static/assets/voki/nyra/NYRA.glb',
  ALTHEA: '/static/assets/voki/althea/ALTHEA.glb',
  JAVIAN: '/static/assets/voki/javian/JAVIAN.glb',
  NIKUSH: '/static/assets/voki/nikush/NIKUSH.glb',
  AVIKA: '/static/assets/voki/avika/AVIKA.glb',
  SPARK: '/static/assets/voki/spark/SPARK.glb',
  ARVIAN: '/static/assets/voki/arvian/ARVIAN.glb',
  ELARA: '/static/assets/voki/elara/ELARA.glb',
  PRAM: '/static/assets/voki/pram/PRAM.glb',
  SIENA: '/static/assets/voki/siena/SIENA.glb',
  NEXRA: '/static/assets/voki/nexra/NEXRA.glb',
  KIARA: '/static/assets/voki/kiara/KIARA.glb',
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
    this.motionAllowed = this.motion;
    this.isVisible = true;
    this.onDocumentVisibilityChange = () => this.syncActivity();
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
    this.onViewportResize = () => this.resize();
  }

  async start() {
    if (!this.host || !this.canvas || !window.matchMedia('(min-width: 1025px)').matches || !('WebGLRenderingContext' in window)) return false;
    try {
      this.renderer = new THREE.WebGLRenderer({ canvas: this.canvas, alpha: true, antialias: true });
      this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.6));
      this.renderer.outputColorSpace = THREE.SRGBColorSpace;
      this.renderer.setClearColor(0x000000, 0);

      this.scene = new THREE.Scene();
      this.camera = new THREE.PerspectiveCamera(40, 1, 0.1, 100);
      this.camera.position.set(0, 0.47, 2.0);
      this.scene.add(new THREE.HemisphereLight(0xe8e2d8, 0x242326, 2.0));
      const key = new THREE.DirectionalLight(0xffe2c2, 2.5);
      key.position.set(-2, 4, 4);
      this.scene.add(key);
      const rim = new THREE.DirectionalLight(0xc5d8ff, 1.4);
      rim.position.set(2, 3, -3);
      this.scene.add(rim);

      this.loader = new GLTFLoader();
      this.characterLoadPromises = new Map();
      this.characterLoadErrors = [];
      this.characterSelectionVersion = 0;
      this.host.dataset.characterAssetLoadErrors = '[]';
      this.host.dataset.characterAssetsLoaded = '[]';
      this.host.dataset.characterLoading = this.activeCharacter;
      const initial = await this.loadCharacter(this.activeCharacter);
      if (!initial || this.disposed) throw new Error(`Initial VOKKI character ${this.activeCharacter} could not be loaded.`);


      if (!this.characters.size) throw new Error('No VOKKI 3D character assets could be loaded.');
      if (!this.characters.has(this.activeCharacter)) this.activeCharacter = this.characters.keys().next().value;
      this.refreshCharacterDiagnostics();
      this.host.addEventListener('pointermove', this.onPointerMove, { passive: true });
      this.host.addEventListener('pointerleave', this.onPointerLeave, { passive: true });
      window.addEventListener('resize', this.onViewportResize, { passive: true });
      this.host.dataset.eyeTracking = this.eyeTrackingAvailable ? 'cursor-gaze-active' : 'unavailable';
      this.host.dataset.eyeTrackingSource = [...this.characters.values()].every(item => item.hasBoneGaze) ? 'eye-bones' : 'mixed-controls';
      this.host.dataset.naturalBlink = this.blinkAvailable ? 'active' : 'unavailable';
      this.host.dataset.characterAnimation = [...this.characters.values()].every(item => item.animation?.getAvailability().available)
        ? 'available' : 'partial';
      this.layoutCharacters();
      this.camera.lookAt(0, 0.47, 0);
      this.camera.aspect = Math.max(1, this.host.clientWidth) / Math.max(1, this.host.clientHeight);
      this.camera.updateMatrixWorld(true);
      this.camera.updateProjectionMatrix();
      // Fit against the current desktop stage dimensions.
      this.fitCharactersToStageWidth();
      this.updateCharacterFramingEvidence();
      this.resizeObserver = new ResizeObserver(() => this.resize());
      this.resizeObserver.observe(this.host);
      this.resize();
      // Hide the static reference only after every required 3D asset has loaded
      // and the renderer is ready. This is an explicit DOM state, not a CSS-only
      // assumption, so the fallback cannot cover the active WebGL canvas.
      const fallbackImage = this.host.querySelector('.voki-avatar-default-image');
      if (fallbackImage) {
        fallbackImage.hidden = false;
        fallbackImage.style.visibility = 'hidden';
        fallbackImage.style.opacity = '0';
      }
      this.canvas.hidden = false;
      this.host.dataset.avatarKind = 'vokki-world-3d';
      this.host.dataset.avatarAppearance = 'vokki-world-3d';
      this.host.dataset.activeCharacter = this.activeCharacter;
      this.renderer.render(this.scene, this.camera);
      document.addEventListener('visibilitychange', this.onDocumentVisibilityChange);
      this.syncActivity();
      return true;
    } catch (error) {
      this.canvas.hidden = true;
      const fallbackImage = this.host.querySelector('.voki-avatar-default-image');
      if (fallbackImage) {
        fallbackImage.hidden = false;
        fallbackImage.style.visibility = 'visible';
        fallbackImage.style.opacity = '';
      }
      this.host.dataset.avatarKind = 'local-default';
      this.host.dataset.avatar3dStatus = 'unavailable';
      console.warn('VOKKI 3D world unavailable; preserving reference avatar.', error);
      this.renderer?.dispose();
      this.renderer = null;
      return false;
    }
  }

  async loadCharacter(name) {
    if (this.disposed || !Object.hasOwn(this.assets, name)) return null;
    if (this.characters.has(name)) return this.characters.get(name);
    if (this.characterLoadPromises.has(name)) return this.characterLoadPromises.get(name);
    const promise = (async () => {
      try {
        const gltf = await this.loader.loadAsync(this.assets[name]);
        if (this.disposed || !gltf?.scene) return null;
        const model = gltf.scene;
        const bounds = new THREE.Box3().setFromObject(model);
        const size = bounds.getSize(new THREE.Vector3());
        const center = bounds.getCenter(new THREE.Vector3());
        const scale = 2.25 / Math.max(size.y, 0.1);
        model.scale.set(scale * 0.68, scale, scale);
        model.position.set(-center.x * scale * 0.68, -center.y * scale, -center.z * scale);
        this.scene.add(model);

        const morphMeshes = [];
        const eyeBones = [];
        model.traverse((object) => {
          if (object.isBone) {
            const normalized = String(object.name || '').replace(/[^a-z]/gi, '').toLowerCase();
            if (normalized === 'lefteye' || normalized === 'righteye') {
              eyeBones.push({
                side: normalized === 'lefteye' ? 'left' : 'right',
                bone: object,
                baseQuaternion: object.quaternion.clone(),
                offsetQuaternion: new THREE.Quaternion(),
              });
            }
          }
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
              left: Number.isInteger(dictionary.eyeBlinkLeft) ? dictionary.eyeBlinkLeft : dictionary.blink_left,
              right: Number.isInteger(dictionary.eyeBlinkRight) ? dictionary.eyeBlinkRight : dictionary.blink_right,
            },
          });
        });
        const hasGazeMorphs = morphMeshes.some(mesh => (
          Number.isInteger(mesh.gaze.left)
          && Number.isInteger(mesh.gaze.right)
          && Number.isInteger(mesh.gaze.up)
          && Number.isInteger(mesh.gaze.down)
        ));
        const hasBoneGaze = eyeBones.some(eye => eye.side === 'left')
          && eyeBones.some(eye => eye.side === 'right');
        const hasBlinkMorphs = morphMeshes.some(mesh => (
          Number.isInteger(mesh.blink.left) && Number.isInteger(mesh.blink.right)
        ));
        const mixer = gltf.animations?.length ? new THREE.AnimationMixer(model) : null;
        const proceduralMotion = new VOKKIProceduralMotion(model);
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
          proceduralMotion,
          baseScale: scale,
          boundsCenter: center.clone(),
          horizontalScale: 0.68,
          targetX: 0,
          targetScale: 1,
          gltf,
          visemes: new VOKKIVisemeController(model),
          morphMeshes,
          hasGazeMorphs: hasGazeMorphs || hasBoneGaze,
          hasBoneGaze,
          eyeBones,
          hasBlinkMorphs,
          gazeX: 0,
          gazeY: 0,
          blinkTimer: 3.2 + this.characters.size * 0.7,
          blinkElapsed: 0,
          blinking: false,
        });
        const item = this.characters.get(name);
        if (!item) throw new Error(`Character ${name} did not register after loading.`);
        this.host.dataset.characterAssetsLoaded = JSON.stringify([...this.characters.keys()]);
        this.host.dataset.characterAssetLoadErrors = JSON.stringify(this.characterLoadErrors);
        this.host.dataset.characterLoading = '';
        this.refreshCharacterDiagnostics();
        this.layoutCharacters();
        if (this.camera && this.renderer) {
          this.fitCharactersToStageWidth();
          this.updateCharacterFramingEvidence();
          this.renderer.render(this.scene, this.camera);
        }
        return item;
      } catch (error) {
        const message = String(error?.message || error || 'Unknown GLB loading error').slice(0, 500);
        this.characterLoadErrors = this.characterLoadErrors.filter(entry => entry.character !== name);
        this.characterLoadErrors.push({ character: name, message });
        this.host.dataset.characterAssetLoadErrors = JSON.stringify(this.characterLoadErrors);
        this.host.dataset.characterLoading = '';
        throw error;
      } finally {
        this.characterLoadPromises.delete(name);
      }
    })();
    this.characterLoadPromises.set(name, promise);
    return promise;
  }

  refreshCharacterDiagnostics() {
    const entries = [...this.characters.entries()];
    this.eyeTrackingAvailable = entries.length > 0 && entries.every(([, item]) => item.hasGazeMorphs);
    this.blinkAvailable = entries.length > 0 && entries.every(([, item]) => item.hasBlinkMorphs);
    const reports = entries.map(([character, item]) => ({
      character,
      ...item.visemes.getAvailability(),
      gazeAvailable: item.hasGazeMorphs,
      gazeSource: item.hasBoneGaze ? 'eye-bones' : (item.hasGazeMorphs ? 'morph-targets' : 'unavailable'),
      blinkAvailable: item.hasBlinkMorphs,
      proceduralAnimation: item.proceduralMotion?.getAvailability() || { available: false, bones: [], supportedIntents: [] },
    }));
    this.host.dataset.speechVisemeReport = JSON.stringify(reports);
    this.host.dataset.proceduralAnimationReport = JSON.stringify(reports.map(({ character, proceduralAnimation }) => ({ character, ...proceduralAnimation })));
    this.host.dataset.speechVisemes = reports.length && reports.every(report => report.complete) ? 'complete' : 'incomplete';
    this.host.dataset.speechVisemeCount = String(reports.length ? Math.min(...reports.map(report => report.available.length)) : 0);
    this.host.dataset.eyeTracking = this.eyeTrackingAvailable ? 'cursor-gaze-active' : 'unavailable';
    this.host.dataset.eyeTrackingSource = entries.length && entries.every(([, item]) => item.hasBoneGaze) ? 'eye-bones' : 'mixed-controls';
    this.host.dataset.naturalBlink = this.blinkAvailable ? 'active' : 'unavailable';
    this.host.dataset.characterAnimation = entries.length && entries.every(([, item]) => item.animation?.getAvailability().available)
      ? 'available' : 'partial';
    this.syncActiveSpeechVisemeStatus();
  }

  updateCharacterFramingEvidence() {
    const reports = [...this.characters.entries()].map(([name, item]) => {
      const bounds = new THREE.Box3().setFromObject(item.model);
      const height = bounds.max.y - bounds.min.y;
      const project = (x, y, z) => new THREE.Vector3(x, y, z).project(this.camera);
      const corners = [];
      for (const x of [bounds.min.x, bounds.max.x]) {
        for (const y of [bounds.min.y, bounds.max.y]) {
          for (const z of [bounds.min.z, bounds.max.z]) corners.push(project(x, y, z));
        }
      }
      return {
        name,
        headTopNdc: project(0, bounds.max.y, 0).y,
        stomachEdgeNdc: project(0, bounds.min.y + height * 0.47, 0).y,
        hipLineNdc: project(0, bounds.min.y + height * 0.34, 0).y,
        modelLeftNdc: Math.min(...corners.map(point => point.x)),
        modelRightNdc: Math.max(...corners.map(point => point.x)),
      };
    });
    this.host.dataset.characterFraming = 'stomach-up';
    this.host.dataset.characterFramingEvidence = JSON.stringify(reports);
  }

  layoutCharacters() {
    // Present one selected digital human at portrait scale. The three character
    // assets remain loaded and switchable, but are never compressed into a
    // distant full-body lineup inside the narrow desktop presence stage.
    for (const [name, item] of this.characters) {
      const active = name === this.activeCharacter;
      item.model.visible = active;
      item.targetScale = 1;
      item.targetX = -item.boundsCenter.x * item.baseScale * item.horizontalScale;
      if (!active) {
        item.model.position.x = 0;
        item.model.scale.set(item.baseScale * item.horizontalScale, item.baseScale, item.baseScale);
      }
    }
    if (!this.motion) {
      for (const item of this.characters.values()) {
        item.model.position.x = item.targetX;
        if (item.model.visible) item.model.scale.set(item.baseScale * item.targetScale * item.horizontalScale, item.baseScale * item.targetScale, item.baseScale * item.targetScale);
      }
      if (this.renderer && this.scene && this.camera) this.renderer.render(this.scene, this.camera);
    }
  }

  getAvailableCharacters() {
    return Object.keys(this.assets);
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
    if (item.hasGazeMorphs && !item.hasBoneGaze) {
      this.applyMorph(item.morphMeshes, 'gaze', 'left', Math.max(0, -item.gazeX) * 0.42);
      this.applyMorph(item.morphMeshes, 'gaze', 'right', Math.max(0, item.gazeX) * 0.42);
      this.applyMorph(item.morphMeshes, 'gaze', 'up', Math.max(0, item.gazeY) * 0.34);
      this.applyMorph(item.morphMeshes, 'gaze', 'down', Math.max(0, -item.gazeY) * 0.34);
    }
    if (item.hasBoneGaze) {
      const yaw = THREE.MathUtils.clamp(item.gazeX * 0.28, -0.28, 0.28);
      const pitch = THREE.MathUtils.clamp(-item.gazeY * 0.18, -0.18, 0.18);
      for (const eye of item.eyeBones) {
        eye.offsetQuaternion.setFromEuler(new THREE.Euler(pitch, yaw, 0, 'XYZ'));
        eye.bone.quaternion.copy(eye.baseQuaternion).multiply(eye.offsetQuaternion);
      }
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

  transitionViseme(name, intensity = 1, durationMs = 80) {
    if (this.disposed) return false;
    const item = this.characters.get(this.activeCharacter);
    return item?.visemes.transitionTo(name, intensity, this.motionAllowed ? durationMs : 0) || false;
  }

  setPhoneme(phoneme, intensity = 1, durationMs = 55) {
    if (this.disposed) return false;
    const item = this.characters.get(this.activeCharacter);
    return item?.visemes.setPhoneme(phoneme, intensity, this.motionAllowed ? durationMs : 0) || false;
  }

  clearViseme(durationMs = 0) {
    const item = this.characters.get(this.activeCharacter);
    item?.visemes.clear(durationMs);
  }

  getSpeechVisemeAvailability(name = this.activeCharacter) {
    return this.characters.get(name)?.visemes.getAvailability() || null;
  }

  syncActiveSpeechVisemeStatus(name = this.activeCharacter) {
    const availability = this.getSpeechVisemeAvailability(name);
    if (!availability || !this.host) return false;
    this.host.dataset.activeSpeechVisemes = availability.complete ? 'complete' : 'incomplete';
    this.host.dataset.activeSpeechVisemeCount = String(availability.available.length);
    this.host.dataset.activeSpeechVisemesMissing = availability.missing.join(',');
    return true;
  }

  async setActiveCharacter(name) {
    if (!Object.hasOwn(this.assets, name) || this.disposed) return false;
    const version = ++this.characterSelectionVersion;
    this.host.dataset.characterLoading = name;
    try {
      const item = await this.loadCharacter(name);
      if (!item || this.disposed || version !== this.characterSelectionVersion) return false;
      this.activeCharacter = name;
      this.layoutCharacters();
      this.host.dataset.activeCharacter = name;
      this.host.dataset.characterLoading = '';
      delete this.host.dataset.characterSelectionError;
      this.syncActiveSpeechVisemeStatus(name);
      this.playAnimation('idle', name);
      this.renderer?.render(this.scene, this.camera);
      return true;
    } catch {
      this.host.dataset.characterLoading = '';
      this.host.dataset.characterSelectionError = name;
      return false;
    }
  }

  playAnimation(intent, character = this.activeCharacter) {
    if (this.disposed) return { played: false, reason: 'disposed' };
    const item = this.characters.get(character);
    if (!item?.animation) return { played: false, reason: 'character_or_animation_unavailable' };
    const result = item.animation.play(intent);
    if (result.played) item.proceduralMotion?.reset();
    const resolved = result.played ? result : item.proceduralMotion?.play(intent);
    this.host.dataset.characterAnimation = resolved?.played ? intent : 'unavailable';
    this.host.dataset.characterAnimationSource = resolved?.source || 'glb-clip';
    this.host.dataset.characterAnimationClip = result.clipName || '';
    return resolved || result;
  }

  getAnimationAvailability(character = this.activeCharacter) {
    return this.characters.get(character)?.animation?.getAvailability() || {
      available: false,
      clips: [],
    };
  }

  setLifecycleState(rawState) {
    const allowed = new Set(['UNKNOWN','IDLE','LISTENING','THINKING','ANALYZING','RISK_CHECK','WAITING_FOR_HUMAN','ENFORCEMENT_ALLOWED','PROVIDER','RESPONSE_SAFETY','RELEASED','WITHHELD','PROVIDER_FAILED','BLOCKED']);
    const candidate = String(rawState || 'UNKNOWN').toUpperCase();
    this.lifecycleState = allowed.has(candidate) ? candidate : 'UNKNOWN';
    const palettes = {
      IDLE:[0x56c9ff,0xb5eaff,0x168ee8], LISTENING:[0x63e6d1,0xc4fff4,0x16b99b],
      THINKING:[0x62b9ff,0xb5e2ff,0x167fda], ANALYZING:[0x7dbdff,0xd0e8ff,0x347fd1],
      RISK_CHECK:[0xf0bd68,0xffe4ad,0xb87822], WAITING_FOR_HUMAN:[0xf0bd68,0xffe4ad,0xb87822],
      ENFORCEMENT_ALLOWED:[0x83d8bd,0xd2fff0,0x299c78], PROVIDER:[0x62b9ff,0xb5e2ff,0x167fda],
      RESPONSE_SAFETY:[0xf0bd68,0xffe4ad,0xb87822], RELEASED:[0x83e4d1,0xd6fff7,0x25b99a],
      WITHHELD:[0xe18a91,0xffc9cd,0x9d3f4a], PROVIDER_FAILED:[0xe18a91,0xffc9cd,0x9d3f4a],
      BLOCKED:[0xe18a91,0xffc9cd,0x9d3f4a], UNKNOWN:[0x91a8bd,0xc5d2df,0x506b83],
    };
    const colors = palettes[this.lifecycleState];
    this.lifecycleMaterials?.cyan.color.setHex(colors[0]);
    this.lifecycleMaterials?.pale.color.setHex(colors[1]);
    this.lifecycleMaterials?.glow.color.setHex(colors[2]);
    if (this.host) {
      this.host.dataset.spatialLifecycle = this.lifecycleState;
      this.host.dataset.spatialStateSource = 'parmar-voki-lifecycle';
    }
  }

  fitCharactersToStageWidth() {
    if (!this.camera) return;
    // Rebuild from the uncompressed baseline on every resize. This avoids
    // cumulative X distortion and keeps each model inside the stage at
    // different desktop aspect ratios.
    for (const item of this.characters.values()) {
      const scale = item.baseScale * item.targetScale;
      item.model.scale.set(scale * 0.68, scale, scale);
      item.model.updateMatrixWorld(true);
      const bounds = new THREE.Box3().setFromObject(item.model);
      const projectedX = [bounds.min.x, bounds.max.x].flatMap(x => (
        [bounds.min.y, bounds.max.y].flatMap(y => (
          [bounds.min.z, bounds.max.z].map(z => new THREE.Vector3(x, y, z).project(this.camera).x)
        ))
      ));
      const maxHorizontalExtent = Math.max(...projectedX.map(value => Math.abs(value)));
      const fitFactor = maxHorizontalExtent > 0.66 ? 0.66 / maxHorizontalExtent : 1;
      item.horizontalScale = 0.68 * fitFactor;
      item.model.scale.x = scale * item.horizontalScale;
      // Keep the measured GLB bounds centered as horizontal fitting changes.
      item.targetX = -item.boundsCenter.x * scale * item.horizontalScale;
      item.model.position.x = item.targetX;
      item.model.position.z = -item.boundsCenter.z * scale;
      item.model.updateMatrixWorld(true);
    }
    const framingReports = [...this.characters.entries()].map(([name, item]) => {
      const bounds = new THREE.Box3().setFromObject(item.model);
      const height = bounds.max.y - bounds.min.y;
      const project = (x, y, z) => new THREE.Vector3(x, y, z).project(this.camera);
      const corners = [];
      for (const x of [bounds.min.x, bounds.max.x]) {
        for (const y of [bounds.min.y, bounds.max.y]) {
          for (const z of [bounds.min.z, bounds.max.z]) corners.push(project(x, y, z));
        }
      }
      return {
        name,
        headTopNdc: project(0, bounds.max.y, 0).y,
        stomachEdgeNdc: project(0, bounds.min.y + height * 0.47, 0).y,
        hipLineNdc: project(0, bounds.min.y + height * 0.34, 0).y,
        modelLeftNdc: Math.min(...corners.map(point => point.x)),
        modelRightNdc: Math.max(...corners.map(point => point.x)),
      };
    });
    this.host.dataset.characterFramingEvidence = JSON.stringify(framingReports);
  }

  resize() {
    if (!this.renderer || !this.host) return;
    const fallbackImage = this.host.querySelector('.voki-avatar-default-image');
    const desktop = window.matchMedia('(min-width: 1025px)').matches;
    if (!desktop) {
      if (this.frame) cancelAnimationFrame(this.frame);
      this.frame = 0;
      this.canvas.hidden = true;
      if (fallbackImage) {
        fallbackImage.hidden = false;
        fallbackImage.style.visibility = 'visible';
        fallbackImage.style.opacity = '';
      }
      this.host.dataset.avatarKind = 'local-default';
      this.host.dataset.avatarAppearance = 'local-default';
      return;
    }
    const width = Math.max(1, this.host.clientWidth);
    const height = Math.max(1, this.host.clientHeight);
    this.renderer.setSize(width, height, false);
    this.camera.aspect = width / height;
    this.camera.updateProjectionMatrix();
    this.fitCharactersToStageWidth();
    this.canvas.hidden = false;
    if (fallbackImage) {
      fallbackImage.hidden = false;
      fallbackImage.style.visibility = 'hidden';
      fallbackImage.style.opacity = '0';
    }
    this.host.dataset.avatarKind = 'vokki-world-3d';
    this.host.dataset.avatarAppearance = 'vokki-world-3d';
    this.syncActivity();
  }

  syncActivity() {
    if (this.disposed || !this.renderer) return;
    const shouldRun = this.isVisible && document.visibilityState === 'visible' && this.motionAllowed;
    if (shouldRun && !this.frame) {
      this.clock.getDelta();
      this.frame = requestAnimationFrame(() => this.animate());
    } else if (!shouldRun && this.frame) {
      cancelAnimationFrame(this.frame);
      this.frame = 0;
      this.clock.getDelta();
    }
    if (!this.motionAllowed && this.isVisible && document.visibilityState === 'visible') {
      this.renderer.render(this.scene, this.camera);
    }
  }

  animate() {
    this.frame = 0;
    if (this.disposed || !this.renderer || !this.isVisible || document.visibilityState !== 'visible' || !this.motionAllowed || !window.matchMedia('(min-width: 1025px)').matches) return;
    this.frame = requestAnimationFrame(() => this.animate());
    const delta = Math.min(this.clock.getDelta(), 0.05);
    for (const item of this.characters.values()) {
      item.mixer?.update(delta);
      item.proceduralMotion?.update(delta);
      item.visemes.update(delta);
      this.updateFacialMotion(item, delta);
      item.model.position.x += (item.targetX - item.model.position.x) * Math.min(1, delta * 5);
      const target = item.baseScale * item.targetScale;
      const current = item.model.scale.x;
      const next = current + (target - current) * Math.min(1, delta * 4);
      item.model.scale.set(next * item.horizontalScale, next, next);
    }
    this.renderer.render(this.scene, this.camera);
  }

  dispose() {
    this.disposed = true;
    cancelAnimationFrame(this.frame);
    this.resizeObserver?.disconnect();
    this.host?.removeEventListener('pointermove', this.onPointerMove);
    this.host?.removeEventListener('pointerleave', this.onPointerLeave);
    window.removeEventListener('resize', this.onViewportResize);
    document.removeEventListener('visibilitychange', this.onDocumentVisibilityChange);
    for (const item of this.characters.values()) item.animation?.dispose();
    for (const item of this.characters.values()) item.proceduralMotion?.dispose();
    for (const item of this.characters.values()) item.mixer?.stopAllAction();
    this.renderer?.dispose();
    this.characters.clear();
  }
}

window.PARMARVOKKI3D = Object.freeze({ VOKKI3DRuntime, CHARACTER_ASSETS });


/**
 * Independent Home-only spatial intelligence visualization.
 * It deliberately does not mount a character, touch the dedicated VOKKI
 * workspace, or alter the existing VOKKI3DRuntime lifecycle.
 */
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
