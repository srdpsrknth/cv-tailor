"""WP10 first round: starter catalogues (R3), per-profile targets and coverage (R31),
source health (R32) and the first keyed aggregator, Jooble (R31, owner decision Q2).

Synthetic profiles, boards and payloads only. Every request goes through a recorded
transport (R25); no key is real and no test reaches the network.
"""
from __future__ import annotations

import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from jobsearch import catalogue as cat
from jobsearch import health, manage, targets
from jobsearch.config import SourceConfig, load_sources, parse_source_spec, save_sources
from jobsearch.contract import BoardState, BoardStatus, ProviderQuery
from jobsearch.fetch import FakeClock, FeedCache, FetchPolicy, RunFetcher
from jobsearch.registry import SOURCE_REGISTRY, request_policy
from jobsearch.sources.aggregators import JoobleAdapter, jooble_url
from models.job import Job, JobField
from services.job_http import HttpResponse, RecordingTransport
from services.profile_store import ProfileStore

from jobsearch_support import greenhouse_entry, greenhouse_posting, transport_for
from support import load_profile

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).parent / "fixtures" / "job_sources"
sys.path.insert(0, str(ROOT / "tools"))
import verify_catalogue as verifier  # noqa: E402

KEY = "test-key-0000"  # not a real key


# --- R3: the catalogue ---------------------------------------------------------------------------

def test_r3_tracked_catalogue_loads_and_every_entry_is_a_valid_dated_board():
    catalogue = cat.load_catalogue()
    for entry in catalogue.entries:
        assert entry.to_source().source_id == entry.id
        assert entry.markets and set(entry.markets) <= set(cat.MARKETS)
        assert set(entry.domains) <= set(cat.DOMAINS)
        assert entry.verified_on >= date(2026, 12, 10)
        assert SOURCE_REGISTRY[entry.family].status == "active"


def test_r3_markets_come_from_postings_and_roles_from_titles():
    facts = [
        ["Senior Data Analyst", ["IE"], False],
        ["Marketing Analytics Manager", ["DE"], False],
        ["Nurse", ["US"], False],
        ["Clinical Project Manager", [], True],          # remote, no country: remote in Europe
        ["Engineer", ["PL"], False],
    ]
    summary = cat.summarise_facts(facts)
    assert summary.markets == ("de", "ie", "eu", "remote-eu")
    assert summary.role_domains == ("data-analytics", "marketing-analytics")
    assert summary.countries == {"DE": 1, "IE": 1, "PL": 1, "US": 1}


def test_r3_location_text_names_countries_by_name_or_large_city_only():
    assert cat.countries_in_text("Dublin") == {"IE"}
    assert cat.countries_in_text("Munich, Bavaria, Germany") == {"DE"}
    assert cat.countries_in_text("Den Haag") == {"NL"}
    assert cat.countries_in_text("Cork, Ireland / London") == {"IE", "GB"}
    assert cat.countries_in_text("Remote - EMEA") == set()
    assert cat.countries_in_text("Sampletown") == set()


def test_r3_catalogue_round_trips_and_browses_by_domain_and_market(tmp_path):
    entries = [
        cat.CatalogueEntry("", "greenhouse", "contoso-test", "Contoso", ("medtech", "data-analytics"),
                           ("ie", "de"), date(2026, 12, 11), 12, {"IE": 8, "DE": 4}),
        cat.CatalogueEntry("", "personio", "fabrikam-test", "Fabrikam", ("healthcare",), ("de",),
                           date(2026, 12, 11), 3, {"DE": 3}, region="com"),
    ]
    path = tmp_path / "boards.yaml"
    path.write_text(cat.dump_catalogue(entries, verified_with="test"), encoding="utf-8")
    loaded = cat.load_catalogue(path)
    assert [entry.id for entry in loaded.entries] == ["greenhouse:contoso-test", "personio:com:fabrikam-test"]
    assert [entry.company for entry in loaded.browse(domain="medtech", market="ie")] == ["Contoso"]
    assert loaded.browse(domain="healthcare", market="ie") == ()
    assert loaded.browse(text="fabri")[0].company == "Fabrikam"
    assert loaded.counts()["data-analytics"]["de"] == 1


