"""Before a paid run: what it would probably cost, and whether it would be free (WP1).

Two read-only questions a UI must answer **before** asking the user to confirm a paid
generation (CAPABILITIES.md section 5, invariant 3):

* :func:`would_hit_cache` -- would ``tailor_documents`` serve a stored, validated
  generation instead of calling a model? It builds the **real** cache key through the
  same code path a run uses (``tailor_service.prepare_generation`` and
  ``generation_cache_key``; ADR 0015/0029) and re-runs the same free validation gate a
  hit is subjected to, so "free repeat" is promised only when the run would honour it.
* :func:`estimate_generation` -- a cost **range** from :mod:`services.pricing` and the
  sizes of the prompts that would actually be sent, together with the configured cap
  (``CVTAILOR_MAX_COST_USD``) and how fresh the price table is.

Neither function calls a provider, needs an API key, or writes anything. Both fail
closed on the candidate id exactly as a run does (ADR 0003).

**What the estimate is, honestly.** Input sizes are measured from the real prompts but
converted to tokens with a characters-per-token ratio, because no tokenizer is
installed; output sizes are typical figures, not measurements. ``low`` is the best
case (one CV call and one letter call); ``high`` is the worst case the pipeline's own
retry limits allow, with every reply at the configured output-token ceiling. The real
charge comes from the provider at run time (OpenRouter reports it per call) and is
what the run's progress events and manifest record.
"""
from __future__ import annotations

import math
from datetime import date
from typing import Optional

from config import Config
from models.profile import Profile
from services import pricing
from services.pipeline import MAX_LAYOUT_ATTEMPTS, MAX_VALIDATION_ATTEMPTS, DocumentGenerator
from services.profile_store import ProfileMismatchError, UnknownProfileError, resolve_profile_id
from services.validation import ProfileRules

#: Characters per token used to size prompts. English prose and JSON tokenise at
#: roughly 3.5-4.5 characters per token on current models; 4 is the conventional
#: midpoint. Stated in every estimate so nobody mistakes it for a count.
CHARS_PER_TOKEN = 4

#: Typical reply sizes, in tokens, for one successful call of each task. These are
#: planning figures (a complete two-page CV as JSON, a four-paragraph letter, a
#: layout-retry delta), not measurements; ``high`` does not rely on them.
TYPICAL_OUTPUT_TOKENS = {"cv": 3500, "cover_letter": 900, "layout_retry": 1200}

#: The layout-retry brief that precedes the current CV JSON, in tokens (typical).
TYPICAL_LAYOUT_BRIEF_TOKENS = 1500

#: Layout retries are paid only when the CV overflows two pages.
MAX_LAYOUT_RETRIES = MAX_LAYOUT_ATTEMPTS - 1


def approx_tokens(text: str) -> int:
    """A token estimate for ``text`` (see :data:`CHARS_PER_TOKEN`)."""
    return math.ceil(len(text or "") / CHARS_PER_TOKEN)


# --- shared preparation ---------------------------------------------------------------


def _prepare(
    config: Config,
    profile_id: Optional[str],
    job_description: str,
    *,
    company_name: Optional[str],
    role_title: Optional[str],
    work_country: Optional[str],
    profile: Optional[Profile],
    rules: Optional[ProfileRules],
):
    """Resolve the candidate and build the prompts a run would send. No model call."""
    from services.posting import validate_posting
    from services.tailor_service import prepare_generation

    if not job_description or not job_description.strip():
        raise ValueError("Job description is empty.")
    job_description = validate_posting(job_description)
    resolved = resolve_profile_id(config, profile_id)
    store = config.store
    if config.profile_path is None:
        if not store.exists(resolved):
            raise UnknownProfileError(store.unknown_message(resolved))
        stored = store.load(resolved)
        if profile is None:
            profile = stored
        elif stored.identity.full_name != profile.identity.full_name:
            raise ProfileMismatchError(
                f"The profile for {resolved!r} is {stored.identity.full_name!r}, but the "
                f"profile passed in is {profile.identity.full_name!r}."
            )
    elif profile is None:
        profile = config.load_profile()
    prepared = prepare_generation(
        config,
        resolved,
        profile,
        job_description,
        company_name=company_name,
        role_title=role_title,
        work_country=work_country,
        rules=rules,
    )
    return resolved, profile, prepared


