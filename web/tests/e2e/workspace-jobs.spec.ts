import { expect, test, type Page } from '@playwright/test';

/**
 * The Jobs screen (WP7a) against the real /api/v2 on a synthetic store. The analyst's boards are
 * invented and recorded (web/tests/e2e/server/stub_jobs.py), so no request leaves the machine:
 * Lever and Greenhouse read in full, Personio fails with HTTP 503, Ashby is held by policy and a
 * Workday careers page is link only. marketer_b has no boards. Tests that change the boards or the
 * saved searches put them back before they end, because the workspace specs share one store.
 */
const WIDTHS = [390, 900, 1440, 2560];
const write = { 'X-CV-Tailor': '1' };

async function open(page: Page, width: number, theme: 'light' | 'dark' = 'light') {
  await page.addInitScript((t) => {
    localStorage.setItem('cvtailor.theme', t);
    sessionStorage.clear();
  }, theme);
  await page.setViewportSize({ width, height: 1000 });
  await page.goto('./#jobs');
  await expect(page.getByRole('heading', { level: 1, name: 'Jobs' })).toBeVisible();
  await expect(page.getByLabel('Query', { exact: true })).toBeVisible();
}

async function search(page: Page) {
  await page.getByRole('button', { name: 'Search jobs' }).click();
  await expect(page.getByRole('heading', { level: 2, name: 'Results' })).toBeVisible();
}

test('searches with the keyboard, shows board status, the funnel and pages, and hands a posting to New application', async ({ page }) => {
  await open(page, 1440);
  for (const name of ['Query', 'Country', 'City', 'Results per page']) {
    await expect(page.getByLabel(name, { exact: true })).toBeVisible();
  }
  // Grammar help is one disclosure away.
  await page.getByText('How to write a query').click();
  await expect(page.locator('#jobs-query-help')).toContainText('OR');

  // Keyboard only: Enter in the query field starts the run; the results heading takes focus.
  await page.getByLabel('Query', { exact: true }).fill('analytics OR analyst');
  await page.getByLabel('Query', { exact: true }).press('Enter');
  const heading = page.getByRole('heading', { level: 2, name: 'Results' });
  await expect(heading).toBeFocused();

  // Per-board status: the failed and the held board are named with their state.
  const problems = page.getByTestId('board-problems');
  await expect(problems).toContainText('Marktplatz Daten AG');
  await expect(problems).toContainText('Ferrow Labs');
  // The link-only careers page is offered as a link, not searched.
  const careers = page.getByRole('link', { name: /Acme Insights/ });
  await expect(careers).toHaveAttribute('href', 'https://acme-e2e.example.com/careers');

  // The funnel says how many postings were read and what removed the rest.
  const funnel = page.getByTestId('funnel');
  await funnel.locator('summary').click();
  await expect(funnel).toContainText('Left out, by reason');
  await expect(funnel).toContainText('Funnel');

  // Global paging: ten per page, then the rest, and back.
  await expect(page.locator('.jobs-summary')).toContainText(/Results 1–10 of \d+/);
  await expect(page.locator('article.jobs-card')).toHaveCount(10);
  await page.getByRole('button', { name: 'Next page' }).click();
  await expect(page.locator('.jobs-summary')).toContainText(/Results 11–/);
  await expect(heading).toBeFocused();
  await page.getByRole('button', { name: 'Previous page' }).click();
  await expect(page.locator('.jobs-summary')).toContainText(/Results 1–10/);
  await expect(page.getByRole('button', { name: 'Previous page' })).toBeDisabled();

  // Signals are counted and named, never a score.
  const firstCard = page.locator('article.jobs-card').first();
  await expect(firstCard.locator('.jobs-signals')).not.toContainText(/%|score/i);
  await firstCard.locator('summary').click();
  await expect(firstCard.locator('.jobs-details')).toBeVisible();

  // Hand-off: keyboard activation, then New application holds the posting. Record the stored
  // hand-off as it is written, because New application takes it and clears it on arrival.
  await page.evaluate(() => {
    const setItem = Storage.prototype.setItem;
    Storage.prototype.setItem = function (key: string, value: string) {
      if (key === 'cvtailor.posting-handoff') (window as unknown as { __handoff: string }).__handoff = value;
      return setItem.call(this, key, value);
    };
  });
  const card = page.locator('article.jobs-card', { hasText: 'Data Platform Engineer' });
  const use = card.getByRole('button', { name: /Use this posting/ });
  await use.focus();
  await page.keyboard.press('Enter');
  await expect(page).toHaveURL(/#new$/);
  const stored = await page.evaluate(() => JSON.parse((window as unknown as { __handoff: string }).__handoff));
  expect(stored.profile_id).toBe('analyst_a');
  expect(stored.company).toBe('Contoso Metrics');
  expect(stored.role).toBe('Data Platform Engineer');
  expect(stored.job_description).toContain('dbt');
  expect(stored.provenance.transferred_at).toMatch(/\+00:00$/);
  await expect(page.getByLabel('Job posting')).toHaveValue(/dbt/);
  await expect(page.getByLabel('Role', { exact: true })).toHaveValue('Data Platform Engineer');
});

test('a reloaded page reattaches to the last search', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto('./#jobs');
  await search(page);
  const summary = await page.locator('.jobs-summary').textContent();
  await page.reload();
  await expect(page.locator('.jobs-summary')).toHaveText(summary ?? '');
});

