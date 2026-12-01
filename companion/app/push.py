from __future__ import annotations

import base64
import ipaddress
import json
import os
from pathlib import Path
import socket
import struct
import time
from typing import Any
from urllib.parse import urlparse

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
import httpx

from .secrets_store import protect_secret, unprotect_secret

ALLOWED_PUSH_SUFFIXES = (
    "fcm.googleapis.com",
    "updates.push.services.mozilla.com",
    ".push.apple.com",
    ".notify.windows.com",
)


def validate_push_endpoint(endpoint: str) -> None:
    """Validate that a Web Push subscription endpoint is HTTPS on an allowlisted public push host."""
    parsed = urlparse(endpoint.strip())
    if parsed.scheme != "https" or not parsed.hostname:
        raise ValueError("Push endpoint must use HTTPS.")
    host = parsed.hostname.lower()
    if not any(host == s or (s.startswith(".") and host.endswith(s)) for s in ALLOWED_PUSH_SUFFIXES):
        raise ValueError("Unsupported Web Push host.")
    try:
        addr_infos = socket.getaddrinfo(host, parsed.port or 443, type=socket.SOCK_STREAM)
    except OSError as err:
        raise ValueError(f"Push endpoint host resolution failed: {err}") from err
    if not addr_infos:
        raise ValueError("Push endpoint host did not resolve.")
    for info in addr_infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved:
            raise ValueError("Push endpoint resolves to a non-public IP.")


def _b64u_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64u_decode(val: str) -> bytes:
    pad = "=" * ((4 - len(val) % 4) % 4)
    return base64.urlsafe_b64decode(val + pad)


