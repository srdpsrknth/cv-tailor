/**
 * Presentation logic for the Jobs screen (WP7a). Pure functions over the /api/v2 jobs responses.
 * The screen only displays what the server decided: eligibility, signals, board states, the funnel
 * and every label arrive computed (`jobsearch.present`), and nothing here filters, ranks or scores.
 */
import type {
  BoardStatusView, FunnelView, JobResultView, JobSearchStart, PageInfo, SavedSearchCreate, SearchEvent, SearchValues,
} from '../api/generated';

export type Tone = 'ok' | 'warn' | 'bad' | 'neutral';

export function tone(value: string | null | undefined): Tone {
  return value === 'ok' || value === 'warn' || value === 'bad' ? value : 'neutral';
}

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

/** "Posted 20 Nov 2026" (UTC, so the label never shifts with the viewer's zone), or an honest absence. */
export function postedLabel(iso: string | null | undefined): string {
  if (!iso) return 'Posted date not given';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return 'Posted date not given';
  const text = date.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' });
  return `Posted ${text}`;
}

/** "2 match signals" / "No named match signals". A count of named reasons, never a score or a percentage. */
export function signalCountLabel(count: number): string {
  return count <= 0 ? 'No named match signals' : plural(count, 'match signal');
}

/** What the "Use this posting" button promises, so a posting without text is not a surprise. */
export function useHint(result: Pick<JobResultView, 'has_description' | 'handoff' | 'job'>): string {
  const bits: string[] = [];
  if (!result.has_description) bits.push('The source published no description, so you will paste it.');
  else if (result.job.description_kind === 'snippet') bits.push('The source published only a snippet; paste the full posting if you have it.');
  if (!result.handoff.work_country) bits.push('The source did not verify a country, so you will choose it.');
  return bits.join(' ');
}

/** The line under a result's title: company, place and remote mode. */
export function metaLine(job: JobResultView['job']): string {
  return [job.company, job.location_raw, job.remote && job.remote !== 'unknown' ? `Remote: ${job.remote}` : '']
    .filter(Boolean)
    .join(' · ');
}

// --- the form ---------------------------------------------------------------------------------

export interface FormValues {
  query: string;
  titleOnly: boolean;
  country: string;
  city: string;
  remoteOnly: boolean;
  englishOnly: boolean;
  seniority: string[];
  includeUncertainLocations: boolean;
  includeCheck: boolean;
  showIneligible: boolean;
  limit: string;
  refresh: boolean;
}

export function formFrom(values: SearchValues): FormValues {
  return {
    query: values.query,
    titleOnly: values.title_only,
    country: values.country,
    city: values.city,
    remoteOnly: values.remote_only,
    englishOnly: values.english_only,
    seniority: [...values.seniority],
    includeUncertainLocations: values.include_uncertain_locations,
    includeCheck: values.include_uncertain_eligibility,
    showIneligible: values.show_ineligible,
    limit: String(values.limit),
    refresh: false,
  };
}

/** Field errors the form can tell before asking: only the page size's range. The server checks the rest. */
export function validateForm(values: FormValues, max: number): { limit?: string } {
  const text = values.limit.trim();
  const n = Number(text);
  if (text === '' || !Number.isInteger(n) || n < 1 || n > max) return { limit: `Enter a whole number from 1 to ${max}.` };
  return {};
}

type Seniority = NonNullable<JobSearchStart['seniority']>[number];

/** Every value explicit, so the search runs exactly what the form shows. */
export function toStart(values: FormValues): JobSearchStart {
  return {
    query: values.query.trim(),
    title_only: values.titleOnly,
    country: values.country.trim(),
    city: values.city.trim(),
    remote_only: values.remoteOnly,
    english_only: values.englishOnly,
    seniority: values.seniority as Seniority[],
    include_uncertain_locations: values.includeUncertainLocations,
    include_uncertain_eligibility: values.includeCheck,
    show_ineligible: values.showIneligible,
    limit: Number(values.limit),
    refresh: values.refresh,
  };
}

export function toSaved(name: string, values: FormValues, expectedRevision: string | null): SavedSearchCreate {
  const start = toStart(values);
  return {
    name: name.trim(),
    query: start.query,
    country: start.country,
    city: start.city,
    remote_only: start.remote_only,
    english_only: start.english_only,
    include_uncertain_locations: start.include_uncertain_locations,
    include_uncertain_eligibility: start.include_uncertain_eligibility,
    show_ineligible: start.show_ineligible,
    seniority: start.seniority,
    limit: start.limit,
    expected_revision: expectedRevision,
  };
}

/** A saved search's stored values, for its one-line description. */
export function savedSummary(search: { query?: string | null; filters: Record<string, unknown> }): string {
  const bits: string[] = [];
  if (search.query) bits.push(`“${search.query}”`);
  const f = search.filters;
  if (f.country) bits.push(String(f.country));
  if (f.city) bits.push(String(f.city));
  if (f.remote_only) bits.push('remote only');
  if (f.english_only) bits.push('English only');
  if (Array.isArray(f.seniority) && f.seniority.length) bits.push(f.seniority.join(', '));
  return bits.join(' · ') || 'Profile defaults';
}

// --- progress ---------------------------------------------------------------------------------

export interface BoardProgress {
  source_id: string;
  label: string;
  family_name: string;
  /** null while the board has not reported yet. */
  status: BoardStatusView | null;
}

export interface Progress {
  total: number;
  done: number;
  boards: BoardProgress[];
  finished: 'done' | 'cancelled' | 'failed' | null;
  error: string | null;
}

