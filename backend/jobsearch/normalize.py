"""The normalisation seam: annotate a fetched job before matching (R8, R10).

WP3 owns these signatures. WP4 may improve the bodies (country inference from
localities and postal rules, a better language detector) without changing them.
Every helper is deterministic and versioned, and weak evidence stays unknown.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import Optional

from models.job import FieldSource, Job, JobField
from models.profile import canonical_language

#: Bump when detection or extraction rules change meaning.
LANGUAGE_DETECTOR_VERSION = 1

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


def infer_country(job: Job, entry=None) -> Job:
    """Fill an absent country from a reviewed single-country board hint (R8).

    The result is ``INFERRED`` and never overrides a stated country. WP4 adds
    locality and postal-code rules here.
    """
    hint = getattr(entry, "country_hint", None)
    if hint and job.country.source is FieldSource.ABSENT:
        return replace(job, country=JobField.inferred(hint, note="board country hint"))
    return job


# --- posting language ---------------------------------------------------------------------

_EN_WORDS = frozenset(
    "the and you with for our we are to of will your is be as on this that have "
    "team experience skills about who what".split())
_DE_WORDS = frozenset(
    "und der die das mit für wir sie ist zu von den im auf ein eine des bei nicht "
    "du dich dein ihr unser unsere deine ihre erfahrung kenntnisse aufgaben".split())
_WORD_RE = re.compile(r"[a-zäöüß]+")


def detect_posting_language(text: str) -> str:
    """``"en"``, ``"de"``, ``"mixed"``, ``"other"`` or ``"unknown"`` (R10)."""
    words = _WORD_RE.findall((text or "").casefold())
    english = sum(word in _EN_WORDS for word in words)
    german = sum(word in _DE_WORDS for word in words)
    marked = english + german
    if marked < 6:
        return "other" if len(words) >= 60 else "unknown"
    if marked < len(words) * 0.08 and len(words) >= 60:
        return "other"
    share = english / marked
    if share >= 0.8:
        return "en"
    if share <= 0.2:
        return "de"
    return "mixed"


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
                          + r")(?:[- ]speaking)?\b", re.IGNORECASE)
#: A language word followed by these is a market, not a language requirement.
_NOT_A_LANGUAGE_RE = re.compile(
    r"^\s*(?:market|markets|company|companies|office|offices|subsidiary|customers|"
    r"clients|law|healthcare|health|system|systems|standards?|regulations?|"
    r"[- ]?speaking (?:market|countries|region))\b", re.IGNORECASE)
_CEFR_RE = re.compile(r"\b([ABC][12])\b")
#: Qualified wording mapped to a CEFR level. Unlisted phrasing stays unknown.
_LEVEL_WORDS = (
    (re.compile(r"\b(native|mother tongue|muttersprach\w*)\b", re.I), "C2"),
    (re.compile(r"\b(fluent|fluency|fließend\w*|fliessend\w*|verhandlungssicher\w*|"
                r"business[- ]fluent|proficient|excellent|exzellente?n?|"
                r"sehr gute?n?|very good)\b", re.I), "C1"),
    (re.compile(r"\b(good|gute?n?|solid|solide?n?|conversational)\b", re.I), "B2"),
    (re.compile(r"\b(basic|grundkenntnisse|grundlegende?n?)\b", re.I), "A2"),
)
_PREFERRED_RE = re.compile(
    r"\b(nice to have|a plus|is a plus|plus|preferred|preferably|advantage|advantageous|"
    r"bonus|ideally|desirable|von vorteil|wünschenswert|idealerweise|gerne)\b", re.I)
_REQUIRED_RE = re.compile(
    r"\b(required|requirement|must|mandatory|essential|need|needed|erforderlich|"
    r"vorausgesetzt|zwingend|setzen voraus|bringst|bringen sie|verfügst|"
    r"verfügen|you have|you bring|you speak|du sprichst|sie sprechen)\b", re.I)
_CLAUSE_SPLIT_RE = re.compile(r"(?:[\n\r•·;]|(?<=[.!?])\s+)")


def extract_language_requirements(text: str) -> tuple:
    """Required or preferred languages with their stated level (R10, R12).

    A clause naming a language becomes a requirement only when it also carries a
    level (CEFR or qualified wording) or requirement/preference wording. A bare
    mention stays a mention.
    """
    found: dict = {}
    for clause in _CLAUSE_SPLIT_RE.split(text or ""):
        clause = clause.strip()
        if not clause or len(clause) > 400:
            continue
        languages = []
        for match in _LANGUAGE_RE.finditer(clause):
            if _NOT_A_LANGUAGE_RE.match(clause[match.end():]):
                continue
            languages.append(_LANGUAGE_WORDS[match.group(1).casefold()])
        if not languages:
            continue
        level = None
        explicit = _CEFR_RE.findall(clause)
        if len(set(explicit)) == 1:
            level = explicit[0]
        elif not explicit:
            for pattern, mapped in _LEVEL_WORDS:
                if pattern.search(clause):
                    level = mapped
                    break
        if _PREFERRED_RE.search(clause):
            strength = "preferred"
        elif level or _REQUIRED_RE.search(clause):
            strength = "required"
        else:
            continue
        for language in languages:
            current = found.get(language)
            candidate = LanguageRequirement(language, level, strength, clause[:200])
            if current is None or (current.strength == "preferred" and strength == "required"):
                found[language] = candidate
    return tuple(found[language] for language in sorted(found))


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
