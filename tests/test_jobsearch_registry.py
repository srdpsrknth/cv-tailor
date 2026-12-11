"""R2, R8 and R9 connector regressions through the production registry (R25)."""
import json

from jobsearch.config import endpoint_for_source, parse_source_spec
from jobsearch.fetch import FakeClock, FetchPolicy
from jobsearch.registry import SOURCE_REGISTRY, request_policy
from jobsearch.service import SearchRequest, search
from models.job import Remote
from services.job_http import HttpResponse, RecordingTransport

from support import load_profile


def _transport(feeds):
    responses = {}
    for url, body in feeds.items():
        host = url.split("/", 3)[2]
        responses[f"https://{host}/robots.txt"] = HttpResponse(200, b"User-agent: *\nAllow: /\n")
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        responses[url] = HttpResponse(200, body)
    return RecordingTransport(responses)


def test_r2_registry_refuses_unreviewed_routes_and_workday_remains_link_only():
    workable = parse_source_spec("workable", "example-board")
    card = parse_source_spec("workday_link", "example-board", company="Example Company",
                             careers_url="https://careers.example.test/openings")
    cxs = parse_source_spec("workday_cxs", "example-board", instance="wd5", site="External", opt_in=True)
    policy = request_policy((workable, card, cxs))
    assert policy(workable.source_id, endpoint_for_source(workable))
    assert policy(workable.source_id, "https://apply.workable.com/api/v1/widget/accounts/example-board?details=true")
    assert not policy(workable.source_id, "https://apply.workable.com/api/v1/widget/accounts/other?details=true")
    assert not policy(workable.source_id, endpoint_for_source(workable) + "&extra=1")
    assert not policy(cxs.source_id, "https://example-board.wd5.myworkdayjobs.com/robots.txt")
    assert SOURCE_REGISTRY["ashby"].status == "hold"
    # Jooble is active behind the owner's regional key (R31, owner decision Q2, 2026-12-10).
    assert SOURCE_REGISTRY["jooble"].status == "active"
    assert SOURCE_REGISTRY["jooble"].capabilities.requires_key
    assert SOURCE_REGISTRY["arbeitnow"].capabilities.cache == "memory"

    transport = RecordingTransport({})
    result = search(SearchRequest(), profile=load_profile(), sources=(card, cxs),
                    transport=transport, clock=FakeClock())
    assert not transport.calls
    assert [board.state.value for board in result.boards] == ["link_only", "policy_blocked"]
    assert [row["url"] for row in result.as_dict()["link_cards"]] == [
        card.careers_url, "https://example-board.wd5.myworkdayjobs.com/External",
    ]


def test_r9_existing_lever_and_personio_normalize_links_hybrid_and_description():
    lever = parse_source_spec("lever", "example", company="Example Company")
    personio = parse_source_spec("personio", "example", region="com")
    feeds = {
        endpoint_for_source(lever): [{
            "id": "sample-1", "text": "Data Analyst",
            "hostedUrl": "https://jobs.lever.co/example/sample-1",
            "workplaceType": "hybrid", "country": "DE",
            "categories": {"location": "Berlin"}, "descriptionPlain": "Develop data products.",
        }],
        endpoint_for_source(personio): b"""<workzag-jobs>
        <position><id>123</id><name>Quality Engineer</name><office>Dublin</office>
        <jobDescriptions><jobDescription><value><![CDATA[<p>Maintain quality systems.</p>]]></value>
        </jobDescription></jobDescriptions></position>
        <position><id>bad/id</id><name>Invalid posting</name></position>
        </workzag-jobs>""",
    }
    result = search(SearchRequest(), profile=load_profile(), sources=(lever, personio),
                    transport=_transport(feeds), clock=FakeClock())
    postings = {item.job.family: item.job for item in result.items}
    assert postings["lever"].company == "Example Company"
    assert postings["lever"].resolved_remote() is Remote.HYBRID
    assert postings["personio"].url == "https://example.jobs.personio.com/job/123"
    assert postings["personio"].description == "Maintain quality systems."
    assert result.funnel.parse_errors == 1
    assert result.boards[1].state.value == "partial"
    assert not result.boards[1].complete


def test_r9_greenhouse_requisition_variants_survive_country_filter():
    entry = parse_source_spec("greenhouse", "example", company="Example Company")
    url = endpoint_for_source(entry)
    assert url.endswith("?content=true")
    feeds = {url: {"jobs": [
        {"id": 101, "internal_job_id": 41, "title": "Data Analyst",
         "location": {"name": "Berlin, Germany"}, "absolute_url": "https://example.test/jobs/101",
         "content": "&lt;p&gt;Analyse operating data.&lt;/p&gt;"},
        {"id": 102, "internal_job_id": 41, "title": "Data Analyst",
         "location": {"name": "Dublin, Ireland"}, "absolute_url": "https://example.test/jobs/102",
         "content": "&lt;p&gt;Analyse operating data.&lt;/p&gt;"},
        {"id": 103, "internal_job_id": 80, "title": "Data Analyst",
         "location": {"name": "Dublin, Ireland"}, "absolute_url": "https://example.test/jobs/103",
         "content": "&lt;p&gt;Independent requisition.&lt;/p&gt;"},
    ]}}
    result = search(SearchRequest(country="IE"), profile=load_profile(), sources=(entry,),
                    transport=_transport(feeds), clock=FakeClock(), policy=FetchPolicy(request_budget=4))
    items = {item.job.source_id: item for item in result.items}
    assert set(items) == {"102", "103"}
    assert items["102"].job.description == "Analyse operating data."
    assert items["102"].job.description_kind == "full"
    assert items["102"].as_dict()["variants"][0]["source_id"] == "101"
    assert items["102"].as_dict()["variants"][0]["country"]["value"] == "DE"
    assert result.funnel.duplicates_merged == 1
