# Testing

This is the source of truth for test commands, CI coverage, and known limits. Run commands from the repository root with the checkout's virtual environment active. Use `.venv\Scripts\python.exe` on Windows and `.venv/bin/python` on macOS/Linux.

## Fast and full runs

`scripts/test.py` runs the suite in parallel (pytest-xdist, one worker per core). Nothing is skipped except where a mode says so:

| Command | Runs | Typical time (12-core Mac) |
|---|---|---:|
| `python scripts/test.py quick` | Python tests without the `requires_latex` renders | 20 s |
| `python scripts/test.py changed` | Test files you changed (vs `HEAD`, untracked included) and those that mention a module you changed | seconds |
| `python scripts/test.py full` | The whole Python suite, TeX renders included | 55 s |
| `python scripts/test.py web` | `svelte-check`, Vitest, the API types check, Playwright | 2.5 min |
| `python scripts/test.py all` | `full` and `web`: what CI runs | 3.5 min |

Extra arguments go to pytest: `python scripts/test.py quick -k claim`. `changed` is a convenience; it follows names, so run `full` before you call work done. The serial `python -m pytest -q` below still works and is the reference (about 3 m 55 s, same 2,165 passed and 5 skipped). The tests are safe to run in parallel: they use `tmp_path`, in-process clients and no fixed ports. A new test must keep to that (no shared files, no working-directory changes, no environment changes outside `monkeypatch`). `--dist loadfile` keeps a file's tests on one worker, which was the fastest layout here.

## Baseline

Run the full deterministic suite:

```sh
python -m pytest -q
```

The Windows working tree on `refactor/architecture-v2` passed the full suite with MiKTeX on 2026-11-27. The result was **1,793 passed, 3 skipped**, with one Google SDK deprecation warning. This run included the correction to the layout-retry test for the draft-relative word budget. The earlier PR #1 macOS run with MacTeX passed **1,786 tests with 3 skipped**.

Tests are offline and make no paid provider calls. `requires_latex` tests skip when `pdflatex` is unavailable. To run the fast suite without those tests:

```sh
python -m pytest -q -m "not requires_latex"
```

On Windows, sandbox-launched Python may inherit a Low Mandatory Level and fail writing to the system temp directory. If a LaTeX test reports a compilation failure, first rerun with temporary directories inside the checkout:

```powershell
$env:TEMP = "$PWD\.tmp"
New-Item -ItemType Directory -Force $env:TEMP | Out-Null
$env:TMP = $env:TEMP
python -m pytest -q
```

