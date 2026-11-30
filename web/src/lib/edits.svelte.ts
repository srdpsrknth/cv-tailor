import type { RenderLimits, RenderRevision } from '../api/generated';
import { ApiError } from '../api/http';
import type { EditApi } from '../api/edit';
import {
  cancelEdit,
  changeDraft,
  commitEdit,
  discardEdits,
  editCount,
  editsLabel,
  initialEditState,
  isLetterKey,
  liveEdits,
  originalOf,
  payloadFor,
  revertEdit,
  revisionTime,
  startEdit,
  type EditKey,
  type EditState,
} from './edits';

/** What the last re-render attempt left the user with. */
export type RenderOutcome =
  | { kind: 'saved'; revision: RenderRevision; warnings: string[] }
  | { kind: 'invalid'; problems: string[] }
  | { kind: 'stale'; message: string }
  | { kind: 'failed'; message: string };

const messageOf = (error: unknown): string =>
  error instanceof ApiError || error instanceof Error ? error.message : 'Something went wrong. Nothing was saved.';

/**
 * The editing state of one application: manual edits to CV bullets and letter paragraphs,
 * the density preset, re-rendering and the saved versions. A re-render only ever adds a
 * version; the original documents are never replaced. Keyed with the workspace, so a
 * candidate switch discards it (ADR 0022); `dirty` makes the switch ask first.
 */
export class EditSession {
  state = $state<EditState>(initialEditState());
  limits = $state<RenderLimits | null>(null);
  preset = $state('auto');
  revisions = $state<RenderRevision[]>([]);
  rendering = $state(false);
  outcome = $state<RenderOutcome | null>(null);
  /** Signature of the edits and preset that the newest version holds, to tell "not yet rendered". */
  private renderedSignature = $state('');
  private sourceId: string | null = null;
  private seq = 0;
  /** Bumped on every outcome, so the same message twice is announced again. */
  outcomeSeq = $state(0);

  constructor(
    private api: EditApi,
    readonly profileId: string,
    readonly jobId: string,
    private content: () => unknown,
    private say: (message: string) => void,
    /** A new version was saved: the workspace shows it from now on. Resolves once it has loaded. */
    private onSaved?: () => void | Promise<void>,
    /** The version a render is built on: null is the latest, `'original'` the original draft, else a revision id. */
    private base: () => string | null = () => null,
    /** The server's number for a saved version, when the workspace has the chain. */
    private numberOf: (id: string) => number | null = () => null,
  ) {}

  edits = $derived(this.state.edits);
  active = $derived(this.state.active);
  count = $derived(editCount(this.state));
  signature = $derived(JSON.stringify([this.state.edits, this.preset]));
  /** Edits or a density choice that no saved version holds yet. */
  dirty = $derived(this.signature !== this.renderedSignature && (this.count > 0 || this.preset !== 'auto'));
  canRender = $derived(this.dirty && !this.rendering);
  note = $derived.by(() => {
    if (this.count === 0 && this.preset === 'auto') return 'No manual edits. Select a bullet or paragraph to edit it.';
    if (this.dirty) return `${editsLabel(this.count)} not yet rendered${this.preset !== 'auto' ? `, density ${this.presetLabel(this.preset)}` : ''}.`;
    return `${editsLabel(this.count)}, all in the newest version.`;
  });

  presetLabel(id: string): string {
    return this.limits?.layout_presets.find((p) => p.id === id)?.label ?? id;
  }

  async load(): Promise<void> {
    const p = this.profileId;
    const j = this.jobId;
    const [limits, revisions, sourceId] = await Promise.all([
      this.api.renderLimits(p, j).catch(() => null),
      this.api.renderRevisions(p, j).catch(() => [] as RenderRevision[]),
      this.api.renderSourceId(p, j, this.base()).catch(() => null),
    ]);
    this.limits = limits;
    this.revisions = revisions;
    this.sourceId = sourceId;
  }

  /** Read the saved versions and the id of the content an edit starts from again (after a restore, or a new base). */
  refresh(): Promise<void> {
    this.syncing = (async () => {
      const [revisions, sourceId] = await Promise.all([
        this.api.renderRevisions(this.profileId, this.jobId).catch(() => this.revisions),
        this.api.renderSourceId(this.profileId, this.jobId, this.base()).catch(() => null),
      ]);
      this.revisions = revisions;
      this.sourceId = sourceId;
    })();
    return this.syncing;
  }

  /** The refresh in flight, so a render started at once still sends the new base's id. */
  private syncing: Promise<void> | null = null;

  /** The version the edits start from changed, or a new version now holds them: nothing is unsaved. */
  rebase(): void {
    this.state = discardEdits();
    this.renderedSignature = this.signature;
  }

