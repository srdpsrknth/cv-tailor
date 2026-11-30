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


def test_launcher_starts_the_web_ui_by_default_and_streamlit_only_with_legacy_ui():
    text = LAUNCHER.read_text(encoding="utf-8")
    assert "[switch]$LegacyUi" in text
    assert "-m uvicorn main:app" in text and "--host 127.0.0.1" in text
    assert "'/app/'" in text and "'/health'" in text
    assert "if ($LegacyUi) { $services.legacy } else { $services.web }" in text
    assert "--server.address 127.0.0.1" in text  # Streamlit stays loopback-only too
    assert "web\\dist\\index.html" in text


def test_launcher_still_refuses_ports_held_by_other_programs():
    text = LAUNCHER.read_text(encoding="utf-8")
    assert "belongs to another program" in text
    assert "PathInCommand" in text and "-notlike $service.Marker" in text


def test_installer_keeps_a_legacy_shortcut_for_one_release():
    text = INSTALLER.read_text(encoding="utf-8")
    assert "'CV Tailor (legacy UI)'; Flags = ' -LegacyUi'" in text
    assert "'Stop CV Tailor'; Flags = ' -Stop'" in text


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
