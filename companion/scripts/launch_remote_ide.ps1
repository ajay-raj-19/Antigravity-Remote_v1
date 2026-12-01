param(
    [int]$Port = 8765,
    [int]$CdpPort = 9222,
    [string]$Workspace = "",
    [switch]$KeepAlive,
    [switch]$OpenPair
)

$ErrorActionPreference = "Stop"
$CompanionDir = Split-Path -Parent $PSScriptRoot
$RootDir = Split-Path -Parent $CompanionDir
$VenvPython = Join-Path $CompanionDir ".venv\Scripts\python.exe"
$DataDir = Join-Path $CompanionDir "data"
$CertFile = Join-Path $CompanionDir "certs\cert.pem"
$KeyFile = Join-Path $CompanionDir "certs\key.pem"

if (-not (Test-Path $VenvPython)) {
    throw "Companion environment not initialized at $VenvPython. Run setup.ps1 first."
}

$IdeCandidates = @(
    "$env:LOCALAPPDATA\Programs\Antigravity IDE\Antigravity IDE.exe",
    "$env:LOCALAPPDATA\Programs\Antigravity\Antigravity.exe"
)
$IdeExe = $IdeCandidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $IdeExe) {
    throw "Antigravity IDE executable not found in $env:LOCALAPPDATA\Programs\"
}

function Get-IdeProcesses {
    @(Get-Process -ErrorAction SilentlyContinue | Where-Object {
        $_.ProcessName -in @("Antigravity IDE", "Antigravity")
    })
}

function Test-PortListening([int]$TargetPort) {
    try {
        return [bool](Get-NetTCPConnection -LocalPort $TargetPort -State Listen -ErrorAction SilentlyContinue)
    } catch {
        return $false
    }
}

$CdpListening = Test-PortListening $CdpPort
$ExistingIde = Get-IdeProcesses

# If IDE is already open WITHOUT CDP port, offer one-click relaunch with CDP enabled
if (-not $CdpListening -and $ExistingIde.Count -gt 0) {
    try {
        Add-Type -AssemblyName System.Windows.Forms
        $Answer = [System.Windows.Forms.MessageBox]::Show(
            "Antigravity IDE is already open without Remote CDP (port $CdpPort).`n`nClose and relaunch Antigravity IDE with Remote enabled?",
            "Antigravity Remote IDE",
            [System.Windows.Forms.MessageBoxButtons]::YesNo,
            [System.Windows.Forms.MessageBoxIcon]::Question
        )
        if ($Answer -eq [System.Windows.Forms.DialogResult]::Yes) {
            $ExistingIde | Stop-Process -Force -ErrorAction SilentlyContinue
            for ($i = 0; $i -lt 10; $i++) {
                Start-Sleep -Milliseconds 400
                if ((Get-IdeProcesses).Count -eq 0) { break }
            }
        }
    } catch {
        # Non-interactive fallback: continue and launch anyway
    }
}

# Launch Antigravity IDE with CDP (or open requested workspace in existing CDP IDE)
if (-not (Test-PortListening $CdpPort)) {
    & (Join-Path $PSScriptRoot "launch_antigravity_cdp.ps1") -CdpPort $CdpPort -Workspace $Workspace | Out-Null
} elseif ($Workspace -and (Test-Path $Workspace)) {
    Start-Process -FilePath $IdeExe -ArgumentList @("--remote-debugging-port=$CdpPort", "`"$Workspace`"")
} else {
    # Trigger IDE window focus/open cleanly without restarting primary CDP instance
    Start-Process -FilePath $IdeExe
}

# Ensure HTTPS certificates exist and auto-start Companion in the background if not already listening
$StartedCompanion = $null
if (-not (Test-PortListening $Port)) {
    New-Item -ItemType Directory -Path $DataDir -Force | Out-Null
    if (-not ((Test-Path $CertFile) -and (Test-Path $KeyFile))) {
        & $VenvPython (Join-Path $PSScriptRoot "generate_lan_cert.py") | Out-Null
    }

    $env:AG_REMOTE_PORT = "$Port"
    $env:AG_REMOTE_SCHEME = "https"

    $OutLog = Join-Path $DataDir "companion-launcher.out.log"
    $ErrLog = Join-Path $DataDir "companion-launcher.err.log"
    $UvicornArgs = @(
        "-m", "uvicorn", "app.main:app",
        "--host", "0.0.0.0",
        "--port", "$Port",
        "--ssl-certfile", "certs\cert.pem",
        "--ssl-keyfile", "certs\key.pem"
    )

    $StartedCompanion = Start-Process `
        -FilePath $VenvPython `
        -ArgumentList $UvicornArgs `
        -WorkingDirectory $CompanionDir `
        -WindowStyle Hidden `
        -RedirectStandardOutput $OutLog `
        -RedirectStandardError $ErrLog `
        -PassThru
}

if ($OpenPair) {
    Start-Sleep -Seconds 2
    Start-Process "https://localhost:$Port/pair"
}

if ($null -eq $StartedCompanion -or $KeepAlive) {
    exit 0
}

# Wait briefly for Antigravity IDE process to appear after cold launch
$StartupDeadline = (Get-Date).AddSeconds(20)
while ((Get-Date) -lt $StartupDeadline) {
    if ((Get-IdeProcesses).Count -gt 0) { break }
    Start-Sleep -Seconds 1
}

try {
    while (-not $StartedCompanion.HasExited) {
        if ((Get-IdeProcesses).Count -eq 0) {
            # Double-check after 2s so brief IDE window reloads do not stop the companion
            Start-Sleep -Seconds 2
            if ((Get-IdeProcesses).Count -eq 0) {
                break
            }
        }
        Start-Sleep -Seconds 3
    }
} finally {
    if ($StartedCompanion -and -not $StartedCompanion.HasExited) {
        try {
            $Children = Get-CimInstance Win32_Process -Filter "ParentProcessId = $($StartedCompanion.Id)" -ErrorAction SilentlyContinue
            foreach ($Child in $Children) {
                Stop-Process -Id $Child.ProcessId -Force -ErrorAction SilentlyContinue
            }
        } catch {}
        Stop-Process -Id $StartedCompanion.Id -Force -ErrorAction SilentlyContinue
    }
}
