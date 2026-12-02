"""The approved public Recruitee, Teamtailor, Workable and d.vinci feeds.

The adapters only read their documented listing route through the engine's
policy-gated context. Posting links are reconstructed for the configured
board and are never fetched here.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timezone
from email.utils import parsedate_to_datetime
import re
from urllib.parse import quote, unquote, urlsplit
from xml.etree import ElementTree as ET

from jobsearch.config import (
    DvinciSource,
    RecruiteeSource,
    TeamtailorSource,
    WorkableSource,
    endpoint_for_source,
)
from jobsearch.contract import (
    AdapterCapabilities,
    BoardFetch,
    FetchContext,
    MalformedPayload,
    ProviderQuery,
)
from models.job import Job, JobField, normalise_country, parse_iso_datetime
from services.job_normalize import html_to_text


_TEAMTAILOR_NS = "{https://teamtailor.com/locations}"
_TEAMTAILOR_PAGE_SIZE = 100
_ID = re.compile(r"[0-9]{1,20}")
_SHORTCODE = re.compile(r"[A-Za-z0-9]{1,32}")


def _mapping(value) -> dict:
    return value if isinstance(value, dict) else {}


def _text(value) -> str:
    return value.strip() if isinstance(value, str) else ""


def _numeric_id(value) -> str:
    value = str(value) if type(value) is int else _text(value)
    return value if _ID.fullmatch(value) else ""


def _xml(text: str, root_tag: str, family: str) -> ET.Element:
    if re.search(r"<!\s*(?:DOCTYPE|ENTITY)\b", text, re.IGNORECASE):
        raise MalformedPayload(f"{family} feed contained an unexpected XML declaration")
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        raise MalformedPayload(f"{family} feed was not valid XML") from None
    if root.tag != root_tag:
        raise MalformedPayload(f"{family} feed had an unexpected XML root")
    return root


def _xml_value(node: ET.Element, tag: str) -> str:
    child = node.find(tag)
    if child is None:
        return ""
    return _text(child.text)


def _xml_markup(node: ET.Element, tag: str) -> str:
    value = node.find(tag)
    if value is None:
        return ""
    return (value.text or "") + "".join(ET.tostring(child, encoding="unicode") for child in value)


def _description(*parts: str) -> str:
    paragraphs = []
    for value in parts:
        # Keep visible prose, not code or CSS embedded in a posting template.
        markup = re.sub(r"<(script|style)\b[^>]*>.*?</\1\s*>", "", value, flags=re.I | re.S)
        plain = html_to_text(markup)
        if plain and plain not in paragraphs:
            paragraphs.append(plain)
    return "\n\n".join(paragraphs)


def _slug(value: str) -> str:
    decoded = unquote(value, errors="replace")
    if len(decoded) > 400 or not re.fullmatch(r"[\w-]+(?:\.[\w-]+)*", decoded):
        return ""
    return quote(decoded, safe="-._~")


def _posting_path(value: str, host: str) -> str:
    if (len(value) > 2048 or "\\" in value
            or any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in value)):
        return ""
    try:
        url = urlsplit(value)
        if url.scheme != "https" or url.netloc != host:
            return ""
    except ValueError:
        return ""
    # Recognized paths are rebuilt below, without tracking, fragments or credentials.
    return url.path


def _date(value):
    """Treat unparseable dates as absent without losing an otherwise useful job."""
    try:
        return parse_iso_datetime(value)
    except (TypeError, ValueError, OverflowError):
        return None


def _rss_date(value: str):
    try:
        parsed = parsedate_to_datetime(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return parsed.astimezone(timezone.utc) if parsed.tzinfo else None


@dataclass(frozen=True)
class _Location:
    country: str | None = None
    country_label: str = ""
    city: str = ""
    region: str = ""
    postal_code: str = ""
    label: str = ""

    @property
    def display(self) -> str:
        return self.label or ", ".join(dict.fromkeys(filter(None, (
            self.city, self.region, self.country_label or self.country,
        ))))


def _location_fields(locations: list[_Location], origin: str, display: str = "") -> dict:
    locations = list(dict.fromkeys(loc for loc in locations if loc.display or loc.postal_code))
    labels = dict.fromkeys(filter(None, (location.display for location in locations)))
    if display:
        labels.setdefault(display, None)

    def unanimous(field: str) -> JobField:
        values = {getattr(location, field) or None for location in locations}
        return JobField.structured(next(iter(values)), note=origin) if len(values) == 1 else JobField.absent()

    return {
        "location_raw": "; ".join(labels) or None,
        "location_countries": tuple(sorted({location.country for location in locations if location.country})),
        "country": unanimous("country"),
        "city": unanimous("city"),
        "region": unanimous("region"),
        "postal_code": unanimous("postal_code"),
    }


def _normalise(records, convert) -> BoardFetch:
    jobs = tuple(job for record in records if (job := convert(record)) is not None)
    if len(jobs) != len(records):
        return BoardFetch(jobs, len(records), complete=False,
                          notes=("Some feed records were missing a valid posting ID or title.",))
    return BoardFetch(jobs, len(records))


class _PublicAdapter:
    capabilities = AdapterCapabilities()

    def unavailable_reason(self, entry) -> None:
        # The registry and engine enforce the current source and robots policies.
        return None


def _recruitee_location(node: ET.Element) -> _Location:
    country = _xml_value(node, "country")
    return _Location(
        country=normalise_country(_xml_value(node, "country_code") or _xml_value(node, "countryCode"))
        or normalise_country(country),
        country_label=country,
        city=_xml_value(node, "city"),
        region=_xml_value(node, "state_code") or _xml_value(node, "state"),
        postal_code=_xml_value(node, "postal_code"),
        label=_xml_value(node, "location"),
    )


def _recruitee_job(entry: RecruiteeSource, offer: ET.Element) -> Job | None:
    native_id = _numeric_id(_xml_value(offer, "id"))
    title = _xml_value(offer, "title")
    if not native_id or not title:
        return None
    host = f"{entry.tenant}.recruitee.com"
    slug = _slug(_xml_value(offer, "slug"))
    if not slug:
        match = re.fullmatch(r"/o/([^/]+)/?", _posting_path(_xml_value(offer, "careers_url"), host))
        slug = _slug(match[1]) if match else ""
    locations = [_recruitee_location(node) for node in offer.findall("./locations/location")]
    primary = _recruitee_location(offer)
    if not locations or (primary.country and primary.country not in {place.country for place in locations}):
        locations.append(primary)
    statuses = {"hybrid": "hybrid", "remote": "true", "on_site": "false"}
    remote = next((
        value for field, value in statuses.items() if _xml_value(offer, field).lower() == "true"
    ), None)
    return Job(
        source=entry.source_id, source_id=native_id, title=title,
        url=f"https://{host}/o/{slug}" if slug else "",
        company=_xml_value(offer, "company_name") or entry.company or "",
        description=_description(_xml_markup(offer, "description"), _xml_markup(offer, "requirements")),
        employment_type=JobField.structured(_xml_value(offer, "employment_type_code")),
        remote_flag=JobField.structured(remote, note="workplace fields"),
        posted_at=_date(_xml_value(offer, "published_at")),
        **_location_fields(locations, "formatted XML locations", _xml_value(offer, "location")),
    )


class RecruiteeAdapter(_PublicAdapter):
    family = "recruitee"
    capabilities = AdapterCapabilities(cache="none")

    def fetch(self, entry: RecruiteeSource, ctx: FetchContext, hint: ProviderQuery) -> BoardFetch:
        root = _xml(ctx.get_text(endpoint_for_source(entry)), "offers", "Recruitee")
        offers = root.findall("./offer")
        if len(offers) != len(root):
            raise MalformedPayload("Recruitee feed had an unexpected offer collection")
        return _normalise(offers, lambda offer: _recruitee_job(entry, offer))


def _teamtailor_location(node: ET.Element) -> _Location:
    ns = _TEAMTAILOR_NS
    country = _xml_value(node, f"{ns}country")
    return _Location(
        country=normalise_country(country), country_label=country,
        city=_xml_value(node, f"{ns}city"), postal_code=_xml_value(node, f"{ns}zip"),
        label=_xml_value(node, f"{ns}name"),
    )


def _teamtailor_job(entry: TeamtailorSource, item: ET.Element, company: str) -> Job | None:
    host = f"{entry.tenant}.teamtailor.com"
    path = _posting_path(_xml_value(item, "link"), host)
    match = re.fullmatch(r"/jobs/([0-9]{1,20})(?:-([^/]+))?/?", path)
    guid = _numeric_id(_xml_value(item, "guid"))
    native_id = guid or (match[1] if match else "")
    title = _xml_value(item, "title")
    if not native_id or not title:
        return None
    url = ""
    if match and native_id == match[1]:
        slug = _slug(match[2]) if match[2] else ""
        if match[2] is None or slug:
            suffix = f"-{slug}" if slug else ""
            url = f"https://{host}/jobs/{native_id}{suffix}"
    locations = [
        _teamtailor_location(node) for node in item.findall(f"./{_TEAMTAILOR_NS}locations/*")
    ]
    remote = {
        "fully": "true", "fully remote": "true", "remote": "true", "hybrid": "hybrid",
        "none": "false", "onsite": "false", "on-site": "false",
    }.get(_xml_value(item, "remoteStatus").lower())
    return Job(
        source=entry.source_id, source_id=native_id, title=title, url=url, company=company,
        description=_description(_xml_markup(item, "description")),
        remote_flag=JobField.structured(remote, note="remoteStatus"),
        posted_at=_rss_date(_xml_value(item, "pubDate")),
        **_location_fields(locations, "RSS locations"),
    )


class TeamtailorAdapter(_PublicAdapter):
    family = "teamtailor"
    capabilities = AdapterCapabilities(max_pages=5)

    def fetch(self, entry: TeamtailorSource, ctx: FetchContext, hint: ProviderQuery) -> BoardFetch:
        base = endpoint_for_source(entry)
        jobs, raw, seen, notes = [], 0, set(), []
        complete = False
        for page in range(self.capabilities.max_pages):
            if page and not ctx.may_fetch_more():
                notes.append("Stopped paging to leave request budget for other boards.")
                break
            url = base
            if page:
                url += f"?offset={page * _TEAMTAILOR_PAGE_SIZE}&per_page={_TEAMTAILOR_PAGE_SIZE}"
            root = _xml(ctx.get_text(url), "rss", "Teamtailor")
            channels = root.findall("./channel")
            if len(channels) != 1:
                raise MalformedPayload("Teamtailor RSS did not have exactly one channel")
            channel = channels[0]
            items = channel.findall("./item")
            company = entry.company or re.sub(r"^Jobs at\s+", "", _xml_value(channel, "title"), flags=re.I)
            parsed = _normalise(items, lambda item: _teamtailor_job(entry, item, company))
            raw += parsed.raw_records
            repeated = False
            for job in parsed.jobs:
                if job.source_id in seen:
                    repeated = True
                    continue
                seen.add(job.source_id)
                jobs.append(job)
            if repeated or len(items) > _TEAMTAILOR_PAGE_SIZE:
                notes.append("Teamtailor returned inconsistent pagination.")
                break
            if not parsed.complete:
                notes.extend(parsed.notes)
                break
            if len(items) < _TEAMTAILOR_PAGE_SIZE:
                complete = True
                break
        else:
            notes.append(f"Teamtailor page cap of {self.capabilities.max_pages} reached.")
        return BoardFetch(tuple(jobs), raw, complete, tuple(notes))


def _workable_location(record: dict) -> _Location:
    label = _text(record.get("country"))
    return _Location(
        country=normalise_country(_text(record.get("countryCode") or record.get("country_code")))
        or normalise_country(label),
        country_label=label,
        city=_text(record.get("city")),
        region=_text(record.get("region") or record.get("state")),
        postal_code=_text(record.get("zip_code")),
    )


def _workable_job(entry: WorkableSource, record, company: str) -> Job | None:
    record = _mapping(record)
    code = _text(record.get("shortcode"))
    title = _text(record.get("title"))
    if not _SHORTCODE.fullmatch(code) or not title:
        return None
    places = record.get("locations")
    if isinstance(places, list) and places:
        locations = [
            _workable_location(location) for location in places
            if isinstance(location, dict) and location.get("hidden") is not True
        ]
    else:
        locations = [_workable_location(record)]
    remote = record.get("telecommuting")
    return Job(
        source=entry.source_id, source_id=code, title=title, company=company,
        url=f"https://apply.workable.com/{entry.token}/j/{code}",
        description=_description(_text(record.get("description"))),
        employment_type=JobField.structured(_text(record.get("employment_type"))),
        remote_flag=JobField.structured(str(remote).lower() if type(remote) is bool else None,
                                       note="telecommuting"),
        posted_at=_date(record.get("published_on")),
        **_location_fields(locations, "public widget locations"),
    )


class WorkableAdapter(_PublicAdapter):
    family = "workable"

    def fetch(self, entry: WorkableSource, ctx: FetchContext, hint: ProviderQuery) -> BoardFetch:
        payload = _mapping(ctx.get_json(endpoint_for_source(entry)))
        if not isinstance(payload.get("jobs"), list):
            raise MalformedPayload("Workable widget did not return a jobs list")
        company = _text(payload.get("name")) or entry.company or ""
        return _normalise(payload["jobs"], lambda record: _workable_job(entry, record, company))


_DVINCI_DESCRIPTION_FIELDS = (
    "introduction", "position", "tasks", "profile", "weOffer", "closingText", "additionalInformation",
)


def _dvinci_section(value) -> str:
    if isinstance(value, str):
        return value
    section = _mapping(value)
    headline, body = _text(section.get("headline")), _text(section.get("body"))
    return f"{headline}\n{body}" if headline and body else body


def _dvinci_location(record: dict) -> _Location:
    address = _mapping(record.get("address"))
    country = _mapping(record.get("country")) or _mapping(address.get("country"))
    label = _text(country.get("name"))
    return _Location(
        country=normalise_country(_text(country.get("isoA2"))) or normalise_country(label),
        country_label=label,
        city=_text(address.get("city")),
        region=_text(address.get("state") or address.get("usState")),
        postal_code=_text(address.get("zipCode")),
        label=_text(record.get("name")),
    )


def _dvinci_job(entry: DvinciSource, record) -> Job | None:
    record = _mapping(record)
    native_id = _numeric_id(record.get("id"))
    title = _text(record.get("position")) or _text(record.get("pageTitle"))
    if not native_id or not title:
        return None
    opening = _mapping(record.get("jobOpening"))
    host = f"{entry.tenant}.dvinci-hr.com"
    path = _posting_path(_text(record.get("jobPublicationURL")), host)
    match = re.fullmatch(r"(/(?:[a-z]{2}(?:-[a-z]{2})?/)?jobs/)([0-9]{1,20})(?:/([^/]+))?/?", path)
    slug = _slug(match[3]) if match and match[3] else ""
    url = ""
    if match and match[2] == native_id and (match[3] is None or slug):
        suffix = f"/{slug}" if slug else ""
        url = f"https://{host}{match[1]}{native_id}{suffix}"
    locations = opening.get("locations")
    places = []
    if isinstance(locations, list):
        places = [_dvinci_location(location) for location in locations if isinstance(location, dict)]
    if not places and isinstance(opening.get("location"), dict):
        places = [_dvinci_location(opening["location"])]
    rendered = _mapping(record.get("renderedContent"))
    sections = [
        _dvinci_section(rendered.get(key)) or _dvinci_section(record.get(key) if key != "position" else None)
        for key in _DVINCI_DESCRIPTION_FIELDS
    ]
    description = _description(*sections)
    summary = _description(_text(record.get("pageDescription")))
    company = _mapping(opening.get("company"))
    working_times = opening.get("workingTimes")
    schedule = ", ".join(dict.fromkeys(filter(None, (
        _text(value) if isinstance(value, str) else _text(_mapping(value).get("name"))
        for value in working_times
    )))) if isinstance(working_times, list) else ""
    return Job(
        source=entry.source_id, source_id=native_id, title=title, url=url,
        company=_text(company.get("name") or company.get("displayName")) or entry.company or "",
        description=description or summary, description_kind="snippet" if summary and not description else "",
        employment_type=JobField.structured(schedule),
        posted_at=_date(record.get("startDate")),
        **_location_fields(places, "jobOpening locations"),
    )


class DvinciAdapter(_PublicAdapter):
    family = "dvinci"
    capabilities = AdapterCapabilities(cache="none")

    def fetch(self, entry: DvinciSource, ctx: FetchContext, hint: ProviderQuery) -> BoardFetch:
        payload = ctx.get_json(endpoint_for_source(entry))
        if not isinstance(payload, list):
            raise MalformedPayload("d.vinci public portal did not return a publications list")
        return _normalise(payload, lambda record: _dvinci_job(entry, record))
