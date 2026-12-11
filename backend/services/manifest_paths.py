"""Artifact paths in ``generation_result.json`` that read the same on macOS and Windows (F6, S4).

New manifests store each artifact as a path **relative to the application folder** (in practice
its file name, since rendered documents sit directly in that folder). Manifests written before
that hold absolute, OS-specific paths: ``/Users/a/.../2026_CV_x.pdf`` from the Mac or
``C:\\Users\\a\\OneDrive\\...\\2026_CV_x.pdf`` from Windows. ``pathlib.Path`` on the "other" OS
reads a Windows path as one long name, so readers go through :func:`artifact_name`, which takes
the basename with the right flavour whatever OS reads it.
"""
from __future__ import annotations

import re
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Optional

#: Manifest keys holding a rendered artifact's path.
ARTIFACT_KEYS = ("cv_path", "cover_letter_path", "cl_pdf_path", "cv_upload_docx_path", "cv_upload_text_path")

_WINDOWS = re.compile(r"^(?:[A-Za-z]:[\\/]|\\\\)|\\")


def looks_windows(value: str) -> bool:
    """A drive letter (``C:\\``), a UNC path (``\\\\server``) or any backslash."""
    return bool(_WINDOWS.search(value))


def artifact_name(value) -> Optional[str]:
    """The file name a manifest path names, read correctly on either OS; ``None`` when empty."""
    if not isinstance(value, str) or not value.strip():
        return None
    value = value.strip()
    name = PureWindowsPath(value).name if looks_windows(value) else PurePosixPath(value).name
    return name or None


def artifact_path(folder, value) -> Optional[Path]:
    """The artifact inside ``folder`` that a manifest value names (relative or an old absolute path)."""
    name = artifact_name(value)
    return Path(folder) / name if name else None


def portable(manifest: dict, folder) -> dict:
    """A copy of ``manifest`` whose artifact paths are relative to ``folder`` (for writing).

    A path inside ``folder`` becomes its relative POSIX form; any other value (an old absolute path
    to elsewhere, a mirror) keeps only its file name, which is what every reader uses.
    """
    out = dict(manifest)
    base = Path(folder)
    for key in ARTIFACT_KEYS:
        value = out.get(key)
        if not isinstance(value, str) or not value.strip():
            continue
        relative = None
        if not looks_windows(value) or Path(value).drive:
            try:
                relative = Path(value).relative_to(base).as_posix()
            except ValueError:
                try:
                    relative = Path(value).resolve().relative_to(base.resolve()).as_posix()
                except (ValueError, OSError):
                    relative = None
        out[key] = relative if relative and relative != "." else artifact_name(value)
    return out
