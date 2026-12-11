"""WP7a: the Jobs routes on the shared engine (R1, R7, R15, R22, ADR 0033 §10).

Synthetic profiles and boards only. Every request goes through
``services.job_http.RecordingTransport`` (R25), so a test that reached for the network
would fail loudly. No paid call is possible: search never builds a provider.
"""
from __future__ import annotations

import threading

import pytest

from api_v2 import routes_jobs
from api_v2 import runs as api_runs
from jobsearch.config import SourceConfig, load_sources, parse_source_spec, save_sources
from jobsearch.fetch import FakeClock, FetchPolicy
from jobsearch_support import (
    greenhouse_entry,
    greenhouse_posting,
    lever_entry,
    lever_posting,
    transport_for,
)
from test_api_v2 import OTHER, PROFILE, WRITE, client, fresh_runs, parse_sse, store  # noqa: F401  (fixtures)

EN = ("We are looking for a colleague to join our analytics team. You will build dbt models and "
      "SQL pipelines with the product team and you have experience with the tools we use.")
P = f"/api/v2/profiles/{PROFILE}"


def _boards():
    lever = lever_entry("nordwind-test", company="Nordwind Test")
    greenhouse = greenhouse_entry("contoso-test")
    ashby = parse_source_spec("ashby", "held-test")
    workday = parse_source_spec("workday_link", "acme", company="Acme Test",
                                careers_url="https://acme.example.com/careers")
    return lever, greenhouse, ashby, workday


def _payloads():
    lever, greenhouse, _, _ = _boards()
    return {
        lever: [lever_posting(str(n), f"Analytics Engineer {n}", description=EN) for n in range(1, 13)]
        + [lever_posting("99", "Office Manager", description=EN)],
        greenhouse: {"jobs": [greenhouse_posting(7, "Data Analyst", content=EN)]},
    }


@pytest.fixture
def boards(store, monkeypatch):
    """The analyst's job_sources.yaml, and a recorded transport for every listing and robots file."""
    from services.profile_store import ProfileStore

    save_sources(PROFILE, SourceConfig(sources=_boards()), expected_revision=None, store=ProfileStore.at(store))
    transport = transport_for(_payloads(), robots=True)
    monkeypatch.setattr(routes_jobs, "SEARCH_RUNTIME", {"transport": transport, "clock": FakeClock()})
    monkeypatch.setattr(api_runs, "search_registry", api_runs.RunRegistry())
    return transport


@pytest.fixture(autouse=True)
def fresh_search_runs(monkeypatch):
    monkeypatch.setattr(api_runs, "search_registry", api_runs.RunRegistry())


def _search(client, body=None, profile=PROFILE):
    started = client.post(f"/api/v2/profiles/{profile}/jobs/searches", json=body or {}, headers=WRITE)
    assert started.status_code == 202, started.text
    data = started.json()
    events = parse_sse(client.get(data["events_url"]).text)
    return data, events


# --- defaults and vocabulary --------------------------------------------------------------------

def test_defaults_resolve_the_profile_and_carry_every_label(client, boards):
    data = client.get(f"{P}/jobs/defaults").json()
    assert data["values"]["limit"] >= 1 and data["values"]["include_uncertain_locations"] is True
    assert data["configured_boards"] == 4 and data["enabled_boards"] == 4
    states = {row["state"]: row for row in data["vocabulary"]["board_states"]}
    assert states["policy_blocked"]["group"] == "held" and states["cached"]["group"] == "cached"
    assert {row["reason"] for row in data["vocabulary"]["exclusions"]} >= {"query_mismatch", "ineligible_hidden"}
    assert [row["value"] for row in data["vocabulary"]["seniority"]][:2] == ["intern", "werkstudent"]


