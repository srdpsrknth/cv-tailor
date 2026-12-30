"""Recognise the conflict copies a file-sync tool leaves beside a file (F4, ONEDRIVE_SYNC_PLAN S2).

When two devices change the same file before they have synced, the sync tool keeps both
versions by saving one of them under another name in the same folder:

* **Syncthing** inserts ``.sync-conflict-<date>-<time>-<device>`` before the extension:
  ``content.sync-conflict-20261124-163000-ABC1234.json``.
* **OneDrive** appends a device name to the file's stem, on Windows and macOS alike:
  ``content-DESKTOP-AB12CD3.json``, ``profile-Janes-MacBook-Pro.yaml``. A further conflict on the
  same device adds a number: ``content-DESKTOP-AB12CD3-1.json``. (Microsoft, "Duplicate files in
  OneDrive"; the stem plus ``-<computer name>`` form is the documented one.)
* A numbered copy, ``content (1).json``, which OneDrive and the file managers make when a file of
  the same name is added again.

The OneDrive and numbered forms look like ordinary names, so they are strict:

* they apply to **files only**. A folder (a profile, an application, a revision) is only ever
  hidden for a Syncthing name, because ``jane-doe`` beside ``jane`` is two candidates, not a conflict;
* the OneDrive suffix must be a **known device name** (:func:`device_names`): this computer's own
  name, a name in the store's device list (``outputs/.cvtailor-devices/<device>.json``, written by
  :func:`register_device` when the app starts), or Windows' default ``DESKTOP-XXXXXXX`` /
  ``LAPTOP-XXXXXXX``. Names are compared ignoring case, spaces and punctuation;
* the name without the suffix must belong to a file **beside it** (or to one of the store's fixed
  file names, :data:`KNOWN_NAMES`). A copy of a copy is traced back to the first file.

So ``CV_Jane-Doe.pdf`` beside ``CV_Jane.pdf`` is a conflict only on a computer called "Doe".

This module only reads names and file times. :mod:`services.sync_conflict_report` moves files.
"""
from __future__ import annotations

import json
import logging
import os
import platform
import re
import socket
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Iterable, List, Optional, Union

logger = logging.getLogger(__name__)

#: The store's own fixed file names. A copy of one of these is a conflict even when the original
#: is missing (the copy is then the only version that synced here).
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

#: ``outputs/<this>/<device>.json``: one small file per device that ran the app (S5 extends it).
DEVICES_FOLDER = ".cvtailor-devices"

_SYNCTHING = re.compile(r"^(?P<stem>.*?)\.sync-conflict-(?P<detail>[^.]*)(?P<ext>\..*)?$", re.IGNORECASE)
_NUMBERED = re.compile(r"^(?P<stem>.+?) \((?P<n>\d{1,3})\)$")
_COUNTER = re.compile(r"^(?P<device>.+?)-\d{1,3}$")
#: Windows names a new PC ``DESKTOP-`` or ``LAPTOP-`` plus seven letters and digits.
_WINDOWS_DEFAULT = re.compile(r"^(DESKTOP|LAPTOP)-[A-Z0-9]{7}$")
_REFRESH_SECONDS = 60.0


@dataclass(frozen=True)
class Conflict:
    """One conflict copy and the name of the file it competes with (the first file, never a copy)."""

    copy: str
    original: str
    #: ``syncthing``, ``onedrive`` or ``numbered``.
    form: str
    #: The device the sync tool named, when the name carries one.
    device: Optional[str] = None


# --- device names ---------------------------------------------------------------------------


def _key(name: str) -> str:
    """``Jane's MacBook Pro`` and ``Janes-MacBook-Pro`` compare equal."""
    return re.sub(r"[^0-9a-z]", "", name.casefold())


@lru_cache(maxsize=1)
def _mac_names() -> tuple:
    """The names set in a Mac's Sharing settings, best one to register first; empty elsewhere.

    ``LocalHostName`` ("Janes-MacBook-Pro") and ``ComputerName`` ("Jane's MacBook Pro"). Unlike
    these, a Mac's network host name can come from the router and change with the network.
    """
    if sys.platform != "darwin":
        return ()
    names = []
    for key in ("LocalHostName", "ComputerName"):
        try:
            result = subprocess.run(["/usr/sbin/scutil", "--get", key], capture_output=True,
                                    text=True, encoding="utf-8", errors="replace", timeout=5)
        except (OSError, subprocess.SubprocessError):
            continue
        name = result.stdout.strip()
        if result.returncode == 0 and name:
            names.append(name)
    return tuple(names)


