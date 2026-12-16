[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string]$RepoPath,
    [Parameter(Mandatory=$true)][string]$PythonPath,
    [string]$ApiUrl = 'https://bibi.company-host-code-only.workers.dev',
    [string]$StateDir = (Join-Path $env:LOCALAPPDATA 'BiBiAnalysisWorker'),
    [string]$CacheDir = '',
    [ValidateSet('auto','cpu','cuda')][string]$Device = 'auto'
)
$ErrorActionPreference = 'Stop'
$sourceCommit = 'ea4bcfa6a872213e9fefb3a16fd2d19244a22f02'
$repo = (Resolve-Path -LiteralPath $RepoPath).Path
$python = (Resolve-Path -LiteralPath $PythonPath).Path
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) { throw 'PythonPath must be a Python executable.' }
$revision = & git -C $repo rev-parse HEAD 2>$null
if ($LASTEXITCODE -ne 0 -or $revision.Trim() -ne $sourceCommit) {
    throw "RepoPath must be the upstream BiBi checkout at $sourceCommit."
}
$uri = [Uri]$ApiUrl
if ($uri.Scheme -ne 'https' -or $uri.UserInfo -or $uri.Query -or $uri.Fragment -or $uri.AbsolutePath -ne '/') {
    throw 'ApiUrl must be an HTTPS site origin.'
}
$state = [IO.Path]::GetFullPath($StateDir)
if (-not $CacheDir) { $CacheDir = Join-Path $state 'cache' }
$cache = [IO.Path]::GetFullPath($CacheDir)
New-Item -ItemType Directory -Path $state -Force | Out-Null
# DPAPI is also bound to this Windows account and PC. Restrict enrollment files.
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$acl = New-Object Security.AccessControl.DirectorySecurity
$acl.SetOwner($identity.User)
$acl.SetAccessRuleProtection($true, $false)
$rule = New-Object Security.AccessControl.FileSystemAccessRule($identity.User, 'FullControl', 'ContainerInherit,ObjectInherit', 'None', 'Allow')
$acl.AddAccessRule($rule)
Set-Acl -LiteralPath $state -AclObject $acl
New-Item -ItemType Directory -Path $cache -Force | Out-Null
Set-Acl -LiteralPath $cache -AclObject $acl
$secret = Read-Host 'Separate BIBI worker token (not the dashboard password)' -AsSecureString
if ($secret.Length -eq 0) { throw 'Worker token cannot be empty.' }
try {
    $cipher = ConvertFrom-SecureString -SecureString $secret
    [IO.File]::WriteAllText((Join-Path $state 'worker-token.dpapi'), $cipher, [Text.Encoding]::ASCII)
    $config = [ordered]@{
        api_url = $uri.GetLeftPart([UriPartial]::Authority)
        repo_path = $repo
        python_path = $python
        cache_dir = $cache
        device = $Device.ToLowerInvariant()
        token_path = (Join-Path $state 'worker-token.dpapi')
    }
    [IO.File]::WriteAllText((Join-Path $state 'config.json'), ($config | ConvertTo-Json), (New-Object Text.UTF8Encoding($false)))
} finally {
    $secret.Dispose()
    $cipher = $null
}
Write-Host "Enrollment saved for the current Windows account: $(Join-Path $state 'config.json')"
Write-Host 'No scheduled task was created. Run run-once.ps1 first on the selected analysis PC.'
