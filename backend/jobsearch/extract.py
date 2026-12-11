"""Read one job posting out of an HTML page (R20, ADR 0033 §9).

This module is pure: it takes the page body and the page's URL and returns what it
could read. It never fetches, never runs scripts and has no clock, so the same page
always gives the same result. The safe fetching lives in :mod:`jobsearch.importer`;
the employer careers-page connector (WP10, R31) reuses this module for the same
reason.

Order of evidence:

1. **schema.org ``JobPosting`` JSON-LD.** Every ``<script type="application/ld+json">``
   block is parsed. ``@graph`` containers, lists and nesting are walked. When a page
   carries several postings, the one whose ``url`` matches the page wins; otherwise
   the first posting with a description is used and a note says so.
2. **Readable text.** With no usable JSON-LD, the largest ``<main>`` (or ``<article>``)
   region, else the body, is reduced to text, leaving out scripts, styles, navigation,
   headers, footers, forms and asides. The title comes from ``og:title``, the first
   ``<h1>`` or ``<title>``; the company from ``og:site_name``. A note asks the user to
   check the result, because a page's text is not a structured statement.

Only facts the page states are returned. A country is set only when the posting names
one in ``addressCountry`` and it maps to an ISO code; a city is never turned into a
country. Dates are returned only when they are valid ISO dates or date-times.

Public API::

    extract_posting(body: str, page_url: str) -> ExtractedPosting   # raises NoPostingFound
    html_to_text(fragment: str) -> str
"""
from __future__ import annotations

import html
import json
import re
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from html.parser import HTMLParser
from typing import Iterable, Iterator, Optional
from urllib.parse import urljoin, urlsplit, urlunsplit

from models.job import normalise_country

#: Bump when the meaning of an extracted field changes (stored with imports).
EXTRACTOR_VERSION = 1

#: The shortest description worth offering; matches ``services.posting.MIN_JOB_DESCRIPTION``.
MIN_DESCRIPTION = 50
#: Longest description kept. Longer text is cut at a line break and a note says so.
MAX_DESCRIPTION = 60_000
#: JSON-LD nesting walked before giving up on a block (guards pathological pages).
MAX_DEPTH = 12
#: Page text read at most; the rest of a larger page is ignored and a note says so.
MAX_INPUT_CHARS = 1024 * 1024
#: One JSON-LD block read at most, and how deeply it may nest.
MAX_JSON_CHARS = 1024 * 1024
MAX_JSON_NESTING = 200
#: Open tags tracked at most. Deeper tags still add line breaks but are not tracked, so
#: matching an end tag never scans more than this many entries.
MAX_OPEN_TAGS = 256

_BLOCK_TAGS = frozenset({
    "address", "article", "aside", "blockquote", "br", "dd", "div", "dl", "dt", "fieldset",
    "figcaption", "figure", "footer", "h1", "h2", "h3", "h4", "h5", "h6", "header", "hr",
    "li", "main", "nav", "ol", "p", "pre", "section", "table", "tbody", "td", "th", "thead",
    "tr", "ul",
})
#: Boundaries that become a blank line; other block tags become a line break.
_PARAGRAPH_TAGS = frozenset({
    "article", "blockquote", "dl", "figure", "footer", "h1", "h2", "h3", "h4", "h5", "h6",
    "header", "hr", "main", "ol", "p", "pre", "section", "table", "ul",
})
_BREAK = "\x00"
_PARA = "\x01"
_VOID_TAGS = frozenset({
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param",
    "source", "track", "wbr",
})
#: Never part of a posting's readable text.
_SKIP_ALWAYS = frozenset({"script", "style", "noscript", "template", "svg", "iframe", "object",
                          "canvas", "head", "title", "select", "option", "button"})
#: Page chrome, left out of the page-text fallback (kept inside a JSON-LD description).
_SKIP_CHROME = frozenset({"nav", "header", "footer", "form", "aside", "dialog"})

EMPLOYMENT_TYPES = {
    "FULL_TIME": "Full-time", "PART_TIME": "Part-time", "CONTRACTOR": "Contract",
    "TEMPORARY": "Temporary", "INTERN": "Internship", "VOLUNTEER": "Volunteer",
    "PER_DIEM": "Per diem", "OTHER": "Other",
}
_SALARY_UNITS = {"HOUR": "per hour", "DAY": "per day", "WEEK": "per week",
                 "MONTH": "per month", "YEAR": "per year"}


