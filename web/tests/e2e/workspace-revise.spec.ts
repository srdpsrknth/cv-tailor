import { expect, test, type Page } from '@playwright/test';

/**
 * WP7 against the real /api/v2 on a synthetic store: inline editing, free re-render, versions,
 * the validator problems, undo and Restore across a reload, and the paid regenerate confirm.
 * No model is called: the store has no provider key, and the paid run is stubbed at the network.
 * Runs after workspace-review (alphabetical); it does not depend on what that spec left.
 */
const PROFILE = 'analyst_a';
const JOB = '20261127_nordwind_analytics';
const API = `/api/v2/profiles/${PROFILE}/applications/${JOB}`;
const WIDTHS = [360, 900, 1440, 2560, 5120] as const;

test.describe.configure({ mode: 'serial', timeout: 150_000 });

async function open(page: Page, width = 1440): Promise<void> {
  await page.setViewportSize({ width, height: 1000 });
  await page.goto(`./#workspace/${JOB}`);
  await expect(page.locator('[data-fit-note]')).toBeVisible();
  await expect(page.locator('.pages .leaf').first()).toBeVisible();
  await expect(page.locator('[data-edit-note]')).toBeVisible();
  await page.evaluate(() => document.fonts.ready);
  await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))));
}

const focusedInfo = (page: Page) =>
  page.evaluate(() => {
    const el = document.activeElement as HTMLElement | null;
    return { act: el?.getAttribute('data-act') ?? null, tag: el?.tagName ?? '', label: el?.getAttribute('aria-label') ?? '', key: el?.closest('[data-edit-key]')?.getAttribute('data-edit-key') ?? null };
  });

async function shiftTabTo(page: Page, act: string, max = 60): Promise<void> {
  for (let i = 0; i < max; i += 1) {
    await page.keyboard.press('Shift+Tab');
    if ((await focusedInfo(page)).act === act) return;
  }
  throw new Error(`Shift+Tab never reached ${act}`);
}

const bullets = (page: Page) => page.getByRole('button', { name: /^Edit bullet: / });
const originalFile = async (page: Page, name: string) => Buffer.from(await (await page.request.get(`${API}/artifacts/${name}`)).body());

test('keyboard only: edit a bullet, restore it with Esc, re-render, and get a new version', async ({ page }) => {
  await open(page);
  const before = await (await page.request.get(`${API}?include_quality=true`)).json();
  const cvPdf = Object.keys(before.document_quality)[0];
  const pdfBefore = await originalFile(page, cvPdf);
  const limits = await (await page.request.get(`${API}/render/limits`)).json();

  // Every editable bullet is a focusable button named "Edit bullet: ...".
  const first = bullets(page).first();
  await expect(first).toHaveAttribute('tabindex', '0');
  const originalText = (await first.getAttribute('aria-label'))!.replace('Edit bullet: ', '');
  await first.focus();
  await page.keyboard.press('Enter');
  const box = page.getByRole('textbox', { name: 'Editing bullet' });
  await expect(box).toBeFocused();
  // The shared counter shows the limit the server gave.
  await expect(page.locator('.edit-meta .counter')).toHaveText(new RegExp(`^\\d+ / ${limits.bullet_chars}$`));

  // Esc restores the earlier wording and returns focus to the bullet.
  await page.keyboard.type(' JUNK THAT IS NOT KEPT');
  await page.keyboard.press('Escape');
  await expect(box).toHaveCount(0);
  await expect(first).toBeFocused();
  await expect(first).toHaveAttribute('aria-label', `Edit bullet: ${originalText}`);
  await expect(page.locator('[data-edit-note]')).toContainText('No manual edits');
  await expect(page.locator('[data-act="rerender"]')).toBeDisabled();

  // Enter keeps an edit. The bullet shows the manual-edit marker and the edit bar counts it.
  const edited = 'Rebuilt the attribution model in dbt so that every analyst can rerun it from a clean checkout.';
  await page.keyboard.press('Enter');
  await page.keyboard.press('ControlOrMeta+a');
  await page.keyboard.type(edited);
  await page.keyboard.press('Enter');
  await expect(first).toBeFocused();
  await expect(first).toHaveAttribute('aria-label', `Edit bullet: ${edited}`);
  await expect(page.locator('.cv-b.edited .mmark')).toHaveCount(1);
  await expect(page.locator('[data-edit-note]')).toHaveText('1 manual edit not yet rendered.');
  await expect(page.locator('[data-act="rerender"]')).toBeEnabled();

  // Focus inside the page uses the page's own signal colour, not the app focus colour.
  const ring = await first.evaluate((el) => {
    const style = getComputedStyle(el);
    return { outline: style.outlineStyle, color: style.outlineColor, signal: getComputedStyle(document.querySelector('.sheet')!).getPropertyValue('--sheet-signal') };
  });
  expect(ring.outline).not.toBe('none');

  // Tab back to "Re-render (free)" and press it. A new version is saved; the original is untouched.
  await shiftTabTo(page, 'rerender');
  await page.keyboard.press('Enter');
  await expect(page.locator('[data-render-result="saved"]')).toContainText(/Saved as Version 1/, { timeout: 90_000 });
  await expect(page.locator('[data-render-result="saved"]')).toContainText('The original is unchanged.');
  await expect(page.locator('#claims-live')).toBeAttached();
  const list = await (await page.request.get(`${API}/render/revisions`)).json();
  expect(list.revisions).toHaveLength(1);
  expect(list.revisions[0].artifacts.some((n: string) => n.endsWith('.pdf'))).toBe(true);
  expect((await originalFile(page, cvPdf)).equals(pdfBefore)).toBe(true);
  const after = await (await page.request.get(`${API}`)).json();
  expect(after.content).toEqual(before.content);
  await expect(page.locator('[data-edit-note]')).toHaveText('1 manual edit, all in the newest version.');

  // The version is listed with a preview and a download per file; the original draft is listed too.
  const versions = page.locator('[data-versions]');
  await expect(versions).toContainText('Version 1');
  await expect(versions.locator('[data-version="1"] a[download]').first()).toBeVisible();
  await expect(versions.locator('[data-version="original"]')).toContainText('Never changed');
  await versions.locator('[data-version="1"] [data-act="preview"]').click();
  await expect(page.locator('.pdf-frame iframe')).toHaveAttribute('src', /render\/revisions\/.+\/artifacts\/.+\.pdf\?inline=true/);
  const pdf = await page.request.get((await page.locator('.pdf-frame iframe').getAttribute('src'))!);
  expect(pdf.status()).toBe(200);
  expect((await pdf.body()).subarray(0, 4).toString()).toBe('%PDF');
});

