/**
 * The confirm-first review of suggested additions (ADR 0028), as a pure state machine.
 *
 * UI term: "suggested addition" (S1, S2 …). Code term: "claim". Two approvals exist and
 * are never merged:
 *   1. "Mark true and add to profile": plan (diff) → accept. Writes the profile after a backup.
 *   2. "Use in this CV": options → "Approve wording and save CV revision". Writes a new revision.
 * The second is reachable only from the first's result. Nothing is pre-selected.
 *
 * The reducer decides transitions only. Network calls live in the workspace store, which
 * sends the `*-ok` / `*-failed` events back. Limits come from the API with each claim.
 */
import type { Claim, ClaimAcceptance } from '../api/generated';
import { counterProblem, counterState } from './counter';

export type Phase =
  | 'pending'
  | 'editing'
  | 'planning'
  | 'confirming'
  | 'accepting'
  | 'dismissed'
  | 'inprofile'
  | 'undo-confirm'
  | 'undoing'
  | 'cv-loading'
  | 'cvedit'
  | 'cv-saving'
  | 'incv';

/** Phases that wait for the server; keys and buttons are ignored while in them. */
export const BUSY: ReadonlySet<Phase> = new Set(['planning', 'accepting', 'undoing', 'cv-loading', 'cv-saving']);

export interface PlanView {
  changes: string[];
  approach: string;
  warnings: string[];
  /** Why the profile would not change, from the API ("already states this", …). */
  skipped: string[];
}

export interface CardState {
  number: number;
  phase: Phase;
  /** The wording the profile would receive: the proposal, or the user's edit. */
  wording: string;
  /** The editor buffer while editing the profile wording. */
  draft: string;
  plan: PlanView | null;
  /** File name of the profile backup written by the accept. */
  backup: string | null;
  /** The profile changed since this was added: the user has been asked, and "Restore anyway" is on offer. */
  forceUndo: boolean;
  cvOptions: { sourceId: string; entries: string[] } | null;
  cvDraft: string;
  /** Null until the user chooses; never pre-ticked. */
  placement: 'add' | 'replace' | null;
  replaceAt: number | null;
  revision: string | null;
  /** A problem the user must fix, or a server error, shown on the card. */
  error: string | null;
  /** Where the error belongs, so the field can carry aria-invalid. */
  errorField: 'draft' | 'cv' | 'placement' | null;
}

export type CardEvent =
  | { type: 'edit' }
  | { type: 'draft'; text: string }
  | { type: 'save-edit' }
  | { type: 'cancel' }
  | { type: 'confirm' }
  | { type: 'plan-ok'; plan: PlanView }
  | { type: 'plan-failed'; message: string }
  | { type: 'accept' }
  | { type: 'accept-ok'; backup: string | null }
  | { type: 'accept-failed'; message: string }
  | { type: 'dismiss' }
  | { type: 'restore' }
  | { type: 'undo' }
  | { type: 'undo-go' }
  | { type: 'undo-ok' }
  | { type: 'undo-failed'; message: string; /** The profile was edited since: ask before restoring anyway. */ needsForce?: boolean }
  | { type: 'use' }
  | { type: 'cv-ok'; sourceId: string; entries: string[] }
  | { type: 'cv-failed'; message: string }
  | { type: 'cv-draft'; text: string }
  | { type: 'placement'; value: 'add' | 'replace' }
  | { type: 'replace-at'; index: number | null }
  | { type: 'approve' }
  | { type: 'approve-ok'; revision: string }
  | { type: 'approve-failed'; message: string };

export interface Limits {
  profile: number;
  cv: number;
}

export function limitsOf(claim: Claim): Limits {
  return { profile: claim.profile_entry_limit, cv: claim.cv_text_limit };
}

/** The starting state for a claim as the API reports it, plus any saved CV revision for it. */
export function initialCard(claim: Claim, revision: string | null = null): CardState {
  const accepted = claim.status === 'accepted';
  const write = (claim.write ?? null) as { backup?: string } | null;
  const wording = accepted && typeof claim.accepted_text === 'string' ? claim.accepted_text : claim.proposed_text;
  const base: CardState = {
    number: claim.number,
    phase: 'pending',
    wording,
    draft: wording,
    plan: null,
    backup: accepted ? write?.backup ?? null : null,
    forceUndo: false,
    cvOptions: null,
    cvDraft: wording,
    placement: null,
    replaceAt: null,
    revision: null,
    error: null,
    errorField: null,
  };
  if (accepted && revision) return { ...base, phase: 'incv', revision };
  if (accepted) return { ...base, phase: 'inprofile' };
  if (claim.status === 'rejected') return { ...base, phase: 'dismissed' };
  return base;
}

const clear = { error: null, errorField: null } as const;

