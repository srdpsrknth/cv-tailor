"""Request and response models for ``/api/v2`` (WP3).

These describe the wire shape only. Every value is produced by ``backend/services/app_bridge.py``
or the services behind it; nothing here computes a limit, a price or a rule. Models that
mirror a large, partly historical record (an application's manifest, a search outcome)
declare the fields a screen relies on and allow the rest through (``extra="allow"``), so
an older application with extra or missing keys is still served rather than rejected.

The generated TypeScript in ``web/src/api/generated.ts`` comes from these models through
the OpenAPI schema (``scripts/generate_api_types.py``).
"""
from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, StrictBool


class _Open(BaseModel):
    """A record whose known fields are typed and whose other fields pass through."""

    model_config = ConfigDict(extra="allow")


# --- errors ------------------------------------------------------------------------------


class ErrorProblem(BaseModel):
    path: str = ""
    message: str


class ErrorBody(BaseModel):
    code: str = Field(description="Stable machine-readable error code.")
    message: str = Field(description="A message safe to show the user. Never a traceback.")
    problems: List[ErrorProblem] = Field(default_factory=list)


class ErrorResponse(BaseModel):
    detail: ErrorBody


# --- setup -------------------------------------------------------------------------------


class Configuration(BaseModel):
    store: str
    store_exists: bool
    profile_count: int
    usable_profiles: int
    configured_profile_id: Optional[str] = None
    model: Optional[str] = None
    provider: Optional[str] = None


class Preflight(BaseModel):
    key_configured: bool = Field(description="Whether a key is configured. The key itself is never returned.")
    models: Dict[str, str]
    pdf_engine: bool


class SetupCheck(BaseModel):
    check: str
    status: str
    label: str = Field(default="", description="The check's name in words, for the main view.")
    detail: str = Field(default="", description="What was found. Local folder paths are described, never shown.")
    fix: str = Field(default="", description="How to fix it, with paths described the same way.")
    technical: str = Field(
        default="", description="The exact text, local paths included, for a collapsed Technical details view. "
        "Empty when it says nothing more than `detail` and `fix`.")


class SetupResponse(BaseModel):
    configuration: Configuration
    preflight: Preflight
    checks: List[SetupCheck]


# --- profiles and preferences --------------------------------------------------------------


class ProfileSummary(BaseModel):
    id: str
    name: str
    usable: bool
    unusable_reason: Optional[str] = None
    roles: int = 0
    label: str = ""


class ProfileDetail(BaseModel):
    id: str
    name: str
    roles: int


class GuiProfilePreference(BaseModel):
    profile_id: Optional[str] = Field(
        description="The profile the GUI should start with (ADR 0022), or null when the user must choose."
    )


class RememberProfileRequest(BaseModel):
    profile_id: str


class RememberProfileResponse(BaseModel):
    saved: bool
    warning: Optional[str] = None


class CuratedModelOut(_Open):
    id: str
    tier: str
    label: str
    guidance: str
    input_per_1m: float
    output_per_1m: float


class ModelsResponse(BaseModel):
    provider: Optional[str] = None
    default_model: Optional[str] = None
    models: List[CuratedModelOut]


# --- generation ----------------------------------------------------------------------------


class GenerationInput(BaseModel):
    job_description: str
    company: Optional[str] = None
    role: Optional[str] = None
    work_country: Optional[str] = None
    use_cache: bool = True


class PostingProvenance(BaseModel):
    url: Optional[str] = Field(default=None, description="Where the posting was published: http(s) only, stored as text.")
    source: Optional[str] = Field(default=None, description="The job source's name, such as a board.")
    posted_at: Optional[str] = Field(default=None, description="When the posting was published (ISO date).")
    transferred_at: Optional[str] = Field(default=None, description="When it was handed over from Jobs (ISO date-time).")


