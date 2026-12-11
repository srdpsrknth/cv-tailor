"""Budgeted, paced, cancellable HTTP access with a feed cache (R4, R5, D2, D10).

One :class:`RunFetcher` serves a whole search run. Each board gets its own
:class:`BoardContext` (the :class:`jobsearch.contract.FetchContext` an adapter
uses), so the run shares one request budget, one per-host schedule and one cancel
signal while every board keeps its own counters and failure.

Defaults follow ADR 0033 §3: four boards in flight, one request per host at a
time with a one-second minimum interval, a 30-request run budget, a 10-second
deadline per request and a 5 MiB body cap. A 429 or 503 with a ``Retry-After``
that fits the remaining run time is retried once; a 429 without one is retried
once after a short backoff. A wait the run cannot afford ends that board with a
retry time. Retries count against the budget.

The clock is injectable so pacing, backoff and the cache TTL are tested without
real sleeping (R25).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import urljoin, urlsplit

from jobsearch.contract import (
    BudgetExhausted,
    Cancelled,
    FetchTimeout,
    HttpStatusError,
    MalformedPayload,
    PolicyBlocked,
    RateLimited,
    TooLarge,
    TransportFailure,
)
from models.job import JobSourceError
from services.job_http import HttpResponse, Transport, build_user_agent

#: Bump when the cache layout or the meaning of a cached feed changes.
CACHE_VERSION = 1


@dataclass(frozen=True)
class FetchPolicy:
    """Run-wide limits. A family or a caller may tighten them (ADR 0033 §3)."""

    max_in_flight: int = 4
    min_interval: float = 1.0
    request_budget: int = 30
    request_timeout: float = 10.0
    max_body_bytes: int = 5 * 1024 * 1024
    #: Wall time a whole run may take; Retry-After waits must fit inside it.
    run_deadline: float = 120.0
    #: Longest single wait the run accepts before giving up on a board.
    max_retry_wait: float = 30.0
    #: Wait before the single retry of a 429 without Retry-After.
    backoff: float = 2.0
    #: Feed cache time-to-live in seconds (R5).
    cache_ttl: float = 600.0

    def __post_init__(self) -> None:
        if self.request_budget < 1:
            raise ValueError("The request budget must be at least 1.")
        if self.max_in_flight < 1:
            raise ValueError("At least one request must be allowed in flight.")


@dataclass(frozen=True)
class _RobotsRules:
    groups: dict
    crawl_delays: dict

    @classmethod
    def parse(cls, body: bytes) -> "_RobotsRules":
        """Parse user-agent groups and merge all groups matching our product token."""
        groups: dict[str, list] = {}
        delays: dict[str, list] = {}
        current_agents: list[str] = []
        current_rules: list[tuple[str, str]] = []
        current_delays: list[float] = []
        saw_directive = False

        def finish() -> None:
            if not current_agents:
                return
            for agent in current_agents:
                groups.setdefault(agent, []).extend(current_rules)
                delays.setdefault(agent, []).extend(current_delays)

        for raw_line in body.decode("utf-8", "replace").splitlines():
            line = raw_line.split("#", 1)[0].strip()
            if not line or ":" not in line:
                continue
            name, value = (part.strip() for part in line.split(":", 1))
            name = name.lower()
            if name == "user-agent":
                if saw_directive:
                    finish()
                    current_agents, current_rules, current_delays = [], [], []
                    saw_directive = False
                token = value.casefold()
                if token == "*" or re.fullmatch(r"[a-z0-9_-]+", token):
                    current_agents.append(token)
            elif current_agents:
                if name in ("allow", "disallow"):
                    saw_directive = True
                    if value:
                        current_rules.append((name, value))
                elif name == "crawl-delay":
                    saw_directive = True
                    try:
                        current_delays.append(float(value))
                    except ValueError:
                        pass
        finish()
        return cls({key: tuple(value) for key, value in groups.items()},
                   {key: tuple(value) for key, value in delays.items()})

    def _matching_agents(self, product_token: str) -> tuple[str, ...]:
        matching = [agent for agent in self.groups
                    if agent != "*" and agent in product_token]
        if matching:
            best = max(len(agent) for agent in matching)
            return tuple(agent for agent in matching if len(agent) == best)
        return ("*",) if "*" in self.groups else ()

    def crawl_delay(self, product_token: str) -> Optional[float]:
        values = [delay for agent in self._matching_agents(product_token)
                  for delay in self.crawl_delays.get(agent, ())]
        return max(values) if values else None

    def can_fetch(self, product_token: str, url: str) -> bool:
        parts = urlsplit(url)
        target = parts.path or "/"
        if parts.query:
            target += "?" + parts.query
        target = _normalize_robots_path(target)
        matches = self._matching_agents(product_token.casefold())
        rules = [rule for agent in matches for rule in self.groups.get(agent, ())]
        best_length, best_allow = -1, True
        for kind, pattern in rules:
            anchored = pattern.endswith("$")
            expression = _normalize_robots_path(pattern[:-1] if anchored else pattern)
            if not _robots_glob_match(expression, target, anchored=anchored):
                continue
            specificity = len(expression.replace("*", "").encode("utf-8"))
            allowed = kind == "allow"
            if specificity > best_length or (specificity == best_length and allowed):
                best_length, best_allow = specificity, allowed
        return best_allow


def _normalize_robots_path(value: str) -> str:
    """Normalize percent-escaped unreserved octets per RFC 9309 matching."""
    unreserved = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~"

    def replace(match) -> str:
        char = chr(int(match.group(1), 16))
        return char if char in unreserved else "%" + match.group(1).upper()

    return re.sub(r"%([0-9a-fA-F]{2})", replace, value)


def _robots_glob_match(pattern: str, value: str, *, anchored: bool) -> bool:
    """Linear wildcard matcher; unanchored robots rules match a path prefix."""
    if not anchored:
        pattern += "*"
    p = v = 0
    star = -1
    retry = 0
    while v < len(value):
        if p < len(pattern) and (pattern[p] == value[v] or pattern[p] == "*"):
            if pattern[p] == "*":
                star, retry, p = p, v, p + 1
            else:
                p += 1
                v += 1
        elif star >= 0:
            p = star + 1
            retry += 1
            v = retry
        else:
            return False
    while p < len(pattern) and pattern[p] == "*":
        p += 1
    return p == len(pattern)


class SystemClock:
    """Monotonic time, wall time and a sleep that wakes on cancellation."""

    def monotonic(self) -> float:
        return time.monotonic()

    def wall(self) -> datetime:
        return datetime.now(timezone.utc)

    def sleep(self, seconds: float, cancel: threading.Event) -> None:
        if seconds > 0:
            cancel.wait(seconds)


class FakeClock:
    """A deterministic clock for tests: sleeping advances time instantly."""

    def __init__(self, start: Optional[datetime] = None):
        self._lock = threading.Lock()
        self._now = 0.0
        self._start = start or datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
        self.sleeps: list = []

    def monotonic(self) -> float:
        with self._lock:
            return self._now

    def wall(self) -> datetime:
        with self._lock:
            return self._start + timedelta(seconds=self._now)

    def sleep(self, seconds: float, cancel: threading.Event) -> None:
        if seconds <= 0:
            return
        with self._lock:
            self.sleeps.append(round(seconds, 6))
            self._now += seconds

    def advance(self, seconds: float) -> None:
        with self._lock:
            self._now += seconds


# --- feed cache --------------------------------------------------------------------------------

class FeedCache:
    """Successful feed bodies, keyed by a hash of the request (R5).

    ``directory=None`` keeps everything in memory. Sources whose terms permit only
    transient viewing are never written to disk, whatever the directory. File names
    and metadata hold only hashes and the board's ``source_id``, never a URL, so no
    credential reaches the disk (ADR 0033 §3).
    """

    def __init__(self, directory: Optional[Path] = None, *, ttl: float = 600.0,
                 clock=None):
        self.directory = Path(directory) if directory else None
        self.ttl = ttl
        self.clock = clock or SystemClock()
        self._memory: dict = {}
        self._lock = threading.Lock()

    @staticmethod
    def key(url: str, headers: Optional[dict] = None) -> str:
        material = json.dumps([CACHE_VERSION, url, sorted((headers or {}).items())])
        return hashlib.sha256(material.encode("utf-8")).hexdigest()

    def _fresh(self, stored_at: datetime) -> bool:
        age = (self.clock.wall() - stored_at).total_seconds()
        return 0 <= age < self.ttl

    def get(self, key: str, policy: str) -> Optional[bytes]:
        if policy == "none":
            return None
        with self._lock:
            entry = self._memory.get(key)
        if entry and self._fresh(entry[0]):
            return entry[1]
        if policy != "disk" or self.directory is None:
            return None
        meta_path = self.directory / f"{key}.meta.json"
        body_path = self.directory / f"{key}.body"
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            if meta.get("version") != CACHE_VERSION:
                return None
            stored_at = datetime.fromisoformat(meta["stored_at"])
            if not self._fresh(stored_at):
                return None
            body = body_path.read_bytes()
        except (OSError, ValueError, KeyError, TypeError):
            return None
        if hashlib.sha256(body).hexdigest() != meta.get("sha256"):
            return None
        with self._lock:
            self._memory[key] = (stored_at, body)
        return body

    def put(self, key: str, body: bytes, policy: str, source_id: str) -> None:
        if policy == "none":
            return
        stored_at = self.clock.wall()
        with self._lock:
            self._memory[key] = (stored_at, body)
        if policy != "disk" or self.directory is None:
            return
        self.directory.mkdir(parents=True, exist_ok=True)
        meta = {
            "version": CACHE_VERSION,
            "source_id": source_id,
            "stored_at": stored_at.isoformat(),
            "sha256": hashlib.sha256(body).hexdigest(),
        }
        _atomic_write(self.directory / f"{key}.body", body)
        _atomic_write(self.directory / f"{key}.meta.json",
                      json.dumps(meta).encode("utf-8"))


def _atomic_write(path: Path, data: bytes) -> None:
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=path.suffix)
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(data)
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


# --- real transport ------------------------------------------------------------------------------

class CappedUrlLibTransport(Transport):
    """``urllib`` with an honest User-Agent, one deadline and a body cap (R4)."""

    def __init__(self, timeout: float = 10.0, max_body_bytes: int = 5 * 1024 * 1024,
                 agent: Optional[str] = None):
        self.timeout = timeout
        self.max_body_bytes = max_body_bytes
        self.agent = agent or build_user_agent()

    def get(self, url: str, headers: Optional[dict] = None) -> HttpResponse:
        return self._open(url, headers, None)

    def post(self, url: str, body: bytes, headers: Optional[dict] = None) -> HttpResponse:
        """POST ``body`` (a keyed aggregator's documented search call). Same caps as GET."""
        return self._open(url, headers, body)

    def _open(self, url: str, headers: Optional[dict], body: Optional[bytes]) -> HttpResponse:
        request = urllib.request.Request(url, data=body, method="GET" if body is None else "POST")
        request.add_header("User-Agent", self.agent)
        request.add_header("Accept", "application/json, application/xml, text/xml, */*")
        for name, value in (headers or {}).items():
            request.add_header(name, value)
        deadline = time.monotonic() + self.timeout
        try:
            opener = urllib.request.build_opener(_NoRedirectHandler())
            open_http = opener.open
            response = open_http(request, timeout=self.timeout)
        except urllib.error.HTTPError as error:
            return HttpResponse(status=error.code, body=b"", headers=dict(error.headers or {}))
        except urllib.error.URLError as error:
            if "timed out" in str(error.reason):
                raise FetchTimeout("the request timed out") from None
            raise TransportFailure(f"could not reach {urlsplit(url).hostname}") from None
        except TimeoutError:
            raise FetchTimeout("the request timed out") from None
        except Exception:  # noqa: BLE001 - converted, never leaked
            raise TransportFailure(f"request to {urlsplit(url).hostname} failed") from None
        with response:
            chunks, size = [], 0
            while True:
                if time.monotonic() > deadline:
                    raise FetchTimeout("the response body exceeded the request deadline")
                try:
                    chunk = response.read(65536)
                except TimeoutError:
                    raise FetchTimeout("the request timed out") from None
                if not chunk:
                    break
                size += len(chunk)
                if size > self.max_body_bytes:
                    raise TooLarge(f"the response exceeded {self.max_body_bytes} bytes")
                chunks.append(chunk)
            return HttpResponse(status=response.status, body=b"".join(chunks),
                                headers=dict(response.headers))


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Leave redirects visible to the run fetcher so it can recheck policy."""

    def redirect_request(self, req, fp, code, msg, headers, new_url):
        return None


# --- the run-wide fetcher ------------------------------------------------------------------------

def parse_retry_after(value, now: datetime) -> Optional[float]:
    """Seconds to wait from a numeric or HTTP-date ``Retry-After`` (R4, D10)."""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    if text.isdigit():
        return float(text)
    try:
        when = parsedate_to_datetime(text)
    except (TypeError, ValueError, IndexError):
        return None
    if when is None:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return max(0.0, (when - now).total_seconds())


def _header(headers: dict, name: str):
    for key, value in (headers or {}).items():
        if key.lower() == name.lower():
            return value
    return None


class RunFetcher:
    """Shared state for one search run: budget, host schedule, cache, cancel."""

    def __init__(self, transport: Optional[Transport] = None, *,
                 policy: Optional[FetchPolicy] = None, cache: Optional[FeedCache] = None,
                 clock=None, cancel: Optional[threading.Event] = None,
                 refresh: bool = False,
                 allows: Optional[Callable[[str, str], bool]] = None):
        self.policy = policy or FetchPolicy()
        self.transport = transport or CappedUrlLibTransport(
            timeout=self.policy.request_timeout, max_body_bytes=self.policy.max_body_bytes)
        self.clock = clock or SystemClock()
        self.cache = cache if cache is not None else FeedCache(ttl=self.policy.cache_ttl,
                                                               clock=self.clock)
        self.cancel = cancel or threading.Event()
        self.refresh = refresh
        self.allows = allows
        self.requests_made = 0
        self._lock = threading.Lock()
        self._host_locks: dict = {}
        self._host_next: dict = {}
        self._host_delays: dict = {}
        self._robots: dict = {}
        self._robots_lock = threading.Lock()
        self._robots_locks: dict = {}
        self._waiting_first = 0
        self._started_at = self.clock.monotonic()

    # -- fair scheduling -----------------------------------------------------------------------

    def register_boards(self, count: int) -> None:
        with self._lock:
            self._waiting_first += count

    def _first_request_done(self) -> None:
        with self._lock:
            self._waiting_first = max(0, self._waiting_first - 1)

    def remaining_budget(self) -> int:
        with self._lock:
            return self.policy.request_budget - self.requests_made

    def _reserve(self, board_started: bool) -> None:
        with self._lock:
            remaining = self.policy.request_budget - self.requests_made
            if remaining <= 0:
                raise BudgetExhausted(
                    f"the run's request budget of {self.policy.request_budget} is spent")
            # A board that already had its first request may not take the requests
            # that boards still waiting for their first one need (fair scheduling).
            if board_started and remaining <= self._waiting_first:
                raise BudgetExhausted(
                    "the remaining request budget is reserved for boards not yet read")
            self.requests_made += 1

    def context(self, source_id: str, cache_policy: str = "disk") -> "BoardContext":
        return BoardContext(self, source_id, cache_policy)

    # -- timing --------------------------------------------------------------------------------

    def _remaining_time(self) -> float:
        return self.policy.run_deadline - (self.clock.monotonic() - self._started_at)

    def _check_cancel(self) -> None:
        if self.cancel.is_set():
            raise Cancelled("the search was cancelled")

    def _host_lock(self, host: str) -> threading.Lock:
        with self._lock:
            return self._host_locks.setdefault(host, threading.Lock())

    def _wait(self, seconds: float) -> None:
        self.clock.sleep(seconds, self.cancel)
        self._check_cancel()

    def _send(self, url: str, headers: Optional[dict], body: Optional[bytes] = None) -> HttpResponse:
        host = urlsplit(url).hostname or ""
        request_headers = dict(headers or {})
        request_headers["User-Agent"] = build_user_agent()
        with self._host_lock(host):
            self._check_cancel()
            if self._remaining_time() <= 0:
                raise FetchTimeout("the search's overall time limit was reached")
            with self._lock:
                next_allowed = self._host_next.get(host)
            if next_allowed is not None:
                self._wait(next_allowed - self.clock.monotonic())
            try:
                if body is None:
                    response = self.transport.get(url, headers=request_headers)
                elif hasattr(self.transport, "post"):
                    response = self.transport.post(url, body, headers=request_headers)
                else:
                    raise TransportFailure(f"cannot send a search request to {host}")
            except (FetchTimeout, TooLarge, TransportFailure, Cancelled):
                raise
            except JobSourceError as error:
                if "timed out" in error.message:
                    raise FetchTimeout("the request timed out") from None
                raise TransportFailure(f"could not reach {host}") from None
            finally:
                with self._lock:
                    interval = max(self.policy.min_interval,
                                   self._host_delays.get(host, 0.0))
                    self._host_next[host] = self.clock.monotonic() + interval
        if len(response.body or b"") > self.policy.max_body_bytes:
            raise TooLarge(f"the response exceeded {self.policy.max_body_bytes} bytes")
        return response


@dataclass
class BoardContext:
    """The :class:`jobsearch.contract.FetchContext` for one board."""

    fetcher: RunFetcher
    source_id: str
    cache_policy: str = "disk"
    requests: int = 0
    payload_requests: int = 0
    cache_hits: int = 0
    started: bool = False
    _counted_first: bool = field(default=False, repr=False)
    _pending: list = field(default_factory=list, repr=False)

    def commit_cache(self) -> None:
        """Store this board's fetched bodies. Called only after the adapter
        succeeded, so a malformed feed is never served from the cache."""
        for key, body in self._pending:
            self.fetcher.cache.put(key, body, self.cache_policy, self.source_id)
        self._pending.clear()

    def _mark_started(self) -> None:
        if not self._counted_first:
            self._counted_first = True
            self.fetcher._first_request_done()
        self.started = True

    def finish(self) -> None:
        """Release this board's claim on the first-request reserve."""
        if not self._counted_first:
            self._counted_first = True
            self.fetcher._first_request_done()

    @property
    def served_from_cache(self) -> bool:
        return self.cache_hits > 0 and self.payload_requests == 0

    def may_fetch_more(self) -> bool:
        if self.fetcher.cancel.is_set():
            return False
        with self.fetcher._lock:
            remaining = self.fetcher.policy.request_budget - self.fetcher.requests_made
            return remaining > self.fetcher._waiting_first

    def get(self, url: str, *, headers: Optional[dict] = None) -> HttpResponse:
        fetcher = self.fetcher
        fetcher._check_cancel()
        if fetcher.allows is not None:
            self._require_allowed(url)
            self._require_robots_allowed(url, headers)
        key = FeedCache.key(url, headers)
        if not fetcher.refresh:
            body = fetcher.cache.get(key, self.cache_policy)
            if body is not None:
                self.cache_hits += 1
                self._mark_started()
                return HttpResponse(status=200, body=body)

        retried = False
        while True:
            response, redirected = self._send_with_redirects(url, headers)
            if response.status == 200:
                if not redirected:
                    self._pending.append((key, response.body))
                return response
            if response.status in (429, 503):
                now = fetcher.clock.wall()
                wait = parse_retry_after(_header(response.headers, "Retry-After"), now)
                if wait is None:
                    if response.status == 503:
                        raise HttpStatusError("the provider is unavailable (HTTP 503)", 503)
                    wait = fetcher.policy.backoff
                retry_at = now + timedelta(seconds=wait)
                affordable = (
                    not retried
                    and wait <= fetcher.policy.max_retry_wait
                    and wait < fetcher._remaining_time()
                )
                if not affordable:
                    raise RateLimited(
                        f"the provider asked to wait until {retry_at.isoformat()}",
                        retry_at=retry_at,
                    )
                retried = True
                fetcher._wait(wait)
                continue
            raise HttpStatusError(f"the provider returned HTTP {response.status}",
                                  response.status)

    def _require_allowed(self, url: str) -> None:
        """Apply the registry's exact-template decision without leaking URLs."""
        parts = urlsplit(url)
        if (parts.scheme != "https" or not parts.hostname or parts.username or
                parts.password or parts.fragment):
            raise PolicyBlocked("source policy requires an approved HTTPS URL")
        try:
            approved = bool(self.fetcher.allows(self.source_id, url))
        except Exception:  # noqa: BLE001 - policy failures fail closed
            approved = False
        if not approved:
            raise PolicyBlocked("source policy does not approve this request URL")

    def _network_send(self, url: str, headers: Optional[dict], *,
                      payload_request: bool) -> HttpResponse:
        self.fetcher._reserve(board_started=self.started)
        self.requests += 1
        if payload_request:
            self.payload_requests += 1
        self._mark_started()
        return self.fetcher._send(url, headers)

    def _send_with_redirects(self, url: str, headers: Optional[dict], *,
                             check_robots: bool = True,
                             payload_request: bool = True) -> tuple[HttpResponse, bool]:
        current = url
        redirected = False
        for redirect_count in range(4):
            response = self._network_send(current, headers,
                                          payload_request=payload_request)
            if response.status not in (301, 302, 303, 307, 308):
                return response, redirected
            location = _header(response.headers, "Location")
            if not location or redirect_count == 3:
                raise PolicyBlocked("source returned an unsupported redirect")
            target = urljoin(current, str(location))
            if self.fetcher.allows is not None:
                self._require_allowed(target)
                if check_robots:
                    self._require_robots_allowed(target, headers)
            current = target
            redirected = True
        raise PolicyBlocked("source returned too many redirects")

    def _require_robots_allowed(self, url: str, headers: Optional[dict]) -> None:
        """Fetch and enforce robots.txt before cache lookup or provider payload."""
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        host = parts.hostname or ""
        with self.fetcher._robots_lock:
            origin_lock = self.fetcher._robots_locks.setdefault(
                origin, threading.Lock())
        with origin_lock:
            cached = self.fetcher._robots.get(origin)
            if cached is None:
                robots_url = f"{origin}/robots.txt"
                try:
                    response, _ = self._send_with_redirects(
                        robots_url, None, check_robots=False,
                        payload_request=False)
                except (BudgetExhausted, Cancelled):
                    raise
                except Exception:  # noqa: BLE001 - fail closed, never expose transport detail
                    self.fetcher._robots[origin] = False
                    raise PolicyBlocked("robots.txt could not be checked") from None
                if response.status != 200:
                    self.fetcher._robots[origin] = False
                    raise PolicyBlocked("robots.txt is unavailable")
                content_type = str(_header(response.headers, "Content-Type") or "").lower()
                preview = response.body.lstrip()[:256].lower()
                if ("text/html" in content_type or preview.startswith(b"<!doctype html") or
                        preview.startswith(b"<html") or b"<html" in preview):
                    self.fetcher._robots[origin] = False
                    raise PolicyBlocked("robots.txt returned an HTML challenge")
                parser = _RobotsRules.parse(response.body)
                agent = build_user_agent().split("/", 1)[0]
                delay = parser.crawl_delay(agent)
                if delay is not None:
                    with self.fetcher._lock:
                        self.fetcher._host_delays[host] = max(
                            float(delay), self.fetcher._host_delays.get(host, 0.0))
                        allowed_at = self.fetcher.clock.monotonic() + max(
                            self.fetcher.policy.min_interval, float(delay))
                        self.fetcher._host_next[host] = max(
                            allowed_at, self.fetcher._host_next.get(host, 0.0))
                cached = parser
                self.fetcher._robots[origin] = parser
            if cached is False:
                raise PolicyBlocked("robots.txt is unavailable")
            if not cached.can_fetch(build_user_agent().split("/", 1)[0], url):
                raise PolicyBlocked("robots.txt disallows this request")

    def post_json(self, url: str, payload: dict, *, headers: Optional[dict] = None):
        """POST a JSON search to a keyed aggregator's documented endpoint (R31, Q2).

        The same allowlist, robots check, budget, pacing and size cap as :meth:`get`.
        No redirect is followed, because the key travels in the request. Messages
        never contain the URL, so a key in its path never reaches the screen or a log.
        """
        fetcher = self.fetcher
        fetcher._check_cancel()
        if fetcher.allows is not None:
            self._require_allowed(url)
            self._require_robots_allowed(url, headers)
        body = json.dumps(payload, sort_keys=True).encode("utf-8")
        request_headers = {**(headers or {}), "Content-Type": "application/json"}
        key = FeedCache.key(f"POST {url} {body.decode('utf-8')}", headers)
        if not fetcher.refresh:
            cached = fetcher.cache.get(key, self.cache_policy)
            if cached is not None:
                self.cache_hits += 1
                self._mark_started()
                return self._decode_json(cached)
        fetcher._reserve(board_started=self.started)
        self.requests += 1
        self.payload_requests += 1
        self._mark_started()
        response = fetcher._send(url, request_headers, body)
        if response.status == 200:
            self._pending.append((key, response.body))
            return self._decode_json(response.body)
        if response.status in (301, 302, 303, 307, 308):
            raise PolicyBlocked("the provider redirected a keyed request, which is never followed")
        if response.status == 429:
            raise RateLimited("the provider's request quota is used up for now")
        if response.status in (401, 403):
            raise HttpStatusError(f"the provider refused the key (HTTP {response.status})", response.status)
        raise HttpStatusError(f"the provider returned HTTP {response.status}", response.status)

    @staticmethod
    def _decode_json(body: bytes):
        try:
            return json.loads(body.decode("utf-8", "replace"))
        except json.JSONDecodeError:
            raise MalformedPayload("the provider's response was not valid JSON") from None

    def get_text(self, url: str, *, headers: Optional[dict] = None) -> str:
        return self.get(url, headers=headers).body.decode("utf-8", "replace")

    def get_json(self, url: str, *, headers: Optional[dict] = None):
        text = self.get_text(url, headers=headers)
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            raise MalformedPayload("the provider's response was not valid JSON") from None
