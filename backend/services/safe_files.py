"""Safe writes into the synced store folders (F5, F9; ONEDRIVE_SYNC_PLAN S3).

``profiles/`` and ``outputs/`` are links into OneDrive, which uploads whatever is on disk when it
looks. Three rules keep a half-written file or folder from ever syncing:

* **Atomic files.** :func:`write_bytes` / :func:`write_text` / :func:`write_json` write a hidden
  temporary file in the same folder, flush it to disk and swap it in with ``os.replace``. A crash
  leaves the old file whole; the only leftover is a temporary file that :func:`is_temporary`
  recognises, so listings and the conflict helper skip it and :func:`clean_orphans` removes it.
* **Local staging.** A render or revision is built in ``<store>/cache/staging/`` (machine-local,
  not synced) and moved into place in one step when it is complete (:func:`staging`,
  :func:`publish_folder`). When the two folders are on different volumes the move becomes copy,
  verify, rename.
* **Local backups.** Profile backups go to ``<store>/.backups/<profile_id>/`` (:func:`backup_folder`),
  the newest :data:`KEEP_BACKUPS` kept.

Temporary names are short and fixed-length (``.cvt-<8 hex>.tmp``) so they never push a path past
the Windows limits that the final name respects.
"""
from __future__ import annotations

import errno
import hashlib
import json
import logging
import os
import re
import shutil
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Optional, Union
from uuid import uuid4

logger = logging.getLogger(__name__)

#: Machine-local folders inside the store (never linked into the sync folder).
STAGING_FOLDER = ("cache", "staging")
BACKUPS_FOLDER = ".backups"
#: How many profile backups each candidate keeps.
KEEP_BACKUPS = 20
#: Staging and temporary files older than this are orphans of a crash.
ORPHAN_AGE_SECONDS = 24 * 3600

_TEMPORARY = re.compile(r"^\.cvt-[0-9a-f]{8}\.tmp$")
#: Names older versions staged inside synced folders.
_LEGACY_STAGING = re.compile(r"^(\.draft-.+|\.answers-only .+)$")
_PROFILE_BACKUP = re.compile(r"^profile\.backup-(\d{8}-\d{6})(?:-(\d+))?\.yaml$")

PathLike = Union[str, Path]


def temporary_name() -> str:
    return f".cvt-{uuid4().hex[:8]}.tmp"


def is_temporary(name: str) -> bool:
    """Whether ``name`` is one of this module's temporary files or folders (never a real one)."""
    return bool(_TEMPORARY.match(name))


def is_staging_leftover(name: str) -> bool:
    """A temporary name or one an older version staged inside a synced folder."""
    return is_temporary(name) or bool(_LEGACY_STAGING.match(name))


# --- atomic files ------------------------------------------------------------------------------


