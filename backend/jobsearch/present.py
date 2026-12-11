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
    "jooble": ("Country", "The two-letter country of your Jooble key, such as ie"),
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
        if registration and registration.capabilities.requires_key and status == "active":
            reason = registration.note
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


def _key_reason(entry) -> Optional[str]:
    """Why a keyed board can't be read yet (its key is missing), or ``None``. Never shows the key."""
    adapter = getattr(SOURCE_REGISTRY.get(entry.family), "adapter", None)
    if adapter is None or not adapter.capabilities.requires_key:
        return None
    return adapter.unavailable_reason(entry)


def present_source(entry, health=None, cache_age: Optional[int] = None) -> dict:
    registration = SOURCE_REGISTRY.get(entry.family)
    status = registration.status if registration else "unsupported"
    field = _IDENTIFIER_FIELDS.get(entry.family)
    key_reason = _key_reason(entry)
    reason = _reason(registration) if registration else "No connector exists for this source."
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
        "available": status in ("active", "link_only") and key_reason is None,
        "reason": key_reason or reason,
        "aggregator": bool(registration and registration.capabilities.requires_key),
        "health": present_health(health, cache_age, key_env=getattr(entry, "key_env", None)),
    }


def present_sources(config: SourceConfig, revision: Optional[str], *, health: Optional[dict] = None,
                    cache_ages: Optional[dict] = None) -> dict:
    health, cache_ages = health or {}, cache_ages or {}
    entries = [present_source(entry, health.get(entry.source_id), cache_ages.get(entry.source_id))
               for entry in config.sources]
    return {
        "revision": revision,
        "sources": entries,
        "enabled_count": sum(1 for entry in config.sources if entry.enabled),
        "capacity": present_capacity(config.sources, entries),
        "families": families(),
    }


def present_capacity(sources, shown: list, request_budget: Optional[int] = None) -> dict:
    """How many switched-on boards one search reads, and a warning past that (R3 bulk add)."""
    from jobsearch.fetch import FetchPolicy
    from jobsearch.registry import boards_per_search

    budget = request_budget or FetchPolicy().request_budget
    readable = {item["source_id"] for item in shown if item["enabled"] and item["available"]
                and item["status"] == "active"}
    searched = [entry for entry in sources if entry.source_id in readable]
    limit = boards_per_search(searched, budget)
    warning = None
    if len(searched) > limit:
        warning = (f"One search reads about {limit} of these {len(searched)} boards: each search may send "
                   f"{budget} requests. The boards after that are skipped and named in the results. "
                   f"Switch off the boards you need least, or search fewer at a time.")
    return {"searchable": len(searched), "per_search": limit, "warning": warning}


def present_import(preview) -> dict:
    return {
        "added": [present_source(entry) for entry in preview.added],
        "issues": [{"line": issue.line, "code": issue.code, "message": issue.message}
                   for issue in preview.issues],
        "valid": not preview.issues and bool(preview.added),
    }


def present_saved(saved) -> dict:
    return {
        "revision": saved.revision,
        "searches": [
            {**search.model_dump(mode="json"),
             "missing_source_ids": list(search.missing_source_ids(saved.sources))}
            for search in saved.searches.searches
        ],
    }


#: What to do about a board that keeps failing, by failure kind (R32).
FIX_HINTS = {
    "not_found": "The board was not found. The employer may have moved to another careers platform or "
                 "renamed the board: check their careers page, then remove this board and add the new one.",
    "refused": "The board refused access. It may have been made private; check the employer's careers page.",
    "robots": "The site's robots.txt now blocks this feed, so it is not read. Keep the board in case the "
              "rule changes, or remove it.",
    "robots_unavailable": "The site did not serve a robots.txt, so the board is not read. This usually means the "
                          "board name no longer exists: check the employer's careers page.",
    "key_refused": "The provider refused the API key. Check {key_env} in .env (no spaces or quotes), "
                   "then restart CV Tailor.",
    "policy": "The source policy holds this request. Nothing to fix on your side.",
    "too_large": "The board's feed is larger than one search may read. Search a smaller board from the "
                 "same employer if there is one.",
    "rate_limited": "The site asked for fewer requests. Search less often; the board is tried again next time.",
    "timeout": "The site did not answer in time. If this keeps happening, check that the employer still "
               "uses this careers platform.",
    "unreachable": "The site could not be reached. Check the board name for a typo.",
    "malformed": "The feed came back in an unexpected format. The employer may have changed platforms.",
    "failed": "The board failed in several searches in a row. Check the employer's careers page.",
}


