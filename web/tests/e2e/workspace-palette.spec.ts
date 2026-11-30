import { expect, test } from '@playwright/test';

/**
 * WP12, ACCEPTANCE.md: the command palette's suggestion actions and the check lists' status
 * words, against the real /api/v2. Read-only: nothing here saves, dismisses or accepts, because
 * this project's specs share one store.
 */
const JOB = '20261127_nordwind_analytics';

test('the palette moves between suggestions and opens the actions of the one in focus', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto(`./#workspace/${JOB}`);
  await expect(page.locator('article.claim')).toHaveCount(4);
  const pal = page.getByRole('combobox', { name: 'Search actions' });
  const options = page.getByRole('listbox', { name: 'Actions' }).getByRole('option');

  await page.keyboard.press('ControlOrMeta+k');
  await pal.fill('suggest');
  await expect(options.filter({ hasText: 'Next suggested addition' })).toHaveCount(1);
  await expect(options.filter({ hasText: 'Previous suggested addition' })).toHaveCount(1);
  await expect(options.filter({ hasText: 'Go to suggested additions' })).toHaveCount(1);
  await pal.fill('next suggested');
  await page.keyboard.press('Enter');
  await expect(page.locator('article.claim[data-number="2"]')).toBeFocused();

  await page.keyboard.press('ControlOrMeta+k');
  await pal.fill('S2');
  await expect(options.filter({ hasText: 'Dismiss S2' })).toHaveCount(1);
  await expect(options.filter({ hasText: 'Mark S2 true and add to profile' })).toHaveCount(1);
  await pal.fill('edit the wording of S2');
  await page.keyboard.press('Enter');
  await expect(page.locator('#sg-draft-2')).toBeFocused();
  await page.keyboard.press('Escape'); // cancel: nothing is saved
  await expect(page.locator('#sg-draft-2')).toHaveCount(0);

  await page.keyboard.press('ControlOrMeta+k');
  await pal.fill('previous claim');
  await page.keyboard.press('Enter');
  await expect(page.locator('article.claim[data-number="1"]')).toBeFocused();
});

test('every check-list item leads with its status word', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto(`./#workspace/${JOB}`);
  await page.getByRole('tab', { name: /^Checks/ }).click();
  await page.getByRole('tab', { name: 'Cover letter' }).click();
  await page.getByRole('tab', { name: 'CV', exact: true }).click();
  for (const tab of [/^Checks/, /^Profile changes/]) {
    await page.getByRole('tab', { name: tab }).click();
    const items = page.locator('#doc-panel-cv ul.checks li:visible .t');
    expect(await items.count()).toBeGreaterThan(0);
    for (const text of await items.allInnerTexts()) expect(text.trim()).toMatch(/^[A-Z][A-Za-z ]*: /);
  }
  await page.getByRole('tab', { name: 'Cover letter' }).click();
  for (const text of await page.locator('#doc-panel-letter ul.checks li .t').allInnerTexts()) expect(text.trim()).toMatch(/^[A-Z][A-Za-z ]*: /);
});
