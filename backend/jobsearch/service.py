"""One job search, shared by the CLI, the API and the UI (R6, ADR 0033 §§3, 5–7).

:func:`search` runs the whole pipeline: collect every selected board
concurrently, normalise, deduplicate, apply the one query matcher and the
visibility filters, assess eligibility, rank, then apply **one** global page size
with a cursor. Every posting that does not reach the page is counted once, under
the stage that removed it.

:func:`search_profile` loads a stored profile, its source config and a saved
search, merges explicit values over saved values over profile defaults (R15), and
calls :func:`search` with the profile's private feed cache.

Pass a previous result's ``snapshot`` to re-filter or page without fetching (R5).
"""
from __future__ import annotations

import hashlib
import threading
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Callable, Mapping, Optional, Sequence

from jobsearch.contract import BoardAdapter, BoardState, BoardStatus, ProviderQuery
from jobsearch.fetch import FeedCache, FetchPolicy, RunFetcher, SystemClock
from jobsearch.match import Assessment, Candidate, Eligibility, assess, detect_seniority
from jobsearch.normalize import Annotations, annotate
from jobsearch.orchestrate import BoardOutcome, fetch_boards
from jobsearch.query import Haystack, Term, contains, match_query, parse_query, tokenize
from jobsearch.rank import (
    Funnel,
    Signal,
    decode_cursor,
    encode_cursor,
    is_recent,
    order_key,
    request_fingerprint,
    utcnow,
)
from models.job import FieldSource, JobField, Remote, normalise_country
from services.job_dedupe import deduplicate

DEFAULT_PAGE_SIZE = 10
FEED_CACHE_DIRNAME = "feed_cache"


# --- the request ------------------------------------------------------------------------------

class SearchValueError(ValueError):
    """A search value the engine refuses, with the field it belongs to (``problems`` paths)."""

    def __init__(self, field: str, message: str):
        super().__init__(message)
        self.field = field
        self.problems = [{"path": field, "message": message}]


@dataclass(frozen=True)
class SearchRequest:
    """What to search for. Unset values were already resolved from defaults."""

    query: str = ""
    title_only: bool = False
    country: str = ""
    city: str = ""
    remote_only: bool = False
    english_only: bool = False
    include_uncertain_locations: bool = True
    include_uncertain_eligibility: bool = True
    show_ineligible: bool = False
    #: Show postings the candidate dismissed (R18); they are hidden by default.
    show_dismissed: bool = False
    seniority: tuple = ()
    limit: int = DEFAULT_PAGE_SIZE
    cursor: Optional[str] = None
    refresh: bool = False
    source_ids: Optional[tuple] = None
    saved_search_id: Optional[str] = None

    def __post_init__(self) -> None:
        if type(self.limit) is not int or self.limit < 1:
            raise SearchValueError("limit", "The page size must be at least 1.")
        if self.country:
            code = normalise_country(self.country)
            if code is None:
                raise SearchValueError("country", "Unknown search country. Use a supported country name or code.")
            object.__setattr__(self, "country", code)
        object.__setattr__(self, "seniority", tuple(self.seniority or ()))
        if self.source_ids is not None:
            object.__setattr__(self, "source_ids", tuple(self.source_ids))

    def fingerprint(self) -> str:
        """Identity of the filters, for cursors. Paging values are excluded."""
        material = {name: getattr(self, name) for name in (
            "query", "title_only", "country", "city", "remote_only", "english_only",
            "include_uncertain_locations", "include_uncertain_eligibility",
            "show_ineligible", "show_dismissed", "seniority", "source_ids")}
        return request_fingerprint(material)

    def as_dict(self) -> dict:
        return {name: getattr(self, name) for name in self.__dataclass_fields__}


_REQUEST_FIELDS = (
    "country", "city", "remote_only", "english_only", "include_uncertain_locations",
    "include_uncertain_eligibility", "show_ineligible", "seniority", "limit",
)


