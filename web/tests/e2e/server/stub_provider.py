"""A stub for the paid generation run, used only by the New application end-to-end tests.

``install()`` replaces ``bridge.run_generation_with_progress`` with a scripted run that emits
WP1's progress events, honours the cancel token between stages, and writes the manifest a
real run leaves, so the spend endpoint has something to read. **No provider is built and no
network call is made**; the real estimate, cache check and API routes around it stay real.

The posting text picks the ending (an unmarked posting finishes):
  SLOW-RUN      each stage takes 1.5 s, so a test can cancel or reload mid-run
  FAIL-RUN      the cover letter fails validation; no drafts kept
  CAP-REACHED   a budget error at the cover letter; drafts kept
"""
from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timezone

from ui import services_bridge as bridge

STAGES = [
    ("reading_posting", "Reading the posting", 0.0),
    ("checking_cache", "Checking for a stored generation", 0.0),
    ("drafting_cv", "Drafting CV", 0.07),
    ("drafting_cover_letter", "Drafting cover letter", 0.05),
    ("layout_attempt", "Rendering CV PDF", 0.0),
    ("rendering_cover_letter", "Rendering cover letter (Word and PDF)", 0.0),
    ("saving", "Saving the application", 0.0),
]
CAP = 2.0
_counter = 0
_lock = threading.Lock()


def _spend(usd: float, calls: int) -> dict:
    return {"usd": round(usd, 6), "calls": calls, "reported_usd": round(usd, 6), "estimated_usd": 0.0,
            "source": "reported" if calls else "none", "is_estimate": False,
            "label": f"${usd:.4f} reported by the provider" if calls else "No paid calls yet", "cap_usd": CAP}


def _write_manifest(config, profile_id: str, job_id: str, usd: float, status: str) -> None:
    source = config.store.outputs_dir(profile_id) / job_id / "source"
    source.mkdir(parents=True, exist_ok=True)
    (source / "generation_result.json").write_text(json.dumps({
        "status": status, "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "cache_hit": False, "token_usage": {"estimated_cost_usd": usd},
    }), encoding="utf-8")


def stub_run(config, profile_id, job_description, *, on_event=None, cancel_token=None, **options):
    global _counter
    with _lock:
        _counter += 1
        job_id = f"20261129_stub_run_{_counter}"
    pause = 1.5 if "SLOW-RUN" in job_description else 0.35
    seq = 0

    def emit(kind, stage=None, label="", spend=None, **data):
        nonlocal seq
        seq += 1
        if on_event:
            on_event({"type": kind, "seq": seq, "at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                      "stage": stage, "label": label, "attempt": None, "max_attempts": None, "spend": spend, "data": data})

    total, calls = 0.0, 0
    for stage, label, cost in STAGES:
        if cancel_token is not None and cancel_token.cancelled:
            kept = calls > 0
            if kept:
                _write_manifest(config, profile_id, job_id, total, "failed")
            emit("cancelled", spend=_spend(total, calls), job_id=job_id if kept else None, drafts_saved=kept,
                 message="Cancelled before the next provider call.")
            outcome = bridge.GenerationOutcome(ok=False, error="", drafts_saved=kept)
            outcome.details = {"cancelled": True, "spend": _spend(total, calls)}
            return outcome
        if stage == "drafting_cover_letter" and "FAIL-RUN" in job_description:
            emit("failed", spend=_spend(total, calls), job_id=None, drafts_saved=False,
                 error="The cover letter did not pass validation after 3 attempts. The provider's reply was kept out of your library.")
            return bridge.GenerationOutcome(ok=False, error="The cover letter did not pass validation after 3 attempts.")
        if stage == "drafting_cover_letter" and "CAP-REACHED" in job_description:
            total, calls = CAP + 0.01, calls + 1
            _write_manifest(config, profile_id, job_id, total, "failed")
            message = (f"Cost cap reached: ${total:.6f} spent against CVTAILOR_MAX_COST_USD=${CAP:.6f} "
                       f"after {calls} call(s). No further requests were made.")
            emit("failed", spend=_spend(total, calls), job_id=job_id, drafts_saved=True, error=message)
            return bridge.GenerationOutcome(ok=False, error=message, drafts_saved=True)
        time.sleep(pause)
        if cost:
            total, calls = total + cost, calls + 1
        emit("stage", stage=stage, label=label, spend=_spend(total, calls))
        if stage == "checking_cache":
            emit("cache", spend=_spend(total, calls), hit=False, requested=True, reason="No stored generation matches.")
    time.sleep(pause)
    _write_manifest(config, profile_id, job_id, total, "success")
    emit("done", spend=_spend(total, calls), job_id=job_id, cache_hit=False, cv_page_count=2, cover_letter_page_count=1, message="")
    outcome = bridge.GenerationOutcome(ok=True, job_id=job_id)
    outcome.details = {"spend": _spend(total, calls)}
    return outcome


def install() -> None:
    bridge.run_generation_with_progress = stub_run
