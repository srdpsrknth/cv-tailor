"""``/api/v2`` routes for the Profile editor and Settings screens (WP10, ADR 0031).

Profile edits themselves are the WP3 routes (``edits/plan``, ``edits/apply``, ``sidecars``,
``document``). This module adds only what those two screens still need:

* ``GET  /profiles/{id}/sections``: the CV section order and visibility, from the model
* ``GET  /settings``: provider, models, cost cap and price freshness (never a key)
* ``POST /settings/verify-key``: the doctor's ``--verify-key`` check, free, never generating
* ``GET  /setup/checks``: the doctor's checks, including fonts and LibreOffice, with fix hints

No route here returns, logs or echoes a key. A provider's key is read only to scrub it from
any text that is about to leave the server.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from config import Config

from . import schemas as s
from .errors import translate
from .routes import PREFIX, Candidate, _ERRORS, candidate, get_config
from .security import local_only
from services import app_bridge as bridge

router = APIRouter(
    prefix=PREFIX,
    dependencies=[Depends(local_only)],
    tags=["v2"],
    generate_unique_id_function=lambda route: route.name,
)

_REMAINING = re.compile(r"key limit remaining:\s*\$(-?\d+(?:\.\d+)?)")


# --- schemas ---------------------------------------------------------------------------------


class SectionsResponse(BaseModel):
    order: List[str] = Field(description="Visible CV sections in the order they appear.")
    preferred_order: List[str] = Field(description="The profile's own cv_section_order, as written.")
    hidden: List[str] = Field(description="cv_hidden_sections, as written.")
    default_order: List[str]
    hideable: List[str] = Field(description="Every name cv_hidden_sections accepts.")


class KeyState(BaseModel):
    state: str = Field(description="present or missing. The key itself is never returned.")
    env_var: str


class CostCap(BaseModel):
    configured: bool
    usd: Optional[float] = None
    env_var: str = "CVTAILOR_MAX_COST_USD"


class PriceFreshness(BaseModel):
    provider: str
    verified_on: Optional[str] = None
    source: Optional[str] = None
    age_days: Optional[int] = None
    max_age_days: Optional[int] = None
    stale: bool = False
    message: Optional[str] = None


class SettingsResponse(BaseModel):
    provider: str
    model: Optional[str] = None
    task_models: Dict[str, str]
    key: KeyState
    cost_cap: CostCap
    price_freshness: PriceFreshness


class KeyVerification(BaseModel):
    state: str = Field(description="verified, failed or missing.")
    provider: str
    detail: str = Field(description="What the provider check reported. Never the key.")
    fix: str = ""
    limit_remaining_usd: Optional[float] = Field(
        default=None, description="Remaining per-key limit, when the provider reports one.")


class SetupChecksResponse(BaseModel):
    checks: List[s.SetupCheck]


# --- helpers ---------------------------------------------------------------------------------


def _scrub(text: Any, secret: Optional[str]) -> str:
    """Remove the key from any text that leaves the server (belt and braces)."""
    value = "" if text is None else str(text)
    if secret and len(secret) >= 4:
        value = value.replace(secret, "[key hidden]")
    return value


def _secret(config: Config) -> Optional[str]:
    try:
        return config.require_provider_key() if config.has_api_key else None
    except Exception:
        return None


#: Each setup check's name in words (the doctor's own names are command-line words).
CHECK_LABELS = {
    "python": "Python", "virtualenv": "Project environment", "store": "Private store",
    "timezone": "Timezone", "templates": "Document templates", "pdflatex": "PDF engine (pdflatex)",
    "fonts": "Fonts", "libreoffice": "LibreOffice (Word page counts)", "outputs": "Outputs folder",
    "api key": "API key", "profile": "Profile",
}


def _check_dict(check, secret: Optional[str], config: Config) -> dict:
    """One check for the main view: paths described in words, the exact text kept aside."""
    from services.display_paths import describe_paths

    row = {k: _scrub(v, secret) for k, v in check.as_dict().items()}
    detail, fix = describe_paths(row.get("detail", ""), config), describe_paths(row.get("fix", ""), config)
    exact = "\n".join(part for part in (row.get("detail", ""), row.get("fix", "")) if part)
    shown = "\n".join(part for part in (detail, fix) if part)
    return {
        "check": row["check"], "status": row["status"],
        "label": CHECK_LABELS.get(row["check"], row["check"].replace("_", " ").capitalize()),
        "detail": detail, "fix": fix, "technical": exact if exact != shown else "",
    }


# --- routes ----------------------------------------------------------------------------------


@router.get("/profiles/{profile_id}/sections", response_model=SectionsResponse, responses=_ERRORS)
def sections(who: Candidate = Depends(candidate)):
    """Section order and visibility as the model resolves them (the editor holds no list of its own)."""
    from models.profile import DEFAULT_CV_SECTION_ORDER

    with translate():
        profile = bridge.load_profile(who.config, who.profile_id)
        return {
            "order": list(profile.visible_cv_sections()),
            "preferred_order": list(profile.cv_section_order),
            "hidden": list(profile.cv_hidden_sections),
            "default_order": list(DEFAULT_CV_SECTION_ORDER),
            "hideable": [*DEFAULT_CV_SECTION_ORDER, "summary", "employer_projects"],
        }


@router.get("/settings", response_model=SettingsResponse, responses=_ERRORS)
def settings(config: Config = Depends(get_config)):
    """Provider, models, cost cap and price freshness, read from the configuration. Never a key."""
    from services.generation_estimate import price_freshness

    with translate():
        provider = config.provider_name
        tasks = {t: config.model_for(t) for t in ("cv", "cover_letter", "layout_retry")}
        return {
            "provider": provider,
            "model": getattr(config, "model", None),
            "task_models": tasks,
            "key": {"state": "present" if config.has_api_key else "missing", "env_var": config.provider_key_env},
            "cost_cap": {"configured": config.has_cost_cap, "usd": config.max_cost_usd},
            "price_freshness": price_freshness(provider),
        }


@router.post("/settings/verify-key", response_model=KeyVerification, responses=_ERRORS)
def verify_key(config: Config = Depends(get_config)):
    """Contact the provider's key-metadata endpoint, as ``doctor --verify-key`` does.

    Free: nothing is generated and nothing is billed. The answer is ``verified``, ``failed``
    or ``missing`` with the doctor's own detail text, plus the remaining per-key limit when
    the provider reports one. The key never appears in the response.
    """
    from cli.commands import doctor

    with translate():
        provider = config.provider_name
        if not config.has_api_key:
            check = doctor.check_api_key(config, verify=False)
            return {"state": "missing", "provider": provider, "detail": check.detail, "fix": check.fix,
                    "limit_remaining_usd": None}
        secret = _secret(config)
        check = doctor.check_api_key(config, verify=True)
        detail = _scrub(check.detail, secret)
        remaining = _REMAINING.search(detail)
        return {
            "state": "verified" if check.status == doctor.OK else "failed",
            "provider": provider,
            "detail": detail,
            "fix": _scrub(check.fix, secret) if check.status != doctor.OK else "",
            "limit_remaining_usd": float(remaining.group(1)) if remaining else None,
        }


@router.get("/setup/checks", response_model=SetupChecksResponse, responses=_ERRORS)
def setup_checks(config: Config = Depends(get_config)):
    """The doctor's local checks, including the fonts and LibreOffice checks the old GUI skipped.

    The key is reported as present or missing only; it is not verified here (that contacts
    the provider, so it is a separate action). The profile check is left out because the
    UI chooses the profile itself (ADR 0022).
    """
    from cli.commands import doctor
    from services import word_layout

    with translate():
        secret = _secret(config)
        checks = [
            doctor.check_python(),
            doctor.check_venv(config.project_root),
            doctor.check_store(config),
            doctor.check_timezone(config.timezone_name),
            doctor.check_templates(config.project_root),
            doctor.check_pdflatex(),
        ]
        fonts = doctor.check_fonts()
        checks.append(fonts if fonts is not None else doctor.Check(
            "fonts", doctor.WARN, "not checked: the TeX font tool (kpsewhich) was not found",
            "Install a TeX distribution first (MacTeX, MiKTeX or TeX Live), then reopen Settings.",
        ))
        office = word_layout._find_soffice()
        checks.append(doctor.Check("libreoffice", doctor.OK, "found; Word page counts can be checked")
                      if office else doctor.Check(
            "libreoffice", doctor.WARN, "not found; Word page counts are not checked",
            "Optional. Install LibreOffice (libreoffice.org) to check Word page counts. PDFs are unaffected.",
        ))
        checks += [doctor.check_outputs(config), doctor.check_api_key(config, verify=False)]
        return {"checks": [_check_dict(c, secret, config) for c in checks]}
