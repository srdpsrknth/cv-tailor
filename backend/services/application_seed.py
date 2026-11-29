"""What a person enters with a posting, saved the moment a run creates its folder (WP12).

The web UI's New application screen sends, beside the posting itself:

* where the posting came from (URL, source, posted date, and when it was handed over
  from Jobs), and
* the portal's questions, pasted with the posting.

A legacy "answers only" application that gets a CV carries its saved answer sheet and
provenance into the new application, and the two are linked.

None of this is generation input: it never reaches a prompt, the cache key or the
profile. It is validated before the paid run starts, and written by an
:func:`services.application_store.after_create` callback as soon as the run has a folder,
so a run that fails or is cancelled after that point still keeps it. A run stopped before
its folder exists (a cancel before the first paid call) has nothing to keep it in; the
person's text is still in the form.
"""
from __future__ import annotations

import json
import logging
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator, Optional, Sequence

from models.portal_answers import AnswerEdit, AnswerQuestion, PublicAnswerSource
from services.application_store import ApplicationStore, after_create
from services.posting import clean_posting_provenance, write_posting_provenance

logger = logging.getLogger(__name__)

#: The file in ``source/`` that links an answers-only application and the one drafted from it.
LINK_FILE = "linked_applications.json"


@dataclass(frozen=True)
class ApplicationSeed:
    """Validated side data for one run. Empty fields write nothing."""

    provenance: dict = field(default_factory=dict)
    questions: Sequence[AnswerQuestion] = ()
    edits: Sequence[AnswerEdit] = ()
    public_sources: Sequence[PublicAnswerSource] = ()
    #: The answers-only application this run drafts a CV for, and its folder.
    carried_from: Optional[str] = None
    carried_folder: Optional[Path] = None
    carried_revision: Optional[str] = None

    @property
    def empty(self) -> bool:
        return not (self.provenance or self.questions or self.carried_from)


def seed_from_request(provenance=None, portal_questions: Sequence[str] = ()) -> ApplicationSeed:
    """Validate what New application sent. Raises ``ValueError`` before anything is paid for."""
    from services.portal_answer_editor import MAX_QUESTIONS, new_question_id

    texts = [text.strip() for text in portal_questions or () if isinstance(text, str) and text.strip()]
    if len(texts) > MAX_QUESTIONS:
        raise ValueError(f"Paste at most {MAX_QUESTIONS} portal questions; the rest can be added later.")
    try:
        questions = tuple(AnswerQuestion(id=new_question_id(), text=text) for text in texts)
    except ValueError as error:
        raise ValueError("A portal question is too long. Shorten it and try again.") from error
    return ApplicationSeed(provenance=clean_posting_provenance(provenance), questions=questions)


def seed_from_answers_only(config, profile_id: str, job_id: str) -> tuple[ApplicationSeed, dict]:
    """The seed and run inputs for drafting a CV for an answers-only application.

    Returns ``(seed, inputs)`` where ``inputs`` holds ``job_description``, ``company``,
    ``role`` and ``work_country`` read from the saved application. Raises ``ValueError``
    when the application is not answers-only or already has a linked CV, and
    :class:`~services.portal_answer_store.AnswerSheetConflict` when its answer history
    needs recovery (nothing would be copied safely).
    """
    from services.application_review import application_folder, load_application_summary, read_saved_posting
    from services.portal_answer_store import AnswerSheetConflict, load_answer_sheet

    summary = load_application_summary(config, profile_id, job_id)
    if summary["status"] != "Answers only":
        raise ValueError("Only an answers-only application can get a first CV this way. Use Regenerate instead.")
    folder = application_folder(config, profile_id, job_id)
    if read_links(folder).get("cv_drafted_in"):
        raise ValueError("A CV for this posting was already drafted. Open the linked application.")
    posting = read_saved_posting(folder)
    if not posting:
        raise ValueError("This application has no saved posting to draft from.")
    sheet = load_answer_sheet(config, profile_id=profile_id, job_id=job_id)
    if sheet.warnings:
        raise AnswerSheetConflict(sheet.warnings[0])
    try:
        provenance = clean_posting_provenance(_read_json(folder / "source" / "posting_provenance.json"))
    except ValueError:
        provenance = {}  # an unusable old record is left where it is, not copied
    content = _read_json(folder / "source" / "content.json")
    seed = ApplicationSeed(
        provenance=provenance,
        questions=tuple(sheet.questions),
        edits=tuple(sheet.edits),
        public_sources=tuple(sheet.public_sources),
        carried_from=job_id,
        carried_folder=folder,
        carried_revision=sheet.revision,
    )
    inputs = {
        "job_description": posting,
        "company": _text(content.get("company_name")) or None,
        "role": (_text(content.get("role_title")) if _text(content.get("role_title")) != "Portal answers" else "") or None,
        "work_country": _text(content.get("work_country")) or None,
    }
    return seed, inputs


def write_seed(store: ApplicationStore, seed: ApplicationSeed) -> None:
    """Write ``seed`` into a just-created application. Each part is independent."""
    from services.portal_answer_store import seed_answer_sheet

    source = store.source_folder
    if seed.provenance:
        write_posting_provenance(source, seed.provenance)
    if seed.questions:
        seed_answer_sheet(
            source, profile_id=store.profile_id, job_id=store.job_id,
            questions=seed.questions, edits=seed.edits, public_sources=seed.public_sources,
        )
    if seed.carried_from:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        _write_json(source / LINK_FILE, {"answers_from": {
            "job_id": seed.carried_from, "answers_revision": seed.carried_revision, "at": now,
        }})
        if seed.carried_folder is not None:
            # The old application gains one small file; its answer history is not touched.
            old = read_links(seed.carried_folder)
            drafted = [row for row in old.get("cv_drafted_in", []) if isinstance(row, dict)]
            drafted.append({"job_id": store.job_id, "at": now})
            _write_json(seed.carried_folder / "source" / LINK_FILE, {**old, "cv_drafted_in": drafted})


@contextmanager
def seeding(seed: Optional[ApplicationSeed]) -> Iterator[None]:
    """Write ``seed`` when the run in this context creates its application folder."""
    if seed is None or seed.empty:
        yield
        return

    def callback(store: ApplicationStore) -> None:
        write_seed(store, seed)

    with after_create(callback):
        yield


def read_links(folder: Path) -> dict:
    """The links of one application folder: ``answers_from`` and ``cv_drafted_in``, as stored."""
    data = _read_json(Path(folder) / "source" / LINK_FILE)
    out = {}
    if isinstance(data.get("answers_from"), dict) and isinstance(data["answers_from"].get("job_id"), str):
        out["answers_from"] = data["answers_from"]
    if isinstance(data.get("cv_drafted_in"), list):
        out["cv_drafted_in"] = [row for row in data["cv_drafted_in"]
                                if isinstance(row, dict) and isinstance(row.get("job_id"), str)]
    return out


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_json(path: Path, value: dict) -> None:
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(json.dumps(value, indent=2), encoding="utf-8")
    temporary.replace(path)


def _text(value) -> str:
    return value.strip() if isinstance(value, str) else ""
