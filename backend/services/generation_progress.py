"""Structured progress events and cooperative cancellation for a generation run (WP1).

``tailor_documents`` has always reported progress through ``status_callback(str)``:
three free-text messages, enough for a terminal and nothing a UI can lay out. This
module adds a **second, structured** channel next to it. The string channel is not
changed -- the CLI keeps printing exactly what it printed before -- and the structured
channel is optional, so a caller that does not ask for events pays nothing.

Three things live here:

* :class:`ProgressEvent` -- one event, plain data (``as_dict`` is JSON-ready). The
  shapes are listed in :data:`EVENT_TYPES` and :data:`STAGES`, so an API layer can
  publish them as a schema rather than re-deriving them.
* :class:`CancelToken` -- a cooperative cancel. The pipeline checks it **before each
  paid provider call** (and before each local layout attempt), so a cancel never
  interrupts a call that is already being billed and never starts another one.
* :class:`EventLog` -- an append-only, thread-safe record of one run's events with
  monotonically increasing ``seq`` numbers, so a reconnecting client can ask for
  "everything after the last event I saw" (the SSE ``Last-Event-ID`` pattern).

Spend is reported **honestly**: every spend snapshot says how much of the figure the
provider reported itself and how much was priced from the local table
(:mod:`services.pricing`), and labels the total ``reported``, ``estimated``,
``mixed`` or ``none`` accordingly (CAPABILITIES.md section 5, invariant 12).

Nothing here makes a provider call or touches the filesystem.
"""
from __future__ import annotations

import contextlib
import contextvars
import logging
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable, Iterator, List, Optional

logger = logging.getLogger(__name__)

#: Event types. Every event has exactly one of these as ``type``.
EVENT_TYPES = {
    "stage": "The run entered a named stage (see STAGES).",
    "cache": "The cache was consulted; data.hit says whether a stored generation is reused.",
    "spend": "A paid provider call finished; spend holds the running total for this run.",
    "done": "The run finished and the documents were saved.",
    "failed": "The run failed; data.drafts_saved says whether editable drafts were kept.",
    "cancelled": "The run stopped at the user's request before its next paid call.",
}

#: Stage names, in the order a fresh run usually reaches them. ``attempt`` and
#: ``max_attempts`` on a stage event count that stage's own loop: validation attempts
#: for drafting, layout attempts for ``layout_attempt`` and ``shortening``.
STAGES = {
    "reading_posting": "Reading the posting",
    "checking_cache": "Checking for a stored generation",
    "drafting_cv": "Drafting CV",
    "validating_cv": "Validating CV",
    "drafting_cover_letter": "Drafting cover letter",
    "validating_cover_letter": "Validating cover letter",
    "layout_attempt": "Rendering CV PDF",
    "shortening": "Shortening CV",
    "rendering_cover_letter": "Rendering cover letter (Word and PDF)",
    "rendering_autofill": "Rendering autofill CV (Word and text)",
    "saving": "Saving the application",
}

#: Stages whose next step is a paid provider call.
PAID_STAGES = frozenset({"drafting_cv", "drafting_cover_letter", "shortening"})

#: Terminal event types: no event follows one of these in the same run.
TERMINAL_TYPES = frozenset({"done", "failed", "cancelled"})


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


@dataclass(frozen=True)
class ProgressEvent:
    """One structured progress event. Plain data; see :meth:`as_dict`."""

    type: str
    seq: int
    at: str
    stage: Optional[str] = None
    label: str = ""
    attempt: Optional[int] = None
    max_attempts: Optional[int] = None
    spend: Optional[dict] = None
    data: dict = field(default_factory=dict)

    @property
    def terminal(self) -> bool:
        return self.type in TERMINAL_TYPES

    def as_dict(self) -> dict:
        """JSON-ready form. Keys are always present so a client can rely on them."""
        return {
            "type": self.type,
            "seq": self.seq,
            "at": self.at,
            "stage": self.stage,
            "label": self.label,
            "attempt": self.attempt,
            "max_attempts": self.max_attempts,
            "spend": dict(self.spend) if self.spend is not None else None,
            "data": dict(self.data),
        }


