"""Read-only health of every saved application, for the web UI's Library and Desk (WP8).

Health combines three free, offline signals and never calls a model or renders a document:

* the current validators over each saved ``content.json`` (``application_check``, the same
  code ``applications check`` runs, without ``--render``);
* page counts of the saved PDFs against the page limits (``PAGE_LIMITS``);
* freshness: the saved files against the rendering dependencies and the candidate's
  current profile (``artifact_provenance``).

The states are ``current``, ``stale``, ``check_failed`` and ``not_checked`` (nothing to
check: an answers-only or failed run). A failed check explains itself in ``problems``.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Optional

from services.sync_conflict_report import application_conflicts
from services.sync_conflicts import is_conflict_folder, is_sync_conflict, list_files
from services.manifest_paths import artifact_name

CURRENT = "current"
STALE = "stale"
CHECK_FAILED = "check_failed"
NOT_CHECKED = "not_checked"

#: The page limits the UI states. ``application_review`` reads the same table.
PAGE_LIMITS: Dict[str, int] = {"cv": 2, "cover_letter": 1}
_LABEL = {"cv": "CV", "cover_letter": "cover letter"}


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _scope(path: Path, manifest: dict) -> str:
    for key, scope in (("cv_path", "cv"), ("cl_pdf_path", "cover_letter")):
        value = manifest.get(key)
        if artifact_name(value) == path.name:
            return scope
    return "cover_letter" if "cover_letter" in path.stem.lower() else "cv"


def page_counts(folder: Path, manifest: dict, listing: Optional[dict] = None) -> Dict[str, Optional[int]]:
    """Pages of the saved CV and cover-letter PDFs (the highest, if several), else ``None``.

    ``listing`` reuses :func:`services.sync_conflicts.list_files` output. Sync conflict copies are skipped."""
    from pypdf import PdfReader

    counts: Dict[str, Optional[int]] = {"cv": None, "cover_letter": None}
    listing = list_files(folder) if listing is None else listing
    names = set(listing or {})
    for name in sorted(names):
        path = folder / name
        if (not name.lower().endswith(".pdf") or not listing[name]
                or is_sync_conflict(name, names, is_dir=False)):
            continue
        scope = _scope(path, manifest)
        try:
            pages = len(PdfReader(str(path)).pages)
        except Exception:  # noqa: BLE001 -- an unreadable PDF is reported as "no count"
            continue
        counts[scope] = max(pages, counts[scope] or 0)
    return counts


def _cost(manifest: dict) -> Optional[float]:
    usage = manifest.get("token_usage")
    value = usage.get("estimated_cost_usd") if isinstance(usage, dict) else None
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _tidy(message: str) -> str:
    """"Cover letter: Cover letter has 4 paragraphs" reads better as "Cover letter has 4 paragraphs"."""
    for label in ("CV", "Cover letter"):
        if message.startswith(f"{label}: {label}"):
            return message[len(label) + 2:]
    return message


def _profile_changed(snapshot: dict, current: dict) -> bool:
    return bool(snapshot) and snapshot != current


def application_health(config, profile_id: str, profile) -> List[dict]:
    """One row per saved application folder, newest first. Reads the store; writes nothing."""
    from services.application_check import check_applications
    from services.application_review import _document_files, _review_metadata
    from services.artifact_provenance import artifact_freshness

    outputs = config.store.outputs_dir(profile_id)
    if not outputs.is_dir():
        return []
    checks = {check.job_id: check for check in check_applications(profile, outputs)}
    current_profile = json.loads(profile.model_dump_json())
    folders = sorted(
        (f for f in outputs.iterdir() if f.is_dir() and not f.is_symlink() and f.resolve().parent == outputs.resolve()
         and not is_conflict_folder(f.name)),
        key=lambda f: f.stat().st_mtime, reverse=True,
    )
    rows = []
    for folder in folders:
        manifest, content, _ = _review_metadata(folder)
        snapshot = _read_json(folder / "source" / "profile_snapshot.json")
        listing = list_files(folder) or {}  # one listing for pages, freshness and conflicts
        counts = page_counts(folder, manifest, listing)
        check = checks.get(folder.name)
        problems: List[str] = []
        stale: List[str] = []
        for scope, pages in counts.items():
            limit = PAGE_LIMITS[scope]
            if pages is not None and pages > limit:
                problems.append(f"The {_LABEL[scope]} spans {pages} pages; the limit is {limit}.")
        if check is not None:
            problems.extend(_tidy(message) for message in check.messages)
        if check is not None:
            provenance = manifest.get("artifact_provenance")
            freshness = artifact_freshness(
                config.project_root, content, _document_files(folder, listing),
                provenance if isinstance(provenance, dict) else {}, profile_snapshot=snapshot or None,
            )
            for name, row in freshness.items():
                if row.get("status") == "stale":
                    stale.extend(f"{name}: {reason}" for reason in row.get("reasons", []))
            if _profile_changed(snapshot, current_profile):
                stale.append("Your profile changed after this draft.")
        if check is None:
            state, note = NOT_CHECKED, "There is no saved CV and cover letter to check."
        elif problems:
            state, note = CHECK_FAILED, problems[0]
        elif stale:
            state, note = STALE, stale[0]
        else:
            state, note = CURRENT, "Matches your current profile and rules."
        letter = content.get("cover_letter") if isinstance(content.get("cover_letter"), dict) else {}
        rows.append({
            "job_id": folder.name,
            "health": state,
            "note": note,
            "problems": problems,
            "stale_reasons": stale,
            "country": str(content.get("work_country") or letter.get("work_country") or ""),
            "cv_pages": counts["cv"], "cv_page_limit": PAGE_LIMITS["cv"],
            "letter_pages": counts["cover_letter"], "letter_page_limit": PAGE_LIMITS["cover_letter"],
            "cost_usd": _cost(manifest),
            "conflicts": application_conflicts(folder, listing=listing),
        })
    return rows


def desk_items(config, profile_id: str, health: List[dict]) -> dict:
    """What needs the candidate: suggestions to review, stale applications, unanswered questions.

    Sync conflicts are listed for every application. Otherwise only ``in_progress`` applications count. Those created more than ``OLD_AFTER_DAYS`` days ago
    (``services.application_stage``) are listed once under ``older`` instead of in the main lists."""
    from services.application_review import _review_metadata, _application_summary
    from services.application_stage import is_old
    from services.portal_answer_editor import load_editor
    from services.suggested_claims import load_suggestions

    outputs = config.store.outputs_dir(profile_id)
    by_job = {row["job_id"]: row for row in health}
    suggestions, answers, stale, older, conflicts = [], [], [], [], []
    for job_id, row in by_job.items():
        folder = outputs / job_id
        manifest, content, _ = _review_metadata(folder)
        label = _application_summary(folder, content, manifest)
        # A sync conflict needs the candidate whatever the stage or age: two versions of a file exist.
        if row.get("conflicts"):
            conflicts.append({"job_id": job_id, "company": label["company"], "title": label["title"],
                              "created_at": label["created_at"], "files": row["conflicts"]})
        # Sent and not-sending applications never need the candidate; old in-progress ones are grouped apart.
        if label["stage"] != "in_progress":
            continue
        aged = is_old(label["created_at"])
        notes: List[str] = []
        who = {"job_id": job_id, "company": label["company"], "title": label["title"], "created_at": label["created_at"]}
        record = load_suggestions(folder / "source" / "content.json")
        pending = [s for s in record["suggestions"] if s.get("status") not in ("accepted", "rejected")]
        if pending:
            notes.append(f"{len(pending)} of {len(record['suggestions'])} suggested additions to review")
            if not aged:
                suggestions.append({**who, "pending": len(pending), "total": len(record["suggestions"])})
        try:
            editor = load_editor(config, profile_id, job_id)
        except (OSError, ValueError):
            editor = {"questions": []}
        open_questions = [q for q in editor["questions"] if not q.get("answer")]
        if open_questions:
            notes.append(f"{len(open_questions)} of {len(editor['questions'])} portal questions unanswered")
            if not aged:
                answers.append({**who, "unanswered": len(open_questions), "total": len(editor["questions"])})
        if row["health"] == STALE:
            notes.append(row["note"])
            if not aged:
                stale.append({**who, "reason": row["note"]})
        if aged and notes:
            older.append({**who, "notes": notes})
    oldest_first = lambda items: sorted(items, key=lambda item: item["created_at"])  # noqa: E731
    return {
        "suggestions": oldest_first(suggestions),
        "stale": oldest_first(stale),
        "answers": oldest_first(answers),
        "older": oldest_first(older),
        "conflicts": oldest_first(conflicts),
    }
