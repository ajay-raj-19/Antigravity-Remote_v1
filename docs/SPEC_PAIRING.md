# Antigravity Remote — QR Device Pairing Specification (Phase 1 Spec)

This document specifies the cryptographic device-pairing flow implemented in Phase 2. No pairing secrets or Antigravity logic are implemented in Phase 1.

---

## 1. Security Goals
- No unauthenticated LAN or remote client can connect to the companion WebSocket.
- Single-use, short-lived pairing QR codes (5-minute TTL).
- Per-device asymmetric keypair (`Ed25519` or `ECDSA P-256` via WebCrypto) so the phone's private key never leaves the device.
- Instant per-device revocation stored in the companion's SQLite `devices` table.

---

## 2. Pairing Sequence

```mermaid
sequenceDiagram
    participant User as Developer (Laptop & Phone)
    participant Comp as Windows Companion
    participant PWA as Android PWA (WebCrypto)

    User->>Comp: Request new pairing QR code
    Comp->>Comp: Generate challenge_id, 256-bit pairing_secret, expires_at (+5m)
    Comp->>Comp: Store sha256(pairing_secret) in pairing_challenges
    Comp-->>User: Display QR JSON {endpoint, challenge_id, pairing_secret, server_fp}

    User->>PWA: Scan QR code (or enter short code)
    PWA->>PWA: Generate Ed25519/ECDSA keypair in WebCrypto / IndexedDB
    PWA->>Comp: POST /api/pair/complete {challenge_id, pairing_secret, device_name, public_key}
    Comp->>Comp: Verify challenge unused, unexpired, and secret hash matches
    Comp->>Comp: Mark challenge used; insert row in devices (device_id, public_key, status=active)
    Comp->>Comp: Sign device_token (JWT / HMAC-SHA256 bound to device_id + key_id)
    Comp-->>PWA: 200 OK {device_id, device_token, server_public_key}
```

---

## 3. QR Payload Schema

```json
{
  "v": 1,
  "endpoint": "wss://192.168.1.42:8765",
  "challenge_id": "chg_01J...",
  "pairing_secret": "base64url-32-bytes",
  "server_fp": "sha256-cert-or-server-pubkey-fingerprint"
}
```

---

## 4. Token & Message Verification (Phase 2+)
1. **WebSocket Handshake:** Client sends `device_id`, `device_token`, and `since_seq` (or signs a server-provided nonce).
2. **Per-Message Replay Protection:** Every inbound event includes `seq` (strictly greater than `devices.last_client_seq`), `timestamp` (within ±30 seconds), and a signature over `(type || seq || timestamp || device_id || canonical_payload)`.
3. **Revocation:** Revoking a device sets `devices.revoked_at = NOW()`. The companion immediately closes any active WebSocket for that `device_id` with code `4003` and rejects future handshakes.
4. **Rate Limiting:** More than 5 invalid `pairing_secret` attempts within 15 minutes locks pairing for 15 minutes and logs an entry to `audit_log`.
