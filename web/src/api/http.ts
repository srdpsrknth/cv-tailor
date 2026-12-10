import type {
  AnswerSheet,
  ApplicationDetail,
  ApplicationStage,
  ApplicationHealth,
  Desk,
  ApplicationSummary,
  Claim,
  ClaimAcceptance,
  ClaimCvOptions,
  ClaimCvRevisions,
  RevisionContent,
  RevisionTimeline,
  ClaimDraftOut,
  LayoutPreview,
  LayoutPreviewSaved,
  ClaimRejection,
  GenerationRequest,
  GuiProfilePreference,
  ProfileSummary as WireProfileSummary,
  RememberProfileResponse,
  RunEvent,
  RevisionId,
  SpendSummary,
  RunStarted,
  SyncConflict,
  SyncConflictResolved,
} from './generated';
import { createEditEndpoints, type RunSubscription } from './edit';
export type { RunSubscription } from './edit';
import { newAppHttp } from './newapp';
import { answersHttp } from './answers';
import { createProfileSettingsHttp } from './profileApi';
import { createJobsHttp } from './jobshttp';
import type { ApiClient, ProfileSummary, StatusLine } from './types';

/** The header every write must carry; the server refuses writes without it (CSRF guard). */
export const CLIENT_HEADER = 'X-CV-Tailor';

/** Event types that end a run's stream. */
export const TERMINAL_EVENTS = new Set(['done', 'failed', 'cancelled']);

/** An error response from /api/v2: `{detail: {code, message, problems}}`. */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly problems: { path: string; message: string }[];

  constructor(status: number, code: string, message: string, problems: { path: string; message: string }[] = []) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.problems = problems;
  }
}

export interface HttpOptions {
  /** Defaults to `/api/v2` on the same origin, which is the only origin the server accepts. */
  baseUrl?: string;
  fetch?: typeof fetch;
  /** Factory for EventSource, replaceable in tests. */
  eventSource?: (url: string) => EventSource;
}

/** The real client: the shell's `ApiClient` plus a generic request and run streaming. */
export interface HttpApi extends ApiClient {
  /** A JSON request to `/api/v2<path>`. Writes add the client header automatically. */
  request<T>(method: string, path: string, body?: unknown): Promise<T>;
  /** Start a paid generation. `confirm_paid` must already be true, from an explicit user action. */
  startRun(profileId: string, body: GenerationRequest): Promise<RunStarted>;
  /**
   * Follow a run's server-sent events. Pass the last `seq` you saw as `after` to reattach
   * after a reload: buffered events are replayed first. Closes itself after the terminal event.
   */
  subscribeRun(
    profileId: string,
    runId: string,
    onEvent: (event: RunEvent) => void,
    options?: { after?: number; onError?: (error: Event) => void },
  ): RunSubscription;
  cancelRun(profileId: string, runId: string): Promise<void>;
}

const enc = encodeURIComponent;

async function readError(response: Response): Promise<ApiError> {
  let code = 'http_error';
  let message = `The local server answered ${response.status}.`;
  let problems: { path: string; message: string }[] = [];
  try {
    const body = await response.json();
    const detail = body?.detail;
    if (detail && typeof detail === 'object' && !Array.isArray(detail)) {
      code = String(detail.code ?? code);
      message = String(detail.message ?? message);
      problems = Array.isArray(detail.problems) ? detail.problems : [];
    } else if (Array.isArray(detail)) {
      code = 'validation_error';
      message = 'The request was not valid.';
      problems = detail.map((d: { loc?: unknown[]; msg?: string }) => ({
        path: (d.loc ?? []).join('.'),
        message: String(d.msg ?? ''),
      }));
    }
  } catch {
    // Not JSON: keep the generic message.
  }
  return new ApiError(response.status, code, message, problems);
}

