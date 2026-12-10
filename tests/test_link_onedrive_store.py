"""scripts/link_onedrive_store.sh and .ps1 (S6): link the store's synced folders into OneDrive.

The shell script runs against temporary folders (macOS/Linux), with a fake HOME whose
``Library/CloudStorage/OneDrive-Personal`` stands in for OneDrive. Failures are injected
by putting a failing ``cp``, ``diff`` or ``ln`` first on PATH. The PowerShell script is
parsed and run on Windows only.
"""
from __future__ import annotations

import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SHELL = ROOT / "scripts" / "link_onedrive_store.sh"
POWERSHELL = ROOT / "scripts" / "link_onedrive_store.ps1"
FOLDERS = ("profiles", "outputs", "applications")

needs_bash = pytest.mark.skipif(os.name == "nt" or not shutil.which("bash"), reason="needs bash (macOS/Linux)")
needs_powershell = pytest.mark.skipif(sys.platform != "win32" or not shutil.which("powershell"),
                                      reason="needs Windows PowerShell")


class Layout:
    def __init__(self, base: Path):
        self.base = base
        self.home = base / "home"
        self.onedrive = self.home / "Library" / "CloudStorage" / "OneDrive-Personal"
        self.onedrive.mkdir(parents=True)
        self.cloud = self.onedrive / "CV Tailor"
        self.store = base / "store"
        (self.store / "cache").mkdir(parents=True)

    def run(self, *args, store=None, cloud=None, cwd=None, fail=()):
        """Run the shell script; ``fail`` names commands that fail when called."""
        env = {**os.environ, "HOME": str(self.home)}
        env.pop("OneDrive", None)
        if fail:
            shims = self.base / "shims"
            shims.mkdir(exist_ok=True)
            for command in fail:
                shim = shims / command
                shim.write_text("#!/bin/sh\necho \"injected failure: $0\" >&2\nexit 1\n", encoding="utf-8")
                shim.chmod(shim.stat().st_mode | stat.S_IXUSR)
            env["PATH"] = f"{shims}{os.pathsep}{env['PATH']}"
        return subprocess.run(
            ["bash", str(SHELL), str(store if store is not None else self.store),
             str(cloud if cloud is not None else self.cloud), *args],
            capture_output=True, text=True, encoding="utf-8", timeout=60, env=env, cwd=cwd)


def snapshot(base: Path) -> list:
    rows = []
    for path in sorted(base.rglob("*")):
        if "shims" in path.parts:
            continue
        kind = "link" if path.is_symlink() else "dir" if path.is_dir() else "file"
        rows.append((str(path.relative_to(base)), kind,
                     os.readlink(path) if kind == "link" else
                     path.read_bytes() if kind == "file" else b""))
    return rows


@pytest.fixture
def layout(tmp_path) -> Layout:
    return Layout(tmp_path)


