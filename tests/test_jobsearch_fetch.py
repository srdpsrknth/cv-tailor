"""R4, R5: concurrent fetching, isolation, budget, pacing, 429 handling, cache.

Covers defects D2 (one failure or the budget ends a whole source) and D10 (429 and
Retry-After ignored). Offline: RecordingTransport and a fake clock (R25).
"""
from __future__ import annotations

import json
import threading
from datetime import timedelta

import pytest

from jobsearch.adapters import default_adapters
from jobsearch.config import endpoint_for_source, parse_source_spec
from jobsearch.contract import BoardState
from jobsearch.fetch import FakeClock, FeedCache, FetchPolicy, RunFetcher, parse_retry_after
from jobsearch.orchestrate import fetch_boards
from jobsearch_support import (
    arbeitnow_entry,
    arbeitnow_page,
    greenhouse_entry,
    greenhouse_posting,
    lever_entry,
    lever_posting,
    personio_entry,
    personio_xml,
    status,
    transport_for,
)

ARBEITNOW = endpoint_for_source(arbeitnow_entry())


def run(entries, transport, *, clock=None, policy=None, cache=None, refresh=False,
        cancel=None, adapters=None):
    clock = clock or FakeClock()
    fetcher = RunFetcher(transport, policy=policy or FetchPolicy(), clock=clock,
                         cache=cache, refresh=refresh, cancel=cancel)
    outcomes = fetch_boards(entries, adapters or default_adapters(), fetcher)
    return outcomes, fetcher


def states(outcomes):
    return [outcome.status.state for outcome in outcomes]


def test_d2_r4_a_failing_board_never_hides_the_others():
    good, bad, also_good = lever_entry("good-board"), lever_entry("bad-board"), personio_entry()
    transport = transport_for({
        good: [lever_posting("a1", "Data Analyst")],
        bad: status(500),
        also_good: personio_xml(("11", "Clinical Data Manager", "Munich", "Trials.")),
    })
    outcomes, _ = run([good, bad, also_good], transport)
    assert states(outcomes) == [BoardState.OK, BoardState.FAILED, BoardState.OK]
    assert [len(outcome.jobs) for outcome in outcomes] == [1, 0, 1]
    assert "HTTP 500" in outcomes[1].status.message
    assert outcomes[2].jobs[0].url == "https://sample-team.jobs.personio.de/job/11"
    assert outcomes[2].jobs[0].source == "personio:sample-team"


def test_d2_r4_malformed_payloads_and_adapter_crashes_stay_isolated():
    broken, crash, good = lever_entry("broken"), greenhouse_entry("crash"), lever_entry("fine")
    transport = transport_for({broken: "not json", crash: {"jobs": "oops"},
                               good: [lever_posting("x", "Analyst")]})
    outcomes, _ = run([broken, crash, good], transport)
    assert states(outcomes) == [BoardState.FAILED, BoardState.FAILED, BoardState.OK]
    assert "JSON" in outcomes[0].status.message


def test_d2_r4_budget_exhaustion_skips_only_the_boards_it_cannot_reach():
    boards = [lever_entry(f"board-{index}") for index in range(3)]
    transport = transport_for({board: [lever_posting(f"p{index}", "Analyst")]
                               for index, board in enumerate(boards)})
    outcomes, fetcher = run(boards, transport,
                            policy=FetchPolicy(request_budget=2, max_in_flight=1))
    assert states(outcomes) == [BoardState.OK, BoardState.OK, BoardState.BUDGET_SKIPPED]
    assert sum(len(outcome.jobs) for outcome in outcomes) == 2
    assert fetcher.requests_made == 2


