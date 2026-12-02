"""Offline R2/R9/R25 fixtures modeled on the WP1 verified public feed schemas."""

from datetime import datetime, timezone

import pytest

from jobsearch.config import endpoint_for_source, parse_source_spec
from jobsearch.contract import BoardAdapter, MalformedPayload, PolicyBlocked, ProviderQuery
from jobsearch.sources.public_ats import (
    DvinciAdapter,
    RecruiteeAdapter,
    TeamtailorAdapter,
    WorkableAdapter,
)
from models.job import FieldSource, Remote


class RecordedContext:
    def __init__(self, source_id, replies, *, more=True):
        self.source_id = source_id
        self.replies = replies
        self.more = more
        self.calls = []

    def _response(self, url):
        self.calls.append(url)
        assert url in self.replies, "Offline fixture has no response for this endpoint."
        result = self.replies[url]
        if isinstance(result, Exception):
            raise result
        return result

    def get_text(self, url):
        return self._response(url)

    def get_json(self, url):
        return self._response(url)

    def may_fetch_more(self):
        return self.more


def run(adapter, payload, *, company=None):
    entry = parse_source_spec(adapter.family, "sample", company=company)
    base = endpoint_for_source(entry)
    ctx = RecordedContext(entry.source_id, {base: payload})
    result = adapter.fetch(entry, ctx, ProviderQuery(terms=("term that is absent",), country="SE"))
    assert ctx.calls == [base]
    return result


@pytest.mark.parametrize("adapter", [RecruiteeAdapter(), TeamtailorAdapter(), WorkableAdapter(), DvinciAdapter()])
def test_new_source_adapters_declare_keyless_local_candidate_filtering(adapter):
    entry = parse_source_spec(adapter.family, "sample")
    assert isinstance(adapter, BoardAdapter)
    assert adapter.unavailable_reason(entry) is None
    assert not adapter.capabilities.requires_key
    assert not adapter.capabilities.server_filters
    assert adapter.capabilities.full_inventory


def test_recruitee_formatted_feed_retains_full_description_and_explicit_places():
    payload = """
    <offers>
      <offer>
        <id>845</id><slug>sample-data-engineer</slug><title>Data Engineer</title>
        <description><![CDATA[<p>Build datasets.</p><script>hiddenTemplateCode()</script>]]></description>
        <requirements><ul><li>Advanced SQL</li><li>Python</li></ul></requirements>
        <company_name>Sample Lab</company_name><country_code>DE</country_code>
        <locations>
          <location><country_code>DE</country_code><country>Germany</country>
            <city>Berlin</city><postal_code>10115</postal_code></location>
          <location><country_code>IE</country_code><country>Ireland</country>
            <city>Dublin</city></location>
        </locations>
        <hybrid>true</hybrid><remote>false</remote><on_site>false</on_site>
        <employment_type_code>full_time</employment_type_code>
        <published_at>2026-11-12T10:00:00+01:00</published_at>
        <mailbox_email>private-input@example.test</mailbox_email>
        <careers_url>https://unrelated.example.test/o/sample-data-engineer?token=hidden</careers_url>
      </offer>
    </offers>
    """
    result = run(RecruiteeAdapter(), payload)
    job, = result.jobs
    assert result.complete and result.raw_records == 1
    assert job.key == "recruitee:sample:845"
    assert job.url == "https://sample.recruitee.com/o/sample-data-engineer"
    assert job.description == "Build datasets.\n\n- Advanced SQL\n\n- Python"
    assert job.description_kind == "full"
    assert "private-input" not in repr(job)
    assert job.company == "Sample Lab"
    assert job.country.value is None and job.city.value is None
    assert job.location_countries == ("DE", "IE")
    assert job.location_raw == "Berlin, Germany; Dublin, Ireland"
    assert job.resolved_remote() == Remote.HYBRID
    assert job.posted_at == datetime(2026, 11, 12, 9, tzinfo=timezone.utc)


def test_recruitee_retains_identity_without_unsafe_link_and_missing_country():
    result = run(RecruiteeAdapter(), """
      <offers><offer><id>846</id><title>Clinical Scientist</title><city>Galway</city>
      <slug>%2e%2e%2fother</slug><careers_url>https://other.example.test/o/hijack</careers_url>
      </offer></offers>
    """)
    job, = result.jobs
    assert result.complete and job.source_id == "846"
    assert job.url == ""
    assert job.city.value == "Galway" and job.city.source is FieldSource.STRUCTURED
    assert job.country.value is None and job.location_countries == ()
    assert job.description_kind == "none"


def test_recruitee_defect_does_not_discard_valid_record_or_mark_inventory_complete():
    result = run(RecruiteeAdapter(), """
        <offers>
          <offer><id>100</id><title>Analyst</title></offer>
          <offer><id>unsafe/id</id><title>Another Analyst</title></offer>
        </offers>
    """)
    assert result.raw_records == 2 and result.parse_errors == 1
    assert len(result.jobs) == 1 and not result.complete


