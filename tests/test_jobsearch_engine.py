"""The engine pipeline against defects D1, D3–D7, D14 and D15 (R6, R11–R16).

Synthetic profiles and postings only; RecordingTransport and a fake clock, so no
test touches the network or a paid service (R25).
"""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from jobsearch import service
from jobsearch.config import parse_source_spec
from jobsearch.fetch import FakeClock
from jobsearch.query import QueryError, parse_query
from jobsearch.rank import CursorError
from jobsearch.saved import SavedSearch
from jobsearch_support import (
    greenhouse_entry,
    greenhouse_posting,
    lever_entry,
    lever_posting,
    personio_entry,
    personio_xml,
    transport_for,
)
from models.profile import JobSearchDefaults, Language, ProfileRules
from support import load_profile

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
EN = ("We are looking for a colleague to join our team. You will work with the product "
      "team and you have experience with the tools we use.")


def profile(*, rules=None, languages=None, defaults=None):
    base = load_profile()
    changes = {}
    if rules is not None:
        changes["rules"] = ProfileRules(**rules)
    if languages is not None:
        changes["languages"] = [Language(**entry) for entry in languages]
    if defaults is not None:
        changes["job_search"] = JobSearchDefaults(**defaults)
    return base.model_copy(update=changes)


AUTH_RULES = {
    "home_countries": ["Germany"],
    "local_permit_countries": ["CH"],
    "country_overrides": {
        "IE": {"work_authorization": "Stamp 4", "requires_employer_support": False},
        "US": {"work_authorization": "H-1B", "requires_employer_support": True},
    },
}


def run(sources, payloads, request=None, *, prof=None, **kwargs):
    transport = transport_for(payloads, robots=True)
    result = service.search(request or service.SearchRequest(), profile=prof or profile(),
                            sources=sources, transport=transport, clock=FakeClock(),
                            now=NOW, **kwargs)
    return result, transport


def titles(result):
    return [item.job.title for item in result.items]


def assert_funnel_balances(result):
    funnel = result.funnel
    assert funnel.deduplicated == funnel.ranked + funnel.hidden
    assert funnel.displayed == len(result.items) <= funnel.ranked
    assert funnel.normalized == funnel.deduplicated + funnel.duplicates_merged
    assert funnel.eligible + funnel.check + funnel.ineligible <= funnel.matched


# --- D1: one global limit after ranking ---------------------------------------------------------

def test_d1_r6_limit_is_global_and_every_board_is_read():
    boards = [lever_entry(f"board-{b}") for b in range(3)]
    payloads = {board: [lever_posting(f"{board.token}-{i}", f"Data Analyst {board.token} {i}",
                                      description=EN, created=1764000000000 + i * 1000)
                        for i in range(10)] for board in boards}
    result, transport = run(boards, payloads, service.SearchRequest(query="analyst", limit=5))
    assert len(transport.calls) == 4  # one robots fetch for the shared origin
    assert result.funnel.ranked == 30 and result.funnel.displayed == 5
    assert [item.rank for item in result.items] == [1, 2, 3, 4, 5]
    assert result.next_cursor
    assert_funnel_balances(result)

    second = service.search(service.SearchRequest(query="analyst", limit=5, cursor=result.next_cursor),
                            profile=profile(), sources=boards, snapshot=result.snapshot, now=NOW)
    assert [item.rank for item in second.items] == [6, 7, 8, 9, 10]
    assert not {i.job.key for i in second.items} & {i.job.key for i in result.items}

    with pytest.raises(CursorError):
        service.search(service.SearchRequest(query="sql", cursor=result.next_cursor),
                       profile=profile(), sources=boards, snapshot=result.snapshot, now=NOW)


# --- D3: eligibility from home, permit and override countries ----------------------------------

