"""Public starter catalogues of employer boards, by domain and market (R3, R31).

The catalogue is a tracked data file (``catalogues/boards.yaml``) written by the
opt-in live verifier ``tools/verify_catalogue.py``. Every entry is a public
employer board on a supported keyless family, with the date it was checked, the
number of open postings seen and the countries those postings named. A catalogue
is never tied to a candidate: people copy entries into their own private
``job_sources.yaml``.

Markets come from the postings the verifier saw, never from where a company is
headquartered. Domains come from two places: the industry the research assigned
to the employer, and role signals in the posting titles (data and analytics,
marketing analytics), which apply across industries.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Iterable, Optional

import yaml

from jobsearch.config import _IDENTIFIER_FIELDS, parse_source

CATALOGUE_PATH = Path(__file__).with_name("catalogues") / "boards.yaml"

#: Domains, in display order, with the label and a one-line meaning.
DOMAINS = {
    "medtech": ("Medtech", "Medical devices, diagnostics hardware and digital health products"),
    "healthcare": ("Healthcare and hospitals", "Hospitals, clinics, care providers and health services"),
    "life-sciences": ("CRO, pharma and life sciences", "Contract research, pharma, biotech and laboratories"),
    "data-analytics": ("Data and analytics roles", "Employers with open data, BI, analytics or data science roles"),
    "marketing-analytics": ("Marketing analytics roles", "Employers with open marketing analytics, growth or CRM data roles"),
    "software": ("Software and engineering", "Software products, platforms and engineering teams"),
    "finance": ("Finance and insurance", "Banks, fintech, payments, insurance and investment"),
    "consulting": ("Consulting and services", "Consulting, agencies and professional services"),
    "climate-energy": ("Energy and climate", "Renewables, energy, utilities and climate tech"),
    "consumer-retail": ("Consumer and retail", "E-commerce, retail, consumer brands, food and travel"),
    "mobility-industry": ("Mobility and industry", "Automotive, logistics, manufacturing and industrial tech"),
    "public-research": ("Public sector, education and research", "Public bodies, NGOs, universities and research institutes"),
}

#: Markets, in display order.
MARKETS = {
    "de": "Germany",
    "at": "Austria",
    "ch": "Switzerland",
    "ie": "Ireland",
    "nl": "Netherlands",
    "eu": "Rest of the EU",
    "remote-eu": "Remote in Europe",
}

_MARKET_OF_COUNTRY = {"DE": "de", "AT": "at", "CH": "ch", "IE": "ie", "NL": "nl"}
#: EU and EEA countries outside the named markets ("rest of the EU").
EU_COUNTRIES = frozenset({
    "BE", "BG", "CY", "CZ", "DK", "EE", "ES", "FI", "FR", "GR", "HR", "HU", "IT", "LT",
    "LU", "LV", "MT", "PL", "PT", "RO", "SE", "SI", "SK", "IS", "LI", "NO",
})
EUROPE = EU_COUNTRIES | set(_MARKET_OF_COUNTRY) | {"GB", "UK"}

#: Title patterns that mark a role as data and analytics work, in any industry.
DATA_ROLE = re.compile(
    r"\b(data|analytics?|analyst|analytiker|business intelligence|bi developer|bi engineer|"
    r"machine learning|statistic\w*|biostatistic\w*|data scien\w*|datenanaly\w*|"
    r"analytics engineer|power bi|tableau|sql)\b", re.IGNORECASE)
#: Title patterns that mark marketing analytics work.
MARKETING_ROLE = re.compile(
    r"(\b(marketing|growth|crm|campaign|performance|digital marketing|seo|sem|paid media|ecommerce|e-commerce)\b"
    r".{0,40}\b(analy\w*|data|insights?|intelligence|measurement|attribution)\b)|"
    r"(\b(analy\w*|data|insights?)\b.{0,40}\b(marketing|growth|crm|campaigns?)\b)|"
    r"\b(marketing (operations|ops|technology|automation|science)|performance marketing|growth analyst|"
    r"marketing mix|martech)\b", re.IGNORECASE)


def market_of(country: Optional[str]) -> Optional[str]:
    """The catalogue market of an ISO country code, or ``None`` outside Europe's markets."""
    if not country:
        return None
    country = country.upper()
    if country in _MARKET_OF_COUNTRY:
        return _MARKET_OF_COUNTRY[country]
    if country in EU_COUNTRIES:
        return "eu"
    return None


