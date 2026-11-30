# Handoff: job-search redesign

Read this first to resume the job-search redesign on any device, with any coding assistant (Claude Code, another LLM, or a person). **This file is the single source of truth for shared state.** Every session starts by reading it and ends by updating it (see [Sync protocol](#sync-protocol)).

## Where things stand

- **Branch:** `arundhathi/job-search-redesign`, cut from `refactor/architecture-v2` at `f819ada` (2026-11-30), and brought up to date with it at `5e363ad` (PR #3: Streamlit removed, the bridge moved to `backend/services/app_bridge.py`, ADR 0032 taken by cumulative revisions, so this design is **ADR 0033**). Work merges into `refactor/architecture-v2` by PR. Keep this branch after a merge; work continues on it. `master` is untouched.
- **Phase:** bootstrap done (2026-11-30). This file, the [plan](JOB_SEARCH_REDESIGN_PLAN.md) and the [ADR 0033 skeleton](DECISIONS/0033-job-search-design.md) exist. No code has changed yet.
- **Next step:** **WP1, research and the ADR 0033 draft.** See the plan.
- **Test baseline:** the inherited baseline on `refactor/architecture-v2` (see [PROJECT_STATE](PROJECT_STATE.md) and [TESTING](TESTING.md)). Record the real numbers in the first session log entry.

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

## Open questions for the user

Agents add questions here instead of guessing, and ask the user in chat as well. The user answers inline. Move each answered question into the Decisions table with a date.

1. **R8, R11–R15. Defaults for existing profiles.** Should the first search include uncertain locations, unconfirmed eligibility and mixed/unknown posting languages with labels, with English-only as an explicit saved-search option? Should inferred CEFR levels be offered for individual confirmation when the profile is edited, with migration optional?
2. **R2. Jooble.** Should WP4 prepare a disabled DE/IE adapter gated on terms that cover personal desktop use, attribution, caching and shortlist retention, then run a live check only with owner-provided regional keys and permission? The alternative is to leave Jooble as a manual link until those terms and keys are available.
3. **R2. OpenRouter discovery.** Should paid web discovery stay deferred, or may WP1 run a one-time pilot with up to four generic DE/IE searches and a USD 0.02 spending limit to measure verified jobs added beyond deterministic feeds? The estimate is USD 0.006 at the example rates. This question does not change the separate confirm-first R24 enrichment decision.

## Work packages

Status values: `todo`, `claimed: <agent/model>, <date>`, `in review`, `done (<sha>)`. Details and "done when" criteria are in the [plan](JOB_SEARCH_REDESIGN_PLAN.md#work-packages).

| WP | Title | Status | Branch | Last commit |
|---|---|---|---|---|
| WP0 | Bootstrap: branch, handoff, plan, ADR skeleton | done | `arundhathi/job-search-redesign` | (this commit) |
| WP1 | Research and ADR 0033 draft | claimed: Codex (GPT-6), 2026-11-30 | `arundhathi/job-search-redesign` | |
| WP2 | Source config, profile additions, saved searches, CLI `jobs sources` | todo | | |
| WP3 | Engine: fetch, orchestration, query, match, eligibility, rank, service | todo | | |
| WP4 | Connectors: fixes, country inference, language detection, new families, Workday | todo | | |
| WP5 | State: sweep and expiry, shortlist | todo | | |
| WP6 | Hand-off and paste-URL import | todo | | |
| WP7 | API v2, Svelte Jobs screen, progress and cancel, legacy removal | todo | | |
| WP8 | Optional paid enrichment | todo | | |
| WP9 | Starter catalogues, retire old modules, docs, final PR | todo | | |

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

**Parallel agents.** Each WP that runs in parallel gets its own sub-branch, `arundhathi/job-search-redesign--wpN`, cut from the integration branch and merged back into it. Only one writer per set of files at a time. WP3 and WP4 can run in parallel once WP2 has fixed the interfaces.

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