test('a bad query, an unknown country and a bad page size are explained on their fields', async ({ page }) => {
  await open(page, 900);
  await page.getByLabel('Query', { exact: true }).fill('"dbt');
  await page.getByRole('button', { name: 'Search jobs' }).click();
  await expect(page.locator('#jobs-query-err')).toContainText('closing quote');
  await expect(page.getByLabel('Query', { exact: true })).toBeFocused();
  await expect(page.getByLabel('Query', { exact: true })).toHaveAttribute('aria-invalid', 'true');

  await page.getByLabel('Query', { exact: true }).fill('');
  await page.getByLabel('Country', { exact: true }).fill('Atlantis');
  await page.getByRole('button', { name: 'Search jobs' }).click();
  await expect(page.locator('#jobs-country-err')).toContainText('Unknown search country');
  await expect(page.getByLabel('Country', { exact: true })).toBeFocused();

  let requests = 0;
  page.on('request', (r) => { if (r.method() === 'POST' && r.url().endsWith('/jobs/searches')) requests += 1; });
  await page.getByLabel('Country', { exact: true }).fill('');
  await page.getByLabel('Results per page').fill('0');
  await page.getByRole('button', { name: 'Search jobs' }).click();
  await expect(page.locator('#jobs-limit-err')).toBeVisible();
  expect(requests).toBe(0);
});

test('the board editor adds with inline errors, switches off, imports and removes, and shows unavailable sources', async ({ page }) => {
  await open(page, 1440);
  const boards = page.getByRole('list', { name: 'Configured boards' });
  await expect(boards.locator('> li')).toHaveCount(5);
  // The held board says why it is not searched.
  await expect(boards.locator('li', { hasText: 'Ferrow Labs' })).toContainText(/hold/i);

  // Add: a bad token is explained on the field and keeps focus there.
  await page.getByLabel('Source', { exact: true }).selectOption('lever');
  const token = page.locator('#jobs-add-identifier');
  await token.fill('bad token!');
  await page.getByRole('button', { name: 'Add board' }).click();
  await expect(page.locator('#jobs-add-identifier-err')).toBeVisible();
  await expect(token).toBeFocused();
  await expect(token).toHaveAttribute('aria-invalid', 'true');
  await token.fill('fresh-e2e');
  await page.getByLabel(/Company name/).fill('Fresh Example');
  await page.getByRole('button', { name: 'Add board' }).click();
  await expect(boards.locator('> li')).toHaveCount(6);
  await expect(boards).toContainText('Fresh Example');

  // Switch a board off and on again.
  const toggle = page.getByLabel('Search this board: Fresh Example');
  await toggle.uncheck();
  await expect(page.getByRole('status').filter({ hasText: 'Fresh Example is switched off' })).toBeAttached();
  await toggle.check();
  await expect(toggle).toBeChecked();

  // Remove asks inline, focuses the question, and Keep it cancels.
  await page.getByRole('button', { name: 'Remove Fresh Example' }).click();
  await expect(page.getByRole('group', { name: 'Remove Fresh Example?' })).toBeFocused();
  await page.getByRole('button', { name: 'Remove board' }).click();
  await expect(boards.locator('> li')).toHaveCount(5);

  // Import a pasted list: checked first, then applied, then removed again.
  await page.getByLabel('Board list, one per line').fill('ats:greenhouse:imported-e2e:Imported Example');
  await page.getByRole('button', { name: 'Check the list' }).click();
  await expect(page.getByText('Would add: Imported Example.')).toBeVisible();
  await page.getByRole('button', { name: /Import 1 board/ }).click();
  await expect(boards).toContainText('Imported Example');
  await page.getByRole('button', { name: 'Remove Imported Example' }).click();
  await page.getByRole('button', { name: 'Remove board' }).click();
  await expect(boards.locator('> li')).toHaveCount(5);

  // Held and excluded families are listed with the reason, and cannot be chosen.
  const unavailable = page.locator('details', { hasText: 'Unavailable sources' });
  await unavailable.locator('summary').click();
  await expect(unavailable.locator('li').first()).toBeVisible();
  const options = await page.getByLabel('Source', { exact: true }).locator('option').allTextContents();
  expect(options.join(' ')).not.toMatch(/Ashby/);
});

