"""``cvtailor store doctor`` (S6, F10): read-only checks of a store synced through OneDrive.

Synthetic stores in temporary folders only (S1's ``linked_store_support``); platform
details such as stat flags, the registry and environment variables are faked, so every
check runs on any host.
"""
from __future__ import annotations

import os
import shutil
import stat
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from linked_store_support import build_store, link_directory
from services import store_doctor
from services.store_doctor import (
    FAIL, OK, WARN, Host, StoreCheck, _Folder, check_office_paths, check_path_length, check_tex, check_version,
    has_linked_folder, is_conflict_copy, is_online_only, iter_entries, known_devices, link_kind,
    looks_like_onedrive,
    run_checks,
)

NO_TEX = lambda: "pdflatex"  # noqa: E731 -- the TeX check is tested on its own below


def git_ok(*_args, **_kwargs):
    return SimpleNamespace(returncode=0, stdout="0123456789ab\n")


def host(tmp_path, **overrides) -> Host:
    values = dict(platform="darwin", env={}, home=tmp_path / "home",
                  long_paths_enabled=lambda: None)
    values.update(overrides)
    return Host(**values)


def checks_by_name(checks) -> dict:
    return {check.name: check for check in checks}


def doctor(store, tmp_path, **kwargs):
    kwargs.setdefault("host", host(tmp_path))
    return checks_by_name(run_checks(store, tmp_path, find_compiler=NO_TEX, git_run=git_ok, **kwargs))


def fake_stat(info, **extra):
    """A copy of a real ``lstat`` result with extra attributes (flags the host lacks)."""
    fields = {name: getattr(info, name) for name in dir(info) if name.startswith("st_")}
    fields.update(extra)
    return SimpleNamespace(**fields)


# --- links ---------------------------------------------------------------------------------

def test_link_kind_tells_links_folders_files_and_missing_entries_apart(tmp_path):
    (tmp_path / "plain").mkdir()
    (tmp_path / "file.txt").write_text("x", encoding="utf-8")
    kind = link_directory(tmp_path / "link", tmp_path / "target")

    assert link_kind(tmp_path / "link") == kind
    assert link_kind(tmp_path / "plain") == "folder"
    assert link_kind(tmp_path / "file.txt") == "file"
    assert link_kind(tmp_path / "nothing") == "missing"


def test_link_kind_recognises_a_windows_directory_junction():
    junction = SimpleNamespace(st_mode=stat.S_IFDIR | 0o755, st_file_attributes=0x10 | 0x400,
                               st_reparse_tag=0xA0000003)
    other_reparse = SimpleNamespace(st_mode=stat.S_IFDIR | 0o755, st_file_attributes=0x10 | 0x400,
                                    st_reparse_tag=0x9000001A)  # a OneDrive placeholder folder

    assert link_kind(Path("x"), lambda _: junction) == "junction"
    assert link_kind(Path("x"), lambda _: other_reparse) == "folder"


@pytest.mark.parametrize("target, expected", [
    ("/Users/alex/Library/CloudStorage/OneDrive-Personal/CV Tailor/Profiles", True),
    ("/Users/alex/Library/CloudStorage/OneDrive-Contoso/CV", True),
    ("/Users/alex/Documents/CV Tailor/Profiles", False),
    ("/Volumes/Backup/onedrive copy/CV", True),  # any folder named like OneDrive
])
def test_onedrive_locations_on_macos(target, expected):
    mac = Host(platform="darwin", env={}, home=Path("/Users/alex"))
    assert looks_like_onedrive(target, mac) is expected


@pytest.mark.parametrize("target, expected", [
    (r"C:\Users\alex\OneDrive\CV Tailor\Profiles", True),
    (r"c:\users\alex\onedrive\cv tailor", True),          # case-insensitive
    (r"D:\Work Sync\CV Tailor", True),                    # %OneDriveCommercial%
    (r"D:\Dropbox\CV Tailor", False),
])
def test_onedrive_locations_on_windows(target, expected):
    windows = Host(platform="win32", home=Path("/unused"), env={
        "OneDrive": r"C:\Users\alex\OneDrive", "OneDriveCommercial": r"D:\Work Sync"})
    assert looks_like_onedrive(target, windows) is expected


