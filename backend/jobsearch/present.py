"""Labels and response shapes for clients of the job search (R22, R23, ADR 0031).

The web UI displays what the service decided and never restates a rule. This module
turns engine values into plain data with the words a screen shows: board states,
funnel reasons, match signals, eligibility, posting languages, seniority levels and
each source family's policy status from the registry.
"""
from __future__ import annotations

from typing import Callable, Optional, get_args

from jobsearch.config import _IDENTIFIER_FIELDS, SourceConfig
from jobsearch.registry import SOURCE_REGISTRY
from jobsearch.rank import EXCLUSION_REASONS
from models.profile import JobSeniority

#: Board states, with the group a screen uses for its summary and a tone.
BOARD_STATES = {
    "ok": ("Read in full", "ok", "ok"),
    "cached": ("Cached copy", "cached", "ok"),
    "partial": ("Partly read", "partial", "warn"),
    "failed": ("Failed", "failed", "bad"),
    "timeout": ("Timed out", "failed", "bad"),
    "rate_limited": ("Rate limited by the board", "failed", "bad"),
    "too_large": ("Answer too large", "failed", "bad"),
    "policy_blocked": ("Held by policy", "held", "warn"),
    "budget_skipped": ("Skipped: request budget used up", "partial", "warn"),
    "cancelled": ("Cancelled", "partial", "warn"),
    "unsupported": ("No connector yet", "held", "warn"),
    "link_only": ("Link only", "link", "neutral"),
}

EXCLUSION_LABELS = {
    "query_mismatch": "Did not match the query",
    "dismissed": "Dismissed by you",
    "country_mismatch": "In another country",
    "location_unknown": "Location unknown or uncertain",
    "city_mismatch": "In another city",
    "not_remote": "Not remote",
    "not_english": "Posting not in English",
    "seniority_mismatch": "Another seniority level",
    "eligibility_check_hidden": "Marked check, hidden",
    "ineligible_hidden": "Not eligible, hidden",
}

SIGNAL_LABELS = {
    "query_in_title": "Query in the title",
    "skills": "Your skills",
    "seniority_fit": "Seniority fits your preference",
    "languages_met": "Language requirement met",
    "location_match": "Location matches",
    "sponsorship_offered": "Employer offers support",
    "recent": "Posted in the last month",
}

ELIGIBILITY = {
    "eligible": ("Eligible", "ok", "Nothing found in the posting rules you out."),
    "uncertain": ("Check first", "warn", "Something open decides whether you can apply."),
    "ineligible": ("Not eligible", "bad", "The posting states something that rules you out."),
}

LANGUAGES = {"en": "English", "de": "German", "other": "Another language",
             "mixed": "Mixed languages", "unknown": "Language not detected"}

SHORTLIST_STATUSES = {"saved": "Saved", "applied": "Applied", "dismissed": "Dismissed"}

#: Freshness from the sweep (R17). Expired and unknown are told apart (ADR 0033 §8).
FRESHNESS = {
    "live": ("Still listed", "ok"),
    "missing": ("Missing from the board's last full read", "warn"),
    "expired": ("No longer listed", "bad"),
    "unknown": ("Not confirmed by a full read of the board", "neutral"),
}

LOCATION_CONFIDENCE = {"verified": "Country stated by the source",
                       "inferred": "Country inferred", "unknown": "Country unknown"}

SENIORITY = {"intern": "Intern", "werkstudent": "Working student", "thesis": "Thesis",
             "entry": "Entry level", "junior": "Junior", "mid": "Mid level",
             "senior": "Senior", "lead": "Lead"}

FAMILY_NAMES = {
    "softgarden": "softgarden", "personio": "Personio", "lever": "Lever",
    "greenhouse": "Greenhouse", "ashby": "Ashby", "recruitee": "Recruitee",
    "teamtailor": "Teamtailor", "workable": "Workable", "dvinci": "d.vinci",
    "arbeitnow": "Arbeitnow", "workday_link": "Workday careers link",
    "workday_cxs": "Workday listing", "jooble": "Jooble", "adzuna": "Adzuna",
    "join": "JOIN", "smartrecruiters": "SmartRecruiters",
}

_IDENTIFIER_HINTS = {
    "softgarden": ("Tenant", "The name before .career.softgarden.de"),
    "personio": ("Tenant", "The name before .jobs.personio.de"),
    "lever": ("Board token", "The name after jobs.lever.co/"),
    "greenhouse": ("Board token", "The name after boards.greenhouse.io/"),
    "ashby": ("Board token", "The name after jobs.ashbyhq.com/"),
    "recruitee": ("Tenant", "The name before .recruitee.com"),
    "teamtailor": ("Tenant", "The name before .teamtailor.com"),
    "workable": ("Account", "The name after apply.workable.com/"),
    "dvinci": ("Tenant", "The name before .dvinci-hr.com"),
    "workday_link": ("Short name", "Your own short name for this employer, such as acme"),
    "workday_cxs": ("Tenant", "The name before .wd3.myworkdayjobs.com"),
}

