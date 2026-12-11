import type {
  CatalogueEntryView, CoverageView, JobTargetsView, SourceHealthView,
  BoardStatusView, ConfiguredSource, JobResultView, JobSearchDefaults, JobSearchPage, JobSearchStart, JobSourcesView,
  SavedSearchView, SearchEvent, SearchRunStatus, SearchValues, SourceFamily,
} from './generated';
import { ApiError } from './http';
import type { JobsApi } from './types';

/*
 * Fixture job search for `?api=mock` and design work (WP7a). No network. Every board here is a
 * labelled SAMPLE board and every posting is invented: sample boards exist only in mock mode and
 * never reach a real search (D12, R1). The labels stand in for the server's (`jobsearch.present`).
 */

const FAMILIES: SourceFamily[] = [
  { family: 'lever', name: 'Lever', status: 'active', status_label: 'Available', addable: true, reason: null, identifier: { field: 'token', label: 'Board token', hint: 'The name after jobs.lever.co/' }, regions: [{ value: 'global', label: 'Global (api.lever.co)' }, { value: 'eu', label: 'EU (api.eu.lever.co)' }], needs_company: false, needs_careers_url: false },
  { family: 'personio', name: 'Personio', status: 'active', status_label: 'Available', addable: true, reason: null, identifier: { field: 'tenant', label: 'Tenant', hint: 'The name before .jobs.personio.de' }, regions: [{ value: 'de', label: 'jobs.personio.de' }, { value: 'com', label: 'jobs.personio.com' }], needs_company: false, needs_careers_url: false },
  { family: 'greenhouse', name: 'Greenhouse', status: 'active', status_label: 'Available', addable: true, reason: null, identifier: { field: 'token', label: 'Board token', hint: 'The name after boards.greenhouse.io/' }, regions: [], needs_company: false, needs_careers_url: false },
  { family: 'arbeitnow', name: 'Arbeitnow', status: 'active', status_label: 'Available', addable: true, reason: null, identifier: null, regions: [], needs_company: false, needs_careers_url: false },
  { family: 'workday_link', name: 'Workday careers link', status: 'link_only', status_label: 'Link card only', addable: true, reason: 'Shown as a link to the careers page; never fetched.', identifier: { field: 'slug', label: 'Short name', hint: 'Your own short name for this employer, such as acme' }, regions: [], needs_company: true, needs_careers_url: true },
  { family: 'ashby', name: 'Ashby', status: 'hold', status_label: 'On hold', addable: false, reason: 'Ashby is on hold until its API robots policy can be verified (ADR 0033 §1).', identifier: { field: 'token', label: 'Board token', hint: '' }, regions: [], needs_company: false, needs_careers_url: false },
  { family: 'smartrecruiters', name: 'SmartRecruiters', status: 'excluded', status_label: 'Excluded', addable: false, reason: 'Excluded by the source policy: wildcard disallows the API origin.', identifier: null, regions: [], needs_company: false, needs_careers_url: false },
];

const STATES: Record<string, [string, string, string]> = {
  ok: ['Read in full', 'ok', 'ok'], cached: ['Cached copy', 'cached', 'ok'], partial: ['Partly read', 'partial', 'warn'],
  failed: ['Failed', 'failed', 'bad'], policy_blocked: ['Held by policy', 'held', 'warn'], cancelled: ['Cancelled', 'partial', 'warn'],
  link_only: ['Link only', 'link', 'neutral'],
};

const EXCLUSIONS: [string, string][] = [
  ['query_mismatch', 'Did not match the query'], ['country_mismatch', 'In another country'],
  ['location_unknown', 'Location unknown or uncertain'], ['city_mismatch', 'In another city'], ['not_remote', 'Not remote'],
  ['not_english', 'Posting not in English'], ['seniority_mismatch', 'Another seniority level'],
  ['eligibility_check_hidden', 'Marked check, hidden'], ['ineligible_hidden', 'Not eligible, hidden'],
];