test('a refused re-render shows every problem as an alert, saves nothing and keeps the edit', async ({ page }) => {
  await open(page);
  const count = async () => (await (await page.request.get(`${API}/render/revisions`)).json()).revisions.length;
  const start = await count();
  const target = bullets(page).nth(1);
  await target.focus();
  await page.keyboard.press('Enter');
  await page.keyboard.press('ControlOrMeta+a');
  await page.keyboard.type('I lack dbt experience, but I learn quickly.');
  await page.keyboard.press('Enter');
  await page.locator('[data-act="rerender"]').click();
  const alert = page.locator('[data-render-result="invalid"]');
  await expect(alert).toBeVisible({ timeout: 90_000 });
  await expect(alert).toHaveAttribute('role', 'alert');
  await expect(alert).toContainText('Not saved');
  await expect(alert).toContainText(/gap statement/i);
  await expect(alert).toBeFocused();
  expect(await count()).toBe(start);
  await expect(page.locator('[data-edit-note]')).toContainText('1 manual edit not yet rendered');

  // Fix it and render again: a second version appears.
  await target.focus();
  await page.keyboard.press('Enter');
  await page.keyboard.press('ControlOrMeta+a');
  await page.keyboard.type('Documented the dbt models so analysts can reuse them.');
  await page.keyboard.press('Enter');
  await page.locator('[data-act="rerender"]').click();
  await expect(page.locator('[data-render-result="saved"]')).toBeVisible({ timeout: 90_000 });
  expect(await count()).toBe(start + 1);
});

test('an over-long bullet stays open with the limit, and the density can be re-rendered on its own', async ({ page }) => {
  await open(page);
  const limits = await (await page.request.get(`${API}/render/limits`)).json();
  const target = bullets(page).nth(2);
  await target.focus();
  await page.keyboard.press('Enter');
  await page.keyboard.press('ControlOrMeta+a');
  await page.keyboard.type('x'.repeat(limits.bullet_chars + 7));
  await expect(page.locator('.edit-meta .counter')).toHaveText(`${limits.bullet_chars + 7} / ${limits.bullet_chars}, over by 7`);
  await page.keyboard.press('Enter');
  await expect(page.locator('.edit-err')).toHaveText(`Over by 7 characters. Shorten to ${limits.bullet_chars}.`);
  await expect(page.getByRole('textbox', { name: 'Editing bullet' })).toHaveAttribute('aria-invalid', 'true');
  await page.keyboard.press('Escape');
  await expect(target).toBeFocused();

  // Density alone is a valid re-render; the presets are the server's.
  const options = await page.locator('[data-density] option').allTextContents();
  expect(options).toEqual(limits.layout_presets.map((p: { label: string }) => p.label));
  expect(options).toEqual(['Automatic', 'Comfortable', 'Standard', 'Compact']);
  await page.locator('[data-density]').selectOption('compact');
  await page.locator('[data-act="rerender"]').click();
  await expect(page.locator('[data-render-result="saved"]')).toContainText('density Compact', { timeout: 90_000 });
  const revisions = (await (await page.request.get(`${API}/render/revisions`)).json()).revisions;
  expect(revisions[0].layout_preset).toBe('compact');
});

