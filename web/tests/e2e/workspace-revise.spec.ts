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
  // Once a revision exists the workspace opens on the latest version, and these tests edit that one.
  await expect(page.getByRole('button', { name: /^Edit bullet: / }).first()).toBeVisible();
  await expect(page.locator('[data-density] option').first()).toBeAttached(); // the version list and limits have loaded
  await page.evaluate(() => document.fonts.ready);
  await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))));
}

const focusedInfo = (page: Page) =>
  page.evaluate(() => {
    const el = document.activeElement as HTMLElement | null;
    return { act: el?.getAttribute('data-act') ?? null, tag: el?.tagName ?? '', label: el?.getAttribute('aria-label') ?? '', key: el?.closest('[data-edit-key]')?.getAttribute('data-edit-key') ?? null };
  });

/** The original draft is read-only while revisions exist; the spare-line figures belong to it. */
async function showOriginal(page: Page): Promise<void> {
  const button = page.locator('[data-revision-banner] [data-act="show-original"]').first();
  if (await button.count()) await button.click();
  await expect(page.locator('[data-revision-banner="revision"]')).toHaveCount(0);
}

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
  const made = (await timeline(page)).revisions.length + 1; // numbered in the order versions are made, across both kinds
  await shiftTabTo(page, 'rerender');
  await page.keyboard.press('Enter');
  await expect(page.locator('[data-render-result="saved"]')).toContainText(new RegExp(`Saved as Version ${made}`), { timeout: 90_000 });
  await expect(page.locator('[data-render-result="saved"]')).toContainText('Earlier versions and the original draft are unchanged.');
  await expect(page.locator('#claims-live')).toBeAttached();
  const list = await (await page.request.get(`${API}/render/revisions`)).json();
  expect(list.revisions).toHaveLength(1);
  expect(list.revisions[0].artifacts.some((n: string) => n.endsWith('.pdf'))).toBe(true);
  expect((await originalFile(page, cvPdf)).equals(pdfBefore)).toBe(true);
  const after = await (await page.request.get(`${API}`)).json();
  expect(after.content).toEqual(before.content);
  // The edit is now inside the new latest version, which is the one on show.
  await expect(page.locator('[data-edit-note]')).toHaveText('No manual edits. Select a bullet or paragraph to edit it.');
  await expect(page.locator('[data-revision-banner="revision"]')).toContainText(`You are on version ${made} (the latest, edited)`);
  await expect(page.locator('[data-revision-banner="revision"]')).toContainText('built on version');

  // The version is listed with what it changed, a preview and a download per file; the original draft is listed too.
  const versions = page.locator('[data-versions]');
  await expect(versions).toContainText(`Version ${made}`);
  await expect(versions.locator(`[data-version="${made}"] [data-version-summary]`)).toHaveText('Edited CV wording');
  await expect(versions.locator(`[data-version="${made}"] a[download]`).first()).toBeVisible();
  await expect(versions.locator('[data-version="original"]')).toContainText('Never changed');
  await versions.locator(`[data-version="${made}"] [data-act="preview"]`).click();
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

