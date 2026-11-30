import type { ProfileSummary } from '../api/types';

/** How the starting candidate was decided (ADR 0022). */
export type Resolution =
  | { id: string; reason: 'remembered' | 'sole' }
  | { id: null; reason: 'choose' | 'none' };

/**
 * ADR 0022, at startup:
 * - restore the remembered id only when that profile is currently usable;
 * - otherwise select the sole usable profile;
 * - with several usable profiles and no valid memory, require a choice (never the first one);
 * - with none, there is nothing to select.
 */
export function resolveInitialSelection(profiles: ProfileSummary[], remembered: string | null): Resolution {
  const usable = profiles.filter((p) => p.usable);
  if (remembered && usable.some((p) => p.id === remembered)) return { id: remembered, reason: 'remembered' };
  if (usable.length === 1) return { id: usable[0].id, reason: 'sole' };
  if (usable.length === 0) return { id: null, reason: 'none' };
  return { id: null, reason: 'choose' };
}
