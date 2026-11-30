# Testing

This is the source of truth for test commands, CI coverage, and known limits. Run commands from the repository root with the checkout's virtual environment active. Use `.venv\Scripts\python.exe` on Windows and `.venv/bin/python` on macOS/Linux.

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

## CI and test layers

CI runs the deterministic suite on Ubuntu, Windows, and macOS; the LaTeX-marked suite runs on Ubuntu (the web workflow renders CVs with TeX on all three). The web UI's checks run on all three (see [Web UI](#web-ui-web)). `pytest.ini` enables strict marker checking. The `network` marker is reserved for tests that need network access; CI must not require a paid API.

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
- `npm run test:e2e` runs Playwright. It builds the UI five times into `web/test-results/` and starts five servers, each over a fresh synthetic store (`web/tests/e2e/server/`): `shell` (the mock API, port 4173), `workspace` (8765), `newapp` (8766, a scripted paid run), `profile` (8767, a stubbed key check) and `answers` (8768, answers-only applications, and the scripted run for "Draft CV and cover letter"). No provider key is set, and the stub providers make no network call.
  - Building the store renders a CV with `pdflatex`, so TeX is needed.
  - Python is `$CVTAILOR_PYTHON`, else the repository's `.venv` (`bin/python`, or `Scripts\python.exe` on Windows), else `python3` (`python` on Windows).
  - `CVTAILOR_E2E_PORT_OFFSET` moves every port, and `CVTAILOR_E2E_SERVER_TIMEOUT_MS` gives slow machines longer to start.
  - The `workspace` project runs one file at a time, because its files share one store.
- `npm run check:dist` fails if a fresh build differs from the committed `web/dist`. Rebuild with `npm run build`.
- `generate_api_types.py --check` fails if `web/src/api/generated.ts` no longer matches the API's OpenAPI schema. `tests/test_api_v2.py` runs the same check.
- `tests/test_web_source_rules.py` (part of pytest) scans `web/src` for page limits, word and character budgets, pricing tables and work-authorization wording. These belong to the API. The fixture mock in `web/src/api/*mock*.ts` and `web/src/api/fixtures/` is excluded, because it stands in for the server.
- The parity of the new UI with the Streamlit `test_ui_*` tests is tracked in [PARITY.md](design/redesign/PARITY.md), and its accessibility criteria in [ACCEPTANCE.md](design/redesign/ACCEPTANCE.md#status-wp12-2026-11-29).

CI (`.github/workflows/web.yml`) runs all of these on Ubuntu, macOS and Windows. No case is skipped on any OS: every one, including the CV renders, runs with real TeX.
- Ubuntu installs TeX Live from apt.
- macOS installs BasicTeX with Homebrew, then the packages `templates/cv/main.tex.jinja2` loads with `tlmgr`.
- Windows installs MiKTeX with `choco`, installs the same packages one by one and fetches any other package on the fly (`[MPM]AutoInstall=1`).
- Third-party setup actions (such as `teatimeguest/setup-texlive-action`) are blocked for this repository and fail the job at "Set up job" with "Repository access blocked". Use only GitHub's own actions and package managers.
- Playwright's report from a failed run is uploaded as an artifact (`playwright-<os>`), including each failure's `error-context.md` with the page snapshot.
- `workspace-layout.spec.ts` sweeps every 10px from 360 to 2000px for sideways scroll. Five sampled widths had missed overflow that showed only between them.

### Cross-platform rules the suites enforce

- **Text I/O names its encoding.** `tests/test_text_io_encoding.py` fails on `read_text()`, `write_text()`, `open()` in text mode or `subprocess` with `text=True` without `encoding=`, in `backend/`, `ui/`, `scripts/`, `tests/` and the e2e server. Windows decodes such calls as cp1252, which turns the fixtures' em dash into mojibake or a `UnicodeDecodeError`.
- **pdflatex never gets an absolute path as its file argument.** It reads that argument as TeX, and Windows' `%TEMP%` is an 8.3 short name with `~` for any account name over eight characters. `test_cv_renders_in_a_folder_whose_path_tex_would_misread` renders in a folder named `RUNNER~1 50% #1`.
- **Paths are matched with either separator** (`services/display_paths.py`), because Windows paths reach the text both ways.
- **The web UI is the default (WP13).** `tests/test_start_script.py` checks that `start.py` starts only the backend unless `--legacy-ui` is given, and `tests/test_web_ui.py` that `/` redirects to `/app/`. `tests/test_windows_launcher.py` checks the shortcut scripts' content everywhere and parses them with Windows PowerShell on the Windows job; nothing runs the shortcuts themselves.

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
