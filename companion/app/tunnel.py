from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
from typing import Any


def _find_tailscale_bin() -> str | None:
    ts_bin = shutil.which("tailscale")
    if ts_bin:
        return ts_bin
    for candidate in (
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Tailscale" / "tailscale.exe",
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Tailscale" / "tailscale.exe",
    ):
        if candidate.is_file():
            return str(candidate)
    return None


def _detect_tailscale_serve_url(ts_bin: str, dns_name: str, local_port: int) -> str | None:
    if not dns_name:
        return None
    try:
        proc = subprocess.run(
            [ts_bin, "serve", "status", "--json"],
            capture_output=True,
            text=True,
            timeout=1.5,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return None
        data = json.loads(proc.stdout)
        web = data.get("Web") or {}
        if not isinstance(web, dict):
            return None
        port_token = f":{local_port}"
        for host_port, cfg in web.items():
            handlers = (cfg or {}).get("Handlers") or {}
            proxies = [str((h or {}).get("Proxy", "")) for h in handlers.values() if isinstance(h, dict)]
            if any(port_token in p for p in proxies):
                if ":" in str(host_port):
                    host, srv_port = str(host_port).rsplit(":", 1)
                    if srv_port == "443":
                        return f"https://{host}"
                    return f"https://{host}:{srv_port}"
                return f"https://{host_port}"
    except Exception:
        return None
    return None


def _detect_tailscale(local_port: int = 8765) -> dict[str, Any] | None:
    if os.environ.get("AG_REMOTE_DISABLE_TUNNEL_PROBE") == "1":
        return None
    ts_bin = _find_tailscale_bin()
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
        ips = [str(ip) for ip in (self_node.get("TailscaleIPs") or [])]
        serve_url = _detect_tailscale_serve_url(ts_bin, dns_name, local_port)
        return {
            "provider": "tailscale",
            "dns_name": dns_name,
            "ips": ips,
            "serve_url": serve_url,
        }
    except Exception:
        return None


def get_remote_status(port: int, scheme: str) -> dict[str, Any]:
    """Return configured or detected off-LAN tunnel status (Tailscale or manual override)."""
    public_url = os.environ.get("AG_REMOTE_PUBLIC_URL", "").strip().rstrip("/")
    if public_url:
        provider = "tailscale" if ".ts.net" in public_url.lower() else "manual"
        return {
            "remote_available": True,
            "tunnel_mode": provider,
            "remote_url": public_url,
            "ws_remote_url": public_url.replace("https://", "wss://").replace("http://", "ws://"),
        }

    ts = _detect_tailscale(local_port=port)
    if ts:
        serve_url = ts.get("serve_url")
        if serve_url:
            return {
                "remote_available": True,
                "tunnel_mode": "tailscale",
                "serve_active": True,
                "remote_url": serve_url,
                "ws_remote_url": serve_url.replace("https://", "wss://").replace("http://", "ws://"),
                "tailscale_ips": ts["ips"],
            }
        # Without Tailscale Serve (443), connect directly to Tailscale IP (or DNS) on companion port
        ipv4 = next((ip for ip in ts["ips"] if "." in ip), None)
        host = ipv4 or ts["dns_name"] or (ts["ips"][0] if ts["ips"] else "")
        if host:
            remote_url = f"{scheme}://{host}:{port}"
            return {
                "remote_available": True,
                "tunnel_mode": "tailscale",
                "serve_active": False,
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