# --- spend ----------------------------------------------------------------------------


def spend_snapshot(service, config=None) -> dict:
    """What this run has spent so far, with its provenance stated.

    Read from the :class:`~services.llm_service.LLMService` the run owns. ``usd`` is
    the service's own running total (the figure the cost cap is enforced against);
    ``reported_usd``/``estimated_usd`` split it by where each call's price came from.
    A service double without these counters reads as zero calls, ``source: none``.
    """
    records = getattr(service, "call_records", None)
    records = records if isinstance(records, list) else []
    reported = sum(
        float(r.get("cost_usd") or 0.0) for r in records if r.get("cost_source") == "reported"
    )
    estimated = sum(
        float(r.get("cost_usd") or 0.0) for r in records if r.get("cost_source") != "reported"
    )
    calls = getattr(service, "calls_made", None)
    calls = calls if isinstance(calls, int) else len(records)
    spent = getattr(service, "spent_usd", None)
    usd = float(spent) if isinstance(spent, (int, float)) else reported + estimated
    reported_calls = sum(1 for r in records if r.get("cost_source") == "reported")
    estimated_calls = len(records) - reported_calls
    if not calls:
        source = "none"
    elif reported_calls and estimated_calls:
        source = "mixed"
    elif reported_calls:
        source = "reported"
    else:
        source = "estimated"
    label = {
        "none": "No paid calls yet",
        "reported": f"${usd:.4f} reported by the provider",
        "estimated": f"~${usd:.4f} estimated from the price table",
        "mixed": (
            f"${usd:.4f}: ${reported:.4f} reported by the provider, "
            f"~${estimated:.4f} estimated from the price table"
        ),
    }[source]
    cap = getattr(config, "max_cost_usd", None) if config is not None else None
    return {
        "usd": round(usd, 6),
        "calls": calls,
        "reported_usd": round(reported, 6),
        "estimated_usd": round(estimated, 6),
        "source": source,
        "is_estimate": source in ("estimated", "mixed"),
        "label": label,
        "cap_usd": cap if isinstance(cap, (int, float)) else None,
    }


# --- cancellation ---------------------------------------------------------------------


class GenerationCancelled(Exception):
    """Raised inside the pipeline when a :class:`CancelToken` is set.

    Deliberately **not** a ``ValueError``: callers that turn validation failures into
    "Generation failed" must be able to tell a user's cancel apart. ``spend`` and
    ``job_id`` are filled in by ``tailor_documents`` before it re-raises, so a caller
    that catches this knows what was spent and where the drafts are.
    """

    def __init__(self, stage: Optional[str] = None, reason: str = ""):
        self.stage = stage
        self.reason = reason or "Cancelled by the user."
        self.spend: Optional[dict] = None
        self.job_id: Optional[str] = None
        self.drafts_saved: bool = False
        where = f" before {STAGES.get(stage, stage).lower()}" if stage else ""
        super().__init__(f"{self.reason.rstrip('.')}{where}. No further paid calls were made.")


class CancelToken:
    """A cooperative cancel flag shared between the caller and one run.

    ``cancel()`` may be called from any thread. The pipeline only *checks* the flag at
    safe points -- before each paid provider call and before each layout attempt -- so
    a call already in flight finishes, is recorded and is paid for, and nothing after
    it starts.
    """

    def __init__(self) -> None:
        self._event = threading.Event()
        self.reason = ""

    def cancel(self, reason: str = "") -> None:
        self.reason = reason or self.reason
        self._event.set()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    @property
    def event(self) -> threading.Event:
        """The flag itself, for code that waits on a ``threading.Event`` (job search, R7)."""
        return self._event

    def raise_if_cancelled(self, stage: Optional[str] = None) -> None:
        if self._event.is_set():
            raise GenerationCancelled(stage, self.reason)


# --- the reporter the pipeline talks to ----------------------------------------------


