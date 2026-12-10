"""Generation runs for ``/api/v2``: worker thread, buffered events, SSE, cancel (WP3).

A run is one call of ``bridge.run_generation_with_progress`` in a daemon thread. Its
events go into a WP1 :class:`EventLog`, which keeps every event with a rising ``seq``.
That buffer is what makes a run independent of who is watching:

* an SSE client reads ``log.since(seq)`` and then waits for more, so a reloaded page
  passes ``Last-Event-ID`` (or ``?after=``) and gets exactly the events it missed;
* a client that disconnects only stops its own generator; the thread, the log and the
  paid work it protects are untouched;
* ``cancel`` sets WP1's :class:`CancelToken`, which the pipeline checks before each
  provider call. A call already in flight finishes and is billed.

Runs live in this process's memory. A server restart loses the event buffer, never the
work: the application folder's ``generation_result.json`` remains the durable record.
At most one run per profile is active at a time.
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable, Dict, Iterator, List, Optional

from .errors import classify_run_error, logger

#: Seconds between SSE keep-alive comments while a run is quiet. Tests lower it.
KEEPALIVE_SECONDS = 15.0
#: Finished runs kept for reattach; the oldest finished run is dropped beyond this.
MAX_FINISHED_RUNS = 50
#: Suggested client reconnect delay, sent once as the SSE ``retry`` field.
RETRY_MS = 3000

TERMINAL_TYPES = frozenset({"done", "failed", "cancelled"})


class RunConflict(Exception):
    """A run is already active for this profile."""

    def __init__(self, run_id: str):
        super().__init__(run_id)
        self.run_id = run_id


@dataclass
class Run:
    run_id: str
    profile_id: str
    log: object  # services.generation_progress.EventLog
    token: object  # services.generation_progress.CancelToken
    created_at: str
    thread: Optional[threading.Thread] = None
    outcome: Optional[dict] = None
    done: threading.Event = field(default_factory=threading.Event)
    #: What a run keeps for later requests (a job search keeps its snapshot to page through).
    payload: Optional[object] = None
    #: Monotonic time the run ended, for the registry's age limit.
    finished_at: Optional[float] = None

    @property
    def finished(self) -> bool:
        return self.done.is_set()

    def last_seq(self) -> int:
        events = self.log.since(0)
        return events[-1]["seq"] if events else 0

    def status(self, *, include_events: bool = True) -> dict:
        return {
            "run_id": self.run_id,
            "profile_id": self.profile_id,
            "state": "finished" if self.finished else "running",
            "created_at": self.created_at,
            "cancel_requested": bool(self.token.cancelled),
            "last_seq": self.last_seq(),
            "outcome": self.outcome,
            "events": self.log.since(0) if include_events else [],
        }


def _outcome_dict(outcome) -> dict:
    details = getattr(outcome, "details", {}) or {}
    error = getattr(outcome, "error", "") or ""
    ok = bool(getattr(outcome, "ok", False))
    cancelled = bool(details.get("cancelled"))
    return {
        "ok": ok,
        "job_id": getattr(outcome, "job_id", None),
        "error": error,
        "error_code": None if ok else ("cancelled" if cancelled else classify_run_error(error)),
        "drafts_saved": bool(getattr(outcome, "drafts_saved", False)),
        "cancelled": cancelled,
        "summary": list(getattr(outcome, "summary", []) or []),
        "spend": details.get("spend"),
    }


class RunRegistry:
    """Every run this process has started, by id; thread-safe.

    Finished runs are kept for reattach, within limits: at most ``max_finished`` in all,
    at most ``per_profile`` per candidate and none older than ``ttl_seconds`` (``None``
    means no such limit). Pruning drops the run with its payload, so a job search's
    snapshot is released; a later request for it is a 404.
    """

    def __init__(self, *, max_finished: Optional[int] = None, per_profile: Optional[int] = None,
                 ttl_seconds: Optional[float] = None, clock: Callable[[], float] = time.monotonic) -> None:
        self._runs: Dict[str, Run] = {}
        self._lock = threading.Lock()
        self.max_finished = max_finished
        self.per_profile = per_profile
        self.ttl_seconds = ttl_seconds
        self.clock = clock

    def active_for(self, profile_id: str) -> Optional[Run]:
        with self._lock:
            return next((r for r in self._runs.values()
                         if r.profile_id == profile_id and not r.finished), None)

    def get(self, profile_id: str, run_id: str) -> Optional[Run]:
        """The run, only if it belongs to ``profile_id`` (no cross-candidate access)."""
        with self._lock:
            self._prune()
            run = self._runs.get(run_id)
        return run if run is not None and run.profile_id == profile_id else None

    def for_profile(self, profile_id: str) -> List[Run]:
        with self._lock:
            self._prune()
            runs = [r for r in self._runs.values() if r.profile_id == profile_id]
        return sorted(runs, key=lambda r: r.created_at, reverse=True)

    def __len__(self) -> int:
        with self._lock:
            return len(self._runs)

    def _prune(self) -> None:
        """Drop finished runs beyond the limits. Call with the lock held."""
        finished = sorted((r for r in self._runs.values() if r.finished and r.finished_at is not None),
                          key=lambda r: (r.finished_at, r.created_at))
        drop = set()
        if self.ttl_seconds is not None:
            now = self.clock()
            drop.update(r.run_id for r in finished if now - r.finished_at > self.ttl_seconds)
        if self.per_profile is not None:
            by_profile: Dict[str, List[Run]] = {}
            for run in finished:
                by_profile.setdefault(run.profile_id, []).append(run)
            for runs in by_profile.values():
                drop.update(r.run_id for r in runs[: max(0, len(runs) - self.per_profile)])
        limit = MAX_FINISHED_RUNS if self.max_finished is None else self.max_finished
        kept = [r for r in finished if r.run_id not in drop]
        drop.update(r.run_id for r in kept[: max(0, len(kept) - limit)])
        for run_id in drop:
            run = self._runs.pop(run_id, None)
            if run is not None:
                run.payload = None

    def start(self, profile_id: str, work: Callable[..., object], *,
              summarize: Callable[[object], dict] = _outcome_dict,
              crash_outcome: Optional[dict] = None) -> Run:
        """Start ``work(on_event=..., cancel_token=...)`` in a thread; raise :class:`RunConflict`.

        ``work`` is the bridge call with everything but the two run hooks bound. Its return
        value becomes ``run.outcome`` through ``summarize``. ``crash_outcome`` replaces the
        generation run's outcome when ``work`` raises.
        """
        from services.generation_progress import CancelToken, EventLog

        with self._lock:
            active = next((r for r in self._runs.values()
                           if r.profile_id == profile_id and not r.finished), None)
            if active is not None:
                raise RunConflict(active.run_id)
            self._prune()
            run = Run(
                run_id=uuid.uuid4().hex,
                profile_id=profile_id,
                log=EventLog(),
                token=CancelToken(),
                created_at=datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            )
            self._runs[run.run_id] = run

        def target() -> None:
            try:
                outcome = work(on_event=run.log.append, cancel_token=run.token)
                if isinstance(outcome, dict) and "payload" in outcome:
                    outcome = dict(outcome)
                    run.payload = outcome.pop("payload")
                run.outcome = summarize(outcome)
            except Exception as error:  # noqa: BLE001 - a run must always end with a terminal event
                logger.exception("Generation run %s crashed", run.run_id)
                message = "The run stopped because of an unexpected error. The details are in the server log."
                run.outcome = dict(crash_outcome) if crash_outcome is not None else {
                    "ok": False, "job_id": None, "error": message, "error_code": "internal_error",
                    "drafts_saved": False, "cancelled": False, "summary": [], "spend": None,
                }
                if not run.log.finished:
                    run.log.append({
                        "type": "failed", "seq": run.last_seq() + 1,
                        "at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                        "stage": None, "label": "", "attempt": None, "max_attempts": None,
                        "spend": None, "data": {"job_id": None, "drafts_saved": False, "error": message},
                    })
            finally:
                run.finished_at = self.clock()
                run.done.set()
                with self._lock:
                    self._prune()

        run.thread = threading.Thread(target=target, name=f"cvtailor-run-{run.run_id[:8]}", daemon=True)
        run.thread.start()
        return run


def format_event(event: dict) -> str:
    """One SSE message: ``id`` is the event's ``seq``, ``event`` its ``type``."""
    return f"id: {event['seq']}\nevent: {event['type']}\ndata: {json.dumps(event, separators=(',', ':'))}\n\n"