def test_r3_catalogue_rejects_an_unsafe_identifier(tmp_path):
    path = tmp_path / "boards.yaml"
    path.write_text("version: 1\nentries:\n- family: lever\n  identifier: '../x'\n  company: X\n"
                    "  domains: []\n  markets: [de]\n  verified_on: '2026-12-11'\n", encoding="utf-8")
    with pytest.raises(ValueError):
        cat.load_catalogue(path)


def test_r3_verifier_parses_candidates_with_alternatives_and_regions():
    rows = verifier.parse_candidates(
        "# comment\ngreenhouse|lever:acme-test | Acme | software,data-analytics\n"
        "lever@eu:nord-test | Nord | medtech | de,ie\n")
    assert rows[0].options == (("greenhouse", None), ("lever", None))
    assert rows[1].options == (("lever", "eu"),) and rows[1].markets == ("de", "ie")
    with pytest.raises(ValueError):
        verifier.parse_candidates("greenhouse:acme | Acme | astrology\n")


def test_r3_verifier_reads_one_board_once_through_the_engine_policy():
    entry = greenhouse_entry("contoso-test", company="Contoso")
    transport = transport_for({entry: {"jobs": [
        greenhouse_posting(1, "Data Analyst", location="Dublin, Ireland"),
        greenhouse_posting(2, "Field Engineer", location="Berlin, Germany")]}}, robots=True)
    fetcher = RunFetcher(transport, policy=FetchPolicy(request_budget=10), cache=FeedCache(ttl=0),
                         clock=FakeClock(), refresh=True, allows=request_policy([entry]))
    from jobsearch.registry import default_adapters

    outcome = verifier.check_board(entry, fetcher, default_adapters())
    assert outcome["ok"] and outcome["postings"] == 2
    assert sorted(code for _, codes, _ in outcome["facts"] for code in codes) == ["DE", "IE"]
    assert transport.calls.count("https://boards-api.greenhouse.io/robots.txt") == 1
    candidates = verifier.parse_candidates("greenhouse:contoso-test | Contoso | medtech\n")
    record = {"source_id": entry.source_id, "checked_on": "2026-12-11", **outcome}
    built = verifier.build_entries(candidates, {entry.source_id: record}, date(2026, 12, 11))
    assert built[0].markets == ("de", "ie") and built[0].domains == ("medtech", "data-analytics")


def test_r3_verifier_leaves_out_a_board_without_european_postings_or_that_failed():
    candidates = verifier.parse_candidates("greenhouse:far-test | Far | software\ngreenhouse:gone-test | Gone | software\n")
    state = {
        "greenhouse:far-test": {"ok": True, "checked_on": "2026-12-11", "postings": 1, "facts": [["X", ["US"], False]]},
        "greenhouse:gone-test": {"ok": False, "checked_on": "2026-12-11", "state": "failed"},
    }
    assert verifier.build_entries(candidates, state, date(2026, 12, 11)) == []


def test_r3_verifier_asks_again_only_boards_that_answered_429(tmp_path):
    path = tmp_path / "state.jsonl"
    records = [
        {"source_id": "workable:busy-test", "ok": False, "state": "rate_limited"},
        {"source_id": "lever:gone-test", "ok": False, "state": "failed"},
        {"source_id": "lever:open-test", "ok": True, "postings": 0, "facts": []},
    ]
    path.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
    assert set(verifier._state(path)) == {"workable:busy-test", "lever:gone-test", "lever:open-test"}
    assert set(verifier._state(path, retry_rate_limited=True)) == {"lever:gone-test", "lever:open-test"}


# --- R3: adding catalogue boards to a candidate's own list ---------------------------------------

