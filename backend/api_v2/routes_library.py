"""``/api/v2`` routes for the Library health column and the Desk (WP8).

Both are free, offline and read-only: they re-check saved applications with today's
validators and read saved files. Neither renders a document or calls a model.
"""
from __future__ import annotations

from typing import List, Literal, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from ui import services_bridge as bridge

from .errors import translate
from .routes import PREFIX, Candidate, _ERRORS, candidate
from .security import local_only
from config import Config

router = APIRouter(
    prefix=PREFIX, dependencies=[Depends(local_only)], tags=["v2"],
    generate_unique_id_function=lambda route: route.name,
)


class ApplicationHealth(BaseModel):
    job_id: str
    health: Literal["current", "stale", "check_failed", "not_checked"]
    #: One plain sentence for the row: why it is stale or failed, or that it matches.
    note: str
    #: Every failed check, written for the user ("The cover letter spans 2 pages; the limit is 1.").
    problems: List[str] = []
    stale_reasons: List[str] = []
    country: str = ""
    cv_pages: Optional[int] = None
    cv_page_limit: int
    letter_pages: Optional[int] = None
    letter_page_limit: int
    #: Estimated cost recorded with the run, or null when it was not recorded.
    cost_usd: Optional[float] = None


class DeskApplication(BaseModel):
    job_id: str
    company: str = ""
    title: str = ""
    created_at: str


class DeskSuggestions(DeskApplication):
    pending: int
    total: int


class DeskStale(DeskApplication):
    reason: str


class DeskAnswers(DeskApplication):
    unanswered: int
    total: int


class DeskSetupItem(BaseModel):
    id: str
    status: Literal["fail", "warn", "unverified"]
    title: str
    detail: str = ""
    fix: str = ""


class Desk(BaseModel):
    suggestions: List[DeskSuggestions]
    stale: List[DeskStale]
    answers: List[DeskAnswers]
    setup: List[DeskSetupItem]


@router.get("/profiles/{profile_id}/library/health", response_model=List[ApplicationHealth], responses=_ERRORS)
def library_health(who: Candidate = Depends(candidate)):
    """Health, page counts and cost for every saved application. Free; never calls a model."""
    with translate():
        return bridge.library_health(who.config, who.profile_id)


#: The setup checks the Desk reports, with the name the candidate sees. The others (python, virtualenv,
#: profile) describe the command line; the web UI always names the profile explicitly (ADR 0003).
_SETUP_NAMES = {"api key": "API key", "pdflatex": "PDF engine (pdflatex)", "templates": "Templates",
                "store": "Private store", "outputs": "Outputs folder", "timezone": "Timezone"}


def _redact(text: str, config: Config) -> str:
    """Setup messages may name folders; the API never returns filesystem paths."""
    for path, label in ((config.project_root, "the project folder"), (config.store.root, "the private store")):
        text = text.replace(str(path), label)
    return text


def _setup_items(config: Config) -> List[dict]:
    items = []
    for check in bridge.setup_checks(config):
        name = check["check"]
        if name not in _SETUP_NAMES:
            continue
        if check["status"] in ("fail", "warn"):
            ready = "is not ready" if check["status"] == "fail" else "needs a look"
            items.append({"id": name.replace(" ", "-"), "status": check["status"],
                          "title": f"{_SETUP_NAMES[name]} {ready}",
                          "detail": _redact(check["detail"], config), "fix": _redact(check["fix"], config)})
        elif name == "api key" and "not verified" in check["detail"]:
            items.append({"id": "api-key-unverified", "status": "unverified",
                          "title": "API key is set but not verified",
                          "detail": "Checking contacts the provider; it does not generate anything.", "fix": ""})
    return items


@router.get("/profiles/{profile_id}/desk", response_model=Desk, responses=_ERRORS)
def desk(who: Candidate = Depends(candidate)):
    """What needs the candidate, oldest first. Free; never calls a model."""
    with translate():
        found = bridge.desk_items(who.config, who.profile_id)
        return {**found, "setup": _setup_items(who.config)}
