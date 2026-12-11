"""The revision chain, and a human-friendly ``Revisions`` folder beside an application's documents.

**The chain (ADR 0032).** An application has one list of versions: the original draft and every
saved revision, whatever its kind (``claim`` for a suggested addition used in the CV, ``render``
for an edit and re-render, ``restore`` for a restored copy). Each revision records the version it
was built from (``parent``: a revision id, or ``None`` for the original draft). By default a new
revision is built on the newest version, so it carries every earlier change. It can also be built
on any older version, which forks the history into a tree. The newest version by creation time is
the "latest". Records written before the chain existed have no ``parent``; it is derived when they
are read (see :func:`_parent_of`) and their files are never rewritten.

Every saved revision lives deep inside ``<application>/source/``, which is the audit trail the API
serves from. This module also **copies** its user-facing files (PDF, Word, text) into
``<application>/Revisions/``, flat, named after the application's own files so they sort in order::

    2026_CV_alex_sample_analytical_engineer_rev01_with-S1.pdf
    2026_CV_alex_sample_analytical_engineer_rev02_edited.pdf

The number is the revision's place in creation order (oldest is ``rev01``), which is also the
chain order. The internal copies are never touched. Copies are only ever added: an existing file
is never overwritten and nothing is deleted, so :func:`sync_revision_files` can run at any time.
``Revisions/`` is a folder, so the file-only listings of an application's artifacts, its health
checks and its mirror do not see it.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from services.application_review import application_folder
from services.manifest_paths import artifact_name
from services.safe_files import copy_file, publish_folder, staging, write_json
from services.sync_conflicts import is_sync_conflict, sibling_names

logger = logging.getLogger(__name__)

FOLDER_NAME = "Revisions"
DOCUMENT_SUFFIXES = (".pdf", ".docx", ".txt")
#: ``base_revision`` value that names the original draft (``None`` means "the newest version").
ORIGINAL = "original"
_KINDS = ("claim", "render", "restore")
#: Claim revisions hold ``cv.pdf``, ``cv.docx`` and ``cv.txt``; the Word and text files are
#: the autofill-friendly "upload" versions, so they take the originals' ``_upload`` names.
_CLAIM_FILES = (("cv.pdf", ".pdf", ""), ("cv.docx", ".docx", "_upload"), ("cv.txt", ".txt", "_upload"))


def _parent_of(row: dict, earlier: list[dict], known: set[str]) -> str | None:
    """The id of the version ``row`` was built on, or ``None`` for the original draft.

    New records say so in ``parent``. A record from before the chain existed does not, so it is
    read from what that record already holds: a render revision names its ``base_revision``, and a
    claim revision was always built on the newest earlier claim revision. An id that no longer
    exists reads as the original draft.
    """
    if "parent" in row:
        parent = row["parent"]
    elif row["store"] == "render":
        parent = row.get("base_revision")
    else:
        parent = next((r["id"] for r in reversed(earlier) if r["store"] == "claim"), None)
    return parent if isinstance(parent, str) and parent in known else None


def _summary_of(row: dict, numbers: dict) -> str:
    saved = row.get("summary")
    if isinstance(saved, str) and saved.strip():
        return saved.strip()
    if row["kind"] == "claim":
        return f"Added suggested addition S{row['claim']} to the CV"
    if row["kind"] == "restore":
        source = numbers.get(row.get("restored_from"))
        return f"Restored version {source}" if source else "Restored the original draft"
    return "Edited and re-rendered"


def _timeline(config, profile_id, job_id) -> list[dict]:
    """Every revision, oldest first, with its number, label, parent and summary.

    ``store`` is the folder a revision is kept in (``claim`` is ``source/cv_revisions``, ``render``
    is ``source/render_revisions``); ``kind`` is what it is. Numbers follow creation order, which is
    the order of the ids (a fixed-width nanosecond timestamp comes first).
    """
    from services.application_render import list_render_revisions
    from services.claim_cv_revision import list_claim_cv_revisions

    rows = [{**row, "store": "claim", "kind": "claim"} for row in list_claim_cv_revisions(config, profile_id, job_id)]
    for row in list_render_revisions(config, profile_id, job_id):
        rows.append({**row, "store": "render", "kind": "restore" if row.get("kind") == "restore" else "render"})
    rows.sort(key=lambda row: row["id"])
    known = {row["id"] for row in rows}
    numbers = {row["id"]: number for number, row in enumerate(rows, start=1)}
    for number, row in enumerate(rows, start=1):
        row["number"] = number
        row["parent"] = _parent_of(row, rows[:number - 1], known)
        row["parent_number"] = numbers.get(row["parent"])
        row["label"] = {"claim": f"with-S{row.get('claim')}", "restore": "restored"}.get(row["kind"], "edited")
        row["summary"] = _summary_of(row, numbers)
    return rows


def resolve_base(config, profile_id, job_id, base_revision: str | None) -> dict | None:
    """The version a new revision is built on: its timeline row, or ``None`` for the original draft.

    ``None`` means the newest version (the original draft while there are no revisions),
    ``"original"`` the original draft, and a revision id that version. Anything else is refused.
    """
    rows = _timeline(config, profile_id, job_id)
    if base_revision in (None, ""):
        return rows[-1] if rows else None
    if base_revision == ORIGINAL:
        return None
    row = next((r for r in rows if r["id"] == base_revision), None)
    if row is None:
        raise ValueError("The base revision is unavailable.")
    return row


def base_folder(folder: Path, row: dict | None) -> Path:
    """The folder whose ``source/content.json`` a version was rendered from."""
    return folder if row is None else _revision_dir(folder, row)


def _revision_dir(folder: Path, row: dict) -> Path:
    return folder / "source" / ("cv_revisions" if row["store"] == "claim" else "render_revisions") / row["id"]


def _original_stem(folder: Path) -> str:
    """The stem of the application's own CV PDF, e.g. ``2026_CV_alex_sample_analytical_engineer``."""
    try:
        recorded = json.loads((folder / "source" / "generation_result.json").read_text(encoding="utf-8-sig"))
        name = artifact_name(recorded.get("cv_path")) or ""
    except (OSError, ValueError, AttributeError):
        name = ""
    if name.lower().endswith(".pdf") and (folder / name).is_file():
        return Path(name).stem
    names = sibling_names(folder)
    pdfs = [p for p in folder.glob("*.pdf")
            if p.is_file() and not p.is_symlink() and "cover_letter" not in p.name.lower()
            and not is_sync_conflict(p.name, names)]
    # A saved layout preview sits beside the original with a longer name, so the shortest is the CV.
    return min(pdfs, key=lambda p: (len(p.name), p.name)).stem if pdfs else "CV"


