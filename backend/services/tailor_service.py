"""Generate, review, fit, and persist job application documents.

This module is the orchestration facade. It used to be one 296-line function
that mixed prompt building, LLM calls, validation, retries, file writing and
mirroring (A-3). Those responsibilities now live in:

  * :mod:`services.generation` -- prompts, LLM calls, validation, retries;
  * :mod:`services.application_store` -- the ``outputs/<job_id>/`` folder.

``tailor_documents`` keeps its exact public signature and behaviour, so the API,
the UI, the CLI and every existing test call it unchanged.
"""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from pypdf import PdfReader

from config import Config
from models.profile import Profile
from models.requests import TailorResponse
from models.tailored_output import TailoringExplanation
from renderers import create_latex_renderer, create_docx_renderer
from services.application_store import ApplicationStore, make_job_id
from services.artifact_provenance import record_artifact_provenance
from services.cache_store import (
    CACHE_FORMAT_VERSION,
    CacheEntry,
    GenerationCache,
    cache_key,
    rules_fingerprint,
    serialize_profile_bytes,
)
from services.candidate_guidance import load_candidate_guidance
from services import suggested_claims
from services.generation_progress import (
    CancelToken,
    GenerationCancelled,
    ProgressEvent,
    ProgressReporter,
    bound as bound_progress,
)
from services.pipeline import CoverLetterFailed
from services.pipeline_fingerprint import pipeline_fingerprint
from services.llm_service import LLMService
from services.profile_store import (
    ProfileMismatchError,
    UnknownProfileError,
    resolve_profile_id,
)
from services.generation import (
    MAX_LAYOUT_ATTEMPTS,
    PROMPT_CL_PATH,
    PROMPT_CV_PATH,
    DEFAULT_PROFILE_RULES,
    DocumentGenerator,
    ProfileRules,
    build_context,
    build_cv_prompt,
)
from services.prompts import candidate_guidance_block, pinned_project_clause
from utils.calendar import calendar_zone
from utils.text import slugify

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[2]

#: Kept for backwards compatibility: tests and callers reference these directly.
__all__ = [
    "tailor_documents",
    "prepare_generation",
    "generation_cache_key",
    "PreparedGeneration",
    "GenerationCancelled",
    "CancelToken",
    "parse_json_response",
    "validate_cv",
    "validate_cover_letter",
    "DEFAULT_PROFILE_RULES",
    "ProfileRules",
]


# --- re-exported so existing imports keep working -------------------------------------
# These preserve the public names, and the underscored names the existing test suite
# calls. Each is a thin delegation to services.generation, not duplicated logic.


def parse_json_response(text: str) -> dict:
    """Parse a model response into a document dict."""
    from services.generation import parse_json_response as _parse

    return _parse(text)


def validate_cv(cv, profile, rules: Optional[ProfileRules] = None) -> None:
    """Validate a CV, defaulting to the original candidate's rules."""
    from services.generation import validate_cv as _validate

    return _validate(cv, profile, rules or ProfileRules.from_profile(profile))


def validate_cover_letter(cl, profile) -> None:
    """Validate a cover letter against the profile."""
    from services.generation import validate_cover_letter as _validate

    return _validate(cl, profile)


def count_pdf_pages(pdf_path: Path) -> int:
    """Count pages, treating a missing or empty PDF as an error, never as zero."""
    pages = len(PdfReader(str(pdf_path)).pages)
    if pages < 1:
        raise ValueError("Generated PDF has no pages.")
    return pages


# Underscored aliases retained for the pre-existing tests.
_parse_json_response = parse_json_response
_validate_cv = validate_cv
_validate_cover_letter = validate_cover_letter
_count_pdf_pages = count_pdf_pages


# --- the validated-generation cache (Phase 3, item 5) ----------------------------------
#
# One profile, one posting, one prompt set, one model: the same generation. Repeating it
# used to re-draft from scratch and pay again. What is stored here is only ever a
# *validated* result -- the entry is written after the page-count gate has passed -- and
# it is derived data under ``<store>/cache/<profile_id>/``, so deleting it is always safe.
#
# ``cache_key`` (services.cache_store) is a digest of the bytes the model was shown: the
# serialized profile, the job description plus company/role/country, both prompt files,
# the editorial requirements, the response schemas, the provider and both routed models,
# and the resolved validation rules. ``job_id`` is deliberately absent -- it carries a
# millisecond timestamp, so keying on it would miss every time by construction.