class NoPostingFound(ValueError):
    """The page holds no JobPosting data and too little readable text to use."""


@dataclass(frozen=True)
class ExtractedPosting:
    """What one page states about one posting. Empty strings mean "not stated"."""

    title: str
    company: str
    location: str
    #: ISO 3166-1 alpha-2, only when the posting names its country.
    country: str
    description: str
    date_posted: Optional[str]
    valid_through: Optional[str]
    employment_type: str
    salary: str
    #: The posting's own URL when it states one, else the page URL.
    url: str
    #: True when the posting says it is remote (``jobLocationType: TELECOMMUTE``).
    remote: bool
    #: ``json-ld`` or ``text``.
    method: str
    notes: tuple = field(default_factory=tuple)

    def as_dict(self) -> dict:
        data = asdict(self)
        data["notes"] = list(self.notes)
        return data


# --- HTML to text -----------------------------------------------------------------------------

class _TextCollector(HTMLParser):
    """One pass over a page: text by region, JSON-LD blocks and page metadata.

    ``chrome=True`` leaves out navigation, headers, footers, forms and asides (the page
    fallback). A JSON-LD description is a fragment the publisher meant as the posting,
    so it is read with ``chrome=False``.
    """

    def __init__(self, *, chrome: bool):
        super().__init__(convert_charrefs=True)
        self.skip_chrome = chrome
        self.stack: list = []
        self.skip_depth = 0
        self.body: list = []
        #: Characters emitted so far; a region is a span of ``body`` with its character count.
        self._chars = 0
        #: [kind, first body index, start chars, end body index, end chars] per region.
        self.regions: list = []
        self.json_ld: list = []
        self._json_buffer: Optional[list] = None
        self.meta: dict = {}
        self.title_parts: list = []
        self._in_title = False
        self.h1: Optional[str] = None
        self._h1_buffer: Optional[list] = None

    # Each tag pushes (name, skips, region_index) so an end tag undoes exactly what it did.
    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        attributes = {key.lower(): (value or "") for key, value in attrs}
        if tag == "meta":
            key = (attributes.get("property") or attributes.get("name") or "").lower()
            if key and key not in self.meta and attributes.get("content"):
                self.meta[key] = attributes["content"]
            return
        if tag in _VOID_TAGS or len(self.stack) >= MAX_OPEN_TAGS:
            if self.skip_depth == 0 and tag in _BLOCK_TAGS:
                self._emit(_PARA if tag in _PARAGRAPH_TAGS else _BREAK)
            return
        if tag == "script":
            kind = attributes.get("type", "").split(";")[0].strip().lower()
            if kind == "application/ld+json":
                self._json_buffer = []
        if tag == "title":
            self._in_title = True
        skips = tag in _SKIP_ALWAYS or (self.skip_chrome and tag in _SKIP_CHROME)
        if attributes.get("hidden") is not None and "hidden" in attributes:
            skips = True
        if attributes.get("aria-hidden", "").lower() == "true":
            skips = True
        region = None
        if self.skip_depth == 0 and not skips:
            role = attributes.get("role", "").lower()
            if tag == "main" or role == "main":
                region = self._open_region("main")
            elif tag == "article":
                region = self._open_region("article")
        if skips:
            self.skip_depth += 1
        self.stack.append((tag, skips, region))
        if self.skip_depth == 0:
            if tag == "h1" and self.h1 is None:
                self._h1_buffer = []
            if tag == "li":
                self._emit(_BREAK + "- ")
            elif tag in _BLOCK_TAGS:
                self._emit(_PARA if tag in _PARAGRAPH_TAGS else _BREAK)
            elif tag in ("td", "th"):
                self._emit(" ")

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag.lower() not in _VOID_TAGS:
            self.handle_endtag(tag)

    def _open_region(self, kind: str) -> int:
        self.regions.append([kind, len(self.body), self._chars, None, None])
        return len(self.regions) - 1

    def _close_region(self, index: int) -> None:
        region = self.regions[index]
        if region[3] is None:
            region[3], region[4] = len(self.body), self._chars

    def close(self) -> None:
        super().close()
        for index in range(len(self.regions)):
            self._close_region(index)

    def region_texts(self, kind: str) -> list:
        """(characters, raw text) of each region of this kind, largest first."""
        spans = [(region[4] - region[2], region) for region in self.regions if region[0] == kind]
        spans.sort(key=lambda item: -item[0])
        return [(size, "".join(self.body[region[1]:region[3]])) for size, region in spans]

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag == "script" and self._json_buffer is not None:
            self.json_ld.append("".join(self._json_buffer))
            self._json_buffer = None
        if tag == "title":
            self._in_title = False
        if not any(name == tag for name, _, _ in self.stack):
            return
        while self.stack:
            name, skips, region = self.stack.pop()
            if skips:
                self.skip_depth -= 1
            if region is not None:
                self._close_region(region)
            if self.skip_depth == 0 and name in _BLOCK_TAGS:
                self._emit(_PARA if name in _PARAGRAPH_TAGS else _BREAK)
            if name == "h1" and self._h1_buffer is not None:
                text = _squash("".join(self._h1_buffer))
                self._h1_buffer = None
                if text:
                    self.h1 = text
            if name == tag:
                break

    def handle_data(self, data):
        if self._json_buffer is not None:
            self._json_buffer.append(data)
            return
        if self._in_title:
            self.title_parts.append(data)
            return
        if self.skip_depth:
            return
        if self._h1_buffer is not None:
            self._h1_buffer.append(data)
        self._emit(data)

    def _emit(self, text: str) -> None:
        self.body.append(text)
        self._chars += len(text)


