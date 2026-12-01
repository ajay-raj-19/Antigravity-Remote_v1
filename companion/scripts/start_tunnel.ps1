param(
    [ValidateSet("tailscale")]
    [string]$Provider = "tailscale",
    [int]$Port = 8765,
    [switch]$UseHttpOrigin
)

$ErrorActionPreference = "Stop"
$OriginScheme = if ($UseHttpOrigin) { "http" } else { "https" }
$LocalUrl = "${OriginScheme}://127.0.0.1:${Port}"

if ($Provider -eq "tailscale") {
    $TailscaleCmd = Get-Command tailscale -ErrorAction SilentlyContinue
    $TailscaleExe = if ($TailscaleCmd) {
        $TailscaleCmd.Source
    } else {
        @("$env:ProgramFiles\Tailscale\tailscale.exe", "${env:ProgramFiles(x86)}\Tailscale\tailscale.exe") |
            Where-Object { Test-Path $_ } |
            Select-Object -First 1
    }
    if (-not $TailscaleExe) {
        throw "tailscale CLI not found. Install Tailscale via 'winget install Tailscale.Tailscale' or from https://tailscale.com/download/windows"
    }

    $StatusJson = & $TailscaleExe status --json | ConvertFrom-Json
    if (-not $StatusJson.Self.Online) {
        throw "Tailscale is installed but not signed in / online. Open Tailscale in the system tray and sign in first."
    }

    $DnsName = ($StatusJson.Self.DNSName -as [string]).TrimEnd(".")
    $TsIp = ($StatusJson.Self.TailscaleIPs | Where-Object { $_ -match "^\d+\." } | Select-Object -First 1)

    Write-Host "Configuring Tailscale Serve (trusted tailnet HTTPS on port 443, bypasses firewall) -> $LocalUrl..."
    & $TailscaleExe serve --bg https+insecure://127.0.0.1:$Port
    if ($LASTEXITCODE -eq 0 -and $DnsName) {
        & $TailscaleExe serve status
        Write-Host ""
        Write-Host "Open on your phone (with Tailscale VPN connected):" -ForegroundColor Green
        Write-Host "  https://$DnsName" -ForegroundColor White
    } else {
        Write-Warning "Tailscale Serve requires MagicDNS + HTTPS Certificates enabled at https://login.tailscale.com/admin/dns"
        if ($TsIp) {
            Write-Host "Fallback direct URL (if Windows Firewall allows port $Port on Tailscale): ${OriginScheme}://${TsIp}:$Port" -ForegroundColor Yellow
        }
    }
}