def test_d3_r11_eligibility_uses_overrides_home_and_permit_countries():
    board = lever_entry()
    postings = [lever_posting(code.lower(), f"Analyst {code}", country=code, description=EN)
                for code in ("DE", "IE", "CH", "US", "FR")]
    prof = profile(rules=AUTH_RULES)
    result, _ = run([board], {board: postings}, prof=prof)
    by_country = {item.job.country.value: item.assessment for item in result.items}
    assert by_country["DE"].eligibility.value == "eligible"
    assert by_country["IE"].eligibility.value == "eligible"
    assert by_country["CH"].primary_reason == "own_permit_process"
    assert by_country["US"].primary_reason == "needs_employer_support"
    assert "H-1B" in by_country["US"].findings[0].detail
    assert by_country["FR"].primary_reason == "needs_employer_support"
    assert (result.funnel.eligible, result.funnel.check, result.funnel.ineligible) == (2, 3, 0)

    hidden, _ = run([board], {board: postings},
                    service.SearchRequest(include_uncertain_eligibility=False), prof=prof)
    assert sorted(titles(hidden)) == ["Analyst DE", "Analyst IE"]
    assert hidden.funnel.exclusions["eligibility_check_hidden"] == 3
    assert_funnel_balances(hidden)


# --- D4: unknown countries are labelled, not dropped ------------------------------------------

def test_d4_r8_a_country_filter_keeps_unknown_countries_labelled():
    team = personio_entry()
    hinted = personio_entry("hinted-team", country_hint="DE")
    payloads = {
        team: personio_xml(("1", "Clinical Data Manager", "Munich", "Trials.")),
        hinted: personio_xml(("2", "Data Analyst", "Hamburg, DE-HH", "Dashboards.")),
    }
    result, _ = run([team, hinted], payloads, service.SearchRequest(country="Germany"))
    confidence = {item.job.title: item.location_confidence for item in result.items}
    assert confidence == {"Clinical Data Manager": "unknown", "Data Analyst": "inferred"}
    inferred = next(item for item in result.items if item.job.title == "Data Analyst")
    assert inferred.job.country.source.value == "inferred"
    assert inferred.job.is_dach is False  # verified-only meaning kept

    strict, _ = run([team, hinted], payloads,
                    service.SearchRequest(country="DE", include_uncertain_locations=False))
    assert titles(strict) == []
    assert strict.funnel.exclusions["location_unknown"] == 2
    assert_funnel_balances(strict)


def test_d4_a_known_other_country_is_excluded_with_a_reason():
    board = greenhouse_entry()
    payloads = {board: {"jobs": [greenhouse_posting(1, "Analyst"),
                                 greenhouse_posting(2, "Analyst", location="Berlin, Germany")]}}
    result, _ = run([board], payloads, service.SearchRequest(country="DE"))
    assert [item.job.country.value for item in result.items] == ["DE"]
    assert result.funnel.exclusions["country_mismatch"] == 1


# --- D5: languages and CEFR levels ---------------------------------------------------------

def test_d5_r12_cefr_levels_are_compared_and_aliases_canonicalised():
    board = lever_entry()
    postings = [
        lever_posting("c1", "Analyst C1", description="Fluent German (C1) is required."),
        lever_posting("plus", "Analyst Plus", description="German is a plus. " + EN),
        lever_posting("bare", "Analyst Bare", description="You speak German."),
        lever_posting("fr", "Analyst FR", description="Fluent French is essential."),
    ]
    prof = profile(languages=[{"name": "Deutsch", "proficiency": "Grundkenntnisse", "cefr": "A2"},
                              {"name": "English", "proficiency": "Native", "cefr": "C2"}])
    result, _ = run([board], {board: postings}, service.SearchRequest(show_ineligible=True),
                    prof=prof)
    reasons = {item.job.title: item.assessment.primary_reason for item in result.items}
    assert reasons["Analyst C1"] == "language_level_below"
    assert reasons["Analyst Plus"] is None
    assert reasons["Analyst Bare"] == "language_level_unknown"  # A2 vs an unstated level
    assert reasons["Analyst FR"] == "language_missing"


