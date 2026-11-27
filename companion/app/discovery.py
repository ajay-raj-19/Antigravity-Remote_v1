from __future__ import annotations

import ipaddress
import socket
from zeroconf import ServiceInfo, Zeroconf


def get_lan_ipv4_addresses() -> list[str]:
    """Return non-loopback, non-link-local IPv4 addresses on this host."""
    ips: list[str] = []
    try:
        # Primary outbound interface IP
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            primary = s.getsockname()[0]
            if primary and not primary.startswith("127.") and not primary.startswith("169.254."):
                ips.append(primary)
    except OSError:
        pass

    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            ip = info[4][0]
            addr = ipaddress.ip_address(ip)
            if not addr.is_loopback and not addr.is_link_local and ip not in ips:
                ips.append(ip)
    except OSError:
        pass

    return ips or ["127.0.0.1"]


class MdnsAdvertiser:
    """Advertises _antigravity-remote._tcp.local. on the local LAN."""

    def __init__(self, port: int = 8765, scheme: str = "http") -> None:
        self.port = port
        self.scheme = scheme
        self._zc: Zeroconf | None = None
        self._info: ServiceInfo | None = None

    def start(self) -> None:
        try:
            ips = get_lan_ipv4_addresses()
            host = socket.gethostname()
            self._info = ServiceInfo(
                "_antigravity-remote._tcp.local.",
                f"Antigravity Remote ({host})._antigravity-remote._tcp.local.",
                addresses=[socket.inet_aton(ip) for ip in ips],
                port=self.port,
                properties={"scheme": self.scheme, "version": "0.2.0"},
                server=f"{host}.local.",
            )
            self._zc = Zeroconf()
            self._zc.register_service(self._info)
        except Exception:
            # Non-fatal if mDNS is restricted on current network interface
            self._zc = None
            self._info = None

    def stop(self) -> None:
        if self._zc and self._info:
            try:
                self._zc.unregister_service(self._info)
                self._zc.close()
            except Exception:
                pass
        self._zc = None
        self._info = None
