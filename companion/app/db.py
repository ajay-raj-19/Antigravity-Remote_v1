from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
from typing import Any, Iterator


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def default_db_path() -> Path:
    env_path = os.environ.get("AG_REMOTE_DB_PATH")
    if env_path:
        return Path(env_path)
    return Path(__file__).resolve().parent.parent / "data" / "companion.db"


class CompanionDB:
    """Isolated SQLite persistence for paired devices, challenges, and audit logs."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or default_db_path()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=5.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        conn.execute("PRAGMA busy_timeout=5000;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS devices (
                    device_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    public_key TEXT NOT NULL,
                    token_hash TEXT NOT NULL,
                    paired_at TEXT NOT NULL,
                    last_seen_at TEXT,
                    revoked_at TEXT,
                    last_client_seq INTEGER NOT NULL DEFAULT 0,
                    push_subscription_json TEXT
                );

                CREATE TABLE IF NOT EXISTS pairing_challenges (
                    challenge_id TEXT PRIMARY KEY,
                    secret_hash TEXT NOT NULL,
                    short_code_hash TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    used_at TEXT
                );

                CREATE TABLE IF NOT EXISTS audit_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    device_id TEXT,
                    action TEXT NOT NULL,
                    outcome TEXT NOT NULL,
                    details_json TEXT
                );

                CREATE TABLE IF NOT EXISTS pairing_failures (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    client_ip TEXT NOT NULL,
                    failed_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS approvals (
                    approval_id TEXT PRIMARY KEY,
                    fingerprint TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    action_type TEXT NOT NULL,
                    title TEXT NOT NULL,
                    context_json TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    resolved_at TEXT,
                    resolved_by_device_id TEXT
                );

                CREATE TABLE IF NOT EXISTS event_log (
                    server_seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_type TEXT NOT NULL,
                    session_id TEXT,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )
            cols = {
                r["name"] for r in conn.execute("PRAGMA table_info(devices)").fetchall()
            }
            if "push_subscription_json" not in cols:
                conn.execute("ALTER TABLE devices ADD COLUMN push_subscription_json TEXT")

    def create_challenge(
        self,
        challenge_id: str,
        secret_hash: str,
        short_code_hash: str,
        expires_at: str,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO pairing_challenges (challenge_id, secret_hash, short_code_hash, expires_at)
                VALUES (?, ?, ?, ?)
                """,
                (challenge_id, secret_hash, short_code_hash, expires_at),
            )

    def get_active_challenges(self) -> list[dict[str, Any]]:
        now = utc_now_iso()
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM pairing_challenges
                WHERE used_at IS NULL AND expires_at > ?
                ORDER BY expires_at DESC
                """,
                (now,),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_challenge(self, challenge_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM pairing_challenges WHERE challenge_id = ?",
                (challenge_id,),
            ).fetchone()
            return dict(row) if row else None

    def mark_challenge_used(self, challenge_id: str) -> bool:
        now = utc_now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE pairing_challenges
                SET used_at = ?
                WHERE challenge_id = ? AND used_at IS NULL
                """,
                (now, challenge_id),
            )
            return cur.rowcount == 1

    def insert_device(
        self,
        device_id: str,
        name: str,
        public_key: str,
        token_hash: str,
    ) -> None:
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO devices (device_id, name, public_key, token_hash, paired_at, last_seen_at, last_client_seq)
                VALUES (?, ?, ?, ?, ?, ?, 0)
                """,
                (device_id, name, public_key, token_hash, now, now),
            )

    def get_device(self, device_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM devices WHERE device_id = ?", (device_id,)
            ).fetchone()
            return dict(row) if row else None

    def list_devices(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT device_id, name, paired_at, last_seen_at, revoked_at, last_client_seq
                FROM devices
                ORDER BY paired_at DESC
                """
            ).fetchall()
            return [dict(r) for r in rows]

    def revoke_device(self, device_id: str) -> bool:
        now = utc_now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE devices SET revoked_at = ?
                WHERE device_id = ? AND revoked_at IS NULL
                """,
                (now, device_id),
            )
            return cur.rowcount == 1

    def update_client_seq_if_newer(self, device_id: str, seq: int) -> bool:
        now = utc_now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE devices
                SET last_client_seq = ?, last_seen_at = ?
                WHERE device_id = ? AND revoked_at IS NULL AND last_client_seq < ?
                """,
                (seq, now, device_id, seq),
            )
            return cur.rowcount == 1

    def touch_device(self, device_id: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE devices SET last_seen_at = ? WHERE device_id = ?",
                (utc_now_iso(), device_id),
            )

    def record_pairing_failure(self, client_ip: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO pairing_failures (client_ip, failed_at) VALUES (?, ?)",
                (client_ip, utc_now_iso()),
            )

    def count_recent_pairing_failures(self, client_ip: str, since_iso: str) -> int:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT COUNT(*) AS cnt FROM pairing_failures
                WHERE client_ip = ? AND failed_at > ?
                """,
                (client_ip, since_iso),
            ).fetchone()
            return int(row["cnt"]) if row else 0

    def clear_pairing_failures(self, client_ip: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM pairing_failures WHERE client_ip = ?", (client_ip,))

    def add_audit(
        self,
        action: str,
        outcome: str,
        device_id: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO audit_log (timestamp, device_id, action, outcome, details_json)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    utc_now_iso(),
                    device_id,
                    action,
                    outcome,
                    json.dumps(details or {}, separators=(",", ":")),
                ),
            )

    def create_approval(
        self,
        approval_id: str,
        fingerprint: str,
        session_id: str,
        action_type: str,
        title: str,
        context: dict[str, Any],
        expires_at: str,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        ctx_json = json.dumps(context, separators=(",", ":"))
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO approvals (
                    approval_id, fingerprint, session_id, action_type, title,
                    context_json, status, created_at, expires_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'pending', ?, ?)
                """,
                (approval_id, fingerprint, session_id, action_type, title, ctx_json, now, expires_at),
            )
        return self.get_approval(approval_id)  # type: ignore[return-value]

    def get_approval(self, approval_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM approvals WHERE approval_id = ?", (approval_id,)
            ).fetchone()
            if not row:
                return None
            d = dict(row)
            d["context"] = json.loads(d.pop("context_json", "{}"))
            return d

    def get_pending_approval_by_fingerprint(self, fingerprint: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM approvals WHERE fingerprint = ? AND status = 'pending'",
                (fingerprint,),
            ).fetchone()
            if not row:
                return None
            d = dict(row)
            d["context"] = json.loads(d.pop("context_json", "{}"))
            return d

    def list_approvals(self, limit: int = 30) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM approvals ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
            out: list[dict[str, Any]] = []
            for r in rows:
                d = dict(r)
                d["context"] = json.loads(d.pop("context_json", "{}"))
                out.append(d)
            return out

    def list_pending_approvals(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM approvals WHERE status = 'pending' ORDER BY created_at DESC"
            ).fetchall()
            out: list[dict[str, Any]] = []
            for r in rows:
                d = dict(r)
                d["context"] = json.loads(d.pop("context_json", "{}"))
                out.append(d)
            return out

    def resolve_approval_status(
        self,
        approval_id: str,
        new_status: str,
        resolved_by_device_id: str | None = None,
    ) -> bool:
        now = utc_now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE approvals
                SET status = ?, resolved_at = ?, resolved_by_device_id = ?
                WHERE approval_id = ? AND status = 'pending'
                """,
                (new_status, now, resolved_by_device_id, approval_id),
            )
            return cur.rowcount == 1

    def append_event(
        self, event_type: str, payload: dict[str, Any], session_id: str | None = None
    ) -> int:
        now = utc_now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO event_log (event_type, session_id, payload_json, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (event_type, session_id, json.dumps(payload, separators=(",", ":")), now),
            )
            return int(cur.lastrowid or 0)

    def save_push_subscription(self, device_id: str, subscription: dict[str, Any]) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE devices
                SET push_subscription_json = ?
                WHERE device_id = ? AND revoked_at IS NULL
                """,
                (json.dumps(subscription, separators=(",", ":")), device_id),
            )
            return cur.rowcount == 1

    def clear_push_subscription(self, device_id: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE devices SET push_subscription_json = NULL WHERE device_id = ?",
                (device_id,),
            )

    def list_push_subscriptions(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT device_id, push_subscription_json
                FROM devices
                WHERE revoked_at IS NULL AND push_subscription_json IS NOT NULL
                """
            ).fetchall()
            out: list[dict[str, Any]] = []
            for r in rows:
                try:
                    sub = json.loads(r["push_subscription_json"])
                    if isinstance(sub, dict) and sub.get("endpoint"):
                        out.append({"device_id": r["device_id"], "subscription": sub})
                except Exception:
                    continue
            return out

    def get_events_since(self, since_seq: int, limit: int = 100) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT server_seq, event_type, session_id, payload_json, created_at
                FROM event_log
                WHERE server_seq > ?
                ORDER BY server_seq ASC
                LIMIT ?
                """,
                (since_seq, limit),
            ).fetchall()
            return [
                {
                    "type": r["event_type"],
                    "seq": int(r["server_seq"]),
                    "timestamp": r["created_at"],
                    "device_id": "companion",
                    "payload": json.loads(r["payload_json"]),
                }
                for r in rows
            ]