#: Large cities in the catalogue's markets. Used only to tag a board's markets
#: when its postings state a city but no country (Personio, for example). It
#: never changes a posting's own country in a search.
MARKET_CITIES = {
    "DE": ("berlin", "munich", "münchen", "muenchen", "hamburg", "frankfurt", "cologne", "köln", "koeln",
           "düsseldorf", "duesseldorf", "dusseldorf", "stuttgart", "leipzig", "dresden", "hannover", "hanover",
           "nuremberg", "nürnberg", "nuernberg", "bremen", "essen", "dortmund", "bonn", "mannheim", "karlsruhe",
           "heidelberg", "freiburg", "augsburg", "münster", "muenster", "aachen", "kiel", "mainz", "wiesbaden",
           "regensburg", "würzburg", "wuerzburg", "potsdam", "jena", "erlangen", "ulm", "darmstadt", "bochum",
           "bielefeld", "braunschweig", "göttingen", "goettingen", "rostock", "lübeck", "luebeck", "magdeburg",
           "erfurt", "kassel", "tübingen", "tuebingen", "ingolstadt", "osnabrück", "oldenburg", "saarbrücken",
           "chemnitz", "halle", "coburg", "tuttlingen", "biberach", "martinsried", "garching", "planegg"),
    "AT": ("vienna", "wien", "graz", "linz", "salzburg", "innsbruck", "klagenfurt", "st. pölten", "wels",
           "dornbirn", "villach", "leoben"),
    "CH": ("zurich", "zürich", "zuerich", "geneva", "genève", "geneve", "genf", "basel", "bern", "lausanne",
           "lucerne", "luzern", "zug", "winterthur", "st. gallen", "lugano", "baar", "schlieren", "allschwil"),
    "IE": ("dublin", "cork", "galway", "limerick", "waterford", "athlone", "sligo", "kilkenny", "drogheda",
           "dundalk", "letterkenny", "shannon", "ennis", "tralee", "naas", "swords", "carlow", "wexford",
           "maynooth", "castlebar", "ballina", "mullingar", "tullamore", "navan", "wicklow", "bray", "clonmel"),
    "NL": ("amsterdam", "rotterdam", "utrecht", "eindhoven", "the hague", "den haag", "'s-gravenhage",
           "groningen", "leiden", "delft", "nijmegen", "maastricht", "tilburg", "breda", "arnhem", "haarlem",
           "amersfoort", "zwolle", "enschede", "hilversum", "almere", "hoofddorp", "schiphol", "amstelveen",
           "best", "veldhoven", "wageningen"),
    "BE": ("brussels", "bruxelles", "brussel", "antwerp", "antwerpen", "ghent", "gent", "leuven", "liège",
           "mechelen"),
    "FR": ("paris", "lyon", "marseille", "toulouse", "bordeaux", "lille", "nantes", "nice", "montpellier",
           "strasbourg", "grenoble", "rennes"),
    "ES": ("madrid", "barcelona", "valencia", "seville", "sevilla", "malaga", "málaga", "bilbao"),
    "IT": ("milan", "milano", "rome", "roma", "turin", "torino", "bologna", "florence", "firenze", "naples"),
    "PT": ("lisbon", "lisboa", "porto", "braga", "coimbra"),
    "PL": ("warsaw", "warszawa", "krakow", "kraków", "wroclaw", "wrocław", "gdansk", "gdańsk", "poznan",
           "poznań", "lodz", "łódź", "katowice"),
    "CZ": ("prague", "praha", "brno"),
    "SE": ("stockholm", "gothenburg", "göteborg", "malmö", "malmo", "uppsala", "lund", "linköping"),
    "DK": ("copenhagen", "københavn", "kobenhavn", "aarhus", "odense", "aalborg"),
    "FI": ("helsinki", "espoo", "tampere", "oulu", "turku"),
    "NO": ("oslo", "bergen", "trondheim", "stavanger"),
    "EE": ("tallinn", "tartu"),
    "LT": ("vilnius", "kaunas"),
    "LV": ("riga",),
    "GR": ("athens", "thessaloniki"),
    "RO": ("bucharest", "cluj", "cluj-napoca", "iasi", "iași", "timisoara"),
    "HU": ("budapest",),
    "BG": ("sofia",),
    "HR": ("zagreb",),
    "LU": ("luxembourg",),
    "SK": ("bratislava",),
    "SI": ("ljubljana",),
    "GB": ("london", "manchester", "edinburgh", "belfast", "glasgow", "bristol", "cambridge", "oxford",
           "birmingham", "leeds"),
}
_CITY_COUNTRY = {city: code for code, cities in MARKET_CITIES.items() for city in cities}
_WORD = re.compile(r"[^\W\d_][\w.'-]*(?:\s+[^\W\d_][\w.'-]*)?", re.UNICODE)


