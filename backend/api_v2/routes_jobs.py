"""``/api/v2`` job-search routes on the shared engine (WP7a; R1, R7, R15, R22, ADR 0033 §10).

Every route delegates to ``jobsearch``: ``service`` resolves and runs a search,
``manage`` edits the profile's ``job_sources.yaml`` and ``saved_searches.yaml`` (backup
and atomic write), ``present`` gives each engine value its label. The routes add only
HTTP: the candidate check, the run plumbing and error translation. No source decision,
matching rule or funnel arithmetic lives here or in the Svelte screen.

A search is a run, like a generation run (ADR 0031): ``POST .../jobs/searches`` returns
``202`` with an events URL, the server-sent events report each board as it finishes,
``cancel`` stops scheduling further requests, and a reloaded page reattaches with
``Last-Event-ID``. The run keeps its snapshot in memory, so paging reads no board again.
Search is free: no key and no model call.
"""
from __future__ import annotations

import re
import threading
from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, Header, Query
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from jobsearch.contract import BoardState
from jobsearch import manage, present, service
from models.profile import JobSeniority
from services import app_bridge as bridge

from . import runs as run_module
from .errors import api_error, translate
from .routes import _ERRORS, PREFIX, RUN_ID, Candidate, candidate
from .security import local_only

router = APIRouter(
    prefix=PREFIX,
    dependencies=[Depends(local_only)],
    tags=["v2"],
    generate_unique_id_function=lambda route: route.name,
)

#: Extra keyword arguments for :func:`jobsearch.service.run_prepared` (a transport,
#: clock or fetch policy). Empty in the app; the tests and the e2e server set a
#: recorded transport here, so no test reaches the network (R25).
SEARCH_RUNTIME: Dict[str, Any] = {}

SOURCE_ID = re.compile(r"^[a-z_]+(?::[A-Za-z0-9_.-]+){0,3}$")
SEARCH_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
#: The largest page a client may ask for. A screen option, not a rule of the engine.
PAGE_SIZE_MAX = 100
#: How long a results request waits for a run whose terminal event was just sent.
FINISH_WAIT_SECONDS = 5.0


# --- schemas --------------------------------------------------------------------------------


class _Open(BaseModel):
    model_config = ConfigDict(extra="allow")


class Labelled(BaseModel):
    value: str
    label: str


class BoardStateLabel(BaseModel):
    state: str
    label: str
    group: str
    tone: str


class ExclusionLabel(BaseModel):
    reason: str
    label: str


class SearchVocabulary(BaseModel):
    board_states: List[BoardStateLabel]
    exclusions: List[ExclusionLabel]
    seniority: List[Labelled]


class SearchValues(BaseModel):
    """A resolved search: explicit values over saved values over profile defaults (R15)."""

    query: str
    title_only: bool
    country: str
    city: str
    remote_only: bool
    english_only: bool
    include_uncertain_locations: bool
    include_uncertain_eligibility: bool
    show_ineligible: bool
    seniority: List[str]
    limit: int
    cursor: Optional[str] = None
    refresh: bool = False
    source_ids: Optional[List[str]] = None
    saved_search_id: Optional[str] = None


class JobSearchDefaults(BaseModel):
    values: SearchValues
    vocabulary: SearchVocabulary
    page_size_max: int
    enabled_boards: int
    configured_boards: int


class JobSearchStart(BaseModel):
    """Start a search. ``null`` means "not given": the saved search or profile default applies."""

    model_config = ConfigDict(extra="forbid")

    query: Optional[str] = Field(default=None, max_length=500)
    title_only: Optional[bool] = None
    country: Optional[str] = Field(default=None, max_length=80)
    city: Optional[str] = Field(default=None, max_length=120)
    remote_only: Optional[bool] = None
    english_only: Optional[bool] = None
    include_uncertain_locations: Optional[bool] = None
    include_uncertain_eligibility: Optional[bool] = None
    show_ineligible: Optional[bool] = None
    seniority: Optional[List[JobSeniority]] = None
    limit: Optional[int] = Field(default=None, ge=1, le=PAGE_SIZE_MAX)
    source_ids: Optional[List[str]] = None
    saved_search_id: Optional[str] = None
    refresh: bool = False


