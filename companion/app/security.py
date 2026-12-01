from __future__ import annotations

import base64
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import secrets
import time
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

MAX_CLOCK_SKEW_SECONDS = 60
PAIRING_TTL_MINUTES = 5
MAX_PAIRING_FAILURES = 5
PAIRING_LOCKOUT_MINUTES = 15


def b64url_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


def b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def generate_short_code() -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "".join(secrets.choice(alphabet) for _ in range(6))


def canonical_payload(payload: dict[str, Any]) -> str:
    return json.dumps(payload, separators=(",", ":"), sort_keys=True, ensure_ascii=False)


def build_signing_string(
    msg_type: str,
    seq: int,
    timestamp: str,
    device_id: str,
    payload: dict[str, Any],
) -> bytes:
    text = f"{msg_type}|{seq}|{timestamp}|{device_id}|{canonical_payload(payload)}"
    return text.encode("utf-8")


def parse_public_key(public_key_b64: str) -> ec.EllipticCurvePublicKey | ed25519.Ed25519PublicKey:
    """Parse base64url SPKI DER public key (ECDSA P-256 or Ed25519)."""
    der_bytes = b64url_decode(public_key_b64)
    key = serialization.load_der_public_key(der_bytes)
    if isinstance(key, ec.EllipticCurvePublicKey):
        if not isinstance(key.curve, ec.SECP256R1):
            raise ValueError("Device ECDSA public key must use P-256 (SECP256R1).")
        return key
    if isinstance(key, ed25519.Ed25519PublicKey):
        return key
    raise ValueError("Unsupported public key algorithm; expected ECDSA P-256 or Ed25519")


def verify_device_signature(
    public_key_b64: str,
    signature_b64: str,
    msg_type: str,
    seq: int,
    timestamp: str,
    device_id: str,
    payload: dict[str, Any],
) -> bool:
    """Verify WebCrypto P-256 (IEEE P1363 raw 64-byte or DER) or Ed25519 signature."""
    try:
        key = parse_public_key(public_key_b64)
        sig_bytes = b64url_decode(signature_b64)
        message = build_signing_string(msg_type, seq, timestamp, device_id, payload)

        if isinstance(key, ed25519.Ed25519PublicKey):
            key.verify(sig_bytes, message)
            return True

        # WebCrypto ECDSA P-256 outputs raw 64-byte (r || s) IEEE P1363 format.
        # Accept both raw 64-byte and ASN.1 DER signatures.
        if len(sig_bytes) == 64:
            r = int.from_bytes(sig_bytes[:32], "big")
            s = int.from_bytes(sig_bytes[32:], "big")
            der_sig = encode_dss_signature(r, s)
        else:
            der_sig = sig_bytes

        key.verify(der_sig, message, ec.ECDSA(hashes.SHA256()))
        return True
    except (InvalidSignature, ValueError, Exception):
        return False


def is_timestamp_within_window(timestamp_str: str, max_skew_seconds: int = MAX_CLOCK_SKEW_SECONDS) -> bool:
    try:
        normalized = timestamp_str.replace("Z", "+00:00")
        dt = datetime.fromisoformat(normalized)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        now = datetime.now(timezone.utc)
        return abs((now - dt).total_seconds()) <= max_skew_seconds
    except ValueError:
        return False


def is_expired(iso_str: str) -> bool:
    normalized = iso_str.replace("Z", "+00:00")
    dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) >= dt


def future_iso(minutes: int) -> str:
    return (
        (datetime.now(timezone.utc) + timedelta(minutes=minutes))
        .isoformat()
        .replace("+00:00", "Z")
    )


def past_iso(minutes: int) -> str:
    return (
        (datetime.now(timezone.utc) - timedelta(minutes=minutes))
        .isoformat()
        .replace("+00:00", "Z")
    )


def constant_time_equals(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


class SlidingWindowRateLimiter:
    """In-memory per-key sliding-window rate limiter."""

    def __init__(self, max_requests: int = 60, window_seconds: float = 60.0) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        bucket = self._hits[key]
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        if len(bucket) >= self.max_requests:
            return False
        bucket.append(now)
        return True