def _source_digest(path: Path) -> str:
    """Hash one prompt file's exact bytes, or its absence.

    Read per call rather than at import: a ``PROMPT_VERSION`` constant would be one
    more thing a prompt edit could forget to bump, and this is what makes "a prompt
    change must not serve a stale document" true by construction rather than by
    discipline. A missing file hashes as ``""`` rather than raising, because the
    pipeline is about to fail loudly on its own when it tries to read the prompt.
    """
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return ""


def _schema_digest() -> str:
    """Hash the response schemas.

    The schema is request metadata, not prompt content, so it is not in either
    prompt file -- but it does change what the model returns, which is exactly what
    the key has to notice. ``RESPONSE_SCHEMAS`` holds ``google.genai`` ``Schema``
    objects, so each is described with ``model_dump``; a schema object that cannot be
    dumped falls back to its ``repr``, which still changes when the schema does.
    """
    from services import generation

    described = {}
    for kind, schema in sorted(generation.RESPONSE_SCHEMAS.items()):
        dump = getattr(schema, "model_dump", None)
        try:
            described[kind] = dump() if callable(dump) else repr(schema)
        except Exception:  # noqa: BLE001 -- a digest must never break generation
            described[kind] = repr(schema)
    return hashlib.sha256(
        json.dumps(described, sort_keys=True, ensure_ascii=False, default=str).encode(
            "utf-8"
        )
    ).hexdigest()


def _cache_root(config: Config) -> Path:
    """Where the cache lives: always inside the private store (ADR 0011).

    **Never the repository.** A cache entry holds the accepted CV and cover letter --
    the same real candidate data ``outputs/`` holds -- so it is subject to the same
    boundary. It is deliberately *not* placed beside ``outputs/`` when the store is not
    authoritative: ``<repo>/outputs/`` is gitignored, so a loose ``--profile <path>``
    run writing there is contained, but a sibling ``<repo>/cache/`` would not be
    gitignored and a live evaluation run would drop real documents into the public
    repository's working tree.

    The store root is configuration (ADR 0004) and is available whether or not the
    caller named a profile file, so there is no case that needs a fallback.
    """
    return config.store.root / "cache"


def _cache_read(
    cache: GenerationCache,
    key: str,
    generator: DocumentGenerator,
    work_country: Optional[str],
    company_name: Optional[str],
    role_title: Optional[str],
):
    """The stored entry for ``key``, re-gated -- or ``None`` to generate instead.

    Returning ``None`` is a **miss**, and it covers four cases that all mean the same
    thing to the caller: nothing stored, an unreadable entry, a stored document that
    no longer validates, and a stored document that is not shaped like a document at
    all. Each one falls back to a fresh generation rather than raising, because the
    cache is an optimisation on the generation path -- a cache that can break a run
    that would otherwise have succeeded is worse than no cache.
    """
    entry = cache.get(key)
    if entry is None:
        return None, None, None
    try:
        cv, cl = generator.restore(
            entry.cv, entry.cover_letter, work_country, company_name, role_title
        )
    except (ValueError, TypeError) as error:
        logger.warning(
            "Stored generation %s no longer validates (%s); generating instead.",
            key[:12],
            error,
        )
        return None, None, None
    return cv, cl, entry


def _cache_write(
    cache: GenerationCache,
    key: str,
    cv,
    cl,
    explanation,
    drafts: list,
    usage: dict,
    config: Config,
    calls: Optional[list] = None,
) -> None:
    """Store a validated generation. Best-effort: a failure here never fails the run."""
    cache.put(
        key,
        CacheEntry(
            key=key,
            cv=cv.model_dump(),
            cover_letter=cl.model_dump(),
            tailoring_explanation=explanation,
            drafts=list(drafts),
            usage=usage,
            original_calls=calls if isinstance(calls, list) else None,
            created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            provider=config.provider_name,
            models={
                "cv": config.model_for("cv"),
                "cover_letter": config.model_for("cover_letter"),
                "layout_retry": config.model_for("layout_retry"),
            },
        ),
    )


# --- the inputs a generation is built from ----------------------------------------------
#
# Extracted (WP1) so the pre-run estimate and the cache check build **exactly** the
# prompts and the key a real run would, from one code path. The statements are the
# ones ``tailor_documents`` always ran, in the same order; a test pins the key
# byte-for-byte against the pre-extraction formula.


