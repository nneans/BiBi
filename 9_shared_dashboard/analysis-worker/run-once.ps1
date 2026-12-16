[CmdletBinding()]
param(
    [string]$ConfigPath = (Join-Path $env:LOCALAPPDATA 'BiBiAnalysisWorker\config.json'),
    [switch]$Force,
    [switch]$LocalOnly,
    [switch]$Check,
    [switch]$AutomaticClaude,
    [switch]$PrepareTraining,
    [switch]$TrainModel
)
$ErrorActionPreference = 'Stop'
$process = $null
$secure = $null
$pointer = [IntPtr]::Zero
$start = $null
try {
    $training = $PrepareTraining -or $TrainModel
    if ($training -and (($PrepareTraining -and $TrainModel) -or $AutomaticClaude -or $LocalOnly -or $Check -or $Force)) {
        throw 'Choose one training or analysis mode.'
    }
    if ($AutomaticClaude -and ($LocalOnly -or $Check)) { throw 'Choose one worker mode.' }
    $configFile = (Resolve-Path -LiteralPath $ConfigPath).Path
    $config = Get-Content -LiteralPath $configFile -Raw -Encoding UTF8 | ConvertFrom-Json
    $device = 'auto'
    if ($config.PSObject.Properties.Name -contains 'device') { $device = [string]$config.device }
    if ($device -notin @('auto','cpu','cuda')) { throw 'Invalid analysis device configuration.' }
    $encrypted = [IO.File]::ReadAllText($config.token_path)
    $secure = ConvertTo-SecureString -String $encrypted
    if ($secure.Length -eq 0) { throw 'The worker token is empty.' }
    $start = New-Object Diagnostics.ProcessStartInfo
    $start.FileName = $config.python_path
    $start.WorkingDirectory = $PSScriptRoot
    $start.UseShellExecute = $false
    $start.CreateNoWindow = $true
    $start.RedirectStandardOutput = [bool]$training
    $runner = Join-Path $PSScriptRoot $(if ($Check) { 'check_worker.py' } elseif ($training) { 'retrain_driver.py' } else { 'runner.py' })
    if ($runner.Contains('"') -or $configFile.Contains('"')) { throw 'Invalid file path.' }
    $start.Arguments = '"' + $runner + '" --config "' + $configFile + '"'
    if ($Force -and -not $Check) { $start.Arguments += ' --force' }
    if ($AutomaticClaude) { $start.Arguments += ' --automatic-claude' }
    if ($training) { $start.Arguments += $(if ($TrainModel) { ' --action fit' } else { ' --action prepare' }) }
    # Secret is placed only in the child environment, never the parent's environment,
    # command line, config JSON, transcript, or console output.
    $start.EnvironmentVariables.Remove('BIBI_WORKER_TOKEN')
    if (-not $Check) {
        $pointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
        $start.EnvironmentVariables['BIBI_WORKER_TOKEN'] = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer)
    }
    $start.EnvironmentVariables['PYTHONUNBUFFERED'] = '1'
    $start.EnvironmentVariables['BIBI_DEVICE'] = $device
    foreach ($name in @('BIBI_HYBRID_MODE','BIBI_HYBRID_EPOCH','ANTHROPIC_API_KEY','ANTHROPIC_AUTH_TOKEN',
                          'BIBI_CLAUDE_MODEL','BIBI_CLAUDE_DAILY_CALLS','BIBI_SUBSCRIPTION_EXCHANGE_DIR','BIBI_SUBSCRIPTION_POST_EXCHANGE_DIR',
                          'BIBI_SUBSCRIPTION_BATCH_SIZE','BIBI_SUBSCRIPTION_LOCAL_ONLY','BIBI_SUBSCRIPTION_AUTOMATIC')) {
        $start.EnvironmentVariables.Remove($name)
    }
    $state = Split-Path -Parent $configFile
    $claudeConfig = Join-Path $state 'claude-subscription.json'
    if (-not $Check -and -not $training -and (Test-Path -LiteralPath $claudeConfig -PathType Leaf)) {
        $settings = Get-Content -LiteralPath $claudeConfig -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($settings.enabled -eq $true) {
            $mode = if ($settings.PSObject.Properties.Name -contains 'mode') { $settings.mode } else { 'Post' }
            if ($settings.enrollment -notmatch '^[a-f0-9]{32}$' -or $settings.batch_size -notin (1..25) -or $mode -notin @('Post','Pre')) {
                throw 'Invalid Claude subscription settings.'
            }
            $start.EnvironmentVariables['BIBI_HYBRID_MODE'] = if ($mode -eq 'Post') { 'claude-subscription-post' } else { 'claude-subscription' }
            $start.EnvironmentVariables['BIBI_HYBRID_EPOCH'] = [string]$settings.enrollment
            $start.EnvironmentVariables['BIBI_SUBSCRIPTION_BATCH_SIZE'] = [string]$settings.batch_size
            $folder = if ($mode -eq 'Post') { 'claude-post-review' } else { 'claude-exchange' }
            $start.EnvironmentVariables['BIBI_SUBSCRIPTION_EXCHANGE_DIR'] = Join-Path $state $folder
            if ($LocalOnly) { $start.EnvironmentVariables['BIBI_SUBSCRIPTION_LOCAL_ONLY'] = '1' }
        }
    }
    if ($AutomaticClaude -and $start.EnvironmentVariables['BIBI_HYBRID_MODE'] -ne 'claude-subscription') {
        Write-Host 'For automatic Claude pre- and post-review, enable the subscription with configure-claude.ps1 -Enable -Mode Pre.'
        exit 1
    }
    $process = [Diagnostics.Process]::Start($start)
    $start.EnvironmentVariables.Remove('BIBI_WORKER_TOKEN')
    if ($pointer -ne [IntPtr]::Zero) {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer)
        $pointer = [IntPtr]::Zero
    }
    $secure.Dispose()
    $secure = $null
    if ($training) {
        while ($null -ne ($line = $process.StandardOutput.ReadLine())) { Write-Host $line }
    }
    $process.WaitForExit()
    $result = $process.ExitCode
} catch {
    # Exception text from external tools and pipeline dependencies may contain data.
    Write-Host 'Analysis worker could not start. Check this Windows account enrollment and file paths.'
    $result = 1
} finally {
    if ($start) { $start.EnvironmentVariables.Remove('BIBI_WORKER_TOKEN') }
    if ($pointer -ne [IntPtr]::Zero) { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer) }
    if ($secure) { $secure.Dispose() }
    if ($process) { $process.Dispose() }
}
exit $result