def _files(folder: Path, row: dict) -> list[tuple[Path, str]]:
    """``(source file, name before the revision tag)`` for each document a revision holds."""
    source = _revision_dir(folder, row)
    out = []
    if row["store"] == "claim":
        stem = _original_stem(folder)
        for name, suffix, tag in _CLAIM_FILES:
            out.append((source / name, f"{stem}{tag}{suffix}"))
    else:
        shown = row.get("display_names") if isinstance(row.get("display_names"), dict) else {}
        for name in row.get("artifacts") or ():
            if isinstance(name, str) and Path(name).name == name and name.lower().endswith(DOCUMENT_SUFFIXES):
                display = shown.get(name)
                valid = isinstance(display, str) and Path(display).name == display and \
                    Path(display).suffix.lower() == Path(name).suffix.lower()
                out.append((source / name, display if valid else name))
    return [(path, name) for path, name in out if path.is_file() and not path.is_symlink()]


def revision_file_names(folder: Path, row: dict) -> list[str]:
    """The names a revision's copies have in ``Revisions/``.

    New copies are capped at ``REVISION_COPY_MAX`` characters by shortening the document's stem
    (F10); a copy that already exists under its full name keeps it, so nothing is copied twice.
    """
    from services.application_store import REVISION_COPY_MAX

    tag = f"_rev{row['number']:02d}_{row['label']}"
    names = []
    for _, name in _files(folder, row):
        stem, suffix = Path(name).stem, Path(name).suffix
        full = f"{stem}{tag}{suffix}"
        if len(full) > REVISION_COPY_MAX and not (folder / FOLDER_NAME / full).exists():
            room = max(1, REVISION_COPY_MAX - len(tag) - len(suffix))
            full = f"{stem[:room].rstrip('_')}{tag}{suffix}"
        names.append(full)
    return names


