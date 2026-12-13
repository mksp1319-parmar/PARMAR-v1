const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');

const {
  AnimationController,
  CharacterLifecycleManager,
  CharacterManifest,
  CharacterRegistry,
  CharacterSceneManager,
  ExpressionController,
  NaturalBlinkController,
  ResourceManager,
  VisemeController,
  localAssetPath,
  visemeForPhoneme,
} = require('../interface/static/voki-character-runtime.js');

const rivenManifest = {
  version: 1,
  id: 'riven',
  name: 'RIVEN',
  asset: '/static/assets/voki/riven/RIVEN.glb',
  animations: { idle: 'idle_breathe', walk: 'walk' },
  expressions: { smile: ['mouthSmileLeft', 'mouthSmileRight'] },
  gaze: { left: 'look_left', blinkLeft: 'blink_left' },
  visemes: { PP: 'viseme_PP' },
};

function fakeRoot(x = 0) {
  return {
    position: { x },
    visible: true,
    traverse(callback) {
      callback(this);
    },
  };
}

test('English speech phonemes resolve to the supported VOKKI viseme contract', () => {
  const cases = {
    P: 'PP', B: 'PP', M: 'PP', F: 'FF', V: 'FF', TH: 'TH',
    T: 'DD', D: 'DD', K: 'kk', G: 'kk', NG: 'kk',
    CH: 'CH', JH: 'CH', SH: 'CH', S: 'SS', Z: 'SS',
    N: 'nn', R: 'RR', AA: 'aa', AE: 'aa', AH: 'aa',
    EH: 'E', ER: 'E', EY: 'E', IH: 'I', IY: 'I',
    OW: 'O', OY: 'O', UH: 'U', UW: 'U',
  };
  for (const [phoneme, expected] of Object.entries(cases)) {
    assert.equal(visemeForPhoneme(phoneme), expected, phoneme);
  }
  assert.equal(visemeForPhoneme('unsupported'), null);
  assert.equal(visemeForPhoneme(null), null);
});

test('character manifests validate local asset paths and standard viseme names', () => {
  assert.equal(new CharacterManifest(rivenManifest).id, 'riven');
  for (const pathValue of [
    'https://example.test/character.glb',
    '/static/assets/voki/../private.glb',
    '/static/assets/voki/model.glb?remote=1',
    '/static/assets/voki\\model.glb',
  ]) {
    assert.throws(() => localAssetPath(pathValue, 'Asset'), TypeError);
  }
  assert.throws(() => new CharacterManifest({ ...rivenManifest, visemes: { unknown: 'morph' } }), TypeError);
});

test('registry rejects duplicate identities rather than silently replacing a character', () => {
  const registry = new CharacterRegistry();
  registry.register(rivenManifest);
  assert.throws(() => registry.register(rivenManifest), /already registered/);
  assert.throws(() => registry.get('nyra'), /not registered/);
});

test('scene manager supports solo selection, multi visibility, and a single primary speaker', () => {
  const scene = {
    items: new Set(),
    add(item) { this.items.add(item); },
    remove(item) { this.items.delete(item); },
  };
  const manager = new CharacterSceneManager(scene);
  const riven = fakeRoot();
  const nyra = fakeRoot();
  manager.add('riven', riven);
  manager.add('nyra', nyra);
  manager.select('riven');
  assert.equal(riven.visible, true);
  assert.equal(nyra.visible, false);
  manager.setMode('MULTI-CHARACTER');
  assert.equal(riven.visible, true);
  assert.equal(nyra.visible, true);
  manager.setPrimarySpeaker('nyra');
  assert.equal(manager.primarySpeakerId, 'nyra');
  assert.throws(() => manager.setPrimarySpeaker('althea'), /not loaded/);
  manager.setMode('HYBRID');
  assert.equal(riven.visible, true);
  assert.equal(nyra.visible, true);
  assert.equal(scene.items.size, 2);
});

test('unloading during an in-flight load disposes the late model and prevents scene insertion', async () => {
  const registry = new CharacterRegistry();
  registry.register(rivenManifest);
  const sceneItems = new Set();
  const sceneManager = {
    add(id, model) { sceneItems.add(id); },
    remove(id) { sceneItems.delete(id); },
  };
  let resolveLoad;
  let releases = 0;
  const manager = new CharacterLifecycleManager({
    registry,
    loader: { load: () => new Promise((resolve) => { resolveLoad = resolve; }) },
    sceneManager,
    resourceManager: { release: () => { releases += 1; } },
  });
  const pending = manager.load('riven');
  await manager.unload('riven');
  resolveLoad({ scene: fakeRoot() });
  assert.equal(await pending, null);
  assert.equal(releases, 1);
  assert.equal(sceneItems.size, 0);
  assert.equal(manager.states.get('riven'), 'UNLOADED');
});

