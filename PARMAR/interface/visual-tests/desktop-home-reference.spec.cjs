const fs = require('node:fs');
const path = require('node:path');
const { test, expect } = require('@playwright/test');

const screenshotDirectory = path.join(__dirname, 'artifacts', 'desktop-home-reference');

// Cover wide, standard and compact desktop compositions; mobile is tested separately.
for (const viewport of [
  { width: 1920, height: 1080 },
  { width: 1440, height: 1000 },
  { width: 1280, height: 800 },
  { width: 1024, height: 768 },
]) {
  test(`Desktop Home reference layers fit ${viewport.width}x${viewport.height}`, async ({ page }) => {
    await page.setViewportSize(viewport);
    await page.emulateMedia({ reducedMotion: 'reduce' });
    await page.goto('/', { waitUntil: 'domcontentloaded' });

    const home = page.locator('#section-home');
    await expect(home).toHaveClass(/home-5000/);
    await expect(home.locator('[data-home-mode-panel="presence"]')).toBeVisible();
    await expect(home.locator('.home-reference-architecture')).toBeVisible();
    await expect(home.locator('.home-planet-globe')).toBeVisible();
    await expect(home.locator('.home-planet-globe')).toHaveJSProperty('complete', true);
    await expect(home.locator('.home-core-stage')).toBeVisible();
    await expect(home.locator('.home-platform-detail')).toBeVisible();
    await expect(home.locator('.home-knot-object img')).toHaveJSProperty('complete', true);
    await expect(home.locator('.home-intelligence-field')).toBeVisible();
    await expect(home.locator('.home-reference-status')).toBeVisible();
    await expect(home.locator('.home-reference-dock')).toBeVisible();
    await expect(home.locator('.home-command-surface')).toBeVisible();
    await expect(home.locator('#home-chat-composer')).toBeVisible();

    const metrics = await home.evaluate((section) => {
      const box = (selector) => {
        const node = section.querySelector(selector);
        if (!node) return null;
        const rect = node.getBoundingClientRect();
        const style = getComputedStyle(node);
        return { x: rect.x, y: rect.y, width: rect.width, height: rect.height, right: rect.right, bottom: rect.bottom, display: style.display };
      };
      const emblem = section.querySelector('.home-knot-object img');
      return {
        documentWidth: document.documentElement.scrollWidth,
        viewportWidth: window.innerWidth,
        emblemLoaded: Boolean(emblem && emblem.complete && emblem.naturalWidth > 0),
        earthLoaded: (() => { const earth = section.querySelector('.home-planet-globe'); return Boolean(earth && earth.complete && earth.naturalWidth > 0); })(),
        presence: box('[data-home-mode-panel="presence"]'),
        knot: box('.home-knot-object'),
        platform: box('.home-platform-detail'),
        intelligence: box('.home-intelligence-field'),
        status: box('.home-reference-status'),
        dock: box('.home-reference-dock'),
        composer: box('#home-chat-composer'),
        command: box('.home-command-surface'),
      };
    });

    expect(metrics.documentWidth).toBeLessThanOrEqual(metrics.viewportWidth);
    expect(metrics.emblemLoaded).toBe(true);
    expect(metrics.earthLoaded).toBe(true);
    for (const key of ['knot', 'platform', 'intelligence', 'status', 'dock', 'composer', 'command']) {
      expect(metrics[key]).not.toBeNull();
      expect(metrics[key].display).not.toBe('none');
    }

    // Keep the command surface clear of the Knot and the dock centred.
    const commandOverlapsKnot = metrics.command.x < metrics.knot.right &&
      metrics.command.right > metrics.knot.x &&
      metrics.command.y < metrics.knot.bottom &&
      metrics.command.bottom > metrics.knot.y;
    expect(commandOverlapsKnot).toBe(false);
    const dockCenter = metrics.dock.x + metrics.dock.width / 2;
    const presenceCenter = metrics.presence.x + metrics.presence.width / 2;
    expect(Math.abs(dockCenter - presenceCenter)).toBeLessThanOrEqual(12);

    fs.mkdirSync(screenshotDirectory, { recursive: true });
    await page.screenshot({
      path: path.join(screenshotDirectory, `${viewport.width}x${viewport.height}.png`),
      fullPage: true,
      animations: 'disabled',
    });
  });
}
