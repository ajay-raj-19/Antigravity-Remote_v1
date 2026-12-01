import json
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from app.integration.base import AntigravityAdapter
from app.main import create_app
from app.push import VapidPushManager
from app.secrets_store import protect_secret, unprotect_secret
from app.security import b64url_encode
from app import tunnel


class Phase8MockAdapter(AntigravityAdapter):
    async def health_check(self) -> dict[str, Any]:
        return {"ide_connected": True, "can_submit_prompt": True, "bridge_mode": "mock", "note": "ok"}

    async def list_sessions(self, limit: int = 30) -> list[dict[str, Any]]:
        return []

    async def get_session_detail(self, session_id: str) -> dict[str, Any] | None:
        return None

    async def submit_prompt(self, session_id: str, text: str) -> dict[str, Any]:
        return {"accepted": True}

    async def detect_pending_approvals(self) -> list[dict[str, Any]]:
        return []

    async def resolve_approval(
        self,
        session_id: str,
        approval_id: str,
        decision: str,
        fingerprint: str | None = None,
    ) -> dict[str, Any]:
        return {"applied": True, "status": "approved"}


def _pair(client: TestClient) -> tuple[str, str]:
    priv = ec.generate_private_key(ec.SECP256R1())
    pub_b64 = b64url_encode(
        priv.public_key().public_bytes(
            serialization.Encoding.DER,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
    )
    chal = client.post("/api/pair/challenge").json()
    creds = client.post(
        "/api/pair/complete",
        json={
            "challenge_id": chal["challenge_id"],
            "pairing_secret": chal["pairing_secret"],
            "device_name": "Phone",
            "public_key": pub_b64,
        },
    ).json()
    return creds["device_id"], creds["device_token"]


def test_phase8_security_headers_dpapi_rate_limit_tunnel_and_heartbeat(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("AG_REMOTE_DISABLE_MDNS", "1")
    monkeypatch.setenv("AG_REMOTE_DISABLE_WATCHER", "1")
    monkeypatch.setenv("AG_REMOTE_DISABLE_TUNNEL_PROBE", "1")
    monkeypatch.setenv("AG_REMOTE_PUBLIC_URL", "https://antigravity-test.example.ts.net")

    # 1. Secret protection roundtrip + encrypted VAPID file storage
    protected = protect_secret("super-secret-vapid-pem")
    assert unprotect_secret(protected) == "super-secret-vapid-pem"

    vapid_path = tmp_path / "vapid_keys.json"
    push_mgr = VapidPushManager(key_path=vapid_path)
    saved_vapid = json.loads(vapid_path.read_text(encoding="utf-8"))
    assert "private_pem_protected" in saved_vapid
    assert "private_pem" not in saved_vapid
    # Reloading recovers the exact same public key
    assert VapidPushManager(key_path=vapid_path).public_key_b64 == push_mgr.public_key_b64

    app = create_app(
        db_path=tmp_path / "companion.db",
        adapter=Phase8MockAdapter(),
        push_manager=push_mgr,
        rate_limit_max=2,
    )

    with TestClient(app) as client:
        dev_id, dev_tok = _pair(client)
        headers = {"X-Device-Id": dev_id, "X-Device-Token": dev_tok}

        # 2. Security headers & remote tunnel discovery
        disc = client.get("/api/discovery")
        assert disc.status_code == 200
        assert disc.headers["x-content-type-options"] == "nosniff"
        assert disc.headers["x-frame-options"] == "DENY"
        assert disc.headers["referrer-policy"] == "no-referrer"
        assert "no-store" in disc.headers["cache-control"]
        body = disc.json()
        assert body["remote_available"] is True
        assert body["tunnel_mode"] == "tailscale"
        assert body["remote_url"] == "https://antigravity-test.example.ts.net"
        assert body["recommended_url"] == "https://antigravity-test.example.ts.net"

        # 3. Rate limiting on REST mutations (limit=2)
        assert client.post("/api/sessions/s1/cancel", headers=headers).status_code == 200
        assert client.post("/api/sessions/s1/cancel", headers=headers).status_code == 200
        blocked = client.post("/api/sessions/s1/cancel", headers=headers)
        assert blocked.status_code == 429

        # 4. WebSocket first-frame auth + 20s heartbeat ping -> pong + bool seq rejected
        with client.websocket_connect("/ws") as ws:
            ws.send_json({"type": "auth", "device_id": dev_id, "token": dev_tok})
            welcome = ws.receive_json()
            assert welcome["type"] == "connection_status"
            ws.send_json({"type": "ping"})
            pong = ws.receive_json()
            assert pong["type"] == "pong"
            ws.send_json(
                {
                    "type": "connection_status",
                    "seq": True,
                    "timestamp": "2026-12-01T00:00:00Z",
                    "device_id": dev_id,
                    "payload": {},
                    "sig": "x",
                }
            )
            bad_seq = ws.receive_json()
            assert bad_seq["payload"]["error"] == "malformed_envelope"

        # 5. Proxy headers on localhost-only management routes must be rejected (SEC-01)
        assert client.get("/pair", headers={"X-Forwarded-For": "100.64.0.99"}).status_code == 403
        assert client.post("/api/pair/challenge", headers={"Tailscale-User-Login": "user@example.com"}).status_code == 403

        # 6. Non-P256 EC curve rejected (SEC-08)
        p384 = ec.generate_private_key(ec.SECP384R1())
        p384_b64 = b64url_encode(
            p384.public_key().public_bytes(
                serialization.Encoding.DER,
                serialization.PublicFormat.SubjectPublicKeyInfo,
            )
        )
        ch = client.post("/api/pair/challenge").json()
        bad_curve = client.post(
            "/api/pair/complete",
            json={
                "challenge_id": ch["challenge_id"],
                "pairing_secret": ch["pairing_secret"],
                "device_name": "<script>alert(1)</script>",
                "public_key": p384_b64,
            },
        )
        assert bad_curve.status_code == 400

        # 7. Stored XSS escaping in /pair (SEC-02)
        p256 = ec.generate_private_key(ec.SECP256R1())
        p256_b64 = b64url_encode(
            p256.public_key().public_bytes(
                serialization.Encoding.DER,
                serialization.PublicFormat.SubjectPublicKeyInfo,
            )
        )
        paired_xss = client.post(
            "/api/pair/complete",
            json={
                "challenge_id": ch["challenge_id"],
                "pairing_secret": ch["pairing_secret"],
                "device_name": "<script>alert(1)</script>",
                "public_key": p256_b64,
            },
        )
        assert paired_xss.status_code == 200
        pair_html = client.get("/pair")
        assert pair_html.status_code == 200
        assert "<script>alert(1)</script>" not in pair_html.text
        assert "&lt;script&gt;alert(1)&lt;/script&gt;" in pair_html.text
        assert "content-security-policy" in pair_html.headers


def test_tailscale_serve_and_direct_detection(monkeypatch) -> None:
    monkeypatch.delenv("AG_REMOTE_PUBLIC_URL", raising=False)
    monkeypatch.delenv("AG_REMOTE_DISABLE_TUNNEL_PROBE", raising=False)
    monkeypatch.setattr(tunnel, "_find_tailscale_bin", lambda: "tailscale")

    class _FakeProc:
        def __init__(self, stdout: str, returncode: int = 0) -> None:
            self.stdout = stdout
            self.returncode = returncode

    # 1. With Tailscale Serve proxying 127.0.0.1:8765 -> port 443 HTTPS URL (no :8765)
    def _fake_run_serve(cmd, **_kwargs):
        if cmd[:2] == ["tailscale", "status"]:
            return _FakeProc(
                json.dumps(
                    {
                        "Self": {
                            "Online": True,
                            "DNSName": "my-pc.tailnet.ts.net.",
                            "TailscaleIPs": ["100.64.0.12", "fd7a::12"],
                        }
                    }
                )
            )
        if cmd[:3] == ["tailscale", "serve", "status"]:
            return _FakeProc(
                json.dumps(
                    {
                        "Web": {
                            "my-pc.tailnet.ts.net:443": {
                                "Handlers": {"/": {"Proxy": "https+insecure://127.0.0.1:8765"}}
                            }
                        }
                    }
                )
            )
        return _FakeProc("", 1)

    monkeypatch.setattr(tunnel.subprocess, "run", _fake_run_serve)
    serve_status = tunnel.get_remote_status(8765, "https")
    assert serve_status["remote_available"] is True
    assert serve_status["tunnel_mode"] == "tailscale"
    assert serve_status["serve_active"] is True
    assert serve_status["remote_url"] == "https://my-pc.tailnet.ts.net"
    assert serve_status["ws_remote_url"] == "wss://my-pc.tailnet.ts.net"

    # 2. Without Tailscale Serve -> direct Tailscale IPv4 on companion port
    def _fake_run_direct(cmd, **_kwargs):
        if cmd[:2] == ["tailscale", "status"]:
            return _FakeProc(
                json.dumps(
                    {
                        "Self": {
                            "Online": True,
                            "DNSName": "my-pc.tailnet.ts.net.",
                            "TailscaleIPs": ["100.64.0.12"],
                        }
                    }
                )
            )
        return _FakeProc("{}", 0)

    monkeypatch.setattr(tunnel.subprocess, "run", _fake_run_direct)
    direct_status = tunnel.get_remote_status(8765, "https")
    assert direct_status["remote_available"] is True
    assert direct_status["tunnel_mode"] == "tailscale"
    assert direct_status["serve_active"] is False
    assert direct_status["remote_url"] == "https://100.64.0.12:8765"
    assert direct_status["ws_remote_url"] == "wss://100.64.0.12:8765"
