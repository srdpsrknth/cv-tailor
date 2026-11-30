"""Tense checks: a role that has ended must not read as current (WP3).

Split out of ``validation.py`` (which re-exports these names) so that module stays small.
"""
from __future__ import annotations

import re

from models.profile import Profile
from models.tailored_output import TailoredCV


#: Wording that places a role in the present. ``current`` alone is an ordinary
#: adjective ("the current process"), so it only counts before a role-like noun or
#: after "my"/"our".
_PRESENT_TENSE = re.compile(
    r"\b(?:currently|presently|at\s+present|to\s+present)\b"
    r"|\b(?:my|our)\s+current\b"
    r"|\bcurrent\s+(?:role|position|job|employer|internship|studies|thesis|project|"
    r"research|work|team|company)\b",
    re.I,
)

_COMPANY_STOPWORDS = frozenset({
    "gmbh", "ltd", "inc", "llc", "corp", "group", "company", "the", "and", "for",
    "university", "institute", "internship", "labs", "lab", "research", "analytics",
    "services", "solutions", "systems", "technologies", "limited", "centre", "center",
})


def _ended_experiences(profile: Profile):
    return [
        exp for exp in profile.experience
        if (exp.end_date or "").strip().lower() not in {"present", "current", "ongoing", ""}
    ]


def _company_needles(company: str) -> list[str]:
    """The full employer name plus its distinctive tokens, lowercased."""
    needles = {company.lower()}
    for token in re.findall(r"[A-Za-z0-9][A-Za-z0-9&'-]+", company):
        if len(token) >= 4 and token.lower() not in _COMPANY_STOPWORDS:
            needles.add(token.lower())
    return sorted(needles)


def _validate_cv_tense(cv: TailoredCV, profile: Profile) -> None:
    """A role whose end date has passed must not read as current in its bullets."""
    ended = {exp.company for exp in _ended_experiences(profile)}
    for exp in cv.experience:
        if exp.company not in ended:
            continue
        bullets = list(exp.bullets) + [b for project in exp.projects for b in project.bullets]
        for bullet in bullets:
            match = _PRESENT_TENSE.search(bullet)
            if match:
                raise ValueError(
                    f"The {exp.company} role ended ({exp.end_date}); remove {match.group(0)!r} "
                    f"from its bullet {bullet!r} and describe it in the past tense."
                )


def _normalise_name(text: str) -> str:
    """Lowercase, with hyphens and runs of spaces as single spaces ("Hasso-Plattner" = "Hasso Plattner")."""
    return re.sub(r"[\s\-\u2010-\u2015]+", " ", text.lower()).strip()


def _current_names(profile: Profile) -> list[str]:
    """Names a sentence may legitimately call current: present roles, and ongoing studies."""
    names = [
        exp.company for exp in profile.experience
        if (exp.end_date or "").strip().lower() in {"present", "current", "ongoing", ""}
    ]
    for edu in getattr(profile, "education", None) or []:
        if edu.ongoing:
            names += [edu.institution, edu.degree]
    return [_normalise_name(name) for name in names if name]


def _ended_needles(company: str, current: list[str]) -> list[str]:
    """An ended employer's needles, minus any that also name something current.

    A candidate can study now where they worked before, or at an institute whose name
    is part of an ended employer's ("Hasso Plattner Institute" in "Hasso Plattner
    Institute of Digital Health at Mount Sinai"). A shared word cannot tell the two
    apart, so only wording unique to the ended employer counts.
    """
    needles = []
    for needle in {_normalise_name(n) for n in _company_needles(company)}:
        if any(re.search(rf"\b{re.escape(needle)}\b", name) for name in current):
            continue
        needles.append(needle)
    return sorted(needles)


def _validate_letter_tense(paragraphs: list[str], profile: Profile) -> None:
    """A cover-letter sentence naming an ended employer must not call it current."""
    ended = _ended_experiences(profile)
    if not ended:
        return
    current = _current_names(profile)
    needles = {exp.company: _ended_needles(exp.company, current) for exp in ended}
    for paragraph in paragraphs:
        for sentence in re.split(r"(?<=[.!?])\s+", paragraph):
            match = _PRESENT_TENSE.search(sentence)
            if not match:
                continue
            lowered = _normalise_name(sentence)
            for exp in ended:
                if any(re.search(rf"\b{re.escape(n)}\b", lowered) for n in needles[exp.company]):
                    raise ValueError(
                        f"The {exp.company} role ended ({exp.end_date}); do not describe it with "
                        f"{match.group(0)!r}. Use the past tense for it, and reserve current "
                        f"wording for roles marked present. Fix: {sentence!r}"
                    )
