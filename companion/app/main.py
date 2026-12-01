from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import hashlib
import itertools
import json
import os
from pathlib import Path
import secrets
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .db import CompanionDB
from .discovery import MdnsAdvertiser, get_lan_ipv4_addresses
from .integration import AntigravityAdapter, AntigravityIdeAdapter
from .pairing_page import render_pairing_html
from .push import VapidPushManager, validate_push_endpoint
from .security import (
    MAX_PAIRING_FAILURES,
    PAIRING_LOCKOUT_MINUTES,
    PAIRING_TTL_MINUTES,
    SlidingWindowRateLimiter,
    constant_time_equals,
    future_iso,
    generate_short_code,
    is_expired,
    is_timestamp_within_window,
    parse_public_key,
    past_iso,
    sha256_hex,
    verify_device_signature,
)
from .tunnel import get_remote_status


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


class PairCompleteRequest(BaseModel):
    challenge_id: str | None = None
    pairing_secret: str | None = None
    short_code: str | None = None
    device_name: str = Field(min_length=1, max_length=64)
    public_key: str = Field(min_length=16, max_length=1024)


def create_app(
    db_path: Path | None = None,
    adapter: AntigravityAdapter | None = None,
    push_manager: VapidPushManager | None = None,
    rate_limit_max: int = 30,
) -> FastAPI:
    db = CompanionDB(db_path=db_path)
    active_adapter: AntigravityAdapter = adapter or AntigravityIdeAdapter()
    vapid_path = (db.db_path.parent / "vapid_keys.json") if db_path else None
    push_mgr = push_manager or VapidPushManager(key_path=vapid_path)
    action_limiter = SlidingWindowRateLimiter(max_requests=rate_limit_max, window_seconds=60.0)
    approval_locks: dict[str, asyncio.Lock] = {}
    seq_counter = itertools.count(1)
    active_connections: dict[str, set[WebSocket]] = {}

    port = int(os.environ.get("AG_REMOTE_PORT", "8765"))
    scheme = os.environ.get("AG_REMOTE_SCHEME", "http")
    mdns = MdnsAdvertiser(port=port, scheme=scheme)

    async def _broadcast(event: dict[str, Any]) -> None:
        dead: list[tuple[str, WebSocket]] = []
        for dev_id, sockets in list(active_connections.items()):
            for ws in list(sockets):
                try:
                    await ws.send_json(event)
                except Exception:
                    dead.append((dev_id, ws))
        for dev_id, ws in dead:
            if dev_id in active_connections:
                active_connections[dev_id].discard(ws)

    async def _emit_event(
        event_type: str, payload: dict[str, Any], session_id: str | None = None
    ) -> dict[str, Any]:
        server_seq = db.append_event(event_type, payload, session_id=session_id)
        event = {
            "type": event_type,
            "seq": server_seq,
            "timestamp": utc_now_iso(),
            "device_id": "companion",
            "payload": payload,
        }
        await _broadcast(event)
        return event

    async def _dispatch_approval_push(created: dict[str, Any]) -> None:
        subs = db.list_push_subscriptions()
        if not subs:
            return
        payload = {
            "title": "Antigravity Approval Required",
            "body": created["title"],
            "approval_id": created["approval_id"],
            "session_id": created["session_id"],
            "action_type": created["action_type"],
        }
        for entry in subs:
            res = await push_mgr.send_notification(entry["subscription"], payload)
            if res.get("status") == "gone":
                db.clear_push_subscription(entry["device_id"])
                db.add_audit("push_pruned", "gone", device_id=entry["device_id"])

    async def _sync_approvals() -> None:
        detected = await active_adapter.detect_pending_approvals()
        detected_fps = {a["fingerprint"] for a in detected}

        for item in detected:
            existing = db.get_pending_approval_by_fingerprint(item["fingerprint"])
            if not existing:
                apr_id = f"apr_{secrets.token_hex(8)}"
                created = db.create_approval(
                    approval_id=apr_id,
                    fingerprint=item["fingerprint"],
                    session_id=item["session_id"],
                    action_type=item["action_type"],
                    title=item["title"],
                    context=item["context"],
                    expires_at=future_iso(10),
                )
                await _emit_event(
                    "approval_request",
                    {
                        "approval_id": created["approval_id"],
                        "session_id": created["session_id"],
                        "action_type": created["action_type"],
                        "title": created["title"],
                        "context": created["context"],
                        "expires_at": created["expires_at"],
                        "created_at": created["created_at"],
                        "status": "pending",
                    },
                    session_id=created["session_id"],
                )
                await _dispatch_approval_push(created)

        # Detect expired or laptop-resolved approvals cleanly
        for pending in db.list_pending_approvals():
            if is_expired(pending["expires_at"]):
                if db.resolve_approval_status(pending["approval_id"], "expired"):
                    await _emit_event(
                        "approval_request",
                        {
                            "approval_id": pending["approval_id"],
                            "session_id": pending["session_id"],
                            "action_type": pending["action_type"],
                            "title": pending["title"],
                            "context": pending["context"],
                            "expires_at": pending["expires_at"],
                            "created_at": pending["created_at"],
                            "status": "expired",
                        },
                        session_id=pending["session_id"],
                    )
            elif pending["fingerprint"] not in detected_fps:
                if db.resolve_approval_status(pending["approval_id"], "resolved_elsewhere"):
                    await _emit_event(
                        "approval_request",
                        {
                            "approval_id": pending["approval_id"],
                            "session_id": pending["session_id"],
                            "action_type": pending["action_type"],
                            "title": pending["title"],
                            "context": pending["context"],
                            "expires_at": pending["expires_at"],
                            "created_at": pending["created_at"],
                            "status": "resolved_elsewhere",
                        },
                        session_id=pending["session_id"],
                    )

    async def _session_watcher() -> None:
        last_snapshot: dict[str, tuple[str, int, str]] = {}
        last_live_sig: dict[str, tuple[str, str, str]] = {}
        while True:
            await asyncio.sleep(1.0)
            has_ws = any(active_connections.values())
            if not has_ws and not db.list_push_subscriptions():
                continue
            try:
                await _sync_approvals()
                if not has_ws:
                    continue
                has_pending_approval = bool(db.list_pending_approvals())
                sessions = await active_adapter.list_sessions(limit=20)
                active_sid = sessions[0]["session_id"] if sessions else None
                live_info: dict[str, Any] | None = None
                if active_sid:
                    live_info = await active_adapter.get_live_state(active_sid)
                    if has_pending_approval:
                        live_info["activity_state"] = "waiting_approval"
                        live_info["activity_label"] = "Waiting for approval…"

                for s in sessions:
                    sid = s["session_id"]
                    sig = (str(s["status"]), int(s["step_count"]), str(s["last_modified_time"]))
                    meta_changed = last_snapshot.get(sid) != sig

                    live_changed = False
                    payload: dict[str, Any] = {
                        "session_id": sid,
                        "title": s["title"],
                        "workspace": s["workspace"],
                        "status": s["status"],
                        "step_count": s["step_count"],
                        "last_modified_time": s["last_modified_time"],
                        "is_live_verified": True,
                    }

                    if sid == active_sid and live_info is not None:
                        act_state = str(live_info.get("activity_state", "idle"))
                        act_label = str(live_info.get("activity_label", ""))
                        msgs = live_info.get("messages") or []
                        msg_hash = hashlib.sha256(
                            json.dumps(msgs, sort_keys=True).encode("utf-8")
                        ).hexdigest()[:16]
                        lsig = (act_state, act_label, msg_hash)
                        live_changed = last_live_sig.get(sid) != lsig
                        if live_changed:
                            last_live_sig[sid] = lsig
                            payload["activity_state"] = act_state
                            payload["activity_label"] = act_label
                            if msgs:
                                payload["messages"] = msgs

                    if meta_changed or live_changed:
                        last_snapshot[sid] = sig
                        await _emit_event("session_update", payload, session_id=sid)
            except Exception:
                pass

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if os.environ.get("AG_REMOTE_DISABLE_MDNS") != "1":
            mdns.start()
        watcher_task: asyncio.Task[None] | None = None
        if os.environ.get("AG_REMOTE_DISABLE_WATCHER") != "1":
            watcher_task = asyncio.create_task(_session_watcher())
        try:
            yield
        finally:
            if watcher_task:
                watcher_task.cancel()
                try:
                    await watcher_task
                except asyncio.CancelledError:
                    pass
            mdns.stop()

    app = FastAPI(
        title="Antigravity Remote Companion",
        version="0.3.0",
        lifespan=lifespan,
    )
    app.state.db = db
    app.state.adapter = active_adapter
    app.state.active_connections = active_connections

    allowed_origins = [
        o.strip()
        for o in os.environ.get(
            "AG_REMOTE_ALLOWED_ORIGINS",
            f"https://localhost:{port},http://localhost:{port},http://localhost:5173,http://127.0.0.1:5173",
        ).split(",")
        if o.strip()
    ]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "X-Device-Id", "X-Device-Token"],
    )

    @app.middleware("http")
    async def security_headers_middleware(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "geolocation=(), microphone=()"
        if request.url.path.startswith("/api/") or request.url.path == "/pair":
            response.headers["Cache-Control"] = "no-store"
        if request.url.path == "/pair":
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; script-src 'self' 'unsafe-inline'; "
                "style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                "connect-src 'self'; frame-ancestors 'none'"
            )
        if scheme == "https":
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        return response

    def _enforce_rate_limit(device_id: str) -> None:
        if not action_limiter.allow(device_id):
            db.add_audit("rate_limit", "blocked", device_id=device_id)
            raise HTTPException(status_code=429, detail="Rate limit exceeded. Slow down and retry.")

    _PROXY_HEADERS = (
        "x-forwarded-for",
        "forwarded",
        "x-real-ip",
        "cf-connecting-ip",
        "tailscale-user-login",
    )

    def _is_localhost(request: Request) -> bool:
        if any(h in request.headers for h in _PROXY_HEADERS):
            return False
        host = request.client.host if request.client else ""
        allowed = {"127.0.0.1", "::1"}
        if os.environ.get("AG_REMOTE_TESTING") == "1" or "PYTEST_CURRENT_TEST" in os.environ:
            allowed.add("testclient")
        return host in allowed

    def _require_localhost(request: Request) -> None:
        if not _is_localhost(request):
            raise HTTPException(
                status_code=403,
                detail="This management endpoint is restricted to localhost.",
            )

    def _require_paired_device(
        x_device_id: str = Header(default=""),
        x_device_token: str = Header(default=""),
    ) -> dict[str, Any]:
        device = db.get_device(x_device_id) if x_device_id else None
        if (
            not device
            or device.get("revoked_at") is not None
            or not x_device_token
            or not constant_time_equals(sha256_hex(x_device_token), device["token_hash"])
        ):
            raise HTTPException(status_code=401, detail="Unauthorized or revoked device.")
        return device

    def _prefer_remote_url(remote: dict[str, Any]) -> bool:
        return bool(remote.get("remote_url")) and (
            bool(os.environ.get("AG_REMOTE_PUBLIC_URL")) or bool(remote.get("serve_active"))
        )

    def _companion_ws_url() -> str:
        remote = get_remote_status(port, scheme)
        if _prefer_remote_url(remote) and remote.get("ws_remote_url"):
            return str(remote["ws_remote_url"])
        ws_scheme = "wss" if scheme == "https" else "ws"
        lan_ip = get_lan_ipv4_addresses()[0]
        return f"{ws_scheme}://{lan_ip}:{port}"

    def _issue_challenge() -> dict[str, Any]:
        challenge_id = f"chg_{secrets.token_hex(8)}"
        pairing_secret = secrets.token_urlsafe(24)
        short_code = generate_short_code()
        expires_at = future_iso(PAIRING_TTL_MINUTES)
        db.create_challenge(
            challenge_id=challenge_id,
            secret_hash=sha256_hex(pairing_secret),
            short_code_hash=sha256_hex(short_code),
            expires_at=expires_at,
        )
        lan_endpoint = f"{scheme}://{get_lan_ipv4_addresses()[0]}:{port}"
        remote = get_remote_status(port, scheme)
        preferred_endpoint = str(remote["remote_url"]) if _prefer_remote_url(remote) else lan_endpoint
        qr_payload = {
            "v": 1,
            "endpoint": preferred_endpoint,
            "lan_endpoint": lan_endpoint,
            "remote_endpoint": remote.get("remote_url"),
            "ws_endpoint": _companion_ws_url(),
            "challenge_id": challenge_id,
            "pairing_secret": pairing_secret,
        }
        return {
            "challenge_id": challenge_id,
            "pairing_secret": pairing_secret,
            "short_code": short_code,
            "expires_at": expires_at,
            "qr_payload": qr_payload,
        }

    @app.get("/health")
    async def health() -> dict[str, Any]:
        adapter_status = await active_adapter.health_check()
        return {
            "status": "ok",
            "phase": 8,
            "timestamp": utc_now_iso(),
            "integration": adapter_status,
        }

    @app.get("/api/discovery")
    async def discovery() -> dict[str, Any]:
        ips = get_lan_ipv4_addresses()
        lan_url = f"{scheme}://{ips[0]}:{port}"
        remote = get_remote_status(port, scheme)
        return {
            "scheme": scheme,
            "ws_scheme": "wss" if scheme == "https" else "ws",
            "port": port,
            "lan_ips": ips,
            "recommended_url": remote.get("remote_url") if _prefer_remote_url(remote) else lan_url,
            "lan_url": lan_url,
            **remote,
        }

    @app.get("/api/sessions")
    async def list_sessions(
        _device: dict[str, Any] = Depends(_require_paired_device),
    ) -> dict[str, Any]:
        sessions = await active_adapter.list_sessions(limit=30)
        integration = await active_adapter.health_check()
        return {
            "sessions": sessions,
            "integration": integration,
            "timestamp": utc_now_iso(),
        }

    @app.get("/api/sessions/{session_id}")
    async def get_session(
        session_id: str,
        _device: dict[str, Any] = Depends(_require_paired_device),
    ) -> dict[str, Any]:
        detail = await active_adapter.get_session_detail(session_id)
        if not detail:
            raise HTTPException(status_code=404, detail="Session not found.")
        integration = await active_adapter.health_check()
        return {
            "session": detail,
            "integration": integration,
            "timestamp": utc_now_iso(),
        }

    @app.get("/api/approvals")
    async def list_approvals(
        _device: dict[str, Any] = Depends(_require_paired_device),
    ) -> dict[str, Any]:
        await _sync_approvals()
        return {
            "approvals": db.list_approvals(limit=30),
            "timestamp": utc_now_iso(),
        }

    @app.get("/api/models")
    async def list_models(
        menu: int = 1,
        _device: dict[str, Any] = Depends(_require_paired_device),
    ) -> dict[str, Any]:
        data = await active_adapter.list_models(include_menu=bool(menu))
        return {
            "current": data.get("current", ""),
            "models": data.get("models", []),
            "timestamp": utc_now_iso(),
        }

    @app.get("/api/commands")
    async def list_commands_and_skills(
        _device: dict[str, Any] = Depends(_require_paired_device),
    ) -> dict[str, Any]:
        data = await active_adapter.list_commands_and_skills()
        return {
            "commands": data.get("commands", []),
            "skills": data.get("skills", []),
            "timestamp": utc_now_iso(),
        }

    @app.get("/api/push/vapid-public-key")
    async def get_vapid_public_key(
        _device: dict[str, Any] = Depends(_require_paired_device),
    ) -> dict[str, Any]:
        return {"public_key": push_mgr.public_key_b64}

    @app.post("/api/push/subscribe")
    async def push_subscribe(
        payload: dict[str, Any],
        device: dict[str, Any] = Depends(_require_paired_device),
    ) -> dict[str, Any]:
        sub = payload.get("subscription") if isinstance(payload.get("subscription"), dict) else payload
        if not isinstance(sub, dict) or not sub.get("endpoint"):
            raise HTTPException(status_code=400, detail="Invalid push subscription.")
        try:
            validate_push_endpoint(str(sub["endpoint"]))
        except ValueError as err:
            raise HTTPException(status_code=400, detail=str(err))
        ok = db.save_push_subscription(device["device_id"], sub)
        if not ok:
            raise HTTPException(status_code=404, detail="Device not found or revoked.")
        db.add_audit("push_subscribe", "saved", device_id=device["device_id"])
        return {"ok": True}

    @app.delete("/api/push/subscribe")
    async def push_unsubscribe(
        device: dict[str, Any] = Depends(_require_paired_device),
    ) -> dict[str, Any]:
        db.clear_push_subscription(device["device_id"])
        db.add_audit("push_unsubscribe", "cleared", device_id=device["device_id"])
        return {"ok": True}

    @app.post("/api/push/test")
    async def push_test(
        device: dict[str, Any] = Depends(_require_paired_device),
    ) -> dict[str, Any]:
        _enforce_rate_limit(device["device_id"])
        subs = [s for s in db.list_push_subscriptions() if s["device_id"] == device["device_id"]]
        if not subs:
            raise HTTPException(status_code=404, detail="No active push subscription for this device.")
        res = await push_mgr.send_notification(
            subs[0]["subscription"],
            {
                "title": "Antigravity Remote",
                "body": "Background push notifications are active!",
                "approval_id": "test",
            },
        )
        if res.get("status") == "gone":
            db.clear_push_subscription(device["device_id"])
        return res

    @app.post("/api/models/select")
    async def select_model_endpoint(
        payload: dict[str, Any],
        device: dict[str, Any] = Depends(_require_paired_device),
    ) -> dict[str, Any]:
        _enforce_rate_limit(device["device_id"])
        model_name = str(payload.get("model", "")).strip()
        effort = str(payload.get("effort", "")).strip() or None
        if not model_name:
            raise HTTPException(status_code=400, detail="Missing model name.")
        result = await active_adapter.select_model(model_name, effort=effort)
        if not result.get("ok"):
            raise HTTPException(status_code=409, detail=result.get("reason", "Failed to switch model."))
        return {
            "ok": True,
            "current": result.get("current", model_name),
            "timestamp": utc_now_iso(),
        }

    @app.post("/api/sessions/{session_id}/cancel")
    async def cancel_session_endpoint(
        session_id: str,
        device: dict[str, Any] = Depends(_require_paired_device),
    ) -> dict[str, Any]:
        _enforce_rate_limit(device["device_id"])
        result = await active_adapter.cancel_session(session_id)
        db.add_audit(
            "session_cancel",
            "applied" if result.get("ok") else "ignored",
            device_id=device["device_id"],
            details={"session_id": session_id, "reason": result.get("reason")},
        )
        return {
            "ok": bool(result.get("ok")),
            "reason": result.get("reason", ""),
            "timestamp": utc_now_iso(),
        }

    @app.get("/pair", response_class=HTMLResponse)
    async def pairing_page(request: Request) -> HTMLResponse:
        _require_localhost(request)
        issued = _issue_challenge()
        devices = db.list_devices()
        html = render_pairing_html(
            qr_payload=issued["qr_payload"],
            short_code=issued["short_code"],
            expires_at=issued["expires_at"],
            devices=devices,
        )
        return HTMLResponse(content=html)

    @app.post("/api/pair/challenge")
    async def create_pair_challenge(request: Request) -> dict[str, Any]:
        _require_localhost(request)
        issued = _issue_challenge()
        db.add_audit("pair_challenge", "created", details={"challenge_id": issued["challenge_id"]})
        return issued

    @app.post("/api/pair/complete")
    async def complete_pairing(body: PairCompleteRequest, request: Request) -> dict[str, Any]:
        client_ip = request.client.host if request.client else "unknown"
        since = past_iso(PAIRING_LOCKOUT_MINUTES)
        if db.count_recent_pairing_failures(client_ip, since) >= MAX_PAIRING_FAILURES:
            db.add_audit("pair_complete", "rate_limited", details={"client_ip": client_ip})
            raise HTTPException(
                status_code=429,
                detail="Too many failed pairing attempts. Try again in 15 minutes.",
            )

        try:
            parse_public_key(body.public_key)
        except Exception:
            raise HTTPException(status_code=400, detail="Invalid public_key format.")

        matched_challenge: dict[str, Any] | None = None
        if body.challenge_id and body.pairing_secret:
            ch = db.get_challenge(body.challenge_id)
            if ch and ch["used_at"] is None and not is_expired(ch["expires_at"]):
                if constant_time_equals(sha256_hex(body.pairing_secret), ch["secret_hash"]):
                    matched_challenge = ch
        elif body.short_code:
            code_hash = sha256_hex(body.short_code.strip().upper())
            for ch in db.get_active_challenges():
                if constant_time_equals(code_hash, ch["short_code_hash"]):
                    matched_challenge = ch
                    break

        if not matched_challenge or not db.mark_challenge_used(matched_challenge["challenge_id"]):
            db.record_pairing_failure(client_ip)
            db.add_audit("pair_complete", "rejected", details={"client_ip": client_ip})
            raise HTTPException(status_code=401, detail="Invalid or expired pairing code.")

        db.clear_pairing_failures(client_ip)
        device_id = f"dev_{secrets.token_hex(8)}"
        device_token = secrets.token_urlsafe(32)
        db.insert_device(
            device_id=device_id,
            name=body.device_name.strip(),
            public_key=body.public_key,
            token_hash=sha256_hex(device_token),
        )
        db.add_audit(
            "pair_complete",
            "paired",
            device_id=device_id,
            details={"name": body.device_name.strip(), "client_ip": client_ip},
        )
        return {
            "device_id": device_id,
            "device_token": device_token,
            "server_time": utc_now_iso(),
        }

    @app.get("/api/devices")
    async def list_devices(request: Request) -> dict[str, Any]:
        _require_localhost(request)
        return {"devices": db.list_devices()}

    @app.post("/api/devices/{device_id}/revoke")
    async def revoke_device(device_id: str, request: Request) -> dict[str, Any]:
        _require_localhost(request)
        revoked = db.revoke_device(device_id)
        if not revoked:
            raise HTTPException(status_code=404, detail="Device not found or already revoked.")

        db.add_audit("device_revoke", "revoked", device_id=device_id)
        sockets = list(active_connections.pop(device_id, set()))
        for ws in sockets:
            try:
                await ws.close(code=4003, reason="Device pairing revoked")
            except Exception:
                pass
        return {"revoked": True, "device_id": device_id}

    @app.websocket("/ws")
    async def websocket_endpoint(websocket: WebSocket) -> None:
        await websocket.accept()
        try:
            auth_frame = await asyncio.wait_for(websocket.receive_json(), timeout=5.0)
        except Exception:
            await websocket.close(code=4003, reason="Authentication timeout")
            return

        if not isinstance(auth_frame, dict) or auth_frame.get("type") != "auth":
            await websocket.close(code=4003, reason="Authentication required")
            return

        device_id = str(auth_frame.get("device_id", ""))
        token = str(auth_frame.get("token", ""))
        raw_since = auth_frame.get("since_seq", 0)
        since_seq = raw_since if isinstance(raw_since, int) and not isinstance(raw_since, bool) and raw_since >= 0 else 0

        device = db.get_device(device_id) if device_id else None
        if (
            not device
            or device.get("revoked_at") is not None
            or not token
            or not constant_time_equals(sha256_hex(token), device["token_hash"])
        ):
            db.add_audit("ws_connect", "unauthorized", device_id=device_id or None)
            await websocket.close(code=4003, reason="Unauthorized or revoked device")
            return

        db.touch_device(device_id)
        active_connections.setdefault(device_id, set()).add(websocket)
        db.add_audit("ws_connect", "accepted", device_id=device_id)

        adapter_status = await active_adapter.health_check()
        await websocket.send_json(
            {
                "type": "connection_status",
                "seq": next(seq_counter),
                "timestamp": utc_now_iso(),
                "device_id": "companion",
                "payload": {
                    "companion_online": True,
                    "ide_connected": adapter_status.get("ide_connected", False),
                    "can_submit_prompt": adapter_status.get("can_submit_prompt", False),
                    "bridge_mode": adapter_status.get("bridge_mode", "unknown"),
                    "note": adapter_status.get("note", ""),
                    "transport": "lan",
                    "replay_from_seq": since_seq,
                    "authenticated_device_id": device_id,
                    "last_client_seq": device["last_client_seq"],
                    "message": "Authenticated Phase 5 WebSocket connected",
                },
            }
        )

        if since_seq > 0:
            for missed in db.get_events_since(since_seq):
                await websocket.send_json(missed)

        try:
            while True:
                data = await websocket.receive_json()
                latest_device = db.get_device(device_id)
                if not latest_device or latest_device.get("revoked_at") is not None:
                    await websocket.close(code=4003, reason="Device revoked")
                    break

                msg_type = data.get("type")
                if msg_type == "ping":
                    await websocket.send_json(
                        {
                            "type": "pong",
                            "seq": next(seq_counter),
                            "timestamp": utc_now_iso(),
                            "device_id": "companion",
                            "payload": {},
                        }
                    )
                    continue

                seq = data.get("seq")
                timestamp = data.get("timestamp")
                msg_device_id = data.get("device_id")
                payload = data.get("payload")
                sig = data.get("sig")

                if (
                    not isinstance(msg_type, str)
                    or isinstance(seq, bool)
                    or not isinstance(seq, int)
                    or seq < 1
                    or not isinstance(timestamp, str)
                    or msg_device_id != device_id
                    or not isinstance(payload, dict)
                    or not isinstance(sig, str)
                ):
                    await websocket.send_json(
                        {
                            "type": "connection_status",
                            "seq": next(seq_counter),
                            "timestamp": utc_now_iso(),
                            "device_id": "companion",
                            "payload": {"error": "malformed_envelope"},
                        }
                    )
                    continue

                if not is_timestamp_within_window(timestamp):
                    db.add_audit("ws_message", "stale_timestamp", device_id=device_id)
                    await websocket.send_json(
                        {
                            "type": "connection_status",
                            "seq": next(seq_counter),
                            "timestamp": utc_now_iso(),
                            "device_id": "companion",
                            "payload": {"error": "stale_timestamp", "ack_seq": seq},
                        }
                    )
                    continue

                if not verify_device_signature(
                    public_key_b64=latest_device["public_key"],
                    signature_b64=sig,
                    msg_type=msg_type,
                    seq=seq,
                    timestamp=timestamp,
                    device_id=device_id,
                    payload=payload,
                ):
                    db.add_audit("ws_message", "invalid_signature", device_id=device_id)
                    await websocket.send_json(
                        {
                            "type": "connection_status",
                            "seq": next(seq_counter),
                            "timestamp": utc_now_iso(),
                            "device_id": "companion",
                            "payload": {"error": "invalid_signature", "ack_seq": seq},
                        }
                    )
                    continue

                if not db.update_client_seq_if_newer(device_id, seq):
                    db.add_audit(
                        "ws_message",
                        "replay_rejected",
                        device_id=device_id,
                        details={"seq": seq},
                    )
                    await websocket.send_json(
                        {
                            "type": "connection_status",
                            "seq": next(seq_counter),
                            "timestamp": utc_now_iso(),
                            "device_id": "companion",
                            "payload": {"error": "replay_rejected", "ack_seq": seq},
                        }
                    )
                    continue

                if msg_type in {"prompt_submit", "approval_response"} and not action_limiter.allow(device_id):
                    db.add_audit("rate_limit", "ws_blocked", device_id=device_id, details={"type": msg_type})
                    await websocket.send_json(
                        {
                            "type": "connection_status",
                            "seq": next(seq_counter),
                            "timestamp": utc_now_iso(),
                            "device_id": "companion",
                            "payload": {"error": "rate_limited", "ack_seq": seq},
                        }
                    )
                    continue

                if msg_type == "prompt_submit":
                    target_session_id = str(payload.get("session_id", ""))
                    prompt_text = str(payload.get("text", ""))
                    client_msg_id = str(payload.get("client_msg_id", ""))
                    res = await active_adapter.submit_prompt(target_session_id, prompt_text)
                    db.add_audit(
                        "prompt_submit",
                        "accepted" if res.get("accepted") else "rejected",
                        device_id=device_id,
                        details={
                            "session_id": target_session_id,
                            "accepted": res.get("accepted"),
                            "reason": res.get("reason"),
                        },
                    )
                    await websocket.send_json(
                        {
                            "type": "session_update",
                            "seq": next(seq_counter),
                            "timestamp": utc_now_iso(),
                            "device_id": "companion",
                            "payload": {
                                "session_id": target_session_id,
                                "prompt_ack": {
                                    "client_msg_id": client_msg_id,
                                    "accepted": bool(res.get("accepted")),
                                    "method": res.get("method"),
                                    "reason": res.get("reason") or res.get("note", ""),
                                    "text": prompt_text,
                                },
                            },
                        }
                    )
                    continue

                if msg_type == "approval_response":
                    approval_id = str(payload.get("approval_id", ""))
                    decision = str(payload.get("decision", ""))
                    if decision not in {"approve", "reject"}:
                        await websocket.send_json(
                            {
                                "type": "approval_request",
                                "seq": next(seq_counter),
                                "timestamp": utc_now_iso(),
                                "device_id": "companion",
                                "payload": {
                                    "approval_id": approval_id,
                                    "status": "invalid",
                                    "stale_decision": True,
                                    "reason": "Decision must be approve or reject.",
                                },
                            }
                        )
                        continue

                    lock = approval_locks.setdefault(approval_id, asyncio.Lock())
                    async with lock:
                        apr = db.get_approval(approval_id)

                        if not apr:
                            await websocket.send_json(
                                {
                                    "type": "approval_request",
                                    "seq": next(seq_counter),
                                    "timestamp": utc_now_iso(),
                                    "device_id": "companion",
                                    "payload": {
                                        "approval_id": approval_id,
                                        "status": "not_found",
                                        "stale_decision": True,
                                        "reason": "Approval request not found.",
                                    },
                                }
                            )
                            continue

                        if apr["status"] != "pending":
                            db.add_audit(
                                "approval_response",
                                "stale_ignored",
                                device_id=device_id,
                                details={"approval_id": approval_id, "current_status": apr["status"]},
                            )
                            await websocket.send_json(
                                {
                                    "type": "approval_request",
                                    "seq": next(seq_counter),
                                    "timestamp": utc_now_iso(),
                                    "device_id": "companion",
                                    "payload": {
                                        "approval_id": apr["approval_id"],
                                        "session_id": apr["session_id"],
                                        "action_type": apr["action_type"],
                                        "title": apr["title"],
                                        "context": apr["context"],
                                        "expires_at": apr["expires_at"],
                                        "created_at": apr["created_at"],
                                        "status": apr["status"],
                                        "stale_decision": True,
                                        "reason": f"Already {apr['status'].replace('_', ' ')}; stale decision was not applied.",
                                    },
                                }
                            )
                            continue

                        if is_expired(apr["expires_at"]):
                            db.resolve_approval_status(approval_id, "expired")
                            db.add_audit(
                                "approval_response",
                                "expired_ignored",
                                device_id=device_id,
                                details={"approval_id": approval_id},
                            )
                            await _emit_event(
                                "approval_request",
                                {
                                    "approval_id": apr["approval_id"],
                                    "session_id": apr["session_id"],
                                    "action_type": apr["action_type"],
                                    "title": apr["title"],
                                    "context": apr["context"],
                                    "expires_at": apr["expires_at"],
                                    "created_at": apr["created_at"],
                                    "status": "expired",
                                    "stale_decision": True,
                                    "reason": "Approval request expired before decision arrived.",
                                },
                                session_id=apr["session_id"],
                            )
                            continue

                        res = await active_adapter.resolve_approval(
                            apr["session_id"],
                            approval_id,
                            decision,
                            fingerprint=apr["fingerprint"],
                        )
                        final_status = str(res.get("status") or ("approved" if decision == "approve" else "rejected"))
                        if final_status in {"approved", "rejected", "resolved_elsewhere", "expired"}:
                            db.resolve_approval_status(
                                approval_id,
                                final_status,
                                resolved_by_device_id=device_id if res.get("applied") else None,
                            )
                        db.add_audit(
                            "approval_response",
                            final_status,
                            device_id=device_id,
                            details={
                                "approval_id": approval_id,
                                "decision": decision,
                                "applied": res.get("applied"),
                                "reason": res.get("reason"),
                            },
                        )
                        await _emit_event(
                            "approval_request",
                            {
                                "approval_id": apr["approval_id"],
                                "session_id": apr["session_id"],
                                "action_type": apr["action_type"],
                                "title": apr["title"],
                                "context": apr["context"],
                                "expires_at": apr["expires_at"],
                                "created_at": apr["created_at"],
                                "status": final_status,
                                "applied": bool(res.get("applied")),
                                "stale_decision": final_status in {"resolved_elsewhere", "expired"},
                                "reason": res.get("reason") or res.get("button_clicked") or "",
                            },
                            session_id=apr["session_id"],
                        )
                    continue

                await websocket.send_json(
                    {
                        "type": "connection_status",
                        "seq": next(seq_counter),
                        "timestamp": utc_now_iso(),
                        "device_id": "companion",
                        "payload": {
                            "companion_online": True,
                            "ide_connected": adapter_status.get("ide_connected", False),
                            "can_submit_prompt": adapter_status.get("can_submit_prompt", False),
                            "verified": True,
                            "ack_type": msg_type,
                            "ack_seq": seq,
                            "message": "Signed message verified by companion",
                        },
                    }
                )
        except WebSocketDisconnect:
            pass
        finally:
            if device_id in active_connections:
                active_connections[device_id].discard(websocket)

    # Serve built mobile PWA when present
    mobile_dist = Path(__file__).resolve().parent.parent.parent / "mobile" / "dist"
    if mobile_dist.is_dir():
        dist_root = mobile_dist.resolve()
        assets_dir = dist_root / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        async def spa_fallback(full_path: str) -> FileResponse:
            candidate = (dist_root / full_path).resolve()
            if full_path and candidate.is_file() and candidate.is_relative_to(dist_root):
                return FileResponse(candidate)
            return FileResponse(dist_root / "index.html")

    return app


app = create_app()
