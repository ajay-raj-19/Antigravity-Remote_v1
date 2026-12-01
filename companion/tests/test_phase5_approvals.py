from datetime import datetime, timezone
import os
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from app.integration.base import AntigravityAdapter
from app.main import create_app
from app.security import b64url_encode, build_signing_string, past_iso


class MockApprovalAdapter(AntigravityAdapter):
    def __init__(self) -> None:
        self.pending: list[dict[str, Any]] = [
            {
                "fingerprint": "fp_cmd_001",
                "session_id": "sess-1",
                "action_type": "run_command",
                "title": "Run npm test in workspace",
                "context": {
                    "full_text": "Run command: npm test -- --runInBand\nCWD: C:\\workspace\\mobile",
                    "approve_label": "Run",
                    "reject_label": "Reject",
                },
            }
        ]
        self.resolve_calls: list[tuple[str, str, str]] = []

    async def health_check(self) -> dict[str, Any]:
        return {
            "adapter": "mock",
            "ide_connected": True,
            "can_submit_prompt": True,
            "bridge_mode": "mock",
            "is_live_verified": True,
        }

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
        self.resolve_calls.append((session_id, approval_id, decision))
        self.pending = [p for p in self.pending if p["fingerprint"] != fingerprint]
        return {
            "applied": True,
            "status": "approved" if decision == "approve" else "rejected",
            "button_clicked": "Run" if decision == "approve" else "Reject",
        }


def _pair_device(client: TestClient) -> tuple[ec.EllipticCurvePrivateKey, str, str]:
    priv = ec.generate_private_key(ec.SECP256R1())
    spki = priv.public_key().public_bytes(
        serialization.Encoding.DER,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    ch = client.post("/api/pair/challenge").json()
    res = client.post(
        "/api/pair/complete",
        json={
            "challenge_id": ch["challenge_id"],
            "pairing_secret": ch["pairing_secret"],
            "device_name": "Pixel Phase5",
            "public_key": b64url_encode(spki),
        },
    )
    creds = res.json()
    return priv, creds["device_id"], creds["device_token"]


def _sign_envelope(
    priv: ec.EllipticCurvePrivateKey,
    msg_type: str,
    seq: int,
    dev_id: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    ts = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    data = build_signing_string(msg_type, seq, ts, dev_id, payload)
    sig = b64url_encode(priv.sign(data, ec.ECDSA(hashes.SHA256())))
    return {
        "type": msg_type,
        "seq": seq,
        "timestamp": ts,
        "device_id": dev_id,
        "payload": payload,
        "sig": sig,
    }


def test_phase5_approval_roundtrip_and_stale_handling(tmp_path: Path) -> None:
    os.environ["AG_REMOTE_DISABLE_MDNS"] = "1"
    os.environ["AG_REMOTE_DISABLE_WATCHER"] = "1"

    adapter = MockApprovalAdapter()
    app = create_app(db_path=tmp_path / "companion.db", adapter=adapter)

    with TestClient(app) as client:
        priv, dev_id, token = _pair_device(client)
        headers = {"X-Device-Id": dev_id, "X-Device-Token": token}

        # 1. Detect pending approval with full untruncated context
        ap_res = client.get("/api/approvals", headers=headers)
        assert ap_res.status_code == 200
        approvals = ap_res.json()["approvals"]
        assert len(approvals) == 1
        apr = approvals[0]
        assert apr["status"] == "pending"
        assert "npm test -- --runInBand" in apr["context"]["full_text"]

        # 2. Connect WS and approve it
        with client.websocket_connect("/ws") as ws:
            ws.send_json({"type": "auth", "device_id": dev_id, "token": token})
            _hello = ws.receive_json()

            ws.send_json(
                _sign_envelope(
                    priv,
                    "approval_response",
                    1,
                    dev_id,
                    {
                        "approval_id": apr["approval_id"],
                        "session_id": "sess-1",
                        "decision": "approve",
                    },
                )
            )
            resolved = ws.receive_json()
            assert resolved["type"] == "approval_request"
            assert resolved["payload"]["status"] == "approved"
            assert resolved["payload"]["applied"] is True
            assert len(adapter.resolve_calls) == 1

            # 3. Duplicate/stale decision must be rejected without calling adapter again
            ws.send_json(
                _sign_envelope(
                    priv,
                    "approval_response",
                    2,
                    dev_id,
                    {
                        "approval_id": apr["approval_id"],
                        "session_id": "sess-1",
                        "decision": "reject",
                    },
                )
            )
            stale = ws.receive_json()
            assert stale["payload"]["stale_decision"] is True
            assert stale["payload"]["status"] == "approved"
            assert len(adapter.resolve_calls) == 1


def test_phase5_resolved_elsewhere_expired_and_replay(tmp_path: Path) -> None:
    os.environ["AG_REMOTE_DISABLE_MDNS"] = "1"
    os.environ["AG_REMOTE_DISABLE_WATCHER"] = "1"

    adapter = MockApprovalAdapter()
    app = create_app(db_path=tmp_path / "companion.db", adapter=adapter)

    with TestClient(app) as client:
        priv, dev_id, token = _pair_device(client)
        headers = {"X-Device-Id": dev_id, "X-Device-Token": token}

        # Sync initial approval (event seq=1)
        apr1 = client.get("/api/approvals", headers=headers).json()["approvals"][0]

        # Simulate approval resolved on laptop directly (disappears from DOM)
        adapter.pending = []
        after_laptop = client.get("/api/approvals", headers=headers).json()["approvals"][0]
        assert after_laptop["status"] == "resolved_elsewhere"

        # Reconnect with since_seq=0? No, since_seq=1 replays event #2 (resolved_elsewhere)
        with client.websocket_connect("/ws") as ws:
            ws.send_json({"type": "auth", "device_id": dev_id, "token": token, "since_seq": 1})
            _hello = ws.receive_json()
            replayed = ws.receive_json()
            assert replayed["type"] == "approval_request"
            assert replayed["payload"]["status"] == "resolved_elsewhere"

        # Test expired approval cannot be approved
        expired_apr = app.state.db.create_approval(
            approval_id="apr_expired_1",
            fingerprint="fp_exp",
            session_id="sess-1",
            action_type="run_command",
            title="Expired cmd",
            context={"full_text": "echo old"},
            expires_at=past_iso(1),
        )
        with client.websocket_connect("/ws") as ws:
            ws.send_json({"type": "auth", "device_id": dev_id, "token": token})
            _hello = ws.receive_json()
            ws.send_json(
                _sign_envelope(
                    priv,
                    "approval_response",
                    1,
                    dev_id,
                    {
                        "approval_id": expired_apr["approval_id"],
                        "session_id": "sess-1",
                        "decision": "approve",
                    },
                )
            )
            resp = ws.receive_json()
            assert resp["payload"]["status"] == "expired"
            assert resp["payload"]["stale_decision"] is True
            assert len(adapter.resolve_calls) == 0
