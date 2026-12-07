const { test, expect } = require('@playwright/test');

test('desktop VOKKI loads and renders the registered RIVEN GLB locally', async ({ page }, testInfo) => {
  const failedRequests = [];
  const externalRequests = [];
  const browserErrors = [];
  const glbResponses = [];
  const localOrigin = new URL(testInfo.project.use.baseURL).origin;
  page.on('requestfailed', (request) => failedRequests.push(request.url()));
  page.on('request', (request) => {
    if (new URL(request.url()).origin !== localOrigin) {
      externalRequests.push(request.url());
    }
  });
  page.on('response', (response) => {
    if (response.url().endsWith('/assets/voki/riven/RIVEN.glb')) {
      glbResponses.push(response.status());
    }
  });
  page.on('pageerror', (error) => browserErrors.push(error.message));
  page.on('console', (message) => {
    if (message.type() === 'error') browserErrors.push(message.text());
  });

  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto('/', { waitUntil: 'domcontentloaded' });
  await page.locator('.home-voki-action').click();
  await expect(page.locator('#section-voki .voki-avatar')).toHaveAttribute('data-avatar3d-status', 'ready', {
    timeout: 30_000,
  });
  await expect(page.locator('#section-voki .voki-presence-stage')).toBeVisible();

  const evidence = await page.locator('#section-voki .voki-avatar').evaluate((host) => {
    const canvas = host.querySelector('[data-voki-3d-canvas]');
    return {
      character: host.dataset.avatarCharacter,
      appearance: host.dataset.avatarAppearance,
      canvasVisible: Boolean(canvas && !canvas.hidden && canvas.width > 0 && canvas.height > 0),
      canvasSize: canvas ? { width: canvas.width, height: canvas.height } : null,
      referenceImageDisplay: getComputedStyle(host.querySelector('[data-voki-default-image]')).display,
      registryApi: Boolean(window.PARMARVOKKI3D?.CharacterRegistry),
    };
  });
  expect(evidence.character).toBe('riven');
  expect(evidence.appearance).toBe('riven-3d');
  expect(evidence.canvasVisible).toBe(true);
  expect(evidence.referenceImageDisplay).toBe('none');
  expect(evidence.registryApi).toBe(true);
  await page.waitForTimeout(500);
  await page.screenshot({ path: testInfo.outputPath('riven-desktop-runtime.png') });

  expect(glbResponses).toEqual([200]);
  expect(failedRequests).toEqual([]);
  expect(externalRequests).toEqual([]);
  expect(browserErrors).toEqual([]);
  await testInfo.attach('riven-runtime-evidence', {
    body: Buffer.from(JSON.stringify({ evidence, glbResponses, failedRequests, externalRequests, browserErrors }, null, 2)),
    contentType: 'application/json',
  });
});
