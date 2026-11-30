/**
 * Wording and geometry for the before-run panel (WP6). Every number arrives from
 * `estimate_generation`; this module only formats and positions them. Nothing here prices
 * a run, and the cap is the server's.
 */
import type { EstimateView } from '../api/newapp';
import { moneyShort } from './newapp';

/** "$0.18 to $0.24", or a single figure when the range is one value, or "free". */
export function rangeLabel(low: number, high: number): string {
  if (high === 0) return 'free';
  const a = moneyShort(low);
  const b = moneyShort(high);
  return a === b ? `about ${a}` : `${a} to ${b}`;
}

/** A free run: a stored, validated generation would be reused, so no provider call is made. */
export function isFree(estimate: EstimateView): boolean {
  return estimate.cache.hit === true && estimate.expected_cost_usd.high === 0;
}

/** The figure on the trigger: the middle of the range the run is expected to cost. */
export function triggerFigure(estimate: EstimateView): number {
  const { low, high } = estimate.expected_cost_usd;
  return (low + high) / 2;
}

export function triggerLabel(estimate: EstimateView): string {
  return isFree(estimate)
    ? 'Reuse the stored draft (free)'
    : `Draft CV and cover letter (paid, about ${moneyShort(triggerFigure(estimate))})`;
}

export interface Band {
  /** Percent of the axis. */
  left: number;
  width: number;
}

/** Where the estimate sits on a 0 to cap axis. Null when no cap is configured. */
export function scaleBand(estimate: EstimateView): Band | null {
  const cap = estimate.cap.configured ? estimate.cap.usd : null;
  if (!cap || cap <= 0) return null;
  const { low, high } = estimate.cost_usd;
  const left = Math.min(100, Math.max(0, (low / cap) * 100));
  const right = Math.min(100, Math.max(left, (high / cap) * 100));
  // A band under 1% of the axis would vanish; keep it visible without changing its start.
  return { left, width: Math.max(1, right - left) };
}

export function capLine(estimate: EstimateView): string {
  const cap = estimate.cap;
  if (!cap.configured || cap.usd === null) return 'No cost cap is set, so nothing stops the run at a limit.';
  const usd = moneyShort(cap.usd);
  if (cap.low_exceeds) return `Even the lowest estimate reaches the ${usd} cap, so the run would stop early and keep its drafts.`;
  if (cap.high_exceeds) return `The worst case can reach the ${usd} cap. The run stops there and keeps its drafts.`;
  return `The run stops if it would pass the ${usd} cap.`;
}

export function cacheLine(estimate: EstimateView): string {
  if (estimate.cache.hit) return `Cache: match. ${estimate.cache.reason}`;
  if (estimate.cache.use_cache === false) return 'Cache: off for this request, so a fresh draft will be made.';
  return 'Cache: no match, so a fresh draft will be made.';
}

export function freshnessLine(estimate: EstimateView): string {
  const p = estimate.prices;
  if (p.message) return p.message;
  if (!p.verified_on) return 'Price table: no verification date recorded.';
  const age = typeof p.age_days === 'number' ? `${p.age_days} ${p.age_days === 1 ? 'day' : 'days'} ago` : 'date unknown';
  return `Prices last checked ${p.verified_on} (${age})${p.stale ? ', which is past the point where they should be rechecked' : ''}.`;
}

/** The distinct model ids a run would use, in order. */
export function modelsUsed(estimate: EstimateView): string[] {
  return [...new Set(Object.values(estimate.models ?? {}))];
}
