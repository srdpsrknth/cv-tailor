"""Draft the cover letter of an application whose run kept the CV but not the letter.

A generation drafts the CV first and the letter only once the CV has validated. When the
letter then fails its checks three times, the run keeps the valid CV and saves the
application without a letter (``cover_letter: null`` in ``content.json``, and
``cover_letter_error`` in the manifest). This module drafts that letter on its own,
from the application's saved posting, company, role, country and profile snapshot, so
it is written for the same facts as the CV beside it.

It is a **paid** call (one to three model calls, as in a run). Each call's cost is
appended to ``source/paid_calls.jsonl`` as soon as it is made, so a draft that fails
still counts in the month's spend. The CV, its files and the rest of the application
are never changed.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from models.profile import Profile
from services.application_store import write_json

PAID_KIND = "cover_letter_draft"


def _folder(config, profile_id: str, job_id: str) -> Path:
    from services.application_review import application_folder

    folder = application_folder(config, profile_id, job_id)
    if not (folder / "source").is_dir():
        raise ValueError("This application could not be found.")
    return folder


def _read_json(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def letter_status(job_folder: Path) -> dict:
    """``{"missing", "reason"}``: whether a finished application has a CV but no letter."""
    source = Path(job_folder) / "source"
    content = _read_json(source / "content.json")
    manifest = _read_json(source / "generation_result.json")
    missing = (
        manifest.get("status") != "failed"
        and isinstance(content.get("cv"), dict)
        and not isinstance(content.get("cover_letter"), dict)
    )
    reason = manifest.get("cover_letter_error") if missing else None
    return {"missing": missing, "reason": reason if isinstance(reason, str) else None}


def _inputs(config, profile_id: str, job_id: str):
    """The saved inputs: folder, content, manifest, snapshot profile and prepared prompts."""
    from services.tailor_service import prepare_generation

    folder = _folder(config, profile_id, job_id)
    source = folder / "source"
    if not letter_status(folder)["missing"]:
        raise ValueError("This application already has a cover letter, or has no CV to go with one.")
    content = _read_json(source / "content.json")
    manifest = _read_json(source / "generation_result.json")
    try:
        posting = (source / "job_description.txt").read_text(encoding="utf-8")
        profile = Profile.model_validate(_read_json(source / "profile_snapshot.json"))
    except (OSError, ValueError) as error:
        raise ValueError(f"The application's saved posting or profile could not be read: {error}") from error
    prepared = prepare_generation(
        config, profile_id, profile, posting,
        company_name=content.get("company_name") or None,
        role_title=content.get("role_title") or None,
        work_country=content.get("work_country") or None,
    )
    return folder, content, manifest, profile, prepared


def estimate_letter(config, profile_id: str, job_id: str) -> dict:
    """What drafting the missing letter would cost, as plain data. Never calls a model."""
    from services import pricing
    from services.generation_estimate import (
        TYPICAL_OUTPUT_TOKENS, approx_tokens, price_freshness,
    )
    from services.pipeline import MAX_VALIDATION_ATTEMPTS

    _, _, _, _, prepared = _inputs(config, profile_id, job_id)
    provider = config.provider_name
    model = config.model_for("cover_letter")
    prompt = approx_tokens(prepared.cl_prompt)
    ceiling = int(getattr(config, "max_output_tokens", 0) or 0) or max(TYPICAL_OUTPUT_TOKENS.values())
    low = pricing.estimate_cost(prompt, TYPICAL_OUTPUT_TOKENS["cover_letter"], model, provider=provider)
    high = sum(
        pricing.estimate_cost(prompt + (ceiling if attempt else 0), ceiling, model, provider=provider)
        for attempt in range(MAX_VALIDATION_ATTEMPTS)
    )
    cost = {"low": round(low, 6), "high": round(high, 6)}
    return {
        "provider": provider,
        "model": model,
        "priced": pricing.is_priced(model, provider),
        "calls": {"min": 1, "max": MAX_VALIDATION_ATTEMPTS},
        "cost_usd": cost,
        "label": f"Estimated ${cost['low']:.4f}–${cost['high']:.4f} for the cover letter.",
        "prices": price_freshness(provider),
    }


def draft_letter(config, profile_id: str, job_id: str, *, service=None) -> dict:
    """**Paid.** Draft, check and render the missing letter, then save it with the CV.

    Raises ``ValueError`` when the application already has a letter, when its inputs
    cannot be read, or when the letter still fails its checks (nothing is saved then,
    but the calls made are recorded as paid). Returns the letter's page count, word count,
    file names and the cost of this draft.
    """
    from renderers import create_docx_renderer
    from services.artifact_provenance import record_artifact_provenance
    from services.tailor_service import count_pdf_pages
    from services.llm_service import LLMService
    from services.paid_call_log import safe_record
    from services.pipeline import DocumentGenerator

    folder, content, manifest, profile, prepared = _inputs(config, profile_id, job_id)
    source = folder / "source"
    if config.budget_exceeded(0):
        raise ValueError("The configured cost limit does not allow a drafting call.")
    service = service or LLMService(config=config)
    generator = DocumentGenerator(service=service, profile=profile, rules=prepared.rules)
    company = content.get("company_name") or None
    role = content.get("role_title") or None
    recorded = 0

    def record_new_calls() -> None:
        nonlocal recorded
        records = getattr(service, "call_records", None) or []
        for call in records[recorded:]:
            safe_record(
                source, kind=PAID_KIND, cost_usd=call.get("cost_usd"),
                cost_source=call.get("cost_source", "estimated"),
                provider=config.provider_name, model=call.get("requested_model"),
                input_tokens=call.get("input_tokens"), output_tokens=call.get("output_tokens"),
            )
        recorded = len(records)

    try:
        letter, _ = generator.generate(prepared.cl_prompt, "cover_letter", prepared.work_country, company, role)
    finally:
        record_new_calls()

    docx_path, pdf_path = create_docx_renderer(
        outputs_dir=str(folder), timezone_name=config.timezone_name
    ).render_cover_letter(letter, profile, job_position=role or letter.role_title)
    pages = count_pdf_pages(Path(pdf_path)) if pdf_path else None
    if pages != 1:
        for path in (docx_path, pdf_path):
            if path:
                Path(path).unlink(missing_ok=True)
        raise ValueError(
            "The cover letter could not be rendered as one page; nothing was saved."
            if pdf_path else "Cover-letter PDF rendering failed; nothing was saved."
        )

    content = {**content, "cover_letter": letter.model_dump()}
    write_json(source / "content.json", content)
    cost = round(sum(
        c.get("cost_usd") or 0.0 for c in (getattr(service, "call_records", None) or [])
    ), 8)
    words = sum(len(p.split()) for p in letter.paragraphs)
    manifest.update({
        "cover_letter_path": str(docx_path),
        "cl_pdf_path": str(pdf_path),
        "cover_letter_page_count": pages,
        "cover_letter_error": None,
        "cover_letter_drafted_separately": {
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "model": config.model_for("cover_letter"),
            "cost_usd": cost,
            "previous_error": manifest.get("cover_letter_error"),
        },
        "message": f"{manifest.get('message', '').split(' The cover letter could not')[0]} "
                   f"Cover letter drafted separately: {pages} page, {words} words.".strip(),
    })
    from services.manifest_paths import artifact_path, portable

    artifacts = [(artifact_path(folder, manifest[key]), scope) for key, scope in (
        ("cv_path", "cv"), ("cv_upload_docx_path", "cv"), ("cv_upload_text_path", "cv"),
        ("cover_letter_path", "cover_letter"), ("cl_pdf_path", "cover_letter"),
    ) if manifest.get(key)]
    manifest["artifact_provenance"] = record_artifact_provenance(
        config.project_root, content, artifacts,
        profile_snapshot=_read_json(source / "profile_snapshot.json"),
    )
    write_json(source / "generation_result.json", portable(manifest, folder))
    return {
        "job_id": job_id,
        "cover_letter_page_count": pages,
        "cover_letter_words": words,
        "files": [Path(docx_path).name, Path(pdf_path).name],
        "cost_usd": cost,
        "calls": recorded,
    }
