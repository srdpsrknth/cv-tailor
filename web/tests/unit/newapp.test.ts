import { describe, expect, it } from 'vitest';
import type { RunEvent } from '../../src/api/newapp';
import { announce, clock, elapsedSeconds, initialRun, isActive, isTerminal, reduceRun, visibleStages, type RunAction, type RunState } from '../../src/lib/newapp';

const VOCAB: [string, string][] = [
  ['reading_posting', 'Reading the posting'],
  ['drafting_cv', 'Drafting CV'],
  ['drafting_cover_letter', 'Drafting cover letter'],
  ['shortening', 'Shortening CV'],
  ['saving', 'Saving the application'],
];
const T0 = Date.parse('2026-11-29T10:00:00.000Z');
const at = (s: number) => new Date(T0 + s * 1000).toISOString();
let seq = 0;
const ev = (type: string, secs: number, extra: Partial<RunEvent> = {}): RunEvent => ({ type, seq: ++seq, at: at(secs), data: {}, ...extra });
const stage = (id: string, secs: number, extra: Partial<RunEvent> = {}) => ev('stage', secs, { stage: id, label: id, ...extra });
const spend = (usd: number, cap = 2) => ({ usd, calls: 1, source: 'reported', is_estimate: false, label: `$${usd} reported`, cap_usd: cap });

function play(actions: RunAction[], from: RunState = initialRun(VOCAB)): RunState {
  return actions.reduce(reduceRun, from);
}
const events = (...list: RunEvent[]): RunAction[] => list.map((event) => ({ type: 'event', event }));
const begin: RunAction[] = [{ type: 'starting' }, { type: 'begin', runId: 'r1' }];