@pytest.fixture
def profile_store(tmp_path):
    root = tmp_path / "store"
    folder = root / "profiles" / "analyst"
    folder.mkdir(parents=True)
    (folder / "profile.yaml").write_text(
        (Path(__file__).parent / "fixtures" / "profiles" / "synthetic_analyst.yaml").read_text(encoding="utf-8"),
        encoding="utf-8")
    return ProfileStore.at(root)


def _catalogue():
    return cat.Catalogue((
        cat.CatalogueEntry("greenhouse:contoso-test", "greenhouse", "contoso-test", "Contoso",
                           ("medtech",), ("ie",), date(2026, 12, 11), 5),
        cat.CatalogueEntry("personio:fabrikam-test", "personio", "fabrikam-test", "Fabrikam",
                           ("life-sciences", "data-analytics"), ("de",), date(2026, 12, 11), 2),
    ))


def test_r3_bulk_add_copies_boards_once_and_skips_ones_already_listed(profile_store):
    first = manage.add_from_catalogue("analyst", ["greenhouse:contoso-test"], expected_revision=None,
                                      store=profile_store, catalogue=_catalogue())
    assert first.added == ("greenhouse:contoso-test",)
    second = manage.add_from_catalogue("analyst", ["greenhouse:contoso-test", "personio:fabrikam-test"],
                                       expected_revision=first.sources.revision, store=profile_store,
                                       catalogue=_catalogue())
    assert second.added == ("personio:fabrikam-test",) and second.skipped == ("greenhouse:contoso-test",)
    saved = load_sources("analyst", store=profile_store).config
    assert [entry.label for entry in saved.sources] == ["Contoso", "Fabrikam"]
    with pytest.raises(manage.SourceEditError):
        manage.add_from_catalogue("analyst", ["lever:not-listed"], expected_revision=second.sources.revision,
                                  store=profile_store, catalogue=_catalogue())


# --- R31: targets, suggestions and coverage -------------------------------------------------------

def test_r31_suggestions_come_from_each_profile_and_differ_by_candidate():
    analyst = targets.suggest_targets(load_profile("synthetic_analyst"))
    marketer = targets.suggest_targets(load_profile("synthetic_marketer"))
    pick = lambda rows: {row.value for row in rows if row.selected}  # noqa: E731
    assert "data-analytics" in pick(analyst.domains)
    assert "marketing-analytics" in pick(marketer.domains)
    assert pick(analyst.markets) == {"de"} and pick(marketer.markets) == {"nl"}
    assert analyst.titles and analyst.titles[0] == "Analytical Engineer"
    chosen = next(row for row in analyst.domains if row.value == "data-analytics")
    assert chosen.evidence, "every suggestion says where in the profile it came from"
    # Deterministic: the same profile gives the same suggestions.
    assert targets.suggest_targets(load_profile("synthetic_analyst")) == analyst


def test_r31_nothing_is_saved_until_the_candidate_confirms(profile_store):
    assert targets.load_targets("analyst", store=profile_store).targets is None
    saved = targets.save_targets("analyst", ["life-sciences", "medtech"], ["ie", "de"],
                                 expected_revision=None, store=profile_store)
    assert saved.targets.domains == ("medtech", "life-sciences") and saved.targets.markets == ("de", "ie")
    assert targets.load_targets("analyst", store=profile_store).revision == saved.revision
    for domains, markets in ((["astrology"], ["de"]), ([], ["de"]), (["medtech"], [])):
        with pytest.raises(ValueError):
            targets.save_targets("analyst", domains, markets, expected_revision=saved.revision,
                                 store=profile_store)


def test_r31_coverage_names_gaps_and_counts_only_usable_boards():
    chosen = targets.JobTargets(domains=("medtech", "life-sciences"), markets=("ie", "de"))
    sources = (
        parse_source_spec("greenhouse", "contoso-test"),
        parse_source_spec("personio", "fabrikam-test", ),
        parse_source_spec("lever", "own-board"),
    )
    disabled = sources[1].model_copy(update={"enabled": False})
    report = targets.coverage_report(chosen, (sources[0], disabled, sources[2]), catalogue=_catalogue())
    cells = {(cell.domain, cell.market): cell for cell in report.cells}
    assert cells[("medtech", "ie")].boards == ("greenhouse:contoso-test",)
    gap = cells[("life-sciences", "de")]
    assert not gap.covered and gap.catalogue_available == 0  # the only one is listed, though switched off
    assert report.unclassified == ("lever:own-board",)
    from jobsearch import present

    view = present.present_coverage(report, {entry.source_id: entry for entry in sources})
    assert "No boards for CRO, pharma and life sciences in Ireland" in " ".join(view["gaps"])


