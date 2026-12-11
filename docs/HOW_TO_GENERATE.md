# How to generate a CV and cover letter

A step-by-step guide for actually using CV Tailor. Written for the person doing the
job application, not for a developer reading the code.

**Two ways to use it, doing the same things:**

| | Command line | Web interface |
|---|---|---|
| Start | `cvtailor ...` (below) | `python scripts/start.py` then open the App address it prints |
| Best for | Anything that breaks; scripting; precision | Browsing applications, reading match explanations |
| Requires | nothing extra | nothing extra |

The web interface has six screens: **Desk**, **New application**, **Jobs**, **Library**,
**Profile** and **Settings** (see [Using the web interface](#using-the-web-interface)). It reads the same store, so an application generated in a terminal appears
in the browser and vice versa. **The command line is the supported path for anything
that goes wrong** — it has clearer errors and no browser in the way.

**Windows shortcut:** double-click **CV Tailor** on the desktop or find it in the
Start menu. It starts CV Tailor and opens the web interface in your browser. Confirm the
active candidate at the top, then use **New application** or **Jobs**. Closing the browser
leaves the app running; **Stop CV Tailor** shuts it down. To install these shortcuts (and
the `cvstart`, `cvstop`, `cvstatus` and `cvrestart` terminal commands, on macOS too), see
[SHORTCUTS.md](SHORTCUTS.md).

**This guide works on Windows, macOS and Linux.** Activate the project's virtual
environment once per terminal, then every command is written `python cvtailor.py ...`:

```bash
# macOS / Linux (bash, zsh)
source .venv/bin/activate
```
```powershell
# Windows (PowerShell)
.\.venv\Scripts\Activate.ps1
```

Without activating, call the interpreter directly: `.venv/bin/python` on macOS/Linux,
`.venv\Scripts\python.exe` on Windows. Examples that span lines use the bash/zsh
backslash (`\`); in PowerShell use a backtick (`` ` ``) instead. Store paths are shown as
`<store>` (your `CVTAILOR_STORE`, for example `~/cv-tailor-data` or `..\cv-tailor-data`).

```bash
python cvtailor.py --profile-id <profile_id> generate --job-file job.txt
```

> **Setting up on a Mac for the first time?** Read
> [MAC_SETUP.md](MAC_SETUP.md) first — it covers MacTeX, the private store and
> credentials. This guide assumes the installation already works.

**What this does:** you give it a job posting, it writes a CV and cover letter
tailored to that posting using your saved profile, and produces a PDF (and Word
file) ready to send.

**What it costs:** a fresh generation makes paid provider calls. Cost depends on the
provider, model, prompt and output size, and retries. The run summary reports the
provider-reported cost when available or a token-based estimate. Re-rendering existing
text, saved-application checks and job search are free and make no model call.

---

## Before the first run

You need three things. The `doctor` command checks all of them:

```bash
python cvtailor.py doctor
```

| Check | What "ok" means |
|---|---|
| `store` | Your private data folder exists, outside this repository |
| `profile` | Your CV profile is loaded and has roles in it |
| `pdflatex` | The PDF engine is installed (MacTeX on a Mac, MiKTeX on Windows) |
| `api key` | Your OpenRouter key is set and a model is chosen |

If any line says `FAIL`, fix that before continuing — the message tells you how.

> **On macOS, `pdflatex` is found even without PATH setup.** MacTeX installs to
> `/Library/TeX/texbin` and adds it to PATH only for login shells. CV Tailor searches
> that location explicitly, so a script or IDE terminal finds it anyway. If it still
> fails, set `LATEX_COMPILER=/Library/TeX/texbin/pdflatex` in `.env`.

> **Windows only: do not ignore `outputs ... Permission denied`.** On a Windows checkout where
> `.venv` inherited a Low integrity label, so its Python runs at Low integrity even
> from a normal terminal and cannot write to the private store. PowerShell being
> able to write there does not prove Python can. See the targeted repair in
> [DEVELOPMENT.md](DEVELOPMENT.md#windows-python-output-permission-error-windows-only).

List available profiles and substitute your chosen ID for the synthetic example `sample-analyst`.

```bash
python cvtailor.py profile list
```

> **Where does `--profile-id` go?** It is a *global* option, so it goes **before**
> the command name, not after it:
>
> ```bash
> # right
> cvtailor.py --profile-id sample-analyst generate --job-file job.txt
> cvtailor.py --profile-id sample-analyst profile show
>
> # wrong -- "unrecognized arguments"
> cvtailor.py profile show --profile-id sample-analyst
> ```
>
> Pass the candidate ID explicitly, or set `CVTAILOR_PROFILE_ID` in your own `.env`.

---

## The normal workflow: a job posting you found

### 1. Save the posting to a text file

Copy the full job description — responsibilities, requirements, everything — into a
plain text file. For example `job.txt`.

Include the job URL and today's date at the top if you have them; it makes the saved
record easier to trace later.

Or save the clipboard **while it contains the posting**, then inspect the file:

```bash
# macOS
pbpaste > <store>/jobs/sample-analyst/job.txt
# Linux (X11: xclip; Wayland: wl-paste)
xclip -selection clipboard -o > <store>/jobs/sample-analyst/job.txt
wl-paste > <store>/jobs/sample-analyst/job.txt
head -5 <store>/jobs/sample-analyst/job.txt
```
```powershell
# Windows (PowerShell)
Get-Clipboard | Set-Content -Encoding utf8 <store>\jobs\sample-analyst\job.txt
Get-Content <store>\jobs\sample-analyst\job.txt -TotalCount 5
```

Use your actual private store and profile directory; create the directory first if
needed. Check that the first lines name the role and employer. Copying the generation
command replaces the clipboard, so passing the clipboard inline (for example
`--job "$(pbpaste)"`) can accidentally submit the
command itself. A saved file makes the input inspectable and repeatable. The CLI
rejects input starting with a CV Tailor invocation before any paid call and prints
the posting's length and first line before generation.

> **Tip:** if a website blocks copying, the posting is often also readable via the
> page's "JobPosting" data. Ask an agent to fetch it, or paste it from the email
> alert. Never guess at requirements you cannot read.

### 2. Generate

```bash
python cvtailor.py --profile-id sample-analyst generate --job-file job.txt
```

For a posting saved in the store, for example:

```bash
python cvtailor.py --profile-id sample-analyst generate \
  --job-file <store>/jobs/sample-analyst/job.txt \
  --company "Northwind Analytics" --role "Analytics Engineer" --country Germany
```

The company and role flags prevent generic inferred names if the posting is ambiguous.

**Country of employment** is the actual job location. Choose or enter the country
on New application (**Country of employment**), or pass `--country` in the CLI. An explicit selection
overrides location inference from the posting.
It changes the work-authorization instructions and validation, is saved with the
application, and participates in the cache key. Changing country can therefore
require a new paid draft. It does not change the document language, source profile,
page/word limits, or the separate Jobs country filter.

**Search defaults** are optional. For example, a synthetic profile can start
searches with the following private `profile.yaml` settings.

```yaml
job_search:
  keywords: data engineer
  country: CA
  city: Toronto
  remote_only: true
```

CLI flags override the selected profile's values. Omit a flag to use its profile
default, pass an empty string to clear a text filter, or use `--no-remote` to allow
any work mode. In Jobs, edit or clear the prefilled fields. Existing profiles
without `job_search` start unfiltered. Source coverage still determines which
markets and filters can return results.

**Calendar timezone** comes from `CVTAILOR_TIMEZONE` in the local environment or
`.env` and defaults to UTC. To retain the former Berlin calendar for new application
IDs and upload CV filenames, set `CVTAILOR_TIMEZONE=Europe/Berlin`. Existing IDs
and files keep their names. Stored timestamps remain in UTC.
The cover-letter date, and the year in the cover-letter and CV file names, follow the
same setting; without it they use the machine's local date.

**Cover-letter wording** is optional. A private profile can set its salutation and
sign-off; `{company}` is the only placeholder. Omitted fields keep the defaults
(`Dear {company} Hiring Team,` and the letter's own closing, normally
`Warm regards,`). The DOCX and PDF letters always match, and the profile value wins
over wording the model wrote. The recipient line stays `Hiring Team`.

```yaml
letter:
  salutation: "Dear {company} recruiting team,"
  sign_off: "With best wishes,"
```

**Ongoing education** uses `ongoing: true` in a private profile's education
entry. Omit `end_year` if completion is unknown, or set it to the expected year
to show, for example, `Present (expected 2028)`. Completed degrees use the
existing `start_year` and `end_year` fields. An optional `highlights` list
(coursework, thesis title, focus) prints as one compact line under the degree,
joined with ` · `, in the PDF, Word and text exports:

```yaml
education:
  - degree: MSc Synthetic Analytics
    institution: Sampletown Institute of Technology
    start_year: 2018
    end_year: 2020
    highlights: ["Thesis: Synthetic Forecasting", "Focus: causal inference"]
```

**Certifications** may be plain strings or `{name, issuer, year}` objects (`issuer`
and `year` optional); the latter prints as `name (issuer, year)`.

**Standalone projects** go in the private profile's top-level
`standalone_projects` list. Each entry has a unique `name` and a `bullets` list.
For example:

```yaml
standalone_projects:
  - name: Transit Access Map
    bullets:
      - Mapped public transport gaps with open data.
```

A project may also carry `dates` (free text), `technologies` (a list, printed as a
`Technologies:` line like an employer role) and `context` (for example
`University team project`). They print as `Name — context | dates`. Employer
projects under `experience[].selected_projects` use the same fields and ignore them
unless set.

CV generation selects relevant projects by exact name and may also reword a
project's bullets toward the posting. Selecting a name renders the profile's
bullets verbatim; an object `{name, bullets}` renders the model's bullets, which
must use only facts already in that project's profile bullets (no new tools,
numbers, outcomes or responsibilities), number between one and one more than the
profile's, and pass the same banned-tool and gap checks as employer bullets. A
project with no profile bullets can only be selected by name. Metadata (`dates`,
`context`, `technologies`) always comes from the profile. Set
`standalone_projects_policy: all` (default `select`) to require every standalone
project, in profile order; layout retries may shorten reworded bullets but never
drop a project. The Projects section appears after work experience. Saved
application previews and autofill exports use the saved profile snapshot.
For a manual edit to `content.json`, set `cv.standalone_projects` to an ordered
list of names (or `{name, bullets}` objects) from the profile used for rendering. Omit the field or use an
empty list to leave the section out. Keep employer-specific projects under the
corresponding experience entry.

**Experience entries** accept two more optional fields. `optional: true` lets the
model leave that role out when it is irrelevant or to save space; every other
role is still required. `display_name` is a short company name used in compact
places (the project parenthetical and continuation headers) while the heading
keeps the full employer. A role with no regular `bullets` and exactly one project
prints the project name as an italic subheading, without the `Selected Projects:`
label or company parenthetical.

**CV section choices** are optional. Set `cv_section_order` in the private profile
to move sections to the front of the CV body, in the order listed:

```yaml
cv_section_order: [education, projects, experience]
```

Valid names are `experience`, `projects`, `education`, `certifications`, `skills`,
`languages`, `publications`, and `activities`. Any unlisted sections follow in that default order. Set
`cv_hidden_sections` to hide any of those, `summary`, or `employer_projects`.
For example, `cv_hidden_sections: [projects]` keeps employer projects nested under
Experience and hides the dedicated Projects section. A visible Projects section
needs at least one selected standalone project. Hiding a section preserves its
source data. The contact header stays at the top.

These preferences apply to the standard PDF and autofill DOCX and text. Saved
application exports from review use the saved profile snapshot. Older custom
LaTeX templates with a fixed layout continue to use their original layout.

For a one-off layout, copy the profile to a private YAML file, adjust the display
settings in that copy, then use `cvtailor --profile <private-copy.yaml> render
--content <application>/source/content.json --cv-only`. Render in a copy of the
application folder if you want to keep both versions.

**Publications and activities** are optional. Add one plain-text citation or
activity per line in the private profile, or an object `{text, bullets}` to list
supporting bullets under it. `text` (the citation) is always printed verbatim and
never sent for rewording. The standard PDF, Word, and text
exports use those entries directly. Empty lists produce no headings, and hidden
sections keep their source entries in the profile. Detail bullets appear as nested
second-level bullets under the entry (Word "List Bullet 2", indented `-` in the text
export), in the PDF and in the plain upload CV alike.

```yaml
publications:
  - "A. Sample (2025). Mapping Transit Access. Example Journal."
  - text: "A. Sample (2024). Second Paper. Example Press."
    bullets: ["Peer-reviewed by two referees."]
activities:
  - "Volunteer mentor, Community Data Club (2025–present)."
cv_section_order: [education, publications, experience]
cv_hidden_sections: [activities]
```

**Check marks** (✓ U+2713 and ✔ U+2714) in profile text print as a check symbol in the
PDF. The shipped CV and cover-letter templates load `amssymb` for this; a custom
LaTeX template needs `\usepackage{amssymb}` in its preamble to render them (without it
each mark prints as `?` rather than failing the compile). Older custom
templates that lack the new `*_entries` template keys keep working and print the
publication and activity headlines only, without bullets.

For an LLM-guided setup from scratch or from a résumé PDF or Word document, ask
your coding assistant to follow `skills/cv-tailor-setup/SKILL.md` in the checkout.
It guides private profile intake, section choices, configuration, and the first
CV and cover-letter generation.

For a profile holding a German EU Blue Card, the current rules behave as follows:

| Selection | Current document behaviour |
|---|---|
| Germany | Preserve the profile's status in the CV; do not require an overseas sponsorship sentence |
| Ireland | CV label: German EU Blue Card holder; final letter paragraph must mention the German card and employer support for a local employment permit, without claiming an Irish Blue Card |
| Netherlands | Same CV label; final letter paragraph must mention the German card and employer support for appropriate work authorization |
| India | Uses the selected profile's country override when configured; confirmed local work rights suppress immigration and sponsorship wording and allow country-specific tailoring emphasis |

These are the application's writing rules, not a determination of legal eligibility.
In particular, selecting India does not establish citizenship or existing Indian work
rights. Confirmed exceptions belong in that candidate's private profile under
`rules.country_overrides`, keyed by country name or ISO code. A rule declares
`work_authorization` (empty suppresses the CV immigration label),
`requires_employer_support`, optional `authorization_basis` recording the confirmed
reason, and optional `tailoring_guidance`. For a profile with
confirmed local work rights, the prompts and validation omit Blue Card, visa,
permit and sponsorship wording and can emphasize relevant experience abroad.
Other profiles retain their own rules; no citizenship is inferred from the country
selection. Updating these rules changes the generation cache key. Existing saved
applications are not rewritten automatically.

Useful variations:

```bash
# Give the company and role explicitly, instead of letting it infer them
python cvtailor.py --profile-id sample-analyst generate --job-file job.txt \
    --company "Northwind Analytics GmbH" --role "Analytical Engineer"

# Say which country the job is actually in (not the company headquarters)
python cvtailor.py --profile-id sample-analyst generate --job-file job.txt \
    --country Germany

# Paste the posting inline instead of using a file
python cvtailor.py --profile-id sample-analyst generate --job "We are looking for..."
```

**`--profile-id` is required and has no default.** That is deliberate: it makes it
impossible to generate documents for the wrong person. If you forget it, the tool
stops and tells you the available ids rather than guessing.

### 3. What happens while it runs

1. It drafts the CV, then the cover letter — one AI call each.
2. It renders the CV and **counts the pages**. If it is over two pages it trims and
   retries automatically (this is the "layout retry" — only the changed part is
   re-sent, so a retry is cheap).
3. It checks the cover letter is four paragraphs and 290–310 words.
4. Only when both pass does it report success.

Expect a minute or two. You will see progress in the terminal.

### 4. Collect the documents

Everything lands in your private store, **not** in this repository:

```
<store>/outputs/<profile_id>/<job_id>/

    2026_CV_<your_name>_<role>.pdf          <- formatted CV with searchable text; parser behavior varies
    2026_CV_<your_name>_<role>_upload.docx  <- plain single-column Word CV for portal autofill
    2026_CV_<your_name>_<role>_upload.txt   <- plain-text copy for manual portal paste
    2026_cover_letter_<company>_<role>.pdf  <- the cover letter
    2026_cover_letter_<company>_<role>.docx <- Word version, if a form wants it
    Revisions/                              <- your revised CVs, easy to find (see below)
        2026_CV_<your_name>_<role>_rev01_with-S1.pdf
        2026_CV_<your_name>_<role>_rev02_edited.pdf
    source/
        content.json          <- the editable text (see revisions below)
        job_description.txt   <- the posting it worked from
        generation_result.json<- what was produced and whether it passed
```

**Revisions.** Each time you use a suggestion in the CV ("with-S1"), re-render after editing
("edited") or restore an older version ("restored"), the new documents (PDF, Word, text, and the
cover letter files after an edit) are also copied into the `Revisions/` folder, named after the
original files and numbered in the order they were made (`rev01` is the oldest, across all kinds).
Every new version is built on the newest one, so it carries all earlier changes. In the web
workspace, **Open the Revisions folder** (under **Saved versions**) shows the folder in Finder or
Explorer. The copies the workspace itself uses stay inside
`source/` as the audit trail and are not changed. CV Tailor only adds files to `Revisions/`: it
never overwrites or deletes one, so you can rename or move a copy. Opening an older application
copies any revision that has no copy yet.

Not sure where your store is? `cvtailor doctor` prints it. Find the newest folder by
date:

```powershell
# Windows
Get-ChildItem <store>\outputs\<profile_id> |
    Sort-Object LastWriteTime -Descending | Select-Object -First 3 Name, LastWriteTime
```
```bash
# macOS / Linux
ls -lt <store>/outputs/"$CVTAILOR_PROFILE_ID" | head -4
```

### 5. Read them before you send them

**Always open both PDFs and check them.** The tool verifies page count and word
count, and the test suite checks for clipped text and orphan headings — but no
automated check reads your documents the way a recruiter will.

Look for: correct employer names and dates · no orphaned section headings · nothing
running off the page · the cover letter naming the right company and role · nothing
invented that you cannot back up in an interview.

The CV body uses one column, readable 10.5–11pt dark body text and visible skill separators.
The renderer compares comfortable, standard and compact typography plus eligible
employer-boundary breaks using identical wording. It selects a readable fit within
two pages, preferring balanced page endings. Genuine short CVs can remain one page.
Only when no readable preset fits does generation request content shortening.
The PDF and saved provenance record the selected preset and advisory page measurements.
For an explicit typography choice when re-rendering, use `--layout-preset comfortable`,
`standard` or `compact` with `cvtailor render` or `scripts/render_application.py`;
the default is `auto`. A fixed choice can still exceed two pages and requires review.
At the top, your name is on the left and contact/work-authorization details are
right-aligned beside it, in ordinary document-body text. The professional headline
starts on its own full-width line below this block so long titles do not interleave
with the contact details in text extraction. This compact top arrangement is a
design tradeoff, not a universal ATS guarantee. The Word autofill companion keeps
its simple stacked contact paragraphs for portals that need a more conservative format.
The refined PDF design uses a charcoal name, navy role headings, separate company
labels, aligned date/location text, subtle employer dividers and lighter project
labels. The main sections keep one sequential text column; no sidebar, skill graphics or hidden
text is needed for the visual hierarchy.
Do not shrink the font to force two pages; remove repeated or less relevant wording
while preserving your facts and approved project structure.

The Documents tab flags stale files when saved content, profile context, rendering
files or artifact bytes have changed. Older files without a render record show
unknown freshness. Existing downloads remain available.
In **Documents**, expand **More downloads and document checks** and click
**Check PDFs**. Two local parsers compare extraction with the saved text.
The CV check also flags bullets that span three or more rendered lines and
shows the page, line count and opening words. The check is local and read-only.
Newly rendered CVs also
show their selected typography and printable-height usage there. Page balance is
a visual preference, not a minimum word count or a screening score. The Word
companion uses its separate sequential layout; check its pagination independently.

Click **Check Word pagination** to estimate DOCX page counts with LibreOffice if
installed. This checks each Word file independently and records a hash so an old
count is not reused after edits. It makes no model call and keeps no extra PDF.
Missing LibreOffice means unchecked, not passed. Still inspect the actual file in
the application you will use to submit it.

For a scripted render, add `--check-word-layout` to `scripts/render_application.py`.
Use `--cv-only` or `--cover-letter-only` when changing just one document. Manual
wording and filenames remain authoritative; a template refresh does not rewrite prose.

For quantified achievements, keep optional supporting notes privately beside the
profile, for example `evidence_notes.json`. Record the profile claim it supports,
the measurement period, baseline/definition, your contribution, and a private
reference. Leave unknown details explicitly unverified; do not invent a baseline
or upgrade an approximate result. These notes are for your interview/review use;
the generator does not load them automatically or treat them as new profile facts.

---

## Revising a document (free, no AI call)

If you want to change wording yourself, edit the text and re-render. This costs
nothing and does not touch the AI.

1. Open `source/content.json` in the application folder.
2. Edit the text — `cv` and `cover_letter` sections.
3. Re-render:

```bash
python cvtailor.py --profile-id sample-analyst render \
    --content "<store>/outputs/sample-analyst/<job_id>/source/content.json"
```

Narrow it to one document if you only changed one:

```bash
# ...append --cv-only, or --cover-letter-only
```

**Re-render re-checks the page count**, so if your edit pushes the CV onto a third
page it will tell you. Re-rendering a cover letter stamps today's date (`date.today()`)
into both the DOCX and PDF headers so the document carries the current submission date.

---

## Confirm-first suggestions

Early in a career, true experience is often not written in the posting's vocabulary. The
CV draft may therefore return up to eight **suggested claims**: short past-tense
statements about closely related work, such as "Applied inclusion and exclusion criteria
to define eligible cohorts", each tied to a profile entry it plausibly extends. They are
statements for you to confirm or refuse, not questions, and not CV content. When a run
stores any, `generate` prints a hint such as `3 suggested claims to review: cvtailor
--profile-id <id> claims list --content ".../source/content.json"`. They are saved beside the application as
`source/suggested_claims.json`, are **never** rendered, and cannot reach a document: the
CV is rejected and redrafted if it uses a suggestion's wording that the profile does not
already contain. Suggestions pointing at a profile entry that does not exist are dropped
(with a log note) rather than failing the run. Older applications simply have none.

Review them, and accept **only statements that are true of you**:

```bash
python cvtailor.py --profile-id sample-analyst claims list \
    --content <store>/outputs/sample-analyst/<job_id>/source/content.json
python cvtailor.py --profile-id sample-analyst claims accept 1 3 \
    --content <store>/outputs/sample-analyst/<job_id>/source/content.json
python cvtailor.py --profile-id sample-analyst claims reject 2 \
    --content <store>/outputs/sample-analyst/<job_id>/source/content.json
```

`accept` shows the exact profile changes and asks for confirmation (`--yes` skips the
prompt, so use it only after checking the list). Numbers are the 1-based numbers `list`
prints. Accepting adds the text to your **private** profile: a bullet on the named
experience or project, or an item in the named skills category. A new skills category is
created only if you name it with `--category <name>`. Before writing, a timestamped
`profile.backup-<timestamp>.yaml` is saved beside the profile, the profile is
re-validated afterwards, and the backup is restored automatically if that fails. The
edit is a targeted text insertion that keeps your comments and formatting; only for a
layout it cannot edit safely does it fall back to rewriting the whole file (which drops
comments) and say so in a warning. The accepted or rejected state is recorded in the
application.

In the web interface, open the **Suggested additions** tab of the application. Each
suggestion (S1, S2 …) is marked where it would go in the CV and shows what the posting asks
for, what your profile has, and the wording for your profile. **Edit wording** if it needs
context or correction; it must be true as written. **Yes, this is true: add to profile**
saves it to your private profile (with the same backup and re-validation as the CLI).
**Dismiss** closes an unwanted suggestion without changing the profile; **Restore** (or the
U key) brings it back. **Draft the wording with AI from your notes (paid)** sends your
notes, the target facts and the relevant posting requirement to the configured provider,
and previews a profile entry and a CV bullet for you to approve. Confirming as written and
editing manually both run locally.

After adding it to your profile, the optional second step, **Use in this CV**, puts it into
this application's CV: choose the entry to add or replace, review the wording, then
**Approve wording and save CV revision**. CV Tailor validates the revised CV and checks the
two-page layout locally; **Open the revision PDF** shows the result. The original files and
cover letter remain available. The CLI can still use confirmed facts in a new generation.

In the web workspace the revised files are in the application's `Revisions/` folder.

---

## Writing rules the generator enforces

These are checked on every draft, and a violation triggers the automatic retry
([ADR 0026](DECISIONS/0026-profile-grounded-tailoring.md)):

- **No gap statements.** The documents never say that a requirement, qualification or
  language is missing ("no direct X experience", "limited experience", "although I lack").
  Unmatched requirements are simply left out.
- **Tense follows the profile.** A role that has ended is not described as current.
- **Skills come from the profile.** A skill must match a profile skill, technology or
  language, and spoken languages are not listed as skills. Retries cannot add skill categories.
- **Numbers come from the profile.** Every figure in the summary and bullets must already
  appear in your profile facts; metrics are never required.

## Candidate guidance (optional)

`<store>/profiles/<profile_id>/candidate_guidance.json` holds drafting constraints that are
not facts, kept private and loaded only for that candidate. Version 1; unknown keys are
rejected, and an invalid file stops generation instead of being ignored:

```json
{
  "version": 1,
  "cv": ["Describe the thesis project as completed."],
  "cover_letter": ["Do not mention language level unless the posting asks for it."],
  "layout": ["When shortening, keep the two most recent roles intact."],
  "acronyms": ["FHIR", "CDISC"]
}
```

- `cv`, `cover_letter` and `layout` are lists of up to 20 short instructions (2000
  characters each). Each list **is** added to the matching model call (CV draft, letter
  draft, layout retry), and changing them changes the cache key. Facts and country rules
  still take precedence. Never put gaps or missing qualifications here as text for the
  documents.
- `acronyms` (optional) is a list of up to 100 single words, at most 32 characters each,
  that keep their upper case in skill headings when the renderer title-cases them (for
  example `FHIR`). It affects rendering only, per candidate, with no global state.

See [ADR 0023](DECISIONS/0023-private-writing-voice.md).

## Checking saved applications against the current rules

After pulling a new version, or after editing a profile, re-check every saved application
of one candidate for free. This runs offline: no network, no model, and it never writes to
the store.

```bash
python cvtailor.py --profile-id sample-analyst applications check
python cvtailor.py --profile-id sample-analyst applications check --render
# the same check as a script
python scripts/check_saved_applications.py --profile-id sample-analyst [--store <store>] [--render]
```

Each application prints `PASS` or `FAIL` with messages, and the command exits with code 1 if
any application fails. A FAIL on an older application means today's validators would make
the generator retry that draft (for example a gap phrase or an unsupported number); the saved
documents are untouched, so decide whether to edit `source/content.json` and re-render, or
regenerate. `--render` also re-renders each application into a temporary folder and reports
the CV and cover-letter page counts (needs the PDF engine). The check does not cover the
pipeline's work-authorization wording checks.

---

## Re-running an application after a profile update

If you have updated your profile and want the documents regenerated from scratch:

```bash
python cvtailor.py --profile-id sample-analyst generate \
    --job-file "<store>/outputs/sample-analyst/<job_id>/source/job_description.txt" \
    --no-cache
```

`--no-cache` forces a fresh draft. Without it, an identical job and profile reuses
the stored result and costs nothing — useful to know if you re-run by accident.

---

## Finding jobs to apply to

CLI job search reads configured public job boards. It is **free** and uses no AI or
API key. Source and saved-search commands work offline. Put the global
`--profile-id` before `jobs`.

### In the web app

Open **Jobs**. It searches the same boards as the CLI, for the candidate chosen in the header, and is free.

- **No boards yet:** the screen says so. Use **Add a board** (choose the source, enter the board's token or tenant; errors appear on the field) or **Paste a board list** (one entry per line, in the format below; **Check the list** first, then **Import**). Sources that cannot be added are listed under **Unavailable sources** with the reason.
- **Query:** words, `"quoted phrases"`, `OR`, `-excluded` and `title:` work; **How to write a query** shows examples. A mistake is explained on the field before anything is fetched.
- **Filters:** country and city, remote only, English only, seniority, and whether to include postings with an uncertain location, postings marked "check first", or postings you are not eligible for.
- **While it runs:** each board reports as it finishes; **Cancel search** keeps the boards already read. Reloading the page returns to the same search.
- **Results:** one ranking across all boards, paged with **Previous page** and **Next page**. Boards that failed, were held by policy or came from the cache are named above the results; **How N postings became M results** shows the funnel and what each filter removed. Workday careers pages appear as links to check yourself.
- **Saved searches:** **Save this search** keeps the query and filters under a name; **Run** and **Delete** are beside each one.
- **Use this posting** opens New application with the posting, company, role and its link filled in.
- **What to search for:** the first time you open Jobs for a candidate, it suggests domains (for example medtech, CRO and life sciences, data and analytics roles) and markets (Germany, Austria, Switzerland, Ireland, the Netherlands, the rest of the EU, remote in Europe) from the profile's roles, skills and locations. Confirm or change them. The coverage table then counts the switched-on employer boards per domain and market and names each gap, for example "No employer boards for CRO, pharma and life sciences in Ireland". A keyed aggregator such as Jooble is named beside its market but never fills a gap, because it returns snippets from every domain. If the saved file cannot be read, the suggestions come back with a notice and the next save replaces it. **Change domains and markets** edits the choice. It is saved per candidate as `profiles/<id>/job_targets.yaml` in the private store.
- **Starter catalogue:** under the board editor, **Add from the starter catalogue** lists public employer boards that were each checked live once, with the check date and the number of open postings seen. Filter by domain, market or employer name, tick the boards you want and choose **Add N boards**; they are copied into this candidate's own list. A gap's **Browse the catalogue** button opens the catalogue on that domain and market. The catalogue is shared and holds no candidate data.
- **Board health:** each board in the editor shows whether its last search worked, when it was last read and how old its cached copy is. A board that fails three searches in a row is marked **Failing** with a hint on how to fix it; it is not removed. A search where nothing could be reached (no network) or that ran out of time counts against no board. If more boards are switched on than one search can read, the editor says how many a search reads; the rest are skipped and named in the results. Failing boards are also marked in the board list under **How N postings became M results**.

#### Jooble (optional, needs your own free key)

Jooble is the first keyed job aggregator. It is the one official API found that covers Ireland. It returns short snippets with a link to Jooble and never decides that a posting has expired. To use it:

1. Request a free key for Ireland at `https://ie.jooble.org/api/about` (one key per country).
2. Add `JOOBLE_API_KEY_IE=<your key>` to `.env` (never commit it; `.env.example` lists the variable names). Other countries use `JOOBLE_API_KEY_<CC>`, for example `JOOBLE_API_KEY_DE`.
3. Restart CV Tailor, then add the board **Jooble** with country `ie` in the board editor, or with `jobs sources add jooble ie`.

A Jooble key allows about 100 requests a day; each search sends at most two search requests (plus one robots.txt check). A used-up quota or a timeout does not count against the board's health; a refused key does, with a hint to check the variable. Without the key, the board shows "Add JOOBLE_API_KEY_IE to .env…" and is skipped without any request.

### Configure sources

Each profile starts with an empty list. Add the public boards you want to search,
then use the source IDs returned by `list` to select or remove entries. This example
uses the synthetic profile ID `sample-analyst` and an illustrative board token.

```bash
python cvtailor.py --profile-id sample-analyst jobs sources list
python cvtailor.py --profile-id sample-analyst jobs sources add greenhouse example-board --company "Example Company"
python cvtailor.py --profile-id sample-analyst jobs sources validate
```

To remove that example later, run
`python cvtailor.py --profile-id sample-analyst jobs sources remove greenhouse:example-board`.

Keep the source list in the private store under `profiles/<id>/job_sources.yaml`.
Use `jobs sources` without an action for the source registry and its dated policy
verdicts. `jobs sources validate` checks the saved configuration offline. To check
whether an enabled board can be fetched, use `jobs search`, which checks the exact
listing route against the source policy and robots rules. A failed or disallowed
policy check reports `policy_blocked`. For new source research, verify the
applicable terms and exact robots rules before requesting listings.

To bring over a private legacy board list, use one entry per line in the existing
formats `ats:lever:token:Company`, `ats:greenhouse:token`, `ats:ashby:token`,
`personio:tenant` or `softgarden:tenant`. Blank lines and lines beginning with `#`
are ignored. Review the preview and fix any reported line errors before applying.

```bash
python cvtailor.py --profile-id sample-analyst jobs sources import "/path/to/boards.txt"
python cvtailor.py --profile-id sample-analyst jobs sources import "/path/to/boards.txt" --apply
```

The CLI can read enabled softgarden, Personio, Lever, Greenhouse, Recruitee,
Teamtailor, Workable and d.vinci boards. It also supports Arbeitnow for transient,
personal, noncommercial viewing with attribution. Keep that use local and open
the attributed provider link for the original posting.

Ashby is on hold pending robots verification. Jooble works only with your own
key (see [Jooble](#jooble-optional-needs-your-own-free-key)). Adzuna is on hold and
SmartRecruiters is excluded under their API robots rules. JOIN is deferred
pending an authorized employer integration and usable robots rules. [Source policy and evidence](DECISIONS/0033-job-search-design.md#1-sources-and-compliance-r2-r3)

To print an employer's Workday careers link alongside search results, configure it
with `jobs sources add workday_link SLUG --company NAME --careers-url URL`.
Open the printed link in your browser. Workday listing requests are disabled
because no tenant and site have verified permission. The optional
`jobs sources add workday_cxs TENANT --instance INSTANCE --site SITE --opt-in`
records a preference only.

Search sends at most one in-flight request per host within the run budget
(`--max-requests`, default 30). Policy checks use that budget too. Each board
reports its own outcome, such as `ok`, `cached`, `partial`, `failed`,
`rate_limited` or `budget_skipped`. Eligible feeds can use a ten-minute private
cache, which `--refresh` bypasses. Arbeitnow uses memory only. Recruitee and
d.vinci raw feeds bypass the CV Tailor feed cache on each fetch.

### Search and save a search

Set a source you want to query before running these examples. Leaving off
`--source` when creating a saved search uses all enabled sources. You can repeat
`--source` to choose several configured IDs, or use `--all-sources` when updating
to restore selection of all enabled sources. Definitions are saved in the private
profile folder. Use `list` to find the saved search ID and see any removed sources
it still references.

```bash
python cvtailor.py --profile-id sample-analyst jobs search --keywords "data engineer" --country DE --limit 10
python cvtailor.py --profile-id sample-analyst jobs saved add "Data engineering" --id data-engineering --keywords "data engineer" --country DE
python cvtailor.py --profile-id sample-analyst jobs saved list
python cvtailor.py --profile-id sample-analyst jobs saved update data-engineering --name "Data engineering in Germany" --limit 15
python cvtailor.py --profile-id sample-analyst jobs search --saved-search data-engineering
python cvtailor.py --profile-id sample-analyst jobs saved remove data-engineering
```

Explicit search flags override saved values, which otherwise inherit the profile's
defaults. Every saved filter applies, including English-only postings, seniority
and the uncertainty and ineligible switches.

`--keywords` takes a small query language: words must all match, `OR` (upper case)
separates alternatives, `"quoted phrases"` match in order, `-word` excludes, and
`title:word` or `--title-only` matches titles only. `c++`, `c#` and `.net` are kept
as written. Malformed queries are refused before anything is fetched.

Each result lists the named signals that ranked it and any eligibility findings.
Eligibility uses the profile's home countries, permit countries and country
overrides; a country that needs employer support or its own permit is shown as
CHECK, not hidden. A posting that rules out sponsorship where you need it, or asks
for a confirmed language level above yours, is ineligible and hidden unless you
pass `--show-ineligible`. An unconfirmed CEFR level can't prove a requirement met
or missed, so it shows as CHECK. Postings with an unknown country stay in the
results with their location marked, unless you pass
`--no-include-uncertain-locations`. The summary counts every hidden posting by
reason. `--limit` sets the page size for the whole search; use the printed
`--cursor` value to see the next page. Put `--json` before `jobs` for
machine-readable output.

For a one-off search, `jobs search --profile FILE` reads a standalone profile
without using the profile's stored sources or saved searches. Supply the board
overrides for that run. Use the store profile ID for source and saved-search
management.

```bash
python cvtailor.py jobs search --profile "/path/to/profile.yaml" \
    --ats "greenhouse:example-board:Example Company" --only ats --keywords "data engineer"
```

The web **Jobs** screen still uses its existing search workflow. Profile source
management and saved searches in the web interface are planned for WP7.

---

## Using the web interface

```bash
python scripts/start.py
```

It prints the **App** address (for example `http://localhost:8000/app/`) and the API
documentation address. Open the App one; the bare server address also opens it. Keep the
terminal open. Ctrl+C stops it. Logs go to `.runtime/logs/`.

> **The port is whatever `BACKEND_PORT` in `.env` says**: 8000 for a fresh clone, but your
> `.env` may differ. Read the address `start.py` prints rather than assuming one.
>
> If the port is already in use, startup **refuses** rather than stopping whatever is
> there. Stop the other service, or change `BACKEND_PORT` in `.env`.

**First, check the active candidate** at the top right. Their name and id are always
visible. The app restores your last valid choice or selects the only usable profile. With
several profiles and no remembered choice, it asks you to choose before anything else.
Switching candidate clears the previous candidate's screens and asks first if you have
unsaved edits.

| Screen | What it does |
|---|---|
| **Desk** | What needs you (suggested additions to review, applications made before your profile changed, unanswered portal questions), setup problems and your recent applications. |
| **New application** | Paste the posting, check company, role and **Country of employment**, and optionally add the posting URL, the date it was posted and any portal questions. Every application gets a CV and cover letter; portal questions are answered alongside them. **Before you run** shows an estimate, and the paid run starts only after you confirm it. Progress shows each stage, with **Cancel**. |
| **Jobs** | Free search with matching signals, eligibility and source notes. Handing a posting to New application makes no model call. |
| **Library** | Every application, with search, filters and sorting. CLI runs appear here too. Click one to open its workspace. |
| **Profile** | Edit the candidate profile. Edits are checked before saving and the previous version is backed up. |
| **Settings** | Provider and model, API key presence and an explicit key check, cost cap and prices, setup checks, theme and keyboard shortcuts. Folder locations are under **Technical details**. |

**The application workspace** shows the CV and cover letter as pages, side by side when
the window is wide enough, with these tabs beside them:

- **Suggested additions** (S1, S2 …): facts the model would like to add. Each one is
  marked on the page. Confirm only what is true, or dismiss it; **Restore** (or the U key)
  brings back a dismissed one. See [Confirm-first suggestions](#confirm-first-suggestions).
- **Tailoring**: how this CV differs from your profile.
- **Profile changes**: what changed in your profile since this application was made.
- **Checks**: page and word counts, lines spare on each page, and **Compare CV page breaks
  (free)**, which can save a balanced-layout PDF beside your original.
- **Cost and model**: what this application cost, which models were requested and which
  replied. Missing historical values are marked **Not recorded**.

The workspace opens on the **latest saved version**, and you edit that one. A line above the
document says which version it is and what it was built on ("You are on version 2 (the latest,
with S1), saved 30 Nov 14:03, built on version 1.") and offers **Show the original draft**. The
PDF view's **Version** select starts on the latest version, the Word view lists its files first,
and the Cover letter tab shows a revised letter the same way. Click text on a page to edit it,
then re-render: free, no model call. The new version is built on the version you are on, so it
keeps every earlier change, whether it came from a suggestion or an edit.

An older version, and the original draft, are read-only. The line above the document offers two
actions for them. **Restore** saves a copy as the new latest version and removes nothing. **Start
a revision from this version** makes it the one you edit; saving then builds a new version on it
and that becomes the latest (the history forks). Unsaved edits are not dropped without asking.
**Saved versions** lists every version, newest first, with what it changed and which version it
was built on. **Regenerate** and **Draft CV and cover letter** (for an older
answers-only application) are paid, and each asks you to confirm first. The PDF, Word and
plain-text files download from the workspace. **Portal answers** lets you draft (paid),
edit, copy and save answers to the application's questions; unsaved text survives a reload.

Press `?` for keyboard shortcuts, or `Ctrl+K` (`⌘K` on a Mac) for the command palette.
Opening a workspace or running its checks never calls the model.

If generation fails before documents exist, raw responses and a failed-run record are saved
when the store is writable, and the run's screen says what was spent and kept. Review that
attempt before paying for another draft.

**If only the cover letter fails.** The letter is drafted after the CV has passed its checks.
If the letter then fails its checks three times, the run still finishes: it keeps the valid
CV, renders it, and saves the application without a letter. The run screen says so and why,
and the Library shows the application as **CV only**. Open it and go to the **Letter** tab:
**Draft cover letter (paid, about $X)** drafts the letter on its own from the saved posting
and the profile the CV was made from, checks it, and saves it as one page beside the CV. The
CV is not changed. If the letter fails again, nothing is saved, but the calls are counted in
the month's spend. From the command line:

```bash
python cvtailor.py --profile-id sample-analyst letter draft <job_id>
```

It shows the estimate and asks before the paid call (`--yes` skips the question). Editing and
re-rendering a CV-only application become available once it has a letter.

### Cover-letter voice

Letters should explain why the particular work is relevant and develop one or two
examples of what you did and why it mattered, rather than paraphrasing the CV or
listing the posting's keywords. The four-paragraph / 290–310 body-word / one-page
format is a fixed application requirement. A count passing is not proof that the prose
is good. The ATS-readable PDF has a searchable text layer, but parser behavior varies;
neither that nor the plain autofill companion guarantees a screening result.

Optional personal preferences live privately at
`<store>/profiles/<profile_id>/writing_style.json`:

```json
{
  "version": 1,
  "tone": "Warm, direct and professional",
  "preferences": ["Explain who used the work and what it helped them do."],
  "avoid": ["Repeated corporate flattery and long lists of tools."],
  "sign_off": "Warm regards,"
}
```

Only these distilled preferences are included in the letter brief; private reference
paths and old letter collections are not sent. Historical examples guide style, not
facts. The current profile remains authoritative. A changed effective voice brief
invalidates the paired generation cache automatically, so the next draft may make
fresh paid calls even if the posting is unchanged. Existing letters are not modified.
If a style file exists but is invalid, fix it before generation; it is not ignored.
Read every new letter yourself—naturalness and your voice are editorial judgments.

**Read both documents before sending them**, whichever way you produced them.

If the interface misbehaves, use the command line — it is the supported path and gives
clearer errors. `python cvtailor.py doctor` diagnoses most setup problems.

---

## If something goes wrong

| Symptom | Cause and fix |
|---|---|
| `Which profile?` | You omitted `--profile-id`. Run `profile list` for the ids. |
| `unrecognized arguments: --profile-id` | You put it **after** the command. Move it before: `cvtailor.py --profile-id <id> <command>`. |
| `No profile 'x'` | Wrong id, or the profile is not in the store. Check `profile list`. |
| `No API key` | Add `OPENROUTER_API_KEY` to `.env`. Never commit that file. |
| `pdflatex not found` **(macOS)** | MacTeX is not installed, or is somewhere unusual. Install MacTeX, or set `LATEX_COMPILER=/Library/TeX/texbin/pdflatex` in `.env`. |
| `pdflatex not found` (Windows) | Install MiKTeX, or set `LATEX_COMPILER` to the full path of `pdflatex.exe`. |
| `pdflatex compilation failed` | Usually a **temp-directory** problem, not a broken document. See the note below. |
| Cover letter word count off | Re-render after editing `content.json`; the count is re-checked every time. |
| Word file looks different from the PDF | Minor spacing differences are expected between Word/LibreOffice (`Calibri`) and LaTeX (`Carlito`), though both follow the same single-column business-letter layout and stamp today's date (`date.today()`) at render time. Check both. |
| It generated for the wrong person | Should be impossible — `profile_id` fails closed. If you believe otherwise, stop and report it. |

> **About `pdflatex compilation failed`.** On Windows this is usually the temp
> directory, not the document: MiKTeX and the test suite need `TEMP`/`TMP` pointed at
> a writable folder, or concurrent LaTeX runs collide. Set them and retry:
>
> ```powershell
> # Windows
> $env:TEMP = (Join-Path $PWD ".tmp"); $env:TMP = $env:TEMP
> ```
>
> The same failure can leave a *usable PDF* behind — pdflatex occasionally crashes on
> exit after writing the file. Check whether the PDF exists and looks right before
> assuming the content is broken.

---

## The rules this tool will not break

* **Candidate-specific CLI commands require a profile ID.** The web interface restores the
  last valid selection or chooses the only usable profile; with several profiles and no
  valid remembered choice, it asks you to choose one.
* **Your data never enters the repository.** Profiles, applications and generated
  documents live in your private store (`CVTAILOR_STORE`), outside this checkout. This repo is public.
* **It does not invent facts.** It tailors wording and emphasis from your real
  profile; it will not add a skill or employer you do not have.
* **Employer sponsorship or permit-support requests belong in the cover letter.**
  The CV shows the candidate's applicable work-authorization label.
* **Default limits:** CV two pages, cover letter four paragraphs / 290–310 words. The
  cover-letter format and word range are fixed application requirements; they do not
  certify prose quality or ATS compatibility.

---

## Quick reference

With the venv activated (see the top of this guide) the commands are identical on every OS; without activating, replace `python` with `.venv/bin/python` (macOS/Linux) or `.venv\Scripts\python.exe` (Windows).

```bash
# Setup
python cvtailor.py doctor
python cvtailor.py profile list
python cvtailor.py --profile-id <profile_id> profile show

# Generate (paid provider calls; see the run summary for reported or estimated cost)
python cvtailor.py --profile-id <profile_id> generate --job-file job.txt

# Find jobs (free)
python cvtailor.py --profile-id <profile_id> jobs search --keywords "data engineer"

# Revise (free)
python cvtailor.py --profile-id <profile_id> render --content <store>/outputs/<profile_id>/<job_id>/source/content.json

# Review suggested claims, then check saved applications (both free, offline)
python cvtailor.py --profile-id <profile_id> claims list --content <store>/outputs/<profile_id>/<job_id>/source/content.json
python cvtailor.py --profile-id <profile_id> applications check

# Help
python cvtailor.py                  # guided menu
python cvtailor.py <command> --help
```
