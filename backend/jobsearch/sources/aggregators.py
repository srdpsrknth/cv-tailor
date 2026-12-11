"""Keyed aggregator adapters (R31, owner decision Q2, 2026-12-10).

Jooble is the first: the only official keyed job API found that covers Ireland
(evidence in ``docs/analysis/job-sources-research.md``, 2026-12-10). Its REST API
takes one key per country, read from ``.env`` as ``JOOBLE_API_KEY_<CC>``. The key
travels in the request path, so it never appears in a message, a cache file name
or a URL shown to the user.

An aggregator returns a query-scoped window, never a board's whole inventory, so
its results are never complete and never drive expiry (R17). They are snippets,
carry Jooble's attribution and link to Jooble's own posting page. Responses stay
in memory only: Jooble publishes no storage terms for the API.
"""
from __future__ import annotations

import os
from typing import Optional
from urllib.parse import urlsplit

from jobsearch.config import JoobleSource
from jobsearch.contract import AdapterCapabilities, BoardFetch, MalformedPayload, ProviderQuery
from models.job import Job, JobField, parse_iso_datetime
from services.job_normalize import html_to_text

#: The documented REST endpoint; the key is the last path segment.
JOOBLE_ENDPOINT = "https://jooble.org/api/"
JOOBLE_PAGE_SIZE = 50
_COUNTRY_NAMES = {
    "ie": "Ireland", "de": "Germany", "at": "Austria", "ch": "Switzerland", "nl": "Netherlands",
    "be": "Belgium", "fr": "France", "es": "Spain", "it": "Italy", "pl": "Poland", "pt": "Portugal",
    "se": "Sweden", "dk": "Denmark", "fi": "Finland", "no": "Norway", "cz": "Czechia", "hu": "Hungary",
    "ro": "Romania",
}


def jooble_key(entry: JoobleSource, environ=None) -> Optional[str]:
    """The country's key from the environment, or ``None``. Never logged."""
    value = (environ if environ is not None else os.environ).get(entry.key_env, "").strip()
    if not value or any(char in value for char in "/?#%\\ \t\r\n") or len(value) > 128:
        return None
    return value


def jooble_url(entry: JoobleSource, environ=None) -> Optional[str]:
    key = jooble_key(entry, environ)
    return f"{JOOBLE_ENDPOINT}{key}" if key else None


def _text(value) -> str:
    return value.strip() if isinstance(value, str) else ""


def _link(value) -> str:
    """Jooble's own posting page, or ``""``. Only https links on Jooble's domain are kept."""
    link = _text(value)
    try:
        parts = urlsplit(link)
    except ValueError:
        return ""
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or parts.username or parts.password:
        return ""
    if host != "jooble.org" and not host.endswith(".jooble.org"):
        return ""
    return link


class JoobleAdapter:
    family = "jooble"
    capabilities = AdapterCapabilities(
        server_filters=frozenset({"keywords", "country", "city"}),
        full_inventory=False, max_pages=2, cache="memory",
        requires_key=True, requires_attribution=True,
    )

    def __init__(self, environ=None):
        self._environ = environ

    def unavailable_reason(self, entry) -> Optional[str]:
        if jooble_key(entry, self._environ) is None:
            return f"Add {entry.key_env} to .env to search Jooble for {_COUNTRY_NAMES[entry.country]}."
        return None

    def fetch(self, entry, ctx, hint: ProviderQuery) -> BoardFetch:
        url = jooble_url(entry, self._environ)
        location = hint.city or _COUNTRY_NAMES[entry.country]
        keywords = " ".join(hint.terms)
        jobs, raw, notes = [], 0, ["Jooble returns results for this query only; they never mark postings as gone."]
        total = None
        for page in range(1, self.capabilities.max_pages + 1):
            if page > 1 and not ctx.may_fetch_more():
                break
            payload = ctx.post_json(url, {"keywords": keywords, "location": location, "page": page,
                                          "ResultOnPage": JOOBLE_PAGE_SIZE})
            if not isinstance(payload, dict) or not isinstance(payload.get("jobs"), list):
                raise MalformedPayload("Jooble's response had no job list")
            records = payload["jobs"]
            raw += len(records)
            if isinstance(payload.get("totalCount"), int):
                total = payload["totalCount"]
            for record in records:
                job = self._job(entry, record)
                if job is not None:
                    jobs.append(job)
            if len(records) < JOOBLE_PAGE_SIZE or (total is not None and raw >= total):
                break
        else:
            notes.append(f"Jooble page cap of {self.capabilities.max_pages} reached.")
        return BoardFetch(jobs=tuple(jobs), raw_records=raw, complete=False, notes=tuple(notes))

    @staticmethod
    def _job(entry, record) -> Optional[Job]:
        if not isinstance(record, dict):
            return None
        identifier = record.get("id")
        identifier = str(identifier) if isinstance(identifier, (int, str)) and str(identifier).strip() else ""
        title = _text(record.get("title"))
        if not identifier or not title:
            return None
        employment = _text(record.get("type"))
        return Job(
            source=entry.source_id,
            source_id=identifier,
            url=_link(record.get("link")),
            title=html_to_text(title),
            company=_text(record.get("company")),
            description=html_to_text(_text(record.get("snippet"))),
            description_kind="snippet",
            location_raw=_text(record.get("location")) or None,
            # The key is regional: Jooble's own market for that country, not a guess.
            country=JobField.parsed(entry.country.upper(), note="Jooble's market for this key"),
            employment_type=JobField.structured(employment) if employment else JobField.absent(),
            posted_at=parse_iso_datetime(record.get("updated")),
            attribution="Jooble",
        )
