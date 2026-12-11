"""``/api/v2`` routes for the New application screen (WP6).

Read-only helpers that sit beside the generation routes in ``routes.py``:

* ``new/parse``: the server's own posting validation (50-character minimum, a pasted
  ``cvtailor`` command refused) plus the company, role and country it can read from the
  posting's first lines. It reads; it never guesses a country from a city.
* ``new/options``: the country list (the candidate's own rule countries first) and the CV
  layout choices.
* ``new/work-rule``: the work-authorization wording for one country, **read from the
  candidate's profile rules** with the same precedence the pipeline applies (country
  override, home country, otherwise the profile's visa label).
* ``new/import-url``: one user-started, SSRF-safe fetch of a posting page and what was
  read from it (R19, R20; ``jobsearch.importer``). It contacts the posting's site, never
  a model, and stores nothing.
* ``spend``: this run's cost and the month's spend: every paid call recorded in the
  candidate's applications (generation runs and drafts), split into reported and estimated.

No route here calls a model or writes anything. Business rules stay in the services.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from models.job import _COUNTRY_ALIASES, normalise_country
from services import spend_summary as spend_service
from services.posting import MIN_JOB_DESCRIPTION, validate_posting
from services.validation import ProfileRules

from .errors import api_error, translate
from .routes import _ERRORS, PREFIX, Candidate, JOB_ID, candidate
from .routes import _generation_kwargs
from .schemas import Estimate, GenerationInput, _Open
from .security import local_only

from services import app_bridge as bridge
from jobsearch import service as jobsearch_service
from jobsearch.importer import MESSAGES, ImportRefused

#: Test seams for ``new/import-url`` (``resolver``, ``connector``, ``clock``, ``now``).
#: Empty in production; tests and the end-to-end stub server set fakes so nothing leaves the machine.
IMPORT_RUNTIME: Dict[str, Any] = {}

router = APIRouter(
    prefix=PREFIX,
    dependencies=[Depends(local_only)],
    tags=["v2"],
    generate_unique_id_function=lambda route: route.name,
)

#: Display names for the country codes the project recognises. A code without a name here
#: is shown as the code itself.
COUNTRY_NAMES = {
    "DE": "Germany", "AT": "Austria", "CH": "Switzerland", "IE": "Ireland", "NL": "Netherlands",
    "GB": "United Kingdom", "US": "United States", "FR": "France", "ES": "Spain", "IT": "Italy",
    "PL": "Poland", "PT": "Portugal", "SE": "Sweden", "DK": "Denmark", "FI": "Finland",
    "NO": "Norway", "BE": "Belgium", "CA": "Canada", "AU": "Australia", "IN": "India",
    "SG": "Singapore", "LU": "Luxembourg",
}
#: Offered after the candidate's own rule countries.
COMMON_COUNTRIES = ("DE", "NL", "IE", "GB", "AT", "CH", "IN")

LAYOUTS = [
    {"id": "automatic", "label": "Automatic", "balance_cv_pages": False,
     "help": "One layout pass; the CV is shortened only if it overflows the page limit."},
    {"id": "balanced", "label": "Balanced page breaks", "balance_cv_pages": True,
     "help": "Tries more ways to distribute the CV across its pages. It may take longer to render."},
]


class PostingCheck(BaseModel):
    job_description: str


class PostingReading(BaseModel):
    valid: bool
    message: Optional[str] = None
    characters: int
    lines: int
    minimum: int
    company: Optional[str] = None
    role: Optional[str] = None
    work_country: Optional[str] = Field(default=None, description="A country name, only when the posting states one.")


class PostingLink(BaseModel):
    url: str = Field(max_length=4096)


class ImportProvenance(BaseModel):
    url: Optional[str] = None
    source: Optional[str] = None
    posted_at: Optional[str] = None
    transferred_at: Optional[str] = None


class PostingImport(BaseModel):
    """What was read from a posting page. Empty strings mean the page did not state it."""

    title: str
    company: str
    location: str
    country: str = Field(description="ISO code, only when the posting names its country; else empty.")
    country_name: str = Field(default="", description="Display name of `country`, for the country field.")
    description: str
    date_posted: Optional[str] = None
    valid_through: Optional[str] = None
    employment_type: str
    salary: str
    url: str
    remote: bool
    method: str = Field(description="`json-ld`, `json-ld+text` (structured facts, page text) or `text`.")
    notes: List[str]
    final_url: str
    redirects: int
    extractor_version: int
    provenance: ImportProvenance


class CountryOption(BaseModel):
    name: str
    code: Optional[str] = None
    source: str = Field(description="`profile` when the candidate's rules mention it, else `common`.")


class LayoutOption(BaseModel):
    id: str
    label: str
    balance_cv_pages: bool
    help: str


class NewOptions(BaseModel):
    countries: List[CountryOption]
    layouts: List[LayoutOption]


class WorkRule(_Open):
    country: str
    kind: str = Field(description="`override`, `home`, `other` or `unspecified`.")
    headline: str
    cv: str
    letter: str
    basis: Optional[str] = None
    guidance: Optional[str] = None
    requires_employer_support: Optional[bool] = None


class SpendSummary(BaseModel):
    month_label: str
    month_spend_usd: float = Field(description="Every paid call recorded this calendar month (UTC).")
    month_generation_usd: float = Field(default=0.0, description="Generation and regeneration runs.")
    month_drafts_usd: float = Field(default=0.0, description="Suggested-addition wording and portal-answers drafts.")
    month_reported_usd: float = Field(default=0.0, description="The part the provider reported as its own charge.")
    month_estimated_usd: float = Field(default=0.0, description="The part priced from token counts.")
    month_basis: str = Field(default="none", description="`reported`, `estimated`, `mixed` or `none`.")
    applications_counted: int
    drafts_counted: int = 0
    run_job_id: Optional[str] = None
    run_cost_usd: Optional[float] = None
    scope_note: str


# --- posting ------------------------------------------------------------------------------

_SPLIT = re.compile(r"\s+(?:at|@|[-–—|])\s+|,\s+")
_COUNTRY_WORDS = sorted((alias for alias in _COUNTRY_ALIASES if len(alias) > 3), key=len, reverse=True)


def _read_company_role(lines: List[str]) -> tuple:
    """Company and role from the posting's first two lines, when they read plainly.

    ``Role, Company (place)`` or ``Role at Company`` on line one, or the role alone on line
    one and ``Company, place`` on line two. Anything else is left empty for the user to type.
    """
    if not lines:
        return None, None
    first = re.sub(r"\s*\([^)]*\)", "", lines[0]).strip(" :")
    if len(first) > 120:
        return None, None
    parts = [p.strip() for p in _SPLIT.split(first, maxsplit=1) if p.strip()]
    if len(parts) == 2:
        return parts[1], parts[0]
    second = re.sub(r"\s*\([^)]*\)", "", lines[1]).strip() if len(lines) > 1 else ""
    company = re.split(r",|\s+[-–—|]\s+", second)[0].strip() if second and len(second) < 120 else ""
    return (company or None), (first or None)


def _read_country(lines: List[str]) -> Optional[str]:
    """A country named in the first lines, as its display name. Never inferred from a city."""
    head = " ".join(lines[:4]).lower()
    for word in _COUNTRY_WORDS:
        if re.search(rf"(?<!\w){re.escape(word)}(?!\w)", head):
            code = normalise_country(word)
            if code:
                return COUNTRY_NAMES.get(code, code)
    return None


@router.post("/profiles/{profile_id}/new/parse", response_model=PostingReading, responses=_ERRORS)
def new_parse_posting(body: PostingCheck, who: Candidate = Depends(candidate)):
    """Validate a pasted posting with the server's own rules and read what it plainly states. Free."""
    text = body.job_description or ""
    stripped = text.strip()
    lines = [line.strip() for line in stripped.splitlines() if line.strip()]
    try:
        validate_posting(text)
        message = None
    except ValueError as error:
        message = str(error)
    command = message is not None and "CV Tailor command" in message
    company = role = country = None
    if stripped and not command:
        company, role = _read_company_role(lines)
        country = _read_country(lines)
    return {
        "valid": message is None, "message": message, "characters": len(stripped), "lines": len(lines),
        "minimum": MIN_JOB_DESCRIPTION, "company": company, "role": role, "work_country": country,
    }