class GenerationRequest(GenerationInput):
    balance_cv_pages: bool = False
    model: Optional[str] = Field(default=None, description="A curated model id, or null for the configured model.")
    provenance: Optional[PostingProvenance] = Field(
        default=None, description="Where the posting came from. Saved with the application as soon as the run "
        "creates its folder; never sent to the model.")
    portal_questions: List[str] = Field(
        default_factory=list, max_length=50,
        description="The portal's questions, pasted with the posting. Saved as the application's first answer "
        "sheet when the run creates its folder. Drafting answers stays a separate paid action.")
    confirm_paid: StrictBool = Field(
        default=False,
        description="Must be true: generation may make paid provider calls. Without it nothing runs.",
    )


class DraftCvEstimateRequest(BaseModel):
    model: Optional[str] = Field(default=None, description="A curated model id, or null for the configured model.")


class DraftCvRequest(DraftCvEstimateRequest):
    balance_cv_pages: bool = True
    confirm_paid: StrictBool = Field(
        default=False,
        description="Must be true: drafting a CV makes paid provider calls. Without it nothing runs.",
    )


class CoverLetterEstimate(_Open):
    provider: str
    model: str
    priced: bool
    calls: Dict[str, int]
    cost_usd: Dict[str, float]
    label: str
    prices: Dict[str, Any] = Field(default_factory=dict)


class CoverLetterDraftRequest(BaseModel):
    confirm_paid: StrictBool = Field(
        default=False,
        description="Must be true: drafting the letter makes paid provider calls. Without it nothing runs.",
    )


class CoverLetterDraftOut(BaseModel):
    job_id: str
    cover_letter_page_count: int
    cover_letter_words: int
    files: List[str]
    cost_usd: float
    calls: int


class Estimate(_Open):
    ok: bool
    label: str
    is_estimate: bool
    cost_usd: Dict[str, float]
    expected_cost_usd: Dict[str, float]
    cache: Dict[str, Any]
    cap: Dict[str, Any]
    prices: Dict[str, Any]
    notes: List[str]


class CacheCheck(_Open):
    ok: bool
    hit: bool
    use_cache: bool
    reason: str


class EventVocabulary(_Open):
    types: Dict[str, Any]
    stages: Dict[str, Any]
    terminal_types: List[str]


class RunEvent(BaseModel):
    """One progress event (WP1 ``ProgressEvent.as_dict``), as sent over SSE."""

    model_config = ConfigDict(extra="allow")

    type: str
    seq: int
    at: str
    stage: Optional[str] = None
    label: str = ""
    attempt: Optional[int] = None
    max_attempts: Optional[int] = None
    spend: Optional[Dict[str, Any]] = None
    data: Dict[str, Any] = Field(default_factory=dict)


class RunOutcome(BaseModel):
    ok: bool
    job_id: Optional[str] = None
    error: str = ""
    error_code: Optional[str] = None
    drafts_saved: bool = False
    cancelled: bool = False
    summary: List[str] = Field(default_factory=list)
    spend: Optional[Dict[str, Any]] = None


class RunStatus(BaseModel):
    run_id: str
    profile_id: str
    state: Literal["running", "finished"]
    created_at: str
    cancel_requested: bool
    last_seq: int
    outcome: Optional[RunOutcome] = None
    events: List[RunEvent] = Field(default_factory=list)


class RunStarted(BaseModel):
    run_id: str
    profile_id: str
    events_url: str
    cancel_url: str


class CancelResponse(BaseModel):
    run_id: str
    cancel_requested: bool
    finished: bool
    note: str


# --- applications --------------------------------------------------------------------------


class Artifact(BaseModel):
    name: str
    label: str
    size_kb: float
    mime: str
    kind: str


