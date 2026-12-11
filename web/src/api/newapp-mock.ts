/**
 * The fixture mock for the New application screen (`?api=mock`). Synthetic data only.
 * It validates a posting like the server does, then replays a scripted run with timers.
 * A posting containing FAIL-RUN, CAP-REACHED or SLOW-RUN picks the matching ending, so the
 * designed states can be seen without a server. Nothing here is a source of truth for rules.
 */
import { ApiError } from './http';
import type { EstimateView, NewAppApi, RunEvent, RunStatus, WorkRule } from './newapp';

const STAGES: Record<string, string> = {
  reading_posting: 'Reading the posting',
  checking_cache: 'Checking for a stored generation',
  drafting_cv: 'Drafting CV',
  validating_cv: 'Validating CV',
  drafting_cover_letter: 'Drafting cover letter',
  validating_cover_letter: 'Validating cover letter',
  layout_attempt: 'Rendering CV PDF',
  shortening: 'Shortening CV',
  rendering_cover_letter: 'Rendering cover letter (Word and PDF)',
  rendering_autofill: 'Rendering autofill CV (Word and text)',
  saving: 'Saving the application',
};

const RULES: Record<string, WorkRule> = {
  netherlands: { country: 'Netherlands', kind: 'override', headline: 'Netherlands: your profile has a rule for this country', cv: 'The CV states your work authorization as “EU Blue Card holder”.', letter: 'The cover letter has no immigration or sponsorship wording.', basis: 'Blue Card issued 2025', requires_employer_support: false },
  germany: { country: 'Germany', kind: 'home', headline: 'Germany: a home country in your profile', cv: 'The CV carries no immigration text.', letter: 'The cover letter has no immigration or sponsorship wording.', requires_employer_support: false },
};

interface MockRun { status: RunStatus; listeners: Set<(e: RunEvent) => void>; timers: ReturnType<typeof setTimeout>[]; cancelled: boolean }