def resolve_request(*, defaults=None, saved=None, **explicit) -> SearchRequest:
    """Explicit values override saved values, which override profile defaults (R15).

    ``None`` in ``explicit`` means "not given". An empty string is an explicit
    clear (for example ``--city ""``).
    """
    values: dict = {}
    if defaults is not None:
        values.update({name: getattr(defaults, name) for name in _REQUEST_FIELDS
                       if hasattr(defaults, name)})
        values["query"] = getattr(defaults, "keywords", "") or ""
    if saved is not None:
        filters = saved.filters.model_dump(exclude_none=True)
        values.update(filters)
        if saved.query is not None:
            values["query"] = saved.query
        if saved.source_ids is not None:
            values["source_ids"] = tuple(saved.source_ids)
        values["saved_search_id"] = saved.id
    values.update({name: value for name, value in explicit.items() if value is not None})
    known = SearchRequest.__dataclass_fields__
    return SearchRequest(**{name: value for name, value in values.items() if name in known})


# --- results ----------------------------------------------------------------------------------

@dataclass(frozen=True)
class SearchSnapshot:
    """The fetched boards one search ranked. Reuse it to re-filter for free (R5)."""

    id: str
    fetched_at: datetime
    boards: tuple

    @classmethod
    def of(cls, boards: Sequence[BoardOutcome], fetched_at: datetime) -> "SearchSnapshot":
        """The id depends on content only, so a cached rerun keeps cursors valid."""
        digest = hashlib.sha256()
        for outcome in boards:
            digest.update(f"\x1e{outcome.status.source_id}".encode("utf-8"))
            for job in outcome.jobs:
                digest.update(f"\x1f{job.key}\x1d{job.title}".encode("utf-8"))
        return cls(id=digest.hexdigest()[:16], fetched_at=fetched_at, boards=tuple(boards))


@dataclass(frozen=True)
class ResultItem:
    """One ranked posting with everything needed to explain it."""

    job: object
    rank: int
    score: int
    signals: tuple
    assessment: Assessment
    annotations: Annotations
    seniority: tuple
    location_confidence: str
    variants: tuple = ()
    assessed_locations: tuple = ()
    #: Shortlist status, "new" and freshness from the profile's state (R17, R18, R30).
    mark: object = None

    @property
    def aliases(self) -> tuple:
        """The other keys the search merged into this posting."""
        return tuple(variant.key for variant in self.variants)

    def as_dict(self) -> dict:
        return {
            "key": self.job.key,
            "aliases": list(self.aliases),
            "mark": self.mark.as_dict() if self.mark is not None else None,
            "rank": self.rank,
            "score": self.score,
            "signals": [signal.as_dict() for signal in self.signals],
            "eligibility": self.assessment.eligibility.value,
            "eligibility_label": self.assessment.eligibility.label,
            "primary_reason": self.assessment.primary_reason,
            "findings": [finding.as_dict() for finding in self.assessment.findings],
            "authorization": self.assessment.authorization,
            "sponsorship": self.assessment.sponsorship,
            "posting_language": self.annotations.posting_language,
            "language_requirements": [
                {"language": r.language, "level": r.level, "strength": r.strength,
                 "evidence": r.evidence} for r in self.annotations.requirements],
            "seniority": list(self.seniority),
            "location_confidence": self.location_confidence,
            "job": self.job.as_dict(),
            "variants": [{"source": v.source, "source_id": v.source_id, "url": v.url,
                          "title": v.title, "location": v.location_raw,
                          "country": v.country.as_dict(), "requisition_id": v.requisition_id}
                         for v in self.variants],
            "assessed_locations": [{"country": country, "eligibility": assessment.eligibility.value,
                                    "authorization": assessment.authorization}
                                   for country, assessment in self.assessed_locations],
        }