def _fsync_folder(folder: Path) -> None:
    if os.name == "nt":  # Windows cannot open a folder for fsync; os.replace is enough there.
        return
    try:
        descriptor = os.open(folder, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(descriptor)
    except OSError:
        pass
    finally:
        os.close(descriptor)


def write_bytes(path: PathLike, data: bytes) -> None:
    """Replace ``path`` with ``data`` atomically: either the old file or the whole new one exists."""
    path = Path(path)
    temporary = path.parent / temporary_name()
    try:
        with open(temporary, "xb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except BaseException:
        try:
            temporary.unlink()
        except OSError:
            pass
        raise
    _fsync_folder(path.parent)


def write_text(path: PathLike, text: str, encoding: str = "utf-8") -> None:
    write_bytes(path, text.encode(encoding))


def write_json(path: PathLike, value, *, indent: Optional[int] = 2, ensure_ascii: bool = False) -> None:
    """Write JSON with a stable, diff-friendly shape, atomically."""
    write_text(path, json.dumps(value, ensure_ascii=ensure_ascii, indent=indent))


def save_document(document, path: PathLike) -> None:
    """Save a python-docx (or docxtpl) document atomically."""
    import io

    buffer = io.BytesIO()
    document.save(buffer)
    write_bytes(path, buffer.getvalue())


def copy_file(source: PathLike, destination: PathLike) -> None:
    """Copy ``source`` over ``destination`` atomically, keeping its times."""
    destination = Path(destination)
    temporary = destination.parent / temporary_name()
    try:
        shutil.copy2(source, temporary)
        with open(temporary, "rb+") as handle:
            os.fsync(handle.fileno())
        os.replace(temporary, destination)
    except BaseException:
        try:
            temporary.unlink()
        except OSError:
            pass
        raise


# --- staging -----------------------------------------------------------------------------------


def staging_root(store_root: PathLike) -> Path:
    return Path(store_root).joinpath(*STAGING_FOLDER)


@contextmanager
def staging(store_root: PathLike, label: str = "stage") -> Iterator[Path]:
    """A fresh, empty, machine-local folder for building something; removed afterwards.

    Whatever is still inside when the block ends (a failed render, or a folder already moved
    out by :func:`publish_folder`) is deleted. Only this folder is touched.
    """
    root = staging_root(store_root)
    root.mkdir(parents=True, exist_ok=True)
    folder = root / f"{re.sub(r'[^a-z]', '', label)[:12] or 'stage'}-{time.time_ns()}-{uuid4().hex[:8]}"
    folder.mkdir()
    try:
        yield folder
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def _digest(path: Path) -> str:
    sha = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            sha.update(block)
    return sha.hexdigest()


def _same_tree(left: Path, right: Path) -> bool:
    """Same relative files with the same bytes (folders compared by their files)."""
    def files(root: Path) -> dict:
        return {p.relative_to(root).as_posix(): p for p in root.rglob("*") if p.is_file()}
    a, b = files(left), files(right)
    return a.keys() == b.keys() and all(_digest(a[k]) == _digest(b[k]) for k in a)


def publish_folder(stage: PathLike, destination: PathLike) -> None:
    """Move a finished folder into place in one step; never replaces an existing ``destination``.

    Same volume: one rename. Another volume (``EXDEV``): copy into a hidden temporary folder beside
    ``destination``, verify every file, then rename that folder into place. Raises
    ``FileExistsError`` when ``destination`` exists; the stage is left for the caller to clean.
    """
    stage, destination = Path(stage), Path(destination)
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(f"{destination.name} already exists.")
    try:
        os.rename(stage, destination)
        _fsync_folder(destination.parent)
        return
    except OSError as error:
        # Windows reports ERROR_NOT_SAME_DEVICE (17) as winerror, EXDEV as errno.
        if error.errno != errno.EXDEV and getattr(error, "winerror", None) != 17:
            raise
    temporary = destination.parent / temporary_name()
    try:
        shutil.copytree(stage, temporary)
        if not _same_tree(stage, temporary):
            raise OSError("The copied folder does not match the staged one.")
        if destination.exists():
            raise FileExistsError(f"{destination.name} already exists.")
        os.rename(temporary, destination)
    except BaseException:
        shutil.rmtree(temporary, ignore_errors=True)
        raise
    _fsync_folder(destination.parent)
    shutil.rmtree(stage, ignore_errors=True)


# --- profile backups ---------------------------------------------------------------------------


def store_of_profile(profile_path: PathLike) -> Optional[Path]:
    """``<store>`` for ``<store>/profiles/<id>/profile.yaml``, else ``None``.

    Callers pass the store's own (unresolved) ``store.profile_path(id)``, as the claim owner check
    already requires; a resolved path inside the sync folder would name the sync folder instead.
    """
    path = Path(profile_path)
    if len(path.parents) < 3 or path.parent.parent.name != "profiles":
        return None
    return path.parent.parent.parent


def _is_junction(path: Path) -> bool:
    try:
        return bool(getattr(path, "is_junction", lambda: False)())
    except OSError:
        return False


def backup_folder(profile_path: PathLike) -> Path:
    """Where backups of this profile go: ``<store>/.backups/<profile_id>/``.

    A profile outside a store layout (a loose file in a test or a one-off script) keeps the old
    place beside itself.
    """
    path = Path(profile_path)
    store = store_of_profile(path)
    if store is None:
        return path.parent
    return store / BACKUPS_FOLDER / path.parent.name


def backup_candidates(profile_path: PathLike, name: str) -> list[Path]:
    """Places a backup called ``name`` may be: the local backup folder, then beside the profile (older versions)."""
    path = Path(profile_path)
    places = [backup_folder(path) / name, path.with_name(name)]
    return list(dict.fromkeys(places))


def prune_backups(folder: PathLike, keep: int = KEEP_BACKUPS) -> int:
    """Delete all but the newest ``keep`` profile backups in a local backup folder; returns how many."""
    folder = Path(folder)
    def order(path: Path):
        found = _PROFILE_BACKUP.match(path.name)
        return (found[1], int(found[2] or 1))
    try:
        names = sorted((p for p in folder.iterdir() if _PROFILE_BACKUP.match(p.name) and p.is_file()), key=order)
    except OSError:
        return 0
    removed = 0
    for path in names[:-keep] if keep > 0 else names:
        try:
            path.unlink()
            removed += 1
        except OSError:
            pass
    return removed


# --- orphan clean-up ---------------------------------------------------------------------------


def _old(path: Path, now: float, age: float) -> bool:
    try:
        return now - path.lstat().st_mtime > age
    except OSError:
        return False


def _remove(path: Path) -> bool:
    try:
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            path.unlink()
        return True
    except OSError:
        logger.warning("Could not remove the leftover %s.", path.name)
        return False


def clean_orphans(store_root: PathLike, *, age: float = ORPHAN_AGE_SECONDS, now: Optional[float] = None) -> int:
    """Remove staging and temporary leftovers older than ``age``; returns how many were removed.

    Looks in the machine-local staging folder, and in the synced folders only where this app
    stages or writes temporary files (each application folder, its ``source/``, the revision
    folders, ``Revisions/``, each candidate's outputs and profile folder, and the device list).
    Never follows links below the store's own top-level folders, never touches anything else.
    """
    store = Path(store_root)
    now = time.time() if now is None else now
    removed = 0
    staging = staging_root(store)
    if staging.is_dir():
        for path in staging.iterdir():
            if _old(path, now, age):
                removed += _remove(path)

    def sweep(folder: Path) -> None:
        nonlocal removed
        try:
            entries = list(folder.iterdir())
        except OSError:
            return
        for path in entries:
            if is_staging_leftover(path.name) and not path.is_symlink() and _old(path, now, age):
                removed += _remove(path)

    def children(folder: Path):
        try:
            return [p for p in folder.iterdir() if p.is_dir() and not p.is_symlink()
                    and not is_staging_leftover(p.name)]
        except OSError:
            return []

    outputs = store / "outputs"
    if outputs.is_dir():
        sweep(outputs)
        for candidate in children(outputs):
            sweep(candidate)
            for application in children(candidate):
                sweep(application)
                for sub in ("source", "Revisions", "source/render_revisions", "source/cv_revisions"):
                    if (application / sub).is_dir():
                        sweep(application / sub)
    profiles = store / "profiles"
    if profiles.is_dir():
        for candidate in children(profiles):
            sweep(candidate)
    return removed
