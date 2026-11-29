# Build acceptance criteria from the Bench mock-up review (for Phase 2)

These came from the read-only UX/accessibility review and the responsive sweep of [`bench-mockup.html`](bench-mockup.html) on 28 Nov 2026. The visual and layout items were fixed in the mock-up itself. The items below concern behaviour, so they belong to the real Svelte build: each needs a Playwright or component test before a screen counts as done.

## Keyboard and focus (WCAG 2.1.1, 2.4.3, 2.4.7, 2.4.11)
- Editable CV and letter bullets are reachable by keyboard: tabindex 0, role button, name "Edit bullet: …". Enter edits, Esc cancels and restores the original, and the counter is announced politely. Focus rings inside the page use the page's own signal colour (`--sheet-signal`), because the dark-theme focus colour is 1.27:1 on the paper.
- A skip link goes to `main`, and in the workspace a second one goes to "claims". `main` has an id and tabindex -1.
- On a route change: set `document.title` to "<Screen> · <candidate> · CV Tailor", then move focus to the screen h1 (tabindex -1) or announce the screen in a status region.
- Tabs follow the ARIA tabs pattern: roving tabindex, arrows, Home/End and aria-controls. The portal-answers question list becomes a real listbox or tablist.
- Library and Desk rows: the company cell is a real link. No tabindex or aria-selected on a plain `tr`.
- Paid-run start, cancel and finish move focus to the progress heading or the next action, and announce the result.
- Esc cancels any confirm or edit state.

## Announcements and errors (WCAG 3.3.1, 4.1.3)
- The confirm, edit and CV-wording states each announce what appeared and how to reach the confirm button.
- When wording is empty or over the limit, show a visible message ("Over by 12 characters. Shorten to 320.") with aria-invalid and aria-describedby. The primary button stays enabled and explains itself on press, rather than failing silently.
- All character counters share one component: text "over by N", aria-invalid, and a debounced polite status. Portal answers today use colour only.
- The page-fit readout announces only when the pass/fail state changes.
- The candidate-switch banner is role=status. If unsaved edits exist, switching asks first (ADR 0022 clears editors).
- New application: inline validation for the 50-character minimum and pasted-command rule. The work-authorization rule text is aria-live polite. The Draft button is disabled with a stated reason.

## Shortcuts (WCAG 2.1.4)
- A/E/D/U act only on a focused claim, and J/K only when the claim list has focus. Settings has "Turn off single-key shortcuts".
- The command palette is a proper combobox (aria-autocomplete=list, a result count in a live region, the empty message outside the listbox) with a visible input focus style. It includes "Go to" entries for every screen, "Previous claim", "Dismiss" and "Verify key".

## Landmarks and semantics
- Use `<header>` for the banner. The status line is not contentinfo: use a labelled region with aria-live off.
- Check-list items lead with their status text ("Warning: …").
- The visible label is contained in the accessible name (palette button "Command palette, ⌘K"; the theme button when its label is hidden).

## Honesty and safety (product invariants 3, 11, 12)
- Undo on an accepted claim names what it rolls back ("restores the backup from 10:12") and confirms if other profile edits happened since.
- The status-line spend values are labelled by scope and update after each run.
- Review progress counts saved and dismissed separately ("1 saved, 1 dismissed, 2 to review").

## States still to design (none exist in the mock-up)
Run failed or cost cap reached; key invalid; offline; answer-sheet save conflict (diverged history, sync-conflict file); copy failed; key verification failed; empty profile (first run).

## Naming (decided by the owner, 28 Nov 2026)
- In the UI, "claims" are **Suggested additions**: the panel heading is "Suggested additions", the tab is "Additions", items are "suggestions", and the ids are S1, S2 … (previously C1 …). The code, the services and the ADRs keep the term "claim" (ADR 0028); only the UI labels change.
- "Freshness" is now **Profile changes**.
- "Run details" is now **Cost and model**.
- The old "Changes" tab (how the CV differs from the profile) became **Tailoring**, so it doesn't clash with "Profile changes".
- Still open, lower priority: show tool names (pdflatex, OpenRouter) only under "Technical details", and move the provenance line under the title into Cost and model.

