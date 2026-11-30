"""A human-friendly ``Revisions`` folder beside an application's own documents.

Every saved revision (a claim CV revision or a render revision) lives deep inside
``<application>/source/``, which is the audit trail the API serves from. This module also
**copies** its user-facing files (PDF, Word, text) into ``<application>/Revisions/``, flat,
named after the application's own files so they sort in order::

    2026_CV_alex_sample_analytical_engineer_rev01_with-S1.pdf
    2026_CV_alex_sample_analytical_engineer_rev02_edited.pdf

The number is the revision's place in time across both kinds (oldest is ``rev01``). The
internal copies are never touched. Copies are only ever added: an existing file is never
overwritten and nothing is deleted, so :func:`sync_revision_files` can run at any time.
``Revisions/`` is a folder, so the file-only listings of an application's artifacts, its
health checks and its mirror do not see it.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path

from services.application_review import application_folder

logger = logging.getLogger(__name__)

FOLDER_NAME = "Revisions"
DOCUMENT_SUFFIXES = (".pdf", ".docx", ".txt")
#: Claim revisions hold ``cv.pdf``, ``cv.docx`` and ``cv.txt``; the Word and text files are
#: the autofill-friendly "upload" versions, so they take the originals' ``_upload`` names.
_CLAIM_FILES = (("cv.pdf", ".pdf", ""), ("cv.docx", ".docx", "_upload"), ("cv.txt", ".txt", "_upload"))


def _timeline(config, profile_id, job_id) -> list[dict]:
    """Every revision of both kinds, oldest first, with its number and label."""
    from services.application_render import list_render_revisions
    from services.claim_cv_revision import list_claim_cv_revisions

    rows = [{**row, "kind": "claim"} for row in list_claim_cv_revisions(config, profile_id, job_id)]
    rows += [{**row, "kind": "render"} for row in list_render_revisions(config, profile_id, job_id)]
    rows.sort(key=lambda row: row["id"])  # ids start with a fixed-width nanosecond timestamp
    for number, row in enumerate(rows, start=1):
        row["number"] = number
        row["label"] = f"with-S{row['claim']}" if row["kind"] == "claim" else "edited"
    return rows


def _revision_dir(folder: Path, row: dict) -> Path:
    return folder / "source" / ("cv_revisions" if row["kind"] == "claim" else "render_revisions") / row["id"]


def _original_stem(folder: Path) -> str:
    """The stem of the application's own CV PDF, e.g. ``2026_CV_alex_sample_analytical_engineer``."""
    try:
        recorded = json.loads((folder / "source" / "generation_result.json").read_text(encoding="utf-8-sig"))
        name = Path(str(recorded.get("cv_path") or "")).name
    except (OSError, ValueError, AttributeError):
        name = ""
    if name.lower().endswith(".pdf") and (folder / name).is_file():
        return Path(name).stem
    pdfs = [p for p in folder.glob("*.pdf")
            if p.is_file() and not p.is_symlink() and "cover_letter" not in p.name.lower()
            and ".sync-conflict-" not in p.name.lower()]
    # A saved layout preview sits beside the original with a longer name, so the shortest is the CV.
    return min(pdfs, key=lambda p: (len(p.name), p.name)).stem if pdfs else "CV"


def _files(folder: Path, row: dict) -> list[tuple[Path, str]]:
    """``(source file, name before the revision tag)`` for each document a revision holds."""
    source = _revision_dir(folder, row)
    out = []
    if row["kind"] == "claim":
        stem = _original_stem(folder)
        for name, suffix, tag in _CLAIM_FILES:
            out.append((source / name, f"{stem}{tag}{suffix}"))
    else:
        for name in row.get("artifacts") or ():
            if isinstance(name, str) and Path(name).name == name and name.lower().endswith(DOCUMENT_SUFFIXES):
                out.append((source / name, name))
    return [(path, name) for path, name in out if path.is_file() and not path.is_symlink()]


def revision_file_names(folder: Path, row: dict) -> list[str]:
    """The names a revision's copies have in ``Revisions/``."""
    tag = f"_rev{row['number']:02d}_{row['label']}"
    return [f"{Path(name).stem}{tag}{Path(name).suffix}" for _, name in _files(folder, row)]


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
        scratch = target / f".{name}.part"
        shutil.copy2(source, scratch)
        os.replace(scratch, destination)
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
    """All revisions, newest first, as the workspace shows them. Backfills missing copies first."""
    sync_revision_files(config, profile_id, job_id)
    folder = application_folder(config, profile_id, job_id)
    rows = []
    for row in reversed(_timeline(config, profile_id, job_id)):
        saved = datetime.fromtimestamp(int(row["id"][:19]) / 1e9, tz=timezone.utc)
        rows.append({
            "id": row["id"], "kind": row["kind"], "number": row["number"], "label": row["label"],
            "claim": row.get("claim") if row["kind"] == "claim" else None,
            "pages": row.get("pages" if row["kind"] == "claim" else "cv_pages"),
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
