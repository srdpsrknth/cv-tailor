/**
 * Which saved version of an application the workspace shows (pure functions).
 *
 * The versions form one chain (ADR 0032). The server lists every revision (a suggestion used in the
 * CV, an edit that was re-rendered, or a restored copy) newest first, numbered oldest = 1 in
 * creation order, which is also the `revNN` in the application's `Revisions` folder. Each says which
 * version it was built on. The workspace shows the newest one, and you edit that one, unless the
 * person picks another version or the original draft. The numbers, labels and parents are the
 * server's; nothing here counts.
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

/** What kind of change a version holds, for people: "with S1", "edited" or "restored". */
export const kindLabel = (revision: RevisionEntry): string =>
  revision.kind === 'claim' && revision.claim != null ? `with S${revision.claim}` : revision.kind === 'restore' ? 'restored' : 'edited';

/** "Version 3". */
export const versionName = (revision: RevisionEntry): string => `Version ${revision.number}`;

/** "built on version 2", or "built on the original draft" for a version made from the first draft. */
export const builtOn = (revision: RevisionEntry): string =>
  revision.parent_number != null ? `built on version ${revision.parent_number}` : 'built on the original draft';

/** The number the next saved version gets: versions are numbered in the order they were made. */
export const nextNumber = (timeline: RevisionEntry[]): number => (timeline[0]?.number ?? 0) + 1;

/** The PDF version select's value for a revision, matching the existing option values. */
export const pdfToken = (revision: RevisionEntry | null): string =>
  revision === null ? 'original' : revision.kind === 'claim' ? revision.id : `render:${revision.id}`;

/** The revision id a PDF select value names, or null for the original draft. */
export const idOfToken = (token: string): string | null => (token === 'original' ? null : token.replace(/^render:/, ''));

/** "Version 2, with S1, 30 Nov 14:03 (latest)" */
export function optionLabel(timeline: RevisionEntry[], revision: RevisionEntry): string {
  const when = savedLabel(revision.saved_at);
  return `${versionName(revision)}, ${kindLabel(revision)}${when ? `, ${when}` : ''}${isLatest(timeline, revision) ? ' (latest)' : ''}`;
}

/** How the version on screen relates to editing: the latest is edited in place, an older one is read-only until a revision is started from it. */
export type BannerMode = 'latest' | 'older' | 'branch';

/**
 * The line above the document: which version is shown, when it was saved and what it was built on.
 * `branch` means a new version will be built on this older one (the person chose "Start a revision
 * from this version"). On the cover letter it only names the version the letter comes from.
 */
export function bannerText(timeline: RevisionEntry[], revision: RevisionEntry, subject: 'cv' | 'letter' = 'cv', mode?: BannerMode): string {
  const when = savedLabel(revision.saved_at);
  const shown = mode ?? (isLatest(timeline, revision) ? 'latest' : 'older');
  const lead = subject === 'letter' ? 'The cover letter is from' : shown === 'branch' ? 'You are editing' : shown === 'latest' ? 'You are on' : 'You are viewing';
  const tag = shown === 'latest' ? `the latest, ${kindLabel(revision)}` : kindLabel(revision);
  const line = `${lead} version ${revision.number} (${tag})${when ? `, saved ${when}` : ''}, ${builtOn(revision)}.`;
  if (subject === 'letter') return line;
  if (shown === 'branch') return `${line} It is not the latest version: saving makes version ${nextNumber(timeline)}, built on version ${revision.number}, and that becomes the latest.`;
  if (shown === 'older') return `${line} It is read-only.`;
  return line;
}

/** The line when the original draft is shown although revisions exist (`editing`: a new version will be built on it). */
export function originalBannerText(timeline: RevisionEntry[], editing = false): string {
  const newest = timeline[0];
  if (editing) return `You are editing the original draft. Saving makes version ${nextNumber(timeline)}, built on the original draft, and that becomes the latest.`;
  return newest
    ? `You are viewing the original draft. It is read-only and never changes. ${versionName(newest)} (${kindLabel(newest)}) is the latest.`
    : 'You are viewing the original draft.';
}

/** One plain line for the versions list: what the version changed. */
export function summaryOf(revision: RevisionEntry): string {
  const saved = revision.summary?.trim();
  if (saved) return saved;
  if (revision.kind === 'claim') return `Added S${revision.claim ?? ''} to the CV`;
  return revision.kind === 'restore' ? 'Restored an earlier version' : 'Edited and re-rendered';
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
