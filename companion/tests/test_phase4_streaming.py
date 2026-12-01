import base64
import json
from pathlib import Path
import shutil
import subprocess
from typing import Any

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from app.integration.antigravity_adapter import AntigravityIdeAdapter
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
        with client.websocket_connect("/ws") as ws:
            ws.send_json({"type": "auth", "device_id": dev_id, "token": dev_tok, "since_seq": base_seq})
            welcome = ws.receive_json()
            assert welcome["type"] == "connection_status"
            replayed = ws.receive_json()
            assert replayed["type"] == "session_update"
            assert replayed["payload"]["activity_state"] == "idle"
            assert len(replayed["payload"]["messages"]) == 3


def test_adapter_session_target_selection_and_main_pane_scoping(tmp_path: Path) -> None:
    adapter = AntigravityIdeAdapter(antigravity_dir=tmp_path, cdp_port=59999)
    targets = [
        {
            "type": "iframe",
            "url": "http://127.0.0.1:50000/c/sess-1?extensionView=true&settings-standalone=true",
            "webSocketDebuggerUrl": "ws://127.0.0.1:59999/devtools/page/settings",
        },
        {
            "type": "iframe",
            "url": "http://127.0.0.1:50000/c/sess-2?extensionView=true&hostVariant=antigravity-ide",
            "webSocketDebuggerUrl": "ws://127.0.0.1:59999/devtools/page/sess2",
        },
        {
            "type": "iframe",
            "url": "http://127.0.0.1:50000/c/sess-1?extensionView=true&hostVariant=antigravity-ide",
            "webSocketDebuggerUrl": "ws://127.0.0.1:59999/devtools/page/sess1",
        },
    ]

    picked_s1 = adapter._pick_session_target(targets, "sess-1", fallback_to_any=False)
    assert picked_s1 is not None
    assert picked_s1["webSocketDebuggerUrl"].endswith("/sess1")

    # Without fallback, unknown session must not pull transcript from another open window
    assert adapter._pick_session_target(targets, "sess-unknown", fallback_to_any=False) is None

    # With fallback (submit/cancel), falls back to non-settings agent target
    picked_fb = adapter._pick_session_target(targets, "sess-unknown", fallback_to_any=True)
    assert picked_fb is not None
    assert "settings" not in picked_fb["webSocketDebuggerUrl"]

    # Main-pane scoping helper avoids Side Question split-pane collapse and single-turn failure
    assert "Conversation Log" in adapter._MAIN_PANE_HELPER_JS
    assert "side question conversation log" in adapter._MAIN_PANE_HELPER_JS
    assert "bubbles.length === 1" in adapter._MAIN_PANE_HELPER_JS

    # Sanity-check DOM extractor logic with a real Node/DOM smoke check if node is present
    node = shutil.which("node")
    if node:
        # Simulate Main Conversation Log + Side Question Conversation Log side-by-side
        node_script = (
            adapter._MAIN_PANE_HELPER_JS
            + r"""
const makeEl = (cls, text = '', children = [], props = {}) => {
  const el = {
    className: cls,
    classList: { contains: (c) => cls.split(/\s+/).includes(c) },
    innerText: text,
    textContent: text,
    children,
    parentElement: null,
    tagName: props.tagName || 'DIV',
    contains(other) {
      if (other === this) return true;
      return this.children.some((c) => c.contains(other));
    },
    querySelectorAll(sel) {
      const out = [];
      const sels = sel.split(',').map((s) => s.trim());
      const walk = (n) => {
        for (const ch of n.children) {
          const matched = sels.some((s) => {
            if (s === '.sr-only') return ch.classList.contains('sr-only');
            if (s === '.agy-user-bubble') return ch.classList.contains('agy-user-bubble');
            if (s === '.px-2.py-1') return ch.classList.contains('px-2') && ch.classList.contains('py-1');
            if (s === '.prose') return ch.classList.contains('prose');
            return false;
          });
          if (matched) out.push(ch);
          walk(ch);
        }
      };
      walk(this);
      return out;
    },
    querySelector(sel) { return this.querySelectorAll(sel)[0] || null; },
    closest() { return null; },
  };
  for (const ch of children) ch.parentElement = el;
  return el;
};

// Build split-pane DOM: Main (2 turns incl. 'ok') + Side Question (1 turn)
const mU1 = makeEl('agy-user-bubble', 'hi');
const mA1 = makeEl('px-2 py-1', 'hello');
const mTurn1 = makeEl('flex items-start', '', [mU1, mA1]);
const mU2 = makeEl('agy-user-bubble', 'Test from phone just reply ok');
const mA2 = makeEl('px-2 py-1', 'ok');
const mTurn2 = makeEl('flex items-start', '', [mU2, mA2]);
const mainSr = makeEl('sr-only', 'Conversation Log');
const mainTurns = makeEl('relative flex flex-col gap-y-3', '', [mainSr, mTurn1, mTurn2]);
const mainPane = makeEl('flex', '', [mainTurns]);

const sU1 = makeEl('agy-user-bubble', 'side prompt');
const sA1 = makeEl('px-2 py-1', 'side reply');
const sTurn1 = makeEl('flex items-start', '', [sU1, sA1]);
const sideSr = makeEl('sr-only', 'Side Question Conversation Log');
const sideTurns = makeEl('relative flex flex-col gap-y-3', '', [sideSr, sTurn1]);
const sidePane = makeEl('', '', [sideTurns]);

globalThis.document = makeEl('split-root', '', [mainPane, sidePane]);
const resSplit = _findMainPane();
const extractedSplit = [];
for (const turn of resSplit.turnRoot.children) {
  if (turn.classList.contains('sr-only')) continue;
  const u = turn.querySelector('.agy-user-bubble');
  const p = turn.querySelector('.px-2.py-1');
  if (u) extractedSplit.push(['user', u.innerText]);
  if (p) extractedSplit.push(['agent', p.innerText]);
}

// Single-turn layout WITHOUT .sr-only heading
const singleU = makeEl('agy-user-bubble', 'only one');
const singleA = makeEl('px-2 py-1', 'single reply');
const singleTurn = makeEl('flex items-start', '', [singleU, singleA]);
const singleList = makeEl('relative flex flex-col gap-y-3', '', [singleTurn]);
const singleRoot = makeEl('outer', '', [singleList]);
globalThis.document = singleRoot;
const resSingle = _findMainPane();
const hasSingleReply = !!resSingle.turnRoot && resSingle.turnRoot.children.some((t) => !!t.querySelector('.px-2.py-1'));

console.log(JSON.stringify({ extractedSplit, hasSingleReply }));
"""
        )
        proc = subprocess.run([node, "-e", node_script], capture_output=True, text=True, check=True)
        parsed = json.loads(proc.stdout.strip())
        assert parsed["extractedSplit"] == [
            ["user", "hi"],
            ["agent", "hello"],
            ["user", "Test from phone just reply ok"],
            ["agent", "ok"],
        ]
        assert parsed["hasSingleReply"] is True

