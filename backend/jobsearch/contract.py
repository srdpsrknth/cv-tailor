"""The connector→engine contract of the job-search engine (R2, R4, R6, R9, R25).

Published by WP3 before the engine, so WP4 can build connectors in parallel. This
module is data and protocols only. It has no network, filesystem or matching code.

Ownership (recorded in ``docs/HANDOFF-JOB-SEARCH.md``):

* WP3 owns this module, :mod:`models.job` and the normalisation seam
  (:func:`jobsearch.normalize.annotate`). WP4 may *extend* the normalisation
  helpers' bodies (country inference, language detection) but keeps their
  signatures. Changes to the shapes here go through WP3.
* WP4 owns the adapters (``backend/jobsearch/sources/``) and the registry. Until
  the registry exists, :mod:`jobsearch.adapters` holds interim adapters that wrap
  the legacy normalisers for the six existing families.

The contract
------------

A **board** is one validated :data:`jobsearch.config.SourceEntry`. For every
enabled board the engine looks up the adapter for ``entry.family`` and calls
:meth:`BoardAdapter.fetch` once, on a worker thread, with a :class:`FetchContext`.
The adapter makes every request through that context, never through its own
client. The context enforces the run's budget, per-host pacing, timeouts, the
size cap, 429/Retry-After handling, the feed cache and cancellation, and raises a
:class:`FetchError` subclass when it refuses or fails. An adapter lets those
errors propagate. The engine turns them into a per-board :class:`BoardState`, so a
failing board never aborts another (R4).

The **normalised job shape** is :class:`models.job.Job`, with these rules:

* ``Job.source`` is the board's ``source_id`` from the config (for example
  ``"personio:acme"``), so postings from two tenants of one family never collide.
  :attr:`models.job.Job.family` derives the family from it.
* ``Job.source_id`` is the provider's own posting id, unique within the board.
* ``Job.url`` is the canonical public posting URL built only from validated
  components (R1, D13), or ``""`` when no stable URL exists.
* Country, city, region, postal code, employment type and remote flag are
  :class:`models.job.JobField` values with honest provenance. An adapter never
  guesses: inference (R8) happens in the shared normalisation seam with
  ``INFERRED`` provenance.
* ``description`` is plain text. :attr:`models.job.Job.description_kind` says
  whether it is the full text, a provider snippet or absent (R19).
* ``attribution`` names the provider for aggregator results that must credit it.

An adapter returns a :class:`BoardFetch`. ``raw_records`` counts the records the
payload contained, so the funnel can report postings that failed to normalise.
``complete`` is ``True`` only for a full fresh inventory of the board; a
query-scoped aggregator window, a page cap or a truncated feed is incomplete and
never drives expiry (R17).

Adapters must not filter by the user's query. :class:`ProviderQuery` is a coarse
retrieval hint for providers whose API is query-scoped (aggregators); ATS feeds
ignore it and return the whole board. All filtering, eligibility and ranking
happen once, in the shared pipeline (R13, D6).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Literal, Optional, Protocol, runtime_checkable

from models.job import Job


CONTRACT_VERSION = 1


# --- what an adapter declares ------------------------------------------------------------

CachePolicy = Literal["disk", "memory", "none"]


@dataclass(frozen=True)
class AdapterCapabilities:
    """What one family can do, declared once and trusted by the engine (R2).

    The registry (WP4) adds the policy verdict, evidence date and official quota.
    These are the fields the engine itself reads.
    """

    #: Filters the provider applies server-side from :class:`ProviderQuery`.
    #: Everything else is filtered locally. ATS feeds declare none.
    server_filters: frozenset = frozenset()
    #: ``True`` when one successful fetch returns the board's whole inventory.
    full_inventory: bool = True
    #: Most pages the adapter requests for one board in one run.
    max_pages: int = 1
    #: Where the engine may keep the feed (ADR 0033 §3). ``"memory"`` is for
    #: sources whose terms permit only transient viewing (Arbeitnow).
    cache: CachePolicy = "disk"
    #: Whether a key from ``.env`` is needed.
    requires_key: bool = False
    #: Whether results must carry provider attribution.
    requires_attribution: bool = False


@dataclass(frozen=True)
class ProviderQuery:
    """A coarse retrieval hint for query-scoped providers. Never a filter."""

    terms: tuple = ()
    country: Optional[str] = None
    city: Optional[str] = None
    remote_only: bool = False


@dataclass(frozen=True)
class BoardFetch:
    """What an adapter returns for one board."""

    jobs: tuple = ()
    #: Records the payload contained before normalisation.
    raw_records: int = 0
    #: ``True`` only for a full, fresh inventory of the board.
    complete: bool = True
    #: Short, user-facing notes, e.g. "page cap of 5 reached".
    notes: tuple = ()

    @property
    def parse_errors(self) -> int:
        return max(0, self.raw_records - len(self.jobs))


# --- what the engine provides --------------------------------------------------------------

@runtime_checkable
class FetchContext(Protocol):
    """The engine-owned HTTP access an adapter uses for one board."""

    #: The board being fetched; adapters may read it for logging or notes.
    source_id: str

    def get(self, url: str, *, headers: Optional[dict] = None):
        """Return an :class:`services.job_http.HttpResponse` with status 200.

        Raises :class:`FetchError` for every refusal or failure, including a
        non-200 status after the engine's retry handling.
        """

    def get_json(self, url: str, *, headers: Optional[dict] = None):
        """Like :meth:`get`, parsed as JSON. Malformed JSON raises :class:`MalformedPayload`."""

    def get_text(self, url: str, *, headers: Optional[dict] = None) -> str:
        """Like :meth:`get`, decoded as UTF-8 text."""

    def may_fetch_more(self) -> bool:
        """``False`` once fair scheduling wants this board to stop paging (R4)."""


@runtime_checkable
class BoardAdapter(Protocol):
    """One source family. Implemented by WP4's adapters and the interim ones."""

    family: str
    capabilities: AdapterCapabilities

    def unavailable_reason(self, entry) -> Optional[str]:
        """Why this board cannot be fetched now (policy hold, missing key, not
        opted in), or ``None``. Checked before any request."""

    def fetch(self, entry, ctx: FetchContext, hint: ProviderQuery) -> BoardFetch:
        """Fetch one board through ``ctx`` and normalise it. Let
        :class:`FetchError` propagate."""


