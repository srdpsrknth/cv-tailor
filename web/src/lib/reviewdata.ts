/**
 * Read-only review lists for the Checks, Tailoring, Profile changes and Cost and model views,
 * taken as they come from the saved application (`GET …/applications/{job}`). Status words
 * lead every item, so meaning never rests on colour (ACCEPTANCE.md).
 */
import type { ApplicationDetail } from '../api/generated';
import { fitHeadline, fitNote, type Fit } from './sheetfit';

type Json = Record<string, unknown>;
const isObj = (v: unknown): v is Json => typeof v === 'object' && v !== null && !Array.isArray(v);

export type CheckStatus = 'Pass' | 'Warning' | 'Problem' | 'Not checked';
export interface Check {
  status: CheckStatus;
  title: string;
  detail: string;
}

export function checks(detail: ApplicationDetail, fit: Fit | null): Check[] {
  const out: Check[] = [];
  if (fit) {
    out.push({
      status: fit.pass === false ? 'Problem' : fit.pass ? 'Pass' : 'Not checked',
      title: `CV ${fitHeadline(fit)}`,
      detail: fitNote(fit),
    });
    for (const w of fit.warnings) out.push({ status: 'Warning', title: w, detail: 'From the layout check of the saved PDF.' });
  } else {
    out.push({ status: 'Not checked', title: 'CV layout', detail: 'The saved CV PDF has no layout measurements.' });
  }
  const reports = isObj(detail.document_quality) ? detail.document_quality : {};
  for (const [name, report] of Object.entries(reports)) {
    if (!isObj(report)) continue;
    const engines = isObj(report.engines) ? Object.values(report.engines).filter(isObj) : [];
    const failed = engines.filter((e) => e.status !== 'ok');
    if (engines.length) {
      out.push({
        status: failed.length ? 'Warning' : 'Pass',
        title: failed.length ? `Text extraction issues in ${name}` : `PDF text extracts cleanly`,
        detail: failed.length ? failed.map((e) => String(e.status)).join(', ') : `${name} reads in order.`,
      });
    }
    const bullets = isObj(report.bullet_lines) ? report.bullet_lines : null;
    const long = bullets && Array.isArray(bullets.long_bullets) ? bullets.long_bullets : [];
    if (bullets) {
      out.push({
        status: long.length ? 'Warning' : 'Pass',
        title: long.length ? `${long.length} ${long.length === 1 ? 'bullet spans' : 'bullets span'} 3 or more lines` : 'No bullet runs past two lines',
        detail: `${String(bullets.checked ?? 0)} bullets checked.`,
      });
    }
  }
  for (const w of detail.warnings ?? []) out.push({ status: 'Warning', title: w, detail: 'The saved application record.' });
  return out;
}

export interface Change {
  section: string;
  kind: string;
  before: string;
  after: string;
}

export function tailoring(detail: ApplicationDetail): Change[] {
  return (detail.changes ?? []).filter(isObj).map((c) => ({
    section: String(c.section ?? ''),
    kind: String(c.kind ?? 'Changed'),
    before: String(c.before ?? ''),
    after: String(c.after ?? ''),
  }));
}

export interface Freshness {
  name: string;
  status: string;
  reasons: string[];
}

export function freshness(detail: ApplicationDetail): Freshness[] {
  const rows = isObj(detail.artifact_freshness) ? detail.artifact_freshness : {};
  return Object.entries(rows)
    .filter(([, v]) => isObj(v))
    .map(([name, v]) => ({
      name,
      status: String((v as Json).status ?? 'unknown'),
      reasons: Array.isArray((v as Json).reasons) ? ((v as Json).reasons as unknown[]).map(String) : [],
    }));
}

export interface Cost {
  models: [string, string][];
  calls: { step: string; cost: number | null }[];
  total: number | null;
  runType: string;
  created: string;
}

export function cost(detail: ApplicationDetail): Cost {
  const manifest = isObj(detail.manifest) ? detail.manifest : {};
  const models = isObj(manifest.models) ? Object.entries(manifest.models).map(([k, v]) => [k.replace(/_/g, ' '), String(v)] as [string, string]) : [];
  const calls = Array.isArray(manifest.calls)
    ? manifest.calls.filter(isObj).map((c) => ({
        step: String(c.step ?? c.name ?? c.purpose ?? 'Model call'),
        cost: typeof c.cost_usd === 'number' ? c.cost_usd : null,
      }))
    : [];
  const known = calls.filter((c) => c.cost !== null);
  return {
    models,
    calls,
    total: known.length ? known.reduce((sum, c) => sum + (c.cost ?? 0), 0) : null,
    runType: detail.run_type ?? '',
    created: detail.created_at,
  };
}

export const usd = (n: number | null) => (n === null ? 'not recorded' : `$${n.toFixed(2)}`);

export function dateLabel(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
}


/**
 * "Posting: https://… · posted 20 Nov 2026 · from Example board, via Jobs on 29 Nov 2026", from the
 * saved provenance (WP12). The URL is shown as plain text, never as a link. Null when none is saved.
 */
export function postingSource(provenance: unknown): string | null {
  if (!isObj(provenance)) return null;
  const text = (key: string): string => (typeof provenance[key] === 'string' ? (provenance[key] as string).trim() : '');
  const parts: string[] = [];
  if (text('url')) parts.push(`Posting: ${text('url')}`);
  if (text('posted_at')) parts.push(`posted ${dateLabel(text('posted_at'))}`);
  // A pasted link (job-search WP6) was read from its page, not chosen in Jobs.
  const pasted = text('source').endsWith('(pasted link)');
  const via = text('transferred_at') ? `, ${pasted ? 'read' : 'via Jobs'} on ${dateLabel(text('transferred_at'))}` : '';
  if (text('source')) parts.push(`from ${text('source')}${via}`);
  else if (via) parts.push(via.slice(2));
  if (!parts.length) return null;
  const line = parts.join(' · ');
  return `${line.charAt(0).toUpperCase()}${line.slice(1)}.`;
}
