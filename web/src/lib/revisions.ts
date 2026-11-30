/**
 * Which saved version of an application the workspace shows (pure functions).
 *
 * The server lists every revision (a suggestion used in the CV, or an edit that was re-rendered)
 * newest first, numbered oldest = 1 across both kinds, which is also the `revNN` in the
 * application's `Revisions` folder. The workspace shows the newest one unless the person picks
 * another or the original draft. The numbers and labels are the server's; nothing here counts.
 */
import type { RevisionEntry } from '../api/generated';

/** What the person chose: follow the newest revision, the original draft, or one revision by id. */
export type VersionChoice = 'auto' | 'original' | string;

/** The revision to show: the chosen one, the newest for `auto`, or null for the original draft. */
export function shownRevision(timeline: RevisionEntry[], choice: VersionChoice): RevisionEntry | null {
  if (choice === 'original') return null;
  if (choice === 'auto') return timeline[0] ?? null;
  return timeline.find((r) => r.id === choice) ?? timeline[0] ?? null;
}

export const isLatest = (timeline: RevisionEntry[], revision: RevisionEntry): boolean => timeline[0]?.id === revision.id;

/** "30 Nov 14:03", in the viewer's time zone. */
export function savedLabel(savedAt: string): string {
  const at = new Date(savedAt);
  if (Number.isNaN(at.getTime())) return '';
  const date = at.toLocaleDateString('en-GB', { day: 'numeric', month: 'short' });
  const time = at.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit', hour12: false });
  return `${date} ${time}`;
}

/** "with S1" or "edited": the server's folder label, spoken for people. */
export const kindLabel = (revision: RevisionEntry): string => (revision.kind === 'claim' && revision.claim != null ? `with S${revision.claim}` : 'edited');

/** The PDF version select's value for a revision, matching the existing option values. */
export const pdfToken = (revision: RevisionEntry | null): string =>
  revision === null ? 'original' : revision.kind === 'render' ? `render:${revision.id}` : revision.id;

/** The revision id a PDF select value names, or null for the original draft. */
export const idOfToken = (token: string): string | null => (token === 'original' ? null : token.replace(/^render:/, ''));

/** "Revision 2, with S1, 30 Nov 14:03 (latest)" */
export function optionLabel(timeline: RevisionEntry[], revision: RevisionEntry): string {
  const when = savedLabel(revision.saved_at);
  return `Revision ${revision.number}, ${kindLabel(revision)}${when ? `, ${when}` : ''}${isLatest(timeline, revision) ? ' (latest)' : ''}`;
}

/** The line above the document: what is shown, when it was saved, and that the original is kept. */
export function bannerText(timeline: RevisionEntry[], revision: RevisionEntry, subject: 'cv' | 'letter' = 'cv'): string {
  const when = savedLabel(revision.saved_at);
  const latest = isLatest(timeline, revision) ? 'latest, ' : '';
  const what = subject === 'letter' ? 'the cover letter of revision' : 'revision';
  return `Showing ${what} ${revision.number} (${latest}${kindLabel(revision)})${when ? `, saved ${when}` : ''}. The original draft is kept.`;
}

/** The line when the original draft is shown although revisions exist. */
export function originalBannerText(timeline: RevisionEntry[]): string {
  const newest = timeline[0];
  return newest
    ? `Showing the original draft. Revision ${newest.number} (${kindLabel(newest)}) is the newest saved version.`
    : 'Showing the original draft.';
}

/** Pages of a revision's PDF as a headline, e.g. "2 of 2 pages", given the limit the server reports. */
export function pagesHeadline(pages: number, limit: number | null): string {
  const unit = (n: number) => (n === 1 ? 'page' : 'pages');
  if (limit === null) return `${pages} ${unit(pages)}`;
  return pages <= limit ? `${pages} of ${limit} ${unit(limit)}` : `${pages} ${unit(pages)}, over the ${limit}-page limit`;
}

type Json = Record<string, unknown>;
const isObj = (v: unknown): v is Json => typeof v === 'object' && v !== null && !Array.isArray(v);

/** The cover letter's paragraphs of a saved content object, for comparing two versions. */
export function letterParagraphs(content: unknown): string[] {
  const letter = isObj(content) && isObj(content.cover_letter) ? content.cover_letter : {};
  return Array.isArray(letter.paragraphs) ? (letter.paragraphs as unknown[]).map(String) : [];
}

/** True when the revision's letter text differs from the original's. */
export const letterChanged = (original: unknown, revised: unknown): boolean =>
  JSON.stringify(letterParagraphs(original)) !== JSON.stringify(letterParagraphs(revised));
