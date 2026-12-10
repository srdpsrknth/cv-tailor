"""Read-only spend figures for the status line (WP6, WP12).

What this run cost and what this calendar month has cost, counting **every paid call**
recorded in a profile's applications:

* generation and regeneration runs, finished, failed or cancelled, from each
  ``source/generation_result.json`` (``token_usage.estimated_cost_usd``, or the sum of the
  recorded calls); a cache hit that made no call costs nothing;
* AI wording drafts for suggested additions and portal-answers drafts, from each
  ``source/paid_calls.jsonl`` (``services.paid_call_log``), dated by each call.

It adds no pricing and no rule. Each figure is split by where it came from: ``reported``
is the provider's own charge, ``estimated`` was priced from token counts by
``services.pricing`` when the provider reported none. A folder with no readable record
counts as no spend. Drafts made before these records existed (2026-11-29) left no trace
and cannot be counted; the scope note says so.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Tuple

from services.paid_call_log import read_paid_calls_checked
from services.sync_conflicts import is_conflict_folder

SCOPE_NOTE = (
    "Counts every paid call recorded in this candidate's applications: generation and "
    "regeneration runs (including failed and cancelled ones), AI wording drafts for "
    "suggested additions, and portal-answers drafts. Reported costs are the provider's "
    "own charges; estimated costs were priced from token counts. Drafts made before "
    "29 November 2026 were not recorded."
)


def _unread_note(count: int) -> str:
    logs = "1 paid-call record was" if count == 1 else f"{count} paid-call records were"
    return (f" {logs} too large or unsafe to read (a damaged file or a sync conflict copy), "
            "so the spend in it is not counted.")


def _number(value) -> Optional[float]:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def manifest_cost(manifest: dict) -> float:
    """The cost a manifest recorded for its run, zero when it recorded none (a cache hit)."""
    usage = manifest.get("token_usage")
    recorded = _number(usage.get("estimated_cost_usd")) if isinstance(usage, dict) else None
    if recorded is not None:
        return max(recorded, 0.0)
    calls = manifest.get("calls")
    if isinstance(calls, list) and not manifest.get("cache_hit"):
        return max(sum(_number(c.get("cost_usd")) or 0.0 for c in calls if isinstance(c, dict)), 0.0)
    return 0.0


def manifest_split(manifest: dict) -> Tuple[float, float]:
    """``(reported, estimated)`` parts of :func:`manifest_cost`, from each call's ``cost_source``.

    When the manifest lists no calls, the whole cost is ``reported`` only if the run's own
    ``cost_source`` says so; anything unclear counts as estimated.
    """
    total = manifest_cost(manifest)
    if total <= 0:
        return 0.0, 0.0
    calls = manifest.get("calls")
    if isinstance(calls, list) and calls and not manifest.get("cache_hit"):
        reported = sum(_number(c.get("cost_usd")) or 0.0 for c in calls
                       if isinstance(c, dict) and c.get("cost_source") == "reported")
        reported = min(max(reported, 0.0), total)
        return reported, total - reported
    if manifest.get("cost_source") == "reported":
        return total, 0.0
    return 0.0, total


def _read_manifest(folder: Path) -> dict:
    try:
        data = json.loads((folder / "source" / "generation_result.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _created(manifest: dict, folder: Path) -> datetime:
    text = manifest.get("created_at")
    if isinstance(text, str):
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    return datetime.fromtimestamp(folder.stat().st_mtime, timezone.utc)


def _moment(text, fallback: datetime) -> datetime:
    if isinstance(text, str):
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    return fallback


def spend_summary(outputs_dir: Path, *, job_id: Optional[str] = None, now: Optional[datetime] = None) -> dict:
    """Month-to-date spend (UTC calendar month) for one profile's outputs folder."""
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    month = (now.year, now.month)
    totals = {"generation": 0.0, "drafts": 0.0, "reported": 0.0, "estimated": 0.0}
    counted = 0
    drafts_counted = 0
    unread = 0
    run_cost: Optional[float] = None
    root = outputs_dir.resolve() if outputs_dir.is_dir() else None
    folders = sorted(root.iterdir()) if root else []
    for folder in folders:
        if (not folder.is_dir() or folder.is_symlink() or folder.resolve().parent != root
                or is_conflict_folder(folder.name)):
            continue
        manifest = _read_manifest(folder)
        cost = manifest_cost(manifest)
        if job_id is not None and folder.name == job_id:
            run_cost = cost
        created = _created(manifest, folder)
        if (created.year, created.month) == month:
            reported, estimated = manifest_split(manifest)
            totals["generation"] += cost
            totals["reported"] += reported
            totals["estimated"] += estimated
            counted += 1
        modified = datetime.fromtimestamp(folder.stat().st_mtime, timezone.utc)
        calls, missed = read_paid_calls_checked(folder / "source")
        unread += len(missed)
        for call in calls:
            when = _moment(call.get("at"), modified)
            value = _number(call.get("cost_usd"))
            if (when.year, when.month) != month or value is None:
                continue
            value = max(value, 0.0)
            totals["drafts"] += value
            totals["reported" if call.get("cost_source") == "reported" else "estimated"] += value
            drafts_counted += 1
    month_total = totals["generation"] + totals["drafts"]
    basis = (
        "none" if month_total <= 0
        else "reported" if totals["estimated"] <= 0
        else "estimated" if totals["reported"] <= 0
        else "mixed"
    )
    return {
        "month_label": now.strftime("%B"),
        "month_spend_usd": round(month_total, 6),
        "month_generation_usd": round(totals["generation"], 6),
        "month_drafts_usd": round(totals["drafts"], 6),
        "month_reported_usd": round(totals["reported"], 6),
        "month_estimated_usd": round(totals["estimated"], 6),
        "month_basis": basis,
        "applications_counted": counted,
        "drafts_counted": drafts_counted,
        "run_job_id": job_id if run_cost is not None else None,
        "run_cost_usd": None if run_cost is None else round(run_cost, 6),
        "scope_note": SCOPE_NOTE + (_unread_note(unread) if unread else ""),
    }
