# Antigravity Remote

Control **Google Antigravity IDE** on your Windows PC directly from your Android phone — over home Wi-Fi or anywhere on 5G. View live AI coding sessions, send prompts or `/` commands, switch models, and tap **Approve / Reject** on tool prompts from your phone.

> Want to understand how every part works under the hood? Read **[PROJECT_EXPLAINER.md](PROJECT_EXPLAINER.md)**.

---

## What You Need

- **Windows 10 or 11**
- **[Python 3.11+](https://www.python.org/downloads/)** *(important: check **"Add Python to PATH"** during install)*
- **[Google Antigravity IDE](https://antigravity.google/)** installed on Windows
- **[Node.js 18 LTS+](https://nodejs.org/)** *(only needed if cloning from GitHub; not needed for the pre-built Release ZIP)*

---

## Step 1 — Install on Windows PC

### Option A: From GitHub Source (Recommended)
1. Open **PowerShell** and clone this repo:
   ```powershell
   git clone https://github.com/ajay-raj-19/Antigravity-Remote_v1.git
   cd Antigravity-Remote_v1
   ```
2. Allow PowerShell to run local setup scripts *(one-time)*:
   ```powershell
   Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
   ```
3. Run the one-click setup (builds the mobile UI, installs Python packages, creates local HTTPS certificates, and adds the Desktop shortcut):
   ```powershell
   .\setup.ps1 -InstallShortcut
   ```

### Option B: From Pre-Built Release ZIP (No Node.js Needed)
1. Download **`AntigravityRemote-win64.zip`** from the [Releases](https://github.com/ajay-raj-19/Antigravity-Remote_v1/releases) page and extract it (e.g. `C:\AntigravityRemote`).
2. Open **PowerShell** inside that folder, allow local scripts once, and run setup:
   ```powershell
   Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
   .\setup.ps1 -InstallShortcut
   ```

---

## Step 2 — Connect & Pair Your Android Phone (One-Time)

1. Connect your PC and phone to the **same Wi-Fi network**.
2. Start Antigravity Remote from PowerShell (this opens the IDE, starts the companion server, and opens the pairing page):
   ```powershell
   .\start.ps1
   ```
3. On your PC, `https://localhost:8765/pair` opens with a **QR code** and a **6-character code**.
   *(If your PC browser shows a local certificate warning, click **Advanced → Proceed**.)*
4. On your phone's **Chrome** browser, open the **LAN URL** shown on the pairing page (for example, `https://192.168.1.42:8765`), then tap **Advanced → Proceed**.
5. Tap **Open Pairing & Settings → Scan Pairing QR** (or enter the **6-character code**) and tap **Pair**.
6. *(Recommended)* In Chrome, tap **⋮ → Add to Home screen → Install** to install **Antigravity Remote** as a standalone app with the Antigravity icon, and enable **Push Alerts** in Settings.

---

## Step 3 — Access Anywhere on 5G with Tailscale (Recommended)

Tailscale gives your PC a **permanent private `https://` address** (`https://<your-pc>.tailxxxx.ts.net`) with a valid HTTPS certificate — no router port forwarding and no changing URLs.

1. **Install & sign in on both devices** (using the same Tailscale account):
   - **Windows PC:**
     ```powershell
     winget install Tailscale.Tailscale
     ```
     Open **Tailscale** from the Start Menu/system tray and sign in.
   - **Android Phone:** Install **Tailscale** from Google Play, sign in, and turn the VPN **ON**.
2. In the [Tailscale DNS Console](https://login.tailscale.com/admin/dns), enable **MagicDNS** and **HTTPS Certificates** *(one-time)*.
3. On your Windows PC, run once inside the project folder:
   ```powershell
   .\companion\scripts\start_tunnel.ps1 -Provider tailscale
   ```
   *(If prompted on first run, open the printed `https://login.tailscale.com/f/serve?...` link and click **Enable**.)*
   This runs silently in the background across reboots.
4. On your phone:
   - Already paired? Open **Pairing & Settings → Off-LAN / Remote Tunnel → Use Remote URL**.
   - Pairing fresh over 5G? Open `https://<your-pc>.tailxxxx.ts.net` in Chrome and pair using the 6-character code from `https://localhost:8765/pair`.

---

## Step 4 — Daily Use (1-Click Shortcut)

After setup, you don't need PowerShell anymore:
1. Double-click **"Antigravity Remote IDE"** on your Desktop or Start Menu.
2. It opens Antigravity IDE with Remote enabled (`--remote-debugging-port=9222`) and silently starts the companion server in the background.
3. When you close all Antigravity IDE windows, the background companion stops automatically.

---

## Troubleshooting

- **Phone cannot reach `https://<LAN-IP>:8765` on Wi-Fi:** Windows often marks new Wi-Fi networks as `Public`, which blocks port `8765`. Open **Windows Settings → Network & internet → Wi-Fi** and set your Wi-Fi profile to **Private**.
- **Phone says "CDP port 9222 not detected" (read-only mode):** Close **all** Antigravity IDE windows completely, then reopen using the **Antigravity Remote IDE** shortcut (or `.\start.ps1`).
- **PowerShell blocks `.ps1` scripts:** Run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.
- **View background companion logs:** Check `companion\data\companion-launcher.out.log` and `companion\data\companion-launcher.err.log`.

---

## Useful Commands

| Task | Command |
| :--- | :--- |
| One-time setup + Desktop shortcut | `.\setup.ps1 -InstallShortcut` |
| Start from terminal (IDE + Companion + `/pair`) | `.\start.ps1` |
| Restart companion only (keep open IDE) | `.\start.ps1 -NoIdeLaunch -NoBrowser` |
| Rebuild mobile PWA UI after frontend edits | `.\setup.ps1 -RebuildUi` |
| Regenerate local HTTPS certificates | `.\setup.ps1 -ForceCerts` |
| Configure Tailscale Serve background proxy | `.\companion\scripts\start_tunnel.ps1 -Provider tailscale` |
| Build a clean shareable Release ZIP | `.\companion\scripts\package_release.ps1` |
| Remove Desktop & Start Menu shortcuts | `.\companion\scripts\install_shortcut.ps1 -Remove` |

---

## Project Structure & Docs

- **`companion/`** — Python FastAPI + WebSocket server, SQLite persistence, ECDSA P-256 pairing/security, VAPID Web Push, and `AntigravityAdapter` IDE bridge.
- **`mobile/`** — React + Vite + TypeScript PWA.
- **`docs/`** — [SPEC_PROTOCOL.md](docs/SPEC_PROTOCOL.md), [SPEC_PAIRING.md](docs/SPEC_PAIRING.md).
- **[PROJECT_EXPLAINER.md](PROJECT_EXPLAINER.md)** — Full plain-English architecture walkthrough and viva/interview Q&A.

---

## Run Tests

```powershell
cd companion
.\.venv\Scripts\python.exe -m pytest tests -v
```