class SearchStarted(BaseModel):
    run_id: str
    profile_id: str
    events_url: str
    cancel_url: str
    results_url: str
    values: SearchValues


class SearchOutcome(BaseModel):
    ok: bool
    state: Literal["complete", "partial", "cancelled", "failed"]
    error: str = ""
    error_code: Optional[str] = None
    ranked: int = 0
    boards_total: int = 0


class SearchEvent(_Open):
    type: str
    seq: int
    at: str
    label: str = ""
    data: Dict[str, Any] = Field(default_factory=dict)


class SearchRunStatus(BaseModel):
    run_id: str
    profile_id: str
    state: Literal["running", "finished"]
    created_at: str
    cancel_requested: bool
    last_seq: int
    outcome: Optional[SearchOutcome] = None
    events: List[SearchEvent] = Field(default_factory=list)


class SearchCancelled(BaseModel):
    run_id: str
    cancel_requested: bool
    finished: bool
    note: str


class SourceHealthView(BaseModel):
    """A board's health across searches (R32)."""

    last_success: Optional[str] = None
    last_failure: Optional[str] = None
    failure_kind: Optional[str] = None
    consecutive_failures: int = 0
    failing: bool = False
    cache_age_seconds: Optional[int] = None
    cache_age_label: Optional[str] = None
    fix_hint: Optional[str] = None
    label: str
    tone: str


class BoardStatusView(BaseModel):
    source_id: str
    family: str
    family_name: str
    label: str
    state: str
    state_label: str
    group: str
    tone: str
    jobs: int
    raw_records: int
    requests: int
    message: Optional[str] = None
    retry_at: Optional[str] = None
    complete: bool
    notes: List[str]
    health: Optional[SourceHealthView] = None


class LinkCard(BaseModel):
    source_id: str
    label: str
    url: str


class FunnelExclusion(BaseModel):
    reason: str
    label: str
    count: int


class FunnelView(BaseModel):
    raw_records: int
    normalized: int
    parse_errors: int
    deduplicated: int
    duplicates_merged: int
    matched: int
    eligible: int
    check: int
    ineligible: int
    hidden: int
    ranked: int
    displayed: int
    exclusions: List[FunnelExclusion]


class PostingView(BaseModel):
    title: str
    company: str
    url: str
    location_raw: Optional[str] = None
    country: Optional[str] = None
    remote: str
    posted_at: Optional[str] = None
    description: str
    description_kind: str
    attribution: Optional[str] = None


class SignalView(BaseModel):
    name: str
    label: str
    detail: str


class FindingView(BaseModel):
    code: str
    eligibility: str
    detail: str
    evidence: Optional[str] = None


class LanguageRequirement(BaseModel):
    language: str
    level: Optional[str] = None
    strength: str
    evidence: Optional[str] = None


class DuplicateView(BaseModel):
    source: str
    label: str
    url: str


class Handoff(BaseModel):
    """What "Use this posting" passes to New application (``bridge.posting_handoff``)."""

    job_description: str
    company: str
    role: str
    work_country: str = Field(description="ISO code, only when the source verified it; otherwise empty.")
    provenance: Dict[str, Optional[str]]


class JobResultView(BaseModel):
    key: str
    rank: int
    job: PostingView
    source: str
    source_label: str
    family_name: str
    score: int = Field(description="Number of named match signals. A count, not a calibrated score.")
    signals: List[SignalView]
    eligibility: str
    eligibility_label: str
    eligibility_tone: str
    eligibility_meaning: str
    findings: List[FindingView]
    posting_language: str
    posting_language_label: str
    language_requirements: List[LanguageRequirement]
    seniority: List[str]
    location_confidence: str
    location_label: str
    has_description: bool
    duplicates: List[DuplicateView]
    handoff: Handoff


