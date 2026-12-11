"""Read-only checks of a private store whose synced folders are links into OneDrive (S6, F10).

On a synced machine ``<store>/profiles``, ``<store>/outputs`` and ``<store>/applications``
are links into a OneDrive folder: symbolic links on macOS, directory junctions (or
symbolic links) on Windows. ``cvtailor store doctor`` runs these checks and says, in
plain words, what is wrong and how to fix it. See docs/ONEDRIVE_SYNC_PLAN.md.

Rules:

- **Read-only.** Nothing here creates, changes or deletes a file. Walking the synced
  folders uses ``lstat`` only, which never downloads an online-only file.
- **No paths by default.** Screenshots of a terminal get shared too, so folders are named
  in words unless the caller asks for ``show_paths``.
- **Same on macOS and Windows.** Platform details (stat flags, the registry, environment
  variables) are passed in, so every check is testable on any host.
"""
from __future__ import annotations

import os
import platform
import re
import stat
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path, PurePath, PurePosixPath, PureWindowsPath
from typing import Callable, Iterable, Iterator, Mapping, Optional

OK = "ok"
WARN = "warn"
FAIL = "fail"

#: The store folders that sync through OneDrive, and how a screen names them.
SYNCED_FOLDERS = (
    ("profiles", "Profiles folder"),
    ("outputs", "Applications folder"),
    ("applications", "Archive folder"),
)

#: Windows' classic path limit. Python copes with longer paths when the registry allows
#: it; MiKTeX and some other tools may not.
WINDOWS_MAX_PATH = 260
#: Word and Acrobat often refuse to open or save a file whose full path is longer than this,
#: even where Windows long paths are enabled (F10).
OFFICE_MAX_PATH = 218
OFFICE_SUFFIXES = (".pdf", ".docx", ".txt")

#: macOS: the file's content is in the cloud only (``SF_DATALESS`` in <sys/stat.h>).
SF_DATALESS = getattr(stat, "SF_DATALESS", 0x40000000)
#: Windows file attributes of a cloud placeholder whose content is not on this device.
FILE_ATTRIBUTE_OFFLINE = 0x00001000
FILE_ATTRIBUTE_RECALL_ON_OPEN = 0x00040000
FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS = 0x00400000
_WINDOWS_ONLINE_ONLY = (FILE_ATTRIBUTE_OFFLINE | FILE_ATTRIBUTE_RECALL_ON_OPEN
                        | FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS)
FILE_ATTRIBUTE_REPARSE_POINT = 0x00000400
IO_REPARSE_TAG_MOUNT_POINT = 0xA0000003  # a directory junction

#: Environment variables the OneDrive client sets on Windows.
ONEDRIVE_ENV_VARS = ("OneDrive", "OneDriveConsumer", "OneDriveCommercial")

KEEP_ON_DEVICE = ('In Finder (macOS) or File Explorer (Windows), right-click the CV Tailor '
                  'OneDrive folder and choose "Always keep on this device".')


@dataclass
class StoreCheck:
    """One reported line: a name, a status, a plain-language detail and a fix."""

    name: str
    status: str
    detail: str
    fix: str = ""
    #: Exact paths, printed only with ``--show-paths``.
    paths: list[str] = field(default_factory=list)

    def as_dict(self, show_paths: bool = False) -> dict:
        row = {"check": self.name, "status": self.status, "detail": self.detail, "fix": self.fix}
        if show_paths:
            row["paths"] = list(self.paths)
        return row


@dataclass
class Host:
    """What the checks need to know about this machine. Tests replace any part."""

    platform: str = sys.platform
    env: Mapping[str, str] = field(default_factory=lambda: dict(os.environ))
    home: Path = field(default_factory=Path.home)
    lstat: Callable[[str], os.stat_result] = os.lstat
    long_paths_enabled: Callable[[], Optional[bool]] = None  # type: ignore[assignment]

    def __post_init__(self):
        if self.long_paths_enabled is None:
            self.long_paths_enabled = read_long_paths_enabled

    @property
    def windows(self) -> bool:
        return self.platform == "win32"


