/**
 * The New application run, as a pure state machine (WP6).
 *
 * Phases: idle → starting → running → done | failed | capped | cancelled, plus `lost` when
 * a reload finds the run gone (the server restarted). Everything here is derived from the
 * server's progress events (WP1) and the run outcome (WP3), so a reload that replays the
 * buffered events lands in exactly the state a live watcher had. No pricing, no limits and
 * no rules are computed here: spend, cap and page counts arrive in the events.
 */
import type { RunEvent, RunOutcome } from '../api/newapp';

export type RunPhase = 'idle' | 'starting' | 'running' | 'done' | 'failed' | 'capped' | 'cancelled' | 'lost';
export type StageState = 'wait' | 'run' | 'done' | 'skipped' | 'stopped';
export type Connection = 'live' | 'reconnecting' | 'offline';

export interface StageRow {
  id: string;
  label: string;
  state: StageState;
  attempt: number | null;
  max: number | null;
  /** Seconds spent in this stage so far, summed over re-entries. */
  seconds: number;
  /** When the current entry began (ms since epoch), while the stage is running. */
  enteredMs: number | null;
  /** Cost the provider reported for this stage's paid call, when known. */
  usd: number | null;
}

export interface RunState {
  phase: RunPhase;
  runId: string | null;
  stages: StageRow[];
  startedMs: number | null;
  endedMs: number | null;
  lastSeq: number;
  spendUsd: number | null;
  spendLabel: string;
  spendEstimated: boolean;
  capUsd: number | null;
  cacheHit: boolean | null;
  cancelRequested: boolean;
  connection: Connection;
  jobId: string | null;
  draftsSaved: boolean;
  error: string;
  errorCode: string | null;
  message: string;
  cvPages: number | null;
  letterPages: number | null;
  /** Set when the run kept the CV because the cover letter failed its checks. */
  letterError: string | null;
}

/** Stages that only appear when needed; they are listed once they have been entered. */
export const CONDITIONAL_STAGES: ReadonlySet<string> = new Set(['shortening']);

export type RunAction =
  | { type: 'starting' }
  | { type: 'begin'; runId: string }
  | { type: 'event'; event: RunEvent }
  | { type: 'outcome'; outcome: RunOutcome }
  | { type: 'cancel-requested' }
  | { type: 'connection'; value: Connection }
  | { type: 'lost' }
  | { type: 'reset' };

export function initialRun(vocabulary: ReadonlyArray<readonly [string, string]> = []): RunState {
  return {
    phase: 'idle',
    runId: null,
    stages: vocabulary.map(([id, label]) => ({ id, label, state: 'wait', attempt: null, max: null, seconds: 0, enteredMs: null, usd: null })),
    startedMs: null,
    endedMs: null,
    lastSeq: 0,
    spendUsd: null,
    spendLabel: '',
    spendEstimated: false,
    capUsd: null,
    cacheHit: null,
    cancelRequested: false,
    connection: 'live',
    jobId: null,
    draftsSaved: false,
    error: '',
    errorCode: null,
    message: '',
    cvPages: null,
    letterPages: null,
    letterError: null,
  };
}

const TERMINAL = new Set<RunPhase>(['done', 'failed', 'capped', 'cancelled', 'lost']);
export const isTerminal = (phase: RunPhase): boolean => TERMINAL.has(phase);
export const isActive = (phase: RunPhase): boolean => phase === 'starting' || phase === 'running';

const num = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null);
const str = (v: unknown): string => (typeof v === 'string' ? v : '');
const ms = (iso: string): number | null => {
  const t = Date.parse(iso);
  return Number.isFinite(t) ? t : null;
};

/** Close the running row at `at`, with the given resulting state. */
function leave(stages: StageRow[], at: number | null, next: StageState): StageRow[] {
  return stages.map((row) =>
    row.state === 'run'
      ? { ...row, state: next, seconds: row.seconds + (at !== null && row.enteredMs !== null ? Math.max(0, (at - row.enteredMs) / 1000) : 0), enteredMs: null }
      : row,
  );
}

function withSpend(state: RunState, event: RunEvent): RunState {
  const spend = event.spend;
  if (!spend) return state;
  return {
    ...state,
    spendUsd: num(spend.usd) ?? state.spendUsd,
    spendLabel: str(spend.label) || state.spendLabel,
    spendEstimated: typeof spend.is_estimate === 'boolean' ? spend.is_estimate : state.spendEstimated,
    capUsd: num(spend.cap_usd) ?? state.capUsd,
  };
}

