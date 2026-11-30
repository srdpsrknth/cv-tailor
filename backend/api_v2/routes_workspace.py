"""``/api/v2`` routes for the application workspace (WP7).

These close the gaps WP5 left in the suggested-additions review:

* undo an accepted addition by restoring the profile backup written when it was accepted;
* "un-dismiss" a rejected suggestion, so Restore survives a reload.

Like every route in this API they delegate to ``backend/services/app_bridge.py`` and hold no rules
of their own. The router is registered with one line in ``api_v2/__init__.py``.
"""
from __future__ import annotations

from typing import List

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, StrictBool

from services.claim_acceptance import ProfileChangedError

from . import schemas as s
from .errors import api_error, translate
from .routes import PREFIX, Application, _ERRORS, application
from .security import local_only

from services import app_bridge as bridge

router = APIRouter(
    prefix=PREFIX,
    dependencies=[Depends(local_only)],
    tags=["v2"],
    generate_unique_id_function=lambda route: route.name,
)


class ClaimUndoRequest(BaseModel):
    backup: str = Field(description="File name of the profile backup written when the suggestion was accepted.")
    force: StrictBool = Field(
        default=False,
        description="Restore even though the profile changed since. Send true only after the user confirmed it.",
    )


class ClaimUndo(BaseModel):
    reverted: List[int] = Field(description="Suggestions set back to pending (every one added in the same write).")
    restored_backup: str
    safety_backup: str = Field(description="The profile as it was just before the undo; nothing is lost.")
    forced: bool


class LayoutPreset(BaseModel):
    id: str
    label: str


class RenderLimits(BaseModel):
    bullet_chars: int
    cv_pages: int
    letter_pages: int
    letter_paragraphs: int
    letter_words_min: int
    letter_words_max: int
    layout_presets: List[LayoutPreset]


class ClaimRestoration(BaseModel):
    restored: List[int]


@router.post("/profiles/{profile_id}/applications/{job_id}/claims/{number}/undo", response_model=ClaimUndo,
             responses=_ERRORS)
def undo_claim(number: int, body: ClaimUndoRequest, app: Application = Depends(application)):
    """Restore the backup written when this addition was accepted.

    409 ``profile_changed`` when the profile was edited since (or the app cannot tell): the
    user must confirm, and the request is sent again with ``force: true``.
    """
    with translate():
        try:
            return bridge.undo_claim(app.config, app.profile_id, app.job_id, number, body.backup, force=body.force)
        except ProfileChangedError as error:
            raise api_error(
                409, "profile_changed",
                f"{error}. Restoring the backup would remove those edits. "
                "Your current profile is saved as a new backup first.",
            ) from None


@router.post("/profiles/{profile_id}/applications/{job_id}/claims/{number}/restore", response_model=ClaimRestoration,
             responses=_ERRORS)
def restore_claim(number: int, app: Application = Depends(application)):
    """Set a dismissed suggestion back to pending. The profile is not touched."""
    with translate():
        return {"restored": list(bridge.restore_claims(app.config, app.profile_id, app.job_id, [number]))}


@router.get("/profiles/{profile_id}/applications/{job_id}/render/limits", response_model=RenderLimits,
            responses=_ERRORS)
def render_limits(app: Application = Depends(application)):
    """The limits and density presets the editing screen shows. Read-only, free."""
    with translate():
        return bridge.render_limits()
