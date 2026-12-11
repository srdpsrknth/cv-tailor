"""Per-profile target domains and markets, suggestions and the coverage report (R31).

Each candidate has their own ``job_targets.yaml`` next to ``job_sources.yaml``.
There is no global default: a profile without the file has no targets, and the
Jobs screen offers :func:`suggest_targets`, derived deterministically from that
profile, for the candidate to confirm or edit. Nothing is saved until they do.

The coverage report counts the candidate's usable boards per chosen domain and
market, using the public catalogue's classification of each board, and names
the gaps with how many catalogue boards could fill them.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable, Optional

from pydantic import BaseModel, ConfigDict, ValidationError, field_validator

from jobsearch import catalogue as catalogue_module
from jobsearch.catalogue import DOMAINS, MARKETS, Catalogue, market_of, countries_in_text
from jobsearch.storage import profile_document_path, read_yaml, save_yaml

TARGETS_FILENAME = "job_targets.yaml"


class JobTargets(BaseModel):
    """A candidate's confirmed domains and markets."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    version: int = 1
    domains: tuple = ()
    markets: tuple = ()

    @field_validator("version")
    @classmethod
    def _version(cls, value: int) -> int:
        if value != 1:
            raise ValueError("Unsupported job targets version.")
        return value

    @field_validator("domains", mode="before")
    @classmethod
    def _domains(cls, value):
        return _known(value, DOMAINS, "domain")

    @field_validator("markets", mode="before")
    @classmethod
    def _markets(cls, value):
        return _known(value, MARKETS, "market")


def _known(value, allowed: dict, kind: str) -> tuple:
    items = list(value or ())
    if any(not isinstance(item, str) or item not in allowed for item in items):
        raise ValueError(f"Unknown {kind}.")
    return tuple(name for name in allowed if name in items)


@dataclass(frozen=True)
class TargetsSnapshot:
    targets: Optional[JobTargets]  # None until the candidate confirms
    revision: Optional[str]
    #: The saved file could not be read. ``revision`` is then the bytes' revision, so the
    #: next save replaces the file (keeping the old one as a backup).
    invalid: bool = False


def load_targets(profile_id: str, *, store=None) -> TargetsSnapshot:
    """The confirmed targets. An unreadable file is reported, not raised, so it can be replaced."""
    from jobsearch.storage import _current_bytes, _revision

    path = profile_document_path(profile_id, TARGETS_FILENAME, store=store)
    try:
        data, revision = read_yaml(path)
    except ValueError:
        return TargetsSnapshot(None, _revision(_current_bytes(path)), invalid=True)
    if revision is None:
        return TargetsSnapshot(None, None)
    try:
        return TargetsSnapshot(JobTargets.model_validate(data if isinstance(data, dict) else {}), revision)
    except ValidationError:
        return TargetsSnapshot(None, revision, invalid=True)


def save_targets(profile_id: str, domains: Iterable[str], markets: Iterable[str], *,
                 expected_revision: Optional[str], store=None) -> TargetsSnapshot:
    try:
        targets = JobTargets(domains=tuple(domains), markets=tuple(markets))
    except ValidationError:
        raise ValueError("Choose domains and markets from the offered lists.") from None
    if not targets.domains or not targets.markets:
        raise ValueError("Choose at least one domain and one market.")
    path = profile_document_path(profile_id, TARGETS_FILENAME, store=store)
    revision, _ = save_yaml(path, targets.model_dump(mode="json"), expected_revision=expected_revision)
    return TargetsSnapshot(targets, revision)


# --- suggestions -------------------------------------------------------------------------------

