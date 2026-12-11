const { test, expect } = require('@playwright/test');

test('Home renders its local RIVEN character without a portrait across target viewports', async ({ page }, testInfo) => {
  testInfo.setTimeout(120_000);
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

  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.goto('/', { waitUntil: 'domcontentloaded' });
  const homeAvatar = page.locator('#section-home .home-voki-presence');
  await expect(homeAvatar).toHaveAttribute('data-avatar3d-status', 'ready', {
    timeout: 30_000,
  });
  await expect(homeAvatar).toHaveAttribute('data-avatar-character', 'riven');
  await expect(homeAvatar.locator('[data-voki-3d-canvas]')).toBeVisible();
  await expect(homeAvatar.locator('canvas')).toHaveCount(1);

  const evidence = await homeAvatar.evaluate((host) => {
    const canvas = host.querySelector('[data-voki-3d-canvas]');
    return {
      character: host.dataset.avatarCharacter,
      appearance: host.dataset.avatarAppearance,
      canvasVisible: Boolean(canvas && !canvas.hidden && canvas.width > 0 && canvas.height > 0),
      canvasSize: canvas ? { width: canvas.width, height: canvas.height } : null,
      webglContext: Boolean(canvas && (canvas.getContext('webgl2') || canvas.getContext('webgl'))),
      portraitCount: host.querySelectorAll('img').length,
      registryApi: Boolean(window.PARMARVOKKI3D?.CharacterRegistry),
      reducedMotion: window.matchMedia('(prefers-reduced-motion: reduce)').matches,
    };
  });
  expect(evidence.character).toBe('riven');
  expect(evidence.appearance).toBe('riven-3d');
  expect(evidence.canvasVisible).toBe(true);
  expect(evidence.webglContext).toBe(true);
  expect(evidence.portraitCount).toBe(0);
  expect(evidence.registryApi).toBe(true);
  expect(evidence.reducedMotion).toBe(true);
  expect(await page.locator('body').getAttribute('data-home-motion')).toBe('complete');
  await page.screenshot({ path: testInfo.outputPath('home-mobile-390.png') });

  const testedWidths = [
    320, 360, 375, 390, 393, 412, 420, 430, 480,
    600, 768, 800, 834, 900, 1024, 1180,
    1280, 1366, 1440, 1536, 1600, 1920, 2560, 3440,
  ];
  for (const width of testedWidths) {
    await page.setViewportSize({ width, height: width <= 760 ? 844 : 1000 });
    const layout = await page.evaluate(() => {
      const hero = document.querySelector('#section-home .home-world').getBoundingClientRect();
      return {
        viewportWidth: window.innerWidth,
        documentWidth: document.documentElement.scrollWidth,
        heroLeft: hero.left,
        heroRight: hero.right,
      };
    });
    expect(layout.documentWidth, `Home page overflow at ${width}px`).toBeLessThanOrEqual(layout.viewportWidth);
    expect(layout.heroLeft, `Home hero clips at the left edge at ${width}px`).toBeGreaterThanOrEqual(0);
    expect(layout.heroRight, `Home hero clips at the right edge at ${width}px`).toBeLessThanOrEqual(width);
  }

  expect(glbResponses).toContain(200);
  expect(failedRequests).toEqual([]);
  expect(externalRequests).toEqual([]);
  expect(browserErrors).toEqual([]);
  await testInfo.attach('riven-runtime-evidence', {
    body: Buffer.from(JSON.stringify({ evidence, glbResponses, failedRequests, externalRequests, browserErrors }, null, 2)),
    contentType: 'application/json',
  });
});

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
  await expect(page.locator('#section-home .home-voki-presence')).toHaveAttribute('data-avatar3d-status', 'ready', {
    timeout: 30_000,
  });
  await expect(page.locator('#section-home .home-voki-presence canvas')).toHaveCount(1);
  await page.locator('.home-voki-action').click();

  const avatar = page.locator('#section-voki .voki-avatar');
  await expect(avatar).toHaveAttribute('data-avatar3d-status', 'ready', { timeout: 30_000 });
  await expect(avatar).toHaveAttribute('data-avatar-character', 'riven');
  await expect(avatar).toHaveAttribute('data-voki-camera-profile', 'riven');
  await expect(avatar).toHaveAttribute('data-voki-camera-fov', '30');
  await expect(avatar).toHaveAttribute('data-voki-facial-mode', 'desktop-gaze-blink');
  expect(Number(await avatar.getAttribute('data-voki-camera-distance'))).toBeGreaterThan(0);
  expect(Number(await avatar.getAttribute('data-voki-camera-bounds-height'))).toBeGreaterThan(0);
  await expect(avatar.locator('[data-voki-3d-canvas]')).toBeVisible();
  await expect(page.locator('#section-voki .voki-presence-stage')).toBeVisible();
  await expect(page.locator('[data-voki-character-controls]')).toBeVisible();
  await expect(page.locator('[data-voki-character="riven"]')).toHaveAttribute('aria-pressed', 'true');
  await expect(avatar.locator('img')).toHaveCount(0);

  const cameraProfiles = [];
  const captureCameraProfile = async (character) => {
    const profile = await avatar.evaluate((host) => ({
      id: host.dataset.vokiCameraProfile,
      fov: Number(host.dataset.vokiCameraFov),
      distance: Number(host.dataset.vokiCameraDistance),
      boundsHeight: Number(host.dataset.vokiCameraBoundsHeight),
      targetY: Number(host.dataset.vokiCameraTargetY),
    }));
    expect(profile.id).toBe(character);
    expect(profile.distance).toBeGreaterThan(0);
    expect(profile.boundsHeight).toBeGreaterThan(0);
    cameraProfiles.push({ character, ...profile });
  };
  await captureCameraProfile('riven');

  const avatarBounds = await avatar.boundingBox();
  await page.mouse.move(
    avatarBounds.x + avatarBounds.width * 0.9,
    avatarBounds.y + avatarBounds.height * 0.5,
  );
  await expect(avatar).toHaveAttribute('data-voki-gaze', 'right');
  await page.mouse.move(
    avatarBounds.x + avatarBounds.width * 0.5,
    avatarBounds.y + avatarBounds.height * 0.5,
  );
  await expect(avatar).toHaveAttribute('data-voki-gaze', 'center');

  await page.locator('[data-voki-character="nyra"]').focus();
  await page.keyboard.press('Enter');
  await expect(avatar).toHaveAttribute('data-avatar-character', 'nyra', { timeout: 30_000 });
  await expect(avatar).toHaveAttribute('data-voki-camera-profile', 'nyra');
  await expect(page.locator('[data-voki-character="nyra"]')).toHaveAttribute('aria-pressed', 'true');
  await captureCameraProfile('nyra');
  await page.locator('[data-voki-character="althea"]').click();
  await expect(avatar).toHaveAttribute('data-avatar-character', 'althea', { timeout: 30_000 });
  await expect(avatar).toHaveAttribute('data-voki-camera-profile', 'althea');
  await expect(page.locator('[data-voki-character="althea"]')).toHaveAttribute('aria-pressed', 'true');
  await captureCameraProfile('althea');
  const landscapeDistance = cameraProfiles.at(-1).distance;
  await page.screenshot({ path: testInfo.outputPath('voki-desktop-althea-1440.png') });

  // Force a portrait-shaped desktop render surface to exercise horizontal-FOV fitting.
  const originalAvatarStyle = await avatar.getAttribute('style');
  await avatar.evaluate((host) => {
    host.style.width = '480px';
    host.style.height = '720px';
  });
  await expect(avatar).toHaveAttribute('data-voki-camera-aspect', '0.667');
  const narrowDesktopDistance = Number(await avatar.getAttribute('data-voki-camera-distance'));
  expect(narrowDesktopDistance).toBeGreaterThan(landscapeDistance);
  await avatar.evaluate((host, style) => {
    if (style === null) host.removeAttribute('style');
    else host.setAttribute('style', style);
  }, originalAvatarStyle);

  await page.setViewportSize({ width: 390, height: 844 });
  await expect(avatar).toHaveAttribute('data-voki-camera-profile', 'mobile-legacy');
  await expect(avatar).toHaveAttribute('data-voki-facial-mode', 'mobile-legacy');
  await expect(avatar).toHaveAttribute('data-voki-gaze', 'center');
  await expect(avatar).toHaveAttribute('data-voki-camera-fov', '30');
  await expect(avatar).toHaveAttribute('data-voki-camera-distance', '4.90');
  await expect(avatar).toHaveAttribute('data-voki-camera-bounds-height', '');
  await expect(avatar).toHaveAttribute('data-voki-camera-target-y', '1.17');
  const mobileCamera = {
    profile: await avatar.getAttribute('data-voki-camera-profile'),
    fov: await avatar.getAttribute('data-voki-camera-fov'),
    distance: await avatar.getAttribute('data-voki-camera-distance'),
    targetY: await avatar.getAttribute('data-voki-camera-target-y'),
  };
  await expect(avatar.locator('[data-voki-3d-canvas]')).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('voki-mobile-althea-390.png') });

  const testedWidths = [320, 360, 390, 420, 480, 600, 768, 834, 900, 1024, 1180, 1280, 1440, 1600, 1920, 2560, 3440];
  for (const width of testedWidths) {
    await page.setViewportSize({ width, height: width <= 760 ? 844 : 1000 });
    await expect(avatar).toHaveAttribute(
      'data-voki-camera-profile',
      width <= 760 ? 'mobile-legacy' : 'althea',
    );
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
  await testInfo.attach('vokki-camera-profile-evidence', {
    body: Buffer.from(JSON.stringify({
      profiles: cameraProfiles,
      landscapeDistance,
      narrowDesktopDistance,
      mobileCamera,
    }, null, 2)),
    contentType: 'application/json',
  });
});