# --- links ------------------------------------------------------------------------------

def link_kind(path: Path, lstat: Callable = os.lstat) -> str:
    """``"symlink"``, ``"junction"``, ``"folder"``, ``"file"`` or ``"missing"``.

    Uses ``lstat`` only, so it describes the entry in the store, not what it points at.
    """
    try:
        info = lstat(str(path))
    except FileNotFoundError:
        return "missing"
    except OSError:
        return "missing"
    if stat.S_ISLNK(info.st_mode):
        return "symlink"
    attributes = getattr(info, "st_file_attributes", 0) or 0
    if (attributes & FILE_ATTRIBUTE_REPARSE_POINT
            and getattr(info, "st_reparse_tag", 0) == IO_REPARSE_TAG_MOUNT_POINT):
        return "junction"
    if stat.S_ISDIR(info.st_mode):
        return "folder"
    return "file"


def _pure(path: str, windows: bool) -> PurePath:
    return PureWindowsPath(path) if windows else PurePosixPath(path)


def _inside(path: PurePath, folder: PurePath) -> bool:
    if isinstance(path, PureWindowsPath):  # case-insensitive, like the file system
        path, folder = PureWindowsPath(str(path).lower()), PureWindowsPath(str(folder).lower())
    return path == folder or folder in path.parents


def looks_like_onedrive(target: str, host: Host) -> bool:
    """Whether ``target`` (an absolute, resolved path) appears to be inside OneDrive.

    macOS: ``~/Library/CloudStorage/OneDrive*``. Windows: under ``%OneDrive%``,
    ``%OneDriveConsumer%`` or ``%OneDriveCommercial%``. Anywhere: a folder name that
    contains "OneDrive" (older clients and custom locations).
    """
    path = _pure(target, host.windows)
    if host.platform == "darwin":
        cloud = _pure(str(host.home), False) / "Library" / "CloudStorage"
        if any(_inside(path, cloud / part) for part in path.parts
               if part.lower().startswith("onedrive")):
            return True
    if host.windows:
        for name in ONEDRIVE_ENV_VARS:
            value = host.env.get(name)
            if value and _inside(path, PureWindowsPath(value)):
                return True
    return any("onedrive" in part.lower() for part in path.parts)


# --- walking the synced folders ---------------------------------------------------------

def is_online_only(info, windows: bool) -> bool:
    """Whether a ``stat`` result describes a file whose content is not on this device."""
    if windows:
        return bool((getattr(info, "st_file_attributes", 0) or 0) & _WINDOWS_ONLINE_ONLY)
    return bool((getattr(info, "st_flags", 0) or 0) & SF_DATALESS)


def iter_entries(folder: Path, lstat: Callable = os.lstat) -> Iterator[tuple[Path, bool]]:
    """Every file and folder under ``folder`` as ``(path, is_dir)``, never entering a link below it.

    ``folder`` itself (the store's link) is followed. Below it, symbolic links and Windows
    directory junctions are listed but not entered (``os.walk`` would enter a junction), so
    a link loop inside OneDrive cannot hang the doctor. Unreadable folders are skipped.
    """
    for directory, folders, files in os.walk(folder, followlinks=False):
        base = Path(directory)
        for name in files:
            yield base / name, False
        enter = []
        for name in folders:
            yield base / name, True
            if link_kind(base / name, lstat) == "folder":
                enter.append(name)
        folders[:] = enter


# --- conflict copies ---------------------------------------------------------------------
# S2's rule (services.sync_conflicts): Syncthing's marker, OneDrive's "<stem>-<device>.<ext>" with a
# known device beside "<stem>.<ext>" (or one of the store's fixed names), or a numbered copy.

_SYNCTHING = ".sync-conflict-"
#: Windows' default computer names.
_DEFAULT_WINDOWS_NAME = re.compile(r"(?:DESKTOP|LAPTOP)-[A-Z0-9]{7}")
DEVICES_FOLDER = ".cvtailor-devices"