class VapidPushManager:
    """Pure-cryptography RFC 8291 (aes128gcm) + RFC 8292 (VAPID) Web Push sender."""

    def __init__(
        self,
        key_path: Path | None = None,
        subject: str = "mailto:companion@antigravity.local",
        http_client_factory: Any = None,
    ) -> None:
        self.key_path = key_path or Path(
            os.environ.get(
                "AG_REMOTE_VAPID_PATH",
                str(Path(__file__).resolve().parent.parent / "data" / "vapid_keys.json"),
            )
        )
        self.subject = subject
        self._http_client_factory = http_client_factory
        self._private_key, self.public_key_b64 = self._load_or_create_keys()

    def _load_or_create_keys(self) -> tuple[ec.EllipticCurvePrivateKey, str]:
        if self.key_path.is_file():
            data = json.loads(self.key_path.read_text(encoding="utf-8"))
            raw_pem = data.get("private_pem_protected") or data.get("private_pem")
            if not raw_pem:
                raise RuntimeError(f"VAPID key file {self.key_path} is missing private key data.")
            priv_pem = unprotect_secret(raw_pem)
            priv = serialization.load_pem_private_key(
                priv_pem.encode("utf-8"), password=None
            )
            if not isinstance(priv, ec.EllipticCurvePrivateKey):
                raise RuntimeError(f"VAPID key file {self.key_path} does not contain an EC private key.")
            pub_bytes = priv.public_key().public_bytes(
                serialization.Encoding.X962,
                serialization.PublicFormat.UncompressedPoint,
            )
            return priv, _b64u_encode(pub_bytes)

        self.key_path.parent.mkdir(parents=True, exist_ok=True)
        priv = ec.generate_private_key(ec.SECP256R1())
        priv_pem = priv.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ).decode("utf-8")
        pub_bytes = priv.public_key().public_bytes(
            serialization.Encoding.X962,
            serialization.PublicFormat.UncompressedPoint,
        )
        pub_b64 = _b64u_encode(pub_bytes)
        self.key_path.write_text(
            json.dumps(
                {
                    "private_pem_protected": protect_secret(priv_pem),
                    "public_key": pub_b64,
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        return priv, pub_b64

    def build_vapid_headers(self, endpoint: str) -> dict[str, str]:
        parsed = urlparse(endpoint)
        aud = f"{parsed.scheme}://{parsed.netloc}"
        header_b64 = _b64u_encode(
            json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode("utf-8")
        )
        claims = {
            "aud": aud,
            "exp": int(time.time()) + 12 * 3600,
            "sub": self.subject,
        }
        payload_b64 = _b64u_encode(
            json.dumps(claims, separators=(",", ":")).encode("utf-8")
        )
        signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
        der_sig = self._private_key.sign(signing_input, ec.ECDSA(hashes.SHA256()))
        r, s = decode_dss_signature(der_sig)
        raw_sig = r.to_bytes(32, "big") + s.to_bytes(32, "big")
        jwt_token = f"{header_b64}.{payload_b64}.{_b64u_encode(raw_sig)}"
        return {
            "Authorization": f"vapid t={jwt_token}, k={self.public_key_b64}",
        }

    @staticmethod
    def encrypt_payload(p256dh_b64: str, auth_b64: str, plaintext: bytes) -> bytes:
        """Encrypt payload using RFC 8291 aes128gcm content coding."""
        if len(plaintext) > 3800:
            raise ValueError("Web Push payload exceeds single aes128gcm record limit.")
        ua_pub_bytes = _b64u_decode(p256dh_b64)
        auth_secret = _b64u_decode(auth_b64)
        ua_pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_pub_bytes)

        as_priv = ec.generate_private_key(ec.SECP256R1())
        as_pub_bytes = as_priv.public_key().public_bytes(
            serialization.Encoding.X962,
            serialization.PublicFormat.UncompressedPoint,
        )
        shared_secret = as_priv.exchange(ec.ECDH(), ua_pub)
        salt = os.urandom(16)

        prk_key = HKDF(
            algorithm=hashes.SHA256(),
            length=32,
            salt=auth_secret,
            info=b"WebPush: info\x00" + ua_pub_bytes + as_pub_bytes,
        ).derive(shared_secret)

        cek = HKDF(
            algorithm=hashes.SHA256(),
            length=16,
            salt=salt,
            info=b"Content-Encoding: aes128gcm\x00",
        ).derive(prk_key)

        nonce = HKDF(
            algorithm=hashes.SHA256(),
            length=12,
            salt=salt,
            info=b"Content-Encoding: nonce\x00",
        ).derive(prk_key)

        ciphertext = AESGCM(cek).encrypt(nonce, plaintext + b"\x02", None)
        header = salt + struct.pack(">IB", 4096, len(as_pub_bytes)) + as_pub_bytes
        return header + ciphertext

    async def send_notification(
        self, subscription: dict[str, Any], payload: dict[str, Any]
    ) -> dict[str, Any]:
        endpoint = str(subscription.get("endpoint", "")).strip()
        keys = subscription.get("keys") or {}
        p256dh = str(keys.get("p256dh", "")).strip()
        auth = str(keys.get("auth", "")).strip()
        if not endpoint or not p256dh or not auth:
            return {"status": "invalid", "status_code": 0}

        try:
            validate_push_endpoint(endpoint)
            body = self.encrypt_payload(
                p256dh,
                auth,
                json.dumps(payload, separators=(",", ":")).encode("utf-8"),
            )
            headers = {
                **self.build_vapid_headers(endpoint),
                "Content-Encoding": "aes128gcm",
                "Content-Type": "application/octet-stream",
                "TTL": "300",
                "Urgency": "high",
            }
            if self._http_client_factory is not None:
                async with self._http_client_factory() as client:
                    resp = await client.post(endpoint, content=body, headers=headers, timeout=6.0)
            else:
                async with httpx.AsyncClient(timeout=6.0, follow_redirects=False) as client:
                    resp = await client.post(endpoint, content=body, headers=headers)

            if resp.status_code in (404, 410):
                return {"status": "gone", "status_code": resp.status_code}
            if 200 <= resp.status_code < 300:
                return {"status": "sent", "status_code": resp.status_code}
            return {"status": "error", "status_code": resp.status_code, "detail": resp.text[:200]}
        except Exception as err:
            return {"status": "error", "status_code": 0, "detail": str(err)}
