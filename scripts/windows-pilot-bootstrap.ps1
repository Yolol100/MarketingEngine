#Requires -Version 5.1
[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)]
    [ValidatePattern('^[a-f0-9]{40}$')]
    [string]$ExpectedCommit,
    [switch]$PrepareSyntheticProfile
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [Security.Principal.WindowsPrincipal]::new($identity)
if ($principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'NON_ELEVATED_WINDOWS_REQUIRED'
}
$root = Split-Path -Parent $PSScriptRoot
Push-Location -LiteralPath $root
try {
    $head = & git -c core.fsmonitor=false rev-parse --verify HEAD
    if ($LASTEXITCODE -ne 0 -or $head -cne $ExpectedCommit) { throw 'COMMIT_MISMATCH' }
    $changes = @(& git -c core.fsmonitor=false status --porcelain --untracked-files=all)
    if ($LASTEXITCODE -ne 0 -or $changes.Count -ne 0) { throw 'CHECKOUT_NOT_CLEAN' }

    # No reparse-point checkout or executable ancestry. A private owner-controlled
    # directory is still required; this is not isolation from same-user processes.
    function Assert-LocalPath([string]$path) {
        $item = Get-Item -LiteralPath $path -Force
        while ($null -ne $item) {
            if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
                throw 'REPARSE_PATH_BLOCKED'
            }
            # Parent/Directory returns raw FileSystemInfo without provider-added PSIsContainer.
            if ($item -is [IO.DirectoryInfo]) { $item = $item.Parent }
            elseif ($item -is [IO.FileInfo]) { $item = $item.Directory }
            else { throw 'LOCAL_FILESYSTEM_ITEM_REQUIRED' }
        }
    }
    Assert-LocalPath $root
    if ($root -notmatch '^[A-Za-z]:\\') { throw 'LOCAL_CHECKOUT_REQUIRED' }

    # Read-only audit first. Only an explicitly requested, missing synthetic
    # profile can be created by the existing create-only profile script.
    $profileScript = Join-Path $PSScriptRoot 'windows-current-profile.ps1'
    $profile = (& $profileScript | ConvertFrom-Json)
    if ($profile.Status -eq 'NOT_PREPARED') {
        if (-not $PrepareSyntheticProfile) { throw 'SYNTHETIC_PROFILE_NOT_PREPARED' }
        $profile = (& $profileScript -Prepare -Confirm:$false | ConvertFrom-Json)
    }
    if ($profile.Status -ne 'CURRENT_PROFILE_READY_OFFLINE' -or
        $profile.LiveReadReleased -ne $false -or $profile.LiveWriteAllowed -ne $false) {
        throw 'SYNTHETIC_PROFILE_NOT_READY'
    }

    $venv = Join-Path $root '.venv'
    $python = Join-Path $venv 'Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $venv)) {
        $target = & py -3.11 -c "import sys,struct; print(sys.platform == 'win32' and sys.version_info[:2] == (3,11) and struct.calcsize('P') == 8)"
        if ($LASTEXITCODE -ne 0 -or $target -cne 'True') { throw 'WINDOWS_PY311_X64_REQUIRED' }
        & py -3.11 -m venv $venv
        if ($LASTEXITCODE -ne 0) { throw 'VENV_FAILED' }
        Assert-LocalPath $python
        & $python -m pip --isolated install --disable-pip-version-check --no-cache-dir --no-index --only-binary=:all: --require-hashes --no-deps -r requirements-crypto-x64.lock -r requirements-browser-win-py311.lock
        if ($LASTEXITCODE -ne 0) { throw 'PINNED_INSTALL_FAILED' }
    } else {
        if (-not (Test-Path -LiteralPath $python -PathType Leaf)) { throw 'EXISTING_VENV_REVIEW_REQUIRED' }
        Assert-LocalPath $python
    }
    # Existing venvs are not overwritten. The acceptance runner checks versions,
    # dependency integrity, source, profile, required tests and synthetic Chrome.
    & $python -m scripts.windows_acceptance --expected-commit $ExpectedCommit
    if ($LASTEXITCODE -ne 0) { throw 'OFFLINE_ACCEPTANCE_BLOCKED' }
    Write-Output 'PILOT_OFFLINE_BOOTSTRAP_COMPLETE'
    Write-Output 'LIVE_PROVIDER_ACCEPTANCE_NOT_RUN; PRODUCTION_BLOCKED'
} finally {
    Pop-Location
}
