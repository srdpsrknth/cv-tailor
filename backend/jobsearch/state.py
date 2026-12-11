"""Per-profile job-search state: sweep and expiry, runs, and the shortlist (R17, R18, R30).

Two small JSON sidecars live next to the profile's other job-search files:

``job_state.json`` (the sweep)
    The seen-set and expiry, keyed by board and posting identity, plus when each
    search last ran. It is recorded from the fetched snapshot **before** any query or
    filter, so what a search looked for never decides what counts as missing (D9).
    Only a fresh, complete inventory of a board can count a posting as absent; a
    failed, partial, cached, cancelled or unconsulted board never does, and an
    aggregator's query window is never complete. A posting expires after two
    complete absences and comes back to life when it is seen again. Records are
    pruned 90 days after they were last seen and the file is capped in size (ADR 0033 §8).

``job_shortlist.json`` (the shortlist)
    Saved, applied (with the application id when known) and dismissed postings.
    Dismissed postings stay hidden in later searches, through every alias the search
    proved for them. A sweep never prunes or expires a shortlist entry.

The store syncs between devices (OneDrive). Writes are atomic under the same lock
the other sidecars use, the files stay small, and only the main file is read: a sync
conflict copy beside it is left alone for the store doctor. An unreadable sweep file
is set aside and rebuilt (it holds nothing a later search cannot relearn); an
unreadable shortlist is never overwritten.
"""
from __future__ import annotations

import json
import os
import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable, Mapping, Optional

from jobsearch.storage import _atomic_write, _write_lock, profile_document_path

STATE_FILENAME = "job_state.json"
SHORTLIST_FILENAME = "job_shortlist.json"
STATE_VERSION = 1

#: Complete inventories a posting must be missing from before it counts as expired.
EXPIRE_AFTER_ABSENCES = 2
#: Sweep records are dropped this long after the posting was last seen.
PRUNE_AFTER = timedelta(days=90)
#: Hard caps keep the synced files small (about 200 bytes per posting record).
MAX_POSTINGS = 20_000
MAX_RUNS = 200
MAX_SHORTLIST = 5_000

STATUSES = ("saved", "applied", "dismissed")
#: The run record of searches made without a saved search.
ADHOC_RUN = ""

_KEY_MAX = 512
#: The application id rule of ``api_v2.routes.JOB_ID`` (the saved application's folder name).
_APPLICATION_ID = re.compile(r"^[A-Za-z0-9_][\w.-]*$")
_TEXT_MAX = 300
_URL_MAX = 2048


class StateFileError(ValueError):
    """A state file cannot be read. The message names the file, never its content."""


class ShortlistError(ValueError):
    """A shortlist change the service refuses."""


class UnknownPosting(ShortlistError):
    """The posting is neither on the shortlist nor in the search it was named from."""


# --- small helpers ----------------------------------------------------------------------------

def _iso(moment: Optional[datetime]) -> Optional[str]:
    return moment.astimezone(timezone.utc).isoformat(timespec="seconds") if moment else None


def _parse(value) -> Optional[datetime]:
    if not isinstance(value, str) or not value:
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def _second(moment: datetime) -> datetime:
    """Times are stored to the second; compare at the same precision."""
    return moment.astimezone(timezone.utc).replace(microsecond=0)


def _now(now: Optional[datetime]) -> datetime:
    return _second(now or datetime.now(timezone.utc))


def valid_key(key: object) -> str:
    """A posting key as the search reports it (``<source_id>:<provider id>``)."""
    if (not isinstance(key, str) or not key or len(key) > _KEY_MAX or ":" not in key
            or any(ord(ch) < 32 or ord(ch) == 127 for ch in key)):
        raise ShortlistError("Not a posting identifier from a search.")
    return key


def _text(value, limit: int = _TEXT_MAX) -> Optional[str]:
    if value is None:
        return None
    text = " ".join(str(value).split())
    return text[:limit] or None


def _read_json(path: Path):
    if path.is_symlink():
        raise StateFileError(f"{path.name} cannot be a symbolic link.")
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return None
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeError, ValueError, RecursionError):
        raise StateFileError(f"{path.name} is not valid JSON.") from None
    if not isinstance(data, dict) or data.get("version") != STATE_VERSION:
        raise StateFileError(f"{path.name} has an unknown format.")
    return data


