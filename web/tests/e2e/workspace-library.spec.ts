import { expect, test, type Page } from '@playwright/test';

/** The Library and Desk against the real /api/v2 over the synthetic store (nine applications in mixed states). */
const WIDTHS = [360, 900, 1440, 2560, 5120] as const;
const ROWS = 9;

async function open(page: Page, hash: string, width = 1440, scheme: 'light' | 'dark' = 'light'): Promise<void> {
  await page.emulateMedia({ colorScheme: scheme });
  await page.setViewportSize({ width, height: 1100 });
  await page.goto(`./${hash}`);
  await page.evaluate(() => document.fonts.ready);
}

async function library(page: Page, width = 1440): Promise<void> {
  await open(page, '#library', width);
  await expect(page.locator('table.lib tbody tr')).toHaveCount(ROWS);
  // Health arrives after the rows.
  await expect(page.locator('table.lib tbody')).not.toContainText('Checking');
}

const companies = (page: Page) => page.locator('table.lib tbody th a').allTextContents();

test.describe('Library', () => {
  test('lists every application with health, pages and cost, newest first', async ({ page }) => {
    await library(page);
    const names = await companies(page);
    expect(names[0]).toBe('Nordwind Analytics GmbH');
    // An answers-only run saves no company name, so the folder name stands in for it.
    expect(names.at(-1)).toBe('20260930_brightwater_health');
    const row = (name: string) => page.locator('table.lib tbody tr', { hasText: name });
    await expect(row('Halden Grid')).toContainText('Check failed');
    await expect(row('Halden Grid')).toContainText('The cover letter spans 2 pages; the limit is 1.');
    await expect(row('Oostkade Energy')).toContainText('Stale');
    await expect(row('Oostkade Energy')).toContainText('Your profile changed after this draft.');
    await expect(row('Fernhill Logistics')).toContainText('Current');
    await expect(row('Fernhill Logistics')).toContainText('$0.21');
    await expect(row('Tessel Studio')).toContainText('Not checked');
    await expect(row('Tessel Studio')).toContainText('Failed');
    await expect(row('brightwater')).toContainText('Answers only');
  });

  test('the company is a real link and plain rows have no tabindex or aria-selected', async ({ page }) => {
    await library(page);
    const link = page.getByRole('link', { name: 'Halden Grid' });
    await expect(link).toHaveAttribute('href', /#workspace\/20261113_halden_grid$/);
    expect(await page.locator('table.lib tbody tr[tabindex], table.lib tbody tr[aria-selected], table.lib tbody td[tabindex]').count()).toBe(0);
  });

  test('keyboard: J and K move between rows and Enter opens one', async ({ page }) => {
    await library(page);
    const links = page.locator('table.lib tbody th a');
    await links.first().focus();
    await page.keyboard.press('j');
    await expect(links.nth(1)).toBeFocused();
    await page.keyboard.press('j');
    await page.keyboard.press('k');
    await expect(links.nth(1)).toBeFocused();
    await page.keyboard.press('ArrowDown');
    await expect(links.nth(2)).toBeFocused();
    await page.keyboard.press('Enter');
    await expect(page).toHaveURL(/#workspace\/.+/);
    await expect(page.locator('h1')).toBeFocused();
  });

  test('keyboard: J does nothing while typing in the filter', async ({ page }) => {
    await library(page);
    const filter = page.getByLabel('Filter', { exact: true });
    await filter.focus();
    await page.keyboard.type('jk');
    await expect(filter).toHaveValue('jk');
    await expect(filter).toBeFocused();
  });

  test('keyboard: sort from the header, filter, and arrow down into the rows', async ({ page }) => {
    await library(page);
    const header = page.getByRole('columnheader', { name: /^Company/ });
    await header.getByRole('button').focus();
    await page.keyboard.press('Enter');
    await expect(header).toHaveAttribute('aria-sort', 'ascending');
    expect((await companies(page))[0]).toBe('20260930_brightwater_health');
    await page.keyboard.press('Enter');
    await expect(header).toHaveAttribute('aria-sort', 'descending');
    expect((await companies(page))[0]).toBe('Oostkade Energy');

    const health = page.getByRole('columnheader', { name: /^Health/ });
    await health.getByRole('button').click();
    await expect(health).toHaveAttribute('aria-sort', 'ascending');
    // Worst first: a failed check, then stale, then not checked, then current.
    const first = await page.locator('table.lib tbody tr').first().textContent();
    expect(first).toContain('Check failed');

    const filter = page.getByLabel('Filter', { exact: true });
    await filter.fill('grid');
    await expect(page.locator('table.lib tbody tr')).toHaveCount(2);
    await expect(page.getByRole('status').filter({ hasText: 'match' })).toContainText('2 of 9 applications match');
    await filter.press('ArrowDown');
    await expect(page.locator('table.lib tbody th a').first()).toBeFocused();
  });

  test('the status filter narrows by today\'s computed status', async ({ page }) => {
    await library(page);
    await page.locator('#lib-status').selectOption('Answers only');
    await expect(page.locator('table.lib tbody tr')).toHaveCount(1);
    await expect(page.locator('table.lib tbody')).toContainText('brightwater');
  });

  test('filtered-zero state names the filter and clears it, returning focus to the filter', async ({ page }) => {
    await library(page);
    await page.getByLabel('Filter', { exact: true }).fill('zzz-no-such-company');
    await expect(page.getByRole('heading', { name: 'No applications match' })).toBeVisible();
    await expect(page.getByText('9 saved applications are hidden by the filter.')).toBeVisible();
    await expect(page.locator('table.lib')).toHaveCount(0);
    await page.getByRole('button', { name: 'Clear the filter' }).click();
    await expect(page.locator('table.lib tbody tr')).toHaveCount(ROWS);
    await expect(page.getByLabel('Filter', { exact: true })).toBeFocused();
  });

  test('empty state for a candidate with no applications', async ({ page }) => {
    // marketer_b has no applications. The remembered candidate is restored afterwards.
    const write = { 'X-CV-Tailor': '1' };
    const remember = (id: string) => page.request.put('/api/v2/preferences/gui-profile', { headers: write, data: { profile_id: id } });
    await remember('marketer_b');
    try {
      await open(page, '#library');
      await expect(page.getByRole('heading', { name: 'No applications yet' })).toBeVisible();
      await expect(page.getByRole('link', { name: 'Start an application' })).toBeVisible();
      await expect(page.getByLabel('Filter', { exact: true })).toHaveCount(0);
    } finally {
      await remember('analyst_a');
    }
  });

  test('the preview pane shows the selected row at 1920 and is absent at 1440', async ({ page }) => {
    await library(page, 1920);
    const preview = page.getByRole('complementary', { name: 'Selected application' });
    await expect(preview).toBeVisible();
    await expect(preview.getByRole('heading', { name: 'Nordwind Analytics GmbH' })).toBeVisible();
    await page.getByRole('link', { name: 'Halden Grid' }).focus();
    await expect(preview.getByRole('heading', { name: 'Halden Grid' })).toBeVisible();
    await expect(preview).toContainText('The cover letter spans 2 pages; the limit is 1.');
    await expect(preview).toContainText('2 of 1 page');
    await expect(preview.getByRole('link', { name: 'Open workspace' })).toHaveAttribute('href', /#workspace\/20261113_halden_grid$/);
    await page.setViewportSize({ width: 1440, height: 1100 });
    await expect(preview).toBeHidden();
  });

  test('below 1000px Country and Created fold into the role cell; at 1440 they are columns', async ({ page }) => {
    await library(page, 900);
    await expect(page.getByRole('columnheader', { name: /^Country/ })).toBeHidden();
    await expect(page.locator('table.lib tbody tr', { hasText: 'Halden Grid' }).locator('.meta')).toContainText('Norway · 13 Nov 2026');
    await page.setViewportSize({ width: 1440, height: 1100 });
    await expect(page.getByRole('columnheader', { name: /^Country/ })).toBeVisible();
    await expect(page.getByRole('columnheader', { name: /^Created/ })).toBeVisible();
    await expect(page.locator('table.lib tbody tr', { hasText: 'Halden Grid' }).locator('.meta')).toBeHidden();
  });

  test('a wide table scrolls inside its frame with an edge shadow, never the page', async ({ page }) => {
    await library(page, 360);
    const wrap = page.locator('.lib-wrap');
    const m = await wrap.evaluate((el) => ({ scroll: el.scrollWidth, client: el.clientWidth, bg: getComputedStyle(el).backgroundImage }));
    expect(m.scroll).toBeGreaterThan(m.client);
    expect(m.bg).toContain('radial-gradient');
    // The company stays pinned while the rest scrolls, so a row is always identifiable.
    await wrap.evaluate((el) => { el.scrollLeft = 300; });
    const link = page.getByRole('link', { name: 'Halden Grid' });
    const box = (await link.boundingBox())!;
    const frame = (await wrap.boundingBox())!;
    expect(box.x).toBeGreaterThanOrEqual(frame.x - 1);
  });
});

test.describe('Desk', () => {
  test('lists what needs the candidate, oldest first, with setup and recent applications', async ({ page }) => {
    await open(page, '#desk');
    await expect(page.getByRole('heading', { name: 'Needs you' })).toBeVisible();
    const needs = page.locator('.d-needs .todo li');
    const text = await needs.allTextContents();
    expect(text[0]).toContain('Oostkade Energy'); // oldest first
    expect(text.join('\n')).toContain('Review 2 suggested additions');
    expect(text.join('\n')).toContain('Fernhill Logistics, Senior Analytics Engineer. 2 of 2 still to review.');
    expect(text.join('\n')).toContain('Draft is out of date');
    expect(text.join('\n')).toContain('Answer 1 portal question');
    await expect(needs.first().getByRole('link')).toHaveAttribute('href', /#workspace\//);

    // The synthetic server has no key set, so setup reports it and links to Settings.
    const setup = page.locator('.d-setup .todo li');
    await expect(setup.first()).toContainText('API key is not ready');
    await expect(setup.first().getByRole('link')).toHaveAttribute('href', '#settings');
    await expect(page.locator('.d-setup')).not.toContainText('/Users/');

    const recent = page.locator('.d-recent table tbody tr');
    await expect(recent).toHaveCount(5);
    await expect(recent.first()).toContainText('Nordwind Analytics GmbH');
    await expect(page.getByRole('link', { name: 'Start an application' })).toBeVisible();
    // No KPI tiles.
    await expect(page.locator('.kpi, .tile, .stat')).toHaveCount(0);
  });

  test('two columns below 1600px and three from 1600px', async ({ page }) => {
    const columns = () => page.locator('.deskgrid').evaluate((el) => getComputedStyle(el).gridTemplateColumns.split(' ').length);
    await open(page, '#desk', 1440);
    await expect(page.locator('.d-needs')).toBeVisible();
    expect(await columns()).toBe(2);
    await page.setViewportSize({ width: 1920, height: 1100 });
    await expect.poll(columns).toBe(3);
    await page.setViewportSize({ width: 900, height: 1100 });
    await expect.poll(columns).toBe(2);
    await page.setViewportSize({ width: 360, height: 1100 });
    await expect.poll(columns).toBe(1);
  });
});

for (const screen of ['library', 'desk'] as const) {
  for (const scheme of ['light', 'dark'] as const) {
    test(`${screen}: no horizontal scroll from 360 to 5120 (${scheme})`, async ({ page }) => {
      for (const width of WIDTHS) {
        await open(page, `#${screen}`, width, scheme);
        await expect(page.locator(screen === 'library' ? 'table.lib tbody tr' : '.d-needs .todo li').first()).toBeVisible();
        if (screen === 'library') await expect(page.locator('table.lib tbody')).not.toContainText('Checking');
        const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
        expect(overflow, `sideways scroll at ${width}px`).toBeLessThanOrEqual(0);
      }
    });
  }
}

test.describe('Stage and count', () => {
  test('the header shows the total, and "shown of total" while a filter is on', async ({ page }) => {
    await library(page);
    const count = page.getByTestId('lib-count');
    await expect(count).toHaveText('9 applications.');
    await page.getByLabel('Filter').fill('fernhill');
    await expect(count).toHaveText('1 of 9 applications.');
    await page.getByLabel('Filter').fill('');
    await expect(count).toHaveText('9 applications.');
  });

  test('a row can be marked sent with text beside its shape, and it persists', async ({ page }) => {
    await library(page);
    const pick = page.getByLabel('Stage of Halden Grid');
    await expect(pick).toHaveValue('in_progress');
    await pick.selectOption('sent');
    await expect(page.getByTestId('stage-notice')).toContainText('Marked Halden Grid as sent.');
    await expect(pick).toHaveValue('sent');
    await expect(pick.locator('option:checked')).toHaveText('Sent');
    await page.reload();
    await expect(page.locator('table.lib tbody tr')).toHaveCount(ROWS);
    await expect(page.getByLabel('Stage of Halden Grid')).toHaveValue('sent');
    await page.getByLabel('Stage of Halden Grid').selectOption('in_progress');
    await expect(page.getByLabel('Stage of Halden Grid')).toHaveValue('in_progress');
  });

  test('several applications can be marked at once, filtered by stage, and undone', async ({ page }) => {
    await library(page);
    await page.getByLabel('Select Halden Grid').check();
    await page.getByLabel('Select Lumen Payments').check();
    const bulk = page.getByRole('group', { name: 'Change the stage of the selected applications' });
    await expect(bulk).toContainText('2 selected');
    await bulk.getByRole('button', { name: 'Mark as not sending' }).click();
    const notice = page.getByTestId('stage-notice');
    await expect(notice).toContainText('Marked 2 applications as not sending.');
    await expect(bulk).toHaveCount(0);
    await page.locator('#lib-stage').selectOption('not_sending');
    await expect(page.locator('table.lib tbody tr')).toHaveCount(2);
    await expect(page.getByTestId('lib-count')).toHaveText('2 of 9 applications.');
    await notice.getByRole('button', { name: 'Undo' }).click();
    await expect(notice).toContainText('Undone.');
    await expect(page.getByText('No applications match')).toBeVisible();
  });

  test('keyboard: arrow keys in a stage picker stay in the picker', async ({ page }) => {
    await library(page);
    const pick = page.getByLabel('Stage of Halden Grid');
    await pick.focus();
    await page.keyboard.press('ArrowDown');
    await expect(pick).toBeFocused();
    // On Windows and Linux an arrow key changes a closed select at once, which saves. The picker must keep
    // focus through the save (it once became `disabled` and dropped it). Change it while focused, on every OS.
    await pick.selectOption('sent');
    await expect(page.getByTestId('stage-notice')).toBeVisible();
    await expect(pick).not.toHaveAttribute('aria-disabled', 'true');
    await expect(pick).toBeFocused();
    await pick.selectOption('in_progress');
    await expect(pick).toHaveValue('in_progress');
    await expect(pick).toBeFocused();
  });

  test('the Desk leaves out an application marked sent, and the Workspace sets its stage', async ({ page }) => {
    await open(page, '#desk');
    await expect(page.locator('.d-needs')).toContainText('Fernhill Logistics');
    await open(page, '#workspace/20261119_fernhill_logistics');
    const pick = page.locator('#ws-stage');
    await expect(pick).toHaveValue('in_progress');
    await pick.selectOption('sent');
    await expect(pick).toHaveValue('sent');
    await open(page, '#desk');
    await expect(page.locator('.d-needs .todo')).toBeVisible();
    await expect(page.locator('.d-needs')).not.toContainText('Fernhill Logistics');
    await open(page, '#workspace/20261119_fernhill_logistics');
    await page.locator('#ws-stage').selectOption('in_progress');
    await expect(page.locator('#ws-stage')).toHaveValue('in_progress');
    await open(page, '#desk');
    await expect(page.locator('.d-needs')).toContainText('Fernhill Logistics');
  });

  test('old in-progress work sits in a collapsed Older group', async ({ page }) => {
    await page.route('**/api/v2/profiles/*/desk', async (route) => {
      const body = await (await route.fetch()).json();
      body.suggestions = [];
      body.stale = [];
      body.answers = [];
      body.older = [{ job_id: '20261030_oostkade_energy', company: 'Oostkade Energy', title: 'Analytics Engineer', created_at: '2026-09-01T09:00:00+00:00', notes: ['1 of 2 portal questions unanswered'] }];
      body.older_after_days = 30;
      await route.fulfill({ json: body });
    });
    await open(page, '#desk');
    await expect(page.getByText('Nothing is waiting for you.')).toBeVisible();
    const older = page.locator('details.older');
    await expect(older.locator('summary')).toHaveText('Older than 30 days (1)');
    await expect(older.getByRole('link', { name: /Open application/ })).toBeHidden();
    await older.locator('summary').click();
    await expect(older).toContainText('Oostkade Energy, Analytics Engineer');
    await expect(older).toContainText('1 of 2 portal questions unanswered');
    await expect(older.getByRole('link', { name: /Open application/ })).toHaveAttribute('href', /#workspace\/20261030_oostkade_energy$/);
  });
});
