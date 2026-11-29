/**
 * Inline editing of the saved CV and letter (WP7), as pure functions.
 *
 * An edit is addressed by a key that names the item's place in the saved `content.json`:
 *
 *   cv:e:<role>:b:<n>              a bullet of an experience entry
 *   cv:e:<role>:p:<project>:b:<n>  a bullet of a project under an experience entry
 *   cv:s:<project>:b:<n>           a bullet of a standalone project
 *   letter:<n>                     a cover-letter paragraph
 *
 * Indexes count the raw lists in `content.json`, so an empty or hidden item never shifts
 * another item's key. `payloadFor` turns the edits into the `edits` the render route takes.
 * Limits are not here: they arrive from the API (`render/limits`) and are passed in.
 */
import { counterProblem, counterState } from './counter';

type Json = Record<string, unknown>;
const isObj = (v: unknown): v is Json => typeof v === 'object' && v !== null && !Array.isArray(v);
const list = (v: unknown): unknown[] => (Array.isArray(v) ? v : []);
const str = (v: unknown): string => (typeof v === 'string' ? v : '');

export type EditKey = string;

export const bulletKey = (role: number, n: number, project?: number): EditKey =>
  project === undefined ? `cv:e:${role}:b:${n}` : `cv:e:${role}:p:${project}:b:${n}`;
export const standaloneKey = (project: number, n: number): EditKey => `cv:s:${project}:b:${n}`;
export const letterKey = (n: number): EditKey => `letter:${n}`;

export const isLetterKey = (key: EditKey): boolean => key.startsWith('letter:');

/** One whitespace-collapsed line; bullets and letter paragraphs carry no line breaks. */
export function clean(text: string): string {
  return text.replace(/\s+/g, ' ').trim();
}

/** Words as the server counts them: whitespace-separated, per paragraph, summed. */
export function wordCount(text: string): number {
  return text.split(/\s+/).filter(Boolean).length;
}

type Slot = { list: unknown[]; index: number };

/** The list and position a key points at in `content`, or null when the content has no such item. */
function slotOf(content: unknown, key: EditKey): Slot | null {
  const root = isObj(content) ? content : {};
  const cv = isObj(root.cv) ? root.cv : {};
  const letter = isObj(root.cover_letter) ? root.cover_letter : {};
  let match: RegExpExecArray | null;
  let target: unknown;
  let index: number;
  if ((match = /^cv:e:(\d+):b:(\d+)$/.exec(key))) {
    target = list(cv.experience)[Number(match[1])];
    index = Number(match[2]);
    return isObj(target) && Array.isArray(target.bullets) ? { list: target.bullets, index } : null;
  }
  if ((match = /^cv:e:(\d+):p:(\d+):b:(\d+)$/.exec(key))) {
    const role = list(cv.experience)[Number(match[1])];
    target = isObj(role) ? list(role.projects)[Number(match[2])] : undefined;
    index = Number(match[3]);
    return isObj(target) && Array.isArray(target.bullets) ? { list: target.bullets, index } : null;
  }
  if ((match = /^cv:s:(\d+):b:(\d+)$/.exec(key))) {
    target = list(cv.standalone_projects)[Number(match[1])];
    index = Number(match[2]);
    return isObj(target) && Array.isArray(target.bullets) ? { list: target.bullets, index } : null;
  }
  if ((match = /^letter:(\d+)$/.exec(key))) {
    return Array.isArray(letter.paragraphs) ? { list: letter.paragraphs, index: Number(match[1]) } : null;
  }
  return null;
}

/** The saved wording at `key`, or null when it does not exist. */
export function originalOf(content: unknown, key: EditKey): string | null {
  const slot = slotOf(content, key);
  const value = slot ? slot.list[slot.index] : undefined;
  return typeof value === 'string' ? value : null;
}

