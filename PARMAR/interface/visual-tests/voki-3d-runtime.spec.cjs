const { test, expect } = require('@playwright/test');

test('VOKKI renders and switches all three local 3D characters on mobile and desktop', async ({ page }, testInfo) => {
  testInfo.setTimeout(120_000);
  const failedRequests = [];
  const externalRequests = [];
  const browserErrors = [];
  const glbResponses = [];
  const localOrigin = new URL(testInfo.project.use.baseURL).origin;
  page.on('requestfailed', (request) => failedRequests.push(request.url()));
  page.on('request', (request) => {
    if (new URL(request.url()).origin !== localOrigin) externalRequests.push(request.url());
  });
  page.on('response', (response) => {
    if (/\/assets\/voki\/(?:riven\/RIVEN|nyra\/NYRA|althea\/ALTHEA)\.glb$/.test(response.url())) {
      glbResponses.push({ url: response.url(), status: response.status() });
    }
  });
  page.on('pageerror', (error) => browserErrors.push(error.message));
  page.on('console', (message) => {
    if (message.type() === 'error') browserErrors.push(message.text());
  });

  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto('/', { waitUntil: 'domcontentloaded' });
  await page.locator('#sidebar .nav-item[data-section="voki"]').click();

  const avatar = page.locator('#section-voki .voki-avatar');
  await expect(avatar).toHaveAttribute('data-avatar3d-status', 'ready', { timeout: 30_000 });
  await expect(avatar).toHaveAttribute('data-avatar-character', 'riven');
  await expect(avatar.locator('[data-voki-3d-canvas]')).toBeVisible();
  await expect(page.locator('#section-voki .voki-presence-stage')).toBeVisible();
  await expect(page.locator('[data-voki-character-controls]')).toBeVisible();
  await expect(page.locator('[data-voki-character="riven"]')).toHaveAttribute('aria-pressed', 'true');
  await expect(avatar.locator('img')).toHaveCount(0);

  await page.locator('[data-voki-character="nyra"]').focus();
  await page.keyboard.press('Enter');
  await expect(avatar).toHaveAttribute('data-avatar-character', 'nyra', { timeout: 30_000 });
  await expect(page.locator('[data-voki-character="nyra"]')).toHaveAttribute('aria-pressed', 'true');
  await page.locator('[data-voki-character="althea"]').click();
  await expect(avatar).toHaveAttribute('data-avatar-character', 'althea', { timeout: 30_000 });
  await expect(page.locator('[data-voki-character="althea"]')).toHaveAttribute('aria-pressed', 'true');
  await page.screenshot({ path: testInfo.outputPath('voki-desktop-althea-1440.png') });

  await page.setViewportSize({ width: 390, height: 844 });
  await expect(avatar.locator('[data-voki-3d-canvas]')).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('voki-mobile-althea-390.png') });

  const testedWidths = [320, 360, 390, 420, 480, 600, 768, 834, 900, 1024, 1180, 1280, 1440, 1600, 1920, 2560, 3440];
  for (const width of testedWidths) {
    await page.setViewportSize({ width, height: width <= 760 ? 844 : 1000 });
    const overflow = await page.locator('#section-voki').evaluate((section) => (
      section.scrollWidth > window.innerWidth
    ));
    expect(overflow, `VOKKI horizontal overflow at ${width}px`).toBe(false);
  }

  expect(glbResponses.some(({ url }) => url.endsWith('/riven/RIVEN.glb'))).toBe(true);
  expect(glbResponses.some(({ url }) => url.endsWith('/nyra/NYRA.glb'))).toBe(true);
  expect(glbResponses.some(({ url }) => url.endsWith('/althea/ALTHEA.glb'))).toBe(true);
  expect(glbResponses.every(({ status }) => status === 200)).toBe(true);
  expect(failedRequests).toEqual([]);
  expect(externalRequests).toEqual([]);
  expect(browserErrors).toEqual([]);
});