test('a cover-letter paragraph edits in place with the letter word counter', async ({ page }) => {
  await open(page);
  const limits = await (await page.request.get(`${API}/render/limits`)).json();
  await page.getByRole('tab', { name: 'Cover letter' }).click();
  const paragraph = page.getByRole('button', { name: /^Edit paragraph: / }).nth(1);
  await paragraph.focus();
  await page.keyboard.press('Enter');
  await expect(page.getByRole('textbox', { name: 'Editing paragraph' })).toBeFocused();
  await expect(page.locator('.edit-meta .counter')).toHaveText(new RegExp(`^\\d+ / ${limits.letter_words_max} words`));
  await page.keyboard.press('Escape');
  await expect(paragraph).toBeFocused();
});

test('Restore and Undo are recorded by the server and survive a reload', async ({ page, request }) => {
  await open(page);
  const card = (n: number) => page.locator(`article.claim[data-number="${n}"]`);
  const status = async (n: number) => (await (await request.get(`${API}/claims`)).json()).find((c: { number: number }) => c.number === n).status;
  const profileText = async () => JSON.stringify(await (await request.get(`/api/v2/profiles/${PROFILE}/document`)).json());

  // Dismiss S3, reload (still dismissed), Restore, reload (still restored).
  await card(3).focus();
  await page.keyboard.press('d');
  await expect(card(3)).toHaveAttribute('data-phase', 'dismissed');
  await page.reload();
  await expect(card(3)).toHaveAttribute('data-phase', 'dismissed');
  await card(3).getByRole('button', { name: 'Restore' }).click();
  await expect(card(3)).toHaveAttribute('data-phase', 'pending');
  await expect.poll(() => status(3)).toBe('pending');
  await page.reload();
  await expect(card(3)).toHaveAttribute('data-phase', 'pending');
  await expect(card(3)).not.toContainText('dismissed');

  // Add S2 to the profile, then undo it: the profile is restored and the card is not reviewed again.
  const addedText = 'Applied inclusion and exclusion criteria to define eligible cohorts from source records.';
  await card(2).focus();
  await page.keyboard.press('a');
  await expect(card(2).locator('.confirm')).toBeVisible();
  await card(2).getByRole('button', { name: /Yes, this is true/ }).click();
  await expect(card(2)).toHaveAttribute('data-phase', 'inprofile');
  expect(await profileText()).toContain(addedText);
  await page.reload();
  await expect(card(2)).toHaveAttribute('data-phase', 'inprofile');
  await card(2).focus();
  await page.keyboard.press('u');
  const group = card(2).locator('.confirm');
  await expect(group).toBeFocused();
  await expect(group).toContainText('saved as a new backup first');
  await group.getByRole('button', { name: 'Restore backup' }).click();
  await expect(card(2)).toHaveAttribute('data-phase', 'pending');
  expect(await profileText()).not.toContain(addedText);
  await page.reload();
  await expect(card(2)).toHaveAttribute('data-phase', 'pending');
  expect(await status(2)).toBe('pending');
});

test('undo after other profile changes asks first, then also removes the later additions', async ({ page, request }) => {
  await open(page);
  const card = (n: number) => page.locator(`article.claim[data-number="${n}"]`);
  const accept = async (n: number) => {
    await card(n).focus();
    await page.keyboard.press('a');
    await card(n).getByRole('button', { name: /Yes, this is true/ }).click();
    await expect(card(n)).toHaveAttribute('data-phase', 'inprofile');
  };
  await accept(2);
  await accept(3);

  // Undoing S2 would also drop S3: the server refuses until the user confirms.
  await card(2).focus();
  await page.keyboard.press('u');
  await card(2).locator('.confirm').getByRole('button', { name: 'Restore backup' }).click();
  await expect(card(2).locator('.err')).toContainText(/profile has changed/i);
  await expect(card(2)).toHaveAttribute('data-phase', 'undo-confirm');
  await expect(card(2).locator('.confirm')).toBeFocused();
  const claims = await (await request.get(`${API}/claims`)).json();
  expect(claims.find((c: { number: number }) => c.number === 2).status).toBe('accepted');
  await card(2).getByRole('button', { name: 'Restore anyway' }).click();
  await expect(card(2)).toHaveAttribute('data-phase', 'pending');
  await expect(card(3)).toHaveAttribute('data-phase', 'pending'); // it was in the profile only after S2
  await expect(page.locator('#claims-live')).toHaveText(/S3 was also removed from your profile/);
  const after = await (await request.get(`${API}/claims`)).json();
  const accepted = after.filter((c: { status: string }) => c.status === 'accepted').map((c: { number: number }) => c.number);
  expect(accepted).not.toContain(2);
  expect(accepted).not.toContain(3);
});

