import { expect, test, type Page } from '@playwright/test';

const WIDTHS = [360, 560, 900, 1440, 2560, 5120];
const THEMES = ['light', 'dark'] as const;
const NAV = ['Desk', 'New application', 'Jobs', 'Library', 'Profile', 'Settings'];
const LONG_NAME = 'María Fernanda de los Ángeles Okonkwo-Lindqvist';

async function open(page: Page, theme: 'light' | 'dark', width: number, candidate: string) {
  await page.addInitScript((t) => localStorage.setItem('cvtailor.theme', t), theme);
  await page.setViewportSize({ width, height: 900 });
  await page.goto('./?api=mock#desk');
  await page.getByLabel('Active candidate').selectOption({ label: candidate });
  await expect(page.locator('.cand-id')).not.toBeEmpty();
  await expect(page.locator('html')).toHaveAttribute('data-theme', theme);
  await page.evaluate(() => document.fonts.ready);
  // Let the header re-measure after the name changed.
  await page.waitForTimeout(100);
}

for (const theme of THEMES) {
  for (const width of WIDTHS) {
    for (const candidate of ['Mira Okafor (mira-okafor)', `${LONG_NAME} (maria-okonkwo-lindqvist)`]) {
      const who = candidate.startsWith('Mira') ? 'short name' : 'long name';
      test(`${width}px ${theme}, ${who}: no horizontal scroll, every nav link usable, candidate unclipped`, async ({ page }) => {
        await open(page, theme, width, candidate);

        // No horizontal page scroll.
        const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
        expect(overflow).toBeLessThanOrEqual(0);

        // Every nav link is visible, inside the viewport and is what a click would hit.
        const links = page.getByRole('navigation', { name: 'Main' }).getByRole('link');
        await expect(links).toHaveCount(NAV.length);
        for (let i = 0; i < NAV.length; i++) {
          const link = links.nth(i);
          await expect(link).toBeVisible();
          await expect(link).toHaveAccessibleName(NAV[i]);
          const box = (await link.boundingBox())!;
          expect(box.x, `${NAV[i]} left edge`).toBeGreaterThanOrEqual(0);
          expect(box.x + box.width, `${NAV[i]} right edge`).toBeLessThanOrEqual(width);
          const hit = await link.evaluate((el) => {
            const r = el.getBoundingClientRect();
            const top = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
            return top === el || el.contains(top);
          });
          expect(hit, `${NAV[i]} is covered by something`).toBe(true);
        }

        // Candidate name and id are fully visible: inside the viewport, inside their box, not truncated.
        const name = page.locator('.cand-name');
        const id = page.locator('.cand-id');
        for (const el of [name, id]) {
          await expect(el).toBeVisible();
          const box = (await el.boundingBox())!;
          expect(box.x).toBeGreaterThanOrEqual(0);
          expect(box.x + box.width).toBeLessThanOrEqual(width);
          const clipped = await el.evaluate((n) => n.scrollWidth > n.clientWidth + 1 || n.scrollHeight > n.clientHeight + 1);
          expect(clipped).toBe(false);
        }
        const cand = (await page.locator('.cand').boundingBox())!;
        for (const el of [name, id]) {
          const box = (await el.boundingBox())!;
          expect(box.x).toBeGreaterThanOrEqual(cand.x - 0.5);
          expect(box.x + box.width).toBeLessThanOrEqual(cand.x + cand.width + 0.5);
          expect(box.y + box.height).toBeLessThanOrEqual(cand.y + cand.height + 0.5);
        }
        if (width <= 560) {
          // Phones: name above id.
          const n = (await name.boundingBox())!;
          const i = (await id.boundingBox())!;
          expect(i.y).toBeGreaterThanOrEqual(n.y + n.height - 1);
        }

        // The status line keeps its shortcuts hint and stays on screen.
        const keys = page.getByRole('button', { name: /shortcuts/ });
        await expect(keys).toBeVisible();
        const k = (await keys.boundingBox())!;
        expect(k.x + k.width).toBeLessThanOrEqual(width);
      });
    }
  }
}

test('phones: header is not sticky, brand is the mark, "New" replaces "New application"', async ({ page }) => {
  await open(page, 'light', 360, 'Mira Okafor (mira-okafor)');
  expect(await page.locator('header.top').evaluate((el) => getComputedStyle(el).position)).toBe('static');
  // Visually hidden: 1px clip, still in the accessibility tree.
  expect((await page.locator('.mark-text').boundingBox())!.width).toBeLessThanOrEqual(1);
  // innerText reflects what is rendered; textContent would still include the hidden " application".
  expect(await page.getByRole('link', { name: 'New application' }).evaluate((el) => (el as HTMLElement).innerText)).toBe('New');
});

test('wider than a phone: the header is sticky and the full "New application" label shows', async ({ page }) => {
  await open(page, 'light', 1440, 'Mira Okafor (mira-okafor)');
  expect(await page.locator('header.top').evaluate((el) => getComputedStyle(el).position)).toBe('sticky');
  await expect(page.getByRole('link', { name: 'New application' })).toHaveText('New application');
  await expect(page.locator('.mark-text')).toBeVisible();
});

test('the nav stacks onto its own row at 900px with a long candidate name, instead of hiding links', async ({ page }) => {
  await open(page, 'light', 900, `${LONG_NAME} (maria-okonkwo-lindqvist)`);
  await expect(page.locator('header.top')).toHaveClass(/stacked/);
  const nav = (await page.getByRole('navigation', { name: 'Main' }).boundingBox())!;
  const brand = (await page.locator('.mark').boundingBox())!;
  expect(nav.y).toBeGreaterThan(brand.y + brand.height - 1);
});

test('ultrawide: content is capped at 3600px and centred', async ({ page }) => {
  await open(page, 'light', 5120, 'Mira Okafor (mira-okafor)');
  const box = (await page.locator('main').boundingBox())!;
  expect(box.width).toBeLessThanOrEqual(3600);
  expect(Math.abs(box.x - (5120 - box.x - box.width))).toBeLessThanOrEqual(1);
});

test('the status line drops low-priority segments before the shortcuts hint', async ({ page }) => {
  await open(page, 'light', 360, 'Mira Okafor (mira-okafor)');
  await expect(page.locator('[data-seg="keys"]')).toBeVisible();
  await expect(page.locator('[data-seg="month"]')).toBeHidden();
  await page.setViewportSize({ width: 1440, height: 900 });
  await expect(page.locator('[data-seg="month"]')).toBeVisible();
});
