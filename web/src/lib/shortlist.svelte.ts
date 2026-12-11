/**
 * The shortlist as the Jobs screen holds it (WP5, R18): one object per candidate shared by the result
 * cards, the preview pane and the Shortlist section. The server keeps the shortlist; this only remembers
 * what changed in this session, so a card shows its new status at once and can be undone.
 */
import type { JobResultView, ShortlistCounts } from '../api/generated';
import type { JobsApi } from '../api/types';

export type ShortlistStatus = 'saved' | 'applied' | 'dismissed';

/** What a change sent back to undo it: the entry's key and its previous content (null: there was none). */
interface Undo {
  key: string;
  entry: Record<string, unknown> | null;
}

export const STATUS_DONE: Record<ShortlistStatus, string> = { saved: 'Saved', applied: 'Marked applied', dismissed: 'Dismissed' };

export class ShortlistState {
  /** Status set in this session, by result key (null: removed). */
  overrides = $state<Record<string, ShortlistStatus | null>>({});
  counts = $state<ShortlistCounts | null>(null);
  /** Bumped by every change, so the Shortlist section reloads. */
  version = $state(0);
  busy = $state<Record<string, boolean>>({});
  /** The last change's message for the live region, and the last error (per result key). */
  message = $state('');
  errors = $state<Record<string, string>>({});
  private undo: Record<string, Undo> = {};

  constructor(private api: JobsApi, private profileId: string) {}

  status(result: Pick<JobResultView, 'key' | 'mark'>): ShortlistStatus | null {
    return result.key in this.overrides ? this.overrides[result.key] : (result.mark?.status ?? null);
  }

  canUndo(key: string): boolean {
    return key in this.undo;
  }

  /** Set a result's status (null removes it from the shortlist). Returns whether it worked. */
  async set(result: Pick<JobResultView, 'key' | 'aliases' | 'mark' | 'job'>, status: ShortlistStatus | null, runId: string | null): Promise<boolean> {
    const key = result.key;
    this.busy = { ...this.busy, [key]: true };
    this.errors = { ...this.errors, [key]: '' };
    try {
      const answer = await this.api.changeShortlist(this.profileId, {
        key: result.mark?.entry_key ?? key, status, run_id: runId, aliases: result.aliases ?? [],
      });
      this.undo[key] = { key: answer.key, entry: answer.previous ?? null };
      this.overrides = { ...this.overrides, [key]: status };
      this.counts = answer.counts;
      this.version += 1;
      this.message = status ? `${STATUS_DONE[status]}: ${result.job.title}.` : `Removed from the shortlist: ${result.job.title}.`;
      return true;
    } catch (e) {
      this.errors = { ...this.errors, [key]: e instanceof Error ? e.message : 'The shortlist could not be changed.' };
      return false;
    } finally {
      this.busy = { ...this.busy, [key]: false };
    }
  }

  /** Put back what the last change on this result replaced. */
  async revert(result: Pick<JobResultView, 'key' | 'job'>): Promise<boolean> {
    const key = result.key;
    const undo = this.undo[key];
    if (!undo) return false;
    this.busy = { ...this.busy, [key]: true };
    this.errors = { ...this.errors, [key]: '' };
    try {
      const answer = await this.api.restoreShortlist(this.profileId, undo);
      delete this.undo[key];
      const status = (undo.entry?.status as ShortlistStatus | undefined) ?? null;
      this.overrides = { ...this.overrides, [key]: status };
      this.counts = answer.counts;
      this.version += 1;
      this.message = `Undone: ${result.job.title} is ${status ? STATUS_DONE[status].toLowerCase() : 'off the shortlist'} again.`;
      return true;
    } catch (e) {
      this.errors = { ...this.errors, [key]: e instanceof Error ? e.message : 'The change could not be undone.' };
      return false;
    } finally {
      this.busy = { ...this.busy, [key]: false };
    }
  }
}
