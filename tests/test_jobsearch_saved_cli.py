"""R1, R15 and R21 CLI and saved-search regressions. All tests are offline (R25)."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from cli.main import main
from jobsearch.saved import SavedSearch, SavedSearches, load_saved_searches, save_saved_searches
from jobsearch.storage import RevisionConflict
from services.profile_store import ProfileStore

PROFILE_FIXTURE = Path(__file__).parent / "fixtures" / "profiles" / "synthetic_analyst.yaml"


@pytest.fixture
def job_store(tmp_path):
    for profile_id in ("sample", "other"):
        path = tmp_path / "profiles" / profile_id / "profile.yaml"
        path.parent.mkdir(parents=True)
        path.write_bytes(PROFILE_FIXTURE.read_bytes())
    return tmp_path


def run_cli(job_store, *args):
    return main(["--store", str(job_store), "--profile-id", "sample", "--json", "jobs", *args])


def test_r15_searches_round_trip_private_and_atomic(job_store):
    store = ProfileStore.at(job_store)
    empty = load_saved_searches("sample", store=store)
    search = SavedSearch(id="analytics", name="Analytics", query="title:analytics",
                         source_ids=("lever:sample-board",), filters={"country": "Germany"})
    config = SavedSearches(searches=[search])
    saved = save_saved_searches("sample", config, expected_revision=empty.revision, store=store)
    assert saved.backup_path is None
    assert load_saved_searches("sample", store=store) == saved
    assert saved.config.get("analytics").filters.country == "DE"
    assert not load_saved_searches("other", store=store).config.searches

    updated = save_saved_searches("sample", SavedSearches(), expected_revision=saved.revision, store=store)
    assert updated.backup_path and updated.backup_path.is_file()
    with pytest.raises(RevisionConflict):
        save_saved_searches("sample", config, expected_revision=saved.revision, store=store)
    assert not load_saved_searches("sample", store=store).config.searches


def test_r1_r21_source_commands_preview_then_import_and_remove(job_store, capsys):
    legacy = job_store / "board-list.txt"
    legacy.write_text("# synthetic\nats:greenhouse:sample-board:Example Company\npersonio:sample-team\n",
                      encoding="utf-8")
    assert run_cli(job_store, "sources", "import", str(legacy)) == 0
    assert json.loads(capsys.readouterr().out)["preview"] is True
    assert not (job_store / "profiles" / "sample" / "job_sources.yaml").exists()
    assert run_cli(job_store, "sources", "import", str(legacy), "--apply") == 0
    assert json.loads(capsys.readouterr().out)["preview"] is False
    assert run_cli(job_store, "sources", "validate") == 0
    output = json.loads(capsys.readouterr().out)
    assert {row["id"] for row in output["sources"]} == {"greenhouse:sample-board", "personio:sample-team"}

    assert run_cli(job_store, "sources", "add", "lever", "unsafe/path") != 0
    capsys.readouterr()
    assert run_cli(job_store, "sources", "remove", "greenhouse:sample-board") == 0
    assert [row["id"] for row in json.loads(capsys.readouterr().out)["sources"]] == ["personio:sample-team"]


def _fake_search(monkeypatch):
    fake = Mock(return_value=SimpleNamespace(as_dict=lambda: {}))
    monkeypatch.setattr("jobsearch.service.search", fake)
    return fake


def test_r15_r21_saved_search_cli_applies_defaults_and_explicit_overrides(job_store, capsys, monkeypatch):
    assert run_cli(job_store, "sources", "add", "lever", "sample-board") == 0
    assert run_cli(job_store, "saved", "add", "Analytics", "--id", "sample-search",
                   "--source", "lever:sample-board", "--keywords", "analytics",
                   "--country", "Germany", "--city", "Berlin", "--remote", "--limit", "3") == 0
    assert run_cli(job_store, "saved", "update", "sample-search", "--limit", "5") == 0
    capsys.readouterr()

    fake = _fake_search(monkeypatch)
    assert run_cli(job_store, "search", "--saved-search", "sample-search",
                   "--city", "", "--no-remote") == 0
    request = fake.call_args.args[0]
    assert [entry.source_id for entry in fake.call_args.kwargs["sources"]] == ["lever:sample-board"]
    assert fake.call_args.kwargs["cache"].directory.parent == job_store / "profiles" / "sample"
    assert (request.query, request.country, request.city, request.remote_only, request.limit,
            request.saved_search_id) == ("analytics", "DE", "", False, 5, "sample-search")

    assert run_cli(job_store, "sources", "remove", "lever:sample-board") == 0
    capsys.readouterr()
    assert run_cli(job_store, "saved", "list") == 0
    assert json.loads(capsys.readouterr().out)["searches"][0]["missing_source_ids"] == ["lever:sample-board"]
    assert run_cli(job_store, "search", "--saved-search", "sample-search") != 0
    assert run_cli(job_store, "search", "--saved-search", "sample-search",
                   "--ats", "greenhouse:replacement-board") == 0
    assert fake.call_count == 2
    assert run_cli(job_store, "saved", "update", "sample-search",
                   "--all-sources", "--country", "") == 0
    assert load_saved_searches("sample", store=job_store).config.get("sample-search").filters.country == ""
    assert run_cli(job_store, "search", "--limit", "0") != 0
    assert run_cli(job_store, "search", "--max-requests", "0") != 0
    assert fake.call_count == 2


def test_r15_r21_saved_filters_the_old_engine_refused_now_apply(job_store, capsys, monkeypatch):
    """english_only, uncertainty switches, show_ineligible and seniority (WP3)."""
    store = ProfileStore.at(job_store)
    search = SavedSearch(id="strict", name="Strict", query="title:analyst", filters={
        "english_only": True, "include_uncertain_locations": False,
        "include_uncertain_eligibility": False, "show_ineligible": True,
        "seniority": ["junior", "mid"]})
    save_saved_searches("sample", SavedSearches(searches=[search]), expected_revision=None, store=store)
    fake = _fake_search(monkeypatch)
    assert run_cli(job_store, "search", "--saved-search", "strict", "--seniority", "senior") == 0
    request = fake.call_args.args[0]
    assert (request.query, request.english_only, request.include_uncertain_locations,
            request.include_uncertain_eligibility, request.show_ineligible, request.seniority) == (
        "title:analyst", True, False, False, True, ("senior",))


def test_r21_profile_file_search_uses_local_yaml_without_store_state(job_store, monkeypatch):
    standalone = job_store / "standalone.yaml"
    standalone.write_bytes(PROFILE_FIXTURE.read_bytes())
    fake = _fake_search(monkeypatch)

    assert run_cli(job_store, "search", "--profile", str(standalone), "--ats", "lever:sample-board") == 0
    assert fake.call_args.kwargs["cache"] is None
    assert [entry.source_id for entry in fake.call_args.kwargs["sources"]] == ["lever:sample-board"]
    assert not (job_store / "profiles" / "sample" / "job_sources.yaml").exists()


def test_r1_empty_config_does_not_inject_sample_boards(job_store, monkeypatch):
    fake = _fake_search(monkeypatch)
    assert run_cli(job_store, "search") == 0
    assert fake.call_args.kwargs["sources"] == ()


def test_r13_r21_a_malformed_query_fails_before_any_fetch(job_store, capsys, monkeypatch):
    assert run_cli(job_store, "sources", "add", "lever", "sample-board") == 0
    capsys.readouterr()
    assert run_cli(job_store, "search", "--keywords", 'data "engineer') == 2
    assert "quote" in capsys.readouterr().err


@pytest.mark.parametrize("document", ["searches: []\n", "version: true\nsearches: []\n", "version: 1\n"])
def test_r15_saved_search_document_requires_exact_version_and_searches(job_store, document):
    path = job_store / "profiles" / "sample" / "saved_searches.yaml"
    path.write_text(document, encoding="utf-8")
    with pytest.raises(ValueError, match="integer version and a searches list"):
        load_saved_searches("sample", store=job_store)


def test_r1_one_override_cannot_import_multiple_boards(job_store, monkeypatch):
    fake = Mock()
    monkeypatch.setattr("services.job_search.search_jobs", fake)
    assert run_cli(job_store, "search", "--ats", "lever:board\npersonio:second-board") != 0
    fake.assert_not_called()


def test_r6_r21_cli_search_prints_results_funnel_and_board_states(job_store, capsys, monkeypatch):
    """End to end through the real service, with recorded payloads only (R25)."""
    from jobsearch_support import lever_entry, lever_posting, transport_for

    assert run_cli(job_store, "sources", "add", "lever", "sample-board") == 0
    assert run_cli(job_store, "sources", "add", "lever", "broken-board") == 0
    capsys.readouterr()
    transport = transport_for({
        lever_entry(): [lever_posting("1", "Data Analyst", description="Advanced SQL."),
                        lever_posting("2", "Office Manager", description="Office.")],
        lever_entry("broken-board"): "not json",
    }, robots=True)
    monkeypatch.setattr("jobsearch.fetch.CappedUrlLibTransport", lambda **_: transport)

    assert main(["--store", str(job_store), "--profile-id", "sample", "jobs", "search",
                 "--keywords", "analyst"]) == 0
    captured = capsys.readouterr()
    assert "1. Data Analyst" in captured.out and "Office Manager" not in captured.out
    assert "+ skills: Advanced SQL" in captured.out
    assert "Hidden: 1 query mismatch." in captured.out
    assert "lever:broken-board failed" in captured.err

    assert run_cli(job_store, "search", "--keywords", "analyst") == 0
    payload = json.loads(capsys.readouterr().out)
    assert [board["state"] for board in payload["boards"]] == ["cached", "failed"]
    assert payload["funnel"]["exclusions"]["query_mismatch"] == 1
    assert len(transport.calls) == 5  # two policy checks; the second run reused the cached good board


def test_r18_r21_cli_shortlist_save_dismiss_applied_list(job_store, capsys, monkeypatch):
    """`jobs shortlist` uses the same state as the web UI; dismissed postings leave `jobs search`."""
    from jobsearch_support import lever_entry, lever_posting, transport_for

    assert run_cli(job_store, "sources", "add", "lever", "sample-board") == 0
    transport = transport_for({lever_entry(): [lever_posting("1", "Data Analyst", description="SQL."),
                                               lever_posting("2", "Data Engineer", description="SQL.")]},
                              robots=True)
    monkeypatch.setattr("jobsearch.fetch.CappedUrlLibTransport", lambda **_: transport)
    capsys.readouterr()
    assert main(["--store", str(job_store), "--profile-id", "sample", "jobs", "search"]) == 0
    assert "key: lever:sample-board:2" in capsys.readouterr().out

    assert run_cli(job_store, "shortlist", "save", "lever:sample-board:1") == 0
    assert json.loads(capsys.readouterr().out)["entry"]["posting"]["title"] == "Data Analyst"
    assert run_cli(job_store, "shortlist", "applied", "lever:sample-board:1", "--application-id", "acme_2026") == 0
    assert run_cli(job_store, "shortlist", "dismiss", "lever:sample-board:2") == 0
    capsys.readouterr()

    assert run_cli(job_store, "shortlist", "list") == 0
    listed = json.loads(capsys.readouterr().out)
    assert {row["key"]: row["status"] for row in listed["entries"]} == {
        "lever:sample-board:1": "applied", "lever:sample-board:2": "dismissed"}
    assert listed["counts"]["applied"] == 1

    assert run_cli(job_store, "search") == 0
    payload = json.loads(capsys.readouterr().out)
    assert [row["job"]["source_id"] for row in payload["results"]] == ["1"]
    assert payload["funnel"]["exclusions"]["dismissed"] == 1
    assert payload["results"][0]["mark"]["status"] == "applied"

    assert run_cli(job_store, "shortlist", "remove", "lever:sample-board:2") == 0
    assert run_cli(job_store, "shortlist", "save", "lever:nowhere:9") != 0
    capsys.readouterr()
    assert run_cli(job_store, "shortlist", "list", "--status", "dismissed") == 0
    assert json.loads(capsys.readouterr().out)["entries"] == []
