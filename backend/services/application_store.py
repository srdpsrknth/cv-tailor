"""Persistence for generated applications.

Extracted from ``tailor_service.tailor_documents`` (A-3), which mixed LLM
orchestration, validation, layout retries, file writing and mirroring in one
296-line function. Everything that touches the filesystem for a generated
application lives here, so the generation logic can be tested without a disk
and the storage layout can change in one place.

Since Phase 2 the layout carries the candidate (ADR 0003), so two profiles on the
same posting cannot collide. ``<outputs_root>`` is ``<store>/outputs`` when the
store is authoritative (ADR 0011)::

    <store>/outputs/<profile_id>/<job_id>/
        <rendered CV and cover-letter artifacts>
        source/
            content.json            the editable text authority
            profile_snapshot.json   the profile used
            job_description.txt     the posting
            drafts.json             every raw model response
            generation_result.json  success marker and manifest

``profile_id`` is a required argument, not an optional one: a store that cannot
name its candidate cannot isolate anything.
"""

from __future__ import annotations

import logging
import shutil
import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Iterator, Optional
from utils.calendar import calendar_year
from utils.text import LONGEST_DOCUMENT_NAME

from services import safe_files
from services.profile_store import validate_profile_id

logger = logging.getLogger(__name__)

#: Manifest keys holding artifact paths that mirroring rewrites.
from services.manifest_paths import ARTIFACT_KEYS, portable  # noqa: E402 -- re-exported

#: Files written into ``source/`` that are copied when mirroring.
SOURCE_FILES = (
    "content.json",
    "profile_snapshot.json",
    "job_description.txt",
    "drafts.json",
)


#: A callback run once a generation's folder exists (see :func:`after_create`).
_ON_CREATE: ContextVar[Optional[Callable[["ApplicationStore"], None]]] = ContextVar(
    "cvtailor_application_on_create", default=None
)


@contextmanager
def after_create(callback: Callable[["ApplicationStore"], None]) -> Iterator[None]:
    """Run ``callback(store)`` right after :meth:`ApplicationStore.create` in this context.

    The web UI uses it to save what the person entered with the posting (where it came
    from, the portal questions) the moment a run has a folder, so a run that fails or is
    cancelled later still keeps it. The callback must not raise; if it does, the error is
    logged and the run carries on, because a paid draft must never be lost to a side file.
    """
    token = _ON_CREATE.set(callback)
    try:
        yield
    finally:
        _ON_CREATE.reset(token)


def write_json(path: Path, value) -> None:
    """Write JSON with a stable, diff-friendly shape, atomically (F5: a half-written file never syncs)."""
    safe_files.write_json(path, value)


@dataclass
class ApplicationStore:
    """Owns the ``<outputs_root>/<profile_id>/<job_id>/`` folder for one generation run.

    ``outputs_root`` is the directory that *contains* the per-candidate segment --
    in practice ``<store>/outputs`` (ADR 0011), so real documents never land in the
    public repository. The candidate segment is appended here, not by the caller.
    """

    outputs_root: Path
    job_id: str
    #: Which candidate this application belongs to. Required (ADR 0003).
    profile_id: Optional[str] = None
    source_folder: Path = field(init=False)
    job_folder: Path = field(init=False)

    def __post_init__(self) -> None:
        self.outputs_root = Path(self.outputs_root)
        # Fail closed: no candidate means no folder, never a shared one.
        self.profile_id = validate_profile_id(self.profile_id)
        self.job_folder = self.outputs_root / self.profile_id / self.job_id
        self.source_folder = self.job_folder / "source"

    # --- creation ---------------------------------------------------------------------

    def create(self, profile_dump: dict, job_description: str) -> None:
        """Create the job folder and write the inputs that must survive any failure."""
        self.source_folder.mkdir(parents=True)
        write_json(self.source_folder / "profile_snapshot.json", profile_dump)
        safe_files.write_text(self.source_folder / "job_description.txt", job_description)
        callback = _ON_CREATE.get()
        if callback is not None:
            try:
                callback(self)
            except Exception:  # noqa: BLE001 - see after_create
                logger.warning("Could not save the details entered with the posting.", exc_info=True)

    # --- incremental writes -----------------------------------------------------------

    def save_drafts(self, drafts: Iterable[dict]) -> None:
        """Persist raw model responses. Called on failure too, so work is never lost."""
        write_json(self.source_folder / "drafts.json", {"drafts": list(drafts)})

    def save_content(self, content: dict) -> None:
        """Persist the editable text authority, rewritten after each layout attempt."""
        write_json(self.source_folder / "content.json", content)

    def save_manifest(self, manifest: dict, page_history: list) -> None:
        # S4 (F6): artifact paths relative to the application folder, readable on either OS.
        write_json(
            self.source_folder / "generation_result.json",
            portable({**manifest, "cv_page_history": list(page_history)}, self.job_folder),
        )

    def save_failure(self, error: str, page_history: list, **metadata) -> None:
        """Record an explicit failure manifest (D-14).

        A partial folder without a manifest is ambiguous; this marks it failed.
        """
        write_json(
            self.source_folder / "generation_result.json",
            {
                **metadata,
                "job_id": self.job_id,
                "status": "failed",
                "error": error,
                "cv_page_history": list(page_history),
            },
        )

    def save_manifest_copy(self, destination: Path) -> None:
        """Copy the final manifest into a mirror folder.

        Called after :meth:`mirror` has already copied ``source/``, so the manifest
        written there is the pre-result one and must be refreshed.
        """
        manifest = self.source_folder / "generation_result.json"
        if manifest.exists():
            target = Path(destination) / "source" / manifest.name
            target.parent.mkdir(parents=True, exist_ok=True)
            safe_files.copy_file(manifest, target)

    # --- mirroring (A-10) -------------------------------------------------------------

    def mirror(self, result, config) -> Optional[Path]:
        """Copy artifacts to the configured mirror, rewriting paths on ``result``.

        Returns the mirror folder, or None when mirroring is not configured or the
        mirror resolves to the job folder itself (which would copy onto itself).

        Uses ``dirs_exist_ok=True`` deliberately: a re-run must refresh an existing
        mirror rather than fail. The caller is responsible for confirming the
        configured mirror is the intended one -- a typo'd absolute path would
        otherwise write elsewhere (A-10).
        """
        if not config.is_mirroring:
            return None
        # Carry the candidate segment into the mirror as well: a mirror that dropped
        # it would reintroduce the very collision the job folder just stopped having.
        destination = Path(config.outputs_dir) / self.profile_id / self.job_id
        if destination.resolve() == self.job_folder.resolve():
            return None

        destination.mkdir(parents=True, exist_ok=True)
        for key in ARTIFACT_KEYS:
            value = getattr(result, key, None)
            if not value:
                continue
            original = Path(value)
            if not original.exists():
                continue
            safe_files.copy_file(original, destination / original.name)
            setattr(result, key, str(destination / original.name))
        shutil.copytree(self.source_folder, destination / "source", dirs_exist_ok=True)
        return destination