def _squash(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\xa0", " ")).strip()


def _tidy(text: str) -> str:
    """Collapse spaces within lines, keep line breaks, at most one blank line in a row.

    Linear in the input: block boundaries arrive as marker characters, and whitespace next
    to a boundary is absorbed by one pass over the pieces between markers (no regex that
    backtracks over long whitespace runs).
    """
    text = text.replace("\xa0", " ").replace("\r", "")
    parts: list = []
    boundary = ""
    for piece in re.split("([\x00\x01])", text):
        if piece == _PARA:
            boundary = "\n\n"
            continue
        if piece == _BREAK:
            boundary = boundary or "\n"
            continue
        if boundary:
            if not piece.strip():
                continue  # whitespace beside a boundary is absorbed by it
            if parts:
                parts[-1] = parts[-1].rstrip()
                parts.append(boundary)
            parts.append(piece.lstrip())
            boundary = ""
        else:
            parts.append(piece)
    text = "".join(parts)
    lines = [re.sub(r"[ \t\f\v]+", " ", line).strip() for line in text.split("\n")]
    out: list = []
    for line in lines:
        if line == "-":
            continue
        if not line and (not out or not out[-1]):
            continue
        out.append(line)
    while out and not out[-1]:
        out.pop()
    return "\n".join(out)


def html_to_text(fragment: str) -> str:
    """Readable text from an HTML fragment: paragraphs and list items on their own lines."""
    if not fragment:
        return ""
    value = str(fragment)
    # Some publishers escape the HTML inside JSON-LD a second time.
    if "<" not in value and re.search(r"&lt;\s*/?\s*[a-zA-Z]", value):
        value = html.unescape(value)
    if "<" not in value:
        return _tidy(html.unescape(value))
    collector = _TextCollector(chrome=False)
    collector.feed(value[:MAX_INPUT_CHARS])
    collector.close()
    return _tidy("".join(collector.body))


# --- JSON-LD ----------------------------------------------------------------------------------

def _load_json(text: str):
    if len(text) > MAX_JSON_CHARS:
        return None
    cleaned = text.strip()
    if _nesting(cleaned) > MAX_JSON_NESTING:
        return None
    cleaned = re.sub(r"^\s*<!--|-->\s*$", "", cleaned)
    cleaned = re.sub(r"^\s*//\s*<!\[CDATA\[|//\s*\]\]>\s*$", "", cleaned).strip()
    if not cleaned:
        return None
    try:
        return json.loads(cleaned)
    except (ValueError, RecursionError):
        # Raw control characters inside strings are a common publisher mistake.
        try:
            return json.loads(cleaned, strict=False)
        except (ValueError, RecursionError):
            return None


def _nesting(text: str) -> int:
    """Deepest bracket nesting, ignoring brackets inside strings. Linear."""
    depth = deepest = 0
    in_string = escaped = False
    for char in text:
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
        elif char == '"':
            in_string = True
        elif char in "[{":
            depth += 1
            if depth > deepest:
                deepest = depth
                if deepest > MAX_JSON_NESTING:
                    return deepest
        elif char in "]}":
            depth -= 1
    return deepest


def _is_posting(node) -> bool:
    kind = node.get("@type")
    kinds = kind if isinstance(kind, list) else [kind]
    for value in kinds:
        if isinstance(value, str) and value.rsplit("/", 1)[-1].rsplit(":", 1)[-1] == "JobPosting":
            return True
    return False


def _walk_postings(node, depth: int = 0) -> Iterator[dict]:
    if depth > MAX_DEPTH:
        return
    if isinstance(node, list):
        for item in node:
            yield from _walk_postings(item, depth + 1)
    elif isinstance(node, dict):
        if _is_posting(node):
            yield node
            return
        for value in node.values():
            if isinstance(value, (dict, list)):
                yield from _walk_postings(value, depth + 1)


def _text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, dict):
        for key in ("name", "@value", "value"):
            if key in value:
                return _text(value[key])
        return ""
    if isinstance(value, list):
        return _text(value[0]) if value else ""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    if not isinstance(value, str):
        return ""
    return _squash(html_to_text(value)) if "<" in value or "&" in value else _squash(value)


