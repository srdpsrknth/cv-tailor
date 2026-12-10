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


@pytest.mark.parametrize("name, siblings, original, form, device", [
    ("content.sync-conflict-20261124-163000-ABC1234.json", None, "content.json", "syncthing", "ABC1234"),
    ("Analyst_CV.sync-conflict-20261129-ABCDEF.pdf", None, "Analyst_CV.pdf", "syncthing", None),
    ("1700000000000000000-abc.sync-conflict-20261129-101500.json", None,
     "1700000000000000000-abc.json", "syncthing", None),
    # OneDrive: a known store file needs no sibling.
    ("content-DESKTOP-AB12CD.json", None, "content.json", "onedrive", "DESKTOP-AB12CD"),
    ("profile-Janes-MacBook-Pro.yaml", None, "profile.yaml", "onedrive", "Janes-MacBook-Pro"),
    ("generation_result-LAPTOP-XYZ.json", None, "generation_result.json", "onedrive", "LAPTOP-XYZ"),
    ("application_stage-MacBook-Air.json", None, "application_stage.json", "onedrive", "MacBook-Air"),
    ("paid_calls-DESKTOP-AB12CD.jsonl", None, "paid_calls.jsonl", "onedrive", "DESKTOP-AB12CD"),
    ("content-DESKTOP-AB12CD-1.json", None, "content.json", "onedrive", "DESKTOP-AB12CD"),
    ("profile-Jane MacBook Pro.yaml", None, "profile.yaml", "onedrive", "Jane MacBook Pro"),
    # OneDrive: any other file needs the original beside it.
    ("CV_Name-LAPTOP-XYZ.pdf", {"CV_Name.pdf"}, "CV_Name.pdf", "onedrive", "LAPTOP-XYZ"),
    ("1700000000000000000-abc-DESKTOP-1.json", {"1700000000000000000-abc.json"},
     "1700000000000000000-abc.json", "onedrive", "DESKTOP"),
    ("CV-Jane-Doe-LAPTOP.pdf", {"CV-Jane-Doe.pdf", "CV.pdf"}, "CV-Jane-Doe.pdf", "onedrive", "LAPTOP"),
    # Numbered copies.
    ("content (1).json", None, "content.json", "numbered", None),
    ("Analyst_CV (2).pdf", {"Analyst_CV.pdf"}, "Analyst_CV.pdf", "numbered", None),
])
def test_conflict_names_are_recognised(name, siblings, original, form, device):
    found = sc.match(name, siblings)
    assert found == sc.Conflict(name, original, form, device)
    assert sc.is_sync_conflict(name, siblings)


@pytest.mark.parametrize("name, siblings", [
    ("CV_Jane-Doe.pdf", None),
    ("CV_Jane-Doe.pdf", {"CV_Jane-Doe.pdf", "CV_Doe.pdf"}),
    ("2026_CV_alex_sample_analytical_engineer.pdf", {"2026_CV_alex.pdf"}),
    ("Analyst_CV (2).pdf", set()),
    ("content.json", {"content.json"}),
    ("profile.backup-20261201T101500.yaml", {"profile.yaml"}),
    ("application_stage.json.tmp", {"application_stage.json"}),
    ("1700000000000000000-abc.json", {"1700000000000000001-def.json"}),
    ("cv_balanced_0123456789abcdef.pdf", {"Analyst_CV.pdf"}),
    ("Analyst_CV_rev02_claim.pdf", {"Analyst_CV.pdf"}),
    ("content-.json", None),
    ("-DESKTOP.json", {".json"}),
    ("content- DESKTOP.json", None),
    ("", None),
    ("folder/content-DESKTOP.json", None),
])
def test_ordinary_names_are_not_conflicts(name, siblings):
    assert sc.match(name, siblings) is None
    assert not sc.is_sync_conflict(name, siblings)


def test_a_file_is_never_its_own_original(tmp_path):
    (tmp_path / "CV-LAPTOP.pdf").write_bytes(b"x")
    assert not sc.is_sync_conflict(tmp_path / "CV-LAPTOP.pdf")