def test_r31_a_keyed_aggregator_covers_its_market_for_every_domain():
    chosen = targets.JobTargets(domains=("medtech",), markets=("ie",))
    jooble = parse_source_spec("jooble", "ie")
    report = targets.coverage_report(chosen, (jooble,), catalogue=_catalogue(), usable=lambda entry: True)
    assert report.cells[0].aggregators == ("jooble:ie",) and report.cells[0].covered


# --- R32: source health ---------------------------------------------------------------------------

def _status(source_id, state, message=None):
    return BoardStatus(source_id=source_id, family=source_id.split(":")[0], label=source_id,
                       state=BoardState(state), message=message)


def test_r32_three_failed_runs_in_a_row_mark_a_board_failing_and_a_success_resets(profile_store):
    when = datetime(2026, 12, 11, 9, tzinfo=timezone.utc)
    board = "greenhouse:contoso-test"
    for run in range(2):
        health.record_run("analyst", [_status(board, "failed", "the provider returned HTTP 404")],
                          store=profile_store, now=when + timedelta(hours=run))
    assert not health.load_health("analyst", store=profile_store)[board].failing
    # A cancelled or budget-skipped run neither counts nor resets.
    health.record_run("analyst", [_status(board, "cancelled"), _status(board, "budget_skipped")],
                      store=profile_store, now=when)
    state = health.record_run("analyst", [_status(board, "failed", "the provider returned HTTP 404")],
                              store=profile_store, now=when + timedelta(hours=3))[board]
    assert state.failing and state.consecutive_failures == 3 and state.failure_kind == "not_found"
    from jobsearch import present

    shown = present.present_health(state, 125)
    assert shown["fix_hint"].startswith("The board was not found") and shown["tone"] == "bad"
    assert shown["cache_age_label"] == "Cached 2 min ago"
    healed = health.record_run("analyst", [_status(board, "ok")], store=profile_store, now=when)[board]
    assert not healed.failing and healed.last_success and healed.last_failure


@pytest.mark.parametrize("state,message,kind", [
    ("policy_blocked", "robots.txt disallows this request", "robots"),
    ("too_large", "the response exceeded 5 bytes", "too_large"),
    ("failed", "could not reach example.test", "unreachable"),
    ("failed", "the provider returned HTTP 403", "refused"),
    ("timeout", None, "timeout"),
])
def test_r32_failure_kinds(state, message, kind):
    assert health.failure_kind(state, message) == kind


def test_r32_a_profile_search_records_health_and_cache_age(profile_store):
    from jobsearch.service import prepare_profile_search, run_prepared

    entry = greenhouse_entry("contoso-test")
    save_sources("analyst", SourceConfig(sources=(entry,)), expected_revision=None, store=profile_store)
    transport = transport_for({entry: {"jobs": [greenhouse_posting(1, "Data Analyst")]}}, robots=True)
    prepared = prepare_profile_search("analyst", store=profile_store)
    run_prepared(prepared, transport=transport, clock=FakeClock())
    recorded = health.load_health("analyst", store=profile_store)[entry.source_id]
    assert recorded.last_success and recorded.consecutive_failures == 0
    ages = health.cache_ages("analyst", store=profile_store, now=datetime.now(timezone.utc) + timedelta(days=3650))
    assert entry.source_id in ages


# --- R31 / Q2: the Jooble adapter -----------------------------------------------------------------