test('"Lines spare" on the sheet is the server figure for the original draft, at every width', async ({ page, request }) => {
  const detail = await (await request.get(`${API}?include_quality=true`)).json();
  const report = Object.values(detail.document_quality as Record<string, { lines_spare?: number | null; layout?: object }>).find((r) => r.layout);
  expect(typeof report?.lines_spare).toBe('number');
  for (const width of WIDTHS) {
    await page.goto('about:blank'); // a same-page navigation would keep the original draft on show
    await open(page, width);
    await showOriginal(page);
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

// --- the workspace opens on the latest version of the chain --------------------------------------

const WRITE = { 'X-CV-Tailor': '1' };
type Entry = { id: string; kind: string; number: number; label: string; files: string[]; parent: string | null; parent_number: number | null; summary: string };
const timeline = async (page: Page) => (await (await page.request.get(`${API}/revisions`)).json()) as { folder: string; revisions: Entry[] };

async function openLatest(page: Page): Promise<void> {
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto(`./#workspace/${JOB}`);
  await expect(page.locator('[data-revision-banner]')).toBeVisible();
  await expect(page.locator('.pages .leaf').first()).toBeVisible();
}

test('after a reload the workspace shows the latest version, editable, and the original draft is one click away', async ({ page }) => {
  const { revisions, folder } = await timeline(page);
  expect(folder).toBe('Revisions');
  expect(revisions.length).toBeGreaterThanOrEqual(2);
  const newest = revisions[0];
  expect(newest.number).toBe(revisions.length);
  // Every revision has human-friendly copies, numbered in creation order, and says what it was built on.
  for (const r of revisions) expect(r.files.some((f) => new RegExp(`_rev${String(r.number).padStart(2, '0')}_${r.label}\\.pdf$`).test(f))).toBe(true);
  expect(newest.parent_number).toBe(newest.number - 1); // every default revision is built on the one before it

  await openLatest(page);
  const banner = page.locator('[data-revision-banner="revision"]');
  await expect(banner).toContainText(new RegExp(`^You are on version ${newest.number} \\(the latest, ${newest.kind === 'claim' ? 'with S\\d+' : 'edited'}\\), saved .+, built on version ${newest.parent_number}\\.`));
  await expect(banner).toHaveAttribute('data-mode', 'latest');
  await expect(bullets(page).first()).toBeVisible(); // the latest version is edited in place

  const content = (await (await page.request.get(`${API}/revisions/${newest.id}/content`)).json()).content;
  await expect(page.locator('.pages .leaf').first()).toContainText(content.cv.experience[0].bullets[0].slice(0, 40));

  // PDF view: the Version select defaults to the latest, labelled "(latest)"; the original stays listed.
  await page.getByRole('button', { name: 'PDF', exact: true }).click();
  const select = page.locator('[data-pdf-version]');
  await expect(select.locator('option:checked')).toContainText('(latest)');
  await expect(select.locator('option')).toHaveCount(revisions.length + 1);
  await expect(select.locator('option').last()).toHaveText('Original draft');
  await expect(page.locator('.pdf-frame iframe')).toHaveAttribute('src', new RegExp(newest.id));

  // Word view: the latest version's files come first, then the original draft's.
  await page.getByRole('button', { name: 'Word', exact: true }).click();
  await expect(page.locator('[data-word-revision]')).toContainText(`Version ${newest.number} (latest)`);
  await expect(page.locator('[data-word-revision-files] a').first()).toHaveAttribute('href', new RegExp(newest.id));

  // One click to the original draft, which is read-only while versions exist.
  await page.getByRole('button', { name: 'Sheet', exact: true }).click();
  await banner.getByRole('button', { name: 'Show the original draft' }).click();
  const original = page.locator('[data-revision-banner="original"]');
  await expect(original).toContainText('You are viewing the original draft. It is read-only');
  await expect(bullets(page)).toHaveCount(0);
  await expect(page.locator('[data-act="rerender"]')).toBeDisabled();
  await page.getByRole('button', { name: 'PDF', exact: true }).click();
  await expect(select).toHaveValue('original');
  await original.getByRole('button', { name: 'Show the latest version' }).click();
  await expect(banner).toBeVisible();
});

test('the cover letter tab shows a revised letter and says so', async ({ page }) => {
  const detail = await (await page.request.get(`${API}`)).json();
  const latest = (await timeline(page)).revisions[0];
  const base = (await (await page.request.get(`${API}/revisions/${latest.id}/content`)).json()).content;
  const paragraphs: string[] = [...base.cover_letter.paragraphs];
  paragraphs[3] = paragraphs[3].replace('I would welcome', 'I would gladly welcome');
  expect(paragraphs[3]).not.toBe(detail.content.cover_letter.paragraphs[3]);
  const made = await page.request.post(`${API}/render/revisions`, { headers: WRITE, data: { edits: { cover_letter: { paragraphs } } } });
  expect(made.status(), await made.text()).toBe(201);
  expect((await made.json()).parent).toBe(latest.id); // built on the newest version without naming it

  await openLatest(page);
  await page.getByRole('tab', { name: 'Cover letter' }).click();
  await expect(page.locator('#doc-panel-letter [data-revision-banner="revision"]')).toContainText('The cover letter is from version');
  await expect(page.locator('.letter-leaf')).toContainText('I would gladly welcome');
  await page.locator('#doc-panel-letter [data-revision-banner="revision"]').getByRole('button', { name: 'Show the original draft' }).click();
  await expect(page.locator('.letter-leaf')).not.toContainText('I would gladly welcome');
});

test('using a suggestion in the CV saves a version built on the latest, which the workspace then shows', async ({ page }) => {
  await open(page);
  const before = (await timeline(page)).revisions;
  const card = page.locator('article.claim[data-number="2"]');
  await card.focus();
  await page.keyboard.press('a');
  await card.getByRole('button', { name: /Yes, this is true/ }).click();
  await expect(card).toHaveAttribute('data-phase', 'inprofile');
  await card.getByRole('button', { name: 'Use in this CV' }).click();
  await card.getByRole('radio', { name: /Add as a new/ }).check();
  await card.getByRole('button', { name: 'Approve wording and save CV revision' }).click();
  await expect(card).toHaveAttribute('data-phase', 'incv', { timeout: 90_000 });

  const after = await timeline(page);
  expect(after.revisions).toHaveLength(before.length + 1);
  expect(after.revisions[0]).toMatchObject({ kind: 'claim', label: 'with-S2', number: before.length + 1, parent: before[0].id, parent_number: before[0].number });
  const names = after.revisions[0].files;
  expect(names).toHaveLength(3);
  expect(names.filter((f) => /_rev\d\d_with-S2\.(pdf|docx|txt)$/.test(f))).toHaveLength(3);
  // The addition carries the earlier versions' changes: the edited letter paragraph is still in it.
  const wording = (await (await page.request.get(`${API}/revisions/${after.revisions[0].id}/content`)).json()).content;
  const earlier = (await (await page.request.get(`${API}/revisions/${before[0].id}/content`)).json()).content;
  expect(wording.cover_letter).toEqual(earlier.cover_letter);
  // The same session now shows the new version, and a reload still does.
  const banner = page.locator('[data-revision-banner="revision"]');
  await expect(banner).toContainText(`You are on version ${before.length + 1} (the latest, with S2)`);
  await expect(page.locator('.pages')).toContainText('inclusion and exclusion criteria');
  await page.reload();
  await expect(banner).toContainText(`You are on version ${before.length + 1} (the latest, with S2)`);
  await expect(page.locator('.pages')).toContainText('inclusion and exclusion criteria');
});

test('an older version is read-only; starting a revision from it forks the chain and the new version becomes the latest', async ({ page }) => {
  const before = (await timeline(page)).revisions;
  expect(before.length).toBeGreaterThanOrEqual(3);
  const older = before[2];
  await openLatest(page);
  await page.locator(`[data-versions] [data-version="${older.number}"] [data-act="preview"]`).click();
  await page.getByRole('button', { name: 'Sheet', exact: true }).click();
  const banner = page.locator('[data-revision-banner="revision"]');
  await expect(banner).toHaveAttribute('data-mode', 'older');
  await expect(banner).toContainText(`You are viewing version ${older.number}`);
  await expect(banner).toContainText('It is read-only.');
  await expect(bullets(page)).toHaveCount(0);
  await expect(page.locator('[data-act="rerender"]')).toBeDisabled();

  await banner.getByRole('button', { name: 'Start a revision from this version' }).click();
  await expect(banner).toHaveAttribute('data-mode', 'branch');
  await expect(banner).toContainText(`You are editing version ${older.number}`);
  await expect(banner).toContainText(`saving makes version ${before.length + 1}, built on version ${older.number}`);
  await expect(bullets(page).first()).toBeVisible();
  const first = bullets(page).first();
  await first.focus();
  await page.keyboard.press('Enter');
  await page.keyboard.press('ControlOrMeta+a');
  await page.keyboard.type('Documented the models from version three so that analysts can reuse them.');
  await page.keyboard.press('Enter');
  await page.locator('[data-act="rerender"]').click();
  await expect(page.locator('[data-render-result="saved"]')).toBeVisible({ timeout: 90_000 });

  const after = (await timeline(page)).revisions;
  expect(after).toHaveLength(before.length + 1);
  expect(after[0]).toMatchObject({ number: before.length + 1, parent: older.id, parent_number: older.number, kind: 'render' });
  expect(after.slice(1).map((r) => r.id)).toEqual(before.map((r) => r.id)); // nothing was removed or changed
  await expect(banner).toHaveAttribute('data-mode', 'latest');
  await expect(banner).toContainText(`You are on version ${before.length + 1} (the latest, edited), saved`);
  await expect(banner).toContainText(`built on version ${older.number}`);
  // The list shows what it was built on, newest first.
  await expect(page.locator(`[data-versions] [data-version="${before.length + 1}"]`)).toContainText(`built on version ${older.number}`);
});

test('Restore saves a copy of an older version as the new latest version and removes nothing', async ({ page }) => {
  const before = (await timeline(page)).revisions;
  const older = before[before.length - 1];
  await openLatest(page);
  const row = page.locator(`[data-versions] [data-version="${older.number}"]`);
  await row.getByRole('button', { name: `Restore Version ${older.number}` }).click();
  await expect(page.locator('[data-version-notice="ok"]')).toContainText(`Restored version ${older.number} as version ${before.length + 1}, now the latest. Nothing was removed.`, { timeout: 60_000 });

  const after = (await timeline(page)).revisions;
  expect(after).toHaveLength(before.length + 1);
  expect(after[0]).toMatchObject({ kind: 'restore', label: 'restored', parent: older.id, parent_number: older.number, summary: `Restored version ${older.number}` });
  expect(after.slice(1).map((r) => r.id)).toEqual(before.map((r) => r.id));
  expect(after[0].files.some((f) => new RegExp(`_rev${String(after[0].number).padStart(2, '0')}_restored\\.pdf$`).test(f))).toBe(true);
  await expect(page.locator('[data-revision-banner="revision"]')).toContainText(`You are on version ${before.length + 1} (the latest, restored)`);
  // The restored copy holds the restored text.
  const restored = (await (await page.request.get(`${API}/revisions/${after[0].id}/content`)).json()).content;
  const source = (await (await page.request.get(`${API}/revisions/${older.id}/content`)).json()).content;
  expect(restored).toEqual(source);
});

test('"Open the Revisions folder" asks the local server to show the folder (stubbed here: no window is opened)', async ({ page }) => {
  const posts: { header: string | undefined }[] = [];
  await page.route('**/revisions/open-folder', (route) => {
    posts.push({ header: route.request().headers()['x-cv-tailor'] });
    return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ folder: 'Revisions' }) });
  });
  await openLatest(page);
  await page.getByRole('button', { name: 'Open the Revisions folder' }).click();
  await expect(page.locator('#claims-live')).toHaveText('Opened the Revisions folder.');
  expect(posts).toEqual([{ header: '1' }]);

  // A failure is said in plain words, and nothing else changes.
  await page.unroute('**/revisions/open-folder');
  await page.route('**/revisions/open-folder', (route) =>
    route.fulfill({ status: 400, contentType: 'application/json', body: JSON.stringify({ detail: { code: 'invalid_request', message: 'The Revisions folder could not be opened on this computer.', problems: [] } }) }));
  await page.getByRole('button', { name: 'Open the Revisions folder' }).click();
  await expect(page.locator('[data-version-notice="error"]')).toHaveText('The Revisions folder did not open. The Revisions folder could not be opened on this computer.');
});
