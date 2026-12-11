import { describe, expect, it, vi } from 'vitest';
import type { BoardStatusView, FunnelView, SearchValues } from '../../src/api/generated';
import { clearHandoff, HANDOFF_KEY, peekHandoff, setHandoff, stampHandoff } from '../../src/lib/handoff';
import {
  applyEvent, boardSummary, boardsNeedingAttention, emptyProgress, formFrom, funnelRows, hiddenReasons, pageLabel,
  postedLabel, progressLabel, savedSummary, signalCountLabel, toSaved, toStart, tone, useHint, validateForm,
} from '../../src/lib/jobs';

/** WP7a: the Jobs screen's pure helpers. They display what the server decided and compute no rule. */

const resolved: SearchValues = {
  query: ' dbt OR looker ', title_only: false, country: 'DE', city: '', remote_only: false, english_only: true,
  include_uncertain_locations: true, include_uncertain_eligibility: true, show_ineligible: false, seniority: ['junior'], limit: 10,
};

const board = (over: Partial<BoardStatusView>): BoardStatusView => ({
  source_id: 'lever:a', family: 'lever', family_name: 'Lever', label: 'A', state: 'ok', state_label: 'Read in full',
  group: 'ok', tone: 'ok', jobs: 3, raw_records: 3, requests: 1, complete: true, notes: [], ...over,
});

describe('form values', () => {
  it('start from the resolved server values and send every value explicitly', () => {
    const form = formFrom(resolved);
    expect(form.limit).toBe('10');
    const start = toStart(form);
    expect(start).toMatchObject({ query: 'dbt OR looker', country: 'DE', english_only: true, seniority: ['junior'], limit: 10, refresh: false });
    expect(Object.values(start).every((v) => v !== undefined && v !== null)).toBe(true);
  });
  it('checks only the page size range, against the server maximum', () => {
    const form = formFrom(resolved);
    expect(validateForm(form, 100)).toEqual({});
    for (const bad of ['0', '101', '', '2.5']) expect(validateForm({ ...form, limit: bad }, 100).limit).toMatch(/1 to 100/);
  });
  it('saves the form under a trimmed name with the list revision', () => {
    const saved = toSaved('  Analytics DE ', formFrom(resolved), 'rev1');
    expect(saved).toMatchObject({ name: 'Analytics DE', query: 'dbt OR looker', expected_revision: 'rev1', seniority: ['junior'] });
    expect(savedSummary({ query: 'dbt', filters: { country: 'DE', remote_only: true, seniority: ['junior'] } })).toBe('“dbt” · DE · remote only · junior');
    expect(savedSummary({ query: null, filters: {} })).toBe('Profile defaults');
  });
});

describe('progress from server-sent events (R7)', () => {
  it('lists every board, updates each as it reports and ends on the terminal event', () => {
    let p = emptyProgress();
    expect(progressLabel(p)).toBe('Starting the search');
    p = applyEvent(p, { type: 'start', seq: 1, at: '', data: { total: 2, boards: [{ source_id: 'lever:a', label: 'A', family_name: 'Lever' }, { source_id: 'personio:b', label: 'B', family_name: 'Personio' }] } });
    expect(p.boards.map((b) => b.status)).toEqual([null, null]);
    p = applyEvent(p, { type: 'board', seq: 2, at: '', data: { ...board({ source_id: 'personio:b', state: 'failed', group: 'failed' }), done: 1, total: 2 } });
    expect(progressLabel(p)).toBe('1 of 2 boards read');
    expect(p.boards[1].status?.state).toBe('failed');
    p = applyEvent(p, { type: 'cancelled', seq: 3, at: '', data: {} });
    expect(p.finished).toBe('cancelled');
    expect(applyEvent(emptyProgress(), { type: 'failed', seq: 1, at: '', data: { error: 'Boom.' } })).toMatchObject({ finished: 'failed', error: 'Boom.' });
  });
});