def put(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


# --- dry run -------------------------------------------------------------------------------

@needs_bash
def test_a_dry_run_changes_nothing_even_with_spaces_and_unicode(tmp_path):
    layout = Layout(tmp_path / "Mein Ordner ü")
    store = tmp_path / "Mein Ordner ü" / "store ✓"
    put(store / "profiles" / "démo" / "profile with spaces.yaml", "name: Zoë\n")
    put(store / "outputs" / "démo" / "2026_café_analyst_1" / "content.json", "{}")
    (store / "applications").mkdir()
    cloud = layout.onedrive / "CV Tailor ü"
    put(cloud / "outputs" / "keep.txt", "already here")  # makes outputs/ a refusal
    before = snapshot(tmp_path)

    result = layout.run(store=store, cloud=cloud)

    assert "Dry run" in result.stdout and "--apply" in result.stdout
    assert "REFUSED" in result.stdout and result.returncode == 1
    assert snapshot(tmp_path) == before


@needs_bash
def test_a_dry_run_of_a_fresh_store_changes_nothing(layout):
    before = snapshot(layout.base)
    result = layout.run()
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Run again with --apply" in result.stdout
    assert snapshot(layout.base) == before


# --- apply -------------------------------------------------------------------------------

@needs_bash
def test_apply_links_missing_folders_and_a_second_run_changes_nothing(layout):
    first = layout.run("--apply")
    assert first.returncode == 0, first.stdout + first.stderr
    for name in FOLDERS:
        assert (layout.store / name).is_symlink()
        assert (layout.store / name).resolve() == (layout.cloud / name).resolve()
    assert not (layout.store / "cache").is_symlink()

    before = snapshot(layout.base)
    second = layout.run("--apply")
    assert second.returncode == 0
    assert "Nothing to do" in second.stdout
    assert snapshot(layout.base) == before


@needs_bash
def test_a_local_folder_with_content_is_copied_verified_backed_up_and_linked(layout):
    put(layout.store / "profiles" / "demo" / "profile.yaml", "name: demo\n")
    (layout.store / "outputs").mkdir()  # empty: simply replaced

    result = layout.run("--apply")

    assert result.returncode == 0, result.stdout + result.stderr
    assert (layout.store / "profiles").is_symlink()
    assert (layout.store / "profiles" / "demo" / "profile.yaml").read_text(encoding="utf-8") == "name: demo\n"
    backups = list((layout.store / ".backups").glob("onedrive-link-*/profiles/demo/profile.yaml"))
    assert len(backups) == 1 and backups[0].read_text(encoding="utf-8") == "name: demo\n"
    assert (layout.store / "outputs").is_symlink()


@needs_bash
@pytest.mark.parametrize("failing", ["cp", "diff", "ln"])
def test_a_failure_after_any_step_leaves_the_store_folder_in_place(layout, failing):
    """Copy fails, the verification fails, or the link fails after the move: the store
    folder is still there with its content (moved back in the last case)."""
    profile = put(layout.store / "profiles" / "demo" / "profile.yaml", "name: demo\n")

    result = layout.run("--apply", fail=[failing])

    assert result.returncode == 1, result.stdout + result.stderr
    assert "FAILED" in result.stdout
    assert (layout.store / "profiles").is_dir() and not (layout.store / "profiles").is_symlink()
    assert profile.read_text(encoding="utf-8") == "name: demo\n"
    backups = list((layout.store / ".backups").glob("onedrive-link-*/profiles"))
    assert backups == []
    if failing == "ln":
        assert "moved back" in result.stdout or "Restored" in result.stdout


@needs_bash
def test_content_on_both_sides_is_refused_and_left_alone(layout):
    put(layout.store / "profiles" / "local.yaml", "local")
    put(layout.cloud / "profiles" / "cloud.yaml", "cloud")
    before = [row for row in snapshot(layout.base) if "profiles" in row[0]]

    result = layout.run("--apply")

    assert result.returncode == 1
    assert "REFUSED" in result.stdout and "both have content" in result.stdout
    assert [row for row in snapshot(layout.base) if "profiles" in row[0]] == before
    assert (layout.store / "outputs").is_symlink()  # the other folders are still linked


@needs_bash
def test_a_broken_link_is_repaired(layout):
    (layout.store / "outputs").symlink_to(layout.base / "gone", target_is_directory=True)

    result = layout.run("--apply")

    assert result.returncode == 0, result.stdout
    assert "repairing" in result.stdout
    assert (layout.store / "outputs").resolve() == (layout.cloud / "outputs").resolve()


@needs_bash
def test_a_link_to_another_folder_with_content_is_refused(layout):
    other = put(layout.base / "Old" / "Candidate profiles" / "profile.yaml", "keep").parent
    (layout.store / "profiles").symlink_to(other, target_is_directory=True)

    result = layout.run("--apply")

    assert result.returncode == 1
    assert "links to another folder with content" in result.stdout
    assert os.readlink(layout.store / "profiles") == str(other)
    assert (other / "profile.yaml").read_text(encoding="utf-8") == "keep"


@needs_bash
def test_a_relative_link_that_works_is_recognised(layout):
    layout.cloud.mkdir()
    (layout.cloud / "profiles").mkdir()
    put(layout.cloud / "profiles" / "p.yaml", "x")
    relative = os.path.relpath(layout.cloud / "profiles", layout.store)
    (layout.store / "profiles").symlink_to(relative, target_is_directory=True)

    result = layout.run("--apply", cwd=layout.home)

    assert result.returncode == 0, result.stdout
    assert "already linked" in result.stdout
    assert os.readlink(layout.store / "profiles") == relative


# --- arguments -----------------------------------------------------------------------------

@needs_bash
def test_relative_arguments_resolve_against_the_current_folder(layout):
    result = layout.run("--apply", store="store",
                        cloud=Path("home/Library/CloudStorage/OneDrive-Personal/CV Tailor"),
                        cwd=layout.base)

    assert result.returncode == 0, result.stdout + result.stderr
    assert (layout.store / "profiles").resolve() == (layout.cloud / "profiles").resolve()


@needs_bash
@pytest.mark.parametrize("flags", [(), ("--apply",)])
def test_a_missing_onedrive_parent_is_refused_and_nothing_is_created(layout, flags):
    mistyped = layout.home / "Library" / "CloudStorage" / "OneDrive-Persnal" / "CV Tailor"
    before = snapshot(layout.base)

    result = layout.run(*flags, cloud=mistyped)

    assert result.returncode == 2
    assert "does not exist" in result.stderr and "signed in" in result.stderr
    assert snapshot(layout.base) == before


@needs_bash
def test_a_folder_outside_onedrive_needs_allow_any_folder(layout):
    elsewhere = layout.base / "Documents" / "CV Tailor"
    elsewhere.parent.mkdir()

    refused = layout.run("--apply", cloud=elsewhere)
    assert refused.returncode == 2 and "not inside OneDrive" in refused.stderr
    assert not elsewhere.exists()

    allowed = layout.run("--apply", "--allow-any-folder", cloud=elsewhere)
    assert allowed.returncode == 0, allowed.stdout + allowed.stderr
    assert (layout.store / "profiles").resolve() == (elsewhere / "profiles").resolve()


@needs_bash
def test_the_onedrive_folder_may_not_resolve_into_the_store(layout):
    alias = layout.onedrive / "alias"
    alias.symlink_to(layout.store, target_is_directory=True)

    for cloud in (alias / "inner", layout.store / ".." / "store" / "inner"):
        result = layout.run("--apply", "--allow-any-folder", cloud=cloud)
        assert result.returncode == 2, cloud
        assert "outside the store" in result.stderr
    assert not (layout.store / "inner").exists()


@needs_bash
def test_usage_errors(layout):
    assert layout.run(store=layout.base / "missing").returncode == 2
    assert subprocess.run(["bash", str(SHELL), str(layout.store)], capture_output=True).returncode == 2
    put(layout.onedrive / "a file", "x")
    assert layout.run(cloud=layout.onedrive / "a file").returncode == 2


# --- PowerShell (Windows) --------------------------------------------------------------------

@needs_powershell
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


def run_powershell(layout: Layout, *flags, store=None, cloud=None, cwd=None):
    env = {**os.environ, "OneDrive": str(layout.onedrive)}
    env.pop("OneDriveConsumer", None)
    env.pop("OneDriveCommercial", None)
    return subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
         str(POWERSHELL), "-Store", str(store if store is not None else layout.store),
         "-OneDrive", str(cloud if cloud is not None else layout.cloud), *flags],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        env=env, cwd=cwd)


