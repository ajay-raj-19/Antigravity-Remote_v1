Antigravity Remote — PRD (MVP)
Finalized MVP PRD, based on the approved planning doc. Scope boundaries (§4 & §9) confirmed.
1. Overview
Antigravity Remote is a mobile PWA that lets you view, prompt, and approve your existing Antigravity sessions from your Android phone, with your Windows laptop and Antigravity IDE staying the single source of truth. Full background and technical investigation live in the planning doc (Tab 1).
2. Goals
MVP goal: prove, end to end, that you can see a real session, send it a prompt, and approve or reject one pending request — from your phone, over your home LAN.
Explicitly not MVP goals (come later, if MVP succeeds): remote access off-LAN, push notifications, model/skill management UI, multi-session dashboards.
3. Users and Core Story
Single user: you. Core story: you start a task on the laptop, step away with your phone on the same Wi-Fi, see the session's live status, get asked for an approval, review what it actually wants to do, and approve or reject it — without walking back to the laptop.
4. Scope Boundaries (Confirmed)
Remote desktop, screen sharing, mouse/keyboard control, and general PC administration are strictly out of scope. This app will never become remote-desktop-style control.
5. Functional Requirements
MVP (must-have)
#
Requirement
Notes
F1
Pair a phone to the Windows companion via QR or short code
One phone for MVP; multi-device later
F2
List real, currently-known sessions on the laptop
Sourced from the Antigravity IDE's local session store and language-server process only — whatever Phase 0 proves readable there
F3
Open a session and view its recent conversation/status
Read-only is acceptable if write access to history isn't available
F4
Send a text prompt into an open session from the phone
This is the single riskiest, most important requirement — Phase 0 must prove it before anything else is built
F5
See a pending approval request with its actual requested action and context
Never a truncated or summarized version — must match what you'd see on the laptop
F6
Approve or reject a pending request from the phone
Decision must reach the real session, not just update the phone's own UI
F7
Reconnect automatically after a LAN drop, with no data loss
Missed events replay from the companion's local log
F8
Slash commands typed as part of a prompt (e.g. /goal ...) work once F4 works
Since slash commands are just text typed into the IDE's agent panel, no separate discovery/invocation API is needed for using one — only for listing what's available, which stays a later-phase nice-to-have, not an MVP requirement
Phase 2+ (post-MVP, in priority order)
#
Requirement
F9
Remote access off-LAN via the relay
F10
Push notifications for pending approvals
F11
Model selection at session creation
F12
Slash-command and skill autocomplete/discovery (distinct from F8's "just type it")
F13
Create new sessions from the phone
F14
Multi-device pairing and per-device revocation UI
6. Non-Functional Requirements
• Security: no public inbound port ever; signed, revocable per-device tokens; TLS on every hop; replay protection on every message (full detail in the plan's §13).
• Reliability: companion survives laptop sleep/restart as a Windows service; reconnect uses backoff, not a tight retry loop.
• Transparency: if a capability can't be verified as reading the real session (vs. a stale cache), the UI must say so rather than imply live state it doesn't have.
• Footprint: the companion never writes to Antigravity's own session files; it only reads them, and only treats them as best-effort.
7. Dependencies and Assumptions
• Assumes Phase 0 (plan §15) succeeds in proving F4 is possible for your actual installed surface — if it isn't, this PRD's F3–F8 need to be rewritten around whatever is possible.
• Resolved: Antigravity IDE only (GUI session store, local language-server process). CLI is out of scope.
• Assumes the private-API risk in plan §7–§8 is accepted for the integration layer specifically (Open Question 2), isolated and monitored rather than treated as a long-term guarantee.
8. Acceptance Criteria (Definition of Done for MVP)
1.  A real session on the laptop is visible on the phone within 5 seconds of opening the app, on the same LAN.
2.  A prompt typed on the phone appears in the real session and the agent acts on it.
3.  A real approval prompt appears on the phone with the same action/context shown on the laptop, and your decision is honoured by the real session.
4.  Killing and restarting the laptop's Wi-Fi reconnects the phone automatically within 30 seconds, with no approval or message lost.
5.  A phone with a revoked pairing can no longer see or act on any session.
9. Explicit Non-Goals (Confirmed)
• Remote desktop, screen sharing, mouse/keyboard control, general PC administration.
• Managing or configuring Antigravity itself (settings, extensions, accounts) from the phone.
• Anything requiring Antigravity to expose an API it doesn't currently have, beyond the single integration layer accepted in §7.