class ProgressReporter:
    """Turns pipeline milestones into :class:`ProgressEvent` objects.

    The pipeline holds one of these whether or not a caller asked for events; with no
    callback and no token every method is a cheap no-op, which keeps the default path
    identical to the pre-WP1 one.

    A callback that raises is **logged and ignored**: a broken subscriber (a closed
    browser tab, say) must not abort a run that has already been paid for. Cancelling
    is what the token is for.
    """

    def __init__(
        self,
        callback: Optional[Callable[[ProgressEvent], None]] = None,
        cancel_token: Optional[CancelToken] = None,
        *,
        service=None,
        config=None,
    ) -> None:
        self.callback = callback
        self.cancel_token = cancel_token
        self.service = service
        self.config = config
        self._seq = 0
        self._lock = threading.Lock()
        #: Which layout attempt the current shortening belongs to, for its events.
        self._layout_context: dict = {}

    @property
    def active(self) -> bool:
        return self.callback is not None

    def spend(self) -> dict:
        return spend_snapshot(self.service, self.config)

    def check_cancel(self, stage: Optional[str] = None) -> None:
        if self.cancel_token is not None:
            self.cancel_token.raise_if_cancelled(stage)

    def emit(
        self,
        type: str,
        *,
        stage: Optional[str] = None,
        label: str = "",
        attempt: Optional[int] = None,
        max_attempts: Optional[int] = None,
        spend: Optional[dict] = None,
        data: Optional[dict] = None,
    ) -> Optional[ProgressEvent]:
        if self.callback is None:
            return None
        if type not in EVENT_TYPES:
            raise ValueError(f"Unknown progress event type {type!r}.")
        if stage is not None and stage not in STAGES:
            raise ValueError(f"Unknown progress stage {stage!r}.")
        with self._lock:
            self._seq += 1
            seq = self._seq
        event = ProgressEvent(
            type=type,
            seq=seq,
            at=_now(),
            stage=stage,
            label=label or (STAGES.get(stage, "") if stage else ""),
            attempt=attempt,
            max_attempts=max_attempts,
            spend=spend,
            data=dict(data or {}),
        )
        try:
            self.callback(event)
        except Exception:  # noqa: BLE001 -- a subscriber must never fail a paid run
            logger.warning("A progress subscriber raised; continuing the run.", exc_info=True)
        return event

    def stage(self, stage: str, *, attempt=None, max_attempts=None, label="", **data):
        return self.emit(
            "stage", stage=stage, label=label, attempt=attempt,
            max_attempts=max_attempts, data=data,
        )

    def spent(self, **data):
        if self.callback is None:
            return None
        return self.emit("spend", spend=self.spend(), data=data)

    # --- hooks called by ``DocumentGenerator`` around each provider call -------------

    @staticmethod
    def _call_stages(kind: str, shortening: bool) -> tuple:
        if shortening:
            drafting = "shortening"
        else:
            drafting = "drafting_cv" if kind == "cv" else "drafting_cover_letter"
        return drafting, ("validating_cv" if kind == "cv" else "validating_cover_letter")

    def start_shortening(self, attempt: int, max_attempts: int, page_count: int) -> None:
        """A layout retry is about to be requested for layout attempt ``attempt``."""
        self._layout_context = {
            "attempt": attempt, "max_attempts": max_attempts, "page_count": page_count,
        }
        self.check_cancel("shortening")
        self.stage("shortening", **self._layout_context)

    def before_call(self, kind: str, shortening: bool, number: int, max_number: int) -> None:
        """Check the cancel, then announce validation attempt ``number`` of a call.

        Raises :class:`GenerationCancelled` *before* the call, so a call that has
        started is always recorded and paid for, and nothing after a cancel is sent.
        A shortening's first attempt was already announced by :meth:`start_shortening`.
        """
        drafting, _ = self._call_stages(kind, shortening)
        self.check_cancel(drafting)
        if not shortening:
            self.stage(drafting, attempt=number, max_attempts=max_number)
        elif number > 1:
            self.stage(
                drafting, **self._layout_context,
                validation_attempt=number, max_validation_attempts=max_number,
            )

    def after_call(self, kind: str, shortening: bool, number: int, max_number: int) -> None:
        """Report the spend of the call that just returned, then its validation."""
        _, validating = self._call_stages(kind, shortening)
        self.spent(component=kind, task="layout_retry" if shortening else kind)
        self.stage(validating, attempt=number, max_attempts=max_number)


