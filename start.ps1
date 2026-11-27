param(
    [int]$Port = 8765,
    [int]$CdpPort = 9222,
    [string]$Workspace = "",
    [switch]$Reload,
    [switch]$NoIdeLaunch,
    [switch]$NoBrowser,
    [switch]$LocalOnly
)

$ErrorActionPreference = "Stop"
$RootDir = $PSScriptRoot
$CompanionDir = Join-Path $RootDir "companion"
$VenvPython = Join-Path $CompanionDir ".venv\Scripts\python.exe"

if (-not (Test-Path $VenvPython)) {
    throw "Companion environment not initialized. Run .\setup.ps1 first."
}

if (-not $NoIdeLaunch) {
    & (Join-Path $CompanionDir "scripts\launch_antigravity_cdp.ps1") -CdpPort $CdpPort -Workspace $Workspace
}

if (-not $NoBrowser) {
    Start-Job -ScriptBlock {
        param($p)
        Start-Sleep -Seconds 2
        Start-Process "https://localhost:$p/pair"
    } -ArgumentList $Port | Out-Null
}

& (Join-Path $CompanionDir "scripts\start_companion.ps1") `
    -Port $Port `
    -UseHttps `
    -Reload:$Reload `
    -LocalOnly:$LocalOnly
