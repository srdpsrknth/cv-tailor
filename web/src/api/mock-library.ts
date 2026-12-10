import workspace from './fixtures/workspace.json';
import { ApiError } from './http';
import type { ApplicationHealth, ApplicationStage, Desk, SyncConflict } from './generated';
import type { LibraryApi } from './types';

const clone = <T>(value: T): T => JSON.parse(JSON.stringify(value)) as T;

/** Library health and Desk for the fixture mock (synthetic; the real data comes from /api/v2). */
export type StageStore = Map<string, ApplicationStage>;

/** The stages set so far, shared by the application list and the Desk so a change shows everywhere. */
export const createStageStore = (): StageStore => new Map();

/** Sync conflicts by job id (`profile` for the profile folder); filled only by the `sync-conflict` scenario. */
export type ConflictStore = Map<string, SyncConflict[]>;

const PROFILE_KEY = 'profile';

/** The `?mock=sync-conflict` scenario: the newest application and the profile were changed on two devices. */
export function createConflictStore(scenario: string | undefined): ConflictStore {
  const store: ConflictStore = new Map();
  if (scenario !== 'sync-conflict') return store;
  const newest = [...(workspace.applications as { job_id: string; created_at: string }[])]
    .sort((a, b) => b.created_at.localeCompare(a.created_at))[0];
  store.set(newest.job_id, [
    { file: 'source/content.json', copy_file: 'source/content-DESKTOP-AB12CD3.json', label: 'CV and cover letter content',
      device: 'DESKTOP-AB12CD3', file_modified: '2026-12-09T18:20:00+00:00', copy_modified: '2026-12-09T18:45:00+00:00', newer: 'copy' },
  ]);
  store.set(PROFILE_KEY, [
    { file: 'profile.yaml', copy_file: 'profile-Janes-MacBook-Pro.yaml', label: 'Profile',
      device: 'Janes-MacBook-Pro', file_modified: '2026-12-08T09:00:00+00:00', copy_modified: '2026-12-08T09:05:00+00:00', newer: 'copy' },
  ]);
  return store;
}

function settle(conflicts: ConflictStore, key: string, choice: { file: string; copy_file: string; keep: 'file' | 'copy' }) {
  const rows = conflicts.get(key) ?? [];
  const found = rows.find((c) => c.file === choice.file && c.copy_file === choice.copy_file);
  if (!found) throw new ApiError(409, 'sync_conflict_gone', 'That sync conflict is no longer there. Reload to see the current files.');
  const left = rows.filter((c) => c !== found);
  conflicts.set(key, left);
  const folder = choice.file.includes('/') ? `${choice.file.slice(0, choice.file.lastIndexOf('/'))}/conflicts` : 'conflicts';
  const moved = choice.keep === 'file' ? found.copy_file : found.file;
  return { kept: choice.file, backup: `${folder}/20261210T093000Z-${moved.slice(moved.lastIndexOf('/') + 1)}`, conflicts: clone(left) };
}

export function createLibraryMock(
  wait: () => Promise<void>, stages: StageStore = createStageStore(), conflicts: ConflictStore = createConflictStore(undefined),
): LibraryApi {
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
      return clone(health).map((row) => ({ ...row, conflicts: clone(conflicts.get(row.job_id) ?? []) }));
    },
    async getDesk() {
      await wait();
      // Like the server: only in-progress applications are listed (the mock has none old enough to group).
      const open = (item: { job_id: string }) => (stages.get(item.job_id)?.stage ?? 'in_progress') === 'in_progress';
      const copy = clone(desk);
      const conflicted = [older, newer]
        .filter((a) => (conflicts.get(a.job_id) ?? []).length > 0)
        .map((a) => ({ job_id: a.job_id, company: a.company, title: a.title, created_at: a.created_at, files: clone(conflicts.get(a.job_id)!) }));
      return {
        ...copy, suggestions: copy.suggestions.filter(open), stale: copy.stale.filter(open),
        answers: copy.answers.filter(open), older: [], older_after_days: 30, conflicts: conflicted,
      };
    },
    async setApplicationStage(_p, jobId, stage) {
      await wait();
      const saved: ApplicationStage = { stage, stage_changed_at: new Date().toISOString() };
      stages.set(jobId, saved);
      return { ...saved };
    },
    async resolveApplicationConflict(_p, jobId, choice) {
      await wait();
      return settle(conflicts, jobId, choice);
    },
    async getProfileConflicts() {
      await wait();
      return clone(conflicts.get(PROFILE_KEY) ?? []);
    },
    async resolveProfileConflict(_p, choice) {
      await wait();
      return settle(conflicts, PROFILE_KEY, choice);
    },
  };
}
