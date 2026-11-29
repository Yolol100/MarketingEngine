# Current Windows user: offline development and synthetic QA only.
# No elevation, no account switch, no credential storage, no existing ACL changes.
[CmdletBinding(SupportsShouldProcess=$true)]
param([switch]$Prepare)

$ErrorActionPreference='Stop'
$id=[Security.Principal.WindowsIdentity]::GetCurrent()
$principal=[Security.Principal.WindowsPrincipal]::new($id)
if ($principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'RUN_AS_CURRENT_NON_ELEVATED_USER'
}
$local=[Environment]::GetFolderPath('LocalApplicationData')
if (-not $local) { throw 'LOCAL_PROFILE_UNAVAILABLE' }
$root=Join-Path $local 'Webactueel\MarketingEngine'
$parent=Split-Path -Parent $root
$system=[Security.Principal.SecurityIdentifier]::new('S-1-5-18')
$admins=[Security.Principal.SecurityIdentifier]::new('S-1-5-32-544')
$expected=@($id.User.Value,$system.Value,$admins.Value)
if (@($expected|Select-Object -Unique).Count -ne 3) {throw 'INVALID_CURRENT_IDENTITY'}

# Reject reparse points in the entire path. No existing parent ACL is modified.
function Assert-ProfilePath {
    $p=$root
    while ($p) {
        if (Test-Path -LiteralPath $p) {
            $item=Get-Item -LiteralPath $p -Force
            if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {throw 'REPARSE_POINT_BLOCKED'}
            if (-not $item.PSIsContainer) {throw 'EXPECTED_DIRECTORY'}
        }
        $next=Split-Path -Parent $p
        if (-not $next -or $next -eq $p) {break}
        $p=$next
    }
}
Assert-ProfilePath

function Assert-CurrentProfileAcl {
    $acl=Get-Acl -LiteralPath $root
    $rules=@($acl.GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier]))
    $owner=$acl.GetOwner([Security.Principal.SecurityIdentifier]).Value
    if ($owner -ne $id.User.Value -or -not $acl.AreAccessRulesProtected -or $rules.Count -ne 3) {
        throw 'CURRENT_PROFILE_ACL_REVIEW_REQUIRED'
    }
    foreach ($sid in $expected) {
        $r=@($rules|Where-Object {$_.IdentityReference.Value -eq $sid})
        if ($r.Count -ne 1 -or $r[0].IsInherited -or $r[0].AccessControlType -ne 'Allow' -or
            $r[0].FileSystemRights -ne [Security.AccessControl.FileSystemRights]::FullControl) {
            throw 'CURRENT_PROFILE_ACL_REVIEW_REQUIRED'
        }
    }
}

$fixture='{"schema_version":1,"live_reads_enabled":false,"clients":{"example":{"ads_customer_id":"0000000000","ga4_property_id":"0","gtm_container_path":"accounts/0/containers/0","gsc_property":"sc-domain:example.com","public_origin":"https://example.com"}}}'
$config=Join-Path $root 'clients.json'
$stop=Join-Path $root 'STOP_ALL_READS.flag'
$marker='OFFLINE_CURRENT_PROFILE_ONLY'
function Write-NewText([string]$path,[string]$value) {
    $s=[IO.File]::Open($path,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None)
    try {$bytes=[Text.Encoding]::UTF8.GetBytes($value);$s.Write($bytes,0,$bytes.Length)}
    finally {$s.Dispose()}
}

if ($Prepare) {
    if (Test-Path -LiteralPath $root) {throw 'EXISTING_PROFILE_REVIEW_REQUIRED_NO_OVERWRITE'}
    if (-not $PSCmdlet.ShouldProcess('Current user MarketingEngine profile','Create synthetic-only local state directory')) {return}
    $acl=[Security.AccessControl.DirectorySecurity]::new()
    $acl.SetOwner($id.User)
    $acl.SetAccessRuleProtection($true,$false)
    foreach ($sid in @($id.User,$system,$admins)) {
        $rule=[Security.AccessControl.FileSystemAccessRule]::new(
            $sid,[Security.AccessControl.FileSystemRights]::FullControl,
            [Security.AccessControl.InheritanceFlags]'ContainerInherit,ObjectInherit',
            [Security.AccessControl.PropagationFlags]::None,
            [Security.AccessControl.AccessControlType]::Allow)
        $acl.AddAccessRule($rule)
    }
    # Only create the missing parent. Do not modify ACLs on existing parents.
    if (-not (Test-Path -LiteralPath $parent -PathType Container)) {
        [IO.Directory]::CreateDirectory($parent,$acl)|Out-Null
    }
    Assert-ProfilePath
    if (Test-Path -LiteralPath $root) {throw 'EXISTING_PROFILE_REVIEW_REQUIRED_NO_OVERWRITE'}
    # The new directory is created with its explicit ACL. Never change the ACL
    # of the existing dedicated-account directory or any existing profile.
    [IO.Directory]::CreateDirectory($root,$acl)|Out-Null
    Assert-ProfilePath
    Assert-CurrentProfileAcl
    Write-NewText $config $fixture
    Write-NewText $stop $marker
}
if (-not (Test-Path -LiteralPath $root -PathType Container)) {
    [pscustomobject]@{Status='NOT_PREPARED';Profile='CURRENT_USER_OFFLINE';LiveReadReleased=$false;LiveWriteAllowed=$false}|ConvertTo-Json -Compress
    return
}
Assert-CurrentProfileAcl
foreach ($file in @($config,$stop)) {
    $item=Get-Item -LiteralPath $file -Force
    if ($item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -or $item.Length -gt 4096) {throw 'PROFILE_FILE_REVIEW_REQUIRED'}
}
if ([IO.File]::ReadAllText($config) -cne $fixture -or [IO.File]::ReadAllText($stop) -cne $marker) {
    throw 'PROFILE_CONTENT_REVIEW_REQUIRED_NO_OVERWRITE'
}
[pscustomobject]@{
    Status='CURRENT_PROFILE_READY_OFFLINE'
    Profile='CURRENT_USER_OFFLINE'
    ExplicitDirectoryACL='PASS'
    SyntheticConfig='PASS'
    StopReadsFlag='PRESENT'
    DedicatedIdentityIsolation='NOT_APPLICABLE'
    SameUserProcessIsolation='NOT_PROVIDED'
    ProviderAccess='NOT_RUN'
    LiveReadReleased=$false
    LiveWriteAllowed=$false
}|ConvertTo-Json -Compress
