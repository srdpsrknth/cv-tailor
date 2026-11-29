import { expect, test, type Page } from '@playwright/test';

/**
 * Keyboard-only suggestion review against the real /api/v2 on a synthetic store
 * (web/tests/e2e/server/make_store.py). No mouse is used after the page loads.
 */
const JOB = '20261127_nordwind_analytics';
const API = `/api/v2/profiles/analyst_a/applications/${JOB}`;

test.describe.configure({ mode: 'serial' });

const focused = (page: Page) =>
  page.evaluate(() => {
    const el = document.activeElement as HTMLElement | null;
    return {
      card: el?.closest('article.claim')?.getAttribute('data-number') ?? null,
      isCard: el?.matches('article.claim') ?? false,
      group: el?.hasAttribute('data-group') ?? false,
      act: el?.getAttribute('data-act') ?? null,
      tag: el?.tagName ?? '',
      text: (el?.textContent ?? '').trim().slice(0, 80),
      label: el?.getAttribute('aria-label') ?? '',
    };
  });

/** Press Tab until the focused element matches, as a keyboard user would. */
async function tabTo(page: Page, match: (f: Awaited<ReturnType<typeof focused>>) => boolean, max = 25): Promise<void> {
  for (let i = 0; i < max; i += 1) {
    await page.keyboard.press('Tab');
    if (match(await focused(page))) return;
  }
  throw new Error(`Tab never reached the target; last focus: ${JSON.stringify(await focused(page))}`);
}

const live = (page: Page) => page.locator('#claims-live');