def test_r4_fair_scheduling_gives_every_board_its_first_request():
    """A paged board stops paging so later boards still get read (ADR 0033 §3)."""
    paged = arbeitnow_entry()
    small = [lever_entry("small-a"), lever_entry("small-b")]
    responses = {f"{ARBEITNOW}?page={page}": arbeitnow_page(
        (f"slug-{page}", "Analyst", "Berlin", "text")) for page in range(1, 6)}
    responses.update({board: [lever_posting(board.token, "Analyst")] for board in small})
    outcomes, fetcher = run([paged, *small], transport_for(responses),
                            policy=FetchPolicy(request_budget=3, max_in_flight=1))
    assert states(outcomes) == [BoardState.PARTIAL, BoardState.OK, BoardState.OK]
    assert outcomes[0].status.complete is False
    assert any("budget" in note for note in outcomes[0].status.notes)
    assert fetcher.requests_made == 3


def test_r4_requests_to_one_host_are_paced():
    boards = [lever_entry("pace-a"), lever_entry("pace-b")]
    clock = FakeClock()
    transport = transport_for({board: [] for board in boards})
    run(boards, transport, clock=clock, policy=FetchPolicy(min_interval=1.0, max_in_flight=1))
    assert clock.sleeps == [1.0]


@pytest.mark.parametrize("header", ["5", "Mon, 30 Nov 2026 12:00:05 GMT"])
def test_d10_r4_retry_after_is_honoured_once(header):
    board = lever_entry()
    url = endpoint_for_source(board)
    calls = []

    class Flaky:
        def get(self, requested, headers=None):
            calls.append(requested)
            if len(calls) == 1:
                return status(429, headers={"Retry-After": header})
            return status(200, json.dumps([lever_posting("a", "Analyst")]).encode())

    clock = FakeClock()
    outcomes, fetcher = run([board], Flaky(), clock=clock)
    assert calls == [url, url]
    assert states(outcomes) == [BoardState.OK]
    assert clock.sleeps[0] == pytest.approx(5.0)
    assert outcomes[0].status.requests == 2 and fetcher.requests_made == 2


def test_d10_r4_a_429_without_retry_after_backs_off_once_then_gives_up():
    board = lever_entry()
    transport = transport_for({board: status(429)})
    clock = FakeClock()
    outcomes, _ = run([board], transport, clock=clock, policy=FetchPolicy(backoff=2.0))
    assert states(outcomes) == [BoardState.RATE_LIMITED]
    assert clock.sleeps == [2.0]
    assert outcomes[0].status.retry_at is not None
    assert outcomes[0].status.requests == 2


def test_d10_r4_a_wait_beyond_the_run_budget_is_reported_with_a_retry_time():
    board, other = lever_entry("slow"), lever_entry("other")
    transport = transport_for({board: status(429, headers={"Retry-After": "3600"}),
                               other: [lever_posting("b", "Analyst")]})
    clock = FakeClock()
    outcomes, _ = run([board, other], transport, clock=clock)
    assert states(outcomes) == [BoardState.RATE_LIMITED, BoardState.OK]
    assert outcomes[0].status.retry_at - clock.wall() > timedelta(seconds=3500)
    assert 3600 not in clock.sleeps


def test_r4_parse_retry_after_handles_numbers_dates_and_junk():
    now = FakeClock().wall()
    assert parse_retry_after("7", now) == 7
    assert parse_retry_after("Mon, 30 Nov 2026 12:01:00 GMT", now) == 60
    assert parse_retry_after("soon", now) is None
    assert parse_retry_after(None, now) is None


def test_r4_a_body_over_the_size_cap_is_refused():
    big, small = lever_entry("big"), lever_entry("small")
    transport = transport_for({big: "[" + " " * 2048 + "]", small: []})
    outcomes, _ = run([big, small], transport, policy=FetchPolicy(max_body_bytes=1024))
    assert states(outcomes) == [BoardState.TOO_LARGE, BoardState.OK]


def test_r4_transport_failures_and_policy_holds_get_their_own_states():
    unreachable = lever_entry("unreachable")
    ashby = parse_source_spec("ashby", "held-board")
    recruitee = parse_source_spec("recruitee", "future-board")
    card = parse_source_spec("workday_link", "sample", company="Sample",
                             careers_url="https://sample.wd3.myworkdayjobs.com/careers")

    class Down:
        def get(self, url, headers=None):
            from models.job import JobSourceError
            raise JobSourceError("http", "could not reach host", retryable=True)

    outcomes, fetcher = run([unreachable, ashby, recruitee, card], Down())
    assert states(outcomes) == [BoardState.FAILED, BoardState.POLICY_BLOCKED,
                                BoardState.UNSUPPORTED, BoardState.LINK_ONLY]
    assert fetcher.requests_made == 1


