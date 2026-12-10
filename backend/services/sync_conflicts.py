"""Recognise the conflict copies a file-sync tool leaves beside a file (F4, ONEDRIVE_SYNC_PLAN S2).

When two devices change the same file before they have synced, the sync tool keeps both
versions by saving one of them under another name in the same folder:

* **Syncthing** inserts ``.sync-conflict-<date>-<time>-<device>`` before the extension:
  ``content.sync-conflict-20261124-163000-ABC1234.json``.
* **OneDrive** appends the name of the device whose copy lost to the file's stem, on Windows
  and macOS alike: ``content-DESKTOP-AB12CD.json``, ``profile-Janes-MacBook-Pro.yaml``. A
  second conflict on the same device adds a number: ``content-DESKTOP-AB12CD-1.json``.
  (Microsoft: "Duplicate files in OneDrive" and the OneDrive sync conflict help; the stem plus
  ``-<computer name>`` form is the documented one.)
* A numbered copy, ``content (1).json``, which OneDrive and the file managers make when a file
  of the same name is added again.

The OneDrive and numbered forms look like ordinary names, so they only count when the name
without the suffix belongs to a file **beside it** (or to one of the store's own fixed file
names, :data:`KNOWN_NAMES`). A legitimate ``CV_Jane-Doe.pdf`` is therefore never mistaken for a
conflict copy of ``CV_Jane.pdf`` unless ``CV_Jane.pdf`` sits next to it.

This module only reads names and file times. :mod:`services.sync_conflict_resolve` moves files.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, List, Optional, Union

#: The store's own fixed file names. A OneDrive-style copy of one of these is a conflict even
#: when the original is missing (the copy is then the only version that synced here).
KNOWN_NAMES = frozenset({
    "content.json",
    "generation_result.json",
    "application_stage.json",
    "paid_calls.jsonl",
    "profile.yaml",
    "profile_snapshot.json",
    "job_description.txt",
    "posting_provenance.json",
    "linked_applications.json",
})

#: The folder, beside the files, that keeps the version the user did not choose (never deleted).
BACKUP_FOLDER = "conflicts"

_SYNCTHING = re.compile(r"^(?P<stem>.*?)\.sync-conflict-(?P<detail>[^.]*)(?P<ext>\..*)?$", re.IGNORECASE)
_NUMBERED = re.compile(r"^(?P<stem>.+?) \((?P<n>\d{1,3})\)$")
#: A device name holds no dot, slash or control character; it may hold hyphens and spaces.
_DEVICE = re.compile(r"^[^./\\\x00-\x1f]{1,63}$")
_COUNTER = re.compile(r"^(?P<device>.+?)-(?P<n>\d{1,3})$")


@dataclass(frozen=True)
class Conflict:
    """One conflict copy and the name of the file it competes with."""

    copy: str
    original: str
    #: ``syncthing``, ``onedrive`` or ``numbered``.
    form: str
    #: The device the sync tool named, when the name carries one.
    device: Optional[str] = None


def _split(name: str) -> tuple[str, str]:
    """``("content", ".json")``; a name with no extension, or a dot-file, has an empty suffix."""
    dot = name.rfind(".")
    if dot <= 0:
        return name, ""
    return name[:dot], name[dot:]


def _known(name: str, siblings: Optional[set]) -> bool:
    return name in KNOWN_NAMES or (siblings is not None and name in siblings)


def match(name: str, siblings: Optional[Iterable[str]] = None) -> Optional[Conflict]:
    """The :class:`Conflict` this file name is, or ``None`` when it is an ordinary file.

    ``siblings`` are the other names in the same folder. Without them only Syncthing copies and
    copies of :data:`KNOWN_NAMES` are recognised.
    """
    if not name or "/" in name or "\\" in name:
        return None
    names = set(siblings) if siblings is not None else None
    if names is not None:
        names.discard(name)

    syncthing = _SYNCTHING.match(name)
    if syncthing:
        detail = syncthing["detail"]
        parts = detail.split("-", 2)
        device = parts[2] if len(parts) == 3 and parts[2] else None
        return Conflict(name, f"{syncthing['stem']}{syncthing['ext'] or ''}", "syncthing", device)

    stem, ext = _split(name)

    numbered = _NUMBERED.match(stem)
    if numbered and _known(numbered["stem"] + ext, names):
        return Conflict(name, numbered["stem"] + ext, "numbered")

    # The device name may itself hold hyphens ("DESKTOP-AB12CD", "Janes-MacBook-Pro"), so try
    # every split and keep the longest original that is really there.
    for index in [i for i, char in enumerate(stem) if char == "-"][::-1]:
        base, device = stem[:index], stem[index + 1:]
        if not base or not _DEVICE.match(device) or device != device.strip():
            continue
        original = base + ext
        if _known(original, names):
            counter = _COUNTER.match(device)
            return Conflict(name, original, "onedrive", counter["device"] if counter else device)
    return None


def is_sync_conflict(path_or_name: Union[str, Path], siblings: Optional[Iterable[str]] = None) -> bool:
    """Whether this file is a sync tool's conflict copy.

    For a :class:`~pathlib.Path` whose folder exists, the folder is listed when ``siblings`` is not
    given, so an OneDrive-style name is checked against the files really beside it.
    """
    name = path_or_name.name if isinstance(path_or_name, Path) else str(path_or_name)
    if siblings is None and isinstance(path_or_name, Path) and path_or_name.parent.is_dir():
        siblings = sibling_names(path_or_name.parent)
    return match(name, siblings) is not None


def sibling_names(folder: Path) -> set:
    """Every name in ``folder``; empty when it cannot be listed."""
    try:
        return {entry.name for entry in Path(folder).iterdir()}
    except OSError:
        return set()


def find_conflicts(folder: Union[str, Path], *, files_only: bool = True) -> List[Conflict]:
    """Every conflict copy directly inside ``folder``, sorted by name. Never follows links to files."""
    folder = Path(folder)
    names = sibling_names(folder)
    found = []
    for name in sorted(names):
        path = folder / name
        if files_only and (path.is_symlink() or not path.is_file()):
            continue
        conflict = match(name, names)
        if conflict is not None:
            found.append(conflict)
    return found


def conflicts_of(folder: Union[str, Path], original: str) -> List[Conflict]:
    """The conflict copies of one file name in ``folder``."""
    return [conflict for conflict in find_conflicts(folder) if conflict.original == original]


def modified_at(path: Path) -> Optional[str]:
    """The file's modification time as an ISO 8601 UTC string, or ``None`` when it is missing."""
    try:
        stamp = Path(path).stat().st_mtime
    except OSError:
        return None
    return datetime.fromtimestamp(stamp, timezone.utc).isoformat(timespec="seconds")
