# Link the private store's synced folders into OneDrive (Windows). See docs/HOW_TO_GENERATE.md
# ("OneDrive sync") and docs/ONEDRIVE_SYNC_PLAN.md (S6). The macOS/Linux version is link_onedrive_store.sh.
#
#   link_onedrive_store.ps1 -Store <store> -OneDrive <onedrive-folder>           show what would change
#   link_onedrive_store.ps1 -Store <store> -OneDrive <onedrive-folder> -Apply    make the changes
#
# For each of profiles\, outputs\ and applications\ the store gets a directory junction (no
# administrator rights needed) to <onedrive-folder>\<same name>. Existing symbolic links that already
# point there are accepted too. Safe to run again: a correct link is left alone and a broken one is
# repaired. Nothing is ever deleted:
#   - an empty local folder is replaced by the junction;
#   - a local folder with content is moved to <store>\.backups\onedrive-link-<time>\ and its content is
#     copied into the (empty) OneDrive folder, so the app keeps seeing it;
#   - if both the local folder and the OneDrive folder have content, or a link already points at a
#     different folder with content, nothing is changed for that folder: reconcile by hand first.
# Exit codes: 0 done (or nothing to do), 1 at least one folder was refused, 2 usage error.
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$Store,
    [Parameter(Mandatory = $true)][string]$OneDrive,
    [switch]$Apply
)

$ErrorActionPreference = 'Stop'

if (-not (Test-Path -LiteralPath $Store -PathType Container)) {
    Write-Host "The store folder does not exist: $Store"
    Write-Host 'Check CVTAILOR_STORE in .env, or create the store first (cvtailor profile new <id>).'
    exit 2
}
$Store = (Resolve-Path -LiteralPath $Store).ProviderPath.TrimEnd('\')
$OneDrive = [System.IO.Path]::GetFullPath($OneDrive).TrimEnd('\')
if (($OneDrive + '\').StartsWith($Store + '\', [System.StringComparison]::OrdinalIgnoreCase)) {
    Write-Host 'The OneDrive folder must be outside the store.'
    exit 2
}

$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$backupRoot = Join-Path $Store ".backups\onedrive-link-$stamp"
$script:refused = 0
$script:changes = 0

if ($Apply) { Write-Host 'Applying changes.' }
else { Write-Host 'Dry run: nothing is changed. Add -Apply to make these changes.' }

function Say([string]$Text) { Write-Host "  $Text" }

function Step([string]$Text, [scriptblock]$Action) {
    # Print a planned step; perform it only with -Apply.
    Say "-> $Text"
    $script:changes++
    if ($Apply) { & $Action }
}

function Test-EmptyDir([string]$Path) {
    (Test-Path -LiteralPath $Path -PathType Container) -and
        -not (Get-ChildItem -LiteralPath $Path -Force | Select-Object -First 1)
}

function Get-LinkInfo([string]$Path) {
    $item = Get-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue
    if ($null -eq $item) { return $null }
    if ($item.LinkType -in @('Junction', 'SymbolicLink')) {
        return @{ Kind = $item.LinkType; Target = @($item.Target)[0]; Item = $item }
    }
    return @{ Kind = $(if ($item.PSIsContainer) { 'Folder' } else { 'File' }); Target = $null; Item = $item }
}

function Get-FullPath([string]$Path) {
    if (-not $Path) { return '' }
    return [System.IO.Path]::GetFullPath($Path).TrimEnd('\')
}

function New-Link([string]$Link, [string]$Want) {
    if (-not (Test-Path -LiteralPath $Want -PathType Container)) {
        Step "create folder $Want" { New-Item -ItemType Directory -Path $Want -Force | Out-Null }
    }
    Step "create junction $Link -> $Want" {
        New-Item -ItemType Junction -Path $Link -Target $Want | Out-Null
    }
}

if (-not (Test-Path -LiteralPath $OneDrive -PathType Container)) {
    Step "create folder $OneDrive" { New-Item -ItemType Directory -Path $OneDrive -Force | Out-Null }
}

foreach ($name in @('profiles', 'outputs', 'applications')) {
    $link = Join-Path $Store $name
    $want = Join-Path $OneDrive $name
    Write-Host "$name\:"
    $info = Get-LinkInfo $link

    if ($null -eq $info) {
        Say 'missing; creating the link.'
        New-Link $link $want
        continue
    }

    if ($info.Kind -in @('Junction', 'SymbolicLink')) {
        $current = $info.Target
        if ((Get-FullPath $current) -ieq (Get-FullPath $want)) {
            Say "already linked to the OneDrive folder ($($info.Kind))."
            continue
        }
        if (-not (Test-Path -LiteralPath $current -PathType Container) -or (Test-EmptyDir $current)) {
            Say "a link to a missing or empty folder ($current); repairing it."
            # Removes the link only (a non-recursive delete of a junction never touches its target).
            $linkItem = $info.Item
            Step "remove link $link" { $linkItem.Delete() }
            New-Link $link $want
            continue
        }
        Say "REFUSED: links to another folder with content ($current)."
        Say "Move that content into $want (or run this script with that folder's parent), then run again."
        $script:refused++
        continue
    }

    if ($info.Kind -eq 'File') {
        Say 'REFUSED: a file is in the way. Move it out of the store and run again.'
        $script:refused++
        continue
    }

    if (Test-EmptyDir $link) {
        Say 'an empty local folder; replacing it with a link.'
        Step "remove empty folder $link" { Remove-Item -LiteralPath $link }
        New-Link $link $want
        continue
    }
    if ((Test-Path -LiteralPath $want -PathType Container) -and -not (Test-EmptyDir $want)) {
        Say 'REFUSED: the local folder and the OneDrive folder both have content.'
        Say 'Reconcile them by hand (keep one copy of each file), empty one of them, and run again.'
        $script:refused++
        continue
    }
    Say 'a local folder with content; backing it up, copying it into OneDrive and linking.'
    $backup = Join-Path $backupRoot $name
    if (-not (Test-Path -LiteralPath $backupRoot)) {
        Step "create folder $backupRoot" { New-Item -ItemType Directory -Path $backupRoot -Force | Out-Null }
    }
    Step "move $link -> $backup" { Move-Item -LiteralPath $link -Destination $backup }
    if (-not (Test-Path -LiteralPath $want -PathType Container)) {
        Step "create folder $want" { New-Item -ItemType Directory -Path $want -Force | Out-Null }
    }
    Step "copy $backup\* -> $want" {
        Get-ChildItem -LiteralPath $backup -Force | Copy-Item -Destination $want -Recurse -Force
    }
    Step "create junction $link -> $want" {
        New-Item -ItemType Junction -Path $link -Target $want | Out-Null
    }
}

Write-Host ''
if ($script:refused -gt 0) {
    Write-Host "$($script:refused) folder(s) refused; see above. Nothing was changed for them."
    exit 1
}
if ($script:changes -eq 0) { Write-Host 'Nothing to do: the store is already linked.' }
elseif ($Apply) { Write-Host 'Done. Check the result with: python cvtailor.py store doctor' }
else { Write-Host 'Run again with -Apply to make these changes.' }
exit 0
