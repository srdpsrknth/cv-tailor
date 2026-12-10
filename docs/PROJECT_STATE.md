# Project state

- **Updated** 2026-11-30
- **Integration branch** `refactor/architecture-v2`
- **Stable branch** `master`

## Current work

- **Job-search redesign (branch `arundhathi/job-search-redesign`, 2026-11-30).** Replaces the ADR 0018 implementation per [ADR 0030](DECISIONS/0030-job-search-redesign.md). Design in [ADR 0033](DECISIONS/0033-job-search-design.md) (Proposed), requirements and work packages in the [plan](JOB_SEARCH_REDESIGN_PLAN.md). WP2 defines the versioned source and saved-search sidecars, optional confirmed profile fields, and CLI management commands. WP3 (merged 2026-11-30, `7c96e2a`) adds the engine in `backend/jobsearch/`: the connector→engine contract (`contract.py`), concurrent fetch with per-board isolation, budget, pacing, 429 handling and a feed cache, the query language, profile-based eligibility, ranking with a global limit and a funnel, and one `service.search`. `cvtailor jobs search` uses it; the API, bridge and web UI still use the old engine until WP7. The [handoff](HANDOFF-JOB-SEARCH.md) records the contract, its ownership and the WP3 engine choices. WP4 adds the reviewed source registry, runtime robots checks and four public ATS adapters on the integration branch (owner-approved fast-forward to `f1def50`, 2026-12-02). WP7a (in review on `arundhathi/job-search-redesign--wp7a`, 2026-12-10) moves `/api/v2` jobs routes and the Jobs screen onto the engine, with search runs (progress, cancel, reattach), a board editor and saved searches, and removes the legacy jobs routes. After it merges, WP5, WP6 and WP10 can start in parallel.
- PR #1 is merged. ADRs 0026-0029 are approved. The release's Windows document verification is complete. See the [verification record](HANDOFF-PR1-VERIFY.md).
- The integration branch includes shorter-bullet guidance, an overflow retry budget based on visible editable prose, a PDF warning for bullets spanning three or more lines, and one combined Technologies list per role across PDF, Word and text.
- Editable suggested claims and same-application CV revisions are in the Windows working tree. Claim confirmation is local. Optional paid drafting previews wording for review. Saving a confirmed claim to the profile and approving a CV revision are separate actions.
- The owner reviewed the pre-PR #1 stash and decided to proceed without restoring it. The stash is still available locally.
- **UI redesign (branch `ui/redesign`, cut from `refactor/architecture-v2`).** Research and mock-ups are complete. The owner chose:
  - the "Bench" layout with the Proof Desk palette
  - Svelte 5 served by FastAPI, with a version 1 scope
  - the UI labels "Suggested additions", "Profile changes", "Cost and model" and "Tailoring"

  [ADR 0031](DECISIONS/0031-web-ui.md) and the [build plan](UI_REDESIGN_PLAN.md) are **Approved** (2026-11-28). To resume on another device or with another model, read the [handoff](HANDOFF-UI-REDESIGN.md).

- **Wave 1 is merged into `ui/redesign`** (2026-11-29, owner-approved). Streamlit and the CLI behave as before.
  - **WP0:** the answers-editor, layout-preview and word-diff logic has moved into services and the bridge. `services/application_render` re-renders an edited CV as a new revision, never overwriting.
  - **WP1:** structured progress events, a cancel checked before each paid call, `estimate_generation` and `would_hit_cache`. Cache keys are pinned byte-identical.
  - **WP2:** `services/profile_edit`, with a dry-run plan, validation, backup, atomic write and rollback.
  - **WP4:** the `web/` Svelte shell, served at `/app/` with committed `web/dist`, running against a mock API. CI checks types, unit tests, Playwright from 360 to 5120px, and that the build is current.
  - **Verification on macOS:** the combined full suite gave 1,922 passed, 3 skipped (LaTeX included). Web checks: `npm run check` clean, 35 unit tests, `check:dist` current.
  - **Fix:** the WP4 merge had left out `web/src/lib`, hidden by the root `lib/` ignore rule. It is now re-included and committed (ab6c74e).
