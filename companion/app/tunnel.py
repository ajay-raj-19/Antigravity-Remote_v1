from __future__ import annotations

import json
import os
import shutil
import subprocess
from typing import Any


def _detect_tailscale() -> dict[str, Any] | None:
    if os.environ.get("AG_REMOTE_DISABLE_TUNNEL_PROBE") == "1":
        return None
    ts_bin = shutil.which("tailscale")
    if not ts_bin:
        return None
    try:
        proc = subprocess.run(
            [ts_bin, "status", "--json"],
            capture_output=True,
            text=True,
            timeout=1.5,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return None
        data = json.loads(proc.stdout)
        self_node = data.get("Self") or {}
        if not self_node.get("Online"):
            return None
        dns_name = str(self_node.get("DNSName", "")).rstrip(".")
        ips = self_node.get("TailscaleIPs") or []
        return {
            "provider": "tailscale",
            "dns_name": dns_name,
            "ips": [str(ip) for ip in ips],
        }
    except Exception:
        return None


def get_remote_status(port: int, scheme: str) -> dict[str, Any]:
    """Return configured or detected off-LAN tunnel status (Cloudflare Tunnel or Tailscale)."""
    public_url = os.environ.get("AG_REMOTE_PUBLIC_URL", "").strip().rstrip("/")
    if public_url:
        provider = "cloudflare" if "trycloudflare.com" in public_url or os.environ.get("AG_REMOTE_TUNNEL_PROVIDER") == "cloudflare" else "tunnel"
        return {
            "remote_available": True,
            "tunnel_mode": provider,
            "remote_url": public_url,
            "ws_remote_url": public_url.replace("https://", "wss://").replace("http://", "ws://"),
        }

    ts = _detect_tailscale()
    if ts:
        host = ts["dns_name"] or (ts["ips"][0] if ts["ips"] else "")
        if host:
            remote_url = f"{scheme}://{host}:{port}"
            return {
                "remote_available": True,
                "tunnel_mode": "tailscale",
                "remote_url": remote_url,
                "ws_remote_url": remote_url.replace("https://", "wss://").replace("http://", "ws://"),
                "tailscale_ips": ts["ips"],
            }

    return {
        "remote_available": False,
        "tunnel_mode": "lan_only",
        "remote_url": None,
        "ws_remote_url": None,
    }
