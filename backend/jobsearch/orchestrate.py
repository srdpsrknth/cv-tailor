"""Fetch every selected board concurrently, each isolated from the others (R4, D2).

Every board gets exactly one :class:`jobsearch.contract.BoardStatus`. A board that
fails, times out, runs out of budget or is refused by policy keeps its own state
and never stops another board from being read. Results come back in config order,
whatever order the workers finish in, so a search is deterministic.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Callable, Mapping, Optional, Sequence

from jobsearch.contract import (
    BoardAdapter,
    BoardFetch,
    BoardState,
    BoardStatus,
    FetchError,
    ProviderQuery,
)
from jobsearch.fetch import RunFetcher

LINK_ONLY_FAMILIES = frozenset({"workday_link"})


@dataclass(frozen=True)
class BoardOutcome:
    """One board's status and the postings it produced."""

    entry: object
    status: BoardStatus
    jobs: tuple = ()


def _status(entry, state: BoardState, **values) -> BoardStatus:
    return BoardStatus(source_id=entry.source_id, family=entry.family,
                       label=entry.label, state=state, **values)


def _run_board(entry, adapter: BoardAdapter, fetcher: RunFetcher,
               hint: ProviderQuery) -> BoardOutcome:
    ctx = fetcher.context(entry.source_id, adapter.capabilities.cache)
    try:
        if fetcher.cancel.is_set():
            return BoardOutcome(entry, _status(entry, BoardState.CANCELLED,
                                               message="the search was cancelled"))
        result = adapter.fetch(entry, ctx, hint)
        if not isinstance(result, BoardFetch):
            raise TypeError("adapter did not return a BoardFetch")
        jobs = tuple(result.jobs)
        ctx.commit_cache()
        notes = tuple(result.notes)
        if ctx.served_from_cache:
            state, complete = BoardState.CACHED, False
        elif ctx.cache_hits:
            state, complete = BoardState.PARTIAL, False
            notes += ("Some pages came from the feed cache.",)
        elif result.complete and adapter.capabilities.full_inventory:
            state, complete = BoardState.OK, True
        else:
            state, complete = BoardState.PARTIAL, False
        return BoardOutcome(entry, _status(
            entry, state, jobs=len(jobs), raw_records=result.raw_records,
            requests=ctx.requests, complete=complete, notes=notes,
        ), jobs)
    except FetchError as error:
        return BoardOutcome(entry, _status(
            entry, error.state, requests=ctx.requests, message=error.message,
            retry_at=getattr(error, "retry_at", None),
        ))
    except Exception as error:  # noqa: BLE001 - one board never takes the run down
        return BoardOutcome(entry, _status(
            entry, BoardState.FAILED, requests=ctx.requests,
            message=f"the {entry.family} adapter failed ({type(error).__name__})",
        ))
    finally:
        ctx.finish()


def fetch_boards(
    entries: Sequence,
    adapters: Mapping[str, BoardAdapter],
    fetcher: RunFetcher,
    hint: ProviderQuery = ProviderQuery(),
    *,
    progress: Optional[Callable[[BoardStatus], None]] = None,
) -> list:
    """Fetch ``entries`` and return one :class:`BoardOutcome` per entry, in order."""
    outcomes: dict = {}
    runnable = []
    for index, entry in enumerate(entries):
        if entry.family in LINK_ONLY_FAMILIES:
            outcomes[index] = BoardOutcome(entry, _status(
                entry, BoardState.LINK_ONLY, message="link card; never fetched"))
            continue
        adapter = adapters.get(entry.family)
        if adapter is None:
            outcomes[index] = BoardOutcome(entry, _status(
                entry, BoardState.UNSUPPORTED,
                message=f"no {entry.family} connector is available yet"))
            continue
        reason = adapter.unavailable_reason(entry)
        if reason:
            outcomes[index] = BoardOutcome(entry, _status(
                entry, BoardState.POLICY_BLOCKED, message=reason))
            continue
        runnable.append((index, entry, adapter))

    for outcome in outcomes.values():
        if progress:
            progress(outcome.status)

    fetcher.register_boards(len(runnable))
    if runnable:
        workers = min(fetcher.policy.max_in_flight, len(runnable))
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="jobsearch") as pool:
            futures = [
                (index, pool.submit(_run_board, entry, adapter, fetcher, hint))
                for index, entry, adapter in runnable
            ]
            for index, future in futures:
                outcome = future.result()
                outcomes[index] = outcome
                if progress:
                    progress(outcome.status)
    return [outcomes[index] for index in range(len(entries))]