def test_a_path_is_checked_against_the_files_really_beside_it(tmp_path):
    (tmp_path / "CV_Jane-Doe.pdf").write_bytes(b"x")
    assert not sc.is_sync_conflict(tmp_path / "CV_Jane-Doe.pdf")
    (tmp_path / "CV_Jane.pdf").write_bytes(b"x")
    assert sc.is_sync_conflict(tmp_path / "CV_Jane-Doe.pdf")


def test_find_conflicts_lists_files_only_and_never_follows_links(tmp_path):
    (tmp_path / "content.json").write_text("{}", encoding="utf-8")
    (tmp_path / "content-DESKTOP-AB12CD.json").write_text("{}", encoding="utf-8")
    (tmp_path / "CV.pdf").write_bytes(b"x")
    (tmp_path / "CV (1).pdf").mkdir()
    try:
        (tmp_path / "CV-LINK.pdf").symlink_to(tmp_path / "CV.pdf")
    except OSError:
        pass
    assert sc.find_conflicts(tmp_path) == [
        sc.Conflict("content-DESKTOP-AB12CD.json", "content.json", "onedrive", "DESKTOP-AB12CD")]
    assert sc.find_conflicts(tmp_path / "missing") == []


def test_folders_can_be_checked_by_name(tmp_path):
    (tmp_path / "2026_acme_analyst_1764374500000").mkdir()
    (tmp_path / "2026_acme_analyst_1764374500000-DESKTOP-AB12CD").mkdir()
    names = sc.sibling_names(tmp_path)
    assert sc.is_sync_conflict("2026_acme_analyst_1764374500000-DESKTOP-AB12CD", names)
    assert not sc.is_sync_conflict("2026_acme_analyst_1764374500000", names)


# --- paid-call logs --------------------------------------------------------------------------


def _record(at, cost):
    return {"at": at, "kind": "claim_draft", "cost_usd": cost, "cost_source": "reported",
            "provider": "openrouter", "model": "m", "input_tokens": 1, "output_tokens": 1}


def _write_log(path, rows):
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


@pytest.mark.parametrize("copy_name", [
    "paid_calls-DESKTOP-AB12CD.jsonl", "paid_calls.sync-conflict-20261201-101500-ABC.jsonl", "paid_calls (1).jsonl"])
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
    (source / "content-DESKTOP-AB12CD.json").write_text('{"from": "windows"}', encoding="utf-8")
    (source / "generation_result-DESKTOP-AB12CD.json").write_text("{}", encoding="utf-8")
    (source / "application_stage.json").write_text('{"stage": "sent"}', encoding="utf-8")
    (source / "application_stage-MacBook-Pro.json").write_text('{"stage": "in_progress"}', encoding="utf-8")
    (source / "paid_calls-DESKTOP-AB12CD.jsonl").write_text("", encoding="utf-8")
    answers = source / "portal_answers"
    answers.mkdir()
    (answers / "1700000000000000000-abc.json").write_text("{}", encoding="utf-8")
    (answers / "1700000000000000000-abc-DESKTOP-AB12CD.json").write_text("{}", encoding="utf-8")
    (folder / "Analyst_CV-DESKTOP-AB12CD.pdf").write_bytes(b"%PDF-1.4 other device")
    _age(folder / "Analyst_CV-DESKTOP-AB12CD.pdf", 3600)


def test_every_conflict_kind_is_reported_with_both_times(application):
    _, folder = application
    _make_conflicts(folder)
    rows = report.application_conflicts(folder)
    by_file = {row["file"]: row for row in rows}
    assert set(by_file) == {
        "Analyst_CV.pdf", "source/application_stage.json", "source/content.json",
        "source/generation_result.json", "source/portal_answers/1700000000000000000-abc.json"}
    assert by_file["source/content.json"]["label"] == "CV and cover letter content"
    assert by_file["source/content.json"]["copy_file"] == "source/content-DESKTOP-AB12CD.json"
    assert by_file["source/content.json"]["device"] == "DESKTOP-AB12CD"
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

    make_blank_pdf(folder / "Analyst_CV-DESKTOP-AB12CD.pdf", 5)
    (folder / "Analyst_cover_letter (1).docx").write_bytes(b"PK")
    names = {row["name"] for row in bridge.list_artifacts(folder)}
    assert "Analyst_CV-DESKTOP-AB12CD.pdf" not in names and "Analyst_cover_letter (1).docx" not in names
    assert "Analyst_CV.pdf" in names
    assert all(not p.name.endswith(("AB12CD.pdf", "(1).docx")) for p in _document_files(folder))
    assert page_counts(folder, {})["cv"] == 2


