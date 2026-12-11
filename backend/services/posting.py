"""Shared preflight validation, before any provider or filesystem work."""

import re

MIN_JOB_DESCRIPTION = 50
_COMMAND_START = re.compile(
    r"^(?:(?:[^\s]*[/\\])?python(?:\d+(?:\.\d+)*)?(?:\.exe)?\s+"
    r"(?:[^\s]*[/\\])?cvtailor\.py(?:\s|$)"
    r"|cvtailor(?:\.py)?\s+(?:--\S+|generate\b))",
    re.I,
)


def validate_posting(text: str, min_length: int = MIN_JOB_DESCRIPTION) -> str:
    text = (text or "").strip()
    first = next(
        (
            line.strip()
            for line in text.splitlines()
            if line.strip() and not line.strip().startswith("```")
        ),
        "",
    )
    if _COMMAND_START.match(first):
        raise ValueError(
            "The job description starts with a CV Tailor command. "
            "The clipboard may contain the command instead of the posting."
        )
    if len(text) < min_length:
        raise ValueError(
            f"Job description is too short ({len(text)} characters). "
            f"Paste the full posting; at least {min_length} characters."
        )
    return text


# --- where a posting came from (ADR 0021, WP12) ----------------------------------------------

#: The fields a posting's provenance may hold. Nothing else is ever stored.
PROVENANCE_FIELDS = ("url", "source", "posted_at", "transferred_at")
_PROVENANCE_LIMITS = {"url": 2048, "source": 200, "posted_at": 40, "transferred_at": 40}


def _iso_moment(value: str, field: str) -> str:
    """A calendar date (``2026-11-20``) or an ISO date-time, unchanged; else ``ValueError``."""
    from datetime import date, datetime

    try:
        if len(value) == 10:
            date.fromisoformat(value)
        else:
            datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        label = "posted date" if field == "posted_at" else "transfer time"
        raise ValueError(f"The {label} must be a date such as 2026-11-20.") from None
    return value


def clean_posting_provenance(provenance, *, drop_invalid: bool = False) -> dict:
    """Validated provenance: only the known fields, as strings, blanks dropped.

    The URL must be an ``http`` or ``https`` address with a host and no credentials or
    spaces; it is stored and shown as plain text, never fetched. Dates are ISO dates or
    date-times. Raises ``ValueError`` with a message for the user, or with ``drop_invalid``
    leaves an unusable field out and keeps the others.
    """
    if provenance is None:
        return {}
    if not isinstance(provenance, dict):
        raise ValueError("The posting's source details are not in a usable form.")
    cleaned = {}
    for field in PROVENANCE_FIELDS:
        try:
            value = _clean_field(field, provenance.get(field))
        except ValueError:
            if drop_invalid:
                continue
            raise
        if value:
            cleaned[field] = value
    return cleaned


def _clean_field(field: str, value):
    """One provenance field, cleaned; ``None`` when blank. Raises ``ValueError``."""
    from urllib.parse import urlsplit

    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("The posting's source details must be text.")
    value = value.strip()
    if not value:
        return None
    if len(value) > _PROVENANCE_LIMITS[field] or any(ord(c) < 32 for c in value):
        raise ValueError(f"The posting's {field.replace('_', ' ')} is too long or contains control characters.")
    if field == "url":
        parsed = urlsplit(value)
        if (parsed.scheme.lower() not in ("http", "https") or not parsed.hostname
                or parsed.username is not None or parsed.password is not None
                or any(c.isspace() for c in value)):
            raise ValueError("The posting URL must be a web address starting with http:// or https://.")
    elif field in ("posted_at", "transferred_at"):
        value = _iso_moment(value, field)
    return value


def write_posting_provenance(source_folder, provenance: dict) -> None:
    """Write already-cleaned provenance beside the accepted posting, never in the profile."""
    import json
    from pathlib import Path

    from services.safe_files import write_text

    write_text(Path(source_folder) / "posting_provenance.json", json.dumps(provenance, indent=2))
