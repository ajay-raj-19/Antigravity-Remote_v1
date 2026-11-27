from __future__ import annotations

import asyncio
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import time
from typing import Any
from urllib.parse import unquote

import httpx
import websockets

from .base import AntigravityAdapter


def _parse_skill_frontmatter(skill_md: Path) -> tuple[str, str]:
    """Read YAML frontmatter from the top of SKILL.md without loading the whole file."""
    fallback_name = skill_md.parent.name
    try:
        with skill_md.open("r", encoding="utf-8", errors="ignore") as f:
            head = f.read(2048)
    except OSError:
        return fallback_name, ""
    if not head.startswith("---"):
        return fallback_name, ""
    end = head.find("\n---", 3)
    block = head[3:end] if end != -1 else head[3:]
    name = fallback_name
    desc = ""
    for line in block.splitlines():
        m_name = re.match(r"^\s*name:\s*(.+?)\s*$", line)
        if m_name:
            name = m_name.group(1).strip().strip('"').strip("'") or fallback_name
            continue
        m_desc = re.match(r"^\s*description:\s*(.+?)\s*$", line)
        if m_desc:
            desc = m_desc.group(1).strip().strip('"').strip("'")
    return name, desc


_BUILTIN_SLASH_COMMANDS: list[dict[str, str]] = [
    {"name": "/plan", "description": "Create a step-by-step plan before making edits."},
    {"name": "/goal", "description": "Run a long-running autonomous goal until fully complete."},
    {"name": "/boost", "description": "Deep thinking, multiple perspectives, and rigorous verification."},
    {"name": "/grill-me", "description": "Interactive interview to resolve design decisions cleanly."},
    {"name": "/teamwork", "description": "Coordinate multiple autonomous agents on a large project."},
    {"name": "/compact", "description": "Compact and summarize conversation context to free memory."},
    {"name": "/schedule", "description": "Set a one-time timer or recurring cron schedule."},
    {"name": "/browser", "description": "Browse, search, or interact with live web pages."},
    {"name": "/learn", "description": "Persist a workflow or setup fix for future sessions."},
]


def _map_status(raw_status: str | None, not_fully_idle: int | None, killed: int | None) -> str:
    if killed:
        return "disconnected"
    if not_fully_idle:
        return "running"
    val = (raw_status or "").upper()
    if "RUNNING" in val or "BUSY" in val or "EXECUTING" in val:
        return "running"
    if "WAIT" in val or "APPROVAL" in val or "PERMISSION" in val:
        return "waiting_approval"
    if "IDLE" in val:
        return "idle"
    return "unknown"


def _parse_workspace(workspace_uris: str | None) -> str:
    if not workspace_uris:
        return ""
    try:
        arr = json.loads(workspace_uris)
        if isinstance(arr, list) and arr:
            uri = str(arr[0])
            if uri.startswith("file:///"):
                return unquote(uri[8:])
            return unquote(uri)
    except Exception:
        pass
    return workspace_uris