def known_devices(outputs: Optional[Path] = None, hostname: Optional[str] = None) -> set[str]:
    """Device names a OneDrive conflict copy may carry, lower-cased.

    This machine's name, and the names of the heartbeat files in
    ``outputs/.cvtailor-devices/`` (S5) when there are any.
    """
    names = set()
    host = hostname if hostname is not None else platform.node()
    if host:
        names.add(host.lower())
        names.add(host.split(".")[0].lower())
    if outputs is not None:
        try:
            names.update(entry.stem.lower() for entry in (outputs / DEVICES_FOLDER).iterdir()
                         if entry.suffix == ".json")
        except OSError:
            pass
    names.discard("")
    return names


def is_conflict_copy(path: Path, devices: Iterable[str] = (), is_dir: bool = False,
                     siblings: Optional[set] = None) -> bool:
    """Whether ``path`` is a sync tool's conflict copy, by S2's rule (:mod:`services.sync_conflicts`).

    ``devices`` are the known device names (:func:`known_devices`); Windows' default names always
    count. Folders are only Syncthing copies. ``siblings`` reuses a listing of the folder.
    """
    from services.sync_conflicts import match, sibling_names

    names = sibling_names(path.parent) if siblings is None else siblings
    return match(path.name, names, is_dir=is_dir, devices=set(devices)) is not None


# --- the report --------------------------------------------------------------------------

@dataclass
class _Folder:
    name: str
    label: str
    path: Path
    kind: str
    target: Optional[str] = None


def _describe(path, show_paths: bool, words: str) -> str:
    return f"{words} ({path})" if show_paths else words


def check_store_root(store_root: Path, show_paths: bool) -> StoreCheck:
    words = "The private store"
    if not store_root.is_dir():
        return StoreCheck(
            "store", FAIL, f"{words} does not exist on this device.",
            "Set CVTAILOR_STORE in .env to the store folder, or run `cvtailor profile new <id>`.",
            [str(store_root)])
    return StoreCheck("store", OK, _describe(store_root, show_paths, f"{words} is set up."),
                      paths=[str(store_root)])


def inspect_folders(store_root: Path, host: Host) -> list[_Folder]:
    folders = []
    for name, label in SYNCED_FOLDERS:
        path = store_root / name
        kind = link_kind(path, host.lstat)
        target = os.path.realpath(path) if kind in ("symlink", "junction") else None
        folders.append(_Folder(name, label, path, kind, target))
    return folders


def check_folder(folder: _Folder, host: Host, show_paths: bool) -> StoreCheck:
    """One line per synced folder: its kind, where it points, and whether that works."""
    name = folder.name
    label = folder.label
    paths = [str(folder.path)] + ([folder.target] if folder.target else [])
    if folder.kind == "missing":
        return StoreCheck(name, WARN, f"{label}: not there yet. The app creates it when needed.",
                          "To sync it, run the OneDrive link script (see docs/HOW_TO_GENERATE.md).",
                          paths)
    if folder.kind == "file":
        return StoreCheck(name, FAIL, f"{label}: a file is in the way of the folder.",
                          "Move the file out of the store, then run the link script.", paths)
    if folder.kind == "folder":
        return StoreCheck(name, OK, _describe(folder.path, show_paths,
                                              f"{label}: a plain folder on this device (not synced)."),
                          paths=paths)

    link = "a symbolic link" if folder.kind == "symlink" else "a directory junction"
    where = _describe(folder.target, show_paths, "")
    target = Path(folder.target or "")
    if not target.is_dir():
        return StoreCheck(
            name, FAIL, f"{label}: {link} to a folder that does not exist{where}.",
            "Check that OneDrive is running and signed in, then repair the links with the "
            "link script.", paths)
    if not os.access(target, os.R_OK | os.X_OK):
        return StoreCheck(name, FAIL, f"{label}: {link} to a folder this account cannot read{where}.",
                          "Check the folder's permissions.", paths)
    if not looks_like_onedrive(folder.target or "", host):
        return StoreCheck(
            name, WARN, f"{label}: {link} to a folder that does not look like OneDrive{where}.",
            "If you meant to sync through OneDrive, point the link into the OneDrive folder "
            "with the link script.", paths)
    return StoreCheck(name, OK, f"{label}: {link} into OneDrive{where}.", paths=paths)


