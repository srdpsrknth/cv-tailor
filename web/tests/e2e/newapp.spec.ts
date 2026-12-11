import { expect, test, type Page } from '@playwright/test';

/**
 * New application against the real /api/v2 on a synthetic store (serve.py --newapp). The
 * paid run is a scripted stub (stub_provider.py): no provider is built, no money is spent.
 * The estimate, cache check, validation and rule routes are the real ones.
 */
const POSTING = `Analytics Engineer, Nordwind Analytics GmbH (Berlin, Germany)

Nordwind runs marketing attribution for 40 retail brands. Our modelling layer is moving from
hand-written SQL jobs to a tested dbt project, and we need an engineer to own it.

What you will do
- Own our dbt project on Snowflake, including tests and CI on every merge
- Define eligible cohorts and attribution windows with the marketing science team
- Train analysts to self-serve in Looker

What you bring
- 3+ years in analytics or data engineering
- Strong SQL and dbt; experience with Snowflake
`;
const WIDTHS = [360, 900, 1440, 2560, 5120] as const;

test.describe.configure({ mode: 'serial' });

test.beforeEach(async ({ page }) => {
  // Forget a run left by an earlier test, once per page (not on each reload, which must find its run).
  await page.addInitScript(() => {
    try {
      if (sessionStorage.getItem('__fresh')) return;
      sessionStorage.setItem('__fresh', '1');
      localStorage.removeItem('cvtailor.newapp.run');
    } catch { /* storage unavailable */ }
  });
});

async function open(page: Page, width = 1440, scheme: 'light' | 'dark' = 'light'): Promise<void> {
  await page.emulateMedia({ colorScheme: scheme });
  await page.setViewportSize({ width, height: 1100 });
  await page.goto('./#new');
  await expect(page.getByRole('heading', { level: 1, name: 'New application' })).toBeVisible();
}

async function paste(page: Page, text: string): Promise<void> {
  await page.getByLabel('Job posting').fill(text);
  await expect(page.locator('#np-before .na-range')).toBeVisible();
}

const stages = (page: Page) => page.locator('.na-stages li');
const focusInfo = (page: Page) =>
  page.evaluate(() => {
    const el = document.activeElement as HTMLElement | null;
    return { group: el?.hasAttribute('data-group') ?? false, act: el?.getAttribute('data-act') ?? null, id: el?.id ?? '', tag: el?.tagName ?? '' };
  });

