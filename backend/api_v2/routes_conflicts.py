"""``/api/v2`` routes for sync conflict copies (F4, ONEDRIVE_SYNC_PLAN S2).

A sync tool (OneDrive, Syncthing) keeps both versions of a file changed on two devices by
saving one under another name. The Library, the Desk and the workspace list those conflicts
(``conflicts`` in their responses); these routes list the profile's and settle one: the
chosen version keeps the file's name and the other is moved into a ``conflicts/`` folder
beside it. Nothing is deleted. Free and offline. Rules live in
``services/sync_conflict_report.py``.
"""
from __future__ import annotations

from typing import List

from fastapi import APIRouter, Depends

from services import app_bridge as bridge

from . import schemas as s
from .errors import translate
from .routes import PREFIX, Application, Candidate, _ERRORS, application, candidate
from .security import local_only

router = APIRouter(
    prefix=PREFIX, dependencies=[Depends(local_only)], tags=["v2"],
    generate_unique_id_function=lambda route: route.name,
)


@router.get("/profiles/{profile_id}/conflicts", response_model=List[s.SyncConflict], responses=_ERRORS)
def profile_conflicts(who: Candidate = Depends(candidate)):
    """Sync conflict copies in the profile folder (``profile.yaml`` and its sidecars). Read-only."""
    with translate():
        return bridge.profile_conflicts(who.config, who.profile_id)


@router.post("/profiles/{profile_id}/conflicts/resolve", response_model=s.SyncConflictResolved,
             responses=_ERRORS)
def resolve_profile_conflict(body: s.SyncConflictChoice, who: Candidate = Depends(candidate)):
    """Keep one version of a conflicted profile file. 409 ``sync_conflict_gone`` when it is no longer there."""
    with translate():
        return bridge.resolve_profile_conflict(who.config, who.profile_id, body.file, body.copy_file, body.keep)


@router.post("/profiles/{profile_id}/applications/{job_id}/conflicts/resolve",
             response_model=s.SyncConflictResolved, responses=_ERRORS)
def resolve_application_conflict(body: s.SyncConflictChoice, app: Application = Depends(application)):
    """Keep one version of a conflicted application file. 409 ``sync_conflict_gone`` when it is no longer there."""
    with translate():
        return bridge.resolve_application_conflict(
            app.config, app.profile_id, app.job_id, body.file, body.copy_file, body.keep)
