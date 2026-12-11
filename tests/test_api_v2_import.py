"""R19, R20: ``POST {p}/new/import-url`` delegates to the safe importer (ADR 0033 §9).

Offline: ``routes_newapp.IMPORT_RUNTIME`` holds a fake resolver and connector.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import main
from api_v2 import routes_newapp
from jobsearch.importer import RawResponse

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "job_import"
PROFILE = "analyst_a"
BASE = "http://127.0.0.1:8000"
PUBLIC = "93.184.216.34"


class Connector:
    def __init__(self, routes):
        self.routes = routes
        self.sent = []

    def request(self, *, scheme, host, port, ip, target, headers, timeout, max_bytes):
        url = f"{scheme}://{host}{target}"
        self.sent.append(url)
        return self.routes.get(url, RawResponse(404, {}, b""))


@pytest.fixture
def client(tmp_path, monkeypatch):
    folder = tmp_path / "store" / "profiles" / PROFILE
    folder.mkdir(parents=True)
    (folder / "profile.yaml").write_text(
        (ROOT / "tests" / "fixtures" / "profiles" / "synthetic_analyst.yaml").read_text(encoding="utf-8"),
        encoding="utf-8")
    monkeypatch.setenv("CVTAILOR_STORE", str(tmp_path / "store"))
    with TestClient(main.app, base_url=BASE, headers={"X-CV-Tailor": "1"}) as c:
        yield c


def seams(monkeypatch, routes, answers=None):
    connector = Connector(routes)
    answers = answers or {"jobs.lever.co": [PUBLIC]}
    monkeypatch.setattr(routes_newapp, "IMPORT_RUNTIME", {
        "resolver": lambda host, port: answers.get(host, []),
        "connector": connector,
        "now": lambda: datetime(2026, 12, 10, 9, 0, tzinfo=timezone.utc),
    })
    return connector


def test_import_returns_fields_and_provenance(client, monkeypatch):
    seams(monkeypatch, {"https://jobs.lever.co/examplemed/2f1c": RawResponse(
        200, {"Content-Type": "text/html"}, (FIXTURES / "lever.html").read_bytes())})
    response = client.post(f"/api/v2/profiles/{PROFILE}/new/import-url",
                           json={"url": "https://jobs.lever.co/examplemed/2f1c"})
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["title"] == "Analytics Engineer"
    assert data["country"] == "IE" and data["country_name"] == "Ireland"
    assert data["provenance"]["source"] == "Lever (pasted link)"
    assert data["provenance"]["transferred_at"] == "2026-12-10T09:00:00+00:00"


def test_robots_refusal_is_422_with_reason(client, monkeypatch):
    connector = seams(monkeypatch, {"https://jobs.lever.co/robots.txt": RawResponse(200, {}, b"User-agent: *\nDisallow: /\n")})
    response = client.post(f"/api/v2/profiles/{PROFILE}/new/import-url", json={"url": "https://jobs.lever.co/x"})
    assert response.status_code == 422
    detail = response.json()["detail"] if "detail" in response.json() else response.json()
    assert detail["code"] == "import_refused"
    assert detail["problems"][0]["reason"] == "robots_disallowed"
    assert "does not allow automated reading" in detail["message"]
    assert connector.sent == ["https://jobs.lever.co/robots.txt"]


def test_private_address_is_refused_without_a_request(client, monkeypatch):
    connector = seams(monkeypatch, {})
    response = client.post(f"/api/v2/profiles/{PROFILE}/new/import-url", json={"url": "http://169.254.169.254/latest"})
    assert response.status_code == 422
    body = response.json()
    detail = body.get("detail", body)
    assert detail["problems"][0]["reason"] == "private_address"
    assert connector.sent == []


def test_unknown_profile_is_refused(client, monkeypatch):
    seams(monkeypatch, {})
    response = client.post("/api/v2/profiles/nobody/new/import-url", json={"url": "https://jobs.lever.co/x"})
    assert response.status_code == 404


def test_write_without_client_header_is_refused_by_the_local_guard(client, monkeypatch):
    connector = seams(monkeypatch, {})
    client.headers.pop("X-CV-Tailor")
    response = client.post(f"/api/v2/profiles/{PROFILE}/new/import-url", json={"url": "https://jobs.lever.co/x"})
    assert response.status_code == 403
    assert connector.sent == []


def test_an_unexpected_failure_is_a_clean_refusal(client, monkeypatch):
    from jobsearch import service

    def boom(url, **seams):
        raise RuntimeError("internal detail that must not leak")
    monkeypatch.setattr(service, "import_posting", boom)
    response = client.post(f"/api/v2/profiles/{PROFILE}/new/import-url", json={"url": "https://jobs.lever.co/x"})
    assert response.status_code == 422
    assert "internal detail" not in response.text and "Traceback" not in response.text
    body = response.json()
    detail = body.get("detail", body)
    assert detail["problems"][0]["reason"] == "failed"
