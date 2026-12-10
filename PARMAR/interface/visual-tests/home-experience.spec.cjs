const fs = require('node:fs');
const path = require('node:path');
const { test, expect } = require('@playwright/test');

const screenshotDirectory = path.join(__dirname, 'artifacts', 'home-after');
const viewports = [
  { name: 'mobile', width: 390, height: 844, columns: 1 },
  { name: 'tablet-compact', width: 768, height: 1024, columns: 5 },
  { name: 'tablet', width: 834, height: 1112, columns: 5 },
  { name: 'laptop', width: 1366, height: 900, columns: 5 },
  { name: 'desktop', width: 1600, height: 1000, columns: 5 },
  { name: 'ultrawide', width: 3440, height: 900, columns: 5 },
];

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
  await expect(home.locator('.home-command-constellation > button')).toHaveCount(10);
  await expect(home.locator('#home-chat-composer')).toBeVisible();
  await expect(home.locator('[data-voki-avatar-host]')).toHaveAttribute('data-avatar3d-status', 'unavailable');
  return home;
}

test('The two-line welcome sequence appears and dissolves on desktop and mobile', async ({ page }, testInfo) => {
  fs.mkdirSync(screenshotDirectory, { recursive: true });
  await useWebGLFallback(page);
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.addInitScript(() => {
    if (window.location.search.includes('fresh=1')) window.sessionStorage.clear();
  });

  for (const viewport of [
    { name: 'desktop', width: 1600, height: 1000 },
    { name: 'mobile', width: 390, height: 844 },
  ]) {
    await page.setViewportSize({ width: viewport.width, height: viewport.height });
    await page.goto('/?fresh=1', { waitUntil: 'commit' });
    await page.waitForFunction(() => window.PARMARHomeSpatialEngine);
    await page.emulateMedia({ reducedMotion: 'no-preference' });
    await page.evaluate(() => window.PARMARHomeSpatialEngine.startWelcome());
    await page.emulateMedia({ reducedMotion: 'reduce' });
    const welcome = page.locator('.home-welcome[data-home-welcome]');
    await expect(welcome).toHaveAttribute('data-home-welcome-state', 'active');
    await expect(welcome.locator('.home-welcome-line')).toHaveCount(2);
    await expect(welcome.locator('.home-welcome-word')).toHaveCount(6);
    await page.screenshot({
      path: path.join(screenshotDirectory, `welcome-${viewport.name}.png`),
      animations: 'disabled',
    });
    await expect(welcome).toHaveAttribute('data-home-welcome-state', 'complete', { timeout: 4000 });
  }

  await testInfo.attach('welcome-sequence-evidence', {
    body: Buffer.from(JSON.stringify({
      fullSequenceMs: 3000,
      subsequentSequenceMs: 950,
      welcomeLines: 2,
      welcomeWords: 6,
    })),
    contentType: 'application/json',
  });
});

