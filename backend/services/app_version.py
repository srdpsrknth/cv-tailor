"""This checkout's app version: its git commit (S4 provenance, S5 heartbeat, the store doctor)."""
from __future__ import annotations

import subprocess
from functools import lru_cache
from pathlib import Path
from typing import Optional


def read_commit(project_root, run=subprocess.run) -> Optional[str]:
    """The checkout's commit (12 hex characters), or ``None`` when it is not a git checkout."""
    try:
        result = run(["git", "-C", str(project_root), "rev-parse", "--short=12", "HEAD"],
                     capture_output=True, text=True, encoding="utf-8", errors="replace",
                     timeout=5, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    value = (result.stdout or "").strip()
    return value if result.returncode == 0 and value and all(c in "0123456789abcdef" for c in value) else None


@lru_cache(maxsize=8)
def _cached(root: str) -> Optional[str]:
    return read_commit(root)


def current(project_root) -> Optional[str]:
    """:func:`read_commit`, read once per process (a running app does not change commit)."""
    return _cached(str(Path(project_root).resolve()))
