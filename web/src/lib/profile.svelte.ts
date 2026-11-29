import { ApiError } from '../api/http';
import type { ProfileEditPlanOut, SectionsResponse, SidecarsResponse } from '../api/generated';
import type { ProfileSettingsApi } from '../api/profileApi';
import {
  buildOperations, clone, type Doc, type EditOperation, insertAt, type Json, moveAt, type PathPart,
  pathLabel, type Problem, removeAt, setAt,
} from './profileedit';

/**
 * The profile editor's state.
 *
 *   loading -> editing -> planning -> reviewing -> saving -> saved
 *                  ^          |           |           |
 *                  +----------+-----------+-----------+   (a problem, a stale file or any new edit)
 *
 * Every save is a plan first (the server's dry run), then a visible diff, then an explicit save.
 * Any edit made after a plan throws that plan away, so what is saved is always what was shown.
 */
export type Phase = 'loading' | 'editing' | 'planning' | 'reviewing' | 'saving' | 'saved';

export class ProfileEditor {
  phase = $state<Phase>('loading');
  original = $state<Doc>({});
  draft = $state<Doc>({});
  sections = $state<SectionsResponse | null>(null);
  sidecars = $state<SidecarsResponse | null>(null);
  plan = $state<ProfileEditPlanOut | null>(null);
  /** The backup file's name, once a save has happened. */
  backup = $state<string | null>(null);
  problems = $state<Problem[]>([]);
  /** A failure that is not tied to a field (a stale file, the server being unreachable). */
  error = $state<{ code: string; message: string } | null>(null);
  loadError = $state<string | null>(null);
  /** Polite status text for a live region. */
  live = $state('');
  /** The path of the field that should take focus, after a failed plan. */
  focusPath = $state<PathPart[] | null>(null);

  operations = $derived<EditOperation[]>(buildOperations(this.original, this.draft));
  dirty = $derived(this.operations.length > 0);

  constructor(private api: ProfileSettingsApi, readonly profileId: string) {}

  async load(): Promise<void> {
    this.phase = 'loading';
    this.loadError = null;
    try {
      const [doc, sections, sidecars] = await Promise.all([
        this.api.getProfileDocument(this.profileId),
        this.api.getProfileSections(this.profileId),
        this.api.getProfileSidecars(this.profileId),
      ]);
      this.original = clone(doc);
      this.draft = clone(doc);
      this.sections = sections;
      this.sidecars = sidecars;
      this.phase = 'editing';
    } catch (e) {
      this.loadError = e instanceof Error ? e.message : 'The profile could not be loaded.';
    }
  }

  /** Any change to the draft: drops a stale plan and old problems for a fresh review. */
  private touched(): void {
    if (this.phase === 'reviewing' || this.phase === 'saved' || this.phase === 'planning') {
      this.phase = 'editing';
      this.plan = null;
    }
    this.backup = null;
    this.error = null;
    this.problems = [];
  }

  set(path: PathPart[], value: Json): void { this.touched(); setAt(this.draft, path, value); }
  insert(path: PathPart[], index: number, value: Json): void { this.touched(); insertAt(this.draft, path, index, value); }
  remove(path: PathPart[]): void { this.touched(); removeAt(this.draft, path); }
  move(path: PathPart[], from: number, to: number): void {
    if (to < 0 || from === to) return;
    this.touched();
    moveAt(this.draft, path, from, to);
  }

  /** Throw away every unsaved edit. */
  discard(): void {
    this.draft = clone(this.original);
    this.phase = 'editing';
    this.plan = null;
    this.backup = null;
    this.error = null;
    this.problems = [];
    this.live = 'Changes discarded.';
  }

  /** Ask the server what saving would change. Writes nothing. */
  async review(): Promise<void> {
    if (!this.dirty) {
      this.live = 'There are no changes to review.';
      return;
    }
    this.phase = 'planning';
    this.problems = [];
    this.error = null;
    this.live = 'Checking your changes.';
    try {
      const plan = await this.api.planProfileEdit(this.profileId, this.operations);
      if (this.phase !== 'planning') return; // edited meanwhile
      this.plan = plan;
      this.phase = 'reviewing';
      this.live = plan.changed
        ? `Review ${plan.changes.length} ${plan.changes.length === 1 ? 'change' : 'changes'} before saving. Your profile is backed up first.`
        : 'Nothing would change.';
    } catch (e) {
      this.fail(e);
    }
  }

  /** Back from the diff to editing, keeping every edit. */
  backToEditing(): void {
    this.phase = 'editing';
    this.plan = null;
    this.live = 'Back to editing. Your changes are kept.';
  }

  /** Write the reviewed plan: backup first, then an atomic write (both done by the server). */
  async save(): Promise<void> {
    if (this.phase !== 'reviewing' || !this.plan) return;
    this.phase = 'saving';
    this.live = 'Saving to your profile.';
    try {
      const result = await this.api.applyProfileEdit(this.profileId, this.operations, this.plan.base_sha256);
      const [doc, sections] = await Promise.all([
        this.api.getProfileDocument(this.profileId),
        this.api.getProfileSections(this.profileId),
      ]);
      this.original = clone(doc);
      this.draft = clone(doc);
      this.sections = sections;
      this.plan = null;
      this.backup = result.backup ?? null;
      this.phase = 'saved';
      this.live = result.backup ? `Saved to your profile. The backup is ${result.backup}.` : 'Saved to your profile.';
    } catch (e) {
      this.fail(e);
    }
  }

  private fail(e: unknown): void {
    this.plan = null;
    this.phase = 'editing';
    if (e instanceof ApiError && e.problems.length) {
      this.problems = e.problems;
      this.focusPath = parsePath(e.problems[0].path);
      this.live = `${e.problems.length} ${e.problems.length === 1 ? 'problem' : 'problems'} to fix before saving.`;
      return;
    }
    const code = e instanceof ApiError ? e.code : 'unavailable';
    const message = e instanceof Error ? e.message : 'The request failed.';
    this.error = { code, message };
    this.live = message;
  }

  /** The profile changed on disk: take the file as it is now and drop the draft. */
  async reload(): Promise<void> {
    await this.load();
    this.live = 'Profile reloaded from disk.';
  }

  problemsAt(path: PathPart[]): Problem[] {
    const label = pathLabel(path);
    return this.problems.filter((p) => p.path === label);
  }
}

/** `experience[0].role` back to a path, for focusing the field. */
export function parsePath(label: string): PathPart[] {
  const parts: PathPart[] = [];
  for (const token of label.match(/[^.[\]]+/g) ?? []) parts.push(/^\d+$/.test(token) ? Number(token) : token);
  return parts;
}
