param(
    [int]$Port = 8765,
    [switch]$UseHttps,
    [switch]$Reload,
    [switch]$LocalOnly
)

$ErrorActionPreference = "Stop"
$CompanionDir = Split-Path -Parent $PSScriptRoot
$PythonExe = Join-Path $CompanionDir ".venv\Scripts\python.exe"
$CertFile = Join-Path $CompanionDir "certs\cert.pem"
$KeyFile = Join-Path $CompanionDir "certs\key.pem"

if (-not (Test-Path $PythonExe)) {
    throw "Companion venv not found at $PythonExe"
}

Set-Location $CompanionDir
$env:AG_REMOTE_PORT = "$Port"
$BindHost = if ($LocalOnly) { "127.0.0.1" } else { "0.0.0.0" }
$UvicornArgs = @("-m", "uvicorn", "app.main:app", "--host", $BindHost, "--port", "$Port")
if ($Reload) {
    $UvicornArgs += @("--reload", "--reload-dir", "app")
}

if ($UseHttps -or ((Test-Path $CertFile) -and (Test-Path $KeyFile))) {
    if (-not ((Test-Path $CertFile) -and (Test-Path $KeyFile))) {
        & $PythonExe "scripts\generate_lan_cert.py"
    }
    $env:AG_REMOTE_SCHEME = "https"
    Write-Host "Starting Antigravity Remote Companion (HTTPS/WSS) on port $Port..."
    $UvicornArgs += @("--ssl-certfile", $CertFile, "--ssl-keyfile", $KeyFile)
} else {
    $env:AG_REMOTE_SCHEME = "http"
    Write-Host "Starting Antigravity Remote Companion (HTTP/WS) on port $Port..."
}
& $PythonExe @UvicornArgs