class AntigravityIdeAdapter(AntigravityAdapter):
    """
    Phase 3 integration adapter grounded in Phase 0 findings:
      - Reads ~/.gemini/antigravity/conversation_summaries.db strictly read-only (?mode=ro).
      - Uses CDP (--remote-debugging-port, default 9222) against the Antigravity Agent
        iframe to focus div[role="combobox"][aria-label="Message input"], insert text,
        and submit via Enter / Send button.
    """

    def __init__(
        self,
        antigravity_dir: Path | None = None,
        cdp_port: int | None = None,
        skills_dir: Path | None = None,
    ) -> None:
        self.base_dir = antigravity_dir or (
            Path(os.environ.get("ANTIGRAVITY_HOME", str(Path.home() / ".gemini" / "antigravity")))
        )
        self.cdp_port = cdp_port or int(os.environ.get("AG_REMOTE_CDP_PORT", "9222"))
        self.db_path = self.base_dir / "conversation_summaries.db"
        self.skills_dir = skills_dir or (
            Path(os.environ.get("ANTIGRAVITY_SKILLS_DIR", str(Path.home() / ".agents" / "skills")))
        )
        self._skills_cache: tuple[float, list[dict[str, str]]] | None = None

    def _connect_ro(self) -> sqlite3.Connection | None:
        if not self.db_path.is_file():
            return None
        # Strictly read-only URI mode; never modifies or write-locks Antigravity files.
        uri = f"{self.db_path.as_uri()}?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=1.5)
        conn.row_factory = sqlite3.Row
        return conn

    async def _find_cdp_targets(self) -> list[dict[str, Any]]:
        url = f"http://127.0.0.1:{self.cdp_port}/json/list"
        try:
            async with httpx.AsyncClient(timeout=0.6) as client:
                res = await client.get(url)
                if res.status_code == 200:
                    data = res.json()
                    if isinstance(data, list):
                        return data
        except Exception:
            pass
        return []

    _MAIN_PANE_HELPER_JS = """
            const _findMainPane = () => {
                const srEls = [...document.querySelectorAll('.sr-only')];
                const srText = (el) => (el.innerText || el.textContent || '').trim();
                const mainLogSr = srEls.find((el) => srText(el) === 'Conversation Log');
                const sideLogSr = srEls.find((el) => /side question conversation log/i.test(srText(el)));
                let mainPane = document;
                if (sideLogSr) {
                    if (mainLogSr) {
                        let cur = mainLogSr;
                        while (cur.parentElement && !cur.parentElement.contains(sideLogSr)) {
                            cur = cur.parentElement;
                        }
                        mainPane = cur;
                    } else {
                        let sideCur = sideLogSr;
                        while (sideCur.parentElement) {
                            const parent = sideCur.parentElement;
                            const other = [...parent.children].find(
                                (ch) =>
                                    ch !== sideCur &&
                                    !ch.contains(sideLogSr) &&
                                    ch.querySelector('.agy-user-bubble, [role="combobox"][aria-label="Message input"], button[aria-label^="Select model"]') !== null
                            );
                            if (other) {
                                mainPane = other;
                                break;
                            }
                            sideCur = parent;
                        }
                    }
                }
                let turnRoot = mainLogSr && mainLogSr.parentElement ? mainLogSr.parentElement : null;
                if (!turnRoot) {
                    const bubbles = [...mainPane.querySelectorAll('.agy-user-bubble')];
                    if (bubbles.length === 1) {
                        let cur = bubbles[0];
                        while (cur.parentElement && cur.parentElement !== mainPane) {
                            if (cur.classList && cur.classList.contains('flex') && cur.classList.contains('items-start')) {
                                turnRoot = cur.parentElement;
                                break;
                            }
                            cur = cur.parentElement;
                        }
                        if (!turnRoot) {
                            cur = bubbles[0].parentElement;
                            while (cur && cur !== mainPane) {
                                if (cur.querySelectorAll('.px-2.py-1, .prose').length > 0 && cur.parentElement) {
                                    turnRoot = cur.parentElement;
                                    break;
                                }
                                cur = cur.parentElement;
                            }
                        }
                    } else if (bubbles.length > 1) {
                        let root = bubbles[0];
                        while (root && root !== mainPane && !bubbles.every((b) => root.contains(b))) {
                            root = root.parentElement;
                        }
                        if (root) turnRoot = root;
                    }
                }
                return { mainPane, turnRoot };
            };
    """

    def _pick_session_target(
        self,
        targets: list[dict[str, Any]],
        session_id: str | None = None,
        *,
        fallback_to_any: bool = False,
    ) -> dict[str, Any] | None:
        if session_id:
            for t in targets:
                t_url = str(t.get("url", ""))
                if (
                    f"/c/{session_id}" in t_url
                    and "extensionView=true" in t_url
                    and "settings-standalone" not in t_url
                    and t.get("webSocketDebuggerUrl")
                ):
                    return t
        return self._pick_agent_target(targets) if fallback_to_any else None

    def _pick_agent_target(self, targets: list[dict[str, Any]]) -> dict[str, Any] | None:
        # Phase 0 verified: Agent panel lives in an iframe served by agy hub with extensionView=true
        # Avoid settings-standalone iframes.
        for t in targets:
            t_url = str(t.get("url", ""))
            if (
                t.get("webSocketDebuggerUrl")
                and "extensionView=true" in t_url
                and "settings-standalone" not in t_url
                and "antigravity" in t_url.lower()
            ):
                return t
        for t in targets:
            t_url = str(t.get("url", ""))
            if (
                t.get("webSocketDebuggerUrl")
                and t.get("type") in {"iframe", "webview"}
                and t_url.startswith("http://127.0.0.1:")
                and "settings-standalone" not in t_url
            ):
                return t
        return None

    def _check_store_schema_sync(self) -> tuple[bool, bool, str]:
        if not self.db_path.is_file():
            return False, False, "conversation_summaries.db not found"
        conn = self._connect_ro()
        if conn is None:
            return False, False, "Cannot open conversation_summaries.db"
        try:
            tables = {
                str(r["name"])
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type IN ('table', 'view')"
                ).fetchall()
            }
            expected = {"conversation_summaries", "conversations_fts"}
            missing = sorted(expected - tables)
            if missing:
                return True, False, f"Antigravity DB schema changed (missing: {', '.join(missing)})"
            return True, True, ""
        except sqlite3.Error as err:
            return True, False, f"SQLite read error: {err}"
        finally:
            conn.close()

    async def health_check(self) -> dict[str, Any]:
        store_readable, schema_ok, schema_warn = await asyncio.to_thread(self._check_store_schema_sync)
        targets = await self._find_cdp_targets()
        agent_target = self._pick_agent_target(targets)
        cdp_ready = agent_target is not None

        if schema_warn and store_readable:
            note = f"Compatibility warning: {schema_warn}. Update Antigravity Remote if Antigravity IDE updated."
        elif cdp_ready:
            note = f"Read-only store + CDP Agent bridge active on port {self.cdp_port}."
        elif targets:
            note = (
                f"CDP port {self.cdp_port} reachable, but no Antigravity Agent iframe target was found "
                "(open the Agent panel in IDE)."
            )
        else:
            note = (
                f"Read-only store {'available' if store_readable else 'missing'}. "
                f"CDP port {self.cdp_port} not detected — launch Antigravity IDE with "
                f"--remote-debugging-port={self.cdp_port} to enable remote prompt submission."
            )

        return {
            "adapter": "antigravity_ide",
            "store_readable": store_readable,
            "schema_ok": schema_ok,
            "ide_connected": store_readable or cdp_ready,
            "can_submit_prompt": cdp_ready,
            "bridge_mode": "cdp+ro_store" if cdp_ready else "ro_store_only",
            "cdp_port": self.cdp_port,
            "is_live_verified": cdp_ready,
            "note": note,
        }

    def _read_sessions_sync(self, limit: int) -> list[dict[str, Any]]:
        conn = self._connect_ro()
        if conn is None:
            return []
        try:
            rows = conn.execute(
                """
                SELECT conversation_id, title, preview, step_count, last_modified_time,
                       workspace_uris, status, source, project_id, agent_name,
                       parent_conversation_id, not_fully_idle, killed
                FROM conversation_summaries
                WHERE COALESCE(parent_conversation_id, '') = ''
                ORDER BY last_modified_time DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()

            sessions: list[dict[str, Any]] = []
            for r in rows:
                sessions.append(
                    {
                        "session_id": r["conversation_id"],
                        "title": r["title"] or r["preview"] or "Untitled Session",
                        "preview": r["preview"] or "",
                        "workspace": _parse_workspace(r["workspace_uris"]),
                        "project_id": r["project_id"] or "",
                        "status": _map_status(r["status"], r["not_fully_idle"], r["killed"]),
                        "raw_status": r["status"] or "",
                        "step_count": int(r["step_count"] or 0),
                        "last_modified_time": r["last_modified_time"] or "",
                        "source": r["source"] or "ide",
                    }
                )
            return sessions
        except sqlite3.Error:
            return []
        finally:
            conn.close()

    async def list_sessions(self, limit: int = 30) -> list[dict[str, Any]]:
        return await asyncio.to_thread(self._read_sessions_sync, limit)

    def _read_session_detail_sync(self, session_id: str) -> dict[str, Any] | None:
        conn = self._connect_ro()
        if conn is None:
            return None
        try:
            row = conn.execute(
                """
                SELECT conversation_id, title, preview, step_count, last_modified_time,
                       workspace_uris, status, source, project_id, not_fully_idle, killed
                FROM conversation_summaries
                WHERE conversation_id = ?
                """,
                (session_id,),
            ).fetchone()
            if not row:
                return None

            messages: list[dict[str, Any]] = []
            try:
                fts_rows = conn.execute(
                    """
                    SELECT chunk_index, user_body, agent_body
                    FROM conversations_fts
                    WHERE conversation_id = ? AND chunk_index >= 0
                    ORDER BY chunk_index ASC
                    """,
                    (session_id,),
                ).fetchall()
                for fr in fts_rows:
                    u_text = (fr["user_body"] or "").strip()
                    a_text = (fr["agent_body"] or "").strip()
                    if u_text:
                        messages.append(
                            {
                                "id": f"u_{fr['chunk_index']}",
                                "role": "user",
                                "content": u_text[-4000:],
                            }
                        )
                    if a_text:
                        messages.append(
                            {
                                "id": f"a_{fr['chunk_index']}",
                                "role": "agent",
                                "content": a_text[-6000:],
                            }
                        )
            except sqlite3.Error:
                pass

            return {
                "session_id": row["conversation_id"],
                "title": row["title"] or row["preview"] or "Untitled Session",
                "preview": row["preview"] or "",
                "workspace": _parse_workspace(row["workspace_uris"]),
                "status": _map_status(row["status"], row["not_fully_idle"], row["killed"]),
                "step_count": int(row["step_count"] or 0),
                "last_modified_time": row["last_modified_time"] or "",
                "messages": messages,
            }
        except sqlite3.Error:
            return None
        finally:
            conn.close()

    async def get_live_state(self, session_id: str) -> dict[str, Any]:
        """Extract live activity state, tool progress label, and ordered messages from the Agent iframe."""
        targets = await self._find_cdp_targets()
        target = self._pick_session_target(targets, session_id, fallback_to_any=False)
        if not target:
            return {"activity_state": "idle", "activity_label": "", "messages": []}

        js = f"""(() => {{
            {self._MAIN_PANE_HELPER_JS}
            const {{ mainPane, turnRoot }} = _findMainPane();
            const cancelBtn = mainPane.querySelector('button[aria-label^="Cancel"]');
            const isGenerating = !!(cancelBtn && cancelBtn.getBoundingClientRect().width > 0);

            let activityLabel = '';
            let activityState = isGenerating ? 'thinking' : 'idle';
            if (isGenerating) {{
                const statusBtns = [...mainPane.querySelectorAll('button')].filter(b => {{
                    const t = (b.innerText || '').trim();
                    return /^(Running|Reading|Editing|Searching|Working|Thinking|Creating|Deleting|Explored)/i.test(t)
                        && b.getBoundingClientRect().width > 0;
                }});
                if (statusBtns.length) {{
                    activityLabel = (statusBtns[statusBtns.length - 1].innerText || '').trim().split(/\\r?\\n/)[0].slice(0, 80);
                    if (/^(Running|Reading|Editing|Searching|Creating|Deleting)/i.test(activityLabel)) {{
                        activityState = 'tool_running';
                    }}
                }}
                if (!activityLabel) activityLabel = 'Thinking…';
            }}

            const isVisibleNode = (node) => {{
                if (!node) return false;
                if (node.classList && node.classList.contains('hidden')) return false;
                if (node.closest && node.closest('.hidden')) return false;
                const cs = window.getComputedStyle(node);
                return cs.display !== 'none' && cs.visibility !== 'hidden';
            }};

            const messages = [];
            if (turnRoot) {{
                let idx = 0;
                for (const turn of turnRoot.children) {{
                    if (turn.classList && turn.classList.contains('sr-only')) continue;
                    const userEl = turn.querySelector('.agy-user-bubble');
                    const userTxt = userEl ? (userEl.innerText || '').trim() : '';
                    if (userTxt) {{
                        messages.push({{
                            id: `dom_u_${{idx}}`,
                            role: 'user',
                            content: userTxt.slice(0, 6000),
                        }});
                    }}

                    const proseEls = [...turn.querySelectorAll('.px-2.py-1, .prose')];
                    const seen = new Set();
                    const parts = [];
                    for (const p of proseEls) {{
                        if (userEl && (userEl.contains(p) || p.contains(userEl))) continue;
                        if (p.closest('.agy-user-bubble, fieldset')) continue;
                        if (!isVisibleNode(p)) continue;
                        if (proseEls.some(other => other !== p && isVisibleNode(other) && other.contains(p))) continue;
                        const t = (p.innerText || '').trim();
                        if (t && !seen.has(t)) {{
                            seen.add(t);
                            parts.push(t);
                        }}
                    }}
                    let agentTxt = parts.join('\\n\\n').trim();
                    if (!agentTxt) {{
                        const stepCol = turn.querySelector('.flex.flex-col.gap-0\\\\.5');
                        if (stepCol) {{
                            const rawParts = [];
                            for (const ch of stepCol.children) {{
                                if (ch.tagName === 'FIELDSET') continue;
                                if (ch.querySelector('.agy-user-bubble') || ch.classList.contains('mb-1')) continue;
                                if (!isVisibleNode(ch)) continue;
                                let t = (ch.innerText || '').trim();
                                t = t.replace(/^(Agent said|Agent working)\\s*/i, '').trim();
                                if (t) rawParts.push(t);
                            }}
                            agentTxt = rawParts.join('\\n\\n').trim();
                        }}
                    }}
                    if (agentTxt) {{
                        messages.push({{
                            id: `dom_a_${{idx}}`,
                            role: 'agent',
                            content: agentTxt.slice(-12000),
                        }});
                    }}
                    idx++;
                }}
            }}
            return {{ activity_state: activityState, activity_label: activityLabel, messages }};
        }})()"""
        try:
            async with websockets.connect(str(target["webSocketDebuggerUrl"]), max_size=4 * 1024 * 1024) as ws:
                res = await self._cdp_call(
                    ws,
                    22,
                    "Runtime.evaluate",
                    {"expression": js, "returnByValue": True},
                )
                val = res.get("result", {}).get("result", {}).get("value")
                if isinstance(val, dict):
                    msgs = [m for m in (val.get("messages") or []) if isinstance(m, dict) and m.get("content")]
                    return {
                        "activity_state": str(val.get("activity_state", "idle")),
                        "activity_label": str(val.get("activity_label", "")),
                        "messages": msgs,
                    }
        except Exception:
            pass
        return {"activity_state": "idle", "activity_label": "", "messages": []}

    async def get_session_detail(self, session_id: str) -> dict[str, Any] | None:
        detail = await asyncio.to_thread(self._read_session_detail_sync, session_id)
        if not detail:
            return None
        live = await self.get_live_state(session_id)
        if live.get("messages"):
            detail["messages"] = live["messages"]
        detail["activity_state"] = live.get("activity_state", "idle")
        detail["activity_label"] = live.get("activity_label", "")
        return detail

    async def cancel_session(self, session_id: str) -> dict[str, Any]:
        targets = await self._find_cdp_targets()
        target = self._pick_session_target(targets, session_id, fallback_to_any=True)
        if not target or not target.get("webSocketDebuggerUrl"):
            return {"ok": False, "reason": "Antigravity Agent CDP target offline."}
        js = f"""(() => {{
            {self._MAIN_PANE_HELPER_JS}
            const {{ mainPane }} = _findMainPane();
            const btn = mainPane.querySelector('button[aria-label^="Cancel"]') || document.querySelector('button[aria-label^="Cancel"]');
            if (!btn || btn.getBoundingClientRect().width <= 0) {{
                return {{ ok: false, reason: 'No active generation to cancel.' }};
            }}
            btn.click();
            return {{ ok: true }};
        }})()"""
        try:
            async with websockets.connect(str(target["webSocketDebuggerUrl"]), max_size=4 * 1024 * 1024) as ws:
                res = await self._cdp_call(
                    ws,
                    23,
                    "Runtime.evaluate",
                    {"expression": js, "returnByValue": True},
                )
                val = res.get("result", {}).get("result", {}).get("value")
                if isinstance(val, dict):
                    return val
        except Exception as err:
            return {"ok": False, "reason": str(err)}
        return {"ok": False, "reason": "Cancel failed."}

    def _scan_skills_sync(self) -> list[dict[str, str]]:
        now = time.monotonic()
        if self._skills_cache and (now - self._skills_cache[0]) < 30.0:
            return self._skills_cache[1]
        skills: list[dict[str, str]] = []
        if self.skills_dir.is_dir():
            for entry in sorted(self.skills_dir.iterdir(), key=lambda p: p.name.lower()):
                if not entry.is_dir():
                    continue
                skill_md = entry / "SKILL.md"
                if not skill_md.is_file():
                    continue
                name, desc = _parse_skill_frontmatter(skill_md)
                skills.append(
                    {
                        "name": name,
                        "description": desc,
                        "command": f"/skill {name}",
                        "source": "global",
                    }
                )
        self._skills_cache = (now, skills)
        return skills

    async def list_commands_and_skills(self) -> dict[str, Any]:
        skills = await asyncio.to_thread(self._scan_skills_sync)
        return {
            "commands": list(_BUILTIN_SLASH_COMMANDS),
            "skills": skills,
        }

    async def _cdp_call(
        self, ws: Any, call_id: int, method: str, params: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        await ws.send(json.dumps({"id": call_id, "method": method, "params": params or {}}))
        while True:
            raw = await asyncio.wait_for(ws.recv(), timeout=5.0)
            msg = json.loads(raw)
            if msg.get("id") == call_id:
                return msg

    async def submit_prompt(self, session_id: str, text: str) -> dict[str, Any]:
        cleaned = text.strip()
        if not cleaned:
            return {"accepted": False, "reason": "Prompt text is empty."}

        targets = await self._find_cdp_targets()
        target = self._pick_session_target(targets, session_id, fallback_to_any=True)
        if not target or not target.get("webSocketDebuggerUrl"):
            return {
                "accepted": False,
                "reason": (
                    f"Antigravity Agent CDP target not found on port {self.cdp_port}. "
                    f"Launch Antigravity IDE with --remote-debugging-port={self.cdp_port} and open the Agent panel."
                ),
            }

        ws_url = str(target["webSocketDebuggerUrl"])
        try:
            async with websockets.connect(ws_url, max_size=4 * 1024 * 1024) as ws:
                focus_js = f"""(() => {{
                  {self._MAIN_PANE_HELPER_JS}
                  const {{ mainPane }} = _findMainPane();
                  const sel = '[role="combobox"][aria-label="Message input"], [contenteditable="true"][role="textbox"], [contenteditable="true"]';
                  const el = mainPane.querySelector(sel) || document.querySelector(sel);
                  if (!el) return {{ found: false }};
                  el.focus();
                  return {{ found: true, tag: el.tagName, aria: el.getAttribute('aria-label') || '' }};
                }})()"""
                focus_res = await self._cdp_call(
                    ws,
                    1,
                    "Runtime.evaluate",
                    {"expression": focus_js, "returnByValue": True},
                )
                val = focus_res.get("result", {}).get("result", {}).get("value", {})
                if not isinstance(val, dict) or not val.get("found"):
                    return {
                        "accepted": False,
                        "reason": "Agent chat Message input element not found in IDE webview.",
                    }

                # Native Chromium Input.insertText updates React/Lexical editor state reliably
                await self._cdp_call(ws, 2, "Input.insertText", {"text": cleaned})

                # Submit with real Enter keyDown / keyUp events
                await self._cdp_call(
                    ws,
                    3,
                    "Input.dispatchKeyEvent",
                    {
                        "type": "rawKeyDown",
                        "key": "Enter",
                        "code": "Enter",
                        "windowsVirtualKeyCode": 13,
                        "nativeVirtualKeyCode": 13,
                    },
                )
                await self._cdp_call(
                    ws,
                    4,
                    "Input.dispatchKeyEvent",
                    {
                        "type": "keyUp",
                        "key": "Enter",
                        "code": "Enter",
                        "windowsVirtualKeyCode": 13,
                        "nativeVirtualKeyCode": 13,
                    },
                )

                return {
                    "accepted": True,
                    "method": "cdp_input",
                    "session_id": session_id,
                    "note": "Submitted via Antigravity IDE Agent webview.",
                }
        except Exception as err:
            return {
                "accepted": False,
                "reason": f"CDP prompt submission failed: {err}",
            }

    _APPROVAL_SCAN_JS = """((opts) => {
      const approveRe = /^(allow|always\\s+allow|always\\s+run|approve|accept|run|confirm|proceed|continue|submit|yes)\\b/i;
      const rejectRe = /^(reject|deny|decline|cancel|skip|abort|no)\\b/i;
      const isVisible = (el) => {
        if (!el || el.disabled || el.getAttribute('aria-disabled') === 'true') return false;
        const r = el.getBoundingClientRect();
        const style = window.getComputedStyle(el);
        return r.width > 18 && r.height > 14 && style.visibility !== 'hidden' && style.display !== 'none';
      };
      const btnHead = (el) => {
        const raw = (el.innerText || el.getAttribute('aria-label') || el.textContent || '').trim();
        return raw.split(/\\r?\\n/)[0].trim().replace(/\\s+/g, ' ');
      };
      const collectButtons = (root, acc = []) => {
        const els = root.querySelectorAll('button, [role="button"], [tabindex="0"]');
        for (const el of els) acc.push(el);
        const all = root.querySelectorAll('*');
        for (const node of all) {
          if (node.shadowRoot) collectButtons(node.shadowRoot, acc);
        }
        return acc;
      };
      const buttons = collectButtons(document)
        .filter(isVisible)
        .filter((el) => !el.closest('.monaco-find-widget, .find-widget'));

      const approveBtns = buttons.filter((b) => approveRe.test(btnHead(b)));
      const rejectBtns = buttons.filter((b) => rejectRe.test(btnHead(b)));

      const pairs = [];
      const seenContainers = new Set();

      for (const aBtn of approveBtns) {
        let cur = aBtn.parentElement || (aBtn.getRootNode && aBtn.getRootNode().host) || null;
        for (let depth = 0; depth < 14 && cur; depth++) {
          const matchingReject = rejectBtns.find((rBtn) => cur.contains(rBtn));
          if (matchingReject) {
            let card = cur;
            for (let up = 0; up < 3 && card.parentElement; up++) {
              const p = card.parentElement;
              const pText = (p.innerText || '').trim();
              if (pText.length > 2500) break;
              if (p.querySelector('[role="combobox"][aria-label="Message input"]') && (card.innerText || '').trim().length > 40) {
                break;
              }
              card = p;
            }
            if (seenContainers.has(card)) break;
            seenContainers.add(card);

            const fullText = (card.innerText || '').trim();
            if (!fullText) break;
            const codeBlocks = Array.from(card.querySelectorAll('pre, code'))
              .map((c) => (c.innerText || '').trim())
              .filter(Boolean);
            const aLabel = btnHead(aBtn);
            const rLabel = btnHead(matchingReject);

            if (opts && opts.clickDecision && opts.targetText && fullText === opts.targetText) {
              const targetBtn = opts.clickDecision === 'approve' ? aBtn : matchingReject;
              targetBtn.click();
              return { clicked: true, buttonText: btnHead(targetBtn) };
            }

            pairs.push({
              approveLabel: aLabel,
              rejectLabel: rLabel,
              fullText,
              codeBlocks
            });
            break;
          }
          cur = cur.parentElement || (cur.getRootNode && cur.getRootNode().host) || null;
        }
      }

      if (opts && opts.clickDecision) {
        return { clicked: false };
      }
      return { pairs };
    })"""

    def _candidate_cdp_targets(self, targets: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for t in targets:
            t_url = str(t.get("url", ""))
            t_type = str(t.get("type", ""))
            if not t.get("webSocketDebuggerUrl"):
                continue
            if t_url.startswith("devtools://"):
                continue
            if t_type in {"service_worker", "shared_worker", "worker"}:
                continue
            out.append(t)
        # Agent iframe first
        out.sort(key=lambda t: (0 if "extensionView=true" in str(t.get("url", "")) else 1))
        return out

    def _active_session_id_sync(self) -> str:
        conn = self._connect_ro()
        if conn is None:
            return "active"
        try:
            row = conn.execute(
                """
                SELECT conversation_id FROM conversation_summaries
                WHERE COALESCE(parent_conversation_id, '') = ''
                ORDER BY not_fully_idle DESC, last_modified_time DESC
                LIMIT 1
                """
            ).fetchone()
            return str(row["conversation_id"]) if row else "active"
        except sqlite3.Error:
            return "active"
        finally:
            conn.close()

    async def detect_pending_approvals(self) -> list[dict[str, Any]]:
        targets = await self._find_cdp_targets()
        candidates = self._candidate_cdp_targets(targets)
        if not candidates:
            return []

        active_sid = await asyncio.to_thread(self._active_session_id_sync)
        results: list[dict[str, Any]] = []
        seen_fps: set[str] = set()

        for target in candidates:
            ws_url = str(target["webSocketDebuggerUrl"])
            try:
                async with websockets.connect(ws_url, max_size=4 * 1024 * 1024) as ws:
                    expr = f"{self._APPROVAL_SCAN_JS}(null)"
                    res = await self._cdp_call(
                        ws,
                        10,
                        "Runtime.evaluate",
                        {"expression": expr, "returnByValue": True},
                    )
                    val = res.get("result", {}).get("result", {}).get("value", {})
                    pairs = val.get("pairs", []) if isinstance(val, dict) else []

                    for p in pairs:
                        full_text = str(p.get("fullText", "")).strip()
                        if not full_text:
                            continue
                        fp = hashlib.sha256(f"{active_sid}|{full_text}".encode("utf-8")).hexdigest()[:24]
                        if fp in seen_fps:
                            continue
                        seen_fps.add(fp)
                        lines = [ln.strip() for ln in full_text.splitlines() if ln.strip()]
                        title = lines[0][:140] if lines else "Pending Approval Request"
                        code_blocks = p.get("codeBlocks") or []
                        action_type = "run_command" if any(
                            kw in full_text.lower() for kw in ("command", "terminal", "powershell", "bash", "run")
                        ) else "tool_approval"
                        results.append(
                            {
                                "fingerprint": fp,
                                "session_id": active_sid,
                                "action_type": action_type,
                                "title": title,
                                "context": {
                                    "full_text": full_text,
                                    "code_blocks": code_blocks,
                                    "approve_label": p.get("approveLabel", "Approve"),
                                    "reject_label": p.get("rejectLabel", "Reject"),
                                },
                            }
                        )
            except Exception:
                continue

        return results

    async def resolve_approval(
        self,
        session_id: str,
        approval_id: str,
        decision: str,
        fingerprint: str | None = None,
    ) -> dict[str, Any]:
        if decision not in {"approve", "reject"}:
            return {"applied": False, "status": "invalid", "reason": "Decision must be approve or reject."}

        current = await self.detect_pending_approvals()
        match = next(
            (a for a in current if (fingerprint and a["fingerprint"] == fingerprint) or (not fingerprint and a["session_id"] == session_id)),
            None,
        )
        if not match:
            return {
                "applied": False,
                "status": "resolved_elsewhere",
                "reason": "Approval request is no longer active on the laptop (already resolved or expired).",
            }

        targets = await self._find_cdp_targets()
        candidates = self._candidate_cdp_targets(targets)
        if not candidates:
            return {
                "applied": False,
                "status": "ide_offline",
                "reason": "Antigravity Agent CDP target is offline.",
            }

        opts = json.dumps(
            {
                "clickDecision": decision,
                "targetText": match["context"]["full_text"],
            }
        )
        expr = f"{self._APPROVAL_SCAN_JS}({opts})"

        for target in candidates:
            ws_url = str(target["webSocketDebuggerUrl"])
            try:
                async with websockets.connect(ws_url, max_size=4 * 1024 * 1024) as ws:
                    res = await self._cdp_call(
                        ws,
                        11,
                        "Runtime.evaluate",
                        {"expression": expr, "returnByValue": True},
                    )
                    val = res.get("result", {}).get("result", {}).get("value", {})
                    if isinstance(val, dict) and val.get("clicked"):
                        return {
                            "applied": True,
                            "status": "approved" if decision == "approve" else "rejected",
                            "button_clicked": val.get("buttonText"),
                        }
            except Exception:
                continue

        return {
            "applied": False,
            "status": "resolved_elsewhere",
            "reason": "Approval button disappeared before click could complete.",
        }

    async def list_models(self, include_menu: bool = True) -> dict[str, Any]:
        targets = await self._find_cdp_targets()
        target = self._pick_agent_target(targets)
        if not target or not target.get("webSocketDebuggerUrl"):
            return {"current": "", "models": [], "note": "Antigravity Agent CDP target offline."}

        if not include_menu:
            read_only_js = f"""(() => {{
                {self._MAIN_PANE_HELPER_JS}
                const {{ mainPane }} = _findMainPane();
                const btn = mainPane.querySelector('button[aria-label^="Select model"]') || document.querySelector('button[aria-label^="Select model"]');
                return {{ current: btn ? (btn.innerText || '').trim() : '', models: [] }};
            }})()"""
            try:
                async with websockets.connect(str(target["webSocketDebuggerUrl"]), max_size=4 * 1024 * 1024) as ws:
                    res = await self._cdp_call(
                        ws,
                        19,
                        "Runtime.evaluate",
                        {"expression": read_only_js, "returnByValue": True},
                    )
                    val = res.get("result", {}).get("result", {}).get("value")
                    if isinstance(val, dict):
                        return {"current": str(val.get("current", "")), "models": []}
            except Exception:
                return {"current": "", "models": []}
            return {"current": "", "models": []}

        js = f"""(async () => {{
            {self._MAIN_PANE_HELPER_JS}
            const {{ mainPane }} = _findMainPane();
            const btn = mainPane.querySelector('button[aria-label^="Select model"]') || document.querySelector('button[aria-label^="Select model"]');
            if (!btn) return {{ current: '', models: [] }};
            const current = (btn.innerText || '').trim();
            btn.click();
            await new Promise(r => setTimeout(r, 220));
            const items = [...document.querySelectorAll('[role="menuitem"]')];
            const effortRe = /^(low|medium|high|extra high)$/i;
            const models = [];
            for (const el of items) {{
                const lines = (el.innerText || '').split(/\\r?\\n/).map(s => s.trim()).filter(Boolean);
                if (!lines.length) continue;
                const name = lines[0];
                if (/^view usage$/i.test(name)) continue;
                const supportsEffort = el.getAttribute('aria-haspopup') === 'menu';
                const rest = lines.slice(1);
                const effortLine = rest.find(l => effortRe.test(l)) || '';
                const tag = rest.filter(l => !effortRe.test(l)).join(' · ');
                models.push({{
                    id: name,
                    name,
                    tag,
                    supports_effort: supportsEffort,
                    effort: effortLine,
                    efforts: supportsEffort ? ['Low', 'Medium', 'High', 'Extra High'] : [],
                }});
            }}
            btn.click();
            return {{ current, models }};
        }})()"""
        try:
            async with websockets.connect(str(target["webSocketDebuggerUrl"]), max_size=4 * 1024 * 1024) as ws:
                res = await self._cdp_call(
                    ws,
                    20,
                    "Runtime.evaluate",
                    {"expression": js, "awaitPromise": True, "returnByValue": True},
                )
                val = res.get("result", {}).get("result", {}).get("value")
                if isinstance(val, dict):
                    return {
                        "current": str(val.get("current", "")),
                        "models": val.get("models") or [],
                    }
        except Exception as err:
            return {"current": "", "models": [], "note": str(err)}
        return {"current": "", "models": []}

    async def select_model(self, model_name: str, effort: str | None = None) -> dict[str, Any]:
        cleaned = model_name.strip()
        if not cleaned:
            return {"ok": False, "reason": "Model name is required."}
        cleaned_effort = (effort or "").strip()

        targets = await self._find_cdp_targets()
        target = self._pick_agent_target(targets)
        if not target or not target.get("webSocketDebuggerUrl"):
            return {"ok": False, "reason": "Antigravity Agent CDP target offline."}

        target_json = json.dumps(cleaned)
        effort_json = json.dumps(cleaned_effort)
        js = f"""(async () => {{
            {self._MAIN_PANE_HELPER_JS}
            const {{ mainPane }} = _findMainPane();
            const wanted = {target_json}.toLowerCase();
            const wantedEffort = {effort_json}.toLowerCase();
            const btn = mainPane.querySelector('button[aria-label^="Select model"]') || document.querySelector('button[aria-label^="Select model"]');
            if (!btn) return {{ ok: false, reason: 'Model selector button not found in IDE.' }};
            btn.click();
            await new Promise(r => setTimeout(r, 220));
            const items = [...document.querySelectorAll('[role="menuitem"]')];
            const match = items.find(el => {{
                const firstLine = ((el.innerText || '').split(/\\r?\\n/)[0] || '').trim().toLowerCase();
                return firstLine === wanted || wanted.startsWith(firstLine + ' ') || firstLine.includes(wanted);
            }});
            if (!match) {{
                btn.click();
                return {{ ok: false, reason: 'Requested model not found in IDE menu.' }};
            }}
            if (wantedEffort && match.getAttribute('aria-haspopup') === 'menu') {{
                match.focus();
                match.dispatchEvent(new KeyboardEvent('keydown', {{ key: 'ArrowRight', code: 'ArrowRight', bubbles: true }}));
                await new Promise(r => setTimeout(r, 220));
                const radios = [...document.querySelectorAll('[role="menuitemradio"]')];
                const effortItem = radios.find(r => (r.innerText || '').trim().toLowerCase() === wantedEffort);
                if (effortItem) {{
                    effortItem.click();
                }} else {{
                    match.click();
                }}
            }} else {{
                match.click();
            }}
            await new Promise(r => setTimeout(r, 150));
            const updated = (btn.innerText || '').trim();
            return {{ ok: true, current: updated || {target_json} }};
        }})()"""
        try:
            async with websockets.connect(str(target["webSocketDebuggerUrl"]), max_size=4 * 1024 * 1024) as ws:
                res = await self._cdp_call(
                    ws,
                    21,
                    "Runtime.evaluate",
                    {"expression": js, "awaitPromise": True, "returnByValue": True},
                )
                val = res.get("result", {}).get("result", {}).get("value")
                if isinstance(val, dict):
                    return val
        except Exception as err:
            return {"ok": False, "reason": f"CDP model switch failed: {err}"}
        return {"ok": False, "reason": "Model switch returned no result."}
