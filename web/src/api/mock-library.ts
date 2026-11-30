import workspace from './fixtures/workspace.json';
import type { ApplicationHealth, ApplicationStage, Desk } from './generated';
import type { LibraryApi } from './types';

const clone = <T>(value: T): T => JSON.parse(JSON.stringify(value)) as T;

/** Library health and Desk for the fixture mock (synthetic; the real data comes from /api/v2). */
export type StageStore = Map<string, ApplicationStage>;

/** The stages set so far, shared by the application list and the Desk so a change shows everywhere. */
export const createStageStore = (): StageStore => new Map();

export function createLibraryMock(wait: () => Promise<void>, stages: StageStore = createStageStore()): LibraryApi {
  const [older, newer] = [...(workspace.applications as { job_id: string; company: string; title: string; created_at: string }[])]
    .sort((a, b) => a.created_at.localeCompare(b.created_at));
  const health: ApplicationHealth[] = [
    { job_id: newer.job_id, health: 'current', note: 'Matches your current profile and rules.', problems: [], stale_reasons: [], country: 'Germany', cv_pages: 2, cv_page_limit: 2, letter_pages: 1, letter_page_limit: 1, cost_usd: 0.21 },
    { job_id: older.job_id, health: 'stale', note: 'Your profile changed after this draft.', problems: [], stale_reasons: ['Your profile changed after this draft.'], country: 'United Kingdom', cv_pages: 2, cv_page_limit: 2, letter_pages: 1, letter_page_limit: 1, cost_usd: null },
  ];
  const desk: Desk = {
    suggestions: [{ job_id: newer.job_id, company: newer.company, title: newer.title, created_at: newer.created_at, pending: 3, total: 4 }],
    stale: [{ job_id: older.job_id, company: older.company, title: older.title, created_at: older.created_at, reason: 'Your profile changed after this draft.' }],
    answers: [],
    setup: [{ id: 'api-key-unverified', status: 'unverified', title: 'API key is set but not verified', detail: 'Checking contacts the provider; it does not generate anything.', fix: '' }],
  };
  return {
    async libraryHealth() {
      await wait();
      return clone(health);
    },
    async getDesk() {
      await wait();
      // Like the server: only in-progress applications are listed (the mock has none old enough to group).
      const open = (item: { job_id: string }) => (stages.get(item.job_id)?.stage ?? 'in_progress') === 'in_progress';
      const copy = clone(desk);
      return {
        ...copy, suggestions: copy.suggestions.filter(open), stale: copy.stale.filter(open),
        answers: copy.answers.filter(open), older: [], older_after_days: 30,
      };
    },
    async setApplicationStage(_p, jobId, stage) {
      await wait();
      const saved: ApplicationStage = { stage, stage_changed_at: new Date().toISOString() };
      stages.set(jobId, saved);
      return { ...saved };
    },
  };
}