def test_unknown_or_malformed_profiles_are_refused(client):
    assert client.get("/api/v2/profiles/nobody/jobs/defaults").status_code == 404
    assert client.get("/api/v2/profiles/nobody/jobs/sources").status_code == 404
    assert client.post("/api/v2/profiles/..%2Fx/jobs/searches", json={}, headers=WRITE).status_code == 404


# --- search runs (R7, R6, R5) ---------------------------------------------------------------------

def test_r7_a_search_streams_each_board_then_pages_the_snapshot(client, boards):
    data, events = _search(client, {"query": "title:analytics OR title:analyst", "limit": 5})
    kinds = [event["event"] for event in events]
    assert kinds[0] == "start" and kinds[-1] == "done" and kinds.count("board") == 4
    assert events[0]["data"]["data"]["total"] == 4
    last_board = [e for e in events if e["event"] == "board"][-1]["data"]["data"]
    assert last_board["done"] == 4 and last_board["total"] == 4
    assert events[-1]["data"]["data"]["state"] == "partial"  # Ashby is held by policy

    page = client.get(data["results_url"]).json()
    states = {board["source_id"]: board["state"] for board in page["boards"]}
    assert states == {"lever:nordwind-test": "ok", "greenhouse:contoso-test": "ok",
                      "ashby:held-test": "policy_blocked", "workday_link:acme": "link_only"}
    held = next(board for board in page["boards"] if board["state"] == "policy_blocked")
    assert held["group"] == "held" and held["state_label"] and held["message"]
    assert page["link_cards"] == [{"source_id": "workday_link:acme", "label": "Acme Test",
                                   "url": "https://acme.example.com/careers"}]
    funnel = page["funnel"]
    assert funnel["deduplicated"] == funnel["ranked"] + funnel["hidden"]
    assert {row["reason"]: row["count"] for row in funnel["exclusions"]}["query_mismatch"] == 1
    assert all(row["label"] for row in funnel["exclusions"])
    assert page["page"] == {"first": 1, "last": 5, "total": 13, "size": 5}
    first = page["results"][0]
    assert first["eligibility_label"] and first["source_label"] and first["family_name"]
    assert first["handoff"]["provenance"]["source"] == first["source"] and first["has_description"]

    calls = len(boards.calls)
    second = client.get(data["results_url"], params={"cursor": page["next_cursor"]}).json()
    assert second["page"]["first"] == 6 and len(boards.calls) == calls  # R5: paging reads no board
    keys = {r["key"] for r in page["results"]} | {r["key"] for r in second["results"]}
    assert len(keys) == 10
    status = client.get(f"{P}/jobs/searches/{data['run_id']}").json()
    assert status["state"] == "finished" and status["outcome"]["state"] == "partial"


def test_r7_reattach_replays_missed_events(client, boards):
    data, events = _search(client)
    replay = parse_sse(client.get(data["events_url"], headers={"Last-Event-ID": "2"}).text)
    assert [e["id"] for e in replay] == [e["id"] for e in events if e["id"] > 2]
    assert client.get(data["events_url"] + f"?after={events[-1]['id']}").status_code == 204


def test_r13_a_malformed_query_fails_before_any_request(client, boards):
    bad = client.post(f"{P}/jobs/searches", json={"query": '"open phrase'}, headers=WRITE)
    assert bad.status_code == 400 and bad.json()["detail"]["code"] == "invalid_query"
    country = client.post(f"{P}/jobs/searches", json={"country": "Atlantis"}, headers=WRITE)
    assert country.status_code == 400
    assert country.json()["detail"]["problems"] == [{"path": "country", "message": country.json()["detail"]["message"]}]
    assert boards.calls == []
    assert client.post(f"{P}/jobs/searches", json={"limit": 0}, headers=WRITE).status_code == 422
    assert client.post(f"{P}/jobs/searches", json={"unexpected": 1}, headers=WRITE).status_code == 422


