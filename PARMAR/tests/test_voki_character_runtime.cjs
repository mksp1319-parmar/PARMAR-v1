const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');

const {
  AnimationController,
  BlinkController,
  CharacterLifecycleManager,
  CharacterManifest,
  CharacterRegistry,
  CharacterSceneManager,
  ExpressionController,
  LipSyncTimelineController,
  MorphTargetController,
  ResourceManager,
  VisemeController,
  localAssetPath,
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

test('avatar identity refresh preserves the three-character presentation state', () => {
  const avatar = fs.readFileSync(path.join(__dirname, '../interface/static/voki-avatar.js'), 'utf8');
  assert.match(avatar, /avatarKind = activeCharacter \? 'trio-3d' : 'loading'/);
  assert.match(avatar, /avatarAppearance = activeCharacter \? 'trio-3d' : 'loading'/);
  assert.match(avatar, /setAttribute\('data-voki-trio', 'true'\)/);
});

test('portrait framing derives safe bounds from both hands and the head across animation samples', () => {
  const entry = fs.readFileSync(path.join(__dirname, '../interface/static/voki-3d-entry.js'), 'utf8');
  assert.match(entry, /getObjectByName\('hand_l'\)/);
  assert.match(entry, /getObjectByName\('hand_r'\)/);
  assert.match(entry, /getObjectByName\('head'\)/);
  assert.match(entry, /mixer\.setTime\(/);
  assert.match(entry, /morphTargetInfluences: object\.morphTargetInfluences/);
  assert.match(entry, /state\.object\.morphTargetInfluences\[index\] = value/);
  assert.match(entry, /bottom: bottom - 0\.18/);
  assert.match(entry, /top: top \+ 0\.20/);
  assert.match(entry, /horizontalRadius: horizontalRadius \+ 0\.10/);
  assert.match(entry, /portraitBounds\.horizontalRadius \* 2/);
  assert.match(entry, /portraitBottom = Math\.min/);
  assert.match(entry, /portraitTop = Math\.max/);
  assert.ok(
    entry.indexOf('const portraitBounds = measurePortraitBounds')
      < entry.indexOf('model.userData.vokiLayoutWidth = Math.max'),
    'measure hand bounds before using them for layout width',
  );
});

test('trio presence expands the 3D host to the stage instead of the legacy single-avatar slot', () => {
  const css = fs.readFileSync(path.join(__dirname, '../interface/static/styles.css'), 'utf8');
  assert.match(css, /\.voki-presence\[data-voki-trio="true"\]\s*\{[^}]*width:\s*100%/s);
  assert.match(css, /\.voki-presence\[data-voki-trio="true"\]\s+\.voki-avatar\s*\{[^}]*position:\s*absolute/s);
  const entry = fs.readFileSync(path.join(__dirname, '../interface/static/voki-3d-entry.js'), 'utf8');
  assert.match(entry, /setAttribute\('data-voki-trio', 'true'\)/);
  assert.match(entry, /this\.host\.dataset\.avatarKind = 'trio-3d'/);
});

test('trio layout uses complete model bounds and speaker selection never hides the other characters', () => {
  const scene = { items: new Set(), add(item) { this.items.add(item); }, remove(item) { this.items.delete(item); } };
  const manager = new CharacterSceneManager(scene, 0.2);
  const trio = [fakeRoot(), fakeRoot(), fakeRoot()];
  trio.forEach((root, index) => { root.userData = { vokiLayoutWidth: [1.2, 1.5, 1.1][index] }; });
  ['althea', 'nyra', 'riven'].forEach((id, index) => manager.add(id, trio[index]));
  manager.setMode('MULTI-CHARACTER');
  const bounds = trio.map((root) => ({
    left: root.position.x - root.userData.vokiLayoutWidth / 2,
    right: root.position.x + root.userData.vokiLayoutWidth / 2,
  }));
  assert.ok(bounds[0].right < bounds[1].left);
  assert.ok(bounds[1].right < bounds[2].left);
  assert.equal(manager.layoutWidth(), 4.2);
  manager.select('nyra');
  assert.deepEqual(trio.map((root) => root.visible), [true, true, true]);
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

test('morph target updates are atomic when any mapped target is missing', () => {
  const firstMesh = {
    morphTargetDictionary: { existing: 0 },
    morphTargetInfluences: [0.25],
  };
  const secondMesh = {
    morphTargetDictionary: { existing: 1 },
    morphTargetInfluences: [0.1, 0.4],
  };
  const controller = new MorphTargetController(
    { traverse: (callback) => { callback(firstMesh); callback(secondMesh); } },
    {
      partial: ['existing', 'missing'],
      duplicated: ['existing', 'existing'],
    },
  );

  assert.equal(controller.set('partial', 0.9), false);
  assert.deepEqual(firstMesh.morphTargetInfluences, [0.25]);
  assert.deepEqual(secondMesh.morphTargetInfluences, [0.1, 0.4]);
  assert.equal(controller.values.has('partial'), false);

  assert.equal(controller.set('duplicated', 0.7), true);
  assert.deepEqual(firstMesh.morphTargetInfluences, [0.7]);
  assert.deepEqual(secondMesh.morphTargetInfluences, [0.1, 0.7]);
});

test('grouped facial updates keep blink, expression, and viseme states atomic', () => {
  const blinkMesh = {
    morphTargetDictionary: { blink_left: 0 },
    morphTargetInfluences: [0.2],
  };
  const blink = new ExpressionController(
    { traverse: (callback) => callback(blinkMesh) },
    { gaze: { blinkLeft: 'blink_left', blinkRight: 'blink_right' } },
  );
  assert.equal(blink.setBlink(1), false);
  assert.deepEqual(blinkMesh.morphTargetInfluences, [0.2]);

  const expressionMesh = {
    morphTargetDictionary: { smile: 0 },
    morphTargetInfluences: [0],
  };
  const expression = new ExpressionController(
    { traverse: (callback) => callback(expressionMesh) },
    { expressions: { smile: 'smile', concern: 'missing_concern' } },
  );
  assert.equal(expression.setExpression('smile'), false);
  assert.equal(expression.setExpression('concern'), false);
  assert.deepEqual(expressionMesh.morphTargetInfluences, [0]);
  assert.equal(expression.currentExpression, null);

  const visemeMesh = {
    morphTargetDictionary: { viseme_PP: 0 },
    morphTargetInfluences: [0],
  };
  const viseme = new VisemeController(
    { traverse: (callback) => callback(visemeMesh) },
    { PP: 'viseme_PP', aa: 'missing_aa' },
  );
  assert.equal(viseme.setViseme('PP', 0.8), false);
  assert.equal(viseme.setViseme('aa', 1), false);
  assert.deepEqual(visemeMesh.morphTargetInfluences, [0]);
  assert.equal(viseme.currentViseme, null);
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

test('RIVEN manifest matches existing GLB clips and gaze morphs without claiming visemes', () => {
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
    assert.deepEqual(validatedManifest.visemes, {});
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
  const canonicalDocuments = [['riven', document]];
  for (const id of ['althea', 'nyra']) {
    const bytes = fs.readFileSync(path.join(root, id, `${id.toUpperCase()}.glb`));
    let cursor = 12;
    let parsed = null;
    while (cursor < bytes.length) {
      const chunkLength = bytes.readUInt32LE(cursor);
      const chunkType = bytes.readUInt32LE(cursor + 4);
      cursor += 8;
      if (chunkType === 0x4e4f534a) {
        parsed = JSON.parse(bytes.toString('utf8', cursor, cursor + chunkLength).trim());
        break;
      }
      cursor += chunkLength;
    }
    assert.ok(parsed, `${id} GLB has a JSON chunk`);
    canonicalDocuments.push([id, parsed]);
  }
  for (const [id, characterDocument] of canonicalDocuments) {
    const jointNames = new Set((characterDocument.skins || []).flatMap(
      (skin) => (skin.joints || []).map((nodeIndex) => characterDocument.nodes[nodeIndex]?.name),
    ));
    for (const requiredBone of ['head', 'hand_l', 'hand_r']) {
      assert.ok(jointNames.has(requiredBone), `${id} canonical rig contains ${requiredBone}`);
    }
    assert.ok(characterDocument.animations?.length, `${id} has animation clips for hand-envelope sampling`);
  }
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
  assert.deepEqual(manifest.visemes, {});
  assert.equal(manifest.verification.speechVisemes, 'Not present in the existing GLB');
});


test('expression controller cross-fades only mapped emotion morphs', () => {
  const targets = ['expression_smile', 'expression_concern'];
  const mesh = {
    morphTargetDictionary: Object.fromEntries(targets.map((target, index) => [target, index])),
    morphTargetInfluences: [0, 0],
  };
  const expression = new ExpressionController({ traverse: (callback) => callback(mesh) }, {
    expressions: { smile: ['expression_smile'], concern: ['expression_concern'] },
  });
  assert.equal(expression.transitionTo('smile', 0.2), true);
  expression.update(0.1);
  assert.ok(Math.abs(mesh.morphTargetInfluences[0] - 0.5) < 1e-9);
  assert.equal(mesh.morphTargetInfluences[1], 0);
  expression.update(0.1);
  assert.deepEqual(mesh.morphTargetInfluences, [1, 0]);
  assert.equal(expression.currentExpression, 'smile');
  expression.transitionTo('concern', 0.2);
  expression.update(0.1);
  assert.ok(Math.abs(mesh.morphTargetInfluences[0] - 0.5) < 1e-9);
  assert.ok(Math.abs(mesh.morphTargetInfluences[1] - 0.5) < 1e-9);
  expression.update(0.1);
  assert.deepEqual(mesh.morphTargetInfluences, [0, 1]);
  assert.equal(expression.setExpression('anger'), false);
  assert.deepEqual(mesh.morphTargetInfluences, [0, 1]);
  expression.transitionTo('neutral', 0.2);
  expression.update(0.2);
  assert.deepEqual(mesh.morphTargetInfluences, [0, 0]);
});

test('blink controller animates both verified eyelids smoothly and resets on disposal', () => {
  const targets = ['blink_left', 'blink_right'];
  const mesh = {
    morphTargetDictionary: Object.fromEntries(targets.map((target, index) => [target, index])),
    morphTargetInfluences: [0, 0],
  };
  const expression = new ExpressionController({ traverse: (callback) => callback(mesh) }, {
    gaze: { blinkLeft: 'blink_left', blinkRight: 'blink_right' },
  });
  const blink = new BlinkController({
    expression,
    random: () => 0.5,
    minInterval: 4,
    maxInterval: 4,
    duration: 0.2,
  });
  assert.equal(blink.update(3.99), false);
  assert.equal(blink.update(0.02), true);
  assert.deepEqual(mesh.morphTargetInfluences, [0, 0]);
  blink.update(0.05);
  assert.ok(mesh.morphTargetInfluences[0] > 0 && mesh.morphTargetInfluences[0] < 1);
  assert.deepEqual(mesh.morphTargetInfluences, [mesh.morphTargetInfluences[0], mesh.morphTargetInfluences[0]]);
  blink.update(0.05);
  assert.deepEqual(mesh.morphTargetInfluences, [1, 1]);
  blink.update(0.1);
  assert.deepEqual(mesh.morphTargetInfluences, [0, 0]);
  blink.dispose();
  assert.equal(blink.update(1), false);
});

test('NYRA and ALTHEA manifests expose only the audited blink and gaze targets', () => {
  const root = path.join(__dirname, '../interface/static/assets/voki');
  for (const id of ['nyra', 'althea']) {
    const manifest = JSON.parse(fs.readFileSync(path.join(root, id, 'manifest.json'), 'utf8'));
    assert.deepEqual(manifest.gaze, {
      left: ['look_left'],
      right: ['look_right'],
      up: ['look_up'],
      down: ['look_down'],
      blinkLeft: ['blink_left'],
      blinkRight: ['blink_right'],
    });
    assert.deepEqual(manifest.expressions, {});
    assert.deepEqual(manifest.visemes, {});
  }
});


test('audio-clock lip-sync applies timestamped visemes and supports seeks and silence', () => {
  const names = ['PP', 'FF', 'aa'];
  const mesh = {
    morphTargetDictionary: Object.fromEntries(names.map((name, index) => [`viseme_${name}`, index])),
    morphTargetInfluences: [0, 0, 0],
  };
  const viseme = new VisemeController({ traverse: (callback) => callback(mesh) },
    Object.fromEntries(names.map((name) => [name, `viseme_${name}`])));
  const timeline = new LipSyncTimelineController(viseme);
  assert.equal(timeline.setTimeline([
    { time: 0.42, viseme: 'aa', weight: 0.8 },
    { time: 0.1, viseme: 'PP' },
    { time: 0.25, viseme: 'FF', weight: 0.5 },
  ]), 3);
  assert.equal(timeline.update(0.05), null);
  assert.deepEqual(mesh.morphTargetInfluences, [0, 0, 0]);
  assert.equal(timeline.update(0.12), 'PP');
  assert.deepEqual(mesh.morphTargetInfluences, [1, 0, 0]);
  assert.equal(timeline.update(0.3), 'FF');
  assert.deepEqual(mesh.morphTargetInfluences, [0, 0.5, 0]);
  assert.equal(timeline.update(0.5), 'aa');
  assert.deepEqual(mesh.morphTargetInfluences, [0, 0, 0.8]);
  assert.equal(timeline.update(0.2), 'PP', 'audio seeks resolve against the supplied playback clock');
  assert.deepEqual(mesh.morphTargetInfluences, [1, 0, 0]);
  timeline.cancel();
  assert.deepEqual(mesh.morphTargetInfluences, [0, 0, 0]);
});

test('audio-clock lip-sync rejects invalid timestamps, duplicate times and unavailable morphs', () => {
  const mesh = {
    morphTargetDictionary: { viseme_PP: 0 },
    morphTargetInfluences: [0],
  };
  const viseme = new VisemeController({ traverse: (callback) => callback(mesh) }, { PP: 'viseme_PP' });
  const timeline = new LipSyncTimelineController(viseme);
  assert.throws(() => timeline.setTimeline([{ time: -1, viseme: 'PP' }]), /timestamp/);
  assert.throws(() => timeline.setTimeline([{ time: 0, viseme: 'FF' }]), /unavailable viseme/);
  assert.throws(() => timeline.setTimeline([
    { time: 0.1, viseme: 'PP' }, { time: 0.1, viseme: 'PP' },
  ]), /unique/);
  assert.throws(() => timeline.update(Number.NaN), /playback time/);
  assert.throws(() => timeline.setTimeline(Array(10001).fill({ time: 0, viseme: 'PP' })), /10000/);
});
