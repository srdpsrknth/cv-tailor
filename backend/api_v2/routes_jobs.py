"""``/api/v2`` job-search routes for the Jobs screen (WP11, ADR 0031; search redesign is ADR 0030).

These sit beside the original ``/job-search`` and ``/job-sources`` routes in ``routes.py``,
which stay as they are. They add what the screen needs and the original response leaves out:

* the profile's saved search defaults,
* per-result source labels and an explicit ``is_sample`` flag, because today's search always
  reads the built-in *sample* employer boards (ADR 0030) and must never look like real coverage,
* duplicate sources and the expiry verdict for each result (computed by the service, but only
  summarised as counts in ``SearchOutcome.as_dict``),
* the posting handoff for each result, from ``bridge.posting_handoff``.

All read-only apart from the search itself, which writes only ``jobs/<profile>/sweep.json`` as
before. Free: no key and no model call.
"""
from __future__ import annotations

import dataclasses
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from services import app_bridge as bridge

from . import schemas as s
from .errors import translate
from .routes import PREFIX, Candidate, _ERRORS, _default_search_limit, candidate
from .security import local_only

router = APIRouter(
    prefix=PREFIX,
    dependencies=[Depends(local_only)],
    tags=["v2"],
    generate_unique_id_function=lambda route: route.name,
)

#: Connector families that only read the built-in sample boards (``job_connectors.SAMPLE_*``).
#: Arbeitnow is a general public feed, not a sample. Keep in step with ``build_default_sources``.
SAMPLE_FAMILIES = frozenset({"softgarden", "personio", "ats"})

SAMPLE_NOTICE = (
    "These results come from a small built-in list of sample employer boards, not from a search "
    "of the whole job market. Choosing your own sources is planned."
)

_PLATFORM_LABELS = {"lever": "Lever", "greenhouse": "Greenhouse", "ashby": "Ashby"}


def source_family(name: str) -> str:
    return (name or "").split(":", 1)[0]


def is_sample(name: str) -> bool:
    return source_family(name) in SAMPLE_FAMILIES


def source_label(name: str) -> str:
    """A human label for a connector name such as ``ats:lever``. Says "sample" where it is one."""
    family, _, platform = (name or "").partition(":")
    if family == "ats":
        base = f"{_PLATFORM_LABELS.get(platform, platform.title() or 'ATS')} board"
    elif family == "arbeitnow":
        return "Arbeitnow"
    else:
        base = family.title() if family else "Unknown source"
    return f"{base} (sample)" if is_sample(name) else base


# --- schemas --------------------------------------------------------------------------------


class JobSearchDefaults(BaseModel):
    keywords: str = ""
    country: str = ""
    city: str = ""
    remote: bool = False
    limit: int


class JobsSearchRequest(BaseModel):
    keywords: str = ""
    country: str = ""
    city: str = ""
    remote: bool = False
    limit: Optional[int] = Field(default=None, ge=1, le=200, description="Null uses the service default.")
    include_ineligible: bool = False


class DuplicateSource(BaseModel):
    source: str
    label: str
    is_sample: bool
    url: str


class ExpiryInfo(BaseModel):
    status: str
    reason: str
    is_live: bool


class Handoff(BaseModel):
    """What "Use this posting" passes to New application (``bridge.posting_handoff``)."""

    job_description: str
    company: str
    role: str
    work_country: str = Field(description="ISO code, only when the source verified it; otherwise empty.")
    provenance: Dict[str, Optional[str]]


class JobView(BaseModel):
    """The posting fields the screen shows (a subset of ``Job.as_dict``)."""

    title: str
    company: str = ""
    url: str
    location_raw: Optional[str] = None
    remote: str = "unknown"
    posted_at: Optional[str] = None
    description: str = ""


class MatchEvidence(BaseModel):
    reason: str
    detail: str
    terms: List[str] = Field(default_factory=list)


class MatchBlocker(BaseModel):
    blocker: str
    severity: str = Field(description="'ineligible' (cannot apply) or 'uncertain' (check first).")
    detail: str


class JobResult(BaseModel):
    job: JobView
    key: str
    source: str
    source_label: str
    is_sample: bool
    match_count: int = Field(description="Number of named match reasons. A count, not a score.")
    eligibility: str
    evidence: List[MatchEvidence]
    blockers: List[MatchBlocker]
    unknowns: List[str]
    unmatched_keywords: List[str]
    explanation: List[str]
    has_description: bool
    duplicates: List[DuplicateSource]
    expiry: Optional[ExpiryInfo] = None
    handoff: Handoff


class SourceFailure(BaseModel):
    source: str
    label: str
    is_sample: bool
    message: str


class JobsSearchResponse(BaseModel):
    query: Dict[str, Any]
    jobs_read: int
    results: List[JobResult]
    failures: List[SourceFailure]
    notes: List[str]
    duplicates_removed: int
    expiry_counts: Dict[str, int]
    not_shown: int = Field(
        description="Read but left out: ruled out by eligibility, or missing a requested keyword."
    )
    any_sample: bool = Field(description="True when any result or failure came from a sample board.")
    sample_notice: Optional[str] = None


