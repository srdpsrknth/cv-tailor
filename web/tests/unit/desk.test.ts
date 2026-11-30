import { describe, expect, it } from 'vitest';
import type { ApplicationSummary, Desk } from '../../src/api/generated';
import { buildNeeds, buildOlder, olderLabel, recentApplications } from '../../src/lib/desk';

const desk: Desk = {
  suggestions: [{ job_id: 'b', company: 'Fernhill', title: 'Engineer', created_at: '2026-11-27', pending: 3, total: 4 }],
  stale: [{ job_id: 'a', company: 'Oostkade', title: 'Analyst', created_at: '2026-11-21', reason: 'Your profile changed after this draft.' }],
  answers: [{ job_id: 'c', company: 'Corvid', title: '', created_at: '2026-11-24', unanswered: 1, total: 2 }],
  setup: [],
};

describe('buildNeeds', () => {
  it('merges the three kinds and lists the oldest application first', () => {
    expect(buildNeeds(desk).map((n) => n.id)).toEqual(['stale:a', 'answers:c', 'suggestions:b']);
  });
  it('words each item with counts that say what to do', () => {
    const [stale, answers, suggestions] = buildNeeds(desk);
    expect(suggestions.title).toBe('Review 3 suggested additions');
    expect(suggestions.detail).toBe('Fernhill, Engineer. 3 of 4 still to review.');
    expect(answers.title).toBe('Answer 1 portal question');
    expect(answers.detail).toBe('Corvid. 1 of 2 unanswered.');
    expect(stale.detail).toContain('Your profile changed after this draft.');
  });
  it('is empty when nothing is waiting', () => {
    expect(buildNeeds({ suggestions: [], stale: [], answers: [], setup: [] })).toEqual([]);
  });
});

describe('buildOlder', () => {
  const withOlder: Desk = {
    ...desk,
    older: [
      { job_id: 'z', company: 'Zeta', title: 'Analyst', created_at: '2026-09-01', notes: ['2 of 3 suggested additions to review', 'Your profile changed after this draft.'] },
      { job_id: 'y', company: 'Yarrow', title: '', created_at: '2026-08-01', notes: ['1 of 2 portal questions unanswered'] },
    ],
    older_after_days: 30,
  };
  it('lists the old in-progress applications oldest first, kept apart from the needs', () => {
    expect(buildOlder(withOlder).map((o) => o.job_id)).toEqual(['y', 'z']);
    expect(buildNeeds(withOlder).map((n) => n.job_id)).not.toContain('z');
    expect(buildOlder(withOlder)[1].detail).toBe('2 of 3 suggested additions to review. Your profile changed after this draft.');
    expect(buildOlder(withOlder)[1].title).toBe('Zeta, Analyst');
  });
  it('is empty when the server sends none (older servers omit it)', () => {
    expect(buildOlder(desk)).toEqual([]);
  });
  it('labels the group with its count and cut-off', () => {
    expect(olderLabel(2, 30)).toBe('Older than 30 days (2)');
  });
});

describe('recentApplications', () => {
  it('returns the newest few without changing the input', () => {
    const apps = ['2026-01-01', '2026-03-01', '2026-02-01'].map((d, i) => ({ job_id: String(i), created_at: d }) as ApplicationSummary);
    expect(recentApplications(apps, 2).map((a) => a.job_id)).toEqual(['1', '2']);
    expect(apps.map((a) => a.job_id)).toEqual(['0', '1', '2']);
  });
});
