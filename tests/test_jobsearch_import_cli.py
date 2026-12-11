"""R20, R21: ``cvtailor jobs import-url`` uses the shared importer. Offline."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from cli.main import main
from jobsearch import service
from jobsearch.importer import ImportRefused

PROFILE_FIXTURE = Path(__file__).parent / "fixtures" / "profiles" / "synthetic_analyst.yaml"
DATA = {
    "title": "Data Analyst", "company": "Acme", "location": "Berlin, Germany", "country": "DE",
    "description": "Analyse data.\n- SQL", "date_posted": "2026-12-01", "valid_through": None,
    "employment_type": "Full-time", "salary": "", "url": "https://jobs.example/1", "remote": False,
    "method": "json-ld", "notes": [], "final_url": "https://jobs.example/1", "redirects": 0,
    "extractor_version": 1,
    "provenance": {"url": "https://jobs.example/1", "source": "jobs.example (pasted link)",
                   "posted_at": "2026-12-01", "transferred_at": "2026-12-10T09:00:00+00:00"},
}


@pytest.fixture
def store(tmp_path):
    path = tmp_path / "profiles" / "sample" / "profile.yaml"
    path.parent.mkdir(parents=True)
    path.write_bytes(PROFILE_FIXTURE.read_bytes())
    return tmp_path


def test_import_url_prints_fields_and_writes_text(store, monkeypatch, capsys, tmp_path):
    calls = []
    monkeypatch.setattr(service, "import_posting", lambda url: calls.append(url) or DATA)
    out = tmp_path / "posting.txt"
    code = main(["--store", str(store), "--profile-id", "sample", "jobs", "import-url",
                 "https://jobs.example/1", "--out", str(out)])
    assert code == 0 and calls == ["https://jobs.example/1"]
    printed = capsys.readouterr().out
    assert "Title: Data Analyst" in printed and "Source: jobs.example (pasted link)" in printed
    assert out.read_text(encoding="utf-8") == "Analyse data.\n- SQL\n"


def test_import_url_json(store, monkeypatch, capsys):
    monkeypatch.setattr(service, "import_posting", lambda url: DATA)
    assert main(["--store", str(store), "--profile-id", "sample", "--json", "jobs", "import-url", "x"]) == 0
    assert json.loads(capsys.readouterr().out)["title"] == "Data Analyst"


def test_import_url_refusal_is_a_failure_with_the_message(store, monkeypatch, capsys):
    def refuse(url):
        raise ImportRefused("robots_disallowed")
    monkeypatch.setattr(service, "import_posting", refuse)
    code = main(["--store", str(store), "--profile-id", "sample", "jobs", "import-url", "https://jobs.example/1"])
    assert code != 0
    assert "does not allow automated reading" in capsys.readouterr().err


def test_import_url_never_overwrites(store, monkeypatch, tmp_path):
    monkeypatch.setattr(service, "import_posting", lambda url: DATA)
    out = tmp_path / "exists.txt"
    out.write_text("keep", encoding="utf-8")
    code = main(["--store", str(store), "--profile-id", "sample", "jobs", "import-url", "x", "--out", str(out)])
    assert code != 0 and out.read_text(encoding="utf-8") == "keep"
