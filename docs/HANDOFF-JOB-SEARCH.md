# Handoff: job-search redesign

Read this first to resume the job-search redesign on any device, with any coding assistant (Claude Code, another LLM, or a person). **This file is the single source of truth for shared state.** Every session starts by reading it and ends by updating it (see [Sync protocol](#sync-protocol)).

## Where things stand

- **Branch:** `arundhathi/job-search-redesign`, cut from `refactor/architecture-v2` at `f819ada` (2026-11-30), and brought up to date with it at `5e363ad` (PR #3: Streamlit removed, the bridge moved to `backend/services/app_bridge.py`, ADR 0032 taken by cumulative revisions, so this design is **ADR 0033**). Work merges into `refactor/architecture-v2` by PR. Keep this branch after a merge; work continues on it. `master` is untouched.
- **Phase:** WP2 is complete. Versioned [source configuration](../backend/jobsearch/config.py) and [saved searches](../backend/jobsearch/saved.py), profile preferences and CLI commands are available. ADR 0033 remains Proposed.
- **Phase (cont.):** WP3 (engine) is done and merged into the integration branch (fast-forward to `7c96e2a`, owner-approved 2026-11-30). `jobsearch.service.search` runs fetch → normalise → dedupe → query → filters → eligibility → rank → global page, and the CLI `jobs search` uses it.
- **WP4:** The owner approved integration and the redesign branch fast-forwarded to `f1def50`. See [the source registry](../backend/jobsearch/registry.py) and [the CLI guide](HOW_TO_GENERATE.md#finding-jobs-to-apply-to).
- **Next step:** WP7a is merged (2026-12-10). WP5 (state and shortlist), WP6 (hand-off and paste-URL import) and WP10 (source coverage) run in parallel on `--wp5`, `--wp6` and `--wp10`; WP10's first round (catalogue, domains and markets, coverage, health, Jooble) is in review (2026-12-11). Then WP11 and the rest of WP10.
- **Test baseline:** `python scripts/test.py full` on 2026-11-30 → 2,259 passed, 5 skipped at WP2 code commit `715e336`; 2,342 passed, 5 skipped on `--wp3` at `5d31d30`; 2,448 passed, 5 skipped on `--wp4` at `5081aba` (2026-12-02); 2,451 passed, 5 skipped after WP0b (2026-12-10); 2,458 passed, 5 skipped on `--wp7a` (2026-12-10); 2,467 passed, 5 skipped after the WP7a review fixes.

## Connector→engine contract (WP3, published for WP4)

- **Where:** [`backend/jobsearch/contract.py`](../backend/jobsearch/contract.py), contract version 1, first pushed on `arundhathi/job-search-redesign--wp3` in the commit `feat(job-search): publish the connector→engine contract`. WP4 starts from that commit (merge or cherry-pick it into `--wp4`) until WP3 merges into the integration branch.
- **Source protocol:** a `BoardAdapter` per family with `family`, `capabilities: AdapterCapabilities`, `unavailable_reason(entry)` and `fetch(entry, ctx, hint) -> BoardFetch`. Adapters make every request through the engine's `FetchContext` (`get`, `get_json`, `get_text`, `may_fetch_more`) and let its `FetchError` subclasses propagate. They never filter by the user's query; `ProviderQuery` is only a retrieval hint for query-scoped providers.
- **Capabilities:** `server_filters`, `full_inventory`, `max_pages`, `cache` (`disk`, `memory` for transient-only terms, `none`), `requires_key`, `requires_attribution`. WP4's registry adds the policy verdict, evidence date and official quota.
- **Normalised job shape:** `models.job.Job`. `Job.source` is the board's config `source_id` (e.g. `personio:acme`), `Job.family` derives the family, `Job.source_id` is the provider's posting id, `description_kind` is `full`, `snippet` or `none`, and `attribution` credits an aggregator. `BoardFetch.raw_records` counts payload records so the funnel shows parse losses; `complete` is true only for a full fresh inventory.
- **Ownership:** WP3 owns `backend/models/job.py`, `contract.py` and the normalisation seam `jobsearch.normalize.annotate()`. WP4 may extend the bodies of the normalisation helpers (country inference, language detection) but keeps their signatures; shape changes go through WP3. WP4 owns `backend/jobsearch/sources/` and the registry, which replace WP3's interim `jobsearch/adapters.py`. Old `backend/services/job_*.py` stay until WP9.

## WP3 implementation notes (engine choices within ADR 0033)

These apply ADR 0033 where it leaves room. They are agent choices, not owner decisions; change them through review.

- **Modules:** `contract`, `fetch` (budget, pacing, 429, size cap, feed cache), `orchestrate`, `adapters` (interim, wraps the legacy normalisers), `normalize` (seam), `query`, `match`, `rank`, `service`. Old `services/job_*.py` stay until WP9; the API and bridge still use them (WP7).
- **Fetch defaults:** ADR §3 values. The CLI `--max-requests` default is now 30. A 503 without `Retry-After` is not retried. Fair scheduling keeps one request per not-yet-read board in reserve, so a paged board stops early with state `partial`. Feed bodies are cached only after the board parsed successfully. Cursors use a content hash of the snapshot, so a cached rerun keeps them valid.
- **Eligibility:** with no work-authorisation rules in the profile, country eligibility isn't checked and the result says so. A country that is neither home nor an override needs employer support ("check"). An unknown country is "check" when rules exist. A sponsorship refusal makes a posting ineligible only where support or a local permit is needed; an offer adds a ranking signal and stays "check". `visa_status` and the override's `work_authorization` label appear in the explanation only.
- **Languages:** wording maps to CEFR as native → C2, fluent/verhandlungssicher/very good → C1, good/gute → B2, basic/Grundkenntnisse → A2; other phrasing stays unknown. A confirmed C2 meets any stated or unstated level; otherwise an unstated or unconfirmed level gives "check". A required language missing from the profile is ineligible.
- **Visibility:** `include_uncertain_locations: false` hides inferred and unknown countries; a seniority filter keeps postings with no stated level. Interim adapters keep Ashby on hold (ADR §1) and report the other new families as `unsupported`.

## Read in this order

1. [AGENTS.md](../AGENTS.md): project rules (privacy, no paid calls without approval, no commit/push/merge without authorization).
2. This file, all of it.
3. [JOB_SEARCH_REDESIGN_PLAN.md](JOB_SEARCH_REDESIGN_PLAN.md): numbered requirements (R1–R27), the target design sketch and the work packages.
4. ADRs:
   - [0030](DECISIONS/0030-job-search-redesign.md): the audit requirements
   - [0033 (draft)](DECISIONS/0033-job-search-design.md): the design being written
   - [0008](DECISIONS/0008-job-sources.md): source policy, ToS first
   - [0018](DECISIONS/0018-job-discovery.md): what was built, and the principles to keep
   - [0031](DECISIONS/0031-web-ui.md): the web UI, `/api/v2`, `confirm_paid`, runs with SSE
5. [job-sources-research.md](analysis/job-sources-research.md): the evidence behind the current source choices and refusals.
6. [API_V2.md](API_V2.md): the jobs routes as they are today.
7. The code as it is today: `backend/services/job_*.py`, `backend/models/job.py`, `backend/cli/commands/jobs.py`, `backend/api_v2/routes_jobs.py`, the job functions in `backend/services/app_bridge.py`, `web/src/screens/Jobs.svelte`, `web/src/components/jobs/`.

## Decisions already made

Don't reopen these without the user.

| Date | Decided by | Decision |
|---|---|---|
| 2026-11-27 | owner | Redesign job search rather than patch it (ADR 0030). |
| 2026-11-30 | user | **Scope:** re-evaluate the whole job-search package: how searches are made, sources, source config, query and filters, eligibility, ranking and limit, orchestration, API and UI. Widen sources as far as compliance allows. Retire modules that aren't up to spec. The goals are modern, fast and reliable. |
| 2026-11-30 | user | **Target domains:** medtech, healthcare, CRO and life sciences, plus data analytics, analytics engineering and marketing data analysis. **Markets:** DACH first, then Ireland and the EU. |
| 2026-11-30 | user | **Gating:** the ADR and the build happen on the same branch. ADR 0033 is written first (WP1). Approval comes on the final PR. There is a light check-in with the user after WP1 (see the plan). |
| 2026-11-30 | user | **Workday:** (a) link cards per configured employer, with no fetching; (b) an opt-in listing connector per tenant, only where robots and terms allow, behind a research spike and an explicit ADR exception to 0008/0018; (c) coverage through aggregators. |
| 2026-11-30 | user | **New source kinds:** free-key official aggregator APIs (key in `.env`, e.g. Adzuna, Jooble, each verified against ToS first) and more keyless ATS families. A Bundesagentur partner application is **not** in scope. |
| 2026-11-30 | user | **LLM and cost:** search stays free and deterministic by default. An optional, confirm-first, paid enrichment step may use OpenRouter (the user has a key). Evaluate whether OpenRouter's web-search features give useful discovery at acceptable cost. Keep cost low and visible. |
| 2026-11-30 | user | **Hand-off:** (a) a result opens New application with the full description and provenance; (b) New application accepts **any pasted posting URL** (this pulls it out of ADR 0031's deferred list); (c) a per-profile **shortlist** with saved, applied and dismissed statuses. |
| 2026-11-30 | user | **Sync:** this tracked file is the single source of truth. It holds no personal data. |
| 2026-11-30 | user | **Existing profile defaults (R8, R11–R15):** label and include uncertain locations, eligibility marked “check” and mixed or unknown posting languages in the first search. English-only is explicit. Offer individual confirmation of inferred CEFR levels when editing a profile, with migration optional. |
| 2026-11-30 | user | **Jooble (R2):** defer building the adapter until terms covering the personal desktop workflow and the regional keys are available. |
| 2026-11-30 | user | **OpenRouter discovery research (R2):** authorize a one-time WP1 pilot of up to four generic DE/IE searches, with a USD 0.02 spend limit. The R24 confirm-first enrichment rules still apply. |
| 2026-11-30 | Codex, WP1 | **Paid discovery verdict (R2):** defer an adapter. The four-query pilot found four open matches beyond the sample for USD 0.007266. Three required a separate employer-site lookup. Revisit when current, canonical posting links can be obtained reliably under the source policy. |
| 2026-11-30 | user | **Bundesagentur credential (Q1, D17/R26):** leave Git history as is and remove the hardcoded value from `tools/probe_job_sources.py` in WP9. It is the widely published community key, the API refused it with 403, and job search does not use it, so no rotation or history rewrite. |
| 2026-12-10 | owner | **Plan revision 2026-12-09 confirmed:** WP0b, WP7a first, then WP5, WP6 and WP10 in parallel, then WP11, WP8 and WP9. |
| 2026-12-10 | owner | **Keyed aggregators (Q2, R31):** allow an official keyed API used within its published terms, even when the host's robots.txt disallows general crawling. One API at a time, starting with whichever covers Ireland. Each needs the owner's key and a dated terms check. |
| 2026-12-10 | owner | **Domains and markets per profile (Q3, R31):** the tool serves several candidates with different targets. No hardcoded defaults. Each profile is offered suggestions from its own profile and the candidate confirms them. The 2026-11-30 target-domain list was primarily one candidate's and is only an optional starting point. |
| 2026-12-10 | owner | **Paid enrichment (Q4, WP8):** keep it, optional and last. |
| 2026-12-10 | owner | **Workflow (Q5):** WP sessions commit and push their `--wpN` branches. The orchestrator merges reviewed work into this branch and reports each merge to the owner. Nothing goes to `master`. |

## Open questions for the user

Agents add questions here instead of guessing, and ask the user in chat as well. The user answers inline. Move each answered question into the Decisions table with a date.

- **Q6 (WP10, 2026-12-11): Jooble's terms for personal use.** Jooble publishes no separate API terms; its site terms (effective 2026-12-07) allow personal viewing and bar bots on the *Site*, and the API form asks for a website. The adapter is built and stays inactive until `JOOBLE_API_KEY_IE` is set. When requesting the Ireland key at `ie.jooble.org/api/about`, could you ask Jooble to confirm that one person reading results in a private desktop app is allowed? If they say no, remove the `jooble` board; the code can stay switched off. This supersedes the 2026-11-30 deferral under Q2.

## Work packages

Status values: `todo`, `claimed: <agent/model>, <date>`, `in review`, `done (<sha>)`. Details and "done when" criteria are in the [plan](JOB_SEARCH_REDESIGN_PLAN.md#work-packages).

| WP | Title | Status | Branch | Last commit |
|---|---|---|---|---|
| WP0 | Bootstrap: branch, handoff, plan, ADR skeleton | done (de64d5d) | `arundhathi/job-search-redesign` | `de64d5d` |
| WP1 | Research and ADR 0033 draft | done (8e3c0e8) | `arundhathi/job-search-redesign` | `8e3c0e8` |
| WP2 | Source config, profile additions, saved searches, CLI `jobs sources` | done (715e336) | `arundhathi/job-search-redesign` | `715e336` |
| WP3 | Engine: fetch, orchestration, query, match, eligibility, rank, service | done (7c96e2a) | `arundhathi/job-search-redesign` (via `--wp3`) | `7c96e2a` |
| WP4 | Connectors: fixes, country inference, language detection, new families, Workday | done (f1def50) | `arundhathi/job-search-redesign` (via `--wp4`) | `f1def50` |
| WP0b | Merge `refactor/architecture-v2`, remove the hardcoded credential (R26) | done (see log) | `arundhathi/job-search-redesign` | |
| WP7a | UI on the new engine: API v2 jobs routes, Jobs screen, sources editor, progress and cancel | done (6de7238), merged 2026-12-10 after orchestrator review | `arundhathi/job-search-redesign--wp7a` | `0ea3eed` |
| WP5 | State: sweep and expiry, shortlist | claimed: Claude Code (Sonnet 5.5), 2026-12-10 | `arundhathi/job-search-redesign--wp5` | |
| WP6 | Hand-off and paste-URL import | claimed: Claude Code (Sonnet 5.5), 2026-12-10 | `arundhathi/job-search-redesign--wp6` | |
| WP7 | Superseded by WP7a (2026-12-09 revision) | — | | |
| WP8 | Optional paid enrichment | todo | | |
| WP9 | Retire old modules, docs, ADR approval, final PR | todo | | Since WP7a these are unreachable dead code (no route, CLI command or test calls them): `app_bridge.search_from_fields`, `app_bridge.run_job_search`, `app_bridge.source_coverage` and `services/job_connectors.py` with its `SAMPLE_*` boards. Delete them with the other `services/job_*.py` modules. |
| WP10 | Source coverage: catalogues, per-profile domains, careers-page connector, keyed aggregators, source health | first round in review (catalogue, domains and markets, coverage, health, Jooble); the careers-page connector waits for WP6 | `arundhathi/job-search-redesign--wp10` | see log |
| WP11 | User intent: suggested searches, intent filters, must-have terms | todo | | |

## Sync protocol

Follow this exactly. A past agent hit its usage limit with uncommitted work and lost all of it.

**Start of a session**
1. `git fetch origin` then `git switch arundhathi/job-search-redesign` and `git pull --ff-only`. Use a worktree if the main checkout is on another branch. Then bring in other work: `git merge origin/refactor/architecture-v2`. Resolve conflicts (other work also edits ROADMAP, PROJECT_STATE and the ADR index, and may take ADR numbers), run the tests, and push the merge before claiming.
2. Read this file. Check "Next step", "Open questions" and the WP table.
3. Claim **one** WP: set its status to `claimed: <agent/model>, <date>`, commit (`chore(job-search): claim WPn`) and push **before** starting work. The claim is the lock. Never work on a WP someone else has claimed. If a claim is more than 3 days old and has no log entry, ask the user before taking it over.
4. Run the baseline tests and note the result.

**During**
- Keep commits small. Cite requirement numbers, e.g. `feat(job-search): per-board isolation (R4)`.
- Record new decisions in the Decisions table (with who decided), and new questions in Open questions. Don't decide anything that belongs to the user.

**End of a session, or before context or usage runs low**
1. Commit everything, even unfinished work (`wip(job-search): …`). Never leave uncommitted changes.
2. Update the WP row (status, branch, last commit) and "Where things stand → Next step".
3. Add a session log entry (format below) at the top of the log.
4. Push (only this branch or its WP sub-branches).

**Parallel agents.** Each WP that runs in parallel gets its own sub-branch, `arundhathi/job-search-redesign--wpN`, cut from the integration branch and merged back into it. Only one writer per set of files at a time. WP3 and WP4 can run in parallel once WP2 has fixed the interfaces. Name the lower-cost model or fixed-model role in each delegated assignment. Use Luna for bounded discovery and test runs and Sol for scoped implementation and review where available.

**Privacy.** The repository is shared, so tracked files never contain:
- profile data, or a candidate's own target-employer list
- keys or `.env` contents
- generated CVs or letters

The candidate's own board list stays in the private store (`<store>/profiles/<profile_id>/`). Its existing line format is the import input for R1:

```
ats:<lever|greenhouse|ashby>:<token>[:Company]
personio:<tenant>
softgarden:<tenant>
```

Lines starting with `#` are comments. Starter catalogues (R3) are public employer lists by domain and aren't tied to anyone.

**Tests.** No test makes a network call, and none makes a paid call. Live checks are opt-in tools, run only with the user's OK. Use `python scripts/test.py changed` while working. Run the full suite (`python scripts/test.py full`) before handing off a WP. For `web/` changes, also run `npm run check`, the unit tests and the Playwright jobs specs, and rebuild `web/dist`.

## Session log

Newest first. Use this format:

```
### YYYY-MM-DD, <agent/model>, WPn
- Changed: …
- Tests: <command> → <result>
- Commits: <sha> …
- Next: <one concrete step>
- Blockers or questions: …
```

### 2026-12-11, Claude Code (Sonnet 5.5), WP10 first round
- Changed: **Starter catalogue (R3):** `backend/jobsearch/catalogue.py` with 12 domains and 7 markets, and `backend/jobsearch/catalogues/boards.yaml` with 163 public boards checked live once on 2026-12-11 by the new opt-in `tools/verify_catalogue.py` (candidates in `tools/catalogue_candidates.txt`; evidence and the domain-by-market table in [job-sources-research.md](analysis/job-sources-research.md#wp10-starter-catalogue-verification-2026-12-11)). **Domains and markets (R31):** `backend/jobsearch/targets.py` stores `job_targets.yaml` per profile, suggests both deterministically from the profile, and reports coverage and gaps. **Source health (R32):** `backend/jobsearch/health.py` records each fetched search in `job_source_health.json` (last success and failure, consecutive failures, failing after three, cache age, fix hint); a held family or missing key is neutral. **Jooble (Q2):** `backend/jobsearch/sources/aggregators.py`, `BoardContext.post_json`, `JoobleSource` (`jooble:<cc>`, key `JOOBLE_API_KEY_<CC>`), active in the registry, memory-only, snippets with attribution, never drives expiry; inactive without the key. API: `catalogue`, `catalogue/add`, `targets`, `coverage`, health on sources and board status. Web: a "What to search for" panel (suggestions, coverage grid, gaps linking into the catalogue), the catalogue browser with bulk add inside the board editor, health in the editor and the board-status list.
- Tests: `pytest -q` → 2,498 passed, 5 skipped (baseline 2,467); `npm run check` clean; vitest 295 passed; Playwright 163 passed (all specs; `workspace-jobs` 19 with the new catalogue, coverage and health tests); `check:dist` current; API types current. Visual pass of the targets, coverage and board editor at 390, 1440 and 2560 px in both themes: no horizontal scroll; fixed the editor not refreshing health after a search and the coverage table stretching on wide screens.
- Commits: `e3ab54a` research, `3b2be11` catalogue model and verifier, `2236061` targets, coverage, health, Jooble, `e8aa2f2` API tests, `98cded0` web, `9982deb` catalogue data and docs, and the final docs commit.
- Review fixes (orchestrator review, 2026-12-11): health ignores outcomes that say nothing about a board (robots.txt never fetched, the run's overall time limit, a keyed API's quota) and records nothing when no board succeeded and every failure was unreachable or a timeout; a missing robots.txt has its own hint and a refused key names `JOOBLE_API_KEY_<CC>`; `job_source_health.json` is rewritten only on a state change or hourly, and removed boards are pruned. Coverage counts employer boards only; a keyed aggregator is named beside its market (`aggregator_note`). The sources view reports `capacity` (boards one search reads within its 30-request budget) with a server-worded warning, also shown after a bulk add. An unreadable `job_targets.yaml` returns suggestions with a `notice` and its revision, so the next save replaces it. New tests: offline with a key set, run deadline, quota, refused key, write throttling and pruning, capacity, unreadable targets, the Jooble two-page cap (2 searches + robots.txt), exact 409 on a stale bulk add. `pytest -q` → 2,507 passed, 5 skipped; vitest 295; Playwright 163; `check:dist` and API types current. Not done: an expiry test "through the sweep" for Jooble, because the new-engine sweep is WP5 and not on this branch; the adapter's `complete=False`/`PARTIAL` is tested, and the sweep test belongs with the WP5 merge.
- Next: the careers-page connector after WP6; a second, larger catalogue wave built from employers' real careers links; Adzuna as the next keyed aggregator (DE, AT, CH, NL; it has no Ireland).
- Blockers or questions: Q6 (Jooble personal-use confirmation, owner). The owner must request `JOOBLE_API_KEY_IE` before Jooble does anything. Workable rate-limited the catalogue run (92 boards unchecked). Some boards are over the 5 MiB response cap. Some adapter returns a list where `Job.resolved_remote` expects text (the verifier guards it; the engine should too).

### 2026-12-10, Claude Code (Sonnet 5.5), WP7a
- Changed: `/api/v2/profiles/{id}/jobs/*` now runs on `jobsearch.service` only (R22): search as an SSE run with progress per board, cancel and reattach (R7), global paging over the run's snapshot, the funnel and per-board status; boards (list, validate, add, enable, remove, import) and saved searches through `jobsearch.manage` with revision checks and backups; labels from `jobsearch.present`. Removed the legacy `/job-sources`, `{p}/job-search`, `{p}/jobs/search` and `/jobs/sources` routes and their schemas (D12, D16). `services/job_*.py` are untouched (WP9). The Jobs screen was rebuilt: query grammar help, filters, progress with cancel, board status, funnel, paging, saved searches, an empty state that leads to the new board editor, and the kept result card, match details, preview pane and hand-off. Sample boards exist only with `?api=mock`.
- Tests: `pytest -q` → 2,458 passed, 5 skipped. `npm run check` clean; vitest 288 passed; Playwright `workspace-jobs` 15 passed (offline boards in `web/tests/e2e/server/stub_jobs.py`); full Playwright run 159 passed (one palette focus test failed once and passed on rerun; not touched by WP7a). `check:dist` current; API types regenerated.
- Commits: `074b8ed` (API), `94cdb60` (screen), `f6303ae` (e2e), `b22ce1a` (docs).
- Review fixes (orchestrator review, 2026-12-10): search runs keep at most 3 finished snapshots per candidate and none older than 30 minutes; a cancel after the last board leaves the run complete; country and page-size errors carry a `problems` path; only a duplicate board is reported as one; pydantic errors never echo their input; `job_sources.yaml` and `saved_searches.yaml` keep their newest 10 backups. The screen puts a failed board switch back, keeps the page and cursor when a page move fails (inline error with Try again), shows "Loading the results" between the last event and the first page, ignores a slow reattach once the user has started a search, moves focus to the progress heading on start and cancel, refreshes saved searches when boards change, and "Search again" repeats the last request.
- Tests after the review fixes: `pytest -q` → 2,467 passed, 5 skipped; `npm run check` clean; vitest 295 passed; Playwright 161 passed; `check:dist` current.
- Next: review and merge WP7a; then WP5, WP6 and WP10.
- Blockers or questions: the CLI `jobs sources` commands do not use `jobsearch.manage` yet, so the CLI and the API keep separate edit code (follow-up, WP8 or WP9). A search of the owner's real boards was not run (it needs the owner's OK). The Ashby hold reason shown to users cites "ADR 0033 §1", which is internal wording.

### 2026-12-02, Codex (GPT-6), WP4 integration
- Changed: fast-forwarded the integration branch to the reviewed WP4 commit with the owner’s approval.
- Tests: fast-forward applied the previously verified WP4 tree. The full offline suite passed with 2,448 passed and 5 skipped before integration. `git diff --check` passed.
- Commits: `f1def50` integrated, followed by this handoff update.
- Next: claim WP5 or WP6 on its own worktree.
- Blockers or questions: no open integration questions. Existing source policy holds still apply.

### 2026-12-02, Codex (GPT-6), WP4
- Changed: resumed from the integrated WP3 contract and registered Recruitee XML, Teamtailor RSS, Workable public widget and d.vinci public portal. Added exact-route and robots checks, visible policy holds, Workday careers links, and fixes for Lever hybrid/company, Greenhouse full descriptions and requisition variants, and Personio links/descriptions. Added scoped country inference, posting language and explicit language-requirement evidence. Kept historical API behavior until WP7.
- Tests: baseline full → 2,342 passed, 5 skipped. During development `python scripts/test.py changed` found one stale robots fixture and the first full suite found two compatibility failures, all corrected. Final `python scripts/test.py full` at `5081aba` → 2,448 passed, 5 skipped, 12 Google GenAI deprecation warnings. No web files changed. No live or paid calls.
- Commits: `826f5a0` claim, `e9de0f5` public ATS adapters, `8b7beed` normalization, `cd7646d` registry/variants, `88acef9` outbound policy, `2d7ead7` links/CLI fixtures, `892e512` mixed-feed status, `f658fba` compatibility fixes, `5081aba` docs.
- Next: integrate the reviewed WP4 branch after owner approval. WP5 and WP6 can use the integrated WP3 contract in separate worktrees.
- Blockers or questions: no open design questions. Workday CXS stays inactive with no verified tenant permission. Ashby and Adzuna remain held and Jooble remains deferred per the recorded verdicts. For multi-market postings without explicit city-country pairs, the CLI labels the pairing uncertain. The earlier unmerged WP3 draft remains local in its original worktree.

### 2026-11-30, Claude Code (Opus 5.5), WP3
- Changed: published the connector→engine contract (`contract.py`, `Job.family`, `description_kind`, `attribution`). Built the engine in `backend/jobsearch/`: concurrent fetch with per-board isolation, per-host pacing, a run budget with fair scheduling, 429/Retry-After handling, a 5 MiB cap, cancellation and a ten-minute private feed cache (memory-only for Arbeitnow); the query language and single matcher; eligibility from home, permit and override countries with sponsorship stance; CEFR language checks; the seniority lexicon; explainable ranking; one global page with a cursor; and a funnel with exclusions by reason. Wired the CLI `jobs search` to `jobsearch.service` with every saved filter. Updated `HOW_TO_GENERATE.md`.
- Tests: new `test_jobsearch_fetch.py`, `test_jobsearch_engine.py`, `test_jobsearch_match.py` and CLI cases cover D1–D7, D14 and D15 offline. `python scripts/test.py full` → 2,342 passed, 5 skipped at `5d31d30` (baseline 2,259 + 83 new tests). No web files changed.
- Commits: `85776e5` claim takeover, `86439e0` contract, `f56f511` fetch, `82899dc` CLI wiring, `55b3a46` engine tests, `d608301` docs, `5d31d30` CLI defaults test port, plus WIP `wip(job-search)` and this handoff commit.
- Next: merged into the integration branch with the owner's OK (fast-forward). WP4 replaces `jobsearch/adapters.py` with `jobsearch/sources/` and the registry.
- Blockers or questions: Q1 (credential, D17/R26). The API, bridge and web UI still use the old engine until WP7.

### 2026-11-30, Claude Code (Opus 5.5), WP3 claim takeover
- Changed: the earlier WP3 run (claimed by Codex (GPT-6) at 21:54) stopped on another machine with no pushed work beyond the claim commit `91a2a27`. With the user's OK on 2026-11-30 the WP was restarted from scratch and the claim moved to Claude Code (Opus 5.5). Fixed the stale "Next step", recorded WP0's commit `de64d5d`, and added open question Q1 on the Bundesagentur credential (D17/R26).
- Tests: docs only; baseline at `91a2a27` is 2,259 passed, 5 skipped.
- Commits: this claim-takeover commit.
- Next: publish the connector→engine contract on `--wp3`, then build the engine.
- Blockers or questions: Q1 (owner).

### 2026-11-30, Codex (GPT-6), WP2
- Changed: added private YAML source and saved-search sidecars with validation, revisions and atomic backups. Added per-language CEFR confirmation and optional profile defaults, source management, saved-search commands and standalone profile-file search. The interim CLI uses only configured or explicitly selected boards and leaves legacy sweep records untouched until WP5.
- Tests: baseline full → 2,182 passed, 5 skipped. `python scripts/test.py changed` during development → 1,830 passed, 5 skipped. `python scripts/test.py full` at `715e336` → 2,259 passed, 5 skipped, 12 Google GenAI deprecation warnings. No web files changed. Verified the CLI guide offline against a synthetic store.
- Commits: `9c8e0ca` claim, `d851786` profile contract, `4227c39` source config, `6aff72c` CEFR suggestion guard, `1fe2623` saved searches and CLI, `5e66fa8` docs, `715e336` request-budget guard.
- Next: claim WP3 and use the committed configuration and profile interfaces. Claim WP4 separately for parallel connector work.
- Blockers or questions: none for WP3/WP4. The interim CLI can store advanced filters and new source types. Applying those filters and fetching the new source types land in WP3/WP4, and editor controls land in WP7. The Windows file-lock path was not exercised on macOS.

### 2026-11-30, Codex (GPT-6), WP1
- Changed: verified public ATS sources and country coverage samples, documented exact policy gates for aggregators and Workday, and drafted ADR 0033 through R27. Recorded all owner answers. The authorized OpenRouter pilot found four open matches beyond the sampled boards at USD 0.007266 across four searches. Deferred paid discovery.
- Tests: `python scripts/test.py changed` → exit 0, no tests selected for docs-only edits. Baseline and final `python scripts/test.py full` → 2,182 passed, 5 skipped, 12 Google GenAI deprecation warnings. No web files changed.
- Commits: `d313b9a` claim, `6df3bbb` ADR, `bd5f86f` Workday and aggregator research, `1081d4f` owner decisions, `941a821` ATS evidence, `8e3c0e8` discovery verdict and project state.
- Next: claim WP2 and fix the source configuration, profile and saved-search contracts before WP3 and WP4.
- Blockers or questions: no open owner questions. Workday CXS remains inactive without verified tenant permission. Jooble is deferred pending applicable terms and regional keys. No authenticated aggregator or Workday CXS payload was probed.

### 2026-11-30, Claude Code (Opus), WP0
- Changed: created the branch from `refactor/architecture-v2` (`f819ada`). Added this handoff, `JOB_SEARCH_REDESIGN_PLAN.md` and the ADR 0033 skeleton. Linked them from the ADR index, ROADMAP, PROJECT_STATE and ADR 0030. User decisions recorded above. Later the same day: merged `refactor/architecture-v2` at `5e363ad` (PR #3) into this branch and renumbered the design ADR from 0032 to 0033, because PR #3 used 0032 for cumulative revisions. Paths updated for the bridge move and the Streamlit removal.
- Code audit (done read-only this session, and folded into the plan's "Known defects" list): every ADR 0030 finding was confirmed, plus more (no global limit, dead "gone" filter, miscounted `not_shown`, a family-level "consulted" check that expires other boards' jobs, the prefilter and matcher disagreeing, a sponsorship blocker that fires on "we offer sponsorship", URL injection through tenants and tokens, a hardcoded credential in `tools/probe_job_sources.py`).
- Tests: docs only; no code changed.
- Next: WP1. Research the sources, the Workday spike and the OpenRouter cost check, then draft ADR 0033 and put its open questions to the user.

## Kickoff prompt

Paste this into a new session (any LLM) opened in a clone of the repository:

> You are continuing the CV Tailor job-search redesign. Work in the repo on branch `arundhathi/job-search-redesign` (create a worktree or switch to it; `git pull --ff-only` first). Read `AGENTS.md`, then `docs/HANDOFF-JOB-SEARCH.md`, and follow its read order and **sync protocol** exactly. Claim one work package by committing and pushing the claim before you start. Commit often. Before you stop, or if context or usage runs low: commit, update the WP table, add a session-log entry and push.
>
> Requirements are numbered in `docs/JOB_SEARCH_REDESIGN_PLAN.md`; cite R-numbers in commits and tests. Don't reopen the decisions in the handoff's "Decisions" table. Put new questions in "Open questions" and ask the user rather than guessing.
>
> Rules:
> - no network calls in tests
> - no paid calls without the user's explicit OK
> - no personal data, keys or generated documents in tracked files
> - ask before pushing to any branch other than this one and its `--wpN` sub-branches, and before opening or merging PRs
> - run `python scripts/test.py changed` while working and the full suite before handing off; for `web/` changes also run `npm run check` and the Playwright jobs specs
>
> Start with the WP in "Next step".
