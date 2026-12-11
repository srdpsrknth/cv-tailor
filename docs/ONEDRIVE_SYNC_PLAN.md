# OneDrive store sync plan

**Status:** Confirmed by the owner, 2026-12-10. Work happens on `arundhathi/onedrive-sync`, cut from `refactor/architecture-v2`.

## Goal

Profiles, applications and their revisions (re-renders, edits, approved additions) sync through OneDrive between the Mac and the Windows PC. Each machine sees and can use them in the web UI. A change on one machine never silently overwrites a change made on the other.

## How the store is laid out today

The private store (`CVTAILOR_STORE`) on each machine is a local folder. Three of its subfolders are links into one OneDrive folder; the rest stay local.

| Store folder | Synced | Contents |
| --- | --- | --- |
| `profiles/` | yes (link) | `profile.yaml`, writing style, candidate guidance, job-search sidecars |
| `outputs/` | yes (link) | every application: `outputs/<profile_id>/<job_id>/`, its `source/`, revisions and `Revisions/` copies |
| `applications/` | yes (link) | older migrated archives (ADR 0011). **The app does not read this folder.** |
| `cache/`, `jobs/`, `preferences/`, `reviews/`, `.backups/` | no | machine-local state |

On macOS the links are symbolic links into `~/Library/CloudStorage/OneDrive-Personal/...`. The Windows layout has not been checked from the repository. It is expected to use directory junctions or symbolic links into the local OneDrive folder. The layout was set up by hand on 2026-11-30; no script creates it, and no document describes it. [PRIVATE_STORE_SYNC.md](PRIVATE_STORE_SYNC.md) still describes a Syncthing pilot with separate shares. This plan replaces it for the real store.

## Review findings (2026-12-09)

The store resolves its root, but builds `profiles/` and `outputs/` paths without resolving them. Code that compares a resolved path (inside OneDrive) with an unresolved one (inside the store) breaks under the link layout. `writing_voice.py` had this bug and was fixed in `3f57e2f`.

| # | Severity | Where | Problem |
| --- | --- | --- | --- |
| F1 | High, silent | `application_review._document_files` via `application_health` | Compares a resolved file with an unresolved folder, so the Library's freshness check finds no files. Stale PDFs read as current. |
| F2 | High | `scripts/capture_candidate_policy.py`, `scripts/migrate_candidate_guidance.py` | Refuse to run on a linked profile folder ("outside the store"). |
| F3 | Medium | `claim_acceptance.application_profile_id` | Infers the owner from a folder named `outputs`. With a differently named OneDrive target it returns nothing and skips the cross-profile guard. |
| F4 | High | conflict detection | Only Syncthing's `.sync-conflict-` names are recognised. OneDrive's conflict copies (`content-<MACHINE>.json`, `CV-<MACHINE>.pdf`) appear as real files or are ignored without a warning. A conflicted `paid_calls.jsonl` under-counts spend. |
| F5 | Medium | `application_store.write_json`, `application_render.update_manifest` | Not atomic. A half-written `content.json` or `generation_result.json` can sync. |
| F6 | Medium | `generation_result.json` | Stores absolute, OS-specific paths. Readers fall back to name heuristics on the other OS; a Windows path read on the Mac yields the whole string as a "name". |
| F7 | Medium | `artifact_provenance` | Rendering-dependency hashes differ when the two machines run different code revisions, so every synced PDF reads "stale". |
| F8 | Medium | concurrency | No check that another machine changed `content.json`, `profile.yaml` or the stage file since it was loaded. Last writer wins. |
| F9 | Low | staging and backups | `.draft-*` render staging and `profile.backup-*.yaml` files are written inside synced folders. Orphans are never cleaned and backups accumulate. |
| F10 | Medium, Windows | path length | `OneDrive root + outputs/<profile>/<long job id>/source/render_revisions/<id>/<file>` can pass 260 characters. Nothing checks this. MiKTeX may fail on long paths even where Python does not. |
| F11 | Gap | tests | `tests/test_private_store_sync.py` copies folders. It never uses linked folders, junctions or OneDrive conflict names, which is why F1–F4 went unnoticed. |

What already works: revisions are append-only with unique ids, so re-renders on both machines never collide on names. Filenames contain no characters that are invalid on Windows. LaTeX working files go to the system temp folder, not OneDrive.

## Work packages

