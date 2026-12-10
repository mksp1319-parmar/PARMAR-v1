'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const test = require('node:test');

const { auditCharacter, parseGlbJson, REQUIRED_VISEMES } = require('../../riven_pipeline/audit_voki_character_assets.cjs');

function makeGlb(document) {
  const json = Buffer.from(JSON.stringify(document));
  const padding = (4 - (json.length % 4)) % 4;
  const chunk = Buffer.concat([json, Buffer.alloc(padding, 0x20)]);
  const header = Buffer.alloc(12);
  header.write('glTF', 0, 'ascii');
  header.writeUInt32LE(2, 4);
  header.writeUInt32LE(12 + 8 + chunk.length, 8);
  const chunkHeader = Buffer.alloc(8);
  chunkHeader.writeUInt32LE(chunk.length, 0);
  chunkHeader.writeUInt32LE(0x4E4F534A, 4);
  return Buffer.concat([header, chunkHeader, chunk]);
}

test('GLB parser validates v2 header and extracts JSON chunk', () => {
  const glb = makeGlb({ asset: { version: '2.0' }, nodes: [{ name: 'Head' }] });
  assert.equal(parseGlbJson(glb).nodes[0].name, 'Head');
  assert.throws(() => parseGlbJson(Buffer.from('not-a-glb')), /Invalid GLB/);
  const corrupt = Buffer.from(glb);
  corrupt.writeUInt32LE(1, 4);
  assert.throws(() => parseGlbJson(corrupt), /version 2/);
});

test('canonical speech viseme contract contains fourteen morph targets; silence is neutral state', () => {
  assert.equal(REQUIRED_VISEMES.length, 14);
  assert.deepEqual(REQUIRED_VISEMES, ['PP', 'FF', 'TH', 'DD', 'kk', 'CH', 'SS', 'nn', 'RR', 'aa', 'E', 'I', 'O', 'U']);
});

test('character audit never promotes manifests with empty expression or viseme maps', () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'voki-audit-'));
  try {
    const dir = path.join(root, 'sample');
    fs.mkdirSync(dir);
    fs.writeFileSync(path.join(dir, 'manifest.json'), JSON.stringify({
      name: 'SAMPLE',
      asset: '/static/assets/voki/sample/SAMPLE.glb',
      animations: { idle: 'idle' },
      expressions: {},
      visemes: {},
    }));
    fs.writeFileSync(path.join(dir, 'SAMPLE.glb'), makeGlb({
      asset: { version: '2.0' },
      nodes: [{ name: 'Head' }],
      meshes: [{ name: 'HeadMesh', primitives: [{ attributes: {}, targets: [] }] }],
      materials: [{ name: 'Skin' }],
      animations: [{ name: 'idle' }],
      skins: [{ joints: [0] }],
    }));
    const result = auditCharacter('sample', root);
    assert.equal(result.productionReady, false);
    assert.equal(result.expressions.status, 'not_production_verified');
    assert.equal(result.visemes.status, 'incomplete_or_unverified');
    assert.equal(result.visemes.missingCanonicalKeys.length, 14);
    assert.equal(result.visemes.silenceState, 'neutral_zero_weight_state_no_separate_morph_required');
    assert.equal(result.visemes.emptyVisemeKeys.length, 0);
    assert.equal(result.promotion, 'BLOCKED_PENDING_MISSING_CAPABILITIES_AND_HUMAN_VISUAL_QA');
  } finally {
    fs.rmSync(root, { recursive: true, force: true });
  }
});

