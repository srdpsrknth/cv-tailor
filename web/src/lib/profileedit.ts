/**
 * Pure helpers for the profile editor (WP10). Nothing here knows a profile rule: the server
 * validates every edit. This file only
 *  - turns "the document as loaded" and "the document as edited" into the short list of
 *    operations WP2's `profile_edit` service understands (set, insert, remove, move), so that
 *    anything the editor did not touch is never written;
 *  - names fields, so a server problem path such as `experience[0].role` finds its field;
 *  - restates the profile's own country rules in plain words (it never invents wording).
 */

export type Json = null | boolean | number | string | Json[] | { [key: string]: Json };
export type Doc = { [key: string]: Json };
export type PathPart = string | number;

export interface EditOperation {
  op: 'set' | 'insert' | 'remove' | 'move';
  path: PathPart[];
  value?: Json;
  index?: number;
  from?: number;
  to?: number;
}

/** Top-level keys the generic editor does not render: the schema version is not a candidate fact. */
export const HIDDEN_KEYS = ['version'];
/** Lists that are always written whole, as WP2's `section_order_operations` does. */
export const WHOLE_LIST_PATHS = ['cv_section_order', 'cv_hidden_sections'];

export const clone = <T>(value: T): T => JSON.parse(JSON.stringify(value)) as T;
export const same = (a: Json, b: Json): boolean => JSON.stringify(a) === JSON.stringify(b);
const isObject = (v: Json | undefined): v is { [key: string]: Json } => typeof v === 'object' && v !== null && !Array.isArray(v);

/** The server's own path text: `experience[0].role`, `rules.country_overrides.DE.work_authorization`. */
export function pathLabel(path: PathPart[]): string {
  let out = '';
  for (const part of path) out += typeof part === 'number' ? `[${part}]` : out ? `.${part}` : part;
  return out;
}

/** A DOM id for a field, stable for a path. */
export function fieldId(path: PathPart[]): string {
  return `pf-${pathLabel(path).replace(/[^A-Za-z0-9]+/g, '-').replace(/-$/, '')}`;
}

export function getAt(doc: Json, path: PathPart[]): Json | undefined {
  let node: Json | undefined = doc;
  for (const part of path) {
    if (node === null || typeof node !== 'object') return undefined;
    node = (node as Record<string | number, Json>)[part];
  }
  return node;
}

/** The container at `path` and the last key, for writes. */
function parentOf(doc: Json, path: PathPart[]): { parent: Json[] | { [k: string]: Json }; key: PathPart } | null {
  if (path.length === 0) return null;
  const parent = getAt(doc, path.slice(0, -1));
  if (parent === null || typeof parent !== 'object' || parent === undefined) return null;
  return { parent: parent as Json[] | { [k: string]: Json }, key: path[path.length - 1] };
}

export function setAt(doc: Doc, path: PathPart[], value: Json): void {
  const where = parentOf(doc, path);
  if (where) (where.parent as Record<string | number, Json>)[where.key] = value;
}

export function insertAt(doc: Doc, path: PathPart[], index: number, value: Json): void {
  const list = getAt(doc, path);
  if (Array.isArray(list)) list.splice(index, 0, value);
}

export function removeAt(doc: Doc, path: PathPart[]): void {
  const where = parentOf(doc, path);
  if (!where) return;
  if (Array.isArray(where.parent)) where.parent.splice(Number(where.key), 1);
  else delete where.parent[String(where.key)];
}

export function moveAt(doc: Doc, path: PathPart[], from: number, to: number): void {
  const list = getAt(doc, path);
  if (!Array.isArray(list)) return;
  const [item] = list.splice(from, 1);
  list.splice(to, 0, item);
}

// --------------------------------------------------------------------------- diffing

/** An inserted object without the keys the user left empty, so the YAML stays as short as a hand edit. */
export function pruned(value: Json): Json {
  if (!isObject(value)) return value;
  const out: { [k: string]: Json } = {};
  for (const [key, v] of Object.entries(value)) {
    const kept = pruned(v);
    const empty = kept === null || kept === '' || (Array.isArray(kept) && kept.length === 0) || (isObject(kept) && Object.keys(kept).length === 0);
    if (!empty) out[key] = kept;
  }
  return out;
}

function sameMultiset(a: Json[], b: Json[]): boolean {
  if (a.length !== b.length) return false;
  const left = a.map((v) => JSON.stringify(v)).sort();
  const right = b.map((v) => JSON.stringify(v)).sort();
  return left.every((v, i) => v === right[i]);
}