This is an environment workaround, not a reason to ignore a reproducible product failure. See [DEVELOPMENT.md](DEVELOPMENT.md#windows-python-output-permission-error-windows-only) for diagnosis.

## Linked store folders (OneDrive)

On a synced machine the store's `profiles/`, `outputs/` and `applications/` are links into a OneDrive folder ([ONEDRIVE_SYNC_PLAN.md](ONEDRIVE_SYNC_PLAN.md)). A check that compares a resolved path with an unresolved store path passes on plain folders and fails only under links. Two fixtures in `tests/conftest.py` build that layout from `tests/linked_store_support.py`: `linked_store` (links only) and `any_store_layout` (each test runs once with plain folders and once with links). The links are symbolic links, or directory junctions on Windows; a test skips when neither can be made. The link targets have different names from the store folders, so nothing may infer meaning from a synced folder's name. `tests/test_linked_store.py` runs the store, Library, review, revision, claim, answer, spend and guidance-script behaviour under both layouts, and `tests/test_resolved_path_containment.py` rejects `path.resolve().is_relative_to(<unresolved folder>)` in `backend/` and `scripts/`. `tests/test_store_doctor.py` checks `cvtailor store doctor` against synthetic layouts with faked stat flags, registry and environment, so its macOS and Windows checks run on any host. `tests/test_link_onedrive_store.py` runs `scripts/link_onedrive_store.sh` against temporary folders (skipped on Windows); on Windows it parses and runs `link_onedrive_store.ps1` instead. `tests/test_sync_conflicts.py` and `tests/test_api_v2_conflicts.py` put Syncthing and OneDrive conflict copies (`content-DESKTOP-AB12CD3.json`, `profile-Janes-MacBook-Pro.yaml`, `name (1).ext`) beside the store's files under both layouts: listings skip them, `paid_calls.jsonl` copies are merged without double-counting, and resolving moves the other version into `conflicts/`. Ordinary names that only look like copies (`CV_Jane-Doe.pdf` beside `CV_Jane.pdf`, profile `jane-doe` beside `jane`, a hyphenated job folder) are checked not to match: the OneDrive form needs a known device name and never applies to folders.

## CI and test layers

CI runs the deterministic suite on Ubuntu and Windows; the LaTeX-marked suite runs on Ubuntu. Both pytest jobs use `-n auto --dist loadfile`. The web UI's checks run on Ubuntu, and on macOS and Windows only on request (see [When CI runs](#when-ci-runs)). macOS is covered by running `python scripts/test.py all` locally on a Mac. `pytest.ini` enables strict marker checking. The `network` marker is reserved for tests that need network access; CI must not require a paid API.

| Layer | CI | Paid provider calls |
|---|---:|---:|
| Unit and characterization tests | Yes | No |
| Offline integration tests using fixtures or recorded responses | Yes | No |
| CLI and UI tests with stubbed services | Yes | No |
| Document rendering and validation | Yes; LaTeX tests skip without `pdflatex` | No |
| Live model evaluation (`python -m evaluation --live`) | No | Yes, explicit opt-in and budget capped |

Do not run live generation or live evaluation as part of routine verification. Ask the owner before any paid generation. `cvtailor doctor --verify-key` contacts the configured provider but does not generate content.

## Web UI (`web/`)

The Svelte UI ([ADR 0031](DECISIONS/0031-web-ui.md)) has its own checks. Node is pinned in `web/.nvmrc`. Run these from `web/`:

```sh
npm ci
```

```sh
npm run check
```

```sh
npm run test
```

```sh
npm run test:e2e
```

```sh
npm run check:dist
```

And from the repository root:

```sh
python scripts/generate_api_types.py --check
```

- `npm run check` runs `svelte-check` with warnings as errors.
- `npm run test` runs the Vitest unit and component tests.
- `npm run test:e2e` runs Playwright. It builds the UI once into `web/.e2e-dist/` (in `playwright.config.ts`; `CVTAILOR_E2E_SKIP_BUILD=1` reuses the last build) and starts five servers that all serve that build, each over a fresh synthetic store (`web/tests/e2e/server/`): `shell` (the mock API, port 4173), `workspace` (8765), `newapp` (8766, a scripted paid run), `profile` (8767, a stubbed key check) and `answers` (8768, answers-only applications, and the scripted run for "Draft CV and cover letter"). No provider key is set, and the stub providers make no network call.
  - Building the store renders a CV with `pdflatex`, so TeX is needed.
  - Python is `$CVTAILOR_PYTHON`, else the repository's `.venv` (`bin/python`, or `Scripts\python.exe` on Windows), else `python3` (`python` on Windows).
  - `CVTAILOR_E2E_PORT_OFFSET` moves every port, and `CVTAILOR_E2E_SERVER_TIMEOUT_MS` gives slow machines longer to start.
  - The `workspace` project runs one file at a time, because its files share one store. That includes `workspace-revise.spec.ts`, which edits the profile: it runs last because Playwright runs a project's files alphabetically. (It was a separate project that depended on `workspace`, but Playwright starts a dependent project only after every independent one has finished, which added the whole 23 s to the end of the run.) A file that must run after it needs a name that sorts after `workspace-revise`, or its own server.
  - `newapp` is the longest project (about 100 s, serial) and sets the floor for the run.
- `npm run check:dist` fails if a fresh build differs from the committed `web/dist`. Rebuild with `npm run build`.
- `generate_api_types.py --check` fails if `web/src/api/generated.ts` no longer matches the API's OpenAPI schema. `tests/test_api_v2.py` runs the same check.
- `tests/test_web_source_rules.py` (part of pytest) scans `web/src` for page limits, word and character budgets, pricing tables and work-authorization wording. These belong to the API. The fixture mock in `web/src/api/*mock*.ts` and `web/src/api/fixtures/` is excluded, because it stands in for the server.
- The web UI's coverage of the behaviours the removed Streamlit tests checked is recorded in [PARITY.md](design/redesign/PARITY.md) (historical), and its accessibility criteria in [ACCEPTANCE.md](design/redesign/ACCEPTANCE.md#status-wp12-2026-11-29).

CI (`.github/workflows/web.yml`) runs all of these on Ubuntu, and also on macOS and Windows for a manual run with **all_os** ticked or a pull request into `master`. No case is skipped on any OS: every one, including the CV renders, runs with real TeX.
- `.github/scripts/install-tex.sh` holds the TeX recipe for both workflows.
  - Ubuntu installs a small TeX Live tree into `~/texlive` with `install-tl`: only the about 50 packages the CV and cover-letter renders open, traced with `pdflatex -recorder` over the `requires_latex` tests. Whole collections took over 12 minutes on a cold cache. If a template gains a `\usepackage`, add its package to the list in the script. The tree is cached under a key that hashes the script, so it is rebuilt when the script changes. If `install-tl` fails, the script falls back to the apt packages.
  - macOS installs BasicTeX with Homebrew, then the packages `templates/cv/main.tex.jinja2` loads with `tlmgr`.
  - Windows installs MiKTeX with `choco`, installs the same packages one by one and fetches any other package on the fly (`[MPM]AutoInstall=1`).
- The Web UI job installs TeX and Chromium in one step, side by side. Chromium sits in an `actions/cache` entry keyed on the Playwright version; Linux still runs `playwright install-deps` (apt libraries) on a hit.
- Third-party setup actions (such as `teatimeguest/setup-texlive-action`) are blocked for this repository and fail the job at "Set up job" with "Repository access blocked". Use only GitHub's own actions and package managers.
- Playwright's report from a failed run is uploaded as an artifact (`playwright-<os>`), including each failure's `error-context.md` with the page snapshot.
- `workspace-layout.spec.ts` sweeps every 10px from 360 to 2000px for sideways scroll. Five sampled widths had missed overflow that showed only between them.

### When CI runs

- Both workflows run on pull requests, on pushes to `master` and `refactor/architecture-v2`, and on a manual run (Actions > workflow > Run workflow). A work branch without a pull request is not run in CI: test it locally with `python scripts/test.py all`. The checks on a pull request are that pull request's run.
- Per run: Python unit tests on Ubuntu and Windows, LaTeX tests on Ubuntu, web checks and Playwright on Ubuntu. Web on macOS and Windows runs only for a manual Web UI run with **all_os** ticked, or a pull request into `master`. Run it before a release or after changing launchers, paths or timing-sensitive UI code.
- A newer push to a branch cancels that branch's older runs (`concurrency`). `master` runs are never cancelled.
- The Tests workflow ignores pushes that change only `docs/**`, `README.md` or `AGENTS.md` (no test reads them; `.agents/**/SKILL.md` is read by a test and is not ignored). The Web UI workflow runs only for the paths it lists. If a branch protection rule requires these checks, a skipped workflow leaves them pending; either do not require them or remove `paths-ignore`.
- `tests/test_evaluation_suite.py` reads `tests.yml` and fails if the word for the paid model-evaluation suite appears in it. Keep that word out of the file, comments included.
- The pip cache is keyed on `requirements.lock.txt` and npm's on `web/package-lock.json`. Caches are visible to the branch that made them, to `master`, and to pull requests into the branch that made them, so a pull request into `refactor/architecture-v2` reuses that branch's TeX, pip and browser caches once it has run there.

### Cross-platform rules the suites enforce

- **Text I/O names its encoding.** `tests/test_text_io_encoding.py` fails on `read_text()`, `write_text()`, `open()` in text mode or `subprocess` with `text=True` without `encoding=`, in `backend/`, `scripts/`, `tests/` and the e2e server. Windows decodes such calls as cp1252, which turns the fixtures' em dash into mojibake or a `UnicodeDecodeError`.
- **pdflatex never gets an absolute path as its file argument.** It reads that argument as TeX, and Windows' `%TEMP%` is an 8.3 short name with `~` for any account name over eight characters. `test_cv_renders_in_a_folder_whose_path_tex_would_misread` renders in a folder named `RUNNER~1 50% #1`.
- **Paths are matched with either separator** (`services/display_paths.py`), because Windows paths reach the text both ways.
- **The web UI is the only UI.** `tests/test_start_script.py` checks that `start.py` starts only the backend, which serves the web UI, and `tests/test_web_ui.py` that `/` redirects to `/app/`. `tests/test_windows_launcher.py` checks the Windows scripts' content everywhere and parses them with Windows PowerShell on the Windows job. `tests/test_mac_launcher.py` checks the macOS scripts and, with bash on a POSIX system, runs the installer against a throwaway `HOME` and the launcher's status, stop and port checks in a throwaway project folder; it never starts a server or touches the real home directory. See [SHORTCUTS.md](SHORTCUTS.md).

## Focused checks

Use a focused test while iterating, then run the full suite for code changes:

```sh
python -m pytest -q tests/test_cli.py
python -m pytest -q tests/test_profile_loading.py tests/test_candidate_guidance.py
python -m pytest -q tests/test_suggested_claims.py tests/test_claims_cli.py
python -m pytest -q tests/test_ui_review.py -k claim
python -m pytest -q tests/test_renderers_documents.py tests/test_output_parity.py
python -m pytest -q tests/test_check_saved_applications.py
```

Check the repository's current test filenames before using a focused command; tests may move as the code changes. For paid model curation, the procedure is [the model curation skill](../.agents/skills/cv-model-curation/SKILL.md); this document only records the test boundary. The evaluation module's offline checks are part of pytest. Live evaluation is a separate, budgeted activity described in that skill and [ADR 0016](DECISIONS/0016-per-candidate-inputs-and-one-winner.md).

## What the suite does not establish

- Green tests do not establish that a real user's profile, saved applications, or private store are correct. Use the free `applications check` workflow in [HOW_TO_GENERATE.md](HOW_TO_GENERATE.md#checking-saved-applications-against-the-current-rules).
- Render tests and page-count checks do not replace visual review of a real CV and cover letter. Inspect PDF and DOCX outputs when validating document changes.
- Offline fixtures do not verify live provider availability, pricing, or model quality.
- `tests/test_private_store_sync.py` simulates replication, staged arrival, and conflict recovery with disposable local stores. It does not verify Syncthing transport between two machines. The separate [private-store sync pilot](PRIVATE_STORE_SYNC.md) is a synthetic-only plan; its live two-peer status is recorded there.
- No test establishes universal ATS compatibility.

For the current implementation and task status, see [PROJECT_STATE.md](PROJECT_STATE.md#current-work) and [ASSESSMENT.md](ASSESSMENT.md). This file intentionally avoids a per-test historical inventory and dated milestone chronology; use Git history for those details.
