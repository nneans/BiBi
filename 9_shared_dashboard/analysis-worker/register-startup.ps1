[CmdletBinding()]
param(
    [string]$ConfigPath = (Join-Path $env:LOCALAPPDATA 'BiBiAnalysisWorker\config.json'),
    [string]$TaskName = 'BiBiReviewDailyAnalysis',
    [ValidateRange(0, 44640)]
    [int]$PollMinutes = 0
)
$ErrorActionPreference = 'Stop'
$config = (Resolve-Path -LiteralPath $ConfigPath).Path
$script = Join-Path $PSScriptRoot 'run-once.ps1'
if (-not (Test-Path -LiteralPath $script -PathType Leaf)) { throw 'run-once.ps1 was not found.' }
if ($config.Contains('"') -or $script.Contains('"')) { throw 'Invalid file path.' }
$currentUser = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$arguments = '-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File "' + $script + '" -ConfigPath "' + $config + '"'
$triggers = @(New-ScheduledTaskTrigger -AtLogOn -User $currentUser)
$description = 'BiBi analysis after Windows sign-in; once per Seoul day, checkpoint resume.'
if ($PollMinutes -gt 0) {
    $arguments += ' -AutomaticClaude'
    $triggers += New-ScheduledTaskTrigger -Once -At ((Get-Date).AddMinutes($PollMinutes)) -RepetitionInterval (New-TimeSpan -Minutes $PollMinutes)
    $description = "BiBi automatic analysis at Windows sign-in and every $PollMinutes minutes while signed in."
}
$action = New-ScheduledTaskAction -Execute "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe" -Argument $arguments -WorkingDirectory $PSScriptRoot
$principal = New-ScheduledTaskPrincipal -UserId $currentUser -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 5) -ExecutionTimeLimit (New-TimeSpan -Days 2) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -Hidden
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $triggers -Principal $principal -Settings $settings -Description $description -Force | Out-Null
if ($PollMinutes -gt 0) {
    Write-Host "Registered $TaskName for Windows sign-in by $currentUser and every $PollMinutes minutes while signed in."
} else {
    Write-Host "Registered $TaskName for Windows sign-in by $currentUser."
}
Write-Host 'This is Windows user sign-in, not PC power-on or dashboard website login.'
