"""WP11: the Jobs screen's routes. Synthetic sources only; no network."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from models.job import Job, JobField, JobSource, JobSourceError, SearchQuery  # noqa: F401
from test_api_v2 import PROFILE, WRITE, client, fresh_runs, store  # noqa: F401  (fixtures)
from services import app_bridge as bridge  # noqa: F401


def _job(source, source_id, title, company="Acme", description="Build dbt models and SQL pipelines.", url=None):
    return Job(
        source=source, source_id=source_id, url=url or f"https://example.test/{source}/{source_id}",
        title=title, company=company, description=description, location_raw="Berlin, Germany",
        country=JobField.absent(), posted_at=datetime(2026, 11, 20, tzinfo=timezone.utc),
    )


class Fake(JobSource):
    def __init__(self, name, jobs=(), error=None):
        self.name, self._jobs, self._error = name, list(jobs), error

    def search(self, query):
        if self._error:
            raise JobSourceError(self.name, self._error)
        return iter(self._jobs)


@pytest.fixture
def fake_sources(monkeypatch):
    from services import job_connectors

    sources = [
        Fake("ats:lever", [_job("ats:lever", "1", "Analytics Engineer", "Nordwind")]),
        Fake("softgarden", [_job("softgarden", "9", "Analytics Engineer", "Nordwind")]),
        Fake("arbeitnow", [_job("arbeitnow", "5", "SQL Analyst", "Real Co")]),
        Fake("personio", error="HTTP 503 from the board"),
    ]
    monkeypatch.setattr(job_connectors, "build_default_sources", lambda *a, **k: sources)
    return sources


def test_defaults_come_from_the_profile(client):
    data = client.get(f"/api/v2/profiles/{PROFILE}/jobs/defaults").json()
    assert set(data) == {"keywords", "country", "city", "remote", "limit"}
    assert data["limit"] >= 1


def test_unknown_profile_has_no_defaults(client):
    assert client.get("/api/v2/profiles/nobody/jobs/defaults").status_code == 404


def test_sources_label_samples_and_say_not_customisable(client, fake_sources):
    data = client.get("/api/v2/jobs/sources").json()
    by_name = {s["name"]: s for s in data["sources"]}
    assert by_name["softgarden"]["is_sample"] and "sample" in by_name["softgarden"]["label"].lower()
    assert not by_name["arbeitnow"]["is_sample"]
    assert data["customisable"] is False and data["sample_notice"]


def test_search_marks_sample_results_failures_duplicates_and_expiry(client, fake_sources):
    response = client.post(f"/api/v2/profiles/{PROFILE}/jobs/search", json={"keywords": ""}, headers=WRITE)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["any_sample"] and data["sample_notice"]
    assert [f["source"] for f in data["failures"]] == ["personio"]
    assert data["failures"][0]["is_sample"] and data["failures"][0]["message"].startswith("HTTP 503")
    by_source = {r["source"]: r for r in data["results"]}
    sample = next(r for r in data["results"] if r["source"] in ("ats:lever", "softgarden"))
    assert sample["is_sample"] and "sample" in sample["source_label"].lower()
    assert not by_source["arbeitnow"]["is_sample"]
    # The same vacancy on two sample sources collapses to one result that names the other source.
    assert data["duplicates_removed"] == 1
    assert len([r for r in data["results"] if r["job"]["title"] == "Analytics Engineer"]) == 1
    assert sample["duplicates"] and sample["duplicates"][0]["source"] != sample["source"]
    assert sample["expiry"]["status"] in ("new", "active") and sample["expiry"]["is_live"]
    assert sample["handoff"]["company"] == "Nordwind" and sample["handoff"]["provenance"]["source"] == sample["source"]
    assert isinstance(sample["match_count"], int) and sample["has_description"]


def test_search_needs_the_client_header_and_rejects_unknown_countries(client, fake_sources):
    assert client.post(f"/api/v2/profiles/{PROFILE}/jobs/search", json={}).status_code == 403
    bad = client.post(f"/api/v2/profiles/{PROFILE}/jobs/search", json={"country": "Atlantis"}, headers=WRITE)
    assert bad.status_code == 400
    too_big = client.post(f"/api/v2/profiles/{PROFILE}/jobs/search", json={"limit": 0}, headers=WRITE)
    assert too_big.status_code == 422


def test_a_search_without_sample_sources_has_no_notice(client, monkeypatch):
    from services import job_connectors

    monkeypatch.setattr(job_connectors, "build_default_sources",
                        lambda *a, **k: [Fake("arbeitnow", [_job("arbeitnow", "5", "SQL Analyst")])])
    data = client.post(f"/api/v2/profiles/{PROFILE}/jobs/search", json={}, headers=WRITE).json()
    assert data["any_sample"] is False and data["sample_notice"] is None
