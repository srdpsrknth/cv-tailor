"""Adapters for the existing feeds, using the shared payload normalisers."""
from __future__ import annotations

import html
import re
from typing import Callable, Iterable, Optional
from urllib.parse import urlsplit
from xml.etree import ElementTree

from jobsearch.config import endpoint_for_source
from jobsearch.contract import (
    AdapterCapabilities,
    BoardFetch,
    MalformedPayload,
    ProviderQuery,
)
from models.job import JobField
from services import job_normalize as legacy


def _normalise_each(records: Iterable, convert: Callable) -> tuple:
    jobs, raw = [], 0
    for record in records:
        raw += 1
        try:
            for job in convert(record):
                if not _public_posting_url(job.url):
                    job.url = ""
                jobs.append(job)
        except (ValueError, TypeError, AttributeError):
            continue
    return tuple(jobs), raw


def _public_posting_url(value: str) -> bool:
    try:
        url = urlsplit(value)
        return (url.scheme == "https" and bool(url.hostname) and url.username is None
                and url.password is None and url.port in (None, 443)
                and not any(character.isspace() or ord(character) < 32 or ord(character) == 127
                            for character in value))
    except ValueError:
        return False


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
        elements = payload.get("dataFeedElement")
        if not isinstance(elements, list):
            raise MalformedPayload("the softgarden response had no dataFeedElement list")
        jobs, raw = _normalise_each(
            elements, lambda item: [job for job in [legacy.normalise_softgarden_item(
                item, entry.source_id)] if job is not None])
        return BoardFetch(jobs=jobs, raw_records=raw, complete=raw == len(jobs))


_PERSONIO_HOSTS = {"de": "jobs.personio.de", "com": "jobs.personio.com"}


class PersonioAdapter(_Adapter):
    family = "personio"

    def fetch(self, entry, ctx, hint: ProviderQuery) -> BoardFetch:
        text = ctx.get_text(endpoint_for_source(entry))
        if re.search(r"<!DOCTYPE|<!ENTITY", text, re.IGNORECASE):
            raise MalformedPayload("the Personio feed contains a document declaration")
        try:
            root = ElementTree.fromstring(text)
        except ElementTree.ParseError:
            raise MalformedPayload("the Personio feed was not valid XML") from None
        if root.tag != "workzag-jobs" or any(child.tag != "position" for child in root):
            raise MalformedPayload("the Personio response was not a position feed")
        positions = root.findall("position")
        host = _PERSONIO_HOSTS[entry.region]

        def convert(position):
            wrapper = ElementTree.Element("workzag-jobs")
            wrapper.append(position)
            jobs = list(legacy.iter_personio(ElementTree.tostring(wrapper, encoding="unicode"),
                                             entry.source_id))
            for job in jobs:
                if not re.fullmatch(r"[0-9]{1,20}", job.source_id):
                    continue
                job.url = f"https://{entry.tenant}.{host}/job/{job.source_id}"
                job.company = job.company or entry.company or ""
                offsets = position.findall("./additionalOffices/office")
                offices = [job.location_raw, *(office.text for office in offsets)]
                locations = tuple(dict.fromkeys(office.strip() for office in offices if office and office.strip()))
                job.location_raw = "; ".join(locations) or None
                if len(locations) > 1:
                    job.city = JobField.absent()
                yield job

        jobs, raw = _normalise_each(positions, convert)
        return BoardFetch(jobs=jobs, raw_records=raw, complete=raw == len(jobs))


class LeverAdapter(_Adapter):
    family = "lever"

    def fetch(self, entry, ctx, hint: ProviderQuery) -> BoardFetch:
        payload = ctx.get_json(endpoint_for_source(entry))
        if not isinstance(payload, list):
            raise MalformedPayload("the Lever response was not a list")
        def convert(record):
            jobs = list(legacy.iter_lever([record], entry.source_id))
            for job in jobs:
                job.company = job.company or entry.company or ""
                if str(record.get("workplaceType", "")).casefold().strip() == "hybrid":
                    job.remote_flag = JobField.structured("hybrid", note="workplaceType")
            return jobs

        jobs, raw = _normalise_each(payload, convert)
        return BoardFetch(jobs=jobs, raw_records=raw, complete=raw == len(jobs))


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
                if text:
                    job.description, job.description_kind = text, "full"
                display = job.location_raw or ""
                locations = re.split(r";|\s+[|/]\s+", display)
                if len(locations) > 1:
                    country_codes = tuple(sorted({
                        code for label in locations if (code := legacy.country_from_display_location(label))
                    }))
                    job.location_countries = country_codes
                    job.country = JobField.parsed(country_codes[0], note="published office labels") if (
                        len(country_codes) == 1
                        and all(legacy.country_from_display_location(label) == country_codes[0] for label in locations)
                    ) else JobField.absent()
                    job.city = JobField.absent()
                reference = record.get("internal_job_id")
                if type(reference) is int and reference > 0:
                    job.requisition_id = str(reference)
            return jobs

        jobs, raw = _normalise_each(payload["jobs"], convert)
        return BoardFetch(jobs=jobs, raw_records=raw, complete=raw == len(jobs))


class ArbeitnowAdapter(_Adapter):
    """Paged; transient viewing only under its terms, so memory cache only."""

    family = "arbeitnow"
    capabilities = AdapterCapabilities(max_pages=5, cache="memory", full_inventory=False,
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
