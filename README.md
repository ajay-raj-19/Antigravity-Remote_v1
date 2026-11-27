# Antigravity Remote

Control **Google Antigravity IDE** from your Android phone over LAN Wi-Fi or an encrypted off-LAN tunnel — view live sessions, send prompts & `/` slash commands, switch models & thinking effort, and approve/reject agent actions inline with Web Push notifications.

---

## Quick Start (Windows 10/11 + Android Chrome)

### Option A — Easiest (Pre-built Release ZIP — Python only)
> Best for sharing with friends who don't want to install Node.js.

1. **Install prerequisites:**
   - [Python 3.11+](https://www.python.org/downloads/) (check **Add Python to PATH** during install)
   - [Google Antigravity IDE](https://antigravity.google/) installed on Windows
2. **Extract** `AntigravityRemote-win64.zip` into a folder (e.g. `C:\AntigravityRemote`).
3. **Run one-time setup** in PowerShell inside that folder:
   ```powershell
   .\setup.ps1
   ```
   *(Creates `companion\.venv`, installs Python packages, generates your own local HTTPS/TLS certs, and configures Windows Firewall if run as Admin.)*
4. **Start everything daily** with one command:
   ```powershell
   .\start.ps1
   ```
   This launches Antigravity IDE with `--remote-debugging-port=9222`, starts the HTTPS companion on port `8765`, and opens `https://localhost:8765/pair` in your browser.

---

### Option B — From GitHub Source (Developers)
Requires **Python 3.11+** and **Node.js 18+**:

```powershell
git clone https://github.com/ajay-raj-19/antigravity-remote.git
cd antigravity-remote
.\setup.ps1
.\start.ps1
```

`setup.ps1` automatically builds `mobile/dist`, sets up `companion/.venv`, and generates your local TLS certificates.

---

## Pairing Your Android Phone

1. Make sure your laptop and Android phone are on the **same Wi-Fi network**.
2. On your laptop, open `https://localhost:8765/pair` (opened automatically by `.\start.ps1`).
3. On your phone's Chrome browser, open the **LAN URL** shown on the pairing page (for example, `https://192.168.1.42:8765`).
   - On the first visit, Chrome will show a self-signed certificate notice — tap **Advanced → Proceed**.
4. Open the **left drawer → Pairing & Settings**, tap **Scan Pairing QR** (or enter the **6-character short code**), and tap **Pair**.
5. *(Optional)* Tap Chrome's menu → **Install app** to add **Antigravity Remote** to your home screen as a PWA.

---

## Off-LAN Access (5G / Away from Home)

Never expose port `8765` directly to the public internet. Use an outbound-only encrypted tunnel instead:

### Cloudflare Tunnel (Zero setup on phone)
1. Install `cloudflared`: `winget install Cloudflare.cloudflared`
2. Run in a second terminal:
   ```powershell
   .\companion\scripts\start_tunnel.ps1 -Provider cloudflare
   ```
3. Paste the generated `https://*.trycloudflare.com` URL into **Pairing & Settings → Off-LAN / Remote Tunnel** on your phone (or set `$env:AG_REMOTE_PUBLIC_URL` before starting the companion so `/pair` QR codes use it directly).

### Tailscale (Private Mesh VPN)
1. Install Tailscale on both your Windows laptop and Android phone.
2. Run:
   ```powershell
   .\companion\scripts\start_tunnel.ps1 -Provider tailscale
   ```

---

## Useful Commands

| Task | Command |
| :--- | :--- |
| One-time setup (or upgrade + backup DB) | `.\setup.ps1` |
| Setup + auto-start companion at Windows login | `.\setup.ps1 -InstallAutoStart` |
| Daily start (IDE + Companion + Pairing page) | `.\start.ps1` |
| Dev mode with auto-reload on Python edits | `.\start.ps1 -Reload` |
| Rebuild mobile PWA UI after frontend edits | `.\setup.ps1 -RebuildUi` |
| Regenerate LAN TLS certs (e.g. new Wi-Fi IP) | `.\setup.ps1 -ForceCerts` |
| Package a clean public Release ZIP (no secrets) | `.\companion\scripts\package_release.ps1` |
| Remove Windows login auto-start task | `.\companion\scripts\uninstall_windows_task.ps1` |

---

## Sharing Your Copy Publicly

Never share `companion/data/`, `companion/certs/`, `companion/.venv/`, or `mobile/node_modules/` — those contain your private pairing keys and local certificates.

To create a clean, ready-to-share ZIP for friends (including pre-built `mobile/dist` so they don't need Node.js):
```powershell
.\companion\scripts\package_release.ps1
```
This outputs `release\AntigravityRemote-win64.zip`.

---

## Troubleshooting

- **Phone cannot reach `https://<LAN-IP>:8765`:** Allow TCP port `8765` through Windows Defender Firewall on **Private** networks (or run `.\setup.ps1` in an Administrator PowerShell).
- **Phone says "CDP port 9222 not detected" (read-only):** Close **all** Antigravity IDE windows completely, then relaunch via `.\start.ps1` (or `.\companion\scripts\launch_antigravity_cdp.ps1`) so `--remote-debugging-port=9222` takes effect.
- **Script execution disabled in PowerShell:** Run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once.

---

## Architecture & Specs

- **`companion/`**: Python FastAPI + WebSocket server, SQLite WAL persistence (`devices`, `approvals`, `event_log`, `audit_log`), ECDSA P-256/Ed25519 request verification, replay & rate-limit guards, Windows DPAPI VAPID Web Push, mDNS discovery, and the `AntigravityAdapter` boundary.
- **`mobile/`**: React + Vite + TypeScript PWA with Service Worker shell caching & Web Push notifications, slide-over session drawer, live streaming Markdown + code rendering, inline approvals, `/` slash-command autocomplete, skills explorer, model/thinking-effort switcher, and dark/light theme.
- **`docs/`**: Protocol and pairing specifications ([SPEC_PROTOCOL.md](docs/SPEC_PROTOCOL.md), [SPEC_PAIRING.md](docs/SPEC_PAIRING.md)).

---

## Verification / Tests

```powershell
$env:PYTHONPATH = "companion"
companion\.venv\Scripts\python.exe -m pytest companion\tests -q
```