#: Words in a profile that point to a domain. Matched as whole words, case-folded.
DOMAIN_WORDS = {
    "medtech": ("medtech", "medical device", "medical devices", "medizintechnik", "mdr", "iso 13485",
                "iec 62304", "digital health", "diagnostics", "imaging", "regulatory affairs", "samd",
                "biomedical", "implant", "surgical", "fda 510"),
    "healthcare": ("hospital", "hospitals", "clinic", "clinical", "patient", "patients", "healthcare",
                   "health care", "nursing", "nurse", "physician", "klinik", "krankenhaus", "care home",
                   "public health", "epidemiology", "hse"),
    "life-sciences": ("cro", "pharma", "pharmaceutical", "biotech", "biotechnology", "life sciences",
                      "clinical trial", "clinical trials", "clinical research", "clinical data", "gcp",
                      "cdisc", "sdtm", "biostatistics", "pharmacovigilance", "laboratory", "assay",
                      "genomics", "bioinformatics", "drug development", "molecular"),
    "data-analytics": ("data analyst", "data analytics", "analytics", "analyst", "data science",
                       "data scientist", "business intelligence", "bi", "sql", "power bi", "tableau",
                       "looker", "dbt", "analytics engineer", "data engineer", "machine learning",
                       "statistics", "python", "dashboards", "reporting", "etl", "data warehouse"),
    "marketing-analytics": ("marketing analytics", "marketing analyst", "performance marketing", "crm",
                            "google analytics", "ga4", "attribution", "campaign", "campaigns", "seo",
                            "sem", "marketing mix", "a/b testing", "growth marketing", "customer insights",
                            "martech", "adobe analytics"),
    "software": ("software engineer", "developer", "backend", "frontend", "full stack", "devops",
                 "kubernetes", "java", "typescript", "golang", "software development", "cloud"),
    "finance": ("finance", "fintech", "bank", "banking", "insurance", "payments", "accounting", "audit",
                "risk", "investment", "controlling", "treasury"),
    "consulting": ("consulting", "consultant", "advisory", "agency", "beratung"),
    "climate-energy": ("energy", "renewable", "renewables", "solar", "wind", "climate", "sustainability",
                       "utilities", "battery", "grid"),
    "consumer-retail": ("e-commerce", "ecommerce", "retail", "consumer", "fmcg", "marketplace", "travel"),
    "mobility-industry": ("automotive", "logistics", "manufacturing", "supply chain", "mobility",
                          "industrial", "robotics", "aerospace"),
    "public-research": ("university", "research institute", "public sector", "ngo", "government",
                        "academic", "phd", "postdoc", "research associate"),
}

_DOMAIN_PATTERNS = {
    domain: re.compile(r"(?<![\w])(" + "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True))
                       + r")(?![\w])", re.IGNORECASE)
    for domain, words in DOMAIN_WORDS.items()
}

#: How many domains are pre-selected at most; the rest stay offered.
SUGGESTED_DOMAINS = 4


@dataclass(frozen=True)
class Suggestion:
    value: str
    selected: bool
    evidence: tuple = ()


@dataclass(frozen=True)
class TargetSuggestions:
    domains: tuple
    markets: tuple
    titles: tuple = field(default_factory=tuple)


def _profile_texts(profile) -> list:
    """(weight, label, text) triples the suggestion reads. Recent roles weigh more."""
    texts = []
    for index, role in enumerate(getattr(profile, "experience", None) or ()):
        weight = 3 if index < 2 else 1
        texts.append((weight + 1, f"Role: {role.role}", role.role))
        texts.append((weight, f"Employer: {role.company}", role.company))
        for bullet in role.bullets or ():
            texts.append((weight, f"Role: {role.role}", bullet))
        texts.append((weight, f"Role: {role.role}", " ".join(role.technologies or ())))
    for group, values in (getattr(profile, "skills", None) or {}).items():
        texts.append((2, f"Skills: {group}", f"{group} " + " ".join(values)))
    for line in getattr(profile, "summary_base", None) or ():
        texts.append((2, "Summary", line))
    for degree in getattr(profile, "education", None) or ():
        texts.append((1, f"Education: {degree.degree}", degree.degree))
    tagline = getattr(getattr(profile, "identity", None), "tagline", None)
    if tagline:
        texts.append((3, "Tagline", tagline))
    return texts


def suggest_domains(profile) -> tuple:
    scores: dict = {}
    evidence: dict = {}
    for weight, label, text in _profile_texts(profile):
        if not text:
            continue
        for domain, pattern in _DOMAIN_PATTERNS.items():
            hits = {match.group(1).casefold() for match in pattern.finditer(text)}
            if hits:
                scores[domain] = scores.get(domain, 0) + weight * len(hits)
                evidence.setdefault(domain, [])
                if label not in evidence[domain] and len(evidence[domain]) < 3:
                    evidence[domain].append(label)
    ranked = sorted(scores, key=lambda d: (-scores[d], list(DOMAINS).index(d)))
    chosen = set(ranked[:SUGGESTED_DOMAINS])
    return tuple(Suggestion(domain, domain in chosen, tuple(evidence.get(domain, ())))
                 for domain in DOMAINS)


