import { expect, test, type Page } from '@playwright/test';

/**
 * The Profile editor against the real /api/v2 on a synthetic store (its own server, port 8766).
 * Every save is a plan, a visible diff, then "Save to profile"; the backup is named only afterwards.
 */
const API = '/api/v2/profiles/analyst_a';
test.describe.configure({ mode: 'serial' });

async function open(page: Page): Promise<void> {
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto('./#profile');
  await expect(page.getByRole('heading', { level: 1, name: 'Profile' })).toBeVisible();
  await expect(page.locator('#pf-identity-location')).toBeVisible();
}

const doc = async (page: Page) => (await page.request.get(`${API}/document`)).json();

test('a keyboard edit goes plan, then diff, then save, and the backup is named only after saving', async ({ page }) => {
  await open(page);
  await page.locator('#pf-identity-location').focus();
  await page.keyboard.press('ControlOrMeta+A');
  await page.keyboard.type('Hamburg, Germany');
  await expect(page.getByText('1 unsaved edit')).toBeVisible();

  const review = page.getByRole('button', { name: 'Review changes' });
  await review.focus();
  await page.keyboard.press('Enter');

  // The diff is shown, focus moves to its heading, and the backup is promised but not yet named.
  const heading = page.getByRole('heading', { name: 'Review before saving' });
  await expect(heading).toBeFocused();
  await expect(page.getByText('Saving copies your current profile.yaml to a dated backup first')).toBeVisible();
  await expect(page.locator('.pf-diff')).toContainText('Hamburg, Germany');
  await expect(page.locator('.pf-diff .d-add')).not.toHaveCount(0);
  await expect(page.locator('body')).not.toContainText('profile.backup-');
  expect((await doc(page)).identity.location).not.toBe('Hamburg, Germany'); // nothing written yet

  await page.getByRole('button', { name: 'Save to profile' }).focus();
  await page.keyboard.press('Enter');
  await expect(page.locator('.banner', { hasText: 'Saved to your profile.' })).toBeVisible();
  await expect(page.locator('.banner .num')).toHaveText(/^profile\.backup-.*\.yaml$/);
  expect((await doc(page)).identity.location).toBe('Hamburg, Germany');
  await expect(page.getByText('No unsaved edits')).toBeVisible();
});

test('a validation error is visible, attached to its field, and keeps every edit', async ({ page }) => {
  await open(page);
  const name = page.locator('#pf-identity-full-name');
  await name.fill('');
  await page.locator('#pf-identity-tagline').fill('A tagline that must survive the failed save');
  await page.getByRole('button', { name: 'Review changes' }).click();

  const alert = page.getByRole('alert').filter({ hasText: 'to fix before saving' });
  await expect(alert).toBeVisible();
  await expect(alert).toContainText('identity.full_name');
  await expect(name).toBeFocused();
  await expect(name).toHaveAttribute('aria-invalid', 'true');
  const describedBy = await name.getAttribute('aria-describedby');
  expect(describedBy).toBeTruthy();
  await expect(page.locator(`#${describedBy}`)).toContainText('cannot be empty');
  // Nothing was written, and the other edit is still there.
  expect((await doc(page)).identity.full_name).not.toBe('');
  await expect(page.locator('#pf-identity-tagline')).toHaveValue('A tagline that must survive the failed save');

  await name.fill('Alex Sample');
  await page.getByRole('button', { name: 'Discard edits' }).click();
  await expect(page.getByText('No unsaved edits')).toBeVisible();
});

test('a country override can be added, read in plain words, saved and persists', async ({ page }) => {
  await open(page);
  await expect(page.getByRole('heading', { name: 'Work authorization' })).toBeVisible();
  await page.getByLabel('Country for a new override').fill('DE');
  await page.getByRole('button', { name: 'Add country override' }).click();

  const label = page.locator('#pf-rules-country-overrides-DE-work-authorization');
  await expect(label).toBeFocused();
  await label.fill('EU Blue Card');
  await page.getByLabel('The employer must support the permit (the cover letter says so)').uncheck();

  // The plain-words panel restates the rule for DE, and the fallback for every other country.
  const words = page.locator('.pf-words');
  await expect(words.locator('dt', { hasText: 'DE' })).toBeVisible();
  await expect(words).toContainText('The CV shows "EU Blue Card".');
  await expect(words).toContainText('does not mention sponsorship or permit support');
  await expect(words.locator('dt', { hasText: 'Any other country' })).toBeVisible();

  await page.getByRole('button', { name: 'Review changes' }).click();
  await expect(page.locator('.pf-diff')).toContainText('country_overrides');
  await expect(page.locator('.pf-diff')).toContainText('EU Blue Card');
  await page.getByRole('button', { name: 'Save to profile' }).click();
  await expect(page.locator('.banner', { hasText: 'Saved to your profile.' })).toBeVisible();

  const saved = await doc(page);
  expect(saved.rules.country_overrides.DE).toMatchObject({ work_authorization: 'EU Blue Card', requires_employer_support: false });
  // Reload: the saved rule is read back from the file.
  await page.reload();
  await expect(page.locator('#pf-rules-country-overrides-DE-work-authorization')).toHaveValue('EU Blue Card');
  await expect(page.locator('.pf-words')).toContainText('The CV shows "EU Blue Card".');
});

test('section order and visibility save through the same plan and diff', async ({ page }) => {
  await open(page);
  const order = page.locator('.pf-order');
  await expect(order.locator('li').first()).toContainText('Experience');
  await order.getByRole('button', { name: 'Move Skills up' }).click();
  await page.getByRole('checkbox', { name: 'Show Languages on the CV' }).uncheck();
  await page.getByRole('button', { name: 'Review changes' }).click();
  await expect(page.locator('.pf-diff')).toContainText('cv_section_order');
  await expect(page.locator('.pf-diff')).toContainText('cv_hidden_sections');
  await page.getByRole('button', { name: 'Save to profile' }).click();
  await expect(page.locator('.banner', { hasText: 'Saved to your profile.' })).toBeVisible();
  const sections = await (await page.request.get(`${API}/sections`)).json();
  expect(sections.hidden).toEqual(['languages']);
  expect(sections.order.indexOf('skills')).toBeLessThan(sections.order.indexOf('certifications'));
});

test('writing voice and guidance are read-only status, and creating a profile points to the CLI', async ({ page }) => {
  await open(page);
  const status = page.locator('.pf-status');
  await expect(status).toContainText('Writing voice');
  await expect(status).toContainText('Absent');
  await expect(status.locator('input, textarea')).toHaveCount(0);
  await expect(page.getByRole('heading', { name: 'Another profile' })).toBeVisible();
  await expect(page.locator('.pf-cli').first()).toContainText('python cvtailor.py profile new');
});
