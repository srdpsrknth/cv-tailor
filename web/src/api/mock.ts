import scenarios from './fixtures/scenarios.json';
import status from './fixtures/status.json';
import workspace from './fixtures/workspace.json';
import type { ApplicationDetail, ApplicationSummary, Claim, ClaimAcceptance } from './generated';
import { createEditMock } from './edit-mock';
import { createAnswersMock } from './answers-mock';
import { ApiError } from './http';
import { createNewAppMock } from './newapp-mock';
import { createConflictStore, createLibraryMock, createStageStore, type StageStore } from './mock-library';
import { createProfileSettingsMock, type ProfileMockOptions } from './profileApi';
import { createJobsMock } from './jobsmock';
import type { ApiClient, ProfileSummary, StatusLine } from './types';

type ScenarioName = keyof typeof scenarios;

export interface MockOptions {
  /** Fixture scenario; the dev/test URL parameter ?mock=<name> selects it. */
  scenario?: string;
  /** Artificial latency in ms, to exercise loading states. */
  delayMs?: number;
  /** Make rememberProfile reject, to exercise the write-failure warning. */
  failRemember?: boolean;
  /** Claim numbers whose accept fails, to exercise the error path. */
  failAccept?: number[];
  /** Undo reports that the profile changed since (409) until it is sent with `force`. */
  undoNeedsForce?: boolean;
  /** The regeneration estimate rejects. */
  failEstimate?: boolean;
  /** Profile editor and Settings mock behaviour (WP10). */
  profile?: ProfileMockOptions;
}

const clone = <T>(value: T): T => JSON.parse(JSON.stringify(value)) as T;

/**
 * Workspace data from a synthetic store (captured from the real /api/v2, see
 * web/tests/e2e/server/make_store.py), held in memory so writes behave like the server.
 */
function createWorkspaceMock(options: MockOptions, wait: () => Promise<void>, stages: StageStore) {
  const claims: Claim[] = clone(workspace.claims as Claim[]);
  const revisions: { id: string; claim: number; pages: number }[] = [];
  let backups = 0;
  const find = (n: number) => {
    const claim = claims.find((c) => c.number === n);
    if (!claim) throw new ApiError(422, 'claim_error', `No suggestion ${n}.`);
    return claim;
  };
  const plan = (n: number, wording: string | null, dryRun: boolean): ClaimAcceptance => {
    const claim = find(n);
    const text = wording ?? claim.proposed_text;
    if (claim.status === 'accepted') {
      return { accepted: [], skipped: [{ number: n, reason: 'already accepted' }], changes: [], approach: 'targeted-insert', warnings: [], backup: null, dry_run: dryRun };
    }
    return { accepted: [n], skipped: [], changes: [`#${n}: add '${text}' to ${claim.target_label}`], approach: 'targeted-insert', warnings: [], backup: null, dry_run: dryRun };
  };
  return {
    async listApplications() {
      await wait();
      return (clone(workspace.applications as ApplicationSummary[])).map((a) => ({ ...a, ...stages.get(a.job_id) }));
    },
    async getApplication(_p: string, jobId: string) {
      await wait();
      if (jobId !== workspace.detail.job_id) throw new ApiError(404, 'unknown_application', 'Application not found.');
      return { ...clone(workspace.detail as unknown as ApplicationDetail), ...stages.get(jobId) };
    },
    async getClaims() {
      await wait();
      return clone(claims);
    },
    async planClaim(_p: string, _j: string, n: number, wording: string | null) {
      await wait();
      return plan(n, wording, true);
    },
    async acceptClaim(_p: string, _j: string, n: number, wording: string | null) {
      await wait();
      if (options.failAccept?.includes(n)) throw new ApiError(422, 'claim_error', 'Writing the profile failed; the original was restored from the backup.');
      const result = plan(n, wording, false);
      backups += 1;
      const claim = find(n);
      claim.status = 'accepted';
      claim.accepted_text = wording ?? claim.proposed_text;
      claim.write = { approach: 'targeted-insert', backup: `profile.backup-20261128-1012${String(backups).padStart(2, '0')}.yaml` };
      return { ...result, backup: (claim.write as { backup: string }).backup };
    },
    async rejectClaim(_p: string, _j: string, n: number) {
      await wait();
      const claim = find(n);
      if (claim.status !== 'accepted') claim.status = 'rejected';
    },
    async undoClaim(_p: string, _j: string, n: number, _backup?: string, force = false) {
      await wait();
      if (options.undoNeedsForce && !force) {
        throw new ApiError(409, 'profile_changed', 'Your profile has changed since this was added. Restoring the backup would remove those edits.');
      }
      const claim = find(n);
      claim.status = 'pending';
      delete claim.write;
    },
    async restoreClaim(_p: string, _j: string, n: number) {
      await wait();
      const claim = find(n);
      if (claim.status !== 'rejected') return [];
      claim.status = 'pending';
      return [n];
    },
    async claimCvOptions(_p: string, _j: string, n: number) {
      await wait();
      const claim = find(n);
      if (claim.status !== 'accepted') throw new ApiError(400, 'invalid_request', 'Confirm the claim and save it to the profile first.');
      const type = (claim.attach_to as { type?: string }).type;
      const entries = type === 'skill' ? [] : ['Own end-to-end batch pipelines from ingestion through warehouse transformations to reporting consumption.'];
      return { source_id: `mock-source-${revisions.length}`, entries };
    },
    async saveClaimCvRevision(_p: string, _j: string, n: number, body: { source_id: string }) {
      await wait();
      if (body.source_id !== `mock-source-${revisions.length}`) throw new ApiError(409, 'stale_source', 'The saved CV changed. Review your edit against the latest revision.');
      const id = `17959465244729${String(revisions.length).padStart(5, '0')}-mock`;
      revisions.unshift({ id, claim: n, pages: 1 });
      return id;
    },
    async claimRevisions() {
      await wait();
      return { formats: ['PDF', 'Word', 'Text'], revisions: clone(revisions) };
    },
    // The mock keeps no Revisions folder: an empty timeline makes the workspace use its in-session view.
    async revisionTimeline() {
      await wait();
      return { folder: 'Revisions', revisions: [] };
    },
    async revisionContent() {
      await wait();
      throw new ApiError(404, 'revision_not_found', 'The mock keeps no revision content.');
    },
    async restoreRevision() {
      await wait();
      throw new ApiError(404, 'revision_not_found', 'The mock keeps no revisions to restore.');
    },
    async openRevisionsFolder() {
      await wait();
      throw new ApiError(400, 'invalid_request', 'This application has no Revisions folder yet. Save a revision first.');
    },
    async draftClaim(_p: string, _j: string, _n: number, notes: string, confirmPaid: boolean) {
      await wait();
      if (confirmPaid !== true) throw new ApiError(428, 'confirm_paid_required', 'Confirm the paid draft first.');
      if (!notes.trim()) throw new ApiError(400, 'invalid_request', 'Enter some confirmed context first.');
      return { profile_entry: `Drafted from your notes: ${notes.trim()}`, cv_bullet: 'Drafted CV bullet.', cost_usd: 0.0012, cost_estimated: false };
    },
    async layoutPreview(p: string, j: string) {
      await wait();
      return {
        preview_id: 'c'.repeat(32), pdf_url: `/api/v2/profiles/${p}/applications/${j}/layout-preview/${'c'.repeat(32)}/pdf`, report: {},
        rows: [{ label: 'Saved CV', page_count: 2, blank_tails_mm: [12, 140] }, { label: 'Balanced preview', page_count: 2, blank_tails_mm: [60, 88] }],
      };
    },
    async saveLayoutPreview() {
      await wait();
      return 'cv_balanced_preview.pdf';
    },
    async getAnswers() {
      await wait();
      return { questions: [], public_sources: [], revision: null, warnings: [], max_questions: 12 };
    },
    artifactUrl(p: string, j: string, name: string, inline = false) {
      return `/api/v2/profiles/${p}/applications/${j}/artifacts/${name}${inline ? '?inline=true' : ''}`;
    },
    revisionArtifactUrl(p: string, j: string, rev: string, label: string, inline = false) {
      return `/api/v2/profiles/${p}/applications/${j}/claim-revisions/${rev}/artifacts/${label}${inline ? '?inline=true' : ''}`;
    },
  };
}

