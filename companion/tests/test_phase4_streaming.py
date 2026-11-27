import base64
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from app.integration.base import AntigravityAdapter
from app.main import create_app
from app.security import b64url_encode


class StreamingMockAdapter(AntigravityAdapter):
    def __init__(self) -> None:
        self.cancelled_sessions: list[str] = []
        self.live_state: dict[str, Any] = {
            "activity_state": "tool_running",
            "activity_label": "Running pytest…",
            "messages": [
                {"id": "dom_u_0", "role": "user", "content": "Run tests"},
                {"id": "dom_a_0", "role": "agent", "content": "Running tests now…"},
            ],
        }

    async def health_check(self) -> dict[str, Any]:
        return {
            "ide_connected": True,
            "can_submit_prompt": True,
            "bridge_mode": "cdp_mock",
            "note": "Mock streaming adapter",
        }

    async def list_sessions(self, limit: int = 30) -> list[dict[str, Any]]:
        return [
            {
                "session_id": "sess-stream",
                "title": "Streaming Test",
                "preview": "Run tests",
                "workspace": "D:/Project",
                "status": "running",
                "step_count": 3,
                "last_modified_time": "2026-11-27T18:00:00Z",
            }
        ]

    async def get_session_detail(self, session_id: str) -> dict[str, Any] | None:
        return {
            "session_id": session_id,
            "title": "Streaming Test",
            "preview": "Run tests",
            "workspace": "D:/Project",
            "status": "running",
            "step_count": 3,
            "last_modified_time": "2026-11-27T18:00:00Z",
            "messages": self.live_state["messages"],
            "activity_state": self.live_state["activity_state"],
            "activity_label": self.live_state["activity_label"],
        }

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

    async def get_live_state(self, session_id: str) -> dict[str, Any]:
        return self.live_state

    async def cancel_session(self, session_id: str) -> dict[str, Any]:
        self.cancelled_sessions.append(session_id)
        return {"ok": True}


def _pair_device(client: TestClient) -> tuple[str, str]:
    priv = ec.generate_private_key(ec.SECP256R1())
    pub_b64 = b64url_encode(
        priv.public_key().public_bytes(
            serialization.Encoding.DER,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
    )
    chal = client.post("/api/pair/challenge").json()
    res = client.post(
        "/api/pair/complete",
        json={
            "challenge_id": chal["challenge_id"],
            "pairing_secret": chal["pairing_secret"],
            "device_name": "Phone",
            "public_key": pub_b64,
        },
    ).json()
    return res["device_id"], res["device_token"]


def test_phase4_live_state_cancel_and_replay(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("AG_REMOTE_DISABLE_MDNS", "1")
    monkeypatch.setenv("AG_REMOTE_DISABLE_WATCHER", "1")
    adapter = StreamingMockAdapter()
    app = create_app(db_path=tmp_path / "companion.db", adapter=adapter)

    with TestClient(app) as client:
        dev_id, dev_tok = _pair_device(client)
        headers = {"X-Device-Id": dev_id, "X-Device-Token": dev_tok}

        # Session detail returns live activity state and ordered messages
        detail = client.get("/api/sessions/sess-stream", headers=headers)
        assert detail.status_code == 200
        sess = detail.json()["session"]
        assert sess["activity_state"] == "tool_running"
        assert sess["activity_label"] == "Running pytest…"
        assert len(sess["messages"]) == 2

        # Cancel endpoint delegates to adapter and succeeds
        cancel = client.post("/api/sessions/sess-stream/cancel", headers=headers)
        assert cancel.status_code == 200
        assert cancel.json()["ok"] is True
        assert adapter.cancelled_sessions == ["sess-stream"]

        # Events logged to event_log replay cleanly via since_seq
        base_seq = app.state.db.append_event(
            "session_update",
            {"session_id": "sess-stream", "activity_state": "thinking", "activity_label": "Thinking…"},
            session_id="sess-stream",
        )
        app.state.db.append_event(
            "session_update",
            {
                "session_id": "sess-stream",
                "activity_state": "idle",
                "activity_label": "",
                "messages": sess["messages"] + [{"id": "dom_a_1", "role": "agent", "content": "Done"}],
            },
            session_id="sess-stream",
        )
        with client.websocket_connect(f"/ws?device_id={dev_id}&token={dev_tok}&since_seq={base_seq}") as ws:
            welcome = ws.receive_json()
            assert welcome["type"] == "connection_status"
            replayed = ws.receive_json()
            assert replayed["type"] == "session_update"
            assert replayed["payload"]["activity_state"] == "idle"
            assert len(replayed["payload"]["messages"]) == 3