@dataclass(frozen=True)
class PreparedGeneration:
    """Everything a run sends to the model, and what its cache key is made of."""

    job_description: str
    company_name: Optional[str]
    role_title: Optional[str]
    work_country: Optional[str]
    profile_bytes: str
    guidance: Any
    rules: ProfileRules
    cv_prompt_source: str
    cl_prompt_source: str
    layout_guidance: str
    cv_prompt: str
    cl_prompt: str


def prepare_generation(
    config: Config,
    resolved_profile_id: str,
    profile: Profile,
    job_description: str,
    *,
    company_name: Optional[str] = None,
    role_title: Optional[str] = None,
    work_country: Optional[str] = None,
    rules: Optional[ProfileRules] = None,
) -> PreparedGeneration:
    """Build the prompts for one generation without calling a model.

    ``job_description`` must already be the validated posting text and
    ``resolved_profile_id`` the fail-closed id; ``tailor_documents`` guarantees both.
    Reads the candidate's private guidance and writing voice, so a malformed file
    fails here -- before any paid call -- exactly as it always did.
    """
    work_country = (work_country or "").strip() or None
    # The profile is serialized exactly once per application, and those **same bytes**
    # are used twice: they are emitted into the prompt context, and they are hashed
    # into the cache key. One string, so the key cannot describe a prompt the model
    # was not shown.
    profile_bytes = serialize_profile_bytes(profile)
    guidance = load_candidate_guidance(config, resolved_profile_id)
    effective_rules = rules or ProfileRules.from_profile(profile)
    cv_prompt_source = PROMPT_CV_PATH.read_text(encoding="utf-8")
    cl_prompt_source = PROMPT_CL_PATH.read_text(encoding="utf-8")
    # Keep provider inputs identical when a private clause is already in the brief.
    cv_prompt_source += candidate_guidance_block(guidance.cv, existing=cv_prompt_source)
    cl_prompt_source += candidate_guidance_block(guidance.cover_letter, existing=cl_prompt_source)
    layout_guidance = candidate_guidance_block(
        guidance.layout, existing=pinned_project_clause(effective_rules)
    )
    from services.writing_voice import writing_voice_context

    # Hash the exact effective letter brief, including optional private voice guidance.
    # Changing voice must invalidate a prior draft just as changing the prompt does.
    cl_prompt_source += writing_voice_context(config, resolved_profile_id)
    context = build_context(
        job_description,
        profile,
        company_name,
        role_title,
        work_country,
        profile_bytes=profile_bytes,
    )
    return PreparedGeneration(
        job_description=job_description,
        company_name=company_name,
        role_title=role_title,
        work_country=work_country,
        profile_bytes=profile_bytes,
        guidance=guidance,
        rules=effective_rules,
        cv_prompt_source=cv_prompt_source,
        cl_prompt_source=cl_prompt_source,
        layout_guidance=layout_guidance,
        cv_prompt=build_cv_prompt(cv_prompt_source, context),
        cl_prompt=cl_prompt_source + context,
    )


def generation_cache_key(prepared: PreparedGeneration, config: Config) -> str:
    """The cache key of a prepared generation (ADR 0015/0029). Unchanged by WP1."""
    return cache_key(
        profile_bytes=prepared.profile_bytes,
        job_description=prepared.job_description,
        company_name=prepared.company_name,
        role_title=prepared.role_title,
        work_country=prepared.work_country,
        prompt_cv=prepared.cv_prompt_source,
        prompt_cl=prepared.cl_prompt_source,
        prompt_layout=prepared.layout_guidance,
        prompt_version=_source_digest(PROMPT_CV_PATH),
        schema_version=_schema_digest(),
        provider=config.provider_name,
        model_cv=config.model_for("cv"),
        model_cl=config.model_for("cover_letter"),
        rules_fingerprint=rules_fingerprint(prepared.rules),
        format_version=CACHE_FORMAT_VERSION,
        pipeline_version=pipeline_fingerprint(),
    )


def generation_cache(config: Config, resolved_profile_id: str) -> GenerationCache:
    """The candidate's generation cache (read-only use is free and writes nothing)."""
    return GenerationCache(_cache_root(config) / resolved_profile_id)


# --- orchestration --------------------------------------------------------------------


