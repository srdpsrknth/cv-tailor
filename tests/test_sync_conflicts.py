"""Sync conflict copies: recognised, kept out of listings, reported and resolved (F4, ONEDRIVE_SYNC_PLAN S2).

Names follow Syncthing (``.sync-conflict-<date>-<time>-<device>``) and OneDrive (``<stem>-<device>``,
``<stem>-<device>-<n>``, ``<stem> (n)``). Synthetic files only; the store-level tests run under both
the plain and the linked layout.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

import pytest

from services import sync_conflicts as sc
from services import sync_conflict_report as report


# --- recognising names ----------------------------------------------------------------------

#: The computer names these tests pretend to run on; Windows' DESKTOP-/LAPTOP-XXXXXXX need no registering.
THIS_DEVICE = {"Janes-MacBook-Pro", "MacBook-Pro"}


@pytest.fixture(autouse=True)
def known_devices(monkeypatch):
    monkeypatch.setattr(sc, "this_device_names", lambda: set(THIS_DEVICE))
    monkeypatch.setattr(sc, "_mac_names", lambda: ())
    sc.forget_registered_devices()
    yield
    sc.forget_registered_devices()


@pytest.mark.parametrize("name, siblings, original, form, device", [
    ("content.sync-conflict-20261124-163000-ABC1234.json", None, "content.json", "syncthing", "ABC1234"),
    ("Analyst_CV.sync-conflict-20261129-ABCDEF.pdf", None, "Analyst_CV.pdf", "syncthing", None),
    ("1700000000000000000-abc.sync-conflict-20261129-101500.json", None,
     "1700000000000000000-abc.json", "syncthing", None),
    # OneDrive: a known store file needs no sibling, a known device does.
    ("content-DESKTOP-AB12CD3.json", None, "content.json", "onedrive", "DESKTOP-AB12CD3"),
    ("profile-Janes-MacBook-Pro.yaml", None, "profile.yaml", "onedrive", "Janes-MacBook-Pro"),
    ("profile-janes-macbook-pro.yaml", None, "profile.yaml", "onedrive", "janes-macbook-pro"),
    ("profile-Jane's MacBook Pro.yaml", None, "profile.yaml", "onedrive", "Jane's MacBook Pro"),
    ("generation_result-LAPTOP-XYZ1234.json", None, "generation_result.json", "onedrive", "LAPTOP-XYZ1234"),
    ("paid_calls-DESKTOP-AB12CD3.jsonl", None, "paid_calls.jsonl", "onedrive", "DESKTOP-AB12CD3"),
    ("content-DESKTOP-AB12CD3-1.json", None, "content.json", "onedrive", "DESKTOP-AB12CD3"),
    # A second conflict on one device is traced to the real file, not to the first copy.
    ("content-DESKTOP-AB12CD3-1.json", {"content.json", "content-DESKTOP-AB12CD3.json"},
     "content.json", "onedrive", "DESKTOP-AB12CD3"),
    ("CV_Name-MacBook-Pro-2.pdf", {"CV_Name.pdf", "CV_Name-MacBook-Pro.pdf"}, "CV_Name.pdf", "onedrive", "MacBook-Pro"),
    # OneDrive: any other file needs the original beside it.
    ("CV_Name-LAPTOP-XYZ1234.pdf", {"CV_Name.pdf"}, "CV_Name.pdf", "onedrive", "LAPTOP-XYZ1234"),
    ("1700000000000000000-abc-DESKTOP-AB12CD3.json", {"1700000000000000000-abc.json"},
     "1700000000000000000-abc.json", "onedrive", "DESKTOP-AB12CD3"),
    ("CV-Jane-Doe-MacBook-Pro.pdf", {"CV-Jane-Doe.pdf", "CV.pdf"}, "CV-Jane-Doe.pdf", "onedrive", "MacBook-Pro"),
    # Numbered copies.
    ("content (1).json", None, "content.json", "numbered", None),
    ("Analyst_CV (2).pdf", {"Analyst_CV.pdf"}, "Analyst_CV.pdf", "numbered", None),
])
def test_conflict_names_are_recognised(name, siblings, original, form, device):
    found = sc.match(name, siblings)
    assert found == sc.Conflict(name, original, form, device)
    assert sc.is_sync_conflict(name, siblings)


@pytest.mark.parametrize("name, siblings", [
    # A suffix that is not a known device is part of the name.
    ("CV_Jane-Doe.pdf", {"CV_Jane.pdf"}),
    ("2026_cv-v2.pdf", {"2026_cv.pdf"}),
    ("content-Doe.json", None),
    ("content-DESKTOP-AB12CD.json", None),  # six characters: not Windows' default
    ("content-desktop-ab12cd3.json", None),  # Windows writes the default name in capitals
    ("application_stage-MacBook-Air.json", None),  # never registered
    ("CV_Jane-Doe.pdf", None),
    ("2026_CV_alex_sample_analytical_engineer.pdf", {"2026_CV_alex.pdf"}),
    ("Analyst_CV (2).pdf", set()),
    ("content.json", {"content.json"}),
    ("profile.backup-20261201T101500.yaml", {"profile.yaml"}),
    ("application_stage.json.tmp", {"application_stage.json"}),
    ("1700000000000000000-abc.json", {"1700000000000000001-def.json", "1700000000000000000.json"}),
    ("cv_balanced_0123456789abcdef.pdf", {"Analyst_CV.pdf"}),
    ("Analyst_CV_rev02_claim.pdf", {"Analyst_CV.pdf"}),
    ("content-.json", None),
    ("-DESKTOP-AB12CD3.json", {".json"}),
    ("", None),
    ("folder/content-DESKTOP-AB12CD3.json", None),
])
def test_ordinary_names_are_not_conflicts(name, siblings):
    assert sc.match(name, siblings) is None
    assert not sc.is_sync_conflict(name, siblings)


@pytest.mark.parametrize("name, siblings", [
    ("jane-doe", {"jane"}),
    ("jane-DESKTOP-AB12CD3", {"jane"}),
    ("jane-MacBook-Pro", {"jane"}),
    ("jane (1)", {"jane"}),
    ("2026_acme_analyst_1764374500000-DESKTOP-AB12CD3", {"2026_acme_analyst_1764374500000"}),
])
def test_a_folder_is_only_hidden_for_a_syncthing_name(name, siblings):
    assert sc.match(name, siblings, is_dir=True) is None
    assert not sc.is_conflict_folder(name)
    assert sc.is_conflict_folder("jane.sync-conflict-20261201-101500-ABC1234")


def test_a_file_is_never_its_own_original(tmp_path):
    (tmp_path / "CV-MacBook-Pro.pdf").write_bytes(b"x")
    assert not sc.is_sync_conflict(tmp_path / "CV-MacBook-Pro.pdf")


def test_a_path_is_checked_against_the_files_really_beside_it(tmp_path):
    (tmp_path / "CV_Jane-MacBook-Pro.pdf").write_bytes(b"x")
    assert not sc.is_sync_conflict(tmp_path / "CV_Jane-MacBook-Pro.pdf")
    (tmp_path / "CV_Jane.pdf").write_bytes(b"x")
    assert sc.is_sync_conflict(tmp_path / "CV_Jane-MacBook-Pro.pdf")


def test_a_hyphenated_cv_beside_a_shorter_one_is_a_real_file(tmp_path):
    from services import app_bridge as bridge

    (tmp_path / "CV_Jane.pdf").write_bytes(b"%PDF-1.4")
    (tmp_path / "CV_Jane-Doe.pdf").write_bytes(b"%PDF-1.4")
    assert sc.find_conflicts(tmp_path) == []
    assert {row["name"] for row in bridge.list_artifacts(tmp_path)} == {"CV_Jane.pdf", "CV_Jane-Doe.pdf"}


def test_a_registered_device_name_is_recognised_and_the_list_holds_only_names(tmp_path, monkeypatch):
    store = tmp_path / "store"
    (store / "outputs").mkdir(parents=True)
    assert sc.match("content-Office-PC.json", None) is None
    # The other computer registered itself (it ran the app); this one registers on start.
    folder = sc.devices_folder(store)
    folder.mkdir()
    (folder / "Office-PC.json").write_text(json.dumps({"version": 1, "device": "Office-PC"}), encoding="utf-8")
    assert sc.register_device(store) == "Janes-MacBook-Pro"
    assert sc.match("content-Office-PC.json", None) == sc.Conflict(
        "content-Office-PC.json", "content.json", "onedrive", "Office-PC")
    saved = json.loads((folder / "Janes-MacBook-Pro.json").read_text(encoding="utf-8"))
    assert saved == {"version": 1, "device": "Janes-MacBook-Pro"}
    assert str(tmp_path) not in (folder / "Janes-MacBook-Pro.json").read_text(encoding="utf-8")
    assert not list(folder.glob(".*.tmp"))
    # Registering again changes nothing.
    before = (folder / "Janes-MacBook-Pro.json").stat().st_mtime_ns
    sc.register_device(store)
    assert (folder / "Janes-MacBook-Pro.json").stat().st_mtime_ns == before


def test_this_device_names_drop_the_domain(monkeypatch):
    monkeypatch.undo()
    monkeypatch.setattr(sc, "_mac_names", lambda: ())
    monkeypatch.setattr(sc.socket, "gethostname", lambda: "Janes-MacBook-Pro.local")
    monkeypatch.setattr(sc.platform, "node", lambda: "Janes-MacBook-Pro.fritz.box")
    monkeypatch.setenv("COMPUTERNAME", "DESKTOP-AB12CD3")
    assert sc.this_device_names() == {"Janes-MacBook-Pro", "DESKTOP-AB12CD3"}


def _fake_scutil(monkeypatch, answers):
    """Pretend to be a Mac whose router calls it "tv-box", with these ``scutil --get`` answers."""
    def run(command, **_):
        name = answers.get(command[-1])
        return sc.subprocess.CompletedProcess(command, 0 if name else 1, stdout=f"{name or ''}\n", stderr="")

    monkeypatch.undo()
    monkeypatch.setattr(sc.sys, "platform", "darwin")
    monkeypatch.setattr(sc.socket, "gethostname", lambda: "tv-box.fritz.box")
    monkeypatch.setattr(sc.platform, "node", lambda: "tv-box.fritz.box")
    monkeypatch.delenv("COMPUTERNAME", raising=False)
    monkeypatch.setattr(sc.subprocess, "run", run)
    monkeypatch.setattr(sc, "_mac_names", sc._mac_names.__wrapped__)  # without the cache


def test_a_mac_uses_its_own_name_and_not_the_one_the_router_gave_it(tmp_path, monkeypatch):
    _fake_scutil(monkeypatch, {"LocalHostName": "J--Ks-MacBook-Pro", "ComputerName": "J & K's MacBook Pro"})
    (tmp_path / "outputs").mkdir()

    assert sc.this_device_names() == {"tv-box", "J--Ks-MacBook-Pro", "J & K's MacBook Pro"}
    assert sc.register_device(tmp_path) == "J--Ks-MacBook-Pro"
    assert [p.name for p in sc.devices_folder(tmp_path).iterdir()] == ["J--Ks-MacBook-Pro.json"]
    for copy in ("content-J--Ks-MacBook-Pro.json", "content-J & K's MacBook Pro.json",
                 "content-J--Ks-MacBook-Pro-1.json"):
        assert sc.match(copy, None).original == "content.json"


def test_a_mac_without_a_set_name_falls_back_to_the_network_name(tmp_path, monkeypatch):
    _fake_scutil(monkeypatch, {})
    (tmp_path / "outputs").mkdir()

    assert sc.this_device_names() == {"tv-box"}
    assert sc.register_device(tmp_path) == "tv-box"


def test_find_conflicts_lists_files_only_and_never_follows_links(tmp_path):
    (tmp_path / "content.json").write_text("{}", encoding="utf-8")
    (tmp_path / "content-DESKTOP-AB12CD3.json").write_text("{}", encoding="utf-8")
    (tmp_path / "CV.pdf").write_bytes(b"x")
    (tmp_path / "CV (1).pdf").mkdir()
    try:
        (tmp_path / "CV-MacBook-Pro.pdf").symlink_to(tmp_path / "CV.pdf")
    except OSError:
        pass
    assert sc.find_conflicts(tmp_path) == [
        sc.Conflict("content-DESKTOP-AB12CD3.json", "content.json", "onedrive", "DESKTOP-AB12CD3")]
    assert sc.find_conflicts(tmp_path / "missing") == []


def test_conflicts_of_finds_a_second_copy_by_its_root(tmp_path):
    for name in ("paid_calls.jsonl", "paid_calls-DESKTOP-AB12CD3.jsonl", "paid_calls-DESKTOP-AB12CD3-1.jsonl"):
        (tmp_path / name).write_text("", encoding="utf-8")
    assert [c.copy for c in sc.conflicts_of(tmp_path, "paid_calls.jsonl")] == [
        "paid_calls-DESKTOP-AB12CD3-1.jsonl", "paid_calls-DESKTOP-AB12CD3.jsonl"]


# --- paid-call logs --------------------------------------------------------------------------


def _record(at, cost):
    return {"at": at, "kind": "claim_draft", "cost_usd": cost, "cost_source": "reported",
            "provider": "openrouter", "model": "m", "input_tokens": 1, "output_tokens": 1}


def _write_log(path, rows):
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


@pytest.mark.parametrize("copy_name", [
    "paid_calls-DESKTOP-AB12CD3.jsonl", "paid_calls.sync-conflict-20261201-101500-ABC.jsonl", "paid_calls (1).jsonl"])
def test_paid_call_conflict_copies_are_merged_without_double_counting(tmp_path, copy_name):
    from services.paid_call_log import read_paid_calls

    shared = [_record("2026-12-01T10:00:00+00:00", 0.1), _record("2026-12-01T10:00:00+00:00", 0.1)]
    _write_log(tmp_path / "paid_calls.jsonl", shared + [_record("2026-12-02T10:00:00+00:00", 0.2)])
    _write_log(tmp_path / copy_name, shared + [_record("2026-12-03T10:00:00+00:00", 0.3)])
    rows = read_paid_calls(tmp_path)
    assert [row["cost_usd"] for row in rows] == [0.1, 0.1, 0.2, 0.3]


def test_a_conflict_copy_alone_still_counts(tmp_path):
    from services.paid_call_log import read_paid_calls

    _write_log(tmp_path / "paid_calls-MacBook-Pro.jsonl", [_record("2026-12-03T10:00:00+00:00", 0.3)])
    assert [row["cost_usd"] for row in read_paid_calls(tmp_path)] == [0.3]


# --- reporting and resolving in a store (plain and linked) --------------------------------------


@pytest.fixture
def application(any_store_layout):
    from test_linked_store import add_application, config_for

    config = config_for(any_store_layout)
    return config, add_application(config)


def _age(path, seconds_ago):
    stamp = datetime.now(timezone.utc).timestamp() - seconds_ago
    os.utime(path, (stamp, stamp))


def _make_conflicts(folder: Path):
    source = folder / "source"
    (source / "content-DESKTOP-AB12CD3.json").write_text('{"from": "windows"}', encoding="utf-8")
    (source / "generation_result-DESKTOP-AB12CD3.json").write_text("{}", encoding="utf-8")
    (source / "application_stage.json").write_text('{"stage": "sent"}', encoding="utf-8")
    (source / "application_stage-MacBook-Pro.json").write_text('{"stage": "in_progress"}', encoding="utf-8")
    (source / "paid_calls-DESKTOP-AB12CD3.jsonl").write_text("", encoding="utf-8")
    answers = source / "portal_answers"
    answers.mkdir()
    (answers / "1700000000000000000-abc.json").write_text("{}", encoding="utf-8")
    (answers / "1700000000000000000-abc-DESKTOP-AB12CD3.json").write_text("{}", encoding="utf-8")
    (folder / "Analyst_CV-DESKTOP-AB12CD3.pdf").write_bytes(b"%PDF-1.4 other device")
    _age(folder / "Analyst_CV-DESKTOP-AB12CD3.pdf", 3600)


def test_every_conflict_kind_is_reported_with_both_times(application):
    _, folder = application
    _make_conflicts(folder)
    rows = report.application_conflicts(folder)
    by_file = {row["file"]: row for row in rows}
    assert set(by_file) == {
        "Analyst_CV.pdf", "source/application_stage.json", "source/content.json",
        "source/generation_result.json", "source/portal_answers/1700000000000000000-abc.json"}
    assert by_file["source/content.json"]["label"] == "CV and cover letter content"
    assert by_file["source/content.json"]["copy_file"] == "source/content-DESKTOP-AB12CD3.json"
    assert by_file["source/content.json"]["device"] == "DESKTOP-AB12CD3"
    assert by_file["source/portal_answers/1700000000000000000-abc.json"]["label"] == "Answer sheet"
    assert by_file["Analyst_CV.pdf"]["label"] == "Document"
    document = by_file["Analyst_CV.pdf"]
    assert document["file_modified"] > document["copy_modified"]
    assert all("/" not in (row["device"] or "") for row in rows)
    assert not any(str(folder) in json.dumps(row) for row in rows), "no absolute paths"


def test_conflict_copies_are_not_listed_as_documents_or_counted_as_pages(application):
    from services import app_bridge as bridge
    from services.application_health import page_counts
    from services.application_review import _document_files

    _, folder = application
    from support import make_blank_pdf

    make_blank_pdf(folder / "Analyst_CV-DESKTOP-AB12CD3.pdf", 5)
    (folder / "Analyst_cover_letter (1).docx").write_bytes(b"PK")
    names = {row["name"] for row in bridge.list_artifacts(folder)}
    assert "Analyst_CV-DESKTOP-AB12CD3.pdf" not in names and "Analyst_cover_letter (1).docx" not in names
    assert "Analyst_CV.pdf" in names
    assert all(not p.name.endswith(("AB12CD.pdf", "(1).docx")) for p in _document_files(folder))
    assert page_counts(folder, {})["cv"] == 2


def test_job_folders_with_hyphens_are_listed_and_only_syncthing_copies_are_hidden(application):
    from services import app_bridge as bridge
    from services.spend_summary import spend_summary

    config, folder = application
    for name in (folder.name + "-DESKTOP-AB12CD3", folder.name + "-v2",
                 folder.name + ".sync-conflict-20261201-101500-ABC1234"):
        copy = folder.with_name(name)
        (copy / "source").mkdir(parents=True)
        (copy / "source" / "content.json").write_text("{}", encoding="utf-8")
    jobs = sorted(row["job_id"] for row in bridge.list_applications(config, "analyst_a"))
    assert jobs == sorted([folder.name, folder.name + "-DESKTOP-AB12CD3", folder.name + "-v2"])
    assert spend_summary(config.store.outputs_dir("analyst_a"))["month_spend_usd"] == 0


def test_profiles_jane_and_jane_doe_are_both_listed(any_store_layout):
    from test_linked_store import config_for

    config = config_for(any_store_layout)
    directory = config.store.profile_dir("analyst_a")
    for name in ("jane", "jane-doe", "jane-MacBook-Pro", "jane.sync-conflict-20261201-101500-ABC1234"):
        copy = directory.with_name(name)
        copy.mkdir()
        (copy / "profile.yaml").write_text((directory / "profile.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    assert config.store.list_ids() == ["analyst_a", "jane", "jane-MacBook-Pro", "jane-doe", "marketer_b"]


def test_answer_history_conflicts_of_either_form_block_saving(application):
    from services.portal_answer_store import _read_sheet

    _, folder = application
    answers = folder / "source" / "portal_answers"
    answers.mkdir()
    (answers / "1700000000000000000-abc.json").write_text("{}", encoding="utf-8")
    (answers / "1700000000000000000-abc-DESKTOP-AB12CD3.json").write_text("{}", encoding="utf-8")
    sheet = _read_sheet(answers, "analyst_a", folder.name)
    assert any("sync conflict" in warning for warning in sheet.warnings)


def test_keeping_the_file_moves_the_copy_into_the_conflicts_folder(application):
    _, folder = application
    _make_conflicts(folder)
    before = (folder / "source" / "content.json").read_bytes()
    now = datetime(2026, 12, 10, 9, 30, tzinfo=timezone.utc)
    result = report.resolve_application_conflict(
        folder, "source/content.json", "source/content-DESKTOP-AB12CD3.json", "file", now=now)
    assert (folder / "source" / "content.json").read_bytes() == before
    assert not (folder / "source" / "content-DESKTOP-AB12CD3.json").exists()
    assert result["backup"] == "source/conflicts/20261210T093000Z-content-DESKTOP-AB12CD3.json"
    assert (folder / result["backup"]).read_text(encoding="utf-8") == '{"from": "windows"}'
    assert "source/content.json" not in {row["file"] for row in result["conflicts"]}


def test_keeping_the_copy_puts_it_under_the_file_name_and_keeps_the_old_file(application):
    _, folder = application
    _make_conflicts(folder)
    before = (folder / "source" / "content.json").read_bytes()
    now = datetime(2026, 12, 10, 9, 30, tzinfo=timezone.utc)
    result = report.resolve_application_conflict(
        folder, "source/content.json", "source/content-DESKTOP-AB12CD3.json", "copy", now=now)
    assert (folder / "source" / "content.json").read_text(encoding="utf-8") == '{"from": "windows"}'
    assert (folder / result["backup"]).read_bytes() == before
    assert not list((folder / "source" / "conflicts").glob(".*partial"))
    # A second resolve at the same instant never overwrites the first backup.
    result2 = report.resolve_application_conflict(
        folder, "Analyst_CV.pdf", "Analyst_CV-DESKTOP-AB12CD3.pdf", "copy", now=now)
    assert result2["backup"] == "conflicts/20261210T093000Z-Analyst_CV.pdf"
    assert (folder / "Analyst_CV.pdf").read_bytes() == b"%PDF-1.4 other device"


def test_a_copy_whose_file_is_missing_takes_its_name(application):
    _, folder = application
    (folder / "source" / "application_stage-MacBook-Pro.json").write_text('{"stage": "sent"}', encoding="utf-8")
    result = report.resolve_application_conflict(
        folder, "source/application_stage.json", "source/application_stage-MacBook-Pro.json", "copy")
    assert result["backup"] is None
    assert json.loads((folder / "source" / "application_stage.json").read_text(encoding="utf-8"))["stage"] == "sent"


@pytest.mark.parametrize("file, copy_file, keep", [
    ("source/content.json", "source/content-NOPE.json", "file"),
    ("source/content.json", "source/content-DESKTOP-AB12CD3.json", "both"),
    ("../content.json", "../content-DESKTOP-AB12CD3.json", "file"),
    ("source/paid_calls.jsonl", "source/paid_calls-DESKTOP-AB12CD3.jsonl", "file"),
    ("source/profile_snapshot.json", "source/content-DESKTOP-AB12CD3.json", "file"),
])
def test_a_resolve_that_names_no_current_conflict_changes_nothing(application, file, copy_file, keep):
    _, folder = application
    _make_conflicts(folder)
    before = sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*"))
    with pytest.raises(ValueError):
        report.resolve_application_conflict(folder, file, copy_file, keep)
    assert sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*")) == before


def test_profile_conflicts_are_reported_and_resolved(any_store_layout):
    from test_linked_store import config_for

    config = config_for(any_store_layout)
    directory = config.store.profile_dir("analyst_a")
    original = (directory / "profile.yaml").read_text(encoding="utf-8")
    (directory / "profile-Janes-MacBook-Pro.yaml").write_text(original + "\n# edited on the Mac\n", encoding="utf-8")
    rows = report.profile_conflicts(directory)
    assert [(r["file"], r["copy_file"], r["label"]) for r in rows] == [
        ("profile.yaml", "profile-Janes-MacBook-Pro.yaml", "Profile")]
    result = report.resolve_profile_conflict(directory, "profile.yaml", "profile-Janes-MacBook-Pro.yaml", "copy")
    assert (directory / "profile.yaml").read_text(encoding="utf-8").endswith("# edited on the Mac\n")
    assert (directory / result["backup"]).read_text(encoding="utf-8") == original
    assert result["conflicts"] == []
    assert config.store.list_ids() == ["analyst_a", "marketer_b"]


# --- review round: second copies, spend, validation, stale choices ------------------------------


def test_a_second_paid_call_copy_on_one_device_is_counted(tmp_path):
    from services.paid_call_log import read_paid_calls

    shared = [_record("2026-12-01T10:00:00+00:00", 0.1)]
    _write_log(tmp_path / "paid_calls.jsonl", shared)
    _write_log(tmp_path / "paid_calls-DESKTOP-AB12CD3.jsonl", shared + [_record("2026-12-02T10:00:00+00:00", 0.2)])
    _write_log(tmp_path / "paid_calls-DESKTOP-AB12CD3-1.jsonl", shared + [_record("2026-12-03T10:00:00+00:00", 0.3)])
    assert [row["cost_usd"] for row in read_paid_calls(tmp_path)] == [0.1, 0.2, 0.3]


def test_an_oversized_paid_call_copy_is_named_in_the_spend_note(application, monkeypatch):
    from services import paid_call_log
    from services.spend_summary import SCOPE_NOTE, spend_summary

    config, folder = application
    _write_log(folder / "source" / "paid_calls.jsonl", [_record("2026-12-01T10:00:00+00:00", 0.1)])
    big = folder / "source" / "paid_calls-DESKTOP-AB12CD3.jsonl"
    _write_log(big, [_record("2026-12-02T10:00:00+00:00", 0.2)] * 50)
    monkeypatch.setattr(paid_call_log, "MAX_LOG_BYTES", 2_000)
    records, unread = paid_call_log.read_paid_calls_checked(folder / "source")
    assert [r["cost_usd"] for r in records] == [0.1] and unread == [big.name]
    summary = spend_summary(config.store.outputs_dir("analyst_a"),
                            now=datetime(2026, 12, 15, tzinfo=timezone.utc))
    assert summary["scope_note"].startswith(SCOPE_NOTE)
    assert "1 paid-call record was too large or unsafe to read" in summary["scope_note"]
    monkeypatch.setattr(paid_call_log, "MAX_LOG_BYTES", 5_000_000)
    assert spend_summary(config.store.outputs_dir("analyst_a"))["scope_note"] == SCOPE_NOTE


def test_a_second_copy_is_resolved_against_the_real_file(application):
    _, folder = application
    source = folder / "source"
    (source / "content-DESKTOP-AB12CD3.json").write_text('{"copy": 1}', encoding="utf-8")
    (source / "content-DESKTOP-AB12CD3-1.json").write_text('{"copy": 2}', encoding="utf-8")
    rows = report.application_conflicts(folder)
    pairs = {(r["file"], r["copy_file"]) for r in rows}
    assert pairs == {("source/content.json", "source/content-DESKTOP-AB12CD3.json"),
                     ("source/content.json", "source/content-DESKTOP-AB12CD3-1.json")}
    result = report.resolve_application_conflict(
        folder, "source/content.json", "source/content-DESKTOP-AB12CD3-1.json", "copy")
    assert json.loads((source / "content.json").read_text(encoding="utf-8")) == {"copy": 2}
    assert [(r["file"], r["copy_file"]) for r in result["conflicts"]] == [
        ("source/content.json", "source/content-DESKTOP-AB12CD3.json")]


def test_newer_marks_the_version_changed_last(application):
    _, folder = application
    _make_conflicts(folder)
    by_file = {row["file"]: row for row in report.application_conflicts(folder)}
    assert by_file["Analyst_CV.pdf"]["newer"] == "file"
    _age(folder / "Analyst_CV.pdf", 7200)
    assert {row["file"]: row for row in report.application_conflicts(folder)}["Analyst_CV.pdf"]["newer"] == "copy"


def test_a_choice_made_on_old_times_is_refused(application):
    _, folder = application
    _make_conflicts(folder)
    row = {r["file"]: r for r in report.application_conflicts(folder)}["source/content.json"]
    seen = {"file_modified": row["file_modified"], "copy_modified": "2000-01-01T00:00:00+00:00"}
    with pytest.raises(report.ConflictChanged):
        report.resolve_application_conflict(folder, row["file"], row["copy_file"], "copy", seen=seen)
    assert (folder / row["copy_file"]).is_file()
    seen = {"file_modified": row["file_modified"], "copy_modified": row["copy_modified"]}
    report.resolve_application_conflict(folder, row["file"], row["copy_file"], "file", seen=seen)
    assert not (folder / row["copy_file"]).exists()


@pytest.mark.parametrize("text", ['{"cut off', "[1, 2]", ""])
def test_an_unreadable_json_copy_is_not_kept(application, text):
    _, folder = application
    copy = folder / "source" / "content-DESKTOP-AB12CD3.json"
    copy.write_text(text, encoding="utf-8")
    before = (folder / "source" / "content.json").read_bytes()
    with pytest.raises(report.ConflictInvalid, match="cannot be read"):
        report.resolve_application_conflict(folder, "source/content.json", copy.relative_to(folder).as_posix(), "copy")
    assert (folder / "source" / "content.json").read_bytes() == before and copy.is_file()
    assert not (folder / "source" / "conflicts").exists()
    # Keeping this version still works: the broken copy is set aside.
    report.resolve_application_conflict(folder, "source/content.json", copy.relative_to(folder).as_posix(), "file")
    assert not copy.exists()


def test_an_invalid_profile_copy_is_not_kept(any_store_layout):
    from test_linked_store import config_for

    directory = config_for(any_store_layout).store.profile_dir("analyst_a")
    (directory / "profile-MacBook-Pro.yaml").write_text("identity: [not, a, mapping\n", encoding="utf-8")
    with pytest.raises(report.ConflictInvalid):
        report.resolve_profile_conflict(directory, "profile.yaml", "profile-MacBook-Pro.yaml", "copy")
    assert (directory / "profile-MacBook-Pro.yaml").is_file()


def test_answer_folder_is_listed_only_when_present(application, monkeypatch):
    _, folder = application
    listed = []
    real = report.list_files
    monkeypatch.setattr(report, "list_files", lambda path: listed.append(Path(path).name) or real(path))
    report.application_conflicts(folder, listing=sc.list_files(folder))
    assert listed == ["source"]
