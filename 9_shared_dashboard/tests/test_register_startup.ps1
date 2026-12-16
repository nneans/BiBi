$ErrorActionPreference = 'Stop'
$registrations = [System.Collections.Generic.List[object]]::new()

# All scheduler commands are replaced so these checks never register a Windows task.
function New-ScheduledTaskAction {
    param($Execute, $Argument, $WorkingDirectory)
    [pscustomobject]@{ Argument = $Argument }
}
function New-ScheduledTaskTrigger {
    param([switch]$AtLogOn, $User, [switch]$Once, $At, $RepetitionInterval, $RepetitionDuration)
    [pscustomobject]@{
        Logon = $AtLogOn.IsPresent
        User = $User
        Once = $Once.IsPresent
        At = $At
        Interval = $RepetitionInterval
        DurationSupplied = $PSBoundParameters.ContainsKey('RepetitionDuration')
    }
}
function New-ScheduledTaskPrincipal {
    param($UserId, $LogonType, $RunLevel)
    [pscustomobject]@{ LogonType = $LogonType; RunLevel = $RunLevel }
}
function New-ScheduledTaskSettingsSet {
    param($MultipleInstances, [switch]$StartWhenAvailable, $RestartCount, $RestartInterval,
        $ExecutionTimeLimit, [switch]$AllowStartIfOnBatteries, [switch]$DontStopIfGoingOnBatteries, [switch]$Hidden)
    [pscustomobject]@{ MultipleInstances = $MultipleInstances }
}
function Register-ScheduledTask {
    param($TaskName, $Action, $Trigger, $Principal, $Settings, $Description, [switch]$Force)
    $registrations.Add([pscustomobject]@{
        Action = $Action
        Triggers = @($Trigger)
        Principal = $Principal
        Settings = $Settings
    })
}

$worker = Join-Path (Split-Path -Parent $PSScriptRoot) 'analysis-worker'
$entrypoint = Join-Path $worker 'register-startup.ps1'
& $entrypoint -ConfigPath $PSCommandPath
$standard = $registrations[0]
if ($standard.Triggers.Count -ne 1 -or -not $standard.Triggers[0].Logon -or
        $standard.Action.Argument -match '-AutomaticClaude') {
    throw 'Default registration should run the existing worker at Windows sign-in.'
}

& $entrypoint -ConfigPath $PSCommandPath -PollMinutes 5
$periodic = $registrations[1]
$timer = $periodic.Triggers | Where-Object Once
if ($periodic.Triggers.Count -ne 2 -or -not $periodic.Triggers[0].Logon -or
        $timer.Interval.TotalMinutes -ne 5 -or $timer.DurationSupplied -or
        $periodic.Action.Argument -notmatch '-AutomaticClaude$' -or
        $periodic.Principal.LogonType -ne 'Interactive' -or $periodic.Principal.RunLevel -ne 'Limited' -or
        $periodic.Settings.MultipleInstances -ne 'IgnoreNew') {
    throw 'Optional registration should run an interactive non-overlapping automatic poll at sign-in and every five minutes.'
}
Write-Host 'Default and periodic registration options verified with mocked scheduler commands.'
