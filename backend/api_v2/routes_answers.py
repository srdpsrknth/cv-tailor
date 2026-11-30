"""Portal-answers routes added by WP9 (the core answers routes are in ``routes``)."""
from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from services import app_bridge as bridge

from . import schemas as s
from .errors import translate
from .routes import PREFIX, Application, _ERRORS, application
from .security import local_only

router = APIRouter(
    prefix=PREFIX, dependencies=[Depends(local_only)], tags=["v2"],
    generate_unique_id_function=lambda route: route.name,
)


class AnswersEstimate(BaseModel):
    questions: int
    to_draft: int
    manual: int
    input_tokens: int
    output_tokens: int
    #: ``None`` when the model has no verified price: the UI says so rather than guess.
    cost_usd: Optional[float] = None
    priced: bool
    model: str
    cost_cap_usd: Optional[float] = None
    #: Reasons a draft would stop before any provider call (missing sources, too long, cap).
    problems: List[str]


@router.post("/profiles/{profile_id}/applications/{job_id}/answers/estimate",
             response_model=AnswersEstimate, responses=_ERRORS)
def estimate_answers(body: s.AnswersDraftRequest, app: Application = Depends(application)):
    """Free: what drafting these questions would send and roughly cost. Never calls a provider."""
    with translate():
        return bridge.answers_estimate(
            app.config, app.profile_id, app.job_id, [q.model_dump() for q in body.questions],
            public_sources=[p.model_dump() for p in body.public_sources],
            use_current_profile=body.use_current_profile,
        )
