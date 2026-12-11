"""Explainable ranking, the global limit with a cursor, and the funnel (R6, R16, D1, D15).

The score is the count of distinct named positive signals (ADR 0033 §7). Each
dimension counts once and every result lists its reasons. Ties break on the known
posting date, newest first, then on the stable posting identity. Eligibility and
location confidence stay visible next to the score and never change it.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Optional

#: The named signal dimensions, in display order.
SIGNALS = (
    "query_in_title",
    "skills",
    "seniority_fit",
    "languages_met",
    "location_match",
    "sponsorship_offered",
    "recent",
)

#: Exclusion reasons, in pipeline order. Every hidden posting has exactly one.
EXCLUSION_REASONS = (
    "query_mismatch",
    "dismissed",
    "country_mismatch",
    "location_unknown",
    "city_mismatch",
    "not_remote",
    "not_english",
    "seniority_mismatch",
    "eligibility_check_hidden",
    "ineligible_hidden",
)

RECENT_DAYS = 30


@dataclass(frozen=True)
class Signal:
    name: str
    detail: str

    def as_dict(self) -> dict:
        return {"name": self.name, "detail": self.detail}


def order_key(score: int, posted_at: Optional[datetime], identity: str) -> tuple:
    timestamp = posted_at.timestamp() if posted_at else float("-inf")
    return (-score, -timestamp, identity)


def is_recent(posted_at: Optional[datetime], now: datetime) -> bool:
    return bool(posted_at) and now - posted_at <= timedelta(days=RECENT_DAYS)


# --- cursor -----------------------------------------------------------------------------------

class CursorError(ValueError):
    """A cursor from another search or snapshot. Start the search again."""


def request_fingerprint(material: dict) -> str:
    encoded = json.dumps(material, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:16]


def encode_cursor(offset: int, snapshot_id: str, request_id: str) -> str:
    raw = json.dumps({"o": offset, "s": snapshot_id, "r": request_id}, separators=(",", ":"))
    return base64.urlsafe_b64encode(raw.encode("utf-8")).decode("ascii").rstrip("=")


def decode_cursor(cursor: Optional[str], snapshot_id: str, request_id: str) -> int:
    if not cursor:
        return 0
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        data = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
        offset = data["o"]
    except (binascii.Error, ValueError, KeyError, TypeError, UnicodeError):
        raise CursorError("The page cursor is not valid. Run the search again.") from None
    if data.get("s") != snapshot_id or data.get("r") != request_id:
        raise CursorError("The page cursor belongs to a different search. Run the search again.")
    if type(offset) is not int or offset < 0:
        raise CursorError("The page cursor is not valid. Run the search again.")
    return offset


# --- funnel -----------------------------------------------------------------------------------

@dataclass
class Funnel:
    """Counts at each pipeline stage, with exclusions by reason (R6, D15).

    Invariant: ``deduplicated == ranked + sum(exclusions)``.
    """

    raw_records: int = 0
    normalized: int = 0
    parse_errors: int = 0
    deduplicated: int = 0
    duplicates_merged: int = 0
    matched: int = 0
    eligible: int = 0
    check: int = 0
    ineligible: int = 0
    ranked: int = 0
    displayed: int = 0
    #: Ranked postings first seen since the search's previous run (R30).
    new: int = 0
    exclusions: dict = field(default_factory=lambda: {reason: 0 for reason in EXCLUSION_REASONS})

    @property
    def hidden(self) -> int:
        return sum(self.exclusions.values())

    def exclude(self, reason: str) -> None:
        self.exclusions[reason] += 1

    def as_dict(self) -> dict:
        return {
            "raw_records": self.raw_records,
            "normalized": self.normalized,
            "parse_errors": self.parse_errors,
            "deduplicated": self.deduplicated,
            "duplicates_merged": self.duplicates_merged,
            "matched": self.matched,
            "eligible": self.eligible,
            "check": self.check,
            "ineligible": self.ineligible,
            "hidden": self.hidden,
            "ranked": self.ranked,
            "displayed": self.displayed,
            "new": self.new,
            "exclusions": dict(self.exclusions),
        }


def utcnow() -> datetime:
    return datetime.now(timezone.utc)
