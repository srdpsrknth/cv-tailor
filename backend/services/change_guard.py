"""Refuse a save when the file changed on another device since it was loaded (F8, ONEDRIVE_SYNC_PLAN S5).

Loading an application's editable content, a profile, the stage file or an answer sheet returns a
short content hash (:func:`version_of`). Every save path passes the hash it loaded back as
``expected``; :func:`require` raises :class:`ChangedElsewhere` (an HTTP 409) when the file on disk is
no longer that version, so the last writer never silently wins. A missing ``expected`` keeps the
old behaviour (CLI and older clients).
"""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Iterable, Optional

MESSAGE = "Changed on another device. Reload to see the newer version."
#: ``version_of`` a file that does not exist.
MISSING = "missing"


class ChangedElsewhere(ValueError):
    """The file changed since it was loaded (on another device, or in another window)."""

    def __init__(self, message: str = MESSAGE):
        super().__init__(message)


def version_of(*paths) -> str:
    """A short hash of one or more files' bytes (``missing`` for an absent file), in order."""
    if len(paths) == 1:
        return _one(Path(paths[0]))
    digest = hashlib.sha256()
    for path in paths:
        digest.update(_one(Path(path)).encode("ascii") + b"\0")
    return digest.hexdigest()[:16]


def _one(path: Path) -> str:
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return MISSING
    except OSError:
        return "unreadable"
    return hashlib.sha256(data).hexdigest()[:16]


def require(expected: Optional[str], *paths) -> None:
    """Raise :class:`ChangedElsewhere` when ``expected`` is given and the files' version differs."""
    if expected is None or expected == "":
        return
    if version_of(*paths) != expected:
        raise ChangedElsewhere()


def application_files(folder) -> Iterable[Path]:
    """The files an application's edits change: its text, suggestions and saved revisions list."""
    source = Path(folder) / "source"
    return (source / "content.json", source / "suggested_claims.json")


def application_version(folder) -> str:
    return version_of(*application_files(folder))
