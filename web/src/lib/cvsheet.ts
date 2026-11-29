/**
 * The CV as plain blocks for the measured sheet, built from the saved `content.json`
 * (`detail.content.cv`) and the profile snapshot it was drafted from (`detail.snapshot`).
 *
 * Why a sheet and not the PDF: a PDF in an iframe or embed is drawn by the browser's own
 * viewer, whose text positions the page cannot read, so a leader line cannot find the
 * bullet it points at. The sheet carries the same words, in the PDF's section order, and
 * every block a suggestion can target has an anchor. The PDF itself is one click away
 * ("PDF" view) and is what the fit readout measures.
 */

import { bulletKey, standaloneKey, type EditKey } from './edits';

type Json = Record<string, unknown>;
const isObj = (v: unknown): v is Json => typeof v === 'object' && v !== null && !Array.isArray(v);
const str = (v: unknown): string => (typeof v === 'string' ? v.trim() : '');
const list = (v: unknown): unknown[] => (Array.isArray(v) ? v : []);

/** Case- and punctuation-insensitive key, so "core_analytics" matches "Core Analytics". */
export function fold(text: string): string {
  return text.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, ' ').trim();
}

export type Block =
  | { kind: 'name'; text: string }
  | { kind: 'contact'; text: string }
  | { kind: 'para'; text: string }
  | { kind: 'heading'; text: string }
  | { kind: 'role'; title: string; meta: string; anchor?: string }
  | { kind: 'label'; text: string; anchor?: string }
  | { kind: 'bullet'; text: string; claim?: number; anchor?: string; edit?: EditHandle }
  | { kind: 'line'; label?: string; text: string; anchor?: string; added?: { claim: number; text: string }[] };

/** What an editable bullet needs: its key, the saved wording and whether it was edited. */
export interface EditHandle {
  key: EditKey;
  original: string;
  edited: boolean;
}

/** One approved CV revision applied to the sheet: which claim, where, and the wording. */
export interface RevisionInsert {
  claim: number;
  anchor: string;
  text: string;
  replaceAt: number | null;
}

