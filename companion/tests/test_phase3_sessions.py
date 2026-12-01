from datetime import datetime, timezone
import os
from pathlib import Path
import sqlite3

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from app.integration.antigravity_adapter import AntigravityIdeAdapter
from app.main import create_app
from app.security import b64url_encode, build_signing_string


def _create_fake_antigravity_db(base_dir: Path) -> None:
    db_path = base_dir / "conversation_summaries.db"
    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        CREATE TABLE conversation_summaries (
            conversation_id TEXT PRIMARY KEY,
            title TEXT,
            preview TEXT,
            step_count INTEGER,
            last_modified_time TEXT,
            workspace_uris TEXT,
            status TEXT,
            source TEXT,
            project_id TEXT,
            agent_name TEXT,
            parent_conversation_id TEXT,
            not_fully_idle INTEGER,
            killed INTEGER
        );
        CREATE TABLE conversations_fts (
            conversation_id TEXT,
            chunk_index INTEGER,
            user_body TEXT,
            agent_body TEXT
        );
        INSERT INTO conversation_summaries VALUES (
            'sess-abc-123',
            'Phase 3 Test Session',
            'hello agent',
            12,
            '2026-11-27 09:00:00+00:00',
            '["file:///d%3A/VS%20Code/Projects/Antigravity%20Remote"]',
            'CASCADE_RUN_STATUS_IDLE',
            '',
            'proj-1',
            '',
            '',
            0,
            0
        );
        INSERT INTO conversations_fts VALUES (
            'sess-abc-123',
            0,
            'Build Phase 3',
            'Sure, implementing Phase 3 now.'
        );
        """
    )
    conn.close()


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
            "device_name": "Pixel Phase3",
            "public_key": b64url_encode(spki),
        },
    )
    creds = res.json()
    return priv, creds["device_id"], creds["device_token"]


def test_phase3_sessions_and_prompt_submit(tmp_path: Path) -> None:
    os.environ["AG_REMOTE_DISABLE_MDNS"] = "1"
    os.environ["AG_REMOTE_DISABLE_WATCHER"] = "1"

    ag_dir = tmp_path / "antigravity"
    ag_dir.mkdir()
    _create_fake_antigravity_db(ag_dir)

    adapter = AntigravityIdeAdapter(antigravity_dir=ag_dir, cdp_port=59999)
    app = create_app(db_path=tmp_path / "companion.db", adapter=adapter)

    with TestClient(app) as client:
        # Unauthenticated request must fail
        assert client.get("/api/sessions").status_code == 401

        priv, dev_id, token = _pair_device(client)
        headers = {"X-Device-Id": dev_id, "X-Device-Token": token}

        # List sessions from read-only store
        s_res = client.get("/api/sessions", headers=headers)
        assert s_res.status_code == 200
        sessions = s_res.json()["sessions"]
        assert len(sessions) == 1
        assert sessions[0]["session_id"] == "sess-abc-123"
        assert sessions[0]["status"] == "idle"
        assert "Antigravity Remote" in sessions[0]["workspace"]

        # Session detail includes messages
        d_res = client.get("/api/sessions/sess-abc-123", headers=headers)
        assert d_res.status_code == 200
        msgs = d_res.json()["session"]["messages"]
        assert len(msgs) == 2
        assert msgs[0]["role"] == "user"
        assert msgs[1]["role"] == "agent"

        # Signed prompt_submit over WebSocket reaches adapter & returns prompt_ack
        with client.websocket_connect("/ws") as ws:
            ws.send_json({"type": "auth", "device_id": dev_id, "token": token})
            _hello = ws.receive_json()
            ts = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
            payload = {
                "client_msg_id": "msg_1",
                "session_id": "sess-abc-123",
                "text": "/compact summarize",
            }
            data = build_signing_string("prompt_submit", 1, ts, dev_id, payload)
            sig = b64url_encode(priv.sign(data, ec.ECDSA(hashes.SHA256())))
            ws.send_json(
                {
                    "type": "prompt_submit",
                    "seq": 1,
                    "timestamp": ts,
                    "device_id": dev_id,
                    "payload": payload,
                    "sig": sig,
                }
            )
            ack = ws.receive_json()
            assert ack["type"] == "session_update"
            assert ack["payload"]["prompt_ack"]["client_msg_id"] == "msg_1"
            assert ack["payload"]["prompt_ack"]["text"] == "/compact summarize"
            assert ack["payload"]["prompt_ack"]["accepted"] is False
            assert "59999" in ack["payload"]["prompt_ack"]["reason"]