test('morph controller reports missing targets and never partially mutates an incomplete mapping', () => {
  const mesh = {
    morphTargetDictionary: { smileLeft: 0, blink: 1 },
    morphTargetInfluences: [0, 0],
  };
  const root = { traverse(callback) { callback(mesh); } };
  const controller = new ExpressionController(root, {
    expressions: { smile: ['smileLeft', 'smileRight'] },
    gaze: { blink: 'blink' },
  });
  const availability = controller.getAvailability();
  assert.deepEqual(availability.expressions.available, []);
  assert.deepEqual(availability.expressions.missing, { smile: ['smileRight'] });
  assert.deepEqual(availability.gaze.available, ['blink']);
  assert.equal(controller.setExpression('smile', 0.8), false);
  assert.deepEqual(mesh.morphTargetInfluences, [0, 0]);
  assert.equal(controller.setGaze('blink'), true);
  assert.deepEqual(mesh.morphTargetInfluences, [0, 1]);
});

test('RIVEN, NYRA, and ALTHEA expose only GLB-audited eye gaze and blink morphs', () => {
  const expectedGaze = {
    left: 'look_left', right: 'look_right', up: 'look_up', down: 'look_down',
    blinkLeft: 'blink_left', blinkRight: 'blink_right',
  };
  for (const id of ['riven', 'nyra', 'althea']) {
    const manifestPath = path.join(__dirname, '..', 'interface', 'static', 'assets', 'voki', id, 'manifest.json');
    const manifest = JSON.parse(fs.readFileSync(manifestPath, 'utf8'));
    assert.deepEqual(manifest.gaze, expectedGaze, id);
    const names = Object.values(expectedGaze);
    const mesh = {
      morphTargetDictionary: Object.fromEntries(names.map((name, index) => [name, index])),
      morphTargetInfluences: names.map(() => 0),
    };
    const root = { traverse(callback) { callback(mesh); } };
    const controller = new ExpressionController(root, { expressions: manifest.expressions, gaze: manifest.gaze });
    assert.deepEqual(controller.getAvailability().gaze.available, Object.keys(expectedGaze), id);
    for (const direction of Object.keys(expectedGaze)) assert.equal(controller.setGaze(direction), true, `${id}:${direction}`);
  }
});

test('gaze vector smoothly addresses both axes and clears stale directional morphs', () => {
  const names = ['look_left', 'look_right', 'look_up', 'look_down', 'blink_left', 'blink_right'];
  const mesh = {
    morphTargetDictionary: Object.fromEntries(names.map((name, index) => [name, index])),
    morphTargetInfluences: names.map(() => 0),
  };
  const root = { traverse(callback) { callback(mesh); } };
  const expression = new ExpressionController(root, {
    gaze: {
      left: 'look_left', right: 'look_right', up: 'look_up', down: 'look_down',
      blinkLeft: 'blink_left', blinkRight: 'blink_right',
    },
  });

  assert.equal(expression.setGazeVector(-0.5, 0.25, 0.4), true);
  const assertInfluences = (expected) => mesh.morphTargetInfluences.forEach((value, index) => {
    assert.ok(Math.abs(value - expected[index]) < 1e-12, `morph ${index}: ${value} ≈ ${expected[index]}`);
  });
  assertInfluences([0.2, 0, 0, 0.1, 0, 0]);
  assert.equal(expression.setGazeVector(0.75, -0.5, 0.4), true);
  assertInfluences([0, 0.3, 0.2, 0, 0, 0]);
  expression.setGazeVector(0, 0, 0.4);
  assertInfluences([0, 0, 0, 0, 0, 0]);
});

