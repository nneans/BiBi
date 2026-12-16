[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string]$Sample,
    [Parameter(Mandatory=$true)][string]$Blind,
    [Parameter(Mandatory=$true)][string[]]$Labels,
    [Parameter(Mandatory=$true)][string]$Summary,
    [string]$Baseline,
    [string]$ConfigPath = (Join-Path $env:LOCALAPPDATA 'BiBiAnalysisWorker\config.json'),
    [ValidateSet('replay','holdout')][string]$Profile = 'holdout',
    [ValidateRange(1,1000)][int]$MaxCalls = 84
)

$ErrorActionPreference = 'Stop'
$configFile = (Resolve-Path -LiteralPath $ConfigPath).Path
$config = Get-Content -LiteralPath $configFile -Raw -Encoding UTF8 | ConvertFrom-Json
$claudeFile = Join-Path (Split-Path -Parent $configFile) 'claude-shadow.json'
$claude = Get-Content -LiteralPath $claudeFile -Raw -Encoding UTF8 | ConvertFrom-Json
if ($claude.enabled -ne $true -or $claude.model -notmatch '^claude-[A-Za-z0-9._-]{1,100}$') {
    throw 'This legacy API tool requires an existing API enrollment. Use the subscription worker guide for Claude web.'
}
$comparisonCache = Join-Path $config.cache_dir 'claude-comparison'
$arguments = @(
    (Join-Path $PSScriptRoot 'benchmark_hybrid.py'),
    '--sample', (Resolve-Path -LiteralPath $Sample).Path,
    '--blind', (Resolve-Path -LiteralPath $Blind).Path,
    '--labels'
)
foreach ($path in $Labels) { $arguments += (Resolve-Path -LiteralPath $path).Path }
$arguments += @('--run-adapter','--repo',$config.repo_path,'--cache',$comparisonCache,
                '--profile',$Profile,'--summary',$Summary)
if ($Baseline) { $arguments += @('--baseline', (Resolve-Path -LiteralPath $Baseline).Path) }

$vars = [ordered]@{
    ANTHROPIC_API_KEY = $null
    BIBI_CLAUDE_MODEL = [string]$claude.model
    BIBI_CLAUDE_DAILY_CALLS = [string]$MaxCalls
    BIBI_DEVICE = if ($config.device) { [string]$config.device } else { 'auto' }
    HF_HUB_OFFLINE = '1'
    TRANSFORMERS_OFFLINE = '1'
    PYTHONUTF8 = '1'
}
$previous = @{}
foreach ($name in $vars.Keys) { $previous[$name] = [Environment]::GetEnvironmentVariable($name, 'Process') }
$secret = $null
$pointer = [IntPtr]::Zero
try {
    $secret = ConvertTo-SecureString -String $claude.protected_key
    $pointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secret)
    $vars['ANTHROPIC_API_KEY'] = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer)
    foreach ($name in $vars.Keys) { [Environment]::SetEnvironmentVariable($name, $vars[$name], 'Process') }
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer)
    $pointer = [IntPtr]::Zero
    $vars['ANTHROPIC_API_KEY'] = $null
    & $config.python_path @arguments
    $result = $LASTEXITCODE
} finally {
    foreach ($name in $vars.Keys) { [Environment]::SetEnvironmentVariable($name, $previous[$name], 'Process') }
    if ($pointer -ne [IntPtr]::Zero) { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer) }
    if ($secret) { $secret.Dispose() }
}
exit $result