def _write_json(path: Path, data: dict) -> None:
    encoded = json.dumps(data, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    _atomic_write(path, encoded.encode("utf-8"))


def _set_aside(path: Path, now: datetime) -> None:
    """Keep an unreadable file beside the new one instead of overwriting it."""
    target = path.with_name(f"{path.name}.unreadable-{now.strftime('%Y%m%dT%H%M%SZ')}")
    try:
        os.replace(path, target)
    except OSError:
        pass


def _path(profile_id: str, filename: str, store) -> Path:
    from jobsearch.service import _profile_store

    return profile_document_path(profile_id, filename, store=_profile_store(store))


# --- the sweep (R17) and runs (R30) -----------------------------------------------------------

#: Board states whose postings were really read (fresh or from the feed cache).
_READ_STATES = {"ok", "partial", "cached"}


@dataclass(frozen=True)
class Freshness:
    """What the sweep knows about one posting, for labels."""

    state: str  # "live", "missing", "expired" or "unknown"
    first_seen: Optional[datetime] = None
    last_seen: Optional[datetime] = None
    expired_at: Optional[datetime] = None
    absences: int = 0

    def as_dict(self) -> dict:
        return {"state": self.state, "first_seen": _iso(self.first_seen), "last_seen": _iso(self.last_seen),
                "expired_at": _iso(self.expired_at), "absences": self.absences}


UNKNOWN = Freshness("unknown")


@dataclass
class SweepState:
    """The decoded ``job_state.json``. Mutate it with :meth:`record_snapshot`."""

    boards: dict = field(default_factory=dict)
    postings: dict = field(default_factory=dict)
    runs: dict = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: Optional[Mapping]) -> "SweepState":
        if not data:
            return cls()
        def table(name):
            value = data.get(name)
            return {str(k): dict(v) for k, v in value.items() if isinstance(v, dict)} if isinstance(value, dict) else {}
        return cls(boards=table("boards"), postings=table("postings"), runs=table("runs"))

    def as_dict(self) -> dict:
        return {"version": STATE_VERSION, "boards": self.boards, "postings": self.postings, "runs": self.runs}

    # --- recording ------------------------------------------------------------------------

    def record_snapshot(self, snapshot, *, cancelled: bool = False) -> bool:
        """Learn from one fetched snapshot. Returns whether any board was read afresh.

        Idempotent: recording the same snapshot again changes nothing.
        """
        at = _second(snapshot.fetched_at)
        fresh_read = False
        for outcome in snapshot.boards:
            status = outcome.status
            board_id = status.source_id
            state = status.state.value
            if state not in _READ_STATES:
                continue  # failed, held, cancelled, skipped or link only: no evidence at all
            board = self.boards.setdefault(board_id, {"first_read": _iso(at)})
            fresh = state != "cached"
            fresh_read = fresh_read or (fresh and status.requests > 0)
            board["last_read"] = _iso(max(filter(None, (_parse(board.get("last_read")), at))))
            present = set()
            for job in outcome.jobs:
                key = job.key
                present.add(key)
                record = self.postings.get(key)
                if record is None:
                    self.postings[key] = {"board": board_id, "first_seen": _iso(at), "last_seen": _iso(at),
                                          "absences": 0}
                    continue
                first, last = _parse(record.get("first_seen")), _parse(record.get("last_seen"))
                record["board"] = board_id
                record["first_seen"] = _iso(min(filter(None, (first, at))))
                record["last_seen"] = _iso(max(filter(None, (last, at))))
                if fresh and (last is None or at >= last):
                    # Seen again in a fresh read: live, whatever the earlier sweeps said.
                    record["absences"] = 0
                    record.pop("expired_at", None)
            last_complete = _parse(board.get("last_complete"))
            if not (status.complete and fresh and not cancelled):
                continue  # only a fresh, complete inventory proves an absence
            if last_complete is not None and at <= last_complete:
                continue  # this inventory was already counted
            board["last_complete"] = _iso(at)
            for key, record in self.postings.items():
                if record.get("board") != board_id or key in present or record.get("expired_at"):
                    continue
                last = _parse(record.get("last_seen"))
                if last is not None and last >= at:
                    continue
                record["absences"] = int(record.get("absences") or 0) + 1
                if record["absences"] >= EXPIRE_AFTER_ABSENCES:
                    record["expired_at"] = _iso(at)
        return fresh_read

    def record_run(self, run_key: str, snapshot, *, new: int, ranked: int) -> None:
        """Move the run record of a search forward to this snapshot (R30)."""
        at = _second(snapshot.fetched_at)
        run = self.runs.get(run_key) or {}
        last = _parse(run.get("last_run"))
        if last is not None and at < last:
            return
        if last is None or at > last:
            run = {"previous_run": _iso(last), "last_run": _iso(at)}
        run.update({"new": int(new), "ranked": int(ranked)})
        self.runs[run_key] = run

    def update_run_counts(self, run_key: str, snapshot, *, new: int, ranked: int) -> None:
        """Refresh the counts of the run that produced ``snapshot`` (no new run)."""
        run = self.runs.get(run_key)
        if run and _parse(run.get("last_run")) == _second(snapshot.fetched_at):
            run.update({"new": int(new), "ranked": int(ranked)})

    def prune(self, now: datetime) -> None:
        """Drop records not seen for 90 days and keep the file within its caps."""
        cutoff = now - PRUNE_AFTER
        for key in [key for key, record in self.postings.items()
                    if (_parse(record.get("last_seen")) or cutoff) <= cutoff]:
            del self.postings[key]
        if len(self.postings) > MAX_POSTINGS:
            ordered = sorted(self.postings, key=lambda key: (self.postings[key].get("last_seen") or "", key))
            for key in ordered[: len(self.postings) - MAX_POSTINGS]:
                del self.postings[key]
        boards_in_use = {record.get("board") for record in self.postings.values()}
        for board_id in [board_id for board_id, board in self.boards.items()
                         if board_id not in boards_in_use
                         and (_parse(board.get("last_read")) or cutoff) <= cutoff]:
            del self.boards[board_id]
        for run_key in [run_key for run_key, run in self.runs.items()
                        if (_parse(run.get("last_run")) or cutoff) <= cutoff]:
            del self.runs[run_key]
        if len(self.runs) > MAX_RUNS:
            ordered = sorted(self.runs, key=lambda key: (self.runs[key].get("last_run") or "", key))
            for key in ordered[: len(self.runs) - MAX_RUNS]:
                del self.runs[key]

    # --- reading --------------------------------------------------------------------------

    def freshness(self, key: str) -> Freshness:
        record = self.postings.get(key)
        if record is None:
            return UNKNOWN
        first, last = _parse(record.get("first_seen")), _parse(record.get("last_seen"))
        expired = _parse(record.get("expired_at"))
        absences = int(record.get("absences") or 0)
        if expired is not None:
            state = "expired"
        elif absences:
            state = "missing"
        else:
            board = self.boards.get(record.get("board") or "", {})
            complete = _parse(board.get("last_complete"))
            state = "live" if complete is not None and last is not None and last >= complete else "unknown"
        return Freshness(state, first, last, expired, absences)

    def first_seen(self, key: str) -> Optional[datetime]:
        record = self.postings.get(key)
        return _parse(record.get("first_seen")) if record else None

    def baseline(self, run_key: str) -> Optional[datetime]:
        """Postings first seen after this time are new to the search (R30)."""
        run = self.runs.get(run_key)
        return _parse(run.get("previous_run")) if run else None

    def run(self, run_key: str) -> Optional[dict]:
        run = self.runs.get(run_key)
        if not run:
            return None
        return {"last_run_at": _iso(_parse(run.get("last_run"))),
                "previous_run_at": _iso(_parse(run.get("previous_run"))),
                "new": int(run.get("new") or 0), "ranked": int(run.get("ranked") or 0)}


