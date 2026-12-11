"""``/api/v2``: the JSON API the web UI uses (ADR 0031, WP3).

Mount it with :func:`install_api_v2`. See ``routes`` for the endpoints, ``security`` for
the local-only guard, ``runs`` for generation runs and ``errors`` for status mapping.
"""
from __future__ import annotations

import sys
from pathlib import Path

# ``evaluation/`` (curated model catalogue) lives at the repository root, which uvicorn's
# ``--app-dir backend`` does not put on the path when started from another directory.
_ROOT = str(Path(__file__).resolve().parents[2])
if _ROOT not in sys.path:
    sys.path.append(_ROOT)

from fastapi import FastAPI  # noqa: E402

from . import routes_answers  # noqa: E402
from .routes import PREFIX, router  # noqa: E402
from .routes_workspace import router as workspace_router  # noqa: E402
from .routes_newapp import router as newapp_router  # noqa: E402
from .routes_library import router as library_router  # noqa: E402
from .routes_profile import router as profile_router  # noqa: E402
from .routes_jobs import router as jobs_router  # noqa: E402
from .routes_conflicts import router as conflicts_router  # noqa: E402
from .activity import TrackWrites  # noqa: E402

__all__ = ["PREFIX", "install_api_v2", "router"]


def install_api_v2(app: FastAPI) -> None:
    """Register the ``/api/v2`` router. No CORS middleware is added, deliberately."""
    app.include_router(router)
    app.include_router(workspace_router)
    app.include_router(newapp_router)  # WP6: New application helpers
    app.include_router(routes_answers.router)
    app.include_router(library_router)  # WP8
    app.include_router(profile_router)  # WP10: sections, settings, key check, setup checks
    app.include_router(jobs_router)
    app.include_router(conflicts_router)  # S2: sync conflict copies
    app.add_middleware(TrackWrites)  # S2: a conflict is not settled while a write is in progress
    app.router.on_startup.append(_register_device)


def _register_device() -> None:
    """Record this computer in the store's device list, so OneDrive copies naming it are recognised (S2)."""
    import logging

    try:
        from config import Config
        config = Config.from_env()
        root = config.store.root
        from services.device_heartbeat import beat

        beat(root, config.project_root, force=True)  # S5: the device list entry, now a heartbeat
        from services.safe_files import clean_orphans

        clean_orphans(root)  # S3: staging and temporary files a crash left behind (older than a day)
    except Exception:  # noqa: BLE001 -- never stop the server over this; matching still knows this computer
        logging.getLogger(__name__).warning("Could not register this device in the store.", exc_info=True)
