"""Live-verify starter catalogue candidates and write the public catalogue (R3).

Opt-in and free. Each candidate board is requested **at most once**: the first
page of its documented public feed, through the engine's own adapters, request
allowlist, robots.txt check (once per host), per-host pacing and honest
User-Agent. Every outcome, including a miss, is appended to a state file, so a
rerun never asks the same board again. No credentials, no paid services and no
candidate data are involved.

    .venv/bin/python tools/verify_catalogue.py --live \
        --candidates tools/catalogue_candidates.txt \
        --state <scratch>/catalogue_state.jsonl

Candidate lines (``#`` starts a comment)::

    family[@region]:identifier | Company | domain,domain [| market,market]
    greenhouse|lever:acme | Acme | software          # try each family in turn

The optional market list is used only for a verified board that had no open
postings, where markets cannot be observed.
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from jobsearch.catalogue import (  # noqa: E402
    CATALOGUE_PATH, DOMAINS, MARKETS, CatalogueEntry, dump_catalogue, load_catalogue,
    posting_facts, summarise_facts,
)
from jobsearch.config import _IDENTIFIER_FIELDS, parse_source  # noqa: E402
from jobsearch.contract import FetchError, ProviderQuery  # noqa: E402
from jobsearch.fetch import FeedCache, FetchPolicy, RunFetcher  # noqa: E402
from jobsearch.normalize import infer_country  # noqa: E402
from jobsearch.registry import SOURCE_REGISTRY, request_policy  # noqa: E402

TOOL_ID = "tools/verify_catalogue.py"


@dataclass(frozen=True)
class Candidate:
    line: int
    options: tuple  # ((family, region|None), ...)
    identifier: str
    company: str
    domains: tuple
    markets: tuple


def parse_candidates(text: str) -> list:
    """Parse candidate lines; malformed lines raise ``ValueError`` with the line number."""
    rows = []
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if ":" not in line:
            raise ValueError(f"line {number}: expected family:identifier")
        families_part, rest = line.split(":", 1)
        parts = [part.strip() for part in rest.split("|")]
        identifier = parts[0]
        if len(parts) < 3:
            raise ValueError(f"line {number}: expected identifier | company | domains")
        options = []
        for option in families_part.split("|"):
            family, _, region = option.strip().partition("@")
            if family not in _IDENTIFIER_FIELDS or _IDENTIFIER_FIELDS[family] is None:
                raise ValueError(f"line {number}: unsupported family {family!r}")
            options.append((family, region or None))
        domains = tuple(d.strip() for d in parts[2].split(",") if d.strip())
        unknown = [d for d in domains if d not in DOMAINS]
        if unknown:
            raise ValueError(f"line {number}: unknown domain {unknown[0]!r}")
        markets = tuple(m.strip() for m in parts[3].split(",") if m.strip()) if len(parts) > 3 else ()
        if any(m not in MARKETS for m in markets):
            raise ValueError(f"line {number}: unknown market")
        rows.append(Candidate(number, tuple(options), identifier, parts[1], domains, markets))
    return rows


def source_for(family: str, region, identifier: str, company: str):
    spec = {"family": family, _IDENTIFIER_FIELDS[family]: identifier, "company": company}
    if region:
        spec["region"] = region
    return parse_source(spec)


class _FirstPageOnly:
    """A FetchContext that lets an adapter read only its first page."""

    def __init__(self, ctx):
        self._ctx = ctx
        self.source_id = ctx.source_id

    def get(self, url, *, headers=None):
        return self._ctx.get(url, headers=headers)

    def get_json(self, url, *, headers=None):
        return self._ctx.get_json(url, headers=headers)

    def get_text(self, url, *, headers=None):
        return self._ctx.get_text(url, headers=headers)

    def may_fetch_more(self) -> bool:
        return False


def check_board(entry, fetcher: RunFetcher, adapters: dict) -> dict:
    """One request to one board's documented feed (plus robots once per host)."""
    adapter = adapters[entry.family]
    ctx = fetcher.context(entry.source_id, "none")
    try:
        result = adapter.fetch(entry, _FirstPageOnly(ctx), ProviderQuery())
    except FetchError as error:
        return {"ok": False, "state": error.state.value, "message": error.message,
                "requests": ctx.requests}
    except Exception as error:  # noqa: BLE001 - a verifier reports, never raises
        return {"ok": False, "state": "failed", "message": type(error).__name__,
                "requests": ctx.requests}
    finally:
        ctx.finish()
    facts = [posting_facts(infer_country(job, entry)) for job in result.jobs]
    return {"ok": True, "postings": len(facts), "facts": facts, "requests": ctx.requests}