def _teamtailor_item(posting_id, *, offices="", raw_link=None):
    link = raw_link or f"https://sample.teamtailor.com/jobs/{posting_id}-data-analyst"
    return f"""
      <item>
        <title>Data Analyst</title><guid>{posting_id}</guid><link>{link}</link>
        <description><![CDATA[<p>Own metrics.</p><p>Share insights.</p>]]></description>
        <pubDate>Mon, 30 Nov 2026 10:00:00 +0100</pubDate><remoteStatus>fully</remoteStatus>
        <tt:locations>{offices}</tt:locations>
      </item>
    """


def _rss(*items):
    return '<rss version="2.0" xmlns:tt="https://teamtailor.com/locations">' \
        '<channel><title>Jobs at Sample Analytics</title>' + "".join(items) + '</channel></rss>'


def test_teamtailor_locations_strong_remote_and_canonical_link():
    payload = _rss(_teamtailor_item(1810, offices="""
        <tt:location><tt:name>Berlin HQ</tt:name><tt:city>Berlin</tt:city>
            <tt:country>Germany</tt:country><tt:zip>10115</tt:zip></tt:location>
        <tt:location><tt:name>Düsseldorf</tt:name><tt:city>Düsseldorf</tt:city>
            <tt:country>Deutschland</tt:country></tt:location>
    """, raw_link="https://sample.teamtailor.com/jobs/1810-data-analyst?tracking=removed"))
    result = run(TeamtailorAdapter(), payload)
    job, = result.jobs
    assert result.complete and result.raw_records == 1
    assert job.key == "teamtailor:sample:1810"
    assert job.url == "https://sample.teamtailor.com/jobs/1810-data-analyst"
    assert job.company == "Sample Analytics"
    assert job.description == "Own metrics.\nShare insights."
    assert job.country.value == "DE" and job.country.is_verified
    assert job.location_countries == ("DE",)
    assert job.city.value is None and job.postal_code.value is None
    assert job.location_raw == "Berlin HQ; Düsseldorf"
    assert job.resolved_remote() == Remote.REMOTE
    assert job.posted_at == datetime(2026, 11, 30, 9, tzinfo=timezone.utc)


@pytest.mark.parametrize("last_page, expected_total, expected_complete", [
    (_rss(_teamtailor_item(101)), 101, True),
    (_rss(), 100, True),
    (_rss(_teamtailor_item(1), _teamtailor_item(101)), 101, False),
])
def test_teamtailor_fixed_offset_and_duplicate_page_detection(last_page, expected_total, expected_complete):
    adapter = TeamtailorAdapter()
    entry = parse_source_spec(adapter.family, "sample")
    base = endpoint_for_source(entry)
    next_page = base + "?offset=100&per_page=100"
    ctx = RecordedContext(entry.source_id, {
        base: _rss(*(_teamtailor_item(i) for i in range(1, 101))), next_page: last_page
    })
    result = adapter.fetch(entry, ctx, ProviderQuery())
    assert ctx.calls == [base, next_page]
    assert len(result.jobs) == expected_total
    assert result.complete is expected_complete
    if not expected_complete:
        assert result.notes == ("Teamtailor returned inconsistent pagination.",)


@pytest.mark.parametrize("allow_more", [False, True])
def test_teamtailor_respects_budget_and_page_cap(allow_more):
    adapter = TeamtailorAdapter()
    entry = parse_source_spec(adapter.family, "sample")
    base = endpoint_for_source(entry)
    pages = {
        (base if offset == 0 else f"{base}?offset={offset}&per_page=100"):
        _rss(*(_teamtailor_item(i) for i in range(offset + 1, offset + 101)))
        for offset in range(0, 100 * adapter.capabilities.max_pages, 100)
    }
    ctx = RecordedContext(entry.source_id, pages, more=allow_more)
    result = adapter.fetch(entry, ctx, ProviderQuery())
    assert not result.complete and result.notes
    assert len(ctx.calls) == (adapter.capabilities.max_pages if allow_more else 1)
    assert result.raw_records == 100 * len(ctx.calls)


def test_teamtailor_guid_does_not_link_to_another_tenant_or_id():
    payload = _rss(
        _teamtailor_item(1, raw_link="https://other.teamtailor.com/jobs/1-another"),
        _teamtailor_item(2, raw_link="https://sample.teamtailor.com/jobs/3-another"),
    )
    result = run(TeamtailorAdapter(), payload)
    assert [(job.source_id, job.url) for job in result.jobs] == [("1", ""), ("2", "")]