def test_d5_r12_unknown_levels_never_prove_a_requirement_met_or_missed():
    board = lever_entry()
    postings = [lever_posting("c1", "Analyst", description="Fluent German (C1) is required.")]
    unconfirmed = profile(languages=[{"name": "Deutsch", "proficiency": "Fluent"}])
    result, _ = run([board], {board: postings}, prof=unconfirmed)
    assert result.items[0].assessment.eligibility.value == "uncertain"
    assert result.items[0].assessment.primary_reason == "language_level_unknown"

    native = profile(languages=[{"name": "German", "proficiency": "Native", "cefr": "C2"}])
    bare = [lever_posting("bare", "Analyst", description="You speak German.")]
    met, _ = run([board], {board: bare}, prof=native)
    assert met.items[0].assessment.eligibility.value == "eligible"
    assert "languages_met" in [signal.name for signal in met.items[0].signals]


def test_d5_r12_english_only_requires_a_detected_english_posting():
    board = lever_entry()
    postings = [
        lever_posting("en", "Data Analyst", description=EN),
        lever_posting("de", "Datenanalyst", description=(
            "Wir suchen eine Person für unser Team. Du hast Erfahrung mit den Daten und "
            "bist neugierig auf die Aufgaben bei uns.")),
    ]
    result, _ = run([board], {board: postings}, service.SearchRequest(english_only=True))
    assert titles(result) == ["Data Analyst"]
    assert result.funnel.exclusions["not_english"] == 1


# --- D6: one matcher, a real query language ----------------------------------------------------

def test_d6_r13_the_tokenizer_keeps_cpp_csharp_and_dotnet():
    board = lever_entry()
    postings = [lever_posting("cpp", "C++ Developer", description=EN),
                lever_posting("c", "C Developer", description=EN),
                lever_posting("net", "ASP.NET Engineer", description=EN),
                lever_posting("cs", "Backend Engineer", description="We use C# daily.")]
    for query, expected in (("c++", ["C++ Developer"]), ("c", ["C Developer"]),
                            (".net", ["ASP.NET Engineer"]), ("c#", ["Backend Engineer"])):
        result, _ = run([board], {board: postings}, service.SearchRequest(query=query))
        assert titles(result) == expected, query


def test_d6_r13_or_phrases_exclusions_and_title_only():
    board = lever_entry()
    postings = [
        lever_posting("1", "Clinical Data Manager", description="Trials and SAS."),
        lever_posting("2", "Data Engineer", description="Clinical pipelines in Python."),
        lever_posting("3", "Senior Analytics Engineer", description="dbt and SQL."),
        lever_posting("4", "Marketing Analyst", description="Campaign data and SQL."),
    ]
    def query(text, **options):
        result, _ = run([board], {board: postings}, service.SearchRequest(query=text, **options))
        return sorted(titles(result))

    assert query('"clinical data" OR "analytics engineer" -senior') == ["Clinical Data Manager"]
    assert query("clinical") == ["Clinical Data Manager", "Data Engineer"]
    assert query("title:clinical") == ["Clinical Data Manager"]
    assert query("clinical", title_only=True) == ["Clinical Data Manager"]
    assert query("sql AND analyst") == ["Marketing Analyst"]
    assert query("sql or") == []  # lower-case "or" is a word, so both terms must match


def test_d6_r13_connectors_return_the_whole_board_and_only_the_engine_filters():
    board = lever_entry()
    postings = [lever_posting(str(i), title, description=EN)
                for i, title in enumerate(("Data Analyst", "Office Manager", "Nurse"))]
    result, _ = run([board], {board: postings}, service.SearchRequest(query="analyst"))
    assert result.boards[0].jobs == 3
    assert result.funnel.matched == 1
    assert result.funnel.exclusions["query_mismatch"] == 2
    assert_funnel_balances(result)


@pytest.mark.parametrize("bad", ['"open', "data OR", "OR data", "-", "title:", "AND x"])
def test_d6_r13_malformed_queries_fail_before_fetching(bad):
    with pytest.raises(QueryError):
        parse_query(bad)
    transport = transport_for({lever_entry(): []})
    with pytest.raises(QueryError):
        service.search(service.SearchRequest(query=bad), profile=profile(),
                       sources=[lever_entry()], transport=transport, clock=FakeClock())
    assert transport.calls == []


# --- D7: seniority from the profile, no "lead" over-matching -------------------------------------

