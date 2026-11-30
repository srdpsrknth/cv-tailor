# Install Windows quick-access launchers for this checkout. Safe to run again (it replaces what it wrote);
# run it again after moving the project. See docs/SHORTCUTS.md.
#
#   - "CV Tailor" and "Stop CV Tailor" shortcuts on the Desktop and in the Start menu folder "CV Tailor"
#   - PowerShell functions cvstart, cvstop, cvstatus, cvrestart and cvopen in $PROFILE, inside a block
#     marked "# >>> cv-tailor >>>" / "# <<< cv-tailor <<<" that is replaced on every run
#
#   install_windows_shortcuts.ps1             install or refresh
#   install_windows_shortcuts.ps1 -DryRun     show what would change; write nothing
#   install_windows_shortcuts.ps1 -Uninstall  remove the shortcuts and the profile block
#
# Windows PowerShell 5.1 and PowerShell 7 use different $PROFILE files; run this from each one you use.
[CmdletBinding()]
param([switch]$Uninstall, [switch]$DryRun)

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path $PSScriptRoot -Parent
$launcher = Join-Path $PSScriptRoot 'windows_gui.ps1'
$powershell = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$desktop = [Environment]::GetFolderPath('Desktop')
$programs = Join-Path ([Environment]::GetFolderPath('Programs')) 'CV Tailor'
$begin = '# >>> cv-tailor >>>'
$end = '# <<< cv-tailor <<<'

$shortcuts = @(
    @{ Name = 'CV Tailor'; Flags = ''; Description = 'Open CV Tailor'; Folders = @($desktop, $programs) },
    @{ Name = 'Stop CV Tailor'; Flags = ' -Stop'; Description = 'Stop the local CV Tailor services'; Folders = @($desktop, $programs) }
)
# Names an older installer wrote and this one removes.
$obsolete = @((Join-Path $programs 'CV Tailor (legacy UI).lnk'), (Join-Path $desktop 'CV Tailor (legacy UI).lnk'))

function Say($text) { if ($DryRun) { Write-Output "[dry run] $text" } else { Write-Output $text } }

function Remove-Block($lines) {
    # Drop the marked block, and any old unmarked alias-style lines this project wrote earlier.
    $kept = New-Object System.Collections.Generic.List[string]
    $skip = $false
    foreach ($line in $lines) {
        if ($line -eq $begin) { $skip = $true; continue }
        if ($line -eq $end) { $skip = $false; continue }
        if ($skip) { continue }
        if ($line -match '^\s*function\s+cv(start|stop|status|restart|legacy|open)\b.*windows_gui\.ps1') { continue }
        $kept.Add($line)
    }
    return , $kept.ToArray()
}

$profilePath = $PROFILE.CurrentUserCurrentHost
$existing = if (Test-Path -LiteralPath $profilePath) { @(Get-Content -LiteralPath $profilePath) } else { @() }
$cleaned = @(Remove-Block $existing)

if ($Uninstall) {
    foreach ($item in $shortcuts) {
        foreach ($folder in $item.Folders) {
            $file = Join-Path $folder "$($item.Name).lnk"
            if (Test-Path -LiteralPath $file) { Say "Removing $file"; if (-not $DryRun) { Remove-Item -LiteralPath $file } }
        }
    }
    foreach ($file in $obsolete) {
        if (Test-Path -LiteralPath $file) { Say "Removing $file"; if (-not $DryRun) { Remove-Item -LiteralPath $file } }
    }
    if ((Test-Path -LiteralPath $programs) -and -not (Get-ChildItem -LiteralPath $programs -Force)) {
        Say "Removing empty folder $programs"
        if (-not $DryRun) { Remove-Item -LiteralPath $programs }
    }
    if ($existing.Count -ne $cleaned.Count) {
        Say "Removing the cv-tailor block from $profilePath"
        if (-not $DryRun) { Set-Content -LiteralPath $profilePath -Value $cleaned -Encoding UTF8 }
    }
    Say 'Uninstalled. Open a new PowerShell window to drop cvstart and the other functions.'
    exit 0
}

if (-not (Test-Path -LiteralPath $launcher)) { throw "Launcher not found: $launcher" }
if (-not $DryRun) {
    New-Item -ItemType Directory -Force -Path $programs | Out-Null
    $shell = New-Object -ComObject WScript.Shell
}
foreach ($item in $shortcuts) {
    foreach ($folder in $item.Folders) {
        $file = Join-Path $folder "$($item.Name).lnk"
        Say "Installing $file"
        if ($DryRun) { continue }
        $shortcut = $shell.CreateShortcut($file)
        $shortcut.TargetPath = $powershell
        $shortcut.Arguments = ('-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "{0}"' -f $launcher) + $item.Flags
        $shortcut.WorkingDirectory = $projectRoot
        $shortcut.Description = $item.Description
        $shortcut.IconLocation = "$env:SystemRoot\System32\shell32.dll,1"
        $shortcut.Save()
    }
}
foreach ($file in $obsolete) {
    if (Test-Path -LiteralPath $file) { Say "Removing obsolete $file"; if (-not $DryRun) { Remove-Item -LiteralPath $file } }
}

$q = $launcher.Replace("'", "''")
$block = @(
    $begin,
    "function cvstart { & '$q' @args }",
    "function cvstop { & '$q' -Stop @args }",
    "function cvstatus { & '$q' -Status @args }",
    "function cvrestart { & '$q' -Restart @args }",
    "function cvopen { & '$q' @args }",
    $end
)
Say "Writing the cv-tailor block to $profilePath"
if (-not $DryRun) {
    New-Item -ItemType Directory -Force -Path (Split-Path $profilePath -Parent) | Out-Null
    Set-Content -LiteralPath $profilePath -Value ($cleaned + $block) -Encoding UTF8
}
Say 'Added cvstart, cvstop, cvstatus, cvrestart, cvopen. Open a new PowerShell window, or run: . $PROFILE'
Say 'If scripts are blocked, run once: Set-ExecutionPolicy -Scope CurrentUser RemoteSigned'