@dataclass(frozen=True)
class SearchResult:
    request: SearchRequest
    snapshot: SearchSnapshot
    funnel: Funnel
    items: tuple
    next_cursor: Optional[str]
    query: str
    notes: tuple = ()

    @property
    def boards(self) -> tuple:
        return tuple(outcome.status for outcome in self.snapshot.boards)

    @property
    def link_cards(self) -> tuple:
        from jobsearch.registry import workday_link

        cards = []
        for outcome in self.snapshot.boards:
            entry = outcome.entry
            url = workday_link(entry)
            if url is not None:
                cards.append({"source_id": entry.source_id, "label": entry.label, "url": url})
        return tuple(cards)

    def as_dict(self) -> dict:
        return {
            "request": self.request.as_dict(),
            "query": self.query,
            "snapshot_id": self.snapshot.id,
            "fetched_at": self.snapshot.fetched_at.isoformat(),
            "boards": [status.as_dict() for status in self.boards],
            "link_cards": list(self.link_cards),
            "funnel": self.funnel.as_dict(),
            "results": [item.as_dict() for item in self.items],
            "next_cursor": self.next_cursor,
            "notes": list(self.notes),
        }


# --- the pipeline -----------------------------------------------------------------------------

def _location_confidence(job) -> str:
    if job.country.value is None:
        return "unknown"
    return "inferred" if job.country.source is FieldSource.INFERRED else "verified"


def _city_matches(job, city: str) -> Optional[bool]:
    """``True``/``False`` when the posting names a place, ``None`` when it does not."""
    wanted = tokenize(city)
    places = " ".join(part for part in (job.city.value, job.location_raw) if part)
    if not places.strip():
        return None
    have = tokenize(places)
    width = len(wanted)
    return any(have[index:index + width] == wanted for index in range(len(have) - width + 1))


def _visible(job, annotations: Annotations, seniority: tuple, request: SearchRequest) -> Optional[str]:
    """The exclusion reason for the visibility filters, or ``None`` to keep."""
    confidence = _location_confidence(job)
    if request.country:
        if confidence == "unknown":
            if not request.include_uncertain_locations:
                return "location_unknown"
        elif job.country.value != request.country:
            return "country_mismatch"
    if confidence != "verified" and not request.include_uncertain_locations:
        return "location_unknown"
    if request.city:
        city = _city_matches(job, request.city)
        if city is None and not request.include_uncertain_locations:
            return "location_unknown"
        if city is False:
            return "city_mismatch"
    if request.remote_only and job.resolved_remote() is not Remote.REMOTE:
        return "not_remote"
    if request.english_only and annotations.posting_language != "en":
        return "not_english"
    if request.seniority and seniority and not set(seniority) & set(request.seniority):
        return "seniority_mismatch"
    return None


def _skill_terms(skills: Sequence[str]) -> tuple:
    terms = []
    for skill in skills:
        tokens = tokenize(skill)
        if tokens:
            terms.append((skill, Term(tokens=tokens, text=" ".join(tokens))))
    return tuple(terms)


def _signals(job, match, haystack: Haystack, assessment: Assessment, seniority: tuple,
             candidate: Candidate, skill_terms: tuple, request: SearchRequest,
             now: datetime) -> tuple:
    signals = []
    if match.title_terms:
        signals.append(Signal("query_in_title", ", ".join(match.title_terms)))
    found_skills = []
    for name, term in skill_terms:
        if (contains(haystack.title, haystack.title_forms, term)
                or contains(haystack.body, haystack.body_forms, term)):
            found_skills.append(name)
    if found_skills:
        signals.append(Signal("skills", ", ".join(found_skills[:5])))
    fit = [level for level in seniority if level in candidate.seniority_preferences]
    if fit:
        signals.append(Signal("seniority_fit", ", ".join(fit)))
    if assessment.languages_met:
        signals.append(Signal("languages_met", ", ".join(assessment.languages_met)))
    if request.city and _city_matches(job, request.city):
        signals.append(Signal("location_match", request.city))
    if (assessment.sponsorship == "offered"
            and assessment.authorization in ("needs_support", "own_permit")):
        signals.append(Signal("sponsorship_offered", assessment.sponsorship_evidence or ""))
    if is_recent(job.posted_at, now):
        signals.append(Signal("recent", job.posted_at.date().isoformat()))
    return tuple(signals)