## Status (WP12, 2026-11-29)

Every line above, checked against the build on `ui/redesign` plus WP12. Tests are in `web/tests/e2e/` (e2e) and `web/tests/unit/` (unit) unless named otherwise.

### Keyboard and focus
| Item | Status | Covered by |
|---|---|---|
| Editable CV and letter bullets: focusable, "Edit bullet: …", Enter edits, Esc restores, the counter is announced; focus rings use `--sheet-signal` | Done | e2e `workspace-revise.spec.ts` "keyboard only: edit a bullet, restore it with Esc…", "a cover-letter paragraph edits in place…". The ring colour is in `styles/edit.css`; it has no automated contrast test |
| Skip links to `main` and, in the workspace, to the suggestions; `main` has an id and tabindex -1 | Done | e2e `behaviour.spec.ts` "skip link is the first tab stop…"; `workspace-review.spec.ts` (Tab reaches "Skip to suggested additions") |
| On a route change, the title is "<Screen> · <candidate> · CV Tailor" and focus moves to the h1 | Done | e2e `behaviour.spec.ts` "a route change sets the title and moves focus…"; `workspace-layout.spec.ts` (workspace title) |
| ARIA tabs pattern; the portal-answers questions are a real tablist | Done | e2e `workspace-review.spec.ts` "the review and document tabs follow the ARIA tabs pattern"; `workspace-answers.spec.ts` keyboard path (tablist "Portal questions", arrows) |
| Library and Desk rows: the company cell is a link; rows have no tabindex or aria-selected | Done | e2e `workspace-library.spec.ts` "the company is a real link and plain rows have no tabindex or aria-selected", "lists what needs the candidate…" |
| A paid run's start, cancel and finish move focus to the progress heading or the next action, and announce the result | Done | e2e `newapp.spec.ts` (start, cancel, failed and cap states); `workspace-revise.spec.ts` "Regenerate asks first…"; WP12 `workspace-answers.spec.ts` "an answers-only application offers a first CV…" |
| Esc cancels any confirm or edit state | Done | e2e `newapp.spec.ts` (Esc closes the confirm group, focus returns to the trigger); `workspace-review.spec.ts`; WP12 `workspace-parity.spec.ts` (Esc closes only the AI-draft confirm) |

### Announcements and errors
| Item | Status | Covered by |
|---|---|---|
| The confirm, edit and CV-wording states announce what appeared and how to reach the confirm button | Done | e2e `workspace-review.spec.ts` (the `#claims-live` text at each step) |
| Empty or over-limit wording shows a visible message with aria-invalid and aria-describedby; the button stays enabled and explains itself | Done | e2e `workspace-review.spec.ts` ("Over by 10 characters. Shorten to 320."); `workspace-revise.spec.ts` |
| One counter component: "over by N", aria-invalid, a debounced polite status (portal answers too) | Done | e2e `workspace-answers.spec.ts` "the counter says 'over by N'…"; unit `answers.test.ts`, `workspace-data.test.ts` ("over by") |
| The page-fit readout announces only when pass/fail changes | Done, untested | `Bench.svelte` speaks only when the pass state changes, never on load. No test: the synthetic store has no revision that crosses the page limit |
| The candidate-switch banner is role=status; unsaved edits make a switch ask first | Done | e2e `behaviour.spec.ts` "switching clears screen state, and asks first when edits are unsaved" |
| New application: inline validation of the minimum length and pasted commands; the rule text is aria-live polite; the Draft button is disabled with a stated reason | Done | e2e `newapp.spec.ts` "refuses a pasted command and a short posting…", "the work-authorization rule comes from the profile and is announced politely"; WP12 adds the URL check ("a typed posting URL must be http or https…") |