class SyncConflict(BaseModel):
    """A file a sync tool saved twice because two devices changed it before syncing (F4)."""

    file: str = Field(description="The file, relative to the application or profile folder.")
    copy_file: str = Field(description="The sync tool's copy of the other device's version, in the same folder.")
    label: str = Field(description="What the file is, for the user (\"CV and cover letter content\").")
    device: Optional[str] = Field(default=None, description="The device the copy names, when the name carries one.")
    file_modified: Optional[str] = Field(default=None, description="When the file was last changed (UTC), or null if missing.")
    copy_modified: Optional[str] = Field(default=None, description="When the copy was last changed (UTC).")
    newer: Optional[Literal["file", "copy"]] = Field(
        default=None, description="Which version changed last, or null when the times are equal or unknown.")


class SyncConflictChoice(BaseModel):
    file: str
    copy_file: str
    file_modified: Optional[str] = Field(
        description="The file_modified the user was shown; 409 sync_conflict_changed if the file changed since.")
    copy_modified: Optional[str] = Field(
        description="The copy_modified the user was shown; 409 sync_conflict_changed if the copy changed since.")
    keep: Literal["file", "copy"] = Field(
        description="file keeps the version under the file's own name; copy puts the copy under that name.")


class SyncConflictResolved(BaseModel):
    kept: str
    backup: Optional[str] = Field(
        default=None, description="Where the other version was moved, relative to the folder; null if nothing was replaced.")
    conflicts: List[SyncConflict] = Field(description="The conflicts that remain in the folder.")


class ApplicationSummary(_Open):
    job_id: str
    title: str
    company: str = ""
    created_at: str
    date_source: str
    status: str
    stage: Literal["in_progress", "sent", "not_sending"] = "in_progress"
    stage_changed_at: Optional[str] = None
    stage_version: Optional[str] = None
    has_content: bool = False
    artifacts: List[Artifact] = Field(default_factory=list)


class LinkedApplication(BaseModel):
    job_id: str
    at: Optional[str] = None
    answers_revision: Optional[str] = None


class ApplicationLinks(BaseModel):
    """An answers-only application and the application its first CV was drafted in (WP12)."""

    answers_from: Optional[LinkedApplication] = Field(
        default=None, description="The answers-only application whose answers and provenance were copied here.")
    cv_drafted_in: List[LinkedApplication] = Field(
        default_factory=list, description="Applications drafted from this answers-only one.")


class ApplicationDetail(_Open):
    job_id: str
    title: str
    company: str = ""
    created_at: str
    date_source: str
    status: str
    stage: Literal["in_progress", "sent", "not_sending"] = "in_progress"
    stage_changed_at: Optional[str] = None
    stage_version: Optional[str] = None
    versions: Dict[str, str] = Field(
        default_factory=dict,
        description="Content hashes to send back with a save (application, profile). S5: a changed file is a 409.")
    manifest: Dict[str, Any] = Field(default_factory=dict)
    content: Dict[str, Any] = Field(default_factory=dict)
    snapshot: Dict[str, Any] = Field(default_factory=dict)
    posting_provenance: Dict[str, Any] = Field(default_factory=dict)
    artifact_freshness: Dict[str, Any] = Field(default_factory=dict)
    word_layout: Dict[str, Any] = Field(default_factory=dict)
    document_quality: Dict[str, Any] = Field(default_factory=dict)
    quality_fingerprint: Optional[str] = None
    explanation: Dict[str, str] = Field(default_factory=dict)
    warnings: List[str] = Field(default_factory=list)
    run_type: str = ""
    changes: List[Dict[str, Any]] = Field(default_factory=list)
    comparison_available: bool = False
    letter_words: Optional[int] = None
    artifacts: List[Artifact] = Field(default_factory=list)
    links: ApplicationLinks = Field(default_factory=lambda: ApplicationLinks())
    conflicts: List[SyncConflict] = Field(default_factory=list)


class PostingText(BaseModel):
    text: str


class UploadCvResponse(BaseModel):
    files: List[str] = Field(description="Names of the autofill files written beside the application.")


class WordLayoutResponse(BaseModel):
    reports: Dict[str, Dict[str, Any]]


# --- suggested claims ----------------------------------------------------------------------