class SourceInfo(BaseModel):
    name: str
    label: str
    is_sample: bool
    description: str


class SourcesResponse(BaseModel):
    sources: List[SourceInfo]
    sample_notice: str
    customisable: bool = Field(description="Whether the user can choose sources yet. False until ADR 0030 is built.")


# --- routes ---------------------------------------------------------------------------------


@router.get("/profiles/{profile_id}/jobs/defaults", response_model=JobSearchDefaults, responses=_ERRORS)
def job_search_defaults(who: Candidate = Depends(candidate)):
    """The profile's saved ``job_search`` preferences, as the form's starting values."""
    with translate():
        profile = bridge.load_profile(who.config, who.profile_id)
    saved = profile.job_search
    return {
        "keywords": saved.keywords if saved else "",
        "country": saved.country if saved else "",
        "city": saved.city if saved else "",
        "remote": bool(saved.remote_only) if saved else False,
        "limit": _default_search_limit(),
    }


@router.get("/jobs/sources", response_model=SourcesResponse, responses=_ERRORS)
def job_source_list():
    """Today's sources, with sample boards labelled as such."""
    from services.job_connectors import build_default_sources

    with translate():
        built = build_default_sources()
    return {
        "sources": [
            {
                "name": source.name,
                "label": source_label(source.name),
                "is_sample": is_sample(source.name),
                "description": _describe(source),
            }
            for source in built
        ],
        "sample_notice": SAMPLE_NOTICE,
        "customisable": False,
    }


def _describe(source) -> str:
    if source_family(source.name) == "arbeitnow":
        return "A public job feed. Postings are filtered here, because the feed cannot filter by keyword."
    return "Reads a few example employer boards that ship with the app. Your own employers are not included."


@router.post("/profiles/{profile_id}/jobs/search", response_model=JobsSearchResponse, responses=_ERRORS)
def job_search_detailed(body: JobsSearchRequest, who: Candidate = Depends(candidate)):
    """Search public job sources for this candidate. Free; no model call."""
    with translate():
        outcome = bridge.search_from_fields(
            who.config, who.profile_id, body.keywords, body.country, body.city, body.remote,
            body.limit if body.limit is not None else _default_search_limit(),
            include_ineligible=body.include_ineligible,
        )
        return present(outcome)


def present(outcome) -> Dict[str, Any]:
    """Turn a ``SearchOutcome`` into the screen's response. Pure; also used by the tests."""
    others: Dict[str, List[dict]] = {}
    removed = 0
    for group in outcome.groups:
        removed += len(group.merged)
        others[group.primary.key] = [
            {"source": job.source, "label": source_label(job.source), "is_sample": is_sample(job.source), "url": job.url}
            for job in group.merged
        ]
    verdicts = {verdict.job_key: verdict for verdict in outcome.expiry}
    expiry_counts: Dict[str, int] = {}
    for verdict in outcome.expiry:
        expiry_counts[verdict.status.value] = expiry_counts.get(verdict.status.value, 0) + 1

    results = []
    for result in outcome.results:
        job = result.job
        data = result.as_dict()
        verdict = verdicts.get(job.key)
        results.append({
            "job": data["job"],
            "key": job.key,
            "source": job.source,
            "source_label": source_label(job.source),
            "is_sample": is_sample(job.source),
            "match_count": data["score"],
            "eligibility": data["eligibility"],
            "evidence": data["evidence"],
            "blockers": data["blockers"],
            "unknowns": data["unknowns"],
            "unmatched_keywords": data["unmatched_keywords"],
            "explanation": data["explanation"],
            "has_description": bool((job.description or "").strip()),
            "duplicates": others.get(job.key, []),
            "expiry": (
                {"status": verdict.status.value, "reason": verdict.reason, "is_live": verdict.is_live}
                if verdict else None
            ),
            "handoff": bridge.posting_handoff(job),
        })
    failures = [
        {"source": name, "label": source_label(name), "is_sample": is_sample(name), "message": str(message)}
        for name, message in outcome.failures.items()
    ]
    any_sample = any(r["is_sample"] for r in results) or any(f["is_sample"] for f in failures)
    return {
        "query": dict(outcome.as_dict()["query"]),
        "jobs_read": outcome.jobs_read,
        "results": results,
        "failures": failures,
        "notes": list(outcome.notes),
        "duplicates_removed": removed,
        "expiry_counts": expiry_counts,
        "not_shown": _not_shown(outcome),
        "any_sample": any_sample,
        "sample_notice": SAMPLE_NOTICE if any_sample else None,
    }


def _not_shown(outcome) -> int:
    """Live survivors of dedupe that ranking dropped (ineligible, or lacking a requested keyword)."""
    shown = len(outcome.results)
    survivors = len(outcome.groups)
    gone = sum(1 for verdict in outcome.expiry if verdict.status.value == "disappeared")
    return max(0, survivors - gone - shown)