def _as_list(value) -> list:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _country_name(value) -> str:
    if isinstance(value, dict):
        return _text(value.get("name") or value.get("identifier"))
    return _text(value)


def _locations(posting: dict) -> tuple:
    """Display text and the set of stated country codes."""
    places, codes = [], []
    for place in _as_list(posting.get("jobLocation")):
        if isinstance(place, str):
            text = _text(place)
            if text:
                places.append(text)
            continue
        if not isinstance(place, dict):
            continue
        address = place.get("address", place)
        if isinstance(address, list):
            address = address[0] if address else {}
        if isinstance(address, str):
            text = _text(address)
            if text:
                places.append(text)
            continue
        if not isinstance(address, dict):
            continue
        country = _country_name(address.get("addressCountry"))
        parts = [_text(address.get("addressLocality")), _text(address.get("addressRegion")), country]
        seen: list = []
        for part in parts:
            if part and part not in seen:
                seen.append(part)
        if not seen and place.get("name"):
            seen.append(_text(place.get("name")))
        if seen:
            places.append(", ".join(seen))
        code = normalise_country(country) if country else None
        if code:
            codes.append(code)
    remote = any(_text(kind).upper() == "TELECOMMUTE" for kind in _as_list(posting.get("jobLocationType")))
    if remote:
        allowed = [_country_name(item.get("name") if isinstance(item, dict) else item)
                   for item in _as_list(posting.get("applicantLocationRequirements"))]
        allowed = [name for name in allowed if name]
        places.append("Remote" + (f" ({', '.join(allowed)})" if allowed else ""))
    unique: list = []
    for place in places:
        if place not in unique:
            unique.append(place)
    return "; ".join(unique), sorted(set(codes)), remote


_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _iso(value) -> Optional[str]:
    """The value when it is a valid ISO date or date-time, else ``None``."""
    text = _text(value)
    if not text:
        return None
    try:
        if _ISO_DATE.match(text):
            date.fromisoformat(text)
            return text
        datetime.fromisoformat(text.replace("Z", "+00:00"))
        return text
    except ValueError:
        return None


def _employment(value) -> str:
    words = []
    for item in _as_list(value):
        raw = _text(item)
        if not raw:
            continue
        for piece in re.split(r"\s*,\s*", raw):
            key = piece.upper().replace("-", "_").replace(" ", "_")
            label = EMPLOYMENT_TYPES.get(key, piece.strip().capitalize())
            if label and label not in words:
                words.append(label)
    return ", ".join(words)


def _number(value) -> Optional[float]:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        cleaned = value.strip().replace(",", "")
        try:
            return float(cleaned)
        except ValueError:
            return None
    return None


