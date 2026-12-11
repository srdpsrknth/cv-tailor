"""Re-render a saved application's ``content.json`` without any LLM call.

Two entry points share the same rendering steps:

* the building blocks (:func:`render_cv_documents`, :func:`render_cover_letter_documents`,
  :func:`record_render`) re-render **in place**, which is what ``cvtailor render`` does;
* :func:`save_render_revision` applies edits, runs the current validators and writes the
  result as a **new revision** under ``<application>/source/render_revisions/``. It never
  writes to, or replaces, the original documents, ``content.json`` or the manifest.

Both are deterministic and free. Interfaces (CLI, API, web UI) keep presentation only.
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from uuid import uuid4

from services.application_check import validate_content
from services.application_review import application_folder, read_json
from services.application_store import write_json
from services.safe_files import publish_folder, staging

CV_PAGE_TARGET = 2
COVER_LETTER_PARAGRAPHS = 4
COVER_LETTER_WORDS = (290, 310)
REVISION_DIR = "render_revisions"
_REVISION = re.compile(r"\d{19}-[0-9a-f]{10}")
EDITABLE_DOCUMENTS = ("cv", "cover_letter")


def revision_file_name(name: str) -> str:
    """The short name a document gets inside a new render revision's folder (F10).

    The renderer's own name (``2026_CV_<name>_<role>.pdf``) is recorded in ``display_names`` and
    used for the ``Revisions/`` copy and downloads; inside ``source/render_revisions/<id>/`` the
    file is ``cv.pdf``, ``cv_upload.docx``, ``cv_upload.txt``, ``cover_letter.docx`` or
    ``cover_letter.pdf`` so the deepest path stays short. Unknown names are kept.
    """
    lower = name.lower()
    suffix = Path(lower).suffix
    letter = "cover_letter" in lower
    if suffix == ".pdf":
        return "cover_letter.pdf" if letter else "cv.pdf"
    if suffix == ".docx":
        return "cover_letter.docx" if letter else "cv_upload.docx" if "_upload" in lower else "cv.docx"
    if suffix == ".txt" and not letter:
        return "cv_upload.txt"
    return name


def short_names(stage: Path) -> dict:
    """Rename the documents in ``stage`` to their short names; returns ``{short: original}``."""
    names = {}
    for path in sorted(p for p in stage.iterdir() if p.is_file()):
        short = revision_file_name(path.name)
        if short == path.name or short in names or (stage / short).exists():
            continue
        path.rename(stage / short)
        names[short] = path.name
    return names


class RenderValidationError(ValueError):
    """The edited content failed the current validators; ``messages`` lists every failure."""

    def __init__(self, messages: list[str]):
        super().__init__("; ".join(messages))
        self.messages = list(messages)


@dataclass
class RenderStep:
    """What one rendering step produced, as the CLI manifest records it."""

    result: dict = field(default_factory=dict)
    generated: list[Path] = field(default_factory=list)
    scopes: list[tuple[Path, str]] = field(default_factory=list)
    pages: int | None = None
    upload_paths: dict = field(default_factory=dict)
    cover_letter_docx: Path | None = None
    cover_letter_words: int = 0
    cover_letter_pdf_pages: int | None = None


# --- limits ------------------------------------------------------------------------------

def cv_page_warning(pages: int) -> str | None:
    if pages > CV_PAGE_TARGET:
        return (f"CV is {pages} pages; the target is two. "
                "Shorten content in content.json and render again.")
    return None


def cover_letter_page_warning(pages: int) -> str | None:
    return f"Cover letter is {pages} pages; the target is one." if pages != 1 else None


def cover_letter_text_warning(paragraphs: int, words: int) -> str | None:
    low, high = COVER_LETTER_WORDS
    if paragraphs != COVER_LETTER_PARAGRAPHS or not low <= words <= high:
        return "Cover letter target is four paragraphs of 290-310 words."
    return None


def count_pages(pdf_path) -> int:
    from pypdf import PdfReader

    return len(PdfReader(str(pdf_path)).pages)


def render_limits() -> dict:
    """The limits and layout presets an editing UI shows, so it holds no copy of them.

    ``bullet_chars`` is the longest CV bullet the claim review accepts; the page and word
    figures are the targets the checks below warn about.
    """
    from renderers.cv_layout import PRESETS
    from services.suggested_claims import MAX_BULLET_CHARS

    low, high = COVER_LETTER_WORDS
    return {
        "bullet_chars": MAX_BULLET_CHARS,
        "cv_pages": CV_PAGE_TARGET,
        "letter_pages": 1,
        "letter_paragraphs": COVER_LETTER_PARAGRAPHS,
        "letter_words_min": low,
        "letter_words_max": high,
        "layout_presets": [{"id": "auto", "label": "Automatic"}]
        + [{"id": p["name"], "label": p["name"].capitalize()} for p in PRESETS],
    }


# --- loading and parsing ----------------------------------------------------------------

def load_content(content_path) -> dict:
    return json.loads(Path(content_path).read_text(encoding="utf-8-sig"))


def parse_documents(data: dict):
    """``(TailoredCV, TailoredCoverLetter)`` from a saved content dict.

    Raises ``KeyError`` naming the missing document, or ``ValueError`` if invalid.
    """
    from models.tailored_output import TailoredCV, TailoredCoverLetter

    if "cover_letter" in data and data["cover_letter"] is None and data.get("cv"):
        raise ValueError('This application has no cover letter yet: its run kept the CV when the letter failed its checks. Draft the letter first (the Letter tab, or `cvtailor letter draft <job_id>`).')
    return TailoredCV.model_validate(data["cv"]), TailoredCoverLetter.model_validate(data["cover_letter"])


# --- building blocks (shared by the CLI and the revision path) ---------------------------

def render_cv_documents(
    cv, profile, folder, role, *, timezone_name, extra_acronyms=(), layout_preset="auto",
) -> RenderStep:
    """Render the CV PDF plus the autofill-friendly Word/text versions into ``folder``."""
    from renderers import create_latex_renderer
    from renderers.upload_cv import render_upload_cv

    renderer = create_latex_renderer(
        outputs_dir=str(folder), timezone_name=timezone_name, extra_acronyms=extra_acronyms)
    layout_options = {"layout_preset": layout_preset} if layout_preset != "auto" else {}
    pdf = Path(renderer.render_cv(cv, profile, job_position=role, **layout_options))
    pages = count_pages(pdf)
    step = RenderStep(pages=pages)
    step.result.update(cv_path=str(pdf), cv_pages=pages)
    step.result["cv_page_count"] = pages
    step.generated.append(pdf)
    step.scopes.append((pdf, "cv"))
    upload = render_upload_cv(
        cv, profile, folder, role, timezone_name=timezone_name, extra_acronyms=extra_acronyms)
    step.upload_paths = dict(upload)
    step.result.update(upload)
    step.generated.extend(Path(p) for p in upload.values())
    step.scopes.extend((Path(p), "cv") for p in upload.values())
    return step


def render_cover_letter_documents(cl, profile, folder, role, *, timezone_name) -> RenderStep:
    """Render the cover letter Word file and, where available, its PDF into ``folder``."""
    from renderers import create_docx_renderer

    docx, pdf = create_docx_renderer(
        outputs_dir=str(folder), timezone_name=timezone_name
    ).render_cover_letter(cl, profile, job_position=role)
    words = sum(len(p.split()) for p in cl.paragraphs)
    step = RenderStep(cover_letter_docx=Path(docx), cover_letter_words=words)
    step.result.update(cover_letter_path=str(docx), cover_letter_body_words=words)
    step.generated.append(Path(docx))
    step.scopes.append((Path(docx), "cover_letter"))
    if pdf:
        pages = count_pages(Path(pdf))
        step.cover_letter_pdf_pages = pages
        step.result.update(cl_pdf_path=str(pdf), cover_letter_pdf_pages=pages)
        step.result["cover_letter_page_count"] = pages
        step.generated.append(Path(pdf))
        step.scopes.append((Path(pdf), "cover_letter"))
    return step


def update_manifest(path: Path, result: dict, folder: Path, *, artifact_provenance: dict | None = None) -> None:
    """Merge a render result into ``generation_result.json``, keeping existing provenance."""
    manifest = {}
    if path.exists():
        try:
            manifest = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError):
            manifest = {}
    manifest.update({k: v for k, v in result.items() if k not in ("content", "folder")})
    if artifact_provenance:
        saved = manifest.get("artifact_provenance")
        saved = saved if isinstance(saved, dict) else {}
        saved.update(artifact_provenance)
        manifest["artifact_provenance"] = saved
    manifest.setdefault("job_id", folder.name)
    from services.manifest_paths import portable

    write_json(path, portable(manifest, folder))


def record_render(project_root, data, profile, content_path: Path, result: dict, scopes) -> None:
    """Record artifact provenance and refresh the manifest next to ``content_path``."""
    from services.artifact_provenance import record_artifact_provenance

    provenance = record_artifact_provenance(
        project_root, data, scopes, profile_snapshot=profile.model_dump())
    update_manifest(
        content_path.parent / "generation_result.json", result, content_path.parent.parent,
        artifact_provenance=provenance)


# --- new revision (never overwrites the originals) --------------------------------------

def _revision_root(folder: Path) -> Path:
    root = folder / "source" / REVISION_DIR
    if root.resolve() != root:
        raise ValueError("The render revision folder resolves outside its application.")
    return root


def list_render_revisions(config, profile_id, job_id) -> list[dict]:
    """Saved render revisions, newest first. Each is its ``revision.json`` record."""
    root = _revision_root(application_folder(config, profile_id, job_id))
    rows = []
    for revision in sorted(root.iterdir(), reverse=True) if root.is_dir() else ():
        manifest = revision / "revision.json"
        if not (_REVISION.fullmatch(revision.name) and revision.resolve() == revision
                and manifest.is_file() and not manifest.is_symlink()):
            continue
        try:
            data = json.loads(manifest.read_bytes())
            if data["id"] == revision.name:
                rows.append(data)
        except (OSError, ValueError, TypeError, KeyError):
            continue
    return rows


def read_render_artifact(config, profile_id, job_id, revision: str, name: str) -> bytes:
    """Bytes of one file listed in a revision's ``artifacts``."""
    root = _revision_root(application_folder(config, profile_id, job_id))
    record = next((row for row in list_render_revisions(config, profile_id, job_id)
                   if row["id"] == revision), None)
    if record is None or name not in record.get("artifacts", ()):
        raise ValueError("The revised document could not be found.")
    path = root / revision / name
    if path.resolve() != path or not path.is_file():
        raise ValueError("The revised document could not be found.")
    return path.read_bytes()


