"""R20: JobPosting JSON-LD first, readable text as the fallback (ADR 0033 §9).

Fixtures in ``tests/fixtures/job_import`` follow the page shapes of the named
platforms. Pure parsing: no network, no clock.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from jobsearch.extract import (
    MAX_DESCRIPTION,
    NoPostingFound,
    extract_posting,
    html_to_text,
    iter_postings,
)

FIXTURES = Path(__file__).parent / "fixtures" / "job_import"


def page(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def test_greenhouse_escaped_html_description_and_country_name():
    posting = extract_posting(page("greenhouse.html"), "https://boards.example/examplebio/jobs/1")
    assert posting.method == "json-ld"
    assert posting.title == "Senior Data Analyst"
    assert posting.company == "Examplebio"
    assert posting.location == "Munich, Bavaria, Germany"
    assert posting.country == "DE"
    assert posting.date_posted == "2026-11-28"
    assert posting.valid_through == "2027-01-31T23:59:59Z"
    assert posting.employment_type == "Full-time"
    assert "About the role" in posting.description
    assert "- SQL and dbt\n- Python" in posting.description
    assert "&lt;" not in posting.description and "<" not in posting.description
    assert posting.url == "https://boards.example/examplebio/jobs/1"
    assert posting.notes == ()


def test_lever_remote_with_applicant_country_and_posting_url():
    posting = extract_posting(page("lever.html"), "https://jobs.lever.example/examplemed/2f1c")
    assert posting.title == "Analytics Engineer"
    assert posting.remote is True
    assert posting.location == "Dublin, IE; Remote (Ireland)"
    assert posting.country == "IE"
    assert posting.employment_type == "Full-time"
    assert "- Own our dbt models" in posting.description
    assert posting.url == "https://jobs.lever.example/examplemed/2f1c"


def test_personio_graph_hourly_salary_and_several_employment_types():
    posting = extract_posting(page("personio.html"), "https://examplecro.jobs.personio.example/job/1234567")
    assert posting.title == "Werkstudent Marketing Analytics (m/w/d)"
    assert posting.company == "Examplecro GmbH"
    assert posting.country == "AT"
    assert posting.salary == "EUR 18.50 per hour"
    assert posting.employment_type == "Part-time, Internship"
    assert posting.date_posted == "2026-11-15T09:30:00+01:00"
    assert "Deine Aufgaben\n\n- Kampagnen-Reporting in Looker" in posting.description


def test_workday_cdata_script_type_parameter_and_invalid_date_noted():
    posting = extract_posting(page("workday.html"), "https://examplepharma.wd3.example/job/R-0042")
    assert posting.method == "json-ld"
    assert posting.company == "Examplepharma"
    assert posting.country == "CH"
    assert posting.valid_through is None
    assert any("closing date" in note for note in posting.notes)
    assert "• Review clinical trial data" in posting.description


def test_plain_page_falls_back_to_main_text_without_chrome():
    posting = extract_posting(page("plain.html"), "https://careers.example/jobs/marketing-data-analyst")
    assert posting.method == "text"
    assert posting.title == "Marketing Data Analyst"
    assert posting.company == "Examplehealth Careers"
    assert posting.country == "" and posting.date_posted is None
    text = posting.description
    assert "- Measure campaign performance across channels" in text
    assert "fluent English" in text
    for chrome in ("All jobs", "Similar jobs", "Imprint", "window.track", "color:red", "Apply now"):
        assert chrome not in text
    assert any("no structured job data" in note for note in posting.notes)


def test_several_postings_choose_the_one_matching_the_page():
    posting = extract_posting(page("multi.html"), "https://careers.example/jobs/12")
    assert posting.title == "Data Engineer"
    assert posting.company == "Examplelabs"
    assert posting.notes == ()


def test_several_postings_without_a_match_use_the_first_and_say_so():
    posting = extract_posting(page("multi.html"), "https://careers.example/jobs")
    assert posting.title == "Biostatistician"
    assert any("none matches its address" in note for note in posting.notes)


def test_iter_postings_lists_every_posting_for_a_careers_page():
    titles = [p.title for p in iter_postings(page("multi.html"), "https://careers.example/jobs")]
    assert titles == ["Biostatistician", "Data Engineer"]


def test_extraction_is_deterministic():
    body = page("personio.html")
    assert extract_posting(body, "https://x.example/") == extract_posting(body, "https://x.example/")


def test_empty_page_is_refused():
    with pytest.raises(NoPostingFound):
        extract_posting("<html><body><nav>Home</nav><p>Hi</p></body></html>", "https://x.example/")


def test_broken_json_ld_falls_back_to_text_with_a_note():
    body = ("<html><head><script type='application/ld+json'>{not json</script></head><body><main>"
            + "<p>" + "A real posting text about a data analyst role. " * 3 + "</p></main></body></html>")
    posting = extract_posting(body, "https://x.example/")
    assert posting.method == "text"
    assert any("could not be read" in note for note in posting.notes)


def test_json_ld_without_description_keeps_structured_facts_and_reads_page_text():
    body = ("<html><head><script type='application/ld+json'>"
            '{"@type":"JobPosting","title":"Data Analyst","hiringOrganization":{"name":"Acme"},"datePosted":"2026-12-01"}'
            "</script></head><body><main><p>" + "Analyse data for our medtech products. " * 3
            + "</p></main></body></html>")
    posting = extract_posting(body, "https://x.example/1")
    assert posting.method == "json-ld+text"
    assert posting.title == "Data Analyst" and posting.date_posted == "2026-12-01"
    assert "Analyse data" in posting.description


def test_unsafe_posting_url_is_not_used():
    body = ("<script type='application/ld+json'>"
            '{"@type":"JobPosting","title":"T","url":"javascript:alert(1)","description":"'
            + "x " * 40 + '"}</script>')
    assert extract_posting(body, "https://x.example/p").url == "https://x.example/p"


def test_very_long_description_is_cut_with_a_note():
    body = ("<script type='application/ld+json'>"
            '{"@type":"JobPosting","title":"T","description":"' + ("line of text\\n" * 6000) + '"}</script>')
    posting = extract_posting(body, "https://x.example/")
    assert len(posting.description) <= MAX_DESCRIPTION
    assert any("shortened" in note for note in posting.notes)


def test_html_to_text_keeps_lists_and_paragraphs():
    assert html_to_text("<p>One</p><p>Two</p><ul><li>a</li><li>b</li></ul>") == "One\n\nTwo\n\n- a\n- b"
    assert html_to_text("plain &amp; simple") == "plain & simple"
