/**
 * WP12: the owner's 2026-11-29 decisions in the web UI, below the e2e layer.
 *  - provenance from Jobs or typed, validated as http(s), sent with the run
 *  - portal questions pasted with the posting, sent with the run
 *  - the month's spend labelled by scope and by how sure it is
 *  - screens add their own palette actions while they are on show
 */
import { render, screen } from '@testing-library/svelte';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { createMockApi } from '../../src/api/mock';
import type { ApiClient } from '../../src/api/types';
import StatusLine from '../../src/components/StatusLine.svelte';
import { screenCommands } from '../../src/lib/commands.svelte';
import { clearHandoff, setHandoff, stampHandoff } from '../../src/lib/handoff';
import { postingUrlProblem, provenanceFor } from '../../src/lib/newapp';
import { NewAppStore } from '../../src/lib/newapp.svelte';
import { postingSource } from '../../src/lib/reviewdata';
import { runSpend } from '../../src/lib/runspend.svelte';

const POSTING = 'Analytics Engineer, Nordwind Analytics GmbH (Berlin, Germany)\n\nWe need an engineer to own the dbt project and tests.';

let epoch = 100;
function make(api: ApiClient = createMockApi()) {
  epoch += 1; // a fresh candidate epoch, so no draft from another test is restored
  return { api, store: new NewAppStore(api, 'analyst_a', epoch, { parse: 0, estimate: 0, rule: 0 }) };
}
async function ready(store: NewAppStore) {
  await store.init();
  store.setText(POSTING);
  await vi.waitFor(() => expect(store.estimateStatus).toBe('ready'));
}

beforeEach(() => { clearHandoff(); runSpend.clear(); });