_ELIGIBILITY_ORDER = {Eligibility.ELIGIBLE: 0, Eligibility.UNCERTAIN: 1, Eligibility.INELIGIBLE: 2}


def _assess_locations(job, annotations: Annotations, candidate: Candidate, request: SearchRequest):
    codes = job.location_countries
    if not codes:
        return job, assess(job, annotations, candidate), ()
    locations = []
    for code in codes:
        location = job if job.country.is_verified and job.country.value == code else replace(
            job, country=JobField.structured(code, note="one of the provider's published locations"),
        )
        locations.append((location, assess(location, annotations, candidate)))
    assessed = tuple((location.country.value, result) for location, result in locations)
    if request.country and request.country not in codes:
        return job, assess(job, annotations, candidate), assessed
    selected = min(locations, key=lambda item: (
        bool(request.country and item[0].country.value != request.country),
        _ELIGIBILITY_ORDER[item[1].eligibility],
        item[0].country.value,
    ))
    return (*selected, assessed)


def _visible_location(job, request: SearchRequest):
    if request.country and request.country in job.location_countries:
        return replace(job, country=JobField.structured(
            request.country, note="one of the provider's published locations",
        ))
    if not request.country and job.location_countries and not job.country.is_verified:
        # Keep an explicit list visible with strict confidence; assess every
        # published market independently after the location filter.
        return replace(job, country=JobField.structured(
            job.location_countries[0], note="one of the provider's published locations",
        ))
    return job


def _uncertain_location_pair(job, request: SearchRequest) -> bool:
    return bool(request.city and request.country and job.location_countries and not job.country.is_verified)


