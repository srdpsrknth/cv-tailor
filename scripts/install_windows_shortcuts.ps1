# Run once per checkout, or again after moving the project.
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path $PSScriptRoot -Parent
$launcher = Join-Path $PSScriptRoot 'windows_gui.ps1'
$powershell = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$shell = New-Object -ComObject WScript.Shell
$desktop = [Environment]::GetFolderPath('Desktop')
$programs = Join-Path ([Environment]::GetFolderPath('Programs')) 'CV Tailor'
New-Item -ItemType Directory -Force -Path $programs | Out-Null
# CV Tailor opens the web UI; the legacy shortcut keeps Streamlit for one release (WP13).
$shortcuts = @(
    @{ Name = 'CV Tailor'; Flags = ''; Description = 'Open CV Tailor'; Folders = @($desktop, $programs) },
    @{ Name = 'Stop CV Tailor'; Flags = ' -Stop'; Description = 'Stop the local CV Tailor services'; Folders = @($desktop, $programs) },
    @{ Name = 'CV Tailor (legacy UI)'; Flags = ' -LegacyUi'; Description = 'Open the old Streamlit UI of CV Tailor'; Folders = @($programs) }
)
foreach ($item in $shortcuts) {
    foreach ($folder in $item.Folders) {
        $shortcut = $shell.CreateShortcut((Join-Path $folder "$($item.Name).lnk"))
        $shortcut.TargetPath = $powershell
        $shortcut.Arguments = ('-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "{0}"' -f $launcher) + $item.Flags
        $shortcut.WorkingDirectory = $projectRoot
        $shortcut.Description = $item.Description
        $shortcut.IconLocation = "$env:SystemRoot\System32\shell32.dll,1"
        $shortcut.Save()
        Write-Output (Join-Path $folder "$($item.Name).lnk")
    }
}
