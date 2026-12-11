"""``/api/v2`` routes for the Library health column and the Desk (WP8).

Both are free, offline and read-only: they re-check saved applications with today's
validators and read saved files. Neither renders a document or calls a model.
"""
from __future__ import annotations

from typing import List, Literal, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from services import app_bridge as bridge

from . import schemas as s
from .errors import translate
from .routes import PREFIX, Application, Candidate, _ERRORS, application, candidate
from .security import local_only
from config import Config
from services.application_stage import old_after_days

router = APIRouter(
    prefix=PREFIX, dependencies=[Depends(local_only)], tags=["v2"],
    generate_unique_id_function=lambda route: route.name,
)


Stage = Literal["in_progress", "sent", "not_sending"]


class StageRequest(BaseModel):
    stage: Stage
    expected_version: Optional[str] = Field(
        default=None, description="The stage_version the change was made against. A different one is a 409 changed_elsewhere.")


class ApplicationStage(BaseModel):
    stage: Stage
    stage_changed_at: Optional[str] = None
    stage_version: Optional[str] = None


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
    #: Files a sync tool saved twice (F4); the candidate chooses which version to keep.
    conflicts: List[s.SyncConflict] = []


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


class DeskOlder(DeskApplication):
    """An in-progress application created more than 30 days ago, with what is still open on it."""
    notes: List[str]


class DeskConflicts(DeskApplication):
    """An application with sync conflict copies, whatever its stage or age."""
    files: List[s.SyncConflict]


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
    #: In-progress applications older than ``older_after_days``; kept out of the lists above.
    older: List[DeskOlder] = []
    older_after_days: int = 30
    #: Applications with sync conflicts (F4), listed whatever their stage.
    conflicts: List[DeskConflicts] = []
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
    from services.display_paths import describe_paths

    return describe_paths(text, config)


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
    """What needs the candidate, oldest first. Free; never calls a model.

    Only in-progress applications count; ones created over 30 days ago appear under ``older``."""
    with translate():
        found = bridge.desk_items(who.config, who.profile_id)
        return {**found, "older_after_days": old_after_days(), "setup": _setup_items(who.config)}


@router.put("/profiles/{profile_id}/applications/{job_id}/stage", response_model=ApplicationStage,
            responses=_ERRORS)
def set_stage(body: StageRequest, app: Application = Depends(application)):
    """Mark an application in progress, sent or not sending. Free; changes only a small note
    beside the application, never its documents."""
    with translate():
        return bridge.set_application_stage(app.config, app.profile_id, app.job_id, body.stage,
                                            expected_version=body.expected_version)


class DeviceNotices(BaseModel):
    notices: List[str] = Field(
        default_factory=list,
        description="Warnings about the other device: another app version, or a render of this application.")


@router.get("/profiles/{profile_id}/devices", response_model=DeviceNotices, responses=_ERRORS)
def device_notices(job_id: Optional[str] = None, who: Candidate = Depends(candidate)):
    """S5: what the status line should say about the other device. Refreshes this device's heartbeat.
    Free; offline; the heartbeat holds no paths or personal data."""
    with translate():
        return bridge.device_notices(who.config, who.profile_id, (job_id or "")[:200] or None)
