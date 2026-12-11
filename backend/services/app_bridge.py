"""UI-facing service helpers: everything the interface needs, and no rules of its own.

This module exists so the UI layer contains **no business logic**. The roadmap's
acceptance criterion for the interface is explicit — *"the UI reuses the same
services as the CLI — no duplicated business rules"* — and the way that is achieved
is by putting every non-presentational decision here, where it can be tested
without a browser or a server.

Three responsibilities, all of them lookups or translations:

1. **Resolve the candidate, fail closed** (ADR 0003). :func:`list_profiles` and
   :func:`load_profile` never default and never guess.
2. **Translate a result into display-ready values.** A cost, a page count, a
   validation message — computed here from the shared services, so the UI cannot
   disagree with the CLI about what a run cost.
3. **Describe what is possible without doing it.** Which profiles exist, whether a
   store is reachable, what a generation would need.

Nothing here performs a paid call. The one function that generates
(:func:`run_generation`) delegates straight to ``services.tailor_service``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from datetime import datetime, timezone
from typing import Callable, List, Optional

from services.profile_store import (
    InvalidProfileIdError,
    ProfileStoreError,
    UnknownProfileError,
    validate_profile_id,
)


@dataclass(frozen=True)
class ProfileOption:
    """One selectable candidate, for the profile picker."""

    profile_id: str
    name: str
    roles: int
    #: Empty when the profile is fine; otherwise why it could not be read.
    problem: str = ""

    @property
    def is_usable(self) -> bool:
        return not self.problem

    def label(self) -> str:
        """How the option reads in a picker."""
        if self.problem:
            return f"{self.profile_id} — unusable: {self.problem}"
        return f"{self.profile_id} — {self.name} ({self.roles} roles)"


def list_profiles(config) -> List[ProfileOption]:
    """Every profile in the store, each annotated with whether it is usable.

    A broken profile is **listed with the reason**, never hidden: a candidate who
    cannot be selected because their file is malformed needs to see that, and a
    picker that silently omits them looks identical to having no profile at all.
    """
    store = config.store
    options: List[ProfileOption] = []
    for profile_id, path in store.iter_profiles():
        try:
            from services.profile_loader import load_profile

            profile = load_profile(str(path))
            options.append(
                ProfileOption(
                    profile_id=profile_id,
                    name=profile.identity.full_name,
                    roles=len(profile.experience),
                )
            )
        except Exception as error:  # noqa: BLE001 - reported, not raised
            options.append(
                ProfileOption(
                    profile_id=profile_id,
                    name="",
                    roles=0,
                    problem=f"{type(error).__name__}: {error}",
                )
            )
    return options


def require_profile_id(config, explicit: Optional[str]) -> str:
    """Resolve the candidate, or raise a message the UI can show verbatim.

    Fail-closed by construction (ADR 0003): an explicit choice wins, then the
    configured default, and there is **no third step** that picks "the only one".
    A single-profile store therefore still requires a selection, which is the whole
    point — the rule exists because the failure it prevents is silent.

    Two distinct checks, because they catch different mistakes:
    :func:`validate_profile_id` rejects a malformed id (so it cannot become a path),
    and :meth:`ProfileStore.exists` rejects a well-formed id that names nobody. The
    second matters here: a picker can be handed a stale id from a saved session, and
    accepting it would let the UI proceed and fail much later, after paid work.
    """
    # A blank string is not a choice. A text input hands back "" when untouched
    # and "   " when cleared, so both must fall through
    # to the configured default rather than being rejected as a bad id. Only a
    # genuinely empty answer -- after stripping -- counts as "no selection".
    explicit = (explicit or "").strip()
    configured = str(getattr(config, "profile_id", None) or "").strip()
    candidate = explicit or configured
    if not candidate:
        known = [
            option.profile_id for option in list_profiles(config) if option.is_usable
        ]
        if known:
            raise InvalidProfileIdError(
                "Choose a profile. CV Tailor never picks one for you, even when "
                f"only one exists. Available: {', '.join(known)}."
            )
        raise InvalidProfileIdError(
            "No profiles exist yet. Create one with `cvtailor profile new <id>`, or "
            "import an existing profile.yaml with `cvtailor profile import <path>`."
        )
    resolved = validate_profile_id(candidate)
    if not config.store.exists(resolved):
        raise UnknownProfileError(config.store.unknown_message(resolved))
    return resolved


def load_profile(config, profile_id: str):
    """Load one profile, raising a message the UI can show."""
    resolved = validate_profile_id(profile_id)
    try:
        return config.store.load(resolved)
    except UnknownProfileError as error:
        raise UnknownProfileError(str(error)) from error


def describe_configuration(config) -> dict:
    """A plain-language summary of what this install can do, for the header.

    Reports facts only. It does not claim generation will succeed: the honest
    statement is whether a key and a model are *configured*, which is different
    from whether the provider will accept them.
    """
    store = config.store
    profiles = list_profiles(config)
    return {
        "store": str(store.root),
        "store_exists": Path(store.root).is_dir(),
        "profile_count": len(profiles),
        "usable_profiles": sum(1 for option in profiles if option.is_usable),
        "configured_profile_id": getattr(config, "profile_id", None),
        "model": getattr(config, "model", None) or getattr(config, "llm_model", None),
        "provider": getattr(config, "provider", None),
    }


# --- generation ---------------------------------------------------------------------------


@dataclass
class GenerationOutcome:
    """What a generation attempt produced, success or failure."""

    ok: bool
    #: Set on success.
    job_id: Optional[str] = None
    job_folder: Optional[Path] = None
    #: Ready-to-display lines describing what happened and what it cost.
    summary: List[str] = field(default_factory=list)
    #: Set on failure: a message safe to show a user.
    error: str = ""
    #: Set on failure: whether the drafts were still saved (they usually are).
    drafts_saved: bool = False
    details: dict = field(default_factory=dict)


def format_cost_breakdown(usage) -> List[str]:
    """Human-readable cost lines, computed from the shared pricing service.

    Deliberately reads ``services.pricing`` rather than holding a table. The old
    UI kept its own copy and it drifted — it still priced a model Phase 1 had
    retired. Sharing the module is what makes the figure shown here and the figure
    the backend charges incapable of disagreeing.
    """
    if usage is None:
        return []
    from services import pricing

    model_name = getattr(usage, "model_name", None) or "unknown"
    provider = getattr(usage, "provider", None) or pricing.DEFAULT_PROVIDER
    total_input = getattr(usage, "cv_input_tokens", 0) + getattr(
        usage, "cl_input_tokens", 0
    )
    total_output = getattr(usage, "cv_output_tokens", 0) + getattr(
        usage, "cl_output_tokens", 0
    )

    lines = [
        f"Input tokens: {total_input:,}",
        f"Output tokens: {total_output:,}",
    ]
    try:
        if pricing.is_priced(model_name, provider):
            tier = pricing.describe_tier(total_input, model_name, provider=provider)
            lines.append(f"Model: {model_name} via {provider} ({tier} tier)")
        else:
            lines.append(
                f"Model: {model_name} via {provider} — not in the verified price "
                "table, so this estimate may be wrong"
            )
    except Exception:  # noqa: BLE001 - a display helper must not break a page
        lines.append(f"Model: {model_name} via {provider}")

    cost = getattr(usage, "estimated_cost_usd", None)
    if cost is not None:
        lines.append(f"Estimated cost: ${cost:.6f}")
    return lines


def run_generation(
    config,
    profile_id: str,
    job_description: str,
    *,
    company: Optional[str] = None,
    role: Optional[str] = None,
    work_country: Optional[str] = None,
    use_cache: bool = True,
    balance_cv_pages: bool = False,
    status: Optional[Callable[[str], None]] = None,
    seed=None,
) -> GenerationOutcome:
    """Generate documents for one posting, in-process.

    ``seed`` (an :class:`services.application_seed.ApplicationSeed`, web UI only) is
    written into the application folder as soon as the run creates it: the posting's
    provenance, pasted portal questions, or an answers-only application's carried answers.

    Calls :func:`services.tailor_service.tailor_documents` directly rather than
    going through the HTTP API: the UI and the API are both interfaces over the
    same service, and routing through the network would add a failure mode without
    adding a capability.

    Every failure is converted into a message rather than a traceback, because the
    UI's job is to explain, and a stack trace in a browser helps nobody.
    """
    from services.application_seed import seeding
    from services.tailor_service import tailor_documents

    def report(message: str) -> None:
        if status:
            status(message)

    try:
        profile = load_profile(config, profile_id)
    except (ProfileStoreError, ValueError) as error:
        return GenerationOutcome(ok=False, error=str(error))

    if not job_description or not job_description.strip():
        return GenerationOutcome(
            ok=False,
            error="Paste the job description first — there is nothing to tailor to.",
        )

    from services.posting import validate_posting

    try:
        job_description = validate_posting(job_description)
    except ValueError as error:
        return GenerationOutcome(ok=False, error=str(error))

    before = {a["job_id"] for a in list_applications(config, profile_id, limit=None)}
    layout_options = {"balance_cv_pages": True} if balance_cv_pages else {}
    try:
        with seeding(seed):
            result = tailor_documents(
                job_description=job_description,
                profile=profile,
                company_name=company or None,
                role_title=role or None,
                work_country=work_country or None,
                status_callback=report,
                config=config,
                profile_id=profile_id,
                use_cache=use_cache,
                **layout_options,
            )
    except Exception as error:  # noqa: BLE001 - converted for display
        return GenerationOutcome(
            ok=False,
            error=f"{type(error).__name__}: {error}",
            drafts_saved=bool(
                [
                    a
                    for a in list_applications(config, profile_id, limit=None)
                    if a["job_id"] not in before
                    and (Path(a["path"]) / "source" / "drafts.json").is_file()
                ]
            ),
            details={
                "applications": [
                    a["job_id"]
                    for a in list_applications(config, profile_id, limit=None)
                    if a["job_id"] not in before
                ]
            },
        )

    summary = []
    message = getattr(result, "message", None)
    if message:
        summary.append(message)
    summary.extend(format_cost_breakdown(getattr(result, "token_usage", None)))

    return GenerationOutcome(
        ok=True,
        job_id=getattr(result, "job_id", None),
        job_folder=job_folder(config, profile_id, getattr(result, "job_id", None)),
        summary=summary,
    )


def run_job_search(
    config,
    profile_id: str,
    query,
    *,
    preferences=None,
    sources=None,
    include_ineligible: bool = False,
):
    """Search public job sources and rank the results. Free: no key, no LLM call.

    Delegates entirely to :func:`services.job_search.search_jobs`, so the interface
    cannot apply different ranking or deduplication rules from the CLI. The profile
    is loaded here rather than passed in, because a search is *for* a candidate:
    ranking uses their skills and languages, and the sweep record is filed under
    their id (ADR 0003).
    """
    from services.job_connectors import build_default_sources
    from services.job_search import search_jobs

    profile = load_profile(config, profile_id)
    return search_jobs(
        sources if sources is not None else build_default_sources(),
        profile,
        query,
        preferences=preferences,
        store_root=config.profile_store_dir,
        profile_id=profile_id,
        include_ineligible=include_ineligible,
    )


def job_folder(config, profile_id: str, job_id: Optional[str]) -> Optional[Path]:
    """Where one application's documents live, or ``None`` when it cannot be known."""
    if not job_id:
        return None
    try:
        resolved = validate_profile_id(profile_id)
    except InvalidProfileIdError:
        return None
    return config.store.outputs_dir(resolved) / job_id


