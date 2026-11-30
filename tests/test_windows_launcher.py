"""scripts/windows_gui.ps1 and the shortcut installer (WP13: the web UI is the default).

The scripts only run on Windows, so the content checks run everywhere and the
PowerShell parser check runs where Windows PowerShell exists (the Windows CI job).
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = ROOT / "scripts" / "windows_gui.ps1"
INSTALLER = ROOT / "scripts" / "install_windows_shortcuts.ps1"


def test_launcher_starts_the_web_ui_and_has_the_same_actions_as_the_mac_launcher():
    text = LAUNCHER.read_text(encoding="utf-8")
    for switch in ("[switch]$Stop", "[switch]$Status", "[switch]$Restart", "[switch]$NoBrowser"):
        assert switch in text
    assert "-m uvicorn main:app" in text and "--host 127.0.0.1" in text
    assert "'/app/'" in text and "'/health'" in text
    assert "web\\dist\\index.html" in text
    assert "ui\\app.py" not in text and "LegacyUi" not in text


def test_launcher_still_refuses_ports_held_by_other_programs():
    text = LAUNCHER.read_text(encoding="utf-8")
    assert "belongs to another program" in text
    assert "PathInCommand" in text and "-notlike $service.Marker" in text


def test_installer_installs_the_shortcuts_and_the_profile_functions():
    text = INSTALLER.read_text(encoding="utf-8")
    assert "'Stop CV Tailor'; Flags = ' -Stop'" in text
    assert "-LegacyUi" not in text
    assert "# >>> cv-tailor >>>" in text and "# <<< cv-tailor <<<" in text
    for name in ("cvstart", "cvstop", "cvstatus", "cvrestart", "cvopen"):
        assert f"function {name} " in text
    assert "[switch]$Uninstall" in text and "[switch]$DryRun" in text


def test_no_streamlit_left_in_the_windows_scripts():
    for script in (LAUNCHER, INSTALLER):
        assert "streamlit" not in script.read_text(encoding="utf-8").lower()


@pytest.mark.skipif(sys.platform != "win32" or not shutil.which("powershell"), reason="needs Windows PowerShell")
@pytest.mark.parametrize("script", [LAUNCHER, INSTALLER], ids=lambda p: p.name)
def test_scripts_parse_without_errors(script):
    path = str(script).replace("'", "''")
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
