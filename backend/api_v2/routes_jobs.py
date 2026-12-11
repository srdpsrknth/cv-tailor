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
    show_dismissed: bool = False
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
    show_dismissed: Optional[bool] = None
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
    new: int = Field(default=0, description="Ranked postings first seen since this search's previous run (R30).")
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


class FreshnessView(BaseModel):
    """What the sweep knows about a posting (R17). ``unknown``: no full read confirms it."""

    state: Literal["live", "missing", "expired", "unknown"]
    label: str
    tone: str
    first_seen: Optional[str] = None
    last_seen: Optional[str] = None
    expired_at: Optional[str] = None
    absences: int = 0


class PostingMarkView(BaseModel):
    status: Optional[Literal["saved", "applied", "dismissed"]] = None
    status_label: Optional[str] = None
    entry_key: Optional[str] = Field(default=None, description="The shortlist entry this posting belongs to.")
    application_id: Optional[str] = None
    new: bool = Field(description="First seen since this search's previous run (R30).")
    freshness: FreshnessView


class JobResultView(BaseModel):
    key: str
    aliases: List[str] = Field(default_factory=list, description="Keys of the postings merged into this one.")
    mark: Optional[PostingMarkView] = None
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


class JobSourcesView(BaseModel):
    revision: Optional[str] = None
    sources: List[ConfiguredSource]
    enabled_count: int
    families: List[SourceFamily]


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


class SavedSearchRun(BaseModel):
    last_run_at: Optional[str] = None
    previous_run_at: Optional[str] = None
    new: int = Field(description="Postings first seen since the run before (\"N new since your last run\").")
    ranked: int


class SavedSearchView(_Open):
    last_run: Optional[SavedSearchRun] = None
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


ShortlistStatus = Literal["saved", "applied", "dismissed"]


class ShortlistPosting(BaseModel):
    title: Optional[str] = None
    url: str = ""
    source: str = ""
    source_label: str = ""
    company: Optional[str] = None
    location: Optional[str] = None
    country: Optional[str] = None
    posted_at: Optional[str] = None
    attribution: Optional[str] = None


class ShortlistEntry(BaseModel):
    key: str
    status: ShortlistStatus
    status_label: str
    application_id: Optional[str] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None
    aliases: List[str]
    posting: ShortlistPosting
    freshness: FreshnessView


class ShortlistCounts(BaseModel):
    saved: int
    applied: int
    dismissed: int


class ShortlistView(BaseModel):
    entries: List[ShortlistEntry]
    counts: ShortlistCounts


class ShortlistChange(BaseModel):
    """Set one posting's status, or remove it with ``status: null`` (R18)."""

    model_config = ConfigDict(extra="forbid")

    key: str = Field(max_length=512)
    status: Optional[ShortlistStatus]
    run_id: Optional[str] = Field(default=None, description="The search the posting came from; needed to add a posting.")
    aliases: List[str] = Field(default_factory=list, max_length=20)
    application_id: Optional[str] = Field(default=None, max_length=200)


class ShortlistRestore(BaseModel):
    """Undo: put an entry back as a change returned it in ``previous`` (``null`` removes it)."""

    model_config = ConfigDict(extra="forbid")

    key: str = Field(max_length=512)
    entry: Optional[Dict[str, Any]] = None


class ShortlistChanged(BaseModel):
    key: str
    entry: Optional[Dict[str, Any]] = None
    previous: Optional[Dict[str, Any]] = Field(default=None, description="Send back to ``.../restore`` to undo.")
    counts: ShortlistCounts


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


def _saved_view(who: Candidate, saved) -> dict:
    from jobsearch.state import load_sweep

    return present.present_saved(saved, load_sweep(who.profile_id, store=_store(who)))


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
                                    profile=prepared.profile, sources=prepared.sources, snapshot=first.snapshot,
                                    state_scope=service.StateScope(who.profile_id, _store(who)))
        else:
            result = first
        page = present.present_result(result, handoff=bridge.posting_handoff)
    page["cancelled"] = bool((run.outcome or {}).get("state") == "cancelled")
    return page


# --- sources (R1) ---------------------------------------------------------------------------


def _sources_view(snapshot) -> dict:
    return present.present_sources(snapshot.config, snapshot.revision)


@router.get("/profiles/{profile_id}/jobs/sources", response_model=JobSourcesView, responses=_ERRORS)
def list_job_sources(who: Candidate = Depends(candidate)):
    """The candidate's boards and every source family's policy status (held ones included)."""
    with translate():
        return _sources_view(manage.sources(who.profile_id, store=_store(who)))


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
                                               expected_revision=body.expected_revision, store=_store(who)))


@router.patch("/profiles/{profile_id}/jobs/sources/{source_id}", response_model=JobSourcesView, responses=_ERRORS)
def toggle_job_source(source_id: str, body: SourceToggle, who: Candidate = Depends(candidate)):
    with translate():
        return _sources_view(manage.set_source_enabled(who.profile_id, _source_id(source_id), body.enabled,
                                                       expected_revision=body.expected_revision, store=_store(who)))


