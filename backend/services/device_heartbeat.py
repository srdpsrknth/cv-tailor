"""Each device's heartbeat in the synced store (F8, ONEDRIVE_SYNC_PLAN S5).

S2's device list (``outputs/.cvtailor-devices/<device>.json``) becomes a heartbeat. The file is
small and holds no paths and no personal data::

    {"version": 1, "device": "DESKTOP-AB12CD3", "app_version": "1a2b3c4d5e6f",
     "last_active": "2026-12-11T09:30:00+00:00", "rendering": "9f8e7d6c5b4a3210" | null}

``rendering`` is an opaque token for the application being rendered (a hash of its profile and job
ids), so the other device can tell "the same application" without the file naming it. It is set
while a render runs (:func:`rendering`). :func:`notices` turns the other devices' heartbeats into the
warnings the status line shows; ``cvtailor store doctor`` lists their versions.
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Iterator, List, Optional

from services import sync_conflicts

#: A heartbeat is refreshed at most this often unless the render state changes.
REFRESH_SECONDS = 60.0
#: A device silent for longer than this is not warned about.
ACTIVE_FOR = timedelta(days=14)
#: A "rendering" flag older than this is a render that crashed; it is ignored.
RENDER_STALE_AFTER = timedelta(minutes=30)
_MAX_BYTES = 10_000

_lock = threading.Lock()
_state = {"written_at": 0.0, "store": None, "renders": {}}


def application_token(profile_id: str, job_id: str) -> str:
    """An opaque name for one application, the same on every device."""
    return hashlib.sha256(f"{profile_id}/{job_id}".encode("utf-8")).hexdigest()[:16]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _fields(project_root) -> dict:
    from services.app_version import current

    renders = _state["renders"]
    token = next(iter(renders), None)
    return {
        "app_version": current(project_root) if project_root is not None else None,
        "last_active": _now().isoformat(timespec="seconds"),
        "rendering": token,
    }


def beat(store_root, project_root, *, force: bool = False) -> Optional[str]:
    """Write this device's heartbeat (throttled to :data:`REFRESH_SECONDS` unless ``force``)."""
    with _lock:
        key = str(store_root)
        if not force and _state["store"] == key and time.monotonic() - _state["written_at"] < REFRESH_SECONDS:
            return None
        written = sync_conflicts.register_device(store_root, _fields(project_root))
        _state.update(store=key, written_at=time.monotonic())
        return written


@contextmanager
def rendering(store_root, project_root, profile_id: str, job_id: str) -> Iterator[None]:
    """Mark this device as rendering one application while the block runs. Never fails the render."""
    token = application_token(profile_id, job_id)
    with _lock:
        _state["renders"][token] = _state["renders"].get(token, 0) + 1
    _quiet_beat(store_root, project_root)
    try:
        yield
    finally:
        with _lock:
            left = _state["renders"].get(token, 1) - 1
            if left > 0:
                _state["renders"][token] = left
            else:
                _state["renders"].pop(token, None)
        _quiet_beat(store_root, project_root)


def _quiet_beat(store_root, project_root) -> None:
    try:
        beat(store_root, project_root, force=True)
    except Exception:  # noqa: BLE001 -- a heartbeat must never stop a render
        pass


def read_heartbeats(store_root) -> List[dict]:
    """Every device's heartbeat, validated; unreadable or oversized files are skipped."""
    folder = sync_conflicts.devices_folder(store_root)
    rows = []
    try:
        entries = sorted(folder.iterdir())
    except OSError:
        return rows
    for path in entries:
        if path.suffix != ".json" or path.is_symlink() or not path.is_file():
            continue
        try:
            if path.stat().st_size > _MAX_BYTES:
                continue
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict) or not isinstance(data.get("device"), str):
            continue
        rows.append({
            "device": data["device"].strip()[:64],
            "app_version": _text(data.get("app_version")),
            "last_active": _text(data.get("last_active")),
            "rendering": _text(data.get("rendering")),
        })
    return rows


def _text(value) -> Optional[str]:
    return value.strip()[:64] if isinstance(value, str) and value.strip() else None


def _when(value: Optional[str]) -> Optional[datetime]:
    try:
        stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)


def other_devices(store_root, *, now: Optional[datetime] = None) -> List[dict]:
    """The other devices' heartbeats that were active within :data:`ACTIVE_FOR`."""
    now = now or _now()
    mine = {sync_conflicts._key(n) for n in sync_conflicts.this_device_names()}
    out = []
    for row in read_heartbeats(store_root):
        seen = _when(row["last_active"])
        if sync_conflicts._key(row["device"]) in mine or seen is None or now - seen > ACTIVE_FOR:
            continue
        out.append({**row, "seen": seen})
    return out


def notices(store_root, project_root, profile_id: Optional[str] = None, job_id: Optional[str] = None,
            *, now: Optional[datetime] = None) -> List[str]:
    """Warnings for the status line: another app version, or a render of this application elsewhere."""
    from services.app_version import current

    now = now or _now()
    here = current(project_root)
    token = application_token(profile_id, job_id) if profile_id and job_id else None
    found = []
    for row in other_devices(store_root, now=now):
        if here and row["app_version"] and row["app_version"] != here:
            found.append(f"{row['device']} runs app version {row['app_version']}; this device runs {here}. "
                         "Keep both devices on the same version.")
        if token and row["rendering"] == token and now - row["seen"] <= RENDER_STALE_AFTER:
            found.append(f"{row['device']} is rendering this application now. "
                         "Wait for it to finish and sync before editing it here.")
    return found