  /** The server's number for a version (creation order across every kind), else the order among edit re-renders. */
  versionNumber(id: string): number {
    return this.numberOf(id) ?? this.revisions.length - this.revisions.findIndex((r) => r.id === id);
  }

  versionLabel(revision: RenderRevision): string {
    const at = revisionTime(revision.id);
    const when = at ? at.toLocaleString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' }) : '';
    return `Version ${this.versionNumber(revision.id)}${when ? `, ${when}` : ''}`;
  }

  /** The wording an item shows now. */
  textOf(key: EditKey, saved: string): string {
    return this.state.edits[key] ?? saved;
  }

  begin(key: EditKey, saved: string): void {
    if (this.rendering) return;
    this.state = startEdit(this.state, key, saved);
    this.say(isLetterKey(key)
      ? 'Editing the paragraph. Enter saves it, Escape restores the earlier wording.'
      : 'Editing the bullet. Enter saves it, Escape restores the earlier wording.');
  }

  type(draft: string): void {
    this.state = changeDraft(this.state, draft);
  }

  /** Enter. Keeps the editor open with the reason when the wording cannot be used. */
  commit(saved: string, refocus = true): void {
    if (!this.state.active) return;
    const key = this.state.active.key;
    const limit = key && !isLetterKey(key) ? this.limits?.bullet_chars ?? null : null;
    const { state, committed } = commitEdit(this.state, saved, limit);
    // Leaving the box by clicking elsewhere keeps the edit but must not pull focus back.
    this.state = committed && !refocus ? { ...state, returnFocus: null } : state;
    if (committed) this.say(`Edit kept. ${editsLabel(this.count)} not yet rendered.`);
    else if (state.problem) this.say(state.problem);
  }

  cancel(): void {
    if (!this.state.active) return;
    this.state = cancelEdit(this.state);
    this.say('Editing cancelled. The earlier wording is back.');
  }

  revert(key: EditKey): void {
    this.state = revertEdit(this.state, key);
    this.say('Back to the saved wording.');
  }

  discard(): void {
    this.state = discardEdits();
    this.say('All manual edits discarded.');
  }

  /** The editor closed on `key`: whoever shows that item takes focus once. */
  takeFocus(key: EditKey): boolean {
    if (this.state.returnFocus !== key) return false;
    this.state = { ...this.state, returnFocus: null };
    return true;
  }

  /** Free. Saves the edits and density as a new version; the original is never touched. */
  async render(): Promise<void> {
    if (this.rendering) return;
    await this.syncing;
    const content = this.content();
    const edits = liveEdits(content, this.state.edits);
    const body = {
      edits: payloadFor(content, edits),
      layout_preset: this.preset,
      base_revision: this.base(),
      expected_source_id: this.sourceId,
      enforce_limits: false,
    };
    this.rendering = true;
    this.outcome = null;
    this.say('Rendering. This is free and takes a few seconds.');
    const mine = ++this.seq;
    try {
      const revision = await this.api.renderRevision(this.profileId, this.jobId, body);
      if (mine !== this.seq) return;
      this.revisions = [revision, ...this.revisions.filter((r) => r.id !== revision.id)];
      this.renderedSignature = this.signature;
      // The workspace loads the new latest version (and moves the edits into it) before this is announced.
      try {
        await this.onSaved?.();
      } catch {
        // The version is saved; a reload shows it.
      }
      if (mine !== this.seq) return;
      const warnings = revision.warnings ?? [];
      this.outcome = { kind: 'saved', revision, warnings };
      this.say(`Saved as ${this.versionLabel(revision)}. Earlier versions and the original draft are unchanged.${warnings.length ? ` ${warnings.length} ${warnings.length === 1 ? 'check' : 'checks'} to read.` : ''}`);
    } catch (error) {
      if (mine !== this.seq) return;
      if (error instanceof ApiError && error.code === 'render_invalid') {
        const problems = error.problems.length ? error.problems.map((p) => p.message) : [error.message];
        this.outcome = { kind: 'invalid', problems };
        this.say(`Not saved: ${problems.length} ${problems.length === 1 ? 'problem' : 'problems'} with the edits. Nothing was changed.`);
      } else if (error instanceof ApiError && error.code === 'stale_source') {
        this.outcome = { kind: 'stale', message: error.message };
        this.say('Not saved: the saved content changed. Reload the page to start from the latest version.');
      } else {
        this.outcome = { kind: 'failed', message: messageOf(error) };
        this.say(`Not saved. ${messageOf(error)}`);
      }
    } finally {
      this.rendering = false;
      this.outcomeSeq += 1;
    }
  }

  /** The saved wording for a key, for the editor's Revert and the dirty check. */
  saved(key: EditKey): string | null {
    return originalOf(this.content(), key);
  }
}
