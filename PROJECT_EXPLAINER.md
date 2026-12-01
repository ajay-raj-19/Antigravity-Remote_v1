# Antigravity Remote — Complete Project Explainer

---

## 1. One-Paragraph Summary

**Antigravity Remote** is a secure mobile remote control for **Google Antigravity IDE** that runs on Windows. It lets you monitor live AI coding sessions, read streaming responses, send new prompts or `/` slash commands, switch AI models and thinking levels, and approve or reject tool/terminal actions directly from your Android phone—whether you are on home Wi-Fi or outside on 5G. Because Antigravity IDE does not provide a public remote-control API, the project uses a two-part architecture: a lightweight Python backend (**Companion**) running on your Windows laptop that talks safely to the IDE, and an installable **React Progressive Web App (PWA)** running on your phone, connected over encrypted WebSockets with cryptographic device pairing and Tailscale for remote access.

---

## 2. The Problem It Solves

When you give an AI coding agent in Antigravity IDE a big task—like running builds, editing multiple files, or executing terminal commands—two annoying things happen in real life:

1. **You get chained to your laptop:** Every few minutes, the agent pauses to ask for permission (for example, *"Run `npm install`?"* or *"Allow this file change?"*). If you step away to grab coffee, commute, or lie down, the entire task stalls until you walk back to your desk and click **Allow**.
2. **Checking progress is inconvenient:** You can't tell from another room or on mobile data whether the agent is still thinking, stuck on an error, or already finished.

I wanted to be able to open my phone—on the same Wi-Fi or out on 5G—see the exact conversation happening on my laptop, tap **Approve** or **Reject** when an action pops up (and even get a phone notification if my screen is locked), or type a follow-up prompt without sitting in front of the laptop.

---

## 3. How It Works, End to End

Suppose you open the app on your Android phone (over 5G) and send the prompt: `"Fix the failing test"`. Here is every single hop in order:

1. **Phone UI (`mobile/src/pages/ChatPage.tsx` & `CompanionContext.tsx`):**
   You type `"Fix the failing test"` and tap Send. The app immediately shows your message optimistically in the chat (`pending: true`), then asks `wsClient.ts` to send a signed `prompt_submit` message.
2. **Client-Side Signing (`mobile/src/lib/crypto.ts`):**
   Before sending, the browser's WebCrypto API signs `(type || seq || timestamp || device_id || canonical_payload)` using the phone's **non-extractable ECDSA P-256 private key** stored locally in IndexedDB. The private key never leaves your phone.
3. **Encrypted Network Transport (Tailscale Serve / HTTPS + WSS):**
   The signed JSON envelope travels over a `wss://` (WebSocket Secure) connection from your phone through **Tailscale's encrypted WireGuard mesh** (`https://<laptop>.ts.net` on port `443`) directly to `127.0.0.1:8765` on your Windows laptop. (On home Wi-Fi, it can go straight to `wss://<LAN-IP>:8765`.)
4. **Companion Backend Gatekeeper (`companion/app/main.py` & `security.py` & `db.py`):**
   FastAPI receives the WebSocket frame on `/ws`. Before touching the IDE, it verifies four things:
   - Your `device_id` and `device_token` match and the device hasn't been revoked (`devices` table in `companion.db`).
   - The `timestamp` is within **±30 seconds** (prevents delayed replay).
   - The ECDSA P-256 signature (`sig`) is valid against the device's stored `public_key`.
   - The sequence number `seq` is strictly greater than `last_client_seq` (prevents replay attacks), plus rate-limit check (`SlidingWindowRateLimiter`).
5. **IDE Integration Bridge (`companion/app/integration/antigravity_adapter.py`):**
   FastAPI hands the prompt to `AntigravityIdeAdapter.submit_prompt()`. It queries `http://127.0.0.1:9222/json/list` (Chrome DevTools Protocol) to find Antigravity's Agent panel iframe, focuses the chat box (`[role="combobox"][aria-label="Message input"]`) inside the main conversation pane (explicitly ignoring any open Side Question split pane), inserts your text via CDP `Input.insertText`, and dispatches an `Enter` key press.
