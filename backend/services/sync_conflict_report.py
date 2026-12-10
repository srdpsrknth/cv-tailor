"""Report and resolve sync conflict copies in an application or a profile (F4, ONEDRIVE_SYNC_PLAN S2).

:mod:`services.sync_conflicts` recognises the names. This module says which conflicts the
candidate must settle, and settles one: the chosen version stays under the file's own name and
the other is moved into a ``conflicts/`` folder beside it. Nothing is deleted.

Where it looks:

* an application: its documents (``*.pdf``, ``*.docx``, ``*.txt``), ``source/`` (content,
  run record, stage, ...) and ``source/portal_answers/`` (answer sheets, listed only when present);
* a profile: ``profiles/<id>/`` (``profile.yaml`` and its sidecars).

``source/paid_calls.jsonl`` copies are not reported: the spend summary reads and merges them
(:func:`services.paid_call_log.read_paid_calls`), so no spend is lost and nothing needs choosing.
"""
from __future__ import annotations

import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from services.sync_conflicts import BACKUP_FOLDER, Conflict, find_conflicts, list_files, modified_at

DOCUMENT_SUFFIXES = (".pdf", ".docx", ".txt")
_MERGED = frozenset({"paid_calls.jsonl"})
_ANSWERS = "source/portal_answers"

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


class ConflictChanged(ValueError):
    """One of the two versions changed after the candidate saw them."""


class ConflictInvalid(ValueError):
    """The version the candidate chose cannot be read, so it would break the application or profile."""


def _label(relative_dir: str, original: str, documents: bool) -> str:
    if relative_dir == _ANSWERS:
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


def _newer(file_modified: Optional[str], copy_modified: Optional[str]) -> Optional[str]:
    if file_modified is None or copy_modified is None:
        return "copy" if file_modified is None and copy_modified else None
    if file_modified == copy_modified:
        return None
    return "file" if file_modified > copy_modified else "copy"


def _row(base: Path, relative_dir: str, documents: bool, conflict: Conflict) -> dict:
    folder = base / relative_dir if relative_dir else base
    file_modified = modified_at(folder / conflict.original)
    copy_modified = modified_at(folder / conflict.copy)
    return {
        "file": _join(relative_dir, conflict.original),
        "copy_file": _join(relative_dir, conflict.copy),
        "label": _label(relative_dir, conflict.original, documents),
        "device": conflict.device,
        "file_modified": file_modified,
        "copy_modified": copy_modified,
        "newer": _newer(file_modified, copy_modified),
    }


def _rows(base: Path, relative_dir: str, documents: bool, listing: Optional[dict]) -> List[dict]:
    folder = base / relative_dir if relative_dir else base
    return [_row(base, relative_dir, documents, c) for c in find_conflicts(folder, listing=listing)
            if _relevant(documents, c)]


def application_conflicts(folder: Path, *, listing: Optional[dict] = None) -> List[dict]:
    """Every conflict the candidate must settle in one application folder.

    ``listing`` reuses a listing of the application folder (:func:`services.sync_conflicts.list_files`).
    ``source/`` is listed once more, and ``source/portal_answers/`` only when it exists.
    """
    base = Path(folder)
    top = list_files(base) if listing is None else listing
    if top is None:
        return []
    rows = _rows(base, "", True, top)
    source = list_files(base / "source") if "source" in top and not (base / "source").is_symlink() else None
    if source:
        rows.extend(_rows(base, "source", False, source))
        if "portal_answers" in source and not (base / _ANSWERS).is_symlink():
            rows.extend(_rows(base, _ANSWERS, False, None))
    return rows


def profile_conflicts(profile_folder: Path) -> List[dict]:
    """Every conflict the candidate must settle in one profile folder."""
    return _rows(Path(profile_folder), "", False, None) if Path(profile_folder).is_dir() else []


def _backup_name(backup: Path, name: str, now: datetime) -> Path:
    stamp = now.strftime("%Y%m%dT%H%M%SZ")
    candidate = backup / f"{stamp}-{name}"
    counter = 1
    while candidate.exists() or candidate.is_symlink():
        candidate = backup / f"{stamp}-{counter}-{name}"
        counter += 1
    return candidate


def _check_readable(path: Path, original_name: str) -> None:
    """Refuse a chosen version that would leave the application or profile unreadable."""
    try:
        if original_name == "profile.yaml":
            import yaml

            from models.profile import Profile

            Profile.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")) or {})
        elif original_name.endswith(".json"):
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            if not isinstance(data, dict):
                raise ValueError("not a JSON object")
    except Exception as error:  # noqa: BLE001 -- any parse or validation failure refuses the choice
        raise ConflictInvalid(
            f"The other device's version of {original_name} cannot be read ({type(error).__name__}), "
            "so it was not kept. Keep this version instead, or repair that file first. Nothing was moved."
        ) from None


def _resolve(base: Path, rows: List[dict], file: str, copy_file: str, keep: str, now: Optional[datetime],
             seen: Optional[dict], reread) -> dict:
    if keep not in CHOICES:
        raise ValueError("Choose which version to keep: the file or the conflict copy.")
    by_pair = {(row["file"], row["copy_file"]): row for row in rows}
    row = by_pair.get((file, copy_file))
    if row is None:
        raise ConflictNotFound("That sync conflict is no longer there. Reload to see the current files.")
    if seen is not None and (seen.get("file_modified") != row["file_modified"]
                             or seen.get("copy_modified") != row["copy_modified"]):
        raise ConflictChanged("One of the two versions changed since you looked. Reload to see both again.")
    relative_dir = file.rpartition("/")[0]
    folder = Path(base) / relative_dir if relative_dir else Path(base)
    original = folder / file.rpartition("/")[2]
    copy = folder / copy_file.rpartition("/")[2]
    if keep == "copy":
        _check_readable(copy, original.name)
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
        "conflicts": reread(),
    }


def resolve_application_conflict(folder: Path, file: str, copy_file: str, keep: str, *,
                                 now: Optional[datetime] = None, seen: Optional[dict] = None) -> dict:
    """Keep one version of a conflicted application file; move the other into ``conflicts/``.

    ``keep`` is ``"file"`` (the version under the file's own name) or ``"copy"`` (the conflict
    copy, which then takes the file's name). ``seen`` holds the ``file_modified`` and
    ``copy_modified`` the candidate was shown; a change since raises :class:`ConflictChanged`.
    A chosen copy of a JSON file must parse. Returns what was kept, where the other version went
    (relative to the application) and the conflicts that remain.
    """
    rows = application_conflicts(folder)
    return _resolve(folder, rows, file, copy_file, keep, now, seen, lambda: application_conflicts(folder))


def resolve_profile_conflict(profile_folder: Path, file: str, copy_file: str, keep: str, *,
                             now: Optional[datetime] = None, seen: Optional[dict] = None) -> dict:
    """:func:`resolve_application_conflict` for a profile folder. A chosen ``profile.yaml`` must validate."""
    rows = profile_conflicts(profile_folder)
    return _resolve(profile_folder, rows, file, copy_file, keep, now, seen,
                    lambda: profile_conflicts(profile_folder))
