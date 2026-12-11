"""Offline posting pages for "Paste a posting link" and the Jobs hand-off (job-search WP6, R25).

``install()`` points ``new/import-url`` at a fake resolver and connector, so the real
importer (address rules, robots, type and size checks, extraction) runs against invented
pages from ``tests/fixtures/job_import``. No request leaves the machine; an unknown host
fails DNS.
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
FIXTURES = ROOT / "tests" / "fixtures" / "job_import"
PUBLIC = "93.184.216.34"

HOSTS = {
    "careers.example.test": [PUBLIC],
    "blocked.example.test": [PUBLIC],
    "intranet.example.test": ["10.0.0.7"],
}


def _routes() -> dict:
    from jobsearch.importer import RawResponse

    html = {"Content-Type": "text/html; charset=utf-8"}
    page = lambda name: RawResponse(200, html, (FIXTURES / name).read_bytes())  # noqa: E731
    return {
        "https://careers.example.test/robots.txt": RawResponse(200, {"Content-Type": "text/plain"}, b"User-agent: *\nAllow: /\n"),
        "https://careers.example.test/jobs/greenhouse": page("greenhouse.html"),
        "https://careers.example.test/jobs/plain": page("plain.html"),
        "https://careers.example.test/jobs/workday": page("workday.html"),
        "https://careers.example.test/files/posting.pdf": RawResponse(200, {"Content-Type": "application/pdf"}, b"%PDF-1.7"),
        "https://blocked.example.test/robots.txt": RawResponse(200, {"Content-Type": "text/plain"}, b"User-agent: *\nDisallow: /\n"),
    }


class _Connector:
    def __init__(self):
        self.routes = _routes()

    def request(self, *, scheme, host, port, ip, target, headers, timeout, max_bytes):
        from jobsearch.importer import RawResponse

        return self.routes.get(f"{scheme}://{host}{target}", RawResponse(404, {}, b""))


def install() -> None:
    from api_v2 import routes_newapp

    routes_newapp.IMPORT_RUNTIME.update({
        "resolver": lambda host, port: list(HOSTS.get(host, [])),
        "connector": _Connector(),
    })
