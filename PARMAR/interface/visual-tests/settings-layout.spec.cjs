const path = require('node:path');
const { test, expect } = require('@playwright/test');

const viewports = [
  { name: '360x800', width: 360, height: 800 },
  { name: '390x844', width: 390, height: 844 },
  { name: '420x844', width: 420, height: 844 },
  { name: '768x1024', width: 768, height: 1024 },
  { name: '1440x1000', width: 1440, height: 1000 },
  { name: '1920x1080', width: 1920, height: 1080 },
];

test('Settings groups remain readable and within the viewport across device sizes', async ({ page }, testInfo) => {
  for (const viewport of viewports) {
    await page.setViewportSize({ width: viewport.width, height: viewport.height });
    await page.goto('/');

    const settingsLink = page.locator('#sidebar [data-section="settings"]');
    const navigationToggle = page.locator('#sidebar-toggle');
    if (await navigationToggle.isVisible()
      && await navigationToggle.getAttribute('aria-expanded') !== 'true') {
      await navigationToggle.click();
      await expect(navigationToggle).toHaveAttribute('aria-expanded', 'true');
    }
    const workspaceList = page.locator('#sidebar-workspaces');
    if (!await workspaceList.evaluate((element) => element.open)) {
      const workspaceToggle = workspaceList.locator(':scope > summary');
      await expect(workspaceToggle).toBeVisible();
      await workspaceToggle.click();
    }
    await expect(settingsLink).toBeVisible();
    await settingsLink.click();

    const settingsHome = page.locator('#settings-home-view');
    const categoryNav = page.locator('#settings-category-nav');
    const cards = categoryNav.locator('.settings-group-card');
    await expect(settingsHome).toBeVisible();
    await expect(cards).toHaveCount(10);

    const layout = await page.evaluate(() => ({
      documentWidth: document.documentElement.scrollWidth,
      viewportWidth: window.innerWidth,
      categoryDisplay: getComputedStyle(document.getElementById('settings-category-nav')).display,
      cards: Array.from(document.querySelectorAll('#settings-category-nav .settings-group-card'))
        .map((card) => {
          const rect = card.getBoundingClientRect();
          return {
            left: rect.left,
            right: rect.right,
            width: rect.width,
            height: rect.height,
          };
        }),
      rows: Array.from(document.querySelectorAll('#settings-category-nav .settings-category'))
        .map((row) => {
          const rect = row.getBoundingClientRect();
          return { width: rect.width, height: rect.height };
        }),
    }));

    expect(layout.documentWidth, `No horizontal page overflow at ${viewport.name}`)
      .toBeLessThanOrEqual(layout.viewportWidth);
    expect(layout.categoryDisplay, `Settings groups use the responsive grid at ${viewport.name}`)
      .toBe('grid');
    for (const card of layout.cards) {
      expect(card.width, `Group card has visible width at ${viewport.name}`).toBeGreaterThan(0);
      expect(card.height, `Group card has visible height at ${viewport.name}`).toBeGreaterThan(0);
      expect(card.left, `Group card stays within the left edge at ${viewport.name}`).toBeGreaterThanOrEqual(0);
      expect(card.right, `Group card stays within the right edge at ${viewport.name}`)
        .toBeLessThanOrEqual(layout.viewportWidth);
    }
    for (const row of layout.rows) {
      expect(row.width, `Setting row fills its group at ${viewport.name}`).toBeGreaterThan(0);
      expect(row.height, `Setting row retains a usable target at ${viewport.name}`).toBeGreaterThanOrEqual(40);
    }

    await page.screenshot({
      path: testInfo.outputPath(path.join('settings-screenshots', `settings-${viewport.name}.png`)),
      fullPage: true,
    });

    await cards.last().scrollIntoViewIfNeeded();
    await expect(cards.last()).toBeInViewport();
    await page.screenshot({
      path: testInfo.outputPath(path.join('settings-screenshots', `settings-${viewport.name}-bottom.png`)),
      fullPage: true,
    });
  }
});