def countries_in_text(text: str) -> set:
    """Country codes named in a location string, by country name or a listed large city."""
    from models.job import normalise_country

    found = set()
    lowered = (text or "").casefold()
    for piece in re.split(r"[,;/|()\n\-–]+", lowered):
        piece = piece.strip()
        if not piece:
            continue
        code = normalise_country(piece) if len(piece) > 3 else None
        if code:
            found.add(code)
            continue
        if piece in _CITY_COUNTRY:
            found.add(_CITY_COUNTRY[piece])
            continue
        for word in piece.split():
            word = word.strip(".")
            if word in _CITY_COUNTRY:
                found.add(_CITY_COUNTRY[word])
            elif len(word) > 3 and normalise_country(word):
                found.add(normalise_country(word))
    return found


def posting_facts(job) -> list:
    """The minimal facts the verifier keeps per posting: title, countries, remote."""
    from models.job import Remote

    codes = set(job.location_countries or ())
    if job.country.value:
        codes.add(job.country.value.upper())
    if not codes:
        text = " , ".join(str(part) for part in (job.city.value, job.location_raw) if part)
        codes = countries_in_text(text)
    try:
        remote = job.resolved_remote() is Remote.REMOTE
    except (AttributeError, TypeError):  # a malformed field never stops a summary
        remote = False
    return [job.title or "", sorted(codes), remote]


@dataclass(frozen=True)
class BoardSummary:
    """What one live check of a board saw (written to the catalogue)."""

    postings: int
    countries: dict
    markets: tuple
    role_domains: tuple
    remote_europe: int = 0


def summarise_facts(facts: Iterable) -> BoardSummary:
    """Countries, markets and role signals from :func:`posting_facts` rows (deterministic)."""
    countries: dict = {}
    markets: set = set()
    data_roles = marketing_roles = remote_europe = 0
    total = 0
    for title, codes, remote in facts:
        total += 1
        codes = set(codes)
        for code in codes:
            countries[code] = countries.get(code, 0) + 1
            market = market_of(code)
            if market:
                markets.add(market)
        if remote and (not codes or codes & EUROPE):
            remote_europe += 1
            markets.add("remote-eu")
        if DATA_ROLE.search(title):
            data_roles += 1
        if MARKETING_ROLE.search(title):
            marketing_roles += 1
    roles = []
    if data_roles:
        roles.append("data-analytics")
    if marketing_roles:
        roles.append("marketing-analytics")
    ordered_markets = tuple(market for market in MARKETS if market in markets)
    return BoardSummary(total, dict(sorted(countries.items(), key=lambda kv: (-kv[1], kv[0]))),
                        ordered_markets, tuple(roles), remote_europe)


def summarise_postings(jobs: Iterable) -> BoardSummary:
    """:func:`summarise_facts` over normalised postings."""
    return summarise_facts(posting_facts(job) for job in jobs)