def test_searches_need_the_client_header_and_stay_with_their_profile(client, boards):
    assert client.post(f"{P}/jobs/searches", json={}).status_code == 403
    data, _ = _search(client)
    for suffix in ("", "/events", "/results"):
        assert client.get(f"/api/v2/profiles/{OTHER}/jobs/searches/{data['run_id']}{suffix}").status_code == 404
    assert client.post(f"/api/v2/profiles/{OTHER}/jobs/searches/{data['run_id']}/cancel",
                       headers=WRITE).status_code == 404


def test_r1_a_profile_with_no_boards_searches_nothing(client, store, monkeypatch):
    transport = transport_for({})
    monkeypatch.setattr(routes_jobs, "SEARCH_RUNTIME", {"transport": transport, "clock": FakeClock()})
    data, events = _search(client, profile=OTHER)
    assert events[0]["data"]["data"]["total"] == 0 and events[-1]["event"] == "done"
    page = client.get(data["results_url"]).json()
    assert page["boards"] == [] and page["results"] == [] and transport.calls == []


class _GatedTransport:
    """Holds every request until the test opens the gate."""

    def __init__(self, inner):
        self.inner, self.gate, self.reached = inner, threading.Event(), threading.Event()

    def get(self, url, headers=None):
        self.reached.set()
        self.gate.wait(5)
        return self.inner.get(url, headers)


def test_r7_cancel_stops_the_search_and_marks_it_cancelled(client, boards, monkeypatch):
    gated = _GatedTransport(boards)
    monkeypatch.setattr(routes_jobs, "SEARCH_RUNTIME", {
        "transport": gated, "clock": FakeClock(), "policy": FetchPolicy(max_in_flight=1)})
    started = client.post(f"{P}/jobs/searches", json={}, headers=WRITE).json()
    assert gated.reached.wait(5)
    busy = client.post(f"{P}/jobs/searches", json={}, headers=WRITE)
    assert busy.status_code == 409 and busy.json()["detail"]["code"] == "search_active"
    cancelled = client.post(started["cancel_url"], headers=WRITE).json()
    assert cancelled["cancel_requested"] is True
    gated.gate.set()
    events = parse_sse(client.get(started["events_url"]).text)
    assert events[-1]["event"] == "cancelled"
    page = client.get(started["results_url"]).json()
    assert page["cancelled"] is True
    assert "cancelled" in {board["state"] for board in page["boards"]}


# --- sources (R1) ---------------------------------------------------------------------------------

def test_r1_sources_list_every_family_with_its_policy_status(client, boards):
    data = client.get(f"{P}/jobs/sources").json()
    assert [row["source_id"] for row in data["sources"]] == [
        "lever:nordwind-test", "greenhouse:contoso-test", "ashby:held-test", "workday_link:acme"]
    ashby = next(row for row in data["sources"] if row["family"] == "ashby")
    assert ashby["available"] is False and ashby["reason"]
    families = {row["family"]: row for row in data["families"]}
    assert families["lever"]["addable"] and families["lever"]["identifier"]["field"] == "token"
    for held in ("ashby", "smartrecruiters", "adzuna", "workday_cxs", "jooble"):
        assert families[held]["addable"] is False and families[held]["reason"], held
    assert families["workday_link"]["addable"] and families["workday_link"]["needs_careers_url"]