function applyEvent(prev: RunState, event: RunEvent): RunState {
  if (event.seq <= prev.lastSeq) return prev; // a replay after reattach may repeat events
  const at = ms(event.at);
  let state: RunState = { ...prev, lastSeq: event.seq, startedMs: prev.startedMs ?? at, runId: prev.runId };
  if (isTerminal(prev.phase) && prev.phase !== 'lost') return prev;
  if (state.phase === 'idle' || state.phase === 'starting' || state.phase === 'lost') state = { ...state, phase: 'running' };
  const data = event.data ?? {};

  switch (event.type) {
    case 'stage': {
      const id = event.stage ?? '';
      const known = state.stages.some((r) => r.id === id);
      let stages = state.stages;
      const current = stages.find((r) => r.state === 'run');
      if (current && current.id === id) {
        stages = stages.map((r) => (r.id === id ? { ...r, attempt: event.attempt ?? r.attempt, max: event.max_attempts ?? r.max } : r));
      } else {
        stages = leave(stages, at, 'done');
        const row: StageRow = { id, label: event.label || id, state: 'run', attempt: event.attempt ?? null, max: event.max_attempts ?? null, seconds: 0, enteredMs: at, usd: null };
        stages = known
          ? stages.map((r) => (r.id === id ? { ...r, state: 'run', attempt: row.attempt, max: row.max, enteredMs: at, label: r.label || row.label } : r))
          : [...stages, row];
      }
      return withSpend({ ...state, stages }, event);
    }
    case 'cache':
      return withSpend({ ...state, cacheHit: typeof data.hit === 'boolean' ? data.hit : state.cacheHit }, event);
    case 'spend':
      return withSpend(state, event);
    case 'done': {
      const stages = leave(state.stages, at, 'done').map((r) => (r.state === 'wait' ? { ...r, state: 'skipped' as StageState } : r));
      return withSpend(
        {
          ...state, phase: 'done', stages, endedMs: at, jobId: str(data.job_id) || state.jobId,
          cacheHit: typeof data.cache_hit === 'boolean' ? data.cache_hit : state.cacheHit,
          cvPages: num(data.cv_page_count), letterPages: num(data.cover_letter_page_count), message: str(data.message),
          letterError: str(data.cover_letter_error) || null,
        },
        event,
      );
    }
    case 'failed':
      return withSpend(
        { ...state, phase: 'failed', stages: leave(state.stages, at, 'stopped'), endedMs: at, jobId: str(data.job_id) || null, draftsSaved: data.drafts_saved === true, error: str(data.error) },
        event,
      );
    case 'cancelled':
      return withSpend(
        { ...state, phase: 'cancelled', stages: leave(state.stages, at, 'stopped'), endedMs: at, jobId: str(data.job_id) || null, draftsSaved: data.drafts_saved === true, message: str(data.message), cancelRequested: true },
        event,
      );
    default:
      return state;
  }
}

export function reduceRun(state: RunState, action: RunAction): RunState {
  switch (action.type) {
    case 'starting':
      return { ...state, phase: 'starting', error: '', errorCode: null, connection: 'live' };
    case 'begin':
      return { ...state, runId: action.runId, phase: state.phase === 'idle' ? 'starting' : state.phase };
    case 'event':
      return applyEvent(state, action.event);
    case 'outcome': {
      // The outcome carries the server's classification of a failure ("budget_exceeded").
      const o = action.outcome;
      const next = { ...state, errorCode: o.error_code ?? state.errorCode, error: state.error || o.error || '' };
      if (state.phase === 'failed' && o.error_code === 'budget_exceeded') return { ...next, phase: 'capped' };
      return next;
    }
    case 'cancel-requested':
      return { ...state, cancelRequested: true };
    case 'connection':
      return { ...state, connection: action.value };
    case 'lost':
      return { ...state, phase: 'lost', connection: 'live' };
    case 'reset':
      return initialRun(state.stages.map((r) => [r.id, r.label] as const));
  }
}

/** Whole seconds elapsed: to the last event once finished, to `nowMs` while running. */
export function elapsedSeconds(state: RunState, nowMs: number): number {
  if (state.startedMs === null) return 0;
  const end = state.endedMs ?? nowMs;
  return Math.max(0, Math.floor((end - state.startedMs) / 1000));
}

