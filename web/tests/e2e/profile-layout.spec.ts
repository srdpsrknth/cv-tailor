import { expect, test } from '@playwright/test';

/** Profile and Settings never scroll sideways, from a phone to a 5K display, in both themes. */
const WIDTHS = [360, 900, 1440, 2560, 5120] as const;

for (const scheme of ['light', 'dark'] as const) {
  for (const screen of ['profile', 'settings'] as const) {
    test(`${screen}: no horizontal scroll from 360 to 5120 (${scheme})`, async ({ page }) => {
      await page.emulateMedia({ colorScheme: scheme });
      for (const width of WIDTHS) {
        await page.setViewportSize({ width, height: 1100 });
        await page.goto(`./#${screen}`);
        await expect(page.getByRole('heading', { level: 1, name: screen === 'profile' ? 'Profile' : 'Settings' })).toBeVisible();
        await expect(page.locator(screen === 'profile' ? '.pf-bar' : '.st-checks')).toBeVisible();
        await page.evaluate(() => document.fonts.ready);
        if (screen === 'profile') {
          // Open every section so the widest content is on screen.
          await page.evaluate(() => document.querySelectorAll('details').forEach((d) => d.setAttribute('open', '')));
        }
        const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
        expect(overflow, `${screen} scrolls sideways at ${width}px`).toBeLessThanOrEqual(0);
      }
    });
  }
}
