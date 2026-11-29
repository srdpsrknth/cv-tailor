/**
 * The page-fit readout and ruler figures, read from the API's quality report for the saved
 * CV PDF (`GET …/applications/{job}?include_quality=true` → `document_quality[<cv pdf>]`).
 *
 * The page limit is the server's (`page_limit`). The pages, the measured blank tail and the
 * line pitch are the renderer's own measurements of the PDF (`layout`). This module only
 * converts the blank tail into whole lines of that pitch: it holds no limits. Until the API
 * returns `lines_spare` itself (reported in the WP5 gate notes), this is the one place that
 * conversion lives.
 */
import type { ApplicationDetail, Artifact } from '../api/generated';

const PT_PER_MM = 72 / 25.4;

export interface PageFit {
  page: number;
  usedFraction: number;
  blankTailPt: number;
}

export interface Fit {
  pdf: string;
  pages: number;
  limit: number | null;
  /** Whole lines of the body pitch left on the last page; null when the PDF carries no layout data. */
  linesSpare: number | null;
  leadingPt: number | null;
  bodySizePt: number | null;
  preset: string | null;
  pass: boolean | null;
  perPage: PageFit[];
  warnings: string[];
}

type Json = Record<string, unknown>;
const isObj = (v: unknown): v is Json => typeof v === 'object' && v !== null && !Array.isArray(v);
const num = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null);

/** The CV PDF's name: the artifact labelled "CV · PDF" if listed, else the first report with layout data. */
export function cvPdfName(detail: ApplicationDetail): string | null {
  const listed = (detail.artifacts ?? []).find((a: Artifact) => a.kind === 'pdf' && /^CV\b/.test(a.label));
  if (listed) return listed.name;
  const reports = isObj(detail.document_quality) ? detail.document_quality : {};
  return Object.keys(reports).find((name) => isObj(reports[name]) && 'bullet_lines' in (reports[name] as Json)) ?? null;
}

export function readFit(detail: ApplicationDetail): Fit | null {
  const name = cvPdfName(detail);
  const reports = isObj(detail.document_quality) ? detail.document_quality : {};
  const report = name ? reports[name] : undefined;
  if (!name || !isObj(report)) return null;
  const layout = isObj(report.layout) ? report.layout : null;
  const pages = num(report.page_count) ?? num(layout?.page_count) ?? 0;
  const limit = num(report.page_limit);
  const leading = num(layout?.leading);
  const perPage: PageFit[] = Array.isArray(layout?.pages)
    ? (layout!.pages as unknown[]).filter(isObj).map((p) => ({
        page: num(p.page) ?? 0,
        usedFraction: num(p.used_height_fraction) ?? 0,
        blankTailPt: (num(p.blank_tail_mm) ?? 0) * PT_PER_MM,
      }))
    : [];
  const last = perPage[perPage.length - 1];
  const linesSpare = leading && last && pages <= (limit ?? pages) ? Math.floor(last.blankTailPt / leading + 1e-6) : null;
  const warnings = [
    ...(Array.isArray(report.warnings) ? (report.warnings as unknown[]).map(String) : []),
    ...(Array.isArray(layout?.warnings) ? (layout!.warnings as unknown[]).map(String) : []),
  ];
  return {
    pdf: name,
    pages,
    limit,
    linesSpare,
    leadingPt: leading,
    bodySizePt: num(layout?.body_size),
    preset: typeof layout?.preset === 'string' ? (layout.preset as string) : null,
    pass: limit === null ? null : pages <= limit,
    perPage,
    warnings: [...new Set(warnings)],
  };
}

/** "1 of 2 pages" / "3 pages, over the 2-page limit". */
export function fitHeadline(fit: Fit): string {
  const pages = `${fit.pages} ${fit.pages === 1 ? 'page' : 'pages'}`;
  if (fit.limit === null) return pages;
  if (fit.pass) return `${fit.pages} of ${fit.limit} ${fit.limit === 1 ? 'page' : 'pages'}`;
  return `${pages}, over the ${fit.limit}-page limit`;
}

/** "4 lines spare on page 2". */
export function fitNote(fit: Fit): string {
  if (fit.pass === false) return `Content runs past page ${fit.limit}.`;
  if (fit.linesSpare === null) return 'Lines spare not measured for this PDF.';
  const n = fit.linesSpare;
  return `${n} ${n === 1 ? 'line' : 'lines'} spare on page ${fit.pages}`;
}
