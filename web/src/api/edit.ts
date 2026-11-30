/**
 * The calls WP7 adds: re-render with edits, revision history, un-dismiss and regenerate.
 *
 * Kept in its own file so the shared `types.ts` and `http.ts` change by one line each.
 * Nothing here holds a limit or a price: both arrive in the responses.
 */
import type {
  CoverLetterDraftOut,
  CoverLetterEstimate,
  DraftCvRequest,
  Estimate,
  GenerationInput,
  GenerationRequest,
  PostingText,
  RenderLimits,
  RenderRequest,
  RenderRevision,
  RenderRevisions,
  RunEvent,
  RunStarted,
  RunStatus,
  ClaimRestoration,
  ClaimUndo,
} from './generated';

export interface RunSubscription {
  close(): void;
}

export interface EditApi {
  /** The limits and density presets the editing screen shows. */
  renderLimits(profileId: string, jobId: string): Promise<RenderLimits>;
  /**
   * Identifier of the saved content an edit starts from, sent back so a stale edit is refused.
   * `baseRevision`: null is the latest version, `'original'` the original draft, else a revision id.
   */
  renderSourceId(profileId: string, jobId: string, baseRevision?: string | null): Promise<string>;
  /** Free. Applies the edits, runs the validators and saves a new revision; never overwrites. */
  renderRevision(profileId: string, jobId: string, body: RenderRequest): Promise<RenderRevision>;
  renderRevisions(profileId: string, jobId: string): Promise<RenderRevision[]>;
  /** Same-origin URL of one file of a render revision; `inline` only matters for a PDF. */
  renderRevisionUrl(profileId: string, jobId: string, revision: string, name: string, inline?: boolean): string;
  /** Set a dismissed suggestion back to pending. */
  restoreClaim(profileId: string, jobId: string, number: number): Promise<number[]>;
  /** The saved posting text, for a regeneration. */
  getPosting(profileId: string, jobId: string): Promise<string>;
  /** Free: the cost range, cap and cache state of a run with this input. */
  estimateRun(profileId: string, input: GenerationInput): Promise<Estimate>;
  /** Paid. `confirm_paid` must be true, from an explicit user action. */
  startRun(profileId: string, body: GenerationRequest): Promise<RunStarted>;
  subscribeRun(
    profileId: string,
    runId: string,
    onEvent: (event: RunEvent) => void,
    options?: { after?: number; onError?: (error: Event) => void },
  ): RunSubscription;
  cancelRun(profileId: string, runId: string): Promise<void>;
  /** The run's state and outcome (its new application's id), once its stream has ended. */
  runStatus(profileId: string, runId: string): Promise<RunStatus>;
  /** Free: what drafting a first CV and letter for an answers-only application would cost (WP12). */
  draftCvEstimate(profileId: string, jobId: string, model?: string | null): Promise<Estimate>;
  /**
   * **Paid.** Draft a CV and cover letter for an answers-only application, into a new linked
   * application that carries its answers. `body.confirm_paid` must come from an explicit confirm.
   */
  draftCv(profileId: string, jobId: string, body: DraftCvRequest): Promise<RunStarted>;
  /** Free: what drafting the missing letter of a "CV only" application would cost. */
  coverLetterEstimate(profileId: string, jobId: string): Promise<CoverLetterEstimate>;
  /** **Paid.** Draft, check and save the missing letter. `confirm_paid` must come from an explicit confirm. */
  draftCoverLetter(profileId: string, jobId: string, body: { confirm_paid: boolean }): Promise<CoverLetterDraftOut>;
}

type Request = <T>(method: string, path: string, body?: unknown) => Promise<T>;

const enc = encodeURIComponent;

/** The free calls, over the shared `request` and the API's base URL. */
export function createEditEndpoints(request: Request, base: string) {
  const app = (profileId: string, jobId: string) => `/profiles/${enc(profileId)}/applications/${enc(jobId)}`;
  return {
    renderLimits: (profileId: string, jobId: string) => request<RenderLimits>('GET', `${app(profileId, jobId)}/render/limits`),
    async renderSourceId(profileId: string, jobId: string, baseRevision: string | null = null) {
      const query = baseRevision ? `?base_revision=${enc(baseRevision)}` : '';
      return (await request<{ source_id: string }>('GET', `${app(profileId, jobId)}/render/source-id${query}`)).source_id;
    },
    renderRevision: (profileId: string, jobId: string, body: RenderRequest) =>
      request<RenderRevision>('POST', `${app(profileId, jobId)}/render/revisions`, body),
    async renderRevisions(profileId: string, jobId: string) {
      return (await request<RenderRevisions>('GET', `${app(profileId, jobId)}/render/revisions`)).revisions;
    },
    renderRevisionUrl: (profileId: string, jobId: string, revision: string, name: string, inline = false) =>
      `${base}${app(profileId, jobId)}/render/revisions/${enc(revision)}/artifacts/${enc(name)}${inline ? '?inline=true' : ''}`,
    async restoreClaim(profileId: string, jobId: string, number: number) {
      return (await request<ClaimRestoration>('POST', `${app(profileId, jobId)}/claims/${number}/restore`)).restored;
    },
    async getPosting(profileId: string, jobId: string) {
      return (await request<PostingText>('GET', `${app(profileId, jobId)}/posting`)).text;
    },
    runStatus: (profileId: string, runId: string) => request<RunStatus>('GET', `/profiles/${enc(profileId)}/runs/${enc(runId)}`),
    estimateRun: (profileId: string, input: GenerationInput) => request<Estimate>('POST', `/profiles/${enc(profileId)}/estimate`, input),
    draftCvEstimate: (profileId: string, jobId: string, model: string | null = null) =>
      request<Estimate>('POST', `${app(profileId, jobId)}/draft-cv/estimate`, { model }),
    draftCv: (profileId: string, jobId: string, body: DraftCvRequest) =>
      request<RunStarted>('POST', `${app(profileId, jobId)}/draft-cv`, body),
    coverLetterEstimate: (profileId: string, jobId: string) =>
      request<CoverLetterEstimate>('POST', `${app(profileId, jobId)}/cover-letter/estimate`),
    draftCoverLetter: (profileId: string, jobId: string, body: { confirm_paid: boolean }) =>
      request<CoverLetterDraftOut>('POST', `${app(profileId, jobId)}/cover-letter`, body),
    undoClaimRequest: (profileId: string, jobId: string, number: number, backup: string, force: boolean) =>
      request<ClaimUndo>('POST', `${app(profileId, jobId)}/claims/${number}/undo`, { backup, force }),
  };
}