class Claim(_Open):
    number: int
    requirement: str = ""
    proposed_text: str
    attach_to: Dict[str, Any]
    rationale: str = ""
    status: str = "pending"
    target_label: str = ""
    cv_text_limit: int
    profile_entry_limit: int


class ClaimNumbers(BaseModel):
    numbers: List[int]
    expected_version: Optional[str] = Field(
        default=None, description="versions.application as loaded. A different one is a 409 changed_elsewhere.")


class ClaimSelection(ClaimNumbers):
    edits: Optional[Dict[int, str]] = Field(default=None, description="Confirmed wording per claim number.")
    expected_profile_version: Optional[str] = Field(
        default=None, description="versions.profile as loaded. A different one is a 409 changed_elsewhere.")


class SkippedClaim(BaseModel):
    number: int
    reason: str


class ClaimAcceptance(BaseModel):
    accepted: List[int]
    skipped: List[SkippedClaim]
    changes: List[str]
    approach: str
    warnings: List[str]
    backup: Optional[str] = Field(default=None, description="File name of the profile backup, if one was written.")
    dry_run: bool


class ClaimRejection(BaseModel):
    rejected: List[int]


class ClaimDraftRequest(BaseModel):
    notes: str = ""
    confirm_paid: StrictBool = False


class ClaimDraftOut(BaseModel):
    profile_entry: str
    cv_bullet: str
    cost_usd: float
    cost_estimated: bool


class ClaimCvOptions(BaseModel):
    source_id: str
    entries: List[str]


class ClaimCvRevisionRequest(BaseModel):
    wording: str
    replace_at: Optional[int] = None
    source_id: str
    #: The version to build on: null is the latest, "original" the original draft, else a revision id.
    base_revision: Optional[str] = None


class RevisionId(BaseModel):
    revision: str


class ClaimCvRevisions(BaseModel):
    formats: List[str]
    revisions: List[Dict[str, Any]]


# --- render -------------------------------------------------------------------------------


class SourceId(BaseModel):
    source_id: str


class RenderRequest(BaseModel):
    edits: Optional[Dict[str, Any]] = None
    layout_preset: str = "auto"
    #: The version to edit: null is the latest, "original" the original draft, else a revision id (forks the history).
    base_revision: Optional[str] = None
    expected_source_id: Optional[str] = None
    enforce_limits: bool = False


class RenderRevision(_Open):
    id: str
    source_id: str
    base_source_id: Optional[str] = None
    base_revision: Optional[str] = None
    layout_preset: str = "auto"
    cv_pages: Optional[int] = None
    cover_letter_pages: Optional[int] = None
    cover_letter_words: Optional[int] = None
    warnings: List[str] = Field(default_factory=list)
    artifacts: List[str] = Field(default_factory=list)


class RenderRevisions(BaseModel):
    revisions: List[RenderRevision]


# --- all revisions, in time order ------------------------------------------------------------


class RevisionEntry(BaseModel):
    id: str
    kind: str  # "claim" (a suggested addition used in the CV), "render" (edited and re-rendered) or "restore" (a copy of an older version)
    number: int  # 1 = oldest, in creation order; the "revNN" in the Revisions folder
    label: str  # "with-S1", "edited" or "restored"
    claim: Optional[int] = None
    parent: Optional[str] = None  # the revision this one was built on; null is the original draft
    parent_number: Optional[int] = None
    summary: str = ""  # one plain-English line: what this revision changed
    layout_preset: Optional[str] = None  # density the revision was rendered with, when recorded
    pages: Optional[int] = None  # CV pages of the revision's PDF
    saved_at: str
    files: List[str] = Field(default_factory=list)  # names inside the application's Revisions folder


class RevisionTimeline(BaseModel):
    folder: str
    revisions: List[RevisionEntry]


class FolderOpened(BaseModel):
    folder: str


class RevisionContent(BaseModel):
    content: Dict[str, Any]
    snapshot: Dict[str, Any]


