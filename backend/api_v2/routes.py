"""The ``/api/v2`` routes (WP3, ADR 0031 decision 2).

Every route delegates to ``backend/services/app_bridge.py``. The router adds only what an HTTP
layer must: identity checks on path segments, the paid-call confirmation, run plumbing,
file responses and error translation. It holds no limits, prices or rules of its own;
where a screen needs a limit, the value comes from the bridge (for example a claim's
``cv_text_limit``).

Identity is fail-closed (ADR 0003): ``profile_id`` is a path segment on every candidate
route, validated, and must exist in the store. There is no fallback to the configured id
and no "only profile" guess. A run, revision or artifact is only reachable under the
profile that owns it.
"""
from __future__ import annotations

import dataclasses
import functools
import re
import threading
import uuid
from collections import OrderedDict
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Header, Query
from fastapi.responses import Response, StreamingResponse

from config import Config
from services.profile_store import validate_profile_id
from services.sync_conflicts import is_sync_conflict, sibling_names

from . import runs as run_module
from . import schemas as s
from .errors import api_error, translate
from .security import local_only

from services import app_bridge as bridge

PREFIX = "/api/v2"

router = APIRouter(
    prefix=PREFIX,
    dependencies=[Depends(local_only)],
    tags=["v2"],
    # Operation ids are the function names, so the generated TypeScript reads cleanly.
    generate_unique_id_function=lambda route: route.name,
)

_ERRORS = {
    status: {"model": s.ErrorResponse, "description": text}
    for status, text in (
        (400, "Invalid request or malformed id"),
        (403, "Refused by the local-only guard"),
        (404, "Unknown profile, application or file"),
        (409, "Conflict: stale revision, mismatch, or a run already active"),
        (422, "Validation failed"),
    )
}
_PAID = {428: {"model": s.ErrorResponse, "description": "Paid operation without confirm_paid: true; nothing was called"}}

#: ``make_job_id`` folders and the services' own pattern (``[\w.-]+``), without dot-only names.
JOB_ID = re.compile(r"^[A-Za-z0-9_][\w.-]*$")
#: Revision folder names (CAPABILITIES §5, invariant 14).
REVISION_ID = re.compile(r"^\d{19}-[0-9a-f]{10}$")
#: Names the original draft where a revision id is expected (a base to build on, a version to restore).
ORIGINAL_VERSION = "original"
PREVIEW_ID = re.compile(r"^[0-9a-f]{32}$")
RUN_ID = re.compile(r"^[0-9a-f]{32}$")

_MIME = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".json": "application/json",
    ".txt": "text/plain; charset=utf-8",
}


def get_config() -> Config:
    """Per request, like ``main.get_config``: ``.env`` and store changes apply without restart."""
    return Config.from_env()


@dataclasses.dataclass(frozen=True)
class Candidate:
    config: Config
    profile_id: str


@dataclasses.dataclass(frozen=True)
class Application:
    config: Config
    profile_id: str
    job_id: str


def _known_profile(config: Config, profile_id: str) -> str:
    with translate():
        resolved = validate_profile_id(profile_id)
    if resolved != profile_id or not config.store.exists(resolved):
        raise api_error(404, "unknown_profile", f"No profile {profile_id!r} exists in the store.")
    return resolved


def candidate(profile_id: str, config: Config = Depends(get_config)) -> Candidate:
    """Path dependency: a well-formed, existing profile id, or 400/404. Never a default."""
    return Candidate(config, _known_profile(config, profile_id))


def application(job_id: str, who: Candidate = Depends(candidate)) -> Application:
    """Path dependency: an application folder that belongs to this profile, or 400/404."""
    if not JOB_ID.match(job_id) or ".." in job_id:
        raise api_error(400, "invalid_job_id", "Invalid application identifier.")
    folder = bridge.job_folder(who.config, who.profile_id, job_id)
    if folder is None or folder.is_symlink() or not folder.is_dir():
        raise api_error(404, "unknown_application", f"Application {job_id!r} was not found for this profile.")
    return Application(who.config, who.profile_id, job_id)


def require_paid(confirm_paid: bool) -> None:
    """Refuse a paid operation unless the request says ``confirm_paid: true``."""
    if confirm_paid is not True:
        raise api_error(
            428, "confirm_paid_required",
            "This action may call the AI provider and cost money. Confirm it to continue.",
        )


def _check_revision(revision: str, *, original: bool = False) -> str:
    """A well-formed revision id; ``original`` also lets through ``"original"`` (the original draft)."""
    if original and revision == ORIGINAL_VERSION:
        return revision
    if not REVISION_ID.match(revision):
        raise api_error(400, "invalid_revision", "Invalid revision identifier.")
    return revision


def _safe_name(name: str, siblings=None) -> str:
    """Refuse traversal, hidden files and sync-conflict copies before any whitelist lookup.

    ``siblings`` are the names beside the file, for the OneDrive forms (``services.sync_conflicts``)."""
    if (not name or name != Path(name).name or name.startswith(".") or ".." in name
            or "/" in name or "\\" in name or "\x00" in name or is_sync_conflict(name, siblings, is_dir=False)):
        raise api_error(400, "invalid_artifact", "Invalid document name.")
    return name