test('natural blink smoothly closes and reopens both eyes and clears on disposal', () => {
  const targets = ['blink_left', 'blink_right'];
  const mesh = {
    morphTargetDictionary: Object.fromEntries(targets.map((name, index) => [name, index])),
    morphTargetInfluences: [0, 0],
  };
  const root = { traverse(callback) { callback(mesh); } };
  const expression = new ExpressionController(root, {
    gaze: { blinkLeft: 'blink_left', blinkRight: 'blink_right' },
  });
  const blink = new NaturalBlinkController(expression, {
    initialDelaySeconds: 0,
    minIntervalSeconds: 1,
    maxIntervalSeconds: 1,
    durationSeconds: 0.2,
    random: () => 0,
  });

  assert.ok(blink.update(0.05) > 0.6);
  assert.ok(mesh.morphTargetInfluences[0] > 0.6);
  assert.ok(mesh.morphTargetInfluences[1] > 0.6);
  assert.equal(blink.update(0.05), 1);
  assert.ok(blink.update(0.05) > 0.6);
  assert.equal(blink.update(0.05), 0);
  assert.deepEqual(mesh.morphTargetInfluences, [0, 0]);

  blink.dispose();
  assert.deepEqual(mesh.morphTargetInfluences, [0, 0]);
  assert.equal(blink.update(0.05), 0);
});

test('viseme availability reflects real morph targets, not manifest declarations alone', () => {
  const mesh = {
    morphTargetDictionary: { viseme_PP: 0, viseme_FF: 1 },
    morphTargetInfluences: [0, 0],
  };
  const root = { traverse(callback) { callback(mesh); } };
  const controller = new VisemeController(root, { PP: 'viseme_PP', TH: 'viseme_TH' });
  const availability = controller.getAvailability();
  assert.deepEqual(availability.available, ['PP', 'FF']);
  assert.ok(availability.missing.includes('TH'));
  assert.deepEqual(availability.missingTargets.TH, ['viseme_TH']);
  assert.equal(controller.setViseme('PP', 0.8), true);
  assert.equal(controller.currentViseme, 'PP');
  assert.deepEqual(mesh.morphTargetInfluences, [0.8, 0]);
  assert.equal(controller.setViseme('TH', 0.7), false);
  assert.equal(controller.currentViseme, 'PP');
  assert.deepEqual(mesh.morphTargetInfluences, [0.8, 0]);
});

test('morph controllers drive only mapped face, gaze, and viseme targets', () => {
  const targets = ['mouthSmileLeft', 'mouthSmileRight', 'look_left', 'blink_left', 'viseme_PP'];
  const mesh = {
    morphTargetDictionary: Object.fromEntries(targets.map((target, index) => [target, index])),
    morphTargetInfluences: targets.map(() => 0),
  };
  const model = { traverse: (callback) => callback(mesh) };
  const manifest = new CharacterManifest({
    ...rivenManifest,
    expressions: { smile: ['mouthSmileLeft', 'mouthSmileRight'] },
    gaze: { left: 'look_left', blinkLeft: 'blink_left' },
  });
  const expression = new ExpressionController(model, {
    expressions: manifest.expressions,
    gaze: manifest.gaze,
  });
  assert.equal(expression.setExpression('smile', 0.6), true);
  assert.deepEqual(mesh.morphTargetInfluences.slice(0, 2), [0.6, 0.6]);
  assert.equal(expression.setGaze('left'), true);
  assert.equal(mesh.morphTargetInfluences[2], 1);
  assert.equal(expression.setExpression('unmapped'), false);

  const viseme = new VisemeController(model, new CharacterManifest(rivenManifest).visemes);
  assert.equal(viseme.setViseme('PP', 0.8), true);
  assert.equal(mesh.morphTargetInfluences[4], 0.8);
  assert.equal(viseme.setViseme('aa'), false);
  viseme.clear();
  assert.equal(mesh.morphTargetInfluences[4], 0);
});

test('viseme controller discovers standard speech targets from a loaded GLB without manifest mappings', () => {
  const names = ['sil', 'PP', 'FF', 'TH', 'DD', 'kk', 'CH', 'SS', 'nn', 'RR', 'aa', 'E', 'I', 'O', 'U'];
  const mesh = {
    morphTargetDictionary: Object.fromEntries(names.map((name, index) => [`viseme_${name}`, index])),
    morphTargetInfluences: names.map(() => 0),
  };
  const model = { traverse: (callback) => callback(mesh) };
  const viseme = new VisemeController(model, {});
  assert.equal(viseme.getAvailability().complete, true);
  assert.deepEqual(viseme.getAvailability().available, names);
  assert.equal(viseme.setViseme('TH', 0.7), true);
  assert.equal(mesh.morphTargetInfluences[3], 0.7);
});

