const fs = require('node:fs');
const path = require('node:path');
const { test, expect } = require('@playwright/test');

const screenshotDirectory = path.join(__dirname, 'artifacts', 'home-after');

async function openHome(page, width, height) {
  await page.setViewportSize({ width, height });
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.route('**/static/vendor/voki-3d.js', (route) => route.fulfill({
    contentType: 'text/javascript', body: '',
  }));
  await page.addInitScript(() => { delete window.IntersectionObserver; });
  await page.goto('/', { waitUntil: 'domcontentloaded' });
  const home = page.locator('#section-home');
  await expect(home).toBeVisible();
  await expect(home.locator('.parmar-command-hall')).toBeVisible();
  await expect(home.locator('#command-hall-canvas')).toBeVisible();
  await expect(home.locator('.hero-header')).toBeVisible();
  await expect(home.locator('#home-chat-composer')).toBeVisible();
  await expect(home.locator('#home-chat-input')).toBeVisible();
  return home;
}

for (const viewport of [
  { name: 'mobile', width: 390, height: 844 },
  { name: 'tablet', width: 834, height: 1112 },
  { name: 'laptop', width: 1366, height: 900 },
  { name: 'desktop', width: 1600, height: 1000 },
]) {
  test(`Command Hall Home fits ${viewport.name}`, async ({ page }, testInfo) => {
    fs.mkdirSync(screenshotDirectory, { recursive: true });
    const home = await openHome(page, viewport.width, viewport.height);
    const layout = await home.evaluate((section) => {
      const root = section.querySelector('.parmar-command-hall');
      const rect = (selector) => {
        const box = root.querySelector(selector).getBoundingClientRect();
        return { left: box.left, right: box.right, top: box.top, bottom: box.bottom, width: box.width, height: box.height };
      };
      return {
        viewportWidth: document.documentElement.clientWidth,
        documentWidth: document.documentElement.scrollWidth,
        root: (() => { const box = root.getBoundingClientRect(); return { left: box.left, right: box.right, top: box.top, bottom: box.bottom, width: box.width, height: box.height }; })(),
        canvas: rect('#command-hall-canvas'),
        hero: rect('.hero-header'),
        composer: rect('.composer-wrap'),
        leftHud: rect('.left-hud'),
        rightHud: rect('.right-hud'),
        dock: rect('.bottom-dock'),
        leftDisplay: getComputedStyle(root.querySelector('.left-hud')).display,
        rightDisplay: getComputedStyle(root.querySelector('.right-hud')).display,
        dockDisplay: getComputedStyle(root.querySelector('.bottom-dock')).display,
      };
    });
    expect(layout.documentWidth).toBeLessThanOrEqual(layout.viewportWidth);
    expect(layout.root.width).toBeGreaterThan(250);
    expect(layout.root.height).toBeGreaterThanOrEqual(viewport.width <= 420 ? 560 : 590);
    expect(layout.canvas.width).toBeGreaterThan(0);
    expect(layout.canvas.height).toBeGreaterThan(0);
    expect(layout.composer.left).toBeGreaterThanOrEqual(0);
    expect(layout.composer.right).toBeLessThanOrEqual(viewport.width);
    if (viewport.width <= 960) {
      expect(layout.leftDisplay).toBe('none');
      expect(layout.rightDisplay).toBe('none');
      expect(layout.dockDisplay).toBe('none');
    } else {
      expect(layout.leftDisplay).not.toBe('none');
      expect(layout.rightDisplay).not.toBe('none');
      expect(layout.dockDisplay).not.toBe('none');
    }
    await page.screenshot({ path: path.join(screenshotDirectory, viewport.name + '.png'), animations: 'disabled' });
    await testInfo.attach(viewport.name + '-layout', {
      body: Buffer.from(JSON.stringify(layout, null, 2)), contentType: 'application/json',
    });
  });
}

test('Home composer retains the real PARMAR chat bridge and loaded-data search controls', async ({ page }) => {
  const home = await openHome(page, 390, 844);
  const input = home.locator('#home-chat-input');
  await input.fill('A multiline command\nwith a second line');
  await expect(input).toHaveValue(/second line/);
  await home.locator('#home-command-plus').click();
  await expect(home.locator('#home-command-menu')).toBeVisible();
  await expect(home.locator('#home-command-menu button[disabled]')).toHaveCount(1);
  await home.locator('[data-home-search]').click();
  await expect(home.locator('#home-command-search-panel')).toBeVisible();
  await home.locator('#home-command-search-input').fill('memory');
  await expect(home.locator('#home-command-search-status')).toContainText(/result|No matching/i);
  await home.locator('[data-home-search-close]').click();
  await expect(home.locator('#home-command-search-panel')).toBeHidden();
});

test('Home composer enforces the existing 10,000-word limit', async ({ page }) => {
  const home = await openHome(page, 390, 844);
  const input = home.locator('#home-chat-input');
  await input.fill(Array.from({ length: 10001 }, () => 'word').join(' '));
  await expect(input).toHaveValue(Array.from({ length: 10000 }, () => 'word').join(' '));
  await expect(home.locator('#home-command-status')).toContainText('10,000 words');
});

test('Home quick links route through the existing PARMAR navigation', async ({ page }) => {
  const home = await openHome(page, 1366, 900);
  await home.locator('[data-command-route="voki"]').first().click();
  await expect(page.locator('#section-voki')).toHaveClass(/active/);
  await page.locator('#section-voki [data-section="home"]').first().click();
  await expect(home).toHaveClass(/active/);
});