def _amount(value: float) -> str:
    return f"{value:,.0f}" if value == int(value) else f"{value:,.2f}"


def _salary(value) -> str:
    if value is None:
        return ""
    if isinstance(value, list):
        value = value[0] if value else None
    if isinstance(value, (int, float, str)) and not isinstance(value, bool):
        number = _number(value)
        return _amount(number) if number is not None else _text(value)
    if not isinstance(value, dict):
        return ""
    currency = _text(value.get("currency"))
    inner = value.get("value", value)
    unit = ""
    low = high = None
    if isinstance(inner, dict):
        unit = _SALARY_UNITS.get(_text(inner.get("unitText")).upper(), _text(inner.get("unitText")).lower())
        exact = _number(inner.get("value"))
        low, high = _number(inner.get("minValue")), _number(inner.get("maxValue"))
        if exact is not None and low is None and high is None:
            low = exact
    else:
        low = _number(inner)
    if low is None and high is None:
        return ""
    if low is not None and high is not None and low != high:
        figure = f"{_amount(low)}–{_amount(high)}"
    else:
        figure = _amount(low if low is not None else high)
    return " ".join(part for part in (currency, figure, unit) if part)


def _canonical(url: str) -> str:
    parts = urlsplit(url.strip())
    path = parts.path.rstrip("/") or "/"
    return urlunsplit((parts.scheme.lower(), (parts.hostname or "").lower(), path, parts.query, ""))


def _http_url(value: str, base: str) -> str:
    if not value:
        return ""
    joined = urljoin(base, value.strip())
    parts = urlsplit(joined)
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password:
        return ""
    return joined


def _choose(postings: list, page_url: str) -> tuple:
    """The posting that matches the page, and a note when the choice was not obvious."""
    if len(postings) == 1:
        return postings[0], None
    page = _canonical(page_url) if page_url else ""
    for posting in postings:
        for key in ("url", "sameAs", "@id"):
            for candidate in _as_list(posting.get(key)):
                if isinstance(candidate, str) and page and _canonical(urljoin(page_url, candidate)) == page:
                    return posting, None
    described = [posting for posting in postings if _text(posting.get("description"))]
    chosen = (described or postings)[0]
    return chosen, (f"The page lists {len(postings)} postings and none matches its address. "
                    "The first one was used; check that it is the right one.")