def _age_label(seconds: Optional[int]) -> Optional[str]:
    if seconds is None:
        return None
    if seconds < 60:
        return "Cached less than a minute ago"
    minutes = seconds // 60
    if minutes < 60:
        return f"Cached {minutes} min ago"
    hours = minutes // 60
    return f"Cached {hours} h ago" if hours < 48 else f"Cached {hours // 24} days ago"


def _board_key_env(source_id: str, family: str) -> Optional[str]:
    """The environment variable holding a keyed board's API key, from its source id."""
    registration = SOURCE_REGISTRY.get(family)
    if not (registration and registration.capabilities.requires_key) or ":" not in source_id:
        return None
    from jobsearch.config import parse_source_spec

    try:
        return getattr(parse_source_spec(family, source_id.split(":", 1)[1]), "key_env", None)
    except (ValueError, TypeError):
        return None


def present_health(health, cache_age: Optional[int] = None, *, key_env: Optional[str] = None) -> dict:
    """A board's health for the sources editor and the board-status list (R32)."""
    data = health.as_dict() if health is not None else {
        "last_success": None, "last_failure": None, "failure_kind": None,
        "consecutive_failures": 0, "failing": False}
    data.pop("source_id", None)
    data["cache_age_seconds"] = cache_age
    data["cache_age_label"] = _age_label(cache_age)
    hint = FIX_HINTS.get(data["failure_kind"] or "failed", FIX_HINTS["failed"])
    data["fix_hint"] = hint.format(key_env=key_env or "the API key") if data["failing"] else None
    if data["failing"]:
        data["label"] = f"Failing: {data['consecutive_failures']} searches in a row"
        data["tone"] = "bad"
    elif data["consecutive_failures"]:
        data["label"] = "Failed in the last search"
        data["tone"] = "warn"
    elif data["last_success"]:
        data["label"] = "Working"
        data["tone"] = "ok"
    else:
        data["label"] = "Not searched yet"
        data["tone"] = "neutral"
    return data


def present_board(status, health=None) -> dict:
    label, group, tone = BOARD_STATES.get(status.state.value, (status.state.value, "failed", "bad"))
    data = {**status.as_dict(), "family_name": FAMILY_NAMES.get(status.family, status.family),
            "state_label": label, "group": group, "tone": tone}
    if health is not None:
        data["health"] = present_health(health, key_env=_board_key_env(status.source_id, status.family))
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


def present_result(result, *, handoff: Callable, health: Optional[dict] = None) -> dict:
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
        "boards": [present_board(status, (health or {}).get(status.source_id) if health is not None else None)
                   for status in result.boards],
        "link_cards": list(result.link_cards),
        "funnel": present_funnel(funnel),
        "results": [present_item(item, labels, handoff) for item in result.items],
        "page": {"first": start, "last": start + len(result.items) - 1 if result.items else 0,
                 "total": funnel.ranked, "size": result.request.limit},
        "next_cursor": result.next_cursor,
        "notes": list(result.notes),
    }


# --- catalogue, targets and coverage (R3, R31) -----------------------------------------------

def catalogue_vocabulary() -> dict:
    from jobsearch.catalogue import DOMAINS, MARKETS

    return {
        "domains": [{"value": key, "label": label, "hint": hint} for key, (label, hint) in DOMAINS.items()],
        "markets": [{"value": key, "label": label} for key, label in MARKETS.items()],
    }


