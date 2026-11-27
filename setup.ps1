param(
    [int]$Port = 8765,
    [switch]$RebuildUi,
    [switch]$ForceCerts,
    [switch]$InstallAutoStart,
    [switch]$InstallShortcut
)

$ErrorActionPreference = "Stop"
$RootDir = $PSScriptRoot
$CompanionDir = Join-Path $RootDir "companion"
$MobileDir = Join-Path $RootDir "mobile"
$VenvDir = Join-Path $CompanionDir ".venv"
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"
$DistIndex = Join-Path $MobileDir "dist\index.html"
$CertFile = Join-Path $CompanionDir "certs\cert.pem"
$DbFile = Join-Path $CompanionDir "data\companion.db"

Write-Host "=== Antigravity Remote Setup ===" -ForegroundColor Cyan

# 1. Locate Python 3.11+
$PythonCmd = $null
if (Get-Command py -ErrorAction SilentlyContinue) {
    $PythonCmd = @("py", "-3")
} elseif (Get-Command python -ErrorAction SilentlyContinue) {
    $PythonCmd = @("python")
} else {
    throw "Python 3.11+ not found. Install from https://www.python.org/downloads/ (check 'Add Python to PATH')."
}

$PyVer = if ($PythonCmd.Count -gt 1) { & $PythonCmd[0] $PythonCmd[1] --version } else { & $PythonCmd[0] --version }
Write-Host "[1/5] Using $PyVer"

# 2. Backup existing companion.db before upgrade if present
if (Test-Path $DbFile) {
    $BackupDir = Join-Path $CompanionDir "data\backups"
    New-Item -ItemType Directory -Path $BackupDir -Force | Out-Null
    $Stamp = Get-Date -Format "yyyyMMdd-HHmmss"
    Copy-Item $DbFile (Join-Path $BackupDir "companion-$Stamp.db") -Force
    Write-Host "[2/5] Backed up existing companion.db -> data\backups\companion-$Stamp.db"
} else {
    Write-Host "[2/5] Fresh install (no existing companion.db)"
}

# 3. Create venv & install companion dependencies
if (-not (Test-Path $VenvPython)) {
    Write-Host "[3/5] Creating Python virtual environment..."
    if ($PythonCmd.Count -gt 1) {
        & $PythonCmd[0] $PythonCmd[1] -m venv $VenvDir
    } else {
        & $PythonCmd[0] -m venv $VenvDir
    }
}
Write-Host "[3/5] Installing Python dependencies..."
& $VenvPython -m pip install --upgrade pip -q
& $VenvPython -m pip install -r (Join-Path $CompanionDir "requirements.txt") -q

# 4. Build mobile PWA only if dist is missing or -RebuildUi requested
if ($RebuildUi -or -not (Test-Path $DistIndex)) {
    if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
        throw "mobile/dist is not pre-built and Node.js (npm) was not found. Install Node.js LTS from https://nodejs.org/"
    }
    Write-Host "[4/5] Building mobile PWA (npm install && npm run build)..."
    Push-Location $MobileDir
    try {
        npm install
        npm run build
    } finally {
        Pop-Location
    }
} else {
    Write-Host "[4/5] Using pre-built mobile/dist (pass -RebuildUi to rebuild)"
}

# 5. Generate local LAN TLS certificate
if ($ForceCerts -or -not (Test-Path $CertFile)) {
    Write-Host "[5/5] Generating LAN TLS certificate..."
    & $VenvPython (Join-Path $CompanionDir "scripts\generate_lan_cert.py")
} else {
    Write-Host "[5/5] Existing TLS certificate found in companion/certs (pass -ForceCerts to regenerate)"
}

# Check Antigravity IDE installation
$IdeFound = @(
    "$env:LOCALAPPDATA\Programs\Antigravity IDE\Antigravity IDE.exe",
    "$env:LOCALAPPDATA\Programs\Antigravity\Antigravity.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $IdeFound) {
    Write-Warning "Antigravity IDE was not detected in $env:LOCALAPPDATA\Programs\. Install Google Antigravity IDE before starting."
}

# Optional Windows Firewall check (non-fatal if not elevated)
$FwRule = Get-NetFirewallRule -DisplayName "Antigravity Remote Companion ($Port)" -ErrorAction SilentlyContinue
if (-not $FwRule) {
    try {
        New-NetFirewallRule -DisplayName "Antigravity Remote Companion ($Port)" -Direction Inbound -Protocol TCP -LocalPort $Port -Action Allow -Profile Private -ErrorAction Stop | Out-Null
        Write-Host "Added Private network Windows Firewall rule for TCP port $Port." -ForegroundColor Green
    } catch {
        Write-Host "Note: If your phone cannot connect over Wi-Fi, allow TCP port $Port in Windows Firewall (or run setup.ps1 as Administrator)." -ForegroundColor Yellow
    }
}

if ($InstallAutoStart) {
    & (Join-Path $CompanionDir "scripts\install_windows_task.ps1") -Port $Port
}

if ($InstallShortcut) {
    & (Join-Path $CompanionDir "scripts\install_shortcut.ps1") -Port $Port
}

Write-Host ""
Write-Host "Setup complete! Start Antigravity Remote anytime with:" -ForegroundColor Green
Write-Host "  .\start.ps1" -ForegroundColor White