def _file(data: bytes, name: str, *, inline: bool = False) -> Response:
    mime = _MIME.get(Path(name).suffix.lower(), "application/octet-stream")
    disposition = "inline" if inline and mime == "application/pdf" else "attachment"
    return Response(
        content=data,
        media_type=mime,
        headers={
            "Content-Disposition": f'{disposition}; filename="{name}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )


def _artifacts(folder: Optional[Path]) -> List[dict]:
    """The bridge's artifact list, minus symlinks, with display labels and no paths."""
    rows = []
    for item in bridge.list_artifacts(folder):
        if Path(item["path"]).is_symlink():
            continue
        rows.append({
            "name": item["name"], "label": bridge.document_label(item["name"]),
            "size_kb": item["size_kb"], "mime": item["mime"], "kind": item["kind"],
        })
    return rows


# --- setup ---------------------------------------------------------------------------------


@router.get("/setup", response_model=s.SetupResponse, responses=_ERRORS)
def setup(config: Config = Depends(get_config)):
    """Configuration summary, preflight and setup checks. Never returns a key."""
    with translate():
        return {
            "configuration": bridge.describe_configuration(config),
            "preflight": bridge.preflight(config),
            "checks": bridge.setup_checks(config),
        }


# --- profiles and GUI preference -----------------------------------------------------------


@router.get("/profiles", response_model=List[s.ProfileSummary], responses=_ERRORS)
def profiles(config: Config = Depends(get_config)):
    with translate():
        return [
            {
                "id": option.profile_id, "name": option.name, "usable": option.is_usable,
                "unusable_reason": option.problem or None, "roles": option.roles,
                "label": option.label(),
            }
            for option in bridge.list_profiles(config)
        ]


@router.get("/profiles/{profile_id}", response_model=s.ProfileDetail, responses=_ERRORS)
def profile_summary(who: Candidate = Depends(candidate)):
    with translate():
        profile = bridge.load_profile(who.config, who.profile_id)
        return {"id": who.profile_id, "name": profile.identity.full_name, "roles": len(profile.experience)}


@router.get("/profiles/{profile_id}/document", response_model=Dict[str, Any], responses=_ERRORS)
def profile_document(who: Candidate = Depends(candidate)):
    """The full validated profile, for the profile editor."""
    with translate():
        return bridge.load_profile(who.config, who.profile_id).model_dump(mode="json")


@router.get("/preferences/gui-profile", response_model=s.GuiProfilePreference, responses=_ERRORS)
def gui_profile(config: Config = Depends(get_config)):
    """The profile to start with, by ADR 0022's rules, or null when the user must choose."""
    with translate():
        usable = [o.profile_id for o in bridge.list_profiles(config) if o.is_usable]
        return {"profile_id": bridge.initial_gui_profile(config, usable)}


@router.put("/preferences/gui-profile", response_model=s.RememberProfileResponse, responses=_ERRORS)
def remember_gui_profile(body: s.RememberProfileRequest, config: Config = Depends(get_config)):
    profile_id = _known_profile(config, body.profile_id)
    with translate():
        saved = bridge.remember_gui_profile(config, profile_id)
    return {"saved": bool(saved), "warning": None if saved else "The profile choice could not be saved for next time."}


# --- models, estimate, cache --------------------------------------------------------------


@router.get("/models", response_model=s.ModelsResponse, responses=_ERRORS)
def models(config: Config = Depends(get_config)):
    with translate():
        described = bridge.describe_configuration(config)
        return {
            "provider": described.get("provider") or getattr(config, "provider_name", None),
            "default_model": described.get("model"),
            "models": [dataclasses.asdict(m) for m in bridge.model_options(config)],
        }


@router.get("/generation/events", response_model=s.EventVocabulary, responses=_ERRORS)
def event_vocabulary():
    """The progress-event types and stages a run's SSE stream uses."""
    with translate():
        return bridge.generation_event_types()


def _generation_kwargs(body: s.GenerationInput) -> dict:
    return {"company": body.company, "role": body.role,
            "work_country": body.work_country, "use_cache": body.use_cache}


@router.post("/profiles/{profile_id}/estimate", response_model=s.Estimate, responses=_ERRORS)
def estimate(body: s.GenerationInput, who: Candidate = Depends(candidate)):
    """A pre-run cost range, cap and price freshness. Free; never calls a model."""
    with translate():
        result = bridge.estimate_generation(who.config, who.profile_id, body.job_description,
                                            **_generation_kwargs(body))
    if not result.get("ok"):
        raise api_error(400, "invalid_request", result.get("error") or "The estimate could not be made.")
    return result


@router.post("/profiles/{profile_id}/cache-check", response_model=s.CacheCheck, responses=_ERRORS)
def cache_check(body: s.GenerationInput, who: Candidate = Depends(candidate)):
    """Whether this request would reuse a stored generation. Free; never calls a model."""
    with translate():
        result = bridge.would_hit_cache(who.config, who.profile_id, body.job_description,
                                        **_generation_kwargs(body))
    if not result.get("ok"):
        raise api_error(400, "invalid_request", result.get("error") or "The cache could not be checked.")
    return result


# --- generation runs ----------------------------------------------------------------------


def _run_or_404(who: Candidate, run_id: str) -> run_module.Run:
    run = run_module.registry.get(who.profile_id, run_id) if RUN_ID.match(run_id) else None
    if run is None:
        raise api_error(404, "unknown_run", "No such run for this profile. Runs are kept until the server restarts.")
    return run


@router.post("/profiles/{profile_id}/runs", status_code=202, response_model=s.RunStarted,
             responses={**_ERRORS, **_PAID})
def start_run(body: s.GenerationRequest, who: Candidate = Depends(candidate)):
    """Start a **paid** generation in the background. Needs ``confirm_paid: true``.

    One active run per profile (409 otherwise). Follow it with ``GET .../events``.
    """
    require_paid(body.confirm_paid)
    with translate():
        config = bridge.generation_config(who.config, body.model)
        # Validated before anything is paid for; written when the run creates its folder.
        seed = bridge.generation_seed(
            body.provenance.model_dump() if body.provenance else None, body.portal_questions,
        )
    return _start(who, config, body.job_description, _generation_kwargs(body), body.balance_cv_pages, seed)


def _start(who: Candidate, config, job_description: str, kwargs: dict, balance: bool, seed) -> dict:
    from services.display_paths import describe_paths

    def work(*, on_event, cancel_token):
        # A failure message may name a local file (a LaTeX log, a template); the UI shows it in
        # plain view, so folders are described in words (owner decision 4, WP12).
        def forward(event: dict) -> None:
            data = event.get("data")
            if isinstance(data, dict) and isinstance(data.get("error"), str):
                event = {**event, "data": {**data, "error": describe_paths(data["error"], config)}}
            on_event(event)

        outcome = bridge.run_generation_with_progress(
            config, who.profile_id, job_description, **kwargs, balance_cv_pages=balance, seed=seed,
            on_event=forward, cancel_token=cancel_token,
        )
        if getattr(outcome, "error", ""):
            outcome.error = describe_paths(outcome.error, config)
        return outcome
    try:
        run = run_module.registry.start(who.profile_id, work)
    except run_module.RunConflict as conflict:
        raise api_error(409, "run_active", f"A generation is already running for this profile (run {conflict.run_id}).")
    base = f"{PREFIX}/profiles/{who.profile_id}/runs/{run.run_id}"
    return {"run_id": run.run_id, "profile_id": who.profile_id,
            "events_url": f"{base}/events", "cancel_url": f"{base}/cancel"}


# --- a first CV for an answers-only application (WP12) -------------------------------------


def _draft_cv_inputs(app: Application):
    with translate():
        seed, inputs = bridge.answers_only_seed(app.config, app.profile_id, app.job_id)
    return seed, inputs


@router.post("/profiles/{profile_id}/applications/{job_id}/draft-cv/estimate", response_model=s.Estimate,
             responses=_ERRORS)
def draft_cv_estimate(body: s.DraftCvEstimateRequest, app: Application = Depends(application)):
    """What drafting a CV and cover letter for this answers-only application would cost. Free.

    Uses the application's saved posting, company, role and country, so the figure matches
    the paid run.
    """
    _, inputs = _draft_cv_inputs(app)
    with translate():
        config = bridge.generation_config(app.config, body.model)
        result = bridge.estimate_generation(config, app.profile_id, inputs["job_description"],
                                            company=inputs["company"], role=inputs["role"],
                                            work_country=inputs["work_country"], use_cache=True)
    if not result.get("ok"):
        raise api_error(400, "invalid_request", result.get("error") or "The estimate could not be made.")
    return result


@router.post("/profiles/{profile_id}/applications/{job_id}/draft-cv", status_code=202,
             response_model=s.RunStarted, responses=_ERRORS)
def draft_cv(body: s.DraftCvRequest, app: Application = Depends(application)):
    """**Paid.** Draft a CV and cover letter for a legacy answers-only application.

    The documents go into a **new** application. Its answer sheet starts as a copy of
    this one's latest revision, with the same provenance, and the two are linked. This
    application and its answer history are never changed (it gains one link file).
    Needs ``confirm_paid: true``. Refused with 409 when its answer history needs recovery.
    """
    require_paid(body.confirm_paid)
    seed, inputs = _draft_cv_inputs(app)
    with translate():
        config = bridge.generation_config(app.config, body.model)
    who = Candidate(app.config, app.profile_id)
    kwargs = {"company": inputs["company"], "role": inputs["role"],
              "work_country": inputs["work_country"], "use_cache": True}
    return _start(who, config, inputs["job_description"], kwargs, body.balance_cv_pages, seed)


# --- the cover letter of a CV-only application ----------------------------------------------


@router.post("/profiles/{profile_id}/applications/{job_id}/cover-letter/estimate",
             response_model=s.CoverLetterEstimate, responses=_ERRORS)
def cover_letter_estimate(app: Application = Depends(application)):
    """What drafting this application's missing cover letter would cost. Free.

    Only for an application whose run kept the CV when the letter failed its checks.
    """
    with translate():
        return bridge.estimate_cover_letter(app.config, app.profile_id, app.job_id)


@router.post("/profiles/{profile_id}/applications/{job_id}/cover-letter", response_model=s.CoverLetterDraftOut,
             responses={**_ERRORS, **_PAID})
def draft_cover_letter(body: s.CoverLetterDraftRequest, app: Application = Depends(application)):
    """**Paid.** Draft the missing cover letter from the saved posting and profile snapshot.

    Checks it as a run does (up to three calls), renders it as one page beside the CV and
    saves it. The CV is never changed. Each call is recorded as paid even if the letter
    still fails. Needs ``confirm_paid: true``.
    """
    require_paid(body.confirm_paid)
    with translate():
        return bridge.draft_cover_letter(app.config, app.profile_id, app.job_id)


@router.get("/profiles/{profile_id}/runs", response_model=List[s.RunStatus], responses=_ERRORS)
def list_runs(who: Candidate = Depends(candidate)):
    """This process's runs for the profile, newest first (events omitted)."""
    return [run.status(include_events=False) for run in run_module.registry.for_profile(who.profile_id)]


@router.get("/profiles/{profile_id}/runs/{run_id}", response_model=s.RunStatus, responses=_ERRORS)
def run_status(run_id: str, who: Candidate = Depends(candidate)):
    return _run_or_404(who, run_id).status()


@router.get(
    "/profiles/{profile_id}/runs/{run_id}/events",
    responses={**_ERRORS, 200: {"content": {"text/event-stream": {}},
                                "description": "Server-sent events; each `data` is a RunEvent"}},
    response_class=StreamingResponse,
)
def run_events(
    run_id: str,
    who: Candidate = Depends(candidate),
    after: Optional[int] = Query(default=None, ge=0, description="Replay events after this seq."),
    last_event_id: Optional[str] = Header(default=None, alias="Last-Event-ID"),
):
    """SSE stream: buffered events after ``Last-Event-ID`` (or ``after``), then live ones.

    Ends after the terminal event (``done``, ``failed`` or ``cancelled``). Closing the
    connection does not affect the run; reconnect to resume.
    """
    run = _run_or_404(who, run_id)
    start = after or 0
    if last_event_id is not None and last_event_id.strip().isdigit():
        start = max(start, int(last_event_id.strip()))
    if run.finished and run.log.finished and start >= run.last_seq():
        # Nothing left to send. 204 tells an EventSource to stop reconnecting.
        return Response(status_code=204)
    return StreamingResponse(
        run_module.event_stream(run, start),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@router.post("/profiles/{profile_id}/runs/{run_id}/cancel", response_model=s.CancelResponse, responses=_ERRORS)
def cancel_run(run_id: str, who: Candidate = Depends(candidate)):
    """Ask the run to stop before its next provider call. A call in flight is still billed."""
    run = _run_or_404(who, run_id)
    if not run.finished:
        run.token.cancel("Cancelled from the web UI.")
    return {
        "run_id": run.run_id, "cancel_requested": bool(run.token.cancelled), "finished": run.finished,
        "note": "The run stops before its next provider call. A call already in progress finishes and is billed.",
    }


# --- applications -------------------------------------------------------------------------


@router.get("/profiles/{profile_id}/applications", response_model=List[s.ApplicationSummary], responses=_ERRORS)
def applications(who: Candidate = Depends(candidate)):
    with translate():
        listed = {row["job_id"]: row for row in bridge.list_applications(who.config, who.profile_id, limit=None)}
        records = []
        for record in bridge.application_library(who.config, who.profile_id):
            row = listed.get(record["job_id"], {})
            folder = Path(row["path"]) if row.get("path") else None
            records.append({**record, "has_content": bool(row.get("has_content")),
                            "artifacts": _artifacts(folder)})
        return records


@router.get("/profiles/{profile_id}/applications/{job_id}", response_model=s.ApplicationDetail,
            responses=_ERRORS)
def application_detail(app: Application = Depends(application), include_quality: bool = False):
    """The saved application with comparison and freshness. Read-only; never calls a model."""
    with translate():
        detail = bridge.load_application(app.config, app.profile_id, app.job_id, include_quality=include_quality)
        folder = Path(detail.pop("path"))
        detail["artifacts"] = _artifacts(folder)
        detail["manifest"] = _without_paths(detail.get("manifest"), app.config)
        detail["links"] = bridge.application_links(folder)
        detail["conflicts"] = bridge.application_conflicts(app.config, app.profile_id, app.job_id)
        detail["versions"] = bridge.application_versions(app.config, app.profile_id, app.job_id)
        return detail


def _without_paths(manifest, config) -> dict:
    """The manifest with no local folder layout: file locations become file names, and any other
    text that names a folder (a failure message, a nested record) describes it in words."""
    from services.display_paths import describe_paths

    def clean(key, value):
        if isinstance(value, dict):
            return {k: clean(k, v) for k, v in value.items()}
        if isinstance(value, list):
            return [clean(key, v) for v in value]
        if isinstance(value, str) and value:
            if isinstance(key, str) and (key.endswith("_path") or key.endswith("_dir")):
                return Path(value.replace("\\", "/")).name
            return describe_paths(value, config)
        return value

    return clean(None, manifest) if isinstance(manifest, dict) else {}


@router.get("/profiles/{profile_id}/applications/{job_id}/artifacts", response_model=List[s.Artifact],
            responses=_ERRORS)
def application_artifacts(app: Application = Depends(application)):
    with translate():
        return _artifacts(bridge.job_folder(app.config, app.profile_id, app.job_id))


@router.get("/profiles/{profile_id}/applications/{job_id}/artifacts/{name}", response_class=Response,
            responses={**_ERRORS, 200: {"content": {"application/octet-stream": {}}}})
def application_artifact(name: str, app: Application = Depends(application), inline: bool = False):
    """One listed document. Names outside the listing, symlinks and sync-conflict copies are refused."""
    folder = bridge.job_folder(app.config, app.profile_id, app.job_id)
    _safe_name(name, sibling_names(folder))
    if name not in {row["name"] for row in _artifacts(folder)}:
        raise api_error(404, "unknown_artifact", "Document not found in this application.")
    with translate():
        return _file(bridge.read_artifact(app.config, app.profile_id, app.job_id, name), name, inline=inline)


@router.get("/profiles/{profile_id}/applications/{job_id}/posting", response_model=s.PostingText,
            responses=_ERRORS)
def posting(app: Application = Depends(application)):
    with translate():
        return {"text": bridge.saved_posting(app.config, app.profile_id, app.job_id)}


@router.put("/profiles/{profile_id}/applications/{job_id}/posting/provenance",
            response_model=s.PostingProvenance, responses=_ERRORS)
def save_posting(body: s.PostingProvenance, app: Application = Depends(application)):
    """Record where the posting came from, beside the application (never in the profile)."""
    with translate():
        return bridge.save_posting_provenance(app.config, app.profile_id, app.job_id, body.model_dump(), strict=True)


@router.post("/profiles/{profile_id}/applications/{job_id}/upload-cv", response_model=s.UploadCvResponse,
             responses=_ERRORS)
def upload_cv(app: Application = Depends(application)):
    """Write the autofill CV (Word and text) beside the application. Local, free."""
    with translate():
        result = bridge.export_upload_cv(app.config, app.profile_id, app.job_id)
        return {"files": sorted(Path(value).name for value in result.values() if value)}


@router.post("/profiles/{profile_id}/applications/{job_id}/word-layout", response_model=s.WordLayoutResponse,
             responses=_ERRORS)
def word_layout(app: Application = Depends(application)):
    """Check Word pagination (LibreOffice) and record it in the manifest. Local, free."""
    with translate():
        return {"reports": bridge.check_word_layout(app.config, app.profile_id, app.job_id)}


# --- suggested claims ---------------------------------------------------------------------


@router.get("/profiles/{profile_id}/applications/{job_id}/claims", response_model=List[s.Claim],
            responses=_ERRORS)
def claims(app: Application = Depends(application)):
    """Suggested additions with their target and the limits that apply to their wording."""
    with translate():
        return [
            {
                **claim,
                "target_label": bridge.describe_claim_target(claim["attach_to"]),
                "cv_text_limit": bridge.claim_text_limit(claim["attach_to"]),
                "profile_entry_limit": bridge.claim_profile_entry_limit(claim["attach_to"]),
            }
            for claim in bridge.claims_for(app.config, app.profile_id, app.job_id)
        ]


def _acceptance(result) -> dict:
    data = result.as_dict()
    data.pop("profile", None)
    if data.get("backup"):
        data["backup"] = Path(data["backup"]).name
    return data


@router.post("/profiles/{profile_id}/applications/{job_id}/claims/plan", response_model=s.ClaimAcceptance,
             responses=_ERRORS)
def plan_claims(body: s.ClaimSelection, app: Application = Depends(application)):
    """What accepting these claims would change in the profile. Writes nothing."""
    with translate():
        return _acceptance(bridge.plan_claims(app.config, app.profile_id, app.job_id, body.numbers, edits=body.edits))


@router.post("/profiles/{profile_id}/applications/{job_id}/claims/accept", response_model=s.ClaimAcceptance,
             responses=_ERRORS)
def accept_claims(body: s.ClaimSelection, app: Application = Depends(application)):
    """Save the confirmed facts to the profile (backup first). Does not change any document."""
    with translate():
        return _acceptance(bridge.accept_claims(
            app.config, app.profile_id, app.job_id, body.numbers, edits=body.edits,
            expected_version=body.expected_version, expected_profile_version=body.expected_profile_version))


@router.post("/profiles/{profile_id}/applications/{job_id}/claims/reject", response_model=s.ClaimRejection,
             responses=_ERRORS)
def reject_claims(body: s.ClaimNumbers, app: Application = Depends(application)):
    with translate():
        return {"rejected": list(bridge.reject_claims(app.config, app.profile_id, app.job_id, body.numbers,
                                                      expected_version=body.expected_version))}


@router.post("/profiles/{profile_id}/applications/{job_id}/claims/{number}/draft",
             response_model=s.ClaimDraftOut, responses={**_ERRORS, **_PAID})
def draft_claim(number: int, body: s.ClaimDraftRequest, app: Application = Depends(application)):
    """**Paid**: AI wording for one claim, as a preview only. Needs ``confirm_paid: true``."""
    require_paid(body.confirm_paid)
    with translate():
        return dataclasses.asdict(bridge.draft_claim(app.config, app.profile_id, app.job_id, number, body.notes))


@router.get("/profiles/{profile_id}/applications/{job_id}/claims/{number}/cv-options",
            response_model=s.ClaimCvOptions, responses=_ERRORS)
def claim_cv_options(number: int, app: Application = Depends(application), base_revision: Optional[str] = None):
    """The CV entries an addition can replace, in the version it would be built on (default: the latest)."""
    if base_revision is not None:
        _check_revision(base_revision, original=True)
    with translate():
        source_id, entries = bridge.claim_cv_options(app.config, app.profile_id, app.job_id, number, base_revision)
        return {"source_id": source_id, "entries": list(entries)}


@router.post("/profiles/{profile_id}/applications/{job_id}/claims/{number}/cv-revisions",
             response_model=s.RevisionId, status_code=201, responses=_ERRORS)
def save_claim_cv_revision(number: int, body: s.ClaimCvRevisionRequest, app: Application = Depends(application)):
    """Approve wording and save a new CV revision, built on the latest version unless ``base_revision``
    names another (which forks the history). The original documents are kept."""
    if body.base_revision is not None:
        _check_revision(body.base_revision, original=True)
    with translate():
        current, _ = bridge.claim_cv_options(app.config, app.profile_id, app.job_id, number, body.base_revision)
    if current != body.source_id:
        raise api_error(409, "stale_source", "The saved CV changed. Review your edit against the latest revision.")
    with translate():
        revision = bridge.save_claim_cv_revision(app.config, app.profile_id, app.job_id, number,
                                                 body.wording, body.replace_at, body.source_id, body.base_revision)
    return {"revision": revision}


@router.get("/profiles/{profile_id}/applications/{job_id}/claim-revisions", response_model=s.ClaimCvRevisions,
            responses=_ERRORS)
def claim_revisions(app: Application = Depends(application)):
    with translate():
        return {"formats": bridge.claim_cv_formats(),
                "revisions": bridge.claim_cv_revisions(app.config, app.profile_id, app.job_id)}


@router.get("/profiles/{profile_id}/applications/{job_id}/claim-revisions/{revision}/artifacts/{label}",
            response_class=Response, responses={**_ERRORS, 200: {"content": {"application/octet-stream": {}}}})
def claim_revision_artifact(revision: str, label: str, app: Application = Depends(application), inline: bool = False):
    """One format (``PDF``, ``Word`` or ``Text``) of a claim CV revision."""
    _check_revision(revision)
    with translate():
        formats = bridge.claim_cv_formats()
    if label not in formats:
        raise api_error(400, "invalid_artifact", "Unknown document format.")
    with translate():
        data = bridge.claim_cv_artifact(app.config, app.profile_id, app.job_id, revision, label)
        return _file(data, bridge.claim_cv_filename(label), inline=inline)


# --- render revisions ---------------------------------------------------------------------


@router.get("/profiles/{profile_id}/applications/{job_id}/render/source-id", response_model=s.SourceId,
            responses=_ERRORS)
def render_source_id(app: Application = Depends(application), base_revision: Optional[str] = None):
    if base_revision is not None:
        _check_revision(base_revision, original=True)
    with translate():
        return {"source_id": bridge.render_source_id(app.config, app.profile_id, app.job_id, base_revision)}


@router.post("/profiles/{profile_id}/applications/{job_id}/render/revisions", response_model=s.RenderRevision,
             status_code=201, responses=_ERRORS)
def render_revision(body: s.RenderRequest, app: Application = Depends(application)):
    """Apply edits, run the validators, re-render with a preset and save a new revision. Free."""
    if body.base_revision is not None:
        _check_revision(body.base_revision, original=True)
    if body.expected_source_id is not None:
        with translate():
            current = bridge.render_source_id(app.config, app.profile_id, app.job_id, body.base_revision)
        if current != body.expected_source_id:
            raise api_error(409, "stale_source", "The saved content changed. Review your edit against the latest version.")
    with translate():
        return bridge.render_revision(
            app.config, app.profile_id, app.job_id, edits=body.edits, layout_preset=body.layout_preset,
            base_revision=body.base_revision, expected_source_id=body.expected_source_id,
            enforce_limits=body.enforce_limits,
        )


@router.get("/profiles/{profile_id}/applications/{job_id}/render/revisions", response_model=s.RenderRevisions,
            responses=_ERRORS)
def render_revisions(app: Application = Depends(application)):
    with translate():
        return {"revisions": bridge.render_revisions(app.config, app.profile_id, app.job_id)}


@router.get("/profiles/{profile_id}/applications/{job_id}/render/revisions/{revision}/artifacts/{name}",
            response_class=Response, responses={**_ERRORS, 200: {"content": {"application/octet-stream": {}}}})
def render_revision_artifact(revision: str, name: str, app: Application = Depends(application), inline: bool = False):
    _check_revision(revision)
    _safe_name(name)
    with translate():
        return _file(bridge.render_revision_artifact(app.config, app.profile_id, app.job_id, revision, name),
                     bridge.render_revision_artifact_name(app.config, app.profile_id, app.job_id, revision, name),
                     inline=inline)


# --- every revision, newest first ---------------------------------------------------------


@router.get("/profiles/{profile_id}/applications/{job_id}/revisions", response_model=s.RevisionTimeline,
            responses=_ERRORS)
def revision_timeline(app: Application = Depends(application)):
    """Claim and render revisions together, newest first. Also copies any revision that is
    missing from the application's human-friendly ``Revisions`` folder."""
    with translate():
        return {"folder": "Revisions", "revisions": bridge.revision_timeline(app.config, app.profile_id, app.job_id)}


@router.post("/profiles/{profile_id}/applications/{job_id}/revisions/open-folder", response_model=s.FolderOpened,
             responses=_ERRORS)
def open_revisions_folder(app: Application = Depends(application)):
    """Show the application's ``Revisions`` folder in Finder or Explorer. Local only: it opens the
    folder this server resolves, never a path from the request."""
    with translate():
        return {"folder": bridge.open_revisions_folder(app.config, app.profile_id, app.job_id)}


@router.post("/profiles/{profile_id}/applications/{job_id}/revisions/{version}/restore",
             response_model=s.RevisionId, status_code=201, responses=_ERRORS)
def restore_revision(version: str, app: Application = Depends(application)):
    """Save a new revision that copies ``version`` (a revision id, or ``original``). It becomes the
    latest version; nothing is changed or deleted. Free: no model is called."""
    _check_revision(version, original=True)
    with translate():
        return {"revision": bridge.restore_revision(app.config, app.profile_id, app.job_id, version)["id"]}


@router.get("/profiles/{profile_id}/applications/{job_id}/revisions/{revision}/content",
            response_model=s.RevisionContent, responses=_ERRORS)
def revision_content(revision: str, app: Application = Depends(application)):
    """The CV and letter text (and profile snapshot) a revision was rendered from."""
    _check_revision(revision)
    with translate():
        return bridge.revision_content(app.config, app.profile_id, app.job_id, revision)


# --- word diff ----------------------------------------------------------------------------


@router.post("/diff", response_model=s.DiffResponse, responses=_ERRORS)
def diff(body: s.DiffRequest):
    """Word-level before/after segments as plain text (the client escapes them)."""
    with translate():
        return {"segments": bridge.diff_words(body.before, body.after)}


# --- layout preview -----------------------------------------------------------------------

#: Rendered previews awaiting "save", per process: ``preview_id -> (profile, job, pdf, report)``.
_PREVIEWS: "OrderedDict[str, tuple]" = OrderedDict()
_PREVIEWS_LOCK = threading.Lock()
MAX_PREVIEWS = 8


def _preview(app: Application, preview_id: str) -> tuple:
    if not PREVIEW_ID.match(preview_id):
        raise api_error(400, "invalid_preview", "Invalid preview identifier.")
    with _PREVIEWS_LOCK:
        entry = _PREVIEWS.get(preview_id)
    if entry is None or entry[:2] != (app.profile_id, app.job_id):
        raise api_error(404, "unknown_preview", "The preview has expired. Make a new one.")
    return entry


@router.post("/profiles/{profile_id}/applications/{job_id}/layout-preview", response_model=s.LayoutPreview,
             responses=_ERRORS)
def layout_preview(app: Application = Depends(application)):
    """Render a balanced-layout preview of the saved CV. Free; writes nothing."""
    with translate():
        pdf, report = bridge.preview_saved_cv_layout(app.config, app.profile_id, app.job_id)
        rows = bridge.layout_comparison_rows(report)
    preview_id = uuid.uuid4().hex
    with _PREVIEWS_LOCK:
        _PREVIEWS[preview_id] = (app.profile_id, app.job_id, pdf, report)
        while len(_PREVIEWS) > MAX_PREVIEWS:
            _PREVIEWS.popitem(last=False)
    return {
        "preview_id": preview_id,
        "pdf_url": f"{PREFIX}/profiles/{app.profile_id}/applications/{app.job_id}/layout-preview/{preview_id}/pdf",
        "report": report, "rows": rows,
    }


@router.get("/profiles/{profile_id}/applications/{job_id}/layout-preview/{preview_id}/pdf",
            response_class=Response, responses={**_ERRORS, 200: {"content": {"application/pdf": {}}}})
def layout_preview_pdf(preview_id: str, app: Application = Depends(application)):
    _, _, pdf, _ = _preview(app, preview_id)
    return _file(pdf, "cv_layout_preview.pdf", inline=True)


@router.post("/profiles/{profile_id}/applications/{job_id}/layout-preview/{preview_id}/save",
             response_model=s.LayoutPreviewSaved, status_code=201, responses=_ERRORS)
def save_layout_preview(preview_id: str, app: Application = Depends(application)):
    """Save a checked preview as a separate PDF beside the original (409 if the CV changed)."""
    _, _, pdf, report = _preview(app, preview_id)
    with translate():
        detail = bridge.load_application(app.config, app.profile_id, app.job_id)
        current = bridge.layout_source_revision(detail.get("content") or {}, detail.get("snapshot") or {})
    if report.get("source_revision") != current:
        raise api_error(409, "stale_source", "The saved CV changed. Make a fresh preview before saving.")
    with translate():
        path = bridge.save_cv_layout_preview(app.config, app.profile_id, app.job_id, pdf, report)
    return {"name": Path(path).name}


# --- portal answers -----------------------------------------------------------------------


@router.get("/profiles/{profile_id}/applications/{job_id}/answers", response_model=s.AnswerSheet,
            responses=_ERRORS)
def answers(app: Application = Depends(application)):
    with translate():
        return {**bridge.answers_load(app.config, app.profile_id, app.job_id),
                "max_questions": bridge.answers_max_questions(),
                "max_public_sources": bridge.answers_max_public_sources()}


@router.post("/profiles/{profile_id}/applications/{job_id}/answers/draft", response_model=s.AnswersDraft,
             responses={**_ERRORS, **_PAID, 502: {"model": s.ErrorResponse}})
def draft_answers(body: s.AnswersDraftRequest, app: Application = Depends(application)):
    """**Paid**: draft the given answers with the configured model. Needs ``confirm_paid: true``."""
    require_paid(body.confirm_paid)
    with translate():
        return bridge.answers_draft(
            app.config, app.profile_id, app.job_id, [q.model_dump() for q in body.questions],
            public_sources=[p.model_dump() for p in body.public_sources],
            use_current_profile=body.use_current_profile,
        )


@router.put("/profiles/{profile_id}/applications/{job_id}/answers", response_model=s.AnswersSaved,
            responses=_ERRORS)
def save_answers(body: s.AnswersSaveRequest, app: Application = Depends(application)):
    """Save a new answers revision. A stale ``expected_revision`` or damaged history is a 409."""
    with translate():
        return bridge.answers_save(
            app.config, app.profile_id, app.job_id, expected_revision=body.expected_revision,
            questions=[q.model_dump() for q in body.questions], answers=body.answers,
            public_sources=[p.model_dump() for p in body.public_sources],
        )


@router.post("/answers/split-questions", response_model=s.SplitQuestionsResponse, responses=_ERRORS)
def split_questions(body: s.SplitQuestionsRequest):
    """Split pasted text into questions, each with a fresh id. Pure."""
    with translate():
        questions = bridge.answers_split_pasted(body.text)
        return {"questions": questions, "new_ids": [bridge.answers_new_question_id() for _ in questions]}


@router.post("/answers/public-source", response_model=s.PublicSource, responses=_ERRORS)
def validate_public_source(body: s.PublicSource):
    """Validate a user-pasted public source (the server never fetches it)."""
    with translate():
        return bridge.answers_add_source(body.url, body.snippet)


# --- profile edits ------------------------------------------------------------------------


@router.post("/profiles/{profile_id}/edits/plan", response_model=s.ProfileEditPlanOut, responses=_ERRORS)
def plan_profile_edit(body: s.ProfileEditRequest, who: Candidate = Depends(candidate)):
    """What these operations would change in the profile. Writes nothing."""
    with translate():
        return bridge.plan_profile_edit(who.config, who.profile_id, body.operations).as_dict()


@router.post("/profiles/{profile_id}/edits/apply", response_model=s.ProfileEditResultOut, responses=_ERRORS)
def apply_profile_edit(body: s.ProfileEditApplyRequest, who: Candidate = Depends(candidate)):
    """Write the edit (backup first, atomic). A stale ``expected_base_sha256`` is a 409."""
    if body.expected_base_sha256 is not None:
        with translate():
            plan = bridge.plan_profile_edit(who.config, who.profile_id, body.operations)
        if plan.base_sha256 != body.expected_base_sha256:
            from services.change_guard import MESSAGE

            raise api_error(409, "stale_profile", MESSAGE)
    with translate():
        result = bridge.apply_profile_edit(who.config, who.profile_id, body.operations,
                                           expected_base_sha256=body.expected_base_sha256).as_dict()
    if result.get("backup"):
        result["backup"] = Path(str(result["backup"])).name
    return result


@router.get("/profiles/{profile_id}/sidecars", response_model=s.SidecarsResponse, responses=_ERRORS)
def sidecars(who: Candidate = Depends(candidate)):
    """Read-only status of the writing-voice and guidance files. Never their text."""
    with translate():
        return bridge.profile_sidecar_status(who.config, who.profile_id)


# --- jobs ---------------------------------------------------------------------------------


@router.get("/job-sources", response_model=s.JobSourcesResponse, responses=_ERRORS)
def job_sources():
    with translate():
        return {"sources": bridge.source_coverage()}


def _default_search_limit():
    from models.job import SearchQuery

    return next(f.default for f in dataclasses.fields(SearchQuery) if f.name == "limit")


@router.post("/profiles/{profile_id}/job-search", response_model=s.JobSearchResponse, responses=_ERRORS)
def job_search(body: s.JobSearchRequest, who: Candidate = Depends(candidate)):
    """Search public job sources and rank results for this candidate. Free; no model call."""
    with translate():
        outcome = bridge.search_from_fields(
            who.config, who.profile_id, body.keywords, body.country, body.city, body.remote,
            body.limit if body.limit is not None else _default_search_limit(),
        )
        return outcome.as_dict()