async function confirm(page: Page): Promise<void> {
  // A debounced re-parse or re-estimate can disable the trigger between Playwright's
  // enabled check and the click (seen on the slower macOS runner), which swallows the
  // click; click again until the group opens.
  await expect(async () => {
    await page.getByRole('button', { name: /^Draft CV and cover letter \(paid, about \$/ }).click({ timeout: 5_000 });
    await expect(page.getByRole('group', { name: 'This run is paid.' })).toBeVisible({ timeout: 2_000 });
  }).toPass({ timeout: 20_000 });
}

test('paste, estimate, confirm with the keyboard, follow the stages, and open the workspace', async ({ page }) => {
  await open(page);
  const trigger = page.getByRole('button', { name: /Draft CV and cover letter/ });
  await expect(trigger).toBeDisabled();
  await expect(page.locator('#np-blocker')).toHaveText('Paste a posting to continue.');

  await paste(page, POSTING);
  // What was read is editable.
  await expect(page.getByLabel('Role')).toHaveValue('Analytics Engineer');
  await expect(page.getByLabel('Company')).toHaveValue('Nordwind Analytics GmbH');
  await expect(page.getByLabel('Country of employment')).toHaveValue('Germany');
  await expect(page.locator('#np-before')).toContainText(/Cache: no match/);
  await expect(page.locator('#np-before')).toContainText(/cap \$2\.00|\$2\.00 cap/);
  await expect(page.locator('#np-before')).toContainText(/Prices last checked/);
  await expect(trigger).toBeEnabled();
  await expect(trigger).toHaveText(/\(paid, about \$\d+\.\d+\)$/);

  // Keyboard only from here: reach the trigger, press it; focus lands on the confirm group, not the paid button.
  await trigger.focus();
  await page.keyboard.press('Enter');
  const group = page.getByRole('group', { name: 'This run is paid.' });
  await expect(group).toBeVisible();
  expect(await focusInfo(page)).toMatchObject({ group: true });
  const text = (await group.textContent()) ?? '';
  expect(text).toContain('openrouter');
  expect(text).toMatch(/your profile \(analyst_a\)/);
  expect(text).toMatch(/Estimated \$/);
  expect(text).toMatch(/\$2\.00 cap/);

  // Esc backs out and returns focus to the trigger; nothing was started.
  await page.keyboard.press('Escape');
  await expect(group).toBeHidden();
  await expect(trigger).toBeFocused();
  await page.keyboard.press('Enter');
  expect(await focusInfo(page)).toMatchObject({ group: true });

  // Tab from the group reaches the start button, which is a separate, explicit step. The button is
  // disabled (and skipped by Tab) while an estimate refresh runs, so wait as a person would: on the
  // slower Windows runner Tab otherwise landed on Cancel.
  await expect(group.locator('[data-act="start"]')).toBeEnabled();
  await page.keyboard.press('Tab');
  expect(await focusInfo(page)).toMatchObject({ act: 'start' });
  const request = page.waitForRequest((r) => r.url().endsWith('/runs') && r.method() === 'POST');
  await page.keyboard.press('Enter');
  expect(JSON.parse((await request).postData() ?? '{}')).toMatchObject({ confirm_paid: true, work_country: 'Germany' });

  // Progress: heading focused, stages named, spend and elapsed shown, Cancel available.
  const heading = page.locator('#np-title');
  await expect(heading).toBeFocused();
  await expect(heading).toHaveText('Drafting for Nordwind Analytics GmbH');
  await expect(page.getByTestId('np-total')).toContainText(/elapsed, \$/);
  await expect(page.getByRole('button', { name: 'Cancel run' })).toBeVisible();
  await expect(stages(page).first()).toContainText('Reading the posting');

  await expect(heading).toHaveText('Draft ready for Nordwind Analytics GmbH', { timeout: 20_000 });
  await expect(heading).toBeFocused();
  const open_ = page.getByRole('link', { name: 'Open workspace' });
  await expect(open_).toHaveAttribute('href', /^#workspace\/20261129_stub_run_\d+$/);
  await expect(page.locator('.na-end')).toContainText('CV 2 pages, letter 1 page. Spent $0.1200.');
  await expect(page.locator('#np-live')).toHaveText(/Draft ready\. Spent \$0\.1200\./);
  await expect(stages(page).locator('xpath=self::*[@data-s="done"]')).toHaveCount(7);

  // The status line carries this run's cost and the month's spend, labelled by scope.
  const status = page.getByRole('region', { name: 'Status' });
  await expect(status).toContainText('This run $0.12');
  await expect(status).toContainText(/\$0\.12/);
});

test('refuses a pasted command and a short posting, with the server wording and a reason on the button', async ({ page }) => {
  await open(page);
  const box = page.getByLabel('Job posting');
  await box.fill('too short');
  await expect(page.locator('#np-posting-problem')).toContainText('too short (9 characters)');
  await expect(box).toHaveAttribute('aria-invalid', 'true');
  await expect(page.locator('#np-blocker')).toContainText('too short');
  await expect(page.getByRole('button', { name: /Draft CV/ })).toBeDisabled();

  await box.fill('python cvtailor.py generate --job-file posting.txt --profile-id analyst_a');
  await expect(page.locator('#np-posting-problem')).toContainText('starts with a CV Tailor command');
  await expect(page.getByLabel('Company')).toHaveValue('');
  await expect(page.locator('#np-before .na-range')).toHaveCount(0);

  await paste(page, POSTING);
  await expect(box).toHaveAttribute('aria-invalid', 'false');
  await expect(page.locator('#np-posting-problem')).toBeEmpty();
});

test('the work-authorization rule comes from the profile and is announced politely', async ({ page }) => {
  await open(page);
  const rule = page.locator('#np-rule');
  await expect(rule).toHaveAttribute('aria-live', 'polite');
  await expect(rule).toHaveAttribute('role', 'status');
  await paste(page, POSTING);
  await expect(rule).toContainText('Germany: a home country in your profile');
  const country = page.getByLabel('Country of employment');
  await country.fill('Netherlands');
  await expect(rule).toContainText('your profile has a rule for this country');
  await expect(rule).toContainText('EU Blue Card holder');
  await expect(rule).toContainText('Basis in your profile: Blue Card issued 2025 (synthetic).');
  await country.fill('Ireland');
  await expect(rule).toContainText('The CV carries no immigration text.');
  await expect(rule).toContainText('sponsorship and permit support');
  await country.fill('Norway');
  await expect(rule).toContainText('no special rule in your profile');
  await expect(rule).toContainText('Work permit required');
  // The country list is the profile's own first.
  const options = await page.locator('#np-countries option').evaluateAll((els) => els.map((e) => (e as HTMLOptionElement).value));
  expect(options.slice(0, 3)).toEqual(['Netherlands', 'Ireland', 'Germany']);
});

test('edited fields reach the run; layout and curated model are offered from the API', async ({ page }) => {
  await open(page);
  await paste(page, POSTING);
  await page.getByLabel('Company').fill('Nordwind Analytics');
  await page.getByLabel('Balanced page breaks').check();
  await expect(page.locator('#np-model option').first()).toContainText('Use the configured model');
  expect(await page.locator('#np-model option').count()).toBeGreaterThan(1);
  const request = page.waitForRequest((r) => r.url().endsWith('/runs') && r.method() === 'POST');
  await expect(page.locator('#np-before .na-range')).toBeVisible();
  await confirm(page);
  await page.getByRole('button', { name: 'Start paid draft' }).click();
  expect(JSON.parse((await request).postData() ?? '{}')).toMatchObject({ company: 'Nordwind Analytics', balance_cv_pages: true, confirm_paid: true });
  await expect(page.locator('#np-title')).toHaveText('Draft ready for Nordwind Analytics', { timeout: 20_000 });
});

test('cancel stops the run and says what was spent and kept', async ({ page }) => {
  await open(page);
  await paste(page, `${POSTING}\nSLOW-RUN`);
  await confirm(page);
  await page.getByRole('button', { name: 'Start paid draft' }).click();
  await expect(stages(page).locator('xpath=self::*[@data-stage="drafting_cv" and @data-s="run"]')).toBeVisible({ timeout: 10_000 });
  await page.getByRole('button', { name: 'Cancel run' }).click();
  await expect(page.getByText('Stopping before the next provider call')).toBeVisible();
  await expect(page.locator('#np-title')).toHaveText('Run cancelled', { timeout: 10_000 });
  await expect(page.locator('#np-title')).toBeFocused();
  const note = page.locator('.na-endbanner');
  // The call that was already in flight finished and was billed, so the figure is the stub's $0.12, not $0.07.
  await expect(note).toContainText('You cancelled the run. It spent $0.1200.');
  await expect(note).toContainText('The drafts made so far were kept');
  await expect(page.locator('#np-live')).toHaveText('Run cancelled. Spent $0.1200.');
  await page.getByRole('button', { name: 'Back to the posting' }).click();
  await expect(page.getByLabel('Job posting')).toHaveValue(new RegExp('SLOW-RUN'));
});

test('reattaches after a reload and after leaving the screen and coming back', async ({ page }) => {
  await open(page);
  await paste(page, `${POSTING}\nSLOW-RUN`);
  await confirm(page);
  await page.getByRole('button', { name: 'Start paid draft' }).click();
  await expect(stages(page).locator('xpath=self::*[@data-stage="drafting_cv" and @data-s="run"]')).toBeVisible({ timeout: 10_000 });

  // Navigate away and back: the run is shown again, not restarted.
  await page.goto('./#library');
  await expect(page.getByRole('heading', { level: 1, name: 'Library' })).toBeVisible();
  await page.goto('./#new');
  await expect(page.locator('#np-title')).toContainText('Drafting for');
  await expect(stages(page).locator('xpath=self::*[@data-s="done"]').first()).toBeVisible();

  // Reload: same.
  await page.reload();
  await expect(page.locator('#np-title')).toContainText(/Drafting for|Draft ready for/);
  await expect(stages(page).locator('xpath=self::*[@data-s="done"]').first()).toBeVisible();
  const runs = await page.request.get('/api/v2/profiles/analyst_a/runs');
  expect((await runs.json()).length).toBeGreaterThan(0);
  await expect(page.locator('#np-title')).toHaveText('Draft ready for Nordwind Analytics GmbH', { timeout: 30_000 });
  await expect(page.getByRole('link', { name: 'Open workspace' })).toBeVisible();

  // After the run is finished a reload still shows its result, until "Start another".
  await page.reload();
  await expect(page.locator('#np-title')).toHaveText('Draft ready for Nordwind Analytics GmbH');
  await page.getByRole('button', { name: 'Start another' }).click();
  await expect(page.getByLabel('Job posting')).toHaveValue('');
});

test('a failed run says what happened, what was spent and kept, and the next step', async ({ page }) => {
  await open(page);
  await paste(page, `${POSTING}\nFAIL-RUN`);
  await confirm(page);
  await page.getByRole('button', { name: 'Start paid draft' }).click();
  await expect(page.locator('#np-title')).toHaveText('The draft could not be finished', { timeout: 15_000 });
  const note = page.locator('.na-endbanner');
  await expect(note).toContainText('did not pass validation after 3 attempts');
  await expect(note).toContainText('It spent $0.0700.');
  await expect(note).toContainText('Nothing was saved to the Library.');
  await expect(page.locator('#np-live')).toHaveText('Run failed. Nothing was added to the library.');
  await expect(stages(page).locator('xpath=self::*[@data-s="stopped"]')).toHaveCount(1);
  await page.getByRole('button', { name: 'Back to the posting' }).click();
  await expect(page.getByLabel('Job posting')).toHaveValue(/FAIL-RUN/);
});

test('the cost cap state is its own designed state, with the drafts that were kept', async ({ page }) => {
  await open(page);
  await paste(page, `${POSTING}\nCAP-REACHED`);
  await confirm(page);
  await page.getByRole('button', { name: 'Start paid draft' }).click();
  await expect(page.locator('#np-title')).toHaveText('Stopped at the cost cap', { timeout: 15_000 });
  const note = page.locator('.na-endbanner');
  await expect(note).toContainText('The run reached the cost cap.');
  await expect(note).toContainText('of the $2.00 cap');
  await expect(note).toContainText('The drafts made so far were kept');
  await expect(page.getByRole('link', { name: 'Open the drafts' })).toHaveAttribute('href', /^#workspace\//);
  await expect(page.locator('#np-live')).toHaveText('Run stopped: the cost cap was reached.');
});

test('offline: no estimate and a retry before the run; a banner, not a lost run, during it', async ({ page }) => {
  await open(page);
  await page.getByLabel('Job posting').fill(POSTING);
  await expect(page.locator('#np-before .na-range')).toBeVisible();
  // Count the blocked estimates for the edited company: the estimate is debounced, so the test must
  // not reconnect until it has been sent and refused, or it succeeds late and the banner (and its
  // "Try again") vanishes mid-click (seen on the macOS runner).
  let refusedEstimates = 0;
  await page.route('**/api/v2/**', (route) => {
    if (route.request().url().endsWith('/new/estimate') && (route.request().postData() ?? '').includes('(edited)')) refusedEstimates += 1;
    return route.abort('connectionrefused');
  });
  await page.getByLabel('Company').fill('Nordwind Analytics GmbH (edited)');
  await expect.poll(() => refusedEstimates).toBeGreaterThan(0);
  const banner = page.locator('#np-before').getByRole('alert');
  await expect(banner).toContainText('Cannot reach the CV Tailor server');
  await expect(banner).toContainText('Nothing was sent.');
  await expect(page.getByRole('button', { name: /Draft CV/ })).toBeDisabled();
  await page.unroute('**/api/v2/**');
  await banner.getByRole('button', { name: 'Try again' }).click();
  await expect(page.locator('#np-before .na-range')).toBeVisible();
  await expect(page.getByRole('button', { name: /Draft CV/ })).toBeEnabled();
});

test('a start that never reaches the server leaves the form as it was', async ({ page }) => {
  await open(page);
  await paste(page, POSTING);
  await confirm(page);
  await page.route('**/runs', (route) => (route.request().method() === 'POST' ? route.abort('connectionrefused') : route.fallback()));
  await page.getByRole('button', { name: 'Start paid draft' }).click();
  await expect(page.locator('#np-before').getByRole('alert')).toContainText('The CV Tailor server did not answer.');
  await expect(page.getByLabel('Job posting')).toHaveValue(/Nordwind/);
  await expect(page.getByRole('button', { name: /Draft CV/ })).toBeEnabled();
});

for (const scheme of ['light', 'dark'] as const) {
  test(`no horizontal scroll from 360 to 5120 in every state (${scheme})`, async ({ page }) => {
    const sideways = () => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    for (const width of WIDTHS) {
      await open(page, width, scheme);
      expect(await sideways(), `empty form at ${width}`).toBeLessThanOrEqual(0);
      await paste(page, `${POSTING}\nSLOW-RUN`);
      await page.getByLabel('Country of employment').fill('Netherlands');
      await expect(page.locator('#np-rule')).toContainText('Blue Card');
      expect(await sideways(), `filled form at ${width}`).toBeLessThanOrEqual(0);
      await confirm(page);
      expect(await sideways(), `confirm at ${width}`).toBeLessThanOrEqual(0);
      // Nothing is hidden at 360: the trigger, the group, both of its buttons and every panel are on screen.
      await expect(page.getByRole('button', { name: 'Start paid draft' })).toBeVisible();
      await expect(page.getByRole('button', { name: 'Back to edit' })).toBeVisible();
      await expect(page.getByRole('heading', { name: 'Before you run' })).toBeVisible();
      await expect(page.getByRole('heading', { name: 'Options' })).toBeVisible();
      await page.getByRole('button', { name: 'Start paid draft' }).click();
      await expect(page.locator('.na-stages li[data-s="run"]')).toBeVisible({ timeout: 10_000 });
      expect(await sideways(), `progress at ${width}`).toBeLessThanOrEqual(0);
      await expect(page.getByRole('button', { name: 'Cancel run' })).toBeVisible();
      await expect(page.getByTestId('np-total')).toBeVisible();
      await page.getByRole('button', { name: 'Cancel run' }).click();
      await expect(page.locator('#np-title')).toHaveText('Run cancelled', { timeout: 10_000 });
      expect(await sideways(), `cancelled at ${width}`).toBeLessThanOrEqual(0);
      await page.getByRole('button', { name: 'Back to the posting' }).click();
    }
  });
}

test('wide screens use their width: three columns from 1600px, the run beside its posting from 1100px', async ({ page }) => {
  const columns = () => page.locator('.na-grid').evaluate((el) => getComputedStyle(el).gridTemplateColumns.split(' ').length);
  await open(page, 360);
  expect(await columns()).toBe(1);
  await open(page, 900);
  expect(await columns()).toBe(2);
  await open(page, 1440);
  expect(await columns()).toBe(2);
  await open(page, 2560);
  expect(await columns()).toBe(3);
  await paste(page, `${POSTING}\nSLOW-RUN`);
  await confirm(page);
  await page.getByRole('button', { name: 'Start paid draft' }).click();
  await expect(page.locator('.na-ref')).toBeVisible();
  const [a, b] = await Promise.all([page.locator('.na-runpanel').boundingBox(), page.locator('.na-ref').boundingBox()]);
  expect(b!.x).toBeGreaterThan(a!.x + a!.width - 1); // side by side
  await page.getByRole('button', { name: 'Cancel run' }).click();
  await expect(page.locator('#np-title')).toHaveText('Run cancelled', { timeout: 10_000 });
});

// --- WP12: where the posting came from, and the portal's questions --------------------------

test('a posting from Jobs keeps its URL, date and pasted portal questions in the saved application', async ({ page, request }) => {
  await page.setViewportSize({ width: 1440, height: 1100 });
  await page.goto('./#jobs');
  await page.getByLabel('Query', { exact: true }).fill('title:"analytics lead"');
  await page.getByRole('button', { name: 'Search jobs' }).click();
  await page.locator('article.jobs-card', { hasText: 'Analytics Lead' }).getByRole('button', { name: /Use this posting/ }).click();
  await expect(page).toHaveURL(/#new$/);

  // The hand-off fills the provenance fields; they stay editable.
  const url = page.getByLabel(/^Posting URL/);
  await expect(url).toHaveValue('https://jobs.lever.co/sample-board/8');
  await expect(page.getByLabel(/^Posted on/)).toHaveValue('2025-11-22');
  // R19: the board in words, with when it was added; never the raw source id.
  await expect(page.locator('#np-url-help')).toHaveText(/^From Nordwind Analytics GmbH \(Lever\), added \d{1,2} \w{3} \d{4}, \d{2}:\d{2}\.$/);

  // Portal questions are optional and pasted with the posting; the server reads them.
  await page.locator('.na-questions > summary').click();
  await page.getByLabel('Questions from the application portal').fill('Why Nordwind Analytics?\n\nWhat is your notice period?');
  await expect(page.locator('#np-questions-help')).toContainText('2 questions read');

  const trigger = page.getByRole('button', { name: /^Draft CV and cover letter \(paid, about \$/ });
  await expect(trigger).toBeEnabled();
  await trigger.click();
  const request_ = page.waitForRequest((r) => r.url().endsWith('/runs') && r.method() === 'POST');
  await page.getByRole('group', { name: 'This run is paid.' }).getByRole('button', { name: 'Start paid draft' }).click();
  const sent = JSON.parse((await request_).postData() ?? '{}');
  expect(sent.provenance).toMatchObject({ source: 'Nordwind Analytics GmbH (Lever)' });
  expect(sent.provenance.url).toContain('jobs.lever.co');
  expect(sent.provenance.transferred_at).toMatch(/\+00:00$/);
  expect(sent.portal_questions).toEqual(['Why Nordwind Analytics?', 'What is your notice period?']);
  await expect(page.locator('.na-ref')).toContainText('2 saved with the application');

  await expect(page.locator('#np-title')).toHaveText(/^Draft ready for/, { timeout: 20_000 });
  const href = (await page.getByRole('link', { name: 'Open workspace' }).getAttribute('href')) ?? '';
  const job = decodeURIComponent(href.replace('#workspace/', ''));

  // Saved with the application: the provenance, and the questions as its first answer sheet.
  const detail = await (await request.get(`/api/v2/profiles/analyst_a/applications/${job}`)).json();
  expect(detail.posting_provenance.source).toBe('Nordwind Analytics GmbH (Lever)');
  expect(detail.posting_provenance.url).toBe(sent.provenance.url);
  expect(detail.posting_provenance.posted_at.slice(0, 10)).toBe('2025-11-22');
  const sheet = await (await request.get(`/api/v2/profiles/analyst_a/applications/${job}/answers`)).json();
  expect(sheet.questions.map((q: { text: string }) => q.text)).toEqual(['Why Nordwind Analytics?', 'What is your notice period?']);
  expect(sheet.revision).toBeTruthy();

  // The workspace shows where the posting came from, as plain text (never a link).
  await page.goto(`./${href}`);
  const source = page.locator('[data-provenance]');
  await expect(source).toContainText(`Posting: ${sent.provenance.url}`);
  await expect(source).toContainText('posted 22 Nov 2025 · from Nordwind Analytics GmbH (Lever), via Jobs on');
  await expect(source.locator('a')).toHaveCount(0);
});

test('a typed posting URL must be http or https before the paid button works', async ({ page }) => {
  await open(page);
  await paste(page, POSTING);
  const url = page.getByLabel(/^Posting URL/);
  await url.fill('javascript:alert(1)');
  await url.blur();
  await expect(page.locator('#np-url-problem')).toContainText('must be a web address starting with http:// or https://');
  await expect(url).toHaveAttribute('aria-invalid', 'true');
  await expect(page.locator('#np-blocker')).toContainText('http:// or https://');
  await expect(page.getByRole('button', { name: /Draft CV and cover letter/ })).toBeDisabled();
  await url.fill('https://jobs.example.org/postings/7');
  await page.getByLabel(/^Posted on/).fill('2026-11-25');
  await expect(page.locator('#np-url-problem')).toBeEmpty();
  await expect(page.getByRole('button', { name: /^Draft CV and cover letter \(paid/ })).toBeEnabled();
});

// --- job-search WP6: paste a posting link (R20) and the full-text hand-off (R19) ---------------
// serve.py installs stub_import.py: the real importer runs against invented pages, offline.

test('a pasted posting link is read, checked and used; every field stays editable', async ({ page }) => {
  await open(page);
  await page.getByLabel(/^Paste a posting link/).fill('https://careers.example.test/jobs/greenhouse');
  await page.getByRole('button', { name: 'Read the posting' }).click();
  const preview = page.getByRole('region', { name: 'Check what was read' });
  await expect(preview).toBeVisible();
  await expect(preview).toBeFocused();
  await expect(preview).toContainText('Senior Data Analyst');
  await expect(preview).toContainText('Examplebio');
  await expect(preview).toContainText('Munich, Bavaria, Germany');
  await expect(preview).toContainText('careers.example.test (pasted link)');
  // Nothing in the form changes before "Use this posting".
  await expect(page.getByLabel('Job posting')).toHaveValue('');
  await preview.getByRole('button', { name: 'Use this posting' }).click();
  await expect(page.getByLabel('Job posting')).toBeFocused();
  await expect(page.getByLabel('Job posting')).toHaveValue(/About the role[\s\S]*- SQL and dbt/);
  await expect(page.getByLabel('Role')).toHaveValue('Senior Data Analyst');
  await expect(page.getByLabel('Company')).toHaveValue('Examplebio');
  await expect(page.getByLabel(/^Posting URL/)).toHaveValue('https://careers.example.test/jobs/greenhouse');
  await expect(page.getByLabel(/^Posted on/)).toHaveValue('2026-11-28');
  await expect(page.locator('#np-url-help')).toContainText('From careers.example.test (pasted link), added');
  await expect(page.locator('#np-posting-help')).toContainText('The full posting, read from its page.');
  await page.getByLabel('Role').fill('Lead Data Analyst');
  await expect(page.getByLabel('Role')).toHaveValue('Lead Data Analyst');
});

test('a page without structured data is read as text and says to check it', async ({ page }) => {
  await open(page);
  await page.getByLabel(/^Paste a posting link/).fill('https://careers.example.test/jobs/plain');
  await page.getByRole('button', { name: 'Read the posting' }).click();
  const preview = page.getByRole('region', { name: 'Check what was read' });
  await expect(preview).toContainText('The page’s text (check it carefully)');
  await expect(preview).toContainText('no structured job data');
  await expect(preview.getByRole('region', { name: 'Posting text that was read' })).not.toContainText('Similar jobs');
  await preview.getByRole('button', { name: 'Discard' }).click();
  await expect(page.getByLabel(/^Paste a posting link/)).toBeFocused();
  await expect(preview).toHaveCount(0);
});

for (const [link, message] of [
  ['https://blocked.example.test/jobs/1', 'This site does not allow automated reading of this page. Copy the text from the posting instead.'],
  ['https://intranet.example.test/jobs/1', 'private or local network address'],
  ['https://careers.example.test/files/posting.pdf', 'not a web page'],
  ['ftp://careers.example.test/x', 'Only http and https links'],
] as const) {
  test(`a refused link explains what to do instead: ${link}`, async ({ page }) => {
    await open(page);
    const field = page.getByLabel(/^Paste a posting link/);
    await field.fill(link);
    await field.press('Enter');
    await expect(page.locator('#np-link-problem')).toContainText(message);
    await expect(field).toHaveAttribute('aria-invalid', 'true');
    // The manual form stays ready.
    await paste(page, POSTING);
    await expect(page.getByLabel('Role')).toHaveValue('Analytics Engineer');
  });
}

test('a Jobs result with only a snippet comes over with the full posting and its board in words', async ({ page }) => {
  await page.addInitScript(() => {
    sessionStorage.setItem('cvtailor.posting-handoff', JSON.stringify({
      profile_id: 'analyst_a', job_description: 'Clinical data manager in Basel. Short text from the board only.',
      company: 'Examplepharma', role: 'Clinical Data Manager', work_country: '', description_kind: 'snippet',
      provenance: { url: 'https://careers.example.test/jobs/workday', source: 'Examplepharma (Arbeitnow)', posted_at: '2026-10-07T00:00:00+00:00', transferred_at: '2026-12-10T09:00:00+00:00' },
    }));
  });
  await open(page);
  await expect(page.getByText('The full posting was read from its page and is in the form.')).toBeVisible();
  await expect(page.getByLabel('Job posting')).toHaveValue(/Review clinical trial data in line with GCP/);
  await expect(page.getByLabel('Role')).toHaveValue('Clinical Data Manager');
  await expect(page.locator('#np-url-help')).toContainText('From Examplepharma (Arbeitnow), added 10 Dec 2026');
  await expect(page.locator('#np-posting-help')).toContainText('The full posting, read from its page.');
});

test('a Jobs result whose page refuses keeps the board text and says why', async ({ page }) => {
  await page.addInitScript(() => {
    sessionStorage.setItem('cvtailor.posting-handoff', JSON.stringify({
      profile_id: 'analyst_a', job_description: 'Data analyst for a medtech company. The board published this short text only.',
      company: 'Examplemed', role: 'Data Analyst', work_country: '', description_kind: 'snippet',
      provenance: { url: 'https://blocked.example.test/jobs/9', source: 'Examplemed (Arbeitnow)', posted_at: null, transferred_at: '2026-12-10T09:00:00+00:00' },
    }));
  });
  await open(page);
  await expect(page.getByRole('alert')).toContainText('The full posting could not be read. This site does not allow automated reading');
  await expect(page.getByLabel('Job posting')).toHaveValue(/The board published this short text only/);
  await expect(page.locator('#np-posting-help')).toContainText('Only the job board’s short text');
});

test('the posting link block fits every width in both themes', async ({ page }) => {
  for (const scheme of ['light', 'dark'] as const) {
    for (const width of [390, 1440, 2560]) {
      await open(page, width, scheme);
      await page.getByLabel(/^Paste a posting link/).fill('https://careers.example.test/jobs/greenhouse');
      await page.getByRole('button', { name: 'Read the posting' }).click();
      await expect(page.getByRole('region', { name: 'Check what was read' })).toBeVisible();
      const sideways = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      expect(sideways, `${scheme} ${width}px`).toBeLessThanOrEqual(0);
    }
  }
});
