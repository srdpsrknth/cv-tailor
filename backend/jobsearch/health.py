"""Per-board source health across runs (R32).

After every search that read boards, each board's outcome is recorded in the
profile's private ``job_source_health.json``: the last success, the last failure
(with its kind) and the number of failed runs in a row. After
:data:`FAILING_AFTER` failed runs in a row the board is *failing*: it stays in the
list and is still read, and the screen shows a fix hint. A run in which a board
was not attempted (cancelled, budget used up, served from cache, a link card or
a held family or a missing key, refused before any request) changes nothing. Cache age comes from the feed cache's own
metadata, so no URL or posting is stored here.
"""
from __future__ import annotations

import json
import os
import tempfile
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Optional

HEALTH_FILENAME = "job_source_health.json"
FAILING_AFTER = 3

#: Board states that count as a successful read.
SUCCESS_STATES = frozenset({"ok", "partial"})
#: Board states that count as a failed run.
FAILURE_STATES = frozenset({"failed", "timeout", "rate_limited", "too_large", "policy_blocked"})

_LOCK = threading.Lock()


def failure_kind(state: str, message: Optional[str]) -> str:
    """A stable kind for a failure, chosen from the board state and the engine's message."""
    text = (message or "").lower()
    if state == "policy_blocked":
        return "robots" if "robots" in text else "policy"
    if state == "too_large":
        return "too_large"
    if state == "rate_limited":
        return "rate_limited"
    if state == "timeout":
        return "timeout"
    for code, kind in (("http 404", "not_found"), ("http 410", "not_found"), ("http 401", "refused"),
                       ("http 403", "refused")):
        if code in text:
            return kind
    if "could not reach" in text:
        return "unreachable"
    if "not valid" in text or "malformed" in text or "unexpected" in text or "json" in text:
        return "malformed"
    return "failed"


@dataclass(frozen=True)
class BoardHealth:
    source_id: str
    last_success: Optional[str] = None
    last_failure: Optional[str] = None
    failure_kind: Optional[str] = None
    consecutive_failures: int = 0

    @property
    def failing(self) -> bool:
        return self.consecutive_failures >= FAILING_AFTER

    def as_dict(self) -> dict:
        return {"source_id": self.source_id, "last_success": self.last_success,
                "last_failure": self.last_failure, "failure_kind": self.failure_kind,
                "consecutive_failures": self.consecutive_failures, "failing": self.failing}


def _path(profile_id: str, store) -> Path:
    from jobsearch.storage import profile_document_path

    return profile_document_path(profile_id, HEALTH_FILENAME, store=store)


def _read(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    boards = data.get("boards") if isinstance(data, dict) else None
    return boards if isinstance(boards, dict) else {}


def _write(path: Path, boards: dict) -> None:
    payload = json.dumps({"version": 1, "boards": boards}, indent=1, sort_keys=True).encode("utf-8")
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(payload)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _from_dict(source_id: str, raw: dict) -> BoardHealth:
    return BoardHealth(source_id, raw.get("last_success"), raw.get("last_failure"),
                       raw.get("failure_kind"), int(raw.get("consecutive_failures") or 0))


def load_health(profile_id: str, *, store=None) -> dict:
    """``{source_id: BoardHealth}`` for the boards this profile has searched."""
    boards = _read(_path(profile_id, store))
    return {source_id: _from_dict(source_id, raw) for source_id, raw in boards.items()
            if isinstance(raw, dict)}


def record_run(profile_id: str, statuses: Iterable, *, store=None, now: Optional[datetime] = None) -> dict:
    """Fold one run's board statuses into the profile's health file."""
    stamp = (now or datetime.now(timezone.utc)).isoformat(timespec="seconds")
    path = _path(profile_id, store)
    with _LOCK:
        boards = _read(path)
        changed = False
        for status in statuses:
            state = status.state.value if hasattr(status.state, "value") else str(status.state)
            if state not in SUCCESS_STATES and state not in FAILURE_STATES:
                continue
            if state == "policy_blocked" and not getattr(status, "requests", 0):
                continue  # held before any request (a held family, a missing key): nothing failed
            raw = dict(boards.get(status.source_id) or {})
            if state in SUCCESS_STATES:
                raw["last_success"] = stamp
                raw["consecutive_failures"] = 0
            else:
                raw["last_failure"] = stamp
                raw["failure_kind"] = failure_kind(state, status.message)
                raw["consecutive_failures"] = int(raw.get("consecutive_failures") or 0) + 1
            boards[status.source_id] = raw
            changed = True
        if changed:
            _write(path, boards)
    return {source_id: _from_dict(source_id, raw) for source_id, raw in boards.items()}


def cache_ages(profile_id: str, *, store=None, now: Optional[datetime] = None) -> dict:
    """``{source_id: seconds}`` since the newest cached feed of each board was stored."""
    from jobsearch.service import FEED_CACHE_DIRNAME
    from jobsearch.storage import profile_document_path

    directory = profile_document_path(profile_id, FEED_CACHE_DIRNAME, store=store)
    now = now or datetime.now(timezone.utc)
    newest: dict = {}
    if not directory.is_dir():
        return {}
    for meta in directory.glob("*.meta.json"):
        try:
            data = json.loads(meta.read_text(encoding="utf-8"))
            stored = datetime.fromisoformat(data["stored_at"])
        except (OSError, ValueError, KeyError, TypeError):
            continue
        source_id = data.get("source_id")
        if isinstance(source_id, str) and (source_id not in newest or stored > newest[source_id]):
            newest[source_id] = stored
    return {source_id: max(0, int((now - stored).total_seconds())) for source_id, stored in newest.items()}
