"""Provenance and request policy for job-source families (R2).

A supported interface and an approved request template are separate from the
runtime robots verdict. A recorded observation never overrides robots.txt.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Callable, Iterable
from urllib.parse import urlsplit

from jobsearch.config import SourceEntry, endpoint_for_source
from jobsearch.contract import AdapterCapabilities, BoardAdapter, PolicyBlocked
from jobsearch.sources.existing import (
    ArbeitnowAdapter, GreenhouseAdapter, LeverAdapter, PersonioAdapter, SoftgardenAdapter,
)
from jobsearch.sources.aggregators import JoobleAdapter, jooble_url
from jobsearch.sources.public_ats import (
    DvinciAdapter, RecruiteeAdapter, TeamtailorAdapter, WorkableAdapter,
)


@dataclass(frozen=True)
class SourceRegistration:
    family: str
    adapter: BoardAdapter | None
    status: str
    auth: str
    terms: str
    robots: str
    evidence_url: str
    official_rate_limit: str | None = None
    server_filters: frozenset[str] = frozenset()
    verified_on: date = date(2026, 11, 30)
    note: str | None = None

    @property
    def capabilities(self) -> AdapterCapabilities:
        if self.adapter is not None:
            return self.adapter.capabilities
        return AdapterCapabilities(
            server_filters=self.server_filters,
            requires_key=self.auth != "none",
            full_inventory=False,
            cache="none",
        )

    @property
    def local_filters(self) -> frozenset[str]:
        filters = frozenset({"keywords", "country", "city", "language", "remote", "seniority", "eligibility"})
        return filters - self.capabilities.server_filters


def _active(adapter: BoardAdapter, *, terms: str, robots: str, evidence: str,
            rate: str | None = None) -> SourceRegistration:
    return SourceRegistration(adapter.family, adapter, "active", "none", terms, robots, evidence, rate)


_REGISTRATIONS = (
    _active(SoftgardenAdapter(), terms="employer-published data feed",
            robots="sampled career hosts allowed the feed", evidence="https://softgarden.com/en/terms/"),
    _active(PersonioAdapter(), terms="employer-enabled public XML publication",
            robots="sampled career hosts allowed XML",
            evidence="https://developer.personio.de/docs/retrieving-open-job-positions"),
    _active(LeverAdapter(), terms="published postings are available for third-party search",
            robots="both API origins allowed the listing path with crawl-delay 1",
            evidence="https://github.com/lever/postings-api"),
    _active(GreenhouseAdapter(), terms="public Job Board API GET",
            robots="API origin allowed the jobs path", evidence="https://docs.greenhouse.io/job-board.html"),
    _active(ArbeitnowAdapter(), terms="transient personal, non-commercial viewing with attribution",
            robots="API path allowed", evidence="https://www.arbeitnow.com/terms"),
    _active(RecruiteeAdapter(), terms="public formatted XML is exempt from Careers JSON authentication",
            robots="sampled career hosts allowed formatted XML",
            evidence="https://support.recruitee.com/en/articles/8213076-faq-api"),
    _active(TeamtailorAdapter(), terms="public RSS publication to other systems",
            robots="sampled career hosts allowed RSS",
            evidence="https://support.teamtailor.com/en/articles/11171756-rss-feed-how-to-guide"),
    _active(WorkableAdapter(), terms="public careers widget GET",
            robots="documented route and exact widget redirect were allowed",
            evidence="https://help.workable.com/hc/en-us/articles/115012771647-Using-the-Workable-API-to-create-a-careers-page"),
    _active(DvinciAdapter(), terms="opt-in public default portal",
            robots="sampled default portal paths allowed",
            evidence="https://static.dvinci-easy.com/files/d.vinci%20job-publication-api.html"),
    SourceRegistration("ashby", None, "hold", "none", "public listing API documented", "API robots returned 401",
                       "https://developers.ashbyhq.com/docs/public-job-posting-api",
                       note="Ashby is on hold until its API robots policy can be verified (ADR 0033 §1)."),
    SourceRegistration("workday_link", None, "link_only", "none", "manual careers navigation", "no requests",
                       "https://www.workday.com/en-us/legal/terms-of-use.html"),
    SourceRegistration("workday_cxs", None, "hold", "none", "no reviewed tenant/site permission",
                       "CXS paths unmatched in sampled rules", "https://www.workday.com/en-us/legal/terms-of-use.html",
                       note="Workday listing access requires an approved ADR and verified tenant/site permission."),
    SourceRegistration("jooble", JoobleAdapter(), "active", "regional_env_key",
                       "official REST API, one key per country; no published clause forbids personal use",
                       "documented search API path allowed on the regional hosts (2026-11-30)",
                       "https://help.jooble.org/en/support/solutions/articles/60001448238-rest-api-documentation",
                       "100 requests per UTC day per regional key", frozenset({"keywords", "country", "city"}),
                       verified_on=date(2026, 12, 10),
                       note="Jooble needs the owner's key for each country in .env (JOOBLE_API_KEY_IE)."),
    SourceRegistration("adzuna", None, "hold", "env_key_pair", "personal job search is permitted by API terms",
                       "API origin disallows all automated paths", "https://developer.adzuna.com/docs/terms_of_service",
                       server_filters=frozenset({"keywords", "country", "city"})),
    SourceRegistration("join", None, "deferred", "employer_admin_env_key", "Advanced or Enterprise plan",
                       "no usable API robots policy", "https://docs.join.com/reference/listjobs",
                       "600 requests per 60 seconds and 100 requests per 10 seconds per v3 key",
                       frozenset({"language"})),
    SourceRegistration("smartrecruiters", None, "excluded", "none", "public Posting API documented",
                       "wildcard disallows the API origin", "https://developers.smartrecruiters.com/docs/posting-api",
                       server_filters=frozenset({"keywords", "country", "city", "language"})),
)
SOURCE_REGISTRY = {entry.family: entry for entry in _REGISTRATIONS}


@dataclass(frozen=True)
class _HeldAdapter:
    family: str
    capabilities: AdapterCapabilities
    reason: str

    def unavailable_reason(self, entry) -> str:
        if self.family == "workday_cxs" and not entry.opt_in:
            return "Workday listing access is not opted in. Open the careers link directly."
        return self.reason

    def fetch(self, entry, ctx, hint):
        raise PolicyBlocked(self.unavailable_reason(entry))


def default_adapters() -> dict[str, BoardAdapter]:
    """The registered engine adapters, including explicit policy holds."""
    return {
        family: registration.adapter or _HeldAdapter(family, registration.capabilities, registration.note)
        for family, registration in SOURCE_REGISTRY.items()
        if registration.adapter is not None or registration.note is not None
    }


def _permitted_routes(entry: SourceEntry) -> set[str]:
    registration = SOURCE_REGISTRY[entry.family]
    base = endpoint_for_source(entry)
    if registration.status != "active" or not entry.enabled:
        return set()
    if base is None and entry.family != "jooble":
        return set()
    routes = {base}
    maximum = registration.capabilities.max_pages
    if entry.family == "arbeitnow":
        routes = {f"{base}?page={page}" for page in range(1, maximum + 1)}
    elif entry.family == "teamtailor":
        routes.update(f"{base}?offset={100 * page}&per_page=100" for page in range(1, maximum))
    elif entry.family == "jooble":
        url = jooble_url(entry)
        routes = {url} if url else set()
    elif entry.family == "workable":
        routes.add(f"https://apply.workable.com/api/v1/widget/accounts/{entry.token}?details=true")
    return routes


def request_policy(entries: Iterable[SourceEntry]) -> Callable[[str, str], bool]:
    """Build board-local HTTPS listing and robots allowlists."""
    urls = {}
    for entry in entries:
        routes = _permitted_routes(entry)
        robots = {f"https://{urlsplit(route).netloc}/robots.txt" for route in routes}
        urls[entry.source_id] = routes | robots

    def allows(source_id: str, url: str) -> bool:
        return url in urls.get(source_id, ())

    return allows


def boards_per_search(entries: Iterable[SourceEntry], request_budget: int) -> int:
    """How many of these boards one search can read within its request budget, in list order.

    A board costs at least its first listing request, plus one robots.txt request the
    first time its host is seen. Larger boards need more pages, so this is an upper bound.
    """
    seen: set = set()
    spent = read = 0
    for entry in entries:
        routes = sorted(_permitted_routes(entry))
        host = urlsplit(routes[0]).netloc if routes else entry.source_id
        cost = 1 + (host not in seen)
        if spent + cost > request_budget:
            break
        seen.add(host)
        spent += cost
        read += 1
    return read


def workday_link(entry: SourceEntry) -> str | None:
    if not entry.enabled:
        return None
    if entry.family == "workday_link":
        return entry.careers_url
    if entry.family == "workday_cxs":
        return f"https://{entry.tenant}.{entry.instance}.myworkdayjobs.com/{entry.site}"
    return None
