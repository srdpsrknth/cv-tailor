import { expect, test, type Page } from '@playwright/test';

/** Settings against the real /api/v2 with the provider key check stubbed in serve.py (no network, no paid call). */
const SECRET = 'sk-or-v1-SYNTHETIC-E2E-KEY-0123456789';
test.describe.configure({ mode: 'serial' });

async function open(page: Page): Promise<void> {
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto('./#settings');
  await expect(page.getByRole('heading', { level: 1, name: 'Settings' })).toBeVisible();
}

test('shows provider, model, cost cap state and price freshness without any key', async ({ page }) => {
  await open(page);
  await expect(page.getByRole('heading', { name: 'Provider and model' })).toBeVisible();
  await expect(page.locator('.st-dl').first()).toContainText('openrouter');
  await expect(page.getByText('No cap is set')).toBeVisible();
  await expect(page.getByText('Price table')).toBeVisible();
  await expect(page.getByText('Key for openrouter:')).toContainText('present');
  await expect(page.locator('body')).not.toContainText(SECRET);
});

test('Verify key (free): success shows the remaining limit and never the key', async ({ page }) => {
  await page.request.get('/__e2e/key-mode?mode=ok');
  await open(page);
  const bodies: string[] = [];
  page.on('response', async (response) => {
    if (response.url().includes('/api/v2/')) bodies.push(await response.text().catch(() => ''));
  });
  await page.getByRole('button', { name: 'Verify key (free)' }).click();
  const result = page.locator('.st-result');
  await expect(result).toContainText('Verified.');
  await expect(result).toContainText('$4.25');
  await expect(page.locator('body')).not.toContainText(SECRET);
  expect(bodies.join('\n')).not.toContain(SECRET);
});

test('Verify key (free): a failure says so with a fix hint, and the key is scrubbed from the answer', async ({ page }) => {
  await open(page);
  await page.request.get('/__e2e/key-mode?mode=fail');
  const bodies: string[] = [];
  page.on('response', async (response) => {
    if (response.url().includes('/api/v2/')) bodies.push(await response.text().catch(() => ''));
  });
  await page.getByRole('button', { name: 'Verify key (free)' }).click();
  const result = page.locator('.st-result.failed');
  await expect(result).toContainText('Verification failed.');
  await expect(result).toContainText('HTTP 401');
  await expect(result).toContainText('How to fix');
  await expect(page.locator('body')).not.toContainText(SECRET);
  await expect.poll(() => bodies.length).toBeGreaterThan(0);
  expect(bodies.join('\n')).not.toContain(SECRET);
  await page.request.get('/__e2e/key-mode?mode=ok');
});

test('setup checks include fonts, LaTeX and LibreOffice, each with a status word and a fix when not OK', async ({ page }) => {
  await open(page);
  const checks = page.locator('.st-checks');
  await expect(checks).toContainText('pdflatex');
  await expect(checks.locator('li', { hasText: 'fonts' })).toBeVisible();
  await expect(checks.locator('li', { hasText: 'libreoffice' })).toBeVisible();
  for (const item of await checks.locator('li').all()) {
    const status = await item.getAttribute('data-status');
    await expect(item.locator('.lead-text')).toHaveText(/^(OK|Warning|Problem): /);
    if (status !== 'ok') await expect(item).toContainText('How to fix:');
  }
  // WP12: the store's temporary folder (a local path) appears only under "Technical details".
  await expect(checks).toContainText('the private store');
  await expect(checks).not.toContainText('cvtailor-e2e-');
  const details = page.locator('details.st-tech');
  await expect(details).not.toHaveAttribute('open');
  await details.locator('summary').click();
  await expect(details).toContainText('cvtailor-e2e-');
});

test('single-key shortcuts: J/K move in the workspace, then stop once turned off (and ? too)', async ({ page }) => {
  const job = '20261127_nordwind_analytics';
  await page.setViewportSize({ width: 1440, height: 1000 });
  const firstTwo = async () => {
    await page.goto(`./#workspace/${job}`);
    await expect(page.locator('article.claim[data-number]').first()).toBeVisible();
    const cards = page.locator('article.claim[data-number]');
    await cards.first().focus();
    await page.keyboard.press('j');
    return cards;
  };
  // On (default): j moves to the second card.
  let cards = await firstTwo();
  await expect(cards.nth(1)).toBeFocused();
  await page.keyboard.press('?');
  await expect(page.getByRole('heading', { name: 'Keyboard shortcuts' })).toBeVisible();
  await page.keyboard.press('Escape');

  // Turn off in Settings.
  await page.goto('./#settings');
  await page.getByLabel('Turn off single-key shortcuts').check();
  await expect(page.getByText('Currently off.')).toBeVisible();

  cards = await firstTwo();
  await expect(cards.first()).toBeFocused(); // j did nothing
  await page.keyboard.press('k');
  await expect(cards.first()).toBeFocused();
  await page.keyboard.press('?');
  await expect(page.getByRole('heading', { name: 'Keyboard shortcuts' })).toBeHidden();
  // The command palette still works, and the sheet says the keys are off.
  await page.keyboard.press('ControlOrMeta+k');
  await page.getByRole('combobox', { name: 'Search actions' }).fill('shortcuts');
  await page.keyboard.press('Enter');
  await expect(page.getByText('Single-key shortcuts are turned off')).toBeVisible();
  await page.keyboard.press('Escape');

  // The choice survives a reload, and turning it back on restores J/K.
  await page.reload();
  await page.goto('./#settings');
  await expect(page.getByLabel('Turn off single-key shortcuts')).toBeChecked();
  await page.getByLabel('Turn off single-key shortcuts').uncheck();
  cards = await firstTwo();
  await expect(cards.nth(1)).toBeFocused();
});

test('theme preference applies at once and is remembered', async ({ page }) => {
  await open(page);
  await page.getByLabel('Dark', { exact: true }).check();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
  await page.reload();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
  await page.getByLabel('Follow system').check();
  await expect(page.locator('html')).not.toHaveAttribute('data-theme', /.+/);
});
