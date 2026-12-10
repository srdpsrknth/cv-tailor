import type { ApplicationHealth, ApplicationSummary, SyncConflict } from '../api/generated';
import { STAGES, stageOf, type Stage } from './stage';

/** One Library row: the saved application plus its health (absent while health is still being checked). */
export interface LibraryRow {
  job_id: string;
  company: string;
  title: string;
  country: string;
  created_at: string;
  date_source: string;
  /** Today's computed status: Generated, CV only (the letter failed), Failed, Answers only, Legacy / incomplete. */
  status: string;
  /** The candidate's own note: in progress, sent or not sending. */
  stage: Stage;
  cv_pages: number | null;
  cv_page_limit: number | null;
  letter_pages: number | null;
  letter_page_limit: number | null;
  cost_usd: number | null;
  health: ApplicationHealth['health'] | null;
  note: string;
  problems: string[];
  files: string[];
  /** Files a sync tool saved twice (F4); resolved in the workspace. */
  conflicts: SyncConflict[];
}

export type SortKey = 'company' | 'title' | 'country' | 'created' | 'status' | 'stage' | 'pages' | 'cost' | 'health';
export type SortDir = 'asc' | 'desc';

export function mergeRows(apps: ApplicationSummary[], health: ApplicationHealth[] | null): LibraryRow[] {
  const byJob = new Map((health ?? []).map((h) => [h.job_id, h]));
  return apps.map((app) => {
    const h = byJob.get(app.job_id);
    return {
      job_id: app.job_id,
      company: app.company || app.job_id,
      title: app.title,
      country: h?.country ?? '',
      created_at: app.created_at,
      date_source: app.date_source,
      status: app.status,
      stage: stageOf(app),
      cv_pages: h?.cv_pages ?? null,
      cv_page_limit: h?.cv_page_limit ?? null,
      letter_pages: h?.letter_pages ?? null,
      letter_page_limit: h?.letter_page_limit ?? null,
      cost_usd: h?.cost_usd ?? null,
      health: h?.health ?? null,
      note: h?.note ?? '',
      problems: h?.problems ?? [],
      files: (app.artifacts ?? []).map((a) => a.label),
      conflicts: h?.conflicts ?? [],
    };
  });
}

/** Worst first, so sorting by health ascending puts what needs attention on top. Unknown (still checking) last. */
const HEALTH_ORDER: Record<string, number> = { check_failed: 0, stale: 1, not_checked: 2, current: 3 };

export const HEALTH_LABEL: Record<string, string> = {
  current: 'Current',
  stale: 'Stale',
  check_failed: 'Check failed',
  not_checked: 'Not checked',
};

type Cell = string | number | null;

function cell(row: LibraryRow, key: SortKey): Cell {
  switch (key) {
    case 'company': return row.company;
    case 'title': return row.title;
    case 'country': return row.country || null;
    case 'created': return row.created_at;
    case 'status': return row.status;
    case 'stage': return STAGES.indexOf(row.stage);
    case 'pages': return row.cv_pages;
    case 'cost': return row.cost_usd;
    case 'health': return row.health === null ? null : HEALTH_ORDER[row.health];
  }
}

function compare(a: Cell, b: Cell): number {
  if (typeof a === 'number' && typeof b === 'number') return a - b;
  return String(a).localeCompare(String(b), 'en', { sensitivity: 'base', numeric: true });
}

/** A stable sort. Rows with no value for the column always come last, whichever the direction. */
export function sortRows(rows: LibraryRow[], key: SortKey, dir: SortDir): LibraryRow[] {
  const sign = dir === 'asc' ? 1 : -1;
  return rows
    .map((row, index) => ({ row, index, value: cell(row, key) }))
    .sort((x, y) => {
      if (x.value === null || y.value === null) {
        if (x.value === y.value) return x.index - y.index;
        return x.value === null ? 1 : -1;
      }
      return sign * compare(x.value, y.value) || x.index - y.index;
    })
    .map((entry) => entry.row);
}

export interface Filter {
  text: string;
  /** An exact status label, or '' for all. */
  status: string;
  /** A stage, or '' for all. */
  stage?: Stage | '';
}

export const NO_FILTER: Filter = { text: '', status: '', stage: '' };

export function isFiltered(filter: Filter): boolean {
  return filter.text.trim() !== '' || filter.status !== '' || Boolean(filter.stage);
}

/** Every word typed must appear in the company, role, country or folder name (case-insensitive). */
export function filterRows(rows: LibraryRow[], filter: Filter): LibraryRow[] {
  const words = filter.text.toLowerCase().split(/\s+/).filter(Boolean);
  return rows.filter((row) => {
    if (filter.status && row.status !== filter.status) return false;
    if (filter.stage && row.stage !== filter.stage) return false;
    const haystack = `${row.company} ${row.title} ${row.country} ${row.job_id}`.toLowerCase();
    return words.every((w) => haystack.includes(w));
  });
}

/** The distinct statuses present, in first-seen order, for the status filter. */
export function statusOptions(rows: LibraryRow[]): string[] {
  return [...new Set(rows.map((r) => r.status))];
}

export function formatCost(value: number | null): string {
  if (value === null) return 'Not recorded';
  return `$${value.toFixed(2)}`;
}

/** "2 of 2 pages" style text for one document, or "Not found" when there is no PDF. */
export function pagesText(pages: number | null, limit: number | null): string {
  if (pages === null) return 'No PDF';
  return limit === null ? `${pages} pages` : `${pages} of ${limit} ${limit === 1 ? 'page' : 'pages'}`;
}

export function overLimit(pages: number | null, limit: number | null): boolean {
  return pages !== null && limit !== null && pages > limit;
}

/** The next row index for J/K or arrow keys, clamped to the list; -1 when nothing is selected yet. */
export function moveIndex(current: number, delta: 1 | -1, count: number): number {
  if (count === 0) return -1;
  if (current < 0) return delta === 1 ? 0 : count - 1;
  return Math.min(count - 1, Math.max(0, current + delta));
}

/** The header count: "37 applications", or "12 of 37 applications" while a filter hides some. */
export function countLabel(shown: number, total: number, filtered: boolean): string {
  const noun = total === 1 ? 'application' : 'applications';
  return filtered ? `${shown} of ${total} ${noun}` : `${total} ${noun}`;
}