def render_artifact_display_name(config, profile_id, job_id, revision: str, name: str) -> str:
    """The readable file name of a revision document (its download name); ``name`` when none is recorded."""
    record = next((row for row in list_render_revisions(config, profile_id, job_id) if row["id"] == revision), None)
    shown = (record or {}).get("display_names")
    display = shown.get(name) if isinstance(shown, dict) else None
    if isinstance(display, str) and Path(display).name == display and Path(display).suffix == Path(name).suffix:
        return display
    return name


def _apply_edits(content: dict, edits: dict) -> dict:
    unknown = set(edits) - {*EDITABLE_DOCUMENTS, "role_title"}
    if unknown:
        raise ValueError(f"Cannot edit: {', '.join(sorted(unknown))}.")
    edited = json.loads(json.dumps(content))
    for key, value in edits.items():
        if key == "role_title":
            if not isinstance(value, str):
                raise ValueError("role_title must be text.")
            edited[key] = value
        elif not isinstance(value, dict):
            raise ValueError(f"Edits to {key} must be an object of fields to replace.")
        else:
            edited[key] = {**(edited.get(key) or {}), **value}
    return edited


def _edit_summary(edits: dict, layout_preset: str) -> str:
    """A short plain-English line for the versions list: what this revision changed."""
    parts = []
    if edits.get("cv"):
        parts.append("CV wording")
    if edits.get("cover_letter"):
        parts.append("cover letter")
    if edits.get("role_title") is not None:
        parts.append("job title")
    if layout_preset != "auto":
        parts.append(f"{layout_preset} density")
    return f"Edited {', '.join(parts)}" if parts else "Re-rendered with no changes"


