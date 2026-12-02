# ADR 0033: Job-search design

**Status:** Proposed, 2026-11-30. The WP1 owner check-in is complete. The owner approves this ADR on the final PR.
**Supersedes, once approved:** [ADR 0030](0030-job-search-redesign.md), and the parts of [ADR 0018](0018-job-discovery.md) named in the "Retired" section below.
**Related:** [0008](0008-job-sources.md) (source policy), [0018](0018-job-discovery.md) (current design), [0031](0031-web-ui.md) (web UI and `/api/v2`), the [redesign plan](../JOB_SEARCH_REDESIGN_PLAN.md) and the [handoff](../HANDOFF-JOB-SEARCH.md).

## Context

ADR 0030 recorded that job search would be redesigned rather than patched, and listed the audit's requirements. A follow-up audit (2026-11-30) confirmed every finding and found more. They are listed as D1–D17 in the [plan](../JOB_SEARCH_REDESIGN_PLAN.md#known-defects-in-the-current-code-audit-2026-11-30).

## Decided by the user, 2026-11-30

These are the inputs to this ADR. They are not reopened here.

- **Scope:** the whole package is re-evaluated, from how a search is made to the UI. Sources are widened as far as compliance allows. Modules that aren't up to spec are retired.
- **Target domains:**
  - medtech, healthcare, CRO and life sciences
  - data analytics, analytics engineering, marketing data analysis

  Markets: DACH first, then Ireland and the EU.
- **Workday:**
  - link cards, with no fetching
  - an opt-in per-tenant listing connector, as an explicit exception to be justified in §1 below
  - coverage through aggregators
- **New source kinds:** free-key official aggregator APIs, and more keyless ATS families. No Bundesagentur partner application.
- **Cost:** free and deterministic by default. Optional, confirm-first, paid OpenRouter enrichment. OpenRouter web search is to be evaluated.
- **Hand-off:**
  - result → New application
  - paste any URL
  - a per-profile shortlist

## Decision

Use `backend/jobsearch/` as the implementation boundary. Its `service` owns search, import, profile-scoped state, and the results presented by all three clients. Source adapters return normalized postings, an observed identity set and completeness metadata. The service passes those records through `fetch`, `normalize`, `dedupe`, `query`, `match`, `rank` and `state`. `config` and `registry` supply source identities and access policy. `importer` is the posting-detail boundary. The team will verify the public contracts with offline fixtures before replacing callers.

### 1. Sources and compliance (R2, R3)