def state_path(profile_id: str, *, store=None) -> Path:
    return _path(profile_id, STATE_FILENAME, store)


def _load_sweep(path: Path, now: datetime) -> SweepState:
    try:
        return SweepState.from_dict(_read_json(path))
    except StateFileError:
        # Everything in the sweep is relearned by later searches; set the bad file aside.
        _set_aside(path, now)
        return SweepState()


def load_sweep(profile_id: str, *, store=None) -> SweepState:
    """Read the sweep without changing it. An unreadable file reads as empty."""
    path = state_path(profile_id, store=store)
    try:
        return SweepState.from_dict(_read_json(path))
    except StateFileError:
        return SweepState()


@contextmanager
def update_sweep(profile_id: str, *, store=None, now: Optional[datetime] = None) -> Iterator[SweepState]:
    """Read, change and atomically replace ``job_state.json`` under its lock."""
    path = state_path(profile_id, store=store)
    moment = _now(now)
    with _write_lock(path):
        state = _load_sweep(path, moment)
        before = state.as_dict()
        before = json.dumps(before, sort_keys=True)
        yield state
        state.prune(moment)
        if json.dumps(state.as_dict(), sort_keys=True) != before or not path.exists():
            _write_json(path, state.as_dict())


# --- the shortlist (R18) ----------------------------------------------------------------------

