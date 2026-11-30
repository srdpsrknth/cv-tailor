"""Eligibility, languages, sponsorship stance and seniority (R11, R12, R14).

Fixes D3 (home countries used as the only eligibility filter), D5 (language level
ignored, Deutsch ≠ German), D7 (hard-coded seniority, "lead" over-matching) and
D14 (the blocker that fired on "we offer sponsorship").

Eligibility is three-valued and never part of the score:

* ``ELIGIBLE``: work authorisation and the posting's explicit constraints are met.
* ``UNCERTAIN`` ("check"): a country needing employer support or its own permit,
  an unknown location, or a language level that cannot be compared.
* ``INELIGIBLE``: a confirmed incompatibility, such as an explicit refusal of
  sponsorship where support is needed, or a confirmed level below the stated one.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

from jobsearch.normalize import CEFR_ORDER, Annotations
from models.job import Job, normalise_country
from models.profile import canonical_language


class Eligibility(str, Enum):
    ELIGIBLE = "eligible"
    UNCERTAIN = "uncertain"
    INELIGIBLE = "ineligible"

    @property
    def label(self) -> str:
        return {"eligible": "eligible", "uncertain": "check",
                "ineligible": "ineligible"}[self.value]


#: Finding codes, in the order a primary reason is chosen.
INELIGIBLE_CODES = ("sponsorship_refused", "language_missing", "language_level_below")
UNCERTAIN_CODES = ("needs_employer_support", "own_permit_process", "location_unknown",
                   "language_level_unknown")


@dataclass(frozen=True)
class Finding:
    """One named reason, with the posting text that supports it."""

    code: str
    eligibility: Eligibility
    detail: str
    evidence: Optional[str] = None

    def as_dict(self) -> dict:
        return {"code": self.code, "eligibility": self.eligibility.value,
                "detail": self.detail, "evidence": self.evidence}


@dataclass(frozen=True)
class Assessment:
    eligibility: Eligibility
    findings: tuple = ()
    #: ``authorized``, ``needs_support``, ``own_permit``, ``unknown_location`` or
    #: ``not_configured``.
    authorization: str = "not_configured"
    #: Languages whose stated requirement the profile provably meets.
    languages_met: tuple = ()
    sponsorship: Optional[str] = None
    sponsorship_evidence: Optional[str] = None

    @property
    def primary_reason(self) -> Optional[str]:
        codes = [finding.code for finding in self.findings]
        for code in INELIGIBLE_CODES + UNCERTAIN_CODES:
            if code in codes:
                return code
        return None


# --- the candidate side ---------------------------------------------------------------------

def _country_codes(values) -> set:
    return {code for code in (normalise_country(value) for value in values or ()) if code}


@dataclass(frozen=True)
class Candidate:
    """The profile facts matching needs, read once per search."""

    home: frozenset = frozenset()
    local_permit: frozenset = frozenset()
    overrides: dict = field(default_factory=dict)
    visa_status: Optional[str] = None
    #: canonical language → confirmed CEFR level or ``None``.
    languages: dict = field(default_factory=dict)
    skills: tuple = ()
    seniority_preferences: tuple = ()

    @property
    def authorization_configured(self) -> bool:
        return bool(self.home or self.local_permit or self.overrides)

    @classmethod
    def from_profile(cls, profile) -> "Candidate":
        rules = getattr(profile, "rules", None)
        overrides = {}
        for name, rule in (getattr(rules, "country_overrides", None) or {}).items():
            code = normalise_country(name)
            if code:
                overrides[code] = rule
        languages = {}
        for entry in getattr(profile, "languages", None) or ():
            languages[canonical_language(entry.name)] = getattr(entry, "cefr", None)
        skills = []
        for values in (getattr(profile, "skills", None) or {}).values():
            skills.extend(str(value) for value in values)
        defaults = getattr(profile, "job_search", None)
        identity = getattr(profile, "identity", None)
        return cls(
            home=frozenset(_country_codes(getattr(rules, "home_countries", None))),
            local_permit=frozenset(_country_codes(getattr(rules, "local_permit_countries", None))),
            overrides=overrides,
            visa_status=getattr(identity, "visa_status", None),
            languages=languages,
            skills=tuple(dict.fromkeys(skills)),
            seniority_preferences=tuple(getattr(defaults, "seniority_preferences", None) or ()),
        )


# --- sponsorship stance (D14) ---------------------------------------------------------------

_REFUSAL_RE = re.compile(
    r"(\b(?:no|not|cannot|can ?not|can't|unable to|won't|will not|do not|don't|does not|"
    r"doesn't|are not able to|is not able to)\b[^.;\n]{0,40}\b(?:sponsor\w*|visa support)\b"
    r"|\bsponsorship\b[^.;\n]{0,25}\b(?:is not|isn't|not)\s+(?:available|offered|possible|provided)"
    r"|\bmust (?:already )?(?:have|hold|possess)\b[^.;\n]{0,40}\b(?:right to work|work permit|"
    r"work authori[sz]ation|eligib\w* to work)"
    r"|\b(?:without|no need for)\b[^.;\n]{0,20}\bsponsorship\b"
    r"|\bkein\w*\b[^.;\n]{0,30}\b(?:visa\w*|sponsoring|arbeitserlaubnis\w*)"
    r"|\b(?:gültige|bestehende|vorhandene)\s+arbeitserlaubnis\b[^.;\n]{0,30}"
    r"\b(?:erforderlich|vorausgesetzt|notwendig|zwingend))",
    re.IGNORECASE)
_OFFER_RE = re.compile(
    r"(\b(?:we|will|can|happy to|able to)\b[^.;\n]{0,30}\b(?:offer|provide|support|sponsor)\w*"
    r"[^.;\n]{0,25}\b(?:visa|sponsorship|relocation and visa)\b"
    r"|\b(?:visa )?sponsorship (?:is )?(?:available|offered|provided|possible)\b"
    r"|\bvisa (?:support|sponsorship)\b[^.;\n]{0,20}\b(?:available|offered|provided|included)\b"
    r"|\bunterstützen\b[^.;\n]{0,40}\bvisum\w*"
    r"|\bvisaunterstützung\b)",
    re.IGNORECASE)


def sponsorship_stance(text: str) -> tuple:
    """``("refused" | "offered" | None, evidence)``. A refusal outranks an offer."""
    refusal = _REFUSAL_RE.search(text or "")
    if refusal:
        return "refused", refusal.group(0).strip()
    offer = _OFFER_RE.search(text or "")
    if offer:
        return "offered", offer.group(0).strip()
    return None, None


# --- seniority (R14, D7) ----------------------------------------------------------------------

SENIORITY_LEVELS = ("intern", "werkstudent", "thesis", "entry", "junior", "mid", "senior", "lead")

_LEAD_NOT_A_LEVEL = (r"(?!\s*(?:-\s*)?(?:generation|gen|management|manager|qualification|"
                     r"nurturing|routing|scoring|acquisition|developer\s+representative|"
                     r"(?:sales\s+)?representative|qualifier|research))")
_SENIORITY_PATTERNS = (
    ("intern", r"\b(?:intern|interns|internship|praktikum|praktikant(?:in)?|pflichtpraktikum)\b"),
    ("werkstudent", r"\b(?:werkstudent(?:in)?|werkstudierende[rn]?|working student|"
                    r"student assistant|studentische hilfskraft)\b"),
    ("thesis", r"\b(?:thesis|abschlussarbeit|masterarbeit|bachelorarbeit|"
               r"master'?s thesis|bachelor'?s thesis)\b"),
    ("entry", r"\b(?:entry[- ]level|graduate|new grad|berufseinsteiger(?:in)?|"
              r"absolvent(?:in)?|trainee|einsteiger(?:in)?)\b"),
    ("junior", r"\b(?:junior|jr\.?)(?=\W|$)"),
    ("mid", r"\b(?:mid[- ]level|mid[- ]senior|intermediate)\b"),
    ("senior", r"\b(?:senior|sr\.?)(?=\W|$)"),
    ("lead", r"\b(?:team ?lead|tech(?:nical)? lead|teamleiter(?:in)?|teamleitung|"
             r"head of|director|principal|staff (?=engineer|scientist|analyst|data)|"
             r"leiter(?:in)?|leitung)\b|\blead\b" + _LEAD_NOT_A_LEVEL),
)
_SENIORITY_RES = tuple((level, re.compile(pattern, re.IGNORECASE))
                       for level, pattern in _SENIORITY_PATTERNS)


def detect_seniority(title: str) -> tuple:
    """Levels the title states explicitly, with the matched words (R14)."""
    levels, evidence = [], []
    for level, pattern in _SENIORITY_RES:
        match = pattern.search(title or "")
        if match:
            levels.append(level)
            evidence.append(match.group(0).strip())
    return tuple(levels), tuple(evidence)


# --- the assessment ---------------------------------------------------------------------------

def _rank(level: Optional[str]) -> Optional[int]:
    return CEFR_ORDER.index(level) if level in CEFR_ORDER else None


def _authorization(job: Job, candidate: Candidate) -> tuple:
    """``(state, finding or None)`` for the posting's country (R11)."""
    if not candidate.authorization_configured:
        return "not_configured", None
    country = job.country.value
    status = f" Profile status: {candidate.visa_status}." if candidate.visa_status else ""
    if not country:
        return "unknown_location", Finding(
            "location_unknown", Eligibility.UNCERTAIN,
            "The posting does not state a country, so work authorisation cannot be checked.")
    if country in candidate.overrides:
        rule = candidate.overrides[country]
        if not getattr(rule, "requires_employer_support", True):
            return "authorized", None
        label = getattr(rule, "work_authorization", "") or "employer support"
        return "needs_support", Finding(
            "needs_employer_support", Eligibility.UNCERTAIN,
            f"Working in {country} needs {label}.{status}")
    if country in candidate.home:
        return "authorized", None
    if country in candidate.local_permit:
        return "own_permit", Finding(
            "own_permit_process", Eligibility.UNCERTAIN,
            f"{country} issues its own work permit; check what this role needs.{status}")
    return "needs_support", Finding(
        "needs_employer_support", Eligibility.UNCERTAIN,
        f"{country} is not a home country in the profile, so the employer may need to "
        f"support a work permit.{status}")