@needs_powershell
def test_the_powershell_script_makes_junctions_and_is_idempotent(layout):
    dry = run_powershell(layout)
    assert dry.returncode == 0, dry.stdout + dry.stderr
    assert not (layout.store / "profiles").exists()

    applied = run_powershell(layout, "-Apply")
    assert applied.returncode == 0, applied.stdout + applied.stderr
    for name in FOLDERS:
        assert (layout.store / name).is_junction() or (layout.store / name).is_symlink()
    again = run_powershell(layout, "-Apply")
    assert "Nothing to do" in again.stdout, again.stdout + again.stderr


@needs_powershell
def test_the_powershell_script_moves_content_and_accepts_relative_paths(layout):
    put(layout.store / "profiles" / "demo" / "profile.yaml", "name: demo\n")

    result = run_powershell(layout, "-Apply", store="store",
                            cloud=Path("home/Library/CloudStorage/OneDrive-Personal/CV Tailor"),
                            cwd=layout.base)

    assert result.returncode == 0, result.stdout + result.stderr
    assert (layout.cloud / "profiles" / "demo" / "profile.yaml").is_file()
    assert (layout.store / "profiles" / "demo" / "profile.yaml").read_text(encoding="utf-8") == "name: demo\n"
    assert list((layout.store / ".backups").glob("onedrive-link-*/profiles/demo/profile.yaml"))


@needs_powershell
def test_the_powershell_script_refuses_a_missing_onedrive_parent(layout):
    mistyped = layout.onedrive.parent / "OneDrive-Persnal" / "CV Tailor"
    for flags in ((), ("-Apply",)):
        result = run_powershell(layout, *flags, cloud=mistyped)
        assert result.returncode == 2, result.stdout + result.stderr
    assert not mistyped.parent.exists()