6. **Antigravity IDE Executes & Updates:**
   Antigravity IDE receives the prompt just as if you typed it on your laptop keyboard, streams the AI's reply, and updates its local SQLite store (`conversation_summaries.db`) and live webview DOM.
7. **Live Watcher Loop Back to Phone (`_session_watcher` in `companion/app/main.py`):**
   Every **1.0 second**, a background task in the Companion checks `detect_pending_approvals()` and `get_live_state()` via CDP + read-only SQLite. Whenever the activity state (`thinking`, `tool_running`, `waiting_approval`, `idle`), messages, or approvals change:
   - It logs the event to `event_log` in `companion.db` with a monotonic `seq`,
   - Broadcasts `session_update` or `approval_request` over `/ws` to connected phones, and
   - If a new approval appears and Web Push is enabled, sends an encrypted **VAPID Web Push notification** (`companion/app/push.py`) to wake up your phone even if the browser is closed.
8. **Phone Renders the Update:**
   `CompanionContext.tsx` receives `session_update`, replaces the temporary optimistic bubble with the real IDE message, and renders the streaming Markdown + code blocks live on your phone screen.

---

## 4. Every Major Component, Explained

### Root Folder
- **`README.md`**: Full user installation, pairing, Tailscale off-LAN setup, and troubleshooting guide. Deleting it doesn't break code, only documentation.
- **`setup.ps1`**: One-click Windows setup script. Checks Python 3.11+, backs up `companion.db`, creates `companion\.venv`, installs `requirements.txt`, builds `mobile/dist` if missing, generates local TLS certs, optionally adds a Windows Firewall rule for port `8765`, and optionally installs the Desktop shortcut (`-InstallShortcut`) or logon task (`-InstallAutoStart`). Deleting it forces manual environment setup.
- **`start.ps1`**: Terminal launcher for daily use—launches Antigravity IDE with CDP port `9222`, starts the HTTPS companion server, and opens `/pair` in your browser.
- **`.gitignore`**: Ensures private keys, certs (`companion/certs/`), runtime databases (`companion/data/`), `.venv/`, `node_modules/`, `mobile/dist/`, and `release/` are never pushed to GitHub.

