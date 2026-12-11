const fs = require('node:fs');
const path = require('node:path');
const { test, expect } = require('@playwright/test');

const screenshotDirectory = path.join(__dirname, 'artifacts', 'home-after');

async function useWebGLFallback(page) {
  await page.route('**/static/vendor/voki-3d.js', (route) => route.fulfill({
    contentType: 'text/javascript',
    body: '',
  }));
  await page.addInitScript(() => {
    delete window.IntersectionObserver;
  });
}

async function openHome(page, width, height) {
  await page.setViewportSize({ width, height });
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await useWebGLFallback(page);
  await page.goto('/', { waitUntil: 'domcontentloaded' });
  const home = page.locator('#section-home');
  await expect(home).toHaveClass(/home-5000/);
  await expect(home.locator('[data-home-mode-panel="presence"]')).toBeVisible();
  await expect(home.locator('[data-home-mode-panel="exploration"]')).toBeHidden();
  await expect(home.locator('[data-home-mode-panel="mission"]')).toBeHidden();
  await expect(home.locator('.home-knot-object img')).toBeVisible();
  await expect(home.locator('#home-chat-composer')).toBeVisible();
  await expect(home.locator('[data-voki-avatar-host]')).toHaveAttribute('data-avatar3d-status', 'unavailable');
  return home;
}

for (const viewport of [
  { name: 'mobile', width: 390, height: 844 },
  { name: 'tablet', width: 834, height: 1112 },
  { name: 'laptop', width: 1366, height: 900 },
  { name: 'desktop', width: 1600, height: 1000 },
]) {
  test(`Infinite Intelligence Home fits ${viewport.name}`, async ({ page }, testInfo) => {
    fs.mkdirSync(screenshotDirectory, { recursive: true });
    const home = await openHome(page, viewport.width, viewport.height);
    const layout = await home.evaluate((section) => {
      const core = section.querySelector('.home-core-stage').getBoundingClientRect();
      const command = section.querySelector('.home-command-surface').getBoundingClientRect();
      const voki = section.querySelector('[data-voki-avatar-host]').getBoundingClientRect();
      const styles = (element) => {
        const computed = getComputedStyle(element);
        return {
          border: computed.border,
          borderRadius: computed.borderRadius,
          boxShadow: computed.boxShadow,
          outline: computed.outline,
        };
      };
      return {
        documentWidth: document.documentElement.scrollWidth,
        viewportWidth: document.documentElement.clientWidth,
        core: { left: core.left, right: core.right, width: core.width },
        command: { left: command.left, right: command.right, width: command.width },
        voki: { left: voki.left, right: voki.right, width: voki.width },
        sectionStyle: styles(section),
        infiniteStyle: styles(section.querySelector('.home-infinite')),
        workspaceStyle: styles(section.parentElement),
        mainPanelStyle: styles(section.closest('.main-panel')),
      };
    });

    expect(layout.documentWidth).toBeLessThanOrEqual(layout.viewportWidth);
    expect(layout.core.left).toBeGreaterThanOrEqual(0);
    expect(layout.core.right).toBeLessThanOrEqual(viewport.width);
    expect(layout.command.left).toBeGreaterThanOrEqual(0);
    expect(layout.command.right).toBeLessThanOrEqual(viewport.width);
    expect(layout.voki.left).toBeGreaterThanOrEqual(0);
    expect(layout.voki.right).toBeLessThanOrEqual(viewport.width);

    await page.screenshot({
      path: path.join(screenshotDirectory, `${viewport.name}.png`),
      animations: 'disabled',
    });
    await testInfo.attach(`${viewport.name}-layout`, {
      body: Buffer.from(JSON.stringify(layout, null, 2)),
      contentType: 'application/json',
    });
  });
}

