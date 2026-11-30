import type { AnswersApi } from '../api/answers';
import type { AnswersEstimate, PublicSource } from '../api/generated';
import { ApiError } from '../api/http';
import type { WorkspaceApi } from '../api/types';
import {
  applyDrafts,
  clearKept,
  drafting,
  emptyRow,
  keptKey,
  persisted,
  readKept,
  rowFromQuestion,
  savePayload,
  saveProblem,
  toQuestion,
  useSuggestion,
  writeKept,
  type Kept,
  type Row,
} from './answers';

type Api = Pick<WorkspaceApi, 'getAnswers'> & AnswersApi;
type Store = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>;

const OLDER_LIMIT = 5;

const messageOf = (error: unknown): string =>
  error instanceof ApiError || error instanceof Error ? error.message : 'Something went wrong. Nothing was changed.';

export const newQuestionId = (): string =>
  (globalThis.crypto?.randomUUID?.() ?? `${Date.now().toString(16)}${Math.random().toString(16).slice(2)}`).replace(/-/g, '');

export function browserStorage(): Store | null {
  try {
    return globalThis.localStorage ?? null;
  } catch {
    return null;
  }
}

export interface EstimateState {
  /** The request this figure answers, so a stale one is never shown for newer input. */
  key: string;
  data: AnswersEstimate | null;
  error: string | null;
}

/**
 * One application's portal answers. The server's saved revision is the source of truth;
 * unsaved text is mirrored to browser storage (per profile and application) only so a
 * reload or a crash cannot lose it, and is offered back, never applied behind your back.
 */
export class AnswersStore {
  loading = $state(true);
  loadError = $state<string | null>(null);
  rows = $state<Row[]>([]);
  sources = $state<PublicSource[]>([]);
  revision = $state<string | null>(null);
  maxQuestions = $state(12);
  maxSources = $state(8);
  selectedId = $state<string | null>(null);
  /** Server warnings that block saving (diverged history, sync-conflict file, incomplete history). */
  blocked = $state<string[]>([]);
  /** A 409 from the save: the saved answers changed under you. */
  conflict = $state<string | null>(null);
  saving = $state(false);
  saveError = $state<string | null>(null);
  /** Unsaved work from an earlier visit that no longer matches the saved revision. */
  older = $state<Kept[]>([]);
  storageOk = $state(true);
  live = $state('');
  liveSeq = $state(0);
  addError = $state<string | null>(null);
  removed = $state<{ row: Row; index: number } | null>(null);

  estimate = $state<EstimateState | null>(null);
  estimating = $state(false);
  confirmOpen = $state(false);
  draftBusy = $state(false);
  draftError = $state<string | null>(null);
  draftCost = $state<string | null>(null);
  draftNotes = $state<string[]>([]);

  private baseline = '';
  private timer: ReturnType<typeof setTimeout> | undefined;
  private estimateTimer: ReturnType<typeof setTimeout> | undefined;
  private estimateSeq = 0;
  private readonly key: string;

  constructor(
    private api: Api,
    readonly profileId: string,
    readonly jobId: string,
    private storage: Store | null = browserStorage(),
    private debounceMs = 250,
  ) {
    this.key = keptKey(profileId, jobId);
  }

  // --- derived ---------------------------------------------------------------------------

  get selected(): Row | null {
    return this.rows.find((row) => row.id === this.selectedId) ?? null;
  }
  get dirty(): boolean {
    return persisted(this.rows, this.sources) !== this.baseline;
  }
  /** The reason saving is blocked, or null. */
  get blockReason(): string | null {
    if (this.blocked.length) return this.blocked[0];
    return this.conflict;
  }
  get canSave(): boolean {
    return !this.saving && !this.blockReason && this.dirty && saveProblem(this.rows) === null;
  }
  get toDraft(): Row[] {
    return drafting(this.rows);
  }
  get estimateKey(): string {
    return JSON.stringify([this.toDraft.map((row) => toQuestion(row)), this.sources]);
  }
  get estimateCurrent(): AnswersEstimate | null {
    return this.estimate && this.estimate.key === this.estimateKey ? this.estimate.data : null;
  }
  get atQuestionLimit(): boolean {
    return this.rows.length >= this.maxQuestions;
  }
  get atSourceLimit(): boolean {
    return this.sources.length >= this.maxSources;
  }

