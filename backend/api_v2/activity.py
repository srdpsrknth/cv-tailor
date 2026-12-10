"""Which profiles have a write in progress right now (S2, F4).

Settling a sync conflict swaps files under a running render, revision save or draft if they
overlap. Generation runs are tracked by :mod:`api_v2.runs`; every other write is a plain request,
so this middleware counts the ``/api/v2/profiles/{id}/...`` writes in flight per profile. Reading it
is :func:`busy`. In memory, per server process.
"""
from __future__ import annotations

import re
import threading
from collections import Counter


_WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_PROFILE_PATH = re.compile(r"^/api/v2/profiles/(?P<profile>[^/]+)/")
#: Resolving a conflict is itself a write; it must not count as the work it waits for.
_EXEMPT = re.compile(r"/conflicts/resolve$")

_lock = threading.Lock()
_in_flight: Counter = Counter()


def busy(profile_id: str) -> bool:
    """Whether a generation run or another write is in progress for this profile."""
    from . import runs

    with _lock:
        writing = _in_flight[profile_id] > 0
    return writing or runs.registry.active_for(profile_id) is not None


class TrackWrites:
    """Plain ASGI middleware (it never wraps a response, so event streams pass untouched): count a
    profile's writes while they run."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "") if scope.get("type") == "http" else ""
        found = _PROFILE_PATH.match(path) if scope.get("method") in _WRITE_METHODS else None
        if found is None or _EXEMPT.search(path):
            await self.app(scope, receive, send)
            return
        profile = found["profile"]
        with _lock:
            _in_flight[profile] += 1
        try:
            await self.app(scope, receive, send)
        finally:
            with _lock:
                _in_flight[profile] -= 1
                if _in_flight[profile] <= 0:
                    del _in_flight[profile]