#: A reporter that does nothing (no callback, no token). Shared; holds no run state
#: except the layout context, which it never emits.
NULL_REPORTER = ProgressReporter()


# --- ambient binding (for callers that cannot pass arguments through) -----------------

_ACTIVE: contextvars.ContextVar = contextvars.ContextVar("cvtailor_generation_progress", default=None)


@contextlib.contextmanager
def observe(
    on_event: Optional[Callable[[ProgressEvent], None]] = None,
    cancel_token: Optional[CancelToken] = None,
) -> Iterator[None]:
    """Bind a callback and token for ``tailor_documents`` calls in this context.

    Exists so ``services.app_bridge`` can offer progress and cancel by **adding** a
    function around the existing ``run_generation`` rather than editing it (WP0 edits
    the bridge in parallel). Explicit ``progress_callback``/``cancel_token`` arguments
    to ``tailor_documents`` always win over a bound one. The binding is a
    ``contextvars`` value, so it is per thread and per task: two runs in two worker
    threads cannot see each other's callback.
    """
    token = _ACTIVE.set((on_event, cancel_token))
    try:
        yield
    finally:
        _ACTIVE.reset(token)


def bound() -> tuple:
    """The ``(on_event, cancel_token)`` bound by :func:`observe`, or ``(None, None)``."""
    return _ACTIVE.get() or (None, None)


# --- an event log for reattach --------------------------------------------------------


class EventLog:
    """Append-only record of one run's events, safe to read from other threads.

    Use :meth:`append` as the run's ``progress_callback``. A reader that reconnects
    passes the last ``seq`` it saw to :meth:`since` (or :meth:`wait`), which is how an
    SSE endpoint can honour ``Last-Event-ID`` without the run knowing who is watching.
    """

    def __init__(self) -> None:
        self._events: List[dict] = []
        self._condition = threading.Condition()

    def append(self, event) -> None:
        """Record a :class:`ProgressEvent` or its ``as_dict`` form (the bridge's)."""
        record = dict(event) if isinstance(event, dict) else event.as_dict()
        with self._condition:
            self._events.append(record)
            self._condition.notify_all()

    __call__ = append

    def since(self, seq: int = 0) -> List[dict]:
        with self._condition:
            return [e for e in self._events if e["seq"] > seq]

    @property
    def finished(self) -> bool:
        with self._condition:
            return bool(self._events) and self._events[-1]["type"] in TERMINAL_TYPES

    def wait(self, seq: int = 0, timeout: Optional[float] = None) -> List[dict]:
        """Events after ``seq``, blocking up to ``timeout`` seconds until one exists."""
        with self._condition:
            self._condition.wait_for(
                lambda: any(e["seq"] > seq for e in self._events)
                or (bool(self._events) and self._events[-1]["type"] in TERMINAL_TYPES),
                timeout=timeout,
            )
            return [e for e in self._events if e["seq"] > seq]


def describe_events() -> dict:
    """The event vocabulary as plain data, for an API schema or a UI legend."""
    return {
        "types": dict(EVENT_TYPES),
        "stages": dict(STAGES),
        "paid_stages": sorted(PAID_STAGES),
        "terminal_types": sorted(TERMINAL_TYPES),
        "fields": [
            "type", "seq", "at", "stage", "label", "attempt", "max_attempts", "spend", "data",
        ],
        "spend_fields": [
            "usd", "calls", "reported_usd", "estimated_usd", "source", "is_estimate",
            "label", "cap_usd",
        ],
    }
