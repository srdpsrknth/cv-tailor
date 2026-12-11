import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '../../src/api/http';
import { createMockApi } from '../../src/api/mock';
import type { ApiClient } from '../../src/api/types';
import { cacheLine, capLine, freshnessLine, isFree, rangeLabel, scaleBand, triggerLabel } from '../../src/lib/estimate';
import { clearHandoff, peekHandoff, setHandoff, stampHandoff } from '../../src/lib/handoff';
import { NewAppStore } from '../../src/lib/newapp.svelte';
import { runSpend } from '../../src/lib/runspend.svelte';
import type { EstimateView } from '../../src/api/newapp';

const POSTING = 'Analytics Engineer, Nordwind Analytics GmbH (Berlin, Germany)\n\nWe need an engineer to own the dbt project and tests.';
const flush = async () => { for (let i = 0; i < 10; i += 1) await Promise.resolve(); };

function make(api: ApiClient = createMockApi()) {
  const store = new NewAppStore(api, 'analyst_a', 1, { parse: 0, estimate: 0, rule: 0 });
  return { api, store };
}
async function ready(store: NewAppStore) {
  await store.init();
  store.setText(POSTING);
  await vi.waitFor(() => expect(store.estimateStatus).toBe('ready'));
}

beforeEach(() => { vi.useRealTimers(); runSpend.clear(); });
afterEach(() => { runSpend.clear(); });

describe('the posting fields', () => {
  it('fills company, role and country from the posting until the person edits them', async () => {
    const { store } = make();
    await store.init();
    store.setText(POSTING);
    await vi.waitFor(() => expect(store.reading?.valid).toBe(true));
    expect([store.role, store.company, store.country]).toEqual(['Analytics Engineer', 'Nordwind Analytics GmbH (Berlin', 'Germany']);
    store.setField('company', 'Nordwind Analytics GmbH');
    store.setText(POSTING + ' More text.');
    await vi.waitFor(() => expect(store.reading?.characters).toBeGreaterThan(POSTING.length - 5));
    expect(store.company).toBe('Nordwind Analytics GmbH');
  });

  it('refuses a short posting and a pasted command, with the server wording, and shows no estimate', async () => {
    const { store } = make();
    await store.init();
    store.setText('too short');
    await vi.waitFor(() => expect(store.reading).not.toBeNull());
    expect(store.reading?.valid).toBe(false);
    expect(store.reading?.message).toMatch(/too short/);
    expect(store.blocker).toMatch(/too short/);
    expect(store.estimate).toBeNull();
    store.setText('python cvtailor.py generate --job-file posting.txt --profile-id analyst_a');
    await vi.waitFor(() => expect(store.reading?.message).toMatch(/command/));
    expect(store.reading?.company).toBeNull();
  });

  it('blocks the paid trigger as soon as the posting changes, not once the re-read starts', async () => {
    // With the real debounce the old estimate stayed "ready" for 350ms after an edit, so a
    // quick click could confirm against it and a later re-estimate swallowed "Start".
    const { store: live } = make();
    await ready(live);
    expect(live.blocker).toBeNull();
    live.setText(POSTING + ' More text.');
    expect(live.blocker).toBe('Working out the estimate.');
    live.openConfirm();
    expect(live.confirming).toBe(false);
    await vi.waitFor(() => expect(live.estimateStatus).toBe('ready'));
    expect(live.blocker).toBeNull();
  });

  it('reads the work rule from the API when the country changes', async () => {
    const { store } = make();
    await store.init();
    store.setCountry('Netherlands');
    await vi.waitFor(() => expect(store.rule?.kind).toBe('override'));
    expect(store.rule?.cv).toMatch(/Blue Card/);
  });
});

describe('the paid trigger', () => {
  it('is blocked, with a reason, until a valid posting has an estimate', async () => {
    const { store } = make();
    await store.init();
    expect(store.blocker).toBe('Paste a posting to continue.');
    store.openConfirm();
    expect(store.confirming).toBe(false);
    await ready(store);
    expect(store.blocker).toBeNull();
  });

  it('does not call startRun until the confirm group is open, and always sends confirm_paid: true', async () => {
    const { api, store } = make();
    const start = vi.spyOn(api, 'startRun');
    await ready(store);
    await store.startPaid();
    expect(start).not.toHaveBeenCalled(); // nothing is sent before the confirm step
    store.openConfirm();
    expect(store.confirming).toBe(true);
    await store.startPaid();
    expect(start).toHaveBeenCalledTimes(1);
    expect(start.mock.calls[0][1]).toMatchObject({ confirm_paid: true, job_description: POSTING, work_country: 'Germany', model: null, balance_cv_pages: false });
  });

  it('closes the confirm group when anything it describes changes', async () => {
    const { store } = make();
    await ready(store);
    store.openConfirm();
    store.setCountry('Ireland');
    expect(store.confirming).toBe(false);
    store.setLayout('balanced');
    expect(store.balanceCvPages).toBe(true);
  });

  it('a second start while a run is active does nothing', async () => {
    const { api, store } = make();
    const start = vi.spyOn(api, 'startRun');
    await ready(store);
    store.openConfirm();
    await store.startPaid();
    store.openConfirm();
    await store.startPaid();
    expect(start).toHaveBeenCalledTimes(1);
  });
});

