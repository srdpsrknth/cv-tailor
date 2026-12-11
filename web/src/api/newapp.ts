/**
 * The New application screen's slice of the API (WP6). Types come from generated.ts; the
 * only shapes written here are the ones the server returns as open objects (`Estimate`).
 * Paid calls need `confirm_paid: true`, which only the store sets, from an explicit action.
 */
import type {
  CuratedModelOut,
  EventVocabulary,
  GenerationRequest,
  ModelsResponse,
  NewOptions,
  PostingImport,
  PostingReading,
  RunEvent,
  RunOutcome,
  RunStarted,
  RunStatus,
  SpendSummary,
  WorkRule,
} from './generated';

export type { CuratedModelOut, ModelsResponse, NewOptions, PostingImport, PostingReading, RunEvent, RunOutcome, RunStarted, RunStatus, SpendSummary, WorkRule };

/** `Estimate` is an open object on the wire; these are the fields the screen reads. */
export interface EstimateView {
  label: string;
  is_estimate: boolean;
  cost_usd: { low: number; high: number };
  expected_cost_usd: { low: number; high: number };
  cache: { hit: boolean; reason: string; use_cache: boolean; created_at?: string | null; original_cost_usd?: number | null };
  cap: { configured: boolean; usd: number | null; low_exceeds: boolean; high_exceeds: boolean; note?: string };
  prices: { provider?: string; verified_on?: string | null; age_days?: number | null; max_age_days?: number | null; stale: boolean; message?: string | null };
  notes: string[];
  provider?: string;
  models?: Record<string, string>;
  calls?: { min: number; max: number };
}

export interface EstimateInput {
  job_description: string;
  company: string | null;
  role: string | null;
  work_country: string | null;
  model: string | null;
}

export type { RunSubscription } from './edit';
import type { RunSubscription } from './edit';

export interface NewAppApi {
  /** The server's posting validation, plus what it can read from the posting. Free. */
  parsePosting(profileId: string, text: string): Promise<PostingReading>;
  newOptions(profileId: string): Promise<NewOptions>;
  /**
   * Free, no model call: the server reads one posting page (R19, R20) if the site's robots.txt
   * allows it and the address is public. A refusal is an `ApiError` (422 `import_refused`)
   * whose message says what to do instead.
   */
  importUrl(profileId: string, url: string): Promise<PostingImport>;
  /** The candidate's own work-authorization rule for a country, read from the profile. */
  workRule(profileId: string, country: string): Promise<WorkRule>;
  listModels(): Promise<ModelsResponse>;
  runVocabulary(): Promise<EventVocabulary>;
  /** Free: never calls a model. Includes the cache result. */
  estimate(profileId: string, input: EstimateInput): Promise<EstimateView>;
  /** **Paid.** `body.confirm_paid` must come from the user's explicit confirmation. */
  startRun(profileId: string, body: GenerationRequest): Promise<RunStarted>;
  getRun(profileId: string, runId: string): Promise<RunStatus>;
  listRuns(profileId: string): Promise<RunStatus[]>;
  subscribeRun(
    profileId: string,
    runId: string,
    onEvent: (event: RunEvent) => void,
    options?: { after?: number; onError?: (error: Event) => void },
  ): RunSubscription;
  cancelRun(profileId: string, runId: string): Promise<void>;
  /** This run's cost (when `jobId` is given) and this month's spend, from the saved manifests. */
  getSpend(profileId: string, jobId?: string): Promise<SpendSummary>;
}

const enc = encodeURIComponent;

/** The methods http.ts does not already define; it supplies `request`, `startRun`, `subscribeRun` and `cancelRun`. */
export function newAppHttp(request: <T>(method: string, path: string, body?: unknown) => Promise<T>): Pick<
  NewAppApi,
  'parsePosting' | 'newOptions' | 'importUrl' | 'workRule' | 'listModels' | 'runVocabulary' | 'estimate' | 'getRun' | 'listRuns' | 'getSpend'
> {
  const p = (profileId: string) => `/profiles/${enc(profileId)}`;
  return {
    parsePosting: (profileId, text) => request('POST', `${p(profileId)}/new/parse`, { job_description: text }),
    newOptions: (profileId) => request('GET', `${p(profileId)}/new/options`),
    importUrl: (profileId, url) => request('POST', `${p(profileId)}/new/import-url`, { url }),
    workRule: (profileId, country) => request('GET', `${p(profileId)}/new/work-rule?country=${enc(country)}`),
    listModels: () => request('GET', '/models'),
    runVocabulary: () => request('GET', '/generation/events'),
    estimate: (profileId, input) => request('POST', `${p(profileId)}/new/estimate`, input),
    getRun: (profileId, runId) => request('GET', `${p(profileId)}/runs/${enc(runId)}`),
    listRuns: (profileId) => request('GET', `${p(profileId)}/runs`),
    getSpend: (profileId, jobId) => request('GET', `${p(profileId)}/spend${jobId ? `?job_id=${enc(jobId)}` : ''}`),
  };
}
