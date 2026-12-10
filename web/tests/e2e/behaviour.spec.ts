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

// --- WP12: the remaining ACCEPTANCE.md items for the shell -------------------------------

test.describe('landmarks, names and palette entries (ACCEPTANCE.md)', () => {
  for (const width of [390, 1440]) {
    test(`at ${width}px: a <header> banner, one main, a status region that is not contentinfo, and visible labels inside names`, async ({ page }) => {
      await page.setViewportSize({ width, height: 900 });
      await page.goto('./?mock=single#desk');
      await expect(page.getByRole('heading', { name: 'Desk', level: 1 })).toBeVisible();
      await expect(page.getByRole('banner')).toHaveCount(1);
      expect(await page.getByRole('banner').evaluate((el) => el.tagName)).toBe('HEADER');
      await expect(page.getByRole('main')).toHaveCount(1);
      await expect(page.getByRole('contentinfo')).toHaveCount(0);
      const status = page.getByRole('region', { name: 'Status' });
      await expect(status).toHaveAttribute('aria-live', 'off');
      await expect(status).toContainText('This run $0.21');
      await expect(status).toContainText('All paid calls in November $0.82, partly estimated');

      // WCAG 2.5.3: whatever a control shows must be part of the name a voice user says.
      const problems = await page.evaluate(() => {
        const out: string[] = [];
        for (const el of document.querySelectorAll<HTMLElement>('header.top a, header.top button')) {
          const shown = el.innerText.replace(/\s+/g, ' ').trim().toLowerCase();
          const label = el.getAttribute('aria-label');
          if (!shown || label === null) continue;
          if (!label.toLowerCase().includes(shown)) out.push(`"${shown}" is not in "${label}"`);
        }
        return out;
      });
      expect(problems).toEqual([]);
      // At phone widths the palette button gives way (Ctrl K still opens it); the theme button keeps
      // its icon, and its hidden label is still in its name.
      await expect(page.getByRole('button', { name: /^Command palette, (⌘K|Ctrl K)$/ })).toHaveCount(width <= 560 ? 0 : 1);
      await expect(page.getByRole('button', { name: /^Theme: (System|Light|Dark)$/ })).toBeVisible();
    });
  }

  test('the palette has a "Go to" entry for every screen, and Settings adds "Verify key"', async ({ page }) => {
    await page.goto('./?mock=single#desk');
    await page.keyboard.press('Control+k');
    const options = page.getByRole('listbox', { name: 'Actions' }).getByRole('option');
    for (const screen of ['Desk', 'New application', 'Jobs', 'Library', 'Profile', 'Settings']) {
      await expect(options.filter({ hasText: new RegExp(`^Go to ${screen}$`) })).toHaveCount(1);
    }
    await expect(options.filter({ hasText: 'Verify key' })).toHaveCount(0); // only on Settings
    await page.getByRole('combobox', { name: 'Search actions' }).fill('settings');
    await page.keyboard.press('Enter');
    await expect(page.getByRole('heading', { name: 'Settings', level: 1 })).toBeFocused();
    await page.keyboard.press('Control+k');
    await page.getByRole('combobox', { name: 'Search actions' }).fill('verify');
    await expect(options).toHaveText(['Verify key (free)']);
    await page.keyboard.press('Enter');
    await expect(page.locator('.st-result')).toBeVisible();
  });

  test('Settings keeps local folder paths under a closed "Technical details"', async ({ page }) => {
    await page.goto('./?mock=single#settings');
    const checks = page.locator('.st-checks');
    await expect(checks).toContainText('OK: Private store');
    await expect(checks).toContainText('the private store');
    await expect(checks).not.toContainText('/home/example');
    const details = page.locator('details.st-tech');
    await expect(details).not.toHaveAttribute('open');
    await details.locator('summary').click();
    await expect(details).toContainText('/home/example/cv-store');
  });
});

// --- S2 (F4): sync conflict copies -------------------------------------------------------------

test.describe('sync conflicts (OneDrive and Syncthing copies)', () => {
  test('the Library row, the Desk and the workspace name the file and both times, and a choice settles it', async ({ page }) => {
    await page.goto('./?mock=sync-conflict#library');
    const row = page.locator('tr[data-job="20261127_nordwind_analytics"]');
    await expect(row.getByTestId('row-sync-conflict')).toHaveText('Sync conflict');
    await expect(row).toContainText('CV and cover letter content (content.json): this version changed 9 Dec 2026');
    await expect(row).toContainText('the copy from DESKTOP-AB12CD3 (content-DESKTOP-AB12CD3.json) changed 9 Dec 2026');
    await expect(row).toContainText('(newer).');

    await page.goto('./?mock=sync-conflict#desk');
    const need = page.locator('.d-needs li', { hasText: 'Sync conflict' });
    await expect(need).toContainText('Nordwind Analytics GmbH');
    await expect(need).toContainText('content-DESKTOP-AB12CD3.json');
    await need.getByRole('link', { name: /^Choose a version/ }).click();

    const notice = page.getByTestId('sync-conflicts');
    await expect(notice.getByRole('heading', { name: 'Sync conflict' })).toBeVisible();
    await expect(notice).toContainText('this version changed 9 Dec 2026');
    await expect(notice.getByRole('button', { name: /^Keep this version of content\.json/ })).toHaveText('Keep this version');
    await notice.getByRole('button', { name: /^Keep the copy from DESKTOP-AB12CD3 \(newer\)/ }).click();
    await expect(page.getByTestId('sync-resolved')).toBeFocused();
    await expect(page.getByTestId('sync-resolved')).toContainText(
      'Kept the other device’s version of content.json. The other version was moved to source/conflicts/');
    await expect(notice).toHaveCount(0);
  });

  test('the Profile shows a profile.yaml conflict and keeps the chosen version', async ({ page }) => {
    await page.goto('./?mock=sync-conflict#profile');
    const notice = page.getByTestId('sync-conflicts');
    await expect(notice).toContainText('Profile (profile.yaml): this version changed 8 Dec 2026');
    await expect(notice).toContainText('the copy from Janes-MacBook-Pro (profile-Janes-MacBook-Pro.yaml)');
    await notice.getByRole('button', { name: /^Keep this version of profile.yaml/ }).click();
    await expect(page.getByTestId('sync-resolved')).toBeFocused();
    await expect(page.getByTestId('sync-resolved')).toContainText('Kept this version of profile.yaml. The other version was moved to conflicts/');
    await expect(notice).toHaveCount(0);
  });
});