def suggest_markets(profile) -> tuple:
    evidence: dict = {}

    def add(code: Optional[str], label: str) -> None:
        market = market_of(code) if code else None
        if market:
            evidence.setdefault(market, [])
            if label not in evidence[market]:
                evidence[market].append(label)

    rules = getattr(profile, "rules", None)
    if rules:
        for code in rules.home_countries or ():
            add(code, "Home country")
        for code in rules.local_permit_countries or ():
            add(code, "Country with a local permit route")
        for code in (rules.country_overrides or {}):
            add(code, "Country rule in the profile")
    defaults = getattr(profile, "job_search", None)
    if defaults and defaults.country:
        add(defaults.country, "Default search country")
    identity = getattr(profile, "identity", None)
    if identity and identity.location:
        for code in countries_in_text(identity.location):
            add(code, "Your location")
    for role in (getattr(profile, "experience", None) or ())[:2]:
        for code in countries_in_text(role.location or ""):
            add(code, "Recent role location")
    if defaults and defaults.remote_only:
        evidence.setdefault("remote-eu", []).append("Remote-only default")
    return tuple(Suggestion(market, market in evidence, tuple(evidence.get(market, ())))
                 for market in MARKETS)


def suggest_targets(profile) -> TargetSuggestions:
    """Deterministic suggestions from one profile. No model call; never saved by itself."""
    titles = tuple(dict.fromkeys(role.role for role in (getattr(profile, "experience", None) or ())[:3]
                                 if role.role))
    return TargetSuggestions(suggest_domains(profile), suggest_markets(profile), titles)


# --- coverage ----------------------------------------------------------------------------------

@dataclass(frozen=True)
class CoverageCell:
    domain: str
    market: str
    boards: tuple          # source ids of the candidate's usable boards that cover the cell
    aggregators: tuple     # keyed aggregators searching the market (shown apart; never "covered")
    catalogue_available: int  # catalogue boards for the cell not yet in the list

    @property
    def covered(self) -> bool:
        """Only employer boards cover a cell. An aggregator's snippets for the whole market
        would hide every gap R31 exists to name, so it is reported beside the cell."""
        return bool(self.boards)


@dataclass(frozen=True)
class CoverageReport:
    domains: tuple
    markets: tuple
    cells: tuple
    unclassified: tuple  # usable boards the catalogue does not describe

    @property
    def gaps(self) -> tuple:
        return tuple(cell for cell in self.cells if not cell.covered)


def coverage_report(targets: JobTargets, sources: Iterable, *, catalogue: Optional[Catalogue] = None,
                    usable=None) -> CoverageReport:
    """Usable boards per chosen domain and market, from the catalogue's classification.

    ``usable(entry) -> bool`` says whether a board can be read now (enabled, family
    active, key present). Boards the catalogue does not describe count only through
    their country hint, and are listed so the candidate can see them.
    """
    catalogue = catalogue or catalogue_module.default_catalogue()
    known = catalogue.by_id()
    usable = usable or (lambda entry: entry.enabled)
    active = [entry for entry in sources if usable(entry)]
    in_list = {entry.source_id for entry in sources}
    aggregators = {}
    classified = {}
    unclassified = []
    for entry in active:
        markets = _aggregator_markets(entry)
        if markets is not None:
            for market in markets:
                aggregators.setdefault(market, []).append(entry.source_id)
            continue
        listed = known.get(entry.source_id)
        if listed:
            classified[entry.source_id] = (set(listed.domains), set(listed.markets))
        else:
            unclassified.append(entry.source_id)
    cells = []
    for domain in targets.domains:
        for market in targets.markets:
            boards = tuple(source_id for source_id, (domains, markets) in classified.items()
                           if domain in domains and market in markets)
            available = sum(1 for entry in catalogue.browse(domain=domain, market=market)
                            if entry.id not in in_list)
            cells.append(CoverageCell(domain, market, boards, tuple(aggregators.get(market, ())), available))
    return CoverageReport(targets.domains, targets.markets, tuple(cells), tuple(unclassified))


def _aggregator_markets(entry) -> Optional[tuple]:
    """The markets a keyed aggregator board searches, or ``None`` for an employer board."""
    country = getattr(entry, "country", None)
    if entry.family in {"jooble"} and country:
        market = market_of(country.upper())
        return (market,) if market else ()
    return None