### `companion/` (Python Backend — FastAPI + Integration)
- **`companion/requirements.txt`**: Python dependencies (`fastapi`, `uvicorn[standard]`, `pydantic`, `httpx`, `pytest`, `cryptography`, `zeroconf`, `qrcode`).
- **`companion/app/main.py`**: The core FastAPI web & WebSocket server. Handles `/pair` and `/api/pair/*`, `/api/sessions`, `/api/approvals`, `/api/models`, `/api/commands`, `/api/push/*`, `/api/discovery`, `/ws`, security headers, rate limiting, `_session_watcher`, and serves the built `mobile/dist` static PWA. Deleting it kills the entire backend.
- **`companion/app/db.py`**: Isolated SQLite (`WAL` mode) persistence layer (`companion/data/companion.db`) with tables `devices`, `pairing_challenges`, `audit_log`, `pairing_failures`, `approvals`, and `event_log`. Keeps all remote-control state completely separate from Antigravity's own database.
- **`companion/app/security.py`**: Cryptographic verification (`ECDSA P-256` and `Ed25519` SPKI public-key parsing and signature verification), SHA-256 token hashing, constant-time string comparison, ±30s timestamp window checks, short-code generation, and `SlidingWindowRateLimiter`.
- **`companion/app/pairing_page.py`**: Renders the localhost-only `/pair` HTML page on your laptop showing the QR code SVG, 6-character short code, and paired devices list with **Revoke** buttons.
- **`companion/app/discovery.py`**: Detects non-loopback LAN IPv4 addresses and runs `MdnsAdvertiser` (`_antigravity-remote._tcp.local.` via `zeroconf`).
- **`companion/app/tunnel.py`**: Detects active Tailscale status (`tailscale status --json` and `tailscale serve status --json`) and supports the optional `AG_REMOTE_PUBLIC_URL` override for `/api/discovery` and `/pair`.
- **`companion/app/push.py` & `companion/app/secrets_store.py`**: Implements pure-Python RFC 8291 (`aes128gcm`) + RFC 8292 (`VAPID` ES256) Web Push notifications (`VapidPushManager`). `secrets_store.py` encrypts the VAPID private key at rest using **Windows DPAPI** (`CryptProtectData` / `CryptUnprotectData` via `ctypes`).
- **`companion/app/integration/base.py`**: Defines the abstract `AntigravityAdapter` class. Every Antigravity-specific operation sits behind this boundary so the rest of the backend stays clean.
- **`companion/app/integration/antigravity_adapter.py`**: Real implementation (`AntigravityIdeAdapter`). Reads `~/.gemini/antigravity/conversation_summaries.db` strictly read-only (`?mode=ro`), scans `~/.agents/skills/*/SKILL.md`, and drives the live Agent iframe via CDP on port `9222` (transcripts, prompt submission, cancellation, approval detection/clicking, model & effort switching, with Side Question pane isolation).
- **`companion/app/integration/stub_adapter.py`**: Minimal stub/placeholder adapter from early scaffolding.
- **`companion/scripts/`**: Operational PowerShell/Python helpers:
  - `launch_remote_ide.ps1` & `install_shortcut.ps1`: 1-click **"Antigravity Remote IDE"** Desktop/Start Menu shortcut that launches Antigravity with CDP `9222`, silently runs the companion in the background, and stops it when all IDE windows close.
  - `launch_antigravity_cdp.ps1`: Launches Antigravity IDE with `--remote-debugging-port=9222`.
  - `start_companion.ps1`: Starts `uvicorn` (`app.main:app`) on port `8765` with HTTPS certs.
  - `generate_lan_cert.py`: Generates a local CA (`ca.pem`) and server TLS cert (`cert.pem`, `key.pem`) with localhost, LAN IPs, and Tailscale IPs/DNS in SANs.
  - `start_tunnel.ps1`: Configures `tailscale serve --bg https+insecure://127.0.0.1:8765`.
  - `install_windows_task.ps1` & `uninstall_windows_task.ps1`: Optional Windows Scheduled Task for background logon auto-start.
  - `package_release.ps1`: Builds `mobile/dist` and zips a clean `release/AntigravityRemote-win64.zip` without secrets or `.venv`.
- **`companion/tests/`**: `pytest` suite (`test_ws.py`, `test_phase3_sessions.py`, `test_phase4_streaming.py`, `test_phase5_approvals.py`, `test_phase6_skills.py`, `test_phase7_push.py`, `test_phase8_security.py`) covering pairing, replay protection, revocation, approvals, streaming, skills, Web Push, DPAPI, rate limits, and Tailscale detection.

### `mobile/` (Frontend — React + Vite + TypeScript PWA)
- **`mobile/index.html`, `mobile/vite.config.ts`, `mobile/public/`**: PWA metadata, `vite-plugin-pwa` manifest config, and the Antigravity app icons (`icon.svg`, `icon-192.png`, `icon-512.png`, `icon-maskable-512.png`).
- **`mobile/src/sw.ts`**: Custom Service Worker handling app-shell caching (`ag-remote-shell-v2`, never caching `/api/` or `/ws`), Web Push notifications, and `notificationclick` focus routing.
- **`mobile/src/lib/crypto.ts`**: Generates/stores the non-extractable ECDSA P-256 keypair in IndexedDB (`antigravity-remote` DB) and signs outbound WebSocket envelopes.
- **`mobile/src/lib/wsClient.ts`**: WebSocket client with auto-reconnect (exponential backoff), 20-second heartbeat `ping`, `since_seq` replay on reconnect, and signed message dispatch.
- **`mobile/src/lib/CompanionContext.tsx`**: Central React state provider managing pairing auth, active session, live messages (merging optimistic bubbles), activity indicator, pending approvals, models, slash commands/skills, theme, and push state.
- **`mobile/src/pages/`**:
  - `ChatPage.tsx`: Main chat stream with top bar, `/` slash-command autocomplete, inline approval cards, live activity indicator, prompt composer, and model pill.
  - `SettingsPage.tsx`: QR camera scanner (`jsqr`), 6-character short-code pairing, device status/unpair, theme toggle, Web Push controls, and Off-LAN endpoint switcher.
  - `SessionsPage.tsx` & `ApprovalsPage.tsx`: Route views for sessions and approvals (retained alongside the chat-first slide-over drawer & inline approval cards).