describe('following a run', () => {
  it('goes from the posting through stages to done, and asks the shell to refresh the month', async () => {
    const { store } = make();
    await ready(store);
    store.openConfirm();
    const before = runSpend.version;
    await store.startPaid();
    expect(['starting', 'running']).toContain(store.run.phase);
    await vi.waitFor(() => expect(store.run.phase).toBe('done'), { timeout: 8000 });
    expect(store.run.jobId).toBe('mock_job');
    expect(store.run.spendUsd).toBeCloseTo(0.12);
    expect(runSpend.version).toBeGreaterThan(before);
    expect(runSpend.usd).toBeCloseTo(0.12);
    store.dispose();
  }, 12000);

  it('cancels, and ends cancelled with what was spent', async () => {
    const { store } = make();
    await ready(store);
    store.openConfirm();
    await store.startPaid();
    await vi.waitFor(() => expect(store.run.phase).toBe('running'), { timeout: 4000 });
    await store.cancel();
    expect(store.run.cancelRequested).toBe(true);
    await vi.waitFor(() => expect(store.run.phase).toBe('cancelled'), { timeout: 4000 });
    expect(store.run.spendUsd).toBeCloseTo(0.07);
    store.dispose();
  }, 12000);

  it('reattaches after a reload: a new store finds the stored run and replays its events', async () => {
    const api = createMockApi();
    const first = make(api).store;
    await ready(first);
    first.openConfirm();
    await first.startPaid();
    await vi.waitFor(() => expect(first.run.stages.some((r) => r.state === 'run')).toBe(true), { timeout: 4000 });
    first.dispose(); // the page goes away; the run does not
    const second = new NewAppStore(api, 'analyst_a', 2, { parse: 0, estimate: 0, rule: 0 });
    await second.init();
    expect(second.run.runId).toBe(first.run.runId);
    expect(['starting', 'running', 'done']).toContain(second.run.phase);
    await vi.waitFor(() => expect(second.run.phase).toBe('done'), { timeout: 8000 });
    second.dispose();
  }, 14000);

  it('a stored run the server no longer has becomes "lost" and is forgotten', async () => {
    localStorage.setItem('cvtailor.newapp.run', JSON.stringify({ analyst_a: 'f'.repeat(32) }));
    const { store } = make();
    await store.init();
    expect(store.run.phase).toBe('lost');
    expect(localStorage.getItem('cvtailor.newapp.run')).toBe('{}');
  });

  it('shows the designed failed and cap states', async () => {
    for (const [marker, phase] of [['FAIL-RUN', 'failed'], ['CAP-REACHED', 'capped']] as const) {
      localStorage.clear();
      const { store } = make();
      await store.init();
      store.setText(`${POSTING}\n${marker}`);
      await vi.waitFor(() => expect(store.estimateStatus).toBe('ready'));
      store.openConfirm();
      await store.startPaid();
      await vi.waitFor(() => expect(store.run.phase).toBe(phase), { timeout: 8000 });
      expect(store.run.draftsSaved).toBe(phase === 'capped');
      store.dispose();
    }
  }, 20000);

  it('follows an already-active run when a second start is refused with run_active', async () => {
    const api = createMockApi();
    const { store: a } = make(api);
    await ready(a);
    a.openConfirm();
    await a.startPaid();
    localStorage.clear();
    const b = new NewAppStore(api, 'analyst_a', 3, { parse: 0, estimate: 0, rule: 0 });
    await ready(b);
    vi.spyOn(api, 'startRun').mockRejectedValueOnce(new ApiError(409, 'run_active', 'A generation is already running'));
    b.openConfirm();
    await b.startPaid();
    expect(b.run.runId).toBe(a.run.runId);
    a.dispose();
    b.dispose();
  }, 12000);

  it('reports a failed start without leaving the screen in a running state', async () => {
    const { api, store } = make();
    await ready(store);
    vi.spyOn(api, 'startRun').mockRejectedValueOnce(new TypeError('Failed to fetch'));
    store.openConfirm();
    await store.startPaid();
    await flush();
    expect(store.run.phase).toBe('idle');
    expect(store.startError).toMatch(/did not answer/);
  });
});

