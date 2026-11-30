"""Local folder paths in words, for anything a screen shows by default (WP12).

Screenshots of the app get shared. A path such as ``/Users/<name>/Documents/...`` gives
away the person's account name and folder layout, so the web UI's main view describes
folders instead ("the private store", "the project folder") and keeps the exact text for
a collapsed "Technical details" disclosure. The CLI and the doctor keep printing paths:
there they are the point.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable, Tuple

#: Anything still shaped like an absolute path after the known folders are replaced:
#: ``/a/b``, ``~/a``, ``C:\\a`` or ``C:/a``, ``\\\\server\\share``. Stops at whitespace,
#: quotes, brackets and a trailing comma, semicolon or full stop.
_ABSOLUTE = re.compile(
    r"""(?<![\w.:/\\])(?:~|[A-Za-z]:|\\\\[^\\\s]+)?(?:[\\/][^\s'"(),;:]+)+(?<![.,;:])"""
)


def _known(config) -> Iterable[Tuple[str, str]]:
    places = []
    store = getattr(config, "store", None)
    for value, label in (
        (getattr(store, "root", None), "the private store"),
        (getattr(config, "project_root", None), "the project folder"),
        (Path.home(), "your home folder"),
    ):
        if value is None:
            continue
        for form in {str(value), str(Path(value).resolve()) if Path(value).exists() else str(value)}:
            places.append((form, label))
    # Longest first, so the store inside the home folder is named as the store.
    return sorted(places, key=lambda pair: len(pair[0]), reverse=True)


def describe_paths(text, config) -> str:
    """``text`` with every local path replaced by a description of the folder.

    A path inside a known folder keeps only its last part after the description, so
    ``<store>/profiles/demo`` reads "the private store (demo)". Anything else shaped
    like an absolute path becomes "a local folder".
    """
    value = "" if text is None else str(text)
    if not value:
        return value
    for raw, label in _known(config):
        if not raw or raw in ("/", "\\"):
            continue
        # Only the folder itself or something inside it: "/x/store-old" is not "/x/store".
        # Either separator matches, so "C:/x/store" and "C:\\x\\store" both name the store
        # (Windows paths reach the text both ways).
        folder = r"[\\/]".join(re.escape(part) for part in re.split(r"[\\/]", raw))
        pattern = re.compile(folder + r"""((?:[\\/][^\s'"(),;:]+)*)(?![^\s\\/'"(),;:])""")

        def name(match, label=label):
            rest = match.group(1).strip("/\\")
            last = re.split(r"[\\/]", rest)[-1] if rest else ""
            return f"{label} ({last})" if last else label

        value = pattern.sub(name, value)
    return _ABSOLUTE.sub("a local folder", value)


def has_local_path(text, config) -> bool:
    """Whether :func:`describe_paths` would change ``text``."""
    return describe_paths(text, config) != ("" if text is None else str(text))
