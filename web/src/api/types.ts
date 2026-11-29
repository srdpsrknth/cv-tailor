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
  month_spend_usd: number;
}

export interface ApiClient {
  /** All profiles in the store, usable or not. */
  listProfiles(): Promise<ProfileSummary[]>;
  /** The profile id remembered from the last session, if any (ADR 0022). */
  getRememberedProfile(): Promise<string | null>;
  /** Remember the id alone. May reject; the selection stays active and the UI warns. */
  rememberProfile(profileId: string): Promise<void>;
  /** Status-line values for one candidate. */
  getStatus(profileId: string): Promise<StatusLine>;
}
