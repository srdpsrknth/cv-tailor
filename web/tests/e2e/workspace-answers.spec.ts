import { expect, test, type APIRequestContext, type Page } from '@playwright/test';

/**
 * Portal answers (WP9) against the real /api/v2 on a synthetic store. Drafting uses the stub
 * provider in tests/e2e/server/stub_provider.py, so nothing paid can happen. Each test owns one
 * answers-only application (found by company), because the tests change the store.
 */
const PROFILE = 'analyst_a';
const WRITE = { 'X-CV-Tailor': '1' };

async function jobFor(request: APIRequestContext, company: string): Promise<string> {
  const rows = (await (await request.get(`/api/v2/profiles/${PROFILE}/applications`)).json()) as { job_id: string; company?: string }[];
  const row = rows.find((r) => r.company === company);
  if (!row) throw new Error(`no application for ${company}`);
  return row.job_id;
}

async function openAnswers(page: Page, request: APIRequestContext, company: string): Promise<string> {
  const job = await jobFor(request, company);
  await page.goto(`./#workspace/${job}`);
  await expect(page.getByTestId('answers-view')).toBeVisible();
  return job;
}

const tabs = (page: Page) => page.getByRole('tablist', { name: 'Portal questions' }).getByRole('tab');
const answer = (page: Page) => page.getByLabel(/^Answer to question/);

async function paste(page: Page, text: string): Promise<void> {
  await page.getByLabel('Paste questions from the portal').fill(text);
  await page.getByRole('button', { name: 'Add pasted questions' }).click();
  // Adding waits on the server to split the text, then selects the first new question and
  // clears this box. Until then an earlier question's answer box is on screen, and text typed
  // into it is not in the new question (seen on the slower Windows runner).
  await expect(page.getByLabel('Paste questions from the portal')).toHaveValue('');
}

test('an answers-only application opens on the portal answers', async ({ page, request }) => {
  await openAnswers(page, request, 'Marlow Stores');
  await expect(page.getByRole('tab', { name: 'Portal answers' })).toHaveAttribute('aria-selected', 'true');
  await expect(page.getByText('No questions yet. Paste the questions')).toBeVisible();
  await expect(page.getByText('Questions 0 of 12')).toBeVisible();
  await expect(page.getByText('Public company sources 0 of 8')).toBeVisible();
});