@router.post("/profiles/{profile_id}/new/import-url", response_model=PostingImport, responses=_ERRORS)
def new_import_url(body: PostingLink, who: Candidate = Depends(candidate)):
    """Read one posting page the user asked for (R19, R20). Free: no model call, nothing saved.

    422 ``import_refused`` when the address, the site's robots.txt, the page type or size,
    or the network refuses; ``problems[0].reason`` holds the stable reason code.
    """
    try:
        data = jobsearch_service.import_posting(body.url, **IMPORT_RUNTIME)
    except ImportRefused as refusal:
        raise api_error(422, "import_refused", refusal.message,
                        [{"path": "url", "reason": refusal.code, "message": refusal.message}])
    except Exception:  # noqa: BLE001 - an unexpected failure is a clean refusal, never a traceback
        message = MESSAGES["failed"]
        raise api_error(422, "import_refused", message, [{"path": "url", "reason": "failed", "message": message}])
    data["country_name"] = COUNTRY_NAMES.get(data["country"], data["country"]) if data["country"] else ""
    return data


# --- options and the work-authorization rule -----------------------------------------------


def _rules(who: Candidate) -> ProfileRules:
    with translate():
        return ProfileRules.from_profile(bridge.load_profile(who.config, who.profile_id))


def _name(code_or_name: str) -> str:
    code = normalise_country(code_or_name)
    return COUNTRY_NAMES.get(code, code) if code else code_or_name.strip()