def test_an_application_folder_conflict_copy_is_not_listed(application):
    from services import app_bridge as bridge

    config, folder = application
    copy = folder.with_name(folder.name + "-DESKTOP-AB12CD")
    (copy / "source").mkdir(parents=True)
    (copy / "source" / "content.json").write_text("{}", encoding="utf-8")
    jobs = [row["job_id"] for row in bridge.list_applications(config, "analyst_a")]
    assert jobs == [folder.name]


def test_a_profile_folder_conflict_copy_is_not_listed(any_store_layout):
    from test_linked_store import config_for

    config = config_for(any_store_layout)
    directory = config.store.profile_dir("analyst_a")
    copy = directory.with_name("analyst_a-DESKTOP-AB12CD")
    copy.mkdir()
    (copy / "profile.yaml").write_text((directory / "profile.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    assert config.store.list_ids() == ["analyst_a", "marketer_b"]


def test_answer_history_conflicts_of_either_form_block_saving(application):
    from services.portal_answer_store import _read_sheet

    _, folder = application
    answers = folder / "source" / "portal_answers"
    answers.mkdir()
    (answers / "1700000000000000000-abc.json").write_text("{}", encoding="utf-8")
    (answers / "1700000000000000000-abc-DESKTOP-AB12CD.json").write_text("{}", encoding="utf-8")
    sheet = _read_sheet(answers, "analyst_a", folder.name)
    assert any("sync conflict" in warning for warning in sheet.warnings)


def test_keeping_the_file_moves_the_copy_into_the_conflicts_folder(application):
    _, folder = application
    _make_conflicts(folder)
    before = (folder / "source" / "content.json").read_bytes()
    now = datetime(2026, 12, 10, 9, 30, tzinfo=timezone.utc)
    result = report.resolve_application_conflict(
        folder, "source/content.json", "source/content-DESKTOP-AB12CD.json", "file", now=now)
    assert (folder / "source" / "content.json").read_bytes() == before
    assert not (folder / "source" / "content-DESKTOP-AB12CD.json").exists()
    assert result["backup"] == "source/conflicts/20261210T093000Z-content-DESKTOP-AB12CD.json"
    assert (folder / result["backup"]).read_text(encoding="utf-8") == '{"from": "windows"}'
    assert "source/content.json" not in {row["file"] for row in result["conflicts"]}


def test_keeping_the_copy_puts_it_under_the_file_name_and_keeps_the_old_file(application):
    _, folder = application
    _make_conflicts(folder)
    before = (folder / "source" / "content.json").read_bytes()
    now = datetime(2026, 12, 10, 9, 30, tzinfo=timezone.utc)
    result = report.resolve_application_conflict(
        folder, "source/content.json", "source/content-DESKTOP-AB12CD.json", "copy", now=now)
    assert (folder / "source" / "content.json").read_text(encoding="utf-8") == '{"from": "windows"}'
    assert (folder / result["backup"]).read_bytes() == before
    assert not list((folder / "source" / "conflicts").glob(".*partial"))
    # A second resolve at the same instant never overwrites the first backup.
    result2 = report.resolve_application_conflict(
        folder, "Analyst_CV.pdf", "Analyst_CV-DESKTOP-AB12CD.pdf", "copy", now=now)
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
    ("source/content.json", "source/content-DESKTOP-AB12CD.json", "both"),
    ("../content.json", "../content-DESKTOP-AB12CD.json", "file"),
    ("source/paid_calls.jsonl", "source/paid_calls-DESKTOP-AB12CD.jsonl", "file"),
    ("source/profile_snapshot.json", "source/content-DESKTOP-AB12CD.json", "file"),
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
