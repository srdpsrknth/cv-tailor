/**
 * The portal-answers editor's state and rules that belong to the screen (WP9). Pure
 * functions: the store (`answers.svelte.ts`) holds the reactive state and calls these.
 *
 * What the server owns, and this file only displays: the question and source limits,
 * what a draft costs, which text a draft may contain and what blocks a save. The
 * per-question character and word limits are the candidate's own choice for a portal
 * field; they travel with the question.
 */
import type { AnswerQuestion, AnswerSheet, AnswersDraft, PublicSource } from '../api/generated';

export type DraftStatus = 'drafted' | 'needs_facts' | 'over_limit' | 'manual' | 'invalid' | 'unavailable';

export interface DraftInfo {
  status: DraftStatus;
  message: string;
  missing_facts: string[];
  characters: number;
  words: number;
}

export interface EvidenceItem {
  id: string;
  source: string;
  text: string;
  url?: string | null;
  used_in?: string[];
}

/** One question as the editor holds it: what the server stores, plus what is only on screen. */
export interface Row {
  id: string;
  text: string;
  max_characters: number | null;
  max_words: number | null;
  notes: string;
  /** One fact per line, as typed. */
  factsText: string;
  manual_only: boolean;
  /** The typed or accepted answer. Only the person editing changes it, or "Use this draft". */
  answer: string;
  /** A draft that arrived while `answer` held text. Never applied without a click. */
  suggestion: string | null;
  draft: DraftInfo | null;
  evidence: EvidenceItem[];
  /** Whether the next paid draft includes this question. */
  include: boolean;
}

export interface Snapshot {
  rows: Row[];
  sources: PublicSource[];
}

export function rowFromQuestion(q: AnswerQuestion): Row {
  const manual = q.manual_only === true;
  return {
    id: q.id,
    text: q.text,
    max_characters: q.max_characters ?? null,
    max_words: q.max_words ?? null,
    notes: q.notes ?? '',
    factsText: (q.confirmed_facts ?? []).join('\n'),
    manual_only: manual,
    answer: q.answer ?? '',
    suggestion: null,
    draft: null,
    evidence: [],
    include: !manual,
  };
}

export function emptyRow(id: string): Row {
  return rowFromQuestion({ id, text: '' });
}

export const parseFacts = (text: string): string[] => text.split(/\r?\n/).map((line) => line.trim()).filter(Boolean);

/** The question as the server stores it (no on-screen state). */
export function toQuestion(row: Row): AnswerQuestion {
  return {
    id: row.id,
    text: row.text.trim(),
    max_characters: row.max_characters,
    max_words: row.max_words,
    notes: row.notes,
    confirmed_facts: parseFacts(row.factsText),
    manual_only: row.manual_only,
  };
}

/** The part of the editor that a save would store. Used for "has unsaved changes". */
export function persisted(rows: Row[], sources: PublicSource[]): string {
  return JSON.stringify({
    q: rows.map((row) => ({ ...toQuestion(row), a: row.answer })),
    s: sources.map((source) => ({ url: source.url, snippet: source.snippet })),
  });
}

export function savePayload(rows: Row[], sources: PublicSource[], expectedRevision: string | null) {
  return {
    expected_revision: expectedRevision,
    questions: rows.map(toQuestion),
    answers: Object.fromEntries(rows.map((row) => [row.id, row.answer])),
    public_sources: sources,
  };
}

/** Why a save cannot be sent from this screen, or null. The server still validates. */
export function saveProblem(rows: Row[]): string | null {
  const blank = rows.findIndex((row) => row.text.trim() === '');
  if (blank >= 0) return `Question ${blank + 1} has no text. Write it or remove it before saving.`;
  return null;
}

// --- measuring ---------------------------------------------------------------------------

export const wordCount = (text: string): number => (text.trim() ? text.trim().split(/\s+/).length : 0);

export interface Measure {
  characters: number;
  words: number;
  overCharacters: number;
  overWords: number;
  over: boolean;
}

export function measure(row: Pick<Row, 'answer' | 'max_characters' | 'max_words'>): Measure {
  const characters = [...row.answer].length;
  const words = wordCount(row.answer);
  const overCharacters = row.max_characters ? Math.max(0, characters - row.max_characters) : 0;
  const overWords = row.max_words ? Math.max(0, words - row.max_words) : 0;
  return { characters, words, overCharacters, overWords, over: overCharacters > 0 || overWords > 0 };
}

// --- list status --------------------------------------------------------------------------

export type QuestionStatus = 'manual' | 'over' | 'needs_facts' | 'new_draft' | 'answered' | 'empty';

export function questionStatus(row: Row): QuestionStatus {
  if (row.manual_only) return 'manual';
  if (measure(row).over) return 'over';
  if (row.suggestion) return 'new_draft';
  if (row.draft?.status === 'needs_facts' && !row.answer.trim()) return 'needs_facts';
  return row.answer.trim() ? 'answered' : 'empty';
}

export const STATUS_LABEL: Record<QuestionStatus, string> = {
  manual: 'enter manually',
  over: 'over the limit',
  needs_facts: 'needs facts',
  new_draft: 'new draft ready',
  answered: 'answered',
  empty: 'no answer yet',
};