def _publish(folder: Path, row: dict) -> list[str]:
    target = folder / FOLDER_NAME
    if target.is_symlink() or (target.exists() and not target.is_dir()):
        raise OSError("The Revisions folder is not a normal folder.")
    names = revision_file_names(folder, row)
    for (source, _), name in zip(_files(folder, row), names):
        destination = target / name
        if destination.exists() or destination.is_symlink():
            continue  # never overwrite
        target.mkdir(exist_ok=True)
        copy_file(source, destination)
    return names


def publish_revision(config, profile_id, job_id, revision_id: str) -> list[str]:
    """Copy one saved revision's documents into ``Revisions/``; returns their names there."""
    folder = application_folder(config, profile_id, job_id)
    row = next((r for r in _timeline(config, profile_id, job_id) if r["id"] == revision_id), None)
    return _publish(folder, row) if row else []


def publish_revision_quietly(config, profile_id, job_id, revision_id: str) -> None:
    """Like :func:`publish_revision`, for use right after a save: a copy that fails must not undo it."""
    try:
        publish_revision(config, profile_id, job_id, revision_id)
    except (OSError, ValueError) as error:
        logger.warning("Could not copy revision %s into %s: %s", revision_id, FOLDER_NAME, error)


def sync_revision_files(config, profile_id, job_id) -> int:
    """Add the copies that are missing for revisions that already exist; returns how many files were added."""
    folder = application_folder(config, profile_id, job_id)
    added = 0
    try:
        for row in _timeline(config, profile_id, job_id):
            before = set(revision_file_names(folder, row))
            existing = {n for n in before if (folder / FOLDER_NAME / n).exists()}
            _publish(folder, row)
            added += len(before - existing)
    except OSError as error:
        logger.warning("Could not sync the %s folder: %s", FOLDER_NAME, error)
    return added


def list_revisions(config, profile_id, job_id) -> list[dict]:
    """All revisions, newest first, as the workspace shows them. Backfills missing copies first.

    Each row says which version it was built on (``parent`` is that revision's id, ``parent_number``
    its number; both ``None`` for the original draft). Only a read: no record is rewritten.
    """
    sync_revision_files(config, profile_id, job_id)
    folder = application_folder(config, profile_id, job_id)
    rows = []
    for row in reversed(_timeline(config, profile_id, job_id)):
        saved = datetime.fromtimestamp(int(row["id"][:19]) / 1e9, tz=timezone.utc)
        rows.append({
            "id": row["id"], "kind": row["kind"], "number": row["number"], "label": row["label"],
            "claim": row.get("claim") if row["store"] == "claim" else None,
            "pages": row.get("pages" if row["store"] == "claim" else "cv_pages"),
            "parent": row["parent"], "parent_number": row["parent_number"], "summary": row["summary"],
            "layout_preset": row.get("layout_preset"),
            "saved_at": saved.isoformat(),
            "files": [n for n in revision_file_names(folder, row) if (folder / FOLDER_NAME / n).is_file()],
        })
    return rows


def read_revision_content(config, profile_id, job_id, revision_id: str) -> dict:
    """The saved ``content.json`` and profile snapshot a revision was rendered from."""
    folder = application_folder(config, profile_id, job_id)
    row = next((r for r in _timeline(config, profile_id, job_id) if r["id"] == revision_id), None)
    if row is None:
        raise ValueError("The revision could not be found.")
    base = _revision_dir(folder, row) / "source"
    out = {}
    for key, name in (("content", "content.json"), ("snapshot", "profile_snapshot.json")):
        path = base / name
        if path.resolve() != path or not path.is_file():
            raise ValueError("The revision's saved text could not be found.")
        out[key] = json.loads(path.read_text(encoding="utf-8-sig"))
    return out


# --- restore: a new revision that copies an older one ------------------------------------------