# --- online-only files ---------------------------------------------------------------------

def test_online_only_flags_on_each_platform():
    assert is_online_only(SimpleNamespace(st_flags=store_doctor.SF_DATALESS), windows=False)
    assert not is_online_only(SimpleNamespace(st_flags=0), windows=False)
    assert not is_online_only(SimpleNamespace(), windows=False)
    for attribute in (0x1000, 0x40000, 0x400000):  # OFFLINE, RECALL_ON_OPEN, RECALL_ON_DATA_ACCESS
        assert is_online_only(SimpleNamespace(st_file_attributes=0x20 | attribute), windows=True)
    assert not is_online_only(SimpleNamespace(st_file_attributes=0x20 | 0x80000), windows=True)  # pinned


@pytest.mark.parametrize("platform, flag", [
    ("darwin", {"st_flags": store_doctor.SF_DATALESS}),
    ("win32", {"st_file_attributes": 0x400000}),
])
def test_online_only_files_are_reported_with_the_keep_on_device_advice(tmp_path, platform, flag):
    store = build_store(tmp_path, linked=True)

    def lstat(path):
        info = os.lstat(path)
        return fake_stat(info, **flag) if path.endswith("profile.yaml") else fake_stat(info)

    checks = doctor(store, tmp_path, host=host(tmp_path, platform=platform, lstat=lstat))

    assert checks["on device"].status == WARN
    assert "2 file(s)" in checks["on device"].detail
    assert "Always keep on this device" in checks["on device"].fix


# --- conflict copies -----------------------------------------------------------------------

def test_conflict_copies_of_onedrive_and_syncthing_are_found(tmp_path):
    for name in ("content.json", "content-DESKTOP-AB12CD3.json", "CV.pdf", "CV-MacBook-Pro.pdf",
                 "notes.sync-conflict-20261210-101010-ABCDEFG.md", "letter-upload.pdf",
                 "cv-final.pdf", "profile.yaml", "profile-Studio.yaml"):
        (tmp_path / name).write_text("x", encoding="utf-8")
    devices = {"macbook-pro"}

    assert is_conflict_copy(tmp_path / "content-DESKTOP-AB12CD3.json")  # default Windows name
    assert is_conflict_copy(tmp_path / "CV-MacBook-Pro.pdf", devices)    # a known device
    assert is_conflict_copy(tmp_path / "notes.sync-conflict-20261210-101010-ABCDEFG.md")
    assert not is_conflict_copy(tmp_path / "content.json", devices)
    assert not is_conflict_copy(tmp_path / "letter-upload.pdf", devices)  # no letter.pdf next to it
    assert not is_conflict_copy(tmp_path / "cv-final.pdf", devices)       # "final" is no device
    assert not is_conflict_copy(tmp_path / "profile-Studio.yaml", devices)
    assert is_conflict_copy(tmp_path / "profile-Studio.yaml", {"studio"})


def test_folders_are_never_conflict_copies(tmp_path):
    (tmp_path / "demo").mkdir()
    (tmp_path / "demo-DESKTOP-AB12CD3").mkdir()
    assert not is_conflict_copy(tmp_path / "demo-DESKTOP-AB12CD3", is_dir=True)


def test_known_devices_include_this_machine_and_the_heartbeats(tmp_path):
    (tmp_path / ".cvtailor-devices").mkdir()
    (tmp_path / ".cvtailor-devices" / "Studio.json").write_text("{}", encoding="utf-8")

    devices = known_devices(tmp_path, hostname="MacBook-Pro.local")

    assert {"macbook-pro", "macbook-pro.local", "studio"} <= devices
    assert known_devices(tmp_path / "missing", hostname="") == set()


