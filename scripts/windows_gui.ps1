# Start, stop, check or restart CV Tailor in the background on Windows, and open it in the browser.
# The backend serves the web UI at /app/ (ADR 0031). Same actions as scripts/mac_gui.sh.
#
#   windows_gui.ps1                 start (default), then open the browser
#   windows_gui.ps1 -Stop           stop the backend this checkout started
#   windows_gui.ps1 -Status         say whether it is running (exit 0 unless the port is held by another program)
#   windows_gui.ps1 -Restart        stop, then start
#   -NoBrowser                      do not open the browser (also prints errors instead of a dialog)
#
# See docs/SHORTCUTS.md.
[CmdletBinding()]
param([switch]$Stop, [switch]$Status, [switch]$Restart, [switch]$NoBrowser)

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path $PSScriptRoot -Parent
$python = Join-Path $projectRoot '.venv\Scripts\python.exe'
$backendDir = Join-Path $projectRoot 'backend'
$logs = Join-Path $projectRoot '.runtime\logs'

# The command-line test that proves a listener is ours (also matches one started by scripts/start.py).
$service = @{
    PortVariable = 'BACKEND_PORT'; DefaultPort = 8000; Marker = '*-m uvicorn main:app*'; PathInCommand = $backendDir
    Health = '/health'; Healthy = { param($content) $content -match '"status"\s*:\s*"ok"' }; Open = '/app/'
    LogName = 'web'; Label = 'CV Tailor'
}

function Read-Port($service) {
    # Read the port with the same dotenv semantics as scripts/start.py.
    $code = "import os,sys; from pathlib import Path; from dotenv import load_dotenv; load_dotenv(Path(sys.argv[1])/'.env'); print(int(os.getenv(sys.argv[2], sys.argv[3])))"
    $portText = & $python -c $code $projectRoot $service.PortVariable $service.DefaultPort
    if ($LASTEXITCODE -ne 0) { throw "Could not read $($service.PortVariable) from .env." }
    $port = [int]$portText
    if ($port -lt 1 -or $port -gt 65535) { throw "$($service.PortVariable) must be between 1 and 65535." }
    return $port
}

# The ids of our processes listening on the port. Throws if another program holds it.
function Get-OurListeners($service, $port) {
    $listeners = @(Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue)
    $ownerIds = @($listeners | Select-Object -ExpandProperty OwningProcess -Unique)
    foreach ($ownerId in $ownerIds) {
        $owner = Get-CimInstance Win32_Process -Filter "ProcessId = $ownerId"
        if (-not $owner -or $owner.CommandLine -notlike $service.Marker -or
            $owner.CommandLine.IndexOf($service.PathInCommand, [StringComparison]::OrdinalIgnoreCase) -lt 0) {
            throw "Port $port belongs to another program. Stop it or change $($service.PortVariable) in .env."
        }
    }
    return $ownerIds
}

function Stop-Ours($service, $port) {
    $stopped = 0
    foreach ($ownerId in @(Get-OurListeners $service $port)) { Stop-Process -Id $ownerId -Force; $stopped++ }
    if ($stopped -gt 0) { Write-Output "$($service.Label) stopped." } else { Write-Output "$($service.Label) is already stopped." }
}

try {
    if (-not (Test-Path -LiteralPath $python)) {
        throw 'Python environment missing. Run python scripts/setup.py from the project folder (docs/SHORTCUTS.md).'
    }
    $port = Read-Port $service
    $base = "http://127.0.0.1:$port"

    if ($Status) {
        $ids = @(Get-OurListeners $service $port)
        if ($ids.Count -gt 0) { Write-Output "$($service.Label) is running: $base$($service.Open) (PID $($ids -join ', '))"; exit 0 }
        Write-Output "$($service.Label) is stopped."
        exit 0
    }
    if ($Stop) { Stop-Ours $service $port; exit 0 }
    if ($Restart) {
        Stop-Ours $service $port
        for ($wait = 0; $wait -lt 20 -and @(Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue).Count -gt 0; $wait++) { Start-Sleep -Milliseconds 500 }
    }

    if (-not (Test-Path -LiteralPath (Join-Path $projectRoot 'web\dist\index.html'))) {
        throw 'The web UI build (web\dist) is missing. Restore it with git checkout -- web/dist.'
    }
    $started = $null
    if (@(Get-OurListeners $service $port).Count -eq 0) {
        New-Item -ItemType Directory -Force -Path $logs | Out-Null
        # A shortcut must work without a terminal and without inheriting its cwd.
        $arguments = '-m uvicorn main:app --app-dir "{0}" --host 127.0.0.1 --port {1}' -f $backendDir, $port
        $started = Start-Process -FilePath $python -ArgumentList $arguments -WorkingDirectory $projectRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $logs "$($service.LogName).stdout.log") -RedirectStandardError (Join-Path $logs "$($service.LogName).stderr.log")
    }
    $ready = $false
    for ($attempt = 0; $attempt -lt 60; $attempt++) {
        try {
            $response = Invoke-WebRequest "$base$($service.Health)" -UseBasicParsing -TimeoutSec 2
            if ($response.StatusCode -eq 200 -and (& $service.Healthy $response.Content)) {
                $ready = $true
                break
            }
        } catch { }
        if ($started -and $started.HasExited) { break }
        Start-Sleep -Milliseconds 500
    }
    if (-not $ready) {
        if ($started -and -not $started.HasExited) { $started.Kill() }
        throw "$($service.Label) did not become ready. See $logs\$($service.LogName).stderr.log and $($service.LogName).stdout.log."
    }
    $url = "$base$($service.Open)"
    if (-not $NoBrowser) { Start-Process $url }
    Write-Output "$($service.Label) ready: $url"
} catch {
    if ($NoBrowser -or $Status -or $Stop) { Write-Error $_ -ErrorAction Continue } else {
        Add-Type -AssemblyName System.Windows.Forms
        [System.Windows.Forms.MessageBox]::Show($_.Exception.Message, 'CV Tailor', 'OK', 'Error') | Out-Null
    }
    exit 1
}