#: F10 (OneDrive on Windows): the deepest path a new application can write stays within this many
#: characters relative to the store. With a ~60-character OneDrive base
#: (``C:\\Users\\<name>\\OneDrive - Personal\\CV Tailor\\``) the whole path stays near 210, under the
#: ~218 characters Word and Acrobat open reliably and well under Windows' 260 (MiKTeX may not support
#: longer paths even where Python does). ``cvtailor store doctor`` checks the real base on Windows.
MAX_STORE_RELATIVE_PATH = 150
#: ``<time_ns>-<10 hex>``, as written by application_render and claim_cv_revision.
_REVISION_ID_LENGTH = 30
#: The longest name a new render revision gives a document inside its folder: revisions keep
#: short internal names (application_render.REVISION_FILE_NAMES); the readable name is recorded.
_REVISION_FILE_RESERVE = len("cover_letter.docx")
#: The longest copy name in ``Revisions/`` (revision_files caps new copies to this).
REVISION_COPY_MAX = 73
#: Profile id length the budget assumes. Fixed, not the actual id, so one posting gets the
#: same slug for every candidate; ids longer than this use some of the OneDrive margin.
_PROFILE_ID_RESERVE = 16
#: Never shorter than this, so very long profile ids still leave a readable slug.
_MIN_JOB_ID_LENGTH = 28


def deepest_suffixes() -> dict:
    """Every deep file a new application can hold, as the part after ``<job_id>`` (F10)."""
    revision = _REVISION_ID_LENGTH * "0"
    return {
        "rendered document": "/" + "x" * LONGEST_DOCUMENT_NAME,
        "render revision document": f"/source/render_revisions/{revision}/" + "x" * _REVISION_FILE_RESERVE,
        "render revision source": f"/source/render_revisions/{revision}/source/profile_snapshot.json",
        "claim revision source": f"/source/cv_revisions/{revision}/source/profile_snapshot.json",
        "Revisions copy": "/Revisions/" + "x" * REVISION_COPY_MAX,
    }


def max_job_id_length(profile_id: Optional[str] = None) -> int:
    """The longest new job id that keeps the deepest path within ``MAX_STORE_RELATIVE_PATH``."""
    del profile_id  # the budget is the same for every candidate (see _PROFILE_ID_RESERVE)
    fixed = len("outputs/") + _PROFILE_ID_RESERVE + len("/") + max(len(s) for s in deepest_suffixes().values())
    return max(_MIN_JOB_ID_LENGTH, MAX_STORE_RELATIVE_PATH - fixed)


def _fit_slugs(company: str, role: str, room: int) -> tuple[str, str]:
    """Shorten the two slugs so ``f"{company}_{role}"`` fits in ``room`` characters."""
    if len(company) + 1 + len(role) <= room:
        return company, role
    company = company[:max(room // 2, room - 1 - len(role))].rstrip("_") or "x"
    role = role[:max(1, room - 1 - len(company))].rstrip("_") or "x"
    return company, role


def make_job_id(
    company: str, role: str, slugify, profile_id: Optional[str] = None, *, timezone_name="UTC",
    reserve: int = 0,
) -> str:
    """Build ``<year>_<company>_<role>_<ms>`` in the configured calendar.

    The timestamp keeps concurrent applications to the same posting distinct. The
    candidate is carried by the *folder* (``outputs/<profile_id>/<job_id>/``), not
    by this slug, so two profiles applying to one posting write to different trees
    and cannot overwrite each other (A-9).

    ``profile_id`` is validated when supplied so a caller cannot build a job id for
    no one. The slug itself stays candidate-free: the filename convention is part of
    the render contract and existing artifacts keep their names.

    New ids are capped at :func:`max_job_id_length` (F10): the company and role slugs
    are shortened, never the year or the timestamp. ``reserve`` keeps room for a
    suffix the caller appends. Existing ids are never renamed.
    """
    if profile_id is not None:
        validate_profile_id(profile_id)
    year = str(calendar_year(timezone_name))
    milliseconds = str(time.time_ns() // 1_000_000)
    room = max_job_id_length(profile_id) - reserve - len(year) - len(milliseconds) - 2
    company_slug, role_slug = _fit_slugs(slugify(company), slugify(role), max(3, room))
    return f"{year}_{company_slug}_{role_slug}_{milliseconds}"