class PageInfo(BaseModel):
    first: int
    last: int
    total: int
    size: int


class JobSearchPage(BaseModel):
    request: SearchValues
    query: str
    snapshot_id: str
    fetched_at: str
    boards: List[BoardStatusView]
    link_cards: List[LinkCard]
    funnel: FunnelView
    results: List[JobResultView]
    page: PageInfo
    next_cursor: Optional[str] = None
    notes: List[str]
    cancelled: bool = False


class IdentifierField(BaseModel):
    field: str
    label: str
    hint: str


class RegionOption(BaseModel):
    value: str
    label: str


class SourceFamily(BaseModel):
    family: str
    name: str
    status: str
    status_label: str
    addable: bool
    reason: Optional[str] = None
    identifier: Optional[IdentifierField] = None
    regions: List[RegionOption]
    needs_company: bool
    needs_careers_url: bool
    verified_on: Optional[str] = None
    evidence_url: Optional[str] = None


class ConfiguredSource(BaseModel):
    source_id: str
    family: str
    family_name: str
    label: str
    identifier: Optional[str] = None
    company: Optional[str] = None
    country_hint: Optional[str] = None
    enabled: bool
    status: str
    status_label: str
    available: bool
    reason: Optional[str] = None
    aggregator: bool = False
    health: SourceHealthView


class SearchCapacity(BaseModel):
    """How many switched-on, readable boards one search can read (an upper bound)."""
    searchable: int
    per_search: int
    warning: Optional[str] = None


class JobSourcesView(BaseModel):
    revision: Optional[str] = None
    sources: List[ConfiguredSource]
    enabled_count: int
    capacity: Optional[SearchCapacity] = None
    families: List[SourceFamily]


class DomainOption(BaseModel):
    value: str
    label: str
    hint: str = ""


class CatalogueEntryView(BaseModel):
    id: str
    family: str
    family_name: str
    identifier: str
    company: str
    domains: List[Labelled]
    markets: List[Labelled]
    verified_on: str
    postings: int
    in_list: bool


class CatalogueView(BaseModel):
    """Public starter boards by domain and market (R3). Never tied to a candidate."""

    domains: List[DomainOption]
    markets: List[Labelled]
    entries: List[CatalogueEntryView]
    matching: int
    total: int
    verified_with: str


class CatalogueAddBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ids: List[str] = Field(min_length=1, max_length=500)
    expected_revision: Optional[str] = Field(description="The list's revision as read; null when no list exists yet.")


class CatalogueAdded(BaseModel):
    sources: JobSourcesView
    added: List[str]
    skipped: List[str]


class TargetSuggestion(BaseModel):
    value: str
    label: str
    selected: bool
    evidence: List[str]


class TargetSuggestions(BaseModel):
    domains: List[TargetSuggestion]
    markets: List[TargetSuggestion]
    titles: List[str]


class JobTargetsView(BaseModel):
    """The candidate's confirmed domains and markets, or suggestions to confirm (R31)."""

    revision: Optional[str] = None
    confirmed: bool
    domains: List[str]
    markets: List[str]
    domain_options: List[DomainOption]
    market_options: List[Labelled]
    suggestions: Optional[TargetSuggestions] = None
    #: Set when the saved file was unreadable; the next PUT (with ``revision``) replaces it.
    notice: Optional[str] = None


class JobTargetsSave(BaseModel):
    model_config = ConfigDict(extra="forbid")

    domains: List[str] = Field(max_length=20)
    markets: List[str] = Field(max_length=20)
    expected_revision: Optional[str] = None


class CoverageBoard(BaseModel):
    source_id: str
    label: str


