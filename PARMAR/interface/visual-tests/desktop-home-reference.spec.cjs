const fs = require('node:fs');
const path = require('node:path');
const { test, expect } = require('@playwright/test');

const screenshotDirectory = path.join(__dirname, 'artifacts', 'desktop-home-reference');

for (const viewport of [{ width: 1440, height: 1000 }, { width: 1024, height: 768 }]) {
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
        core: box('.home-core-stage'),
        platform: box('.home-platform-detail'),
        intelligence: box('.home-intelligence-field'),
        status: box('.home-reference-status'),
        dock: box('.home-reference-dock'),
        composer: box('#home-chat-composer'),
      };
    });

    expect(metrics.documentWidth).toBeLessThanOrEqual(metrics.viewportWidth);
    expect(metrics.emblemLoaded).toBe(true);
    expect(metrics.earthLoaded).toBe(true);
    for (const key of ['core', 'platform', 'intelligence', 'status', 'dock', 'composer']) {
      expect(metrics[key]).not.toBeNull();
      expect(metrics[key].display).not.toBe('none');
    }

    fs.mkdirSync(screenshotDirectory, { recursive: true });
    await page.screenshot({
      path: path.join(screenshotDirectory, `${viewport.width}x${viewport.height}.png`),
      fullPage: true,
      animations: 'disabled',
    });
  });
}