test('Presence, Exploration, and Mission are distinct real modes', async ({ page }) => {
  const home = await openHome(page, 1366, 900);
  await home.locator('[data-home-mode-button="exploration"]').click();
  await expect(home.locator('[data-home-mode-panel="presence"]')).toBeHidden();
  await expect(home.locator('[data-home-mode-panel="exploration"]')).toBeVisible();
  await expect(home.locator('[data-home-mode-panel="mission"]')).toBeHidden();
  await expect(home.locator('.home-explore-link')).toHaveCount(6);
  await expect(home.locator('.home-explore-link[data-section="knowledge"]')).toBeVisible();

  await home.locator('[data-home-mode-button="mission"]').click();
  await expect(home.locator('[data-home-mode-panel="exploration"]')).toBeHidden();
  await expect(home.locator('[data-home-mode-panel="mission"]')).toBeVisible();
  await expect(home.locator('.home-mission-unavailable')).toContainText('unavailable');

  await home.locator('[data-home-mode-button="presence"]').click();
  await expect(home.locator('[data-home-mode-panel="presence"]')).toBeVisible();
});

test('Universal command exposes working controls and truthful unavailable capabilities', async ({ page }) => {
  const home = await openHome(page, 390, 844);
  const input = home.locator('#home-chat-input');
  await input.fill('A multiline command\nwith a second line');
  await expect(input).toHaveValue(/second line/);

  await home.locator('#home-command-plus').click();
  await expect(home.locator('#home-command-menu')).toBeVisible();
  await expect(home.locator('#home-command-menu button[disabled]')).toHaveCount(2);
  await expect(home.locator('#home-command-menu button[data-action="new-chat"]')).toBeVisible();
  await expect(home.locator('#home-command-voice')).toBeVisible();
  await expect(home.locator('.home-command-send')).toBeVisible();

  await home.locator('[data-home-search]').click();
  await expect(home.locator('#home-command-search-panel')).toBeVisible();
  await home.locator('#home-command-search-input').fill('memory');
  await expect(home.locator('#home-command-search-status')).toContainText(/result|No matching/i);
  await home.locator('[data-home-search-close]').click();
  await expect(home.locator('#home-command-search-panel')).toBeHidden();

  await expect(page.locator('.topbar .global-search')).toBeHidden();
});

test('Universal command enforces the 10,000-word limit without a visible counter', async ({ page }) => {
  const home = await openHome(page, 390, 844);
  const input = home.locator('#home-chat-input');
  await input.fill(Array.from({ length: 10001 }, () => 'word').join(' '));
  await expect(input).toHaveValue(Array.from({ length: 10000 }, () => 'word').join(' '));
  await expect(home.locator('#home-command-status')).toContainText('10,000 words');
});

test('Home VOKKI host has no rejected image fallback', async ({ page }) => {
  const home = await openHome(page, 390, 844);
  const fallback = await home.locator('[data-voki-avatar-host]').evaluate((element) => (
    getComputedStyle(element).backgroundImage
  ));
  expect(fallback).toBe('none');
});

test('Home remains responsive across intermediate widths', async ({ page }, testInfo) => {
  const home = await openHome(page, 390, 844);
  const layouts = [];
  for (const width of [320, 360, 430, 600, 1024, 1180, 1280, 1440]) {
    await page.setViewportSize({ width, height: width <= 760 ? 844 : 1000 });
    const layout = await home.evaluate((section) => {
      const command = section.querySelector('.home-command-surface').getBoundingClientRect();
      return {
        width: document.documentElement.clientWidth,
        documentWidth: document.documentElement.scrollWidth,
        commandLeft: command.left,
        commandRight: command.right,
      };
    });
    expect(layout.documentWidth).toBeLessThanOrEqual(layout.width);
    expect(layout.commandLeft).toBeGreaterThanOrEqual(0);
    expect(layout.commandRight).toBeLessThanOrEqual(width);
    layouts.push(layout);
  }
  await testInfo.attach('home-responsive-layout-evidence', {
    body: Buffer.from(JSON.stringify(layouts, null, 2)),
    contentType: 'application/json',
  });
});