_REGIONS = {
    "personio": [{"value": "de", "label": "jobs.personio.de"}, {"value": "com", "label": "jobs.personio.com"}],
    "lever": [{"value": "global", "label": "Global (api.lever.co)"}, {"value": "eu", "label": "EU (api.eu.lever.co)"}],
}

_STATUS_LABELS = {"active": "Available", "link_only": "Link card only", "hold": "On hold",
                  "deferred": "Deferred", "excluded": "Excluded"}


def _reason(registration) -> Optional[str]:
    if registration.status == "active":
        return None
    if registration.status == "link_only":
        return "Shown as a link to the careers page; never fetched."
    if registration.note:
        return registration.note
    if registration.status == "excluded":
        return f"Excluded by the source policy: {registration.robots}."
    if registration.status == "deferred":
        return f"Deferred: {registration.terms}."
    return f"On hold: {registration.robots}."


def families() -> list:
    """Every family the registry or the config knows, with its policy status (R2)."""
    names = list(dict.fromkeys([*_IDENTIFIER_FIELDS, *SOURCE_REGISTRY]))
    rows = []
    for family in names:
        registration = SOURCE_REGISTRY.get(family)
        status = registration.status if registration else "unsupported"
        configurable = family in _IDENTIFIER_FIELDS
        addable = configurable and status in ("active", "link_only")
        field = _IDENTIFIER_FIELDS.get(family)
        label, hint = _IDENTIFIER_HINTS.get(family, ("Board name", ""))
        reason = _reason(registration) if registration else "No connector exists for this source."
        if not configurable and status == "active":
            reason = "This source cannot be added to a board list yet."
        rows.append({
            "family": family,
            "name": FAMILY_NAMES.get(family, family),
            "status": status,
            "status_label": _STATUS_LABELS.get(status, "Unavailable"),
            "addable": addable,
            "reason": reason,
            "identifier": {"field": field, "label": label, "hint": hint} if field else None,
            "regions": _REGIONS.get(family, []),
            "needs_company": family == "workday_link",
            "needs_careers_url": family == "workday_link",
            "verified_on": registration.verified_on.isoformat() if registration else None,
            "evidence_url": registration.evidence_url if registration else None,
        })
    return rows


def vocabulary() -> dict:
    """Every label the Jobs screen shows for an engine value."""
    return {
        "board_states": [{"state": state, "label": label, "group": group, "tone": tone}
                         for state, (label, group, tone) in BOARD_STATES.items()],
        "exclusions": [{"reason": reason, "label": EXCLUSION_LABELS.get(reason, reason)}
                       for reason in EXCLUSION_REASONS],
        "seniority": [{"value": value, "label": SENIORITY.get(value, value)}
                      for value in get_args(JobSeniority)],
    }


def present_source(entry) -> dict:
    registration = SOURCE_REGISTRY.get(entry.family)
    status = registration.status if registration else "unsupported"
    field = _IDENTIFIER_FIELDS.get(entry.family)
    return {
        "source_id": entry.source_id,
        "family": entry.family,
        "family_name": FAMILY_NAMES.get(entry.family, entry.family),
        "label": entry.label,
        "identifier": getattr(entry, field) if field else None,
        "company": entry.company,
        "country_hint": entry.country_hint,
        "enabled": entry.enabled,
        "status": status,
        "status_label": _STATUS_LABELS.get(status, "Unavailable"),
        "available": status in ("active", "link_only"),
        "reason": _reason(registration) if registration else "No connector exists for this source.",
    }


def present_sources(config: SourceConfig, revision: Optional[str]) -> dict:
    entries = [present_source(entry) for entry in config.sources]
    return {
        "revision": revision,
        "sources": entries,
        "enabled_count": sum(1 for entry in config.sources if entry.enabled),
        "families": families(),
    }


def present_import(preview) -> dict:
    return {
        "added": [present_source(entry) for entry in preview.added],
        "issues": [{"line": issue.line, "code": issue.code, "message": issue.message}
                   for issue in preview.issues],
        "valid": not preview.issues and bool(preview.added),
    }


def present_saved(saved, sweep=None) -> dict:
    """Saved searches, each with its last run and "N new since your last run" (R30)."""
    return {
        "revision": saved.revision,
        "searches": [
            {**search.model_dump(mode="json"),
             "missing_source_ids": list(search.missing_source_ids(saved.sources)),
             "last_run": sweep.run(search.id) if sweep is not None else None}
            for search in saved.searches.searches
        ],
    }


