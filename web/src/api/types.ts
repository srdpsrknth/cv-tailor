/**
 * Types for the web UI's data layer.
 *
 * These mirror what the real /api/v2 (WP3) will return. The frontend only displays
 * these values: it never re-implements page limits, word budgets, pricing or
 * work-authorization rules (ADR 0031, decision 2). Limits arrive with the numbers
 * they limit (for example `cv_pages.limit`).
 */

export interface ProfileSummary {
  /** Profile id, the folder name in the private store (ADR 0003). */
  id: string;
  /** Full display name of the candidate. */
  name: string;
  /** False when the profile exists but cannot be used (for example it fails validation). */
  usable: boolean;
  /** Why it is not usable, shown to the user. Present when `usable` is false. */
  unusable_reason?: string;
}

/** Values for the status line. `null` means "not known for this screen", and the segment is omitted. */
export interface StatusLine {
  cv_pages: { count: number; limit: number } | null;
  lines_spare: number | null;
  letter_words: number | null;
  /** Cost of the current run in USD, or null when no run is active. */
  run_cost_usd: number | null;
  /** Calendar month the spend is for, as a display label, for example "November". */
  month_label: string;
  /** Every paid call recorded this month: runs and drafts (WP12). */
  month_spend_usd: number;
  /**
   * Where the month's figure comes from: `reported` (the provider's own charges), `estimated`
   * (priced from token counts), `mixed`, or `none` (nothing spent). Absent from older servers.
   */
  month_basis?: 'reported' | 'estimated' | 'mixed' | 'none';
}

import type { NewAppApi } from './newapp';
import type { AnswersApi } from './answers';
import type { ProfileSettingsApi } from './profileApi';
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
  ClaimDraftOut,
  RevisionContent,
  RevisionTimeline,
  JobSearchDefaults,
  LayoutPreview,
  JobSearchPage,
  JobSearchStart,
  JobSourcesView,
  SavedSearchCreate,
  SavedSearchesView,
  CatalogueView,
  CatalogueAdded,
  JobTargetsView,
  CoverageView,
  SearchEvent,
  SearchRunStatus,
  SearchStarted,
  SourceImportPreview,
  SourceSpec,
  SourceValidation,
} from './generated';
import type { EditApi, RunSubscription } from './edit';

/**
 * The application library and workspace (WP5). Every limit, label and measurement the
 * workspace shows arrives in these responses; the UI never computes its own.
 */
export interface WorkspaceApi {
  listApplications(profileId: string): Promise<ApplicationSummary[]>;
  /** The saved application with the local PDF quality report (free, never calls a model). */
  getApplication(profileId: string, jobId: string): Promise<ApplicationDetail>;
  getClaims(profileId: string, jobId: string): Promise<Claim[]>;
  /** What accepting would change in the profile. Writes nothing. `wording` only when edited. */
  planClaim(profileId: string, jobId: string, number: number, wording: string | null): Promise<ClaimAcceptance>;
  /** Writes the profile, after a backup. Never touches a document. */
  acceptClaim(profileId: string, jobId: string, number: number, wording: string | null): Promise<ClaimAcceptance>;
  rejectClaim(profileId: string, jobId: string, number: number): Promise<void>;
  /**
   * Restore the profile backup taken when this claim was accepted. Rejects with code
   * `profile_changed` (409) when the profile was edited since; send `force` only after the
   * user confirmed losing those edits.
   */
  undoClaim(profileId: string, jobId: string, number: number, backup: string, force?: boolean): Promise<void>;
  /** `baseRevision`: null is the latest version (the default), `'original'` the original draft, else a revision id. */
  claimCvOptions(profileId: string, jobId: string, number: number, baseRevision?: string | null): Promise<ClaimCvOptions>;
  /** Approve wording and save a new CV revision, built on `base_revision` (default: the latest version). Returns the revision id. */
  saveClaimCvRevision(profileId: string, jobId: string, number: number, body: { wording: string; replace_at: number | null; source_id: string; base_revision?: string | null }): Promise<string>;
  claimRevisions(profileId: string, jobId: string): Promise<ClaimCvRevisions>;
  /** Every saved revision, claim and edit together, newest first (also fills the application's Revisions folder). */
  revisionTimeline(profileId: string, jobId: string): Promise<RevisionTimeline>;
  /** The CV and letter text a revision was rendered from, to show it in the sheet. */
  revisionContent(profileId: string, jobId: string, revision: string): Promise<RevisionContent>;
  /** Free. Save a new revision that copies a version (a revision id or `'original'`). Nothing is changed or deleted. Returns the new id. */
  restoreRevision(profileId: string, jobId: string, version: string): Promise<string>;
  /** Show the application's Revisions folder in Finder or Explorer. Works only on the computer that runs the app. */
  openRevisionsFolder(profileId: string, jobId: string): Promise<void>;
  /**
   * **Paid.** AI wording for one suggestion from the person's confirmed notes: a preview only,
   * nothing is saved. `confirmPaid` must come from an explicit confirm (WP12).
   */
  draftClaim(profileId: string, jobId: string, number: number, notes: string, confirmPaid: boolean): Promise<ClaimDraftOut>;
  /** Free. A balanced-layout preview of the saved CV, held by the server; writes nothing. */
  layoutPreview(profileId: string, jobId: string): Promise<LayoutPreview>;
  /** Save a checked preview as a separate PDF beside the original. Returns its file name. */
  saveLayoutPreview(profileId: string, jobId: string, previewId: string): Promise<string>;
  getAnswers(profileId: string, jobId: string): Promise<AnswerSheet>;
  /** Same-origin URL of a listed document; `inline` only matters for PDFs. */
  artifactUrl(profileId: string, jobId: string, name: string, inline?: boolean): string;
  revisionArtifactUrl(profileId: string, jobId: string, revision: string, label: string, inline?: boolean): string;
}

