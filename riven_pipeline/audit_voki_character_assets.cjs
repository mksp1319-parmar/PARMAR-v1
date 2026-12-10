#!/usr/bin/env node
'use strict';

const fs = require('node:fs');
const path = require('node:path');

const CHARACTER_ROOT = path.join(__dirname, '../PARMAR/interface/static/assets/voki');
const CHARACTER_IDS = ['riven', 'nyra', 'althea'];
const REQUIRED_VISEMES = ['PP', 'FF', 'TH', 'DD', 'kk', 'CH', 'SS', 'nn', 'RR', 'aa', 'E', 'I', 'O', 'U'];
const NAME_GROUPS = {
  eyes: new Set(['eye', 'eyeball', 'iris', 'pupil', 'cornea']),
  teeth: new Set(['teeth', 'tooth', 'dentition']),
  tongue: new Set(['tongue']),
  hair: new Set(['hair', 'scalp', 'brow', 'eyebrow', 'lash', 'eyelash']),
  skin: new Set(['skin', 'face', 'head', 'body', 'dermis']),
};

function parseGlbJson(input) {
  const bytes = Buffer.isBuffer(input) ? input : Buffer.from(input);
  if (bytes.length < 20 || bytes.toString('ascii', 0, 4) !== 'glTF') {
    throw new Error('Invalid GLB header.');
  }
  const version = bytes.readUInt32LE(4);
  const declaredLength = bytes.readUInt32LE(8);
  if (version !== 2) throw new Error('Only GLB version 2 is supported.');
  if (declaredLength !== bytes.length) throw new Error('GLB declared length does not match file length.');
  let offset = 12;
  while (offset + 8 <= bytes.length) {
    const chunkLength = bytes.readUInt32LE(offset);
    const chunkType = bytes.readUInt32LE(offset + 4);
    const start = offset + 8;
    const end = start + chunkLength;
    if (end > bytes.length) throw new Error('GLB chunk exceeds file bounds.');
    if (chunkType === 0x4E4F534A) {
      return JSON.parse(bytes.toString('utf8', start, end).replace(/\0+$/g, '').trim());
    }
    offset = end;
  }
  throw new Error('GLB JSON chunk was not found.');
}

function flattenMorphNames(gltf) {
  const names = new Set();
  for (const mesh of gltf.meshes || []) {
    for (const name of mesh.extras?.targetNames || []) names.add(name);
    for (const primitive of mesh.primitives || []) {
      for (const name of primitive.extras?.targetNames || []) names.add(name);
    }
  }
  return [...names].sort();
}

function tokenizeAssetName(value) {
  return String(value || '')
    .replace(/([a-z0-9])([A-Z])/g, '$1 $2')
    .toLowerCase()
    .split(/[^a-z0-9]+/)
    .filter(Boolean);
}

function namedEvidence(gltf) {
  const names = [
    ...(gltf.nodes || []).map((item) => item.name || ''),
    ...(gltf.meshes || []).map((item) => item.name || ''),
    ...(gltf.materials || []).map((item) => item.name || ''),
  ];
  const tokenized = names.map((name) => ({ name, tokens: new Set(tokenizeAssetName(name)) }));
  return Object.fromEntries(Object.entries(NAME_GROUPS).map(([key, terms]) => {
    const matches = [...new Set(tokenized
      .filter(({ tokens }) => [...terms].some((term) => tokens.has(term)))
      .map(({ name }) => name))];
    return [key, { status: matches.length ? 'name_evidence_found_manual_review_required' : 'not_detected_by_name', matches }];
  }));
}

function hasHumanVisualReview(review, evidenceRoot = process.cwd()) {
  if (!review || typeof review !== 'object' || Array.isArray(review)) return false;
  if (review.status !== 'PASS') return false;
  if (typeof review.reviewer !== 'string' || !review.reviewer.trim()) return false;
  if (typeof review.reviewedAt !== 'string' || !Number.isFinite(Date.parse(review.reviewedAt))) return false;
  if (typeof review.evidence !== 'string' || !review.evidence.startsWith('visual-review/')) return false;
  if (review.evidence.includes('..') || review.evidence.includes('\\') || path.isAbsolute(review.evidence)) return false;
  if (!new Set(['.png', '.jpg', '.jpeg', '.webp']).has(path.extname(review.evidence).toLowerCase())) return false;
  try {
    const root = fs.realpathSync(evidenceRoot);
    const resolved = fs.realpathSync(path.resolve(root, review.evidence));
    const relative = path.relative(root, resolved);
    if (!relative || relative.startsWith('..') || path.isAbsolute(relative)) return false;
    return fs.statSync(resolved).isFile();
  } catch {
    return false;
  }
}