@dataclass(frozen=True)
class Shortlist:
    """The decoded ``job_shortlist.json``: ``entries`` maps a posting key to its entry."""

    entries: dict = field(default_factory=dict)
    problem: Optional[str] = None

    def lookup(self) -> dict:
        """Every proven alias -> the entry key it belongs to."""
        table = {}
        for key, entry in self.entries.items():
            for alias in entry.get("aliases") or ():
                table.setdefault(alias, key)
        for key in self.entries:
            table[key] = key
        return table

    def dismissed_keys(self) -> frozenset:
        keys = set()
        for key, entry in self.entries.items():
            if entry.get("status") == "dismissed":
                keys.add(key)
                keys.update(entry.get("aliases") or ())
        return frozenset(keys)

    def entry_for(self, keys: Iterable[str]) -> Optional[tuple]:
        table = self.lookup()
        for key in keys:
            owner = table.get(key)
            if owner is not None:
                return owner, self.entries[owner]
        return None

    def counts(self) -> dict:
        counts = {status: 0 for status in STATUSES}
        for entry in self.entries.values():
            if entry.get("status") in counts:
                counts[entry["status"]] += 1
        return counts


def shortlist_path(profile_id: str, *, store=None) -> Path:
    return _path(profile_id, SHORTLIST_FILENAME, store)


def _decode_shortlist(data) -> dict:
    entries = data.get("entries") if data else None
    if entries is None:
        return {}
    if not isinstance(entries, dict):
        raise StateFileError(f"{SHORTLIST_FILENAME} has an unknown format.")
    return {key: dict(entry) for key, entry in entries.items()
            if isinstance(key, str) and isinstance(entry, dict) and entry.get("status") in STATUSES}


def load_shortlist(profile_id: str, *, store=None, strict: bool = False) -> Shortlist:
    """The profile's shortlist. A missing file is empty.

    An unreadable file raises :class:`StateFileError` when ``strict``; otherwise it
    reads as empty with ``problem`` set, so a search still runs (and hides nothing).
    """
    path = shortlist_path(profile_id, store=store)
    try:
        return Shortlist(_decode_shortlist(_read_json(path)))
    except StateFileError as error:
        if strict:
            raise StateFileError(f"{error} Fix or remove the file in the profile folder; "
                                 "the shortlist is not changed until then.") from None
        return Shortlist({}, problem=str(error))


def _retained_posting(job, label: Optional[str]) -> dict:
    """The posting metadata kept with an entry, within the source's retention rules."""
    from jobsearch.registry import SOURCE_REGISTRY

    registration = SOURCE_REGISTRY.get(job.family)
    transient = registration is not None and registration.capabilities.cache == "memory"
    url = job.url if isinstance(job.url, str) and job.url.startswith(("https://", "http://")) else ""
    posting = {"title": _text(job.title), "url": url[:_URL_MAX], "source": job.source,
               "source_label": _text(label) or job.source}
    if not transient:
        # Sources whose terms allow only transient viewing keep the link and title only.
        posting.update({
            "company": _text(job.company),
            "location": _text(job.location_raw),
            "country": job.country.value,
            "posted_at": job.posted_at.isoformat() if job.posted_at else None,
            "attribution": _text(job.attribution),
        })
    return {name: value for name, value in posting.items() if value is not None}