# --- diff and layout preview ----------------------------------------------------------------


class DiffRequest(BaseModel):
    before: str
    after: str


class DiffSegment(BaseModel):
    op: Literal["equal", "delete", "insert", "replace"]
    before: str
    after: str


class DiffResponse(BaseModel):
    segments: List[DiffSegment]


class LayoutRow(BaseModel):
    label: str
    page_count: Optional[int] = None
    blank_tails_mm: List[Any] = Field(default_factory=list)


class LayoutPreview(BaseModel):
    preview_id: str
    pdf_url: str
    report: Dict[str, Any]
    rows: List[LayoutRow]


class LayoutPreviewSaved(BaseModel):
    name: str


# --- answers -------------------------------------------------------------------------------


class AnswerQuestion(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: str
    text: str
    max_characters: Optional[int] = None
    max_words: Optional[int] = None
    notes: str = ""
    confirmed_facts: List[str] = Field(default_factory=list)
    manual_only: bool = False
    answer: str = ""


class PublicSource(BaseModel):
    url: str
    snippet: str


class AnswerSheet(BaseModel):
    questions: List[AnswerQuestion]
    public_sources: List[PublicSource]
    revision: Optional[str] = None
    warnings: List[str]
    max_questions: int
    max_public_sources: int


class AnswersDraftRequest(BaseModel):
    questions: List[AnswerQuestion]
    public_sources: List[PublicSource] = Field(default_factory=list)
    use_current_profile: bool = False
    confirm_paid: StrictBool = False


class AnswersDraft(_Open):
    drafts: List[Dict[str, Any]]
    evidence: List[Dict[str, Any]]
    warnings: List[str]
    usage: Optional[Dict[str, Any]] = None


class AnswersSaveRequest(BaseModel):
    expected_revision: Optional[str] = Field(
        description="The revision the edits were made against (null for a first save). A stale value is a 409."
    )
    questions: List[AnswerQuestion]
    answers: Dict[str, str] = Field(default_factory=dict)
    public_sources: List[PublicSource] = Field(default_factory=list)


class AnswersSaved(BaseModel):
    revision: str
    warnings: List[str]


class SplitQuestionsRequest(BaseModel):
    text: str


class SplitQuestionsResponse(BaseModel):
    questions: List[str]
    new_ids: List[str]


# --- profile edits ---------------------------------------------------------------------------


class ProfileEditRequest(BaseModel):
    operations: List[Dict[str, Any]]


class ProfileEditApplyRequest(ProfileEditRequest):
    expected_base_sha256: Optional[str] = None


class ProfileEditChange(BaseModel):
    model_config = ConfigDict(extra="allow")

    path: str
    kind: str
    before: Any = None
    after: Any = None


class ProfileEditPlanOut(_Open):
    changed: bool
    changes: List[ProfileEditChange]
    diff: str
    approach: str
    warnings: List[str]
    base_sha256: str
    new_sha256: str = ""


class ProfileEditResultOut(ProfileEditPlanOut):
    written: bool = False
    backup: Optional[str] = None


class SidecarStatus(_Open):
    name: str = ""
    filename: str = ""
    present: bool
    valid: Optional[bool] = Field(default=None, description="Null when the file is absent.")
    state: str
    summary: Any = None
    problem: Optional[str] = None


class SidecarsResponse(BaseModel):
    writing_voice: SidecarStatus
    candidate_guidance: SidecarStatus


# --- jobs ----------------------------------------------------------------------------------


class JobSearchRequest(BaseModel):
    keywords: str = ""
    country: str = ""
    city: str = ""
    remote: bool = False
    limit: Optional[int] = Field(default=None, description="Null uses the service default.")


class JobSearchResponse(_Open):
    query: Dict[str, Any]
    jobs_read: int
    failures: Dict[str, str]
    notes: List[str]
    results: List[Dict[str, Any]]


class JobSourcesResponse(BaseModel):
    sources: List[str]
