"""Typed service errors -> HTTP status codes with user-safe messages (WP3).

The router never lets a traceback reach the browser. Every route body runs inside
:func:`translate`, which maps the services' own exception classes to a status and a
stable ``code``. Anything unrecognised becomes a generic 500 and is logged server-side
only: its text may hold a path or an internal detail, so it is not shown.

The response body is ``{"detail": {"code", "message", "problems"}}`` (see
``schemas.ErrorResponse``).
"""
from __future__ import annotations

import contextlib
import logging
from typing import Iterator, List, Optional

from fastapi import HTTPException
from pydantic import ValidationError as PydanticValidationError

logger = logging.getLogger("cvtailor.api_v2")

#: The message ``LLMService`` raises when ``CVTAILOR_MAX_COST_USD`` stops a run. There
#: is no dedicated exception class for it yet (see the WP3 report), so this prefix is
#: the one place it is recognised.
BUDGET_MESSAGE_PREFIX = "Cost cap reached"


def api_error(status: int, code: str, message: str, problems: Optional[List[dict]] = None) -> HTTPException:
    return HTTPException(
        status_code=status,
        detail={"code": code, "message": message, "problems": list(problems or [])},
    )


def classify_run_error(message: str) -> Optional[str]:
    """A ``code`` for a failed run's error text, so the UI can show the right state."""
    if not message:
        return None
    if BUDGET_MESSAGE_PREFIX in message:
        return "budget_exceeded"
    for prefix, code in (
        ("ProviderError", "provider_error"), ("LLMServiceError", "provider_error"),
        ("LaTeXRendererError", "renderer_error"), ("DocxRendererError", "renderer_error"),
        ("ConfigError", "config_error"), ("ProfileMismatchError", "profile_mismatch"),
        ("UnknownProfileError", "unknown_profile"), ("InvalidProfileIdError", "invalid_profile"),
    ):
        if message.startswith(prefix):
            return code
    return "generation_failed"


def _mapping():
    """``(exception class, status, code)``, most specific first. Imported lazily."""
    from config import ConfigError
    from renderers.docx_renderer import DocxRendererError
    from renderers.latex_renderer import LaTeXRendererError
    from services.application_render import RenderValidationError
    from services.claim_acceptance import ClaimError
    from services.generation_progress import GenerationCancelled
    from services.portal_answer_editor import AnswerEditorError
    from services.portal_answer_store import AnswerSheetConflict
    from services.profile_edit import ProfileEditError
    from services.profile_store import (
        InvalidProfileIdError, ProfileMismatchError, ProfileStoreError, UnknownProfileError,
    )
    from services.provider import ProviderError
    from jobsearch.manage import SourceEditError
    from jobsearch.query import QueryError
    from jobsearch.rank import CursorError
    from jobsearch.storage import RevisionConflict
    from jobsearch.state import ShortlistError, StateFileError, UnknownPosting

    return (
        (InvalidProfileIdError, 400, "invalid_profile"),
        (UnknownProfileError, 404, "unknown_profile"),
        (ProfileMismatchError, 409, "profile_mismatch"),
        (ProfileStoreError, 400, "profile_error"),
        (AnswerSheetConflict, 409, "answer_conflict"),
        (ProfileEditError, 422, "profile_edit_invalid"),
        (RenderValidationError, 422, "render_invalid"),
        (ClaimError, 422, "claim_error"),
        (AnswerEditorError, 502, "draft_failed"),
        (LaTeXRendererError, 503, "renderer_error"),
        (DocxRendererError, 503, "renderer_error"),
        (ProviderError, 502, "provider_error"),
        (ConfigError, 503, "config_error"),
        (GenerationCancelled, 409, "cancelled"),
        (RevisionConflict, 409, "stale_sources"),
        (SourceEditError, 422, "source_invalid"),
        (QueryError, 400, "invalid_query"),
        (CursorError, 400, "invalid_cursor"),
        (UnknownPosting, 404, "unknown_posting"),
        (ShortlistError, 422, "shortlist_invalid"),
        (StateFileError, 409, "state_unreadable"),
    )


def _problems(error) -> List[dict]:
    problems = getattr(error, "problems", None)
    if isinstance(problems, list):
        return [{"path": str(p.get("path", "")), "message": str(p.get("message", ""))}
                for p in problems if isinstance(p, dict)]
    messages = getattr(error, "messages", None)
    if isinstance(messages, list):
        return [{"path": "", "message": str(m)} for m in messages]
    return []


def to_http(error: BaseException) -> HTTPException:
    """The HTTP error for one service exception."""
    if isinstance(error, HTTPException):
        return error
    message = str(error) or type(error).__name__
    if BUDGET_MESSAGE_PREFIX in message:
        return api_error(402, "budget_exceeded", message)
    for cls, status, code in _mapping():
        if isinstance(error, cls):
            return api_error(status, code, message, _problems(error))
    if isinstance(error, FileNotFoundError):
        return api_error(404, "not_found", "The requested file was not found.")
    if isinstance(error, PydanticValidationError):
        # Its text quotes the rejected input (``input_value=...``): never show it.
        logger.warning("Validation error in /api/v2: %s", error.errors(include_input=False, include_url=False))
        return api_error(400, "invalid_request",
                         "A saved settings file or a request value is not valid. Check the values and try again; "
                         "the details are in the server log.")
    if isinstance(error, ValueError):
        # The services raise ValueError with a sentence written for the user
        # ("Application 'x' not found", "The saved CV changed ..."); some name the field.
        return api_error(400, "invalid_request", message, _problems(error))
    logger.exception("Unhandled error in /api/v2", exc_info=error)
    return api_error(500, "internal_error", "Something went wrong on the local server. The details are in its log.")


@contextlib.contextmanager
def translate() -> Iterator[None]:
    """Run a route body, converting any service error into an :class:`HTTPException`."""
    try:
        yield
    except HTTPException:
        raise
    except Exception as error:  # noqa: BLE001 - every error is translated, none leaks
        raise to_http(error) from None

