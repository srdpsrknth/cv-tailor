"""Offline job boards for the Jobs screen's end-to-end tests (WP7a, R25).

``install(store)`` gives the synthetic analyst a ``job_sources.yaml`` and points the
``/api/v2`` job search at a :class:`services.job_http.RecordingTransport`, so a search reads
these invented postings and nothing else: no network, no real employer. A URL that is not
recorded fails the board loudly instead of going online.

The boards cover every state the screen shows: two that read in full (Lever, Greenhouse),
one that fails (Personio answers HTTP 503), one held by policy (Ashby) and one link-only
careers page (Workday). The second synthetic profile has no boards, for the empty state.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "tests"))

from jobsearch_support import (  # noqa: E402
    greenhouse_entry,
    greenhouse_posting,
    lever_entry,
    lever_posting,
    personio_entry,
    status,
    transport_for,
)

PROFILE_ID = "analyst_a"

EN = ("We are looking for a colleague to join our analytics team. You will own a tested dbt project on "
      "Snowflake, build SQL pipelines with the product team and coach analysts on the tools we use.")

TITLES = [
    "Analytics Engineer", "Senior Analytics Engineer", "Data Analyst", "BI Developer", "Analytics Engineer (dbt)",
    "Data Engineer", "Product Analyst", "Analytics Lead", "Junior Data Analyst", "Reporting Analyst",
    "Analytics Engineer, Platform", "Marketing Analyst",
]


def boards():
    lever = lever_entry("nordwind-e2e", company="Nordwind Analytics GmbH")
    greenhouse = greenhouse_entry("contoso-e2e", company="Contoso Metrics")
    personio = personio_entry("marktplatz-e2e", company="Marktplatz Daten AG")
    from jobsearch.config import parse_source_spec

    ashby = parse_source_spec("ashby", "held-e2e", company="Ferrow Labs")
    workday = parse_source_spec("workday_link", "acme-e2e", company="Acme Insights",
                                careers_url="https://acme-e2e.example.com/careers")
    return lever, greenhouse, personio, ashby, workday


def transport():
    lever, greenhouse, personio, _, _ = boards()
    return transport_for({
        lever: [lever_posting(str(n), title, description=EN, created=1764500000000 - n * 86_400_000)
                for n, title in enumerate(TITLES, start=1)]
        + [lever_posting("99", "Office Manager", description=EN)],
        greenhouse: {"jobs": [
            greenhouse_posting(7, "Data Platform Engineer", content=EN),
            greenhouse_posting(8, "Analytics Engineer", content=EN, location="Remote"),
        ]},
        personio: status(503, b"Service Unavailable"),
    }, robots=True)


def install(store) -> None:
    from api_v2 import routes_jobs
    from jobsearch.config import SourceConfig, save_sources
    from jobsearch.fetch import FakeClock
    from services.profile_store import ProfileStore

    save_sources(PROFILE_ID, SourceConfig(sources=boards()), expected_revision=None, store=ProfileStore.at(Path(store)))
    routes_jobs.SEARCH_RUNTIME.update({"transport": transport(), "clock": FakeClock()})