def test_the_doctor_counts_conflict_copies_and_hides_their_paths_by_default(tmp_path):
    store = build_store(tmp_path, linked=True)
    folder = store / "profiles" / "analyst_a"
    shutil.copy2(folder / "profile.yaml", folder / "profile-DESKTOP-AB12CD3.yaml")

    checks = doctor(store, tmp_path)
    lines = store_doctor.format_report(checks.values(), show_paths=False)
    shown = store_doctor.format_report(checks.values(), show_paths=True)

    assert checks["conflicts"].status == WARN
    assert "1 sync conflict" in checks["conflicts"].detail
    assert not any("DESKTOP-AB12CD3" in line for line in lines)
    assert any("profile-DESKTOP-AB12CD3.yaml" in line for line in shown)


# --- the whole report ----------------------------------------------------------------------

def test_a_healthy_linked_store_passes_and_names_folders_in_words(tmp_path):
    store = build_store(tmp_path, linked=True)
    checks = doctor(store, tmp_path)

    assert {c.status for c in checks.values()} == {OK}
    assert "into OneDrive" in checks["profiles"].detail
    assert "All 3 synced folders are linked" in checks["sync"].detail
    text = "\n".join(store_doctor.format_report(checks.values(), show_paths=False))
    assert str(tmp_path) not in text
    assert "path length" not in checks  # Windows only


def test_show_paths_prints_where_each_link_points(tmp_path):
    store = build_store(tmp_path, linked=True)
    checks = doctor(store, tmp_path, show_paths=True)

    assert "Candidate profiles" in checks["profiles"].detail
    assert "Generated applications" in checks["outputs"].detail


def test_a_plain_store_is_reported_as_not_synced(tmp_path):
    store = build_store(tmp_path, linked=False)
    checks = doctor(store, tmp_path)

    assert checks["profiles"].status == OK and "not synced" in checks["profiles"].detail
    assert checks["applications"].status == WARN  # not created yet
    assert checks["sync"].status == OK and "not synced" in checks["sync"].detail
    assert "on device" not in checks  # nothing synced to scan
    assert not has_linked_folder(store)


def test_a_partly_linked_store_warns(tmp_path):
    store = tmp_path / "store"
    (store / "profiles").mkdir(parents=True)
    link_directory(store / "outputs", tmp_path / "OneDrive" / "Apps")

    checks = doctor(store, tmp_path)

    assert checks["sync"].status == WARN
    assert "Profiles folder" in checks["sync"].detail
    assert has_linked_folder(store)


def test_a_broken_link_fails(tmp_path):
    store = build_store(tmp_path, linked=True)
    shutil.rmtree(tmp_path / "OneDrive" / "CV Tailor" / "Archive")

    checks = doctor(store, tmp_path)

    assert checks["applications"].status == FAIL
    assert "does not exist" in checks["applications"].detail
    assert str(tmp_path) not in checks["applications"].detail


def test_a_link_to_another_cloud_folder_warns(tmp_path):
    store = tmp_path / "store"
    store.mkdir()
    for name in ("profiles", "outputs", "applications"):
        link_directory(store / name, tmp_path / "Elsewhere" / name)

    checks = doctor(store, tmp_path)

    assert checks["profiles"].status == WARN
    assert "does not look like OneDrive" in checks["profiles"].detail


def test_a_missing_store_fails_and_skips_the_folder_checks(tmp_path):
    checks = doctor(tmp_path / "nowhere", tmp_path)

    assert checks["store"].status == FAIL
    assert "profiles" not in checks
    assert "tex" in checks and "version" in checks


def test_the_doctor_never_writes(tmp_path):
    store = build_store(tmp_path, linked=True)
    (store / "profiles" / "analyst_a" / "profile-PC.yaml").write_text("x", encoding="utf-8")

    def snapshot():
        return sorted((str(p), p.stat().st_mtime_ns) for p in tmp_path.rglob("*"))

    before = snapshot()
    doctor(store, tmp_path, host=host(tmp_path, platform="win32", long_paths_enabled=lambda: False))
    assert snapshot() == before


