import { describe, expect, it } from 'vitest';
import type { ApplicationHealth, ApplicationSummary } from '../../src/api/generated';
import {
  filterRows,
  formatCost,
  isFiltered,
  mergeRows,
  moveIndex,
  overLimit,
  pagesText,
  sortRows,
  statusOptions,
} from '../../src/lib/library';

const app = (job_id: string, company: string, title: string, created_at: string, status = 'Generated'): ApplicationSummary => ({
  job_id, company, title, created_at, date_source: 'recorded', status, has_content: true, artifacts: [],
});
const health = (job_id: string, h: ApplicationHealth['health'], extra: Partial<ApplicationHealth> = {}): ApplicationHealth => ({
  job_id, health: h, note: '', cv_page_limit: 2, letter_page_limit: 1, ...extra,
});

const rows = mergeRows(
  [
    app('a', 'Fernhill Logistics', 'Senior Analytics Engineer', '2026-11-27T10:00:00Z'),
    app('b', 'oostkade Energy', 'Analytics Engineer, Grid Data', '2026-11-21T10:00:00Z'),
    app('c', 'Brightwater Health', 'Data Platform Engineer', '2026-11-14T10:00:00Z', 'Answers only'),
    app('d', 'Corvid Maps', 'Analyst', '2026-10-22T10:00:00Z', 'Failed'),
  ],
  [
    health('a', 'current', { country: 'Netherlands', cv_pages: 2, letter_pages: 1, cost_usd: 0.21 }),
    health('b', 'stale', { country: 'Germany', cv_pages: 2, cost_usd: 0.19 }),
    health('c', 'check_failed', { country: 'Norway', cv_pages: 1, cost_usd: 0.05 }),
  ],
);
const ids = (list: typeof rows) => list.map((r) => r.job_id).join('');

describe('mergeRows', () => {
  it('keeps every application and leaves health empty until it arrives', () => {
    expect(rows).toHaveLength(4);
    expect(rows[3].health).toBeNull();
    expect(mergeRows([app('a', '', 'T', '2026-01-01')], null)[0].company).toBe('a');
  });
});

describe('sortRows', () => {
  it('sorts text case-insensitively and numbers numerically', () => {
    expect(ids(sortRows(rows, 'company', 'asc'))).toBe('cdab');
    expect(ids(sortRows(rows, 'cost', 'desc'))).toBe('abcd');
    expect(ids(sortRows(rows, 'created', 'desc'))).toBe('abcd');
    expect(ids(sortRows(rows, 'created', 'asc'))).toBe('dcba');
  });
  it('puts rows with no value last in either direction', () => {
    expect(ids(sortRows(rows, 'country', 'asc'))).toBe('bacd');
    expect(ids(sortRows(rows, 'country', 'desc'))).toBe('cabd');
    expect(ids(sortRows(rows, 'pages', 'asc'))).toBe('cabd');
  });
  it('sorts health worst first when ascending', () => {
    expect(ids(sortRows(rows, 'health', 'asc'))).toBe('cbad');
  });
  it('is stable and does not change its input', () => {
    const tied = mergeRows([app('x', 'Same', 'T', '2026-01-01'), app('y', 'Same', 'T', '2026-01-02')], null);
    expect(ids(sortRows(tied, 'company', 'asc'))).toBe('xy');
    expect(ids(sortRows(tied, 'company', 'desc'))).toBe('xy');
    sortRows(rows, 'company', 'asc');
    expect(ids(rows)).toBe('abcd');
  });
});

describe('filterRows', () => {
  it('matches every typed word against company, role, country and folder', () => {
    expect(ids(filterRows(rows, { text: 'engineer', status: '' }))).toBe('abc');
    expect(ids(filterRows(rows, { text: 'ANALYTICS grid', status: '' }))).toBe('b');
    expect(ids(filterRows(rows, { text: 'norway', status: '' }))).toBe('c');
  });
  it('combines the text and status filters', () => {
    expect(ids(filterRows(rows, { text: '', status: 'Answers only' }))).toBe('c');
    expect(ids(filterRows(rows, { text: 'fernhill', status: 'Failed' }))).toBe('');
  });
  it('returns everything for an empty filter and reports whether one is set', () => {
    expect(filterRows(rows, { text: '  ', status: '' })).toHaveLength(4);
    expect(isFiltered({ text: ' ', status: '' })).toBe(false);
    expect(isFiltered({ text: '', status: 'Failed' })).toBe(true);
  });
  it('lists the statuses present', () => {
    expect(statusOptions(rows)).toEqual(['Generated', 'Answers only', 'Failed']);
  });
});

describe('display helpers', () => {
  it('formats cost and pages from the server values', () => {
    expect(formatCost(0.2)).toBe('$0.20');
    expect(formatCost(null)).toBe('Not recorded');
    expect(pagesText(2, 2)).toBe('2 of 2 pages');
    expect(pagesText(1, 1)).toBe('1 of 1 page');
    expect(pagesText(null, 2)).toBe('No PDF');
    expect(overLimit(3, 2)).toBe(true);
    expect(overLimit(2, 2)).toBe(false);
    expect(overLimit(null, 2)).toBe(false);
  });
  it('moves the selection and clamps at the ends', () => {
    expect(moveIndex(-1, 1, 3)).toBe(0);
    expect(moveIndex(-1, -1, 3)).toBe(2);
    expect(moveIndex(0, -1, 3)).toBe(0);
    expect(moveIndex(2, 1, 3)).toBe(2);
    expect(moveIndex(1, 1, 3)).toBe(2);
    expect(moveIndex(0, 1, 0)).toBe(-1);
  });
});