def list_artifacts(folder: Optional[Path]) -> List[dict]:
    """The downloadable files in one application folder, newest naming first.

    Returns plain dicts so the UI can render them without importing a model. Types
    are inferred from the extension, which is enough to pick a download button and
    to tell a browser what the file is.
    """
    if not folder or not Path(folder).is_dir():
        return []
    kinds = {
        ".pdf": "application/pdf",
        ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ".json": "application/json",
        ".txt": "text/plain",
    }
    from services.sync_conflicts import is_sync_conflict, sibling_names

    artifacts = []
    names = sibling_names(Path(folder))
    for path in sorted(Path(folder).iterdir()):
        if (
            not path.is_file()
            or path.suffix.lower() not in kinds
            or is_sync_conflict(path.name, names)
            or not path.resolve().is_relative_to(Path(folder).resolve())
        ):
            continue
        artifacts.append(
            {
                "name": path.name,
                "path": str(path),
                "size_kb": round(path.stat().st_size / 1024, 1),
                "mime": kinds[path.suffix.lower()],
                "kind": path.suffix.lower().lstrip("."),
            }
        )
    return artifacts


def _recent_folders(config, profile_id):
    from services.sync_conflicts import is_conflict_folder

    resolved = validate_profile_id(profile_id)
    outputs = config.store.outputs_dir(resolved)
    if not outputs.is_dir():
        return []
    return sorted(
        (
            entry
            for entry in outputs.iterdir()
            if entry.is_dir() and entry.resolve().parent == outputs.resolve()
            and not is_conflict_folder(entry.name)
        ),
        key=lambda entry: entry.stat().st_mtime,
        reverse=True,
    )