test('reviews suggestions with the keyboard only: restore, then the two separate approvals', async ({ page, request }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto(`./#workspace/${JOB}`);
  await expect(page.getByRole('heading', { level: 1, name: /at Nordwind Analytics GmbH/ })).toBeVisible();
  await expect(page.locator('article.claim')).toHaveCount(4);

  // Skip links: main content, then "Skip to suggested additions", then into the list.
  await tabTo(page, (f) => f.text === 'Skip to suggested additions');
  await page.keyboard.press('Enter');
  await tabTo(page, (f) => f.isCard);
  expect((await focused(page)).card).toBe('1');

  // J/K move between cards.
  await page.keyboard.press('j');
  await page.keyboard.press('j');
  expect((await focused(page)).card).toBe('3');
  await page.keyboard.press('k');
  expect((await focused(page)).card).toBe('2');
  await page.keyboard.press('j');

  // D dismisses the focused card only; it collapses and keeps focus; U restores it.
  await page.keyboard.press('d');
  const card3 = page.locator('article.claim[data-number="3"]');
  await expect(card3).toContainText('S3 dismissed');
  await expect(card3.getByRole('button', { name: 'Restore' })).toBeVisible();
  expect(await focused(page)).toMatchObject({ card: '3', isCard: true });
  await expect(live(page)).toHaveText(/S3 dismissed\. Press U or choose Restore/);
  await expect(page.locator('article.claim[data-number="2"]')).toHaveAttribute('data-phase', 'pending');
  await page.keyboard.press('u');
  await expect(card3).toHaveAttribute('data-phase', 'pending');
  await expect(live(page)).toHaveText('S3 restored to not reviewed.');

  // E edits, Esc cancels and returns focus to "Edit wording".
  await page.keyboard.press('k');
  await page.keyboard.press('k');
  expect((await focused(page)).card).toBe('1');
  await page.keyboard.press('e');
  expect((await focused(page)).tag).toBe('TEXTAREA');
  await page.keyboard.type(' (draft change)');
  await page.keyboard.press('Escape');
  expect(await focused(page)).toMatchObject({ card: '1', act: 'edit' });
  const card1 = page.locator('article.claim[data-number="1"]');
  await expect(card1.locator('.proposed')).not.toContainText('draft change');

  // Approval 1: A opens the plan; focus lands on the confirm group, not its button.
  await page.keyboard.press('a');
  await expect(card1.locator('.confirm')).toBeVisible();
  expect((await focused(page)).group).toBe(true);
  await expect(card1.locator('pre.diff')).toContainText('+ - Added dbt tests');
  await expect(live(page)).toHaveText(/Tab to "Yes, this is true: add to profile"/);
  await expect(card1.getByRole('button', { name: /Use in this CV/ })).toHaveCount(0);
  await page.keyboard.press('Tab');
  expect((await focused(page)).act).toBe('accept');
  await page.keyboard.press('Enter');
  await expect(card1).toContainText('S1 saved to profile');
  await expect(card1).toContainText(/A backup was written first: profile\.backup-\d{8}-\d{6}(-\d+)?\.yaml/);
  await expect(live(page)).toHaveText(/S1 added to your profile\. A backup was written first/);

  // The profile was written; no CV revision exists yet.
  const claims = await (await request.get(`${API}/claims`)).json();
  expect(claims[0].status).toBe('accepted');
  expect((await (await request.get(`${API}/claim-revisions`)).json()).revisions).toHaveLength(0);

  // Approval 2: "Use in this CV", nothing pre-ticked, limits explained, then approve.
  await tabTo(page, (f) => f.act === 'use');
  await page.keyboard.press('Enter');
  const step = card1.locator('.step[data-group]');
  await expect(step).toBeVisible();
  expect((await focused(page)).group).toBe(true);
  const radios = step.getByRole('radio');
  await expect(radios).toHaveCount(2);
  for (const radio of await radios.all()) await expect(radio).not.toBeChecked();

  await tabTo(page, (f) => f.act === 'approve');
  await page.keyboard.press('Enter');
  await expect(card1.locator('.err')).toHaveText('Choose whether to add it as a new item or replace one.');
  expect((await focused(page)).tag).toBe('INPUT'); // the refused approve explains itself and focuses the choice
  await page.keyboard.press('Space');
  await expect(radios.first()).toBeChecked();

  await tabTo(page, (f) => f.tag === 'TEXTAREA');
  await page.keyboard.press('ControlOrMeta+a');
  await page.keyboard.type('x'.repeat(330));
  const textarea = step.locator('textarea');
  await expect(textarea).toHaveAttribute('aria-invalid', 'true');
  await expect(step.locator('.counter')).toHaveText('330 / 320, over by 10');
  await tabTo(page, (f) => f.act === 'approve');
  await page.keyboard.press('Enter');
  await expect(card1.locator('.err')).toHaveText('Over by 10 characters. Shorten to 320.');
  expect((await focused(page)).tag).toBe('TEXTAREA');
  await page.keyboard.press('ControlOrMeta+a');
  await page.keyboard.type('Added dbt tests and a CI check that runs on every merge.');
  await expect(textarea).toHaveAttribute('aria-invalid', 'false');
  await tabTo(page, (f) => f.act === 'approve');
  await page.keyboard.press('Enter');
  await expect(card1).toContainText('Saved as CV revision', { timeout: 60_000 });
  await expect(live(page)).toHaveText('CV revision saved with S1. The original draft is kept.');
  const revisions = (await (await request.get(`${API}/claim-revisions`)).json()).revisions;
  expect(revisions).toHaveLength(1);
  expect(revisions[0].claim).toBe(1);

  // The approved wording is drawn into the sheet and its leader turns solid.
  await expect(page.locator('.pages .leaf .cv-b.rev')).toContainText('Added dbt tests and a CI check that runs on every merge.');
  await expect(page.locator('polyline[data-leader="1"]')).toHaveAttribute('data-solid', 'true');
  await expect(page.locator('polyline[data-leader="2"]')).toHaveAttribute('data-solid', 'false');
});

test('the review and document tabs follow the ARIA tabs pattern', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto(`./#workspace/${JOB}`);
  const tab = page.getByRole('tab', { name: /^Additions/ });
  await tab.focus();
  await page.keyboard.press('ArrowRight');
  await expect(page.getByRole('tab', { name: /^Checks/ })).toHaveAttribute('aria-selected', 'true');
  await expect(page.locator('#rv-panel-checks')).toBeVisible();
  await expect(page.locator('#rv-panel-additions')).toBeHidden();
  await page.keyboard.press('End');
  await expect(page.getByRole('tab', { name: /^Profile changes/ })).toBeFocused();
  await page.keyboard.press('Home');
  await expect(tab).toHaveAttribute('aria-selected', 'true');
  await expect(tab).toHaveAttribute('tabindex', '0');
  await expect(page.getByRole('tab', { name: /^Checks/ })).toHaveAttribute('tabindex', '-1');

  // The document switch is a tablist too.
  await page.getByRole('tab', { name: 'CV', exact: true }).focus();
  await page.keyboard.press('ArrowRight');
  await expect(page.locator('#doc-panel-letter')).toBeVisible();
  await expect(page.locator('#doc-panel-letter')).toContainText('body words');
  await page.keyboard.press('ArrowLeft');
  await expect(page.locator('#doc-panel-cv')).toBeVisible();
});