describe('drafts and the candidate switch', () => {
  it('keeps the text for the same candidate across screens, and drops it when the epoch changed', async () => {
    const { store } = make();
    await store.init();
    store.setText(POSTING);
    expect(store.dirty).toBe(true);
    store.dispose();
    const back = new NewAppStore(createMockApi(), 'analyst_a', 1);
    expect(back.text).toBe(POSTING);
    back.dispose();
    const switched = new NewAppStore(createMockApi(), 'analyst_a', 2);
    expect(switched.text).toBe('');
  });
});

describe('estimate wording', () => {
  const base: EstimateView = {
    label: '', is_estimate: true,
    cost_usd: { low: 0.0028, high: 0.0785 },
    expected_cost_usd: { low: 0.0028, high: 0.0785 },
    cache: { hit: false, use_cache: true, reason: 'No stored generation matches.' },
    cap: { configured: true, usd: 2, low_exceeds: false, high_exceeds: false },
    prices: { verified_on: '2026-10-26', age_days: 34, stale: false, message: null },
    notes: [],
  };
  it('states a range and a trigger price from the server figures', () => {
    expect(rangeLabel(0.18, 0.24)).toBe('$0.18 to $0.24');
    expect(rangeLabel(0.0028, 0.0785)).toBe('$0.003 to $0.08');
    expect(rangeLabel(0, 0)).toBe('free');
    expect(triggerLabel(base)).toBe('Draft CV and cover letter (paid, about $0.04)');
  });
  it('a stored result is free and says so', () => {
    const hit = { ...base, expected_cost_usd: { low: 0, high: 0 }, cache: { hit: true, use_cache: true, reason: 'A stored, validated generation would be reused: no paid calls.' } };
    expect(isFree(hit)).toBe(true);
    expect(triggerLabel(hit)).toBe('Reuse the stored draft (free)');
    expect(cacheLine(hit)).toMatch(/^Cache: match/);
  });
  it('places the band on the cap scale and warns when the worst case reaches the cap', () => {
    const band = scaleBand({ ...base, cost_usd: { low: 0.5, high: 1 } })!;
    expect(band).toEqual({ left: 25, width: 25 });
    expect(scaleBand({ ...base, cap: { configured: false, usd: null, low_exceeds: false, high_exceeds: false } })).toBeNull();
    expect(capLine({ ...base, cap: { configured: true, usd: 2, low_exceeds: false, high_exceeds: true } })).toMatch(/worst case/);
    expect(capLine({ ...base, cap: { configured: false, usd: null, low_exceeds: false, high_exceeds: false } })).toMatch(/No cost cap/);
  });
  it('says how old the prices are, and when they are stale', () => {
    expect(freshnessLine(base)).toBe('Prices last checked 2026-10-26 (34 days ago).');
    expect(freshnessLine({ ...base, prices: { ...base.prices, stale: true } })).toMatch(/recheck/);
  });
});

describe('the hand-off from Jobs (WP11 → WP6)', () => {
  const handoff = (profileId = 'analyst_a') =>
    stampHandoff({
      job_description: POSTING, company: 'Nordwind Analytics GmbH', role: 'Analytics Engineer', work_country: 'NL',
      provenance: { source: 'arbeitnow', url: 'https://example.test/job/1' },
    }, profileId);
  beforeEach(() => clearHandoff());

  it('fills an empty form from the chosen posting, maps the code to the country name and clears the hand-off', async () => {
    setHandoff(handoff());
    const { store } = make();
    await store.init();
    expect(store.text).toBe(POSTING);
    expect([store.company, store.role, store.country]).toEqual(['Nordwind Analytics GmbH', 'Analytics Engineer', 'Netherlands']);
    expect(peekHandoff('analyst_a')).toBeNull();
    // The source's company wins over what parsing reads from the first line.
    await vi.waitFor(() => expect(store.reading?.valid).toBe(true));
    expect(store.company).toBe('Nordwind Analytics GmbH');
    await vi.waitFor(() => expect(store.rule?.kind).toBe('override'));
  });

  it('never replaces text the person already has without asking', async () => {
    const { store } = make();
    await store.init();
    store.setText('My own half-written posting text.');
    store.dispose();
    setHandoff(handoff());
    const again = new NewAppStore(createMockApi(), 'analyst_a', 1, { parse: 0, estimate: 0, rule: 0 });
    await again.init();
    expect(again.text).toBe('My own half-written posting text.');
    expect(again.pendingHandoff?.role).toBe('Analytics Engineer');
    again.dismissHandoff();
    expect(again.text).toBe('My own half-written posting text.');
    expect(peekHandoff('analyst_a')).toBeNull();
    setHandoff(handoff());
    const third = new NewAppStore(createMockApi(), 'analyst_a', 1, { parse: 0, estimate: 0, rule: 0 });
    await third.init();
    third.useHandoff();
    expect(third.text).toBe(POSTING);
    third.dispose();
  });

  it('ignores a hand-off made for another candidate', async () => {
    setHandoff(handoff('marketer_b'));
    // A new candidate epoch, so no draft from the tests above is restored.
    const store = new NewAppStore(createMockApi(), 'analyst_a', 2, { parse: 0, estimate: 0, rule: 0 });
    await store.init();
    expect(store.text).toBe('');
    expect(store.pendingHandoff).toBeNull();
  });
});

