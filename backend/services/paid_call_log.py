"""An append-only record of paid calls that write no generation manifest (WP12).

A generation run records its calls in ``source/generation_result.json``. Two other paid
actions belong to an application but write no manifest: the AI wording draft for one
suggested addition, a portal-answers draft, and a cover letter drafted on its own after a
run kept only the CV (``services.cover_letter_draft``). Each of those appends one JSON line to
``source/paid_calls.jsonl`` in that application, so the month's spend can count every
paid call. Lines are only ever appended; nothing here rewrites or removes one.

Each line is ``{"at", "kind", "cost_usd", "cost_source", "provider", "model",
"input_tokens", "output_tokens"}``. ``cost_source`` is ``reported`` when the provider
returned its own charge, else ``estimated`` (priced from the token counts by
``services.pricing``). This module prices nothing.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from collections import Counter
from typing import Dict, List, Optional, Tuple

from services.sync_conflicts import conflicts_of

logger = logging.getLogger(__name__)

LOG_NAME = "paid_calls.jsonl"
#: What each kind of record is, in the words the UI uses.
KINDS = {
    "claim_draft": "AI wording draft for a suggested addition",
    "answers_draft": "Portal answers draft",
    "cover_letter_draft": "Cover letter drafted after the run kept only the CV",
}
#: A log larger than this is not read (a damaged or foreign file); its spend is not counted.
MAX_LOG_BYTES = 5_000_000


def _number(value) -> Optional[float]:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def record_paid_call(
    source_folder: Path,
    *,
    kind: str,
    cost_usd: Optional[float],
    cost_source: str,
    provider: Optional[str] = None,
    model: Optional[str] = None,
    input_tokens: Optional[int] = None,
    output_tokens: Optional[int] = None,
    now: Optional[datetime] = None,
) -> dict:
    """Append one record. Raises ``ValueError`` for an unknown kind, ``OSError`` on I/O."""
    if kind not in KINDS:
        raise ValueError(f"Unknown paid-call kind {kind!r}.")
    record = {
        "at": (now or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat(timespec="seconds"),
        "kind": kind,
        "cost_usd": None if _number(cost_usd) is None else round(max(float(cost_usd), 0.0), 8),
        "cost_source": "reported" if cost_source == "reported" else "estimated",
        "provider": provider,
        "model": model,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
    }
    folder = Path(source_folder)
    if not folder.is_dir():
        raise OSError(f"{folder.name} is not an application's source folder.")
    line = (json.dumps(record, separators=(",", ":")) + "\n").encode("utf-8")
    descriptor = os.open(folder / LOG_NAME, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        os.write(descriptor, line)
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    return record


def _read_log(path: Path) -> Optional[List[dict]]:
    """The log's records; ``None`` when it exists but is too large or not a plain file to read."""
    try:
        if not path.exists() and not path.is_symlink():
            return []
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_LOG_BYTES:
            return None
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    records = []
    for line in text.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("kind") in KINDS:
            records.append(row)
    return records


def read_paid_calls_checked(source_folder: Path) -> Tuple[List[dict], List[str]]:
    """``(records, unread)``: every readable record, oldest first, and the names of logs that could not be read.

    A sync tool may have left conflict copies of the log beside it (``paid_calls-DESKTOP-AB12CD3.jsonl``,
    ``paid_calls.sync-conflict-....jsonl``, ``paid_calls-DESKTOP-AB12CD3-1.jsonl``): each device appended its
    own calls to its own copy. All copies are read so no spend is lost. The copies share the records written
    before they parted, so a record is counted as many times as the copy holding it most often holds it,
    never once per copy. A log too large or unsafe to read is named in ``unread`` so the caller can say so.
    """
    folder = Path(source_folder)
    logs = [folder / LOG_NAME] + [folder / c.copy for c in conflicts_of(folder, LOG_NAME)]
    counts: Dict[str, int] = {}
    first: Dict[str, dict] = {}
    unread: List[str] = []
    for path in logs:
        rows = _read_log(path)
        if rows is None:
            unread.append(path.name)
            continue
        seen: Counter = Counter()
        for row in rows:
            key = json.dumps(row, sort_keys=True, separators=(",", ":"))
            seen[key] += 1
            first.setdefault(key, row)
        for key, number in seen.items():
            counts[key] = max(counts.get(key, 0), number)
    records = [row for key, row in first.items() for _ in range(counts[key])]
    return sorted(records, key=lambda row: str(row.get("at") or "")), unread


def read_paid_calls(source_folder: Path) -> List[dict]:
    """Every readable record, oldest first, conflict copies merged (:func:`read_paid_calls_checked`).
    Unreadable lines are skipped, never repaired."""
    return read_paid_calls_checked(source_folder)[0]


def safe_record(source_folder: Path, **record) -> None:
    """:func:`record_paid_call`, logging a failure instead of raising.

    The call has already been paid for and its result is in hand; failing to note the
    cost must not throw that result away. The month's spend then under-counts, which the
    server log records.
    """
    try:
        record_paid_call(source_folder, **record)
    except (OSError, ValueError):
        logger.warning("Could not record the cost of a paid %s.", record.get("kind"), exc_info=True)