class CoverageCellView(BaseModel):
    domain: str
    domain_label: str
    market: str
    market_label: str
    boards: List[CoverageBoard]
    aggregators: List[CoverageBoard]
    #: "Searchable via Jooble IE …" when a keyed aggregator searches this market. Never counts as covered.
    aggregator_note: Optional[str] = None
    #: Employer boards only.
    count: int
    covered: bool
    catalogue_available: int
    gap_message: Optional[str] = None


class CoverageView(BaseModel):
    """Usable boards per chosen domain and market, and the gaps (R31)."""

    domains: List[Labelled]
    markets: List[Labelled]
    cells: List[CoverageCellView]
    gaps: List[str]
    unclassified: List[CoverageBoard]
    note: str


class SourceSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    family: str = Field(max_length=40)
    identifier: Optional[str] = Field(default=None, max_length=200)
    company: Optional[str] = Field(default=None, max_length=200)
    country_hint: Optional[str] = Field(default=None, max_length=8)
    region: Optional[str] = Field(default=None, max_length=10)
    careers_url: Optional[str] = Field(default=None, max_length=2048)


class SourceAdd(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: SourceSpec
    expected_revision: Optional[str] = Field(description="The list's revision as read; null when no list exists yet.")


class SourceValidation(BaseModel):
    valid: bool
    source: Optional[ConfiguredSource] = None
    message: str = ""
    problems: List[Dict[str, str]] = Field(default_factory=list)


class SourceToggle(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool
    expected_revision: Optional[str]


class SourceImportText(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(max_length=100_000)


class SourceImport(SourceImportText):
    expected_revision: Optional[str]


class ImportIssue(BaseModel):
    line: int
    code: str
    message: str


class SourceImportPreview(BaseModel):
    added: List[ConfiguredSource]
    issues: List[ImportIssue]
    valid: bool


class SavedSearchView(_Open):
    id: str
    name: str
    query: Optional[str] = None
    source_ids: Optional[List[str]] = None
    filters: Dict[str, Any]
    missing_source_ids: List[str]


class SavedSearchesView(BaseModel):
    revision: Optional[str] = None
    searches: List[SavedSearchView]


class SavedSearchCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(max_length=200)
    query: Optional[str] = Field(default=None, max_length=500)
    country: Optional[str] = None
    city: Optional[str] = None
    remote_only: Optional[bool] = None
    english_only: Optional[bool] = None
    include_uncertain_locations: Optional[bool] = None
    include_uncertain_eligibility: Optional[bool] = None
    show_ineligible: Optional[bool] = None
    seniority: Optional[List[JobSeniority]] = None
    limit: Optional[int] = Field(default=None, ge=1, le=PAGE_SIZE_MAX)
    source_ids: Optional[List[str]] = None
    expected_revision: Optional[str]


# --- helpers --------------------------------------------------------------------------------


def _store(who: Candidate):
    return who.config.store


def _source_id(value: str) -> str:
    if not SOURCE_ID.match(value or ""):
        raise api_error(400, "invalid_source", "Invalid source identifier.")
    return value


def _search_id(value: str) -> str:
    if not SEARCH_ID.match(value or ""):
        raise api_error(400, "invalid_saved_search", "Invalid saved search identifier.")
    return value


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _search_run_or_404(who: Candidate, run_id: str) -> run_module.Run:
    run = run_module.search_registry.get(who.profile_id, run_id) if RUN_ID.match(run_id) else None
    if run is None:
        raise api_error(404, "unknown_run", "No such search for this candidate. Searches are kept until the server restarts.")
    return run


# --- setup ----------------------------------------------------------------------------------


@router.get("/profiles/{profile_id}/jobs/defaults", response_model=JobSearchDefaults, responses=_ERRORS)
def job_search_defaults(who: Candidate = Depends(candidate)):
    """The form's starting values (profile defaults, R15) and every label the screen shows."""
    with translate():
        prepared = service.prepare_profile_search(who.profile_id, store=_store(who))
        configured = manage.sources(who.profile_id, store=_store(who)).config
    return {
        "values": present.present_request(prepared.request),
        "vocabulary": present.vocabulary(),
        "page_size_max": PAGE_SIZE_MAX,
        "enabled_boards": sum(1 for entry in configured.sources if entry.enabled),
        "configured_boards": len(configured.sources),
    }


# --- search runs (R7) -----------------------------------------------------------------------


def _summarize(outcome) -> dict:
    return outcome


def _search_work(prepared):
    selected = prepared.selected

    def work(*, on_event, cancel_token):
        seq = [0]

        def emit(kind: str, label: str, data: dict) -> None:
            seq[0] += 1
            on_event({"type": kind, "seq": seq[0], "at": _now(), "label": label, "data": data})

        total = len(selected)
        emit("start", f"Reading {total} {'board' if total == 1 else 'boards'}", {
            "total": total,
            "boards": [{"source_id": e.source_id, "label": e.label,
                        "family_name": present.FAMILY_NAMES.get(e.family, e.family)} for e in selected],
        })
        done = [0]
        lock = threading.Lock()

        def progress(status) -> None:
            with lock:
                done[0] += 1
                count = done[0]
            board = present.present_board(status)
            emit("board", f"{board['label']}: {board['state_label']}", {**board, "done": count, "total": total})

        result = service.run_prepared(prepared, cancel=cancel_token.event, progress=progress, **SEARCH_RUNTIME)
        groups = [present.BOARD_STATES.get(s.state.value, ("", "failed", ""))[1] for s in result.boards]
        # A cancel that lands after the last board finished changes nothing: only a run in
        # which a board was actually cut short counts as cancelled.
        if any(s.state is BoardState.CANCELLED for s in result.boards):
            state = "cancelled"
        elif any(group in ("partial", "failed", "held") for group in groups):
            state = "partial"
        else:
            state = "complete"
        summary = {"state": state, "ranked": result.funnel.ranked, "boards_total": total}
        if state == "cancelled":
            emit("cancelled", "Search cancelled", summary)
        else:
            emit("done", "Search finished", summary)
        return {"ok": state != "cancelled", "state": state, "error": "", "error_code": None,
                "ranked": result.funnel.ranked, "boards_total": total,
                "payload": {"prepared": prepared, "result": result}}

    return work


@router.post("/profiles/{profile_id}/jobs/searches", status_code=202, response_model=SearchStarted,
             responses=_ERRORS)
def start_job_search(body: JobSearchStart, who: Candidate = Depends(candidate)):
    """Start a free search of the candidate's enabled boards. Follow it with ``GET .../events``.

    The query and filters are checked before anything is fetched (400 ``invalid_query``).
    One search per candidate at a time (409 ``search_active``).
    """
    explicit = body.model_dump(exclude={"saved_search_id", "refresh"}, exclude_none=True)
    for name in ("seniority", "source_ids"):
        if name in explicit:
            explicit[name] = tuple(explicit[name])
    with translate():
        prepared = service.prepare_profile_search(
            who.profile_id, store=_store(who), saved_search_id=body.saved_search_id,
            refresh=body.refresh, **explicit)
    try:
        run = run_module.search_registry.start(
            who.profile_id, _search_work(prepared), summarize=_summarize,
            crash_outcome={"ok": False, "state": "failed", "error": "The search stopped because of an unexpected "
                           "error. The details are in the server log.", "error_code": "internal_error",
                           "ranked": 0, "boards_total": 0})
    except run_module.RunConflict as conflict:
        raise api_error(409, "search_active", f"A search is already running for this candidate (run {conflict.run_id}).")
    base = f"{PREFIX}/profiles/{who.profile_id}/jobs/searches/{run.run_id}"
    return {"run_id": run.run_id, "profile_id": who.profile_id, "events_url": f"{base}/events",
            "cancel_url": f"{base}/cancel", "results_url": f"{base}/results",
            "values": present.present_request(prepared.request)}


@router.get("/profiles/{profile_id}/jobs/searches/{run_id}", response_model=SearchRunStatus, responses=_ERRORS)
def job_search_status(run_id: str, who: Candidate = Depends(candidate)):
    return _search_run_or_404(who, run_id).status()


@router.get(
    "/profiles/{profile_id}/jobs/searches/{run_id}/events",
    responses={**_ERRORS, 200: {"content": {"text/event-stream": {}},
                                "description": "Server-sent events; each `data` is a SearchEvent"}},
    response_class=StreamingResponse,
)
def job_search_events(
    run_id: str,
    who: Candidate = Depends(candidate),
    after: Optional[int] = Query(default=None, ge=0, description="Replay events after this seq."),
    last_event_id: Optional[str] = Header(default=None, alias="Last-Event-ID"),
):
    """SSE: ``start``, one ``board`` per board, then ``done``, ``cancelled`` or ``failed``."""
    run = _search_run_or_404(who, run_id)
    start = after or 0
    if last_event_id is not None and last_event_id.strip().isdigit():
        start = max(start, int(last_event_id.strip()))
    if run.finished and run.log.finished and start >= run.last_seq():
        return Response(status_code=204)
    return StreamingResponse(run_module.event_stream(run, start), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


@router.post("/profiles/{profile_id}/jobs/searches/{run_id}/cancel", response_model=SearchCancelled,
             responses=_ERRORS)
def cancel_job_search(run_id: str, who: Candidate = Depends(candidate)):
    """Stop scheduling requests. Boards not yet read are marked cancelled; nothing expires."""
    run = _search_run_or_404(who, run_id)
    if not run.finished:
        run.token.cancel("Cancelled from the Jobs screen.")
    return {"run_id": run.run_id, "cancel_requested": bool(run.token.cancelled), "finished": run.finished,
            "note": "Requests already sent finish within their time limit; no further board is read."}


@router.get("/profiles/{profile_id}/jobs/searches/{run_id}/results", response_model=JobSearchPage,
            responses=_ERRORS)
def job_search_results(run_id: str, who: Candidate = Depends(candidate),
                       cursor: Optional[str] = Query(default=None, max_length=512)):
    """One page of a finished search, from its snapshot: no board is read again (R5, R6)."""
    run = _search_run_or_404(who, run_id)
    if not run.done.wait(FINISH_WAIT_SECONDS):
        raise api_error(409, "search_running", "The search is still running. Results follow when it finishes.")
    if not run.payload:
        raise api_error(409, "search_failed", "This search stopped before it had results. Search again.")
    prepared, first = run.payload["prepared"], run.payload["result"]
    with translate():
        if cursor:
            from dataclasses import replace

            result = service.search(replace(prepared.request, cursor=cursor, refresh=False),
                                    profile=prepared.profile, sources=prepared.sources, snapshot=first.snapshot)
        else:
            result = first
        from jobsearch import health as health_module

        page = present.present_result(result, handoff=bridge.posting_handoff,
                                      health=health_module.load_health(who.profile_id, store=_store(who)))
    page["cancelled"] = bool((run.outcome or {}).get("state") == "cancelled")
    return page


# --- sources (R1) ---------------------------------------------------------------------------


def _sources_view(snapshot, who: Optional[Candidate] = None) -> dict:
    health = ages = None
    if who is not None:
        from jobsearch import health as health_module

        health = health_module.load_health(who.profile_id, store=_store(who))
        ages = health_module.cache_ages(who.profile_id, store=_store(who))
    return present.present_sources(snapshot.config, snapshot.revision, health=health, cache_ages=ages)


@router.get("/profiles/{profile_id}/jobs/sources", response_model=JobSourcesView, responses=_ERRORS)
def list_job_sources(who: Candidate = Depends(candidate)):
    """The candidate's boards and every source family's policy status (held ones included)."""
    with translate():
        return _sources_view(manage.sources(who.profile_id, store=_store(who)), who)


@router.post("/profiles/{profile_id}/jobs/sources/validate", response_model=SourceValidation, responses=_ERRORS)
def validate_job_source(body: SourceSpec, who: Candidate = Depends(candidate)):
    """Check one board without saving it. Always 200, with ``problems`` per field."""
    spec = body.model_dump(exclude_none=True)
    try:
        entry = manage.build_source(spec.pop("family"), spec.pop("identifier", None), **spec)
    except manage.SourceEditError as error:
        return {"valid": False, "message": str(error), "problems": error.problems}
    return {"valid": True, "source": present.present_source(entry)}


@router.post("/profiles/{profile_id}/jobs/sources", response_model=JobSourcesView, responses=_ERRORS)
def add_job_source(body: SourceAdd, who: Candidate = Depends(candidate)):
    """Add a board (422 with ``problems`` when invalid, 409 when the list changed since read)."""
    with translate():
        return _sources_view(manage.add_source(who.profile_id, body.source.model_dump(exclude_none=True),
                                               expected_revision=body.expected_revision, store=_store(who)), who)


@router.patch("/profiles/{profile_id}/jobs/sources/{source_id}", response_model=JobSourcesView, responses=_ERRORS)
def toggle_job_source(source_id: str, body: SourceToggle, who: Candidate = Depends(candidate)):
    with translate():
        return _sources_view(manage.set_source_enabled(who.profile_id, _source_id(source_id), body.enabled,
                                                       expected_revision=body.expected_revision, store=_store(who)), who)


@router.delete("/profiles/{profile_id}/jobs/sources/{source_id}", response_model=JobSourcesView, responses=_ERRORS)
def remove_job_source(source_id: str, who: Candidate = Depends(candidate),
                      expected_revision: Optional[str] = Query(default=None, max_length=128)):
    """Remove a board. The previous list is kept as a backup beside it."""
    with translate():
        return _sources_view(manage.remove_source(who.profile_id, _source_id(source_id),
                                                  expected_revision=expected_revision, store=_store(who)), who)


@router.post("/profiles/{profile_id}/jobs/sources/import/preview", response_model=SourceImportPreview,
             responses=_ERRORS)
def preview_job_source_import(body: SourceImportText, who: Candidate = Depends(candidate)):
    """What a pasted board list would add, with an issue per bad line. Writes nothing."""
    with translate():
        return present.present_import(manage.preview_import(who.profile_id, body.text, store=_store(who)))


@router.post("/profiles/{profile_id}/jobs/sources/import", response_model=JobSourcesView, responses=_ERRORS)
def import_job_sources(body: SourceImport, who: Candidate = Depends(candidate)):
    """Import a pasted board list. Refused (422) unless every line is valid."""
    with translate():
        return _sources_view(manage.apply_import(who.profile_id, body.text,
                                                 expected_revision=body.expected_revision, store=_store(who)), who)


# --- starter catalogue, targets and coverage (R3, R31) ----------------------------------------


@router.get("/profiles/{profile_id}/jobs/catalogue", response_model=CatalogueView, responses=_ERRORS)
def job_catalogue(who: Candidate = Depends(candidate),
                  domain: Optional[str] = Query(default=None, max_length=40),
                  market: Optional[str] = Query(default=None, max_length=20),
                  q: Optional[str] = Query(default=None, max_length=80)):
    """Browse the public starter catalogue by domain and market; ``in_list`` marks boards already added."""
    from jobsearch.catalogue import default_catalogue

    catalogue = default_catalogue()
    with translate():
        config = manage.sources(who.profile_id, store=_store(who)).config
        rows = catalogue.browse(domain=domain or None, market=market or None, text=q)
        return present.present_catalogue(catalogue, rows, config, total=len(catalogue.entries))


@router.post("/profiles/{profile_id}/jobs/catalogue/add", response_model=CatalogueAdded, responses=_ERRORS)
def add_catalogue_boards(body: CatalogueAddBody, who: Candidate = Depends(candidate)):
    """Copy chosen catalogue boards into the candidate's own list in one save (backup kept)."""
    with translate():
        result = manage.add_from_catalogue(who.profile_id, body.ids, expected_revision=body.expected_revision,
                                           store=_store(who))
        return {"sources": _sources_view(result.sources, who), "added": list(result.added),
                "skipped": list(result.skipped)}


@router.get("/profiles/{profile_id}/jobs/targets", response_model=JobTargetsView, responses=_ERRORS)
def job_targets(who: Candidate = Depends(candidate)):
    """The candidate's domains and markets; until confirmed, suggestions from their own profile."""
    from jobsearch import targets as targets_module

    with translate():
        snapshot = targets_module.load_targets(who.profile_id, store=_store(who))
        suggestions = None
        if snapshot.targets is None:
            profile = service._profile_store(_store(who)).load(who.profile_id)
            suggestions = targets_module.suggest_targets(profile)
        return present.present_targets(snapshot, suggestions)


@router.put("/profiles/{profile_id}/jobs/targets", response_model=JobTargetsView, responses=_ERRORS)
def save_job_targets(body: JobTargetsSave, who: Candidate = Depends(candidate)):
    """Confirm the candidate's domains and markets (backup and atomic write)."""
    from jobsearch import targets as targets_module

    with translate():
        try:
            snapshot = targets_module.save_targets(who.profile_id, body.domains, body.markets,
                                                   expected_revision=body.expected_revision, store=_store(who))
        except ValueError as error:
            if isinstance(error, manage.SourceEditError) or type(error).__name__ == "RevisionConflict":
                raise
            raise manage.SourceEditError(str(error), [{"path": "targets", "message": str(error)}]) from None
        return present.present_targets(snapshot)


@router.get("/profiles/{profile_id}/jobs/coverage", response_model=CoverageView, responses=_ERRORS)
def job_coverage(who: Candidate = Depends(candidate)):
    """Usable boards per confirmed domain and market, naming each gap (R31)."""
    from jobsearch import targets as targets_module

    with translate():
        snapshot = targets_module.load_targets(who.profile_id, store=_store(who))
        if snapshot.targets is None:
            raise api_error(409, "targets_unconfirmed", "Choose the domains and markets first.")
        config = manage.sources(who.profile_id, store=_store(who)).config
        report = targets_module.coverage_report(snapshot.targets, config.sources, usable=service.board_usable)
        return present.present_coverage(report, {entry.source_id: entry for entry in config.sources})


# --- saved searches (R15) -------------------------------------------------------------------


@router.get("/profiles/{profile_id}/jobs/saved-searches", response_model=SavedSearchesView, responses=_ERRORS)
def list_saved_searches(who: Candidate = Depends(candidate)):
    with translate():
        return present.present_saved(manage.saved_searches(who.profile_id, store=_store(who)))


@router.post("/profiles/{profile_id}/jobs/saved-searches", response_model=SavedSearchesView, responses=_ERRORS)
def create_saved_search(body: SavedSearchCreate, who: Candidate = Depends(candidate)):
    """Save the screen's current query and filters under a name."""
    filters = body.model_dump(exclude={"name", "query", "source_ids", "expected_revision"}, exclude_none=True)
    if "seniority" in filters:
        filters["seniority"] = tuple(filters["seniority"])
    with translate():
        return present.present_saved(manage.save_search(
            who.profile_id, name=body.name, query=body.query, filters=filters,
            source_ids=tuple(body.source_ids) if body.source_ids is not None else None,
            expected_revision=body.expected_revision, store=_store(who)))


@router.delete("/profiles/{profile_id}/jobs/saved-searches/{search_id}", response_model=SavedSearchesView,
               responses=_ERRORS)
def delete_saved_search(search_id: str, who: Candidate = Depends(candidate),
                        expected_revision: Optional[str] = Query(default=None, max_length=128)):
    with translate():
        return present.present_saved(manage.delete_search(who.profile_id, _search_id(search_id),
                                                          expected_revision=expected_revision, store=_store(who)))
