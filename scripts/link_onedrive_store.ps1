# Link the private store's synced folders into OneDrive (Windows). See docs/HOW_TO_GENERATE.md
# ("OneDrive sync") and docs/ONEDRIVE_SYNC_PLAN.md (S6). The macOS/Linux version is link_onedrive_store.sh.
#
#   link_onedrive_store.ps1 -Store <store> -OneDrive <onedrive-folder>           show what would change
#   link_onedrive_store.ps1 -Store <store> -OneDrive <onedrive-folder> -Apply    make the changes
#
# <onedrive-folder> is the CV Tailor folder inside OneDrive. It may not exist yet, but its parent must:
# a mistyped path, or OneDrive not signed in, must not silently create a local folder. It must also be
# inside OneDrive (%OneDrive%, %OneDriveConsumer% or %OneDriveCommercial%); -AllowAnyFolder lifts that.
#
# For each of profiles\, outputs\ and applications\ the store gets a directory junction (no
# administrator rights needed) to <onedrive-folder>\<same name>. Existing symbolic links that already
# point there are accepted too. Safe to run again: a correct link is left alone and a broken one is
# repaired. Nothing is ever deleted:
#   - an empty local folder is replaced by the junction;
#   - a local folder with content is first copied into the (empty) OneDrive folder and the copy is
#     verified (same files, same sizes); only then is the original moved to
#     <store>\.backups\onedrive-link-<time>\ and the junction made. If any step fails, the original
#     stays (or is moved back) where it was;
#   - if both the local folder and the OneDrive folder have content, or a link already points at a
#     different folder with content, nothing is changed for that folder: reconcile by hand first.
# Exit codes: 0 done (or nothing to do), 1 a folder was refused or a step failed, 2 usage error.
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$Store,
    [Parameter(Mandatory = $true)][string]$OneDrive,
    [switch]$Apply,
    [switch]$AllowAnyFolder
)

$ErrorActionPreference = 'Stop'
# Functions below are not advanced functions, so they use the script's own cmdlet object.
$script:cmdlet = $PSCmdlet

