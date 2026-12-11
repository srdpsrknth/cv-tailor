"""The stage the candidate gives a saved application: in progress, sent, or not sending.

The stage is the candidate's own note, kept in the application's folder as
``source/application_stage.json``. It changes nothing about the documents, so it never makes
an application stale. An application with no file is ``in_progress``.

The Desk lists only ``in_progress`` applications under "Needs you"; of those, ones created
more than :data:`OLD_AFTER_DAYS` days ago are grouped as "Older" (see :func:`is_old`).
"""
from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

STAGES = ("in_progress", "sent", "not_sending")
DEFAULT_STAGE = "in_progress"
FILENAME = "application_stage.json"
#: An in-progress application created longer ago than this is shown under "Older" on the Desk.
OLD_AFTER_DAYS = 30

#: Fixed tests and demos use this to keep a synthetic store from ageing; the app never sets it.
AGE_ENV = "CVTAILOR_DESK_OLD_AFTER_DAYS"

_lock = threading.Lock()


def old_after_days() -> int:
    """The age cut-off in days: :data:`OLD_AFTER_DAYS` unless :data:`AGE_ENV` holds a positive whole number."""
    try:
        value = int(os.environ.get(AGE_ENV, ""))
    except ValueError:
        return OLD_AFTER_DAYS
    return value if value > 0 else OLD_AFTER_DAYS


def read_stage(folder) -> dict:
    """``{"stage", "stage_changed_at", "stage_version"}`` for one folder; unreadable means the default.

    ``stage_version`` is the file's content hash (S5): pass it back to :func:`write_stage`.
    """
    from services.change_guard import version_of

    path = Path(folder) / "source" / FILENAME
    return {**_read(path), "stage_version": version_of(path)}


def _read(path: Path) -> dict:
    try:
        if path.is_symlink() or path.stat().st_size > 10_000:
            raise ValueError("unsafe stage file")
        record = json.loads(path.read_text(encoding="utf-8"))
        stage = record.get("stage")
        changed = record.get("stage_changed_at")
    except (OSError, ValueError, AttributeError):
        return {"stage": DEFAULT_STAGE, "stage_changed_at": None}
    return {"stage": stage if stage in STAGES else DEFAULT_STAGE,
            "stage_changed_at": changed if isinstance(changed, str) else None}


def write_stage(folder, stage: str, *, now: Optional[datetime] = None, expected_version: Optional[str] = None) -> dict:
    """Save the stage atomically. Raises ``ValueError`` (a sentence for the user) for an unknown stage.

    ``expected_version`` (``stage_version`` as loaded) refuses the save with
    :class:`services.change_guard.ChangedElsewhere` when the file changed since (S5, F8).
    """
    if stage not in STAGES:
        raise ValueError(f"Stage must be one of: {', '.join(STAGES)}.")
    folder = Path(folder)
    source = folder / "source"
    if not source.is_dir() or source.is_symlink():
        raise ValueError("This application has no saved source folder, so its stage cannot be saved.")
    stamp = (now or datetime.now(timezone.utc)).isoformat(timespec="seconds")
    record = {"version": 1, "stage": stage, "stage_changed_at": stamp}
    path = source / FILENAME
    from services.change_guard import require, version_of
    from services.safe_files import write_text

    with _lock:
        require(expected_version, path)
        write_text(path, json.dumps(record, indent=2) + "\n")
        version = version_of(path)
    return {"stage": stage, "stage_changed_at": stamp, "stage_version": version}


def is_old(created_at: str, *, now: Optional[datetime] = None) -> bool:
    """True when an application was created more than :func:`old_after_days` days ago."""
    try:
        created = datetime.fromisoformat(str(created_at).replace("Z", "+00:00"))
    except ValueError:
        return False
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    return (now or datetime.now(timezone.utc)) - created > timedelta(days=old_after_days())
