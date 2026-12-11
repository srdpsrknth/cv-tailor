"""Sweep and expiry, the shortlist and "new since your last run" (R17, R18, R30; D9).

Every board and posting is synthetic and nothing reaches the network.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from jobsearch import service, state
from jobsearch.contract import BoardState, BoardStatus
from jobsearch.fetch import FakeClock
from jobsearch.orchestrate import BoardOutcome
from jobsearch_support import lever_entry, lever_posting, transport_for
from models.job import Job
from support import PROFILES, load_profile

T0 = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)
EN = ("We are looking for a colleague to join our team. You will work with the product "
      "team and you have experience with the tools we use.")


def day(n: float) -> datetime:
    return T0 + timedelta(days=n)


def job(board: str, posting_id: str, title: str = "Data Analyst") -> Job:
    return Job(source=board, source_id=posting_id, url=f"https://jobs.example.test/{posting_id}",
               title=title, description=EN)


def outcome(board: str, ids, *, state_=BoardState.OK, complete=True, requests=1, entry=None):
    jobs = tuple(job(board, posting_id) for posting_id in ids)
    status = BoardStatus(source_id=board, family=board.split(":")[0], label=board, state=state_,
                         jobs=len(jobs), requests=requests, complete=complete)
    return BoardOutcome(entry, status, jobs)


def snapshot(at, *outcomes):
    return service.SearchSnapshot.of(outcomes, at)


def keys(*pairs):
    return {f"{board}:{posting}" for board, posting in pairs}


# --- R17 / D9: sweep and expiry -------------------------------------------------------------


def test_d9_expiry_needs_two_complete_absences_and_a_return_revives():
    sweep = state.SweepState()
    sweep.record_snapshot(snapshot(day(0), outcome("lever:a", ["1", "2"])))
    sweep.record_snapshot(snapshot(day(1), outcome("lever:a", ["1"])))
    assert sweep.freshness("lever:a:2").state == "missing"
    assert sweep.freshness("lever:a:1").state == "live"
    sweep.record_snapshot(snapshot(day(2), outcome("lever:a", ["1"])))
    gone = sweep.freshness("lever:a:2")
    assert gone.state == "expired" and gone.expired_at == day(2) and gone.last_seen == day(0)
    sweep.record_snapshot(snapshot(day(3), outcome("lever:a", ["1", "2"])))
    back = sweep.freshness("lever:a:2")
    assert back.state == "live" and back.absences == 0 and back.expired_at is None
    assert back.first_seen == day(0)


@pytest.mark.parametrize("board_state, complete", [
    (BoardState.FAILED, False), (BoardState.TIMEOUT, False), (BoardState.RATE_LIMITED, False),
    (BoardState.PARTIAL, False), (BoardState.CACHED, False), (BoardState.BUDGET_SKIPPED, False),
    (BoardState.CANCELLED, False), (BoardState.POLICY_BLOCKED, False),
])
def test_d9_a_failed_partial_or_cached_board_never_expires_postings(board_state, complete):
    sweep = state.SweepState()
    sweep.record_snapshot(snapshot(day(0), outcome("lever:a", ["1", "2"])))
    for n in (1, 2, 3):
        sweep.record_snapshot(snapshot(day(n), outcome("lever:a", [], state_=board_state,
                                                       complete=complete, requests=1)))
    assert sweep.freshness("lever:a:1").absences == 0
    assert sweep.freshness("lever:a:2").state != "expired"


def test_d9_consulted_is_per_board_not_per_family():
    sweep = state.SweepState()
    sweep.record_snapshot(snapshot(day(0), outcome("lever:a", ["1"]), outcome("lever:b", ["9"])))
    # Later searches read only board a (the user narrowed the board selection).
    for n in (1, 2, 3):
        sweep.record_snapshot(snapshot(day(n), outcome("lever:a", ["1"])))
    assert sweep.freshness("lever:b:9").absences == 0
    assert sweep.freshness("lever:b:9").state == "live"


def test_d9_an_aggregator_window_never_drives_expiry():
    sweep = state.SweepState()
    sweep.record_snapshot(snapshot(day(0), outcome("arbeitnow", ["x", "y"], state_=BoardState.PARTIAL,
                                                   complete=False)))
    for n in (1, 2, 3):
        sweep.record_snapshot(snapshot(day(n), outcome("arbeitnow", ["x"], state_=BoardState.PARTIAL,
                                                       complete=False)))
    assert sweep.freshness("arbeitnow:y").state == "unknown"
    assert sweep.freshness("arbeitnow:y").absences == 0


def test_d9_a_cancelled_run_never_updates_expiry():
    sweep = state.SweepState()
    sweep.record_snapshot(snapshot(day(0), outcome("lever:a", ["1", "2"])))
    for n in (1, 2):
        sweep.record_snapshot(snapshot(day(n), outcome("lever:a", ["1"])), cancelled=True)
    assert sweep.freshness("lever:a:2").absences == 0


def test_d9_recording_the_same_snapshot_twice_counts_once():
    sweep = state.SweepState()
    sweep.record_snapshot(snapshot(day(0), outcome("lever:a", ["1", "2"])))
    later = snapshot(day(1), outcome("lever:a", ["1"]))
    sweep.record_snapshot(later)
    sweep.record_snapshot(later)
    assert sweep.freshness("lever:a:2").absences == 1


def test_d9_the_seen_set_does_not_depend_on_the_query(tmp_path):
    """A filtered run records every posting the board returned, before the query."""
    store = _store(tmp_path)
    entry = lever_entry("a")
    payload = {entry: [lever_posting("1", "Data Analyst", description=EN),
                       lever_posting("2", "Staff Nurse", description=EN)]}
    for n in (0, 1, 2):
        result = _search(store, [entry], payload, at=day(n), query="analyst")
        assert [item.job.title for item in result.items] == ["Data Analyst"]
    sweep = state.load_sweep("sample", store=store)
    assert set(sweep.postings) == keys(("lever:a", "1"), ("lever:a", "2"))
    assert sweep.freshness("lever:a:2").state == "live"


def test_d9_old_records_are_pruned_and_the_file_is_capped(tmp_path, monkeypatch):
    sweep = state.SweepState()
    sweep.record_snapshot(snapshot(day(0), outcome("lever:a", ["old"]), outcome("lever:b", ["x"])))
    sweep.record_snapshot(snapshot(day(80), outcome("lever:a", ["new"], complete=False,
                                                    state_=BoardState.PARTIAL)))
    sweep.prune(day(91))
    assert set(sweep.postings) == {"lever:a:new"}
    assert "lever:b" not in sweep.boards and "lever:a" in sweep.boards

    monkeypatch.setattr(state, "MAX_POSTINGS", 3)
    sweep = state.SweepState()
    for n in range(5):
        sweep.record_snapshot(snapshot(day(n), outcome("lever:a", [str(n)], complete=False,
                                                       state_=BoardState.PARTIAL)))
    sweep.prune(day(5))
    assert set(sweep.postings) == {"lever:a:2", "lever:a:3", "lever:a:4"}


def test_r17_an_unreadable_sweep_file_is_set_aside_and_rebuilt(tmp_path):
    store = _store(tmp_path)
    path = state.state_path("sample", store=store)
    path.write_text("{not json", encoding="utf-8")
    entry = lever_entry("a")
    _search(store, [entry], {entry: [lever_posting("1", "Data Analyst", description=EN)]}, at=day(0))
    assert "lever:a:1" in state.load_sweep("sample", store=store).postings
    assert list(path.parent.glob("job_state.json.unreadable-*"))


# --- R30: new since the last run ------------------------------------------------------------


def test_r30_new_postings_are_counted_and_marked_per_saved_search(tmp_path):
    store = _store(tmp_path)
    entry = lever_entry("a")
    one = {entry: [lever_posting("1", "Data Analyst", description=EN)]}
    two = {entry: [lever_posting("1", "Data Analyst", description=EN),
                   lever_posting("2", "Senior Data Analyst", description=EN)]}

    first = _search(store, [entry], one, at=day(0))
    assert first.funnel.new == 0  # nothing to compare with yet
    second = _search(store, [entry], two, at=day(1))
    assert second.funnel.new == 1
    marks = {item.job.source_id: item.mark.new for item in second.items}
    assert marks == {"1": False, "2": True}
    assert state.load_sweep("sample", store=store).run("")["new"] == 1

    # A rerun served entirely from the feed cache is not a new run: the marks stay.
    cached = _search(store, [entry], two, at=day(1.01), cached=True)
    assert cached.funnel.new == 1
    # The next real run moves the baseline on.
    third = _search(store, [entry], two, at=day(2))
    assert third.funnel.new == 0
    run = state.load_sweep("sample", store=store).run("")
    # (the fake clock's pacing adds a second to the fetch time)
    assert run["last_run_at"].startswith(day(2).date().isoformat())
    assert run["previous_run_at"].startswith(day(1).date().isoformat())


def test_r30_each_saved_search_keeps_its_own_last_run(tmp_path):
    store = _store(tmp_path)
    entry = lever_entry("a")
    one = {entry: [lever_posting("1", "Data Analyst", description=EN)]}
    two = {entry: [lever_posting("1", "Data Analyst", description=EN),
                   lever_posting("2", "Data Analyst II", description=EN)]}
    _search(store, [entry], one, at=day(0), saved="weekly")
    _search(store, [entry], two, at=day(1))  # an ad-hoc search sees posting 2 first
    weekly = _search(store, [entry], two, at=day(2), saved="weekly")
    assert weekly.funnel.new == 1  # still new for the saved search: it had not run since
    assert state.load_sweep("sample", store=store).run("weekly")["new"] == 1


def test_r30_a_first_run_from_the_feed_cache_still_records_the_run(tmp_path):
    store = _store(tmp_path)
    entry = lever_entry("a")
    _search(store, [entry], {entry: [lever_posting("1", "Data Analyst", description=EN)]}, at=day(0),
            saved="weekly", cached=True)
    run = state.load_sweep("sample", store=store).run("weekly")
    assert run is not None and run["new"] == 0 and run["ranked"] == 1


def test_r30_paging_a_snapshot_reads_marks_without_recording(tmp_path):
    store = _store(tmp_path)
    entry = lever_entry("a")
    _search(store, [entry], {entry: [lever_posting("1", "Data Analyst", description=EN)]}, at=day(0))
    payload = {entry: [lever_posting(str(n), f"Data Analyst {n}", description=EN) for n in range(1, 4)]}
    first = _search(store, [entry], payload, at=day(1), limit=1)
    before = state.state_path("sample", store=store).read_bytes()
    page = service.search(service.SearchRequest(limit=1, cursor=first.next_cursor), profile=_profile(),
                          sources=[entry], snapshot=first.snapshot,
                          state_scope=service.StateScope("sample", store))
    assert page.items[0].mark.new is True
    assert state.state_path("sample", store=store).read_bytes() == before


# --- R18: the shortlist ---------------------------------------------------------------------


def test_r18_save_apply_dismiss_and_remove_survive_a_restart(tmp_path):
    store = _store(tmp_path)
    posting = job("lever:a", "1")
    previous, entry = state.set_status("sample", posting.key, "saved", job=posting, label="Acme (Lever)",
                                       store=store, now=day(0))
    assert previous is None and entry["status"] == "saved"
    assert entry["posting"]["title"] == "Data Analyst"
    assert "description" not in entry["posting"]

    state.set_status("sample", posting.key, "applied", application_id="acme_analyst_2026",
                     store=store, now=day(1))
    loaded = state.load_shortlist("sample", store=store)  # a fresh read, as after a restart
    assert loaded.entries[posting.key]["status"] == "applied"
    assert loaded.entries[posting.key]["application_id"] == "acme_analyst_2026"

    previous, _ = state.set_status("sample", posting.key, "dismissed", store=store, now=day(2))
    assert "application_id" not in state.load_shortlist("sample", store=store).entries[posting.key]
    state.restore_entry("sample", posting.key, previous, store=store)  # undo
    assert state.load_shortlist("sample", store=store).entries[posting.key]["status"] == "applied"

    state.set_status("sample", posting.key, None, store=store)
    assert state.load_shortlist("sample", store=store).entries == {}


def test_r18_refuses_unknown_postings_statuses_and_application_ids(tmp_path):
    store = _store(tmp_path)
    with pytest.raises(state.UnknownPosting):
        state.set_status("sample", "lever:a:1", "saved", store=store)
    with pytest.raises(state.ShortlistError):
        state.set_status("sample", "lever:a:1", "archived", job=job("lever:a", "1"), store=store)
    with pytest.raises(state.ShortlistError):
        state.set_status("sample", "no-colon", "saved", job=job("lever:a", "1"), store=store)
    with pytest.raises(state.ShortlistError):
        state.set_status("sample", "lever:a:1", "applied", job=job("lever:a", "1"),
                         application_id="../escape", store=store)


def test_r18_transient_sources_keep_only_the_title_and_link(tmp_path):
    store = _store(tmp_path)
    posting = Job(source="arbeitnow", source_id="slug", url="https://www.arbeitnow.com/jobs/slug",
                  title="Data Analyst", company="Sample AG", location_raw="Berlin", description=EN)
    _, entry = state.set_status("sample", posting.key, "saved", job=posting, store=store)
    assert set(entry["posting"]) == {"title", "url", "source", "source_label"}


def test_r18_dismissed_postings_stay_hidden_through_their_aliases(tmp_path):
    store = _store(tmp_path)
    entry = lever_entry("a")
    payload = {entry: [lever_posting("1", "Data Analyst", description=EN),
                       lever_posting("2", "Analytics Engineer", description=EN)]}
    first = _search(store, [entry], payload, at=day(0))
    target = next(item for item in first.items if item.job.source_id == "2")
    state.set_status("sample", "lever:other:77", "dismissed", job=target.job, aliases=[target.job.key],
                     store=store)

    later = _search(store, [entry], payload, at=day(1))
    assert [item.job.source_id for item in later.items] == ["1"]
    assert later.funnel.exclusions["dismissed"] == 1
    assert later.funnel.deduplicated == later.funnel.ranked + later.funnel.hidden

    shown = _search(store, [entry], payload, at=day(1.01), cached=True, show_dismissed=True)
    marks = {item.job.source_id: item.mark.status for item in shown.items}
    assert marks == {"1": None, "2": "dismissed"}


def test_r18_a_sync_conflict_copy_is_ignored_and_a_bad_file_never_crashes(tmp_path):
    store = _store(tmp_path)
    posting = job("lever:a", "1")
    state.set_status("sample", posting.key, "saved", job=posting, store=store)
    path = state.shortlist_path("sample", store=store)
    conflict = path.with_name("job_shortlist-DESKTOP-ABC1234.json")
    conflict.write_text(json.dumps({"version": 1, "entries": {
        "lever:a:9": {"status": "dismissed"}}}), encoding="utf-8")
    assert set(state.load_shortlist("sample", store=store).entries) == {posting.key}

    path.write_text("{oops", encoding="utf-8")
    entry = lever_entry("a")
    result = _search(store, [entry], {entry: [lever_posting("1", "Data Analyst", description=EN)]}, at=day(0))
    assert result.items and any("shortlist could not be read" in note for note in result.notes)
    with pytest.raises(state.StateFileError):
        state.set_status("sample", posting.key, "dismissed", store=store)
    assert path.read_text(encoding="utf-8") == "{oops"  # never overwritten
    assert conflict.exists()


def test_r17_r18_the_shortlist_view_shows_freshness(tmp_path):
    store = _store(tmp_path)
    entry = lever_entry("a")
    payload = {entry: [lever_posting("1", "Data Analyst", description=EN),
                       lever_posting("2", "Data Engineer", description=EN)]}
    first = _search(store, [entry], payload, at=day(0))
    for item in first.items:
        state.set_status("sample", item.job.key, "saved", job=item.job, store=store)
    only_one = {entry: [lever_posting("1", "Data Analyst", description=EN)]}
    _search(store, [entry], only_one, at=day(1))
    _search(store, [entry], only_one, at=day(2))
    view = state.shortlist_view("sample", store=store)
    freshness = {row["key"]: row["freshness"]["state"] for row in view["entries"]}
    assert freshness == {"lever:a:1": "live", "lever:a:2": "expired"}
    assert view["counts"] == {"saved": 2, "applied": 0, "dismissed": 0}


# --- helpers --------------------------------------------------------------------------------


def _profile():
    return load_profile()


def _store(tmp_path):
    from services.profile_store import ProfileStore

    path = tmp_path / "profiles" / "sample" / "profile.yaml"
    path.parent.mkdir(parents=True)
    path.write_bytes((PROFILES / "synthetic_analyst.yaml").read_bytes())
    return ProfileStore.at(tmp_path)


def _search(store, sources, payloads, *, at, query="", saved=None, cached=False, limit=10,
            show_dismissed=False):
    """One search at ``at``. ``cached`` simulates a rerun served from the feed cache."""
    request = service.SearchRequest(query=query, saved_search_id=saved, limit=limit,
                                    show_dismissed=show_dismissed)
    scope = service.StateScope("sample", store)
    if cached:
        fetched = service.search(request, profile=_profile(), sources=sources,
                                 transport=transport_for(payloads, robots=True),
                                 clock=FakeClock(start=at), now=at)
        boards = tuple(BoardOutcome(o.entry, BoardStatus(**{**o.status.__dict__,
                                                            "state": BoardState.CACHED, "complete": False}),
                                    o.jobs) for o in fetched.snapshot.boards)
        snap = service.SearchSnapshot(id=fetched.snapshot.id, fetched_at=at, boards=boards)
        return service._rank_with_state(snap, request, service.Candidate.from_profile(_profile()),
                                        scope, now=at, record=True, cancelled=False)
    return service.search(request, profile=_profile(), sources=sources,
                          transport=transport_for(payloads, robots=True), clock=FakeClock(start=at),
                          now=at, state_scope=scope)