test('saves the current search, runs it and deletes it', async ({ page }) => {
  await open(page, 1440);
  await page.getByLabel('Query', { exact: true }).fill('title:analytics');
  await page.getByRole('button', { name: 'Save this search' }).click();
  const name = page.getByLabel('Name for this search');
  await expect(name).toBeFocused();
  await name.fill('Analytics titles e2e');
  await page.getByRole('button', { name: 'Save search' }).click();
  const saved = page.getByRole('region', { name: 'Saved searches' });
  await expect(saved).toContainText('Analytics titles e2e');

  await page.getByLabel('Query', { exact: true }).fill('');
  await saved.getByRole('button', { name: 'Run Analytics titles e2e' }).click();
  await expect(page.getByRole('heading', { level: 2, name: 'Results' })).toBeVisible();
  await expect(page.getByLabel('Query', { exact: true })).toHaveValue('title:analytics');
  // WP5 (R30): the saved search now shows when it last ran.
  await expect(saved).toContainText('Last run');

  await saved.getByRole('button', { name: 'Delete Analytics titles e2e' }).click();
  await expect(page.getByRole('group', { name: 'Delete Analytics titles e2e?' })).toBeFocused();
  await page.getByRole('button', { name: 'Delete search' }).click();
  await expect(saved.getByRole('button', { name: 'Run Analytics titles e2e' })).toHaveCount(0);
  await expect(saved).toContainText('Deleted “Analytics titles e2e”.');
});