def test_r1_add_validates_inline_and_writes_with_a_backup(client, boards, store):
    current = client.get(f"{P}/jobs/sources").json()
    bad = client.post(f"{P}/jobs/sources", headers=WRITE, json={
        "source": {"family": "personio", "identifier": "evil.test/x#"}, "expected_revision": current["revision"]})
    assert bad.status_code == 422
    assert bad.json()["detail"]["code"] == "source_invalid"
    assert bad.json()["detail"]["problems"][0]["path"] == "identifier"
    missing = client.post(f"{P}/jobs/sources/validate", headers=WRITE, json={"family": "lever"}).json()
    assert missing["valid"] is False and missing["problems"][0]["path"] == "identifier"
    ok = client.post(f"{P}/jobs/sources/validate", headers=WRITE,
                     json={"family": "personio", "identifier": "Sample-Team"}).json()
    assert ok["valid"] and ok["source"]["source_id"] == "personio:sample-team"

    added = client.post(f"{P}/jobs/sources", headers=WRITE, json={
        "source": {"family": "personio", "identifier": "sample-team", "company": "Sample GmbH"},
        "expected_revision": current["revision"]})
    assert added.status_code == 200, added.text
    assert added.json()["sources"][-1]["source_id"] == "personio:sample-team"
    folder = store / "profiles" / PROFILE
    assert list(folder.glob("job_sources.yaml.*.bak"))

    again = client.post(f"{P}/jobs/sources", headers=WRITE, json={
        "source": {"family": "personio", "identifier": "sample-team"}, "expected_revision": added.json()["revision"]})
    assert again.status_code == 422 and "already" in again.json()["detail"]["message"]
    stale = client.post(f"{P}/jobs/sources", headers=WRITE, json={
        "source": {"family": "greenhouse", "identifier": "other"}, "expected_revision": current["revision"]})
    assert stale.status_code == 409 and stale.json()["detail"]["code"] == "stale_sources"
    assert client.post(f"{P}/jobs/sources", json={"source": {"family": "lever", "identifier": "x"},
                                                  "expected_revision": None}).status_code == 403


def test_r1_toggle_and_remove(client, boards, store):
    from services.profile_store import ProfileStore

    revision = client.get(f"{P}/jobs/sources").json()["revision"]
    off = client.patch(f"{P}/jobs/sources/lever:nordwind-test", headers=WRITE,
                       json={"enabled": False, "expected_revision": revision}).json()
    assert off["enabled_count"] == 3
    assert not next(e for e in load_sources(PROFILE, store=ProfileStore.at(store)).config.sources
                    if e.source_id == "lever:nordwind-test").enabled
    gone = client.delete(f"{P}/jobs/sources/greenhouse:contoso-test", headers=WRITE,
                         params={"expected_revision": off["revision"]})
    assert gone.status_code == 200
    assert "greenhouse:contoso-test" not in [row["source_id"] for row in gone.json()["sources"]]
    unknown = client.delete(f"{P}/jobs/sources/greenhouse:nope", headers=WRITE,
                            params={"expected_revision": gone.json()["revision"]})
    assert unknown.status_code == 422
    assert client.delete(f"{P}/jobs/sources/..%2F..", headers=WRITE).status_code == 404


def test_r1_import_previews_per_line_and_refuses_bad_lists(client, store):
    text = "# comment\nats:lever:alpha-test:Alpha\npersonio:beta-test\nsoftgarden:bad tenant\nats:lever:alpha-test\n"
    preview = client.post(f"{P}/jobs/sources/import/preview", headers=WRITE, json={"text": text}).json()
    assert [row["source_id"] for row in preview["added"]] == ["lever:alpha-test", "personio:beta-test"]
    assert [(issue["line"], issue["code"]) for issue in preview["issues"]] == [(4, "invalid"), (5, "duplicate")]
    assert preview["valid"] is False
    refused = client.post(f"{P}/jobs/sources/import", headers=WRITE, json={"text": text, "expected_revision": None})
    assert refused.status_code == 422 and refused.json()["detail"]["problems"][0]["path"] == "line 4"
    done = client.post(f"{P}/jobs/sources/import", headers=WRITE,
                       json={"text": "ats:lever:alpha-test:Alpha\npersonio:beta-test\n", "expected_revision": None})
    assert done.status_code == 200, done.text
    assert done.json()["enabled_count"] == 2


# --- saved searches (R15) -------------------------------------------------------------------------

