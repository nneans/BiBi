[CmdletBinding()]
param(
    [ValidateRange(1,25)]
    [int]$BatchSize = 25,
    [ValidateSet('Post','Pre')]
    [string]$Mode = 'Post',
    [string]$ConfigPath = (Join-Path $env:LOCALAPPDATA 'BiBiAnalysisWorker\config.json'),
    [switch]$Enable,
    [switch]$Disable
)

$ErrorActionPreference = 'Stop'
if ($Enable -and $Disable) { throw 'Specify either -Enable or -Disable.' }
$state = Split-Path -Parent (Resolve-Path -LiteralPath $ConfigPath).Path
$destination = Join-Path $state 'claude-subscription.json'
$candidate = Join-Path $state ('claude-subscription.' + [Guid]::NewGuid().ToString('N') + '.tmp')
$backup = $candidate + '.backup'
try {
    $enrollment = [Guid]::NewGuid().ToString('N')
    if ([IO.File]::Exists($destination)) {
        $previous = Get-Content -LiteralPath $destination -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($previous.enrollment -match '^[a-f0-9]{32}$') {
            $enrollment = $previous.enrollment
        }
    }
    if ($Disable) {
        $settings = @{ enabled = $false; enrollment = $enrollment }
    } else {
        $settings = @{
            enabled = $true
            enrollment = $enrollment
            batch_size = $BatchSize
            mode = $Mode
        }
    }
    [IO.File]::WriteAllText($candidate, ($settings | ConvertTo-Json -Compress), [Text.UTF8Encoding]::new($false))
    if ([IO.File]::Exists($destination)) {
        [IO.File]::Replace($candidate, $destination, $backup)
    } else {
        [IO.File]::Move($candidate, $destination)
    }
    if ($Disable) {
        Write-Host 'Claude subscription file exchange disabled.'
    } else {
        $folder = if ($Mode -eq 'Post') { 'claude-post-review' } else { 'claude-exchange' }
        Write-Host "Claude subscription $Mode review enabled (up to $BatchSize reviews per batch)."
        if ($Mode -eq 'Pre') { Write-Host 'AutomaticClaude also checks the local model findings in a second pass through the same claude-inbox.' }
        Write-Host (Join-Path $state $folder)
    }
} finally {
    if ([IO.File]::Exists($candidate)) { [IO.File]::Delete($candidate) }
    if ([IO.File]::Exists($backup)) { [IO.File]::Delete($backup) }
}