/** The sheet anchor a claim's `attach_to` points at. */
export function anchorFor(attachTo: Record<string, unknown>): string {
  const type = str(attachTo.type);
  if (type === 'experience') return `exp:${fold(str(attachTo.company))}`;
  if (type === 'experience_project') return `proj:${fold(str(attachTo.company))}/${fold(str(attachTo.project))}`;
  if (type === 'standalone_project') return `sproj:${fold(str(attachTo.project))}`;
  return `skill:${fold(str(attachTo.category))}`;
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
function when(value: string): string {
  if (/^present$/i.test(value)) return 'Present';
  const m = /^(\d{4})-(\d{2})/.exec(value);
  return m ? `${MONTHS[Number(m[2]) - 1] ?? ''} ${m[1]}`.trim() : value;
}
const range = (a: string, b: string) => [when(a), when(b)].filter(Boolean).join(' – ');

const TITLES: Record<string, string> = {
  experience: 'Professional Experience',
  projects: 'Projects',
  education: 'Education',
  certifications: 'Certifications',
  skills: 'Skills',
  languages: 'Languages',
  publications: 'Publications',
  activities: 'Activities',
};
const DEFAULT_ORDER = ['experience', 'projects', 'education', 'certifications', 'skills', 'languages'];

type Item = { text: string; claim?: number; edit?: EditHandle };

/** Non-empty bullets with the key of their place in `content.json` (indexes count the raw list). */
function editable(raw: unknown, keyOf: (index: number) => EditKey, edits: Record<EditKey, string>): Item[] {
  const items: Item[] = [];
  list(raw).forEach((value, index) => {
    const saved = str(value);
    if (!saved) return;
    const key = keyOf(index);
    items.push({ text: edits[key] ?? saved, edit: { key, original: saved, edited: key in edits } });
  });
  return items;
}

function applyInserts(items: Item[], anchor: string, inserts: RevisionInsert[]): Item[] {
  const out: Item[] = [...items];
  for (const ins of inserts.filter((i) => i.anchor === anchor)) {
    if (ins.replaceAt !== null && ins.replaceAt >= 0 && ins.replaceAt < out.length) out[ins.replaceAt] = { text: ins.text, claim: ins.claim };
    else out.push({ text: ins.text, claim: ins.claim });
  }
  return out;
}

export function buildSheet(
  content: unknown,
  snapshot: unknown,
  inserts: RevisionInsert[] = [],
  sectionOrder?: string[],
  edits: Record<EditKey, string> = {},
): Block[] {
  const cv = isObj(content) && isObj(content.cv) ? content.cv : {};
  const profile = isObj(snapshot) ? snapshot : {};
  const identity = isObj(profile.identity) ? profile.identity : {};
  const blocks: Block[] = [];

  const name = str(identity.full_name);
  if (name) blocks.push({ kind: 'name', text: name });
  const headline = str(cv.title) || str(identity.tagline);
  const contact = [str(identity.location), str(identity.email), str(identity.phone)].filter(Boolean).join('  |  ');
  if (headline) blocks.push({ kind: 'contact', text: headline });
  if (contact) blocks.push({ kind: 'contact', text: contact });
  for (const p of list(cv.summary)) if (str(p)) blocks.push({ kind: 'para', text: str(p) });

  const profileExperience = list(profile.experience).filter(isObj);
  const order = (sectionOrder?.length ? sectionOrder : list(profile.cv_section_order).map(str).filter(Boolean)) as string[];
  const hidden = new Set(list(profile.cv_hidden_sections).map(str));
  const sections = (order.length ? order : DEFAULT_ORDER).filter((s) => !hidden.has(s));

  for (const section of sections) {
    const title = TITLES[section];
    if (!title) continue;
    const start = blocks.length;
    blocks.push({ kind: 'heading', text: title });
    if (section === 'experience') {
      for (const [roleIndex, role] of list(cv.experience).entries()) {
        if (!isObj(role)) continue;
        const company = str(role.company);
        const source = profileExperience.find((e) => fold(str(e.company)) === fold(company));
        const place = source ? str(source.location) : '';
        const anchor = `exp:${fold(company)}`;
        blocks.push({ kind: 'role', title: `${str(role.role)}, ${company}`, meta: [place, range(str(role.start_date), str(role.end_date))].filter(Boolean).join(', '), anchor });
        for (const b of applyInserts(editable(role.bullets, (n) => bulletKey(roleIndex, n), edits), anchor, inserts)) {
          blocks.push({ kind: 'bullet', text: b.text, claim: b.claim, edit: b.claim === undefined ? b.edit : undefined });
        }
        for (const [projectIndex, project] of list(role.projects).entries()) {
          if (!isObj(project)) continue;
          const pAnchor = `proj:${fold(company)}/${fold(str(project.name))}`;
          blocks.push({ kind: 'label', text: `Project: ${str(project.name)}`, anchor: pAnchor });
          for (const b of applyInserts(editable(project.bullets, (n) => bulletKey(roleIndex, n, projectIndex), edits), pAnchor, inserts)) {
            blocks.push({ kind: 'bullet', text: b.text, claim: b.claim, edit: b.claim === undefined ? b.edit : undefined });
          }
        }
        const tech = source ? list(source.technologies).map(str).filter(Boolean) : [];
        if (tech.length) blocks.push({ kind: 'line', label: 'Technologies:', text: tech.join(', ') });
      }
    } else if (section === 'projects') {
      for (const [projectIndex, item] of list(cv.standalone_projects).entries()) {
        const projectName = isObj(item) ? str(item.name) : str(item);
        const fromProfile = list(profile.standalone_projects).filter(isObj).find((p) => str(p.name) === projectName);
        // Only a project whose bullets are saved in content.json can be edited; one named only
        // (its bullets come from the profile) is shown as it is.
        const own = isObj(item) && Array.isArray(item.bullets);
        const bullets = editable(own ? item.bullets : fromProfile?.bullets, (n) => standaloneKey(projectIndex, n), own ? edits : {});
        const anchor = `sproj:${fold(projectName)}`;
        blocks.push({ kind: 'label', text: projectName, anchor });
        for (const b of applyInserts(bullets, anchor, inserts)) {
          blocks.push({ kind: 'bullet', text: b.text, claim: b.claim, edit: own && b.claim === undefined ? b.edit : undefined });
        }
      }
    } else if (section === 'education' && cv.include_education !== false) {
      for (const ed of list(profile.education).filter(isObj)) {
        const years = [ed.start_year, ed.end_year].filter((y) => y !== null && y !== undefined).join(' – ');
        blocks.push({ kind: 'role', title: `${str(ed.degree)}, ${str(ed.institution)}`, meta: [str(ed.location), years].filter(Boolean).join(', ') });
      }
    } else if (section === 'certifications' && cv.include_certifications !== false) {
      for (const cert of list(profile.certifications)) {
        const text = isObj(cert) ? str(cert.name) : str(cert);
        if (text) blocks.push({ kind: 'line', text });
      }
    } else if (section === 'skills') {
      const skills = isObj(cv.skills) ? cv.skills : {};
      for (const [label, items] of Object.entries(skills)) {
        const anchor = `skill:${fold(label)}`;
        const added = inserts.filter((i) => i.anchor === anchor).map((i) => ({ claim: i.claim, text: i.text }));
        blocks.push({ kind: 'line', label: `${label}:`, text: list(items).map(str).filter(Boolean).join(', '), anchor, added });
      }
    } else if (section === 'languages') {
      const langs = list(profile.languages).filter(isObj).map((l) => `${str(l.name)} (${str(l.proficiency)})`);
      if (langs.length) blocks.push({ kind: 'line', text: langs.join(', ') });
    }
    if (blocks.length === start + 1) blocks.pop(); // no empty headings
  }
  return blocks;
}

/** Blocks that must stay with the block after them at a page end (no orphan headings). */
export function keepsWithNext(block: Block): boolean {
  return block.kind === 'heading' || block.kind === 'role' || block.kind === 'label';
}

/** All anchors present in the sheet, to tell whether a claim's target is shown. */
export function anchorsIn(blocks: Block[]): Set<string> {
  const out = new Set<string>();
  for (const b of blocks) if ('anchor' in b && b.anchor) out.add(b.anchor);
  return out;
}

/**
 * What the profile snapshot (the profile this draft was made from) already holds at a
 * claim's target, for "Profile has" and the context lines of the plan diff.
 */
export function targetItems(snapshot: unknown, attachTo: Record<string, unknown>): string[] {
  const profile = isObj(snapshot) ? snapshot : {};
  const type = str(attachTo.type);
  const company = fold(str(attachTo.company));
  const project = fold(str(attachTo.project));
  const entry = list(profile.experience).filter(isObj).find((e) => fold(str(e.company)) === company);
  if (type === 'experience') return entry ? list(entry.bullets).map(str).filter(Boolean) : [];
  if (type === 'experience_project') {
    const item = entry ? list(entry.selected_projects).filter(isObj).find((p) => fold(str(p.name)) === project) : undefined;
    return item ? list(item.bullets).map(str).filter(Boolean) : [];
  }
  if (type === 'standalone_project') {
    const item = list(profile.standalone_projects).filter(isObj).find((p) => fold(str(p.name)) === project);
    return item ? list(item.bullets).map(str).filter(Boolean) : [];
  }
  const skills = isObj(profile.skills) ? profile.skills : {};
  const key = Object.keys(skills).find((k) => fold(k) === fold(str(attachTo.category)));
  return key ? list(skills[key]).map(str).filter(Boolean) : [];
}

/** "Experience ‘Northwind Analytics GmbH’" from the API's target label. */
export function targetLabel(label: string): string {
  const text = label.replace(/'([^']*)'/g, '‘$1’');
  return text.charAt(0).toUpperCase() + text.slice(1);
}