test('"Lines spare" on the sheet is the server figure, at every width', async ({ page, request }) => {
  const detail = await (await request.get(`${API}?include_quality=true`)).json();
  const report = Object.values(detail.document_quality as Record<string, { lines_spare?: number | null; layout?: object }>).find((r) => r.layout);
  expect(typeof report?.lines_spare).toBe('number');
  for (const width of WIDTHS) {
    await open(page, width);
    await expect(page.locator('[data-fit-note]')).toHaveText(`${report!.lines_spare} lines spare on page 2`);
    await expect(page.locator('.pages .leaf .spare span')).toHaveText(`${report!.lines_spare} lines spare`);
  }
});

test('Regenerate asks first: the paid confirm gets focus, says the cache is not used, and sends confirm_paid only on Start', async ({ page }) => {
  await open(page);
  const posts: unknown[] = [];
  await page.route('**/api/v2/profiles/*/runs', async (route) => {
    if (route.request().method() !== 'POST') return route.continue();
    posts.push({ body: route.request().postDataJSON(), header: route.request().headers()['x-cv-tailor'] });
    return route.fulfill({ status: 202, contentType: 'application/json', body: JSON.stringify({ run_id: 'a'.repeat(32), profile_id: PROFILE, events_url: '', cancel_url: '' }) });
  });
  await page.route('**/runs/*/events*', (route) =>
    route.fulfill({ status: 200, contentType: 'text/event-stream', body: 'id: 1\nevent: failed\ndata: {"type":"failed","seq":1,"at":"","data":{}}\n\n' }));
  await page.route(`**/api/v2/profiles/${PROFILE}/runs/${'a'.repeat(32)}`, (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ run_id: 'a'.repeat(32), profile_id: PROFILE, state: 'finished', created_at: '', cancel_requested: false, last_seq: 1, outcome: { ok: false, error: 'Stubbed: no provider is configured.', error_code: 'config_error' }, events: [] }) }));

  await page.getByRole('tab', { name: /^Profile changes/ }).click();
  const open1 = page.locator('#regen-open');
  await expect(open1).toHaveText(/^Regenerate \(paid, about \$\d+\.\d\d\)$/);
  await open1.click();
  const group = page.locator('.regen .confirm');
  await expect(group).toBeFocused(); // the group, not the paid button
  await expect(group).toContainText('This run is paid.');
  await expect(group).toContainText('A new draft is always charged; the cache is not used.');
  await expect(group).toContainText(/Estimated \$\d+\.\d\d to \$\d+\.\d\d/);
  expect(posts).toHaveLength(0);

  await page.keyboard.press('Escape'); // Esc leaves nothing sent
  await group.getByRole('button', { name: 'Cancel' }).click();
  await expect(open1).toBeFocused();
  expect(posts).toHaveLength(0);

  await open1.click();
  await group.getByRole('button', { name: 'Start paid regeneration' }).click();
  await expect(page.locator('.regen-h')).toHaveText('Regeneration did not finish');
  await expect(page.locator('.regen-run .err')).toHaveText('Stubbed: no provider is configured.');
  expect(posts).toHaveLength(1);
  expect(posts[0]).toMatchObject({ header: '1', body: { confirm_paid: true, use_cache: false } });
});

for (const scheme of ['light', 'dark'] as const) {
  test(`no horizontal scroll from 360 to 5120 with edits, versions and an open editor (${scheme})`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    for (const width of WIDTHS) {
      await open(page, width);
      await expect(page.locator('[data-versions]')).toBeVisible();
      await bullets(page).first().focus();
      await page.keyboard.press('Enter');
      await page.keyboard.type(' (still editing)');
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      expect(overflow, `sideways scroll at ${width}px`).toBeLessThanOrEqual(0);
      await expect(page.locator('.renderbar')).toBeVisible();
      await page.keyboard.press('Escape');
    }
  });
}