def _cache_check(config, resolved, profile, prepared, *, use_cache: bool) -> dict:
    from services.tailor_service import (
        _cache_read,
        generation_cache,
        generation_cache_key,
    )

    key = generation_cache_key(prepared, config)
    cache = generation_cache(config, resolved)
    stored = cache.path_for(key).is_file()
    result = {
        "hit": False,
        "use_cache": bool(use_cache),
        "stored": stored,
        "key": key,
        "reason": "",
        "created_at": None,
        "provider": None,
        "models": None,
        "original_cost_usd": None,
    }
    if not use_cache:
        result["reason"] = "A fresh draft was requested, so the cache is not read."
        return result
    if not stored:
        result["reason"] = "No stored generation matches this posting, profile, prompts and model."
        return result
    # The same free gate a hit passes through at run time. ``service`` is never used by
    # ``restore``, so no provider is constructed and no key is needed.
    generator = DocumentGenerator(
        service=None, profile=profile, rules=prepared.rules,
        layout_guidance=prepared.layout_guidance,
    )
    _cv, _cl, entry = _cache_read(
        cache, key, generator, prepared.work_country,
        prepared.company_name, prepared.role_title,
    )
    if entry is None:
        result["reason"] = (
            "A stored generation exists but is unreadable or no longer passes the "
            "current checks, so the run would draft afresh."
        )
        return result
    usage = entry.usage if isinstance(entry.usage, dict) else {}
    cost = usage.get("estimated_cost_usd")
    result.update(
        hit=True,
        reason="A stored, validated generation would be reused: no paid calls.",
        created_at=entry.created_at,
        provider=entry.provider,
        models=dict(entry.models or {}),
        original_cost_usd=cost if isinstance(cost, (int, float)) else None,
    )
    return result


# --- public API -----------------------------------------------------------------------


def would_hit_cache(
    config: Config,
    profile_id: Optional[str],
    job_description: str,
    *,
    company_name: Optional[str] = None,
    role_title: Optional[str] = None,
    work_country: Optional[str] = None,
    use_cache: bool = True,
    profile: Optional[Profile] = None,
    rules: Optional[ProfileRules] = None,
) -> dict:
    """Whether a run with these inputs would be served from the cache, as plain data.

    Keys: ``hit`` (the run would make no paid call), ``use_cache``, ``stored`` (an
    entry file exists under the key, valid or not), ``key`` (the real ADR 0015/0029
    digest), ``reason`` (one sentence for a person), and, on a hit, ``created_at``,
    ``provider``, ``models`` and ``original_cost_usd`` of the run that paid for it.

    A hit here is the same decision ``tailor_documents`` would make now. It can still
    become a miss later if the profile, prompts, guidance or model change first.
    """
    resolved, profile, prepared = _prepare(
        config, profile_id, job_description,
        company_name=company_name, role_title=role_title, work_country=work_country,
        profile=profile, rules=rules,
    )
    return _cache_check(config, resolved, profile, prepared, use_cache=use_cache)


def _call_cost(model: str, provider: str, input_tokens: int, output_tokens: int) -> float:
    return pricing.estimate_cost(input_tokens, output_tokens, model, provider=provider)


def price_freshness(provider: str, *, today: Optional[date] = None) -> dict:
    """How current the price table is for ``provider``, as plain data."""
    entry = pricing.PRICE_SOURCES.get(provider) or {}
    return {
        "provider": provider,
        "verified_on": entry.get("verified_on"),
        "source": entry.get("source"),
        "age_days": pricing.source_age_days(provider, today=today),
        "max_age_days": pricing.PRICE_MAX_AGE_DAYS,
        "stale": pricing.is_stale(provider, today=today),
        "message": pricing.staleness_message(provider, today=today),
    }


