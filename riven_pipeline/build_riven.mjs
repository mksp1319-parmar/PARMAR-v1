#!/usr/bin/env node
/**
 * Build RIVEN from CharacterCreator's published CC0 output assets.
 * The GPL-3.0-or-later CharacterCreator source is cloned at a pinned revision by CI;
 * this file only automates its documented browser export API.
 */
import fs from 'node:fs';
import path from 'node:path';
import { spawn } from 'node:child_process';
import { chromium } from 'playwright';

const source = process.env.CHARACTERCREATOR_DIR;
const outDir = process.env.RIVEN_OUTPUT_DIR || path.resolve('dist');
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

    const url = 'http://127.0.0.1:8765/index.html?lang=en&sex=male&outfit=shirt%2Cjeans%2Cjacket%2Cshoes&underwear=0&shot=1&cloth=0';
    await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 120000 });
    await page.waitForFunction(() => window.__ready === true, { timeout: 240000 });

    const state = await page.evaluate(async () => {
      await window.__set('sex', 'male');
      await window.__set('hair', 'short04');
      await window.__set('outfit', ['shirt', 'jeans', 'jacket', 'shoes']);
      await window.__set('clothColor', { id: 'jacket', primary: '#191b20', secondary: '#b27d4d' });
      await window.__set('clothColor', { id: 'shirt', primary: '#25272c', secondary: '#c9b18f' });
      await window.__set('clothColor', { id: 'jeans', primary: '#20242a' });
      await window.__set('clothColor', { id: 'shoes', primary: '#17191d', secondary: '#b27d4d' });
      await window.__set('hairColor', '#17191d');
      await window.__set('browColor', '#17191d');
      await window.__set('eyeColor', '#3b2418');
      await window.__set('skin', '#c99a80');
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
    });

    const worn = state.clothing?.outfit || state.clothing?.worn || [];
    const wornIds = Array.isArray(worn) ? worn : Object.keys(worn);
    for (const id of ['shirt', 'jeans', 'jacket', 'shoes']) {
      if (!wornIds.includes(id)) throw new Error(`Required RIVEN garment was not loaded: ${id}; clothing state=${JSON.stringify(state.clothing)}`);
    }
    if (state.hair?.style !== 'short04' || state.hair?.pending) throw new Error(`RIVEN hair was not ready: ${JSON.stringify(state.hair)}`);

    await sleep(1200);
    await page.locator('canvas').screenshot({ path: path.join(outDir, 'RIVEN_preview.png') });

    const downloadPromise = page.waitForEvent('download', { timeout: 300000 });
    await page.evaluate(async options => {
      const data = await window.__export(options);
      const blob = new Blob([data], { type: 'model/gltf-binary' });
      const href = URL.createObjectURL(blob);
      const anchor = document.createElement('a');
      anchor.href = href;
      anchor.download = 'RIVEN.glb';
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
    });
    const download = await downloadPromise;
    await download.saveAs(path.join(outDir, 'RIVEN.glb'));

    const exportSettings = await page.evaluate(() => window.__exportSettings?.() ?? null);
    fs.writeFileSync(path.join(outDir, 'RIVEN_settings.json'), JSON.stringify(exportSettings, null, 2) + '\n');
    fs.writeFileSync(path.join(outDir, 'RIVEN_build_state.json'), JSON.stringify({
      character: 'RIVEN',
      source: 'kblood/CharacterCreator generated CC0 output assets',
      browserState: state,
      browserErrors,
      exportedAt: new Date().toISOString(),
      output: 'RIVEN.glb'
    }, null, 2) + '\n');
    if (!fs.existsSync(path.join(outDir, 'RIVEN.glb')) || fs.statSync(path.join(outDir, 'RIVEN.glb')).size < 100000) {
      throw new Error('RIVEN.glb missing or unexpectedly small');
    }
    if (browserErrors.length) {
      fs.writeFileSync(path.join(outDir, 'RIVEN_browser_warnings.txt'), browserErrors.join('\n') + '\n');
      console.warn(`Browser emitted ${browserErrors.length} console/page errors; inspect RIVEN_browser_warnings.txt`);
    }
    console.log(JSON.stringify({ ok: true, glbBytes: fs.statSync(path.join(outDir, 'RIVEN.glb')).size, state }, null, 2));
  } finally {
    await browser.close();
  }
} finally {
  server.kill('SIGTERM');
}