- **WP3 (`/api/v2`) is merged** (2026-11-29, owner-approved). The API routes, security and runs are described in [API_V2.md](API_V2.md).
  - Every candidate route takes an explicit `profile_id`, and paid operations need `confirm_paid`.
  - Server-sent-event runs support reattach and cancel.
  - A local-only guard covers the Host header, origin checks and a write header. No CORS headers are sent.
  - Generated TypeScript types and a real HTTP client sit behind the mock interface.
  - **Verification on the merged branch (macOS):** full suite 2,020 passed, 3 skipped. After a clean `npm ci`: `npm run check` clean, 41 unit tests, 44 Playwright tests, `check:dist` current, API types current.
- **WP5 (workspace spike) is merged** (2026-11-29). The owner's gate decision is **go with Svelte** (see the ADR 0031 amendment).
  - Built against the real `/api/v2`: the Library, the workspace, the suggested-additions review (two approvals, Restore, keyboard and announcements), the measured sheet with leader lines, and the layout zones.
  - The real API is now the default; mock data needs `?api=mock`. Web CI installs Python and TeX Live.
  - **Verification on the merged branch (macOS):** full suite 2,020 passed, 3 skipped. After a clean `npm ci`: `npm run check` clean, 81 unit tests, 53 Playwright tests, `check:dist` and API types current.
  - **Open API gaps:** an undo route for an accepted addition (it should restore the backup), an "un-dismiss" route (Restore survives only until reload), a `lines_spare` field, and status-line spend.
  - The open API gaps were closed in wave 3 (WP7 and WP6).
