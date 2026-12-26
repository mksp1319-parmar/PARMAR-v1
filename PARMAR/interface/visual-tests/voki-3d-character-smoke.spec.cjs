const { test, expect } = require('@playwright/test');

const characterNames = Object.freeze([
  'RIVEN', 'NYRA', 'ALTHEA', 'JAVIAN', 'NIKUSH', 'AVIKA', 'SPARK',
  'ARVIAN', 'ELARA', 'PRAM', 'SIENA', 'NEXRA', 'KIARA',
]);

test.describe('independent VOKKI 3D character visibility', () => {
  test.describe.configure({ mode: 'parallel' });

  for (const name of characterNames) {
    test(`${name} loads on selection and becomes the sole active character`, async ({ page }) => {
      test.setTimeout(90_000);
      await page.setViewportSize({ width: 1440, height: 1000 });
      await page.emulateMedia({ reducedMotion: 'reduce' });
      await page.goto('/');
      await page.locator('.home-voki-action[data-section="voki"]').click();

      const root = page.locator('#section-voki');
      const controls = root.locator('[data-voki-character-controls]');
      const host = root.locator('[data-voki-avatar-host]');
      const canvas = root.locator('[data-voki-3d-canvas]');
      await expect(controls).toBeVisible({ timeout: 45_000 });
      await expect(canvas).toBeVisible();
      await expect(host.locator('.voki-avatar-default-image')).toBeHidden();
      await expect(host).toHaveAttribute('data-avatar-appearance', 'vokki-world-3d');

      const option = controls.locator(`[data-voki-character="${name}"]`);
      await expect(option).toBeEnabled();
      await option.click();

      await expect.poll(async () => {
        const loaded = JSON.parse((await host.getAttribute('data-character-assets-loaded')) || '[]');
        return loaded.includes(name);
      }, { timeout: 45_000, message: `${name} GLB loads and is registered after selection` }).toBe(true);

      await expect(option).toHaveAttribute('aria-pressed', 'true');
      await expect(host).toHaveAttribute('data-active-character', name);
      await expect(controls.locator('[aria-pressed="true"]')).toHaveCount(1);

      const activeVisemeCount = Number(await host.getAttribute('data-active-speech-viseme-count'));
      expect(activeVisemeCount, `${name} exposes all 15 canonical speech states`).toBe(15);
      expect(await host.getAttribute('data-active-speech-visemes')).toBe('complete');
      expect((await host.getAttribute('data-active-speech-visemes-missing') || '').split(',').filter(Boolean)).toHaveLength(0);

      const reports = JSON.parse((await host.getAttribute('data-character-framing-evidence')) || '[]');
      const report = reports.find((item) => item.name === name);
      expect(report, `${name} publishes camera framing evidence`).toBeTruthy();
      expect(report.headTopNdc).toBeLessThan(1);
      expect(report.headTopNdc).toBeGreaterThan(0.55);
      expect(report.stomachEdgeNdc).toBeGreaterThan(-1);
      expect(report.hipLineNdc).toBeLessThan(-1);
      expect(report.modelLeftNdc).toBeGreaterThan(-0.68);
      expect(report.modelRightNdc).toBeLessThan(0.68);

      const motionReports = JSON.parse((await host.getAttribute('data-procedural-animation-report')) || '[]');
      const motion = motionReports.find((item) => item.character === name);
      expect(motion, `${name} publishes rig-aware procedural animation diagnostics`).toBeTruthy();
      expect(motion.available, `${name} has at least one usable procedural rig bone`).toBe(true);
      expect(motion.bones.length, `${name} exposes detected rig bones`).toBeGreaterThan(0);
      expect(motion.supportedIntents).toContain('talk');

      await expect(canvas).toBeVisible();
      await expect(host.locator('.voki-avatar-default-image')).toBeHidden();
    });
  }
});
