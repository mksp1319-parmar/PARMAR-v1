const fs = require('node:fs');
const path = require('node:path');
const { test, expect } = require('@playwright/test');

const screenshotDirectory = path.join(__dirname, 'artifacts', 'mobile-home-reference');

async function openMobileHome(page, width, height) {
  await page.setViewportSize({ width, height });
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.route('**/static/vendor/voki-3d.js', (route) => route.fulfill({
    contentType: 'text/javascript',
    body: '',
  }));
  await page.addInitScript(() => {
    delete window.IntersectionObserver;
  });
  await page.goto('/', { waitUntil: 'domcontentloaded' });
  const home = page.locator('#section-home');
  await expect(home).toHaveClass(/home-5000/);
  await expect(home.locator('[data-home-mode-panel="presence"]')).toBeVisible();
  await expect(home.locator('.home-core-stage')).toBeVisible();
  await expect(home.locator('.home-platform-detail')).toBeVisible();
  await expect(home.locator('.home-planet-globe')).toBeVisible();
  await expect(home.locator('.home-planet-globe')).toHaveJSProperty('complete', true);
  await expect(home.locator('.home-intelligence-field')).toBeVisible();
  await expect(home.locator('.home-reference-status')).toBeVisible();
  await expect(home.locator('.home-reference-dock')).toBeVisible();
  await expect(home.locator('#home-chat-composer')).toBeVisible();
  return home;
}

async function measureMobileLayers(home) {
  return home.evaluate((section) => {
    const rect = (selector) => {
      const element = section.querySelector(selector);
      const box = element.getBoundingClientRect();
      const style = getComputedStyle(element);
      return {
        x: box.x, y: box.y, top: box.top, right: box.right,
        bottom: box.bottom, left: box.left, width: box.width,
        height: box.height, display: style.display,
        position: style.position, visibility: style.visibility,
      };
    };
    const buttons = [...section.querySelectorAll('.home-reference-dock button')].map((button) => {
      const box = button.getBoundingClientRect();
      return { label: button.querySelector('small')?.textContent.trim() || '', left: box.left, right: box.right, top: box.top, bottom: box.bottom };
    });
    const controls = ['#home-command-plus', '#home-chat-input', '#home-command-voice', '.home-command-send']
      .map((selector) => {
        const box = section.querySelector(selector).getBoundingClientRect();
        return { selector, left: box.left, right: box.right, top: box.top, bottom: box.bottom, width: box.width, height: box.height };
      });
    const header = document.querySelector('.topbar');
    const headerBox = header.getBoundingClientRect();
    const headerStyle = getComputedStyle(header);
    const menu = header.querySelector('.sidebar-toggle');
    const emblem = header.querySelector('.mobile-brand-emblem');
    const wordmark = header.querySelector('.mobile-brand-wordmark');
    return {
      viewport: { width: document.documentElement.clientWidth, height: document.documentElement.clientHeight },
      document: { width: document.documentElement.scrollWidth, height: document.documentElement.scrollHeight },
      header: {
        x: headerBox.x, y: headerBox.y, right: headerBox.right, bottom: headerBox.bottom,
        height: headerBox.height, position: headerStyle.position,
        radius: headerStyle.borderRadius, background: headerStyle.backgroundColor,
        menuVisible: getComputedStyle(menu).display !== 'none',
        emblemWidth: emblem.getBoundingClientRect().width,
        wordmarkWidth: wordmark.getBoundingClientRect().width,
      },
      status: rect('.home-reference-status'),
      composer: rect('.home-command-surface'),
      dock: rect('.home-reference-dock'),
      core: rect('.home-core-stage'),
      orb: rect('.home-intelligence-field'),
      controls,
      buttons,
    };
  });
}

