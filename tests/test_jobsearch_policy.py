"""R2/R4/R25: production request policy and robots enforcement (offline only)."""
from __future__ import annotations

from collections import deque

import pytest

from jobsearch.contract import AdapterCapabilities, BoardFetch, BoardState, PolicyBlocked
from jobsearch.fetch import FakeClock, FeedCache, FetchPolicy, RunFetcher
from jobsearch.orchestrate import fetch_boards
from services.job_http import HttpResponse, build_user_agent
from jobsearch_support import lever_entry


class FakeTransport:
    def __init__(self, responses):
        self.responses = {url: deque(items if isinstance(items, list) else [items])
                          for url, items in responses.items()}
        self.calls = []
        self.headers = []

    def get(self, url, headers=None):
        self.calls.append(url)
        self.headers.append(dict(headers or {}))
        queue = self.responses.get(url)
        if not queue:
            raise AssertionError(f"unexpected offline request: {url}")
        return queue.popleft()


def response(status=200, body=b"", headers=None):
    return HttpResponse(status=status, body=body, headers=headers or {})


def fetcher(transport, *, allow=None, budget=20):
    return RunFetcher(transport, policy=FetchPolicy(request_budget=budget),
                      clock=FakeClock(), allows=allow or (lambda source, url: True))


def test_r2_r4_r25_checks_robots_before_cached_feed_and_uses_honest_agent():
    url = "https://jobs.example/api/board"
    robots = "https://jobs.example/robots.txt"
    cache = FeedCache()
    transport = FakeTransport({robots: [response(body=b"User-agent: *\nAllow: /\n"),
                                      response(body=b"User-agent: *\nDisallow: /api/board$")],
                               url: response(body=b"feed")})
    engine = fetcher(transport)
    engine.cache = cache
    ctx = engine.context("board:one", "memory")

    assert ctx.get(url).body == b"feed"
    assert transport.calls == [robots, url]
    assert engine.requests_made == 2 and ctx.requests == 2
    assert transport.headers[0]["User-Agent"] == build_user_agent()
    ctx.commit_cache()

    second = fetcher(transport)
    second.cache = cache
    cached = second.context("board:one", "memory")
    with pytest.raises(PolicyBlocked, match="robots.txt disallows"):
        cached.get(url)
    assert cached.cache_hits == 0
    assert transport.calls == [robots, url, robots]


@pytest.mark.parametrize("status", [401, 403, 404, 500])
def test_r2_r4_unavailable_robots_fails_closed_without_payload(status):
    url = "https://jobs.example/api/board"
    robots = "https://jobs.example/robots.txt"
    transport = FakeTransport({robots: response(status=status)})
    ctx = fetcher(transport).context("board:one", "memory")

    with pytest.raises(PolicyBlocked, match="robots.txt is unavailable"):
        ctx.get(url)

    assert transport.calls == [robots]


def test_r2_r4_robots_merges_matching_groups_and_honors_wildcards_and_end_anchor():
    allowed = "https://jobs.example/api/private/public"
    denied = "https://jobs.example/api/private/public-extra"
    robots = "https://jobs.example/robots.txt"
    transport = FakeTransport({
        robots: response(body=(b"User-agent: cv-tailor\nDisallow: /api/private*\n\n"
                               b"User-agent: cv-tailor\nAllow: /api/private/public$\n")),
        allowed: response(body=b"ok"), denied: response(body=b"secret"),
    })
    ctx = fetcher(transport).context("board:one", "memory")

    assert ctx.get(allowed).body == b"ok"
    with pytest.raises(PolicyBlocked, match="robots.txt disallows"):
        ctx.get(denied)
    assert transport.calls == [robots, allowed]


def test_r2_r4_html_challenge_with_http_200_fails_closed():
    url = "https://jobs.example/api/board"
    robots = "https://jobs.example/robots.txt"
    transport = FakeTransport({
        robots: response(body=b"<!doctype html><html><title>Security check</title></html>"),
        url: response(body=b"must not be read"),
    })
    ctx = fetcher(transport).context("board:one", "memory")

    with pytest.raises(PolicyBlocked, match="HTML challenge"):
        ctx.get(url)
    assert transport.calls == [robots]


def test_r2_robots_specific_group_overrides_wildcard_group():
    allowed = "https://jobs.example/api/private"
    robots = "https://jobs.example/robots.txt"
    transport = FakeTransport({
        robots: response(body=b"User-agent: *\nAllow: /\n\n"
                               b"User-agent: cv-tailor\nDisallow: /api/private\n"),
        allowed: response(body=b"must not be read"),
    })
    ctx = fetcher(transport).context("board:one", "memory")

    with pytest.raises(PolicyBlocked, match="robots.txt disallows"):
        ctx.get(allowed)
    assert transport.calls == [robots]