test('saves, dismisses with Restore, hides dismissed postings and lists the shortlist (R17, R18)', async ({ page }) => {
  await open(page, 1440);
  await search(page);
  const results = page.getByRole('list', { name: 'Search results' });
  const shortlist = page.getByTestId('shortlist');
  const first = results.getByRole('article').first();
  const firstTitle = (await first.getByRole('heading', { level: 3 }).getByRole('link').innerText()).replace(/\s*\(opens.*$/, '');

  await first.getByRole('button', { name: /^Save\s*:/ }).click();
  await expect(first.getByRole('button', { name: /^Saved\s*:/ })).toHaveAttribute('aria-pressed', 'true');
  await expect(shortlist).toContainText(firstTitle);
  await expect(shortlist).toContainText('Still listed');

  // Dismiss collapses the card; keyboard focus lands on Restore, and Restore undoes it.
  const second = results.getByRole('article').nth(1);
  await second.getByRole('button', { name: /^Dismiss\s*:/ }).focus();
  await page.keyboard.press('Enter');
  await expect(second.getByRole('button', { name: /^Restore\s*:/ })).toBeFocused();
  await page.keyboard.press('Enter');
  await expect(second.getByRole('button', { name: /^Dismiss\s*:/ })).toBeFocused();

  // Dismissed postings leave the next search and come back on request.
  await second.getByRole('button', { name: /^Dismiss\s*:/ }).click();
  await expect(second.getByRole('button', { name: /^Restore\s*:/ })).toBeVisible();
  await search(page);
  await page.getByRole('button', { name: 'Show 1 dismissed' }).click();
  await expect(page.getByRole('button', { name: 'Hide dismissed postings' })).toBeVisible();
  await expect(results.getByRole('button', { name: /^Restore\s*:/ })).toHaveCount(1);

  // The Shortlist filter and Remove with Undo; leave the shared store as it was.
  await shortlist.getByRole('button', { name: /^Dismissed/ }).click();
  await expect(shortlist.getByRole('listitem')).toHaveCount(1);
  await shortlist.getByRole('button', { name: /^All/ }).click();
  while (await shortlist.getByRole('button', { name: /^Remove\s*:/ }).count()) {
    await shortlist.getByRole('button', { name: /^Remove\s*:/ }).first().click();
    await expect(shortlist.getByRole('button', { name: 'Undo' })).toBeFocused();
  }
  await expect(shortlist).toContainText('Nothing yet.');
});

test('a failed page move keeps the page and the cursor, and Try again repeats it', async ({ page }) => {
  await open(page, 1440);
  let fail = true;
  await page.route(/\/jobs\/searches\/[^/]+\/results\?cursor=/, (route) =>
    fail ? route.fulfill({ status: 500, contentType: 'application/json',
      body: JSON.stringify({ detail: { code: 'internal_error', message: 'Synthetic paging failure.', problems: [] } }) })
      : route.fallback());
  await search(page);
  await page.getByRole('button', { name: 'Next page' }).click();
  const error = page.getByTestId('page-error');
  await expect(error).toContainText('Synthetic paging failure.');
  await expect(page.locator('.jobs-summary')).toContainText(/Results 1–10/);
  await expect(page.locator('article.jobs-card')).toHaveCount(10);
  await expect(page.getByRole('button', { name: 'Previous page' })).toBeDisabled();
  fail = false;
  await error.getByRole('button', { name: 'Try again' }).click();
  await expect(page.locator('.jobs-summary')).toContainText(/Results 11–/);
  await expect(page.getByTestId('page-error')).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Previous page' })).toBeEnabled();
});

test('a board switch that fails is put back and explained', async ({ page }) => {
  await open(page, 1440);
  await page.route(/\/jobs\/sources\/[^/?]+$/, (route) =>
    route.request().method() === 'PATCH'
      ? route.fulfill({ status: 500, contentType: 'application/json',
        body: JSON.stringify({ detail: { code: 'internal_error', message: 'Synthetic write failure.', problems: [] } }) })
      : route.fallback());
  const toggle = page.getByLabel('Search this board: Nordwind Analytics GmbH');
  await expect(toggle).toBeChecked();
  await toggle.click();
  await expect(page.getByRole('alert').filter({ hasText: 'could not be switched off' })).toContainText('Synthetic write failure.');
  await expect(toggle).toBeChecked();
});

test('a candidate with no boards is led to the board editor', async ({ page }) => {
  const remember = (id: string) => page.request.put('/api/v2/preferences/gui-profile', { headers: write, data: { profile_id: id } });
  await remember('marketer_b');
  try {
    await open(page, 1440);
    const empty = page.getByTestId('no-boards');
    await expect(empty).toBeVisible();
    await empty.getByRole('button', { name: 'Add a board' }).click();
    await expect(page.getByRole('heading', { name: 'Add a board', level: 3 })).toBeInViewport();
    await empty.getByRole('button', { name: 'Paste a board list' }).click();
    await expect(page.getByLabel('Board list, one per line')).toBeFocused();
  } finally {
    await remember('analyst_a');
  }
});

test('a preview pane appears only from 1600px', async ({ page }) => {
  await open(page, 1440);
  await search(page);
  await expect(page.getByRole('complementary', { name: 'Posting preview' })).toHaveCount(0);

  await page.setViewportSize({ width: 2560, height: 1000 });
  const pane = page.getByRole('complementary', { name: 'Posting preview' });
  await expect(pane).toBeVisible();
  await page.locator('article.jobs-card', { hasText: 'Data Platform Engineer' }).getByRole('button', { name: /Preview/ }).click();
  await expect(pane).toContainText('Data Platform Engineer');
});

for (const theme of ['light', 'dark'] as const) {
  for (const width of WIDTHS) {
    test(`no horizontal scroll at ${width}px, ${theme}, before and after a search`, async ({ page }) => {
      await open(page, width, theme);
      await expect(page.locator('html')).toHaveAttribute('data-theme', theme);
      const overflow = () => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      expect(await overflow()).toBeLessThanOrEqual(0);

      await search(page);
      await page.getByTestId('funnel').locator('summary').click();
      if (await page.locator('article.jobs-card summary').count()) await page.locator('article.jobs-card summary').first().click();
      expect(await overflow()).toBeLessThanOrEqual(0);

      const out = await page.evaluate((w) => {
        return [...document.querySelectorAll('.jobs *')]
          .filter((el) => (el as HTMLElement).offsetParent !== null)
          .filter((el) => el.getBoundingClientRect().right > w + 1 && !el.closest('.vh'))
          .map((el) => el.tagName + '.' + el.className)
          .slice(0, 5);
      }, width);
      expect(out).toEqual([]);
      // For a visual pass: CVTAILOR_JOBS_SHOTS=<folder> writes a full-page screenshot per width and theme.
      if (process.env.CVTAILOR_JOBS_SHOTS) await page.screenshot({ path: `${process.env.CVTAILOR_JOBS_SHOTS}/jobs-${width}-${theme}.png`, fullPage: true });
    });
  }
}