def event_stream(run: Run, after: int = 0, *, keepalive: Optional[float] = None) -> Iterator[str]:
    """SSE text for ``run``: buffered events after ``after``, then live ones, then stop.

    Ends after the terminal event. While the run is quiet it sends comment lines so
    proxies and the browser keep the connection open. A client that goes away simply
    stops iterating this generator; the run is not affected.
    """
    seq = max(0, int(after))
    yield f"retry: {RETRY_MS}\n\n"
    while True:
        wait = KEEPALIVE_SECONDS if keepalive is None else keepalive
        fresh = [e for e in run.log.wait(seq, timeout=wait) if e["seq"] > seq]
        for event in fresh:
            yield format_event(event)
            seq = event["seq"]
        if fresh and fresh[-1]["type"] in TERMINAL_TYPES:
            return
        if not fresh:
            if run.log.finished or (run.finished and not run.log.since(seq)):
                return
            yield ": keep-alive\n\n"


registry = RunRegistry()
#: Job searches (R7). Separate from generation runs, so a search never blocks a paid run.
#: Each finished search holds its whole result for paging, so only the latest few are kept,
#: and none for longer than :data:`SEARCH_RUN_TTL_SECONDS`.
SEARCH_RUNS_PER_PROFILE = 3
SEARCH_RUN_TTL_SECONDS = 30 * 60


def new_search_registry() -> RunRegistry:
    return RunRegistry(per_profile=SEARCH_RUNS_PER_PROFILE, ttl_seconds=SEARCH_RUN_TTL_SECONDS)


search_registry = new_search_registry()