for (const viewport of [
  { name: '360x800', width: 360, height: 800 },
  { name: '390x844', width: 390, height: 844 },
  { name: '420x844', width: 420, height: 844 },
]) {
  test('Mobile Home reference layers fit ' + viewport.name, async ({ page }, testInfo) => {
    fs.mkdirSync(screenshotDirectory, { recursive: true });
    const home = await openMobileHome(page, viewport.width, viewport.height);
    const layout = await measureMobileLayers(home);
    console.log('MOBILE_HOME_REFERENCE_LAYOUT', viewport.name, JSON.stringify(layout));

    expect(layout.document.width).toBeLessThanOrEqual(layout.viewport.width);
    expect(layout.header.position).toBe('sticky');
    expect(layout.header.height).toBeGreaterThanOrEqual(60);
    expect(layout.header.x).toBeGreaterThanOrEqual(0);
    expect(layout.header.right).toBeLessThanOrEqual(viewport.width);
    expect(layout.header.menuVisible).toBe(true);
    expect(layout.header.emblemWidth).toBeGreaterThanOrEqual(28);
    expect(layout.header.wordmarkWidth).toBeGreaterThanOrEqual(65);
    expect(layout.status.display).toBe('grid');
    expect(layout.core.bottom).toBeLessThanOrEqual(layout.status.top - 2);
    expect(layout.orb.bottom).toBeLessThanOrEqual(layout.status.top - 2);
    expect(layout.dock.display).toBe('grid');
    expect(layout.composer.position).toBe('fixed');
    expect(layout.dock.position).toBe('fixed');
    expect(layout.status.left).toBeGreaterThanOrEqual(0);
    expect(layout.status.right).toBeLessThanOrEqual(viewport.width);
    expect(layout.dock.left).toBeGreaterThanOrEqual(0);
    expect(layout.dock.right).toBeLessThanOrEqual(viewport.width);
    expect(layout.dock.bottom).toBeLessThanOrEqual(viewport.height);
    expect(layout.status.bottom).toBeLessThanOrEqual(layout.composer.top - 3);
    expect(layout.composer.bottom).toBeLessThanOrEqual(layout.dock.top - 3);
    expect(layout.buttons.map((button) => button.label)).toEqual(['CHATS', 'VOKKI', 'AETHER', 'WORKSPACE']);
    expect(layout.controls[0].right).toBeLessThanOrEqual(layout.controls[1].left + 1);
    expect(layout.controls[1].right).toBeLessThanOrEqual(layout.controls[2].left + 1);
    expect(layout.controls[2].right).toBeLessThanOrEqual(layout.controls[3].left + 1);
    for (const control of [layout.controls[0], layout.controls[2], layout.controls[3]]) {
      expect(control.width).toBeGreaterThanOrEqual(38);
      expect(control.height).toBeGreaterThanOrEqual(38);
    }

    await page.screenshot({
      path: path.join(screenshotDirectory, viewport.name + '.png'),
      animations: 'disabled',
      fullPage: false,
    });
    await testInfo.attach(viewport.name + '-mobile-home-layout', {
      body: Buffer.from(JSON.stringify(layout, null, 2)),
      contentType: 'application/json',
    });
  });
}

test('Mobile Home composer remains reachable when the visual viewport is reduced for keyboard', async ({ page }, testInfo) => {
  const home = await openMobileHome(page, 390, 844);
  const input = home.locator('#home-chat-input');
  await input.focus();
  await input.fill('Keyboard reachability check');
  await page.setViewportSize({ width: 390, height: 560 });

  const layout = await measureMobileLayers(home);
  console.log('MOBILE_HOME_REFERENCE_KEYBOARD_LAYOUT', JSON.stringify(layout));
  expect(await input.evaluate((element) => document.activeElement === element)).toBe(true);
  expect(layout.composer.position).toBe('fixed');
  expect(layout.dock.position).toBe('fixed');
  expect(layout.composer.bottom).toBeLessThanOrEqual(layout.dock.top - 3);
  expect(layout.dock.bottom).toBeLessThanOrEqual(560);
  expect(layout.controls[1].bottom).toBeLessThanOrEqual(layout.composer.bottom + 1);
  await testInfo.attach('keyboard-reduced-viewport-layout', {
    body: Buffer.from(JSON.stringify(layout, null, 2)),
    contentType: 'application/json',
  });
});