def check_layout(folders: list[_Folder]) -> Optional[StoreCheck]:
    """Warn when only some of the synced folders are links."""
    linked = [f for f in folders if f.kind in ("symlink", "junction")]
    if not linked:
        return StoreCheck("sync", OK, "This store is not synced: all its folders are on this device.")
    plain = [f for f in folders if f.kind in ("folder", "missing")]
    if plain:
        names = ", ".join(f.label for f in plain)
        return StoreCheck(
            "sync", WARN, f"Only some folders are synced. Not linked: {names}.",
            "Run the link script so profiles, applications and the archive sync together.")
    return StoreCheck("sync", OK, f"All {len(linked)} synced folders are linked.")


def scan_synced(folders: list[_Folder], host: Host, show_paths: bool) -> list[StoreCheck]:
    """Walk the linked folders once: online-only files, conflict copies, path lengths."""
    linked = [f for f in folders if f.kind in ("symlink", "junction") and f.target
              and Path(f.target).is_dir()]
    if not linked:
        return []
    outputs = next((Path(f.target) for f in linked if f.name == "outputs"), None)
    devices = known_devices(outputs)
    online_only: list[str] = []
    conflicts: list[str] = []
    office: list[tuple[str, str]] = []
    listings: dict = {}
    longest = ("", 0)
    for folder in linked:
        base = Path(folder.target)
        for path, is_dir in iter_entries(base, host.lstat):
            full = str(path)
            if len(full) > longest[1]:
                longest = (full, len(full))
            try:
                info = host.lstat(full)
            except OSError:
                continue
            if is_online_only(info, host.windows):
                online_only.append(full)
            if not is_dir and len(full) > OFFICE_MAX_PATH and path.suffix.lower() in OFFICE_SUFFIXES:
                office.append((full, describe_application(path, base, folder.name)))
            parent = path.parent
            if parent not in listings:
                from services.sync_conflicts import sibling_names

                listings[parent] = sibling_names(parent)
            if is_conflict_copy(path, devices, is_dir, listings[parent]):
                conflicts.append(full)

    checks = []
    if online_only:
        checks.append(StoreCheck(
            "on device", WARN,
            f"{len(online_only)} file(s) in the synced folders are online-only (not downloaded). "
            "Opening them needs a connection, and LaTeX may fail on them.",
            KEEP_ON_DEVICE, online_only))
    else:
        checks.append(StoreCheck("on device", OK, "Every synced file is downloaded to this device."))

    if conflicts:
        checks.append(StoreCheck(
            "conflicts", WARN,
            f"{len(conflicts)} sync conflict copy(ies) found. Each one is a second version saved "
            "by another device.",
            "Open both versions, keep the right one, and move the other out of the store. "
            "Run with --show-paths to see where they are.", conflicts))
    else:
        checks.append(StoreCheck("conflicts", OK, "No sync conflict copies found."))

    if host.windows:
        checks.append(check_path_length(longest[1], folders, host, show_paths, longest[0]))
        checks.append(check_office_paths(office, folders))
    return checks


def describe_application(path: Path, base: Path, folder_name: str) -> str:
    """The application a synced file belongs to, in words (no folder path): ``2026 acme data analyst``."""
    try:
        parts = path.relative_to(base).parts
    except ValueError:
        return "a file in the synced folders"
    if folder_name != "outputs" or len(parts) < 3:
        return f"a file in the synced {folder_name} folder"
    job = re.sub(r"_\d{13}(_answers_[0-9a-f]{8})?$", "", parts[1]).replace("_", " ").strip()
    kind = {".pdf": "PDF", ".docx": "Word file", ".txt": "text file"}[path.suffix.lower()]
    where = " (a revision copy)" if "Revisions" in parts[2:-1] or "render_revisions" in parts else ""
    return f"a {kind} of the application \u201c{job}\u201d{where}"


