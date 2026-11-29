"""Read-only spend figures for the status line (WP6).

What this run cost and what this calendar month has cost, taken from the
``generation_result.json`` manifests a profile's applications already carry. It adds no
pricing and no rule: the figures are whatever each run recorded when it finished
(``token_usage.estimated_cost_usd``, which the LLM service fills with the provider's own
reported charge where there was one, or else the price table). A folder with no readable
manifest counts as no spend, and the result says how many applications it read.

Not counted: calls that were never saved to an application folder (a claim draft or an
answers draft is paid but writes no manifest of its own). The result states this scope.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

SCOPE_NOTE = (
    "Counts the cost recorded in this candidate's saved applications. "
    "Paid drafts of single suggestions or answers are not included."
)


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


def spend_summary(outputs_dir: Path, *, job_id: Optional[str] = None, now: Optional[datetime] = None) -> dict:
    """Month-to-date spend (UTC calendar month) for one profile's outputs folder."""
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    month_total = 0.0
    counted = 0
    run_cost: Optional[float] = None
    root = outputs_dir.resolve() if outputs_dir.is_dir() else None
    folders = sorted(root.iterdir()) if root else []
    for folder in folders:
        if not folder.is_dir() or folder.is_symlink() or folder.resolve().parent != root:
            continue
        manifest = _read_manifest(folder)
        cost = manifest_cost(manifest)
        if job_id is not None and folder.name == job_id:
            run_cost = cost
        created = _created(manifest, folder)
        if (created.year, created.month) == (now.year, now.month):
            month_total += cost
            counted += 1
    return {
        "month_label": now.strftime("%B"),
        "month_spend_usd": round(month_total, 6),
        "applications_counted": counted,
        "run_job_id": job_id if run_cost is not None else None,
        "run_cost_usd": None if run_cost is None else round(run_cost, 6),
        "scope_note": SCOPE_NOTE,
    }
