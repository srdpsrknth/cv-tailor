/** Fixture stand-ins for the WP7 calls, held in memory so they behave like the server. */
import type { Estimate, RenderLimits, RenderRequest, RenderRevision, RunEvent, RunStatus } from './generated';
import type { EditApi } from './edit';
import { ApiError } from './http';

export interface EditMockOptions {
  /** Estimate rejects, to exercise the "cannot estimate" state. */
  failEstimate?: boolean;
}

export const MOCK_LIMITS: RenderLimits = {
  bullet_chars: 320,
  cv_pages: 2,
  letter_pages: 1,
  letter_paragraphs: 4,
  letter_words_min: 290,
  letter_words_max: 310,
  layout_presets: [
    { id: 'auto', label: 'Automatic' },
    { id: 'comfortable', label: 'Comfortable' },
    { id: 'standard', label: 'Standard' },
    { id: 'compact', label: 'Compact' },
  ],
};

/** Text that the mock's validators refuse, like the server's gap-statement rule. */
export const MOCK_GAP_PHRASE = 'I have no experience';

export function createEditMock(options: EditMockOptions, wait: () => Promise<void>): Omit<EditApi, 'restoreClaim'> {
  const revisions: RenderRevision[] = [];
  let version = 0;

  async function estimate(): Promise<Estimate> {
    await wait();
    if (options.failEstimate) throw new ApiError(400, 'invalid_request', 'The estimate could not be made.');
    return {
      ok: true,
      label: 'Estimated $0.1800–$0.2400 for a fresh draft.',
      is_estimate: true,
      cost_usd: { low: 0.18, high: 0.24 },
      expected_cost_usd: { low: 0.18, high: 0.24 },
      cache: { hit: false },
      cap: { usd: 2, high_exceeds: false, low_exceeds: false },
      prices: {},
      notes: [],
    } as Estimate;
  }

  return {
    async renderLimits() {
      await wait();
      return structuredClone(MOCK_LIMITS);
    },
    async renderSourceId() {
      await wait();
      return 'mock-source-id';
    },
    async renderRevision(_p: string, _j: string, body: RenderRequest) {
      await wait();
      if (body.expected_source_id && body.expected_source_id !== 'mock-source-id') {
        throw new ApiError(409, 'stale_source', 'The saved content changed. Review your edit against the latest version.');
      }
      const text = JSON.stringify(body.edits ?? {});
      if (text.includes(MOCK_GAP_PHRASE)) {
        throw new ApiError(422, 'render_invalid', 'The edited content failed the checks.', [
          { path: '', message: `CV: Do not state a gap or missing experience (${MOCK_GAP_PHRASE}). Fix bullet 1.` },
        ]);
      }
      version += 1;
      const id = `17959465244729${String(version).padStart(5, '0')}-${String(version).padStart(10, '0')}`;
      const revision: RenderRevision = {
        id,
        source_id: `mock-source-${version}`,
        base_source_id: 'mock-source-id',
        base_revision: null,
        layout_preset: body.layout_preset ?? 'auto',
        cv_pages: 2,
        cover_letter_pages: 1,
        cover_letter_words: 301,
        warnings: text.includes('LONGLETTER') ? ['Cover letter target is four paragraphs of 290-310 words.'] : [],
        artifacts: ['Analyst_CV.pdf', 'Analyst_CV_upload.docx', 'Analyst_cover_letter.docx'],
      };
      revisions.unshift(revision);
      return structuredClone(revision);
    },
    async renderRevisions() {
      await wait();
      return structuredClone(revisions);
    },
    renderRevisionUrl(p: string, j: string, revision: string, name: string, inline = false) {
      return `/api/v2/profiles/${p}/applications/${j}/render/revisions/${revision}/artifacts/${name}${inline ? '?inline=true' : ''}`;
    },
    async getPosting() {
      await wait();
      return 'Analytics Engineer at Nordwind Analytics GmbH. Own the dbt project on Snowflake.';
    },
    estimateRun: estimate,
    draftCvEstimate: estimate,
    async draftCv(p: string, _j: string, body) {
      await wait();
      if (body.confirm_paid !== true) throw new ApiError(428, 'confirm_paid_required', 'Confirm the paid run first.');
      return { run_id: 'b'.repeat(32), profile_id: p, events_url: '', cancel_url: '' };
    },
    async coverLetterEstimate() {
      await wait();
      return {
        provider: 'openrouter', model: 'mock/model', priced: true, calls: { min: 1, max: 3 },
        cost_usd: { low: 0.002, high: 0.012 }, label: 'Estimated $0.0020–$0.0120 for the cover letter.', prices: {},
      };
    },
    async draftCoverLetter(_p: string, j: string, body) {
      await wait();
      if (body.confirm_paid !== true) throw new ApiError(428, 'confirm_paid_required', 'Confirm the paid draft first.');
      return { job_id: j, cover_letter_page_count: 1, cover_letter_words: 300, files: [], cost_usd: 0.004, calls: 1 };
    },
    async startRun(_p: string, body) {
      await wait();
      if (body.confirm_paid !== true) throw new ApiError(428, 'confirm_paid_required', 'Confirm the paid run first.');
      return { run_id: 'a'.repeat(32), profile_id: _p, events_url: '', cancel_url: '' };
    },
    subscribeRun(_p: string, _runId: string, onEvent: (event: RunEvent) => void) {
      const timers: ReturnType<typeof setTimeout>[] = [];
      const at = new Date().toISOString();
      timers.push(setTimeout(() => onEvent({ type: 'stage', seq: 1, at, stage: 'drafting_cv', label: 'Drafting CV' }), 5));
      timers.push(setTimeout(() => onEvent({ type: 'done', seq: 2, at, data: { job_id: 'mock-new-job' } }), 15));
      return { close: () => timers.forEach(clearTimeout) };
    },
    async runStatus(profileId: string, runId: string) {
      await wait();
      return {
        run_id: runId, profile_id: profileId, state: 'finished', created_at: new Date().toISOString(),
        cancel_requested: false, last_seq: 2, outcome: { ok: true, job_id: 'mock-new-job' }, events: [],
      } as RunStatus;
    },
    async cancelRun() {
      await wait();
    },
  };
}