def _cap(description: str, notes: list) -> str:
    if len(description) <= MAX_DESCRIPTION:
        return description
    cut = description.rfind("\n", 0, MAX_DESCRIPTION)
    notes.append("The posting text was very long and was shortened.")
    return description[: cut if cut > MAX_DESCRIPTION // 2 else MAX_DESCRIPTION].rstrip()


def _from_json_ld(posting: dict, page_url: str, notes: list) -> ExtractedPosting:
    location, codes, remote = _locations(posting)
    description = _cap(html_to_text(posting.get("description") or ""), notes)
    raw_posted, raw_valid = posting.get("datePosted"), posting.get("validThrough")
    posted, valid = _iso(raw_posted), _iso(raw_valid)
    if _text(raw_posted) and posted is None:
        notes.append("The posting's date was not a valid date and was left out.")
    if _text(raw_valid) and valid is None:
        notes.append("The posting's closing date was not a valid date and was left out.")
    url = ""
    for key in ("url", "sameAs"):
        for candidate in _as_list(posting.get(key)):
            if isinstance(candidate, str):
                url = _http_url(candidate, page_url)
                if url:
                    break
        if url:
            break
    return ExtractedPosting(
        title=_text(posting.get("title") or posting.get("name")),
        company=_text(posting.get("hiringOrganization")),
        location=location,
        country=codes[0] if len(codes) == 1 else "",
        description=description,
        date_posted=posted,
        valid_through=valid,
        employment_type=_employment(posting.get("employmentType")),
        salary=_salary(posting.get("baseSalary")),
        url=url or page_url,
        remote=remote,
        method="json-ld",
        notes=tuple(notes),
    )


def _strip_site_suffix(title: str, site: str) -> str:
    """``Data Analyst - Acme Careers`` → ``Data Analyst`` when the suffix names the site."""
    parts = re.split(r"\s+[|–—-]\s+", title)
    if len(parts) > 1 and site and site.casefold() in parts[-1].casefold():
        return " - ".join(parts[:-1]).strip()
    return title


def extract_posting(body: str, page_url: str = "") -> ExtractedPosting:
    """The posting on one page: JSON-LD first, readable text as the fallback (R20).

    Raises :class:`NoPostingFound` when the page holds neither a JobPosting nor at least
    :data:`MIN_DESCRIPTION` characters of readable text.
    """
    body = body or ""
    notes: list = []
    if len(body) > MAX_INPUT_CHARS:
        body = body[:MAX_INPUT_CHARS]
        notes.append("The page was very large; only its first part was read.")
    collector = _TextCollector(chrome=True)
    collector.feed(body)
    collector.close()

    postings: list = []
    unreadable = 0
    for block in collector.json_ld:
        data = _load_json(block)
        if data is None:
            unreadable += 1
            continue
        postings.extend(_walk_postings(data))
    if postings:
        chosen, note = _choose(postings, page_url)
        if note:
            notes.append(note)
        extracted = _from_json_ld(chosen, page_url, notes)
        if len(extracted.description) >= MIN_DESCRIPTION:
            return _fill_gaps(extracted, collector)
        notes.append("The page's structured job data had no usable description, so the page text was read instead.")
    elif unreadable:
        notes.append("The page's structured data could not be read, so the page text was read instead.")
    else:
        extracted = None

    fallback = _from_text(collector, page_url, notes)
    if postings:
        # Keep the structured facts and take only the text from the page.
        return ExtractedPosting(**{**asdict(extracted), "description": fallback.description,
                                   "method": "json-ld+text", "notes": tuple(notes)})
    return fallback


def _fill_gaps(extracted: ExtractedPosting, collector: _TextCollector) -> ExtractedPosting:
    """Use page metadata for a title or company the JSON-LD left out."""
    title = extracted.title or _page_title(collector)
    company = extracted.company or _squash(collector.meta.get("og:site_name", ""))
    if title == extracted.title and company == extracted.company:
        return extracted
    return ExtractedPosting(**{**asdict(extracted), "title": title, "company": company,
                               "notes": tuple(extracted.notes)})


def _page_title(collector: _TextCollector) -> str:
    site = _squash(collector.meta.get("og:site_name", ""))
    for candidate in (collector.meta.get("og:title"), collector.h1, "".join(collector.title_parts)):
        text = _squash(html.unescape(candidate or ""))
        if text:
            return _strip_site_suffix(text, site)
    return ""


def _from_text(collector: _TextCollector, page_url: str, notes: list) -> ExtractedPosting:
    chosen = ""
    for kind in ("main", "article"):
        # The largest region of the kind, by its raw size; only that one is tidied.
        for _, raw in collector.region_texts(kind)[:1]:
            chosen = _tidy(raw)
        if chosen:
            break
    if len(chosen) < MIN_DESCRIPTION:
        chosen = _tidy("".join(collector.body))
    if len(chosen) < MIN_DESCRIPTION:
        raise NoPostingFound("The page has no job posting data and too little text to use.")
    notes.append("This page has no structured job data, so its text was read. "
                 "Check the posting text and the details before you use them.")
    return ExtractedPosting(
        title=_page_title(collector),
        company=_squash(html.unescape(collector.meta.get("og:site_name", ""))),
        location="", country="", description=_cap(chosen, notes), date_posted=None,
        valid_through=None, employment_type="", salary="", url=page_url, remote=False,
        method="text", notes=tuple(notes),
    )


def iter_postings(body: str, page_url: str = "") -> Iterable[ExtractedPosting]:
    """Every JobPosting on a page, in document order (for a careers-page listing, WP10).

    Unlike :func:`extract_posting` this never falls back to page text, and a posting
    without a usable description is still returned (a listing often carries none).
    """
    collector = _TextCollector(chrome=True)
    collector.feed((body or "")[:MAX_INPUT_CHARS])
    collector.close()
    for block in collector.json_ld:
        data = _load_json(block)
        if data is None:
            continue
        for posting in _walk_postings(data):
            yield _from_json_ld(posting, page_url, [])