export function createNewAppMock(wait: () => Promise<void>): Pick<NewAppApi, keyof NewAppApi> {
  const runs = new Map<string, MockRun>();
  let counter = 0;
  let monthSpend = 0.82;

  const emit = (run: MockRun, partial: { type: string } & Record<string, unknown>) => {
    const event: RunEvent = { ...partial, seq: run.status.last_seq + 1, at: new Date().toISOString() };
    run.status.last_seq = event.seq;
    run.status.events = [...(run.status.events ?? []), event];
    run.listeners.forEach((l) => l(event));
  };
  const spend = (usd: number, cap = 2) => ({ usd, calls: 1, source: 'reported', is_estimate: false, label: `$${usd.toFixed(4)} reported by the provider`, cap_usd: cap });

  return {
    async parsePosting(_p, text) {
      await wait();
      const t = text.trim();
      const command = /^(python\s+)?cvtailor(\.py)?\s+(--|generate)/i.test(t);
      const lines = t.split('\n').filter((l) => l.trim());
      const valid = !command && t.length >= 50;
      const message = command
        ? 'The job description starts with a CV Tailor command. The clipboard may contain the command instead of the posting.'
        : t.length < 50 ? `Job description is too short (${t.length} characters). Paste the full posting; at least 50 characters.` : null;
      const first = lines[0] ?? '';
      const [role, company] = first.split(/,\s+/);
      return { valid, message, characters: t.length, lines: lines.length, minimum: 50, company: valid ? (company ?? null) : null, role: valid ? (role ?? null) : null, work_country: /germany/i.test(t.slice(0, 200)) ? 'Germany' : null };
    },
    async importUrl(_p, url) {
      await wait();
      // Synthetic: a link containing "robots", "private" or "pdf" shows the matching refusal.
      const refuse = (reason: string, message: string) => {
        throw new ApiError(422, 'import_refused', message, [{ path: 'url', message }]);
      };
      if (/robots/i.test(url)) refuse('robots_disallowed', 'This site does not allow automated reading of this page. Copy the text from the posting instead.');
      if (/private|localhost|127\.0\.0\.1/i.test(url)) refuse('private_address', 'This link points to a private or local network address, which is never read. Paste the posting text instead.');
      if (/\.pdf$/i.test(url)) refuse('wrong_type', 'The link is not a web page (for example a PDF or an image). Copy the posting text instead.');
      if (!/^https?:\/\//i.test(url.trim())) refuse('invalid_url', 'This is not a web address CV Tailor can read. Check the link, or paste the posting text instead.');
      const host = new URL(url.trim()).hostname;
      const text = /plain/i.test(url);
      return {
        title: 'Clinical Data Analyst', company: text ? '' : 'Examplepharma', location: text ? '' : 'Basel, Switzerland',
        country: text ? '' : 'CH', country_name: text ? '' : 'Switzerland',
        description: 'Clinical Data Analyst\n\nExamplepharma runs phase II and III trials across Europe. You will clean, review and report clinical trial data.\n\nWhat you bring\n- SQL and R or SAS\n- Two years in a CRO or sponsor\n- Fluent English; German is a plus',
        date_posted: text ? null : '2026-12-02', valid_through: text ? null : '2027-01-31', employment_type: text ? '' : 'Full-time',
        salary: text ? '' : 'CHF 95,000–110,000 per year', url: url.trim(), remote: false, method: text ? 'text' : 'json-ld',
        notes: text ? ['This page has no structured job data, so its text was read. Check the posting text and the details before you use them.'] : [],
        final_url: url.trim(), redirects: 0, extractor_version: 1,
        provenance: { url: url.trim(), source: `${host} (pasted link)`, posted_at: text ? null : '2026-12-02', transferred_at: new Date().toISOString().replace(/\.\d{3}Z$/, '+00:00') },
      };
    },
    async newOptions() {
      await wait();
      return {
        countries: [{ name: 'Netherlands', code: 'NL', source: 'profile' }, { name: 'Germany', code: 'DE', source: 'profile' }, { name: 'Ireland', code: 'IE', source: 'common' }],
        layouts: [
          { id: 'automatic', label: 'Automatic', balance_cv_pages: false, help: 'One layout pass; the CV is shortened only if it overflows the page limit.' },
          { id: 'balanced', label: 'Balanced page breaks', balance_cv_pages: true, help: 'Tries more ways to distribute the CV across its pages. It may take longer to render.' },
        ],
      };
    },
    async workRule(_p, country) {
      await wait();
      return RULES[country.trim().toLowerCase()] ?? { country, kind: country.trim() ? 'other' : 'unspecified', headline: country.trim() ? `${country}: no special rule in your profile` : 'No country chosen', cv: 'The CV carries no immigration text.', letter: 'The cover letter addresses employer sponsorship and permit support.' };
    },
    async listModels() {
      await wait();
      return { provider: 'openrouter', default_model: 'synthetic/model-a', models: [{ id: 'synthetic/model-a', tier: 'economy', label: 'Synthetic Model A (selected)', guidance: 'A stand-in model for design work.', input_per_1m: 0.1, output_per_1m: 0.5 }] };
    },
    async runVocabulary() {
      await wait();
      return { types: {}, stages: STAGES, terminal_types: ['done', 'failed', 'cancelled'] };
    },
    async estimate(_p, input) {
      await wait();
      const free = /CACHE-HIT/.test(input.job_description);
      const view: EstimateView = {
        label: free ? 'Free: a stored generation would be reused.' : 'Estimated $0.18–$0.24 for a fresh draft.',
        is_estimate: true,
        cost_usd: { low: 0.18, high: 0.24 },
        expected_cost_usd: free ? { low: 0, high: 0 } : { low: 0.18, high: 0.24 },
        cache: free
          ? { hit: true, use_cache: true, reason: 'A stored, validated generation would be reused: no paid calls.' }
          : { hit: false, use_cache: true, reason: 'No stored generation matches this posting, profile, prompts and model.' },
        cap: { configured: true, usd: 2, low_exceeds: false, high_exceeds: false },
        prices: { provider: 'openrouter', verified_on: '2026-10-26', age_days: 34, max_age_days: 62, stale: false, message: null },
        notes: ['Input tokens are approximate (4 characters per token).', 'The provider’s own reported charge replaces this estimate once the run starts.'],
        provider: 'openrouter',
        models: { cv: input.model ?? 'synthetic/model-a', cover_letter: input.model ?? 'synthetic/model-a' },
      };
      return view;
    },
    async startRun(profileId, body) {
      await wait();
      if (body.confirm_paid !== true) throw new ApiError(428, 'confirm_paid_required', 'This action may call the AI provider and cost money. Confirm it to continue.');
      counter += 1;
      const runId = String(counter).padStart(32, '0');
      const run: MockRun = {
        status: { run_id: runId, profile_id: profileId, state: 'running', created_at: new Date().toISOString(), cancel_requested: false, last_seq: 0, outcome: null, events: [] },
        listeners: new Set(), timers: [], cancelled: false,
      };
      runs.set(runId, run);
      const text = body.job_description;
      const plan: [string, number][] = [['reading_posting', 0], ['checking_cache', 0], ['drafting_cv', 0.07], ['drafting_cover_letter', 0.05], ['layout_attempt', 0], ['rendering_cover_letter', 0], ['saving', 0]];
      const step = /SLOW-RUN/.test(text) ? 4000 : 700;
      let total = 0;
      plan.forEach(([stage, cost], index) => {
        run.timers.push(setTimeout(() => {
          if (run.cancelled) return;
          if (/FAIL-RUN/.test(text) && stage === 'drafting_cover_letter') {
            emit(run, { type: 'failed', spend: spend(total), data: { job_id: null, drafts_saved: false, error: 'The cover letter did not pass validation after 3 attempts.' } });
            run.status.state = 'finished';
            run.status.outcome = { ok: false, error: 'The cover letter did not pass validation after 3 attempts.', error_code: 'generation_failed', drafts_saved: false };
            return;
          }
          if (/CAP-REACHED/.test(text) && stage === 'drafting_cover_letter') {
            const msg = 'Cost cap reached: $2.010000 spent against CVTAILOR_MAX_COST_USD=$2.000000 after 3 call(s). No further requests were made.';
            emit(run, { type: 'failed', spend: spend(2.01), data: { job_id: 'mock_capped', drafts_saved: true, error: msg } });
            run.status.state = 'finished';
            run.status.outcome = { ok: false, error: msg, error_code: 'budget_exceeded', drafts_saved: true, job_id: 'mock_capped' };
            return;
          }
          total += cost;
          emit(run, { type: 'stage', stage, label: STAGES[stage], attempt: null, max_attempts: null, spend: spend(total), data: {} });
          if (index === plan.length - 1) {
            run.timers.push(setTimeout(() => {
              if (run.cancelled) return;
              emit(run, { type: 'done', spend: spend(total), data: { job_id: 'mock_job', cache_hit: false, cv_page_count: 2, cover_letter_page_count: 1, message: '' } });
              run.status.state = 'finished';
              run.status.outcome = { ok: true, job_id: 'mock_job', error: '', drafts_saved: true };
              monthSpend += total;
            }, step));
          }
        }, step * (index + 1)));
      });
      return { run_id: runId, profile_id: profileId, events_url: '', cancel_url: '' };
    },
    async getRun(_p, runId) {
      await wait();
      const run = runs.get(runId);
      if (!run) throw new ApiError(404, 'unknown_run', 'No such run for this profile. Runs are kept until the server restarts.');
      return JSON.parse(JSON.stringify(run.status)) as RunStatus;
    },
    async listRuns() {
      await wait();
      return [...runs.values()].map((r) => ({ ...r.status, events: [] }));
    },
    subscribeRun(_p, runId, onEvent, options = {}) {
      const run = runs.get(runId);
      if (!run) return { close() {} };
      const listener = (e: RunEvent) => onEvent(e);
      for (const e of run.status.events ?? []) if (e.seq > (options.after ?? 0)) queueMicrotask(() => onEvent(e));
      run.listeners.add(listener);
      return { close: () => run.listeners.delete(listener) };
    },
    async cancelRun(_p, runId) {
      await wait();
      const run = runs.get(runId);
      if (!run || run.status.state === 'finished') return;
      run.cancelled = true;
      run.status.cancel_requested = true;
      run.timers.forEach(clearTimeout);
      run.timers.push(setTimeout(() => {
        emit(run, { type: 'cancelled', spend: spend(0.07), data: { job_id: null, drafts_saved: false, message: 'Cancelled before the next provider call.' } });
        run.status.state = 'finished';
        run.status.outcome = { ok: false, cancelled: true, error: '', error_code: 'cancelled', drafts_saved: false };
      }, 300));
    },
    async getSpend(_p, jobId) {
      await wait();
      return {
        month_label: 'November', month_spend_usd: monthSpend, month_basis: 'reported', applications_counted: 3,
        run_job_id: jobId ?? null, run_cost_usd: jobId ? 0.21 : null,
        scope_note: 'Counts every paid call recorded in this candidate’s applications.',
      };
    },
  };
}