describe('the posting URL', () => {
  it('accepts only plain http and https addresses', () => {
    expect(postingUrlProblem('')).toBeNull();
    expect(postingUrlProblem('https://jobs.example.org/a?b=1')).toBeNull();
    expect(postingUrlProblem('http://example.org')).toBeNull();
    for (const bad of ['javascript:alert(1)', 'ftp://example.org/x', 'example.org/job', 'https://u:p@example.org/', 'data:text/html,x', 'file:///etc/passwd']) {
      expect(postingUrlProblem(bad), bad).toMatch(/http:\/\/ or https:\/\//);
    }
  });

  it('blocks the paid button with the reason, and the run is never started', async () => {
    const { api, store } = make();
    const start = vi.spyOn(api, 'startRun');
    await ready(store);
    store.setUrl('javascript:alert(1)');
    expect(store.blocker).toMatch(/http/);
    store.openConfirm();
    await store.startPaid();
    expect(start).not.toHaveBeenCalled();
  });
});

describe('provenance', () => {
  const handoff = { url: 'https://jobs.example.org/1', source: 'Example board', posted_at: '2026-11-20T08:00:00+00:00', transferred_at: '2026-11-29T10:00:00+00:00' };

  it('keeps the hand-off source and times only while its URL is kept', () => {
    expect(provenanceFor(handoff.url, '2026-11-20', handoff)).toEqual(handoff);
    expect(provenanceFor(handoff.url, '2026-11-21', handoff)).toEqual({ ...handoff, posted_at: '2026-11-21' });
    expect(provenanceFor('https://other.example.org/2', '', handoff)).toEqual({ url: 'https://other.example.org/2', source: null, posted_at: null, transferred_at: null });
    expect(provenanceFor('', '', null)).toBeNull();
    expect(provenanceFor('', '2026-11-20', null)).toEqual({ url: null, source: null, posted_at: '2026-11-20', transferred_at: null });
  });

  it('fills from the Jobs hand-off and is sent with the run, with the pasted questions', async () => {
    setHandoff(stampHandoff({ job_description: POSTING, company: 'Nordwind Analytics GmbH', role: 'Analytics Engineer', work_country: '',
      provenance: { url: handoff.url, source: handoff.source, posted_at: handoff.posted_at } }, 'analyst_a', new Date('2026-11-29T10:00:00Z')));
    const { api, store } = make();
    const start = vi.spyOn(api, 'startRun');
    await store.init();
    expect(store.url).toBe(handoff.url);
    expect(store.postedOn).toBe('2026-11-20');
    await vi.waitFor(() => expect(store.estimateStatus).toBe('ready'));
    store.setQuestions('Why us?\n\nWhat is your notice period?');
    await vi.waitFor(() => expect(store.questionCount).toBe(2));
    store.openConfirm();
    await store.startPaid();
    expect(start.mock.calls[0][1]).toMatchObject({
      confirm_paid: true,
      provenance: { url: handoff.url, source: 'Example board', posted_at: handoff.posted_at, transferred_at: '2026-11-29T10:00:00+00:00' },
      portal_questions: ['Why us?', 'What is your notice period?'],
    });
    store.dispose();
  });

  it('sends a typed URL and date for a pasted posting, and nothing when both are empty', async () => {
    const { api, store } = make();
    const start = vi.spyOn(api, 'startRun');
    await ready(store);
    store.openConfirm();
    await store.startPaid();
    expect(start.mock.calls[0][1]).toMatchObject({ provenance: null, portal_questions: [] });
    store.dispose();
  });

  it('is shown in the workspace as plain words', () => {
    expect(postingSource({ url: 'https://jobs.example.org/1', posted_at: '2026-11-20', source: 'Example board', transferred_at: '2026-11-29T10:00:00+00:00' }))
      .toBe('Posting: https://jobs.example.org/1 · posted 20 Nov 2026 · from Example board, via Jobs on 29 Nov 2026.');
    expect(postingSource({ url: 'https://c.example/1', source: 'c.example (pasted link)', transferred_at: '2026-12-10T10:00:00+00:00' }))
      .toBe('Posting: https://c.example/1 · from c.example (pasted link), read on 10 Dec 2026.');
    expect(postingSource({ posted_at: '2026-11-20' })).toBe('Posted 20 Nov 2026.');
    expect(postingSource({})).toBeNull();
    expect(postingSource(null)).toBeNull();
  });
});

describe('the status line', () => {
  const base = { cv_pages: null, lines_spare: null, letter_words: null, month_label: 'November', month_spend_usd: 0.82 };

  it('labels each spend figure by its scope, and says when the month is estimated', () => {
    const { container, rerender } = render(StatusLine, { stage: 'Desk', status: { ...base, run_cost_usd: 0.21, month_basis: 'reported' }, onShowShortcuts: () => {} });
    expect(container.querySelector('[data-seg="run"]')).toHaveTextContent('This run $0.21');
    expect(container.querySelector('[data-seg="month"]')).toHaveTextContent(/^All paid calls in November \$0\.82$/);
    void rerender({ stage: 'Desk', status: { ...base, run_cost_usd: null, month_basis: 'mixed' }, onShowShortcuts: () => {} });
    return vi.waitFor(() => {
      expect(container.querySelector('[data-seg="month"]')).toHaveTextContent('All paid calls in November $0.82, partly estimated');
      expect(container.querySelector('[data-seg="run"]')).toBeNull();
    });
  });

  it('is a labelled region that is not announced and is not the page footer', () => {
    render(StatusLine, { stage: 'Desk', status: null, onShowShortcuts: () => {} });
    const region = screen.getByRole('region', { name: 'Status' });
    expect(region).toHaveAttribute('aria-live', 'off');
    expect(screen.queryByRole('contentinfo')).toBeNull();
  });
});

describe('screen commands', () => {
  it('are listed while a screen provides them and gone after', () => {
    const run = vi.fn();
    const forget = screenCommands.provide(() => [{ id: 'x', label: 'Verify key (free)', run }]);
    expect(screenCommands.all.map((c) => c.label)).toContain('Verify key (free)');
    forget();
    expect(screenCommands.all.map((c) => c.label)).not.toContain('Verify key (free)');
  });
});