def test_the_walk_never_enters_a_junction_inside_a_synced_folder(tmp_path):
    (tmp_path / "inner" / "deep").mkdir(parents=True)
    (tmp_path / "inner" / "deep" / "file.txt").write_text("x", encoding="utf-8")
    (tmp_path / "plain").mkdir()
    (tmp_path / "plain" / "seen.txt").write_text("x", encoding="utf-8")

    def lstat(path):
        info = os.lstat(path)
        if Path(path).name == "inner":  # pretend it is a junction (Windows)
            return fake_stat(info, st_file_attributes=0x10 | 0x400, st_reparse_tag=0xA0000003)
        return info

    names = {path.name for path, _ in iter_entries(tmp_path, lstat)}

    assert {"inner", "plain", "seen.txt"} <= names
    assert "deep" not in names and "file.txt" not in names


# --- Windows path length -------------------------------------------------------------------

def outputs_at(target: str) -> list:
    return [_Folder("outputs", "Applications folder", Path("store/outputs"), "junction", target)]


def test_short_windows_paths_pass():
    windows = Host(platform="win32", env={}, long_paths_enabled=lambda: False)
    check = check_path_length(90, outputs_at(r"C:\Users\a\OneDrive\CV"), windows, False)
    assert check.status == OK
    assert "Windows long paths are off" in check.detail


def test_long_windows_paths_fail_without_long_path_support():
    windows = Host(platform="win32", env={}, long_paths_enabled=lambda: False)
    check = check_path_length(275, outputs_at(r"C:\Users\a\OneDrive\CV"), windows, False)
    assert check.status == FAIL
    assert "LongPathsEnabled" in check.fix


def test_a_deep_onedrive_base_warns_before_new_applications_pass_the_limit():
    windows = Host(platform="win32", env={}, long_paths_enabled=lambda: False)
    deep = "C:\\Users\\a\\OneDrive - Contoso\\" + "x" * 100
    check = check_path_length(120, outputs_at(deep), windows, False)
    assert check.status == WARN


def test_long_paths_with_support_enabled_still_warn_about_miktex():
    windows = Host(platform="win32", env={}, long_paths_enabled=lambda: True)
    check = check_path_length(275, outputs_at(r"C:\Users\a\OneDrive\CV"), windows, False)
    assert check.status == WARN
    assert "MiKTeX" in check.detail


def test_the_windows_report_includes_the_path_length(tmp_path):
    store = build_store(tmp_path, linked=True)
    checks = doctor(store, tmp_path, host=host(tmp_path, platform="win32",
                                               long_paths_enabled=lambda: True))
    assert "path length" in checks
    assert "Windows long paths are enabled" in checks["path length"].detail


# --- F10: documents Word or Acrobat may not open ------------------------------------------

def test_a_document_over_218_characters_is_named_in_words(tmp_path):
    store = build_store(tmp_path, linked=True)
    job = "2026_acme_data_analyst_1765360000000"
    folder = store / "outputs" / "analyst_a" / job / ("deep_" + "x" * 200)
    folder.mkdir(parents=True)
    (folder / "2026_CV_alex_sample_data_analyst.pdf").write_bytes(b"%PDF-")
    (folder / "notes.json").write_text("{}", encoding="utf-8")  # not a document: never listed
    checks = doctor(store, tmp_path, host=host(tmp_path, platform="win32", long_paths_enabled=lambda: True))
    check = checks["office paths"]
    assert check.status == WARN
    assert "Word or Acrobat may not open this file from here" in check.detail
    assert "\u201c2026 acme data analyst\u201d" in check.detail and "PDF" in check.detail
    assert str(tmp_path) not in check.detail and "deep_" not in check.detail
    assert len(check.paths) == 1 and check.paths[0].endswith(".pdf")
    assert "--show-paths" in check.fix


def test_short_document_paths_pass_and_the_check_is_windows_only(tmp_path):
    store = build_store(tmp_path, linked=True)
    (store / "outputs" / "analyst_a" / "2026_acme_1765360000000").mkdir(parents=True)
    (store / "outputs" / "analyst_a" / "2026_acme_1765360000000" / "cv.pdf").write_bytes(b"%PDF-")
    windows = doctor(store, tmp_path, host=host(tmp_path, platform="win32", long_paths_enabled=lambda: True))
    if len(str(tmp_path / "OneDrive" / "CV Tailor")) + 1 + 150 - len("outputs/") <= 218:
        assert windows["office paths"].status == OK
    assert "office paths" not in doctor(store, tmp_path)