@router.delete("/profiles/{profile_id}/jobs/sources/{source_id}", response_model=JobSourcesView, responses=_ERRORS)
def remove_job_source(source_id: str, who: Candidate = Depends(candidate),
                      expected_revision: Optional[str] = Query(default=None, max_length=128)):
    """Remove a board. The previous list is kept as a backup beside it."""
    with translate():
        return _sources_view(manage.remove_source(who.profile_id, _source_id(source_id),
                                                  expected_revision=expected_revision, store=_store(who)))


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
                                                 expected_revision=body.expected_revision, store=_store(who)))


# --- saved searches (R15) -------------------------------------------------------------------


@router.get("/profiles/{profile_id}/jobs/saved-searches", response_model=SavedSearchesView, responses=_ERRORS)
def list_saved_searches(who: Candidate = Depends(candidate)):
    with translate():
        return _saved_view(who, manage.saved_searches(who.profile_id, store=_store(who)))


@router.post("/profiles/{profile_id}/jobs/saved-searches", response_model=SavedSearchesView, responses=_ERRORS)
def create_saved_search(body: SavedSearchCreate, who: Candidate = Depends(candidate)):
    """Save the screen's current query and filters under a name."""
    filters = body.model_dump(exclude={"name", "query", "source_ids", "expected_revision"}, exclude_none=True)
    if "seniority" in filters:
        filters["seniority"] = tuple(filters["seniority"])
    with translate():
        return _saved_view(who, manage.save_search(
            who.profile_id, name=body.name, query=body.query, filters=filters,
            source_ids=tuple(body.source_ids) if body.source_ids is not None else None,
            expected_revision=body.expected_revision, store=_store(who)))


@router.delete("/profiles/{profile_id}/jobs/saved-searches/{search_id}", response_model=SavedSearchesView,
               responses=_ERRORS)
def delete_saved_search(search_id: str, who: Candidate = Depends(candidate),
                        expected_revision: Optional[str] = Query(default=None, max_length=128)):
    with translate():
        return _saved_view(who, manage.delete_search(who.profile_id, _search_id(search_id),
                                                          expected_revision=expected_revision, store=_store(who)))


# --- shortlist (R18) ------------------------------------------------------------------------


def _counts(who: Candidate) -> dict:
    from jobsearch.state import load_shortlist

    return load_shortlist(who.profile_id, store=_store(who), strict=True).counts()


def _posting_in_run(who: Candidate, run_id: Optional[str], key: str, aliases: List[str]):
    """The posting ``key`` from a finished search of this candidate, its board label and proven aliases."""
    if not run_id:
        return None, None, []
    run = _search_run_or_404(who, run_id)
    if not run.payload:
        raise api_error(409, "search_failed", "This search has no results to take the posting from.")
    found, label, known = None, None, set()
    for outcome in run.payload["result"].snapshot.boards:
        for job in outcome.jobs:
            known.add(job.key)
            if job.key == key:
                found, label = job, outcome.entry.label
    return found, label, [alias for alias in aliases if alias in known]


@router.get("/profiles/{profile_id}/jobs/shortlist", response_model=ShortlistView, responses=_ERRORS)
def get_shortlist(who: Candidate = Depends(candidate),
                  status: Optional[ShortlistStatus] = Query(default=None)):
    """Saved, applied and dismissed postings, newest change first, each with its freshness (R17, R18)."""
    from jobsearch.state import shortlist_view

    with translate():
        return present.present_shortlist(shortlist_view(who.profile_id, store=_store(who), status=status))


@router.post("/profiles/{profile_id}/jobs/shortlist", response_model=ShortlistChanged, responses=_ERRORS)
def change_shortlist(body: ShortlistChange, who: Candidate = Depends(candidate)):
    """Save, mark applied, dismiss or remove one posting. Returns ``previous`` for undo.

    A posting not on the shortlist yet is taken from the search named by ``run_id``
    (404 ``unknown_posting`` otherwise). Dismissed postings are hidden from later searches.
    """
    from jobsearch.state import set_status

    with translate():
        job, label, aliases = _posting_in_run(who, body.run_id, body.key, body.aliases)
        previous, entry = set_status(who.profile_id, body.key, body.status, store=_store(who), job=job,
                                     label=label, aliases=aliases, application_id=body.application_id)
        counts = _counts(who)
    return {"key": (entry or {}).get("key") or body.key, "entry": entry, "previous": previous, "counts": counts}


@router.post("/profiles/{profile_id}/jobs/shortlist/restore", response_model=ShortlistChanged, responses=_ERRORS)
def restore_shortlist(body: ShortlistRestore, who: Candidate = Depends(candidate)):
    """Undo a change: put back the ``previous`` entry it returned (``null`` removes the entry)."""
    from jobsearch.state import load_shortlist, restore_entry

    with translate():
        restore_entry(who.profile_id, body.key, body.entry, store=_store(who))
        entry = load_shortlist(who.profile_id, store=_store(who), strict=True).entries.get(body.key)
        counts = _counts(who)
    return {"key": body.key, "entry": {**entry, "key": body.key} if entry else None, "previous": None,
            "counts": counts}
