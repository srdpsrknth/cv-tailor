# Job-search redesign plan

**Status:** Working plan, 2026-11-30. The design is decided in [ADR 0033](DECISIONS/0033-job-search-design.md) (Proposed) and approved on the final PR. Progress and shared state: [HANDOFF-JOB-SEARCH](HANDOFF-JOB-SEARCH.md).

This plan replaces the job-search implementation described in [ADR 0018](DECISIONS/0018-job-discovery.md). It meets the requirements in [ADR 0030](DECISIONS/0030-job-search-redesign.md) and the scope the user set on 2026-11-30 (recorded in the handoff's Decisions table).

## Goals

- **Useful results** for the target domains: medtech, healthcare, CRO and life sciences; data analytics, analytics engineering and marketing data analysis. DACH first, then Ireland and the EU.
- **Fast:** concurrent fetching and a feed cache, so changing a filter doesn't refetch anything.
- **Reliable:** one failing board never hides the others. Every exclusion is counted and explained. Nothing is dropped silently.
- **Compliant:** ADR 0008 still holds (official APIs and feeds first, robots.txt respected, an honest User-Agent). The only exception is the Workday connector, which needs an explicit ADR exception.
- **Free by default:** search makes no LLM call. Paid enrichment is optional, confirm-first and costed.
- **One path from a posting to an application:** from a search result or a pasted URL to New application.

## Ground rules

- Work on `arundhathi/job-search-redesign`, plus `--wpN` sub-branches for parallel work. Follow the handoff's sync protocol.
- Tests use synthetic profiles, a temporary store (`CVTAILOR_STORE`) and recorded payloads through `RecordingTransport`. No network calls, no paid calls.
- CLI, API and UI all call one service. The `/api/v2` routes hold no business rules, and the frontend never restates rules (ADR 0031; `tests/test_web_source_rules.py`).
- Profile changes are backward compatible and never rewrite a candidate's manual edits. New per-profile files sit next to `profile.yaml` in the private store.
- Each WP ends with: its tests passing, the full suite passing, the docs it affects updated, and a session-log entry in the handoff.

## Known defects in the current code (audit, 2026-11-30)

All are on `refactor/architecture-v2` at `f819ada`. They are listed so the replacement doesn't repeat them, and so tests can be written against them.

| # | Defect | Where |
|---|---|---|
| D1 | `limit` is applied per source inside each connector, and there is no global limit after ranking. A search can return up to 4×limit results, and later boards are never read. | `job_connectors.py:93-105, 143-160, 231-244, 280-296`; `job_search.py:204-222` |
| D2 | One failing board ends its whole source; the remaining boards are skipped. Running out of request budget does the same. | `job_connectors.py:235`; `job_search.py:143-148`; `job_http.py:229` |
| D3 | `rules.home_countries` is used as the eligibility filter. `country_overrides` and `local_permit_countries` are ignored. The excluded count is always 0. | `job_match.py:136-142, 319-331, 579-580`; `job_search.py:84, 233` |
| D4 | A country filter drops every posting that has no country (Personio always; some Arbeitnow and Greenhouse postings). | `job_normalize.py:504-508, 293, 381, 471` |
| D5 | Language proficiency is ignored (A2 counts as knowing German). "Deutsch" in the profile makes German-required postings INELIGIBLE, because one side is canonicalised and the other isn't. There is no "English postings only" option. | `job_match.py:135, 336-337, 400, 505-507` |
| D6 | Keywords are AND-only substrings. `c++` becomes `c`. The connector prefilter and the matcher use different haystacks and rules. | `job_normalize.py:522-534`; `job_match.py:258-271, 445` |
| D7 | The seniority list is hard-coded. "lead" matches "Lead Generation" and "Team Lead". There is no entry-level handling, and nothing comes from the profile. | `job_match.py:108, 279-283` |
| D8 | Lever maps hybrid to onsite and leaves the company empty. Greenhouse is fetched without `?content=true`. Personio has no URL and no description in the UI. | `job_normalize.py:331, 355-357, 388, 287`; `job_connectors.py:218, 223-224` |
| D9 | Expiry: on a filtered run, jobs outside the query count as missed. A failed source expires all its jobs. The "consulted" check is per family, so changing boards expires the other boards' jobs. The "gone" filter is dead code. The sweep record is never pruned. | `job_dedupe.py:341-375`; `job_search.py:140, 186-205` |
| D10 | 429 and Retry-After are not handled. `retryable` is never read. | `job_http.py:105-113, 256, 267` |
| D11 | `jobs search --profile <file>` is ignored. | `cli/commands/jobs.py:144-146` |
| D12 | The UI and API always use the `SAMPLE_*` boards. Any custom board would also be labelled "sample". | `app_bridge.py (was services_bridge.py):349`; `routes_jobs.py:40, 215` |
| D13 | Tenants and tokens go into hosts and paths without validation (URL injection, e.g. `evil.test/x#`). | `job_connectors.py:85-89, 132-140, 216-219`; `cli/commands/jobs.py:60-66` |
| D14 | The work-authorisation blocker fires on "we offer visa sponsorship". `visa_status` and `requires_employer_support` are not consulted. | `job_match.py:415-424` |
| D15 | "Show ineligible" also shows keyword mismatches. `not_shown` is miscounted. | `job_match.py:207`; `routes_jobs.py:309-314` |
| D16 | There are two API shapes for one search: the legacy `/job-search` and the v2 `/jobs/search`. | `api_v2/routes.py:888-908` |
| D17 | `tools/probe_job_sources.py` hardcodes a Bundesagentur client id and secret. | `tools/probe_job_sources.py:20-23` |

## Requirements

Cite these numbers in commits, tests and the ADR.

### Sources and configuration

- **R1. Per-profile source config.**
  - Stored in the private store at `<store>/profiles/<id>/job_sources.yaml`, separate from `profile.yaml`.
  - One loader serves the CLI, API and UI. The UI has an editor that saves with a backup and an atomic write (reuse the `services/profile_edit` pattern).
  - It imports the existing board-list line format (see the handoff).
  - Every tenant and token is validated with a strict pattern per platform. URLs are built only from an allowlisted host template per platform (fixes D13).
  - An empty config shows a clear empty state.
  - Sample boards exist only in mock or demo mode and are never mixed with real results (fixes D12).
- **R2. Source registry with declared capabilities.** Each family declares:
  - auth: none, or a key read from `.env`
  - what it can filter server-side and what is filtered locally
  - its ToS and robots verdict, with the date it was verified
  - its rate limits

  The families:
  - **Existing:** softgarden, Personio, Lever, Greenhouse, Ashby, Arbeitnow.
  - **Keyless ATS candidates,** each researched in WP1 before it is built: Recruitee, Teamtailor, Workable, JOIN, SmartRecruiters (stays excluded unless its robots.txt changes), and any others found.
  - **Free-key aggregators:** Adzuna, Jooble, and others found.
  - **Workday:** (a) link cards; (b) an opt-in per-tenant listing connector, gated on robots and terms; (c) reach through aggregators.
  - **OpenRouter web-search discovery:** paid, capped and confirm-first. Built only if WP1 shows it is worth the cost.
- **R3. Starter catalogues.** Public, live-verified employer-board catalogues by domain (medtech/health/CRO, data/analytics, marketing analytics) and region (DACH, IE, EU). The user picks entries into their own config. The catalogues aren't tied to any candidate.

### Orchestration

- **R4. Concurrent fetching** with:
  - per-host pacing
  - a global request budget
  - per-board isolation, so one failure never aborts the others
  - timeouts and a response size cap
  - 429 and Retry-After handling with bounded backoff
  - a per-board status in the result

  Fixes D2 and D10.
- **R5. Feed cache.** A short-TTL cache in the private store, so changing a filter re-ranks without refetching. An explicit "refresh" bypasses it.
- **R6. One pipeline:** collect everything → normalise → dedupe → filter → eligibility → rank → **global** limit with pagination. Report a funnel count at each stage, and exclusion counts by reason (fixes D1 and D15).
- **R7. Progress and cancel in the UI**, reusing the run and SSE pattern from ADR 0031.

### Data quality

- **R8. Country inference** from city, tenant or postal data, with `INFERRED` provenance. A posting with an unknown country is never dropped silently. Filters offer "include unknown or uncertain" (fixes D4). ADR 0018's rule that `is_dach` needs a verified country is revisited in ADR 0033.
- **R9. Connector fixes** (D8):
  - Lever: hybrid and company name
  - Greenhouse: `?content=true`
  - Personio: URLs and descriptions
  - Same-source req variants are grouped as visible variants, not hidden merges.
- **R10. Posting language.** Detect it deterministically, and extract the required languages and levels where they are stated.

### Matching

- **R11. Eligibility from the profile's work-authorisation model:** home countries, permit countries and country overrides.
  - A country that needs employer support shows as "check" (UNCERTAIN), not hidden.
  - Fix the blocker that fires on "we offer sponsorship" (D14).
  - Count eligibility exclusions separately from keyword mismatches (fixes D3 and D15).
- **R12. Languages.**
  - CEFR levels on profile languages, migrated from free text with a confirm step.
  - Canonical names, so "Deutsch" equals "German".
  - An "English postings only" option.
  - A check for "required level is above mine" (fixes D5).
- **R13. Query language.**
  - AND, OR, quoted phrases, `-exclude` and title-only.
  - The tokenizer keeps `c++`, `c#` and `.net`.
  - There is **one** shared matcher; the connector prefilter goes (fixes D6).
- **R14. Seniority preference in the profile.**
  - Levels: intern, Werkstudent, thesis, entry, junior, mid, senior, lead.
  - A German and English title lexicon.
  - No over-matching on "lead" (fixes D7).
- **R15. Saved searches per profile**, for example "clinical data" or "analytics engineer", with defaults. Usable from the CLI and the UI.
- **R16. Explainable ranking** from named evidence. ADR 0033 decides whether the plain count stays or tiered evidence replaces it, and records why.

### State

- **R17. Sweep and expiry, rewritten.**
  - Tracked per board actually consulted.
  - The seen-set doesn't depend on the query.
  - Old entries are pruned.
  - A failed or unconsulted board never expires jobs.
  - Expiry is shown in the UI.

  Fixes D9.
- **R18. Shortlist** per profile: saved, applied (linked to the application id) or dismissed. Dismissed postings stay hidden in later searches.

### Hand-off

- **R19. Result → New application.** The full description is fetched on demand when the feed had none. Provenance uses the existing `GenerationRequest` fields (URL, source, posted date, transfer time).
- **R20. Paste any posting URL into New application.**
  - One fetch, started by the user, with an honest User-Agent and a robots check.
  - JobPosting JSON-LD first, readable text as the fallback.
  - The user can edit the result before generating.

### Interfaces

- **R21. CLI parity:**
  - `jobs search` honours `--profile` (fixes D11)
  - `jobs sources list|add|remove|validate|import`
  - saved searches and the shortlist
- **R22. `/api/v2` routes** delegate to the service only. Remove the legacy `/job-sources` and `/profiles/{id}/job-search` routes (D16). (Streamlit was removed on 2026-11-30.)
- **R23. Svelte Jobs screen, redesigned:**
  - a sources editor
  - the new filters
  - the funnel and exclusions
  - progress and cancel
  - the shortlist
  - Workday link cards

  It follows `docs/design/DESIGN_SYSTEM.md` and the ACCEPTANCE rules, and the source-scan rules still apply.
- **R24. Optional paid enrichment** of shortlisted postings through OpenRouter: language level, seniority and sponsorship stance.
  - It shows an estimate first and requires `confirm_paid`.
  - Calls are recorded in `paid_calls.jsonl`.
  - Results are cached.

### Operations

- **R25. No network in tests.** Every new source gets recorded fixtures. The live smoke tool is opt-in.
- **R26. Remove the hardcoded credential** from `tools/probe_job_sources.py` (D17). If the tool still needs one, it reads it from the environment.
- **R27. Docs.**
  - ADR 0033 is approved on the final PR, and ADR 0030 is marked superseded.
  - Update `analysis/job-sources-research.md`, `API_V2.md`, the setup skill, PROJECT_STATE and the TESTING baseline.

## Target design sketch

WP1 confirms or changes this in ADR 0033.

The new package is `backend/jobsearch/`:

| Module | Responsibility |
|---|---|
| `config` | Per-profile source config: load, validate, save, import (R1) |
| `registry` | Source families and their capabilities (R2) |
| `sources/` | One module per family, each a thin adapter from payload to `Job` |
| `fetch` | Concurrent client: pacing, budget, retry, size cap, feed cache (R4, R5) |
| `normalize` | Shared helpers: country inference, language detection, remote mode (R8–R10) |
| `dedupe` | Merge on proof, plus visible same-source variants (from `job_dedupe.py`) |
| `query` | Query parser and the single matcher (R13) |
| `match` | Eligibility and evidence (R11, R12, R14) |
| `rank` | Ranking, global limit, pagination, funnel (R6, R16) |
| `state` | Sweep and expiry, shortlist, saved searches (R15, R17, R18) |
| `importer` | Fetching a posting URL and extracting it (R19, R20) |
| `service` | One `search()` and one `import_posting()`, used by the CLI, the API and the bridge |

**Kept, because it is up to spec:**
- the `Job` and `JobField` provenance model (`backend/models/job.py`)
- the dedupe-on-proof rules (`job_dedupe.py` §3 of ADR 0018)
- `RecordingTransport`, `build_user_agent` and `RobotsPolicy` (`job_http.py`)
- the evidence-based, explainable match result

**Retired once parity tests pass:**
- `backend/services/job_connectors.py`, `job_search.py`, `job_match.py`, `job_normalize.py`
- the job functions in `backend/services/app_bridge.py`
- `backend/api_v2/routes_jobs.py`, replaced by a new router
- the legacy routes

Tests that lock in wrong behaviour (the per-source limit; personio never claiming a country, when used to drop jobs) are rewritten against the R-numbers, not ported.

## Work packages

| WP | Content | Depends on | Suggested model | Done when |
|---|---|---|---|---|
| **WP1** | **Research and ADR 0033 draft.** Live-verify every candidate source with the probe tool and an honest User-Agent: ToS, robots, auth, coverage for the target domains in DE and IE (sample real queries), rate limits and cost. Run a Workday spike: the career-site JSON endpoint, robots per tenant, terms, the 2,000-result cap, throttling, and the link-card URL pattern. Run an OpenRouter web-search check: what it returns and the cost per search. Fix the architecture. Write the open questions into the handoff and ask the user. | — | Opus | The research doc is updated with dated evidence. ADR 0033 has every section written (Proposed). The user has answered the open questions (**check-in gate**). |
| **WP2** | Source config and validation (R1); profile additions (CEFR languages, seniority, posting-language and eligibility preferences; backward compatible, with migration); saved searches (R15); CLI `jobs sources` (R21) | WP1 | Sonnet | Round-trip, validation and injection tests pass. Importing the board-list format works. Old profiles load unchanged. |
| **WP3** | Engine: fetch and orchestration (R4–R6), query (R13), match and eligibility (R11, R12, R14), rank (R16), `service.search` | WP2 interfaces | Opus | Tests for every D1–D7, D14 and D15 scenario. Funnel counts are correct. A failing board is isolated. |
| **WP4** | Connectors: fix the existing ones (R9), country inference (R8), language detection (R10), the new ATS families and aggregators, Workday link cards and the opt-in connector | WP2 interfaces; can run alongside WP3 | Sonnet | Recorded fixtures per family. The registry declares capabilities and verdicts. No network in tests. |
| **WP5** | State: sweep and expiry (R17), shortlist (R18) | WP3 | Sonnet | Tests for every D9 scenario. Shortlist persistence and hiding work. |
| **WP6** | Hand-off and paste-URL import (R19, R20) | WP3 | Sonnet | JSON-LD and fallback extraction tested on fixtures. The robots refusal path is tested. Provenance is saved with the application. |
| **WP7** | API v2 routes, the Svelte Jobs screen, the sources editor, progress and cancel, the shortlist, removal of the legacy routes (R7, R21–R23) | WP3–WP6 | Opus review, Sonnet build | `TestClient` tests. `npm run check`, unit tests and Playwright jobs specs pass. Visual pass at 390, 1440 and 2560px in both themes. `web/dist` rebuilt. |
| **WP8** | Optional paid enrichment (R24) | WP7 | Sonnet | It never runs without `confirm_paid`. The estimate is shown. Calls are recorded. Tested with stub providers. |
| **WP9** | Starter catalogues (R3), retire the old modules, R26, docs (R27), the final PR into `refactor/architecture-v2` | all | Sonnet, Opus review | The full suite passes. A real search from the user's imported board list works in the CLI and the UI (run by the user or with the user's OK). A result and a pasted URL both reach New application. |

**Check-in gate after WP1.** The user chose "ADR and build together". WP2 still starts only after the user has answered the ADR's open questions, because those answers decide the config and profile schemas.

## Verification at the end

- `python scripts/test.py full`, `npm run check`, the web unit tests and the Playwright jobs specs pass on macOS. CI passes on all three OSes.
- With the user's permission, run a real search from the private board list: the CLI and the UI show the same results, the same funnel and the same exclusions.
- A result and a pasted URL (including a Workday posting page) each open New application with provenance.
- The shortlist survives a restart. Dismissed postings stay hidden. An applied posting links to its application.
