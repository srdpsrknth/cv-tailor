"""Serve the built web UI (``web/dist``) at ``/app/`` (ADR 0031).

Kept apart from ``main.py`` so the routing file changes by one call. The built
files are committed, so running the app needs Python only; Node is needed just to
change the frontend. Files are served by the standard static handler, which
rejects path traversal and does not follow symbolic links.
"""
from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

#: ``<repo>/web/dist``, resolved from this file so it does not depend on the working directory.
DEFAULT_DIST = Path(__file__).resolve().parents[1] / "web" / "dist"
MOUNT_PATH = "/app"


def mount_web_ui(app: FastAPI, dist: Path = DEFAULT_DIST) -> bool:
    """Mount ``dist`` at ``/app/`` if it holds a built UI. Returns whether it was mounted.

    ``/app`` redirects to ``/app/``. The UI is a hash-routed single page, so no
    server-side fallback route is needed.
    """
    if not (dist / "index.html").is_file():
        return False
    app.mount(MOUNT_PATH, StaticFiles(directory=dist, html=True), name="web-ui")
    return True