def test_workable_same_shortcode_keeps_its_variants_and_all_advertised_locations():
    template = {
        "title": "Analytics Engineer", "shortcode": "F4EA21F6D3", "published_on": "2026-11-22",
        "description": "<p>Prepare analytics models and maintain pipelines.</p>",
        "telecommuting": True, "employment_type": "Full-time",
        "url": "https://user:secret@unrelated.example.test/jobs", "application_url": "https://unsafe.example.test",
    }
    result = run(WorkableAdapter(), {
        "name": "Sample Employer",
        "jobs": [
            {**template, "locations": [{"countryCode": "DE", "country": "Germany", "city": "Berlin"}]},
            {**template, "locations": [
                {"countryCode": "IE", "country": "Ireland", "city": "Dublin", "hidden": False},
                {"countryCode": "CH", "country": "Switzerland", "city": "Zurich", "hidden": True},
            ]},
            {**template, "shortcode": "B6545077F1", "locations": [
                {"countryCode": "IE", "city": "Dublin"}, {"countryCode": "DE", "city": "Berlin"},
            ]},
        ],
    })
    assert result.complete and result.raw_records == 3 and result.parse_errors == 0
    de, ie, mixed = result.jobs
    assert de.key == ie.key == "workable:sample:F4EA21F6D3"
    assert (de.country.value, ie.country.value) == ("DE", "IE")
    assert de.url == ie.url == "https://apply.workable.com/sample/j/F4EA21F6D3"
    assert de.resolved_remote() == Remote.REMOTE
    assert de.posted_at == datetime(2026, 11, 22, tzinfo=timezone.utc)
    assert de.company == "Sample Employer" and de.description_kind == "full"
    assert "secret" not in repr(de)
    assert mixed.location_countries == ("DE", "IE") and mixed.country.value is None
    assert mixed.location_raw == "Dublin, IE; Berlin, DE"
    assert "Zurich" not in ie.location_raw


def test_dvinci_full_default_portal_uses_sections_and_verified_fields():
    result = run(DvinciAdapter(), [{
        "id": 20460, "position": "Finance Data Analyst", "startDate": "2026-11-21",
        "jobPublicationURL": "https://sample.dvinci-hr.com/de/jobs/20460/data-analyst?tracking=ignored",
        "introduction": "<p>Welcome to our analytics team.</p>",
        "renderedContent": {
            "tasks": {"headline": "Responsibilities", "body": "<p>Build reports.</p>"},
            "profile": {"headline": "Requirements", "body": "<p>Strong SQL skills.</p>"},
            "contact": {"body": "contact-metadata-should-not-be-added"},
        },
        "applicationApplyApiURL": "https://example.test/unrelated",
        "jobOpening": {
            "company": {"name": "Sample Manufacturer"},
            "workingTimes": [{"name": "Full-time"}],
            "locations": [{
                "name": "Coburg",
                "country": {"isoA2": "DE", "name": "Deutschland"},
                "address": {"city": "Coburg", "zipCode": "96450"},
            }],
            "responsibleUser": {"email": "developer@example.test"},
        },
    }])
    job, = result.jobs
    assert result.complete and result.raw_records == 1
    assert job.key == "dvinci:sample:20460"
    assert job.url == "https://sample.dvinci-hr.com/de/jobs/20460/data-analyst"
    assert job.company == "Sample Manufacturer"
    assert job.description_kind == "full"
    assert "Build reports." in job.description and "Strong SQL skills." in job.description
    assert "contact-metadata" not in job.description and "developer@example.test" not in repr(job)
    assert job.country.value == "DE" and job.country.is_verified
    assert job.city.value == "Coburg" and job.postal_code.value == "96450"
    assert job.employment_type.value == "Full-time"
    assert job.posted_at == datetime(2026, 11, 21, tzinfo=timezone.utc)


def test_dvinci_intranet_or_external_links_omitted_and_summary_stays_a_snippet():
    result = run(DvinciAdapter(), [
        {"id": 1, "position": "Analyst", "pageDescription": "Short text",
         "jobPublicationURL": "https://sample.dvinci-hr.com/de/p/intranet/jobs/1/internal"},
        {"id": 2, "position": "Analyst", "jobPublicationURL": "https://unrelated.example.test/jobs/2"},
    ], company="Configured Company")
    first, second = result.jobs
    assert first.url == second.url == ""
    assert first.company == second.company == "Configured Company"
    assert first.description_kind == "snippet" and second.description_kind == "none"


@pytest.mark.parametrize(("adapter", "payload"), [
    (RecruiteeAdapter(), "<!DOCTYPE offers><offers/>"),
    (RecruiteeAdapter(), "<hash><offers/></hash>"),
    (TeamtailorAdapter(), "<rss/>"),
    (WorkableAdapter(), {"error": "no job list"}),
    (DvinciAdapter(), {"jobPublication": []}),
])
def test_invalid_public_feed_shape_is_not_an_empty_complete_inventory(adapter, payload):
    with pytest.raises(MalformedPayload):
        run(adapter, payload)


@pytest.mark.parametrize(("adapter", "payload"), [
    (RecruiteeAdapter(), '<offers type="array"/>'),
    (TeamtailorAdapter(), _rss()),
    (WorkableAdapter(), {"name": "Sample Employer", "jobs": []}),
    (DvinciAdapter(), []),
])
def test_valid_empty_feed_is_a_complete_inventory(adapter, payload):
    result = run(adapter, payload)
    assert result.complete and result.raw_records == 0 and not result.jobs


@pytest.mark.parametrize("adapter", [RecruiteeAdapter(), TeamtailorAdapter(), WorkableAdapter(), DvinciAdapter()])
def test_fetch_context_policy_refusal_propagates(adapter):
    with pytest.raises(PolicyBlocked):
        run(adapter, PolicyBlocked("offline test refusal"))
