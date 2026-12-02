"""The normalisation seam: annotate a fetched job before matching (R8, R10).

WP3 owns these signatures. WP4 may improve the bodies (country inference from
localities and postal rules, a better language detector) without changing them.
Every helper is deterministic and versioned, and weak evidence stays unknown.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, replace
from typing import Optional

from models.job import FieldSource, Job, JobField
from models.profile import canonical_language

#: Bump when detection or extraction rules change meaning.
LANGUAGE_DETECTOR_VERSION = 2

CEFR_ORDER = ("A1", "A2", "B1", "B2", "C1", "C2")


@dataclass(frozen=True)
class LanguageRequirement:
    """A language the posting asks for, with the words that said so (R10, R12)."""

    language: str
    #: A CEFR level when stated or implied by qualified wording, else ``None``.
    level: Optional[str]
    #: ``"required"`` or ``"preferred"``.
    strength: str
    evidence: str


@dataclass(frozen=True)
class Annotations:
    """What the seam adds to a :class:`models.job.Job`."""

    posting_language: str = "unknown"
    requirements: tuple = ()


_LOCALITIES = (
    ("DE", ("munich", "münchen", "muenchen"), ("bavaria", "bayern", "de-by")),
    ("DE", ("berlin",), ("de-be",)),
    ("DE", ("hamburg",), ("de-hh", "hh")),
    ("DE", ("frankfurt", "frankfurt am main"), ("hesse", "hessen", "de-he")),
    ("DE", ("frankfurt", "frankfurt an der oder", "frankfurt (oder)"), ("brandenburg", "de-bb")),
    ("DE", ("cologne", "köln", "koeln", "düsseldorf", "duesseldorf", "dusseldorf", "bonn"),
     ("north rhine-westphalia", "nordrhein-westfalen", "nrw", "de-nw")),
    ("DE", ("stuttgart", "heidelberg", "mannheim", "freiburg", "karlsruhe"),
     ("baden-württemberg", "baden-wuerttemberg", "baden-wurttemberg", "de-bw")),
    ("DE", ("leipzig", "dresden"), ("saxony", "sachsen", "de-sn")),
    ("AT", ("vienna", "wien"), ("at-9",)),
    ("AT", ("graz",), ("styria", "steiermark", "at-6")),
    ("AT", ("linz",), ("upper austria", "oberösterreich", "at-4")),
    ("AT", ("salzburg",), ("at-5",)),
    ("AT", ("innsbruck",), ("tyrol", "tirol", "at-7")),
    ("CH", ("zurich", "zürich", "zuerich", "winterthur"), ("canton zurich", "kanton zürich", "ch-zh")),
    ("CH", ("basel", "bâle"), ("basel-stadt", "ch-bs")),
    ("CH", ("geneva", "genève", "genf"), ("canton of geneva", "canton de genève", "ch-ge")),
    ("CH", ("lausanne",), ("vaud", "ch-vd")),
    ("IE", ("dublin", "baile átha cliath"), ("county dublin", "co. dublin", "leinster", "ie-d")),
    ("IE", ("cork", "corcaigh"), ("county cork", "co. cork", "munster", "ie-co")),
    ("IE", ("galway", "gaillimh"), ("county galway", "co. galway", "connacht", "ie-g")),
    ("IE", ("limerick", "luimneach"), ("county limerick", "co. limerick", "munster", "ie-lk")),
    ("IE", ("waterford",), ("county waterford", "co. waterford", "munster", "ie-wd")),
)
_LOCALITY_COUNTRIES = {(city, region): country
                       for country, cities, regions in _LOCALITIES for city in cities for region in regions}
_COUNTRY_POSTAL = (
    ("DE", re.compile(r"(?:de|d)-[0-9]{5}(?![\w-])")),
    ("AT", re.compile(r"(?:at|a)-[0-9]{4}(?![\w-])")),
    ("CH", re.compile(r"ch-[0-9]{4}(?![\w-])")),
    ("IE", re.compile(r"(?:ie-)?(?:[ac-fhknprtv-y][0-9]{2}|d6w) ?[0-9ac-fhknprtv-y]{4}(?![\w-])")),
)
_LOCATION_SPLIT = re.compile(r"\s*,\s*|\s+[–—-]\s+")
_MULTI_LOCATION = re.compile(r"[/;|\n]|\b(?:and|or|und|oder|worldwide|anywhere|global|emea|dach)\b")


def _location_text(value: Optional[str]) -> str:
    return " ".join(unicodedata.normalize("NFC", value or "").casefold().split())


def infer_country(job: Job, entry=None) -> Job:
    """Fill an absent country using corroborated locality or distinctive postal evidence.

    The source schema does not attest that a board serves a single country, so
    a tenant, server region or configured hint does not establish work location.
    """
    if job.country.source is not FieldSource.ABSENT or job.location_countries:
        return job
    raw = job.location_raw or ""
    if _MULTI_LOCATION.search(raw.casefold().replace("frankfurt an der oder", "frankfurt")):
        return job

    parts = _LOCATION_SPLIT.split(_location_text(raw))
    city_parts = _LOCATION_SPLIT.split(_location_text(job.city.value))
    city = city_parts[0] or parts[0]
    locality_pairs = [
        (city, _location_text(job.region.value)),
        *((city, region) for region in city_parts[1:]),
        *((parts[0], region) for region in parts[1:]),
    ]
    evidence = {country: f"locality and region: {locality}, {region}" for locality, region
                in locality_pairs if (country := _LOCALITY_COUNTRIES.get((locality, region)))}
    postal_fields = [_location_text(job.postal_code.value), *parts]
    for candidate in postal_fields:
        for country, pattern in _COUNTRY_POSTAL:
            if match := pattern.match(candidate):
                evidence.setdefault(country, f"country-specific postal format: {match.group().upper()}")

    if len(evidence) == 1:
        country, note = next(iter(evidence.items()))
        return replace(job, country=JobField.inferred(country, note=note))
    return job


# --- posting language ---------------------------------------------------------------------

_LANGUAGE_MARKERS = {
    name: frozenset(markers.split()) for name, markers in {
        "en": "the and you with for our we are to of will your is be as this that have "
              "experience skills about who what looking join work working responsibilities",
        "de": "und der die das mit für wir sie ist zu von den im auf ein eine des bei nicht "
              "du dich dein ihr unser unsere deine ihre erfahrung kenntnisse aufgaben suchen",
        "fr": "les des vous avec pour nous sont sur votre notre cette aux dans une "
              "recherche poste équipe expérience compétences missions participez",
        "es": "los las usted para nosotros nuestro nuestra será con del una "
              "buscamos equipo puesto experiencia habilidades requisitos responsabilidades",
        "it": "gli della delle degli alla nostro nostra sono nella questo questa "
              "cerchiamo ruolo competenze esperienza lavorare responsabilità",
        "nl": "het voor wij jouw onze zijn naar deze een bent "
              "ervaring vaardigheden werken zoeken verantwoordelijk",
        "pt": "você vocês para nossa nossas nosso nossos dos das são uma "
              "equipe experiência competências procuramos responsabilidades",
    }.items()
}
_WORD_RE = re.compile(r"[^\W\d_]+")
_OTHER_SCRIPT_NAMES = frozenset({
    "ARABIC", "BENGALI", "CJK", "CYRILLIC", "DEVANAGARI", "GREEK", "HANGUL",
    "HEBREW", "HIRAGANA", "KATAKANA", "TAMIL", "THAI",
})


def detect_posting_language(text: str) -> str:
    """``"en"``, ``"de"``, ``"mixed"``, ``"other"`` or ``"unknown"`` (R10)."""
    normalized = unicodedata.normalize("NFC", text or "").casefold()
    words = _WORD_RE.findall(normalized)
    vocabulary = set(words)
    scores = {}
    for language, markers in _LANGUAGE_MARKERS.items():
        if len(vocabulary & markers) >= 4:
            hits = sum(word in markers for word in words)
            if hits >= 5 and hits * 20 >= len(words):
                scores[language] = hits
    script_letters = sum(
        unicodedata.name(char, "").partition(" ")[0] in _OTHER_SCRIPT_NAMES
        for char in normalized if char.isalpha() and not char.isascii()
    )
    if script_letters >= 15:
        scores["script"] = script_letters // 4
    if not scores:
        return "unknown"
    peak = max(scores.values())
    supported = [language for language, hits in scores.items() if hits * 4 >= peak]
    if len(supported) > 1:
        return "mixed"
    return supported[0] if supported[0] in {"en", "de"} else "other"


# --- language requirements ------------------------------------------------------------------

_LANGUAGE_WORDS = {
    "german": "German", "deutsch": "German", "deutschkenntnisse": "German",
    "english": "English", "englisch": "English", "englischkenntnisse": "English",
    "french": "French", "französisch": "French", "französischkenntnisse": "French",
    "spanish": "Spanish", "spanisch": "Spanish",
    "italian": "Italian", "italienisch": "Italian",
    "dutch": "Dutch", "niederländisch": "Dutch",
}
_LANGUAGE_RE = re.compile(r"\b(" + "|".join(sorted(_LANGUAGE_WORDS, key=len, reverse=True))
                          + r")\b", re.IGNORECASE)
#: A language word followed by these is a market, not a language requirement.
_NOT_A_LANGUAGE_RE = re.compile(
    r"^\s*(?:market|markets|company|companies|office|offices|subsidiary|customers|"
    r"clients|law|healthcare|health|system|systems|standards?|regulations?|data|"
    r"projects?|partners?|suppliers?|regions?|"
    r"markt|märkte|kund\w*|unternehmen|gesellschaft|niederlassung|"
    r"[- ]?speaking (?:market|countries|region|team|office|clients|staff))\b", re.IGNORECASE)
_CEFR_BEFORE = re.compile(r"\b([abc][12])(?:[- ](?:level|niveau))?\s*$", re.I)
_CEFR_AFTER = re.compile(r"^\s*(?:[:,(]\s*)?(?:(?:at |minimum |mindestens |niveau |CEFR )+)?([abc][12])\b", re.I)
_CEFR_RANGE = re.compile(r"\b[abc][12]\s*(?:[-–—/]|\b(?:or|oder|to|bis)\b)\s*[abc][12]\b", re.I)
#: Qualified wording mapped to a CEFR level. Unlisted phrasing stays unknown.
_LEVEL_WORDS = (
    (re.compile(r"\b(native|mother tongue|muttersprach\w*)\b", re.I), "C2"),
    (re.compile(r"\b(fluent|fluency|fließend\w*|fliessend\w*|verhandlungssicher\w*|"
                r"business[- ]fluent|"
                r"sehr gute?n?|very good)\b", re.I), "C1"),
    (re.compile(r"\b(good|gute?n?)\b", re.I), "B2"),
    (re.compile(r"\b(basic|grundkenntnisse|grundlegende?n?)\b", re.I), "A2"),
)
_PREFERRED_RE = re.compile(
    r"\b(nice to have|a plus|is a plus|plus|preferred|preferably|advantage|advantageous|"
    r"bonus|ideally|desirable|von vorteil|wünschenswert|idealerweise|gerne)\b", re.I)
_REQUIRED_RE = re.compile(
    r"\b(required|requirement|must|mandatory|essential|need|needed|erforderlich|"
    r"vorausgesetzt|zwingend|setzen(?: wir)? voraus|bringst|bringen sie|verfügst|"
    r"verfügen|you have|you bring|you speak|du sprichst|sie sprechen)\b", re.I)
_CLAUSE_SPLIT_RE = re.compile(
    r"(?:[\n\r•·;]|(?<=[.!?])\s+|\s+\b(?:but|however|whereas|jedoch|aber|während)\b\s+)", re.I)
_JOIN = re.compile(r"\s*(?:,|\b(?:and|und)\b)\s*", re.I)
_ALTERNATIVE = re.compile(r"/|\b(?:or|oder)\b", re.I)
_NEGATION = re.compile(
    r"\b(?:not (?:necessary|required|mandatory|essential|needed|fluent|proficient|native)|"
    r"not (?:need(?:ed)?|require)|no .{0,30} (?:required|needed|necessary)|"
    r"nicht (?:nötig|erforderlich|vorausgesetzt|zwingend|fließend)|"
    r"kein(?:e|en)? .{0,30} (?:nötig|erforderlich))\b",
    re.I,
)
_TRAINING = re.compile(
    r"\b(?:language (?:training|course)|training (?:provided|available|offered)|"
    r"studying|working toward|target level|exam prep|sprachkurs\w*|prüfungsvorbereitung|"
    r"auf dem weg)\b", re.I,
)
_QUALIFIER_TAIL = re.compile(
    r"^(?:\s*[-:/]?\s*(?:in|of|level|kenntnisse|skills|written|spoken|oral|verbal|"
    r"and|und|schriftlich\w*|mündlich\w*)\b)*\s*[-:]?\s*$", re.I,
)
_QUALIFIER_HEAD = re.compile(r"^(?:\s*[-:]?\s*(?:at|a|an|in|is|auf|dem|level|kenntnisse|skills)\b)*\s*[-:(]?\s*$", re.I)


def _names(clause: str) -> list:
    return [match for match in _LANGUAGE_RE.finditer(clause)
            if not _NOT_A_LANGUAGE_RE.match(clause[match.end():])]


def _has_stance(text: str) -> bool:
    return bool(_REQUIRED_RE.search(text) or _PREFERRED_RE.search(text))


def _clauses(text: str):
    """Split joined clauses only when each side has its own language and requirement."""
    for sentence in _CLAUSE_SPLIT_RE.split(text or ""):
        if len(sentence) > 400:
            continue
        if _ALTERNATIVE.search(sentence):
            names = _names(sentence)
            if any(_ALTERNATIVE.search(sentence[left.end():right.start()])
                   for left, right in zip(names, names[1:])):
                # The matcher requires every listed language. Alternatives
                # cannot be represented as independent hard requirements.
                continue
        start = 0
        for join in _JOIN.finditer(sentence):
            left = sentence[start:join.start()]
            right = sentence[join.end():]
            if _has_stance(left) and _has_stance(right) and _names(left) and _names(right):
                yield left.strip()
                start = join.end()
        yield sentence[start:].strip()


def _before_qualified_level(text: str) -> Optional[str]:
    for pattern, level in _LEVEL_WORDS:
        if any(_QUALIFIER_TAIL.fullmatch(text[match.end():]) for match in pattern.finditer(text)):
            return level
    return None


def _before_level(text: str) -> Optional[str]:
    if match := _CEFR_BEFORE.search(text):
        return match[1].upper()
    return _before_qualified_level(text)


def _after_level(text: str) -> Optional[str]:
    if match := _CEFR_AFTER.match(text):
        return match[1].upper()
    for pattern, level in _LEVEL_WORDS:
        if any(_QUALIFIER_HEAD.fullmatch(text[:match.start()]) for match in pattern.finditer(text)):
            return level
    return None


def extract_language_requirements(text: str) -> tuple:
    """Required or preferred languages with their stated level (R10, R12).

    A clause naming a language becomes a requirement only when it also carries a
    level (CEFR or qualified wording) or requirement/preference wording. A bare
    mention stays a mention.
    """
    found: dict[str, list[LanguageRequirement]] = {}
    for clause in _clauses(text):
        if not clause or _NEGATION.search(clause) or _TRAINING.search(clause):
            continue
        names = _names(clause)
        if not names:
            continue
        shared_qualifier = _before_qualified_level(clause[:names[0].start()])
        preferred = bool(_PREFERRED_RE.search(clause))
        stated = _has_stance(clause)
        for index, name in enumerate(names):
            left = clause[names[index - 1].end() if index else 0:name.start()]
            right = clause[name.end():names[index + 1].start() if index + 1 < len(names) else None]
            is_range = (_CEFR_AFTER.match(right) and _CEFR_RANGE.search(right)) or (
                _CEFR_BEFORE.search(left) and _CEFR_RANGE.search(left)
            )
            level = None if is_range else _after_level(right) or _before_level(left) or shared_qualifier
            if not (stated or level):
                continue
            language = _LANGUAGE_WORDS[name.group(1).casefold()]
            finding = LanguageRequirement(language, level, "preferred" if preferred else "required", clause)
            found.setdefault(language, []).append(finding)

    requirements = []
    for language in sorted(found):
        candidates = found[language]
        relevant = [item for item in candidates if item.strength == "required"] or candidates
        levels = {item.level for item in relevant if item.level is not None}
        if len(levels) == 1:
            requirements.append(next(item for item in relevant if item.level is not None))
        else:
            requirements.append(replace(relevant[0], level=None))
    return tuple(requirements)


def annotate(job: Job, entry=None) -> tuple:
    """Return ``(job, annotations)`` for one fetched job. The seam's entry point."""
    job = infer_country(job, entry)
    text = f"{job.title}\n{job.description}"
    return job, Annotations(
        posting_language=detect_posting_language(text),
        requirements=extract_language_requirements(job.description),
    )


def canonical(name: str) -> str:
    return canonical_language(name)