def estimate_generation(
    config: Config,
    profile_id: Optional[str],
    job_description: str,
    *,
    company_name: Optional[str] = None,
    role_title: Optional[str] = None,
    work_country: Optional[str] = None,
    use_cache: bool = True,
    profile: Optional[Profile] = None,
    rules: Optional[ProfileRules] = None,
    today: Optional[date] = None,
) -> dict:
    """A pre-run cost estimate for one generation, as plain data. Never calls a model.

    ``cost_usd`` is the range for a **fresh** run; ``expected_cost_usd`` is what this
    request is expected to cost, which is zero when :func:`would_hit_cache` says the
    stored generation will be reused. See the module docstring for what ``low`` and
    ``high`` assume.
    """
    resolved, profile, prepared = _prepare(
        config, profile_id, job_description,
        company_name=company_name, role_title=role_title, work_country=work_country,
        profile=profile, rules=rules,
    )
    cache = _cache_check(config, resolved, profile, prepared, use_cache=use_cache)
    provider = config.provider_name
    models = {task: config.model_for(task) for task in ("cv", "cover_letter", "layout_retry")}
    priced = {task: pricing.is_priced(model, provider) for task, model in models.items()}
    ceiling = int(getattr(config, "max_output_tokens", 0) or 0) or max(
        TYPICAL_OUTPUT_TOKENS.values()
    )

    cv_in = approx_tokens(prepared.cv_prompt)
    cl_in = approx_tokens(prepared.cl_prompt)

    # Best case: one CV draft and one letter, both valid first time, CV fits two pages.
    low = _call_cost(models["cv"], provider, cv_in, TYPICAL_OUTPUT_TOKENS["cv"]) + _call_cost(
        models["cover_letter"], provider, cl_in, TYPICAL_OUTPUT_TOKENS["cover_letter"]
    )

    # Worst case the pipeline allows: every document needs all its validation
    # attempts (each correction re-sends the prompt plus the previous reply), and the
    # CV needs every layout retry, each with all its validation attempts. Every reply
    # is at the output ceiling.
    def corrections(task: str, prompt_tokens: int) -> float:
        total = 0.0
        for attempt in range(MAX_VALIDATION_ATTEMPTS):
            sent = prompt_tokens + (ceiling if attempt else 0)
            total += _call_cost(models[task], provider, sent, ceiling)
        return total

    retry_in = TYPICAL_LAYOUT_BRIEF_TOKENS + ceiling
    high = (
        corrections("cv", cv_in)
        + corrections("cover_letter", cl_in)
        + MAX_LAYOUT_RETRIES * corrections("layout_retry", retry_in)
    )
    max_calls = MAX_VALIDATION_ATTEMPTS * (2 + MAX_LAYOUT_RETRIES)

    cost = {"low": round(low, 6), "high": round(high, 6)}
    expected = {"low": 0.0, "high": 0.0} if cache["hit"] else dict(cost)

    cap_usd = getattr(config, "max_cost_usd", None)
    cap = {
        "configured": cap_usd is not None,
        "usd": cap_usd,
        "low_exceeds": cap_usd is not None and not cache["hit"] and cost["low"] >= cap_usd,
        "high_exceeds": cap_usd is not None and not cache["hit"] and cost["high"] >= cap_usd,
        "note": (
            "No cost cap is configured (CVTAILOR_MAX_COST_USD)."
            if cap_usd is None
            else (
                f"The run stops after the call that brings spend to ${cap_usd:.4f}; "
                "drafts made so far are kept."
            )
        ),
    }
    prices = price_freshness(provider, today=today)

    notes = [
        f"Input tokens are approximate ({CHARS_PER_TOKEN} characters per token).",
        "Output tokens use typical sizes for the low figure and the configured "
        f"ceiling ({ceiling:,} per call) for the high figure.",
        "The provider's own reported charge, where it gives one, replaces this "
        "estimate once the run starts.",
    ]
    unpriced = sorted({models[t] for t, ok in priced.items() if not ok})
    if unpriced:
        notes.append(
            "Not in the verified price table, priced at the default model's rate: "
            + ", ".join(unpriced) + "."
        )
    if prices["message"]:
        notes.append(prices["message"])

    if cache["hit"]:
        label = "Free: a stored generation will be reused (no paid calls)."
    else:
        label = f"Estimated ${cost['low']:.4f}–${cost['high']:.4f} for a fresh draft."

    return {
        "profile_id": resolved,
        "provider": provider,
        "models": models,
        "priced": priced,
        "unpriced_models": unpriced,
        "tokens": {
            "cv_prompt": cv_in,
            "cover_letter_prompt": cl_in,
            "layout_retry_prompt": retry_in,
            "output_typical": dict(TYPICAL_OUTPUT_TOKENS),
            "output_ceiling": ceiling,
            "basis": f"approximate: {CHARS_PER_TOKEN} characters per token",
        },
        "calls": {"min": 0 if cache["hit"] else 2, "max": 0 if cache["hit"] else max_calls},
        "cost_usd": cost,
        "expected_cost_usd": expected,
        "is_estimate": True,
        "label": label,
        "cache": cache,
        "cap": cap,
        "prices": prices,
        "notes": notes,
    }