def _source_id(content, snapshot) -> str:
    from hashlib import sha256

    sources = [content.get("cv"), content.get("cover_letter"), content.get("role_title"), snapshot]
    return sha256(json.dumps(sources, sort_keys=True).encode("utf-8")).hexdigest()


def _load_base(config, profile_id, job_id, base_revision):
    """The saved text a render starts from, and the version it came from.

    ``base_revision`` is ``None`` for the newest version (the original draft until a revision
    exists), ``"original"`` for the original draft, or any revision's id. Returns
    ``(folder, root, content, snapshot, base)`` where ``base`` is that revision's id, or ``None``
    for the original draft.
    """
    from services.revision_files import base_folder, resolve_base

    folder = application_folder(config, profile_id, job_id)
    root = _revision_root(folder)
    row = resolve_base(config, profile_id, job_id, base_revision)
    base_dir = base_folder(folder, row)
    warnings: list[str] = []
    content = read_json(base_dir, "content.json", warnings)
    snapshot = read_json(base_dir, "profile_snapshot.json", warnings)
    if content.get("cv") and "cover_letter" in content and content["cover_letter"] is None:
        raise ValueError('This application has no cover letter yet: its run kept the CV when the letter failed its checks. Draft the letter first (the Letter tab, or `cvtailor letter draft <job_id>`).')
    if warnings or not content.get("cv") or not content.get("cover_letter") or not snapshot:
        raise ValueError("Re-rendering requires saved CV and cover letter text and a profile snapshot.")
    return folder, root, content, snapshot, (row["id"] if row else None)


