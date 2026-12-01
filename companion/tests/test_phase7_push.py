import base64
import json
import os
from pathlib import Path
import socket
import struct
from typing import Any

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from app.integration.base import AntigravityAdapter
from app.main import create_app
from app.push import VapidPushManager
from app.security import b64url_encode


class PushMockAdapter(AntigravityAdapter):
    def __init__(self) -> None:
        self.pending: list[dict[str, Any]] = [
            {
                "fingerprint": "fp_push_1",
                "session_id": "sess-push",
                "action_type": "run_command",
                "title": "Run pytest suite",
                "context": {"full_text": "pytest companion/tests"},
            }
        ]

    async def health_check(self) -> dict[str, Any]:
        return {"ide_connected": True, "can_submit_prompt": True, "bridge_mode": "mock", "note": "ok"}

    async def list_sessions(self, limit: int = 30) -> list[dict[str, Any]]:
        return []

    async def get_session_detail(self, session_id: str) -> dict[str, Any] | None:
        return None

    async def submit_prompt(self, session_id: str, text: str) -> dict[str, Any]:
        return {"accepted": True}

    async def detect_pending_approvals(self) -> list[dict[str, Any]]:
        return list(self.pending)

    async def resolve_approval(
        self,
        session_id: str,
        approval_id: str,
        decision: str,
        fingerprint: str | None = None,
    ) -> dict[str, Any]:
        return {"applied": True, "status": "approved"}


class _FakeHttpResponse:
    def __init__(self, status_code: int, text: str = "") -> None:
        self.status_code = status_code
        self.text = text


class _FakeAsyncClient:
    def __init__(self, calls: list[dict[str, Any]], status_code: int) -> None:
        self._calls = calls
        self._status_code = status_code

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def post(self, url: str, content: bytes, headers: dict[str, str], timeout: float = 6.0):
        self._calls.append({"url": url, "content": content, "headers": headers})
        return _FakeHttpResponse(self._status_code)


def test_phase7_web_push_subscribe_dispatch_and_gone_prune(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("AG_REMOTE_DISABLE_MDNS", "1")
    monkeypatch.setenv("AG_REMOTE_DISABLE_WATCHER", "1")

    # Generate browser-like subscription keys
    ua_priv = ec.generate_private_key(ec.SECP256R1())
    ua_pub_b64 = b64url_encode(
        ua_priv.public_key().public_bytes(
            serialization.Encoding.X962,
            serialization.PublicFormat.UncompressedPoint,
        )
    )
    auth_b64 = b64url_encode(os.urandom(16))

    http_calls: list[dict[str, Any]] = []
    next_status = {"code": 201}
    push_mgr = VapidPushManager(
        key_path=tmp_path / "vapid_keys.json",
        http_client_factory=lambda: _FakeAsyncClient(http_calls, next_status["code"]),
    )
    adapter = PushMockAdapter()
    app = create_app(db_path=tmp_path / "companion.db", adapter=adapter, push_manager=push_mgr)

    with TestClient(app) as client:
        dev_priv = ec.generate_private_key(ec.SECP256R1())
        dev_pub_b64 = b64url_encode(
            dev_priv.public_key().public_bytes(
                serialization.Encoding.DER,
                serialization.PublicFormat.SubjectPublicKeyInfo,
            )
        )
        ch = client.post("/api/pair/challenge").json()
        creds = client.post(
            "/api/pair/complete",
            json={
                "challenge_id": ch["challenge_id"],
                "pairing_secret": ch["pairing_secret"],
                "device_name": "Phone",
                "public_key": dev_pub_b64,
            },
        ).json()
        headers = {"X-Device-Id": creds["device_id"], "X-Device-Token": creds["device_token"]}

        # 1. Fetch VAPID public key
        vk = client.get("/api/push/vapid-public-key", headers=headers)
        assert vk.status_code == 200
        assert vk.json()["public_key"] == push_mgr.public_key_b64

        # 2. Subscribe device (allowlisted public push host, SSRF hosts blocked)
        monkeypatch.setattr(
            socket,
            "getaddrinfo",
            lambda *_a, **_kw: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("142.250.190.14", 443))],
        )
        bad_sub = client.post(
            "/api/push/subscribe",
            json={"subscription": {"endpoint": "http://127.0.0.1:9222/json", "keys": {"p256dh": ua_pub_b64, "auth": auth_b64}}},
            headers=headers,
        )
        assert bad_sub.status_code == 400

        sub = {
            "endpoint": "https://fcm.googleapis.com/fcm/send/abc",
            "keys": {"p256dh": ua_pub_b64, "auth": auth_b64},
        }
        sub_res = client.post("/api/push/subscribe", json={"subscription": sub}, headers=headers)
        assert sub_res.status_code == 200
        assert len(app.state.db.list_push_subscriptions()) == 1

        # 3. Triggering approval sync dispatches RFC 8291 encrypted push
        apr_res = client.get("/api/approvals", headers=headers)
        assert apr_res.status_code == 200
        assert len(http_calls) == 1
        call = http_calls[0]
        assert call["url"] == sub["endpoint"]
        assert call["headers"]["Content-Encoding"] == "aes128gcm"
        assert call["headers"]["Authorization"].startswith("vapid t=")
        # Validate aes128gcm header: 16B salt + 4B rs + 1B idlen(65) + 65B pub + ciphertext
        rs, idlen = struct.unpack(">IB", call["content"][16:21])
        assert rs == 4096
        assert idlen == 65
        assert len(call["content"]) > 86

        # 4. 410 Gone prunes stale subscription automatically
        next_status["code"] = 410
        test_push = client.post("/api/push/test", headers=headers)
        assert test_push.status_code == 200
        assert test_push.json()["status"] == "gone"
        assert app.state.db.list_push_subscriptions() == []