def set_status(profile_id: str, key: str, status: Optional[str], *, store=None, job=None,
               label: Optional[str] = None, aliases: Iterable[str] = (),
               application_id: Optional[str] = None, now: Optional[datetime] = None) -> tuple:
    """Save, mark applied, dismiss or (``status=None``) remove one posting.

    ``job`` (a :class:`models.job.Job`) is required to add a posting the shortlist does
    not hold yet; an existing entry keeps its stored details. ``aliases`` are the other
    keys the search merged into this posting. Returns ``(previous entry or None,
    entry or None)`` so a caller can undo.
    """
    key = valid_key(key)
    if status is not None and status not in STATUSES:
        raise ShortlistError(f"Unknown shortlist status {status!r}. Use saved, applied or dismissed.")
    if application_id is not None:
        if not _APPLICATION_ID.match(application_id) or ".." in application_id or len(application_id) > 200:
            raise ShortlistError("Not a valid application id.")
        if status not in (None, "applied"):
            raise ShortlistError("Only an applied posting links to an application.")
    alias_list = sorted({valid_key(alias) for alias in aliases if alias != key})
    path = shortlist_path(profile_id, store=store)
    moment = _now(now)
    with _write_lock(path):
        data = _read_json(path)  # an unreadable shortlist raises; it is never overwritten
        entries = _decode_shortlist(data)
        owner = Shortlist(entries).entry_for([key, *alias_list])
        entry_key = owner[0] if owner else key
        previous = dict(entries[entry_key]) if entry_key in entries else None
        if status is None:
            if previous is None:
                return None, None
            del entries[entry_key]
            entry = None
        else:
            if previous is None and job is None:
                raise UnknownPosting("This posting is not in the shortlist or in the search it came from. "
                                     "Search again and choose it from the results.")
            entry = dict(previous or {"created_at": _iso(moment)})
            if job is not None:
                entry["posting"] = _retained_posting(job, label)
            merged = set(entry.get("aliases") or ()) | set(alias_list)
            merged.discard(entry_key)
            if merged:
                entry["aliases"] = sorted(merged)[:20]
            entry["status"] = status
            entry["updated_at"] = _iso(moment)
            if status == "applied":
                if application_id:
                    entry["application_id"] = application_id
            else:
                entry.pop("application_id", None)
            entries[entry_key] = entry
            if len(entries) > MAX_SHORTLIST:
                raise ShortlistError(f"The shortlist holds {MAX_SHORTLIST} postings. "
                                     "Remove some before adding more.")
        _write_json(path, {"version": STATE_VERSION, "entries": entries})
        return previous, ({**entry, "key": entry_key} if entry else None)


_POSTING_FIELDS = ("title", "url", "source", "source_label", "company", "location", "country",
                   "posted_at", "attribution")


def _clean_entry(entry: Mapping) -> dict:
    """An entry sent back for undo, reduced to the fields an entry has and checked."""
    if not isinstance(entry, Mapping) or entry.get("status") not in STATUSES:
        raise ShortlistError("Unknown shortlist status.")
    clean = {"status": entry["status"]}
    for name in ("created_at", "updated_at"):
        moment = _parse(entry.get(name))
        if moment is not None:
            clean[name] = _iso(moment)
    application_id = entry.get("application_id")
    if application_id is not None:
        if (not isinstance(application_id, str) or not _APPLICATION_ID.match(application_id)
                or ".." in application_id or entry["status"] != "applied"):
            raise ShortlistError("Not a valid application id.")
        clean["application_id"] = application_id
    aliases = entry.get("aliases") or []
    if not isinstance(aliases, list):
        raise ShortlistError("Not a list of posting identifiers.")
    if aliases:
        clean["aliases"] = sorted({valid_key(alias) for alias in aliases})[:20]
    posting = entry.get("posting") or {}
    if not isinstance(posting, Mapping):
        raise ShortlistError("Not a posting.")
    kept = {name: _text(posting.get(name), _URL_MAX if name == "url" else _TEXT_MAX)
            for name in _POSTING_FIELDS if isinstance(posting.get(name), str)}
    if kept.get("url") and not kept["url"].startswith(("https://", "http://")):
        kept["url"] = ""
    clean["posting"] = {name: value for name, value in kept.items() if value is not None}
    return clean


