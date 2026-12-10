"""scripts/link_onedrive_store.sh and .ps1 (S6): link the store's synced folders into OneDrive.

The shell script runs against temporary folders (macOS/Linux). The PowerShell script is
parsed on Windows, the way the other ``.ps1`` scripts are checked.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SHELL = ROOT / "scripts" / "link_onedrive_store.sh"
POWERSHELL = ROOT / "scripts" / "link_onedrive_store.ps1"
FOLDERS = ("profiles", "outputs", "applications")

needs_bash = pytest.mark.skipif(os.name == "nt" or not shutil.which("bash"), reason="needs bash (macOS/Linux)")


def link(store: Path, cloud: Path, *flags: str) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", str(SHELL), str(store), str(cloud), *flags],
                          capture_output=True, text=True, encoding="utf-8", timeout=60)


def snapshot(base: Path) -> list:
    rows = []
    for path in sorted(base.rglob("*")):
        kind = "link" if path.is_symlink() else "dir" if path.is_dir() else "file"
        rows.append((str(path.relative_to(base)), kind,
                     os.readlink(path) if kind == "link" else
                     path.read_text(encoding="utf-8") if kind == "file" else ""))
    return rows


@pytest.fixture
def layout(tmp_path):
    store = tmp_path / "store"
    (store / "cache").mkdir(parents=True)
    return store, tmp_path / "Cloud" / "CV Tailor"


@needs_bash
def test_dry_run_is_the_default_and_changes_nothing(layout):
    store, cloud = layout
    (store / "profiles" / "demo").mkdir(parents=True)
    (store / "profiles" / "demo" / "profile.yaml").write_text("name: demo\n", encoding="utf-8")
    before = snapshot(store.parent)

    result = link(store, cloud)

    assert result.returncode == 0, result.stderr
    assert "Dry run" in result.stdout and "--apply" in result.stdout
    assert snapshot(store.parent) == before


@needs_bash
def test_apply_links_missing_folders_and_a_second_run_changes_nothing(layout):
    store, cloud = layout

    first = link(store, cloud, "--apply")
    assert first.returncode == 0, first.stdout + first.stderr
    for name in FOLDERS:
        assert (store / name).is_symlink()
        assert (store / name).resolve() == (cloud / name).resolve()
    assert (store / "cache").is_dir() and not (store / "cache").is_symlink()

    before = snapshot(store.parent)
    second = link(store, cloud, "--apply")
    assert second.returncode == 0
    assert "Nothing to do" in second.stdout
    assert snapshot(store.parent) == before


@needs_bash
def test_a_local_folder_with_content_is_backed_up_and_copied_into_onedrive(layout):
    store, cloud = layout
    profile = store / "profiles" / "demo" / "profile.yaml"
    profile.parent.mkdir(parents=True)
    profile.write_text("name: demo\n", encoding="utf-8")
    (store / "outputs").mkdir()  # empty: simply replaced

    result = link(store, cloud, "--apply")

    assert result.returncode == 0, result.stdout + result.stderr
    assert (store / "profiles").is_symlink()
    assert (store / "profiles" / "demo" / "profile.yaml").read_text(encoding="utf-8") == "name: demo\n"
    backups = list((store / ".backups").glob("onedrive-link-*/profiles/demo/profile.yaml"))
    assert len(backups) == 1 and backups[0].read_text(encoding="utf-8") == "name: demo\n"
    assert (store / "outputs").is_symlink()


@needs_bash
def test_content_on_both_sides_is_refused_and_left_alone(layout):
    store, cloud = layout
    (store / "profiles").mkdir()
    (store / "profiles" / "local.yaml").write_text("local", encoding="utf-8")
    (cloud / "profiles").mkdir(parents=True)
    (cloud / "profiles" / "cloud.yaml").write_text("cloud", encoding="utf-8")
    before = [row for row in snapshot(store.parent) if "profiles" in row[0]]

    result = link(store, cloud, "--apply")

    assert result.returncode == 1
    assert "REFUSED" in result.stdout and "both have content" in result.stdout
    assert [row for row in snapshot(store.parent) if "profiles" in row[0]] == before
    assert (store / "outputs").is_symlink()  # the other folders are still linked


@needs_bash
def test_a_broken_link_is_repaired_without_touching_anything_else(layout, tmp_path):
    store, cloud = layout
    (store / "outputs").symlink_to(tmp_path / "gone", target_is_directory=True)

    result = link(store, cloud, "--apply")

    assert result.returncode == 0, result.stdout
    assert "repairing" in result.stdout
    assert (store / "outputs").resolve() == (cloud / "outputs").resolve()


@needs_bash
def test_a_link_to_another_folder_with_content_is_refused(layout, tmp_path):
    store, cloud = layout
    other = tmp_path / "Old OneDrive" / "Candidate profiles"
    other.mkdir(parents=True)
    (other / "profile.yaml").write_text("keep", encoding="utf-8")
    (store / "profiles").symlink_to(other, target_is_directory=True)

    result = link(store, cloud, "--apply")

    assert result.returncode == 1
    assert "links to another folder with content" in result.stdout
    assert os.readlink(store / "profiles") == str(other)
    assert (other / "profile.yaml").read_text(encoding="utf-8") == "keep"


@needs_bash
def test_usage_errors(layout, tmp_path):
    store, cloud = layout
    assert link(tmp_path / "missing", cloud).returncode == 2
    assert link(store, store / "inside").returncode == 2
    assert subprocess.run(["bash", str(SHELL), str(store)], capture_output=True).returncode == 2


@pytest.mark.skipif(sys.platform != "win32" or not shutil.which("powershell"), reason="needs Windows PowerShell")
def test_the_powershell_script_parses_without_errors():
    path = str(POWERSHELL).replace("'", "''")
    command = (
        "$errors = $null; "
        f"[System.Management.Automation.Language.Parser]::ParseFile('{path}', [ref]$null, [ref]$errors) | Out-Null; "
        "if ($errors) { $errors | ForEach-Object { $_.ToString() }; exit 1 }"
    )
    result = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", command],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.skipif(sys.platform != "win32" or not shutil.which("powershell"), reason="needs Windows PowerShell")
def test_the_powershell_script_makes_junctions_and_is_idempotent(layout):
    store, cloud = layout

    def run(*flags):
        return subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
             str(POWERSHELL), "-Store", str(store), "-OneDrive", str(cloud), *flags],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)

    dry = run()
    assert dry.returncode == 0, dry.stdout + dry.stderr
    assert not (store / "profiles").exists()
    applied = run("-Apply")
    assert applied.returncode == 0, applied.stdout + applied.stderr
    for name in FOLDERS:
        assert (store / name).is_junction() or (store / name).is_symlink()
    again = run("-Apply")
    assert "Nothing to do" in again.stdout


def test_both_scripts_are_dry_run_by_default_and_never_delete_recursively():
    shell = SHELL.read_text(encoding="utf-8")
    powershell = POWERSHELL.read_text(encoding="utf-8")
    assert "apply=0" in shell and "rm -r" not in shell and "rm -rf" not in shell
    assert "[switch]$Apply" in powershell and "-Recurse -Force" not in powershell.replace(
        "Copy-Item -Destination $want -Recurse -Force", "")
