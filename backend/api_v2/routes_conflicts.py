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
from .activity import busy
from .errors import api_error, translate
from .routes import PREFIX, Application, Candidate, _ERRORS, application, candidate
from .security import local_only

router = APIRouter(
    prefix=PREFIX, dependencies=[Depends(local_only)], tags=["v2"],
    generate_unique_id_function=lambda route: route.name,
)


def _refuse_while_busy(profile_id: str) -> None:
    if busy(profile_id):
        raise api_error(409, "run_active", "Something is still running or saving for this profile. "
                        "Choose a version when it has finished.")


def _seen(body: s.SyncConflictChoice) -> dict:
    return {"file_modified": body.file_modified, "copy_modified": body.copy_modified}


@router.get("/profiles/{profile_id}/conflicts", response_model=List[s.SyncConflict], responses=_ERRORS)
def profile_conflicts(who: Candidate = Depends(candidate)):
    """Sync conflict copies in the profile folder (``profile.yaml`` and its sidecars). Read-only."""
    with translate():
        return bridge.profile_conflicts(who.config, who.profile_id)


@router.post("/profiles/{profile_id}/conflicts/resolve", response_model=s.SyncConflictResolved,
             responses=_ERRORS)
def resolve_profile_conflict(body: s.SyncConflictChoice, who: Candidate = Depends(candidate)):
    """Keep one version of a conflicted profile file.

    409 ``run_active`` while a run or another write is in progress for the profile, ``sync_conflict_gone``
    when the conflict is no longer there, ``sync_conflict_changed`` when a version changed since it was
    shown; 422 ``sync_conflict_invalid`` when the chosen ``profile.yaml`` does not validate."""
    _refuse_while_busy(who.profile_id)
    with translate():
        return bridge.resolve_profile_conflict(who.config, who.profile_id, body.file, body.copy_file, body.keep,
                                               seen=_seen(body))


@router.post("/profiles/{profile_id}/applications/{job_id}/conflicts/resolve",
             response_model=s.SyncConflictResolved, responses=_ERRORS)
def resolve_application_conflict(body: s.SyncConflictChoice, app: Application = Depends(application)):
    """Keep one version of a conflicted application file. The same refusals as the profile route; a chosen
    JSON file (content, run record, stage, answer sheet) must parse."""
    _refuse_while_busy(app.profile_id)
    with translate():
        return bridge.resolve_application_conflict(
            app.config, app.profile_id, app.job_id, body.file, body.copy_file, body.keep, seen=_seen(body))