def test_r15_saved_searches_save_run_and_delete(client, boards):
    empty = client.get(f"{P}/jobs/saved-searches").json()
    assert empty == {"revision": None, "searches": []}
    saved = client.post(f"{P}/jobs/saved-searches", headers=WRITE, json={
        "name": "Analytics in Germany", "query": "analytics", "country": "Germany", "seniority": ["junior"],
        "source_ids": ["lever:nordwind-test"], "expected_revision": None}).json()
    search = saved["searches"][0]
    assert search["id"] == "analytics-in-germany" and search["filters"]["country"] == "DE"
    assert search["missing_source_ids"] == []
    duplicate = client.post(f"{P}/jobs/saved-searches", headers=WRITE, json={
        "name": "analytics in germany", "expected_revision": saved["revision"]})
    assert duplicate.status_code == 422 and duplicate.json()["detail"]["problems"][0]["path"] == "name"

    data, events = _search(client, {"saved_search_id": search["id"]})
    assert data["values"]["query"] == "analytics" and data["values"]["source_ids"] == ["lever:nordwind-test"]
    assert events[0]["data"]["data"]["total"] == 1

    deleted = client.delete(f"{P}/jobs/saved-searches/{search['id']}", headers=WRITE,
                            params={"expected_revision": saved["revision"]}).json()
    assert deleted["searches"] == []
    assert client.delete(f"{P}/jobs/saved-searches/Bad_Id", headers=WRITE).status_code == 400


def test_board_messages_read_as_sentences():
    from jobsearch import present
    from jobsearch.contract import BoardState, BoardStatus

    status = BoardStatus(source_id="personio:x", family="personio", label="X", state=BoardState.FAILED,
                         message="the provider is unavailable (HTTP 503)")
    assert present.present_board(status)["message"] == "The provider is unavailable (HTTP 503)"


# --- review fixes (WP7a) --------------------------------------------------------------------------

def test_r6_a_cursor_from_another_run_or_malformed_is_refused(client, boards):
    first, _ = _search(client, {"limit": 3})
    cursor = client.get(first["results_url"]).json()["next_cursor"]
    other, _ = _search(client, {"limit": 3, "query": "analytics"})
    for bad in (cursor, "garbage"):
        refused = client.get(other["results_url"], params={"cursor": bad})
        assert refused.status_code == 400 and refused.json()["detail"]["code"] == "invalid_cursor"


def test_r7_results_wait_for_the_run_and_refuse_while_it_runs(client, boards, monkeypatch):
    gated = _GatedTransport(boards)
    monkeypatch.setattr(routes_jobs, "SEARCH_RUNTIME", {
        "transport": gated, "clock": FakeClock(), "policy": FetchPolicy(max_in_flight=1)})
    monkeypatch.setattr(routes_jobs, "FINISH_WAIT_SECONDS", 0.05)
    started = client.post(f"{P}/jobs/searches", json={}, headers=WRITE).json()
    assert gated.reached.wait(5)
    running = client.get(started["results_url"])
    assert running.status_code == 409 and running.json()["detail"]["code"] == "search_running"
    gated.gate.set()
    parse_sse(client.get(started["events_url"]).text)
    assert client.get(started["results_url"]).status_code == 200


