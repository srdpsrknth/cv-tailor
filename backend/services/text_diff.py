"""Word-level difference between two texts, as plain data (no markup)."""

import difflib
import re

#: ``op`` is one of these. ``before``/``after`` hold the raw (unescaped) text of the span.
EQUAL, DELETE, INSERT, REPLACE = "equal", "delete", "insert", "replace"


def word_diff(before: str, after: str) -> list[dict]:
    """Segments covering both texts. Whitespace is kept inside the segments, so joining
    every ``before`` (or every ``after``) reproduces the input exactly.

    Each segment is ``{"op": equal|delete|insert|replace, "before": str, "after": str}``.
    Callers escape the text for their output format; nothing here is markup.
    """
    old, new = re.split(r"(\s+)", before), re.split(r"(\s+)", after)
    segments = []
    for tag, a, b, c, d in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        segments.append({"op": tag, "before": "".join(old[a:b]), "after": "".join(new[c:d])})
    return segments