test('animation controller cross-fades only clips present in the loaded model', () => {
  const played = [];
  const mixer = {
    clipAction(clip) {
      const action = {
        clip,
        reset() { return this; },
        fadeIn() { return this; },
        fadeOut() { played.push(`fade:${this.clip.name}`); return this; },
        play() { played.push(`play:${this.clip.name}`); return this; },
      };
      return action;
    },
    update(delta) { played.push(`update:${delta}`); },
    stopAllAction() { played.push('stop'); },
  };
  const controller = new AnimationController({
    mixer,
    clips: [{ name: 'idle_breathe' }, { name: 'walk' }],
    mappings: { idle: 'idle_breathe' },
  });
  assert.equal(controller.play('idle'), true);
  assert.equal(controller.play('walk'), true);
  assert.equal(controller.play('jump'), false);
  controller.update(0.02);
  controller.dispose();
  assert.deepEqual(played, [
    'play:idle_breathe',
    'fade:idle_breathe',
    'play:walk',
    'update:0.02',
    'stop',
  ]);
});

test('resource manager disposes shared GPU resources once', () => {
  let geometryDisposals = 0;
  let textureDisposals = 0;
  let materialDisposals = 0;
  let imageCloses = 0;
  const geometry = { dispose() { geometryDisposals += 1; } };
  const image = { close() { imageCloses += 1; } };
  const texture = { isTexture: true, image, dispose() { textureDisposals += 1; } };
  const material = { map: texture, dispose() { materialDisposals += 1; } };
  const child = { geometry, material };
  const gltf = { scene: { traverse: (callback) => { callback(child); callback(child); } } };
  new ResourceManager().release(gltf);
  assert.deepEqual(
    [geometryDisposals, textureDisposals, materialDisposals, imageCloses],
    [1, 1, 1, 1],
  );
});

test('all VOKKI manifests map existing GLB clips, gaze morphs, and 15 authored visemes', () => {
  const root = path.join(__dirname, '../interface/static/assets/voki');
  const manifest = JSON.parse(fs.readFileSync(path.join(root, 'riven/manifest.json'), 'utf8'));
  const catalog = JSON.parse(fs.readFileSync(path.join(root, 'characters.json'), 'utf8'));
  const glb = fs.readFileSync(path.join(root, 'riven/RIVEN.glb'));
  assert.equal(catalog.defaultCharacter, 'riven');
  assert.equal(catalog.characters.length, 3);
  assert.deepEqual(catalog.characters.map(({ id }) => id).sort(), ['althea', 'nyra', 'riven']);
  for (const id of ['nyra', 'althea']) {
    const characterManifest = JSON.parse(fs.readFileSync(path.join(root, id, 'manifest.json'), 'utf8'));
    const validatedManifest = new CharacterManifest(characterManifest);
    assert.equal(validatedManifest.id, id);
    assert.equal(Object.keys(validatedManifest.visemes).length, 15, `${id} exposes the complete 15-viseme contract`);
    const validation = JSON.parse(fs.readFileSync(path.join(root, id, 'validation.json'), 'utf8'));
    assert.equal(validation.status, 'PASS');
    for (const clipName of Object.values(characterManifest.animations)) {
      assert.ok(validation.animation_names.includes(clipName), `${id} animation maps to existing clip ${clipName}`);
    }
  }
  assert.equal(manifest.id, 'riven');

  let offset = 12;
  let document;
  while (offset < glb.length) {
    const length = glb.readUInt32LE(offset);
    const type = glb.readUInt32LE(offset + 4);
    offset += 8;
    if (type === 0x4e4f534a) {
      document = JSON.parse(glb.toString('utf8', offset, offset + length).trim());
      break;
    }
    offset += length;
  }
  assert.ok(document, 'GLB has a JSON chunk');
  const clips = new Set(document.animations.map(({ name }) => name));
  const morphs = new Set(document.meshes.flatMap((mesh) => mesh.extras?.targetNames || []));
  for (const [logicalName, clipName] of Object.entries(manifest.animations)) {
    assert.ok(clips.has(clipName), `${logicalName} maps to an existing clip`);
  }
  for (const morphNames of Object.values(manifest.gaze)) {
    for (const morphName of Array.isArray(morphNames) ? morphNames : [morphNames]) {
      assert.ok(morphs.has(morphName), `gaze mapping resolves to ${morphName}`);
    }
  }
  assert.deepEqual(manifest.expressions, {});
  assert.equal(Object.keys(manifest.visemes).length, 15);
  for (const [viseme, morphName] of Object.entries(manifest.visemes)) {
    assert.ok(morphs.has(morphName), `${viseme} maps to an existing GLB morph`);
  }
  assert.match(manifest.verification.speechVisemes, /15 procedural Body-mesh morph targets authored/);
});
