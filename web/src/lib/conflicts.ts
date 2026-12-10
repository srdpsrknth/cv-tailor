import type { SyncConflict, SyncConflictChoice, SyncConflictResolved } from '../api/generated';

/**
 * Wording for sync conflict copies (F4). A sync tool (OneDrive, Syncthing) saved a file twice because
 * two devices changed it before syncing. The server finds them, labels them and moves files; this
 * module only words what it returned.
 */

export type ConflictChoice = SyncConflictChoice;

/** The request for keeping one version: the pair, the choice and the times the user was shown. */
export const choiceFor = (c: SyncConflict, keep: 'file' | 'copy'): ConflictChoice => ({
  file: c.file, copy_file: c.copy_file, keep, file_modified: c.file_modified ?? null, copy_modified: c.copy_modified ?? null,
});

/** "10 Dec 2026, 09:30", or "unknown" when the server had no time (the file is missing). */
export function timeLabel(iso: string | null | undefined): string {
  if (!iso) return 'unknown';
  const d = new Date(iso);
  return Number.isNaN(d.getTime())
    ? iso
    : d.toLocaleString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' });
}

/** The name after the last "/": `source/content.json` -> `content.json`. */
export const baseName = (path: string): string => path.slice(path.lastIndexOf('/') + 1);

/** "the copy from DESKTOP-AB12CD", or "the conflict copy" when the name carries no device. */
export const copyFrom = (c: SyncConflict): string => (c.device ? `the copy from ${c.device}` : 'the conflict copy');

const newer = (c: SyncConflict, which: 'file' | 'copy') => (c.newer === which ? ' (newer)' : '');

/** One sentence naming the file and both versions' times; the server says which is newer. */
export function conflictLine(c: SyncConflict): string {
  return `${c.label} (${baseName(c.file)}): this version changed ${timeLabel(c.file_modified)}${newer(c, 'file')}; ${copyFrom(c)} (${baseName(c.copy_file)}) changed ${timeLabel(c.copy_modified)}${newer(c, 'copy')}.`;
}

/** The button's words for one version, with "(newer)" when the server marked it. */
export const keepLabel = (c: SyncConflict, keep: 'file' | 'copy'): string =>
  keep === 'file' ? `Keep this version${newer(c, 'file')}` : `Keep ${copyFrom(c)}${newer(c, 'copy')}`;

/** What happened after a choice, for the status message. */
export function resolvedLine(choice: ConflictChoice, result: SyncConflictResolved): string {
  const kept = choice.keep === 'file' ? 'this version' : 'the other device’s version';
  const where = result.backup ? ` The other version was moved to ${result.backup}; nothing was deleted.` : '';
  return `Kept ${kept} of ${baseName(choice.file)}.${where}`;
}