describe('results', () => {
  it('summarises boards by the server group and lists those that need attention', () => {
    const boards = [board({}), board({ source_id: 'b' }), board({ source_id: 'c', group: 'held', state: 'policy_blocked' }), board({ source_id: 'd', group: 'link', state: 'link_only' })];
    expect(boardSummary(boards)).toBe('2 read in full · 1 held by policy · 1 link only');
    expect(boardsNeedingAttention(boards).map((b) => b.source_id)).toEqual(['c']);
  });
  it('labels a page of the global ranking', () => {
    expect(pageLabel({ first: 11, last: 20, total: 57, size: 10 })).toBe('Results 11–20 of 57');
    expect(pageLabel({ first: 3, last: 3, total: 3, size: 10 })).toBe('Result 3 of 3');
    expect(pageLabel({ first: 0, last: 0, total: 0, size: 10 })).toBe('No results');
  });
  it('shows the funnel counts and only the reasons that removed something', () => {
    const funnel: FunnelView = {
      raw_records: 12, normalized: 11, parse_errors: 1, deduplicated: 10, duplicates_merged: 1, matched: 6, eligible: 3,
      check: 2, ineligible: 1, hidden: 5, ranked: 5, displayed: 5,
      exclusions: [{ reason: 'query_mismatch', label: 'Did not match the query', count: 4 }, { reason: 'not_remote', label: 'Not remote', count: 0 }, { reason: 'ineligible_hidden', label: 'Not eligible, hidden', count: 1 }],
    };
    expect(funnelRows(funnel)[1]).toEqual({ label: 'Records that could not be read', value: 1 });
    expect(hiddenReasons(funnel)).toEqual([{ label: 'Did not match the query', count: 4 }, { label: 'Not eligible, hidden', count: 1 }]);
  });
  it('counts named signals, never a score', () => {
    expect(signalCountLabel(0)).toBe('No named match signals');
    expect(signalCountLabel(2)).toBe('2 match signals');
    expect(tone('warn')).toBe('warn');
    expect(tone('purple')).toBe('neutral');
  });
  it('formats the posted date in UTC and is honest about a missing one', () => {
    expect(postedLabel('2026-11-20T00:00:00+00:00')).toBe('Posted 20 Nov 2026');
    expect(postedLabel(null)).toBe('Posted date not given');
    expect(postedLabel('not a date')).toBe('Posted date not given');
  });
});

describe('use hint', () => {
  const handoff = (work_country: string) => ({ job_description: '', company: 'c', role: 'r', work_country, provenance: {} });
  const job = (description_kind: string) => ({ title: 't', company: 'c', url: '', remote: 'unknown', description: '', description_kind });
  it('warns when the description or country is missing, or the text is a snippet', () => {
    expect(useHint({ has_description: true, handoff: handoff('DE'), job: job('full') })).toBe('');
    expect(useHint({ has_description: false, handoff: handoff(''), job: job('none') })).toMatch(/paste it.*choose it/);
    expect(useHint({ has_description: true, handoff: handoff('DE'), job: job('snippet') })).toMatch(/snippet/);
  });
  it('says New application will read the page when the result has a link (R19)', () => {
    const linked = (kind: string) => ({ ...job(kind), url: 'https://example.test/1' });
    expect(useHint({ has_description: false, handoff: handoff('DE'), job: linked('none') })).toMatch(/try to read it from the posting page/);
    expect(useHint({ has_description: true, handoff: handoff('DE'), job: linked('snippet') })).toMatch(/read the full posting/);
  });
});

describe('handoff to New application', () => {
  const base = { job_description: 'Text', company: 'Acme', role: 'Engineer', work_country: 'DE', provenance: { url: 'https://x.test', source: 'ats:lever', posted_at: null, transferred_at: null } };

  it('stamps the transfer time and the candidate', () => {
    const stamped = stampHandoff(base, 'analyst_a', new Date('2026-11-29T10:00:00.123Z'));
    expect(stamped.profile_id).toBe('analyst_a');
    expect(stamped.provenance.transferred_at).toBe('2026-11-29T10:00:00+00:00');
    expect(stamped.provenance.url).toBe('https://x.test');
  });

  it('is returned only to the candidate it was made for, and clears', () => {
    setHandoff(stampHandoff(base, 'analyst_a'));
    expect(peekHandoff('analyst_a')?.company).toBe('Acme');
    expect(peekHandoff('marketer_b')).toBeNull();
    expect(JSON.parse(sessionStorage.getItem(HANDOFF_KEY)!).profile_id).toBe('analyst_a');
    clearHandoff();
    expect(peekHandoff('analyst_a')).toBeNull();
    expect(sessionStorage.getItem(HANDOFF_KEY)).toBeNull();
  });

  it('still works when storage throws', () => {
    const spy = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('blocked'); });
    setHandoff(stampHandoff(base, 'analyst_a'));
    expect(peekHandoff('analyst_a')?.role).toBe('Engineer');
    spy.mockRestore();
    clearHandoff();
  });
});
