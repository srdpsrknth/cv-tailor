"""Interim adapters for the six existing families (WP3; replaced by WP4).

They implement :class:`jobsearch.contract.BoardAdapter` by wrapping the legacy
payload normalisers in :mod:`services.job_normalize`, so the new engine and the
CLI can search configured boards before WP4's registry and connector fixes land.
Each record is normalised on its own, so one malformed posting is counted as a
parse error instead of ending the board.

URLs come only from :func:`jobsearch.config.endpoint_for_source`, which builds
them from fixed host templates and validated components (R1, D13). The connector
fixes (Lever hybrid and company, Personio descriptions) are WP4's (R9).
"""
from __future__ import annotations

import html
import re
from typing import Callable, Iterable, Optional
from xml.etree import ElementTree

from jobsearch.config import endpoint_for_source
from jobsearch.contract import (
    AdapterCapabilities,
    BoardFetch,
    MalformedPayload,
    ProviderQuery,
)
from services import job_normalize as legacy


def _normalise_each(records: Iterable, convert: Callable) -> tuple:
    jobs, raw = [], 0
    for record in records:
        raw += 1
        try:
            jobs.extend(convert(record))
        except (ValueError, TypeError, AttributeError):
            continue
    return tuple(jobs), raw


class _Adapter:
    family = ""
    capabilities = AdapterCapabilities()

    def unavailable_reason(self, entry) -> Optional[str]:
        return None


class SoftgardenAdapter(_Adapter):
    family = "softgarden"

    def fetch(self, entry, ctx, hint: ProviderQuery) -> BoardFetch:
        payload = ctx.get_json(endpoint_for_source(entry))
        if not isinstance(payload, dict):
            raise MalformedPayload("the softgarden feed was not a JSON object")
        elements = payload.get("dataFeedElement") or []
        jobs, raw = _normalise_each(
            elements, lambda item: [job for job in [legacy.normalise_softgarden_item(
                item, entry.source_id)] if job is not None])
        return BoardFetch(jobs=jobs, raw_records=raw)


_PERSONIO_HOSTS = {"de": "jobs.personio.de", "com": "jobs.personio.com"}


class PersonioAdapter(_Adapter):
    family = "personio"

    def fetch(self, entry, ctx, hint: ProviderQuery) -> BoardFetch:
        text = ctx.get_text(endpoint_for_source(entry))
        try:
            root = ElementTree.fromstring(text)
        except ElementTree.ParseError:
            raise MalformedPayload("the Personio feed was not valid XML") from None
        positions = list(root.iter("position"))
        host = _PERSONIO_HOSTS[entry.region]

        def convert(position):
            wrapper = ElementTree.Element("workzag-jobs")
            wrapper.append(position)
            jobs = list(legacy.iter_personio(ElementTree.tostring(wrapper, encoding="unicode"),
                                             entry.source_id))
            for job in jobs:
                if re.fullmatch(r"[0-9]{1,20}", job.source_id):
                    job.url = f"https://{entry.tenant}.{host}/job/{job.source_id}"
            return jobs

        jobs, raw = _normalise_each(positions, convert)
        return BoardFetch(jobs=jobs, raw_records=raw)


class LeverAdapter(_Adapter):
    family = "lever"

    def fetch(self, entry, ctx, hint: ProviderQuery) -> BoardFetch:
        payload = ctx.get_json(endpoint_for_source(entry))
        if not isinstance(payload, list):
            raise MalformedPayload("the Lever response was not a list")
        jobs, raw = _normalise_each(
            payload, lambda record: list(legacy.iter_lever([record], entry.source_id)))
        if entry.company:
            for job in jobs:
                job.company = job.company or entry.company
        return BoardFetch(jobs=jobs, raw_records=raw)


class GreenhouseAdapter(_Adapter):
    family = "greenhouse"

    def fetch(self, entry, ctx, hint: ProviderQuery) -> BoardFetch:
        payload = ctx.get_json(endpoint_for_source(entry))
        if not isinstance(payload, dict) or not isinstance(payload.get("jobs"), list):
            raise MalformedPayload("the Greenhouse response had no jobs list")
        def convert(record):
            jobs = list(legacy.iter_greenhouse({"jobs": [record]}, entry.source_id,
                                               company=entry.company or ""))
            # ``content=true`` returns HTML-escaped descriptions.
            text = legacy.html_to_text(html.unescape(str(record.get("content") or "")))
            for job in jobs:
                if text and not job.description:
                    job.description, job.description_kind = text, "full"
            return jobs

        jobs, raw = _normalise_each(payload["jobs"], convert)
        return BoardFetch(jobs=jobs, raw_records=raw)


class AshbyAdapter(_Adapter):
    """On hold while Ashby's API robots policy is unavailable (ADR 0033 §1)."""

    family = "ashby"

    def unavailable_reason(self, entry) -> Optional[str]:
        return ("Ashby is on hold until its API robots policy can be verified "
                "(ADR 0033 §1)")

    def fetch(self, entry, ctx, hint: ProviderQuery) -> BoardFetch:
        payload = ctx.get_json(endpoint_for_source(entry))
        if not isinstance(payload, dict) or not isinstance(payload.get("jobs"), list):
            raise MalformedPayload("the Ashby response had no jobs list")
        listed = [record for record in payload["jobs"]
                  if not (isinstance(record, dict) and record.get("isListed") is False)]
        jobs, raw = _normalise_each(listed, lambda record: list(
            legacy.iter_ashby({"jobs": [record]}, entry.source_id,
                              company=entry.company or "")))
        return BoardFetch(jobs=jobs, raw_records=raw)


class ArbeitnowAdapter(_Adapter):
    """Paged; transient viewing only under its terms, so memory cache only."""

    family = "arbeitnow"
    capabilities = AdapterCapabilities(max_pages=5, cache="memory",
                                       requires_attribution=True)

    def fetch(self, entry, ctx, hint: ProviderQuery) -> BoardFetch:
        base = endpoint_for_source(entry)
        jobs, raw, complete, notes = [], 0, False, []
        for page in range(1, self.capabilities.max_pages + 1):
            if page > 1 and not ctx.may_fetch_more():
                notes.append("stopped paging to leave request budget for other boards")
                break
            payload = ctx.get_json(f"{base}?page={page}")
            records = payload.get("data") if isinstance(payload, dict) else None
            if not isinstance(records, list):
                raise MalformedPayload("the Arbeitnow response had no data list")
            if not records:
                complete = True
                break
            page_jobs, page_raw = _normalise_each(records, lambda record: list(
                legacy.iter_arbeitnow({"data": [record]}, entry.source_id)))
            for job in page_jobs:
                job.attribution = "Arbeitnow"
            jobs.extend(page_jobs)
            raw += page_raw
            links = payload.get("links") if isinstance(payload, dict) else None
            if isinstance(links, dict) and not links.get("next"):
                complete = True
                break
        else:
            notes.append(f"page cap of {self.capabilities.max_pages} reached")
        return BoardFetch(jobs=tuple(jobs), raw_records=raw, complete=complete,
                          notes=tuple(notes))


def default_adapters() -> dict:
    """The interim family → adapter map. WP4's registry replaces it."""
    adapters = [SoftgardenAdapter(), PersonioAdapter(), LeverAdapter(),
                GreenhouseAdapter(), AshbyAdapter(), ArbeitnowAdapter()]
    return {adapter.family: adapter for adapter in adapters}