describe('run state machine', () => {
  it('starts idle with every expected stage waiting, and hides conditional ones', () => {
    const s = initialRun(VOCAB);
    expect(s.phase).toBe('idle');
    expect(s.stages.every((r) => r.state === 'wait')).toBe(true);
    expect(visibleStages(s).map((r) => r.id)).not.toContain('shortening');
  });

  it('moves starting → running on the first event and marks the previous stage done', () => {
    seq = 0;
    const s = play([...begin, ...events(stage('reading_posting', 0), stage('drafting_cv', 2.5))]);
    expect(s.phase).toBe('running');
    expect(isActive(s.phase)).toBe(true);
    const byId = Object.fromEntries(s.stages.map((r) => [r.id, r]));
    expect(byId.reading_posting).toMatchObject({ state: 'done', seconds: 2.5 });
    expect(byId.drafting_cv.state).toBe('run');
  });

  it('keeps one running row when a stage repeats and records its attempt', () => {
    seq = 0;
    const s = play([...begin, ...events(stage('drafting_cv', 0, { attempt: 1, max_attempts: 3 }), stage('drafting_cv', 4, { attempt: 2, max_attempts: 3 }))]);
    const row = s.stages.find((r) => r.id === 'drafting_cv')!;
    expect(row).toMatchObject({ state: 'run', attempt: 2, max: 3 });
    expect(announce(s)).toBe('Drafting CV, attempt 2 of 3.');
  });

  it('sums the time of a stage entered twice', () => {
    seq = 0;
    const s = play([...begin, ...events(stage('drafting_cv', 0), stage('drafting_cover_letter', 3), stage('drafting_cv', 5), stage('saving', 6))]);
    expect(s.stages.find((r) => r.id === 'drafting_cv')!.seconds).toBe(4);
  });

  it('lists a conditional stage once it has been entered', () => {
    seq = 0;
    const s = play([...begin, ...events(stage('shortening', 0))]);
    expect(visibleStages(s).map((r) => r.id)).toContain('shortening');
  });

  it('reads spend, cap and the cache result from events', () => {
    seq = 0;
    const s = play([...begin, ...events(ev('cache', 0, { data: { hit: false } }), stage('drafting_cv', 1, { spend: spend(0.0123) }))]);
    expect(s).toMatchObject({ spendUsd: 0.0123, capUsd: 2, cacheHit: false, spendEstimated: false });
    expect(s.spendLabel).toBe('$0.0123 reported');
  });

  it('finishes with the CV only when the letter failed, and says so', () => {
    seq = 0;
    const s = play([
      ...begin,
      ...events(stage('reading_posting', 0), ev('done', 30, { data: { job_id: 'job_cv', cv_page_count: 2, cover_letter_page_count: null, cover_letter_error: 'ValueError: Could not produce a valid cover_letter document after three attempts' } })),
    ]);
    expect(s).toMatchObject({ phase: 'done', jobId: 'job_cv', cvPages: 2, letterPages: null });
    expect(s.letterError).toContain('after three attempts');
    expect(announce(s)).toMatch(/^CV ready; the cover letter could not be drafted\./);
  });

  it('finishes: done, with page counts, skipped stages and the elapsed time frozen at the last event', () => {
    seq = 0;
    const s = play([
      ...begin,
      ...events(stage('reading_posting', 0), stage('drafting_cv', 1), ev('done', 61, { spend: spend(0.21), data: { job_id: 'job_x', cache_hit: false, cv_page_count: 2, cover_letter_page_count: 1 } })),
    ]);
    expect(s).toMatchObject({ phase: 'done', jobId: 'job_x', cvPages: 2, letterPages: 1, spendUsd: 0.21 });
    expect(s.stages.find((r) => r.id === 'saving')!.state).toBe('skipped');
    expect(isTerminal(s.phase)).toBe(true);
    expect(elapsedSeconds(s, T0 + 999_000)).toBe(61);
    expect(clock(61)).toBe('1:01');
  });

  it('keeps counting while running', () => {
    seq = 0;
    const s = play([...begin, ...events(stage('reading_posting', 0))]);
    expect(elapsedSeconds(s, T0 + 7_900)).toBe(7);
  });

  it('a failed run keeps what was spent and what was saved; the outcome upgrades a budget error to capped', () => {
    seq = 0;
    const failed = play([
      ...begin,
      ...events(stage('drafting_cv', 0), ev('failed', 5, { spend: spend(2.01), data: { job_id: 'job_cap', drafts_saved: true, error: 'Cost cap reached: $2.010000 spent' } })),
    ]);
    expect(failed).toMatchObject({ phase: 'failed', draftsSaved: true, jobId: 'job_cap', spendUsd: 2.01 });
    expect(failed.stages.find((r) => r.id === 'drafting_cv')!.state).toBe('stopped');
    const capped = reduceRun(failed, { type: 'outcome', outcome: { ok: false, error_code: 'budget_exceeded', drafts_saved: true } });
    expect(capped.phase).toBe('capped');
    expect(announce(capped)).toMatch(/cost cap/);
    const other = reduceRun(failed, { type: 'outcome', outcome: { ok: false, error_code: 'provider_error' } });
    expect(other.phase).toBe('failed');
    expect(other.errorCode).toBe('provider_error');
  });

  it('cancelling ends in cancelled with the spend and the kept drafts, and the cancel request is remembered', () => {
    seq = 0;
    let s = play([...begin, ...events(stage('drafting_cv', 0, { spend: spend(0.07) }))]);
    s = reduceRun(s, { type: 'cancel-requested' });
    expect(s.cancelRequested).toBe(true);
    expect(s.phase).toBe('running');
    s = reduceRun(s, { type: 'event', event: ev('cancelled', 4, { spend: spend(0.07), data: { job_id: null, drafts_saved: false, message: 'stopped' } }) });
    expect(s).toMatchObject({ phase: 'cancelled', spendUsd: 0.07, draftsSaved: false });
    expect(announce(s)).toBe('Run cancelled. Spent $0.0700.');
  });

  it('replaying every event after a reload lands in the same state as watching live', () => {
    seq = 0;
    const log = [stage('reading_posting', 0), stage('drafting_cv', 1, { spend: spend(0.05) }), stage('saving', 9), ev('done', 10, { spend: spend(0.2), data: { job_id: 'j' } })];
    const live = play([...begin, ...events(...log)]);
    const reloaded = play([{ type: 'begin', runId: 'r1' }, ...events(...log)], initialRun(VOCAB));
    expect({ ...reloaded, phase: reloaded.phase }).toMatchObject({ phase: live.phase, jobId: live.jobId, spendUsd: live.spendUsd, lastSeq: live.lastSeq });
    expect(reloaded.stages.map((r) => [r.id, r.state])).toEqual(live.stages.map((r) => [r.id, r.state]));
  });

  it('ignores events it has already seen (a reattach may repeat the last one)', () => {
    seq = 0;
    const first = stage('reading_posting', 0);
    const once = play([...begin, ...events(first)]);
    const twice = reduceRun(once, { type: 'event', event: first });
    expect(twice).toBe(once);
  });

  it('does not change after a terminal event', () => {
    seq = 0;
    const done = play([...begin, ...events(ev('done', 3, { data: { job_id: 'j' } }))]);
    const after = reduceRun(done, { type: 'event', event: stage('drafting_cv', 4) });
    expect(after.phase).toBe('done');
  });

  it('tracks the connection and a vanished run', () => {
    seq = 0;
    let s = play([...begin, ...events(stage('reading_posting', 0))]);
    s = reduceRun(s, { type: 'connection', value: 'offline' });
    expect(s.connection).toBe('offline');
    expect(s.phase).toBe('running');
    s = reduceRun(s, { type: 'lost' });
    expect(s.phase).toBe('lost');
    expect(isTerminal(s.phase)).toBe(true);
  });

  it('reset returns to idle with the vocabulary intact', () => {
    seq = 0;
    const done = play([...begin, ...events(stage('reading_posting', 0), ev('done', 3, { data: { job_id: 'j' } }))]);
    const fresh = reduceRun(done, { type: 'reset' });
    expect(fresh.phase).toBe('idle');
    expect(fresh.stages.map((r) => r.id)).toEqual(done.stages.map((r) => r.id));
    expect(fresh.stages.every((r) => r.state === 'wait')).toBe(true);
    expect(fresh.jobId).toBeNull();
  });
});

describe('posting import labels (R19, R20)', () => {
  it('names how a page was read, the day and where it came from', async () => {
    const { importMethodLabel, postedDayLabel, provenanceLine, textOriginLabel } = await import('../../src/lib/newapp');
    expect(importMethodLabel('json-ld')).toMatch(/structured job data/);
    expect(importMethodLabel('text')).toMatch(/check it carefully/);
    expect(postedDayLabel('2026-12-02')).toBe('2 Dec 2026');
    expect(postedDayLabel('2026-11-15T09:30:00+01:00')).toBe('15 Nov 2026');
    expect(postedDayLabel(null)).toBe('Not stated');
    expect(provenanceLine({ url: 'u', source: 'Acme (Lever)', posted_at: null, transferred_at: null })).toBe('From Acme (Lever).');
    expect(provenanceLine({ url: 'u', source: 'Acme (Lever)', posted_at: null, transferred_at: '2026-12-10T14:03:00+00:00' })).toMatch(/^From Acme \(Lever\), added 10 Dec 2026/);
    expect(provenanceLine(null)).toBe('');
    expect(textOriginLabel('snippet', true)).toMatch(/could not be read/);
    expect(textOriginLabel('manual', false)).toBe('');
  });
});