export const emptyProgress = (): Progress => ({ total: 0, done: 0, boards: [], finished: null, error: null });

/** Fold one server-sent event into the progress view. Pure: returns a new object. */
export function applyEvent(progress: Progress, event: SearchEvent): Progress {
  const data = (event.data ?? {}) as Record<string, unknown>;
  switch (event.type) {
    case 'start': {
      const boards = (data.boards as { source_id: string; label: string; family_name: string }[] | undefined) ?? [];
      return { ...progress, total: Number(data.total ?? boards.length), boards: boards.map((b) => ({ ...b, status: null })) };
    }
    case 'board': {
      const status = data as unknown as BoardStatusView & { done?: number };
      const known = progress.boards.some((b) => b.source_id === status.source_id);
      const boards = known
        ? progress.boards.map((b) => (b.source_id === status.source_id ? { ...b, status } : b))
        : [...progress.boards, { source_id: status.source_id, label: status.label, family_name: status.family_name, status }];
      return { ...progress, boards, done: Number(status.done ?? progress.done + 1) };
    }
    case 'done':
    case 'cancelled':
      return { ...progress, finished: event.type };
    case 'failed':
      return { ...progress, finished: 'failed', error: String(data.error ?? 'The search stopped.') };
    default:
      return progress;
  }
}

export function progressLabel(progress: Progress): string {
  if (!progress.total && !progress.boards.length) return 'Starting the search';
  return `${progress.done} of ${plural(progress.total, 'board')} read`;
}

// --- results ----------------------------------------------------------------------------------

/** Board states by the server's group, for the one-line summary: "4 read · 1 held by policy". */
export function boardSummary(boards: Pick<BoardStatusView, 'group' | 'state_label'>[]): string {
  const order = ['ok', 'cached', 'partial', 'failed', 'held', 'link'];
  const words: Record<string, [string, string]> = {
    ok: ['read in full', 'read in full'],
    cached: ['from the cache', 'from the cache'],
    partial: ['partly read', 'partly read'],
    failed: ['failed', 'failed'],
    held: ['held by policy', 'held by policy'],
    link: ['link only', 'link only'],
  };
  const counts = new Map<string, number>();
  for (const board of boards) counts.set(board.group, (counts.get(board.group) ?? 0) + 1);
  return order.filter((g) => counts.get(g)).map((g) => `${counts.get(g)} ${words[g][counts.get(g) === 1 ? 0 : 1]}`).join(' · ');
}

export function boardsNeedingAttention(boards: BoardStatusView[]): BoardStatusView[] {
  return boards.filter((b) => b.group !== 'ok' && b.group !== 'cached' && b.group !== 'link');
}

/** "Results 11–20 of 57", or the honest empty case. */
export function pageLabel(page: PageInfo): string {
  if (!page.total) return 'No results';
  return page.first === page.last ? `Result ${page.first} of ${page.total}` : `Results ${page.first}–${page.last} of ${page.total}`;
}

/** The funnel as plain rows: what was read and what each stage removed. Counts come from the server. */
export function funnelRows(funnel: FunnelView): { label: string; value: number }[] {
  const rows = [
    { label: 'Postings read', value: funnel.normalized },
    { label: 'Duplicates merged', value: funnel.duplicates_merged },
    { label: 'Matched the query', value: funnel.matched },
    { label: 'Eligible', value: funnel.eligible },
    { label: 'Marked check', value: funnel.check },
    { label: 'Not eligible', value: funnel.ineligible },
    { label: 'In the ranking', value: funnel.ranked },
  ];
  if (funnel.parse_errors) rows.splice(1, 0, { label: 'Records that could not be read', value: funnel.parse_errors });
  return rows;
}

export function hiddenReasons(funnel: FunnelView): { label: string; count: number }[] {
  return funnel.exclusions.filter((e) => e.count > 0).map((e) => ({ label: e.label, count: e.count }));
}

/** First line of the problems an API error carries for one field, if any. */
export function problemFor(problems: { path: string; message: string }[] | undefined, path: string): string | null {
  return problems?.find((p) => p.path === path)?.message ?? null;
}

// --- shortlist, freshness and runs (WP5: R17, R18, R30) ---------------------------------------

/** "3 Dec 2026" in UTC, or null. */
export function dayLabel(iso: string | null | undefined): string | null {
  if (!iso) return null;
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return null;
  return date.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' });
}

/** A posting's freshness worth a label on a result: only when the board's own full reads say something is off. */
export function freshnessNote(freshness: { state: string; label: string; expired_at?: string | null } | null | undefined): string | null {
  if (!freshness || (freshness.state !== 'expired' && freshness.state !== 'missing')) return null;
  const since = freshness.state === 'expired' ? dayLabel(freshness.expired_at) : null;
  return since ? `${freshness.label} since ${since}` : freshness.label;
}

/** "2 new since your last run" for a results page, or null when there is nothing new. */
export function newSinceLabel(count: number | null | undefined): string | null {
  return count && count > 0 ? `${plural(count, 'new posting')} since your last run` : null;
}

/** A saved search's last run: "Last run 3 Dec 2026 · 2 new since your last run", or "Not run yet". */
export function lastRunLabel(run: { last_run_at?: string | null; new: number } | null | undefined): string {
  const day = dayLabel(run?.last_run_at);
  if (!run || !day) return 'Not run yet';
  return `Last run ${day} · ${run.new ? `${run.new} new since your last run` : 'nothing new since your last run'}`;
}

/** How many dismissed postings a search hid. */
export function dismissedHidden(funnel: FunnelView): number {
  return funnel.exclusions.find((e) => e.reason === 'dismissed')?.count ?? 0;
}
