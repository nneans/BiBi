[CmdletBinding()]
param(
    [ValidateSet('Plan','Status','Run')][string]$Action = 'Plan',
    [ValidatePattern('^[A-Za-z][A-Za-z0-9_-]{0,50}$')][string]$Job = 'existing-reviews',
    [ValidateRange(1,1000)][int]$BatchSize = 25,
    [string]$ConfigPath = (Join-Path $env:LOCALAPPDATA 'BiBiAnalysisWorker\config.json')
)

$ErrorActionPreference = 'Stop'
$configFile = (Resolve-Path -LiteralPath $ConfigPath).Path
$config = Get-Content -LiteralPath $configFile -Raw -Encoding UTF8 | ConvertFrom-Json
$arguments = @((Join-Path $PSScriptRoot 'backfill_hybrid.py'), $Action.ToLowerInvariant(),
               '--cache', $config.cache_dir, '--repo', $config.repo_path, '--job', $Job, '--max-reviews', "$BatchSize")
$vars = [ordered]@{
    PYTHONUTF8 = '1'
    HF_HUB_OFFLINE = '1'
    TRANSFORMERS_OFFLINE = '1'
    BIBI_DEVICE = if ($config.device) { [string]$config.device } else { 'auto' }
}
$secret = $null
$pointer = [IntPtr]::Zero
if ($Action -eq 'Run') {
    $claudeFile = Join-Path (Split-Path -Parent $configFile) 'claude-shadow.json'
    $claude = Get-Content -LiteralPath $claudeFile -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($claude.enabled -ne $true -or $claude.model -notmatch '^claude-[A-Za-z0-9._-]{1,100}$' -or
        $claude.daily_calls -notin (1..1000)) {
        throw 'This legacy API tool requires an existing API enrollment. Use the subscription worker guide for Claude web.'
    }
    $vars['BIBI_CLAUDE_MODEL'] = [string]$claude.model
    $vars['BIBI_CLAUDE_DAILY_CALLS'] = [string]$claude.daily_calls
    $vars['ANTHROPIC_API_KEY'] = $null
}
$previous = @{}
foreach ($name in $vars.Keys) { $previous[$name] = [Environment]::GetEnvironmentVariable($name, 'Process') }
try {
    if ($Action -eq 'Run') {
        $secret = ConvertTo-SecureString -String $claude.protected_key
        $pointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secret)
        $vars['ANTHROPIC_API_KEY'] = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer)
    }
    foreach ($name in $vars.Keys) { [Environment]::SetEnvironmentVariable($name, $vars[$name], 'Process') }
    if ($pointer -ne [IntPtr]::Zero) {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer)
        $pointer = [IntPtr]::Zero
        $vars['ANTHROPIC_API_KEY'] = $null
    }
    & $config.python_path @arguments
    $result = $LASTEXITCODE
} finally {
    foreach ($name in $vars.Keys) { [Environment]::SetEnvironmentVariable($name, $previous[$name], 'Process') }
    if ($pointer -ne [IntPtr]::Zero) { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer) }
    if ($secret) { $secret.Dispose() }
}
exit $result
