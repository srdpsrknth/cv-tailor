# CV Tailor

Generate job-specific CV PDFs and cover letters (DOCX and PDF) from an authoritative
YAML profile, and find postings worth applying to. OpenRouter with `openai/gpt-6-luna`
by default (Gemini remains supported), plus a CLI and a local web interface over one
shared service layer.

**Using it:** read [docs/HOW_TO_GENERATE.md](docs/HOW_TO_GENERATE.md) — a walkthrough for
Windows and macOS, covering generation, free revision and job search.

**Highlights:** profile-grounded tailoring (no invented skills or numbers, no stated gaps),
**confirm-first suggested claims** (the model may propose statements; only ones you confirm as
true enter your profile, via `cvtailor claims` or the review page), richer CV sections
(tailorable standalone projects, project dates and technologies, publications and activities
with bullets, education highlights, structured certifications), and a free offline
`cvtailor applications check` that re-validates saved applications against the current rules.

**Verifying a pull:** see [Testing](docs/TESTING.md) and run the free
[`applications check`](docs/HOW_TO_GENERATE.md#checking-saved-applications-against-the-current-rules)
for the selected profile. The [archive](docs/ARCHIVE.md) indexes earlier releases and audits.

**Fresh Mac setup:** read [docs/MAC_SETUP.md](docs/MAC_SETUP.md). The assisting LLM should
read [AGENTS.md](AGENTS.md) and the
[application skill](.agents/skills/cv-tailor-application/SKILL.md).

## Quick start

Install Python 3.12+, Git, and a full pdflatex distribution: MacTeX on
Mac, MiKTeX on Windows, or TeX Live on Linux. Tectonic is not used.

```bash
git clone --branch refactor/architecture-v2 https://github.com/srdpsrknth/cv-tailor.git
cd cv-tailor
python3.12 scripts/setup.py
# Put OPENROUTER_API_KEY in .env (https://openrouter.ai/settings/keys — needs credit)
.venv/bin/python scripts/check_setup.py
.venv/bin/python -m pytest -q
.venv/bin/python scripts/start.py
```

On Windows, use `python scripts/setup.py` and `.venv/Scripts/python.exe` instead. Setup
preserves existing `.env` files and installs the recorded working versions from
`requirements.lock.txt`; direct dependencies for intentional upgrades are in
`requirements.txt`.

`start.py` prints the App and API URLs. Open the App one (`/app/`). **Read the printed URL
rather than assuming a port**, because it comes from `BACKEND_PORT` in `.env` (8000 for a
fresh clone, but another machine may differ). Keep the startup terminal open; Ctrl+C stops
it. Logs stay in `.runtime/logs`. For a desktop icon and the terminal commands `cvstart`,
`cvstop`, `cvstatus` and `cvrestart` on macOS or Windows, follow [docs/SHORTCUTS.md](docs/SHORTCUTS.md). Credentials are excluded from Git and must be
configured per machine. Optional LibreOffice and Poppler help with visual QA;
cover-letter PDF generation uses LaTeX.

## Two interfaces, one store

The CLI and the web UI read the same private store, so work done in one appears in the
other. **The CLI is the supported path for anything that breaks** — clearer errors, no
browser, no session state.

```bash
.venv/bin/python cvtailor.py doctor                                     # diagnose setup
.venv/bin/python cvtailor.py --profile-id <id> generate --job-file job.txt
.venv/bin/python cvtailor.py profile list
.venv/bin/python cvtailor.py --profile-id <id> jobs search --keywords "data engineer"
```

The UI has four pages: **New application**, **Find jobs**, **Applications** and
**Settings & help**. Job search and re-rendering are **free** - no API key, no model
call. Generation costs vary by provider, model, prompt size and retries. The run
summary reports the provider's cost when available, otherwise a token-based estimate.

## Generation and revision

Paste the posting and select company, role, and actual country of employment. The flow
tailors wording and skills, reviews claims against the profile, renders documents, and
retries oversize outputs. Success requires a CV of at most two pages and a one-page
letter PDF with four body paragraphs and 290–310 words. Review the factual claims and
layouts before applying; these checks do not guarantee screening outcomes.

The profile lives in a **private store**, not in this repository: `CVTAILOR_STORE`
(default `./storage`; point it at a private directory outside the checkout), at
`<store>/profiles/<profile_id>/profile.yaml`. Never commit a real profile here. Country
context overrides inferred location. Work-authorization wording follows the selected profile's
`rules` and `country_overrides`; employer permit support, where a profile requires it,
belongs only in the cover letter.

Candidate-specific CLI commands require `--profile-id <id>` or `CVTAILOR_PROFILE_ID`.
Candidate-specific API requests require a profile ID in the request or path. The GUI
restores its last valid profile selection or selects the only usable profile. With
multiple profiles and no valid remembered choice, select one in the sidebar.

Each application lives in `<store>/outputs/<profile_id>/<job_id>/`. Final documents are at
the top level; `source/content.json` is editable text, alongside the posting, profile
snapshot, drafts and generation metadata. `OUTPUTS_DIR` defaults to `outputs`; an absolute
path can mirror documents and editable sources elsewhere. Relative paths resolve against
the repository root. Use a Mac-specific OneDrive path after moving machines.

```bash
.venv/bin/python scripts/render_application.py --project . --profile-id <profile_id> --content <store>/outputs/<profile_id>/<job_id>/source/content.json --mirror-configured
```

Add `--cv-only` or `--cover-letter-only` for scoped edits. Saved reviewed applications are
versioned in `<store>/applications/<job_id>/source/`. Copy a saved application folder into
`<store>/outputs/<profile_id>/<job_id>/` before rendering. If
`source/render_application.py` exists, use it to retain application-specific page breaks
and compact technology lists; otherwise use the generic helper. The Mac guide includes a
complete restore example.

## Job sources

Search reads public, credential-free APIs: **softgarden** (an official schema.org
`DataFeed`), **Personio** (official XML), **Lever/Greenhouse/Ashby** boards, and
**Arbeitnow**. Germany/DACH first.

Not built, on each operator's own terms: **StepStone, Indeed and LinkedIn** (their
`robots.txt` disallow the paths a connector would need — Indeed disallows `/jobs/DE/`),
and **SmartRecruiters** (it returns perfect data, but its API host's `robots.txt` is
`Disallow: /`). A `200` is not permission. **No HTML scraper was written.** See
[ADR 0018](docs/DECISIONS/0018-job-discovery.md) and the
[source research](docs/analysis/job-sources-research.md).

Employer lists for the ATS family are **replaceable samples** — configure your own
targets in `backend/services/job_connectors.py`.

## Repository contents and checks

Included: code, prompts, Word/LaTeX templates, tests, setup/start scripts, dependency lock
and reusable agent skill. **Not included:** the real profile, saved applications and
generated documents — these live in the private store (ADR 0002/ADR 0011). Also excluded
from new commits: API credentials, virtual environments, duplicate profile backups, logs,
QA images and generated PDF/DOCX outputs. See [ADR 0011](docs/DECISIONS/0011-private-store-location.md)
for the transition to a private store and the status of older Git history.

GitHub Actions runs the unit tests on Python 3.12 on Ubuntu, Windows and macOS, plus a separate
Ubuntu job with TeX Live for the LaTeX tests. Tests need no API key, network or `.env`.
Full validation also requires rendering and inspecting both CV pages and letter PDF; render
DOCX separately with LibreOffice because its layout differs. Fonts, dates, TeX versions,
and model output can vary across environments. The exact Windows outputs are not a
guarantee of identical Mac rendering.