def this_device_names() -> set:
    """This computer's names as a sync tool may write them, without any domain part."""
    names = {socket.gethostname(), platform.node(), os.environ.get("COMPUTERNAME", "")}
    network = {name.split(".")[0].strip() for name in names if name and name.split(".")[0].strip()}
    return network | set(_mac_names())


def _name_to_register() -> Optional[str]:
    """The one name other devices learn: a Mac's own name when it has one, else the longest."""
    mac = _mac_names()
    if mac:
        return mac[0]
    return max(sorted(this_device_names()), key=len, default=None)


class _Registry:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.folder: Optional[Path] = None
        self.names: set = set()
        self.read_at = 0.0

    def names_now(self) -> set:
        with self.lock:
            if self.folder is not None and time.monotonic() - self.read_at > _REFRESH_SECONDS:
                self.names = _read_devices(self.folder)
                self.read_at = time.monotonic()
            return set(self.names)

    def use(self, folder: Optional[Path]) -> None:
        with self.lock:
            self.folder = folder
            self.names = _read_devices(folder) if folder is not None else set()
            self.read_at = time.monotonic()


_registry = _Registry()


def _read_devices(folder: Path) -> set:
    names = set()
    try:
        entries = list(Path(folder).iterdir())
    except OSError:
        return names
    for path in entries:
        if path.suffix != ".json" or path.is_symlink() or not path.is_file():
            continue
        try:
            if path.stat().st_size > 10_000:
                continue
            device = json.loads(path.read_text(encoding="utf-8")).get("device")
        except (OSError, ValueError, AttributeError):
            continue
        if isinstance(device, str) and device.strip():
            names.add(device.strip())
    return names


def devices_folder(store_root: Union[str, Path]) -> Path:
    return Path(store_root) / "outputs" / DEVICES_FOLDER


def register_device(store_root: Union[str, Path]) -> Optional[str]:
    """Record this computer's name in the store's device list and start using that list.

    Writes ``outputs/.cvtailor-devices/<name>.json`` holding only ``{"device": <name>}``, atomically.
    The ``outputs`` folder is the synced one, so the other device learns this name. Returns the name,
    or ``None`` when it could not be written (matching then still knows this computer's own name).
    """
    folder = devices_folder(store_root)
    device = _name_to_register()
    written = None
    if device and Path(store_root, "outputs").is_dir():
        safe = re.sub(r"[^A-Za-z0-9_-]", "_", device)[:64] or "device"
        path = folder / f"{safe}.json"
        temporary = folder / f".{safe}.json.tmp"
        try:
            folder.mkdir(exist_ok=True)
            current = path.read_text(encoding="utf-8") if path.is_file() else None
            text = json.dumps({"version": 1, "device": device}) + "\n"
            if current != text:
                temporary.write_text(text, encoding="utf-8")
                os.replace(temporary, path)
            written = device
        except OSError:
            logger.warning("Could not record this device in the store's device list.", exc_info=True)
    _registry.use(folder)
    return written


def forget_registered_devices() -> None:
    """Stop using a store's device list (tests)."""
    _registry.use(None)


def device_names() -> set:
    """Every device name a OneDrive copy may carry: this computer and the store's device list."""
    return this_device_names() | _registry.names_now()


def is_device_name(name: str, devices: Optional[Iterable[str]] = None) -> bool:
    if _WINDOWS_DEFAULT.match(name):
        return True
    known = {_key(d) for d in (device_names() if devices is None else devices)}
    return bool(_key(name)) and _key(name) in known


# --- names ------------------------------------------------------------------------------------


def _split(name: str) -> tuple[str, str]:
    """``("content", ".json")``; a name with no extension, or a dot-file, has an empty suffix."""
    dot = name.rfind(".")
    if dot <= 0:
        return name, ""
    return name[:dot], name[dot:]


def _known(name: str, siblings: Optional[set]) -> bool:
    return name in KNOWN_NAMES or (siblings is not None and name in siblings)


def _syncthing(name: str) -> Optional[Conflict]:
    found = _SYNCTHING.match(name)
    if not found:
        return None
    parts = found["detail"].split("-", 2)
    device = parts[2] if len(parts) == 3 and parts[2] else None
    return Conflict(name, f"{found['stem']}{found['ext'] or ''}", "syncthing", device)


