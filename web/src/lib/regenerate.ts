/**
 * Wording and figures for "Regenerate (paid, about $X)". Every figure comes from the server's
 * estimate; this module only formats it. A regeneration is always a fresh, charged draft.
 */
import type { Estimate, RunEvent, RunStatus } from '../api/generated';

type Json = Record<string, unknown>;
const isObj = (v: unknown): v is Json => typeof v === 'object' && v !== null && !Array.isArray(v);
const num = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null);

const money = (n: number) => `$${n.toFixed(2)}`;

/** The range the server estimated, or null when it gave none. */
export function costRange(estimate: Estimate): { low: number; high: number } | null {
  const low = num(estimate.cost_usd?.low);
  const high = num(estimate.cost_usd?.high);
  return low === null || high === null ? null : { low, high };
}

/** "about $0.21": the middle of the server's range, to the cent. */
export function aboutCost(estimate: Estimate): string | null {
  const range = costRange(estimate);
  return range ? `about ${money((range.low + range.high) / 2)}` : null;
}

/** "$0.18 to $0.24": the server's range. */
export function rangeLabel(estimate: Estimate): string | null {
  const range = costRange(estimate);
  return range ? `${money(range.low)} to ${money(range.high)}` : null;
}

/** The cap sentence, or the server's own note when no cap is set. */
export function capLine(estimate: Estimate): string {
  const cap = isObj(estimate.cap) ? estimate.cap : {};
  const limit = num(cap.usd);
  if (limit !== null) return `It stops once spend reaches the ${money(limit)} cap; drafts made so far are kept.`;
  return typeof cap.note === 'string' ? cap.note : 'No cost cap is configured.';
}

/** "openrouter (claude-sonnet-5-5)" from the estimate's provider and models, for the confirm text. */
export function whoGetsIt(estimate: Estimate): string {
  const provider = typeof estimate.provider === 'string' ? estimate.provider : 'the configured provider';
  const models = isObj(estimate.models) ? [...new Set(Object.values(estimate.models).map(String))] : [];
  return models.length ? `${provider} (${models.join(', ')})` : provider;
}

export type RunPhase = 'idle' | 'running' | 'cancelling' | 'done' | 'failed' | 'cancelled';

/** The progress line for one event, or null when it adds nothing. */
export function progressLine(event: RunEvent): string | null {
  if (event.type === 'stage') return event.label ?? null;
  if (event.type === 'cache') return 'Checked for a stored generation';
  return null;
}

/** The message for a run that did not finish, from its outcome. */
export function failureMessage(status: RunStatus | null, fallback = 'The run did not finish.'): string {
  const outcome = status?.outcome;
  if (!outcome) return fallback;
  if (outcome.error_code === 'budget_exceeded') return `Stopped at the cost cap.${outcome.drafts_saved ? ' Your drafts so far were kept.' : ''}`;
  return outcome.error || fallback;
}