def rank_snapshot(snapshot: SearchSnapshot, request: SearchRequest, candidate: Candidate,
                  *, now: Optional[datetime] = None, state=None) -> SearchResult:
    """Run the local pipeline over fetched boards. Makes no request."""
    now = now or utcnow()
    query = parse_query(request.query, title_only=request.title_only)
    funnel = Funnel()
    entries = {outcome.entry.source_id: outcome.entry for outcome in snapshot.boards}
    annotated: dict = {}
    jobs = []
    for outcome in snapshot.boards:
        funnel.raw_records += outcome.status.raw_records
        for job in outcome.jobs:
            job, annotations = annotate(job, entries.get(job.source))
            annotated[id(job)] = annotations
            jobs.append(job)
    funnel.normalized = len(jobs)
    funnel.parse_errors = max(0, funnel.raw_records - funnel.normalized)

    groups = deduplicate(jobs, require_location_proof=True)
    funnel.deduplicated = len(groups)
    funnel.duplicates_merged = funnel.normalized - funnel.deduplicated

    skill_terms = _skill_terms(candidate.skills)
    ranked = []
    for group in groups:
        variants = (group.primary, *group.merged)
        candidates = []
        visible_reason = None
        any_match = False
        for variant in variants:
            annotations = annotated[id(variant)]
            haystack = Haystack.of(variant.title, variant.description)
            match = match_query(query, haystack)
            if not match.matched:
                continue
            any_match = True
            seniority, _ = detect_seniority(variant.title)
            reason = _visible(_visible_location(variant, request), annotations, seniority, request)
            if (reason is None and _uncertain_location_pair(variant, request)
                    and not request.include_uncertain_locations):
                reason = "location_unknown"
            if reason:
                visible_reason = visible_reason or reason
                continue
            job, assessment, locations = _assess_locations(variant, annotations, candidate, request)
            signals = _signals(job, match, haystack, assessment, seniority, candidate,
                               skill_terms, request, now)
            candidates.append((variant, job, signals, assessment, annotations, seniority, locations))
        if not any_match:
            funnel.exclude("query_mismatch")
            continue
        funnel.matched += 1
        group_keys = tuple(variant.key for variant in variants)
        if state is not None and not request.show_dismissed and state.is_dismissed(group_keys):
            funnel.exclude("dismissed")
            continue
        if not candidates:
            funnel.exclude(visible_reason)
            continue
        variant, job, signals, assessment, annotations, seniority, locations = min(
            candidates, key=lambda row: (
                _ELIGIBILITY_ORDER[row[3].eligibility],
                order_key(len(row[2]), row[1].posted_at, row[1].key),
            ),
        )
        if assessment.eligibility is Eligibility.ELIGIBLE:
            funnel.eligible += 1
        elif assessment.eligibility is Eligibility.UNCERTAIN:
            funnel.check += 1
            if not request.include_uncertain_eligibility:
                funnel.exclude("eligibility_check_hidden")
                continue
        else:
            funnel.ineligible += 1
            if not request.show_ineligible:
                funnel.exclude("ineligible_hidden")
                continue
        ranked.append((order_key(len(signals), job.posted_at, job.key), job, signals,
                       assessment, annotations, seniority,
                       tuple(other for other in variants if other is not variant), locations,
                       "unknown" if _uncertain_location_pair(variant, request) else _location_confidence(job)))

    ranked.sort(key=lambda row: row[0])
    funnel.ranked = len(ranked)
    if state is not None:
        funnel.new = sum(1 for row in ranked if state.is_new((row[1].key, *(v.key for v in row[6]))))
    request_id = request.fingerprint()
    offset = decode_cursor(request.cursor, snapshot.id, request_id)
    page = ranked[offset:offset + request.limit]
    items = tuple(
        ResultItem(job=job, rank=offset + position + 1, score=len(signals), signals=signals,
                   assessment=assessment, annotations=annotations, seniority=seniority,
                   location_confidence=confidence, variants=variants,
                   assessed_locations=locations,
                   mark=state.mark(job.key, tuple(v.key for v in variants)) if state is not None else None)
        for position, (_key, job, signals, assessment, annotations, seniority, variants, locations, confidence)
        in enumerate(page)
    )
    funnel.displayed = len(items)
    end = offset + len(items)
    next_cursor = encode_cursor(end, snapshot.id, request_id) if end < len(ranked) else None
    notes = []
    if state is not None and state.shortlist.problem:
        notes.append(f"The shortlist could not be read ({state.shortlist.problem}), "
                     "so no dismissed posting was hidden.")
    if candidate.authorization_configured is False:
        notes.append("The profile declares no work-authorisation rules, so eligibility "
                     "by country was not checked.")
    return SearchResult(request=request, snapshot=snapshot, funnel=funnel, items=items,
                        next_cursor=next_cursor, query=query.describe(), notes=tuple(notes))


def select_sources(sources: Sequence, source_ids: Optional[Sequence[str]]) -> tuple:
    """All enabled entries, or exactly the listed ``source_id`` values (R15)."""
    if source_ids is None:
        return tuple(entry for entry in sources if entry.enabled)
    by_id = {entry.source_id: entry for entry in sources}
    missing = [source_id for source_id in source_ids if source_id not in by_id]
    if missing:
        raise ValueError(f"Unknown source IDs: {', '.join(missing)}.")
    return tuple(by_id[source_id] for source_id in source_ids)