export function createHttpApi(options: HttpOptions = {}): HttpApi {
  const base = (options.baseUrl ?? '/api/v2').replace(/\/$/, '');
  const doFetch = options.fetch ?? globalThis.fetch.bind(globalThis);
  const openEvents = options.eventSource ?? ((url: string) => new EventSource(url));

  async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
    const upper = method.toUpperCase();
    const headers: Record<string, string> = { Accept: 'application/json' };
    if (upper !== 'GET' && upper !== 'HEAD') headers[CLIENT_HEADER] = '1';
    if (body !== undefined) headers['Content-Type'] = 'application/json';
    const response = await doFetch(`${base}${path}`, {
      method: upper,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      credentials: 'same-origin',
    });
    if (!response.ok) throw await readError(response);
    return (await response.json()) as T;
  }

  const app = (profileId: string, jobId: string) => `/profiles/${enc(profileId)}/applications/${enc(jobId)}`;
  const selection = (number: number, wording: string | null) => ({
    numbers: [number],
    edits: wording === null ? null : { [String(number)]: wording },
  });

  const edit = createEditEndpoints(request, base);

  return {
    request,
    renderLimits: edit.renderLimits,
    renderSourceId: edit.renderSourceId,
    renderRevision: edit.renderRevision,
    renderRevisions: edit.renderRevisions,
    renderRevisionUrl: edit.renderRevisionUrl,
    restoreClaim: edit.restoreClaim,
    getPosting: edit.getPosting,
    estimateRun: edit.estimateRun,
    runStatus: edit.runStatus,
    draftCvEstimate: edit.draftCvEstimate,
    draftCv: edit.draftCv,
    coverLetterEstimate: edit.coverLetterEstimate,
    draftCoverLetter: edit.draftCoverLetter,
    ...newAppHttp(request),
    ...answersHttp(request),
    ...createProfileSettingsHttp(request), // WP10
    ...createJobsHttp(request),

    listApplications(profileId) {
      return request<ApplicationSummary[]>('GET', `/profiles/${enc(profileId)}/applications`);
    },
    libraryHealth(profileId) {
      return request<ApplicationHealth[]>('GET', `/profiles/${enc(profileId)}/library/health`);
    },
    getDesk(profileId) {
      return request<Desk>('GET', `/profiles/${enc(profileId)}/desk`);
    },
    setApplicationStage(profileId, jobId, stage) {
      return request<ApplicationStage>('PUT', `${app(profileId, jobId)}/stage`, { stage });
    },
    resolveApplicationConflict(profileId, jobId, choice) {
      return request<SyncConflictResolved>('POST', `${app(profileId, jobId)}/conflicts/resolve`, choice);
    },
    getProfileConflicts(profileId) {
      return request<SyncConflict[]>('GET', `/profiles/${enc(profileId)}/conflicts`);
    },
    resolveProfileConflict(profileId, choice) {
      return request<SyncConflictResolved>('POST', `/profiles/${enc(profileId)}/conflicts/resolve`, choice);
    },
    getApplication(profileId, jobId) {
      return request<ApplicationDetail>('GET', `${app(profileId, jobId)}?include_quality=true`);
    },
    getClaims(profileId, jobId) {
      return request<Claim[]>('GET', `${app(profileId, jobId)}/claims`);
    },
    planClaim(profileId, jobId, number, wording) {
      return request<ClaimAcceptance>('POST', `${app(profileId, jobId)}/claims/plan`, selection(number, wording));
    },
    acceptClaim(profileId, jobId, number, wording) {
      return request<ClaimAcceptance>('POST', `${app(profileId, jobId)}/claims/accept`, selection(number, wording));
    },
    async rejectClaim(profileId, jobId, number) {
      await request<ClaimRejection>('POST', `${app(profileId, jobId)}/claims/reject`, { numbers: [number] });
    },
    async undoClaim(profileId, jobId, number, backup, force = false) {
      await edit.undoClaimRequest(profileId, jobId, number, backup, force);
    },
    claimCvOptions(profileId, jobId, number, baseRevision = null) {
      const query = baseRevision ? `?base_revision=${enc(baseRevision)}` : '';
      return request<ClaimCvOptions>('GET', `${app(profileId, jobId)}/claims/${number}/cv-options${query}`);
    },
    async saveClaimCvRevision(profileId, jobId, number, body) {
      const result = await request<RevisionId>('POST', `${app(profileId, jobId)}/claims/${number}/cv-revisions`, body);
      return result.revision;
    },
    claimRevisions(profileId, jobId) {
      return request<ClaimCvRevisions>('GET', `${app(profileId, jobId)}/claim-revisions`);
    },
    revisionTimeline(profileId, jobId) {
      return request<RevisionTimeline>('GET', `${app(profileId, jobId)}/revisions`);
    },
    async restoreRevision(profileId, jobId, version) {
      return (await request<RevisionId>('POST', `${app(profileId, jobId)}/revisions/${enc(version)}/restore`)).revision;
    },
    async openRevisionsFolder(profileId, jobId) {
      await request('POST', `${app(profileId, jobId)}/revisions/open-folder`);
    },
    revisionContent(profileId, jobId, revision) {
      return request<RevisionContent>('GET', `${app(profileId, jobId)}/revisions/${enc(revision)}/content`);
    },
    draftClaim(profileId, jobId, number, notes, confirmPaid) {
      return request<ClaimDraftOut>('POST', `${app(profileId, jobId)}/claims/${number}/draft`, { notes, confirm_paid: confirmPaid });
    },
    layoutPreview(profileId, jobId) {
      return request<LayoutPreview>('POST', `${app(profileId, jobId)}/layout-preview`);
    },
    async saveLayoutPreview(profileId, jobId, previewId) {
      return (await request<LayoutPreviewSaved>('POST', `${app(profileId, jobId)}/layout-preview/${enc(previewId)}/save`)).name;
    },
    getAnswers(profileId, jobId) {
      return request<AnswerSheet>('GET', `${app(profileId, jobId)}/answers`);
    },
    artifactUrl(profileId, jobId, name, inline = false) {
      return `${base}${app(profileId, jobId)}/artifacts/${enc(name)}${inline ? '?inline=true' : ''}`;
    },
    revisionArtifactUrl(profileId, jobId, revision, label, inline = false) {
      return `${base}${app(profileId, jobId)}/claim-revisions/${enc(revision)}/artifacts/${enc(label)}${inline ? '?inline=true' : ''}`;
    },

    async listProfiles(): Promise<ProfileSummary[]> {
      const rows = await request<WireProfileSummary[]>('GET', '/profiles');
      return rows.map((row) => ({
        id: row.id,
        name: row.name,
        usable: row.usable,
        ...(row.unusable_reason ? { unusable_reason: row.unusable_reason } : {}),
      }));
    },

    async getRememberedProfile(): Promise<string | null> {
      const preference = await request<GuiProfilePreference>('GET', '/preferences/gui-profile');
      return preference.profile_id ?? null;
    },

    async rememberProfile(profileId: string): Promise<void> {
      const result = await request<RememberProfileResponse>('PUT', '/preferences/gui-profile', { profile_id: profileId });
      if (!result.saved) throw new Error(result.warning ?? 'The preference could not be saved.');
    },

    async getStatus(profileId: string): Promise<StatusLine> {
      // Month-to-date spend: every paid call recorded for this candidate (GET /profiles/{id}/spend). The page,
      // spare-line and word figures belong to a document, so this screen-independent call leaves
      // them null; the run's own cost is supplied by the screen that is running it.
      const spend = await request<SpendSummary>('GET', `/profiles/${enc(profileId)}/spend`);
      return {
        cv_pages: null, lines_spare: null, letter_words: null, run_cost_usd: null,
        month_label: spend.month_label, month_spend_usd: spend.month_spend_usd,
        month_basis: (spend.month_basis ?? 'none') as StatusLine['month_basis'],
      };
    },

    startRun(profileId: string, body: GenerationRequest): Promise<RunStarted> {
      return request<RunStarted>('POST', `/profiles/${enc(profileId)}/runs`, body);
    },

    subscribeRun(profileId, runId, onEvent, subscribeOptions = {}) {
      const query = subscribeOptions.after ? `?after=${subscribeOptions.after}` : '';
      const source = openEvents(`${base}/profiles/${enc(profileId)}/runs/${enc(runId)}/events${query}`);
      const handle = (message: MessageEvent) => {
        const event = JSON.parse(message.data) as RunEvent;
        onEvent(event);
        if (TERMINAL_EVENTS.has(event.type)) source.close();
      };
      for (const type of ['stage', 'cache', 'spend', 'done', 'failed', 'cancelled']) {
        source.addEventListener(type, handle as EventListener);
      }
      if (subscribeOptions.onError) source.addEventListener('error', subscribeOptions.onError);
      return { close: () => source.close() };
    },

    async cancelRun(profileId: string, runId: string): Promise<void> {
      await request('POST', `/profiles/${enc(profileId)}/runs/${enc(runId)}/cancel`);
    },
  };
}