export function reduce(card: CardState, event: CardEvent, limits: Limits): CardState {
  const { phase } = card;
  switch (event.type) {
    case 'edit':
      return phase === 'pending' ? { ...card, ...clear, phase: 'editing', draft: card.wording } : card;
    case 'draft':
      return phase === 'editing' ? { ...card, draft: event.text, ...(card.errorField === 'draft' ? clear : {}) } : card;
    case 'save-edit': {
      if (phase !== 'editing') return card;
      const problem = counterProblem(counterState(card.draft, limits.profile));
      if (problem) return { ...card, error: problem, errorField: 'draft' };
      return { ...card, ...clear, phase: 'pending', wording: card.draft.trim() };
    }
    case 'cancel':
      switch (phase) {
        case 'editing':
        case 'confirming':
          return { ...card, ...clear, phase: 'pending', plan: null, draft: card.wording };
        case 'undo-confirm':
        case 'cvedit':
          return { ...card, ...clear, phase: 'inprofile' };
        default:
          return card;
      }
    case 'confirm':
      return phase === 'pending' ? { ...card, ...clear, phase: 'planning' } : card;
    case 'plan-ok':
      return phase === 'planning' ? { ...card, phase: 'confirming', plan: event.plan } : card;
    case 'plan-failed':
      return phase === 'planning' ? { ...card, phase: 'pending', error: event.message, errorField: null } : card;
    case 'accept':
      // Only from the shown plan, and only when the plan would change the profile.
      if (phase !== 'confirming' || !card.plan || card.plan.changes.length === 0) return card;
      return { ...card, ...clear, phase: 'accepting' };
    case 'accept-ok':
      return phase === 'accepting'
        ? { ...card, ...clear, phase: 'inprofile', backup: event.backup, cvDraft: card.wording, plan: null }
        : card;
    case 'accept-failed':
      return phase === 'accepting' ? { ...card, phase: 'confirming', error: event.message, errorField: null } : card;
    case 'dismiss':
      return phase === 'pending' ? { ...card, ...clear, phase: 'dismissed' } : card;
    case 'restore':
      return phase === 'dismissed' ? { ...card, ...clear, phase: 'pending' } : card;
    case 'undo':
      return phase === 'inprofile' ? { ...card, ...clear, phase: 'undo-confirm', forceUndo: false } : card;
    case 'undo-go':
      return phase === 'undo-confirm' ? { ...card, ...clear, phase: 'undoing' } : card;
    case 'undo-ok':
      return phase === 'undoing' ? { ...card, ...clear, phase: 'pending', backup: null } : card;
    case 'undo-failed':
      if (phase !== 'undoing') return card;
      return event.needsForce
        ? { ...card, phase: 'undo-confirm', forceUndo: true, error: event.message, errorField: null }
        : { ...card, phase: 'inprofile', error: event.message, errorField: null };
    case 'use':
      return phase === 'inprofile' ? { ...card, ...clear, phase: 'cv-loading' } : card;
    case 'cv-ok':
      return phase === 'cv-loading'
        ? {
            ...card,
            phase: 'cvedit',
            cvOptions: { sourceId: event.sourceId, entries: event.entries },
            cvDraft: card.wording,
            placement: event.entries.length ? null : 'add',
            replaceAt: null,
          }
        : card;
    case 'cv-failed':
      return phase === 'cv-loading' ? { ...card, phase: 'inprofile', error: event.message, errorField: null } : card;
    case 'cv-draft':
      return phase === 'cvedit' ? { ...card, cvDraft: event.text, ...(card.errorField === 'cv' ? clear : {}) } : card;
    case 'placement':
      return phase === 'cvedit'
        ? { ...card, placement: event.value, replaceAt: event.value === 'add' ? null : card.replaceAt,
            ...(card.errorField === 'placement' ? clear : {}) }
        : card;
    case 'replace-at':
      return phase === 'cvedit' ? { ...card, replaceAt: event.index, ...(card.errorField === 'placement' ? clear : {}) } : card;
    case 'approve': {
      if (phase !== 'cvedit') return card;
      if (card.placement === null) {
        return { ...card, error: 'Choose whether to add it as a new item or replace one.', errorField: 'placement' };
      }
      if (card.placement === 'replace' && card.replaceAt === null) {
        return { ...card, error: 'Choose the item to replace.', errorField: 'placement' };
      }
      const problem = counterProblem(counterState(card.cvDraft, limits.cv));
      if (problem) return { ...card, error: problem, errorField: 'cv' };
      return { ...card, ...clear, phase: 'cv-saving' };
    }
    case 'approve-ok':
      return phase === 'cv-saving' ? { ...card, ...clear, phase: 'incv', revision: event.revision } : card;
    case 'approve-failed':
      return phase === 'cv-saving' ? { ...card, phase: 'cvedit', error: event.message, errorField: null } : card;
  }
}

