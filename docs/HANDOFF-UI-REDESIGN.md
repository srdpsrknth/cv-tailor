# Handoff: UI redesign

Read this first to resume the UI redesign on any device or with any coding assistant (Claude Code, another LLM, or a person). It is self-contained. Everything it references is tracked on the branch.

## Where things stand (2026-11-30)

- **Branch:** all of this work is merged into **`refactor/architecture-v2`** on GitHub (PR #2, merge 8a351da, 2026-11-30). Work from that branch. `ui/redesign` is an older branch it fully contains. `master` is untouched.
- **Approved by the owner on 2026-11-28:** [ADR 0031](DECISIONS/0031-web-ui.md) and the [build plan](UI_REDESIGN_PLAN.md).
- **Wave 1 is merged** (WP0 bridge consolidation and render service; WP1 progress, cancel and estimate; WP2 profile edits; WP4 web shell at `/app/`). The full suite passes. See [PROJECT_STATE](PROJECT_STATE.md#current-work) for details.
- **WP3 is merged** (2026-11-29): `/api/v2`, documented in [API_V2.md](API_V2.md).
- **WP5 is merged and the Svelte gate passed** (2026-11-29): the Library and workspace review work against the real API.
- **Wave 3 is merged** (2026-11-29): New application (WP6), edit and re-render (WP7), Library and Desk (WP8), Portal answers (WP9), Profile and Settings (WP10) and Jobs (WP11). Every `/api/v2` route is in [API_V2.md](API_V2.md). The verification results and open items are in [PROJECT_STATE](PROJECT_STATE.md#current-work).
- **WP12 (hardening) is merged** (2026-11-29, merge 5dbe44b):
  - the owner's four decisions of 2026-11-29: provenance with the run, every application has a CV, honest month spend, no paths in the main view (see the ADR 0031 amendment)
  - three-OS web CI
  - the ACCEPTANCE status table
  - [PARITY.md](design/redesign/PARITY.md)
  - the `web/src` source scan

  Results are in [PROJECT_STATE](PROJECT_STATE.md#current-work).
- **WP13 (switching the default UI) is done** (2026-11-30, the owner approved starting it): `python scripts/start.py` opens the web UI at the printed `App:` URL, and Streamlit has since been removed (2026-11-30, see ADR 0031). Add `?api=mock` for mock data. `master` is untouched.
- **After the switch (2026-11-30, on `refactor/architecture-v2`):**
  - the cover-letter tense fix and the CV-only fallback
  - the `Revisions/` folder and the latest-version workspace
  - the 90% zoom layout fix
  - faster tests (`python scripts/test.py`)

  Details are in [PROJECT_STATE](PROJECT_STATE.md#current-work). Cumulative revisions are done (see [PROJECT_STATE](PROJECT_STATE.md#current-work) and [ADR 0032](DECISIONS/0032-cumulative-revisions.md)). Deferred work is in the [roadmap](ROADMAP.md#deferred-work).
- **Still to verify:** the Windows check below, including a real paid application end to end. It was checked on macOS on 2026-11-30.

## Read in this order

1. [AGENTS.md](../AGENTS.md): project rules. Privacy, no paid calls without approval, no commit/push/merge without authorization.
2. [ADR 0031](DECISIONS/0031-web-ui.md): what was decided and why.
3. [Build plan](UI_REDESIGN_PLAN.md): work packages WP0–WP13, waves, models, "done when" criteria, rollback.
4. [Design system](design/DESIGN_SYSTEM.md) and [tokens](design/tokens.css): the visual and interaction rules.
5. [Bench mock-up](design/redesign/bench-mockup.html): open it in a browser. Synthetic data only. Screens: `#workspace`, `#new`, `#library`, `#desk`.
6. As needed:
   - [capability inventory](design/redesign/CAPABILITIES.md): what the code can do, the API surface, and the invariants
   - [acceptance criteria](design/redesign/ACCEPTANCE.md): behaviour every screen must pass
   - [stack options](design/redesign/STACK_OPTIONS.md)
   - [design research](design/redesign/DESIGN_RESEARCH.md)

## Decisions already made (don't reopen without the owner)

- **Stack:** Svelte 5 + Vite + TypeScript SPA in `web/`, served by FastAPI at `/app/`. A new `/api/v2` router contains no business rules and delegates to `backend/services/app_bridge.py` and the services. The built `web/dist` is committed, so running the app needs Python only. The WP5 gate (2026-11-29) confirmed Svelte; the htmx fallback is not used.
- **Look:** the Bench layout with the Proof Desk palette. Proof blue is the single accent. The fonts are Archivo, Martian Mono and Source Serif 4, self-hosted.
- **Layout:** container-query zones from 360px to 5120px. Pages scale as a whole and are capped at 820px; extra width becomes more pages. The header stacks rather than hiding links. The candidate name and id are always visible.
- **UI labels:**
  - "Suggested additions" (S1, S2 …)
  - "Profile changes" (was Freshness)
  - "Cost and model" (was Run details)
  - "Tailoring" (was Changes)

  Code keeps the term "claim".
- **Undo:** a dismissed suggestion is restored with "Restore" or the U key. The word "stet" is never used.
- **Version 1 scope:** today's features plus inline edit and re-render, regenerate, a pre-run estimate, progress with cancel, and a profile editor. Deferred: tracking, posting from a URL, per-profile job sources (ADR 0030).

## How to resume on a new machine

```bash
git clone https://github.com/srdpsrknth/cv-tailor.git
```

```bash
cd cv-tailor && git switch refactor/architecture-v2
```

Then follow [MAC_SETUP](MAC_SETUP.md) or [DEVELOPMENT](DEVELOPMENT.md) for the Python environment. Point `CVTAILOR_STORE` at your private store, or use a disposable synthetic store for development. Node is needed only to change the frontend (version pinned in `web/.nvmrc`; run `npm ci` in `web/`). The built `web/dist` is committed, so running the app needs Python only.

Check the baseline before you change anything:

```bash
python -m pytest -q -m "not requires_latex"
```

## Continue on Windows (the open check)

On the Windows machine, with an existing checkout:

1. Run `git status`. If there are local changes, stop and review them; don't discard them.
2. Run `git switch refactor/architecture-v2`, then `git pull --ff-only`.
3. Run `.venv\Scripts\python.exe -m pip install -r requirements.lock.txt`. This adds pytest-xdist; nothing else changed.
4. Run `.venv\Scripts\python.exe scripts\check_setup.py`, then `.venv\Scripts\python.exe scripts\test.py full`. MiKTeX runs the LaTeX tests.
5. Stop any running CV Tailor, then reinstall the shortcuts: `powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts/install_windows_shortcuts.ps1`. That gives you **CV Tailor** and **Stop CV Tailor**, and the `cvstart`, `cvstop`, `cvstatus` and `cvrestart` functions in your PowerShell profile (see [SHORTCUTS.md](SHORTCUTS.md)).
6. Open **CV Tailor**. The web UI opens at `/app/` with your candidate at the top. Then check:
   - one application in the workspace, including the revision banner when it has revisions
   - **Stop CV Tailor**
   - `cvstatus` in a new PowerShell window
7. Run one real application end to end. It is paid, so only with your approval. Check both documents, the run screen, and the application's `Revisions/` folder after you approve a suggested addition.

Report what passed, what failed and what was not checked. Do not commit, push or merge without the owner's say-so.

## How to run the work (orchestration)

- Work packages in the same wave touch different files, so each can run in its own session and its own git worktree, branched from `ui/redesign`. Name the branches `ui/wp<N>-<slug>`, for example `ui/wp0-bridge`.
- One coordinating session owns the shared files (`backend/main.py`, the web route registry). It merges finished packages into `ui/redesign`, but only after the owner approves each merge.
- Models:
  - **strongest model** (Opus) for WP1 (paid path), WP3 (API security), WP5 (the spike) and final reviews
  - **mid model** (Sonnet) for the other build packages
  - **small model** (Haiku) for read-only checks
- Start each session with the brief below.

### Brief template for a work-package session

> You are implementing WP`<N>` of `docs/UI_REDESIGN_PLAN.md` on a worktree branch `ui/wp<N>-<slug>` cut from `ui/redesign`. Read `AGENTS.md`, `docs/HANDOFF-UI-REDESIGN.md`, ADR 0031 and the WP`<N>` row (its "depends on" and "done when" columns). Touch only the files that WP owns. Use synthetic data and a temporary `CVTAILOR_STORE`; make no paid calls. Add regression tests and run `python -m pytest -q`. Report what passed, failed and was not run. Do not commit, push or merge without the owner's explicit approval.

### End-to-end test servers

`npm run test:e2e` starts five servers, each with a fresh synthetic store, so specs that change state never share one:

- `shell`, on 4173, uses the mock
- `workspace`, on 8765, has WP8's library applications
- `newapp`, on 8766, has a stubbed paid run
- `profile`, on 8767, has a stubbed key check
- `answers`, on 8768, has answers-only applications and the scripted run for "Draft CV and cover letter" (WP12)

`CVTAILOR_E2E_PORT_OFFSET` moves all the ports at once. `CVTAILOR_E2E_*_PORT` moves one. `CVTAILOR_E2E_SERVER_TIMEOUT_MS` gives slow machines longer to start. The `workspace` project runs one file at a time, because its files share one store. See [TESTING](TESTING.md#web-ui-web). For a manual look, run `python web/tests/e2e/server/serve.py --answers --dist web/dist --port 8790`.

### Wave 1 (done, merged 2026-11-29)

| WP | Session brief focus | Model |
|---|---|---|
| WP0 | Move the answers-editor, layout-preview and word-diff logic into services and the bridge; extract CLI `render` into a service | Sonnet |
| WP1 | Pipeline progress events, cancel between provider calls, `estimate_generation`, `would_hit_cache` | Opus |
| WP2 | Validated, backed-up, atomic profile edits | Sonnet |
| WP4 | `web/` shell: tokens, fonts, header, candidate switcher, routing, status line, palette, dist check, against a mock API | Sonnet, with Opus review |

## Not in the repository (intentionally)

- `local/ui-redesign/` on the original Mac: working copies of the research, plus the Proof Desk and Atelier mock-ups that weren't chosen, and `bench-v1`/`bench-v3`. They are git-excluded and not needed: the chosen design and all decisions are in `docs/`.
- Private data: profiles, applications and outputs live in the private store (ADR 0002/0011) and must never be committed.
