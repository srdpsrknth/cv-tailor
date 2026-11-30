# ADR 0033: Job-search design

**Status:** Draft, 2026-11-30 (WP1 in progress). It becomes **Proposed** when WP1 is complete, and **Approved** only by the owner, on the final PR.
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

*To be written in WP1. Each section names the requirements it settles (R-numbers in the plan) and gives the evidence or rationale.*

### 1. Sources and compliance (R2, R3)
*Which families are built, and each one's verdict with evidence and date. What happens to ADR 0008's preference order. The Workday exception: conditions, robots and terms checks, opt-in, pacing, kill switch. Aggregators and their keys. The OpenRouter web-search verdict and its cost.*

### 2. Per-profile source configuration (R1)
*File, schema, validation patterns, host templates, import, the empty state, the sample/demo boundary.*

### 3. Fetching and orchestration (R4–R7)
*Concurrency model, budget, pacing, retry, cache and TTL, per-board status, progress and cancel.*

### 4. Normalisation and data quality (R8–R10)
*Country inference and its provenance. Whether `is_dach` may use an inferred country. Language detection. Connector fixes. Same-source variants.*

### 5. Query language (R13)
*Syntax, tokenizer, the single matcher, title-only.*

### 6. Eligibility, languages and seniority (R11, R12, R14)
*The work-authorisation model and its mapping to ELIGIBLE, UNCERTAIN and INELIGIBLE. CEFR levels and migration. English-only. The seniority lexicon and profile field.*

### 7. Ranking, limit and the funnel (R6, R16)
*Count or tiered evidence, and why. The global limit and pagination. Exclusion reasons.*

### 8. State: sweep, expiry, shortlist, saved searches (R15, R17, R18)

### 9. Hand-off and URL import (R19, R20)

### 10. Interfaces: CLI, API v2, web UI (R21–R23)

### 11. Optional paid enrichment (R24)

## Consequences

*To be written in WP1.*

## Retired

*To be confirmed in WP1. The proposal is to retire:*
- `backend/services/job_connectors.py`, `job_search.py`, `job_match.py`, `job_normalize.py`
- the job functions in `backend/services/app_bridge.py`
- `backend/api_v2/routes_jobs.py` and the legacy job routes

*The `Job`/`JobField` model, dedupe on proof, `RecordingTransport`, `build_user_agent` and `RobotsPolicy` are kept.*