/** Single-key shortcuts on a focused card (ACCEPTANCE.md: only on the focused card). */
export function keyEvent(phase: Phase, key: string): CardEvent | null {
  if (BUSY.has(phase)) return null;
  switch (key.toLowerCase()) {
    case 'a':
      return phase === 'pending' ? { type: 'confirm' } : null;
    case 'e':
      return phase === 'pending' ? { type: 'edit' } : null;
    case 'd':
      return phase === 'pending' ? { type: 'dismiss' } : null;
    case 'u':
      return phase === 'dismissed' ? { type: 'restore' } : phase === 'inprofile' ? { type: 'undo' } : null;
    case 'escape':
      return ['editing', 'confirming', 'undo-confirm', 'cvedit'].includes(phase) ? { type: 'cancel' } : null;
    default:
      return null;
  }
}

export function isSaved(phase: Phase): boolean {
  return ['inprofile', 'undo-confirm', 'undoing', 'cv-loading', 'cvedit', 'cv-saving', 'incv'].includes(phase);
}

/** "1 saved, 1 dismissed, 2 to review" (ACCEPTANCE.md: counted separately). */
export function progress(cards: CardState[]): { saved: number; dismissed: number; open: number; text: string } {
  const saved = cards.filter((c) => isSaved(c.phase)).length;
  const dismissed = cards.filter((c) => c.phase === 'dismissed').length;
  const open = cards.length - saved - dismissed;
  return { saved, dismissed, open, text: `${saved} saved, ${dismissed} dismissed, ${open} to review` };
}

/** What a screen-reader user hears after a transition, or null for none. */
export function announcement(before: CardState, after: CardState): string | null {
  const s = `S${after.number}`;
  if (after.error && after.error !== before.error) return `${s}: ${after.error}`;
  if (before.phase === after.phase) return null;
  switch (after.phase) {
    case 'editing':
      return `Editing the profile wording for ${s}. Save wording when done, or press Escape to cancel.`;
    case 'confirming':
      return `Confirm ${s}: the profile change is shown. Tab to "Yes, this is true: add to profile", or press Escape to cancel.`;
    case 'accepting':
      return `Adding ${s} to your profile.`;
    case 'dismissed':
      return `${s} dismissed. Press U or choose Restore to bring it back.`;
    case 'inprofile':
      if (before.phase === 'accepting') {
        return `${s} added to your profile.${after.backup ? ` A backup was written first: ${after.backup}.` : ''}`;
      }
      return before.phase === 'cvedit' || before.phase === 'undo-confirm' ? `${s}: cancelled. The profile entry stays.` : null;
    case 'pending':
      if (before.phase === 'dismissed') return `${s} restored to not reviewed.`;
      if (before.phase === 'undoing') return `${s} removed from your profile. The backup was restored.`;
      if (before.phase === 'editing') return `${s} wording updated.`;
      if (before.phase === 'confirming') return `${s}: cancelled. Your profile was not changed.`;
      return null;
    case 'undo-confirm':
      return `Undo ${s}: restoring ${after.backup ?? 'the backup'} is shown. Tab to "Restore backup", or press Escape to cancel.`;
    case 'cvedit':
      return `Use ${s} in this CV: choose where it goes, check the wording, then "Approve wording and save CV revision". Escape cancels.`;
    case 'cv-saving':
      return `Saving a CV revision with ${s}.`;
    case 'incv':
      return `CV revision saved with ${s}. The original draft is kept.`;
    default:
      return null;
  }
}

/**
 * Where focus goes after a transition: a button by its action name, the confirm group,
 * the editor, or the card itself. Busy phases keep focus where it is.
 */
export type FocusTarget = { kind: 'card' } | { kind: 'group' } | { kind: 'field' } | { kind: 'action'; act: string } | null;

export function focusAfter(before: Phase, after: Phase): FocusTarget {
  if (before === after || BUSY.has(after)) return null;
  switch (after) {
    case 'editing':
      return { kind: 'field' };
    case 'confirming':
    case 'undo-confirm':
    case 'cvedit':
      return { kind: 'group' };
    case 'pending':
      if (before === 'editing') return { kind: 'action', act: 'edit' };
      if (before === 'confirming' || before === 'planning') return { kind: 'action', act: 'confirm' };
      return { kind: 'card' };
    case 'inprofile':
      if (before === 'undo-confirm' || before === 'undoing') return { kind: 'action', act: 'undo' };
      if (before === 'cvedit' || before === 'cv-loading') return { kind: 'action', act: 'use' };
      return { kind: 'card' };
    default:
      return { kind: 'card' };
  }
}

export function planView(result: ClaimAcceptance): PlanView {
  return {
    changes: result.changes,
    approach: result.approach,
    warnings: result.warnings,
    skipped: result.skipped.map((s) => s.reason),
  };
}

/** The `edits` map for plan/accept: only sent when the user changed the proposal. */
export function editsFor(claim: Claim, card: CardState): Record<string, string> | null {
  return card.wording !== claim.proposed_text ? { [String(claim.number)]: card.wording } : null;
}