const NOT_YET: SourceHealthView = { label: 'Not searched yet', tone: 'neutral', consecutive_failures: 0, failing: false };
const FAILING: SourceHealthView = {
  label: 'Failing: 3 searches in a row', tone: 'bad', consecutive_failures: 3, failing: true, failure_kind: 'not_found',
  last_failure: '2026-12-10T09:00:00+00:00', last_success: '2026-12-01T09:00:00+00:00',
  fix_hint: 'The board was not found. The employer may have moved to another careers platform or renamed the board: check their careers page, then remove this board and add the new one.',
};
const WORKING: SourceHealthView = { label: 'Working', tone: 'ok', consecutive_failures: 0, failing: false, last_success: '2026-12-10T09:00:00+00:00', cache_age_seconds: 240, cache_age_label: 'Cached 4 min ago' };

const DOMAINS = [
  ['medtech', 'Medtech', 'Medical devices, diagnostics hardware and digital health products'],
  ['healthcare', 'Healthcare and hospitals', 'Hospitals, clinics, care providers and health services'],
  ['life-sciences', 'CRO, pharma and life sciences', 'Contract research, pharma, biotech and laboratories'],
  ['data-analytics', 'Data and analytics roles', 'Employers with open data, BI, analytics or data science roles'],
  ['marketing-analytics', 'Marketing analytics roles', 'Employers with open marketing analytics, growth or CRM data roles'],
  ['software', 'Software and engineering', 'Software products, platforms and engineering teams'],
].map(([value, label, hint]) => ({ value, label, hint }));
const MARKETS = [['de', 'Germany'], ['at', 'Austria'], ['ch', 'Switzerland'], ['ie', 'Ireland'], ['nl', 'Netherlands'], ['eu', 'Rest of the EU'], ['remote-eu', 'Remote in Europe']]
  .map(([value, label]) => ({ value, label }));
const label = (rows: { value: string; label: string }[], value: string) => ({ value, label: rows.find((r) => r.value === value)!.label });

const CATALOGUE: Omit<CatalogueEntryView, 'in_list'>[] = [
  ['greenhouse', 'sample-medical', 'Sample Medical Devices', ['medtech', 'data-analytics'], ['ie', 'de'], 24],
  ['lever', 'sample-clinical', 'Sample Clinical Research', ['life-sciences'], ['ie'], 9],
  ['personio', 'sample-klinik', 'Sample Klinik', ['healthcare'], ['de'], 31],
  ['teamtailor', 'sample-insights', 'Sample Insights', ['marketing-analytics', 'data-analytics'], ['nl', 'remote-eu'], 6],
  ['recruitee', 'sample-labs', 'Sample Labs', ['life-sciences', 'data-analytics'], ['de', 'at', 'ch'], 12],
].map(([family, identifier, company, domains, markets, postings]) => ({
  id: `${family}:${identifier}`, family: family as string, family_name: (family as string)[0].toUpperCase() + (family as string).slice(1),
  identifier: identifier as string, company: `Sample: ${company as string}`,
  domains: (domains as string[]).map((d) => label(DOMAINS, d)), markets: (markets as string[]).map((m) => label(MARKETS, m)),
  verified_on: '2026-12-11', postings: postings as number,
}));

function source(family: string, identifier: string | null, label: string, enabled = true): ConfiguredSource {
  const f = FAMILIES.find((x) => x.family === family)!;
  return {
    source_id: identifier ? `${family}:${identifier}` : family, family, family_name: f.name, label, identifier,
    company: null, country_hint: null, enabled, status: f.status, status_label: f.status_label,
    available: f.status === 'active' || f.status === 'link_only', reason: f.reason ?? null,
    aggregator: false, health: family === 'personio' ? FAILING : family === 'lever' ? WORKING : NOT_YET,
  };
}

