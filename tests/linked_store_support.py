"""Build a private store whose synced folders are links, as with OneDrive (F11).

On the owner's machines ``<store>/profiles``, ``<store>/outputs`` and
``<store>/applications`` are links into a OneDrive folder: symbolic links on macOS,
and probably directory junctions on Windows. The store resolves its root but builds
``root / "profiles"`` and ``root / "outputs" / <id>`` without resolving them, so any
check that compares a resolved path (inside OneDrive) with an unresolved one (inside
the store) breaks only under this layout. The copied-folder fixtures never caught it.

``build_store(base, linked=True)`` gives the same synthetic content as the plain
layout, so a test can run once per layout and expect the same behaviour.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

PROFILES = Path(__file__).resolve().parent / "fixtures" / "profiles"

#: The synthetic candidates every store holds: ``profile_id -> fixture name``.
CANDIDATES = (("analyst_a", "synthetic_analyst"), ("marketer_b", "synthetic_marketer"))

#: The store folders that are links on a synced machine, and the names of the synced
#: folders they point at. The targets are named differently on purpose: nothing may
#: infer meaning from the name of a folder outside the store (F3).
LINKED_FOLDERS = {
    "profiles": "Candidate profiles",
    "outputs": "Generated applications",
    "applications": "Archive",
}


def link_directory(link: Path, target: Path) -> str:
    """Make ``link`` point at the directory ``target``; return ``"symlink"`` or ``"junction"``.

    A symbolic link first (macOS, Linux, Windows with Developer Mode); a directory
    junction on Windows otherwise, as OneDrive setups there commonly use. Skips the
    test when neither can be made.
    """
    target.mkdir(parents=True, exist_ok=True)
    try:
        link.symlink_to(target, target_is_directory=True)
        return "symlink"
    except (OSError, NotImplementedError) as error:
        reason = f"symlink: {error}"
    if os.name == "nt":
        try:
            import _winapi

            _winapi.CreateJunction(str(target), str(link))
            return "junction"
        except (ImportError, AttributeError, OSError) as error:
            reason += f"; junction: {error}"
    pytest.skip(f"Cannot link a store folder on this host ({reason})")


def build_store(base: Path, *, linked: bool) -> Path:
    """A store at ``base/store`` holding both synthetic profiles.

    With ``linked``, ``profiles/``, ``outputs/`` and ``applications/`` are links into
    differently named folders under ``base/OneDrive/CV Tailor`` (outside the store
    root, with spaces in the path, as OneDrive's own folder has). Returns the store
    root, unresolved.
    """
    root = base / "store"
    root.mkdir(parents=True)
    if linked:
        cloud = base / "OneDrive" / "CV Tailor"
        for name, target in LINKED_FOLDERS.items():
            link_directory(root / name, cloud / target)
    for profile_id, fixture in CANDIDATES:
        directory = root / "profiles" / profile_id
        directory.mkdir(parents=True)
        shutil.copy2(PROFILES / f"{fixture}.yaml", directory / "profile.yaml")
    return root