function auditCharacter(id, root = CHARACTER_ROOT) {
  const directory = path.join(root, id);
  const manifestPath = path.join(directory, 'manifest.json');
  const manifest = JSON.parse(fs.readFileSync(manifestPath, 'utf8'));
  const assetPath = path.join(directory, path.basename(manifest.asset));
  const gltf = parseGlbJson(fs.readFileSync(assetPath));
  const morphTargets = flattenMorphNames(gltf);
  const morphSet = new Set(morphTargets);
  const clips = (gltf.animations || []).map((clip) => clip.name).filter(Boolean);
  const joints = (gltf.skins || []).reduce((sum, skin) => sum + (skin.joints || []).length, 0);
  const expressionMap = manifest.expressions || {};
  const expressionEntries = Object.entries(expressionMap);
  const expressionTargets = expressionEntries.flatMap(([, targets]) => Array.isArray(targets) ? targets : []);
  const invalidExpressionKeys = expressionEntries
    .filter(([, targets]) => !Array.isArray(targets) || targets.length === 0)
    .map(([key]) => key);
  const visemeMap = manifest.visemes || {};
  const visemeKeys = Object.keys(visemeMap);
  const emptyVisemeKeys = REQUIRED_VISEMES.filter((key) => Object.hasOwn(visemeMap, key)
    && (!Array.isArray(visemeMap[key]) || visemeMap[key].length === 0));
  const mappedVisemeTargets = REQUIRED_VISEMES.flatMap((key) => Array.isArray(visemeMap[key]) ? visemeMap[key] : []);
  const expressions = {
    mappedExpressionCount: expressionEntries.length,
    invalidExpressionKeys,
    missingMorphTargets: expressionTargets.filter((name) => !morphSet.has(name)),
    status: expressionEntries.length > 0 && invalidExpressionKeys.length === 0
      && expressionTargets.length > 0 && expressionTargets.every((name) => morphSet.has(name))
      ? 'mapped_targets_verified' : 'not_production_verified',
  };
  const visemes = {
    mappedCount: visemeKeys.length,
    missingCanonicalKeys: REQUIRED_VISEMES.filter((key) => !Object.hasOwn(visemeMap, key)),
    emptyVisemeKeys,
    missingMorphTargets: mappedVisemeTargets.filter((name) => !morphSet.has(name)),
    silenceState: 'neutral_zero_weight_state_no_separate_morph_required',
    status: REQUIRED_VISEMES.every((key) => Object.hasOwn(visemeMap, key))
      && emptyVisemeKeys.length === 0
      && mappedVisemeTargets.length > 0
      && mappedVisemeTargets.every((name) => morphSet.has(name))
      ? 'all_14_speech_targets_verified' : 'incomplete_or_unverified',
  };
  const animationMappings = Object.entries(manifest.animations || {}).map(([role, clip]) => ({
    role, clip, present: clips.includes(clip),
  }));
  const assets = namedEvidence(gltf);
  const assetEvidenceComplete = Object.values(assets).every((item) => item.matches.length > 0);
  const visualReviewApproved = hasHumanVisualReview(manifest.visualReview, process.cwd());
  const productionReady = visualReviewApproved
    && expressions.status === 'mapped_targets_verified'
    && visemes.status === 'all_14_speech_targets_verified'
    && animationMappings.length > 0
    && animationMappings.every((item) => item.present)
    && assetEvidenceComplete
    && joints > 0;
  return {
    character: manifest.name || id.toUpperCase(),
    asset: manifest.asset,
    structural: {
      glbVersion: 2,
      nodeCount: (gltf.nodes || []).length,
      meshCount: (gltf.meshes || []).length,
      materialCount: (gltf.materials || []).length,
      skinCount: (gltf.skins || []).length,
      jointCount: joints,
      animationClipCount: clips.length,
      animationClips: clips,
      morphTargetCount: morphTargets.length,
      morphTargets,
    },
    animationMappings,
    expressions,
    visemes,
    namedAssetEvidence: assets,
    visualReview: {
      status: visualReviewApproved ? 'human_visual_review_pass_recorded' : 'not_approved',
      evidence: manifest.visualReview?.evidence || null,
      reviewer: manifest.visualReview?.reviewer || null,
      reviewedAt: manifest.visualReview?.reviewedAt || null,
    },
    productionReady,
    promotion: productionReady ? 'ELIGIBLE_FOR_HUMAN_VISUAL_QA' : 'BLOCKED_PENDING_MISSING_CAPABILITIES_AND_HUMAN_VISUAL_QA',
    limitations: [
      'Node/material names are evidence only; they do not prove visual anatomy or photorealism.',
      'A passing structural audit does not replace browser rendering, close-up visual review, or animation playback QA.',
      'No morph targets are inferred or fabricated by this audit.',
    ],
  };
}

function run() {
  const report = {
    schemaVersion: 1,
    generatedAt: new Date().toISOString(),
    scope: 'Offline structural capability audit; no asset mutation or runtime promotion.',
    characters: CHARACTER_IDS.map((id) => auditCharacter(id)),
  };
  const outputIndex = process.argv.indexOf('--out');
  if (outputIndex >= 0 && process.argv[outputIndex + 1]) {
    fs.writeFileSync(process.argv[outputIndex + 1], JSON.stringify(report, null, 2) + '\n');
  }
  process.stdout.write(JSON.stringify(report, null, 2) + '\n');
  if (report.characters.some((character) => !character.productionReady)) {
    process.exitCode = 2;
  }
}

if (require.main === module) {
  try {
    run();
  } catch (error) {
    process.stderr.write(error.stack + '\n');
    process.exitCode = 1;
  }
}

module.exports = { auditCharacter, flattenMorphNames, hasHumanVisualReview, namedEvidence, parseGlbJson, REQUIRED_VISEMES };
