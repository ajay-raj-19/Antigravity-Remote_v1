from datetime import datetime, timezone
import os
from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
import pytest

from app.main import create_app
from app.security import b64url_encode, build_signing_string


def _gen_p256_pair() -> tuple[ec.EllipticCurvePrivateKey, str]:
    priv = ec.generate_private_key(ec.SECP256R1())
    spki = priv.public_key().public_bytes(
        serialization.Encoding.DER,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    return priv, b64url_encode(spki)


def _sign_msg(
    priv: ec.EllipticCurvePrivateKey,
    msg_type: str,
    seq: int,
    timestamp: str,
    device_id: str,
    payload: dict,
) -> str:
    data = build_signing_string(msg_type, seq, timestamp, device_id, payload)
    der_sig = priv.sign(data, ec.ECDSA(hashes.SHA256()))
    return b64url_encode(der_sig)


def test_health_and_discovery(tmp_path: Path) -> None:
    os.environ["AG_REMOTE_DISABLE_MDNS"] = "1"
    app = create_app(db_path=tmp_path / "test.db")
    with TestClient(app) as client:
        res = client.get("/health")
        assert res.status_code == 200
        assert res.json()["phase"] >= 2

        disc = client.get("/api/discovery")
        assert disc.status_code == 200
        assert disc.json()["port"] == 8765


def test_qr_pairing_signed_ws_replay_and_revocation(tmp_path: Path) -> None:
    os.environ["AG_REMOTE_DISABLE_MDNS"] = "1"
    app = create_app(db_path=tmp_path / "test.db")
    priv, pub_b64 = _gen_p256_pair()

    with TestClient(app) as client:
        # 1. Create pairing challenge
        ch_res = client.post("/api/pair/challenge")
        assert ch_res.status_code == 200
        ch = ch_res.json()

        # 2. Complete pairing
        pair_res = client.post(
            "/api/pair/complete",
            json={
                "challenge_id": ch["challenge_id"],
                "pairing_secret": ch["pairing_secret"],
                "device_name": "Pixel Test",
                "public_key": pub_b64,
            },
        )
        assert pair_res.status_code == 200
        creds = pair_res.json()
        device_id = creds["device_id"]
        token = creds["device_token"]

        # 3. Single-use challenge must reject reuse
        reuse_res = client.post(
            "/api/pair/complete",
            json={
                "challenge_id": ch["challenge_id"],
                "pairing_secret": ch["pairing_secret"],
                "device_name": "Pixel Clone",
                "public_key": pub_b64,
            },
        )
        assert reuse_res.status_code == 401

        # 4. Unauthenticated WebSocket rejected (first-frame auth)
        with pytest.raises(Exception):
            with client.websocket_connect("/ws") as ws:
                ws.send_json({"type": "auth", "device_id": "bad", "token": "bad"})
                ws.receive_json()

        # 5. Authenticated WebSocket + signed message + replay + tamper checks
        with client.websocket_connect("/ws") as ws:
            ws.send_json({"type": "auth", "device_id": device_id, "token": token})
            hello = ws.receive_json()
            assert hello["type"] == "connection_status"
            assert hello["payload"]["authenticated_device_id"] == device_id

            ts = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
            payload = {"ping": True}
            sig1 = _sign_msg(priv, "connection_status", 1, ts, device_id, payload)
            ws.send_json(
                {
                    "type": "connection_status",
                    "seq": 1,
                    "timestamp": ts,
                    "device_id": device_id,
                    "payload": payload,
                    "sig": sig1,
                }
            )
            ack1 = ws.receive_json()
            assert ack1["payload"]["verified"] is True
            assert ack1["payload"]["ack_seq"] == 1

            # Replay seq=1 must be rejected
            ws.send_json(
                {
                    "type": "connection_status",
                    "seq": 1,
                    "timestamp": ts,
                    "device_id": device_id,
                    "payload": payload,
                    "sig": sig1,
                }
            )
            replay_ack = ws.receive_json()
            assert replay_ack["payload"]["error"] == "replay_rejected"

            # Tampered payload with seq=2 signature must fail signature check
            sig2 = _sign_msg(priv, "connection_status", 2, ts, device_id, payload)
            ws.send_json(
                {
                    "type": "connection_status",
                    "seq": 2,
                    "timestamp": ts,
                    "device_id": device_id,
                    "payload": {"ping": False},
                    "sig": sig2,
                }
            )
            tamper_ack = ws.receive_json()
            assert tamper_ack["payload"]["error"] == "invalid_signature"

        # 6. Revoke device and confirm future WS connects fail
        rev_res = client.post(f"/api/devices/{device_id}/revoke")
        assert rev_res.status_code == 200
        assert rev_res.json()["revoked"] is True

        with pytest.raises(Exception):
            with client.websocket_connect("/ws") as ws:
                ws.send_json({"type": "auth", "device_id": device_id, "token": token})
                ws.receive_json()


def test_short_code_pairing_and_rate_limit(tmp_path: Path) -> None:
    os.environ["AG_REMOTE_DISABLE_MDNS"] = "1"
    app = create_app(db_path=tmp_path / "test.db")
    _priv, pub_b64 = _gen_p256_pair()

    with TestClient(app) as client:
        ch = client.post("/api/pair/challenge").json()
        # 5 bad attempts -> 6th should return 429
        for _ in range(5):
            bad = client.post(
                "/api/pair/complete",
                json={
                    "short_code": "WRONG1",
                    "device_name": "Bad Phone",
                    "public_key": pub_b64,
                },
            )
            assert bad.status_code == 401

        locked = client.post(
            "/api/pair/complete",
            json={
                "short_code": ch["short_code"],
                "device_name": "Legit Phone",
                "public_key": pub_b64,
            },
        )
        assert locked.status_code == 429