  say(message: string): void {
    this.live = message;
    this.liveSeq += 1;
  }

  // --- loading ---------------------------------------------------------------------------

  async load(): Promise<void> {
    this.loading = true;
    this.loadError = null;
    try {
      const sheet = await this.api.getAnswers(this.profileId, this.jobId);
      this.rows = sheet.questions.map(rowFromQuestion);
      this.sources = sheet.public_sources.map((source) => ({ url: source.url, snippet: source.snippet }));
      this.revision = sheet.revision ?? null;
      this.maxQuestions = sheet.max_questions;
      this.maxSources = sheet.max_public_sources;
      this.blocked = [...sheet.warnings];
      this.conflict = null;
      this.saveError = null;
      this.baseline = persisted(this.rows, this.sources);
      this.selectedId = this.rows[0]?.id ?? null;
      this.recoverKept();
    } catch (error) {
      this.loadError = messageOf(error);
    } finally {
      this.loading = false;
    }
    this.scheduleEstimate();
  }

  /** Put back unsaved work that matches this revision; keep the rest aside for the person to choose. */
  private recoverKept(): void {
    const kept = readKept(this.storage, this.key);
    const olderList = this.readOlder();
    if (kept) {
      if (persisted(kept.snapshot.rows, kept.snapshot.sources) === this.baseline && !kept.snapshot.rows.some((row) => row.suggestion)) {
        clearKept(this.storage, this.key);
      } else if (kept.base === this.revision) {
        this.rows = kept.snapshot.rows;
        this.sources = kept.snapshot.sources;
        this.selectedId = this.rows[0]?.id ?? null;
        this.say('Your unsaved changes from this browser were put back. Nothing has been saved yet.');
      } else {
        olderList.unshift(kept);
        clearKept(this.storage, this.key);
      }
    }
    this.older = olderList.slice(0, OLDER_LIMIT);
    this.writeOlder();
  }

  private readOlder(): Kept[] {
    try {
      const raw = this.storage?.getItem(`${this.key}:older`);
      const list = raw ? (JSON.parse(raw) as Kept[]) : [];
      return Array.isArray(list) ? list.filter((k) => k?.v === 1 && Array.isArray(k.snapshot?.rows)) : [];
    } catch {
      return [];
    }
  }

  private writeOlder(): void {
    const key = `${this.key}:older`;
    if (!this.older.length) return clearKept(this.storage, key);
    try {
      this.storage?.setItem(key, JSON.stringify(this.older));
    } catch {
      this.storageOk = false;
    }
  }

  // --- keeping unsaved work ----------------------------------------------------------------

  /** Call after any edit: mirrors it to browser storage and refreshes the estimate. */
  touch(): void {
    clearTimeout(this.timer);
    this.timer = setTimeout(() => this.flush(), this.debounceMs);
    this.scheduleEstimate();
  }

  flush(): void {
    clearTimeout(this.timer);
    const pending = this.rows.some((row) => row.suggestion !== null);
    if (!this.dirty && !pending) return clearKept(this.storage, this.key);
    const ok = writeKept(this.storage, this.key, {
      v: 1,
      base: this.revision,
      at: new Date().toISOString(),
      snapshot: { rows: $state.snapshot(this.rows) as Row[], sources: $state.snapshot(this.sources) as PublicSource[] },
    });
    this.storageOk = ok;
  }

  useOlder(index: number): void {
    const kept = this.older[index];
    if (!kept) return;
    if (this.dirty) {
      this.older = [
        { v: 1 as const, base: this.revision, at: new Date().toISOString(), snapshot: { rows: $state.snapshot(this.rows) as Row[], sources: $state.snapshot(this.sources) as PublicSource[] } },
        ...this.older.filter((_, i) => i !== index),
      ].slice(0, OLDER_LIMIT);
    } else {
      this.older = this.older.filter((_, i) => i !== index);
    }
    this.rows = kept.snapshot.rows;
    this.sources = kept.snapshot.sources;
    this.selectedId = this.rows[0]?.id ?? null;
    this.writeOlder();
    this.touch();
    this.say('Your kept text is back in the editor. Saving will store it as a new revision on top of the latest saved answers.');
  }