def test_d7_r14_seniority_filter_and_preference_fit():
    board = lever_entry()
    postings = [lever_posting(str(i), title, description=EN) for i, title in enumerate((
        "Lead Generation Manager", "Team Lead Analytics", "Junior Data Analyst",
        "Senior Data Analyst", "Werkstudent Data Analytics (m/w/d)"))]
    result, _ = run([board], {board: postings},
                    service.SearchRequest(seniority=("junior", "werkstudent")))
    assert sorted(titles(result)) == ["Junior Data Analyst", "Lead Generation Manager",
                                      "Werkstudent Data Analytics (m/w/d)"]
    assert result.funnel.exclusions["seniority_mismatch"] == 2
    lead_gen = next(item for item in result.items if item.job.title == "Lead Generation Manager")
    assert lead_gen.seniority == ()

    prof = profile(defaults={"seniority_preferences": ["senior"]})
    preferred, _ = run([board], {board: postings}, prof=prof)
    assert preferred.items[0].job.title == "Senior Data Analyst"
    assert preferred.items[0].signals[0].name == "seniority_fit"


# --- D14: sponsorship offers versus refusals ---------------------------------------------------

def test_d14_r11_an_offer_of_sponsorship_is_not_a_blocker():
    board = lever_entry()
    postings = [
        lever_posting("offer", "Analyst Offer", country="US",
                      description="We offer visa sponsorship and relocation support."),
        lever_posting("refuse", "Analyst Refuse", country="US",
                      description="Unfortunately we cannot sponsor visas for this role."),
        lever_posting("home", "Analyst Home", country="DE",
                      description="We are unable to offer visa sponsorship."),
        lever_posting("mention", "Analyst Mention", country="US",
                      description="Your work permit questions are welcome."),
    ]
    prof = profile(rules=AUTH_RULES)
    result, _ = run([board], {board: postings}, service.SearchRequest(show_ineligible=True),
                    prof=prof)
    by_title = {item.job.title: item for item in result.items}
    assert by_title["Analyst Offer"].assessment.eligibility.value == "uncertain"
    assert "sponsorship_offered" in [s.name for s in by_title["Analyst Offer"].signals]
    assert by_title["Analyst Refuse"].assessment.primary_reason == "sponsorship_refused"
    assert "cannot sponsor" in by_title["Analyst Refuse"].assessment.findings[-1].evidence
    assert by_title["Analyst Home"].assessment.eligibility.value == "eligible"
    assert by_title["Analyst Mention"].assessment.primary_reason == "needs_employer_support"


# --- D15: show-ineligible only shows ineligible postings -------------------------------------

def test_d15_r6_show_ineligible_never_reveals_query_mismatches():
    board = lever_entry()
    postings = [
        lever_posting("ok", "Data Analyst", description=EN),
        lever_posting("bad", "Data Analyst II", description="Fluent French is essential."),
        lever_posting("off", "Office Manager", description=EN),
    ]
    hidden, _ = run([board], {board: postings}, service.SearchRequest(query="analyst"))
    assert titles(hidden) == ["Data Analyst"]
    assert hidden.funnel.exclusions["ineligible_hidden"] == 1
    assert hidden.funnel.exclusions["query_mismatch"] == 1

    shown, _ = run([board], {board: postings},
                   service.SearchRequest(query="analyst", show_ineligible=True))
    assert sorted(titles(shown)) == ["Data Analyst", "Data Analyst II"]
    assert shown.funnel.exclusions["query_mismatch"] == 1
    assert shown.funnel.ineligible == 1 and shown.funnel.hidden == 1
    for result in (hidden, shown):
        assert_funnel_balances(result)


# --- funnel, ranking, dedupe, snapshot reuse, precedence --------------------------------------

def test_r6_funnel_counts_parse_errors_and_cross_board_duplicates():
    one = lever_entry("board-one", company="Example Company")
    two = lever_entry("board-two", company="Example Company")
    same = dict(description=EN, country="DE", city="Berlin")
    payloads = {
        one: [lever_posting("a", "Data Analyst", **same), {"id": "broken", "text": ""}],
        two: [lever_posting("b", "Data Analyst", **same)],
    }
    result, _ = run([one, two], payloads)
    funnel = result.funnel
    assert (funnel.raw_records, funnel.normalized, funnel.parse_errors) == (3, 2, 1)
    assert (funnel.deduplicated, funnel.duplicates_merged) == (1, 1)
    assert len(result.items[0].variants) == 1
    assert_funnel_balances(result)