def test_r7_a_failed_run_has_no_results(client, boards, monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("synthetic engine failure")

    monkeypatch.setattr(routes_jobs.service, "run_prepared", boom)
    data, events = _search(client)
    assert events[-1]["event"] == "failed"
    assert "synthetic" not in events[-1]["data"]["data"]["error"]
    failed = client.get(data["results_url"])
    assert failed.status_code == 409 and failed.json()["detail"]["code"] == "search_failed"


def test_r7_a_cancel_after_the_last_board_leaves_the_run_complete(client, boards, monkeypatch):
    real = routes_jobs.service.run_prepared

    def finish_then_cancel(prepared, *, cancel, **kwargs):
        result = real(prepared, cancel=threading.Event(), **kwargs)
        cancel.set()  # the cancel lands after every board finished
        return result

    monkeypatch.setattr(routes_jobs.service, "run_prepared", finish_then_cancel)
    data, events = _search(client)
    assert events[-1]["event"] == "done" and events[-1]["data"]["data"]["state"] == "partial"
    assert client.get(data["results_url"]).json()["cancelled"] is False


def test_r7_the_search_registry_releases_old_snapshots():
    clock = [0.0]
    registry = api_runs.RunRegistry(per_profile=2, ttl_seconds=60, clock=lambda: clock[0])

    def finish(profile):
        run = registry.start(profile, lambda **_: {"ok": True, "payload": object()}, summarize=dict)
        assert run.done.wait(5)
        clock[0] += 1
        return run

    first, second, third = finish("a"), finish("a"), finish("a")
    other = finish("b")
    assert first.payload is None and registry.get("a", first.run_id) is None
    assert second.payload is not None and third.payload is not None
    assert registry.get("b", other.run_id) is other
    clock[0] += 61
    assert registry.get("a", third.run_id) is None and third.payload is None and len(registry) == 0
    fresh = api_runs.new_search_registry()
    assert fresh.per_profile == api_runs.SEARCH_RUNS_PER_PROFILE and fresh.ttl_seconds


def test_r1_stale_or_missing_revisions_are_refused(client, boards):
    current = client.get(f"{P}/jobs/sources").json()["revision"]
    changed = client.patch(f"{P}/jobs/sources/lever:nordwind-test", headers=WRITE,
                           json={"enabled": False, "expected_revision": current}).json()["revision"]
    stale = [
        client.patch(f"{P}/jobs/sources/lever:nordwind-test", headers=WRITE,
                     json={"enabled": True, "expected_revision": current}),
        client.delete(f"{P}/jobs/sources/lever:nordwind-test", headers=WRITE, params={"expected_revision": current}),
        client.delete(f"{P}/jobs/sources/lever:nordwind-test", headers=WRITE),
        client.post(f"{P}/jobs/sources/import", headers=WRITE,
                    json={"text": "personio:new-test\n", "expected_revision": current}),
    ]
    for response in stale:
        assert response.status_code == 409 and response.json()["detail"]["code"] == "stale_sources", response.text
    assert client.get(f"{P}/jobs/sources").json()["revision"] == changed


def test_r1_backups_are_capped(client, boards, store):
    from jobsearch import storage

    revision = client.get(f"{P}/jobs/sources").json()["revision"]
    for n in range(storage.MAX_BACKUPS + 4):
        revision = client.patch(f"{P}/jobs/sources/lever:nordwind-test", headers=WRITE,
                                json={"enabled": n % 2 == 1, "expected_revision": revision}).json()["revision"]
    backups = sorted((store / "profiles" / PROFILE).glob("job_sources.yaml.*.bak"))
    assert len(backups) == storage.MAX_BACKUPS


def test_r1_only_a_duplicate_is_reported_as_one(monkeypatch, store):
    from services.profile_store import ProfileStore
    from jobsearch import manage

    def refuse(**kwargs):
        SourceConfig.model_validate({"version": 1, "sources": [{"family": "lever", "token": "x", "bogus": 1}]})

    monkeypatch.setattr(manage, "SourceConfig", refuse)
    with pytest.raises(manage.SourceEditError) as caught:
        manage.add_source(PROFILE, {"family": "lever", "identifier": "fresh-test"}, expected_revision=None,
                          store=ProfileStore.at(store))
    assert "already" not in str(caught.value) and "cannot be saved" in str(caught.value)


def test_validation_errors_never_echo_their_input():
    from pydantic import BaseModel
    from api_v2.errors import to_http

    class Model(BaseModel):
        number: int

    try:
        Model(number="secret-looking-value")
    except Exception as error:  # noqa: BLE001
        http = to_http(error)
    assert http.status_code == 400 and "secret-looking-value" not in str(http.detail)


# --- WP5: shortlist, dismissed postings and new since the last run (R17, R18, R30) -------------

def _results(client, data):
    page = client.get(data["results_url"])
    assert page.status_code == 200, page.text
    return page.json()


def test_r18_shortlist_save_dismiss_hide_show_and_undo(client, boards):
    data, _ = _search(client, {"query": "analytics", "limit": 50})
    page = _results(client, data)
    first = page["results"][0]
    assert first["mark"]["status"] is None and first["mark"]["freshness"]["label"]
    assert page["funnel"]["new"] == 0

    saved = client.post(f"{P}/jobs/shortlist", headers=WRITE, json={
        "key": first["key"], "status": "saved", "run_id": data["run_id"], "aliases": first["aliases"]})
    assert saved.status_code == 200, saved.text
    assert saved.json()["counts"] == {"saved": 1, "applied": 0, "dismissed": 0}
    listed = client.get(f"{P}/jobs/shortlist").json()
    assert [row["key"] for row in listed["entries"]] == [first["key"]]
    assert listed["entries"][0]["posting"]["title"] == first["job"]["title"]
    assert listed["entries"][0]["status_label"] == "Saved"

    dismissed = client.post(f"{P}/jobs/shortlist", headers=WRITE,
                            json={"key": first["key"], "status": "dismissed"}).json()
    assert dismissed["previous"]["status"] == "saved"
    again = _results(client, _search(client, {"query": "analytics", "limit": 50})[0])
    assert first["key"] not in [row["key"] for row in again["results"]]
    reasons = {row["reason"]: row["count"] for row in again["funnel"]["exclusions"]}
    assert reasons["dismissed"] == 1
    shown = _results(client, _search(client, {"query": "analytics", "limit": 50, "show_dismissed": True})[0])
    marks = {row["key"]: row["mark"]["status"] for row in shown["results"]}
    assert marks[first["key"]] == "dismissed"

    undone = client.post(f"{P}/jobs/shortlist/restore", headers=WRITE,
                         json={"key": dismissed["key"], "entry": dismissed["previous"]})
    assert undone.status_code == 200 and undone.json()["entry"]["status"] == "saved"
    assert client.get(f"{P}/jobs/shortlist", params={"status": "dismissed"}).json()["entries"] == []


def test_r18_shortlist_refusals(client, boards):
    unknown = client.post(f"{P}/jobs/shortlist", headers=WRITE, json={"key": "lever:x:1", "status": "saved"})
    assert unknown.status_code == 404 and unknown.json()["detail"]["code"] == "unknown_posting"
    assert client.post(f"{P}/jobs/shortlist", json={"key": "lever:x:1", "status": "saved"}).status_code == 403
    bad = client.post(f"{P}/jobs/shortlist", headers=WRITE, json={"key": "lever:x:1", "status": "archived"})
    assert bad.status_code in (400, 422)
    data, _ = _search(client, {"limit": 5})
    key = _results(client, data)["results"][0]["key"]
    wrong = client.post(f"{P}/jobs/shortlist", headers=WRITE, json={
        "key": key, "status": "saved", "run_id": data["run_id"], "application_id": "x"})
    assert wrong.status_code == 422 and wrong.json()["detail"]["code"] == "shortlist_invalid"
    other = client.get(f"/api/v2/profiles/{OTHER}/jobs/shortlist")
    assert other.status_code == 200 and other.json()["entries"] == []


def test_r30_saved_searches_show_their_last_run(client, boards):
    saved = client.post(f"{P}/jobs/saved-searches", headers=WRITE, json={
        "name": "Analytics", "query": "analytics", "expected_revision": None}).json()
    assert saved["searches"][0]["last_run"] is None
    _search(client, {"saved_search_id": "analytics"})
    listed = client.get(f"{P}/jobs/saved-searches").json()["searches"][0]
    assert listed["last_run"]["new"] == 0 and listed["last_run"]["ranked"] > 0
    assert listed["last_run"]["last_run_at"]