@dataclass(frozen=True)
class CatalogueEntry:
    """One verified employer board."""

    id: str
    family: str
    identifier: str
    company: str
    domains: tuple
    markets: tuple
    verified_on: date
    postings: int
    countries: dict = field(default_factory=dict)
    region: Optional[str] = None

    def source_spec(self) -> dict:
        """The fields :func:`jobsearch.config.parse_source` accepts for this board."""
        spec = {"family": self.family, _IDENTIFIER_FIELDS[self.family]: self.identifier,
                "company": self.company}
        if self.region:
            spec["region"] = self.region
        return spec

    def to_source(self):
        return parse_source(self.source_spec())


@dataclass(frozen=True)
class Catalogue:
    entries: tuple
    verified_with: str = ""

    def by_id(self) -> dict:
        return {entry.id: entry for entry in self.entries}

    def browse(self, *, domain: Optional[str] = None, market: Optional[str] = None,
               text: Optional[str] = None) -> tuple:
        """Entries in ``domain`` and ``market`` (either may be omitted), by company name."""
        needle = (text or "").casefold().strip()
        rows = [entry for entry in self.entries
                if (not domain or domain in entry.domains)
                and (not market or market in entry.markets)
                and (not needle or needle in entry.company.casefold() or needle in entry.identifier)]
        return tuple(sorted(rows, key=lambda entry: (entry.company.casefold(), entry.id)))

    def counts(self) -> dict:
        """``{domain: {market: n}}`` over all entries."""
        table = {domain: {market: 0 for market in MARKETS} for domain in DOMAINS}
        for entry in self.entries:
            for domain in entry.domains:
                for market in entry.markets:
                    table[domain][market] += 1
        return table


def _entry(raw: dict) -> CatalogueEntry:
    family = raw["family"]
    if family not in _IDENTIFIER_FIELDS or _IDENTIFIER_FIELDS[family] is None:
        raise ValueError(f"Unsupported catalogue family {family!r}.")
    entry = CatalogueEntry(
        id="", family=family, identifier=str(raw["identifier"]), company=str(raw["company"]),
        domains=tuple(d for d in raw.get("domains", ()) if d in DOMAINS),
        markets=tuple(m for m in raw.get("markets", ()) if m in MARKETS),
        verified_on=raw["verified_on"] if isinstance(raw["verified_on"], date)
        else date.fromisoformat(str(raw["verified_on"])),
        postings=int(raw.get("postings", 0)),
        countries=dict(raw.get("countries") or {}),
        region=raw.get("region"),
    )
    source = entry.to_source()  # the same validation as a hand-added board
    return CatalogueEntry(**{**entry.__dict__, "id": source.source_id})


def load_catalogue(path: Optional[Path] = None) -> Catalogue:
    """Read and validate a catalogue file. A missing file is an empty catalogue."""
    path = Path(path) if path else CATALOGUE_PATH
    if not path.exists():
        return Catalogue(())
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if data.get("version") != 1:
        raise ValueError("Unsupported catalogue version.")
    entries = tuple(_entry(raw) for raw in data.get("entries") or ())
    ids = [entry.id for entry in entries]
    if len(ids) != len(set(ids)):
        raise ValueError("The catalogue names a board twice.")
    return Catalogue(entries, str(data.get("verified_with", "")))


@lru_cache(maxsize=1)
def default_catalogue() -> Catalogue:
    """The tracked catalogue, read once per process."""
    return load_catalogue()


def dump_catalogue(entries: Iterable[CatalogueEntry], *, verified_with: str) -> str:
    """The YAML text of a catalogue, sorted by family and identifier."""
    rows = []
    for entry in sorted(entries, key=lambda e: (e.family, e.region or "", e.identifier)):
        row = {"family": entry.family, "identifier": entry.identifier}
        if entry.region:
            row["region"] = entry.region
        row.update({
            "company": entry.company,
            "domains": list(entry.domains),
            "markets": list(entry.markets),
            "verified_on": entry.verified_on.isoformat(),
            "postings": entry.postings,
            "countries": dict(entry.countries),
        })
        rows.append(row)
    header = ("# Public starter catalogue of employer boards (R3). Not tied to any candidate.\n"
              "# Written by tools/verify_catalogue.py from live checks; do not edit by hand.\n")
    body = yaml.safe_dump({"version": 1, "verified_with": verified_with, "entries": rows},
                          sort_keys=False, allow_unicode=True, width=120)
    return header + body
