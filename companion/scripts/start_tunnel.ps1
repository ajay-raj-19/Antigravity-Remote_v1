param(
    [ValidateSet("cloudflare", "tailscale")]
    [string]$Provider = "cloudflare",
    [int]$Port = 8765,
    [switch]$UseHttpOrigin
)

$ErrorActionPreference = "Stop"
$OriginScheme = if ($UseHttpOrigin) { "http" } else { "https" }
$LocalUrl = "${OriginScheme}://127.0.0.1:${Port}"

if ($Provider -eq "cloudflare") {
    $Cloudflared = Get-Command cloudflared -ErrorAction SilentlyContinue
    if (-not $Cloudflared) {
        throw "cloudflared not found on PATH. Install via: winget install Cloudflare.cloudflared"
    }
    Write-Host "Starting Cloudflare Quick Tunnel to $LocalUrl (zero public inbound ports)..."
    Write-Host "Set `$env:AG_REMOTE_PUBLIC_URL to the printed https://*.trycloudflare.com URL if you want /pair QR codes to advertise it."
    & $Cloudflared.Source tunnel --url $LocalUrl --no-tls-verify
} elseif ($Provider -eq "tailscale") {
    $Tailscale = Get-Command tailscale -ErrorAction SilentlyContinue
    if (-not $Tailscale) {
        throw "tailscale CLI not found on PATH. Install Tailscale from https://tailscale.com/download/windows"
    }
    Write-Host "Configuring Tailscale Serve (private tailnet HTTPS) -> $LocalUrl..."
    & $Tailscale.Source serve --bg https+insecure://127.0.0.1:$Port
    & $Tailscale.Source serve status
}