/** Library health and the Desk (WP8). Both are free, offline and read-only. */
export interface LibraryApi {
  /** Health, page counts and cost for every saved application, from the current rules. */
  libraryHealth(profileId: string): Promise<ApplicationHealth[]>;
  /** What needs the candidate: suggestions to review, stale applications, unanswered questions, setup problems. */
  getDesk(profileId: string): Promise<Desk>;
  /** Mark an application in progress, sent or not sending. Free and local; changes only a note beside it. */
  setApplicationStage(profileId: string, jobId: string, stage: ApplicationStage['stage']): Promise<ApplicationStage>;
}

/** What the shell needs: profiles, the remembered choice and the status line. */
export interface ShellApi {
  /** All profiles in the store, usable or not. */
  listProfiles(): Promise<ProfileSummary[]>;
  /** The profile id remembered from the last session, if any (ADR 0022). */
  getRememberedProfile(): Promise<string | null>;
  /** Remember the id alone. May reject; the selection stays active and the UI warns. */
  rememberProfile(profileId: string): Promise<void>;
  /** Status-line values for one candidate. */
  getStatus(profileId: string): Promise<StatusLine>;
}

/** Job search on the shared engine (WP7a). Free: reads the candidate's own boards, never calls a model. */
export interface JobsApi {
  /** The form's starting values (profile defaults) and every label the screen shows. */
  getJobDefaults(profileId: string): Promise<JobSearchDefaults>;
  /** Start a search run; follow it with `subscribeJobSearch`. */
  startJobSearch(profileId: string, body: JobSearchStart): Promise<SearchStarted>;
  subscribeJobSearch(
    profileId: string,
    runId: string,
    onEvent: (event: SearchEvent) => void,
    options?: { after?: number; onError?: (error: Event) => void },
  ): RunSubscription;
  jobSearchStatus(profileId: string, runId: string): Promise<SearchRunStatus>;
  cancelJobSearch(profileId: string, runId: string): Promise<void>;
  /** One page of a finished search, read from its snapshot (no board is read again). */
  jobSearchResults(profileId: string, runId: string, cursor?: string | null): Promise<JobSearchPage>;
  listJobSources(profileId: string): Promise<JobSourcesView>;
  validateJobSource(profileId: string, source: SourceSpec): Promise<SourceValidation>;
  addJobSource(profileId: string, source: SourceSpec, expectedRevision: string | null): Promise<JobSourcesView>;
  setJobSourceEnabled(profileId: string, sourceId: string, enabled: boolean, expectedRevision: string | null): Promise<JobSourcesView>;
  removeJobSource(profileId: string, sourceId: string, expectedRevision: string | null): Promise<JobSourcesView>;
  previewJobSourceImport(profileId: string, text: string): Promise<SourceImportPreview>;
  importJobSources(profileId: string, text: string, expectedRevision: string | null): Promise<JobSourcesView>;
  /** Public starter boards by domain and market (R3); `in_list` marks boards already added. */
  getJobCatalogue(profileId: string, filters?: { domain?: string | null; market?: string | null; q?: string | null }): Promise<CatalogueView>;
  addCatalogueBoards(profileId: string, ids: string[], expectedRevision: string | null): Promise<CatalogueAdded>;
  /** The candidate's domains and markets, or suggestions from their profile until confirmed (R31). */
  getJobTargets(profileId: string): Promise<JobTargetsView>;
  saveJobTargets(profileId: string, domains: string[], markets: string[], expectedRevision: string | null): Promise<JobTargetsView>;
  getJobCoverage(profileId: string): Promise<CoverageView>;
  listSavedSearches(profileId: string): Promise<SavedSearchesView>;
  createSavedSearch(profileId: string, body: SavedSearchCreate): Promise<SavedSearchesView>;
  deleteSavedSearch(profileId: string, searchId: string, expectedRevision: string | null): Promise<SavedSearchesView>;
}

/** The full client the app runs on: the shell, the workspace, its screens, the library, profile, settings and job search. */
export interface ApiClient extends ShellApi, WorkspaceApi, EditApi, NewAppApi, AnswersApi, LibraryApi, ProfileSettingsApi, JobsApi {}
