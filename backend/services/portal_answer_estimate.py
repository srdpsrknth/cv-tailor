"""A free, before-you-pay estimate for drafting portal answers.

It runs the real :func:`services.portal_answers.draft_answers` against a provider that
only records the prompt and then refuses, so the estimate always matches what drafting
would send and nothing leaves the machine. Prices come from ``services.pricing``; an
unpriced model gives no figure rather than a guess.
"""

from __future__ import annotations

import math
from typing import Sequence

from models.portal_answers import AnswerQuestion, PublicAnswerSource
from services import pricing
from services.generation_estimate import CHARS_PER_TOKEN, approx_tokens
from services.portal_answers import draft_answers
from services.provider import Provider, ProviderError

#: Tokens each answer adds beyond its text: the id, evidence ids and JSON framing.
ANSWER_OVERHEAD_TOKENS = 60
#: Characters assumed for an answer with no stated limit.
DEFAULT_ANSWER_CHARACTERS = 1200
#: Characters per word used to turn a word limit into a length.
CHARACTERS_PER_WORD = 6


class _Capture(Provider):
    def __init__(self, name: str) -> None:
        self.name = name
        self.prompt = ""

    def generate(self, prompt, *, schema=None, max_tokens=None, model=None):
        self.prompt = prompt
        raise ProviderError("Estimate only: nothing was sent.")


def _answer_tokens(question: AnswerQuestion) -> int:
    characters = question.max_characters or (
        question.max_words * CHARACTERS_PER_WORD if question.max_words else DEFAULT_ANSWER_CHARACTERS
    )
    return math.ceil(characters / CHARS_PER_TOKEN) + ANSWER_OVERHEAD_TOKENS


def estimate_draft(
    config,
    profile_id: str,
    job_id: str,
    questions: Sequence[AnswerQuestion],
    *,
    public_sources: Sequence[PublicAnswerSource] = (),
    use_current_profile: bool = False,
) -> dict:
    """Plain data: counts, token estimates, ``cost_usd`` (or ``None``), ``model``, the
    configured cap, and ``problems`` that would stop a draft before any provider call."""
    capture = _Capture(config.provider_name)
    batch = draft_answers(
        config, profile_id=profile_id, job_id=job_id, questions=questions, provider=capture,
        use_current_profile=use_current_profile, public_sources=public_sources,
    )
    selected = [question for question in questions if not question.manual_only]
    model = config.model_for("portal_answers")
    problems = list(batch.warnings)
    # Failures before the provider call say why; "unavailable" after it is our own refusal.
    if not capture.prompt:
        problems += sorted({d.message for d in batch.drafts if d.status == "unavailable" and d.message})
    input_tokens = approx_tokens(capture.prompt) if capture.prompt else 0
    output_tokens = min(
        sum(_answer_tokens(question) for question in selected), config.max_output_tokens
    ) if capture.prompt else 0
    priced = pricing.is_priced(model, config.provider_name)
    cost = pricing.estimate_cost(input_tokens, output_tokens, model, provider=config.provider_name) if (
        capture.prompt and priced) else None
    return {
        "questions": len(questions),
        "to_draft": len(selected) if capture.prompt else 0,
        "manual": len(questions) - len(selected),
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cost_usd": cost,
        "priced": priced,
        "model": model,
        "cost_cap_usd": config.max_cost_usd,
        "problems": problems,
    }
