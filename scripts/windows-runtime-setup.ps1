# Owner-operated setup. Default: inventory only. Never run privileged code
# directly from an unreviewed or user-writable checkout.
[CmdletBinding(SupportsShouldProcess=$true)]
param([switch]$Provision)

$ErrorActionPreference = 'Stop'
$Account = 'MarketingEngine'
$Description = 'Restricted MarketingEngine runtime'
$Root = Join-Path $env:ProgramData 'WebactueelMarketingEngine'
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [Security.Principal.WindowsPrincipal]::new($identity)
$elevated = $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
# Validate this platform's description limit before requesting a password.
$descriptionRule = (Get-Command New-LocalUser).Parameters['Description'].Attributes |
    Where-Object { $_ -is [System.Management.Automation.ValidateLengthAttribute] } |
    Select-Object -First 1
if ($Description.Length -gt 48 -or ($null -ne $descriptionRule -and
    $Description.Length -gt $descriptionRule.MaxLength)) {
    throw 'ACCOUNT_DESCRIPTION_TOO_LONG'
}
$existing = Get-LocalUser -Name $Account -ErrorAction SilentlyContinue
$directoryExists = Test-Path -LiteralPath $Root
$adminSid = [Security.Principal.SecurityIdentifier]::new('S-1-5-32-544')
$systemSid = [Security.Principal.SecurityIdentifier]::new('S-1-5-18')
$usersSid = [Security.Principal.SecurityIdentifier]::new('S-1-5-32-545')

if (-not $Provision) {
    [pscustomobject]@{
        Status = 'AUDIT_ONLY'
        Elevated = $elevated
        DedicatedAccountExists = [bool]$existing
        RuntimeDirectoryExists = $directoryExists
        Isolation = 'NOT_RUN'
        GoogleAuthorization = 'NOT_RUN'
        LiveReadReleased = $false
        LiveWriteAllowed = $false
    } | ConvertTo-Json -Compress
    return
}

if (-not $elevated) { throw 'OWNER_ELEVATION_REQUIRED' }
if ($existing -or $directoryExists) { throw 'EXISTING_TARGET_REVIEW_REQUIRED: no overwrite' }
$parent = Get-Item -LiteralPath (Split-Path -Parent $Root) -Force
if ($parent.Attributes -band [IO.FileAttributes]::ReparsePoint) {
    throw 'REPARSE_POINT_BLOCKED'
}
if (-not $PSCmdlet.ShouldProcess("$Account / $Root", 'Create a standard local account and private runtime directory')) { return }

# The owner enters the password in the LOCAL elevated console, not in ChatGPT,
# NovaCloud Commander or another remote executor, command arguments, a file, or process output.
$password = Read-Host 'Enter a strong password for the dedicated local account' -AsSecureString
$createdAccount = $false
$createdRoot = $false
try {
    if ($password.Length -lt 14) { throw 'PASSWORD_TOO_SHORT' }
    $user = New-LocalUser -Name $Account -Password $password -Description $Description
    $createdAccount = $true
    $members = @(Get-LocalGroupMember -SID $usersSid)
    if ($user.SID.Value -notin @($members | ForEach-Object {$_.SID.Value})) {
        Add-LocalGroupMember -SID $usersSid -Member $user
    }
    $admins = @(Get-LocalGroupMember -SID $adminSid)
    if ($user.SID.Value -in @($admins | ForEach-Object {$_.SID.Value})) {
        throw 'UNEXPECTED_ADMIN_MEMBERSHIP'
    }
    $acl = [Security.AccessControl.DirectorySecurity]::new()
    $acl.SetOwner($adminSid)
    $acl.SetAccessRuleProtection($true, $false)
    $inheritance = [Security.AccessControl.InheritanceFlags]'ContainerInherit,ObjectInherit'
    foreach ($sid in @($adminSid, $systemSid, $user.SID)) {
        $rights = if ($sid.Value -eq $user.SID.Value) {'Modify'} else {'FullControl'}
        $rule = [Security.AccessControl.FileSystemAccessRule]::new(
            $sid, [Security.AccessControl.FileSystemRights]$rights, $inheritance,
            [Security.AccessControl.PropagationFlags]::None,
            [Security.AccessControl.AccessControlType]::Allow)
        $acl.AddAccessRule($rule)
    }
    # No sensitive data is written. Apply the ACL before any subsequent use.
    New-Item -ItemType Directory -Path $Root -ErrorAction Stop | Out-Null
    $createdRoot = $true
    $target = Get-Item -LiteralPath $Root -Force
    if ($target.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'REPARSE_POINT_BLOCKED' }
    Set-Acl -LiteralPath $Root -AclObject $acl
    $actual = Get-Acl -LiteralPath $Root
    $rules = @($actual.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier]))
    if (-not $actual.AreAccessRulesProtected -or $rules.Count -ne 3 -or
        @($rules | Where-Object {$_.IsInherited -or $_.AccessControlType -ne 'Allow'}).Count -ne 0) {
        throw 'ACL_READBACK_FAILED'
    }
    $expected = @($adminSid.Value,$systemSid.Value,$user.SID.Value)
    if (@($rules | Where-Object {$_.IdentityReference.Value -notin $expected}).Count -ne 0) {
        throw 'ACL_IDENTITY_MISMATCH'
    }
    foreach ($sid in $expected) {
        $rule = @($rules | Where-Object {$_.IdentityReference.Value -eq $sid})
        $required = if ($sid -eq $user.SID.Value) {
            [Security.AccessControl.FileSystemRights]::Modify
        } else { [Security.AccessControl.FileSystemRights]::FullControl }
        if ($rule.Count -ne 1 -or $rule[0].FileSystemRights -ne ($required -bor [Security.AccessControl.FileSystemRights]::Synchronize)) {
            throw 'ACL_RIGHTS_MISMATCH'
        }
    }
    [pscustomobject]@{
        Status = 'PROVISIONED_PENDING_INDEPENDENT_TEST'
        DedicatedAccountExists = $true
        RuntimeDirectoryExists = $true
        ExplicitAclReadback = 'PASS'
        Isolation = 'NOT_RUN'
        DesktopCommanderRebound = $false
        GoogleAuthorization = 'NOT_RUN'
        LiveReadReleased = $false
        LiveWriteAllowed = $false
    } | ConvertTo-Json -Compress
} catch {
    # Fail closed: leave exact newly created artifacts for owner inspection.
    # Never delete a pre-existing account/directory or try another privilege path.
    if ($createdAccount) { Disable-LocalUser -Name $Account -ErrorAction SilentlyContinue }
    Write-Warning ('Provisioning incomplete; new account disabled if possible. Owner must inspect and clean up before retry. Runtime created: ' + $createdRoot)
    throw
} finally {
    if ($null -ne $password) { $password.Dispose() }
}