def render_source_id(config, profile_id, job_id, base_revision: str | None = None) -> str:
    """Identifier of the content a render would start from (pass it as ``expected_source_id``)."""
    _, _, content, snapshot, _ = _load_base(config, profile_id, job_id, base_revision)
    return _source_id(content, snapshot)


def save_render_revision(
    config,
    profile_id: str,
    job_id: str,
    *,
    edits: dict | None = None,
    layout_preset: str = "auto",
    base_revision: str | None = None,
    expected_source_id: str | None = None,
    enforce_limits: bool = False,
    _kind: str = "render",
    _summary: str | None = None,
) -> dict:
    """Apply ``edits``, validate, re-render and save the result as a new revision.

    ``edits`` may hold ``cv`` and ``cover_letter`` (fields to replace; a list field is
    replaced whole) and ``role_title``. The edits are applied to ``base_revision``: ``None`` (the
    default) is the newest version, so the new revision carries every earlier change;
    ``"original"`` is the original draft; a revision's id starts from that older version and
    forks the history. The record's ``parent`` is the version it was built on.
    ``expected_source_id`` (the ``source_id`` of the content you edited, from a previous result)
    rejects the save if that base changed.

    Validation failures raise :class:`RenderValidationError` and write nothing. Page and
    word limits are returned in ``warnings`` unless ``enforce_limits`` makes them errors.
    The application's own documents, ``content.json`` and manifest are never touched.

    Returns ``{"id", "source_id" (of the new content), "base_source_id", "base_revision", "cv_pages", "cover_letter_pages", "cover_letter_words",
    "layout_preset", "warnings", "artifacts"}``.
    """
    from models.profile import Profile
    from renderers import LaTeXRendererError
    from services.candidate_guidance import load_candidate_acronyms

    folder, root, content, snapshot, parent = _load_base(config, profile_id, job_id, base_revision)
    source_id = _source_id(content, snapshot)
    if expected_source_id is not None and expected_source_id != source_id:
        raise ValueError("The saved content changed. Review your edit against the latest version.")

    edited = _apply_edits(content, edits or {})
    profile = Profile.model_validate(snapshot)
    problems = validate_content(edited, profile)
    if problems:
        raise RenderValidationError(problems)
    cv, cl = parse_documents(edited)
    role = edited.get("role_title") or cl.role_title
    acronyms = load_candidate_acronyms(config, profile_id)

    root.mkdir(parents=True, exist_ok=True)
    revision = f"{time.time_ns()}-{uuid4().hex[:10]}"
    # S3 (F9): built in the machine-local staging folder, moved into the synced folder when complete.
    with staging(config.store.root, "render") as scratch:
        stage = Path(scratch) / "revision"
        (stage / "source").mkdir(parents=True)
        try:
            cv_step = render_cv_documents(
                cv, profile, stage, role, timezone_name=config.timezone_name,
                extra_acronyms=acronyms, layout_preset=layout_preset)
        except LaTeXRendererError as error:
            raise ValueError("The CV could not be rendered. Check the local PDF compiler.") from error
        cl_step = render_cover_letter_documents(
            cl, profile, stage, role, timezone_name=config.timezone_name)
        pdf_pages = cl_step.cover_letter_pdf_pages
        problems = [text for text in (
            cv_page_warning(cv_step.pages or 0),
            cover_letter_page_warning(pdf_pages) if pdf_pages is not None else None,
            cover_letter_text_warning(len(cl.paragraphs), cl_step.cover_letter_words),
        ) if text]
        if problems and enforce_limits:
            raise RenderValidationError(problems)
        write_json(stage / "source" / "content.json", edited)
        write_json(stage / "source" / "profile_snapshot.json", snapshot)
        display_names = short_names(stage)
        artifacts = sorted(p.name for p in stage.iterdir() if p.is_file())
        record = {
            "id": revision, "kind": _kind, "parent": parent,
            "summary": _summary or _edit_summary(edits or {}, layout_preset),
            "source_id": _source_id(edited, snapshot),
            "base_source_id": source_id, "base_revision": parent,
            "layout_preset": layout_preset, "cv_pages": cv_step.pages,
            "cover_letter_pages": cl_step.cover_letter_pdf_pages,
            "cover_letter_words": cl_step.cover_letter_words,
            "warnings": problems, "artifacts": artifacts, "display_names": display_names,
        }
        write_json(stage / "revision.json", record)
        publish_folder(stage, root / revision)
    from services.revision_files import publish_revision_quietly

    publish_revision_quietly(config, profile_id, job_id, revision)
    return record