- **Wave 3 (WP6–WP11) is merged into `ui/redesign`** (2026-11-29, owner-approved integration). Streamlit is still the default UI.
  - **WP7, edit and re-render:** inline edit of bullets and letter paragraphs, "Re-render (free)" as a new version, versions with preview, and "Regenerate (paid)" behind a confirm group. Closed API gaps: undo of an accepted addition, un-dismiss, and `lines_spare`.
  - **WP6, New application:** paste, the read fields, a model-aware estimate, a paid run with SSE progress and cancel, and month spend in the status line (closes the status-line spend gap).
  - **WP9, Portal answers:** questions, editor, evidence, a free estimate and a confirmed paid draft (stub provider in tests).
  - **WP8, Library and Desk:** a health-checked Library table with preview, and the Desk ("Needs you", setup, recent applications).
  - **WP10, Profile and Settings:** the profile editor with the plan, review and apply flow, Settings with free key verification and setup checks, and the single-key shortcut setting.
  - **WP11, Jobs:** search with sample boards labelled, match details, and "Use this posting", which now fills New application (see [API_V2](API_V2.md#posting-hand-off-from-jobs-wp11--wp6)).
  - **Integration fixes:**
    - New application now reads the Jobs hand-off. It never replaces typed text without asking.
    - An answers-only application no longer requests re-render data, which caused a 400. It also no longer shows re-render controls.
    - The e2e servers got their own ports and stores: profile 8767 and answers 8768, besides newapp 8766. WP9's synthetic company is renamed so that it no longer clashes with WP8's.
    - The two stub providers are now one module.
  - **Verification on the merged branch (macOS, 2026-11-29):**
    - full suite 2,079 passed, 3 skipped
    - after `npm ci`: `npm run check` clean, 236 unit tests
    - 131 Playwright tests passed; none were flaky in the final run
    - `check:dist` and the API types are current
    - a visual pass at 390, 1440 and 2560px in both themes covered Desk, New application, Jobs, Library, the workspace (CV, Cover letter and Portal answers), Profile and Settings. It found no horizontal scroll, no hidden nav links, no overlapping controls and no console errors.
  - **Open items:**
    - The Jobs hand-off's provenance (source URL, posting date) stays in the browser. `GenerationRequest` has no field for it, so the saved application does not record where the posting came from.
    - The CV tab of an answers-only application still draws a profile-only sheet ("Not measured"). It needs a design decision: hide the tab, or show an empty state.
    - Month spend counts only saved-application manifests. Paid claim and answers drafts are excluded and are named in `scope_note`.
    - Settings' setup checks show local absolute paths (virtualenv, store). The Desk redacts them. Decide whether Settings should too.
  - The four open items above were decided by the owner on 2026-11-29 and are done in WP12 (below).
- **WP12 (hardening) is merged into `ui/redesign`** (2026-11-29, owner-approved; commit 812bd08, merge 5dbe44b). Streamlit is still the default UI.
  - **Owner decisions** (recorded in the [ADR 0031 amendment](DECISIONS/0031-web-ui.md#amendment-2026-11-29-every-application-has-a-cv-honest-spend-no-paths-in-the-main-view)):
    1. A run request carries the posting's provenance (URL, source, posted date, transfer time). New application has "Posting URL" and "Posted on" fields, filled from Jobs. The URL must be http(s). The provenance is written as soon as the run creates its folder, so a failed or cancelled run keeps it. The workspace shows it as plain text under the title.
    2. Every application has a CV. New application takes optional portal questions, saved as the first answer sheet. A legacy answers-only application shows "No CV for this application yet" and offers "Draft CV and cover letter (paid, about $X)". The draft goes into a **new linked application** that carries the answers and provenance, and the old one is never changed. The ADR amendment explains why.
    3. The month's spend counts every paid call. Claim and answers drafts are appended to `source/paid_calls.jsonl`. The status line reads "All paid calls in <month>", marked estimated or partly estimated.
    4. Settings and the setup checks describe folders in words. Exact paths are only under a closed "Technical details". Run failure messages, the Desk and application details carry no local paths.
  - **Hardening:**
    - The web CI runs on Ubuntu, macOS and Windows: types, unit, API types, dist and Playwright, with TeX Live on every OS.
    - The ACCEPTANCE items are done, with a status table in [ACCEPTANCE.md](design/redesign/ACCEPTANCE.md#status-wp12-2026-11-29): palette screen actions, the landmarks test, label-in-name, and check items that lead with a status word.
    - The parity checklist is in [PARITY.md](design/redesign/PARITY.md). It found two gaps, both now built: the paid AI wording draft for a suggestion, and the free CV layout preview.
    - `tests/test_web_source_rules.py` scans `web/src` for limits, budgets, prices and work-authorization wording. It caught one rule restated in Profile ("EU Blue Card is not claimed there"), which was reworded.
  - **Verification (macOS, 2026-11-29):**
    - full suite 2,120 passed, 3 skipped
    - after `npm ci`: `npm run check` clean, 254 unit tests, 143 Playwright tests, `check:dist` current, API types current
    - a visual pass at 390, 1440 and 2560px in both themes over 11 views found no horizontal scroll, no hidden nav links and no local path in a main view. One console 400 (an estimate for a legacy application without a posting) was then removed. `/code-review` at high found 8 issues, and all 8 are fixed. The last was the Draft CV and Regenerate screens spinning forever when the event stream dropped. They now reattach from the last event seen (`web/src/lib/runwatch.ts`), and a run that can't be reached shows an honest state with "Check status".
  - **CI is green on Ubuntu, macOS and Windows** (2026-11-29, `4f33452`; runs [Tests 46317353930](https://github.com/srdpsrknth/cv-tailor/actions/runs/46317353930) and [Web UI 46317353975](https://github.com/srdpsrknth/cv-tailor/actions/runs/46317353975)). It had been red since the WP5 merge. Tests: 2,071–2,072 passed per OS, plus 64 LaTeX tests on Ubuntu. Web UI: 144 Playwright tests passed on each OS, with real TeX, no skips and no flaky retries. The fixes:
    - **Windows text encoding:** tests read the UTF-8 fixtures without `encoding=`, so Windows decoded them as cp1252. The app code already named UTF-8 everywhere; `tests/test_text_io_encoding.py` now scans `backend/`, `ui/`, `scripts/`, `tests/` and the e2e server for text I/O without an encoding.
    - **Windows paths in words:** `describe_paths` matched the store only with backslashes, so a forward-slash path read "a local folder". Now either separator matches.
    - **Windows LaTeX (product bug):** pdflatex was given absolute paths. Windows' `%TEMP%` is an 8.3 short name with `~` for account names over eight characters, so the CV render failed there ("I can't find file `C:/Users/RUNNER'"). It now compiles from the file's folder with a bare file name.
    - **Sideways scroll:** the ruler's "N spare" label overflowed the page at 990–1389px on every OS, and the header's right-hand group at 458–500px. The label now stacks inside the ruler, and the header stacks when its right-hand group overflows. A 10px sweep test guards both.
    - **New application:** editing the posting left the old estimate usable for 350ms, and "Start paid draft" stayed enabled while a re-estimate ran, silently ignoring the click. Both are now blocked until the estimate is current.
    - **TeX in web CI:** `teatimeguest/setup-texlive-action` is blocked for this repository ("Repository access blocked"). macOS now uses BasicTeX with `tlmgr`, and Windows MiKTeX with `choco`. See [Testing](TESTING.md#web-ui-web).
    - Two test-only fixes: the palette label is "Ctrl K" off Apple platforms, and the newapp confirm click is retried.
  - **Open:** tool names (pdflatex, the provider) still appear in plain view.
  - **Re-verified on the merged branch (macOS):** full suite 2,120 passed, 3 skipped; web checks as above (254 unit, 143 Playwright, dist and types current).
  - **Then:** WP13 (switching the default UI). It needs the owner's approval and a real end-to-end check on macOS and Windows.
- **WP13 (switch the default UI) is done on `ui/redesign`** (2026-11-30, owner-approved; commit a55401a, pushed).
  - `scripts/start.py` starts only the backend, which serves the web UI at `/app/`, and prints the App address first. `/` redirects to `/app/`. `--legacy-ui` also starts Streamlit on `UI_PORT`, for one release. A missing `web/dist` stops startup with the ways to recover.
  - The Windows shortcut opens the web UI (`windows_gui.ps1`, health check `/health`). `-LegacyUi` and a Start-menu **CV Tailor (legacy UI)** shortcut start Streamlit. **Stop CV Tailor** stops either.
  - Docs updated: HOW_TO_GENERATE (the web interface section is rewritten for the new screens; the Streamlit text is kept under "legacy UI"), README, DEVELOPMENT, MAC_SETUP, `.env.example` and the application skill.
  - **Checked on macOS** with the real store: default start, `/` redirect, the Desk with the real profile and no console errors, `--status`, `--stop`, and `--legacy-ui` with both services. No paid call was made.
  - **Not yet verified:** a real application end to end (needs a paid run, with the owner's approval) on macOS and Windows, and the Windows shortcut on a real Windows machine. CI checks the PowerShell scripts parse on Windows but does not run them.
  - **CI:** Tests passed on all three OSes, and the PowerShell scripts parse on the Windows job. Web UI failed only on Windows, in an existing answers test that typed before a pasted question was added. The test now waits for the paste to finish.
  - **Streamlit removed (2026-11-30).** `ui/`, `--legacy-ui`, `-LegacyUi`, the legacy shortcut and the `streamlit` dependencies are gone. The framework-free bridge moved to `backend/services/app_bridge.py`. The macOS launchers (`scripts/mac_gui.sh`, `scripts/install_mac_shortcuts.sh`) are now committed and portable, and both platforms install the `cvstart`, `cvstop`, `cvstatus` and `cvrestart` commands; see [SHORTCUTS.md](SHORTCUTS.md) and the amendment to [ADR 0031](DECISIONS/0031-web-ui.md).
- **Cover-letter fixes after a real run (2026-11-30, on `refactor/architecture-v2`).** A run for a real posting failed at the letter: the tense check rejected a true sentence about the candidate's ongoing MS, because an ended role's employer name shares the institute's words.
  - **Tense check (303b55c):** words of an ended employer's name that also name a current role or ongoing studies no longer count; words unique to it are still caught.
  - **CV-only fallback:** when the letter fails its checks three times after a valid CV, the run keeps and renders the CV, saves the application as **CV only** (`cover_letter: null`, `cover_letter_error` in the manifest) and does not cache it. The Letter tab offers a paid letter-only draft (`POST {a}/cover-letter`, `cvtailor letter draft <job_id>`), from the saved posting and profile snapshot; its calls are recorded as `cover_letter_draft` in `paid_calls.jsonl`. Re-rendering and `applications check` say the letter is missing.
  - **Verified:** the owner's real retest of the same posting produced both documents.
- **Revisions, layout and test speed (2026-11-30, `refactor/architecture-v2`, CI green on all three OSes at 43e65e9).**
  - Every saved revision is also copied, flat and numbered, into `<application>/Revisions/` (`…_rev01_with-S1.pdf`, `…_rev02_edited.pdf`); existing ones are backfilled when listed. The workspace opens on the latest revision (sheet, PDF, Word, letter), with a banner and a switch to the original. (Superseded below: the latest version is now editable.)
  - The workspace columns no longer overlap at 90% zoom on a MacBook (about 1680px); a browser test sweeps widths.
  - Tests: `python scripts/test.py quick|changed|full|web` (pytest-xdist); the full Python suite takes about 1 minute locally. CI runs once per change, caches pip, Chromium and Ubuntu's TeX Live, and runs pytest in parallel. See [Testing](TESTING.md).
  - **Follow-ups:** Playwright has no retries, so slow Windows runners need explicit waits.
- **Cumulative revisions (2026-11-30, branch `wp-cumulative-revisions`, from `refactor/architecture-v2` at f819ada; [ADR 0032](DECISIONS/0032-cumulative-revisions.md), proposed).**
  - One revision chain. An approved addition, an edit and re-render and a restore all build on the newest version by default and carry its changes. Each records `parent`, `kind` and a `summary`. A revision can also be built on any older version (or the original draft), which forks the history; the new revision becomes the latest.
  - The workspace opens on and edits the latest version. Its banner says which version is shown and what it was built on. An older version is read-only, with **Restore** (a new copy, nothing removed) and **Start a revision from this version**. **Saved versions** lists the chain newest first ("built on version N"). **Open the Revisions folder** shows the folder in Finder or Explorer.
  - Numbers are creation order and match the `revNN` copies in `Revisions/`. Saved applications keep loading: the chain is derived when revisions are listed, and no file is rewritten.
  - **Not yet done:** merging branches, deleting or naming a version; an addition saved from the web UI renders the CV only, so the letter files of that version appear after the next edit.

## Verification

- For the dated full-suite results, OS requirements and test commands, use [Testing](TESTING.md).
- The pre-push focused run for the readability and Technologies changes passed 189 tests. One was skipped and 17 LaTeX cases were excluded. The subsequent Windows re-render of three saved applications confirmed matching technology lists in PDF, DOCX and text.
- The suggested-claims enhancement passed 145 focused tests, with one case excluded. The disposable-store check passed with MiKTeX in the owner's Windows terminal. It verified the exact profile backup, original source preservation, and the revised PDF, Word and text exports. The one-page PDF passed both extraction checks. Any live drafting call requires approval.
- The full Windows rerun passed 1,793 tests with three skipped. All three copied CVs retained their two-page layout and all cover letters retained one page. The CV checks detected no clipping or orphan headings, and the original files remained byte-identical. The owner approved a re-rendered CV after inspecting it in Word.

## Where to look next

- [Roadmap](ROADMAP.md) for open priorities and deferred work.
- [Architecture](ASSESSMENT.md) and [decisions](DECISIONS/README.md) for the service boundaries and policy.
- [User guide](HOW_TO_GENERATE.md) and [development setup](DEVELOPMENT.md) for current commands.
- [Documentation archive](ARCHIVE.md) for historical evidence.
