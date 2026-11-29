import { describe, expect, it } from 'vitest';
import type { Estimate, RunStatus } from '../../src/api/generated';
import { aboutCost, capLine, failureMessage, progressLine, rangeLabel, whoGetsIt } from '../../src/lib/regenerate';

const estimate = (overrides: Partial<Estimate> = {}): Estimate => ({
  ok: true,
  label: 'Estimated $0.1800–$0.2400 for a fresh draft.',
  is_estimate: true,
  cost_usd: { low: 0.18, high: 0.24 },
  expected_cost_usd: { low: 0.18, high: 0.24 },
  cache: { hit: false },
  cap: { configured: true, usd: 2 },
  prices: {},
  notes: [],
  provider: 'openrouter',
  models: { cv: 'model-a', cover_letter: 'model-a' },
  ...overrides,
});

describe('regenerate wording comes from the server estimate', () => {
  it('says "about" with the middle of the range, and the whole range for the confirm', () => {
    expect(aboutCost(estimate())).toBe('about $0.21');
    expect(rangeLabel(estimate())).toBe('$0.18 to $0.24');
    expect(aboutCost(estimate({ cost_usd: {} }))).toBeNull();
  });

  it('states the cap, or the server note when there is none', () => {
    expect(capLine(estimate())).toContain('$2.00 cap');
    expect(capLine(estimate({ cap: { configured: false, usd: null, note: 'No cost cap is configured (X).' } }))).toBe('No cost cap is configured (X).');
  });

  it('names who the posting and profile go to', () => {
    expect(whoGetsIt(estimate())).toBe('openrouter (model-a)');
  });

  it('words progress and failures', () => {
    expect(progressLine({ type: 'stage', seq: 1, at: '', label: 'Drafting CV' })).toBe('Drafting CV');
    expect(progressLine({ type: 'spend', seq: 2, at: '' })).toBeNull();
    const failed = (outcome: object) => ({ outcome } as unknown as RunStatus);
    expect(failureMessage(failed({ ok: false, error_code: 'budget_exceeded', drafts_saved: true }))).toBe('Stopped at the cost cap. Your drafts so far were kept.');
    expect(failureMessage(failed({ ok: false, error: 'Provider said no.' }))).toBe('Provider said no.');
    expect(failureMessage(null)).toBe('The run did not finish.');
  });
});
