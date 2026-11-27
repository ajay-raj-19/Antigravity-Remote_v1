from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from app.integration.antigravity_adapter import AntigravityIdeAdapter
from app.main import create_app
from app.security import b64url_encode


def test_phase6_commands_and_skills_discovery(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("AG_REMOTE_DISABLE_MDNS", "1")
    monkeypatch.setenv("AG_REMOTE_DISABLE_WATCHER", "1")

    skills_root = tmp_path / "skills"
    (skills_root / "alpha-debug").mkdir(parents=True)
    (skills_root / "alpha-debug" / "SKILL.md").write_text(
        '---\nname: alpha-debug\ndescription: "Systematic debugging helper."\n---\n# Alpha\n',
        encoding="utf-8",
    )
    (skills_root / "beta-plan").mkdir(parents=True)
    (skills_root / "beta-plan" / "SKILL.md").write_text(
        "---\nname: beta-plan\ndescription: Step-by-step planner\n---\n# Beta\n",
        encoding="utf-8",
    )
    # Folder without SKILL.md should be ignored
    (skills_root / "empty-folder").mkdir(parents=True)

    adapter = AntigravityIdeAdapter(antigravity_dir=tmp_path, skills_dir=skills_root)
    app = create_app(db_path=tmp_path / "companion.db", adapter=adapter)

    with TestClient(app) as client:
        # Unauthenticated must fail
        unauthed = client.get("/api/commands")
        assert unauthed.status_code == 401

        priv = ec.generate_private_key(ec.SECP256R1())
        pub_b64 = b64url_encode(
            priv.public_key().public_bytes(
                serialization.Encoding.DER,
                serialization.PublicFormat.SubjectPublicKeyInfo,
            )
        )
        chal = client.post("/api/pair/challenge").json()
        pair = client.post(
            "/api/pair/complete",
            json={
                "challenge_id": chal["challenge_id"],
                "pairing_secret": chal["pairing_secret"],
                "device_name": "Phone",
                "public_key": pub_b64,
            },
        ).json()
        headers = {"X-Device-Id": pair["device_id"], "X-Device-Token": pair["device_token"]}

        res = client.get("/api/commands", headers=headers)
        assert res.status_code == 200
        body = res.json()
        cmd_names = [c["name"] for c in body["commands"]]
        assert "/plan" in cmd_names
        assert "/goal" in cmd_names

        skills: list[dict[str, Any]] = body["skills"]
        assert [s["name"] for s in skills] == ["alpha-debug", "beta-plan"]
        assert skills[0]["description"] == "Systematic debugging helper."
        assert skills[0]["command"] == "/skill alpha-debug"
        assert skills[1]["description"] == "Step-by-step planner"