| WP | Content | Model | Done when |
| --- | --- | --- | --- |
| **S1** ✅ | **Done on macOS 2026-12-10 (branch `claude/onedrive-s1-8285f6`); Windows CI not yet run.** **Linked-store test fixture and path fixes (F1–F3, F11).** A pytest fixture builds a store whose `profiles/` and `outputs/` are links into a separate folder (symlinks; junctions on Windows CI). Run the store, Library, review, render, revision and claim tests against it. Fix every comparison so both sides are resolved, and derive the owner from the store, not a folder name. | Sonnet | The linked-store tests pass on macOS and the Windows CI job. A source scan test forbids `resolve().is_relative_to(<unresolved>)`. |
| **S2** ✅ | **Done on macOS 2026-12-10 (branch `claude/onedrive-s2-e56702`).** **Conflict copies (F4).** One `is_sync_conflict(name)` helper that recognises Syncthing and OneDrive patterns (stem plus `-<machine name>` suffix of a known file). Listings skip conflict copies. The Library, Desk and workspace show "Sync conflict" with both versions and a choose-one action that keeps the other as a backup. `paid_calls.jsonl` conflict copies are read and merged without double-counting. | Sonnet | Tests for each conflict file kind. A UI test for the banner and the choice. |
| **S3** ✅ | **Done on macOS 2026-12-11 (branch `claude/onedrive-s345-405a25`). `services/safe_files.py`: atomic writes (temp `.cvt-<8 hex>.tmp` + fsync + `os.replace`) for manifests, `content.json`, the stage file, suggestions, provenance and rendered documents; revision and answers-only staging in `<store>/cache/staging/` moved into place whole (copy + verify + rename across volumes); orphans older than a day cleaned at server start; profile backups in `<store>/.backups/<profile_id>/` (newest 20), old ones beside the profile still read by undo.** **Safe writes (F5, F9).** Atomic writes for `content.json`, manifests and the stage file. Render staging moves to a machine-local folder and is moved into place when complete. Orphaned staging is cleaned. Profile backups go to the local `.backups/<profile_id>/`, keeping the last 20. | Sonnet | Crash-simulation tests show no partial file in the synced folder. |
| **S4** ✅ | **Done on macOS 2026-12-11 (branch `claude/onedrive-s345-405a25`). `services/manifest_paths.py`: new manifests store artifact names relative to the application folder; readers take the basename with `PureWindowsPath` or `PurePosixPath` (health, revisions, review incl. the quality fingerprint, cover-letter draft). Provenance records `app_version` (git commit); a renderer-only difference from another or an unrecorded version is `advisory` ("Rendered by another app version"), not stale; outside a git checkout the old rule applies.** **Portable manifests (F6, F7).** New manifests store paths relative to the application folder. Readers accept old absolute paths from either OS (`PureWindowsPath` / `PurePosixPath` basenames). A rendering-dependency mismatch caused only by a different code revision is shown as advisory ("rendered by another version"), not as stale. | Sonnet | Cross-OS manifest tests in both directions. |
| **S5** ✅ | **Done on macOS 2026-12-11 (branch `claude/onedrive-s345-405a25`). `services/change_guard.py` (content hashes; 409 `changed_elsewhere`) on the stage, claim accept/reject and the profile; profile edits and answer sheets keep their checks with the same message. The web client sends the hashes it loaded and shows the message with Reload. `services/device_heartbeat.py`: the device file carries `app_version`, `last_active` and an opaque `rendering` token; `GET {p}/devices` feeds the status line; the doctor lists both devices' versions and uses S2's conflict rule.** **Change detection across machines (F8).** Loading an application or profile records a content hash. Every save checks it and refuses with "Changed on another device. Reload to see the newer version" if it differs. Each machine writes a small `outputs/.cvtailor-devices/<device>.json` heartbeat (app version, last active, no paths). The status line warns when the other device runs a different version or is mid-render. | Sonnet | Tests for each save path. The heartbeat holds no personal data or paths. |
| **S6** ✅ | **Done on macOS 2026-12-10 (branch `claude/onedrive-s6-d3ad5b`); Windows run of the doctor and `.ps1` not yet done. Job ids and document-name parts are capped so the deepest path stays within 200 characters of the store (about 240 with a typical OneDrive base; profile ids of up to 16 characters assumed).** **Setup and doctor (F10).** `cvtailor store doctor` (read-only): checks the links, that the OneDrive folders are kept on the device (not online-only), conflict copies, Windows path lengths and long-path support, the TeX toolchain, and both devices' versions. `scripts/link_onedrive_store.sh` and `.ps1` create or repair the layout idempotently and back up anything they replace. New job ids are capped so the deepest path stays under 240 characters. **Tightened 2026-12-11 (branch `claude/onedrive-s345-405a25`): 150 characters relative to the store for new applications (`MAX_STORE_RELATIVE_PATH`), with short document names inside render revisions (readable names recorded in `display_names` and used for downloads and `Revisions/` copies, which are capped at 73 characters); the doctor warns on Windows about any PDF/DOCX/TXT over 218 characters, naming the application. New job ids keep about 22 characters of company and role.** | Sonnet | Doctor tests with synthetic layouts. The scripts are dry-run by default. |
| **S7** | **Docs and decision.** ADR 0034 records OneDrive as the sync method, the link layout and the rules (one device edits an application at a time; keep both devices on the same version). New user section in [HOW_TO_GENERATE](HOW_TO_GENERATE.md) and [MAC_SETUP](MAC_SETUP.md); Windows setup steps; [PRIVATE_STORE_SYNC.md](PRIVATE_STORE_SYNC.md) marked as superseded for the real store. | Haiku draft, Opus review | Links and commands checked against the code. |
| **S8** | **Real two-device check.** On the Mac: the doctor, the full suite and the Library against the real store (read-only). On Windows (the owner, or a Claude session on that PC): pull the same commit, run the doctor, open the Library, re-render one application (free), and confirm the new revision appears on the Mac. Then a deliberate conflict on a disposable copy of an application. | Owner plus orchestrator | Both devices show the same Library and revisions. The conflict is shown and resolved without loss. |

S1 comes first, because its fixture is the test bed for S2–S5. S2, S3 and S4 can then run in parallel (they touch different files). S5 follows S3. S6 and S7 can run alongside S2–S5. S8 is last.

## Owner decisions (2026-12-10)

1. **Windows layout:** not yet known. S6's doctor reports it when run on the Windows PC.
2. **The `applications/` archive:** stays a plain archive. The app does not list it.
3. **Windows check (S8):** the doctor and checklist are run on the Windows PC by the owner or a Claude session there.
4. **Workflow:** WP sessions commit and push their own branches. The orchestrator reviews and merges into `refactor/architecture-v2` and reports each merge. Nothing goes to `master`.

## Rules while this is in progress

- Finish syncing before editing the same application or profile on the other device.
- Keep both devices on the same commit of `refactor/architecture-v2`.
- Keep the CV Tailor OneDrive folder set to "Always keep on this device" on both devices.
