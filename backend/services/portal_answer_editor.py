"""Portal-answer editor operations as plain data, for any interface.

The Streamlit editor and the web API both load, extend, draft and save an application's
portal answers. The rules live here: question limits, how pasted text is split, how
confirmed facts are parsed, which questions are sent to the model, and which answers are
saved. Interfaces keep only their widgets. Everything crossing this boundary is a dict,
list or string, so it can be serialised as JSON.

Drafting calls the configured provider (paid); nothing else here does.
"""

from __future__ import annotations

import re
from uuid import uuid4

from pydantic import ValidationError

from models.portal_answers import AnswerEdit, AnswerQuestion, AnswerSheet, PublicAnswerSource
from models.profile import Profile
from services.portal_answers import MAX_QUESTIONS

#: Most public sources one answer sheet may hold (the model's own list limit).
MAX_PUBLIC_SOURCES = next(
    meta.max_length for meta in AnswerSheet.model_fields["public_sources"].metadata if hasattr(meta, "max_length")
)

__all__ = [
    "AnswerEditorError", "MAX_QUESTIONS", "add_public_source", "can_use_snapshot",
    "draft_selected_answers", "MAX_PUBLIC_SOURCES", "load_editor", "new_question_id", "parse_confirmed_facts",
    "save_editor", "split_pasted_questions",
]


class AnswerEditorError(ValueError):
    """A drafting failure (configuration, provider, store or I/O) with a displayable message."""


def new_question_id() -> str:
    return uuid4().hex


def split_pasted_questions(text: str) -> list[str]:
    """Questions separated by a blank line; a question may span several lines."""
    return [part.strip() for part in re.split(r"\r?\n[ \t]*\r?\n", text) if part.strip()]


def parse_confirmed_facts(text: str) -> tuple[str, ...]:
    """One fact per non-blank line."""
    return tuple(line.strip() for line in text.splitlines() if line.strip())


def can_use_snapshot(snapshot) -> bool:
    """Whether the saved profile snapshot can ground a draft."""
    try:
        Profile.model_validate(snapshot)
    except ValidationError:
        return False
    return True


def add_public_source(url: str, snippet: str) -> dict:
    """Validate a manually supplied public source. Raises ``ValueError`` with the reason."""
    source = PublicAnswerSource(url=url, snippet=snippet)
    return {"url": source.url, "snippet": source.snippet}


def load_editor(config, profile_id: str, job_id: str) -> dict:
    """The saved editor state: questions (each with its saved ``answer``), sources, revision."""
    from services.portal_answer_store import load_answer_sheet

    sheet = load_answer_sheet(config, profile_id=profile_id, job_id=job_id)
    edits = {edit.question_id: edit.text for edit in sheet.edits}
    return {
        "questions": [
            {
                "id": question.id,
                "text": question.text,
                "max_characters": question.max_characters,
                "max_words": question.max_words,
                "notes": question.notes,
                "confirmed_facts": list(question.confirmed_facts),
                "manual_only": question.manual_only,
                "answer": edits.get(question.id, ""),
            }
            for question in sheet.questions
        ],
        "public_sources": [{"url": source.url, "snippet": source.snippet} for source in sheet.public_sources],
        "revision": sheet.revision,
        "warnings": list(sheet.warnings),
    }


def _question(values: dict) -> AnswerQuestion:
    return AnswerQuestion(
        id=values["id"], text=values["text"],
        max_characters=values.get("max_characters"), max_words=values.get("max_words"),
        notes=values.get("notes", ""), confirmed_facts=tuple(values.get("confirmed_facts", ())),
        manual_only=values.get("manual_only", False),
    )


def _sources(public_sources) -> list[PublicAnswerSource]:
    return [PublicAnswerSource(url=item["url"], snippet=item["snippet"]) for item in public_sources]


def draft_selected_answers(
    config, profile_id: str, job_id: str, questions, *, public_sources=(), use_current_profile=False,
) -> dict:
    """Send the selected questions to the configured model (paid) and return plain results.

    ``questions`` are dicts as in :func:`load_editor`. Returns ``{"drafts", "evidence",
    "warnings", "usage"}`` where ``usage`` is ``None`` or a dict with ``cost_usd`` and
    ``cost_source``. Raises :class:`AnswerEditorError`.
    """
    from config import ConfigError
    from services import provider as provider_module
    from services.portal_answers import draft_answers
    from services.profile_store import ProfileStoreError

    try:
        batch = draft_answers(
            config,
            profile_id=profile_id,
            job_id=job_id,
            questions=[_question(values) for values in questions],
            provider=provider_module.build_provider(config),
            use_current_profile=use_current_profile,
            public_sources=_sources(public_sources),
        )
    except (ConfigError, provider_module.ProviderError, ProfileStoreError, OSError, ValueError) as error:
        raise AnswerEditorError(str(error)) from error
    return {
        "drafts": [draft.model_dump(mode="json") for draft in batch.drafts],
        "evidence": [item.model_dump(mode="json") for item in batch.evidence],
        "warnings": list(batch.warnings),
        "usage": batch.usage.model_dump(mode="json") if batch.usage else None,
    }


def save_editor(
    config, profile_id: str, job_id: str, *, expected_revision, questions, answers, public_sources=(),
) -> dict:
    """Save the editor state as a new revision. ``answers`` maps question id to text.

    Blank answers are not stored. Returns ``{"revision", "warnings"}``; when ``warnings``
    is non-empty the saved history needs recovery and the caller keeps its old revision.
    """
    from services.portal_answer_store import save_answer_sheet

    built = [_question(values) for values in questions]
    edits = [
        AnswerEdit(question_id=question.id, text=answers[question.id])
        for question in built
        if answers.get(question.id, "").strip()
    ]
    saved = save_answer_sheet(
        config, profile_id=profile_id, job_id=job_id, expected_revision=expected_revision,
        questions=built, edits=edits, public_sources=_sources(public_sources),
    )
    return {"revision": saved.revision, "warnings": list(saved.warnings)}
