param(
    [int]$CdpPort = 9222,
    [string]$Workspace = ""
)

$IdeCandidates = @(
    "$env:LOCALAPPDATA\Programs\Antigravity IDE\Antigravity IDE.exe",
    "$env:LOCALAPPDATA\Programs\Antigravity\Antigravity.exe"
)
$IdeExe = $IdeCandidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $IdeExe) {
    throw "Antigravity IDE executable not found in $env:LOCALAPPDATA\Programs\"
}

$AlreadyUp = $false
try {
    $Conn = Get-NetTCPConnection -LocalPort $CdpPort -State Listen -ErrorAction SilentlyContinue
    if ($Conn) { $AlreadyUp = $true }
} catch {}

if ($AlreadyUp) {
    Write-Host "Antigravity IDE CDP port $CdpPort is already listening."
    exit 0
}

$ArgsList = @("--remote-debugging-port=$CdpPort")
if ($Workspace -and (Test-Path $Workspace)) {
    $ArgsList += "`"$Workspace`""
}

Write-Host "Launching Antigravity IDE with CDP port $CdpPort..."
Start-Process -FilePath $IdeExe -ArgumentList $ArgsList
