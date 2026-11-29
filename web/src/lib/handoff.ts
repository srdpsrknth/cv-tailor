/**
 * The hand-off from Jobs to New application (WP11 → WP6).
 *
 * "Use this posting" stores one record here and navigates to `#new`. New application reads it
 * with {@link peekHandoff}, prefills its fields, and calls {@link clearHandoff} once the user has
 * the text in the editor. It lives in sessionStorage so a reload on `#new` keeps it, and in memory
 * when storage is unavailable. It is keyed to a candidate: a record for another profile is never
 * returned (ADR 0022), so switching candidate cannot leak one person's search into another's draft.
 */
import type { Handoff } from '../api/generated';

export const HANDOFF_KEY = 'cvtailor.posting-handoff';

export interface PostingHandoff extends Handoff {
  /** The candidate the search was run for. */
  profile_id: string;
}

let memory: PostingHandoff | null = null;

function storage(): Storage | null {
  try {
    return globalThis.sessionStorage ?? null;
  } catch {
    return null;
  }
}

/** Stamp `transferred_at` now: it records when the user chose the posting, not when it was searched. */
export function stampHandoff(handoff: Handoff, profileId: string, now: Date = new Date()): PostingHandoff {
  return {
    ...handoff,
    profile_id: profileId,
    provenance: { ...handoff.provenance, transferred_at: now.toISOString().replace(/\.\d{3}Z$/, '+00:00') },
  };
}

export function setHandoff(handoff: PostingHandoff): void {
  memory = handoff;
  try {
    storage()?.setItem(HANDOFF_KEY, JSON.stringify(handoff));
  } catch {
    // Memory copy remains.
  }
}

/** The pending hand-off for this candidate, or null. Does not remove it. */
export function peekHandoff(profileId: string): PostingHandoff | null {
  let found = memory;
  if (!found) {
    try {
      const raw = storage()?.getItem(HANDOFF_KEY);
      found = raw ? (JSON.parse(raw) as PostingHandoff) : null;
    } catch {
      found = null;
    }
  }
  return found && found.profile_id === profileId ? found : null;
}

export function clearHandoff(): void {
  memory = null;
  try {
    storage()?.removeItem(HANDOFF_KEY);
  } catch {
    // Nothing to do.
  }
}