def restore_entry(profile_id: str, key: str, entry: Optional[Mapping], *, store=None) -> None:
    """Put back an entry exactly as :func:`set_status` returned it as ``previous`` (undo)."""
    key = valid_key(key)
    path = shortlist_path(profile_id, store=store)
    with _write_lock(path):
        entries = _decode_shortlist(_read_json(path))
        if entry is None:
            entries.pop(key, None)
        else:
            entries[key] = _clean_entry(entry)
        _write_json(path, {"version": STATE_VERSION, "entries": entries})


# --- the marks a ranked page carries ----------------------------------------------------------

@dataclass(frozen=True)
class PostingMark:
    """What the state adds to one result: shortlist status, new, freshness."""

    status: Optional[str]
    entry_key: Optional[str]
    application_id: Optional[str]
    new: bool
    freshness: Freshness

    def as_dict(self) -> dict:
        return {"status": self.status, "entry_key": self.entry_key, "application_id": self.application_id,
                "new": self.new, "freshness": self.freshness.as_dict()}


@dataclass(frozen=True)
class StateView:
    """A read-only view of the sweep and shortlist for one ranking (R17, R18, R30)."""

    sweep: SweepState = field(default_factory=SweepState)
    shortlist: Shortlist = field(default_factory=Shortlist)
    baseline: Optional[datetime] = None

    def is_dismissed(self, keys: Iterable[str]) -> bool:
        dismissed = self._dismissed
        return any(key in dismissed for key in keys)

    @property
    def _dismissed(self) -> frozenset:
        cached = self.__dict__.get("_dismissed_cache")
        if cached is None:
            cached = self.shortlist.dismissed_keys()
            object.__setattr__(self, "_dismissed_cache", cached)
        return cached

    def is_new(self, keys: Iterable[str]) -> bool:
        if self.baseline is None:
            return False
        seen = [moment for key in keys if (moment := self.sweep.first_seen(key)) is not None]
        return bool(seen) and min(seen) > self.baseline

    def mark(self, key: str, aliases: Iterable[str] = ()) -> PostingMark:
        keys = [key, *aliases]
        owner = self.shortlist.entry_for(keys)
        entry = owner[1] if owner else {}
        return PostingMark(status=entry.get("status"), entry_key=owner[0] if owner else None,
                           application_id=entry.get("application_id"), new=self.is_new(keys),
                           freshness=self.sweep.freshness(key))


def shortlist_view(profile_id: str, *, store=None, status: Optional[str] = None) -> dict:
    """The shortlist with each entry's freshness, newest change first (the Shortlist view)."""
    if status is not None and status not in STATUSES:
        raise ShortlistError(f"Unknown shortlist status {status!r}.")
    shortlist = load_shortlist(profile_id, store=store, strict=True)
    sweep = load_sweep(profile_id, store=store)
    rows = []
    for key, entry in shortlist.entries.items():
        if status is not None and entry.get("status") != status:
            continue
        freshness = sweep.freshness(key)
        for alias in entry.get("aliases") or ():
            other = sweep.freshness(alias)
            if other.state == "live":
                freshness = other
                break
        rows.append({"key": key, "status": entry.get("status"), "application_id": entry.get("application_id"),
                     "created_at": entry.get("created_at"), "updated_at": entry.get("updated_at"),
                     "aliases": list(entry.get("aliases") or ()), "posting": dict(entry.get("posting") or {}),
                     "freshness": freshness.as_dict()})
    rows.sort(key=lambda row: (row["updated_at"] or "", row["key"]), reverse=True)
    return {"entries": rows, "counts": shortlist.counts()}


__all__ = [
    "ADHOC_RUN", "EXPIRE_AFTER_ABSENCES", "Freshness", "MAX_POSTINGS", "MAX_SHORTLIST", "PRUNE_AFTER",
    "PostingMark", "STATUSES", "ShortlistError", "Shortlist", "StateFileError", "StateView", "SweepState",
    "UnknownPosting", "load_shortlist", "load_sweep", "restore_entry", "set_status", "shortlist_path",
    "shortlist_view", "state_path", "update_sweep", "valid_key",
]