  discardOlder(index: number): void {
    this.older = this.older.filter((_, i) => i !== index);
    this.writeOlder();
    this.say('Kept text discarded.');
  }

  // --- editing -------------------------------------------------------------------------------

  select(id: string): void {
    this.selectedId = id;
  }

  update(id: string, patch: Partial<Row>): void {
    this.rows = this.rows.map((row) => (row.id === id ? { ...row, ...patch } : row));
    this.touch();
  }

  setManual(id: string, manual: boolean): void {
    this.update(id, { manual_only: manual, include: !manual });
  }

  useDraft(id: string): void {
    this.rows = this.rows.map((row) => (row.id === id ? useSuggestion(row) : row));
    this.say('The draft replaced your answer. Edit it before you copy it.');
    this.touch();
  }

  keepTyped(id: string): void {
    this.update(id, { suggestion: null });
    this.say('Draft dismissed. Your text is unchanged.');
  }

  addOne(): string | null {
    if (this.atQuestionLimit) {
      this.addError = `This sheet holds up to ${this.maxQuestions} questions.`;
      return null;
    }
    this.addError = null;
    const id = newQuestionId();
    this.rows = [...this.rows, emptyRow(id)];
    this.selectedId = id;
    this.say(`Question ${this.rows.length} added. Write the question text.`);
    this.touch();
    return id;
  }

  async addPasted(text: string): Promise<boolean> {
    this.addError = null;
    try {
      const split = await this.api.splitQuestions(text);
      if (!split.questions.length) {
        this.addError = 'No questions found. Separate questions with a blank line.';
        return false;
      }
      if (this.rows.length + split.questions.length > this.maxQuestions) {
        this.addError = `Adding ${split.questions.length} would pass the limit of ${this.maxQuestions} questions. None were added.`;
        return false;
      }
      const added = split.questions.map((question, i) => ({ ...emptyRow(split.new_ids[i]), text: question }));
      this.rows = [...this.rows, ...added];
      this.selectedId = added[0].id;
      this.say(`${added.length} ${added.length === 1 ? 'question' : 'questions'} added.`);
      this.touch();
      return true;
    } catch (error) {
      this.addError = messageOf(error);
      return false;
    }
  }

  remove(id: string): void {
    const index = this.rows.findIndex((row) => row.id === id);
    if (index < 0) return;
    this.removed = { row: this.rows[index], index };
    this.rows = this.rows.filter((row) => row.id !== id);
    this.selectedId = (this.rows[index] ?? this.rows[index - 1])?.id ?? null;
    this.say(`Question ${index + 1} removed. Undo is available.`);
    this.touch();
  }

  undoRemove(): void {
    if (!this.removed) return;
    const { row, index } = this.removed;
    const next = [...this.rows];
    next.splice(Math.min(index, next.length), 0, row);
    this.rows = next;
    this.selectedId = row.id;
    this.removed = null;
    this.say('Question restored.');
    this.touch();
  }

  async addSource(url: string, snippet: string): Promise<boolean> {
    this.addError = null;
    if (this.atSourceLimit) {
      this.addError = `This sheet holds up to ${this.maxSources} public sources.`;
      return false;
    }
    try {
      const source = await this.api.validateSource({ url, snippet });
      this.sources = [...this.sources, source];
      this.say('Public source added.');
      this.touch();
      return true;
    } catch (error) {
      this.addError = messageOf(error);
      return false;
    }
  }

  removeSource(index: number): void {
    this.sources = this.sources.filter((_, i) => i !== index);
    this.say('Public source removed.');
    this.touch();
  }

  // --- drafting (paid) -----------------------------------------------------------------------

  private scheduleEstimate(): void {
    clearTimeout(this.estimateTimer);
    if (this.loading || this.loadError || !this.toDraft.length) {
      this.estimate = null;
      this.estimating = false;
      return;
    }
    const key = this.estimateKey;
    if (this.estimate?.key === key) return;
    this.estimating = true;
    this.estimateTimer = setTimeout(() => void this.runEstimate(key), 400);
  }