def assess(job: Job, annotations: Annotations, candidate: Candidate) -> Assessment:
    findings = []
    authorization, finding = _authorization(job, candidate)
    if finding:
        findings.append(finding)

    stance, evidence = sponsorship_stance(job.description)
    if stance == "refused" and authorization in ("needs_support", "own_permit"):
        findings.append(Finding(
            "sponsorship_refused", Eligibility.INELIGIBLE,
            "The posting rules out sponsorship, and this country needs it.", evidence))

    met = []
    for requirement in annotations.requirements:
        if requirement.strength != "required":
            continue
        name = canonical_language(requirement.language)
        if name not in candidate.languages:
            findings.append(Finding(
                "language_missing", Eligibility.INELIGIBLE,
                f"The posting requires {name}, which the profile does not list.",
                requirement.evidence))
            continue
        have, need = _rank(candidate.languages[name]), _rank(requirement.level)
        if have is not None and (have == len(CEFR_ORDER) - 1 or (need is not None and have >= need)):
            met.append(name)
        elif have is not None and need is not None and have < need:
            findings.append(Finding(
                "language_level_below", Eligibility.INELIGIBLE,
                f"The posting asks for {name} at {requirement.level}; the profile "
                f"confirms {candidate.languages[name]}.", requirement.evidence))
        else:
            needed = requirement.level or "an unstated level"
            mine = candidate.languages[name] or "an unconfirmed level"
            findings.append(Finding(
                "language_level_unknown", Eligibility.UNCERTAIN,
                f"The posting asks for {name} at {needed}; the profile has {mine}.",
                requirement.evidence))

    if any(f.eligibility is Eligibility.INELIGIBLE for f in findings):
        eligibility = Eligibility.INELIGIBLE
    elif findings:
        eligibility = Eligibility.UNCERTAIN
    else:
        eligibility = Eligibility.ELIGIBLE
    return Assessment(eligibility=eligibility, findings=tuple(findings),
                      authorization=authorization, languages_met=tuple(met),
                      sponsorship=stance, sponsorship_evidence=evidence)