/** Indexes of `a` and `b` that a longest common subsequence keeps. */
function lcsKept(a: Json[], b: Json[]): { a: Set<number>; b: Set<number> } {
  const sa = a.map((v) => JSON.stringify(v));
  const sb = b.map((v) => JSON.stringify(v));
  const table = Array.from({ length: sa.length + 1 }, () => new Array<number>(sb.length + 1).fill(0));
  for (let i = sa.length - 1; i >= 0; i -= 1) {
    for (let j = sb.length - 1; j >= 0; j -= 1) {
      table[i][j] = sa[i] === sb[j] ? table[i + 1][j + 1] + 1 : Math.max(table[i + 1][j], table[i][j + 1]);
    }
  }
  const keptA = new Set<number>();
  const keptB = new Set<number>();
  let i = 0;
  let j = 0;
  while (i < sa.length && j < sb.length) {
    if (sa[i] === sb[j]) { keptA.add(i); keptB.add(j); i += 1; j += 1; }
    else if (table[i + 1][j] >= table[i][j + 1]) i += 1;
    else j += 1;
  }
  return { a: keptA, b: keptB };
}

function diffList(path: PathPart[], before: Json[], after: Json[], ops: EditOperation[]): void {
  if (before.length === after.length) {
    // Same length: either edits in place, or the same items in another order.
    if (sameMultiset(before, after) && !same(before, after)) {
      const working = clone(before);
      for (let i = 0; i < after.length; i += 1) {
        if (same(working[i], after[i])) continue;
        const from = working.findIndex((v, k) => k > i && same(v, after[i]));
        ops.push({ op: 'move', path, from, to: i });
        const [item] = working.splice(from, 1);
        working.splice(i, 0, item);
      }
      return;
    }
    for (let i = 0; i < after.length; i += 1) diffValue([...path, i], before[i], after[i], ops);
    return;
  }
  // Items added or removed: keep what is unchanged, remove the rest (last first), insert the new ones.
  const kept = lcsKept(before, after);
  for (let i = before.length - 1; i >= 0; i -= 1) if (!kept.a.has(i)) ops.push({ op: 'remove', path: [...path, i] });
  for (let j = 0; j < after.length; j += 1) if (!kept.b.has(j)) ops.push({ op: 'insert', path, index: j, value: pruned(after[j]) });
}

function diffValue(path: PathPart[], before: Json | undefined, after: Json | undefined, ops: EditOperation[]): void {
  if (after === undefined || same(before as Json, after)) return;
  if (WHOLE_LIST_PATHS.includes(pathLabel(path))) { ops.push({ op: 'set', path, value: after }); return; }
  if (Array.isArray(before) && Array.isArray(after)) { diffList(path, before, after, ops); return; }
  if (isObject(before) && isObject(after)) {
    for (const key of Object.keys(before)) if (!(key in after)) ops.push({ op: 'remove', path: [...path, key] });
    for (const key of Object.keys(after)) {
      if (!(key in before)) ops.push({ op: 'set', path: [...path, key], value: pruned(after[key]) });
      else diffValue([...path, key], before[key], after[key], ops);
    }
    return;
  }
  // A whole object appearing where there was none (for example `rules`) is written without its empty keys.
  ops.push({ op: 'set', path, value: isObject(after) && !isObject(before) ? pruned(after) : after });
}

/** The operations that turn `original` into `draft`. Empty when nothing changed. */
export function buildOperations(original: Doc, draft: Doc): EditOperation[] {
  const ops: EditOperation[] = [];
  for (const key of Object.keys(draft)) {
    if (HIDDEN_KEYS.includes(key)) continue;
    diffValue([key], original[key], draft[key], ops);
  }
  return ops;
}

/** Replay operations on a copy, the way the service does (for tests and the mock API). */
export function applyOperations(doc: Doc, ops: EditOperation[]): Doc {
  const out = clone(doc);
  for (const op of ops) {
    if (op.op === 'set') setAt(out, op.path, clone(op.value as Json));
    else if (op.op === 'insert') {
      if (!Array.isArray(getAt(out, op.path))) setAt(out, op.path, []);
      const list = getAt(out, op.path) as Json[];
      list.splice(op.index ?? list.length, 0, clone(op.value as Json));
    } else if (op.op === 'remove') removeAt(out, op.path);
    else moveAt(out, op.path, op.from ?? 0, op.to ?? 0);
  }
  return out;
}

// --------------------------------------------------------------------------- labels and blanks

export function humanize(key: string): string {
  const text = key.replace(/_/g, ' ').replace(/\s+/g, ' ').trim();
  return text.charAt(0).toUpperCase() + text.slice(1);
}

const TITLE_KEYS = ['role', 'degree', 'name', 'title', 'company', 'institution', 'school', 'language', 'issuer'];