Apply [ADR 0008](0008-job-sources.md). In WP4 use documented APIs and supported syndication feeds, with a manual link when neither can be used. The [dated evidence and verdicts](../analysis/job-sources-research.md#wp1-revalidation-2026-11-30) govern activation for each family and exact host. Each registry definition declares authentication, server-supported filters, locally evaluated filters, terms and robots scope, date, linked evidence, and official quota when published. Local pacing and quota values are distinct from official limits. Unknown or blocked policy yields an actionable board status. A provider returning HTTP 200 is an availability observation. Evaluate the matching robots group and exact request target, including wildcard and end-anchor rules, consistently on all supported Python versions. Cover these rules with offline fixtures.

WP4 implements approved endpoints and tests policy refusals. Prefer Recruitee’s supported public XML feed, Teamtailor RSS, Workable’s public careers endpoint and d.vinci’s public job-portal API for the first new ATS adapters. Keep SmartRecruiters excluded, JOIN gated on employer authorization and Ashby on hold while its API robots policy is unavailable. Use Arbeitnow only for noncommercial transient viewing under its current terms. Defer Jooble implementation until DE/IE keys and applicable terms for the personal desktop workflow are available. Verify attribution, caching and shortlist retention under those terms before activation. Adzuna is held because the API host disallows automated access. Its documented market list has DE, AT and CH and omits IE. Search results preserve aggregator attribution, route through the provider's listing URL and label snippets as such. Aggregator query windows are partial by design and never drive sweep expiry. The four-query OpenRouter pilot cost USD 0.007266 and identified four open matches beyond the sampled ATS boards. Three of those four required a separate employer-site lookup. Defer paid discovery while the integration cannot reliably deliver current, canonical links under the source policy. Search remains deterministic and free. Section 11 specifies the separate enrichment workflow.

Workday link cards use configured employer careers URLs and perform no background requests. Permitted aggregators may surface Workday listings with their own provenance. The dormant CXS adapter is the sole proposed exception to ADRs 0008 and 0018's documented-feed rule. It requires owner-approved ADR 0033, affirmative permission covering the exact tenant/site and listing endpoint, a current robots verdict permitting that request, a configured tenant opt-in and an available family kill switch. Start with one in-flight request per host, a small page budget and no retry on access refusals. Stop on a block or pagination anomaly and treat budget, cap or partial pages as incomplete. Treat 2,000 results as a reported truncation signal with no current tenant-wide guarantee. WP1 found zero qualifying tenants. WP4 exposes validated careers links for cards and for listing configurations held by policy. It keeps CXS requests disabled. Listing fetch and detail import have independent authorization checks.

The [source registry](../../backend/jobsearch/registry.py) defines exact request routes and their evidence. The fetcher checks robots before reading a cached or live payload. A redirect is followed only to another allowed route for that board after checking the destination policy. Redirected bodies are not cached. Recruitee and d.vinci feeds can carry fields unrelated to search, so their raw responses bypass the feed cache.

WP9 ships neutral public starter catalogues by region and domain with dated board verification. People can choose entries to copy into their private configs. A public default config contains zero enabled real or demo boards.

### 2. Per-profile source configuration (R1)

One versioned `<store>/profiles/<id>/job_sources.yaml` contains a list of entries identified by a stable family and validated board identity. The family owns a discriminated schema for its settings. Each ATS entry has its token or tenant, and may carry an employer display name and a reviewed country hint. A provider account is represented by a fixed country slug and reads credentials only from approved environment variables. A Workday link card has a labelled HTTPS careers URL and a distinct identity. The listing connector also needs a registry policy record for the exact tenant and site.

Patterns are anchored per family and admit only that platform's documented ASCII slug alphabet. Reject whitespace inside tokens, URL syntax, dot segments, escapes, control characters, credentials, duplicate identities and unspecified keys. Apply validation to imported lines, edits and load. URL construction uses fixed host/path templates and validated path components. Use a fixed region-to-host map for multi-region APIs. Import the original line format and skip comments and blank lines. Show per-line errors and a preview before any atomic write. Reuse the profile editor's optimistic revision check, backups and atomic replacement. Missing config is an empty source list with actions to add, import or pick a catalogue. Demo boards require the explicit demo store or mock mode, with a separate run and result collection.

WP2 exposes `SourceConfig`, `SourceEntry`, `endpoint_for_source()`, and revisioned load and save operations in [jobsearch.config](../../backend/jobsearch/config.py). Use `source_id` for selections and state. Endpoint construction is separate from network authorization. Workday entries have no fetch endpoint in WP2.

### 3. Fetching and orchestration (R4–R7)

Use a bounded pool around the existing transport seam, with per-host scheduling for all consumers, one request budget per run, and a distinct result for each board. A minimal starting policy is four in-flight requests globally, one per host, a one-second minimum interval per host, a 30-request run budget, a 10-second total request deadline across connect, redirects and body and a 5 MiB decoded-body ceiling. Make these defaults testable and allow an individual policy to tighten them. Count policy GETs, pages and retries against the run budget. Honor numeric and HTTP-date Retry-After within the remaining time budget. A 429 without Retry-After may retry once with bounded backoff. Honor explicit waits beyond budget by skipping with a retry time. Budget, pacing and backoff are shared under lock and honor cancellation. Fair scheduling gives each board a chance before a large board consumes its page budget.

Cache successful feeds in the private store for ten minutes, keyed by board identity, endpoint version and server-side parameters. Read cache under the same policy gate and never store credentials in filenames or cache metadata. Use a memory-only snapshot for sources whose terms permit only transient viewing. Apply provider retention rules when saving shortlist metadata. Refresh bypasses the reusable feed cache. Filtering a completed search reruns the local pipeline over the same snapshot with zero fetches. A changed provider query can require an explicit new search because its result set is query-scoped. The cache and state layers distinguish full fresh board inventory, cache hits, partial windows, timeouts, policy blocks, budget skips, cancellation and errors. A cached or partial snapshot is useful for ranking and cannot advance expiry.

Reuse ADR 0031 run polling and SSE. Emit per-board and aggregate progress from the shared service, with terminal success, partial, cancelled or failed status. On cancel stop scheduling and retries, mark remaining boards, and avoid presenting the cancelled view as a completed sweep. Requests already in flight have bounded timeouts. Never update expiry from a cancelled run.

### 4. Normalisation and data quality (R8–R10)

Keep `Job` and `JobField` source evidence. Prefer explicit country codes and preserve conflicting evidence. Infer country from a unique locality plus region, an unambiguous postal rule or a confirmed single-country board hint. Multi-country boards and ambiguous names require additional evidence. `is_dach` retains verified-only semantics for existing consumers. The search geography classifier separately distinguishes verified DACH, inferred DACH, verified or inferred outside DACH and unknown. Show inferred and unknown status in filter counts and posting explanations. Provide an explicit control to include unknown or uncertain locations regardless of the initial default.

Map Lever hybrid and company correctly, request Greenhouse descriptions with `content=true`, and parse Personio descriptions and stable public posting links with tenant validation. Deduplicate across sources on proof and preserve source variants, cross-posted locations and requisition references. Keep distinct same-source requisition variants visible under their group. Use deterministic, versioned language detection with English, German, other, mixed and unknown outcomes. Extract evidence spans for explicitly required or preferred languages and CEFR or qualified fluency wording. Weak evidence and unfamiliar phrasing stay unknown.

### 5. Query language (R13)

Parse one grammar for all clients. Use implicit or explicit AND within a group, uppercase OR between groups, quoted phrases and unary `-` exclusions. Conjunction binds tighter than OR. Support a title-only option and `title:` on a term or phrase. Normalize with Unicode case-folding and token boundaries while preserving `c++`, `c#` and `.net`. Report malformed queries before fetching. Compile one matcher over normalized title and text, with location and company available as explicit filters. Provider search terms are coarse retrieval hints and carry their scope in the response. Eligibility, exclusions and evidence come from the shared local pipeline.

### 6. Eligibility, languages and seniority (R11, R12, R14)

Resolve authorization from the existing normalized profile rules for the posting's country. Apply country overrides first, then home country and actual permit evidence, and use visa status and employer-support requirements. A country in `local_permit_countries` has its own permit process and membership alone does not establish authorization. Classify `ELIGIBLE` when the work-authorization and explicit job constraints are satisfied, `UNCERTAIN` for ambiguous location, missing language evidence or required employer action, and `INELIGIBLE` for a confirmed incompatibility. Required support alone remains visible as “check.” Distinguish an explicit refusal of sponsorship from an offer and report the evidence span. For multiple locations, surface the matching location and preserve the other assessments. Exclusions have a primary reason for the funnel and may list multiple evidence reasons on a posting.

Add optional structured CEFR values to profile languages while preserving the original language entries. Canonicalize aliases such as Deutsch and German. Legacy prose can propose a level for the user to confirm. Compare a confirmed CEFR level with the posting’s explicit required level. An omitted or unconfirmed level remains unknown and cannot prove that a requirement is met or missed. Preferred languages contribute evidence without blocking eligibility. The first search includes labelled uncertain locations, eligibility marked “check” and mixed or unknown posting languages. The explicit English-only switch requires a detected English posting. Offer to confirm each inferred CEFR level when editing an existing profile, and keep migration optional. Profile seniority preferences use intern, Werkstudent, thesis, entry, junior, mid, senior and lead. Whole-title patterns in English and German detect explicit signals without treating lead generation as a job level. Explicit seniority filtering is separate from rating preference fit.

### 7. Ranking, limit and the funnel (R6, R16)

Rank by the count of distinct named positive signals, with deterministic tie-breaks on known posting date, descending, then stable posting identity. Count each evidence dimension once and list the reasons on every result. Sparse source fields do not justify weights that imply calibrated relevance. Eligibility and geographic confidence remain visible independently of score.

Collect, normalize, deduplicate, filter by query and visibility, assess eligibility, rank, then apply one global page size and cursor. Tie cursors to the stable snapshot and search revision. Report raw fetched, normalized, deduplicated, matched, eligible/check/ineligible, hidden and displayed totals. Preserve parse-error and per-board completeness diagnostics and count each hidden result once at the stage that removed it. A result below the page boundary remains in the ranked count.

### 8. State: sweep, expiry, shortlist and saved searches (R15, R17, R18)

Use versioned, atomic profile sidecars. Keep sweep state keyed by family, board identity and posting identity. Update only with a fresh complete inventory for the same board. The seen-set is captured before any local query or filter. Expire after two complete absences, record last seen and expiry time, and prune expired sweep records after 90 days. Never expire or prune shortlist entries through a sweep. A complete later inventory may mark a returning posting live. Show expired and unknown freshness separately.

The shortlist stores a stable identity, provenance and lifecycle with saved, applied and dismissed statuses. Applied links an application id after creation succeeds. Dismissed results are hidden across searches via proven aliases, and can be restored. An aggregator record obeys its retention policy. Persist saved searches in `saved_searches.yaml` through [jobsearch.saved](../../backend/jobsearch/saved.py), with stable ids, a name, query, selected sources and filters. Explicit fields override saved values, which override profile defaults. An omitted source selection follows all enabled configured sources and explicit selections use `source_id`. Changes to source config surface stale references for correction. Use the same state operations in CLI and UI. Until WP5 supplies board-level expiry, the CLI leaves legacy sweep records untouched.

### 9. Hand-off and URL import (R19, R20)

A result opens an editable New application form with the complete description where available. If a listing offers only a snippet, the user's transfer requests the detail through the importer. Reuse the established generation provenance fields for posting URL, source, posted date and transfer time. Preserve provider attribution and distinguish full, snippet, failed and manually supplied description states.

Accept any pasted posting URL as input. For automatic retrieval, permit only public HTTP(S) URLs and block private, loopback, link-local and other non-public destinations before connecting. Disable automatic redirects. For every hop, validate the address, bind the connection to an approved resolution, and re-check policy and robots using an honest User-Agent. A provider request takes no redirects when its credentials appear in headers, query or path. Bound time, body size and redirects. Perform one user-initiated detail operation without page crawling, script execution or background polling. Use JobPosting JSON-LD first, matching the requested posting where several objects exist, then safe readable text. Show structured provenance and editable text. A policy refusal or failed retrieval leaves the manual form ready for pasted text.

### 10. Interfaces: CLI, API v2 and web UI (R21–R23)

CLI commands use explicit profile selection. `jobs search` honors its documented `--profile` option and scoped profile data. `jobs sources list|add|remove|validate|import`, saved searches and shortlist commands use the same schema and mutations as the web UI. The web server calls one profile-scoped service; no source decisions, matching rules, funnel math or paid gating lives in route or Svelte code. The API returns stable posting ids, an opaque cursor, counts, source status, progress and provenance. Reuse the current run/SSE contract and migrate the v2 jobs routes as one interface. Remove the legacy source and search entry points after parity verification.

The Svelte Jobs screen shows source and saved-search management, new filters, results and exclusions, source errors and partial availability, progress and cancel, shortlist and Workday link cards. Use the established design system and accessibility rules. Keep explicit actions for Run, Refresh, Cancel, Save, Dismiss and New application. Check the jobs specs and screenshots under the plan's viewport and theme matrix and build the bundle in WP7.

### 11. Optional paid enrichment (R24)

Enrich shortlisted postings only after showing the estimated model, request count and cost and receiving `confirm_paid` for that operation. Send the relevant posting text with no candidate profile. Require source terms that permit third-party processing and storage. Validate typed output and require evidence spans for language level, seniority and sponsorship stance, leaving unclear values unknown. Enrichment supplements the deterministic evidence and never silently changes authorization. Store results per profile with the posting content hash plus prompt/model/version and reuse on repeat. Audit estimated and billed amounts and outcome in `paid_calls.jsonl`, without prompts, secrets or descriptions. The paid web-discovery pilot does not enable discovery or authorize future paid calls.

## Consequences (R25–R27)

- Search tests use synthetic profiles, recorded or synthetic fixtures, a temporary store and `RecordingTransport`. Each source has success, policy refusal, malformed/partial output and retry coverage. Cite R-numbers in test names or comments. Live probes are explicit operations outside the tests and require permission. Paid verification requires separate approval.
- WP9 removes the embedded credential from the legacy probe without reusing it. The owner can separately decide how to handle any previously exposed credential. No user source list, keys or generated files go in Git.
- WP9 updates the API docs, setup skill, project status, research and test baseline. ADR 0030 is superseded only on approval. The check-in questions and session state live in the [handoff](../HANDOFF-JOB-SEARCH.md).
- Broader coverage depends on tenant and provider approval. The source status and funnel make partial coverage visible. An open-ended web result or inferred country carries its provenance throughout search and hand-off.

## Retired

After parity, retire `backend/services/job_connectors.py`, `job_search.py`, `job_match.py`, `job_normalize.py`, the legacy bridge job functions and the replaced jobs routes. The replacement supersedes ADR 0018's serial orchestration, per-source limiting, original matching/expiry rules and source set. Keep its verified `is_dach` meaning, evidence provenance, dedupe on proof, honest User-Agent, `RecordingTransport` and `RobotsPolicy`. Update policy evaluation with the exact source access verdicts above.