def check_office_paths(office: list[tuple[str, str]], folders: list[_Folder]) -> StoreCheck:
    """Windows only: documents whose full path is too long for Word or Acrobat to open (F10)."""
    outputs = next((f for f in folders if f.name == "outputs" and f.target), None)
    projected = len(outputs.target) + 1 + _new_application_budget() if outputs else 0
    note = (f" A new application may reach {projected} characters, over the {OFFICE_MAX_PATH} Word and "
            "Acrobat open reliably." if projected > OFFICE_MAX_PATH else "")
    if not office:
        return StoreCheck("office paths", WARN if note else OK,
                          f"Every document's full path is within {OFFICE_MAX_PATH} characters." + note,
                          "Move the OneDrive folder closer to the drive root, or shorten the CV Tailor "
                          "folder name inside OneDrive." if note else "")
    named = sorted({label for _, label in office})
    shown = "; ".join(named[:5]) + (f"; and {len(named) - 5} more" if len(named) > 5 else "")
    return StoreCheck(
        "office paths", WARN,
        f"{len(office)} document(s) have a full path over {OFFICE_MAX_PATH} characters: Word or Acrobat "
        f"may not open this file from here. {shown}." + note,
        "Copy the file out (for example to the Desktop) to open it, or move the OneDrive folder closer "
        "to the drive root or shorten the CV Tailor folder name inside OneDrive. Run with "
        "--show-paths to see where they are.",
        [full for full, _ in office])


#: The deepest path the app writes for a new application, relative to the outputs folder.
#: Matches the job-id cap in application_store.make_job_id (F10).
def _new_application_budget() -> int:
    from services.application_store import MAX_STORE_RELATIVE_PATH

    return MAX_STORE_RELATIVE_PATH - len("outputs/")


def check_path_length(longest: int, folders: list[_Folder], host: Host,
                      show_paths: bool, longest_path: str = "") -> StoreCheck:
    """Windows only: the longest synced path against 260, and the long-path setting."""
    enabled = host.long_paths_enabled()
    outputs = next((f for f in folders if f.name == "outputs" and f.target), None)
    projected = len(outputs.target) + 1 + _new_application_budget() if outputs else 0
    worst = max(longest, projected)
    setting = {True: "Windows long paths are enabled", False: "Windows long paths are off",
               None: "Windows long-path setting unknown"}[enabled]
    detail = (f"Longest synced path: {longest} characters; a new application may reach "
              f"{projected}. Limit {WINDOWS_MAX_PATH}. {setting}.")
    paths = [longest_path] if longest_path else []
    if worst < WINDOWS_MAX_PATH:
        return StoreCheck("path length", OK, detail, paths=paths)
    fix_enable = ("Ask an administrator to set LongPathsEnabled = 1 under "
                  r"HKLM\SYSTEM\CurrentControlSet\Control\FileSystem, or move the OneDrive "
                  "folder closer to the drive root (for example C:\\OneDrive).")
    if enabled is not True:
        status = FAIL if longest >= WINDOWS_MAX_PATH else WARN
        return StoreCheck("path length", status, detail, fix_enable, paths)
    return StoreCheck(
        "path length", WARN, detail + " MiKTeX may still fail on paths this long.",
        "Move the OneDrive folder closer to the drive root (for example C:\\OneDrive), or "
        "shorten the CV Tailor folder name inside OneDrive.", paths)


def read_long_paths_enabled() -> Optional[bool]:
    """Read ``LongPathsEnabled`` from the registry (read-only). ``None`` off Windows or on error."""
    if sys.platform != "win32":
        return None
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"SYSTEM\CurrentControlSet\Control\FileSystem") as key:
            value, _ = winreg.QueryValueEx(key, "LongPathsEnabled")
        return bool(value)
    except (ImportError, OSError):
        return None