/** "Data Analyst, Northwind" for a list entry, or "Entry 3" when nothing identifies it. */
export function entryTitle(value: Json, index: number): string {
  if (typeof value === 'string') return value.length > 60 ? `${value.slice(0, 57)}...` : value || `Item ${index + 1}`;
  if (!isObject(value)) return `Entry ${index + 1}`;
  const parts = TITLE_KEYS.map((k) => value[k]).filter((v): v is string => typeof v === 'string' && v.trim() !== '');
  const [first, second] = parts;
  if (first && second && first !== second) return `${first}, ${second}`;
  return first ?? `Entry ${index + 1}`;
}

/** A new list entry shaped like an existing one: same keys, empty values. Null when no sibling shows the shape. */
export function blankLike(sample: Json | undefined): Json | null {
  if (sample === undefined) return null;
  if (typeof sample === 'string') return '';
  if (Array.isArray(sample)) return [];
  if (isObject(sample)) {
    const out: { [k: string]: Json } = {};
    for (const [key, v] of Object.entries(sample)) {
      out[key] = typeof v === 'boolean' ? v : typeof v === 'number' ? null : Array.isArray(v) ? [] : isObject(v) ? (blankLike(v) as Json) : typeof v === 'string' ? '' : null;
    }
    return out;
  }
  return null;
}

/** Problems keyed by field path; a problem for a path with no field still appears in the summary. */
export interface Problem { path: string; message: string }

export function problemsFor(problems: Problem[], path: PathPart[]): Problem[] {
  const label = pathLabel(path);
  return problems.filter((p) => p.path === label);
}

// --------------------------------------------------------------------------- country rules in words

export interface CountryRuleLine {
  /** The country as the profile names it, or a group label such as "Any other country". */
  where: string;
  text: string;
}

const asText = (v: Json | undefined): string => (typeof v === 'string' ? v.trim() : '');
const asList = (v: Json | undefined): string[] => (Array.isArray(v) ? v.filter((x): x is string => typeof x === 'string' && x.trim() !== '') : []);

/**
 * Which rule applies to which country, in plain words, from the profile's own `rules`.
 * It restates stored values and the documented precedence (a country override first; then the
 * home-country list; then the default label). It writes no authorization wording of its own.
 */
export function countryRuleLines(rules: Json | undefined): CountryRuleLine[] {
  const r = isObject(rules) ? rules : {};
  const overrides = isObject(r.country_overrides) ? r.country_overrides : {};
  const lines: CountryRuleLine[] = [];
  for (const [country, raw] of Object.entries(overrides)) {
    const o = isObject(raw) ? raw : {};
    const label = asText(o.work_authorization);
    const support = o.requires_employer_support !== false;
    const cv = label ? `The CV shows "${label}".` : 'The CV shows no work-authorization label.';
    const letter = support
      ? 'The cover letter addresses employer sponsorship and permit support.'
      : 'The cover letter does not mention sponsorship or permit support.';
    const basis = asText(o.authorization_basis);
    lines.push({ where: country, text: `${cv} ${letter}${basis ? ` Basis you recorded: ${basis}` : ''}` });
  }
  const names = new Set(Object.keys(overrides).map((c) => c.trim().toLowerCase()));
  const home = asList(r.home_countries).filter((c) => !names.has(c.trim().toLowerCase()));
  for (const country of home) lines.push({ where: country, text: 'Home country: no immigration label is added to the CV, and the letter carries no sponsorship wording.' });
  const permit = asList(r.local_permit_countries);
  if (permit.length) lines.push({ where: permit.join(', '), text: 'These countries issue their own permit, so an EU Blue Card is not claimed there.' });
  const visa = asText(r.visa_label);
  lines.push({
    where: 'Any other country',
    text: `${visa ? `The CV shows "${visa}".` : 'The CV shows no work-authorization label.'} The cover letter addresses employer sponsorship and permit support.`,
  });
  return lines;
}

// --------------------------------------------------------------------------- samples for new entries

/** Names of lists that are plain text items, so an empty one can still take a first item. */
export const TEXT_LIST_KEYS = ['bullets', 'technologies', 'summary_base', 'certifications', 'home_countries', 'local_permit_countries', 'banned_tools'];

/** First list item found at the same place in another entry (indexes treated as wildcards). */
export function findSample(doc: Json, path: PathPart[]): Json | undefined {
  const walk = (node: Json | undefined, rest: PathPart[]): Json | undefined => {
    if (node === undefined) return undefined;
    if (rest.length === 0) return Array.isArray(node) ? node.find((item) => item !== undefined) : undefined;
    const [head, ...tail] = rest;
    if (typeof head === 'number') {
      if (!Array.isArray(node)) return undefined;
      for (const child of node) {
        const found = walk(child, tail);
        if (found !== undefined) return found;
      }
      return undefined;
    }
    return isObject(node) ? walk(node[head], tail) : undefined;
  };
  return walk(doc, path);
}