// --- drafting -----------------------------------------------------------------------------

export function drafting(rows: Row[]): Row[] {
  return rows.filter((row) => row.include && !row.manual_only && row.text.trim() !== '');
}

/**
 * Fold a draft batch into the rows. A draft fills an answer only while the answer is
 * empty; otherwise it waits as a suggestion for "Use this draft". Typed text is never replaced.
 */
export function applyDrafts(rows: Row[], batch: AnswersDraft): Row[] {
  const evidence = new Map((batch.evidence as unknown as EvidenceItem[]).map((item) => [item.id, item]));
  const byQuestion = new Map(
    (batch.drafts as unknown as Array<DraftInfo & { question_id: string; text: string; evidence_ids: string[] }>).map((draft) => [
      draft.question_id,
      draft,
    ]),
  );
  return rows.map((row) => {
    const draft = byQuestion.get(row.id);
    if (!draft) return row;
    const info: DraftInfo = {
      status: draft.status,
      message: draft.message ?? '',
      missing_facts: draft.missing_facts ?? [],
      characters: draft.characters ?? 0,
      words: draft.words ?? 0,
    };
    const proof = (draft.evidence_ids ?? []).map((id) => evidence.get(id)).filter((item): item is EvidenceItem => !!item);
    const text = draft.text ?? '';
    if (!text) return { ...row, draft: info, evidence: proof };
    if (row.answer.trim() === '') return { ...row, draft: info, evidence: proof, answer: text, suggestion: null };
    return { ...row, draft: info, evidence: proof, suggestion: text };
  });
}

export function useSuggestion(row: Row): Row {
  return row.suggestion === null ? row : { ...row, answer: row.suggestion, suggestion: null };
}

export function dollars(value: number): string {
  return value < 0.01 ? `$${value.toFixed(4)}` : `$${value.toFixed(2)}`;
}

// --- conflicts ----------------------------------------------------------------------------

export interface ConflictHelp {
  kind: 'sync' | 'diverged' | 'incomplete' | 'unreadable' | 'stale' | 'other';
  title: string;
  steps: string;
}

/** What to do about a message the server gave for a blocked save. The message itself is shown too. */
export function conflictHelp(message: string): ConflictHelp {
  const text = message.toLowerCase();
  const keep = 'Your typed text stays in this browser until you save or discard it.';
  if (text.includes('sync conflict'))
    return { kind: 'sync', title: 'A sync conflict copy exists',
      steps: `Your file-sync tool saved a competing copy of the answer history. Open the application folder, look in source/portal_answers, and keep the copy you want (move the other away). Then reload. ${keep}` };
  if (text.includes('diverged'))
    return { kind: 'diverged', title: 'The saved answers diverged',
      steps: `Two devices saved different answers from the same starting point. Both are preserved. Decide which to keep, move the other revision file out of source/portal_answers, then reload. ${keep}` };
  if (text.includes('incomplete') || text.includes('syncing'))
    return { kind: 'incomplete', title: 'The answer history is still syncing',
      steps: `Some saved revisions have not arrived yet. Wait for your file-sync tool to finish, then reload. ${keep}` };
  if (text.includes('could not be read'))
    return { kind: 'unreadable', title: 'A saved revision cannot be read',
      steps: `Restore or remove the damaged file in source/portal_answers, then reload. ${keep}` };
  if (text.includes('changed since') || text.includes('another device') || text.includes('reload'))
    return { kind: 'stale', title: 'The saved answers changed since you opened them',
      steps: `Someone or something saved newer answers. Reload to see them. ${keep}` };
  return { kind: 'other', title: 'Saving is blocked', steps: `Reload and try again. ${keep}` };
}

// --- keeping unsaved work in the browser -----------------------------------------------------

export interface Kept {
  v: 1;
  /** The saved revision the unsaved work was made against. */
  base: string | null;
  at: string;
  snapshot: Snapshot;
}

export const keptKey = (profileId: string, jobId: string): string => `cvtailor.answers.v1:${profileId}:${jobId}`;

export function readKept(storage: Pick<Storage, 'getItem'> | null, key: string): Kept | null {
  try {
    const raw = storage?.getItem(key);
    if (!raw) return null;
    const value = JSON.parse(raw) as Kept;
    if (value?.v !== 1 || !Array.isArray(value.snapshot?.rows) || !Array.isArray(value.snapshot?.sources)) return null;
    return value;
  } catch {
    return null;
  }
}

/** Returns false when the browser would not store it, so the screen can say so. */
export function writeKept(storage: Pick<Storage, 'setItem'> | null, key: string, kept: Kept): boolean {
  try {
    if (!storage) return false;
    storage.setItem(key, JSON.stringify(kept));
    return true;
  } catch {
    return false;
  }
}

export function clearKept(storage: Pick<Storage, 'removeItem'> | null, key: string): void {
  try {
    storage?.removeItem(key);
  } catch {
    // Nothing to clear.
  }
}

export const sheetRows = (sheet: AnswerSheet): Row[] => sheet.questions.map(rowFromQuestion);