def test_r16_ranking_counts_named_signals_then_date_then_identity():
    board = lever_entry()
    postings = [
        lever_posting("old", "Analyst", description="Advanced SQL daily.", created=1700000000000),
        lever_posting("new", "Analyst", description="Advanced SQL daily.", created=1795900000000),
        lever_posting("none", "Coordinator", description="Office work.", created=1795900000000),
    ]
    result, _ = run([board], {board: postings}, service.SearchRequest(query="analyst OR office"))
    assert [item.job.source_id for item in result.items] == ["new", "old", "none"]
    first = result.items[0]
    assert first.score == len(first.signals) == 3
    assert [s.name for s in first.signals] == ["query_in_title", "skills", "recent"]


def test_r5_refiltering_a_snapshot_makes_no_request():
    board = lever_entry()
    payloads = {board: [lever_posting("1", "Data Analyst", description=EN)]}
    first, transport = run([board], payloads)
    again = service.search(service.SearchRequest(query="nurse"), profile=profile(),
                           sources=[board], transport=transport, snapshot=first.snapshot, now=NOW)
    assert len(transport.calls) == 2  # initial robots and feed only
    assert again.funnel.exclusions["query_mismatch"] == 1


def test_r15_explicit_values_override_saved_values_and_profile_defaults():
    defaults = JobSearchDefaults(keywords="analyst", country="DE", city="Berlin",
                                 remote_only=True, english_only=True)
    saved = SavedSearch(id="clinical", name="Clinical", query="clinical",
                        source_ids=("lever:sample-board",),
                        filters={"city": "", "seniority": ["junior"], "limit": 4})
    request = service.resolve_request(defaults=defaults, saved=saved, remote_only=False,
                                      country="Ireland")
    assert (request.query, request.country, request.city, request.remote_only,
            request.english_only, request.seniority, request.limit, request.source_ids) == (
        "clinical", "IE", "", False, True, ("junior",), 4, ("lever:sample-board",))
    with pytest.raises(ValueError):
        service.resolve_request(country="Atlantis")


def test_r15_search_profile_uses_the_private_store_and_saved_selection(tmp_path):
    from jobsearch.config import SourceConfig, save_sources
    from jobsearch.saved import SavedSearches, save_saved_searches
    from services.profile_store import ProfileStore

    path = tmp_path / "profiles" / "sample" / "profile.yaml"
    path.parent.mkdir(parents=True)
    path.write_bytes((__import__("support").PROFILES / "synthetic_analyst.yaml").read_bytes())
    store = ProfileStore.at(tmp_path)
    chosen, other = lever_entry("chosen"), lever_entry("other")
    save_sources("sample", SourceConfig(sources=(chosen, other)), expected_revision=None, store=store)
    save_saved_searches("sample", SavedSearches(searches=[SavedSearch(
        id="pick", name="Pick", query="analyst", source_ids=("lever:chosen",))]),
        expected_revision=None, store=store)
    transport = transport_for({chosen: [lever_posting("1", "Data Analyst", description=EN)]},
                              robots=True)
    result = service.search_profile("sample", store=store, saved_search_id="pick",
                                    transport=transport, clock=FakeClock(), now=NOW)
    assert titles(result) == ["Data Analyst"]
    assert [status.source_id for status in result.boards] == ["lever:chosen"]
    assert any((tmp_path / "profiles" / "sample" / "feed_cache").iterdir())


def test_r1_unknown_source_ids_are_reported():
    with pytest.raises(ValueError, match="Unknown source IDs"):
        service.select_sources([lever_entry()], ["lever:missing"])
    disabled = parse_source_spec("lever", "off").model_copy(update={"enabled": False})
    assert service.select_sources([lever_entry(), disabled], None) == (lever_entry(),)
