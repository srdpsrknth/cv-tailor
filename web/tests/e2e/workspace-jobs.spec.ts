import { expect, test, type Page } from '@playwright/test';

/**
 * The Jobs screen against the real /api/v2 on a synthetic store, with offline stubbed sources
 * (web/tests/e2e/server/stub_jobs.py): no network. The stubs mirror today's connector families:
 * softgarden, ats (Lever, Greenhouse) and Arbeitnow, with Personio failing.
 */
const WIDTHS = [360, 900, 1440, 2560, 5120];

async function open(page: Page, width: number, theme: 'light' | 'dark' = 'light') {
  await page.addInitScript((t) => localStorage.setItem('cvtailor.theme', t), theme);
  await page.setViewportSize({ width, height: 1000 });
  await page.goto('./#jobs');
  await expect(page.getByRole('heading', { level: 1, name: 'Jobs' })).toBeVisible();
}

test('searches with the keyboard, reads sample labelling and a failed source, and hands a posting to New application', async ({ page }) => {
  await open(page, 1440);

  // The form starts from the profile's saved preferences and every field has a visible label.
  for (const name of ['Keywords', 'Country', 'City', 'Maximum results']) {
    await expect(page.getByLabel(name, { exact: true })).toBeVisible();
  }
  await expect(page.getByLabel('Maximum results')).not.toHaveValue('');

  // Sources section: today's list, flagged as sample, with the "coming" note and no fake controls.
  const sources = page.getByRole('region', { name: 'Sources' });
  await expect(sources).toContainText('Sample board');
  await expect(sources).toContainText('is coming');
  await expect(sources.getByRole('button')).toHaveCount(0);

  // Keyboard only: type in Keywords, press Enter to submit.
  await page.getByLabel('Keywords', { exact: true }).fill('');
  await page.getByLabel('Keywords', { exact: true }).press('Enter');
  const banner = page.getByTestId('sample-banner');
  await expect(banner).toBeVisible();
  await expect(banner).toContainText('Sample boards');
  await expect(page.getByRole('heading', { level: 2, name: 'Results' })).toBeFocused();

  // A failed source is shown by name with its message, and the others still return results.
  const failures = page.getByTestId('source-failures');
  await expect(failures).toContainText('Personio (sample) could not be read');
  await expect(failures).toContainText('HTTP 503');

  const cards = page.locator('article.jobs-card');
  await expect(cards.first()).toBeVisible();
  // Every sample result carries the tag; the Arbeitnow result does not.
  const sampleCards = page.locator('article.jobs-card[data-sample="true"]');
  const realCards = page.locator('article.jobs-card[data-sample="false"]');
  expect(await sampleCards.count()).toBeGreaterThan(0);
  for (const card of await sampleCards.all()) await expect(card).toContainText('Sample board');
  await expect(realCards).toHaveCount(1);
  await expect(realCards.first()).not.toContainText('Sample board');
  await expect(realCards.first()).toContainText('Source: Arbeitnow');

  // Eligibility is text, signals are counts, the posted date and a duplicate are shown.
  await expect(cards.first()).toContainText(/Eligible|Check first|Not eligible/);
  await expect(page.locator('.jobs-signals').first()).toContainText(/match reason|No named match reasons/);
  await expect(page.locator('.jobs-signals').first()).not.toContainText(/%|score/i);
  await expect(page.getByText('Posted 20 Nov 2026').first()).toBeVisible();
  await expect(page.locator('article.jobs-card', { hasText: 'Analytics Engineer' }).first()).toContainText('Also listed on');

  // Details disclose evidence, unknowns and expiry on a normal-width screen.
  await page.locator('article.jobs-card summary').first().click();
  await expect(page.locator('.jobs-details').first()).toContainText('Still open?');

  // A posting without a description says so before it is used.
  await expect(page.locator('article.jobs-card', { hasText: 'Data Platform Engineer' })).toContainText('published no description');

  // Hand-off: keyboard activation, then New application holds the posting for WP6. Record the
  // stored hand-off as it is written, because New application takes it and clears it on arrival.
  await page.evaluate(() => {
    const setItem = Storage.prototype.setItem;
    Storage.prototype.setItem = function (key: string, value: string) {
      if (key === 'cvtailor.posting-handoff') (window as unknown as { __handoff: string }).__handoff = value;
      return setItem.call(this, key, value);
    };
  });
  const target = page.locator('article.jobs-card', { hasText: 'SQL Analyst' }).getByRole('button', { name: /Use this posting/ });
  await target.focus();
  await page.keyboard.press('Enter');
  await expect(page).toHaveURL(/#new$/);
  const stored = await page.evaluate(() => JSON.parse((window as unknown as { __handoff: string }).__handoff));
  expect(stored.profile_id).toBe('analyst_a');
  expect(stored.company).toBe('Marktplatz Daten AG');
  expect(stored.role).toBe('SQL Analyst');
  expect(stored.job_description).toContain('dbt');
  expect(stored.provenance.url).toContain('arbeitnow');
  expect(stored.provenance.source).toBe('arbeitnow');
  expect(stored.provenance.transferred_at).toMatch(/\+00:00$/);
  // New application shows the posting and the source's company and role, then forgets the hand-off.
  await expect(page.getByLabel('Job posting')).toHaveValue(/dbt/);
  await expect(page.getByLabel('Company', { exact: true })).toHaveValue('Marktplatz Daten AG');
  await expect(page.getByLabel('Role', { exact: true })).toHaveValue('SQL Analyst');
  expect(await page.evaluate(() => sessionStorage.getItem('cvtailor.posting-handoff'))).toBeNull();
});

test('an unknown country is explained on the field, and a bad limit is refused before any request', async ({ page }) => {
  await open(page, 900);
  await page.getByLabel('Country', { exact: true }).fill('Atlantis');
  await page.getByRole('button', { name: 'Search jobs' }).click();
  await expect(page.locator('#jobs-country-err')).toContainText('Unknown search country');
  await expect(page.getByLabel('Country', { exact: true })).toBeFocused();

  let requests = 0;
  page.on('request', (r) => { if (r.url().endsWith('/jobs/search')) requests += 1; });
  await page.getByLabel('Maximum results').fill('0');
  await page.getByRole('button', { name: 'Search jobs' }).click();
  await expect(page.locator('#jobs-limit-err')).toBeVisible();
  expect(requests).toBe(0);
});

test('a preview pane appears only from 1600px', async ({ page }) => {
  await open(page, 1440);
  await page.getByRole('button', { name: 'Search jobs' }).click();
  await expect(page.locator('article.jobs-card').first()).toBeVisible();
  await expect(page.getByRole('complementary', { name: 'Posting preview' })).toHaveCount(0);

  await page.setViewportSize({ width: 2560, height: 1000 });
  const pane = page.getByRole('complementary', { name: 'Posting preview' });
  await expect(pane).toBeVisible();
  await expect(pane).toContainText('Posting text');
  await page.locator('article.jobs-card', { hasText: 'SQL Analyst' }).getByRole('button', { name: /Preview/ }).click();
  await expect(pane).toContainText('SQL Analyst');
});

for (const theme of ['light', 'dark'] as const) {
  for (const width of WIDTHS) {
    test(`no horizontal scroll at ${width}px, ${theme}, before and after a search`, async ({ page }) => {
      await open(page, width, theme);
      await expect(page.locator('html')).toHaveAttribute('data-theme', theme);
      const overflow = () => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      expect(await overflow()).toBeLessThanOrEqual(0);

      await page.getByRole('button', { name: 'Search jobs' }).click();
      await expect(page.locator('article.jobs-card').first()).toBeVisible();
      if (await page.locator('article.jobs-card summary').count()) await page.locator('article.jobs-card summary').first().click();
      expect(await overflow()).toBeLessThanOrEqual(0);

      // Nothing inside the screen pokes out of the viewport.
      const out = await page.evaluate((w) => {
        return [...document.querySelectorAll('.jobs *')]
          .filter((el) => (el as HTMLElement).offsetParent !== null)
          .filter((el) => el.getBoundingClientRect().right > w + 1 && !el.closest('.vh'))
          .map((el) => el.tagName + '.' + el.className)
          .slice(0, 5);
      }, width);
      expect(out).toEqual([]);
    });
  }
}