class PostTransport(RecordingTransport):
    """A recorded transport that also answers POST, keyed by URL (R25)."""

    def __init__(self, responses, posts):
        super().__init__(responses)
        self.posts = dict(posts)
        self.bodies = []

    def post(self, url, body, headers=None):
        self.calls.append(url)
        self.bodies.append(json.loads(body))
        if url not in self.posts:
            raise AssertionError("no recorded POST for this URL")
        entry = self.posts[url]
        return entry if isinstance(entry, HttpResponse) else HttpResponse(200, json.dumps(entry).encode())


def _jooble_run(monkeypatch, answer, *, key=KEY):
    if key:
        monkeypatch.setenv("JOOBLE_API_KEY_IE", key)
    else:
        monkeypatch.delenv("JOOBLE_API_KEY_IE", raising=False)
    entry = parse_source_spec("jooble", "IE")
    url = f"https://jooble.org/api/{key}"
    transport = PostTransport({"https://jooble.org/robots.txt": "User-agent: *\nAllow: /api/\n"}, {url: answer})
    from jobsearch.service import SearchRequest, search

    result = search(SearchRequest(query="clinical data"), profile=load_profile(), sources=(entry,),
                    transport=transport, clock=FakeClock(), policy=FetchPolicy(request_budget=10))
    return entry, transport, result


def test_q2_jooble_needs_the_owners_key_and_says_which_variable(monkeypatch):
    entry, transport, result = _jooble_run(monkeypatch, {}, key=None)
    board = result.boards[0]
    assert board.state is BoardState.POLICY_BLOCKED and "JOOBLE_API_KEY_IE" in board.message
    assert transport.calls == []


def test_q2_jooble_results_are_snippets_with_attribution_and_never_complete(monkeypatch):
    payload = json.loads((FIXTURES / "jooble_ie.json").read_text(encoding="utf-8"))
    entry, transport, result = _jooble_run(monkeypatch, payload)
    board = result.boards[0]
    assert board.state is BoardState.PARTIAL and board.complete is False  # never drives expiry (R17)
    assert board.raw_records == 3 and board.jobs == 2                    # the record without an id is counted
    assert transport.bodies[0]["keywords"] == "clinical data" and transport.bodies[0]["location"] == "Ireland"
    jobs = {item.job.title: item.job for item in result.items} if result.items else {}
    snapshot_jobs = {job.title: job for outcome in result.snapshot.boards for job in outcome.jobs}
    first = snapshot_jobs["Clinical Data Analyst"]
    assert first.description_kind == "snippet" and first.attribution == "Jooble"
    assert first.description == "Join our clinical data team to build SQL reports for trials."
    assert first.country.value == "IE" and first.url == "https://ie.jooble.org/desc/7012345678901"
    assert snapshot_jobs["Marketing Analytics Lead"].url == ""  # http links are dropped
    assert SOURCE_REGISTRY["jooble"].capabilities.cache == "memory"
    del jobs


@pytest.mark.parametrize("answer,state", [
    (HttpResponse(429, b""), BoardState.RATE_LIMITED),
    (HttpResponse(403, b""), BoardState.FAILED),
    (HttpResponse(302, b"", {"Location": "https://example.test/"}), BoardState.POLICY_BLOCKED),
    (HttpResponse(200, b"<html>"), BoardState.FAILED),
])
def test_q2_jooble_failures_never_show_the_key(monkeypatch, answer, state):
    _, _, result = _jooble_run(monkeypatch, answer)
    board = result.boards[0]
    assert board.state is state
    assert KEY not in json.dumps(board.as_dict())


def test_q2_jooble_route_is_allowed_only_with_a_key_and_refuses_odd_keys(monkeypatch):
    entry = parse_source_spec("jooble", "ie")
    monkeypatch.setenv("JOOBLE_API_KEY_IE", "bad/key")
    assert jooble_url(entry) is None
    monkeypatch.setenv("JOOBLE_API_KEY_IE", KEY)
    allows = request_policy([entry])
    assert allows(entry.source_id, f"https://jooble.org/api/{KEY}")
    assert not allows(entry.source_id, "https://jooble.org/api/other")
    assert JoobleAdapter().unavailable_reason(entry) is None
