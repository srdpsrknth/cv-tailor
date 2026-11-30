"""Serve the built web UI (``web/dist``) at ``/app/`` (ADR 0031).

Kept apart from ``main.py`` so the routing file changes by one call. The built
files are committed, so running the app needs Python only; Node is needed just to
change the frontend. Files are served by the standard static handler, which
rejects path traversal and does not follow symbolic links.
"""
from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

#: ``<repo>/web/dist``, resolved from this file so it does not depend on the working directory.
DEFAULT_DIST = Path(__file__).resolve().parents[1] / "web" / "dist"
MOUNT_PATH = "/app"


def mount_web_ui(app: FastAPI, dist: Path = DEFAULT_DIST) -> bool:
    """Mount ``dist`` at ``/app/`` if it holds a built UI. Returns whether it was mounted.

    ``/app`` redirects to ``/app/``, and so does the bare server address: the web UI
    is the default since WP13, so the URL a user types or bookmarks opens it. The UI
    is a hash-routed single page, so no server-side fallback route is needed.
    """
    if not (dist / "index.html").is_file():
        return False
    app.mount(MOUNT_PATH, StaticFiles(directory=dist, html=True), name="web-ui")
    if not any(getattr(route, "path", None) == "/" for route in app.routes):
        app.add_api_route("/", _open_web_ui, methods=["GET"], include_in_schema=False)
    return True


def _open_web_ui() -> RedirectResponse:
    return RedirectResponse(f"{MOUNT_PATH}/", status_code=307)
