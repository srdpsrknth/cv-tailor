# Project state

- **Updated** 2026-11-28
- **Integration branch** `refactor/architecture-v2`
- **Stable branch** `master`

## Current work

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
  - **Next:** wave 3 (WP6–WP11), which waits on the owner's go-ahead. Close the API gaps in the first wave 3 package that needs them.
- **WP7 (edit and re-render) is built, uncommitted** (2026-11-29, wave 3, not merged). In the application workspace:
  - Bullets and cover-letter paragraphs edit in place (Enter keeps, Esc restores the earlier wording, "M" marker, the shared counter with the server's limits). "Re-render (free)" saves a new version with the density preset; validator problems show as an alert and nothing is saved. Versions list with preview and downloads; the original is never changed.
  - "Regenerate (paid, about $X)" sits in Profile changes behind a confirm group (`confirm_paid`, never the cache).
  - **Closed API gaps:** undo of an accepted addition, un-dismiss, and `lines_spare` (see [API_V2](API_V2.md#undo-restore-and-lines_spare-wp7)). Status-line spend is still open.
- **WP5 (workspace spike) is built, awaiting the owner's go/no-go** (2026-11-29, not merged). The Library and the application workspace run on the real `/api/v2`; the mock is for tests and `?api=mock`.
  - Suggestion review with the two separate approvals, edit, dismiss and restore, keyboard and live announcements. The measured sheet is drawn from `content.json` (a PDF in a frame cannot be anchored); its fit readout comes from the PDF report, with `page_limit` added server-side (one line in `application_review.py`).
  - **API gaps:** no route to undo an accepted claim (restore its backup) or to un-reject a claim; no `lines_spare` field (the UI converts the measured blank tail to lines in one module, `web/src/lib/sheetfit.ts`).
  - **Verification (macOS):** full suite 2,020 passed, 3 skipped. `npm run check` clean, 81 unit tests, 53 Playwright tests (12 against uvicorn on a synthetic store), `check:dist` current.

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
