# Antigravity Remote — Shared JSON Event Schema (Phase 1 Spec)

This document defines the shared WebSocket JSON event envelope and payload schemas between `companion/` (Windows 11 FastAPI server) and `mobile/` (Android React PWA).

---

## 1. Common Event Envelope

Every message sent in either direction over `/ws` MUST conform to this envelope:

```json
{
  "type": "session_update",
  "seq": 42,
  "timestamp": "2026-11-27T08:30:00.123Z",
  "device_id": "dev_01J...",
  "payload": {}
}
```

| Field | Type | Required | Description |
| :--- | :--- | :---: | :--- |
| `type` | `string` | Yes | Event discriminator: `session_update`, `prompt_submit`, `approval_request`, `approval_response`, `connection_status`. |
| `seq` | `integer` | Yes | Strictly monotonic per-sender sequence number (`>= 1`). Used for replay (`?since_seq=N`) and replay-attack rejection. |
| `timestamp` | `string` (ISO-8601 UTC) | Yes | Sender UTC timestamp with millisecond precision. |
| `device_id` | `string` | Yes | Paired device ID (`dev_...`), or `"companion"` for companion-originated events. |
| `payload` | `object` | Yes | Event-specific payload defined below. |

*(Phase 2 will wrap/authenticate this envelope with Ed25519 signatures and timestamp-window checks.)*

---

## 2. Event Types

### 2.1 `connection_status` (Companion → Mobile)
Reports companion health, Antigravity IDE connectivity, and transport mode.

```json
{
  "type": "connection_status",
  "seq": 1,
  "timestamp": "2026-11-27T08:30:00.000Z",
  "device_id": "companion",
  "payload": {
    "companion_online": true,
    "ide_connected": true,
    "ide_version": "2.8.0",
    "transport": "lan",
    "replay_from_seq": 0,
    "message": "Connected to Antigravity Remote companion"
  }
}
```

### 2.2 `session_update` (Companion → Mobile)
Broadcasts session discovery, status transitions, or streamed conversation step updates.

```json
{
  "type": "session_update",
  "seq": 2,
  "timestamp": "2026-11-27T08:30:02.000Z",
  "device_id": "companion",
  "payload": {
    "session_id": "34c6ead8-7ff4-4324-b87b-505c56587c75",
    "title": "Document Review And Project Start",
    "workspace_uri": "file:///d:/VS%20Code/Projects/Antigravity%20Remote",
    "status": "idle",
    "step_count": 141,
    "is_live_verified": true,
    "delta": {
      "role": "agent",
      "content": "Phase 0 diagnostics completed.",
      "activity": "idle"
    }
  }
}
```

- `status`: `"idle" | "running" | "waiting_approval" | "disconnected" | "unknown"`
- `is_live_verified`: `boolean` — `false` if reading from a stale cache rather than live IDE state.

### 2.3 `prompt_submit` (Mobile → Companion)
Submits a text prompt (including literal `/command` strings) to an existing session.

```json
{
  "type": "prompt_submit",
  "seq": 10,
  "timestamp": "2026-11-27T08:31:00.000Z",
  "device_id": "dev_android_01",
  "payload": {
    "client_msg_id": "msg_9f8a7b",
    "session_id": "34c6ead8-7ff4-4324-b87b-505c56587c75",
    "text": "/compact summarize progress so far"
  }
}
```

### 2.4 `approval_request` (Companion → Mobile)
Notifies the phone of a pending Antigravity approval with full, untruncated action context.

```json
{
  "type": "approval_request",
  "seq": 15,
  "timestamp": "2026-11-27T08:32:00.000Z",
  "device_id": "companion",
  "payload": {
    "approval_id": "apr_01J...",
    "session_id": "34c6ead8-7ff4-4324-b87b-505c56587c75",
    "action_type": "run_command",
    "title": "Run npm install in mobile/",
    "context": {
      "command": "npm install",
      "cwd": "d:\\VS Code\\Projects\\Antigravity Remote\\mobile"
    },
    "expires_at": "2026-11-27T08:37:00.000Z",
    "status": "pending"
  }
}
```

### 2.5 `approval_response` (Mobile → Companion, echoed back as resolved state)
Submits the user's decision for a pending approval.

```json
{
  "type": "approval_response",
  "seq": 11,
  "timestamp": "2026-11-27T08:32:12.000Z",
  "device_id": "dev_android_01",
  "payload": {
    "approval_id": "apr_01J...",
    "session_id": "34c6ead8-7ff4-4324-b87b-505c56587c75",
    "decision": "approve"
  }
}
```

- `decision`: `"approve" | "reject"`
- Companion validates that `approval_id` is still `pending` and not expired before forwarding to the `integration/` adapter.