test('named anatomy evidence is explicitly classified as requiring human visual review', () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'voki-audit-evidence-'));
  try {
    const dir = path.join(root, 'sample');
    fs.mkdirSync(dir);
    fs.writeFileSync(path.join(dir, 'manifest.json'), JSON.stringify({
      name: 'SAMPLE',
      asset: '/static/assets/voki/sample/SAMPLE.glb',
      animations: {},
      expressions: {},
      visemes: {},
    }));
    fs.writeFileSync(path.join(dir, 'SAMPLE.glb'), makeGlb({
      asset: { version: '2.0' },
      nodes: [
        { name: 'EyeLeft' },
        { name: 'HairCap' },
        { name: 'teeth_upper' },
        { name: 'tongue-mesh' },
      ],
      meshes: [{ name: 'FaceMesh' }],
      materials: [{ name: 'SkinMaterial' }],
    }));
    const result = auditCharacter('sample', root);
    for (const group of ['eyes', 'hair', 'teeth', 'tongue', 'skin']) {
      assert.equal(result.namedAssetEvidence[group].status, 'name_evidence_found_manual_review_required', group);
    }
    assert.deepEqual(result.namedAssetEvidence.eyes.matches, ['EyeLeft']);
    assert.deepEqual(result.namedAssetEvidence.hair.matches, ['HairCap']);
    assert.deepEqual(result.namedAssetEvidence.teeth.matches, ['teeth_upper']);
    assert.deepEqual(result.namedAssetEvidence.tongue.matches, ['tongue-mesh']);
    assert.deepEqual(result.namedAssetEvidence.skin.matches, ['FaceMesh', 'SkinMaterial']);
    assert.ok(result.limitations.some((item) => item.includes('do not prove visual anatomy')));
  } finally {
    fs.rmSync(root, { recursive: true, force: true });
  }
});

test('character audit rejects incomplete arrays and unknown mapped morphs', () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'voki-audit-mappings-'));
  try {
    const dir = path.join(root, 'sample');
    fs.mkdirSync(dir);
    const visemes = Object.fromEntries(REQUIRED_VISEMES.map((key, index) => [key, [`viseme_${index}`]]));
    const expressions = { happy: ['smile'] };
    const manifest = {
      name: 'SAMPLE',
      asset: '/static/assets/voki/sample/SAMPLE.glb',
      animations: { idle: 'idle' },
      expressions,
      visemes,
    };
    const morphNames = ['smile', ...Object.values(visemes).flat()];
    fs.writeFileSync(path.join(dir, 'SAMPLE.glb'), makeGlb({
      asset: { version: '2.0' },
      nodes: [
        { name: 'EyeLeft' }, { name: 'HairCap' }, { name: 'TeethUpper' },
        { name: 'TongueMesh' }, { name: 'FaceMesh' },
      ],
      meshes: [{ name: 'FaceMesh', extras: { targetNames: morphNames }, primitives: [{ attributes: {}, targets: [] }] }],
      materials: [{ name: 'SkinMaterial' }],
      animations: [{ name: 'idle' }],
      skins: [{ joints: [0, 1] }],
    }));
    fs.writeFileSync(path.join(dir, 'manifest.json'), JSON.stringify(manifest));

    let result = auditCharacter('sample', root);
    assert.equal(result.productionReady, false);
    assert.equal(result.visualReview.status, 'not_approved');
    assert.equal(result.promotion, 'BLOCKED_PENDING_MISSING_CAPABILITIES_AND_HUMAN_VISUAL_QA');
    assert.equal(result.visemes.status, 'all_14_speech_targets_verified');
    assert.equal(result.visemes.emptyVisemeKeys.length, 0);

    manifest.visemes.PP = [];
    fs.writeFileSync(path.join(dir, 'manifest.json'), JSON.stringify(manifest));
    result = auditCharacter('sample', root);
    assert.equal(result.productionReady, false);
    assert.deepEqual(result.visemes.emptyVisemeKeys, ['PP']);

    manifest.visemes.PP = ['morph_that_does_not_exist'];
    fs.writeFileSync(path.join(dir, 'manifest.json'), JSON.stringify(manifest));
    result = auditCharacter('sample', root);
    assert.equal(result.productionReady, false);
    assert.deepEqual(result.visemes.missingMorphTargets, ['morph_that_does_not_exist']);

    manifest.visemes.PP = ['viseme_0'];
    manifest.expressions.happy = [];
    fs.writeFileSync(path.join(dir, 'manifest.json'), JSON.stringify(manifest));
    result = auditCharacter('sample', root);
    assert.equal(result.productionReady, false);
    assert.deepEqual(result.expressions.invalidExpressionKeys, ['happy']);
  } finally {
    fs.rmSync(root, { recursive: true, force: true });
  }
});
