"""scripts/mac_gui.sh and scripts/install_mac_shortcuts.sh (docs/SHORTCUTS.md).

Static checks run everywhere. The runtime checks need bash and a POSIX system; they run the
real scripts against a throwaway HOME and a throwaway project folder, never the real home
directory, and never start a server.
"""
from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = ROOT / "scripts" / "mac_gui.sh"
INSTALLER = ROOT / "scripts" / "install_mac_shortcuts.sh"
BASH = shutil.which("bash")
posix_only = pytest.mark.skipif(sys.platform == "win32" or not BASH, reason="needs bash on a POSIX system")

BEGIN = "# >>> cv-tailor >>>"
END = "# <<< cv-tailor <<<"
ALIASES = ("cvstart", "cvstop", "cvstatus", "cvrestart", "cvopen")


# --- static checks -------------------------------------------------------------------


@pytest.mark.parametrize("script", [LAUNCHER, INSTALLER], ids=lambda p: p.name)
def test_scripts_are_strict_portable_bash(script):
    text = script.read_text(encoding="utf-8")
    assert text.startswith("#!/bin/bash\n")
    assert "set -euo pipefail" in text
    assert "streamlit" not in text.lower() and "legacy-ui" not in text
    assert "/Users/" not in text and "/home/" not in text, "no user-specific paths"
    assert 'BASH_SOURCE[0]' in text, "the project root is derived from the script location"


@pytest.mark.parametrize("script", [LAUNCHER, INSTALLER], ids=lambda p: p.name)
@posix_only
def test_scripts_parse(script):
    result = subprocess.run([BASH, "-n", str(script)], capture_output=True, text=True, encoding="utf-8")
    assert result.returncode == 0, result.stderr


@posix_only
def test_scripts_are_executable_in_git():
    if not (ROOT / ".git").exists() or not shutil.which("git"):
        pytest.skip("not a git checkout")
    listing = subprocess.run(["git", "ls-files", "-s", "scripts/mac_gui.sh", "scripts/install_mac_shortcuts.sh"],
                             cwd=ROOT, capture_output=True, text=True, encoding="utf-8").stdout
    if not listing:
        pytest.skip("scripts not tracked yet")
    assert all(line.startswith("100755") for line in listing.splitlines()), listing


def test_launcher_matches_how_start_py_runs_the_backend():
    text = LAUNCHER.read_text(encoding="utf-8")
    assert "-m uvicorn main:app" in text and '--app-dir "$BACKEND_DIR"' in text
    assert "--host 127.0.0.1" in text
    assert "BACKEND_PORT" in text and "load_dotenv" in text
    assert "/health" in text and "/app/" in text
    assert "docs/MAC_SETUP.md" in text
    for action in ("start", "stop", "status", "restart"):
        assert f"{action})" in text


def test_installer_manages_a_marked_block_with_the_documented_aliases():
    text = INSTALLER.read_text(encoding="utf-8")
    assert BEGIN in text and END in text
    for name in ALIASES:
        assert f"alias {name}=" in text
    assert "legacy" in text, "the old cvlegacy alias is removed by the cleanup pattern"
    assert "--uninstall" in text and "--dry-run" in text


# --- runtime: the installer, against a throwaway HOME --------------------------------


def run_installer(home: Path, *flags: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "HOME": str(home)}
    return subprocess.run([BASH, str(INSTALLER), *flags], env=env, capture_output=True, text=True, encoding="utf-8", timeout=60)


def tree(home: Path) -> dict[str, bytes]:
    return {str(p.relative_to(home)): p.read_bytes() for p in sorted(home.rglob("*")) if p.is_file()}


@pytest.fixture()
def home(tmp_path):
    folder = tmp_path / "home"
    folder.mkdir()
    return folder


OLD_ZSHRC = (
    "export PATH=\"$HOME/bin:$PATH\"\n"
    "alias ll='ls -l'\n"
    "alias cvstart='\"/old/place/scripts/mac_gui.sh\" start'\n"
    "alias cvlegacy='\"/old/place/scripts/mac_gui.sh\" start --legacy-ui'\n"
    "alias cvother='echo kept'\n"
    "# >>> cv-tailor shortcuts >>>\n"
    "alias cvstop='\"/old/place/scripts/mac_gui.sh\" stop'\n"
    "# <<< cv-tailor shortcuts <<<\n"
)


@posix_only
def test_install_writes_desktop_files_and_one_alias_block(home):
    result = run_installer(home)
    assert result.returncode == 0, result.stderr
    desktop = home / "Desktop"
    for name in ("CV Tailor.command", "Stop CV Tailor.command"):
        file = desktop / name
        assert file.is_file() and os.access(file, os.X_OK)
        assert str(LAUNCHER) in file.read_text(encoding="utf-8")
    assert (desktop / "Stop CV Tailor.command").read_text(encoding="utf-8").rstrip().endswith("stop")
    assert not (desktop / "CV Tailor (legacy UI).command").exists()
    zshrc = (home / ".zshrc").read_text(encoding="utf-8")
    assert zshrc.count(BEGIN) == 1 and zshrc.count(END) == 1
    for name in ALIASES:
        assert f"alias {name}='" in zshrc
    assert "cvlegacy" not in zshrc and "streamlit" not in zshrc.lower()