test('keyboard path: add, draft with a confirm, use the draft, edit, save', async ({ page, request }) => {
  const job = await openAnswers(page, request, 'Harbourline Logistics');

  // Add three questions in one paste, by keyboard.
  await page.getByLabel('Paste questions from the portal').focus();
  await page.keyboard.type('Why do you want to work at Harbourline?\n\nWould you relocate to Berlin?\n\nWhat are your salary expectations?');
  await page.keyboard.press('Tab');
  await page.keyboard.press('Enter');
  await expect(tabs(page)).toHaveCount(3);
  await expect(tabs(page).first()).toBeFocused();

  // Arrow keys move through the list and select.
  await page.keyboard.press('ArrowDown');
  await page.keyboard.press('ArrowDown');
  await expect(tabs(page).nth(2)).toHaveAttribute('aria-selected', 'true');
  await expect(page.locator('#ans-q-text')).toHaveValue(/salary expectations/);

  // Mark the salary question as "enter manually": it is never drafted.
  await page.getByText('Limits, notes and confirmed facts').click();
  await page.getByLabel(/Enter this one manually/).check();
  await expect(tabs(page).nth(2)).toContainText('enter manually');
  await expect(page.getByText('CV Tailor does not draft salary, availability or work-authorization answers').first()).toBeVisible();
  await expect(page.getByRole('checkbox', { name: /Enter manually, never drafted/ })).toBeDisabled();

  // A character limit on question 1.
  await page.keyboard.press('Home'); // focus is in the checkbox: use the list instead
  await tabs(page).first().click();
  await page.getByLabel('Character limit').fill('300');
  await expect(page.getByText('0 / 300')).toBeVisible();

  // The draft button shows the estimate; the first activation only opens the confirm group.
  const draftButton = page.getByRole('button', { name: /^Draft selected answers \(paid/ });
  await expect(draftButton).toBeEnabled();
  await expect(draftButton).toContainText(/about \$|price not verified/);
  await draftButton.focus();
  await page.keyboard.press('Enter');
  const group = page.getByRole('group', { name: 'Confirm paid drafting' });
  await expect(group).toBeFocused();
  await expect(group).toContainText('Nothing has been sent');
  await page.keyboard.press('Escape');
  await expect(group).toBeHidden();
  await expect(draftButton).toBeFocused();
  expect((await (await request.get(`/api/v2/profiles/${PROFILE}/applications/${job}/answers`)).json()).questions).toHaveLength(0);

  await page.keyboard.press('Enter');
  await group.getByRole('button', { name: 'Confirm and draft' }).click();
  await expect(answer(page)).toHaveValue(/Stub draft/);
  await expect(page.getByText(/Drafting cost 0\.0021 USD/)).toBeVisible();
  // Evidence for question 1, and "needs facts" for question 2.
  await expect(page.getByText('The posting').first()).toBeVisible();
  await tabs(page).nth(1).click();
  await expect(tabs(page).nth(1)).toContainText('needs facts');
  await expect(page.getByText('Where you would relocate from')).toBeVisible();

  // Type over the first answer; a second paid draft must not replace it.
  await tabs(page).first().click();
  await answer(page).fill('My own answer about Harbourline.');
  await page.getByRole('button', { name: /^Draft selected answers \(paid/ }).click();
  await page.getByRole('button', { name: 'Confirm and draft' }).click();
  await expect(page.getByRole('group', { name: /New draft for question 1/ })).toBeVisible();
  await expect(answer(page)).toHaveValue('My own answer about Harbourline.');
  await expect(tabs(page).first()).toContainText('new draft ready');
  await page.getByRole('button', { name: 'Use this draft' }).click();
  await expect(answer(page)).toHaveValue(/Stub draft/);

  // Edit, then save.
  await answer(page).press('End');
  await answer(page).pressSequentially(' Edited by me.');
  await expect(page.getByTestId('ans-state')).toHaveText('You have unsaved changes.');
  const save = page.getByRole('button', { name: 'Save answers' });
  await expect(save).toBeEnabled();
  await save.focus();
  await page.keyboard.press('Enter');
  await expect(page.getByTestId('ans-state')).toHaveText('All changes are saved.');
  await expect(save).toBeDisabled();

  // The server has it.
  const saved = await (await request.get(`/api/v2/profiles/${PROFILE}/applications/${job}/answers`)).json();
  expect(saved.questions).toHaveLength(3);
  expect(saved.questions[0].answer).toMatch(/Edited by me\.$/);
  expect(saved.questions[0].max_characters).toBe(300);
  expect(saved.questions[2].manual_only).toBe(true);
  expect(saved.revision).toBeTruthy();
});

test('copy reports success, or explains and selects the text when the browser refuses', async ({ page, request, context }) => {
  await context.grantPermissions(['clipboard-read', 'clipboard-write']);
  await openAnswers(page, request, 'Marlow Stores');
  await paste(page, 'Tell us about yourself.');
  await answer(page).fill('A short answer.');
  await page.getByRole('button', { name: 'Copy answer' }).click();
  await expect(page.getByText('Answer 1 copied.')).toBeVisible();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe('A short answer.');

  await page.evaluate(() => {
    Object.defineProperty(navigator, 'clipboard', { value: { writeText: () => Promise.reject(new Error('denied')) }, configurable: true });
    document.execCommand = () => false;
  });
  await page.getByRole('button', { name: 'Copy answer' }).click();
  await expect(page.getByText(/Copy was blocked\. The answer is selected/)).toBeVisible();
  expect(await answer(page).evaluate((el: HTMLTextAreaElement) => el.value.slice(el.selectionStart, el.selectionEnd))).toBe('A short answer.');
});

test('the counter says "over by N", marks the field invalid and speaks after typing pauses', async ({ page, request }) => {
  await openAnswers(page, request, 'Marlow Stores');
  await paste(page, 'Describe a project.');
  await page.getByText('Limits, notes and confirmed facts').click();
  await page.getByLabel('Character limit').fill('10');
  await page.getByLabel('Word limit').fill('2');
  await answer(page).fill('one two three four five');
  await expect(page.getByText('23 / 10, over by 13')).toBeVisible();
  await expect(page.getByText('5 / 2 words, over by 3')).toBeVisible();
  await expect(answer(page)).toHaveAttribute('aria-invalid', 'true');
  await expect(tabs(page).first()).toContainText('over the limit');
  await expect(page.getByRole('status').filter({ hasText: '23 / 10, over by 13' })).toHaveCount(1, { timeout: 4000 });
  await answer(page).fill('one two');
  await expect(answer(page)).toHaveAttribute('aria-invalid', 'false');
});

test('a 409 from the server blocks saving, keeps the typed text and offers it back', async ({ page, request }) => {
  const job = await openAnswers(page, request, 'Quillon Freight');
  await paste(page, 'Why Quillon?');
  await answer(page).fill('First version.');
  await page.getByRole('button', { name: 'Save answers' }).click();
  await expect(page.getByTestId('ans-state')).toHaveText('All changes are saved.');

  // Another device saves a newer revision.
  const url = `/api/v2/profiles/${PROFILE}/applications/${job}/answers`;
  const current = await (await request.get(url)).json();
  const other = await request.put(url, {
    headers: WRITE,
    data: { expected_revision: current.revision, questions: [{ id: current.questions[0].id, text: 'Why Quillon?' }], answers: { [current.questions[0].id]: 'Saved elsewhere.' }, public_sources: [] },
  });
  expect(other.ok()).toBeTruthy();

  await answer(page).fill('My newer words, typed here.');
  await page.getByRole('button', { name: 'Save answers' }).click();
  const conflict = page.getByTestId('ans-conflict');
  await expect(conflict).toBeVisible();
  await expect(conflict).toContainText('Saving is blocked');
  await expect(conflict).toContainText('changed since you opened them');
  await expect(conflict).toContainText('typed text stays in this browser');
  await expect(page.getByRole('button', { name: 'Save answers' })).toBeDisabled();
  await expect(answer(page)).toHaveValue('My newer words, typed here.');
  // Typing more does not unblock it.
  await answer(page).pressSequentially(' More.');
  await expect(page.getByRole('button', { name: 'Save answers' })).toBeDisabled();

  await conflict.getByRole('button', { name: 'Reload saved answers' }).click();
  await expect(conflict).toBeHidden();
  await expect(answer(page)).toHaveValue('Saved elsewhere.');
  const kept = page.getByTestId('ans-kept');
  await expect(kept).toContainText('kept in this browser');
  await kept.getByRole('button', { name: 'Use my kept text' }).click();
  await expect(answer(page)).toHaveValue('My newer words, typed here. More.');
  // Now it can be saved on top of the latest revision.
  await page.getByRole('button', { name: 'Save answers' }).click();
  await expect(page.getByTestId('ans-state')).toHaveText('All changes are saved.');
});

test('a sync-conflict file in the history blocks saving and says what to do', async ({ page, request }) => {
  await openAnswers(page, request, 'Sync Conflict Co');
  const conflict = page.getByTestId('ans-conflict');
  await expect(conflict).toContainText('A sync conflict copy exists');
  await expect(conflict).toContainText('source/portal_answers');
  await paste(page, 'Why us?');
  await answer(page).fill('Typed anyway.');
  await expect(page.getByRole('button', { name: 'Save answers' })).toBeDisabled();
  await expect(page.locator('#ans-save-why')).toContainText('Saving is blocked.');
});

test('unsaved text survives a reload, and never becomes the saved answer by itself', async ({ page, request }) => {
  const job = await openAnswers(page, request, 'Marlow Stores');
  await paste(page, 'What motivates you?');
  await answer(page).fill('Half-written thought');
  await page.waitForFunction(() => Object.keys(localStorage).some((k) => k.startsWith('cvtailor.answers.v1:')));
  await page.reload();
  await expect(answer(page)).toHaveValue('Half-written thought');
  await expect(page.getByTestId('ans-state')).toHaveText('You have unsaved changes.');
  const server = await (await request.get(`/api/v2/profiles/${PROFILE}/applications/${job}/answers`)).json();
  expect(server.questions.some((q: { answer: string }) => q.answer.includes('Half-written'))).toBe(false);

  // Saving clears the kept copy.
  await page.getByRole('button', { name: 'Save answers' }).click();
  await expect(page.getByTestId('ans-state')).toHaveText('All changes are saved.');
  await page.waitForFunction(() => !Object.keys(localStorage).some((k) => k.startsWith('cvtailor.answers.v1:')));
});

test('works when browser storage is blocked', async ({ page, request }) => {
  await page.addInitScript(() => {
    Object.defineProperty(window, 'localStorage', { get() { throw new DOMException('blocked', 'SecurityError'); } });
  });
  await openAnswers(page, request, 'Marlow Stores');
  await paste(page, 'Anything else?');
  await answer(page).fill('Still typing.');
  await expect(answer(page)).toHaveValue('Still typing.');
});

const WIDTHS = [360, 900, 1440, 2560, 5120] as const;

for (const scheme of ['light', 'dark'] as const) {
  test(`no horizontal scroll from 360 to 5120, and the columns follow the width (${scheme})`, async ({ page, request }) => {
    await page.emulateMedia({ colorScheme: scheme });
    const job = await jobFor(request, 'Layout Check Ltd');
    for (const width of WIDTHS) {
      await page.setViewportSize({ width, height: 1000 });
      await page.goto(`./#workspace/${job}`);
      await expect(page.getByTestId('answers-view')).toBeVisible();
      if (!(await tabs(page).count())) {
        await paste(page, `An unbroken line ${'x'.repeat(200)}\n\nWould you relocate?`);
      }
      await expect(tabs(page).first()).toBeVisible();
      await page.evaluate(() => document.fonts.ready);
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      expect(overflow, `sideways scroll at ${width}px`).toBeLessThanOrEqual(0);

      const x = await page.evaluate(() => {
        const left = (selector: string) => document.querySelector(selector)?.getBoundingClientRect().left ?? -1;
        return { list: left('.col-list'), editor: left('.col-editor'), side: left('.col-side') };
      });
      if (width < 720) expect(new Set([x.list, x.editor, x.side]).size, 'one column').toBe(1);
      else if (width < 1600) {
        expect(x.editor).toBeGreaterThan(x.list);
        expect(x.side).toBe(x.editor);
      } else {
        expect(x.editor).toBeGreaterThan(x.list);
        expect(x.side).toBeGreaterThan(x.editor);
      }
    }
  });
}

// --- WP12: every application has a CV --------------------------------------------------------

test('an answers-only application offers a first CV in a new linked application and keeps its answers', async ({ page, request }) => {
  const job = await openAnswers(page, request, 'Ferrow Analytics');
  const before = await (await request.get(`/api/v2/profiles/${PROFILE}/applications/${job}/answers`)).json();

  // The CV tab is an empty state with the paid offer; the old profile-only sheet is gone.
  await page.getByRole('tab', { name: 'CV', exact: true }).click();
  const panel = page.locator('#doc-panel-cv');
  await expect(panel.getByRole('heading', { name: 'No CV for this application yet' })).toBeVisible();
  await expect(panel.locator('.sheet, .page')).toHaveCount(0);
  await expect(page.getByText('Not measured')).toHaveCount(0);
  await page.getByRole('tab', { name: 'Cover letter' }).click();
  await expect(page.getByRole('heading', { name: 'No cover letter for this application yet' })).toBeVisible();
  await page.getByRole('button', { name: 'Go to the CV tab' }).click();
  await expect(page.getByRole('tab', { name: 'CV', exact: true })).toHaveAttribute('aria-selected', 'true');

  // The paid action sits behind the confirm group: nothing is sent before "Start paid draft".
  const trigger = panel.getByRole('button', { name: /^Draft CV and cover letter \(paid, about \$\d+\.\d\d\)$/ });
  await expect(trigger).toBeEnabled();
  await trigger.focus();
  await page.keyboard.press('Enter');
  const group = panel.getByRole('group', { name: 'This draft is paid.' });
  await expect(group).toBeFocused();
  await page.keyboard.press('Tab');
  const sent = page.waitForRequest((r) => r.url().endsWith('/draft-cv') && r.method() === 'POST');
  await page.keyboard.press('Enter');
  expect(JSON.parse((await sent).postData() ?? '{}')).toMatchObject({ confirm_paid: true });

  await expect(panel.getByRole('heading', { name: 'CV and cover letter ready' })).toBeFocused({ timeout: 20_000 });
  const href = (await panel.getByRole('link', { name: 'Open the new application' }).getAttribute('href')) ?? '';
  const fresh = decodeURIComponent(href.replace('#workspace/', ''));
  expect(fresh).not.toBe(job);

  // The new application carries the answers and the provenance; the old answer sheet is unchanged.
  const copied = await (await request.get(`/api/v2/profiles/${PROFILE}/applications/${fresh}/answers`)).json();
  expect(copied.questions.map((q: { text: string; answer: string }) => [q.text, q.answer])).toEqual(
    before.questions.map((q: { text: string; answer: string }) => [q.text, q.answer]));
  const detail = await (await request.get(`/api/v2/profiles/${PROFILE}/applications/${fresh}`)).json();
  expect(detail.posting_provenance.url).toBe('https://jobs.example.org/ferrow/analytics-engineer');
  expect(detail.links.answers_from.job_id).toBe(job);
  const after = await (await request.get(`/api/v2/profiles/${PROFILE}/applications/${job}/answers`)).json();
  expect(after).toEqual(before);

  // Reopened, the answers-only application points to the linked one instead of offering to pay again.
  await page.reload();
  await page.getByRole('tab', { name: 'CV', exact: true }).click();
  // A reload loads the detail and then the revision timeline; the Windows runner needed more than 5 s.
  await expect(panel.getByRole('link', { name: 'Open the application with the CV' })).toHaveAttribute('href', href, { timeout: 15_000 });
  await expect(panel.getByRole('button', { name: /Draft CV and cover letter/ })).toHaveCount(0);
  await page.goto(`./${href}`);
  await expect(page.getByText('Portal answers copied from')).toBeVisible();
});

test('a dropped event stream reattaches and the paid draft still finishes (no endless spinner)', async ({ page, request }) => {
  await openAnswers(page, request, 'Ashdown Analytics');
  // The first connection to the run's event stream is cut; later ones go through.
  let streams = 0;
  let statusReads = 0;
  await page.route('**/runs/*/events**', async (route) => {
    streams += 1;
    if (streams === 1) await route.abort('connectionreset');
    else await route.continue();
  });
  page.on('request', (r) => { if (/\/runs\/[0-9a-f]+$/.test(r.url()) && r.method() === 'GET') statusReads += 1; });

  await page.getByRole('tab', { name: 'CV', exact: true }).click();
  const panel = page.locator('#doc-panel-cv');
  await panel.getByRole('button', { name: /^Draft CV and cover letter \(paid/ }).click();
  await panel.getByRole('group', { name: 'This draft is paid.' }).getByRole('button', { name: 'Start paid draft' }).click();
  await expect(panel.getByRole('heading', { name: 'CV and cover letter ready' })).toBeVisible({ timeout: 20_000 });
  expect(streams).toBeGreaterThanOrEqual(2);
  expect(statusReads).toBeGreaterThanOrEqual(1); // it read the run's status before following it again
  await expect(panel.getByRole('link', { name: 'Open the new application' })).toBeVisible();
  await expect(panel.locator('[data-run-contact]')).toHaveCount(0);
});