def test_r2_robots_sitemap_does_not_split_a_group_and_unreserved_escapes_match():
    requested = "https://jobs.example/api/~candidate"
    robots = "https://jobs.example/robots.txt"
    transport = FakeTransport({
        robots: response(body=(b"User-agent: CV-TAILOR\n"
                               b"Sitemap: https://jobs.example/map.xml\n"
                               b"User-agent: *\nDisallow: /api/%7ecandidate$\n")),
        requested: response(body=b"must not be read"),
    })
    ctx = fetcher(transport).context("board:one", "memory")

    with pytest.raises(PolicyBlocked, match="robots.txt disallows"):
        ctx.get(requested)
    assert transport.calls == [robots]


def test_r2_r4_redirect_is_manual_and_target_is_reapproved_before_request():
    start = "https://www.workable.com/api/accounts/acme?details=true"
    target = "https://apply.workable.com/api/v1/widget/accounts/acme?details=true"
    robots_www = "https://www.workable.com/robots.txt"
    robots_apply = "https://apply.workable.com/robots.txt"
    seen = []

    def allow(source_id, url):
        seen.append((source_id, url))
        return url in {start, target, robots_www, robots_apply}

    transport = FakeTransport({
        robots_www: response(body=b"User-agent: *\nAllow: /\n"),
        start: response(status=302, headers={"Location": target}),
        robots_apply: response(body=b"User-agent: *\nAllow: /\n"),
        target: response(body=b"widget"),
    })
    ctx = fetcher(transport, allow=allow).context("workable:acme", "memory")

    assert ctx.get(start).body == b"widget"
    assert transport.calls == [robots_www, start, robots_apply, target]
    assert all(source == "workable:acme" for source, _ in seen)


def test_r2_r4_redirect_outside_exact_registry_templates_is_never_requested():
    start = "https://jobs.example/api/board"
    rejected = "https://evil.example/collect"
    robots = "https://jobs.example/robots.txt"
    allowed_urls = {start, robots}
    transport = FakeTransport({
        robots: response(body=b"User-agent: *\nAllow: /\n"),
        start: response(status=302, headers={"Location": rejected}),
    })
    ctx = fetcher(transport, allow=lambda source, url: url in allowed_urls).context(
        "board:one", "memory")

    with pytest.raises(PolicyBlocked, match="does not approve"):
        ctx.get(start)
    assert transport.calls == [robots, start]


def test_r4_robots_crawl_delay_tightens_per_host_pacing():
    url = "https://jobs.example/api/board"
    robots = "https://jobs.example/robots.txt"
    clock = FakeClock()
    transport = FakeTransport({
        robots: response(body=b"User-agent: cv-tailor\nCrawl-delay: 4\nAllow: /\n"),
        url: response(body=b"ok"),
    })
    engine = RunFetcher(transport, policy=FetchPolicy(request_budget=10),
                        clock=clock, allows=lambda source, requested: True)

    engine.context("board:one", "memory").get(url)
    assert clock.sleeps == [4.0]


def test_r4_robots_and_redirect_requests_share_the_global_budget():
    start = "https://jobs.example/api/board"
    target = "https://jobs.example/api/board-v2"
    robots = "https://jobs.example/robots.txt"
    transport = FakeTransport({
        robots: response(body=b"User-agent: *\nAllow: /\n"),
        start: response(status=302, headers={"Location": target}),
        target: response(body=b"ok"),
    })
    ctx = fetcher(transport, budget=2).context("board:one", "memory")

    from jobsearch.contract import BudgetExhausted
    with pytest.raises(BudgetExhausted, match="request budget"):
        ctx.get(start)
    assert transport.calls == [robots, start]
    assert ctx.requests == 2


def test_r5_mixed_cached_and_live_pages_are_never_marked_fresh_complete():
    entry = lever_entry("mixed-cache")
    cached_url = "https://jobs.example/api/page-1"
    live_url = "https://jobs.example/api/page-2"
    robots = "https://jobs.example/robots.txt"
    cache = FeedCache()
    cache.put(FeedCache.key(cached_url), b"cached", "memory", entry.source_id)
    transport = FakeTransport({
        robots: response(body=b"User-agent: *\nAllow: /\n"),
        live_url: response(body=b"live"),
    })

    class PagedAdapter:
        family = "lever"
        capabilities = AdapterCapabilities(full_inventory=True, max_pages=2)

        def unavailable_reason(self, _entry):
            return None

        def fetch(self, _entry, ctx, _hint):
            assert ctx.get(cached_url).body == b"cached"
            assert ctx.get(live_url).body == b"live"
            return BoardFetch(raw_records=2, complete=True)

    engine = RunFetcher(transport, policy=FetchPolicy(request_budget=10),
                        cache=cache, clock=FakeClock(),
                        allows=lambda source, requested: True)
    outcome = fetch_boards([entry], {"lever": PagedAdapter()}, engine)[0]

    assert outcome.status.state == BoardState.PARTIAL
    assert "Some pages came from the feed cache." in outcome.status.notes
    assert outcome.status.complete is False