### Shortcuts
| Item | Status | Covered by |
|---|---|---|
| A/E/D/U act only on a focused suggestion, J/K only in the list; Settings can turn single keys off | Done | e2e `settings-keys.spec.ts` "single-key shortcuts: J/K move in the workspace, then stop once turned off"; `workspace-review.spec.ts` |
| The palette is a combobox (aria-autocomplete=list, a live result count, the empty message outside the listbox) with "Go to" for every screen, "Previous claim", "Dismiss" and "Verify key" | Done in WP12 | unit `palette.test.ts`; e2e `behaviour.spec.ts` "the palette has a 'Go to' entry for every screen, and Settings adds 'Verify key'"; `workspace-palette.spec.ts` (Next, Previous, Edit, Dismiss and Add for the suggestion in focus) |

### Landmarks and semantics
| Item | Status | Covered by |
|---|---|---|
| `<header>` for the banner; the status line is a labelled region with aria-live off, not contentinfo | Done | e2e `behaviour.spec.ts` "at 390px / 1440px: a <header> banner, one main, a status region that is not contentinfo…"; unit `wp12.test.ts` |
| Check-list items lead with their status text | Done in WP12 (the letter's word count now reads "Counted: …") | e2e `workspace-palette.spec.ts` "every check-list item leads with its status word"; `settings-keys.spec.ts` (setup checks) |
| The visible label is inside the accessible name (palette button, theme button) | Done | e2e `behaviour.spec.ts` (every header link and button at 390 and 1440px); unit `header.test.ts` |

### Honesty and safety
| Item | Status | Covered by |
|---|---|---|
| Undo names the backup it restores and asks if other profile edits happened since | Done | e2e `workspace-revise.spec.ts` "undo after other profile changes asks first…" |
| Status-line spend values are labelled by scope and update after each run | Done in WP12 ("This run", "All paid calls in <month>", and ", estimated" or ", partly estimated") | unit `wp12.test.ts` "labels each spend figure by its scope…"; e2e `newapp.spec.ts` (updates after the run); `behaviour.spec.ts` |
| Review progress counts saved and dismissed separately | Done | unit `suggestions.test.ts` ("1 saved, 1 dismissed, 2 to review"); e2e `workspace-library.spec.ts` (Desk "2 of 2 still to review") |

### States still to design
| State | Status | Covered by |
|---|---|---|
| Run failed, cost cap reached | Done | e2e `newapp.spec.ts` "a failed run says what happened…", "the cost cap state is its own designed state…" |
| Key invalid, key verification failed | Done | e2e `settings-keys.spec.ts` "Verify key (free): a failure says so with a fix hint…" |
| Offline | Done | e2e `newapp.spec.ts` "offline: no estimate and a retry before the run; a banner, not a lost run, during it" |
| Answer-sheet save conflict (diverged history, sync-conflict file) | Done | e2e `workspace-answers.spec.ts` "a 409 from the server blocks saving…", "a sync-conflict file in the history blocks saving…" |
| Copy failed | Done | e2e `workspace-answers.spec.ts` "copy reports success, or explains and selects the text…" |
| Empty profile (first run) | Done | e2e `behaviour.spec.ts` "no usable profile: says so and lists why"; `profile-editor.spec.ts` (creating a profile points to the CLI) |

### Naming
| Item | Status | Covered by |
|---|---|---|
| Suggested additions (S1 …), Profile changes, Cost and model, Tailoring | Done | e2e `workspace-review.spec.ts`, `workspace-layout.spec.ts` (tab and heading names) |
| Lower priority: tool names (pdflatex, OpenRouter) only under "Technical details" | Partly | WP12 moves local **paths** under "Technical details" (owner decision 4). Tool names still appear in plain view: "PDF engine (pdflatex)" in Settings, and the provider in paid-confirm text. The provider is kept there on purpose, because the person should know who receives their data |
| Lower priority: move the provenance line under the title into Cost and model | Not done | It stays under the title; WP12 puts the posting's source line there too. A layout choice for the owner |