describe('the full posting for a Jobs result with only a snippet (R19)', () => {
  const SNIPPET = 'Clinical data analyst for phase III trials. Short summary from the job board, more on the page.';
  const snippetHandoff = (url: string, job_description = SNIPPET) =>
    stampHandoff({
      job_description, company: 'Examplepharma', role: 'Clinical Data Analyst', work_country: '',
      provenance: { source: 'Examplepharma (Arbeitnow)', url, posted_at: '2026-12-01T00:00:00+00:00' },
      description_kind: job_description ? 'snippet' : 'none',
    }, 'analyst_a');
  beforeEach(() => clearHandoff());

  it('reads the full posting on arrival and keeps the board’s provenance in words', async () => {
    setHandoff(snippetHandoff('https://example.test/jobs/7'));
    const store = new NewAppStore(createMockApi(), 'analyst_a', 20, { parse: 0, estimate: 0, rule: 0 });
    await store.init();
    expect(store.textOrigin).toBe('snippet');
    await vi.waitFor(() => expect(store.fullStatus).toBe('read'));
    expect(store.text).toMatch(/^Clinical Data Analyst\n\nExamplepharma runs phase II and III trials/);
    expect(store.textOrigin).toBe('full');
    expect(store.provenance).toMatchObject({ url: 'https://example.test/jobs/7', source: 'Examplepharma (Arbeitnow)', posted_at: '2026-12-01T00:00:00+00:00' });
    expect(store.provenance?.transferred_at).toBeTruthy();
    store.dispose();
  });

  it('keeps the form and says why when the site refuses, even with no text at all', async () => {
    setHandoff(snippetHandoff('https://example.test/robots/7', ''));
    const store = new NewAppStore(createMockApi(), 'analyst_a', 21, { parse: 0, estimate: 0, rule: 0 });
    await store.init();
    await vi.waitFor(() => expect(store.fullStatus).toBe('failed'));
    expect(store.fullError).toMatch(/does not allow automated reading/);
    expect(store.text).toBe('');
    expect([store.company, store.role, store.url]).toEqual(['Examplepharma', 'Clinical Data Analyst', 'https://example.test/robots/7']);
    store.dispose();
  });

  it('never overwrites an edit made while the page was being read', async () => {
    let release: () => void = () => undefined;
    const base = createMockApi();
    const api: ApiClient = { ...base, importUrl: async (p, u) => { await new Promise<void>((r) => { release = r; }); return base.importUrl(p, u); } };
    setHandoff(snippetHandoff('https://example.test/jobs/8'));
    const store = new NewAppStore(api, 'analyst_a', 22, { parse: 0, estimate: 0, rule: 0 });
    await store.init();
    expect(store.fullStatus).toBe('reading');
    store.editText(SNIPPET + ' My own note.');
    release();
    await vi.waitFor(() => expect(store.fullStatus).toBe('idle'));
    expect(store.text).toBe(SNIPPET + ' My own note.');
    expect(store.textOrigin).toBe('manual');
    store.dispose();
  });
});