const MEMORY_KEY = 'cvtailor.mock.remembered-profile';

function readMemory(): string | null {
  try {
    return localStorage.getItem(MEMORY_KEY);
  } catch {
    return null;
  }
}

/** A stand-in for /api/v2 that serves fixture JSON. WP3 replaces this with a fetch-based client. */
export function createMockApi(options: MockOptions = {}): ApiClient {
  const name = (options.scenario && options.scenario in scenarios ? options.scenario : 'default') as ScenarioName;
  const scenario = scenarios[name] as { profiles: ProfileSummary[]; remembered: string | null };
  const wait = () => new Promise<void>((resolve) => setTimeout(resolve, options.delayMs ?? 0));

  const stages = createStageStore();
  const conflicts = createConflictStore(options.scenario);
  const workspaceMock = createWorkspaceMock(options, wait, stages);
  return {
    ...workspaceMock,
    async getApplication(profileId: string, jobId: string) {
      return { ...(await workspaceMock.getApplication(profileId, jobId)), conflicts: structuredClone(conflicts.get(jobId) ?? []) };
    },
    ...createEditMock(options, wait),
    ...createNewAppMock(wait),
    ...createAnswersMock(options.scenario, wait),
    ...createLibraryMock(wait, stages, conflicts),
    ...createProfileSettingsMock(options.profile ?? {}, wait), // WP10
    ...createJobsMock(wait),
    async listProfiles() {
      await wait();
      return scenario.profiles.map((p) => ({ ...p }));
    },
    async getRememberedProfile() {
      await wait();
      // Browser storage stands in for <store>/preferences/gui.json (ADR 0022).
      return readMemory() ?? scenario.remembered;
    },
    async rememberProfile(profileId: string) {
      await wait();
      if (options.failRemember) throw new Error('The preference file could not be written.');
      try {
        localStorage.setItem(MEMORY_KEY, profileId);
      } catch {
        throw new Error('The preference could not be saved.');
      }
    },
    async getStatus() {
      await wait();
      return { ...(status as StatusLine) };
    },
  };
}
