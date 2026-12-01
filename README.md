# Antigravity Remote

Control **Google Antigravity IDE** from your Android phone over LAN Wi-Fi or an encrypted off-LAN tunnel — view live sessions, send prompts & `/` slash commands, switch models & thinking effort, and approve/reject agent actions inline with Web Push notifications.

---

## Requirements (Windows PC)

- **Windows 10 / 11**
- **[Python 3.11+](https://www.python.org/downloads/)** *(check **"Add Python to PATH"** during installation)*
- **[Google Antigravity IDE](https://antigravity.google/)** installed on Windows
- **[Node.js 18 LTS+](https://nodejs.org/)** *(only required if installing from GitHub source; not needed for the pre-built Release ZIP)*

---

## Installation

### Option A — Easiest (Pre-built Release ZIP — Python only)
> Best if you don't want to install Node.js.

1. Download **`AntigravityRemote-win64.zip`** from the [Releases](https://github.com/ajay-raj-19/antigravity-remote/releases) page and extract it (for example, to `C:\AntigravityRemote`).
2. Open **PowerShell** inside the extracted folder.
   *(If Windows blocks `.ps1` scripts, allow them once for your user account:)*
   ```powershell
   Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
   ```
3. Run the one-time setup with the **1-click IDE shortcut**:
   ```powershell
   .\setup.ps1 -InstallShortcut
   ```
   This automatically:
   - Creates `companion\.venv` and installs all Python dependencies
   - Generates your own local HTTPS/TLS certificate in `companion\certs\`
   - Uses the pre-built mobile UI in `mobile\dist\`
   - Adds an Inbound Firewall rule for TCP port `8765` (if run as Administrator)
   - Creates the **"Antigravity Remote IDE"** shortcut on your Desktop & Start Menu

### Option B — From GitHub Source (Python + Node.js)

1. Clone the repository and enter the folder:
   ```powershell
   git clone https://github.com/ajay-raj-19/antigravity-remote.git
   cd antigravity-remote
   ```
2. *(First time only, if PowerShell blocks local scripts:)*
   ```powershell
   Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
   ```
3. Run the one-time setup (builds the React/Vite PWA, sets up `companion\.venv`, generates local HTTPS certs, and creates the 1-click Desktop/Start Menu shortcut):
   ```powershell
   .\setup.ps1 -InstallShortcut
   ```

---

## Daily Usage

### Recommended: 1-Click IDE Shortcut (No Terminal Needed)
Double-click **"Antigravity Remote IDE"** on your Desktop or Start Menu.
- Opens **Antigravity IDE** with Remote CDP enabled (`--remote-debugging-port=9222`).
- Silently starts the HTTPS companion server in the background on port `8765` (no PowerShell window).
- Automatically stops the background companion when you close all Antigravity IDE windows.

*(Note: If Antigravity IDE was already open without Remote CDP, a prompt asks to close & relaunch it with CDP enabled.)*

### Alternative: Terminal Launcher
If you prefer starting from PowerShell (for example, when first pairing or developing):
```powershell
.\start.ps1
```
This launches Antigravity IDE with CDP port `9222`, starts the companion server on port `8765`, and opens `https://localhost:8765/pair` in your browser.

---

## Pairing Your Android Phone (First Time)

1. Connect your Windows PC and Android phone to the **same Wi-Fi network**.
2. Start Antigravity Remote and open **`https://localhost:8765/pair`** in your PC browser to view your **Pairing QR code** and **6-character short code**.
3. On your Android phone, open Chrome and navigate to the **LAN URL** shown on the pairing page (for example, `https://192.168.1.42:8765`).
   - On the first visit, Chrome displays a warning for your local self-signed HTTPS certificate — tap **Advanced → Proceed**.
4. In the mobile app, open the **left drawer → Pairing & Settings**, tap **Scan Pairing QR** (or enter the **6-character short code**), and tap **Pair**.
5. *(Optional, recommended)* Tap Chrome's `⋮` menu → **Add to Home screen / Install app** to install **Antigravity Remote** as a full-screen standalone PWA and enable **Web Push Notifications** in Settings.

---

## Off-LAN Access (5G / Away from Home)

Never expose port `8765` directly to the public internet or forward router ports. Use an encrypted outbound tunnel instead:

### Tailscale (Recommended — Static URL & No Cert Warnings)
Once configured, Tailscale gives your PC a **permanent private `https://` address** (`https://<your-pc>.tailxxxx.ts.net`) backed by Tailscale's own trusted HTTPS certificate — no changing URLs and no Windows Firewall issues.

1. **Install & sign in on both devices** (using the same Tailscale account):
   - Windows PC:
     ```powershell
     winget install Tailscale.Tailscale
     ```
     Open **Tailscale** from the Start Menu/system tray and sign in.
   - Android Phone: Install **Tailscale** from Google Play, sign in, and toggle the VPN **ON**.
2. In the [Tailscale DNS Admin Console](https://login.tailscale.com/admin/dns), ensure **MagicDNS** and **HTTPS Certificates** are enabled (one-time setup).
3. On your Windows PC, run once from the project folder:
   ```powershell
   .\companion\scripts\start_tunnel.ps1 -Provider tailscale
   ```
   *(On the first run, if Tailscale asks you to enable Serve on your tailnet, open the printed `https://login.tailscale.com/f/serve?...` link and click **Enable**.)*
   This registers a persistent background proxy (`tailscale serve --bg`) forwarding `https://<your-pc>.tailxxxx.ts.net` directly to your companion (`127.0.0.1:8765`) — no extra terminal needs to stay open.
4. On your phone:
   - **Already paired on Wi‑Fi?** Open **Pairing & Settings → Off-LAN / Remote Tunnel** and tap **Use Remote URL** (auto-detected as `https://<your-pc>.tailxxxx.ts.net`).
   - **Pairing over 5G directly?** Open `https://<your-pc>.tailxxxx.ts.net` in Chrome on your phone and pair with the 6-character code from `https://localhost:8765/pair`.

---

## Useful Commands

| Task | Command |
| :--- | :--- |
| One-time setup (without creating Desktop shortcut) | `.\setup.ps1` |
| Setup + 1-click **"Antigravity Remote IDE"** shortcut | `.\setup.ps1 -InstallShortcut` |
| Create or reinstall only the 1-click IDE shortcut | `.\companion\scripts\install_shortcut.ps1` |
| Remove the Desktop & Start Menu IDE shortcuts | `.\companion\scripts\install_shortcut.ps1 -Remove` |
| Setup + auto-start companion at Windows login | `.\setup.ps1 -InstallAutoStart` |
| Remove Windows login auto-start task | `.\companion\scripts\uninstall_windows_task.ps1` |
| Terminal start (IDE + Companion + `/pair` page) | `.\start.ps1` |
| Restart companion only (keep open IDE & browser) | `.\start.ps1 -NoIdeLaunch -NoBrowser` |
| Dev mode with auto-reload on Python edits | `.\start.ps1 -Reload` |
| Rebuild mobile PWA UI after frontend edits | `.\setup.ps1 -RebuildUi` |
| Regenerate LAN TLS certs (e.g. new Wi-Fi IP) | `.\setup.ps1 -ForceCerts` |
| Package a clean public Release ZIP (no secrets) | `.\companion\scripts\package_release.ps1` |

---

## Sharing Your Copy Publicly

Never share `companion/data/`, `companion/certs/`, `companion/.venv/`, `mobile/node_modules/`, or `.env` — those contain your private pairing keys and local certificates.

To build a clean, ready-to-share ZIP for friends (including pre-built `mobile/dist` so they don't need Node.js):
```powershell
.\companion\scripts\package_release.ps1
```
This outputs `release\AntigravityRemote-win64.zip`.

---

## Troubleshooting

- **Phone cannot reach `https://<LAN-IP>:8765` on Wi‑Fi:** Set your Wi‑Fi network profile to **Private** in Windows **Settings → Network & internet → Wi‑Fi** (Windows marks new Wi‑Fi networks as `Public` by default, which blocks port `8765`), or allow TCP port `8765` in Windows Defender Firewall.
- **Phone says "CDP port 9222 not detected" (read-only mode):** Close **all** Antigravity IDE windows completely, then launch via the **Antigravity Remote IDE** shortcut (or `.\start.ps1`) so `--remote-debugging-port=9222` takes effect.
- **Script execution disabled in PowerShell:** Run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once.
- **Companion logs when started from the shortcut:** Check `companion\data\companion-launcher.out.log` and `companion\data\companion-launcher.err.log`.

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