@posix_only
def test_install_twice_is_idempotent_and_migrates_old_lines(home):
    (home / "Desktop").mkdir()
    (home / "Desktop" / "CV Tailor (legacy UI).command").write_text("#!/bin/bash\n", encoding="utf-8")
    (home / ".zshrc").write_text(OLD_ZSHRC, encoding="utf-8")
    assert run_installer(home).returncode == 0
    first = tree(home)
    assert run_installer(home).returncode == 0
    assert tree(home) == first
    zshrc = (home / ".zshrc").read_text(encoding="utf-8")
    assert zshrc.count(BEGIN) == 1
    assert "export PATH" in zshrc and "alias ll=" in zshrc and "alias cvother=" in zshrc
    assert "/old/place" not in zshrc and "cvlegacy" not in zshrc
    assert "cv-tailor shortcuts" not in zshrc
    assert not (home / "Desktop" / "CV Tailor (legacy UI).command").exists()


@posix_only
def test_dry_run_writes_nothing(home):
    (home / ".zshrc").write_text(OLD_ZSHRC, encoding="utf-8")
    before = tree(home)
    for flags in (("--dry-run",), ("--dry-run", "--uninstall")):
        result = run_installer(home, *flags)
        assert result.returncode == 0, result.stderr
        assert "[dry run]" in result.stdout
        assert tree(home) == before
        assert not (home / "Desktop").exists()


@posix_only
def test_uninstall_removes_the_block_and_the_files_but_keeps_other_lines(home):
    (home / ".zshrc").write_text("alias ll='ls -l'\n", encoding="utf-8")
    assert run_installer(home).returncode == 0
    result = run_installer(home, "--uninstall")
    assert result.returncode == 0, result.stderr
    zshrc = (home / ".zshrc").read_text(encoding="utf-8")
    assert BEGIN not in zshrc and END not in zshrc and "cvstart" not in zshrc
    assert "alias ll='ls -l'" in zshrc
    assert not list((home / "Desktop").glob("*.command"))
    again = run_installer(home, "--uninstall")  # nothing left to remove: still fine
    assert again.returncode == 0


@posix_only
def test_unknown_flag_is_refused(home):
    assert run_installer(home, "--bogus").returncode == 2


# --- runtime: the launcher, in a throwaway project folder -----------------------------


@pytest.fixture()
def project(tmp_path):
    """A minimal checkout: the real launcher, and a .venv whose python is the test interpreter."""
    pytest.importorskip("dotenv")
    folder = tmp_path / "proj"
    (folder / "scripts").mkdir(parents=True)
    shutil.copy2(LAUNCHER, folder / "scripts" / "mac_gui.sh")
    (folder / "backend").mkdir()
    (folder / ".venv" / "bin").mkdir(parents=True)
    fake_python = folder / ".venv" / "bin" / "python"
    fake_python.write_text(f'#!/bin/bash\nexec "{sys.executable}" "$@"\n', encoding="utf-8")
    fake_python.chmod(0o755)
    return folder


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def run_launcher(project: Path, *args: str, port: int | None = None) -> subprocess.CompletedProcess:
    env = {**os.environ, "BACKEND_PORT": str(port or free_port())}
    return subprocess.run([BASH, str(project / "scripts" / "mac_gui.sh"), *args], env=env,
                          capture_output=True, text=True, encoding="utf-8", timeout=60)


@posix_only
def test_status_with_nothing_running_returns_cleanly(project):
    result = run_launcher(project, "status")
    assert result.returncode == 0, result.stderr
    assert "is stopped" in result.stdout


@posix_only
def test_stop_with_nothing_running_returns_cleanly(project):
    result = run_launcher(project, "stop")
    assert result.returncode == 0, result.stderr
    assert "already stopped" in result.stdout


@posix_only
def test_a_stale_pid_file_is_removed(project):
    (project / ".runtime").mkdir()
    pid_file = project / ".runtime" / "mac_gui.pid"
    pid_file.write_text("999999\n", encoding="utf-8")
    result = run_launcher(project, "status")
    assert result.returncode == 0, result.stderr
    assert "stale pid file" in result.stdout
    assert not pid_file.exists()


@posix_only
def test_missing_environment_points_to_the_setup_guide(project):
    (project / ".venv" / "bin" / "python").unlink()
    result = run_launcher(project, "status")
    assert result.returncode == 1
    assert "docs/MAC_SETUP.md" in result.stderr


@posix_only
def test_a_port_held_by_another_program_is_reported_not_touched(project):
    if not shutil.which("lsof"):
        pytest.skip("needs lsof")
    with socket.socket() as holder:
        holder.bind(("127.0.0.1", 0))
        holder.listen(1)
        port = holder.getsockname()[1]
        for action in ("status", "stop", "start"):
            result = run_launcher(project, action, "--no-browser", port=port)
            assert result.returncode == 1, (action, result.stdout, result.stderr)
            assert "in use by another program" in result.stderr
        assert holder.fileno() != -1, "the other program was left alone"


@posix_only
def test_a_missing_web_build_stops_start_with_the_recovery_command(project):
    result = run_launcher(project, "start", "--no-browser")
    assert result.returncode == 1
    assert "git checkout -- web/dist" in result.stderr


@posix_only
def test_a_bad_port_is_refused(project):
    env = {**os.environ, "BACKEND_PORT": "not-a-number"}
    result = subprocess.run([BASH, str(project / "scripts" / "mac_gui.sh"), "status"], env=env,
                            capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert result.returncode == 1
    assert "BACKEND_PORT" in result.stderr


@posix_only
def test_unknown_action_prints_usage(project):
    result = run_launcher(project, "bogus")
    assert result.returncode == 2 and "Usage" in result.stderr