def restore_revision(config, profile_id, job_id, version: str) -> dict:
    """Save a new revision that is a copy of ``version`` (a revision id, or ``"original"``).

    Never destructive: the copied version, the original draft and every other revision stay as they
    are, and the copy becomes the latest version. It is built on the version it copies. A revision's
    documents are copied byte for byte; the original draft is re-rendered from its saved text
    (free, no model call). Returns the new revision's record.
    """
    from services.application_render import _source_id, _revision_root, save_render_revision

    if version == ORIGINAL:
        return save_render_revision(
            config, profile_id, job_id, base_revision=ORIGINAL,
            _kind="restore", _summary="Restored the original draft")
    folder = application_folder(config, profile_id, job_id)
    rows = _timeline(config, profile_id, job_id)
    row = next((r for r in rows if r["id"] == version), None)
    if row is None:
        raise ValueError("The version to restore could not be found.")
    source = _revision_dir(folder, row)
    saved = read_revision_content(config, profile_id, job_id, version)
    files = _files(folder, row)
    if not files:
        raise ValueError("That version has no saved documents to restore.")
    root = _revision_root(folder)
    root.mkdir(parents=True, exist_ok=True)
    revision = f"{time.time_ns()}-{uuid4().hex[:10]}"
    from services.application_render import revision_file_name

    # F10: short names inside the revision folder; the readable names are recorded for the copies.
    display_names, used = {}, set()
    for _, name in files:
        short = revision_file_name(name)
        short = short if short not in used else name
        used.add(short)
        display_names[short] = name
    names = sorted(display_names)
    with staging(config.store.root, "restore") as scratch:
        stage = Path(scratch) / "revision"
        (stage / "source").mkdir(parents=True)
        for short, name in display_names.items():
            source_path = next(p for p, n in files if n == name)
            shutil.copy2(source_path, stage / short)
        for name in ("content.json", "profile_snapshot.json"):
            shutil.copy2(source / "source" / name, stage / "source" / name)
        record = {
            "id": revision, "kind": "restore", "restored_from": version, "parent": version,
            "base_revision": version, "source_id": _source_id(saved["content"], saved["snapshot"]),
            "layout_preset": row.get("layout_preset") or "auto",
            "cv_pages": row.get("cv_pages", row.get("pages")),
            "cover_letter_pages": row.get("cover_letter_pages"),
            "cover_letter_words": row.get("cover_letter_words"),
            "warnings": [w for w in row.get("warnings") or () if isinstance(w, str)],
            "artifacts": names, "summary": f"Restored version {row['number']}",
            "display_names": {k: v for k, v in display_names.items() if k != v},
        }
        write_json(stage / "revision.json", record, ensure_ascii=True)
        publish_folder(stage, root / revision)
    publish_revision_quietly(config, profile_id, job_id, revision)
    return record


# --- open the Revisions folder in the file manager --------------------------------------------


def _launch_file_manager(folder: Path) -> None:
    """Show ``folder`` in Finder, Explorer or the desktop's file manager. Never blocks."""
    if sys.platform == "win32":
        os.startfile(str(folder))  # type: ignore[attr-defined]  # noqa: S606 - a folder this module resolved
    else:
        command = "open" if sys.platform == "darwin" else "xdg-open"
        subprocess.Popen([command, str(folder)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,  # noqa: S603
                         stderr=subprocess.DEVNULL, start_new_session=True)


def open_revisions_folder(config, profile_id, job_id) -> str:
    """Open this application's ``Revisions`` folder in the computer's file manager.

    Local only: the folder is the one this module resolves, never a path from the caller, and the
    API refuses requests that do not come from this machine. Copies any missing revision into the
    folder first. Raises ``ValueError`` (a sentence for the person) when there is nothing to open or
    the file manager cannot be started. Returns the folder's name.
    """
    sync_revision_files(config, profile_id, job_id)
    folder = application_folder(config, profile_id, job_id) / FOLDER_NAME
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError("This application has no Revisions folder yet. Save a revision first.")
    try:
        _launch_file_manager(folder)
    except (OSError, AttributeError) as error:
        logger.warning("Could not open %s: %s", folder, error)
        raise ValueError("The Revisions folder could not be opened on this computer.") from error
    return FOLDER_NAME
