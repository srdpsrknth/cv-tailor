import { describe, expect, it } from 'vitest';
import type { ApplicationSummary } from '../../src/api/generated';
import { countLabel, filterRows, isFiltered, mergeRows, sortRows } from '../../src/lib/library';
import { planStageChange, STAGE_ACTION, stageMark, stageNotice, stageOf } from '../../src/lib/stage';

const app = (job_id: string, stage?: ApplicationSummary['stage']): ApplicationSummary => ({
  job_id, company: job_id.toUpperCase(), title: 'Engineer', created_at: '2026-11-01T00:00:00Z', date_source: 'recorded',
  status: 'Generated', has_content: true, artifacts: [], ...(stage ? { stage } : {}),
});
const apps = [app('a'), app('b', 'sent'), app('c', 'not_sending'), app('d', 'in_progress')];

describe('stage', () => {
  it('treats a missing stage as in progress', () => {
    expect(stageOf({})).toBe('in_progress');
    expect(stageOf({ stage: null })).toBe('in_progress');
    expect(stageOf({ stage: 'sent' })).toBe('sent');
  });
  it('gives each stage a distinct shape, so colour is never the only cue', () => {
    const shapes = (['in_progress', 'sent', 'not_sending'] as const).map((s) => stageMark(s).shape);
    expect(new Set(shapes).size).toBe(3);
  });
  it('plans only the changes that matter and remembers what each replaced', () => {
    expect(planStageChange(apps, ['a', 'b', 'c', 'x'], 'sent')).toEqual({ targets: ['a', 'c'], previous: { a: 'in_progress', c: 'not_sending' } });
    expect(planStageChange(apps, ['b'], 'sent').targets).toEqual([]);
  });
  it('words the notice for one and for many', () => {
    expect(stageNotice(1, 'sent', 'Halden Grid')).toBe('Marked Halden Grid as sent.');
    expect(stageNotice(3, 'not_sending', 'x')).toBe('Marked 3 applications as not sending.');
    expect(STAGE_ACTION.not_sending).toBe('Mark as not sending');
  });
});

describe('Library stage and count', () => {
  const rows = mergeRows(apps, null);
  it('carries the stage into each row, defaulting to in progress', () => {
    expect(rows.map((r) => r.stage)).toEqual(['in_progress', 'sent', 'not_sending', 'in_progress']);
  });
  it('filters and sorts by stage', () => {
    expect(filterRows(rows, { text: '', status: '', stage: 'sent' }).map((r) => r.job_id)).toEqual(['b']);
    expect(filterRows(rows, { text: '', status: '', stage: 'in_progress' }).map((r) => r.job_id)).toEqual(['a', 'd']);
    expect(isFiltered({ text: '', status: '', stage: 'sent' })).toBe(true);
    expect(sortRows(rows, 'stage', 'asc').map((r) => r.job_id)).toEqual(['a', 'd', 'b', 'c']);
  });
  it('shows the total, and "shown of total" while a filter is on', () => {
    expect(countLabel(37, 37, false)).toBe('37 applications');
    expect(countLabel(12, 37, true)).toBe('12 of 37 applications');
    expect(countLabel(1, 1, false)).toBe('1 application');
    expect(countLabel(0, 0, false)).toBe('0 applications');
  });
});