def search(
    request: SearchRequest,
    *,
    profile,
    sources: Sequence,
    adapters: Optional[Mapping[str, BoardAdapter]] = None,
    transport=None,
    policy: Optional[FetchPolicy] = None,
    cache: Optional[FeedCache] = None,
    clock=None,
    cancel: Optional[threading.Event] = None,
    progress: Optional[Callable[[BoardStatus], None]] = None,
    snapshot: Optional[SearchSnapshot] = None,
    now: Optional[datetime] = None,
    state_scope: Optional["StateScope"] = None,
) -> SearchResult:
    """Search ``sources`` for ``profile``. The single entry point (R6).

    With ``state_scope`` (a profile), a freshly fetched snapshot is recorded in the
    profile's sweep before any filter (R17), dismissed postings are hidden (R18) and
    each result is marked with its shortlist status, "new" and freshness (R30).
    """
    query = parse_query(request.query, title_only=request.title_only)  # fail before fetching
    candidate = Candidate.from_profile(profile)
    fetched = snapshot is None or request.refresh
    if fetched:
        from jobsearch.registry import default_adapters, request_policy

        selected = select_sources(sources, request.source_ids)
        allows = request_policy(selected) if adapters is None or transport is None else None
        registered = default_adapters() if adapters is None else adapters
        clock = clock or SystemClock()
        policy = policy or FetchPolicy()
        fetcher = RunFetcher(transport, policy=policy, clock=clock,
                             cache=cache or FeedCache(ttl=policy.cache_ttl, clock=clock),
                             cancel=cancel, refresh=request.refresh, allows=allows)
        hint = ProviderQuery(
            terms=tuple(term.text for term in query.positive_terms()),
            country=request.country or None, city=request.city or None,
            remote_only=request.remote_only,
        )
        boards = fetch_boards(selected, registered, fetcher, hint,
                              progress=progress)
        snapshot = SearchSnapshot.of(boards, clock.wall())
        request = replace(request, refresh=False)
    if state_scope is None:
        return rank_snapshot(snapshot, request, candidate, now=now)
    cancelled = bool(cancel is not None and cancel.is_set()) or any(
        outcome.status.state is BoardState.CANCELLED for outcome in snapshot.boards)
    return _rank_with_state(snapshot, request, candidate, state_scope, now=now,
                            record=fetched, cancelled=cancelled)


@dataclass(frozen=True)
class StateScope:
    """Whose sweep and shortlist a search reads and records (R17, R18, R30)."""

    profile_id: str
    store: object = None


def _rank_with_state(snapshot, request, candidate, scope: StateScope, *, now, record: bool,
                     cancelled: bool) -> SearchResult:
    from jobsearch import state as job_state

    run_key = request.saved_search_id or job_state.ADHOC_RUN
    shortlist = job_state.load_shortlist(scope.profile_id, store=scope.store)
    if not record:
        sweep = job_state.load_sweep(scope.profile_id, store=scope.store)
        view = job_state.StateView(sweep, shortlist, sweep.baseline(run_key))
        return rank_snapshot(snapshot, request, candidate, now=now, state=view)
    try:
        with job_state.update_sweep(scope.profile_id, store=scope.store,
                                     now=now or snapshot.fetched_at) as sweep:
            fresh = sweep.record_snapshot(snapshot, cancelled=cancelled)
            # A cached rerun is the same run again, unless the search has never been recorded.
            advance = not cancelled and (fresh or sweep.run(run_key) is None)
            if advance:
                sweep.record_run(run_key, snapshot, new=0, ranked=0)
            view = job_state.StateView(sweep, shortlist, sweep.baseline(run_key))
            result = rank_snapshot(snapshot, request, candidate, now=now, state=view)
            if not cancelled:
                sweep.update_run_counts(run_key, snapshot, new=result.funnel.new, ranked=result.funnel.ranked)
    except OSError:
        # The search still answers; only its memory of what it saw is lost this time.
        sweep = job_state.load_sweep(scope.profile_id, store=scope.store)
        view = job_state.StateView(sweep, shortlist, sweep.baseline(run_key))
        result = rank_snapshot(snapshot, request, candidate, now=now, state=view)
        return replace(result, notes=result.notes + (
            "This search could not be recorded, so expiry and \"new\" marks were not updated.",))
    return result