def check_tex(find_compiler: Optional[Callable[[], str]] = None, show_paths: bool = False) -> StoreCheck:
    """The PDF compiler (pdflatex) is found."""
    if find_compiler is None:
        def find_compiler():
            # Never construct LaTeXRenderer here: its __init__ creates folders.
            from renderers.latex_renderer import resolve_pdflatex

            return resolve_pdflatex()
    try:
        compiler = find_compiler()
    except Exception:
        return StoreCheck(
            "tex", FAIL, "The PDF compiler (pdflatex) was not found.",
            "Install MacTeX (macOS) or MiKTeX (Windows), or set LATEX_COMPILER in .env.")
    return StoreCheck("tex", OK, _describe(compiler, show_paths, "The PDF compiler (pdflatex) is found."),
                      paths=[compiler])


def app_version(project_root: Path, run=subprocess.run) -> Optional[str]:
    """This checkout's git commit (short), or ``None`` when git cannot tell."""
    try:
        result = run(["git", "-C", str(project_root), "rev-parse", "--short=12", "HEAD"],
                     capture_output=True, text=True, encoding="utf-8",
                     errors="replace", timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    commit = (result.stdout or "").strip()
    return commit if result.returncode == 0 and commit else None


def check_version(project_root: Path, run=subprocess.run, store_root: Optional[Path] = None) -> StoreCheck:
    """This device's commit and, from the S5 heartbeats, every other device's (warn when they differ)."""
    commit = app_version(project_root, run)
    others = []
    if store_root is not None:
        from services.device_heartbeat import other_devices

        others = [row for row in other_devices(store_root) if row.get("app_version")]
    listed = "; ".join(f"{row['device']} runs {row['app_version']}" for row in others)
    if not commit:
        return StoreCheck("version", WARN, "This device's app version is unknown (not a git checkout)."
                          + (f" {listed}." if listed else ""), "Keep both devices on the same commit.")
    different = [row for row in others if row["app_version"] != commit]
    if different:
        return StoreCheck("version", WARN, f"This device runs commit {commit}; {listed}.",
                          "Update both devices to the same commit of the app, then render again.")
    if others:
        return StoreCheck("version", OK, f"This device runs commit {commit}; {listed}. Both are the same.")
    return StoreCheck("version", OK, f"This device runs commit {commit}. The other device has not "
                      "reported its version yet (it does when the app starts there).")


def run_checks(store_root: Path, project_root: Path, *, show_paths: bool = False,
               host: Optional[Host] = None, find_compiler=None, git_run=subprocess.run
               ) -> list[StoreCheck]:
    """Every store check, in report order. Never writes."""
    host = host or Host()
    root_check = check_store_root(store_root, show_paths)
    checks = [root_check]
    if root_check.status != FAIL:
        folders = inspect_folders(store_root, host)
        checks.extend(check_folder(folder, host, show_paths) for folder in folders)
        layout = check_layout(folders)
        if layout:
            checks.append(layout)
        checks.extend(scan_synced(folders, host, show_paths))
    checks.append(check_tex(find_compiler, show_paths))
    checks.append(check_version(project_root, git_run, store_root))
    return checks


def has_linked_folder(store_root: Path) -> bool:
    """Whether any synced folder of the store is a link (for the main ``cvtailor doctor``)."""
    return any(link_kind(store_root / name) in ("symlink", "junction") for name, _ in SYNCED_FOLDERS)


def format_report(checks: Iterable[StoreCheck], show_paths: bool) -> list[str]:
    symbols = {OK: "ok  ", WARN: "warn", FAIL: "FAIL"}
    lines = []
    for check in checks:
        lines.append(f"[{symbols[check.status]}] {check.name:<12} {check.detail}")
        if check.fix and check.status != OK:
            lines.append(f"         -> {check.fix}")
        if show_paths and check.status != OK and check.paths and check.name in (
                "on device", "conflicts"):
            lines.extend(f"            {path}" for path in check.paths[:50])
            if len(check.paths) > 50:
                lines.append(f"            ... and {len(check.paths) - 50} more")
    return lines