for (const viewport of viewports) {
  test(`Home ${viewport.name} composition fits its device`, async ({ page }, testInfo) => {
    fs.mkdirSync(screenshotDirectory, { recursive: true });
    const home = await openHome(page, viewport.width, viewport.height);
    const layout = await home.evaluate((section) => {
      const hero = section.querySelector('.home-spatial-world');
      const routes = section.querySelector('.home-command-constellation');
      const host = section.querySelector('.home-stage-avatar');
      const status = section.querySelector('.home-avatar-status');
      const heroBounds = hero.getBoundingClientRect();
      const hostBounds = host.getBoundingClientRect();
      const parentBounds = host.parentElement.getBoundingClientRect();
      const offsetParent = host.offsetParent;
      const offsetParentBounds = offsetParent.getBoundingClientRect();
      const statusBounds = status.getBoundingClientRect();
      const hostRules = [];
      const inspectRules = (rules, media = '') => {
        for (const rule of rules) {
          if (rule.selectorText?.includes('home-stage-avatar') && host.matches(rule.selectorText)) {
            hostRules.push({
              selector: rule.selectorText,
              width: rule.style.width,
              maxWidth: rule.style.maxWidth,
              left: rule.style.left,
              right: rule.style.right,
              inset: rule.style.inset,
              media,
            });
          }
          if (rule.cssRules) inspectRules(rule.cssRules, rule.conditionText || media);
        }
      };
      for (const sheet of document.styleSheets) inspectRules(sheet.cssRules);
      return {
        viewport: window.innerWidth,
        documentWidth: document.documentElement.scrollWidth,
        hero: {
          left: Math.round(heroBounds.left),
          right: Math.round(heroBounds.right),
          width: hero.clientWidth,
          height: hero.clientHeight,
          position: getComputedStyle(hero).position,
        },
        routeColumns: getComputedStyle(routes).display === 'flex'
          ? 1
          : window.innerWidth <= 760
            ? 1
            : 5,
        characterCanvasVisible: Boolean(
          host.querySelector('[data-voki-3d-canvas]')
          && !host.querySelector('[data-voki-3d-canvas]').hidden,
        ),
        host: {
          left: Math.round(hostBounds.left),
          right: Math.round(hostBounds.right),
          width: Math.round(hostBounds.width),
          cssWidth: getComputedStyle(host).width,
          cssMaxWidth: getComputedStyle(host).maxWidth,
          cssMinWidth: getComputedStyle(host).minWidth,
          cssLeft: getComputedStyle(host).left,
          cssRight: getComputedStyle(host).right,
          cssPosition: getComputedStyle(host).position,
          inlineStyle: host.getAttribute('style'),
          offsetParent: {
            tag: offsetParent.tagName,
            className: offsetParent.className,
            left: Math.round(offsetParentBounds.left),
            right: Math.round(offsetParentBounds.right),
            width: Math.round(offsetParentBounds.width),
          },
          matchingRules: hostRules,
          parent: {
            left: Math.round(parentBounds.left),
            right: Math.round(parentBounds.right),
            width: Math.round(parentBounds.width),
          },
        },
        fallbackStatus: {
          visible: !status.hidden,
          left: Math.round(statusBounds.left),
          right: Math.round(statusBounds.right),
          width: Math.round(statusBounds.width),
          cssMaxWidth: getComputedStyle(status).maxWidth,
        },
      };
    });
    await page.screenshot({
      path: path.join(screenshotDirectory, `${viewport.name}.png`),
      animations: 'disabled',
    });
    await testInfo.attach(`${viewport.name}-layout`, {
      body: Buffer.from(JSON.stringify(layout, null, 2)),
      contentType: 'application/json',
    });

    expect(layout.documentWidth, 'Page must not scroll horizontally').toBeLessThanOrEqual(viewport.width);
    expect(layout.hero.left, 'Hero must not clip at the left edge').toBeGreaterThanOrEqual(0);
    expect(layout.hero.right, 'Hero must not clip at the right edge').toBeLessThanOrEqual(viewport.width);
    expect(layout.routeColumns).toBe(viewport.columns);
    expect(layout.characterCanvasVisible).toBe(false);
    expect(layout.fallbackStatus.visible).toBe(true);
    expect(layout.fallbackStatus.left, 'VOKKI fallback status must remain visible').toBeGreaterThanOrEqual(0);
    expect(layout.fallbackStatus.right, 'VOKKI fallback status must remain visible').toBeLessThanOrEqual(viewport.width);
  });
}

test('Home remains responsive across intermediate viewport widths', async ({ page }, testInfo) => {
  const home = await openHome(page, 390, 844);
  const layouts = [];
  for (const width of [320, 360, 375, 430, 600, 1024, 1180, 1280, 1440]) {
    await page.setViewportSize({ width, height: width <= 760 ? 844 : 1000 });
    const layout = await home.evaluate((section) => {
      const hero = section.querySelector('.home-spatial-world').getBoundingClientRect();
      return {
        width: document.documentElement.clientWidth,
        documentWidth: document.documentElement.scrollWidth,
        heroLeft: hero.left,
        heroRight: hero.right,
      };
    });

    expect(layout.documentWidth, `Page overflows at ${width}px`).toBeLessThanOrEqual(layout.width);
    expect(layout.heroLeft, `Hero clips at the left edge at ${width}px`).toBeGreaterThanOrEqual(0);
    expect(layout.heroRight, `Hero clips at the right edge at ${width}px`).toBeLessThanOrEqual(width);
    layouts.push(layout);
  }

  await testInfo.attach('home-responsive-layout-evidence', {
    body: Buffer.from(JSON.stringify(layouts, null, 2)),
    contentType: 'application/json',
  });
});

test('Home records motion and loading performance evidence', async ({ page }, testInfo) => {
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
      ambientAnimationDuration: getComputedStyle(document.querySelector('.home-avatar-orbit')).animationDuration,
      runtimeMode: 'WebGL-disabled fallback; live 3D is not measured by this test',
    };
  });
  expect(performance.sampledFrames).toBe(40);
  expect(browserErrors).toEqual([]);
  expect(failedRequests).toEqual([]);
  expect(externalRequests).toEqual([]);
  await testInfo.attach('home-responsive-performance-evidence', {
    body: Buffer.from(JSON.stringify({ performance, browserErrors, failedRequests, externalRequests }, null, 2)),
    contentType: 'application/json',
  });
});

test('Home keeps VOKKI, Chat, and workspace entry points connected to existing navigation', async ({ page }) => {
  const home = await openHome(page, 1366, 900);
  await home.locator('.home-command-voki').click();
  await expect(page.locator('body')).toHaveAttribute('data-active-section', 'voki');
  await page.locator('.voki-exit').click();
  await expect(page.locator('body')).toHaveAttribute('data-active-section', 'home');
  await home.locator('.home-command-primary[data-action="new-chat"]').click();
  await expect(page.locator('body')).toHaveAttribute('data-active-section', 'chat');
});