def list_applications(config, profile_id: str, limit: Optional[int] = 20) -> List[dict]:
    """Recent applications for one candidate, newest first."""
    return [
        {
            "job_id": folder.name,
            "path": str(folder),
            "artifacts": list_artifacts(folder),
            "has_content": (folder / "source" / "content.json").is_file(),
        }
        for folder in _recent_folders(config, profile_id)[:limit]
    ]


def load_application(config, profile_id, job_id, *, include_quality=False):
    from services.application_review import load_review

    detail = load_review(
        config, profile_id, job_id, include_quality=include_quality
    )
    detail["artifacts"] = list_artifacts(Path(detail["path"]))
    return detail


def check_word_layout(config, profile_id, job_id):
    from services.application_review import check_saved_word_layout

    return check_saved_word_layout(config, profile_id, job_id)


def application_library(config, profile_id):
    """All saved applications with human labels, including partial historical runs."""
    from services.application_review import load_application_summary

    records = []
    for folder in _recent_folders(config, profile_id):
        try:
            records.append(load_application_summary(config, profile_id, folder.name))
        except (OSError, ValueError):
            continue
    return records


def set_application_stage(config, profile_id, job_id, stage, *, expected_version=None):
    """Save the candidate's stage for one application. Metadata only; free and offline."""
    from services.application_review import application_folder
    from services.application_stage import write_stage

    return write_stage(application_folder(config, profile_id, job_id), stage, expected_version=expected_version)


def application_versions(config, profile_id, job_id) -> dict:
    """Content hashes a client sends back with a save (S5): the application's editable files and the profile."""
    from services.application_review import application_folder
    from services.change_guard import application_version, version_of

    return {
        "application": application_version(application_folder(config, profile_id, job_id)),
        "profile": version_of(config.store.profile_path(profile_id)),
    }


def _guard_application(config, profile_id, job_id, expected_version=None, expected_profile_version=None):
    from services.application_review import application_folder
    from services.change_guard import application_files, require

    require(expected_version, *application_files(application_folder(config, profile_id, job_id)))
    require(expected_profile_version, config.store.profile_path(profile_id))


def library_health(config, profile_id):
    """Per-application health, page counts and cost for the Library. Free, offline, read-only."""
    from services.application_health import application_health

    return application_health(config, profile_id, load_profile(config, profile_id))


def desk_items(config, profile_id, health=None):
    """What needs the candidate: suggestions to review, stale applications, unanswered questions."""
    from services.application_health import desk_items as items

    return items(config, profile_id, library_health(config, profile_id) if health is None else health)


def model_options(config):
    from evaluation.curated_models import curated_models

    return (
        [model for model in curated_models()]
        if config.provider_name == "openrouter"
        else []
    )


def generation_config(config, selected):
    if not selected:
        return config
    if selected not in {m.id for m in model_options(config)}:
        raise ValueError("Choose a model from the curated catalogue.")
    return config.with_overrides(model=selected, task_models={})


def preflight(config):
    from cli.commands.doctor import check_pdflatex

    return {
        "key_configured": config.has_api_key,
        "models": {
            t: config.model_for(t) for t in ("cv", "cover_letter", "layout_retry")
        },
        "pdf_engine": check_pdflatex().status == "ok",
    }


