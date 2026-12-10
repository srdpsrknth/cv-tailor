"""Report and resolve sync conflict copies in an application or a profile (F4, ONEDRIVE_SYNC_PLAN S2).

:mod:`services.sync_conflicts` recognises the names. This module says which conflicts the
candidate must settle, and settles one: the chosen version stays under the file's own name and
the other is moved into a ``conflicts/`` folder beside it. Nothing is deleted.

Where it looks:

* an application: its documents (``*.pdf``, ``*.docx``, ``*.txt``), ``source/`` (content,
  run record, stage, ...) and ``source/portal_answers/`` (answer sheets);
* a profile: ``profiles/<id>/`` (``profile.yaml`` and its sidecars).

``source/paid_calls.jsonl`` copies are not reported: the spend summary reads and merges them
(:func:`services.paid_call_log.read_paid_calls`), so no spend is lost and nothing needs choosing.
"""
from __future__ import annotations

import os
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from services.sync_conflicts import BACKUP_FOLDER, Conflict, find_conflicts, modified_at

DOCUMENT_SUFFIXES = (".pdf", ".docx", ".txt")
_MERGED = frozenset({"paid_calls.jsonl"})

#: ``(folder relative to the base, documents only)`` for each folder that is checked.
_APPLICATION_FOLDERS = (("", True), ("source", False), ("source/portal_answers", False))
_PROFILE_FOLDERS = (("", False),)

_LABELS = {
    "content.json": "CV and cover letter content",
    "generation_result.json": "Run record",
    "application_stage.json": "Application stage",
    "profile_snapshot.json": "Profile snapshot",
    "job_description.txt": "Job posting",
    "posting_provenance.json": "Posting source",
    "linked_applications.json": "Linked applications",
    "profile.yaml": "Profile",
}

CHOICES = ("file", "copy")


class ConflictNotFound(ValueError):
    """The named conflict copy is not (or no longer) beside the named file."""


def _label(relative_dir: str, original: str, documents: bool) -> str:
    if relative_dir == "source/portal_answers":
        return "Answer sheet"
    if original in _LABELS:
        return _LABELS[original]
    return "Document" if documents else "File"


def _relevant(documents: bool, conflict: Conflict) -> bool:
    if conflict.original in _MERGED:
        return False
    return not documents or conflict.original.lower().endswith(DOCUMENT_SUFFIXES)


def _join(relative_dir: str, name: str) -> str:
    return f"{relative_dir}/{name}" if relative_dir else name


def _row(base: Path, relative_dir: str, documents: bool, conflict: Conflict) -> dict:
    folder = base / relative_dir if relative_dir else base
    return {
        "file": _join(relative_dir, conflict.original),
        "copy_file": _join(relative_dir, conflict.copy),
        "label": _label(relative_dir, conflict.original, documents),
        "device": conflict.device,
        "file_modified": modified_at(folder / conflict.original),
        "copy_modified": modified_at(folder / conflict.copy),
    }


def _report(base: Path, folders) -> List[dict]:
    base = Path(base)
    if not base.is_dir():
        return []
    rows = []
    for relative_dir, documents in folders:
        folder = base / relative_dir if relative_dir else base
        if not folder.is_dir() or folder.is_symlink():
            continue
        rows.extend(_row(base, relative_dir, documents, c) for c in find_conflicts(folder)
                    if _relevant(documents, c))
    return rows


def application_conflicts(folder: Path) -> List[dict]:
    """Every conflict the candidate must settle in one application folder."""
    return _report(folder, _APPLICATION_FOLDERS)


def profile_conflicts(profile_folder: Path) -> List[dict]:
    """Every conflict the candidate must settle in one profile folder."""
    return _report(profile_folder, _PROFILE_FOLDERS)


def _backup_name(backup: Path, name: str, now: datetime) -> Path:
    stamp = now.strftime("%Y%m%dT%H%M%SZ")
    candidate = backup / f"{stamp}-{name}"
    counter = 1
    while candidate.exists() or candidate.is_symlink():
        candidate = backup / f"{stamp}-{counter}-{name}"
        counter += 1
    return candidate


def _resolve(base: Path, folders, file: str, copy_file: str, keep: str, now: Optional[datetime]) -> dict:
    if keep not in CHOICES:
        raise ValueError("Choose which version to keep: the file or the conflict copy.")
    rows = {(row["file"], row["copy_file"]): row for row in _report(base, folders)}
    if (file, copy_file) not in rows:
        raise ConflictNotFound("That sync conflict is no longer there. Reload to see the current files.")
    relative_dir = file.rpartition("/")[0]
    folder = Path(base) / relative_dir if relative_dir else Path(base)
    original = folder / file.rpartition("/")[2]
    copy = folder / copy_file.rpartition("/")[2]
    backup = folder / BACKUP_FOLDER
    if backup.is_symlink() or (backup.exists() and not backup.is_dir()):
        raise ValueError("The conflicts backup folder is not a normal folder, so nothing was moved.")
    backup.mkdir(exist_ok=True)
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)

    if keep == "file":
        kept_aside = _backup_name(backup, copy.name, now)
        os.replace(copy, kept_aside)
    elif original.is_file():
        # Copy the current file aside first, so the file's own name never goes missing:
        # the replace below swaps the chosen copy in with one atomic rename.
        kept_aside = _backup_name(backup, original.name, now)
        temporary = backup / f".{kept_aside.name}.partial"
        shutil.copy2(original, temporary)
        os.replace(temporary, kept_aside)
        os.replace(copy, original)
    else:
        kept_aside = None
        os.replace(copy, original)
    return {
        "kept": file,
        "backup": _join(_join(relative_dir, BACKUP_FOLDER), kept_aside.name) if kept_aside else None,
        "conflicts": _report(base, folders),
    }


def resolve_application_conflict(folder: Path, file: str, copy_file: str, keep: str,
                                 *, now: Optional[datetime] = None) -> dict:
    """Keep one version of a conflicted application file; move the other into ``conflicts/``.

    ``keep`` is ``"file"`` (the version under the file's own name) or ``"copy"`` (the conflict
    copy, which then takes the file's name). Returns what was kept, where the other version went
    (relative to the application) and the conflicts that remain.
    """
    return _resolve(folder, _APPLICATION_FOLDERS, file, copy_file, keep, now)


def resolve_profile_conflict(profile_folder: Path, file: str, copy_file: str, keep: str,
                             *, now: Optional[datetime] = None) -> dict:
    """:func:`resolve_application_conflict` for a profile folder."""
    return _resolve(profile_folder, _PROFILE_FOLDERS, file, copy_file, keep, now)
