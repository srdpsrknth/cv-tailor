import { expect, test } from '@playwright/test';

test.describe('candidate selection (ADR 0022)', () => {
  test('several usable profiles and no memory: nothing is chosen for you', async ({ page }) => {
    await page.goto('./?api=mock');
    await expect(page.getByRole('heading', { name: 'Choose a candidate', level: 1 })).toBeVisible();
    await expect(page.locator('.cand-id')).toBeEmpty();
    await expect(page.getByRole('link', { name: 'Library' })).toBeVisible(); // nav still shows
  });

  test('a remembered usable profile is restored', async ({ page }) => {
    await page.goto('./?mock=remembered');
    await expect(page.locator('.cand-name')).toHaveText('Test Candidate');
    await expect(page.locator('.cand-id')).toHaveText('test-candidate');
  });

  test('a stale remembered id is ignored', async ({ page }) => {
    await page.goto('./?mock=stale-memory');
    await expect(page.getByRole('heading', { name: 'Choose a candidate', level: 1 })).toBeVisible();
  });

  test('exactly one usable profile is selected automatically', async ({ page }) => {
    await page.goto('./?mock=single');
    await expect(page.locator('.cand-name')).toHaveText('Mira Okafor');
  });

  test('no usable profile: says so and lists why', async ({ page }) => {
    await page.goto('./?mock=none');
    await expect(page.getByText('No usable profile was found')).toBeVisible();
    await expect(page.getByRole('main').getByText('profile.yaml does not pass validation')).toBeVisible();
  });

  test('choosing remembers the id for the next visit', async ({ page }) => {
    await page.goto('./?api=mock');
    await page.getByRole('button', { name: /Mira Okafor/ }).click();
    await expect(page.locator('.cand-name')).toHaveText('Mira Okafor');
    // The mock keeps the preference in localStorage; wait for the write before reloading.
    await expect.poll(() => page.evaluate(() => localStorage.getItem('cvtailor.mock.remembered-profile'))).toBe('mira-okafor');
    await page.reload();
    await expect(page.locator('.cand-name')).toHaveText('Mira Okafor');
  });

  test('switching clears screen state, and asks first when edits are unsaved', async ({ page }) => {
    await page.goto('./?mock=remembered#new');
    await page.getByLabel('Job posting').fill('Senior Analytics Engineer at Fernhill');
    await page.getByLabel('Active candidate').selectOption('mira-okafor');
    const dialog = page.getByRole('dialog', { name: 'Discard unsaved changes?' });
    await expect(dialog).toBeVisible();
    await expect(page.getByRole('button', { name: 'Keep editing' })).toBeFocused();
    await page.keyboard.press('Escape');
    await expect(dialog).toBeHidden();
    await expect(page.locator('.cand-name')).toHaveText('Test Candidate');
    await expect(page.getByLabel('Job posting')).toHaveValue('Senior Analytics Engineer at Fernhill');

    await page.getByLabel('Active candidate').selectOption('mira-okafor');
    await page.getByRole('button', { name: 'Discard and switch' }).click();
    await expect(page.locator('.cand-name')).toHaveText('Mira Okafor');
    await expect(page.getByLabel('Job posting')).toHaveValue('');
    await expect(page.getByRole('status').filter({ hasText: 'Switched to Mira Okafor' })).toBeVisible();
  });
});

test.describe('shell behaviour', () => {
  test.beforeEach(async ({ page }) => {
    await page.goto('./?mock=single');
    await expect(page.locator('.cand-name')).toHaveText('Mira Okafor');
  });

  test('skip link is the first tab stop and moves focus to main', async ({ page }) => {
    await page.keyboard.press('Tab');
    const skip = page.getByRole('link', { name: 'Skip to main content' });
    await expect(skip).toBeFocused();
    await expect(skip).toBeVisible();
    await page.keyboard.press('Enter');
    await expect(page.locator('main')).toBeFocused();
    expect(page.url()).not.toContain('#main'); // the hash router was not disturbed
  });

  test('a route change sets the title and moves focus to the screen heading', async ({ page }) => {
    await expect(page).toHaveTitle('Desk · Mira Okafor · CV Tailor');
    await page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: 'Library' }).click();
    await expect(page).toHaveTitle('Library · Mira Okafor · CV Tailor');
    await expect(page.getByRole('heading', { name: 'Library', level: 1 })).toBeFocused();
    await expect(page.getByRole('link', { name: 'Library' })).toHaveAttribute('aria-current', 'page');
  });

  test('an unknown address shows a not-found screen with a way back', async ({ page }) => {
    await page.goto('./?mock=single#nowhere');
    await expect(page.getByRole('heading', { name: 'Page not found' })).toBeVisible();
    await page.getByRole('link', { name: 'Go to the Desk' }).click();
    await expect(page.getByRole('heading', { name: 'Desk', level: 1 })).toBeVisible();
  });

  test('command palette: Ctrl+K opens it, typing filters, Enter goes to the screen, Esc closes', async ({ page }) => {
    await page.keyboard.press('Control+k');
    const input = page.getByRole('combobox', { name: 'Search actions' });
    await expect(input).toBeFocused();
    await input.fill('settings');
    await expect(page.getByRole('listbox', { name: 'Actions' }).getByRole('option')).toHaveCount(1);
    await page.keyboard.press('Enter');
    await expect(page.getByRole('heading', { name: 'Settings', level: 1 })).toBeFocused();
    await page.keyboard.press('Control+k');
    await expect(input).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(input).toBeHidden();
  });

  test('? opens the shortcut sheet, but not while typing in a field', async ({ page }) => {
    await page.keyboard.press('?');
    await expect(page.getByRole('dialog', { name: 'Keyboard shortcuts' })).toBeVisible();
    await page.keyboard.press('Escape');
    await page.goto('./?mock=single#new');
    await page.getByLabel('Job posting').fill('What?');
    await expect(page.getByRole('dialog')).toBeHidden();
  });

  test('the status line "? shortcuts" opens the same sheet', async ({ page }) => {
    await page.getByRole('button', { name: /shortcuts/ }).click();
    await expect(page.getByRole('dialog', { name: 'Keyboard shortcuts' })).toBeVisible();
  });

  test('theme cycles system, light, dark and is remembered', async ({ page }) => {
    const html = page.locator('html');
    await expect(html).not.toHaveAttribute('data-theme');
    await page.getByRole('button', { name: 'Theme: System' }).click();
    await expect(html).toHaveAttribute('data-theme', 'light');
    await page.getByRole('button', { name: 'Theme: Light' }).click();
    await expect(html).toHaveAttribute('data-theme', 'dark');
    await page.reload();
    await expect(html).toHaveAttribute('data-theme', 'dark');
  });

  test('the app makes no request to any other host and uses the self-hosted fonts', async ({ page, baseURL }) => {
    const hosts = new Set<string>();
    page.on('request', (r) => { if (r.url().startsWith('http')) hosts.add(new URL(r.url()).host); });
    await page.goto('./?api=mock#library');
    await page.evaluate(() => document.fonts.ready);
    expect([...hosts]).toEqual([new URL(baseURL!).host]);
    const loaded = await page.evaluate(() => [...document.fonts].filter((f) => f.status === 'loaded').map((f) => f.family));
    expect(loaded).toEqual(expect.arrayContaining(['Archivo', 'Martian Mono']));
  });
});
