#!/usr/bin/env node
/**
 * Build a named PARMAR VOKKI character from the pinned CharacterCreator output assets.
 * The GPL-3.0-or-later CharacterCreator source is cloned at a pinned revision by CI;
 * this file only automates its documented browser export API.
 */
import fs from 'node:fs';
import path from 'node:path';
import { spawn } from 'node:child_process';
import { chromium } from 'playwright';

const source = process.env.CHARACTERCREATOR_DIR;
const character = (process.env.CHARACTER_ID || '').toUpperCase();
const configPath = process.env.CHARACTER_CONFIG || path.resolve('riven_pipeline/characters', `${character.toLowerCase()}.json`);
if (!['NYRA', 'ALTHEA'].includes(character)) throw new Error('CHARACTER_ID must be NYRA or ALTHEA');
const config = JSON.parse(fs.readFileSync(configPath, 'utf8'));
if (config.character !== character) throw new Error(`Config character mismatch: ${config.character}`);
const outDir = process.env.CHARACTER_OUTPUT_DIR || path.resolve('dist', character.toLowerCase());
if (!source) throw new Error('CHARACTERCREATOR_DIR is required');
const webDir = path.join(source, 'web');
const required = ['index.html', 'main.js', 'base_body.glb', 'base_body.joints.json', 'hair.json', 'clothing.json'];
for (const file of required) {
  if (!fs.existsSync(path.join(webDir, file))) throw new Error(`CharacterCreator web asset missing: ${file}`);
}
fs.mkdirSync(outDir, { recursive: true });

const server = spawn('python3', ['-m', 'http.server', '8765', '--directory', webDir], { stdio: 'ignore' });
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
try {
  let serverReady = false;
  for (let i = 0; i < 60; i++) {
    try { const response = await fetch('http://127.0.0.1:8765/index.html'); if (response.ok) { serverReady = true; break; } } catch {}
    await sleep(500);
  }
  if (!serverReady) throw new Error('Local CharacterCreator HTTP server did not start');

  const browser = await chromium.launch({
    headless: true,
    args: [
      '--no-sandbox',
      '--enable-webgl',
      '--ignore-gpu-blocklist',
      '--use-gl=angle',
      '--use-angle=swiftshader',
      '--enable-unsafe-swiftshader',
      '--disable-dev-shm-usage'
    ]
  });
  try {
    const page = await browser.newPage({
      viewport: { width: 1600, height: 1200 },
      deviceScaleFactor: 1,
      acceptDownloads: true
    });
    const browserErrors = [];
    page.on('pageerror', error => browserErrors.push(String(error)));
    page.on('console', message => { if (message.type() === 'error') browserErrors.push(message.text()); });

    const url = `http://127.0.0.1:8765/index.html?lang=en&sex=${encodeURIComponent(config.sex)}&outfit=${encodeURIComponent(config.outfit.join(','))}&underwear=0&shot=1&blink=1&look=camera&cloth=0`;
    await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 120000 });
    await page.waitForFunction(() => window.__ready === true, { timeout: 240000 });

    const state = await page.evaluate(async preset => {
      await window.__set('sex', preset.sex);
      await window.__set('hair', preset.hair);
      await window.__set('outfit', preset.outfit);
      for (const [key, value] of Object.entries(preset.face || {})) await window.__set(key, value);
      for (const [key, value] of Object.entries(preset.colors || {})) {
        if (key === 'clothing') {
          for (const garment of value) await window.__set('clothColor', garment);
        } else {
          await window.__set(key, value);
        }
      }
      await window.__set('blink', true);
      await window.__set('look', 'camera');
      if (window.__hairState?.().pending) {
        for (let i = 0; i < 120 && window.__hairState().pending; i++) await new Promise(r => setTimeout(r, 250));
      }
      if (!window.__anim) throw new Error('CharacterCreator animator did not initialize');
      window.__anim.play('idle_breathe', { fade: 0 });
      window.__anim.update(0);
      return {
        values: window.__values?.(),
        clothing: window.__clothingState?.(),
        hair: window.__hairState?.(),
        animations: window.__anim?.state?.(),
        parts: (window.__parts || []).map(p => ({ name: p.name, visible: p.visible, skinned: !!p.isSkinnedMesh }))
      };
    }, config);

    const worn = state.clothing?.outfit || state.clothing?.worn || [];
    const wornIds = Array.isArray(worn) ? worn : Object.keys(worn);
    for (const id of config.outfit) {
      if (!wornIds.includes(id)) throw new Error(`Required ${character} garment was not loaded: ${id}; clothing state=${JSON.stringify(state.clothing)}`);
    }
    if (state.hair?.style !== config.hair || state.hair?.pending) throw new Error(`${character} hair was not ready: ${JSON.stringify(state.hair)}`);

    await sleep(1200);
    await page.locator('canvas').screenshot({ path: path.join(outDir, `${character}_preview.png`) });

    const downloadPromise = page.waitForEvent('download', { timeout: 300000 });
    await page.evaluate(async ({ character, exportOptions }) => {
      const data = await window.__export(exportOptions);
      const blob = new Blob([data], { type: 'model/gltf-binary' });
      const href = URL.createObjectURL(blob);
      const anchor = document.createElement('a');
      anchor.href = href;
      anchor.download = `${character}.glb`;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      setTimeout(() => URL.revokeObjectURL(href), 5000);
    }, {
      shape: 'morphs',
      pose: 'rest',
      animations: 'all',
      fps: 60,
      textureSize: 1024,
      clothing: true,
      hair: true,
      eyes: true,
      teeth: true,
      tongue: true,
      brows: true,
      lashes: true,
      removeHiddenSkin: true,
      merge: false,
      dynamicMorphs: true
    }.constructor === Object ? { character, exportOptions: {
      shape: 'morphs', pose: 'rest', animations: 'all', fps: 60, textureSize: 1024,
      clothing: true, hair: true, eyes: true, teeth: true, tongue: true, brows: true,
      lashes: true, removeHiddenSkin: true, merge: false, dynamicMorphs: true
    } } : {});
    const download = await downloadPromise;
    await download.saveAs(path.join(outDir, `${character}.glb`));

    const exportSettings = await page.evaluate(() => window.__exportSettings?.() ?? null);
    fs.writeFileSync(path.join(outDir, `${character}_settings.json`), JSON.stringify(exportSettings, null, 2) + '\n');
    fs.writeFileSync(path.join(outDir, `${character}_build_state.json`), JSON.stringify({
      character,
      source: 'kblood/CharacterCreator generated CC0 output assets',
      browserState: state,
      browserErrors,
      exportedAt: new Date().toISOString(),
      output: `${character}.glb`
    }, null, 2) + '\n');
    if (!fs.existsSync(path.join(outDir, `${character}.glb`)) || fs.statSync(path.join(outDir, `${character}.glb`)).size < 100000) {
      throw new Error(`${character}.glb missing or unexpectedly small`);
    }
    if (browserErrors.length) {
      fs.writeFileSync(path.join(outDir, `${character}_browser_warnings.txt`), browserErrors.join('\n') + '\n');
      console.warn(`Browser emitted ${browserErrors.length} console/page errors; inspect ${character}_browser_warnings.txt`);
    }
    console.log(JSON.stringify({ ok: true, glbBytes: fs.statSync(path.join(outDir, `${character}.glb`)).size, state }, null, 2));
  } finally {
    await browser.close();
  }
} finally {
  server.kill('SIGTERM');
}