function Get-FullPath([string]$Path) {
    # Relative paths resolve against PowerShell's current location, not the process folder.
    return $script:cmdlet.GetUnresolvedProviderPathFromPSPath($Path).TrimEnd('\')
}

function Get-LinkTarget([System.IO.FileSystemInfo]$Item) {
    # The folder a junction or symbolic link points at, as a full path. A relative symbolic-link
    # target is relative to the link's own folder, never to the current location.
    $target = @($Item.Target)[0]
    if (-not $target) { return $null }
    if (-not [System.IO.Path]::IsPathRooted($target)) {
        $target = Join-Path (Split-Path $Item.FullName -Parent) $target
    }
    return [System.IO.Path]::GetFullPath($target).TrimEnd('\')
}

function Resolve-RealPath([string]$Path) {
    # Follow junctions and symbolic links in every component of an existing path (Windows
    # PowerShell 5.1 has no ResolveLinkTarget). Components that do not exist are kept as they are.
    $full = Get-FullPath $Path
    if ($full.StartsWith('\\')) { return $full }  # UNC paths are compared as written
    $parts = $full -split '\\'
    $current = $parts[0] + '\'
    for ($i = 1; $i -lt $parts.Length; $i++) {
        if ($parts[$i] -eq '') { continue }
        $next = Join-Path $current $parts[$i]
        for ($hops = 0; $hops -lt 32; $hops++) {
            $item = Get-Item -LiteralPath $next -Force -ErrorAction SilentlyContinue
            if ($null -eq $item -or $item.LinkType -notin @('Junction', 'SymbolicLink')) { break }
            $next = Get-LinkTarget $item
        }
        $current = $next
    }
    return $current.TrimEnd('\')
}

function Test-Inside([string]$Path, [string]$Folder) {
    return ($Path + '\').StartsWith($Folder.TrimEnd('\') + '\', [System.StringComparison]::OrdinalIgnoreCase)
}

# --- check the arguments before anything is planned (dry run and -Apply alike) -----------------

$Store = Get-FullPath $Store
if (-not (Test-Path -LiteralPath $Store -PathType Container)) {
    Write-Host "The store folder does not exist: $Store"
    Write-Host 'Check CVTAILOR_STORE in .env, or create the store first (cvtailor profile new <id>).'
    exit 2
}
$Store = Resolve-RealPath $Store

$OneDrive = Get-FullPath $OneDrive
if (Test-Path -LiteralPath $OneDrive -PathType Leaf) {
    Write-Host "The OneDrive folder is a file, not a folder: $OneDrive"
    exit 2
}
$parent = Split-Path $OneDrive -Parent
if (-not (Test-Path -LiteralPath $OneDrive -PathType Container) -and
        -not ($parent -and (Test-Path -LiteralPath $parent -PathType Container))) {
    Write-Host "The folder that should contain the OneDrive folder does not exist: $parent"
    Write-Host 'Check the path, and that OneDrive is running and signed in. Nothing was changed.'
    exit 2
}
$OneDrive = Resolve-RealPath $OneDrive

if ((Test-Inside $OneDrive $Store) -or ($OneDrive -ieq $Store)) {
    Write-Host 'The OneDrive folder must be outside the store.'
    exit 2
}

if (-not $AllowAnyFolder) {
    $roots = @($env:OneDrive, $env:OneDriveConsumer, $env:OneDriveCommercial) |
        Where-Object { $_ -and (Test-Path -LiteralPath $_ -PathType Container) } |
        ForEach-Object { Resolve-RealPath $_ }
    if (-not ($roots | Where-Object { Test-Inside $OneDrive $_ })) {
        Write-Host "The folder is not inside OneDrive: $OneDrive"
        Write-Host 'Expected a folder under %OneDrive%. Check the path, or pass -AllowAnyFolder if you really'
        Write-Host 'mean this folder. Nothing was changed.'
        exit 2
    }
}

# --- plan and, with -Apply, do ---------------------------------------------------------------------

$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$backupRoot = Join-Path $Store ".backups\onedrive-link-$stamp"
$script:problems = 0
$script:changes = 0

if ($Apply) { Write-Host 'Applying changes.' }
else { Write-Host 'Dry run: nothing is changed. Add -Apply to make these changes.' }

function Say([string]$Text) { Write-Host "  $Text" }

function Fail([string]$Text) {
    Say "FAILED: $Text"
    $script:problems++
}

function Step([string]$Text, [scriptblock]$Action) {
    # Print a planned step; perform it only with -Apply. Errors propagate to the caller.
    Say "-> $Text"
    $script:changes++
    if ($Apply) { & $Action }
}

function Test-EmptyDir([string]$Path) {
    (Test-Path -LiteralPath $Path -PathType Container) -and
        -not (Get-ChildItem -LiteralPath $Path -Force | Select-Object -First 1)
}

function Get-Inventory([string]$Path) {
    # Relative name and size of every file below $Path, for comparing a copy with its original.
    $base = (Get-Item -LiteralPath $Path -Force).FullName.TrimEnd('\').Length + 1
    Get-ChildItem -LiteralPath $Path -Recurse -Force -File |
        ForEach-Object { '{0}|{1}' -f $_.FullName.Substring($base), $_.Length } |
        Sort-Object
}

function Confirm-Dir([string]$Path) {
    if (-not (Test-Path -LiteralPath $Path -PathType Container)) {
        Step "create folder $Path" { New-Item -ItemType Directory -Path $Path -Force | Out-Null }
    }
}

function New-Link([string]$Link, [string]$Want) {
    Confirm-Dir $Want
    Step "create junction $Link -> $Want" {
        New-Item -ItemType Junction -Path $Link -Target $Want | Out-Null
    }
}

function Move-Content([string]$Link, [string]$Want, [string]$Name) {
    # A local folder with content and an empty or missing OneDrive folder: copy, verify, move, link.
    try {
        Confirm-Dir $Want
        Step "copy $Link\* -> $Want" {
            Get-ChildItem -LiteralPath $Link -Force | Copy-Item -Destination $Want -Recurse -Force
        }
    } catch {
        Fail "copying into OneDrive did not finish ($($_.Exception.Message)). The local folder is unchanged; remove the partial copy from $Want before running again."
        return
    }
    if ($Apply) {
        $original = @(Get-Inventory $Link) -join "`n"
        $copy = @(Get-Inventory $Want) -join "`n"
        if ($original -ne $copy) {
            Fail "the copy in OneDrive differs from the local folder. The local folder is unchanged; check $Want."
            return
        }
    }
    Say '   (the copy is compared with the original before anything is moved)'
    $backup = Join-Path $backupRoot $Name
    try {
        Confirm-Dir $backupRoot
        Step "move $Link -> $backup" { Move-Item -LiteralPath $Link -Destination $backup }
    } catch {
        Fail "could not move the local folder to the backup ($($_.Exception.Message)). It is unchanged; the copy in OneDrive stays."
        return
    }
    $linked = $false
    try {
        Step "create junction $Link -> $Want" {
            New-Item -ItemType Junction -Path $Link -Target $Want | Out-Null
        }
        $linked = $true
    } catch {
        Fail "could not create the junction ($($_.Exception.Message))."
    } finally {
        if ($Apply -and -not $linked -and (Test-Path -LiteralPath $backup) -and
                -not (Test-Path -LiteralPath $Link)) {
            Move-Item -LiteralPath $backup -Destination $Link
            Say "Restored the local folder to $Link."
        }
    }
}

try {
    Confirm-Dir $OneDrive
} catch {
    Fail "could not create $OneDrive ($($_.Exception.Message))"
    exit 1
}

foreach ($name in @('profiles', 'outputs', 'applications')) {
    $link = Join-Path $Store $name
    $want = Join-Path $OneDrive $name
    Write-Host "$name\:"

    if (Test-Path -LiteralPath $want -PathType Leaf) {
        Say "REFUSED: a file is in the way in OneDrive ($want). Move it and run again."
        $script:problems++
        continue
    }

    $item = Get-Item -LiteralPath $link -Force -ErrorAction SilentlyContinue
    try {
        if ($null -eq $item) {
            Say 'missing; creating the link.'
            New-Link $link $want
            continue
        }

        if ($item.LinkType -in @('Junction', 'SymbolicLink')) {
            $current = Get-LinkTarget $item
            if ($current -and ((Resolve-RealPath $current) -ieq (Resolve-RealPath $want))) {
                Say "already linked to the OneDrive folder ($($item.LinkType))."
                continue
            }
            if (-not $current -or -not (Test-Path -LiteralPath $current -PathType Container) -or
                    (Test-EmptyDir $current)) {
                Say "a link to a missing or empty folder ($current); repairing it."
                Confirm-Dir $want
                # A non-recursive delete of a junction or link removes the link only, never its target.
                Step "remove link $link" { $item.Delete() }
                Step "create junction $link -> $want" {
                    New-Item -ItemType Junction -Path $link -Target $want | Out-Null
                }
                continue
            }
            Say "REFUSED: links to another folder with content ($current)."
            Say "Move that content into $want (or run this script with that folder's parent), then run again."
            $script:problems++
            continue
        }

        if (-not $item.PSIsContainer) {
            Say 'REFUSED: a file is in the way. Move it out of the store and run again.'
            $script:problems++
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
            $script:problems++
            continue
        }
        Say 'a local folder with content; copying it into OneDrive, backing it up and linking.'
        Move-Content $link $want $name
    } catch {
        Fail "$name\: $($_.Exception.Message)"
    }
}

Write-Host ''
if ($script:problems -gt 0) {
    Write-Host "$($script:problems) folder(s) refused or failed; see above. Their store folders were left as they were."
    exit 1
}
if ($script:changes -eq 0) { Write-Host 'Nothing to do: the store is already linked.' }
elseif ($Apply) { Write-Host 'Done. Check the result with: python cvtailor.py store doctor' }
else { Write-Host 'Run again with -Apply to make these changes.' }
exit 0
