# ADR 0032 — One revision chain: every revision builds on the latest, or on any version you choose

**Status:** Proposed, 2026-11-30. The owner chose the model ("chain, and branch from any version"); this record is not yet approved.
**Related:** ADR 0028 (suggested claims and CV revisions), ADR 0024 (document quality), ADR 0031 (web UI).

## Context

An application had two kinds of saved revision, each started from the original draft:

- an approved suggested addition, saved in `source/cv_revisions/`;
- an edit and re-render, saved in `source/render_revisions/`.

Claim revisions already chained among themselves, and an edit could name an earlier edit as its base. Neither carried the other's changes, so the latest revision could be missing work. The workspace also showed a revision read-only, so editing meant going back to the original draft and losing every earlier change.

## Decision

1. **One chain.** The application's versions are the original draft and every revision, whatever its kind. Each revision records the version it was built on (`parent`: a revision id, or `null` for the original draft), its `kind` (`claim`, `render` or `restore`) and a one-line `summary`.
2. **By default a new revision builds on the newest version** (the latest, by creation time) and carries all earlier changes: its text starts from that version's saved `content.json` and profile snapshot. This holds for an approved addition, an edit and re-render, and a restore. Profile facts are never changed; an approved addition adds only the confirmed fact to the snapshot, as before (ADR 0028).
3. **Any older version can be the base.** `base_revision` on the edit and addition calls is `null` (the latest), `"original"` or a revision id. Building on an older version forks the history, and the new revision becomes the latest. Parents make the history a tree. The UI shows it as a list, newest first, each row saying "built on version N".
4. **Numbering is creation order.** `Revisions/` numbers (`rev01`, `rev02`, …) and the workspace's "Version N" are the same number: the revision's place among all revisions by id, which starts with a fixed-width nanosecond timestamp. A fork is numbered like any other revision. Existing copies in `Revisions/` keep their names.
5. **The workspace edits the latest version.** Its banner says which version is shown, when it was saved and what it was built on. An older version, or the original draft, is read-only, with two actions:
   - **Restore** saves a copy of that version as a new latest revision (`kind: "restore"`, built on the version it copies). A revision's documents are copied byte for byte; the original draft is re-rendered from its saved text (free). Nothing is changed or deleted.
   - **Start a revision from this version** makes that version the editable base. The next save is built on it and becomes the latest. The banner says so first ("saving makes version 5, built on version 2").
6. **Unsaved edits are never dropped silently.** Edits are placed by position in the version they were made on. Starting from another version, restoring, or going back to the latest asks before it discards them. If a suggested addition is saved while edits are unsaved, the edits are set aside with a message, because the new version has an added line.
7. **Open the Revisions folder.** `POST …/revisions/open-folder` shows the application's `Revisions/` folder in Finder (`open`), Explorer (`os.startfile`) or the desktop file manager (`xdg-open`). It is local only: the API already answers only loopback requests (ADR 0031), the folder is the one the server resolves (never a path from the request), and no shell is used. It works only on the computer that runs the app.

## Migration

Nothing is rewritten. A revision written before this decision has no `parent`, and the chain is derived when the revisions are read:

- order is by id (creation time);
- a render revision's parent is its recorded `base_revision` (`null` was the original draft);
- a claim revision's parent is the newest earlier claim revision, which is what it was built on;
- a parent that no longer exists reads as the original draft;
- the summary is derived from the kind.

This differs from reading every legacy revision as "built on the original draft": that would be false for a second claim revision, which always carried the first. A new revision writes `parent`, `kind` and `summary` in its own `revision.json` and nothing else is touched. Existing files in `source/cv_revisions/`, `source/render_revisions/` and `Revisions/` are never overwritten or deleted.

## Consequences

- A suggested addition and an edit now carry each other's changes. Only the CV is re-rendered for an addition, so the letter files of a version made by an addition are missing; its letter text is carried in `content.json`, and the next edit renders the letter again.
- Density (the layout preset) is a render setting, not content. The workspace starts the next render at the base version's recorded density, so a render does not lose it by accident.
- A fork, a restore and the original draft as a base all produce an ordinary revision, so every list and download that already worked for revisions works for them.
- API v2 gains `parent`, `parent_number`, `summary` and `layout_preset` on the revision list, `base_revision` on the addition calls, `…/revisions/{version}/restore` and `…/revisions/open-folder`. All changes are additive.
- The stale-edit check follows the base: the source id sent with a render is the id of the version it was built on, and a save is refused if that version's content changed.

## Not decided here

Merging two branches, deleting a version, naming a version, and pruning old versions. Nothing is ever deleted today.
