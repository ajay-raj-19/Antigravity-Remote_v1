Antigravity Remote — Build Plan (for vibe coding)
How to use this: work through phases in order. Paste each phase's prompt into your AI coding agent (e.g. Claude Code, running against a fresh or existing repo), let it build that phase, then run the verification steps before moving on. Do not skip Phase 0 — everything after it depends on what it proves.
Phase 0 — Feasibility Spike
Goal: prove, on this Windows 11 laptop, that an Antigravity IDE extension (or an external tool talking to the IDE's local language-server process) can (a) read a real IDE session's status and (b) inject a prompt into it — before any app is built. IDE only — no agy CLI work in this phase or anywhere else in this plan.
Tasks:
• Confirm the exact installed Antigravity IDE version (its own About/version screen) and record it.
• Build a minimal Antigravity-IDE (VS Code–based) extension skeleton and confirm it loads inside the real IDE, not just vanilla VS Code.
• From inside that extension, investigate what the IDE exposes locally: its SQLite conversation store (~/.gemini/antigravity/conversations/*.db), the local language-server process and any local RPC port it opens, and the IDE's own Chrome DevTools Protocol port if launched with --remote-debugging-port.
• Read-only first: confirm you can see a real session's current status from the extension.
• Then, as one narrow, isolated test: confirm you can get a single prompt into a real, already-open agent session from outside the IDE's own chat box.
Prompt for your coding agent:
I'm validating feasibility before building a larger app, targeting Antigravity IDE only (not the CLI). My installed Antigravity IDE version is [fill in from the IDE's own About/version screen]. Build a minimal VS Code/Antigravity-IDE extension skeleton that:
1. Activates inside Antigravity IDE and confirms it can see the IDE's own environment (not just generic VS Code APIs).
2. Locates and reads the local conversation store at ~/.gemini/antigravity/conversations/ (or the equivalent on this machine) and prints whatever session metadata is readable: ids, titles, timestamps, status.
3. Investigates whether the IDE's local language-server process exposes a local RPC port the extension can connect to (read-only first), and reports what it finds, including any CSRF/token requirement.
4. As a single, isolated test, attempts to send one message into an already-open agent session — via that local RPC if found, or via Chrome DevTools Protocol against the IDE's own webview if no RPC path works — and confirms the agent received it.
Treat steps 3–4 as explicitly unofficial and undocumented: isolate them behind a clear interface so they can be swapped out without touching the rest of the extension. Report exactly what worked, what didn't, and what would be needed to go further.
Verify: you can show, end to end, a prompt sent from your extension appearing inside a real, already-open Antigravity IDE session — using only IDE-local mechanisms, no agy CLI involved anywhere. If this fails, the only paths left are CDP automation of the IDE's webview (the fallback in step 4) or pausing per Open Question 2 in the planning doc.
Phase 1 — Foundation and Repo
Goal: project skeleton, event schema, and pairing design — no real Antigravity integration yet.
Prompt:
Set up a monorepo for a project called "Antigravity Remote" with two packages:
1. `mobile/` — a React + Vite + TypeScript PWA (installable, with a manifest and service worker), empty shell with routes for Sessions, Chat, Approvals, Settings.
2. `companion/` — a Python FastAPI app with a WebSocket endpoint, structured so a future `integration/` module (Antigravity-specific code) is cleanly separated from the rest of the app.
Define a shared JSON event schema (as a markdown spec file, not code yet) covering: session_update, prompt_submit, approval_request, approval_response, connection_status. Each event needs a type, a monotonic sequence number, a timestamp, and a device_id.
Design (as a spec, not code) a QR-code device-pairing flow: the companion generates a pairing code and keypair challenge, the phone scans it, both sides derive a signed, revocable device token. Do not implement Antigravity-specific logic yet.
Verify: repo builds, PWA shell installs on your Android phone, companion starts and accepts a WebSocket connection with no real data behind it yet.
Phase 2 — Windows Companion and Connectivity
Goal: the companion runs as a real Windows service, phone can pair with it, and LAN connectivity works end to end (still no Antigravity data).
Prompt:
Implement the pairing flow designed in Phase 1 for real: QR code generation on the companion, a pairing screen in the PWA that scans it, and a SQLite table (`devices`) storing paired devices, their public keys, and token status. Wrap the FastAPI companion as a Windows service (using nssm or pywin32) that starts on boot and restarts on crash. Implement LAN discovery (mDNS/zeroconf) so the PWA finds the companion automatically on the same network, falling back to a manually entered address. Every WebSocket message must be signed with the device's key and checked against a monotonic sequence number for replay protection.
Verify: pair a real phone, restart the laptop, confirm the phone auto-reconnects and a revoked device is rejected.
Phase 3 — Sessions and Prompt Submission (completes the MVP slice)
Goal: real session visibility and real prompt submission, built directly on what Phase 0 proved works.
Prompt:
Build the `integration/` module in the companion using exactly the approach validated in the Phase 0 spike [paste your Phase 0 findings here]. It must expose two things to the rest of the companion: (1) a way to list currently known sessions with id, title, and status, and (2) a way to send a text prompt into a given session id. Wire this into the WebSocket event schema from Phase 1 (session_update, prompt_submit). Build the Sessions screen and Chat screen in the PWA to consume these events: a session list that updates live, and a chat view where a typed message (including a literal `/command`, per our finding that slash commands are just text) is sent as a prompt_submit event.
Verify: open the PWA, see a real session, send a real prompt, watch the agent act on it — this is MVP acceptance criterion 1–2 from the PRD.
Phase 5 slice — Approval MVP
Goal: the last MVP piece: one pending approval, shown and resolved from the phone.
Prompt:
Extend the integration module to detect a pending approval request on a session (using whatever hook Phase 0/3 found for reading session state) and emit an approval_request event with the full requested action and context, never a truncated summary. Build an Approvals screen in the PWA showing pending requests with Approve/Reject buttons. Wire the decision back through an approval_response event, through the integration module, to the real session. Handle the case where a request has already expired or been resolved elsewhere, and show that clearly rather than letting the phone apply a stale decision.
Verify: trigger a real approval in a session, approve it from the phone, confirm the session proceeds — this closes out MVP acceptance criterion 3 from the PRD.
Everything past this point (Phases 4, 6–9 in the planning doc) only makes sense once the MVP above is working against your real setup — come back for those prompts once Phase 5 is verified.