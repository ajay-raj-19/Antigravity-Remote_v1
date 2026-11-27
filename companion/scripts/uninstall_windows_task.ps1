param(
    [string]$TaskName = "AntigravityRemoteCompanion"
)

Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
Write-Host "Removed Scheduled Task '$TaskName' (if it existed)."
