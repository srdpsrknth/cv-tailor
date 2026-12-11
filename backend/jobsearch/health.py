"""Per-board source health across runs (R32).

After every search that read boards, each board's outcome is recorded in the
profile's private ``job_source_health.json``: the last success, the last failure
(with its kind) and the number of failed runs in a row. After
:data:`FAILING_AFTER` failed runs in a row the board is *failing*: it stays in the
list and is still read, and the screen shows a fix hint. A run in which a board
was not attempted (cancelled, budget used up, served from cache, a link card or
a held family or a missing key, refused before any request) changes nothing.

Some outcomes say nothing about the board and are never counted against it: robots.txt
that could not be fetched at all (the network is down, or the run's deadline passed
first), the run's overall time limit, and a keyed API's request quota. A run in which
no board succeeded and every failure was "could not be reached" or a timeout is taken
as an outage of this computer's connection and records nothing.

The file is rewritten only when something other than a timestamp changes, or when the
stored timestamps are more than :data:`REWRITE_AFTER` old, so a synced private store
(OneDrive) sees few writes. Boards no longer configured are pruned.
Cache age comes from the feed cache's own metadata, so no URL or posting is stored here.
"""
from __future__ import annotations

import json
import os
import tempfile
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable, Optional

HEALTH_FILENAME = "job_source_health.json"
FAILING_AFTER = 3
#: Timestamp-only updates are written at most this often.
REWRITE_AFTER = timedelta(hours=1)

#: Board states that count as a successful read.
SUCCESS_STATES = frozenset({"ok", "partial"})
#: Board states that count as a failed run.
FAILURE_STATES = frozenset({"failed", "timeout", "rate_limited", "too_large", "policy_blocked"})

_LOCK = threading.Lock()


#: Kinds that may mean this computer is offline rather than that the board is broken.
OUTAGE_KINDS = frozenset({"unreachable", "timeout"})


def neutral_outcome(state: str, message: Optional[str], *, keyed: bool = False) -> bool:
    """True when an outcome says nothing about the board itself (see the module notes)."""
    text = (message or "").lower()
    if state == "policy_blocked" and "robots.txt could not be checked" in text:
        return True  # robots.txt was never fetched: offline, or the run's deadline came first
    if state == "timeout" and "overall time limit" in text:
        return True  # the search ran out of time, not this board
    if state == "rate_limited" and keyed:
        return True  # a keyed API's daily quota, not a broken board
    return False


def failure_kind(state: str, message: Optional[str]) -> str:
    """A stable kind for a failure, chosen from the board state and the engine's message."""
    text = (message or "").lower()
    if state == "policy_blocked":
        if "robots.txt is unavailable" in text or "html challenge" in text:
            return "robots_unavailable"
        return "robots" if "robots" in text else "policy"
    if state == "too_large":
        return "too_large"
    if state == "rate_limited":
        return "rate_limited"
    if state == "timeout":
        return "timeout"
    if "refused the key" in text:
        return "key_refused"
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


def _keyed(family: str) -> bool:
    from jobsearch.registry import SOURCE_REGISTRY

    registration = SOURCE_REGISTRY.get(family)
    return bool(registration and registration.capabilities.requires_key)


def _significant(boards: dict) -> dict:
    """What matters to the screen, without timestamps."""
    return {source_id: (raw.get("failure_kind"), int(raw.get("consecutive_failures") or 0),
                        bool(raw.get("last_success")), bool(raw.get("last_failure")))
            for source_id, raw in boards.items()}


def _stale(path: Path, now: datetime) -> bool:
    try:
        written = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
    except OSError:
        return True
    return now - written >= REWRITE_AFTER


def record_run(profile_id: str, statuses: Iterable, *, store=None, now: Optional[datetime] = None,
               configured: Optional[Iterable[str]] = None) -> dict:
    """Fold one run's board statuses into the profile's health file.

    ``configured`` (the profile's board ids) prunes boards that were removed.
    """
    now = now or datetime.now(timezone.utc)
    stamp = now.isoformat(timespec="seconds")
    path = _path(profile_id, store)
    outcomes = []
    for status in statuses:
        state = status.state.value if hasattr(status.state, "value") else str(status.state)
        if state not in SUCCESS_STATES and state not in FAILURE_STATES:
            continue
        if state == "policy_blocked" and not getattr(status, "requests", 0):
            continue  # held before any request (a held family, a missing key): nothing failed
        if neutral_outcome(state, status.message, keyed=_keyed(getattr(status, "family", ""))):
            continue
        kind = None if state in SUCCESS_STATES else failure_kind(state, status.message)
        outcomes.append((status.source_id, kind))
    if outcomes and all(kind in OUTAGE_KINDS for _, kind in outcomes):
        outcomes = []  # nothing could be reached: this computer's connection, not the boards
    with _LOCK:
        before = _read(path)
        boards = {k: dict(v) for k, v in before.items() if isinstance(v, dict)}
        if configured is not None:
            keep = set(configured)
            boards = {k: v for k, v in boards.items() if k in keep}
        for source_id, kind in outcomes:
            raw = boards.setdefault(source_id, {})
            if kind is None:
                raw["last_success"] = stamp
                raw["consecutive_failures"] = 0
            else:
                raw["last_failure"] = stamp
                raw["failure_kind"] = kind
                raw["consecutive_failures"] = int(raw.get("consecutive_failures") or 0) + 1
        if boards != before and (_significant(boards) != _significant(before) or _stale(path, now)):
            _write(path, boards)
        else:
            boards = before
    return {source_id: _from_dict(source_id, raw) for source_id, raw in boards.items() if isinstance(raw, dict)}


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