def test_r4_cancellation_stops_boards_before_they_fetch():
    cancel = threading.Event()
    cancel.set()
    board = lever_entry()
    transport = transport_for({board: []})
    outcomes, fetcher = run([board], transport, cancel=cancel)
    assert states(outcomes) == [BoardState.CANCELLED]
    assert transport.calls == [] and fetcher.requests_made == 0


def test_r5_feed_cache_serves_a_second_run_without_fetching(tmp_path):
    board = lever_entry()
    transport = transport_for({board: [lever_posting("a", "Analyst")]})
    clock = FakeClock()
    cache = FeedCache(tmp_path / "feeds", ttl=600, clock=clock)
    first, _ = run([board], transport, clock=clock, cache=cache)
    reloaded = FeedCache(tmp_path / "feeds", ttl=600, clock=clock)
    second, fetcher = run([board], transport, clock=clock, cache=reloaded)
    assert states(first) == [BoardState.OK] and states(second) == [BoardState.CACHED]
    assert second[0].status.complete is False
    assert len(transport.calls) == 1 and fetcher.requests_made == 0
    assert [job.key for job in second[0].jobs] == [job.key for job in first[0].jobs]
    # No URL (which could carry a credential) reaches the cache files.
    for path in (tmp_path / "feeds").iterdir():
        assert "lever" not in path.name
        if path.name.endswith(".meta.json"):
            assert "http" not in path.read_text(encoding="utf-8")


def test_r5_cache_expires_after_ten_minutes_and_refresh_bypasses_it(tmp_path):
    board = lever_entry()
    transport = transport_for({board: [lever_posting("a", "Analyst")]})
    clock = FakeClock()
    cache = FeedCache(tmp_path, ttl=600, clock=clock)
    run([board], transport, clock=clock, cache=cache)
    refreshed, _ = run([board], transport, clock=clock, cache=cache, refresh=True)
    assert states(refreshed) == [BoardState.OK] and len(transport.calls) == 2
    clock.advance(601)
    expired, _ = run([board], transport, clock=clock, cache=cache)
    assert states(expired) == [BoardState.OK] and len(transport.calls) == 3


def test_r5_transient_only_sources_are_never_written_to_disk(tmp_path):
    board = arbeitnow_entry()
    transport = transport_for({f"{ARBEITNOW}?page=1": arbeitnow_page(
        ("slug", "Analyst", "Berlin", "text"), has_next=False)})
    clock = FakeClock()
    cache = FeedCache(tmp_path, ttl=600, clock=clock)
    run([board], transport, clock=clock, cache=cache)
    assert list(tmp_path.iterdir()) == []
    again, _ = run([board], transport, clock=clock, cache=cache)
    assert states(again) == [BoardState.CACHED]


def test_r4_results_keep_config_order_with_concurrent_workers():
    boards = [lever_entry(f"order-{index}") for index in range(6)]
    transport = transport_for({board: [lever_posting(board.token, "Analyst")] for board in boards})
    outcomes, _ = run(boards, transport, policy=FetchPolicy(max_in_flight=4))
    assert [outcome.entry.source_id for outcome in outcomes] == [b.source_id for b in boards]
    assert all(outcome.status.state is BoardState.OK for outcome in outcomes)


def test_r9_greenhouse_descriptions_come_from_content():
    board = greenhouse_entry()
    transport = transport_for({board: {"jobs": [greenhouse_posting(
        7, "Data Analyst", content="&lt;p&gt;SQL and dbt&lt;/p&gt;")]}})
    outcomes, _ = run([board], transport)
    job = outcomes[0].jobs[0]
    assert "SQL and dbt" in job.description and job.description_kind == "full"
    assert job.country.value == "IE"
