import { expect, test } from '@playwright/test';

/**
 * WP12 parity with the Streamlit review (docs/design/redesign/PARITY.md), against the real /api/v2:
 *  - test_claim_ai_draft_requires_a_click_then_saves_only_the_edited_entry
 *  - test_save_layout_preview_from_application
 * The AI draft is answered by the stub provider (no key, no network, no cost). Nothing here
 * accepts a suggestion, so the profile is never written.
 */
const JOB = '20261127_nordwind_analytics';
const API = `/api/v2/profiles/analyst_a/applications/${JOB}`;

test('the AI wording draft needs notes and a confirm, fills only the wording box, and records its cost', async ({ page, request }) => {
  const profileBefore = await (await request.get('/api/v2/profiles/analyst_a/document')).json();
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto(`./#workspace/${JOB}`);
  const card = page.locator('article.claim[data-number="1"]');
  await card.getByRole('button', { name: /^Edit/ }).click();
  const wording = page.locator('#sg-draft-1');
  const original = await wording.inputValue();
  await card.locator('details.ai-draft > summary').click();

  // Nothing is sent without notes, and nothing is sent before the confirm step.
  let drafts = 0;
  page.on('request', (r) => { if (r.url().endsWith('/claims/1/draft')) drafts += 1; });
  await card.getByRole('button', { name: 'Send notes and draft with AI (paid)' }).click();
  await expect(card.getByRole('alert')).toContainText('Write what you did first');
  await card.getByLabel('What you actually did (confirmed context)').fill('Defined the cohort exclusions and reviewed them with analysts');
  await card.getByRole('button', { name: 'Send notes and draft with AI (paid)' }).click();
  const group = card.getByRole('group', { name: 'This draft is paid.' });
  await expect(group).toBeFocused();
  // Esc closes only the confirm step; the editor and the notes stay.
  await page.keyboard.press('Escape');
  await expect(group).toHaveCount(0);
  await expect(wording).toHaveValue(original);
  expect(drafts).toBe(0);

  await card.getByRole('button', { name: 'Send notes and draft with AI (paid)' }).click();
  const sent = page.waitForRequest((r) => r.url().endsWith('/claims/1/draft'));
  await group.getByRole('button', { name: 'Send and draft' }).click();
  expect(JSON.parse((await sent).postData() ?? '{}')).toMatchObject({ confirm_paid: true });
  await expect(wording).toHaveValue('Defined the cohort exclusions and reviewed them with analysts, as confirmed by the candidate.');
  await expect(wording).toBeFocused();
  await expect(card.getByText(/^Reported cost: \$0\.0013\./)).toBeVisible();
  expect(drafts).toBe(1);

  // A draft is a preview: the profile is unchanged, and Cancel leaves the suggestion as it was.
  expect(await (await request.get('/api/v2/profiles/analyst_a/document')).json()).toEqual(profileBefore);
  await card.getByRole('button', { name: 'Cancel', exact: true }).click();
  const spend = await (await request.get('/api/v2/profiles/analyst_a/spend')).json();
  expect(spend.month_drafts_usd).toBeGreaterThanOrEqual(0.0013);
});

test('a balanced layout preview compares page ends and saves beside the original, which is unchanged', async ({ page, request }) => {
  const before = (await (await request.get(`${API}/artifacts`)).json()) as { name: string; size_kb: number }[];
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto(`./#workspace/${JOB}`);
  await page.getByRole('tab', { name: /^Checks/ }).click();
  const box = page.locator('#doc-panel-cv details[data-layout-preview]').first();
  await box.locator('summary').click();
  await box.getByRole('button', { name: 'Preview alternative CV layout' }).click();
  await expect(box.locator('tbody tr')).toHaveCount(2, { timeout: 60_000 });
  await expect(box.locator('tbody')).toContainText('mm');
  await box.getByRole('button', { name: 'Save preview to the application' }).click();
  await expect(box.getByRole('status')).toContainText('beside the original CV');
  const after = (await (await request.get(`${API}/artifacts`)).json()) as { name: string; size_kb: number }[];
  const original = before.find((a) => a.name.endsWith('.pdf') && !a.name.includes('balanced'));
  expect(after.find((a) => a.name === original?.name)?.size_kb).toBe(original?.size_kb);
  expect(after.length).toBe(before.length + 1);
});
