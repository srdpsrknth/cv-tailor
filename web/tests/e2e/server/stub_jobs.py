"""Offline job sources for the Jobs screen's end-to-end tests (WP11).

``install()`` replaces ``build_default_sources`` so a search reads these invented postings and
nothing else: no network, no real employer. It mirrors today's real set (three sample families and
Arbeitnow) so the "sample board" labelling is exercised on the same names the real connectors use.
One source (Personio) always fails, to show a per-source failure.
"""
from __future__ import annotations

from datetime import datetime, timezone

from models.job import Job, JobField, JobSource, JobSourceError

LONG = " ".join(["Responsibilities include owning a tested dbt project on Snowflake and coaching analysts."] * 12)


def _job(source, source_id, title, company, description=LONG, location="Berlin, Germany", day=20):
    return Job(
        source=source, source_id=source_id, url=f"https://jobs.example.test/{source.replace(':', '-')}/{source_id}",
        title=title, company=company, description=description, location_raw=location,
        country=JobField.absent(), posted_at=datetime(2026, 11, day, tzinfo=timezone.utc),
    )


class _Stub(JobSource):
    def __init__(self, name, jobs=(), error=None):
        self.name = name
        self._jobs = list(jobs)
        self._error = error

    def search(self, query):
        if self._error:
            raise JobSourceError(self.name, self._error)
        return iter(self._jobs)


def sources():
    return [
        _Stub("softgarden", [_job("softgarden", "7", "Analytics Engineer (m/w/d)", "Nordwind Analytics GmbH")]),
        _Stub("personio", error="The board answered HTTP 503 (stubbed)."),
        _Stub("ats", [
            _job("ats:lever", "1", "Analytics Engineer", "Nordwind Analytics GmbH"),
            _job("ats:greenhouse", "2", "Data Platform Engineer", "Contoso Metrics", description="", day=18),
        ]),
        _Stub("arbeitnow", [_job("arbeitnow", "5", "SQL Analyst", "Marktplatz Daten AG", day=22)]),
    ]


def install() -> None:
    from services import job_connectors

    job_connectors.build_default_sources = lambda *args, **kwargs: sources()