- **`mobile/src/components/`**: `SessionDrawer.tsx`, `InlineApprovalCard.tsx`, `MarkdownBody.tsx` (custom safe Markdown + fenced code copy block renderer), `ModelSheet.tsx`, `SkillsSheet.tsx`, and `Icons.tsx`.
- **`mobile/src/styles.css`**: Dark/light theme variables, responsive mobile layout, and the CSS `.antigravity-icon` polygon logo.

### `docs/`, `Documents/`, `phase0-spike/`, `.vscode/`
- **`docs/SPEC_PROTOCOL.md` & `docs/SPEC_PAIRING.md`**: Phase 1 protocol and cryptographic QR pairing specs.
- **`Documents/prd.md` & `Documents/Build_Plan.md`**: Product Requirements Document and phased build plan.
- **`phase0-spike/`**: Early TypeScript VS Code extension probes (`environmentProbe.ts`, `storeProbe.ts`, `unofficialIntegrationProbe.ts`) used in Phase 0 to discover Antigravity's SQLite store and CDP target. Not executed at runtime by the companion or mobile app, but documents how the integration path was validated.
- **`.vscode/launch.json`**: IDE debug launch config for the `phase0-spike` extension.

---

## 5. Key Technical Decisions and Why

1. **Python + FastAPI (`companion/`) + React + Vite PWA (`mobile/`) instead of a native Android app or Node backend**
   - *Why chosen:* FastAPI gives clean async WebSockets, `pydantic` validation, and native `sqlite3` / `ctypes` (for Windows DPAPI) in one small runtime. React + Vite PWA gives instant mobile UI deployment served straight from the companion—zero Play Store or Android SDK required for end users, while still supporting Home Screen install, offline shell caching, and Web Push.
   - *Trade-off:* A PWA requires HTTPS (`crypto.subtle` and Web Push won't run over plain LAN HTTP), which is why `generate_lan_cert.py` and Tailscale Serve HTTPS were needed.

2. **Tailscale (`tailscale serve`) over port forwarding or Cloudflare Quick Tunnels**
   - *Why chosen:* Opening router port `8765` to the public internet is a major security risk, and Cloudflare Quick Tunnels generate a new random `*.trycloudflare.com` URL every time you restart the terminal. `tailscale serve --bg https+insecure://127.0.0.1:8765` gives a **permanent private `https://<pc>.ts.net` URL** accessible only by devices on your Tailnet, with a valid Tailscale TLS certificate (no browser cert warning) and traffic routed over loopback `127.0.0.1` (bypassing Windows `Public` Wi-Fi firewall blocks).
   - *Trade-off:* Requires installing Tailscale and toggling it ON on both the laptop and phone, plus enabling MagicDNS/HTTPS Certificates once in the Tailscale admin console.

3. **Read-Only SQLite (`?mode=ro`) + CDP Webview Bridge (`AntigravityAdapter`)**
   - *Why chosen:* Phase 0 probing showed Antigravity IDE does not expose an official extension API for reading/driving Agent sessions. Reading `~/.gemini/antigravity/conversation_summaries.db` with SQLite URI `?mode=ro` lets us list sessions and fallback transcripts safely without ever write-locking or corrupting Antigravity's database, while CDP (`--remote-debugging-port=9222`) lets us inject prompts via `Input.insertText` + `Enter`, scrape live DOM progress, switch models, and click approval buttons.
   - *Trade-off:* Coupled to Antigravity's internal SQLite table names and webview DOM structure, isolated behind `companion/app/integration/base.py` so future official APIs can swap in cleanly.

4. **DOM-Scanned Approvals + SHA-256 Fingerprinting + Stale-Decision Guard**
   - *Why chosen:* Antigravity doesn't emit webhook events when an approval pops up. Scanning the live iframe for visible approve/reject button pairs (`_APPROVAL_SCAN_JS`) and hashing `session_id|full_text` into a 24-char fingerprint avoids duplicate notifications for the same prompt. Storing approvals in `companion.db` with a 10-minute TTL and checking `status == 'pending'` + live DOM presence before clicking prevents a delayed tap on the phone from accidentally clicking an unrelated button if you already approved it on the laptop (`resolved_elsewhere` / `expired`).
   - *Trade-off:* Relies on polling every ~1 second rather than push callbacks from the IDE, and detects button labels via regex (`allow`, `approve`, `submit`, `skip`, `reject`, etc.).

5. **Isolated SQLite (`WAL` mode) instead of Postgres or Antigravity's own DB**
   - *Why chosen:* Zero-config single-file persistence (`companion/data/companion.db`) that supports concurrent reads/writes via `PRAGMA journal_mode=WAL` and keeps device keys, audit logs, and event replay history completely isolated from Antigravity.
   - *Trade-off:* Single-host only (which fits a personal laptop companion).

6. **ECDSA P-256 WebCrypto Keypair + Monotonic `seq` + ±30s Window + DPAPI**
   - *Why chosen:* As specified in `docs/SPEC_PAIRING.md`, generating a **non-extractable** ECDSA P-256 keypair inside the phone's WebCrypto/IndexedDB ensures the private key can never be stolen or exported as text. Every WebSocket action is signed and checked against a strictly increasing `seq`, a ±30s UTC timestamp window, and a sliding-window rate limiter. On Windows, the VAPID push private key is encrypted with `CryptProtectData` (DPAPI) so it's tied to your Windows user account.
   - *Trade-off:* If you clear browser site data on the phone, the non-extractable keypair is gone and you must re-pair (a security feature, not a bug). Note: `SPEC_PAIRING.md` mentions Ed25519/ECDSA P-256; the mobile browser implementation uses **ECDSA P-256** (`crypto.ts`) because Android Chrome WebCrypto universally supports P-256 non-extractable keys, and `security.py` accepts both P-256 and Ed25519.

---

## 6. The Honest Weak Points

If an examiner or teacher asks *"What are the limitations of your project?"*, here is the exact truth straight from the codebase:

1. **Requires launching Antigravity IDE with `--remote-debugging-port=9222`:**
   If you open Antigravity IDE from a plain default shortcut without that flag, CDP is offline—the companion automatically degrades to **read-only mode** (`ro_store_only`), so you can read session history but cannot send prompts, stream live DOM progress, switch models, or approve actions.
2. **Unofficial DOM & SQLite Coupling:**
   `AntigravityIdeAdapter` depends on Antigravity IDE's internal SQLite tables (`conversation_summaries`, `conversations_fts`) and CSS/ARIA selectors (`.agy-user-bubble`, `.px-2.py-1`, `.prose`, `button[aria-label^="Select model"]`, `button[aria-label^="Cancel"]`, `.sr-only` `"Conversation Log"`). An Antigravity IDE update could rename a class or schema column and break live parsing—which actually happened during development when a **Side Question** split pane caused `.agy-user-bubble` ancestor walking to collapse turns until we isolated `_findMainPane`. We mitigate this with `_check_store_schema_sync` warnings and the `AntigravityAdapter` boundary.
3. **Live Watcher Tracks the Most Recent Session (`sessions[0]`):**
   In `companion/app/main.py` (`_session_watcher`), background 1-second live CDP polling only watches `sessions[0]` (most recently modified session in `conversation_summaries.db`). Switching to an older inactive session on the phone fetches its detail via `GET /api/sessions/{session_id}`, rather than streaming all open tabs simultaneously.
4. **Polling Instead of True Event Push from IDE:**
   The companion polls CDP/SQLite every `1.0` second (`_session_watcher`), adding up to ~1s latency for streamed text or approval detection and slight background CPU/CDP socket usage while a phone is connected.
5. **Windows-Centric Tooling:**
   While the Python FastAPI server itself is mostly cross-platform, the launcher scripts (`*.ps1`), firewall setup, Desktop shortcut creator, and DPAPI secret encryption (`secrets_store.py`) are built specifically for **Windows 10/11**. (On non-Windows OSes, `secrets_store.py` falls back to plaintext storage for the VAPID key.)
6. **LAN Self-Signed Cert Friction & Windows Public Wi-Fi Firewall:**
   Without Tailscale Serve, connecting over raw LAN IP (`https://192.168.x.x:8765`) uses a self-signed CA cert (`ca.pem`), triggering a browser warning unless manually trusted, and Windows defaults new Wi-Fi networks to `Public` profile—blocking port `8765` unless switched to `Private`.

---

## 7. Likely Viva / Interview Questions with Answers

1. **Q: Why didn't you just call Antigravity's API directly from the phone?**
   > **A:** Antigravity IDE runs locally on my laptop and doesn't expose a public remote API or network endpoint. During Phase 0, we verified it stores summaries in a local SQLite database and renders its Agent panel inside a local Electron webview. So I built a Python Companion bridge on the laptop that safely reads the DB and talks to the IDE via Chrome DevTools Protocol on localhost, exposing a secure WebSocket API to the phone.

2. **Q: Why did you choose a PWA instead of building a native Android APK?**
   > **A:** A React + Vite PWA gave me one codebase served directly by the FastAPI server, installable to the Android home screen with offline shell caching and Web Push notifications, without needing Android Studio or Play Store distribution. Because all backend communication goes through clean REST and WebSocket endpoints, we could still wrap `mobile/dist` with Capacitor into an APK later if needed.

3. **Q: How does your authentication work? Why not just use a simple password or API key?**
   > **A:** A static password or bearer token sent on every request can be leaked or replayed. Instead, during QR pairing, the phone generates a non-extractable ECDSA P-256 keypair inside WebCrypto and sends only the public key to the laptop. Every WebSocket action is signed with the phone's private key and verified against a strictly increasing sequence number (`seq`) and a ±30-second timestamp window, plus a Bearer device token that can be revoked immediately from `/pair`.

4. **Q: What happens if someone intercepts a valid signed WebSocket message and resends it?**
   > **A:** The Companion rejects it with `replay_rejected` (and logs it to `audit_log`). Every message includes a monotonic `seq` integer, and `db.py` atomically checks `seq > last_client_seq` before updating it. Even within the ±30-second timestamp window, the same `seq` cannot be accepted twice.

5. **Q: What if you approve an action on your laptop, and 5 minutes later tap Approve on your phone?**
   > **A:** Every approval is tracked in SQLite (`approvals` table) with a `status` and a 10-minute expiry. As soon as the button disappears from the laptop IDE, `_sync_approvals` marks it `resolved_elsewhere`. If a stale tap arrives from the phone, `main.py` checks `apr["status"] != "pending"` first and rejects it without clicking anything in the IDE, notifying the phone with `stale_decision: true`.

6. **Q: Could your Companion corrupt Antigravity IDE's own database?**
   > **A:** No. `AntigravityIdeAdapter._connect_ro()` opens `conversation_summaries.db` strictly in SQLite read-only URI mode (`?mode=ro`) with a 1.5-second timeout, and all Companion state—paired devices, approvals, audit logs, and event replay—lives in a completely separate database (`companion/data/companion.db`) using WAL mode.

7. **Q: How does off-LAN access work safely without exposing your laptop to the whole internet?**
   > **A:** I never open router ports or expose port `8765` publicly. Instead, I use **Tailscale Serve** (`tailscale serve --bg https+insecure://127.0.0.1:8765`), which creates an outbound-only encrypted WireGuard mesh between my laptop and phone. Tailscale proxies `https://<my-laptop>.ts.net` on port `443` directly to `127.0.0.1:8765`, restricted strictly to my private Tailnet devices, with a valid Tailscale HTTPS certificate.

8. **Q: Why does Web Push still work when the browser tab is closed, and how are VAPID keys protected?**
   > **A:** The mobile app registers a Service Worker (`sw.ts`) that subscribes via the browser's `PushManager` using the Companion's public VAPID key. When a new approval pops up, `push.py` encrypts the payload using RFC 8291 (`aes128gcm`), signs a VAPID JWT (`ES256`), and posts it to the browser's push service. On Windows, the VAPID private key is encrypted on disk (`vapid_keys.json`) using Windows DPAPI (`CryptProtectData`), tied to my Windows login.

9. **Q: What happens if the phone loses internet briefly and reconnects?**
   > **A:** `wsClient.ts` detects the disconnect, reconnects with exponential backoff, and sends `?since_seq=<lastServerSeq>` in the WebSocket URL. The Companion replays any missed events from `event_log` since that sequence number so the phone catches up without missing approvals or replies.

10. **Q: How do you isolate the unofficial IDE integration so the whole app doesn't break if Antigravity updates?**
    > **A:** All IDE-specific logic—SQLite queries and CDP scripts—is isolated behind the abstract `AntigravityAdapter` class in `companion/app/integration/base.py`. The rest of FastAPI, security, pairing, Web Push, and the entire React frontend only talk to that interface. If Antigravity adds an official API later, I only swap out `antigravity_adapter.py`.

11. **Q: How did you handle sending prompts into the IDE reliably when React editors ignore `element.value = ...`?**
    > **A:** Modern React/Lexical rich-text inputs ignore direct DOM `.value` or `.innerText` mutations because internal state doesn't update. In `submit_prompt`, I focus the `contenteditable` combobox via CDP `Runtime.evaluate`, use Chromium's native `Input.insertText` command (which triggers real browser input events), and then dispatch `rawKeyDown`/`keyUp` `Enter` events.

12. **Q: What happens if a Side Question pane is open alongside the main chat in Antigravity IDE?**
    > **A:** Originally, querying `.agy-user-bubble` across the whole document broke when a Side Question split pane was open because both panes had user bubbles. I fixed this in `_MAIN_PANE_HELPER_JS` (`_findMainPane`), which locates the `.sr-only` `"Conversation Log"` header, isolates the main pane from `"Side Question Conversation Log"`, and scopes transcript scraping, prompt input, cancel, and model selection strictly to the main pane.

13. **Q: Why is `/pair` restricted to `localhost`?**
    > **A:** Anyone who can load `/pair` can generate a new pairing QR code or short code and pair a device, or revoke existing devices. Restricting `/pair`, `/api/pair/challenge`, and `/api/devices` to `127.0.0.1` / `::1` ensures only someone sitting physically at the laptop can authorize or revoke phones.

14. **Q: If you had more time, what would you improve next?**
    > **A:** Three things: first, replace the 1-second CDP/SQLite polling loop with event-driven hooks if Antigravity exposes a local RPC/extension API; second, support live-streaming any selected session tab rather than only `sessions[0]`; and third, wrap `mobile/` with Capacitor into a native Android `.apk` for zero-browser friction and native background notifications.

---

## 8. A 2-Minute Spoken Walkthrough

> "My project is called **Antigravity Remote**. It lets me monitor and control my Google Antigravity IDE coding sessions from my Android phone, whether I'm on home Wi-Fi or outside on 5G.
>
> The real problem I built this to solve is that AI coding agents pause frequently to ask for permission before running terminal commands or editing files. If I step away from my laptop, the agent just sits idle waiting for me to click Allow. With Antigravity Remote, I get a push notification on my phone, see the exact command or context, tap Approve right from the chat screen, and the agent keeps working. I can also read live responses, send follow-up prompts or slash commands, and switch models remotely.
>
> Under the hood, there are two main parts: a React and TypeScript Progressive Web App on the phone, and a Python FastAPI Companion server on my Windows laptop. Because Antigravity IDE doesn't expose an official remote API, I did a feasibility spike first and found two safe local hooks: I read session metadata strictly read-only from Antigravity's local SQLite store, and I connect over Chrome DevTools Protocol on port 9222 to stream live DOM updates, inject prompts using native browser input events, and click approval buttons. Everything IDE-specific sits behind an abstract adapter boundary so it can be swapped out cleanly if an official API ships later.
>
> Security was a big focus because this controls my laptop. Pairing happens via a short-lived QR code or six-character code that can only be generated on localhost. During pairing, the phone creates a non-extractable ECDSA P-256 keypair in WebCrypto, so the private key never leaves the phone. Every action sent over the WebSocket is cryptographically signed and checked against a monotonic sequence number and a thirty-second timestamp window to block replay attacks, alongside rate limiting and instant device revocation. For off-LAN access on 5G, instead of opening router ports, I use Tailscale Serve to tunnel an encrypted private HTTPS endpoint straight to localhost. Finally, when a new approval appears while the phone is locked, the Companion encrypts a Web Push payload with VAPID keys protected by Windows DPAPI so my phone alerts me immediately."

---

## Verification & Gap Audit (Codebase Cross-Check)

I re-checked the actual codebase against every statement above. Here are the exact discrepancies/nuances to be aware of so nothing catches you off guard:

1. **Ed25519 vs ECDSA P-256 (`docs/SPEC_PAIRING.md` vs `mobile/src/lib/crypto.ts`):**
   - `docs/SPEC_PAIRING.md` mentions *"Ed25519 or ECDSA P-256"* (and `docs/SPEC_PROTOCOL.md` line 29 says *"Ed25519 signatures"*).
   - In the actual implementation, `mobile/src/lib/crypto.ts` (line 93) generates **ECDSA P-256** (`{ name: 'ECDSA', namedCurve: 'P-256' }`), while `companion/app/security.py` accepts both P-256 and Ed25519. *(Already accurately explained in Section 5.)*
2. **Protocol `delta` field (`docs/SPEC_PROTOCOL.md` vs `companion/app/main.py`):**
   - `docs/SPEC_PROTOCOL.md` shows a `delta` field inside `session_update`, whereas the actual `main.py` (`_session_watcher`) sends `activity_state`, `activity_label`, and full ordered `messages` array extracted from the DOM. *(Our Section 3 walkthrough describes the actual `main.py` behavior, not the early Phase 1 `delta` draft.)*
3. **Slash-command list (`companion/app/integration/antigravity_adapter.py`):**
   - Built-in slash commands (`/plan`, `/goal`, `/boost`, `/grill-me`, `/teamwork`, `/compact`, `/schedule`, `/browser`, `/learn`) are defined as a static list `_BUILTIN_SLASH_COMMANDS`, while `/skill <name>` entries are dynamically scanned from `~/.agents/skills/*/SKILL.md` (with a 30s cache).
4. **Live session watching scope (`companion/app/main.py` line 198):**
   - `_session_watcher` watches `sessions[0]` (the most recently modified session). If you open an older session on the phone, `selectSession` fetches it on demand via `GET /api/sessions/{session_id}`, rather than receiving 1-second background pushes for non-top sessions. *(Flagged honestly in Section 6.)*
5. **Approval context on `antigravity_adapter.py`:**
   - `detect_pending_approvals` captures the card's `full_text` and `code_blocks` from the DOM; unlike the illustrative Phase 1 example in `SPEC_PROTOCOL.md`, it stores `full_text`, `code_blocks`, `approve_label`, and `reject_label` rather than separate parsed `command`/`cwd` keys.