describe('paste a posting link (R20)', () => {
  beforeEach(() => clearHandoff());

  it('previews what was read and changes the form only on use', async () => {
    const store = new NewAppStore(createMockApi(), 'analyst_a', 30, { parse: 0, estimate: 0, rule: 0 });
    await store.init();
    store.setText('My own text that stays until I choose otherwise.');
    store.setLink('https://careers.example.test/jobs/42');
    await store.readLink();
    expect(store.linkStatus).toBe('read');
    expect(store.linkPreview?.title).toBe('Clinical Data Analyst');
    expect(store.text).toBe('My own text that stays until I choose otherwise.');
    store.useLinkPreview();
    expect(store.text).toMatch(/^Clinical Data Analyst/);
    expect([store.role, store.company, store.country, store.postedOn]).toEqual(['Clinical Data Analyst', 'Examplepharma', 'Switzerland', '2026-12-02']);
    expect(store.provenance).toMatchObject({ url: 'https://careers.example.test/jobs/42', source: 'careers.example.test (pasted link)' });
    expect(store.textOrigin).toBe('full');
    expect(store.linkPreview).toBeNull();
    // Every field stays editable; an edit makes the text the person's own.
    store.setField('role', 'Senior Clinical Data Analyst');
    store.setText(store.text + '\nEdited.');
    expect(store.role).toBe('Senior Clinical Data Analyst');
    expect(store.textOrigin).toBe('manual');
    store.dispose();
  });

  it('shows a refusal with what to do instead and leaves the form alone', async () => {
    const store = new NewAppStore(createMockApi(), 'analyst_a', 31, { parse: 0, estimate: 0, rule: 0 });
    await store.init();
    store.setLink('https://example.test/robots/1');
    await store.readLink();
    expect(store.linkStatus).toBe('failed');
    expect(store.linkError).toMatch(/does not allow automated reading.*copy the text/i);
    expect(store.text).toBe('');
    store.setLink('https://example.test/jobs/1');
    expect(store.linkStatus).toBe('idle');
    store.dispose();
  });

  it('asks for a link before reading and can discard a preview', async () => {
    const store = new NewAppStore(createMockApi(), 'analyst_a', 32, { parse: 0, estimate: 0, rule: 0 });
    await store.init();
    await store.readLink();
    expect(store.linkError).toMatch(/Paste the link/);
    store.setLink('https://example.test/jobs/2');
    await store.readLink();
    store.discardLinkPreview();
    expect(store.linkPreview).toBeNull();
    expect(store.text).toBe('');
    store.dispose();
  });
});

describe('the full-posting read after review (R19)', () => {
  const emptyHandoff = (url: string) =>
    stampHandoff({
      job_description: '', company: 'Examplemed', role: 'Data Analyst', work_country: '',
      provenance: { source: 'Examplemed (Arbeitnow)', url }, description_kind: 'none',
    }, 'analyst_a');
  beforeEach(() => clearHandoff());

  it('keeps a box the user typed in and then cleared, even when the board text was empty', async () => {
    let release: () => void = () => undefined;
    const base = createMockApi();
    const api: ApiClient = { ...base, importUrl: async (p, u) => { await new Promise<void>((r) => { release = r; }); return base.importUrl(p, u); } };
    setHandoff(emptyHandoff('https://example.test/jobs/40'));
    const store = new NewAppStore(api, 'analyst_a', 40, { parse: 0, estimate: 0, rule: 0 });
    await store.init();
    store.editText('typed');
    store.editText('');
    release();
    await vi.waitFor(() => expect(store.fullStatus).toBe('idle'));
    expect(store.text).toBe('');
    store.dispose();
  });

  it('offers the read again after leaving the screen stopped it', async () => {
    const base = createMockApi();
    const api: ApiClient = { ...base, importUrl: () => new Promise(() => undefined) };
    setHandoff(emptyHandoff('https://example.test/jobs/41'));
    const first = new NewAppStore(api, 'analyst_a', 41, { parse: 0, estimate: 0, rule: 0 });
    await first.init();
    expect(first.fullStatus).toBe('reading');
    first.dispose();
    const again = new NewAppStore(createMockApi(), 'analyst_a', 41, { parse: 0, estimate: 0, rule: 0 });
    expect(again.fullStatus).toBe('interrupted');
    expect(again.fullSource).toBe('Examplemed (Arbeitnow)');
    await again.init();
    again.retryFullPosting();
    await vi.waitFor(() => expect(again.fullStatus).toBe('read'));
    expect(again.text).toMatch(/^Clinical Data Analyst/);
    again.dispose();
  });

  it('can try a failed read again', async () => {
    let fail = true;
    const base = createMockApi();
    const api: ApiClient = { ...base, importUrl: async (p, u) => { if (fail) throw new ApiError(422, 'import_refused', 'The site took too long to answer.'); return base.importUrl(p, u); } };
    setHandoff(emptyHandoff('https://example.test/jobs/42'));
    const store = new NewAppStore(api, 'analyst_a', 42, { parse: 0, estimate: 0, rule: 0 });
    await store.init();
    await vi.waitFor(() => expect(store.fullStatus).toBe('failed'));
    fail = false;
    store.retryFullPosting();
    await vi.waitFor(() => expect(store.fullStatus).toBe('read'));
    store.dispose();
  });
});