@router.get("/profiles/{profile_id}/new/options", response_model=NewOptions, responses=_ERRORS)
def new_options(who: Candidate = Depends(candidate)):
    """Countries (the candidate's rule countries first) and the CV layout choices."""
    rules = _rules(who)
    declared = [*rules.country_overrides, *rules.home_countries, *rules.local_permit_countries]
    seen: dict = {}
    for value in declared:
        name = _name(value)
        seen.setdefault(name.casefold(), {"name": name, "code": normalise_country(value), "source": "profile"})
    for code in COMMON_COUNTRIES:
        name = COUNTRY_NAMES[code]
        seen.setdefault(name.casefold(), {"name": name, "code": code, "source": "common"})
    return {"countries": list(seen.values()), "layouts": LAYOUTS}


def _is_home(rules: ProfileRules, country: str) -> bool:
    key = normalise_country(country) or country.strip().casefold()
    return any((normalise_country(h) or h.strip().casefold()) == key for h in rules.home_countries)


@router.get("/profiles/{profile_id}/new/work-rule", response_model=WorkRule, responses=_ERRORS)
def new_work_rule(country: str = Query(default="", max_length=80), who: Candidate = Depends(candidate)):
    """What the candidate's own rules say about work authorization for ``country``. Free."""
    rules = _rules(who)
    country = country.strip()
    if not country:
        return {
            "country": "", "kind": "unspecified",
            "headline": "No country chosen",
            "cv": "The CV carries no immigration text.",
            "letter": "The cover letter carries no immigration or sponsorship wording until a country is chosen.",
        }
    shown = _name(country)
    override = rules.country_override(country)
    if override is not None:
        label = (override.get("work_authorization") or "").strip()
        needs = bool(override.get("requires_employer_support", True))
        return {
            "country": shown, "kind": "override",
            "headline": f"{shown}: your profile has a rule for this country",
            "cv": f"The CV states your work authorization as “{label}”." if label
            else "The CV carries no immigration text.",
            "letter": "The cover letter addresses employer sponsorship and permit support."
            if needs else "The cover letter has no immigration or sponsorship wording.",
            "basis": override.get("authorization_basis"), "guidance": override.get("tailoring_guidance"),
            "requires_employer_support": needs,
        }
    if _is_home(rules, country):
        return {
            "country": shown, "kind": "home",
            "headline": f"{shown}: a home country in your profile",
            "cv": "The CV carries no immigration text.",
            "letter": "The cover letter has no immigration or sponsorship wording.",
            "requires_employer_support": False,
        }
    label = (rules.visa_label or "").strip()
    return {
        "country": shown, "kind": "other",
        "headline": f"{shown}: no special rule in your profile",
        "cv": f"The CV states your status as “{label}”." if label else "The CV carries no immigration text.",
        "letter": "The cover letter addresses employer sponsorship and permit support.",
        "requires_employer_support": True,
    }


# --- estimate for the chosen model ------------------------------------------------------------


class NewEstimateInput(GenerationInput):
    model: Optional[str] = Field(default=None, description="A curated model id, or null for the configured model.")


@router.post("/profiles/{profile_id}/new/estimate", response_model=Estimate, responses=_ERRORS)
def new_estimate(body: NewEstimateInput, who: Candidate = Depends(candidate)):
    """The pre-run estimate for the model the user picked (``/estimate`` prices the configured one). Free.

    Same service call as ``/estimate``; the only difference is that the curated model choice is
    applied to the configuration first, exactly as ``POST .../runs`` applies it. The result's
    ``cache`` is ``would_hit_cache`` for the same request.
    """
    with translate():
        config = bridge.generation_config(who.config, body.model)
        result = bridge.estimate_generation(config, who.profile_id, body.job_description, **_generation_kwargs(body))
    if not result.get("ok"):
        raise api_error(400, "invalid_request", result.get("error") or "The estimate could not be made.")
    return result


# --- spend ----------------------------------------------------------------------------------


@router.get("/profiles/{profile_id}/spend", response_model=SpendSummary, responses=_ERRORS)
def new_spend(job_id: Optional[str] = Query(default=None, max_length=200), who: Candidate = Depends(candidate)):
    """This run's cost and this month's spend, counting every recorded paid call. Free; reads only."""
    if job_id is not None and (not JOB_ID.match(job_id) or ".." in job_id):
        raise api_error(400, "invalid_job_id", "Invalid application identifier.")
    with translate():
        outputs = who.config.store.outputs_dir(who.profile_id)
    return spend_service.spend_summary(outputs, job_id=job_id)