def present_freshness(freshness: dict) -> dict:
    label, tone = FRESHNESS.get(freshness["state"], FRESHNESS["unknown"])
    return {**freshness, "label": label, "tone": tone}


def present_mark(mark) -> Optional[dict]:
    if mark is None:
        return None
    data = mark.as_dict()
    data["status_label"] = SHORTLIST_STATUSES.get(data["status"]) if data["status"] else None
    data["freshness"] = present_freshness(data["freshness"])
    return data


def present_shortlist(view: dict) -> dict:
    return {
        "counts": view["counts"],
        "entries": [{**row, "status_label": SHORTLIST_STATUSES.get(row["status"], row["status"]),
                     "freshness": present_freshness(row["freshness"])} for row in view["entries"]],
    }


def present_board(status) -> dict:
    label, group, tone = BOARD_STATES.get(status.state.value, (status.state.value, "failed", "bad"))
    data = {**status.as_dict(), "family_name": FAMILY_NAMES.get(status.family, status.family),
            "state_label": label, "group": group, "tone": tone}
    message = data.get("message")
    if message:
        # The engine's messages start in lower case ("the provider is unavailable"); shown as a sentence.
        data["message"] = message[0].upper() + message[1:]
    return data


def present_request(request) -> dict:
    data = request.as_dict()
    data["seniority"] = list(data["seniority"])
    if data["source_ids"] is not None:
        data["source_ids"] = list(data["source_ids"])
    return data


def present_funnel(funnel) -> dict:
    data = funnel.as_dict()
    data["exclusions"] = [{"reason": reason, "label": EXCLUSION_LABELS.get(reason, reason), "count": count}
                          for reason, count in funnel.exclusions.items()]
    return data


def present_item(item, labels: dict, handoff: Callable) -> dict:
    job = item.job
    data = item.as_dict()
    eligibility = item.assessment.eligibility.value
    text, tone, meaning = ELIGIBILITY[eligibility]
    source_label, family_name = labels.get(job.source, (job.source, job.family))
    return {
        "key": job.key,
        "aliases": list(item.aliases),
        "mark": present_mark(item.mark),
        "rank": item.rank,
        "job": {
            "title": job.title, "company": job.company or "", "url": job.url or "",
            "location_raw": job.location_raw, "country": job.country.value,
            "remote": job.resolved_remote().value,
            "posted_at": job.posted_at.isoformat() if job.posted_at else None,
            "description": job.description or "", "description_kind": job.description_kind,
            "attribution": job.attribution,
        },
        "source": job.source,
        "source_label": source_label,
        "family_name": family_name,
        "score": item.score,
        "signals": [{"name": signal.name, "label": SIGNAL_LABELS.get(signal.name, signal.name),
                     "detail": signal.detail} for signal in item.signals],
        "eligibility": eligibility,
        "eligibility_label": text,
        "eligibility_tone": tone,
        "eligibility_meaning": meaning,
        "findings": data["findings"],
        "posting_language": item.annotations.posting_language,
        "posting_language_label": LANGUAGES.get(item.annotations.posting_language, item.annotations.posting_language),
        "language_requirements": data["language_requirements"],
        "seniority": [SENIORITY.get(level, level) for level in item.seniority],
        "location_confidence": item.location_confidence,
        "location_label": LOCATION_CONFIDENCE.get(item.location_confidence, item.location_confidence),
        "has_description": bool((job.description or "").strip()),
        "duplicates": [{"source": variant.source, "label": labels.get(variant.source, (variant.source,))[0],
                        "url": variant.url or ""} for variant in item.variants],
        "handoff": handoff(job),
    }


def present_result(result, *, handoff: Callable) -> dict:
    """A :class:`jobsearch.service.SearchResult` as the Jobs screen's page."""
    labels = {outcome.entry.source_id: (outcome.entry.label, FAMILY_NAMES.get(outcome.entry.family, outcome.entry.family))
              for outcome in result.snapshot.boards}
    funnel = result.funnel
    start = result.items[0].rank if result.items else 0
    return {
        "request": present_request(result.request),
        "query": result.query,
        "snapshot_id": result.snapshot.id,
        "fetched_at": result.snapshot.fetched_at.isoformat(),
        "boards": [present_board(status) for status in result.boards],
        "link_cards": list(result.link_cards),
        "funnel": present_funnel(funnel),
        "results": [present_item(item, labels, handoff) for item in result.items],
        "page": {"first": start, "last": start + len(result.items) - 1 if result.items else 0,
                 "total": funnel.ranked, "size": result.request.limit},
        "next_cursor": result.next_cursor,
        "notes": list(result.notes),
    }