def _one_step(name: str, siblings: Optional[set], devices) -> Optional[Conflict]:
    syncthing = _syncthing(name)
    if syncthing:
        return syncthing
    stem, ext = _split(name)
    numbered = _NUMBERED.match(stem)
    if numbered and _known(numbered["stem"] + ext, siblings):
        return Conflict(name, numbered["stem"] + ext, "numbered")
    # The device name may hold hyphens ("DESKTOP-AB12CD3", "Janes-MacBook-Pro") and may be followed
    # by a counter ("-1"): try every split, the shortest original first.
    for index, char in enumerate(stem):
        if char != "-" or index == 0:
            continue
        base, suffix = stem[:index], stem[index + 1:]
        counter = _COUNTER.match(suffix)
        for device in ([suffix, counter["device"]] if counter else [suffix]):
            if is_device_name(device, devices) and _known(base + ext, siblings):
                return Conflict(name, base + ext, "onedrive", device)
    return None


def match(name: str, siblings: Optional[Iterable[str]] = None, *, is_dir: bool = False,
          devices: Optional[Iterable[str]] = None) -> Optional[Conflict]:
    """The :class:`Conflict` this name is, or ``None`` when it is an ordinary file or folder.

    ``siblings`` are the other names in the same folder; without them only Syncthing copies and
    copies of :data:`KNOWN_NAMES` are recognised. A folder (``is_dir``) is only ever a Syncthing
    copy. ``devices`` replaces :func:`device_names` (tests). The original is traced to the first file.
    """
    if not name or "/" in name or "\\" in name:
        return None
    if is_dir:
        return _syncthing(name)
    names = set(siblings) if siblings is not None else None
    if names is not None:
        names.discard(name)
    devices = None if devices is None else list(devices)
    found = _one_step(name, names, devices)
    if found is None:
        return None
    seen = {name}
    root = found.original
    while root not in seen:
        seen.add(root)
        step = _one_step(root, names, devices)
        if step is None:
            break
        root = step.original
    return Conflict(found.copy, root, found.form, found.device)


def is_sync_conflict(path_or_name: Union[str, Path], siblings: Optional[Iterable[str]] = None, *,
                     is_dir: Optional[bool] = None) -> bool:
    """Whether this file (or folder) is a sync tool's conflict copy.

    For a :class:`~pathlib.Path`, ``is_dir`` defaults to whether it is a folder, and the folder it is
    in is listed when ``siblings`` is not given.
    """
    path = path_or_name if isinstance(path_or_name, Path) else None
    name = path.name if path is not None else str(path_or_name)
    if is_dir is None:
        is_dir = bool(path is not None and path.is_dir())
    if siblings is None and path is not None and path.parent.is_dir():
        siblings = sibling_names(path.parent)
    return match(name, siblings, is_dir=is_dir) is not None


def is_conflict_folder(name: str) -> bool:
    """A folder name a sync tool made for a conflict: Syncthing's form only (see the module notes)."""
    return match(name, is_dir=True) is not None


def sibling_names(folder: Path) -> set:
    """Every name in ``folder``; empty when it cannot be listed."""
    try:
        return {entry.name for entry in Path(folder).iterdir()}
    except OSError:
        return set()


def list_files(folder: Union[str, Path]) -> Optional[dict]:
    """``{name: is a plain file}`` for one folder in a single listing, or ``None`` when it is missing."""
    try:
        with os.scandir(folder) as entries:
            return {entry.name: entry.is_file(follow_symlinks=False) for entry in entries}
    except OSError:
        return None


def find_conflicts(folder: Union[str, Path], *, listing: Optional[dict] = None) -> List[Conflict]:
    """Every conflict copy directly inside ``folder``, sorted by name. Files only; links are skipped.

    Pass ``listing`` (from :func:`list_files`) to reuse a listing already made.
    """
    listing = list_files(folder) if listing is None else listing
    if not listing:
        return []
    names = set(listing)
    found = []
    devices = list(device_names())
    for name in sorted(names):
        if not listing[name]:
            continue
        conflict = match(name, names, devices=devices)
        if conflict is not None:
            found.append(conflict)
    return found


def conflicts_of(folder: Union[str, Path], original: str) -> List[Conflict]:
    """The conflict copies of one file name in ``folder``, a copy's copies included."""
    return [conflict for conflict in find_conflicts(folder) if conflict.original == original]


def modified_at(path: Path) -> Optional[str]:
    """The file's modification time as an ISO 8601 UTC string, or ``None`` when it is missing."""
    try:
        stamp = Path(path).stat().st_mtime
    except OSError:
        return None
    return datetime.fromtimestamp(stamp, timezone.utc).isoformat(timespec="seconds")