test('Home records browser errors and local-only loading evidence', async ({ page }, testInfo) => {
  const browserErrors = [];
  const failedRequests = [];
  const externalRequests = [];
  const localOrigin = new URL(testInfo.project.use.baseURL).origin;
  page.on('pageerror', (error) => browserErrors.push(error.message));
  page.on('console', (message) => {
    if (message.type() === 'error') browserErrors.push(message.text());
  });
  page.on('requestfailed', (request) => failedRequests.push(request.url()));
  page.on('request', (request) => {
    if (new URL(request.url()).origin !== localOrigin) externalRequests.push(request.url());
  });

  await openHome(page, 390, 844);
  await page.emulateMedia({ reducedMotion: 'no-preference' });
  const performance = await page.evaluate(async () => {
    const navigation = performance.getEntriesByType('navigation')[0];
    const paint = performance.getEntriesByName('first-contentful-paint')[0];
    const samples = await new Promise((resolve) => {
      const timestamps = [];
      const collect = (time) => {
        timestamps.push(time);
        if (timestamps.length >= 40) resolve(timestamps);
        else requestAnimationFrame(collect);
      };
      requestAnimationFrame(collect);
    });
    const intervals = samples.slice(1).map((time, index) => time - samples[index]).sort((a, b) => a - b);
    return {
      domContentLoadedMs: Math.round(navigation?.domContentLoadedEventEnd || 0),
      firstContentfulPaintMs: paint ? Math.round(paint.startTime) : null,
      sampledFrames: samples.length,
      meanFrameIntervalMs: Number((intervals.reduce((sum, value) => sum + value, 0) / intervals.length).toFixed(2)),
      p95FrameIntervalMs: Number(intervals[Math.floor(intervals.length * 0.95)].toFixed(2)),
      maxFrameIntervalMs: Number(intervals[intervals.length - 1].toFixed(2)),
      memoryUsageBytes: performance.memory?.usedJSHeapSize ?? null,
    };
  });

  expect(performance.sampledFrames).toBe(40);
  expect(browserErrors).toEqual([]);
  expect(failedRequests).toEqual([]);
  expect(externalRequests).toEqual([]);
  await testInfo.attach('home-performance-evidence', {
    body: Buffer.from(JSON.stringify({ performance, browserErrors, failedRequests, externalRequests }, null, 2)),
    contentType: 'application/json',
  });
});


test('Home controls expose a visible keyboard focus indicator', async ({ page }) => {
  const home = await openHome(page, 1366, 900);
  const selectors = [
    '#home-command-plus',
    '#home-chat-input',
    '#home-command-voice',
    '.home-command-send',
    '[data-home-mode-button="presence"]',
    '[data-home-mode-button="exploration"]',
    '[data-home-mode-button="mission"]',
  ];

  for (const selector of selectors) {
    const control = home.locator(selector);
    await control.focus();
    await expect(control).toBeFocused();
    const outline = await control.evaluate((element) => {
      const style = getComputedStyle(element);
      return { style: style.outlineStyle, width: style.outlineWidth, color: style.outlineColor };
    });
    expect(outline.style).toBe('solid');
    expect(outline.width).toBe('2px');
    expect(outline.color).toBe('rgb(208, 167, 122)');
  }
});

test('Home command menu supports arrow-key navigation and Escape return', async ({ page }) => {
  const home = await openHome(page, 390, 844);
  const trigger = home.locator('#home-command-plus');
  const menu = home.locator('#home-command-menu');
  const items = menu.locator('[role="menuitem"]:not(:disabled)');

  await expect(trigger).toHaveAttribute('aria-expanded', 'false');
  await trigger.focus();
  await page.keyboard.press('Enter');
  await expect(trigger).toHaveAttribute('aria-expanded', 'true');
  await expect(menu).toBeVisible();
  await expect(items).toHaveCount(4);
  await expect(items.nth(0)).toBeFocused();

  await page.keyboard.press('ArrowDown');
  await expect(items.nth(1)).toBeFocused();
  await page.keyboard.press('ArrowUp');
  await expect(items.nth(0)).toBeFocused();
  await page.keyboard.press('End');
  await expect(items.nth(3)).toBeFocused();
  await page.keyboard.press('ArrowDown');
  await expect(items.nth(0)).toBeFocused();
  await page.keyboard.press('Home');
  await expect(items.nth(0)).toBeFocused();

  await page.keyboard.press('Escape');
  await expect(trigger).toHaveAttribute('aria-expanded', 'false');
  await expect(menu).toBeHidden();
  await expect(trigger).toBeFocused();
});
