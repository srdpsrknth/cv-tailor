/**
 * Presentation logic for the Jobs screen (WP11). Pure functions over the /api/v2 job-search
 * response. The screen only displays what the server decided: eligibility, match reasons,
 * duplicates and expiry arrive computed, and nothing here re-ranks or scores.
 */
import type { JobResult, JobsSearchResponse, SourceFailure } from '../api/generated';

export type Tone = 'ok' | 'warn' | 'bad';

export interface EligibilityView {
  /** Visible text. Colour is never the only signal. */
  text: string;
  tone: Tone;
  /** One line saying what the status means. */
  meaning: string;
}

const ELIGIBILITY: Record<string, EligibilityView> = {
  eligible: { text: 'Eligible', tone: 'ok', meaning: 'Nothing in the posting rules you out.' },
  uncertain: { text: 'Check first', tone: 'warn', meaning: 'The posting leaves something open that decides whether you can apply.' },
  ineligible: { text: 'Not eligible', tone: 'bad', meaning: 'The posting states something that rules you out.' },
};

export function eligibilityView(value: string): EligibilityView {
  return ELIGIBILITY[value] ?? { text: 'Unknown', tone: 'warn', meaning: 'The server returned an eligibility this screen does not know.' };
}

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

/** "3 match reasons" / "No named match reasons". A count of named reasons, never a score or a percentage. */
export function matchCountLabel(count: number): string {
  return count <= 0 ? 'No named match reasons' : plural(count, 'match reason');
}

/** The one-line summary under a result's title: reasons, blockers and unknowns as counts. */
export function signalSummary(result: Pick<JobResult, 'match_count' | 'blockers' | 'unknowns'>): string {
  const parts = [matchCountLabel(result.match_count)];
  if (result.blockers.length) parts.push(plural(result.blockers.length, 'blocker'));
  if (result.unknowns.length) parts.push(`${result.unknowns.length} not stated`);
  return parts.join(' · ');
}

/** "Posted 20 Nov 2026" (UTC, so the label never shifts with the viewer's zone), or an honest absence. */
export function postedLabel(iso: string | null | undefined): string {
  if (!iso) return 'Posted date not given';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return 'Posted date not given';
  const text = date.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' });
  return `Posted ${text}`;
}

/** The expiry verdict in words, or null when the server gave none or the posting is simply live. */
export function expiryLabel(expiry: JobResult['expiry']): string | null {
  if (!expiry) return null;
  switch (expiry.status) {
    case 'new': return 'First seen in this search';
    case 'active': return 'Still listed since your last search';
    case 'disappeared': return 'No longer listed by its source';
    default: return expiry.status;
  }
}

/** Where a posting was read, always saying "sample" for sample boards. */
export function sourceTagText(result: Pick<JobResult, 'is_sample' | 'source_label'>): string {
  return result.is_sample ? 'Sample board' : result.source_label;
}

export function failureText(failure: SourceFailure): string {
  return `${failure.label} could not be read: ${failure.message}`;
}

/** The line above the results: what was read and what was left out, in plain counts. */
export function searchSummary(response: Pick<JobsSearchResponse, 'results' | 'jobs_read' | 'duplicates_removed' | 'not_shown'>): string {
  const shown = response.results.length;
  const parts = [`${plural(shown, 'posting')} shown`, `${plural(response.jobs_read, 'posting')} read`];
  if (response.duplicates_removed) parts.push(`${plural(response.duplicates_removed, 'duplicate')} merged`);
  if (response.not_shown) parts.push(`${response.not_shown} left out (not eligible, or missing a keyword)`);
  return parts.join(' · ');
}

export interface FormValues {
  keywords: string;
  country: string;
  city: string;
  remote: boolean;
  limit: string;
  includeIneligible: boolean;
}

export const LIMIT_MIN = 1;
export const LIMIT_MAX = 200;

/** Field errors for the search form. The server rejects an unknown country; the limit is checked here only for range. */
export function validateForm(values: FormValues): { limit?: string } {
  const text = values.limit.trim();
  if (text === '') return { limit: `Enter a number from ${LIMIT_MIN} to ${LIMIT_MAX}.` };
  const n = Number(text);
  if (!Number.isInteger(n) || n < LIMIT_MIN || n > LIMIT_MAX) return { limit: `Enter a whole number from ${LIMIT_MIN} to ${LIMIT_MAX}.` };
  return {};
}

export function toRequest(values: FormValues) {
  return {
    keywords: values.keywords.trim(),
    country: values.country.trim(),
    city: values.city.trim(),
    remote: values.remote,
    limit: Number(values.limit),
    include_ineligible: values.includeIneligible,
  };
}

/** What the "Use this posting" button promises, so a posting without text is not a surprise. */
export function useHint(result: Pick<JobResult, 'has_description' | 'handoff'>): string {
  const bits: string[] = [];
  if (!result.has_description) bits.push('The source published no description, so you will paste it.');
  if (!result.handoff.work_country) bits.push('The source did not verify a country, so you will choose it.');
  return bits.join(' ');
}