def _state(path: Path, *, retry_rate_limited: bool = False) -> dict:
    """The latest outcome per board. A 429 showed no postings, so it may be asked again once."""
    seen = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                record = json.loads(line)
                seen[record["source_id"]] = record
    if retry_rate_limited:
        seen = {k: v for k, v in seen.items() if v.get("state") != "rate_limited"}
    return seen


def build_entries(candidates, state: dict, today: date) -> list:
    """Catalogue entries from recorded outcomes. Boards without a European market are left out."""
    entries = {}
    for candidate in candidates:
        for family, region in candidate.options:
            source = source_for(family, region, candidate.identifier, candidate.company)
            record = state.get(source.source_id)
            if not record or not record.get("ok"):
                continue
            summary = summarise_facts(record["facts"])
            markets = list(summary.markets) or (list(candidate.markets) if summary.postings == 0 else [])
            if not markets:
                continue
            domains = [d for d in DOMAINS if d in set(candidate.domains) | set(summary.role_domains)]
            entries[source.source_id] = CatalogueEntry(
                id=source.source_id, family=family, identifier=candidate.identifier,
                company=candidate.company, domains=tuple(domains), markets=tuple(markets),
                verified_on=date.fromisoformat(record["checked_on"]), postings=summary.postings,
                countries=summary.countries, region=region,
            )
            break
    return list(entries.values())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--live", action="store_true", help="make the live requests (opt-in)")
    parser.add_argument("--candidates", type=Path, default=ROOT / "tools" / "catalogue_candidates.txt")
    parser.add_argument("--state", type=Path, required=True, help="JSONL file of outcomes (append-only)")
    parser.add_argument("--output", type=Path, default=CATALOGUE_PATH)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--interval", type=float, default=1.0, help="seconds between requests to one host")
    parser.add_argument("--retry-rate-limited", action="store_true",
                        help="ask again, once, the boards whose provider answered 429 (they showed no postings)")
    args = parser.parse_args()

    candidates = parse_candidates(args.candidates.read_text(encoding="utf-8"))
    state = _state(args.state, retry_rate_limited=args.retry_rate_limited)
    if args.live:
        from jobsearch.registry import default_adapters

        adapters = default_adapters()
        sources = [source_for(f, r, c.identifier, c.company) for c in candidates for f, r in c.options]
        allows = request_policy(sources)
        policy = FetchPolicy(max_in_flight=args.workers, min_interval=args.interval, request_budget=100_000,
                             request_timeout=15.0, run_deadline=6 * 3600.0)
        fetcher = RunFetcher(policy=policy, cache=FeedCache(ttl=0), refresh=True, allows=allows)
        lock = threading.Lock()
        claimed: set = set()
        args.state.parent.mkdir(parents=True, exist_ok=True)

        def work(candidate: Candidate) -> None:
            for family, region in candidate.options:
                if SOURCE_REGISTRY[family].status != "active":
                    continue
                source = source_for(family, region, candidate.identifier, candidate.company)
                with lock:
                    previous = state.get(source.source_id)
                    mine = previous is None and source.source_id not in claimed
                    claimed.add(source.source_id)
                if previous is None and not mine:
                    continue  # another line names the same board; it is checked once
                if previous is None:
                    outcome = check_board(source, fetcher, adapters)
                    record = {"source_id": source.source_id, "checked_on": date.today().isoformat(),
                              "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                              **outcome}
                    with lock:
                        state[source.source_id] = record
                        with args.state.open("a", encoding="utf-8") as handle:
                            handle.write(json.dumps(record) + "\n")
                    mark = "ok " if record["ok"] else "-- "
                    print(f"{mark}{source.source_id:48} {record.get('postings', record.get('message'))}",
                          flush=True)
                    previous = record
                if previous.get("ok"):
                    break

        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            list(pool.map(work, candidates))
        print(f"requests made: {fetcher.requests_made}")

    entries = build_entries(candidates, state, date.today())
    # The candidate list is the source of truth: the output is rebuilt from it and the state.
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(dump_catalogue(entries, verified_with=TOOL_ID), encoding="utf-8")
    load_catalogue(args.output)  # validate what was written
    print(f"catalogue: {len(entries)} boards -> {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