def present_catalogue_entry(entry, in_list: bool) -> dict:
    from jobsearch.catalogue import DOMAINS, MARKETS

    return {
        "id": entry.id, "family": entry.family, "family_name": FAMILY_NAMES.get(entry.family, entry.family),
        "identifier": entry.identifier, "company": entry.company,
        "domains": [{"value": d, "label": DOMAINS[d][0]} for d in entry.domains],
        "markets": [{"value": m, "label": MARKETS[m]} for m in entry.markets],
        "verified_on": entry.verified_on.isoformat(), "postings": entry.postings,
        "in_list": in_list,
    }


def present_catalogue(catalogue, rows, config: SourceConfig, *, total: int) -> dict:
    in_list = {entry.source_id for entry in config.sources}
    return {
        **catalogue_vocabulary(),
        "entries": [present_catalogue_entry(entry, entry.id in in_list) for entry in rows],
        "matching": len(rows),
        "total": total,
        "verified_with": catalogue.verified_with,
    }


def present_targets(snapshot, suggestions=None) -> dict:
    from jobsearch.catalogue import DOMAINS, MARKETS

    def rows(items, labels):
        return [{"value": item.value, "label": labels[item.value][0] if isinstance(labels[item.value], tuple)
                 else labels[item.value], "selected": item.selected, "evidence": list(item.evidence)}
                for item in items]

    data = {
        "revision": snapshot.revision,
        "confirmed": snapshot.targets is not None,
        "domains": list(snapshot.targets.domains) if snapshot.targets else [],
        "markets": list(snapshot.targets.markets) if snapshot.targets else [],
        "domain_options": catalogue_vocabulary()["domains"],
        "market_options": catalogue_vocabulary()["markets"],
        "suggestions": None,
        "notice": ("The saved domains and markets could not be read. Confirm them again: saving replaces "
                   "the file and keeps the old one as a backup.") if snapshot.invalid else None,
    }
    if suggestions is not None:
        data["suggestions"] = {"domains": rows(suggestions.domains, DOMAINS),
                               "markets": rows(suggestions.markets, MARKETS),
                               "titles": list(suggestions.titles)}
    return data


def present_coverage(report, sources_by_id: dict) -> dict:
    from jobsearch.catalogue import DOMAINS, MARKETS

    def label(source_id):
        entry = sources_by_id.get(source_id)
        return entry.label if entry else source_id

    cells = []
    for cell in report.cells:
        domain, market = DOMAINS[cell.domain][0], MARKETS[cell.market]
        via = [label(s) for s in cell.aggregators]
        searchable = f"Searchable via {', '.join(via)} (snippets across all domains)." if via else None
        if cell.covered:
            message = None
        elif cell.catalogue_available:
            message = (f"No employer boards for {domain} in {market}. Add from the catalogue "
                       f"({cell.catalogue_available} available).")
        else:
            message = (f"No employer boards for {domain} in {market}, and the catalogue has none yet. "
                       f"Add an employer's board by name"
                       + ("." if via else ", or a keyed aggregator for this market."))
        if message and searchable:
            message = f"{message} {searchable}"
        cells.append({
            "domain": cell.domain, "domain_label": domain, "market": cell.market, "market_label": market,
            "boards": [{"source_id": s, "label": label(s)} for s in cell.boards],
            "aggregators": [{"source_id": s, "label": label(s)} for s in cell.aggregators],
            "aggregator_note": searchable,
            "count": len(cell.boards),
            "covered": cell.covered, "catalogue_available": cell.catalogue_available,
            "gap_message": message,
        })
    return {
        "domains": [{"value": d, "label": DOMAINS[d][0]} for d in report.domains],
        "markets": [{"value": m, "label": MARKETS[m]} for m in report.markets],
        "cells": cells,
        "gaps": [cell["gap_message"] for cell in cells if not cell["covered"]],
        "unclassified": [{"source_id": s, "label": label(s)} for s in report.unclassified],
        "note": ("Boards count when they are switched on and can be read now. The catalogue says which "
                 "domains and markets each board serves; boards you added by name are listed separately. "
                 "Keyed aggregators such as Jooble are named beside a market but do not count, because "
                 "they return snippets from every domain."),
    }