def _stop_metadata(error: BaseException) -> dict:
    """Extra failure-manifest fields for a cancelled run; empty for a real failure.

    The manifest keeps ``status: failed`` -- an unfinished run is not a usable
    application, and every reader already handles that status -- and adds
    ``cancelled: true`` so the library can say why.
    """
    return {"cancelled": True} if isinstance(error, GenerationCancelled) else {}


def _report_stop(progress: ProgressReporter, error: BaseException, *, job_id, drafts_saved):
    """Emit the terminal ``failed``/``cancelled`` event, and annotate a cancel."""
    spend = progress.spend()
    if isinstance(error, GenerationCancelled):
        error.spend = spend
        error.job_id = job_id
        error.drafts_saved = drafts_saved
        progress.emit(
            "cancelled",
            stage=error.stage,
            label="Cancelled",
            spend=spend,
            data={"job_id": job_id, "drafts_saved": drafts_saved, "message": str(error)},
        )
        return
    progress.emit(
        "failed",
        spend=spend,
        data={
            "job_id": job_id,
            "drafts_saved": drafts_saved,
            "error": f"{type(error).__name__}: {error}",
        },
    )



def tailor_documents(
    job_description: str,
    profile: Profile,
    company_name: Optional[str] = None,
    role_title: Optional[str] = None,
    status_callback: Optional[Callable[[str], None]] = None,
    work_country: Optional[str] = None,
    config: Optional[Config] = None,
    rules: Optional[ProfileRules] = None,
    profile_id: Optional[str] = None,
    use_cache: bool = True,
    service: Optional["LLMService"] = None,
    *,
    balance_cv_pages: bool = False,
    progress_callback: Optional[Callable[[ProgressEvent], None]] = None,
    cancel_token: Optional[CancelToken] = None,
) -> TailorResponse:
    """Produce a two-page CV and a one-page cover letter, and persist them.

    ``profile_id`` names the candidate whose folder receives the output and is
    resolved **first**, so a call with no candidate fails before any paid work
    (ADR 0003). It may be passed directly, or configured on ``config``; there is no
    default and no inference from the profile object.

    ``use_cache=False`` re-drafts even when an identical validated generation is
    already stored -- the escape hatch for "the stored one is fine, but I want a
    fresh draft". It affects reading only: the fresh result is still stored.

    Raises ValueError when the job description is empty, when a document cannot be
    validated within three attempts, or when the CV will not fit two pages. In every
    failure case the editable drafts are written and a failure manifest recorded.

    ``progress_callback`` receives structured :class:`ProgressEvent` objects alongside
    the unchanged ``status_callback`` strings (WP1). ``cancel_token`` is checked before
    each paid provider call and each layout attempt; once set, the run raises
    :class:`GenerationCancelled` without making another call, keeps whatever it had
    already saved, and records the spend on the exception. Both default to whatever
    :func:`services.generation_progress.observe` bound, else nothing.
    """
    if not job_description or not job_description.strip():
        raise ValueError("Job description is empty.")
    from services.posting import validate_posting

    job_description = validate_posting(job_description, min_length=0)

    # Resolved at call time (never at import), so the model, key and output path can
    # differ per invocation -- and one test can override another's environment.
    #
    # ``service`` may be supplied by the caller, and that is what makes **failed** runs
    # auditable. The service accumulates the money actually spent, so a caller that
    # owns the object can still read it after this function raises; without that, a run
    # that made several paid calls and then failed the gate reports a cost of zero, and
    # a model that never succeeds looks free. Only the object is injected -- the
    # provider, routing and key are still resolved from ``config`` here.
    if service is None:
        if config is None:
            config = Config.from_env(
                load_env_file=False, overrides={"project_root": PROJECT_ROOT}
            )
            # Constructed with no arguments so an injected double can stand in for it.
            service = LLMService()
        else:
            service = LLMService(config=config)

    # Fail closed, and fail *early*: an unresolvable candidate must cost nothing and
    # must not leave a half-written folder behind.
    resolved_profile_id = resolve_profile_id(config, profile_id)
    calendar_zone(config.timezone_name)

    ambient_callback, ambient_token = bound_progress()
    progress = ProgressReporter(
        progress_callback if progress_callback is not None else ambient_callback,
        cancel_token if cancel_token is not None else ambient_token,
        service=service,
        config=config,
    )

    # A well-formed id is not the same as a real one. Without this check a typo would
    # happily create `outputs/typo/...` and generate documents for an unnamed
    # candidate -- the exact silent failure ADR 0003 exists to prevent. The check is
    # skipped only when the caller named an explicit profile file, because then the
    # profile did not come from the store and there is no store entry to match.
    store = config.store
    if config.profile_path is None:
        # A well-formed id is not the same as a real one. Without this check a typo
        # would happily create outputs/typo/... and generate documents for an unnamed
        # candidate -- the exact silent failure ADR 0003 exists to prevent.
        if not store.exists(resolved_profile_id):
            raise UnknownProfileError(store.unknown_message(resolved_profile_id))

        # The id and the profile are separate arguments, so nothing stops a caller
        # pairing one candidate's id with another's profile -- which files those
        # documents under the wrong person, silently and irreversibly. Where the
        # store holds that id, the stored profile is authoritative and the supplied
        # one must be that same person.
        #
        # Only the *name* is compared, deliberately. A caller may legitimately pass a
        # profile it has edited in memory -- several tests do, and a future UI might
        # let a user preview an edit before saving it. Comparing whole identity
        # objects would reject those correct cases (a changed ``visa_status`` is not
        # cross-contamination); comparing full names catches the case that matters,
        # two different people under one id.
        stored = store.load(resolved_profile_id)
        if stored.identity.full_name != profile.identity.full_name:
            raise ProfileMismatchError(
                f"The profile for {resolved_profile_id!r} is "
                f"{stored.identity.full_name!r}, but the profile passed in is "
                f"{profile.identity.full_name!r}. Refusing to file one candidate's "
                "documents under another candidate's id. Load the profile from the "
                "store (`config.load_profile()`), or use that candidate's own id."
            )

    progress.stage("reading_posting", characters=len(job_description))
    prepared = prepare_generation(
        config,
        resolved_profile_id,
        profile,
        job_description,
        company_name=company_name,
        role_title=role_title,
        work_country=work_country,
        rules=rules,
    )
    work_country = prepared.work_country
    guidance = prepared.guidance
    cv_prompt = prepared.cv_prompt
    cl_prompt = prepared.cl_prompt

    generator = DocumentGenerator(
        service=service, profile=profile, rules=prepared.rules, status_callback=status_callback,
        layout_guidance=prepared.layout_guidance, progress=progress,
    )

    # The job folder is rooted in the *store* when the store is authoritative. ADR 0011
    # puts real candidate data outside the public repository, so writing documents to
    # <repo>/outputs/ would contradict the privacy model even though that path is
    # gitignored: a stray `git add -f`, a backup or an archive would publish them.
    # A loose `--profile <path>` names no store, so it keeps the repository root.
    #
    # ``ApplicationStore`` appends the candidate segment itself, so it takes the
    # parent of ``ProfileStore.outputs_dir()`` -- passing the per-profile directory
    # would nest the id twice.
    #
    # **``config.outputs_dir`` is NOT consulted here, and that is deliberate.** It is
    # the *mirror* destination -- ``ApplicationStore.mirror`` copies documents there --
    # not the primary output root. Using it as the root would move where a normal run
    # writes whenever a user configured mirroring, which is a behaviour change dressed
    # as a fix. A caller that wants output somewhere else roots the **store** there
    # (``profile_store_dir``), which is the supported way to relocate generated
    # documents and is what the evaluation suite does.
    outputs_root = (
        config.store.outputs_dir(resolved_profile_id).parent
        if config.profile_path is None
        else PROJECT_ROOT / "outputs"
    )

    # --- the cache lookup happens before any paid call ---------------------------------
    # Read before the folder is created, so a hit and a miss leave the same footprint
    # on the store and the cache never depends on a job folder existing. A cold cache
    # reads nothing and writes nothing here: the entry is written only once a
    # *validated* result exists (see below), which is what keeps this item's call
    # counts identical to the pre-item baseline.
    key = generation_cache_key(prepared, config)
    cache = generation_cache(config, resolved_profile_id)
    entry = None
    cv = cl = explanation = None
    if use_cache:
        progress.stage("checking_cache")
        cv, cl, entry = _cache_read(
            cache, key, generator, work_country, company_name, role_title
        )
    progress.emit(
        "cache",
        data={
            "hit": entry is not None,
            "requested": bool(use_cache),
            "reason": (
                "stored generation reused"
                if entry is not None
                else ("no usable stored generation" if use_cache else "fresh draft requested")
            ),
            "original_created_at": entry.created_at if entry is not None else None,
        },
    )

    if entry is not None:
        # A hit makes no paid call, so its first cancel point would otherwise be the
        # layout loop -- after a folder exists. Stop here instead, leaving nothing.
        try:
            progress.check_cancel("layout_attempt")
        except GenerationCancelled as error:
            _report_stop(progress, error, job_id=None, drafts_saved=False)
            raise

    def failure_metadata():
        records = getattr(service, "call_records", [])
        records = records if isinstance(records, list) else []
        token_usage = service.calculate_token_usage(
            **generator.usage_kwargs()
        ).model_dump()
        if records:
            # The cap can stop a received reply before the generator counts it.
            for prefix, task in (("cv", "cv"), ("cl", "cover_letter")):
                selected = [
                    r
                    for r in records
                    if (r.get("task") == "cover_letter") == (task == "cover_letter")
                ]
                token_usage[prefix + "_input_tokens"] = sum(
                    r.get("input_tokens", 0) for r in selected
                )
                token_usage[prefix + "_output_tokens"] = sum(
                    r.get("output_tokens", 0) for r in selected
                )
                token_usage[prefix + "_attempts"] = len(selected)
            token_usage["total_tokens"] = sum(
                r.get("input_tokens", 0) + r.get("output_tokens", 0) for r in records
            )
        sources = {r.get("cost_source") for r in records}
        return {
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "provider": config.provider_name,
            "models": {
                task: config.model_for(task)
                for task in ("cv", "cover_letter", "layout_retry")
            },
            "calls": records,
            "cache_hit": entry is not None,
            "token_usage": token_usage,
            "cost_source": (
                "mixed" if len(sources) > 1 else next(iter(sources), "not recorded")
            ),
        }

    #: Set when the CV validated but the letter did not: the run keeps the CV and the
    #: application is saved without a letter, which can be drafted later on its own.
    letter_error: Optional[str] = None
    if entry is None:
        try:
            cv, cl, explanation = generator.generate_pair(
                cv_prompt,
                cl_prompt,
                work_country=work_country,
                company_name=company_name,
                role_title=role_title,
            )
        except CoverLetterFailed as failed_letter:
            cv, cl, explanation = failed_letter.cv, None, failed_letter.explanation
            letter_error = str(failed_letter)
            logger.warning("Cover letter failed; keeping the valid CV: %s", letter_error)
        except Exception as error:
            # Validation/provider failures can happen before renderable content exists.
            # Preserve raw drafts and received replies without claiming a usable CV.
            #
            # A cancel before the first paid call has nothing to preserve, so it leaves
            # no folder behind (nothing was bought, nothing is lost).
            if isinstance(error, GenerationCancelled) and not generator.drafts:
                _report_stop(progress, error, job_id=None, drafts_saved=False)
                raise
            failed_id = make_job_id(
                company_name or "incomplete",
                role_title or "application",
                slugify,
                profile_id=resolved_profile_id,
                timezone_name=config.timezone_name,
            )
            failed = ApplicationStore(
                outputs_root=outputs_root,
                job_id=failed_id,
                profile_id=resolved_profile_id,
            )
            drafts_saved = False
            try:
                failed.create(profile.model_dump(), job_description)
                failed.save_drafts(generator.drafts)
                drafts_saved = True
                failed.save_failure(
                    str(error), [], **failure_metadata(), **_stop_metadata(error)
                )
            except (OSError, ValueError):
                logger.warning(
                    "Could not persist failed generation audit trail.", exc_info=True
                )
            _report_stop(progress, error, job_id=failed_id, drafts_saved=drafts_saved)
            raise
    else:
        explanation = entry.tailoring_explanation
        if status_callback:
            status_callback("Reusing a stored generation for this exact posting.")

    job_id = make_job_id(
        company_name or (cl.company_name if cl else None) or "application",
        role_title or (cl.role_title if cl else None) or "cv",
        slugify,
        profile_id=resolved_profile_id,
        timezone_name=config.timezone_name,
    )
    applications = ApplicationStore(
        outputs_root=outputs_root, job_id=job_id, profile_id=resolved_profile_id
    )
    applications.create(profile.model_dump(), job_description)
    # On a hit the restored responses are the audit trail; on a miss the generator's own.
    # ``drafts`` therefore has two sources, and this is the single place they are
    # chosen, so the folder is written identically either way.
    drafts = entry.drafts if entry is not None else generator.drafts
    applications.save_drafts(drafts)
    suggested_claims.store_from_response(
        applications.source_folder, profile,
        generator.suggested_claims_raw if entry is None
        else suggested_claims.suggestions_from_drafts(entry.drafts),
    )

    latex = create_latex_renderer(
        outputs_dir=str(applications.job_folder), timezone_name=config.timezone_name,
        extra_acronyms=guidance.acronyms,
    )
    docx = create_docx_renderer(
        outputs_dir=str(applications.job_folder), timezone_name=config.timezone_name
    )
    position = role_title or (cl.role_title if cl else None)
    page_count = 0
    history = []
    layout_options = {"balance_cv_pages": True} if balance_cv_pages else {}

    def save_content() -> None:
        applications.save_content(
            {
                "company_name": company_name or (cl.company_name if cl else None),
                "role_title": position,
                "work_country": work_country,
                "cv": cv.model_dump(),
                "cover_letter": cl.model_dump() if cl else None,
            }
        )

    try:
        for attempt in range(MAX_LAYOUT_ATTEMPTS):
            progress.check_cancel("layout_attempt")
            progress.stage(
                "layout_attempt", attempt=attempt + 1, max_attempts=MAX_LAYOUT_ATTEMPTS,
            )
            save_content()
            cv_path = latex.render_cv(cv, profile, job_position=position, **layout_options)
            page_count = count_pdf_pages(Path(cv_path))
            history.append(page_count)
            progress.stage(
                "layout_attempt", attempt=attempt + 1, max_attempts=MAX_LAYOUT_ATTEMPTS,
                label=f"CV is {page_count} page{'s' if page_count != 1 else ''}",
                page_count=page_count, fits=page_count <= 2,
            )
            if page_count <= 2:
                break
            if attempt == MAX_LAYOUT_ATTEMPTS - 1:
                raise ValueError(
                    f"CV is still {page_count} pages after four layout attempts. "
                    f"Editable drafts are saved at {applications.source_folder}; generation "
                    "was not marked successful."
                )
            cv, explanation = generator.shorten_cv(
                cv,
                page_count,
                attempt,
                cv_prompt,
                work_country,
                company_name,
                role_title,
                explanation,
            )
        cl_path = cl_pdf_path = cl_pages = None
        if cl is not None:
            progress.stage("rendering_cover_letter")
            cl_path, cl_pdf_path = docx.render_cover_letter(
                cl, profile, job_position=position
            )
            if not cl_pdf_path:
                raise ValueError("Cover-letter PDF rendering failed.")
            cl_pages = count_pdf_pages(Path(cl_pdf_path))
            if cl_pages != 1:
                raise ValueError(
                    f"Cover-letter PDF is {cl_pages} pages; expected one page."
                )
        else:
            progress.stage("rendering_cover_letter", label="Skipped: there is no valid cover letter")
        from renderers.upload_cv import render_upload_cv

        progress.stage("rendering_autofill")
        upload_paths = render_upload_cv(
            cv, profile, applications.job_folder, position, timezone_name=config.timezone_name,
            extra_acronyms=guidance.acronyms,
        )
    except Exception as error:
        # Preserve everything editable, then mark the folder failed explicitly (D-14).
        save_content()
        applications.save_drafts(drafts)
        applications.save_failure(
            str(error), history, **failure_metadata(), **_stop_metadata(error)
        )
        _report_stop(progress, error, job_id=job_id, drafts_saved=True)
        raise

    progress.stage("saving")
    # Separate CV/letter usage and include every review and shortening attempt.
    usage = service.calculate_token_usage(**generator.usage_kwargs())
    explanation_dict = (
        TailoringExplanation.model_validate(explanation).model_dump()
        if isinstance(explanation, dict)
        else None
    )
    # --- store the result, now that it is validated ------------------------------------
    # This is the only place an entry is written, and it is reached only after the
    # page-count gate has passed, so a draft that failed the gate can never become a
    # permanent answer. A hit is not rewritten: it is already stored, byte for byte.
    #
    # On a **hit** the entry records the current run's zero usage, because the stored
    # documents are now what this run produced; keeping the original run's token
    # totals would charge this run for calls it did not make. The cost of the run
    # that originally paid for it is preserved as ``original_usage`` in the same file.
    # A run without a letter is not stored: the cache holds complete generations only,
    # so the next identical request drafts both documents again.
    if entry is None and cl is not None:
        _cache_write(
            cache,
            key,
            cv,
            cl,
            explanation_dict,
            generator.drafts,
            usage.model_dump(),
            config,
            calls=getattr(service, "call_records", None),
        )
    elif entry is not None:
        _cache_write(
            cache,
            key,
            cv,
            cl,
            explanation_dict,
            entry.drafts,
            entry.usage,
            config,
            calls=entry.original_calls,
        )
    result = TailorResponse(
        created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        cache_hit=entry is not None,
        original_usage=entry.usage if entry is not None else None,
        original_calls=(entry.original_calls or []) if entry is not None else [],
        calls=(
            getattr(service, "call_records", [])
            if isinstance(getattr(service, "call_records", []), list)
            else []
        ),
        cost_source=(
            "cache"
            if entry is not None and not getattr(service, "calls_made", 0)
            else (
                "mixed"
                if getattr(service, "reported_calls", 0)
                and getattr(service, "estimated_calls", 0)
                else (
                    "reported"
                    if getattr(service, "reported_calls", 0)
                    else (
                        "estimated"
                        if getattr(service, "estimated_calls", 0)
                        else "not recorded"
                    )
                )
            )
        ),
        job_id=job_id,
        cv_path=str(cv_path),
        **upload_paths,
        cover_letter_path=str(cl_path) if cl_path else None,
        cl_pdf_path=str(cl_pdf_path) if cl_pdf_path else None,
        cover_letter_error=letter_error,
        token_usage=usage,
        cv_page_count=page_count,
        cover_letter_page_count=cl_pages,
        source_path=str(applications.source_folder / "content.json"),
        tailoring_explanation=explanation_dict,
        # Recorded on the **manifest**, not only in the cache entry, so a generated
        # document is attributable from the folder it lives in. Without this the study's
        # reading packet could not be used for the judgement it exists to support: the
        # folder name carries the case and a timestamp, and nothing on disk said which
        # model wrote the document.
        provider=config.provider_name,
        models={
            "cv": config.model_for("cv"),
            "cover_letter": config.model_for("cover_letter"),
            "layout_retry": config.model_for("layout_retry"),
        },
        message=(
            f"CV checked: {page_count} pages. Cover letter: {cl_pages} page, "
            f"{sum(len(p.split()) for p in cl.paragraphs)} words."
            if cl is not None
            else f"CV checked: {page_count} pages. The cover letter could not be drafted, so "
            "this application has no cover letter yet. Draft one from the application's "
            f"Letter tab (paid). Reason: {letter_error}"
        ),
    )
    applications.save_drafts(drafts)
    # Mirroring is read from the config at call time, never at import time.
    mirror = applications.mirror(result, config)
    manifest = result.model_dump()
    saved_content = json.loads(
        (applications.source_folder / "content.json").read_text(encoding="utf-8")
    )
    artifact_scopes = {
        "cv_path": "cv",
        "cv_upload_docx_path": "cv",
        "cv_upload_text_path": "cv",
        "cover_letter_path": "cover_letter",
        "cl_pdf_path": "cover_letter",
    }
    rendered = [
        (Path(manifest[key]), scope)
        for key, scope in artifact_scopes.items()
        if manifest.get(key)
    ]
    manifest["artifact_provenance"] = record_artifact_provenance(
        config.project_root,
        saved_content,
        rendered,
        profile_snapshot=profile.model_dump(),
    )
    applications.save_manifest(manifest, history)
    if mirror is not None:
        applications.save_manifest_copy(mirror)
    progress.emit(
        "done",
        spend=progress.spend(),
        data={
            "job_id": job_id,
            "cache_hit": entry is not None,
            "cost_source": result.cost_source,
            "cv_page_count": page_count,
            "cover_letter_page_count": cl_pages,
            "cover_letter_error": letter_error,
            "cv_page_history": list(history),
            "message": result.message,
        },
    )
    logger.info(
        "Generated %s: %s CV pages; layout history %s; cache %s",
        job_id,
        page_count,
        history,
        "hit" if entry is not None else "miss",
    )
    return result
