#Requires -Version 5.1
# Read-only operational audit. No changes to existing ACLs or file contents.
param([Parameter(Mandatory=$true)][string]$Root,[switch]$PreparedOnly)
$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
$id=[Security.Principal.WindowsIdentity]::GetCurrent()
$principal=[Security.Principal.WindowsPrincipal]::new($id)
if ($principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {throw 'NON_ELEVATED_REQUIRED'}
$expectedRoot=Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'Webactueel\MarketingEngine'
if ([IO.Path]::GetFullPath($Root) -ine [IO.Path]::GetFullPath($expectedRoot)) {throw 'PRIVATE_ROOT_MISMATCH'}
$allowed=@($id.User.Value,'S-1-5-18','S-1-5-32-544')
function Assert-Path([string]$Path,[bool]$Directory) {
    $item=Get-Item -LiteralPath $Path -Force
    if ($item.PSIsContainer -ne $Directory) {throw 'PRIVATE_ITEM_TYPE'}
    while ($null -ne $item) {
        if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {throw 'PRIVATE_REPARSE'}
        if ($item -is [IO.DirectoryInfo]) {$item=$item.Parent}
        elseif ($item -is [IO.FileInfo]) {$item=$item.Directory}
        else {throw 'LOCAL_FILESYSTEM_REQUIRED'}
    }
}
function Assert-Acl([string]$Path,[bool]$Directory) {
    Assert-Path $Path $Directory
    $acl=Get-Acl -LiteralPath $Path
    $owner=$acl.GetOwner([Security.Principal.SecurityIdentifier]).Value
    if ($Directory) {
        if ($owner -ne $id.User.Value -or -not $acl.AreAccessRulesProtected) {throw 'PRIVATE_ROOT_ACL'}
    } elseif ($owner -notin $allowed) {throw 'PRIVATE_FILE_OWNER'}
    $raw=[Security.AccessControl.RawSecurityDescriptor]::new($acl.GetSecurityDescriptorBinaryForm(),0)
    if ($null -eq $raw.DiscretionaryAcl -or
        -not ($raw.ControlFlags -band [Security.AccessControl.ControlFlags]::DiscretionaryAclPresent)) {throw 'NULL_DACL'}
    $rules=@($acl.GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier]))
    if ($rules.Count -ne 3 -or $raw.DiscretionaryAcl.Count -ne 3) {throw 'PRIVATE_ACL_RULE_COUNT'}
    for ($index=0; $index -lt $raw.DiscretionaryAcl.Count; $index++) {
        $ace=$raw.DiscretionaryAcl[$index]
        if ($ace -isnot [Security.AccessControl.CommonAce] -or $ace.IsCallback -or
            $ace.AceQualifier -ne [Security.AccessControl.AceQualifier]::AccessAllowed -or
            $ace.SecurityIdentifier.Value -notin $allowed -or
            (([int]$ace.AceFlags -band [int][Security.AccessControl.AceFlags]::InheritOnly) -ne 0)) {throw 'PRIVATE_ACL_ACE'}
    }
    foreach ($sid in $allowed) {
        $r=@($rules|Where-Object {$_.IdentityReference.Value -eq $sid})
        if ($r.Count -ne 1 -or $r[0].AccessControlType -ne 'Allow' -or
            $r[0].FileSystemRights -ne [Security.AccessControl.FileSystemRights]::FullControl) {throw 'PRIVATE_ACL_RULE'}
        if ($Directory -and ($r[0].IsInherited -or
            $r[0].InheritanceFlags -ne [Security.AccessControl.InheritanceFlags]'ContainerInherit,ObjectInherit' -or
            $r[0].PropagationFlags -ne [Security.AccessControl.PropagationFlags]::None)) {throw 'PRIVATE_ROOT_INHERITANCE'}
    }
}
Assert-Acl $Root $true
$names=@('clients.json','ga4-pilot.json','oauth-desktop.json')
if (-not $PreparedOnly) {$names+=@('ga4-release.json')}
foreach ($name in @('STOP_ALL_READS.flag','ga4-pilot.attempted','ga4-pilot.consumed','ga4-pilot.report-started','ga4-owner-pilot-scope.json','ga4-owner-technical-acceptance.json','ga4-owner-evidence-project.json','ga4-owner-evidence-principal.json','ga4-owner-evidence-property.json','ga4-owner-evidence-hsm-key.json','ga4-owner-evidence-runtime.json','ga4-owner-evidence-live-risk.json')) {
    # Get-Item -Force detects present entries including links; any error other than
    # not found fails closed.
    try {
        $null=Get-Item -LiteralPath (Join-Path $Root $name) -Force -ErrorAction Stop
        $names+=@($name)
    } catch [System.Management.Automation.ItemNotFoundException] {}
}
# Risk acceptance files are private inputs too; reject link/ACL anomalies.
foreach ($item in @(Get-ChildItem -LiteralPath $Root -Force -Filter 'ga4-same-user-risk-acceptance-*.json')) {
    if ($item.Name -match '^ga4-same-user-risk-acceptance-[0-9]{8}\.json$') {$names+=@($item.Name)}
}
foreach ($name in $names) {Assert-Acl (Join-Path $Root $name) $false}
Write-Output 'GA4_PRIVATE_ACL_PASS'