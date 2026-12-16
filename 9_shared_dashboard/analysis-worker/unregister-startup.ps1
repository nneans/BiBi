[CmdletBinding()]
param([string]$TaskName = 'BiBiReviewDailyAnalysis')
$ErrorActionPreference = 'Stop'
$task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($task) {
    $currentUser = [Security.Principal.WindowsIdentity]::GetCurrent()
    $owner = New-Object Security.Principal.NTAccount($task.Principal.UserId)
    try { $ownerSid = $owner.Translate([Security.Principal.SecurityIdentifier]).Value }
    catch { $ownerSid = $task.Principal.UserId }
    if ($ownerSid -ne $currentUser.User.Value) { throw 'This task belongs to a different Windows account.' }
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
}
Write-Host 'Sign-in task removed. Enrollment and checkpoints remain for manual runs.'
