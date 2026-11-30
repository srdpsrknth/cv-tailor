"""The built web UI is served at /app/ and contains no third-party requests (ADR 0031)."""
from __future__ import annotations

import re
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from web_ui import DEFAULT_DIST, mount_web_ui

ROOT = Path(__file__).resolve().parents[1]


def _app_with(dist: Path) -> tuple[FastAPI, bool]:
    app = FastAPI()
    return app, mount_web_ui(app, dist)


def test_serves_index_and_assets_under_app(tmp_path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<title>ok</title>", encoding="utf-8")
    (tmp_path / "assets" / "x.js").write_text("1", encoding="utf-8")
    app, mounted = _app_with(tmp_path)
    assert mounted
    client = TestClient(app)
    assert "<title>ok</title>" in client.get("/app/").text
    assert client.get("/app/assets/x.js").status_code == 200
    # /app redirects to /app/ so relative asset URLs resolve.
    assert client.get("/app", follow_redirects=False).status_code in (301, 307)


def test_no_mount_without_a_build(tmp_path):
    app, mounted = _app_with(tmp_path)
    assert not mounted
    assert TestClient(app).get("/app/").status_code == 404


def test_the_server_root_opens_the_web_ui(tmp_path):
    """WP13: the web UI is the default, so the bare address goes to /app/."""
    (tmp_path / "index.html").write_text("<title>ok</title>", encoding="utf-8")
    app, _ = _app_with(tmp_path)
    response = TestClient(app).get("/", follow_redirects=False)
    assert response.status_code == 307
    assert response.headers["location"] == "/app/"


def test_the_root_is_left_alone_without_a_build_or_when_taken(tmp_path):
    app, _ = _app_with(tmp_path)
    assert TestClient(app).get("/", follow_redirects=False).status_code == 404

    (tmp_path / "index.html").write_text("<title>ok</title>", encoding="utf-8")
    app = FastAPI()
    app.add_api_route("/", lambda: {"mine": True}, methods=["GET"])
    mount_web_ui(app, tmp_path)
    assert TestClient(app).get("/").json() == {"mine": True}


def test_path_traversal_is_refused(tmp_path):
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("x", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("private", encoding="utf-8")
    client = TestClient(_app_with(dist)[0])
    for path in ("/app/../secret.txt", "/app/%2e%2e/secret.txt", "/app/..%2fsecret.txt"):
        response = client.get(path)
        assert "private" not in response.text
        assert response.status_code != 200 or response.text == "x"


def test_symlinks_are_not_followed(tmp_path):
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("x", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("private", encoding="utf-8")
    (dist / "link.txt").symlink_to(tmp_path / "secret.txt")
    assert "private" not in TestClient(_app_with(dist)[0]).get("/app/link.txt").text


def test_backend_app_mounts_the_committed_build():
    from main import app

    assert (DEFAULT_DIST / "index.html").is_file(), "web/dist must be committed (ADR 0031)"
    assert TestClient(app).get("/app/").status_code == 200


def test_committed_build_makes_no_third_party_requests():
    """Fonts and assets are self-hosted: nothing in dist may point at another host."""
    pattern = re.compile(r"""(?:src|href)=["']https?://|url\(\s*["']?https?://|@import\s+["']?https?://""")
    offenders = [
        str(path.relative_to(ROOT))
        for path in (ROOT / "web" / "dist").rglob("*")
        if path.suffix in {".html", ".css", ".js"} and pattern.search(path.read_text(encoding="utf-8", errors="ignore"))
    ]
    assert not offenders, offenders