@dataclass(frozen=True)
class PreparedSearch:
    """A profile's search, resolved and validated, before anything is fetched."""

    profile_id: str
    profile: object
    request: SearchRequest
    sources: tuple
    store: object

    @property
    def selected(self) -> tuple:
        """The boards this search reads, in config order."""
        return select_sources(self.sources, self.request.source_ids)


def _profile_store(store):
    from services.profile_store import ProfileStore

    store = store if isinstance(store, ProfileStore) or store is None else ProfileStore.at(store)
    if store is None:
        from config import Config
        store = ProfileStore.from_config(Config.from_env())
    return store


def prepare_profile_search(
    profile_id: str,
    *,
    store=None,
    saved_search_id: Optional[str] = None,
    **explicit,
) -> PreparedSearch:
    """Load the profile, its sources and a saved search; resolve and validate the request.

    Explicit values override saved values, which override profile defaults (R15).
    Raises ``ValueError`` (or :class:`jobsearch.query.QueryError`) before any fetch.
    """
    from jobsearch.config import load_sources
    from jobsearch.saved import load_saved_searches

    store = _profile_store(store)
    profile = store.load(profile_id)
    config = load_sources(profile_id, store=store).config
    saved = None
    if saved_search_id:
        saved = load_saved_searches(profile_id, store=store).config.get(saved_search_id)
        missing = saved.missing_source_ids(config)
        if missing and explicit.get("source_ids") is None:
            raise ValueError(f"Saved search has missing source IDs: {', '.join(missing)}.")
    unknown = set(explicit) - set(SearchRequest.__dataclass_fields__)
    if unknown:
        raise TypeError(f"Unknown search fields: {', '.join(sorted(unknown))}.")
    request = resolve_request(defaults=profile.job_search, saved=saved, **explicit)
    parse_query(request.query, title_only=request.title_only)
    prepared = PreparedSearch(profile_id, profile, request, tuple(config.sources), store)
    prepared.selected  # unknown explicit source ids fail here, before fetching
    return prepared


def run_prepared(prepared: PreparedSearch, **kwargs) -> SearchResult:
    """Search a :class:`PreparedSearch` with the profile's private feed cache (R5)."""
    if kwargs.get("cache") is None and kwargs.get("snapshot") is None:
        kwargs["cache"] = profile_feed_cache(prepared.profile_id, prepared.store,
                                             kwargs.get("policy"), kwargs.get("clock"))
    kwargs.setdefault("state_scope", StateScope(prepared.profile_id, prepared.store))
    return search(prepared.request, profile=prepared.profile, sources=prepared.sources, **kwargs)


def search_profile(
    profile_id: str,
    *,
    store=None,
    saved_search_id: Optional[str] = None,
    **kwargs,
) -> SearchResult:
    """Load a stored profile's sources and saved search, then :func:`search`.

    Keyword arguments named like :class:`SearchRequest` fields are explicit values
    (``None`` = not given). Others pass through to :func:`search`.
    """
    request_fields = set(SearchRequest.__dataclass_fields__)
    explicit = {name: kwargs.pop(name) for name in list(kwargs) if name in request_fields}
    prepared = prepare_profile_search(profile_id, store=store, saved_search_id=saved_search_id,
                                      **explicit)
    return run_prepared(prepared, **kwargs)


def profile_feed_cache(profile_id: str, store, policy: Optional[FetchPolicy] = None,
                       clock=None) -> FeedCache:
    """The profile's private, ten-minute feed cache (R5)."""
    from jobsearch.storage import profile_document_path

    policy = policy or FetchPolicy()
    directory = profile_document_path(profile_id, FEED_CACHE_DIRNAME, store=store)
    return FeedCache(directory, ttl=policy.cache_ttl, clock=clock or SystemClock())