def test_a_deep_onedrive_base_warns_that_new_applications_may_not_open():
    deep = "C:\\Users\\a\\OneDrive - Contoso\\" + "x" * 80
    assert check_office_paths([], outputs_at(deep)).status == WARN
    assert "A new application may reach" in check_office_paths([], outputs_at(deep)).detail
    assert check_office_paths([], outputs_at("C:\\OneDrive\\CV")).status == OK


def test_the_projection_uses_the_150_character_budget():
    check = check_path_length(90, outputs_at("C:\\OneDrive\\CV"), Host(platform="win32", env={},
                              long_paths_enabled=lambda: True), False)
    assert f"may reach {len('C:/OneDrive/CV') + 1 + 150 - len('outputs/')}" in check.detail


def test_the_registry_is_not_read_off_windows(monkeypatch):
    monkeypatch.setattr(store_doctor.sys, "platform", "darwin")
    assert store_doctor.read_long_paths_enabled() is None


# --- TeX and version -----------------------------------------------------------------------

def test_a_missing_pdf_compiler_fails():
    def missing():
        raise FileNotFoundError("pdflatex")

    assert check_tex(missing).status == FAIL
    assert check_tex(lambda: "/usr/bin/pdflatex").status == OK
    assert "/usr/bin" not in check_tex(lambda: "/usr/bin/pdflatex").detail


def test_the_tex_lookup_never_constructs_the_renderer(tmp_path, monkeypatch):
    """LaTeXRenderer.__init__ creates folders; the doctor must not call it."""
    from renderers import latex_renderer

    def refuse(*_args, **_kwargs):
        raise AssertionError("the store doctor constructed LaTeXRenderer")

    monkeypatch.setattr(latex_renderer.LaTeXRenderer, "__init__", refuse)
    monkeypatch.setenv("LATEX_COMPILER", "/opt/tex/bin/pdflatex")
    monkeypatch.chdir(tmp_path)

    assert check_tex().status == OK
    assert list(tmp_path.iterdir()) == []


def test_the_version_is_the_git_commit_or_unknown(tmp_path):
    assert "0123456789ab" in check_version(tmp_path, git_ok).detail

    def no_git(*_args, **_kwargs):
        raise FileNotFoundError("git")

    assert check_version(tmp_path, no_git).status == WARN
    failed = lambda *a, **k: SimpleNamespace(returncode=128, stdout="")  # noqa: E731
    assert check_version(tmp_path, failed).status == WARN


# --- the CLI -------------------------------------------------------------------------------

@pytest.fixture
def no_tex_lookup(monkeypatch):
    monkeypatch.setattr(store_doctor, "check_tex",
                        lambda *_a, **_k: StoreCheck("tex", OK, "The PDF compiler (pdflatex) is found."))


def test_cli_store_doctor_exits_zero_on_a_healthy_store(linked_store, no_tex_lookup, capsys):
    from cli.main import main

    assert main(["store", "doctor"]) == 0
    out = capsys.readouterr().out
    assert "Profiles folder" in out
    assert str(linked_store.parent) not in out
    assert "--show-paths" in out


def test_cli_store_doctor_exits_one_on_a_failure(linked_store, no_tex_lookup, capsys):
    from cli.main import main

    shutil.rmtree(linked_store.parent / "OneDrive" / "CV Tailor" / "Archive")
    assert main(["--json", "store", "doctor"]) == 1
    assert '"failed": 1' in capsys.readouterr().out


def test_the_main_doctor_points_at_the_store_doctor_for_a_linked_store(linked_store):
    from cli.commands.doctor import check_sync

    config = SimpleNamespace(store=SimpleNamespace(root=linked_store))
    assert "cvtailor store doctor" in check_sync(config).detail
    plain = SimpleNamespace(store=SimpleNamespace(root=linked_store.parent / "plain"))
    assert check_sync(plain) is None