# --- failures the context raises -------------------------------------------------------------

class FetchError(Exception):
    """Base class. ``state`` is the board state the engine records for it."""

    state: "BoardState"

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class BudgetExhausted(FetchError):
    """The run's request budget is spent (R4)."""


class RateLimited(FetchError):
    """The host returned 429/503 and asked for a wait the run cannot afford."""

    def __init__(self, message: str, retry_at: Optional[datetime] = None):
        super().__init__(message)
        self.retry_at = retry_at


class FetchTimeout(FetchError):
    """The request exceeded its deadline across connect, redirects and body."""


class TooLarge(FetchError):
    """The decoded body exceeded the size cap (R4)."""


class HttpStatusError(FetchError):
    """A non-200 response after retry handling."""

    def __init__(self, message: str, status: int):
        super().__init__(message)
        self.status = status


class MalformedPayload(FetchError):
    """The body could not be parsed as the format the adapter expected."""


class TransportFailure(FetchError):
    """The host could not be reached."""


class PolicyBlocked(FetchError):
    """Source policy forbids this request (ADR 0008)."""


class Cancelled(FetchError):
    """The run was cancelled (R7)."""


# --- per-board state in a result -------------------------------------------------------------

class BoardState(str, Enum):
    """The outcome for one board. Every board in a run gets exactly one (R4)."""

    #: Fresh, full inventory.
    OK = "ok"
    #: Served from the feed cache (R5). Useful for ranking, never for expiry.
    CACHED = "cached"
    #: Some postings were read, but not the full inventory.
    PARTIAL = "partial"
    #: The adapter or provider failed.
    FAILED = "failed"
    TIMEOUT = "timeout"
    RATE_LIMITED = "rate_limited"
    TOO_LARGE = "too_large"
    #: Source policy or a missing key or opt-in prevented the request.
    POLICY_BLOCKED = "policy_blocked"
    #: The run's request budget ran out before this board.
    BUDGET_SKIPPED = "budget_skipped"
    CANCELLED = "cancelled"
    #: No adapter is available yet for this family (for example before WP4).
    UNSUPPORTED = "unsupported"
    #: A link card: shown to the user, never fetched (Workday).
    LINK_ONLY = "link_only"


BudgetExhausted.state = BoardState.BUDGET_SKIPPED
RateLimited.state = BoardState.RATE_LIMITED
FetchTimeout.state = BoardState.TIMEOUT
TooLarge.state = BoardState.TOO_LARGE
HttpStatusError.state = BoardState.FAILED
MalformedPayload.state = BoardState.FAILED
TransportFailure.state = BoardState.FAILED
PolicyBlocked.state = BoardState.POLICY_BLOCKED
Cancelled.state = BoardState.CANCELLED
FetchError.state = BoardState.FAILED


@dataclass(frozen=True)
class BoardStatus:
    """One board's line in a search result (R4)."""

    source_id: str
    family: str
    label: str
    state: BoardState
    #: Postings normalised from this board.
    jobs: int = 0
    raw_records: int = 0
    requests: int = 0
    message: Optional[str] = None
    retry_at: Optional[datetime] = None
    #: ``True`` only for a fresh, complete inventory (never for a cache hit).
    complete: bool = False
    notes: tuple = field(default_factory=tuple)

    def as_dict(self) -> dict:
        return {
            "source_id": self.source_id,
            "family": self.family,
            "label": self.label,
            "state": self.state.value,
            "jobs": self.jobs,
            "raw_records": self.raw_records,
            "requests": self.requests,
            "message": self.message,
            "retry_at": self.retry_at.isoformat() if self.retry_at else None,
            "complete": self.complete,
            "notes": list(self.notes),
        }


__all__ = [
    "AdapterCapabilities", "BoardAdapter", "BoardFetch", "BoardState", "BoardStatus",
    "BudgetExhausted", "CONTRACT_VERSION", "CachePolicy", "Cancelled", "FetchContext",
    "FetchError", "FetchTimeout", "HttpStatusError", "Job", "MalformedPayload",
    "PolicyBlocked", "ProviderQuery", "RateLimited", "TooLarge", "TransportFailure",
]
