param(
    [string]$TaskName = "AntigravityRemoteCompanion",
    [int]$Port = 8765
)

$ErrorActionPreference = "Stop"
$StartScript = Join-Path $PSScriptRoot "start_companion.ps1"

$Action = New-ScheduledTaskAction `
    -Execute "powershell.exe" `
    -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$StartScript`" -Port $Port -UseHttps"

$Trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME

$Settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -RestartCount 999 `
    -RestartInterval (New-TimeSpan -Minutes 1) `
    -ExecutionTimeLimit (New-TimeSpan -Days 0)

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $Action `
    -Trigger $Trigger `
    -Settings $Settings `
    -Description "Antigravity Remote Windows Companion (user-session auto-start & crash restart)" `
    -Force | Out-Null

Write-Host "Registered Scheduled Task '$TaskName' (runs at logon for $env:USERNAME, auto-restarts on failure)."
Write-Host "To start it immediately, run: Start-ScheduledTask -TaskName '$TaskName'"