export function clock(seconds: number): string {
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`;
}

/** Stage rows to show: conditional stages only once entered. */
export function visibleStages(state: RunState): StageRow[] {
  return state.stages.filter((r) => !(CONDITIONAL_STAGES.has(r.id) && r.state === 'wait'));
}

export const money = (usd: number): string => `$${usd.toFixed(usd < 1 ? 4 : 2)}`;
/** A short figure for buttons and ranges: two decimals, or more when that would read as zero. */
export const moneyShort = (usd: number): string => (usd > 0 && usd < 0.01 ? `$${usd.toFixed(3)}` : `$${usd.toFixed(2)}`);

/** The polite announcement for the current state: stage changes and the end. */
export function announce(state: RunState): string {
  switch (state.phase) {
    case 'starting': return 'Starting the draft.';
    case 'running': {
      const row = state.stages.find((r) => r.state === 'run');
      if (!row) return 'Draft running.';
      return row.attempt && row.max && row.max > 1 ? `${row.label}, attempt ${row.attempt} of ${row.max}.` : `${row.label}.`;
    }
    case 'done': return `${state.letterError ? 'CV ready; the cover letter could not be drafted.' : 'Draft ready.'}${state.spendUsd !== null ? ` Spent ${money(state.spendUsd)}.` : ''}`;
    case 'capped': return 'Run stopped: the cost cap was reached.';
    case 'failed': return 'Run failed. Nothing was added to the library.';
    case 'cancelled': return `Run cancelled.${state.spendUsd !== null ? ` Spent ${money(state.spendUsd)}.` : ''}`;
    case 'lost': return 'The run could not be found.';
    default: return '';
  }
}


// --- where the posting came from (WP12) ------------------------------------------------------

/** Provenance as the run request sends it. Every field is plain text; the URL is never fetched. */
export interface Provenance {
  url: string | null;
  source: string | null;
  posted_at: string | null;
  transferred_at: string | null;
}

/**
 * Why a posting URL cannot be saved, or null when it is empty or a plain web address. The server
 * checks again; this only lets the form say so before the paid button is pressed.
 */
export function postingUrlProblem(value: string): string | null {
  const text = value.trim();
  if (text === '') return null;
  let parsed: URL;
  try {
    parsed = new URL(text);
  } catch {
    return 'The posting URL must be a web address starting with http:// or https://.';
  }
  if ((parsed.protocol !== 'http:' && parsed.protocol !== 'https:') || !parsed.hostname || parsed.username || parsed.password || /\s/.test(text)) {
    return 'The posting URL must be a web address starting with http:// or https://.';
  }
  return null;
}

/**
 * What to save about the posting's origin. A Jobs hand-off's source and hand-over time stay only
 * while its URL is kept: a different URL is a different posting. The hand-off's exact posted
 * time is kept while the date field still shows its day.
 */
export function provenanceFor(url: string, postedOn: string, handoff: Provenance | null): Provenance | null {
  const link = url.trim();
  const fromJobs = handoff !== null && (handoff.url ?? '') === link;
  const day = postedOn.trim();
  const posted = day === '' ? null : fromJobs && handoff?.posted_at && handoff.posted_at.slice(0, 10) === day ? handoff.posted_at : day;
  const result: Provenance = {
    url: link || null,
    source: fromJobs ? handoff?.source ?? null : null,
    posted_at: posted,
    transferred_at: fromJobs ? handoff?.transferred_at ?? null : null,
  };
  return Object.values(result).some((v) => v) ? result : null;
}

/** How a posting page was read (R20), in words. */
export function importMethodLabel(method: string): string {
  if (method === 'json-ld') return 'The page’s structured job data';
  if (method === 'json-ld+text') return 'Structured job data, with the text from the page';
  if (method === 'text') return 'The page’s text (check it carefully)';
  return method;
}

/** An ISO date or date-time as a day, e.g. 2 Dec 2026; "Not stated" when absent or unreadable. */
export function postedDayLabel(value: string | null | undefined): string {
  if (!value) return 'Not stated';
  const day = value.slice(0, 10);
  const date = new Date(`${day}T00:00:00Z`);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' });
}

/** "From Acme (Lever), added 10 Dec 2026, 14:03." for a posting chosen in Jobs or read from a link. */
export function provenanceLine(provenance: Provenance | null): string {
  if (!provenance) return '';
  const source = provenance.source || 'the job source';
  let when = '';
  if (provenance.transferred_at) {
    const at = new Date(provenance.transferred_at);
    if (!Number.isNaN(at.getTime())) {
      when = `, added ${at.toLocaleString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' })}`;
    }
  }
  return `From ${source}${when}.`;
}

/** Where the text in the posting box came from (ADR 0033 §9: full, snippet, failed or manual). */
export function textOriginLabel(origin: 'manual' | 'full' | 'snippet', fullFailed: boolean): string {
  if (origin === 'full') return 'The full posting, read from its page.';
  if (origin === 'snippet') return fullFailed ? 'Only the job board’s short text: the full posting could not be read.' : 'Only the job board’s short text so far.';
  return '';
}