def posting_handoff(job):
    """Transfer only published text and metadata, without fetching or generating."""
    known_country = job.country.value if job.country.is_verified else ""
    return {
        "job_description": job.description or "",
        "company": job.company,
        "role": job.title,
        "work_country": known_country or "",
        "provenance": {
            "url": job.url,
            "source": job.source,
            "posted_at": job.posted_at.isoformat() if job.posted_at else None,
            "transferred_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        },
    }


def document_label(name):
    if name.startswith("cv_balanced_") and name.endswith(".pdf"):
        return f"Balanced CV · {name.removeprefix('cv_balanced_').removesuffix('.pdf')} · PDF"
    if Path(name).stem.lower().endswith('_upload'):
        return f"CV for autofill · {Path(name).suffix.lstrip('.').upper()}"
    suffix = Path(name).suffix.lstrip(".").upper()
    lower = name.lower()
    kind = (
        "Cover letter"
        if "cover" in lower or "letter" in lower
        else "CV" if "cv" in lower else Path(name).stem.replace("_", " ")
    )
    return f"{kind} · {suffix}"


def export_upload_cv(config, profile_id, job_id):
    from services.upload_cv import export_saved_upload_cv

    return export_saved_upload_cv(config, profile_id, job_id)


def read_artifact(config, profile_id, job_id, name):
    from services.application_review import application_folder

    folder = application_folder(config, profile_id, job_id)
    if name not in {a["name"] for a in list_artifacts(folder)}:
        raise ValueError("Document not found in this application.")
    return (folder / name).read_bytes()


def saved_posting(config, profile_id, job_id):
    from services.application_review import application_folder, read_saved_posting

    folder = application_folder(config, profile_id, job_id)
    return read_saved_posting(folder) or "No posting was saved."


def save_posting_provenance(config, profile_id, job_id, provenance, *, strict=False):
    """Persist known source metadata beside the accepted input, never in the profile.

    The URL must be ``http(s)`` and dates ISO dates. With ``strict`` (the web API) a bad field
    raises ``ValueError``; otherwise it is left out and the rest is kept.
    Returns what was stored.
    """
    from services.application_review import application_folder
    from services.posting import clean_posting_provenance, write_posting_provenance

    folder = application_folder(config, profile_id, job_id)
    cleaned = clean_posting_provenance(provenance, drop_invalid=not strict)
    write_posting_provenance(folder / "source", cleaned)
    return cleaned


def source_coverage():
    from services.job_connectors import build_default_sources

    return [
        f"{source.name} · configured public-source connector"
        for source in build_default_sources()
    ]


def search_from_fields(config, profile_id, keywords, country, city, remote, limit, include_ineligible=False):
    from models.job import SearchQuery
    from services.job_match import MatchPreferences

    profile = load_profile(config, profile_id)
    query = SearchQuery(
        keywords=keywords or None,
        country=country or None,
        city=city or None,
        remote=True if remote else None,
        limit=limit,
    )
    if country and country.strip() and query.country is None:
        raise ValueError("Unknown search country. Supply a supported country name or code.")
    return run_job_search(
        config,
        profile_id,
        query,
        preferences=MatchPreferences.from_profile(
            profile, keywords=tuple(keywords.split()) if keywords else ()
        ),
        include_ineligible=include_ineligible,
    )


def setup_checks(config):
    from cli.commands import doctor

    return [
        check.as_dict()
        for check in (
            doctor.check_python(),
            doctor.check_venv(config.project_root),
            doctor.check_store(config),
            doctor.check_profile(config),
            doctor.check_timezone(config.timezone_name),
            doctor.check_templates(config.project_root),
            doctor.check_pdflatex(),
            doctor.check_outputs(config),
            doctor.check_api_key(config, verify=False),
        )
    ]


def initial_gui_profile(config, available_ids):
    from services.gui_preferences import initial_profile

    return initial_profile(config, available_ids)


def remember_gui_profile(config, profile_id):
    from services.gui_preferences import remember_profile

    return remember_profile(config, profile_id)


# --- confirm-first suggested claims (WP9) -------------------------------------------------


def _claims_content(config, profile_id, job_id) -> Path:
    from services.application_review import application_folder

    return application_folder(config, profile_id, job_id) / "source" / "content.json"


def claims_for(config, profile_id, job_id) -> List[dict]:
    """The application's suggested claims with 1-based ``number``; empty for older runs."""
    from services.suggested_claims import load_suggestions

    record = load_suggestions(_claims_content(config, profile_id, job_id))
    return [{"number": n, **item} for n, item in enumerate(record["suggestions"], 1)]


def plan_claims(config, profile_id, job_id, numbers, *, edits=None):
    """Exactly what accepting ``numbers`` would change in the profile. Writes nothing."""
    from services.claim_acceptance import accept_suggestions

    return accept_suggestions(
        _claims_content(config, profile_id, job_id), config.store.profile_path(profile_id),
        list(numbers), expected_profile_id=profile_id, dry_run=True, edits=edits,
    )


def accept_claims(config, profile_id, job_id, numbers, *, edits=None, expected_version=None,
                  expected_profile_version=None):
    """Write the confirmed suggestions into the private profile (after a backup)."""
    from services.claim_acceptance import accept_suggestions

    _guard_application(config, profile_id, job_id, expected_version, expected_profile_version)
    return accept_suggestions(
        _claims_content(config, profile_id, job_id), config.store.profile_path(profile_id),
        list(numbers), expected_profile_id=profile_id, edits=edits,
    )


def reject_claims(config, profile_id, job_id, numbers, *, expected_version=None):
    """Record the selected suggestions as rejected. The profile is not touched."""
    from services.claim_acceptance import reject_suggestions

    _guard_application(config, profile_id, job_id, expected_version)
    return reject_suggestions(_claims_content(config, profile_id, job_id), list(numbers))


def restore_claims(config, profile_id, job_id, numbers):
    """Bring rejected suggestions back to pending ("un-dismiss"). The profile is not touched."""
    from services.claim_acceptance import restore_suggestions

    return restore_suggestions(_claims_content(config, profile_id, job_id), list(numbers))


def undo_claim(config, profile_id, job_id, number, backup, *, force=False):
    """Restore the profile backup written when a suggestion was accepted (backup first, atomic).

    Raises ``ProfileChangedError`` when the profile was edited since, unless ``force``.
    """
    from services.claim_acceptance import undo_accepted_suggestion

    return undo_accepted_suggestion(
        _claims_content(config, profile_id, job_id), config.store.profile_path(profile_id),
        number, backup, expected_profile_id=profile_id, force=force,
    ).as_dict()


def draft_claim(config, profile_id, job_id, number, notes):
    from services.claim_drafting import draft_claim_wording
    from services.provider import build_provider

    claim = next((item for item in claims_for(config, profile_id, job_id)
                  if item["number"] == number and item.get("status", "pending") == "pending"), None)
    if claim is None:
        raise ValueError("This suggestion is no longer pending.")
    source = _application_source(config, profile_id, job_id)
    return draft_claim_wording(
        config, config.store.load(profile_id), claim, notes, build_provider(config),
        on_cost=lambda record: _record_paid(source, "claim_draft", record),
    )


def estimate_cover_letter(config, profile_id, job_id) -> dict:
    """Free: what drafting the missing letter of a CV-only application would cost."""
    from services.cover_letter_draft import estimate_letter

    return estimate_letter(config, profile_id, job_id)


def draft_cover_letter(config, profile_id, job_id) -> dict:
    """**Paid**: draft, check and save the missing letter of a CV-only application."""
    from services.cover_letter_draft import draft_letter

    return draft_letter(config, profile_id, job_id)


def _application_source(config, profile_id, job_id) -> Path:
    from services.application_review import application_folder

    return application_folder(config, profile_id, job_id) / "source"


def _record_paid(source: Path, kind: str, record: dict) -> None:
    """Note a paid draft's cost in its application (append-only), so the month counts it."""
    from services.paid_call_log import safe_record

    safe_record(
        source, kind=kind, cost_usd=record.get("cost_usd"), cost_source=record.get("cost_source", "estimated"),
        provider=record.get("provider"), model=record.get("requested_model") or record.get("model"),
        input_tokens=record.get("input_tokens"), output_tokens=record.get("output_tokens"),
    )


# --- word diff (Review) --------------------------------------------------------------------


def diff_words(before: str, after: str) -> List[dict]:
    """Word-level difference as ``{"op", "before", "after"}`` segments; no markup."""
    from services.text_diff import word_diff

    return word_diff(before, after)


# --- CV layout preview (Documents) ---------------------------------------------------------


def layout_source_revision(content, snapshot) -> str:
    """Fingerprint of the saved CV text and profile snapshot a preview was made from."""
    from services.application_layout_preview import layout_source_revision as revision

    return revision(content, snapshot)


def preview_saved_cv_layout(config, profile_id, job_id):
    """Render a layout preview of the saved CV. Returns ``(pdf_bytes, report)``.

    Raises ``ValueError`` (including when the PDF compiler fails); writes nothing.
    """
    from renderers import LaTeXRendererError
    from services.application_layout_preview import preview_saved_cv_layout as preview

    try:
        return preview(config, profile_id, job_id)
    except LaTeXRendererError as error:
        raise ValueError(str(error)) from error


def save_cv_layout_preview(config, profile_id, job_id, pdf: bytes, report: dict) -> Path:
    """Publish a checked preview beside the original PDF; the original is kept."""
    from services.application_layout_preview import save_cv_layout_preview as save

    return save(config, profile_id, job_id, pdf, report)


def layout_comparison_rows(report: dict) -> List[dict]:
    """``{"label", "page_count", "blank_tails_mm"}`` rows: existing rules first, then preview."""
    from services.application_layout_preview import layout_comparison_rows as rows

    return rows(report)


# --- portal answers editor -----------------------------------------------------------------


def answers_max_questions() -> int:
    from services.portal_answer_editor import MAX_QUESTIONS

    return MAX_QUESTIONS


def answers_max_public_sources() -> int:
    from services.portal_answer_editor import MAX_PUBLIC_SOURCES

    return MAX_PUBLIC_SOURCES


def answers_load(config, profile_id, job_id) -> dict:
    """Saved editor state: ``questions`` (with their ``answer``), ``public_sources``,
    ``revision`` and ``warnings``."""
    from services import portal_answer_editor

    return portal_answer_editor.load_editor(config, profile_id, job_id)


def answers_new_question_id() -> str:
    from services import portal_answer_editor

    return portal_answer_editor.new_question_id()


def answers_split_pasted(text: str) -> List[str]:
    from services import portal_answer_editor

    return portal_answer_editor.split_pasted_questions(text)


def answers_parse_facts(text: str) -> tuple:
    from services import portal_answer_editor

    return portal_answer_editor.parse_confirmed_facts(text)


def answers_snapshot_usable(snapshot) -> bool:
    from services import portal_answer_editor

    return portal_answer_editor.can_use_snapshot(snapshot)


def answers_add_source(url: str, snippet: str) -> dict:
    """A validated public source ``{"url", "snippet"}``; raises ``ValueError``."""
    from services import portal_answer_editor

    return portal_answer_editor.add_public_source(url, snippet)


def answers_draft(config, profile_id, job_id, questions, *, public_sources=(), use_current_profile=False) -> dict:
    """Draft selected answers with the configured model (paid). Raises ``ValueError``."""
    from services import portal_answer_editor

    # Resolved before the paid call, so a missing folder refuses the draft instead of losing it.
    source = _application_source(config, profile_id, job_id)
    result = portal_answer_editor.draft_selected_answers(
        config, profile_id, job_id, questions,
        public_sources=public_sources, use_current_profile=use_current_profile,
    )
    if result.get("usage"):
        _record_paid(source, "answers_draft", result["usage"])
    return result


def answers_estimate(config, profile_id, job_id, questions, *, public_sources=(), use_current_profile=False) -> dict:
    """Free estimate for drafting these questions: tokens, ``cost_usd`` (``None`` when the
    model is unpriced), the cost cap and any ``problems`` that would stop a draft."""
    from services.portal_answer_estimate import estimate_draft
    from services.portal_answer_editor import _question, _sources

    return estimate_draft(
        config, profile_id, job_id, [_question(values) for values in questions],
        public_sources=_sources(public_sources), use_current_profile=use_current_profile,
    )


def answers_save(config, profile_id, job_id, *, expected_revision, questions, answers, public_sources=()) -> dict:
    """Save a new answers revision; returns ``{"revision", "warnings"}``."""
    from services import portal_answer_editor

    return portal_answer_editor.save_editor(
        config, profile_id, job_id, expected_revision=expected_revision,
        questions=questions, answers=answers, public_sources=public_sources,
    )


# --- suggested claims: CV revisions --------------------------------------------------------


def describe_claim_target(attach_to: dict) -> str:
    from services.suggested_claims import describe_target

    return describe_target(attach_to)


def claim_text_limit(attach_to: dict) -> int:
    """Most characters the CV wording may have for this claim (skills are shorter)."""
    from services.suggested_claims import MAX_BULLET_CHARS, MAX_SKILL_CHARS

    return MAX_SKILL_CHARS if attach_to["type"] == "skill" else MAX_BULLET_CHARS


def claim_profile_entry_limit(attach_to: dict) -> int:
    """Most characters of the profile entry the candidate may confirm for this claim."""
    from services.claim_acceptance import MAX_CONFIRMED_TEXT
    from services.suggested_claims import MAX_SKILL_CHARS

    return MAX_SKILL_CHARS if attach_to["type"] == "skill" else MAX_CONFIRMED_TEXT


def claim_cv_formats() -> List[str]:
    """Document formats a claim CV revision provides, e.g. ``["PDF", "Word", "Text"]``."""
    from services.claim_cv_revision import ARTIFACTS

    return list(ARTIFACTS)


def claim_cv_filename(label: str) -> str:
    from services.claim_cv_revision import ARTIFACTS

    return ARTIFACTS[label]


def claim_cv_revisions(config, profile_id, job_id) -> List[dict]:
    from services.claim_cv_revision import list_claim_cv_revisions
    from services.revision_files import sync_revision_files

    rows = list_claim_cv_revisions(config, profile_id, job_id)
    if rows:
        sync_revision_files(config, profile_id, job_id)  # backfill the Revisions folder
    return rows


def claim_cv_artifact(config, profile_id, job_id, revision, label) -> bytes:
    from services.claim_cv_revision import read_claim_cv_artifact

    return read_claim_cv_artifact(config, profile_id, job_id, revision, label)


def claim_cv_options(config, profile_id, job_id, number, base_revision=None):
    """``(source_id, current_entries)`` for adding or replacing wording for a confirmed claim.

    ``base_revision``: ``None`` is the newest version, ``"original"`` the original draft, else a revision id.
    """
    from services.claim_cv_revision import claim_cv_options as options

    return options(config, profile_id, job_id, number, base_revision)


def save_claim_cv_revision(config, profile_id, job_id, number, wording, replace_at, source_id, base_revision=None) -> str:
    """Render and save a CV revision containing the confirmed wording; returns its id."""
    from services.claim_cv_revision import save_claim_cv_revision as save

    with _rendering(config, profile_id, job_id):
        return save(config, profile_id, job_id, number, wording, replace_at, source_id, base_revision)


def _rendering(config, profile_id, job_id):
    """S5: tell the other device (through the heartbeat) that this application is being rendered."""
    from services.device_heartbeat import rendering

    return rendering(config.store.root, config.project_root, profile_id, job_id)


def device_notices(config, profile_id, job_id=None) -> dict:
    """The status line's sync warnings, and this device's heartbeat refreshed (S5). Free, offline."""
    from services import device_heartbeat as heartbeat

    try:
        heartbeat.beat(config.store.root, config.project_root)
    except Exception:  # noqa: BLE001 -- a heartbeat that cannot be written must not hide the notices
        pass
    return {"notices": heartbeat.notices(config.store.root, config.project_root, profile_id, job_id)}


# --- re-render with edits (new revision; originals untouched) ------------------------------


def render_source_id(config, profile_id, job_id, base_revision=None) -> str:
    from services.application_render import render_source_id as source_id

    return source_id(config, profile_id, job_id, base_revision)


def render_revision(config, profile_id, job_id, *, edits=None, layout_preset="auto",
                    base_revision=None, expected_source_id=None, enforce_limits=False) -> dict:
    """Apply ``edits``, validate, re-render and save as a new revision (free, no model call)."""
    from services.application_render import save_render_revision

    with _rendering(config, profile_id, job_id):
        return save_render_revision(
            config, profile_id, job_id, edits=edits, layout_preset=layout_preset,
            base_revision=base_revision, expected_source_id=expected_source_id,
            enforce_limits=enforce_limits,
        )


def render_limits() -> dict:
    """Page, word and bullet limits and the density presets an editing screen shows."""
    from services.application_render import render_limits as limits

    return limits()


def render_revisions(config, profile_id, job_id) -> List[dict]:
    from services.application_render import list_render_revisions
    from services.revision_files import sync_revision_files

    rows = list_render_revisions(config, profile_id, job_id)
    if rows:
        sync_revision_files(config, profile_id, job_id)  # backfill the Revisions folder
    return rows


def revision_timeline(config, profile_id, job_id) -> List[dict]:
    """Every saved revision (claim and render), newest first, with its number, label and Revisions-folder files."""
    from services.revision_files import list_revisions

    return list_revisions(config, profile_id, job_id)


def revision_content(config, profile_id, job_id, revision) -> dict:
    """``{"content", "snapshot"}`` a saved revision was rendered from."""
    from services.revision_files import read_revision_content

    return read_revision_content(config, profile_id, job_id, revision)


def restore_revision(config, profile_id, job_id, version) -> dict:
    """Save a new revision that copies ``version`` (a revision id or ``"original"``); never destructive."""
    from services.revision_files import restore_revision as restore

    with _rendering(config, profile_id, job_id):
        return restore(config, profile_id, job_id, version)


def open_revisions_folder(config, profile_id, job_id) -> str:
    """Open the application's ``Revisions`` folder in Finder or Explorer (local only); returns its name."""
    from services.revision_files import open_revisions_folder as open_folder

    return open_folder(config, profile_id, job_id)


def render_revision_artifact(config, profile_id, job_id, revision, name) -> bytes:
    from services.application_render import read_render_artifact

    return read_render_artifact(config, profile_id, job_id, revision, name)


def render_revision_artifact_name(config, profile_id, job_id, revision, name) -> str:
    """The readable name a revision document is downloaded under (F10: files inside have short names)."""
    from services.application_render import render_artifact_display_name

    return render_artifact_display_name(config, profile_id, job_id, revision, name)


# --- WP1: pre-run estimate, cache check, progress and cancel ---------------------------
#
# Added, not edited: WP0 changes other parts of this module in parallel. Every value
# returned here is plain data (dicts, lists, strings, numbers) so an API layer can
# serialise it unchanged. Nothing here makes a paid call except
# ``run_generation_with_progress``, which is ``run_generation`` with events attached.


def estimate_generation(
    config,
    profile_id: str,
    job_description: str,
    *,
    company: Optional[str] = None,
    role: Optional[str] = None,
    work_country: Optional[str] = None,
    use_cache: bool = True,
) -> dict:
    """A pre-run cost range, cap and price freshness. Free; never calls a model.

    Returns ``{"ok": True, **estimate}`` (see
    :func:`services.generation_estimate.estimate_generation`) or
    ``{"ok": False, "error": message}`` for a bad id, posting or profile.
    """
    from services.generation_estimate import estimate_generation as _estimate

    try:
        validate_profile_id(profile_id)
        estimate = _estimate(
            config, profile_id, job_description,
            company_name=company or None, role_title=role or None,
            work_country=work_country or None, use_cache=use_cache,
        )
    except (ProfileStoreError, ValueError) as error:
        return {"ok": False, "error": str(error)}
    return {"ok": True, **estimate}


def would_hit_cache(
    config,
    profile_id: str,
    job_description: str,
    *,
    company: Optional[str] = None,
    role: Optional[str] = None,
    work_country: Optional[str] = None,
    use_cache: bool = True,
) -> dict:
    """Whether this request would reuse a stored generation. Free; never calls a model.

    Returns ``{"ok": True, "hit": ..., "reason": ..., ...}`` (see
    :func:`services.generation_estimate.would_hit_cache`) or ``{"ok": False, "error"}``.
    """
    from services.generation_estimate import would_hit_cache as _would_hit

    try:
        validate_profile_id(profile_id)
        check = _would_hit(
            config, profile_id, job_description,
            company_name=company or None, role_title=role or None,
            work_country=work_country or None, use_cache=use_cache,
        )
    except (ProfileStoreError, ValueError) as error:
        return {"ok": False, "error": str(error)}
    return {"ok": True, **check}


def generation_event_types() -> dict:
    """The progress-event vocabulary (types, stages, fields) as plain data."""
    from services.generation_progress import describe_events

    return describe_events()


def new_cancel_token():
    """A fresh cancel token for one run. Call ``.cancel()`` on it from any thread."""
    from services.generation_progress import CancelToken

    return CancelToken()


def application_links(folder):
    """``answers_from`` and ``cv_drafted_in`` links of one application folder (WP12)."""
    from services.application_seed import read_links

    return read_links(folder)


def generation_seed(provenance=None, portal_questions=()):
    """Validated provenance and pasted portal questions for a run; raises ``ValueError``."""
    from services.application_seed import seed_from_request

    return seed_from_request(provenance, portal_questions)


def answers_only_seed(config, profile_id, job_id):
    """``(seed, inputs)`` to draft a first CV for an answers-only application (WP12)."""
    from services.application_seed import seed_from_answers_only

    return seed_from_answers_only(config, profile_id, job_id)


def run_generation_with_progress(
    config,
    profile_id: str,
    job_description: str,
    *,
    on_event: Optional[Callable[[dict], None]] = None,
    cancel_token=None,
    **options,
) -> GenerationOutcome:
    """:func:`run_generation`, plus structured events and a cooperative cancel.

    **Paid**, like ``run_generation``; the caller must have the user's confirmation.
    ``on_event`` receives each event as a plain dict (``ProgressEvent.as_dict``). The
    last event is always terminal (``done``, ``failed`` or ``cancelled``): a failure
    that happens before the pipeline starts emitting (a bad posting or id) is reported
    as a synthesised ``failed`` event. ``options`` are ``run_generation``'s keyword
    arguments (``company``, ``role``, ``work_country``, ``use_cache``,
    ``balance_cv_pages``, ``status``).

    On a cancel the outcome has ``ok=False`` and ``details["cancelled"] = True``; on
    any stop ``details["spend"]`` is the spend snapshot from the terminal event.
    """
    from services.generation_progress import TERMINAL_TYPES, observe

    seen: List[dict] = []

    def forward(event) -> None:
        data = event.as_dict()
        seen.append(data)
        if on_event:
            on_event(data)

    with observe(forward, cancel_token):
        outcome = run_generation(config, profile_id, job_description, **options)

    if not seen or seen[-1]["type"] not in TERMINAL_TYPES:
        synthetic = {
            "type": "failed" if not outcome.ok else "done",
            "seq": (seen[-1]["seq"] + 1) if seen else 1,
            "at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "stage": None,
            "label": "",
            "attempt": None,
            "max_attempts": None,
            "spend": None,
            "data": (
                {"job_id": None, "drafts_saved": outcome.drafts_saved, "error": outcome.error}
                if not outcome.ok
                else {"job_id": outcome.job_id}
            ),
        }
        seen.append(synthetic)
        if on_event:
            on_event(synthetic)

    last = seen[-1]
    outcome.details = {
        **outcome.details,
        "cancelled": last["type"] == "cancelled",
        "spend": last.get("spend"),
        "terminal_event": last,
    }
    if last["type"] == "cancelled":
        outcome.drafts_saved = bool(last["data"].get("drafts_saved"))
    return outcome


# --- profile editing (WP2): validated, backed-up, atomic; profile_id is explicit ---------


def _edit_store(config, profile_id):
    """The store for an edit, after an explicit id check. No config default, no guessing."""
    resolved = validate_profile_id(profile_id)
    if not config.store.exists(resolved):
        raise UnknownProfileError(config.store.unknown_message(resolved))
    return config.store, resolved


def plan_profile_edit(config, profile_id, operations):
    """Exactly what ``operations`` would change in the profile. Writes nothing.

    Returns a ``ProfileEditPlan`` (``.as_dict()`` is JSON-ready: ``changes``, ``diff``,
    ``approach``, ``warnings``, ``base_sha256``). Raises ``ProfileEditError`` (with
    ``.problems``) for an invalid edit.
    """
    from services.profile_edit import plan_profile_edit as plan

    store, resolved = _edit_store(config, profile_id)
    return plan(store, resolved, operations)


def apply_profile_edit(config, profile_id, operations, *, expected_base_sha256=None):
    """Write the edit to the private profile (backup first, atomic, rolled back on failure).

    Pass the plan's ``base_sha256`` as ``expected_base_sha256`` to refuse the write if the file
    changed since it was planned.
    """
    from services.profile_edit import apply_profile_edit as apply

    store, resolved = _edit_store(config, profile_id)
    return apply(store, resolved, operations, expected_base_sha256=expected_base_sha256)


def profile_sidecar_status(config, profile_id):
    """Read-only status of the writing voice and candidate guidance files.

    ``{"writing_voice": {...}, "candidate_guidance": {...}}``; each has ``present``, ``valid``,
    ``state`` (absent / valid / invalid), ``summary`` and ``problem``. Never returns file text.
    """
    from services.profile_edit import profile_sidecar_status as status

    _, resolved = _edit_store(config, profile_id)
    return status(config, resolved)


# --- sync conflict copies (F4, ONEDRIVE_SYNC_PLAN S2) ----------------------------------------


def application_conflicts(config, profile_id, job_id):
    """Sync conflicts the candidate must settle in one application. Read-only."""
    from services.application_review import application_folder
    from services.sync_conflict_report import application_conflicts as found

    return found(application_folder(config, profile_id, job_id))


def resolve_application_conflict(config, profile_id, job_id, file, copy_file, keep, seen=None):
    """Keep one version of a conflicted application file; the other goes to ``conflicts/``.

    ``seen``: the ``file_modified`` and ``copy_modified`` the user was shown."""
    from services.application_review import application_folder
    from services.sync_conflict_report import resolve_application_conflict as resolve

    return resolve(application_folder(config, profile_id, job_id), file, copy_file, keep, seen=seen)


def profile_conflicts(config, profile_id):
    """Sync conflicts in the candidate's profile folder (``profile.yaml`` and its sidecars)."""
    from services.sync_conflict_report import profile_conflicts as found

    return found(config.store.profile_dir(validate_profile_id(profile_id)))


def resolve_profile_conflict(config, profile_id, file, copy_file, keep, seen=None):
    """Keep one version of a conflicted profile file; the other goes to ``conflicts/``."""
    from services.sync_conflict_report import resolve_profile_conflict as resolve

    return resolve(config.store.profile_dir(validate_profile_id(profile_id)), file, copy_file, keep, seen=seen)