function posting(n: number, title: string, company: string, board: ConfiguredSource, over: Partial<JobResultView> = {}): JobResultView {
  const url = `https://example.test/${board.family}/${n}`;
  const description = `Synthetic posting ${n}. ${company} is hiring for its analytics team: dbt models, SQL pipelines and dashboards.`;
  return {
    key: `k${n}`, rank: n,
    job: { title, company, url, location_raw: 'Berlin, Germany', country: 'DE', remote: 'hybrid', posted_at: '2026-11-20T00:00:00+00:00', description, description_kind: 'full', attribution: null },
    source: board.source_id, source_label: board.label, family_name: board.family_name, score: 2,
    signals: [{ name: 'query_in_title', label: 'Query in the title', detail: 'analytics' }, { name: 'skills', label: 'Your skills', detail: 'SQL, dbt' }],
    eligibility: 'eligible', eligibility_label: 'Eligible', eligibility_tone: 'ok', eligibility_meaning: 'Nothing found in the posting rules you out.',
    findings: [], posting_language: 'en', posting_language_label: 'English', language_requirements: [], seniority: [],
    location_confidence: 'verified', location_label: 'Country stated by the source', has_description: true, duplicates: [],
    handoff: { job_description: description, company, role: title, work_country: 'DE', provenance: { url, source: board.source_id, posted_at: '2026-11-20T00:00:00+00:00', transferred_at: null } },
    ...over,
  };
}