/** The `edits` object for the render route: only the lists that changed, each whole. */
export function payloadFor(content: unknown, edits: Record<EditKey, string>): Json | null {
  const keys = Object.keys(edits);
  if (!keys.length) return null;
  const root = isObj(content) ? content : {};
  const cv = isObj(root.cv) ? root.cv : {};
  const letter = isObj(root.cover_letter) ? root.cover_letter : {};
  const clone = <T,>(value: T): T => JSON.parse(JSON.stringify(value));
  const out: Json = {};
  const cvEdits: Json = {};
  let experience: unknown[] | null = null;
  let standalone: unknown[] | null = null;
  let paragraphs: unknown[] | null = null;

  for (const key of keys) {
    const text = edits[key];
    if (key.startsWith('letter:')) {
      paragraphs ??= clone(list(letter.paragraphs));
      const index = Number(key.slice(7));
      if (index < paragraphs.length) paragraphs[index] = text;
    } else if (key.startsWith('cv:s:')) {
      standalone ??= clone(list(cv.standalone_projects));
      const slot = slotOf({ cv: { standalone_projects: standalone } }, key);
      if (slot && slot.index < slot.list.length) slot.list[slot.index] = text;
    } else {
      experience ??= clone(list(cv.experience));
      const slot = slotOf({ cv: { experience } }, key);
      if (slot && slot.index < slot.list.length) slot.list[slot.index] = text;
    }
  }
  if (experience) cvEdits.experience = experience;
  if (standalone) cvEdits.standalone_projects = standalone;
  if (Object.keys(cvEdits).length) out.cv = cvEdits;
  if (paragraphs) out.cover_letter = { paragraphs };
  return Object.keys(out).length ? out : null;
}

/** Keys whose saved item exists, so a stale edit (content changed underneath) is dropped. */
export function liveEdits(content: unknown, edits: Record<EditKey, string>): Record<EditKey, string> {
  return Object.fromEntries(Object.entries(edits).filter(([key]) => originalOf(content, key) !== null));
}

// --- the edit session as a state machine ----------------------------------------------------

export interface ActiveEdit {
  key: EditKey;
  /** The wording when this edit began: Esc restores it. */
  start: string;
  draft: string;
}

export interface EditState {
  /** Committed edits, by key. Every entry differs from the saved wording. */
  edits: Record<EditKey, string>;
  active: ActiveEdit | null;
  /** Why the open edit cannot be committed yet, shown beside it. */
  problem: string | null;
  /** The key to give keyboard focus back to once the editor closes. */
  returnFocus: EditKey | null;
}

export const initialEditState = (): EditState => ({ edits: {}, active: null, problem: null, returnFocus: null });

/** What the item shows now: the edit if there is one, else the saved wording. */
export const currentText = (state: EditState, key: EditKey, saved: string): string => state.edits[key] ?? saved;

export function startEdit(state: EditState, key: EditKey, saved: string): EditState {
  const text = currentText(state, key, saved);
  // Opening another item keeps the first item's committed edit; its unsaved draft is dropped.
  return { ...state, active: { key, start: text, draft: text }, problem: null, returnFocus: null };
}

export function changeDraft(state: EditState, draft: string): EditState {
  return state.active ? { ...state, active: { ...state.active, draft }, problem: null } : state;
}

/**
 * Commit the open edit. `limit` is the server's character limit for a bullet, or null for a
 * letter paragraph (the letter is limited as a whole). An empty or over-long bullet stays open
 * with the reason in `problem`. Returns whether anything was committed.
 */
export function commitEdit(state: EditState, saved: string, limit: number | null): { state: EditState; committed: boolean } {
  const active = state.active;
  if (!active) return { state, committed: false };
  const text = clean(active.draft);
  const problem = counterProblem(counterState(text, limit ?? Infinity));
  if (problem) return { state: { ...state, problem }, committed: false };
  const edits = { ...state.edits };
  if (text === clean(saved)) delete edits[active.key];
  else edits[active.key] = text;
  return { state: { edits, active: null, problem: null, returnFocus: active.key }, committed: true };
}

/** Esc: close the editor and put back the wording the item had when editing began. */
export function cancelEdit(state: EditState): EditState {
  return state.active ? { ...state, active: null, problem: null, returnFocus: state.active.key } : state;
}

/** Throw away one item's edit and show the saved wording again. */
export function revertEdit(state: EditState, key: EditKey): EditState {
  const edits = { ...state.edits };
  delete edits[key];
  return { edits, active: state.active?.key === key ? null : state.active, problem: null, returnFocus: key };
}

export function discardEdits(): EditState {
  return initialEditState();
}

export const editCount = (state: EditState): number => Object.keys(state.edits).length;

/** "1 manual edit" / "3 manual edits". */
export const editsLabel = (n: number): string => `${n} manual ${n === 1 ? 'edit' : 'edits'}`;

/** A version's number (oldest = 1) and its time, from the revision id (`<ns since epoch>-<hex>`). */
export function revisionTime(id: string): Date | null {
  const ns = Number(id.slice(0, 19));
  return Number.isFinite(ns) && ns > 0 ? new Date(ns / 1e6) : null;
}