  private async runEstimate(key: string): Promise<void> {
    const seq = ++this.estimateSeq;
    try {
      const data = await this.api.estimateAnswers(this.profileId, this.jobId, {
        questions: this.toDraft.map((row) => toQuestion(row) as unknown as Record<string, unknown>),
        public_sources: this.sources,
      });
      if (seq === this.estimateSeq) this.estimate = { key, data, error: null };
    } catch (error) {
      if (seq === this.estimateSeq) this.estimate = { key, data: null, error: messageOf(error) };
    } finally {
      if (seq === this.estimateSeq) this.estimating = false;
    }
  }

  /** The first click: open the confirm group. Nothing is sent. */
  requestDraft(): boolean {
    const estimate = this.estimateCurrent;
    if (!this.toDraft.length || !estimate || estimate.problems.length || this.draftBusy) return false;
    this.draftError = null;
    this.confirmOpen = true;
    return true;
  }

  cancelDraft(): void {
    this.confirmOpen = false;
  }

  /** The second, explicit click. `draftAnswers` sends `confirm_paid: true`. */
  async confirmDraft(): Promise<void> {
    if (!this.confirmOpen || this.draftBusy) return;
    const chosen = this.toDraft;
    this.confirmOpen = false;
    this.draftBusy = true;
    this.draftError = null;
    this.draftCost = null;
    this.say(`Drafting ${chosen.length} ${chosen.length === 1 ? 'answer' : 'answers'}. This can take a minute.`);
    try {
      const batch = await this.api.draftAnswers(this.profileId, this.jobId, {
        questions: chosen.map((row) => toQuestion(row) as unknown as Record<string, unknown>),
        public_sources: this.sources,
      });
      this.rows = applyDrafts(this.rows, batch);
      this.draftNotes = batch.warnings;
      const usage = batch.usage as { cost_usd?: number; cost_source?: string } | null | undefined;
      if (usage && typeof usage.cost_usd === 'number') {
        this.draftCost = `${usage.cost_usd.toFixed(4)} USD (${usage.cost_source === 'reported' ? 'reported by the provider' : 'estimated'})`;
      }
      const waiting = this.rows.filter((row) => row.suggestion !== null).length;
      this.say(
        `Drafting finished.${waiting ? ` ${waiting} ${waiting === 1 ? 'answer already had text, so its draft waits under "Use this draft"' : 'answers already had text, so their drafts wait under "Use this draft"'}.` : ''}`,
      );
      this.touch();
    } catch (error) {
      this.draftError = `${messageOf(error)} Your answers are unchanged.`;
      this.say('Drafting failed. Your answers are unchanged.');
    } finally {
      this.draftBusy = false;
    }
  }

  // --- saving ----------------------------------------------------------------------------------

  async save(): Promise<boolean> {
    if (!this.canSave) return false;
    this.saving = true;
    this.saveError = null;
    const sent = persisted(this.rows, this.sources);
    try {
      const result = await this.api.saveAnswers(this.profileId, this.jobId, savePayload(this.rows, this.sources, this.revision));
      if (result.warnings.length) {
        // The history needs recovery: keep the old revision and the unsaved text.
        this.blocked = [...result.warnings];
        this.flush();
        this.say(`Not saved. ${result.warnings[0]}`);
        return false;
      }
      this.revision = result.revision;
      this.baseline = sent;
      this.say(`Saved ${this.rows.length} ${this.rows.length === 1 ? 'question' : 'questions'}.`);
      this.flush();
      return true;
    } catch (error) {
      if (error instanceof ApiError && error.status === 409) {
        this.conflict = error.message;
        this.flush();
        this.say(`Not saved. ${error.message}`);
      } else {
        this.saveError = `${messageOf(error)} Your text is still here.`;
        this.say('Saving failed. Your text is still here.');
      }
      return false;
    } finally {
      this.saving = false;
    }
  }

  /** Reload the saved answers. Unsaved text is written to browser storage first and offered back. */
  async reloadLatest(): Promise<void> {
    this.flush();
    await this.load();
  }

  destroy(): void {
    clearTimeout(this.timer);
    clearTimeout(this.estimateTimer);
    this.flush();
  }
}