/** Fixture job search for `?api=mock` and design work. No network, synthetic sample boards only. */
export function createJobsMock(wait: () => Promise<void>): JobsApi {
  let sources: ConfiguredSource[] = [
    source('lever', 'sample-nordwind', 'Sample: Nordwind Analytics'),
    source('personio', 'sample-team', 'Sample: Personio team'),
    source('arbeitnow', null, 'Sample: Arbeitnow feed'),
    source('ashby', 'sample-held', 'Sample: Ashby board'),
  ];
  let sourceRevision: string | null = 'mock-1';
  let saved: SavedSearchView[] = [];
  let targets: { domains: string[]; markets: string[]; revision: string | null } | null = null;
  let savedRevision: string | null = null;
  const runs = new Map<string, { values: SearchValues; events: SearchEvent[]; cancelled: boolean; finished: boolean }>();
  let counter = 0;

  const view = (): JobSourcesView => ({ revision: sourceRevision, sources: sources.map((s) => ({ ...s })), enabled_count: sources.filter((s) => s.enabled).length, families: FAMILIES });
  const bump = () => { sourceRevision = `mock-${++counter}`; };
  const check = (revision: string | null) => {
    if (revision !== sourceRevision) throw new ApiError(409, 'stale_sources', 'The profile document changed. Reload it and review the edit.');
  };

  const values = (body: JobSearchStart = {}): SearchValues => ({
    query: body.query ?? 'analytics', title_only: body.title_only ?? false, country: body.country ?? 'DE', city: body.city ?? '',
    remote_only: body.remote_only ?? false, english_only: body.english_only ?? false,
    include_uncertain_locations: body.include_uncertain_locations ?? true, include_uncertain_eligibility: body.include_uncertain_eligibility ?? true,
    show_ineligible: body.show_ineligible ?? false, seniority: body.seniority ?? [], limit: body.limit ?? 10,
    source_ids: body.source_ids ?? null, saved_search_id: body.saved_search_id ?? null,
  });

  function boardStatus(s: ConfiguredSource, cancelled: boolean): BoardStatusView {
    const state = cancelled ? 'cancelled' : s.status === 'hold' ? 'policy_blocked' : s.family === 'personio' ? 'failed' : 'ok';
    const [state_label, group, tone] = STATES[state];
    return {
      source_id: s.source_id, family: s.family, family_name: s.family_name, label: s.label, state, state_label, group, tone,
      jobs: state === 'ok' ? 7 : 0, raw_records: state === 'ok' ? 7 : 0, requests: state === 'policy_blocked' ? 0 : 1,
      message: state === 'failed' ? 'The board answered HTTP 503 (sample).' : state === 'policy_blocked' ? s.reason : null,
      retry_at: null, complete: state === 'ok', notes: [], health: s.health,
    };
  }

  function page(runId: string, cursor?: string | null): JobSearchPage {
    const run = runs.get(runId)!;
    const enabled = sources.filter((s) => s.enabled);
    const boards = enabled.map((s) => boardStatus(s, run.cancelled));
    const readable = enabled.filter((s) => boardStatus(s, run.cancelled).state === 'ok');
    const titles = ['Analytics Engineer', 'SQL Analyst', 'Marketing Data Analyst', 'BI Developer', 'Data Analyst (Werkstudent)', 'Analytics Lead', 'Product Analyst'];
    const all = readable.length ? Array.from({ length: 14 }, (_, i) => {
      const board = readable[i % readable.length];
      const over: Partial<JobResultView> = i === 1
        ? { eligibility: 'uncertain', eligibility_label: 'Check first', eligibility_tone: 'warn', eligibility_meaning: 'Something open decides whether you can apply.', findings: [{ code: 'language_level_unknown', eligibility: 'uncertain', detail: 'The posting asks for German; your level is not confirmed.', evidence: 'gute Deutschkenntnisse' }], posting_language: 'de', posting_language_label: 'German', location_confidence: 'inferred', location_label: 'Country inferred' }
        : i === 2 ? { has_description: false, job: { ...posting(i + 1, titles[i % titles.length], 'Sample Metrics', board).job, description: '', description_kind: 'none' }, handoff: { ...posting(i + 1, titles[i % titles.length], 'Sample Metrics', board).handoff, job_description: '', work_country: '' } }
          : {};
      return posting(i + 1, titles[i % titles.length], i % 2 ? 'Sample Metrics' : 'Nordwind Analytics (sample)', board, over);
    }) : [];
    const limit = run.values.limit;
    const offset = cursor ? Number(cursor) : 0;
    const results = all.slice(offset, offset + limit).map((r, i) => ({ ...r, rank: offset + i + 1 }));
    const exclusions = EXCLUSIONS.map(([reason, label]) => ({ reason, label, count: readable.length && reason === 'query_mismatch' ? 6 : readable.length && reason === 'ineligible_hidden' ? 1 : 0 }));
    const hidden = exclusions.reduce((n, e) => n + e.count, 0);
    return {
      request: run.values, query: run.values.query, snapshot_id: 'mock', fetched_at: '2026-12-10T09:00:00+00:00', boards,
      link_cards: [],
      funnel: { raw_records: all.length + hidden, normalized: all.length + hidden + 1, parse_errors: 0, deduplicated: all.length + hidden, duplicates_merged: 1, matched: all.length + 1, eligible: all.length - 1, check: 1, ineligible: 1, hidden, ranked: all.length, displayed: results.length, exclusions },
      results, page: { first: results.length ? offset + 1 : 0, last: results.length ? offset + results.length : 0, total: all.length, size: limit },
      next_cursor: offset + limit < all.length ? String(offset + limit) : null, notes: [], cancelled: run.cancelled,
    };
  }

  return {
    async getJobDefaults(): Promise<JobSearchDefaults> {
      await wait();
      return {
        values: values(), page_size_max: 100, enabled_boards: sources.filter((s) => s.enabled).length, configured_boards: sources.length,
        vocabulary: {
          board_states: Object.entries(STATES).map(([state, [label, group, tone]]) => ({ state, label, group, tone })),
          exclusions: EXCLUSIONS.map(([reason, label]) => ({ reason, label })),
          seniority: [['intern', 'Intern'], ['werkstudent', 'Working student'], ['thesis', 'Thesis'], ['entry', 'Entry level'], ['junior', 'Junior'], ['mid', 'Mid level'], ['senior', 'Senior'], ['lead', 'Lead']].map(([value, label]) => ({ value, label })),
        },
      };
    },
    async startJobSearch(profileId, body) {
      await wait();
      if ((body.country ?? '').toLowerCase() === 'atlantis') { const m = 'Unknown search country. Use a supported country name or code.'; throw new ApiError(400, 'invalid_request', m, [{ path: 'country', message: m }]); }
      if ((body.query ?? '').split('"').length % 2 === 0) throw new ApiError(400, 'invalid_query', 'A quoted phrase is missing its closing quote.');
      const runId = `mockrun${++counter}`;
      const saved_values = body.saved_search_id ? saved.find((s) => s.id === body.saved_search_id) : undefined;
      const v = values(saved_values ? { query: saved_values.query ?? '', ...(saved_values.filters as JobSearchStart) } : body);
      runs.set(runId, { values: v, events: [], cancelled: false, finished: false });
      const base = `/api/v2/profiles/${profileId}/jobs/searches/${runId}`;
      return { run_id: runId, profile_id: profileId, events_url: `${base}/events`, cancel_url: `${base}/cancel`, results_url: `${base}/results`, values: v };
    },
    subscribeJobSearch(_profileId, runId, onEvent, options = {}) {
      const run = runs.get(runId)!;
      let closed = false;
      const enabled = sources.filter((s) => s.enabled);
      const at = '2026-12-10T09:00:00.000Z';
      const script: SearchEvent[] = [
        { type: 'start', seq: 1, at, label: `Reading ${enabled.length} boards`, data: { total: enabled.length, boards: enabled.map((s) => ({ source_id: s.source_id, label: s.label, family_name: s.family_name })) } },
      ];
      let step = 0;
      const tick = () => {
        if (closed) return;
        let event: SearchEvent | undefined = script[step];
        if (!event) {
          const seq = step + 1;
          const index = step - 1;
          if (run.cancelled) event = { type: 'cancelled', seq, at, label: 'Search cancelled', data: { state: 'cancelled' } };
          else if (index < enabled.length) event = { type: 'board', seq, at, label: '', data: { ...boardStatus(enabled[index], false), done: index + 1, total: enabled.length } };
          else event = { type: 'done', seq, at, label: 'Search finished', data: { state: 'partial' } };
        }
        step += 1;
        run.events.push(event);
        if (event.seq > (options.after ?? 0)) onEvent(event);
        if (['done', 'cancelled', 'failed'].includes(event.type)) { run.finished = true; return; }
        setTimeout(tick, 150);
      };
      setTimeout(tick, 0);
      return { close: () => { closed = true; } };
    },
    async jobSearchStatus(_profileId, runId): Promise<SearchRunStatus> {
      await wait();
      const run = runs.get(runId);
      if (!run) throw new ApiError(404, 'unknown_run', 'No such search for this candidate.');
      return { run_id: runId, profile_id: _profileId, state: run.finished ? 'finished' : 'running', created_at: '', cancel_requested: run.cancelled, last_seq: run.events.length, events: [...run.events] };
    },
    async cancelJobSearch(_profileId, runId) {
      await wait();
      const run = runs.get(runId);
      if (run) run.cancelled = true;
    },
    async jobSearchResults(_profileId, runId, cursor) {
      await wait();
      if (!runs.has(runId)) throw new ApiError(404, 'unknown_run', 'No such search for this candidate.');
      return page(runId, cursor);
    },
    async listJobSources() {
      await wait();
      return view();
    },
    async validateJobSource(_profileId, spec) {
      await wait();
      if (!spec.identifier && spec.family !== 'arbeitnow') return { valid: false, message: "Enter the board's name.", problems: [{ path: 'identifier', message: "Enter the board's name." }] };
      if (spec.identifier && !/^[A-Za-z0-9][A-Za-z0-9_-]*$/.test(spec.identifier)) {
        const message = "Use the board's name as it appears in its address: letters, digits and hyphens only.";
        return { valid: false, message, problems: [{ path: 'identifier', message }] };
      }
      return { valid: true, source: source(spec.family, spec.identifier?.toLowerCase() ?? null, spec.company || spec.identifier || spec.family) };
    },
    async addJobSource(profileId, spec, expectedRevision) {
      check(expectedRevision);
      const result = await this.validateJobSource(profileId, spec);
      if (!result.valid || !result.source) throw new ApiError(422, 'source_invalid', result.message ?? 'Invalid board.', (result.problems ?? []) as { path: string; message: string }[]);
      if (sources.some((s) => s.source_id === result.source!.source_id)) throw new ApiError(422, 'source_invalid', 'This board is already in the list.', [{ path: 'identifier', message: 'This board is already in the list.' }]);
      sources = [...sources, result.source];
      bump();
      return view();
    },
    async setJobSourceEnabled(_profileId, sourceId, enabled, expectedRevision) {
      await wait();
      check(expectedRevision);
      sources = sources.map((s) => (s.source_id === sourceId ? { ...s, enabled } : s));
      bump();
      return view();
    },
    async removeJobSource(_profileId, sourceId, expectedRevision) {
      await wait();
      check(expectedRevision);
      sources = sources.filter((s) => s.source_id !== sourceId);
      bump();
      return view();
    },
    async previewJobSourceImport(_profileId, text) {
      await wait();
      const added: ConfiguredSource[] = [];
      const issues: { line: number; code: string; message: string }[] = [];
      text.split('\n').forEach((raw, i) => {
        const line = raw.trim();
        if (!line || line.startsWith('#')) return;
        const m = /^(?:ats:(lever|greenhouse):([A-Za-z0-9_-]+)(?::(.+))?|(personio|softgarden):([A-Za-z0-9-]+))$/.exec(line);
        if (!m) { issues.push({ line: i + 1, code: 'invalid', message: 'Expected ats:family:token[:Company], personio:tenant or softgarden:tenant.' }); return; }
        const family = m[1] ?? m[4];
        if (!FAMILIES.some((f) => f.family === family)) { issues.push({ line: i + 1, code: 'invalid', message: 'A supported source family is required.' }); return; }
        const id = (m[2] ?? m[5]).toLowerCase();
        if ([...sources, ...added].some((s) => s.source_id === `${family}:${id}`)) { issues.push({ line: i + 1, code: 'duplicate', message: 'Source identity duplicates an earlier or saved entry.' }); return; }
        added.push(source(family, id, m[3] ?? id));
      });
      return { added, issues, valid: !issues.length && added.length > 0 };
    },
    async importJobSources(profileId, text, expectedRevision) {
      check(expectedRevision);
      const preview = await this.previewJobSourceImport(profileId, text);
      if (!preview.valid) throw new ApiError(422, 'source_invalid', 'Fix the lines marked below before importing.', preview.issues.map((x) => ({ path: `line ${x.line}`, message: x.message })));
      sources = [...sources, ...preview.added];
      bump();
      return view();
    },
    async getJobCatalogue(_profileId, filters = {}) {
      await wait();
      const listed = new Set(sources.map((x) => x.source_id));
      const q = (filters.q ?? '').toLowerCase();
      const rows = CATALOGUE.filter((e) => (!filters.domain || e.domains.some((d) => d.value === filters.domain))
        && (!filters.market || e.markets.some((m) => m.value === filters.market)) && (!q || e.company.toLowerCase().includes(q)));
      return { domains: DOMAINS, markets: MARKETS, entries: rows.map((e) => ({ ...e, in_list: listed.has(e.id) })), matching: rows.length, total: CATALOGUE.length, verified_with: 'tools/verify_catalogue.py' };
    },
    async addCatalogueBoards(_profileId, ids, expectedRevision) {
      await wait();
      check(expectedRevision);
      const listed = new Set(sources.map((x) => x.source_id));
      const added = ids.filter((id) => !listed.has(id));
      if (!added.length) throw new ApiError(422, 'source_invalid', 'These boards are already in the list.');
      for (const id of added) {
        const e = CATALOGUE.find((x) => x.id === id)!;
        sources = [...sources, { ...source('lever', e.identifier, e.company), source_id: e.id, family: e.family, family_name: e.family_name }];
      }
      bump();
      return { sources: view(), added, skipped: ids.filter((id) => listed.has(id)) };
    },
    async getJobTargets(): Promise<JobTargetsView> {
      await wait();
      const base = { domain_options: DOMAINS, market_options: MARKETS };
      if (targets) return { ...base, confirmed: true, revision: targets.revision, domains: targets.domains, markets: targets.markets, suggestions: null };
      const pick = (rows: { value: string; label: string }[], chosen: Record<string, string>) => rows.map((r) => ({ value: r.value, label: r.label, selected: r.value in chosen, evidence: chosen[r.value] ? [chosen[r.value]] : [] }));
      return {
        ...base, confirmed: false, revision: null, domains: [], markets: [],
        suggestions: {
          domains: pick(DOMAINS, { 'data-analytics': 'Role: Analytical Engineer', 'life-sciences': 'Skills: Clinical data' }),
          markets: pick(MARKETS, { de: 'Home country', ie: 'Country rule in the profile' }),
          titles: ['Analytical Engineer'],
        },
      };
    },
    async saveJobTargets(_profileId, domains, markets, expectedRevision) {
      await wait();
      if ((targets?.revision ?? null) !== expectedRevision) throw new ApiError(409, 'stale_targets', 'The profile document changed. Reload it and review the edit.');
      if (!domains.length || !markets.length) throw new ApiError(422, 'source_invalid', 'Choose at least one domain and one market.', [{ path: 'targets', message: 'Choose at least one domain and one market.' }]);
      targets = { domains, markets, revision: `targets-${++counter}` };
      return this.getJobTargets(_profileId);
    },
    async getJobCoverage(): Promise<CoverageView> {
      await wait();
      if (!targets) throw new ApiError(409, 'targets_unconfirmed', 'Choose the domains and markets first.');
      const listed = new Set(sources.filter((x) => x.enabled && x.available).map((x) => x.source_id));
      const cells = targets.domains.flatMap((domain) => targets!.markets.map((market) => {
        const matching = CATALOGUE.filter((e) => e.domains.some((d) => d.value === domain) && e.markets.some((m) => m.value === market));
        const boards = matching.filter((e) => listed.has(e.id)).map((e) => ({ source_id: e.id, label: e.company }));
        const available = matching.filter((e) => !sources.some((x) => x.source_id === e.id)).length;
        const d = label(DOMAINS, domain).label; const m = label(MARKETS, market).label;
        return {
          domain, domain_label: d, market, market_label: m, boards, aggregators: [], count: boards.length, covered: boards.length > 0,
          catalogue_available: available,
          gap_message: boards.length ? null : available ? `No employer boards for ${d} in ${m}. Add from the catalogue (${available} available).` : `No employer boards for ${d} in ${m}, and the catalogue has none yet. Add an employer's board by name, or a keyed aggregator for this market.`,
        };
      }));
      return {
        domains: targets.domains.map((d) => label(DOMAINS, d)), markets: targets.markets.map((m) => label(MARKETS, m)), cells,
        gaps: cells.filter((c) => !c.covered).map((c) => c.gap_message!), unclassified: sources.filter((x) => listed.has(x.source_id) && !CATALOGUE.some((e) => e.id === x.source_id)).map((x) => ({ source_id: x.source_id, label: x.label })),
        note: 'Boards count when they are switched on and can be read now. The catalogue says which domains and markets each board serves; boards you added by name are listed separately.',
      };
    },
    async listSavedSearches() {
      await wait();
      return { revision: savedRevision, searches: saved.map((s) => ({ ...s })) };
    },
    async createSavedSearch(_profileId, body) {
      await wait();
      if (body.expected_revision !== savedRevision) throw new ApiError(409, 'stale_sources', 'The profile document changed. Reload it and review the edit.');
      if (!body.name.trim()) throw new ApiError(422, 'source_invalid', 'Give the search a name of up to 120 characters.', [{ path: 'name', message: 'Give the search a name of up to 120 characters.' }]);
      if (saved.some((s) => s.name.toLowerCase() === body.name.trim().toLowerCase())) throw new ApiError(422, 'source_invalid', 'A saved search already has this name.', [{ path: 'name', message: 'A saved search already has this name.' }]);
      const { name, query, expected_revision: _r, source_ids, ...filters } = body;
      saved = [...saved, { id: name.trim().toLowerCase().replace(/[^a-z0-9]+/g, '-'), name: name.trim(), query, source_ids: source_ids ?? null, filters, missing_source_ids: [] }];
      savedRevision = `saved-${++counter}`;
      return { revision: savedRevision, searches: saved.map((s) => ({ ...s })) };
    },
    async deleteSavedSearch(_profileId, searchId, expectedRevision) {
      await wait();
      if (expectedRevision !== savedRevision) throw new ApiError(409, 'stale_sources', 'The profile document changed. Reload it and review the edit.');
      saved = saved.filter((s) => s.id !== searchId);
      savedRevision = `saved-${++counter}`;
      return { revision: savedRevision, searches: saved.map((s) => ({ ...s })) };
    },
  };
}
