import { describe, expect, it, vi } from 'vitest';
import type { JobResult, JobsSearchResponse } from '../../src/api/generated';
import { clearHandoff, HANDOFF_KEY, peekHandoff, setHandoff, stampHandoff } from '../../src/lib/handoff';
import {
  eligibilityView, expiryLabel, failureText, matchCountLabel, postedLabel, searchSummary, signalSummary,
  sourceTagText, toRequest, useHint, validateForm, type FormValues,
} from '../../src/lib/jobs';

const form = (over: Partial<FormValues> = {}): FormValues => ({ keywords: ' dbt ', country: ' Germany', city: '', remote: false, limit: '50', includeIneligible: false, ...over });

describe('eligibility', () => {
  it('always has visible text, never colour alone', () => {
    for (const value of ['eligible', 'uncertain', 'ineligible']) {
      expect(eligibilityView(value).text.length).toBeGreaterThan(3);
    }
    expect(eligibilityView('uncertain').text).toBe('Check first');
    expect(eligibilityView('mystery').text).toBe('Unknown');
  });
});

describe('match signals are counts of named reasons', () => {
  it('says how many, with no score or percentage', () => {
    expect(matchCountLabel(0)).toBe('No named match reasons');
    expect(matchCountLabel(1)).toBe('1 match reason');
    expect(matchCountLabel(3)).toBe('3 match reasons');
    expect(signalSummary({ match_count: 3, blockers: [{ blocker: 'x', severity: 'uncertain', detail: 'd' }], unknowns: ['a', 'b'] }))
      .toBe('3 match reasons · 1 blocker · 2 not stated');
    expect(signalSummary({ match_count: 2, blockers: [], unknowns: [] })).not.toMatch(/%|score|\/ ?10/i);
  });
});

describe('dates and expiry', () => {
  it('formats the posted date in UTC and is honest about a missing one', () => {
    expect(postedLabel('2026-11-20T00:00:00+00:00')).toBe('Posted 20 Nov 2026');
    expect(postedLabel(null)).toBe('Posted date not given');
    expect(postedLabel('not a date')).toBe('Posted date not given');
  });
  it('words the expiry verdicts', () => {
    expect(expiryLabel(null)).toBeNull();
    expect(expiryLabel({ status: 'new', reason: '', is_live: true })).toBe('First seen in this search');
    expect(expiryLabel({ status: 'disappeared', reason: '', is_live: false })).toBe('No longer listed by its source');
  });
});

describe('sample sources never look real', () => {
  it('tags a sample result as a sample board and a real one with its source', () => {
    expect(sourceTagText({ is_sample: true, source_label: 'Lever board (sample)' })).toBe('Sample board');
    expect(sourceTagText({ is_sample: false, source_label: 'Arbeitnow' })).toBe('Arbeitnow');
  });
});

describe('summary and failures', () => {
  it('counts what was read and left out', () => {
    const base = { results: [{}, {}] as JobResult[], jobs_read: 5, duplicates_removed: 1, not_shown: 2 } as Pick<JobsSearchResponse, 'results' | 'jobs_read' | 'duplicates_removed' | 'not_shown'>;
    expect(searchSummary(base)).toBe('2 postings shown · 5 postings read · 1 duplicate merged · 2 left out (not eligible, or missing a keyword)');
    expect(searchSummary({ ...base, results: [{}] as JobResult[], jobs_read: 1, duplicates_removed: 0, not_shown: 0 })).toBe('1 posting shown · 1 posting read');
  });
  it('names the failed source and its message', () => {
    expect(failureText({ source: 'personio', label: 'Personio (sample)', is_sample: true, message: 'HTTP 503' })).toBe('Personio (sample) could not be read: HTTP 503');
  });
});

describe('form', () => {
  it('checks the limit range and builds a trimmed request', () => {
    expect(validateForm(form())).toEqual({});
    expect(validateForm(form({ limit: '0' })).limit).toMatch(/1 to 200/);
    expect(validateForm(form({ limit: '201' })).limit).toBeDefined();
    expect(validateForm(form({ limit: '' })).limit).toBeDefined();
    expect(validateForm(form({ limit: '2.5' })).limit).toBeDefined();
    expect(toRequest(form())).toEqual({ keywords: 'dbt', country: 'Germany', city: '', remote: false, limit: 50, include_ineligible: false });
  });
});

describe('use hint', () => {
  const handoff = (work_country: string) => ({ job_description: '', company: 'c', role: 'r', work_country, provenance: {} });
  it('warns when the description or country is missing', () => {
    expect(useHint({ has_description: true, handoff: handoff('DE') })).toBe('');
    expect(useHint({ has_description: false, handoff: handoff('') })).toMatch(/paste it.*choose it/);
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
