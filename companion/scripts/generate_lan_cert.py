"""Generate a local LAN CA and server TLS certificate for Antigravity Remote."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import ipaddress
from pathlib import Path
import sys

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.discovery import get_lan_ipv4_addresses  # noqa: E402
from app.tunnel import _detect_tailscale  # noqa: E402


def main() -> None:
    certs_dir = Path(__file__).resolve().parent.parent / "certs"
    certs_dir.mkdir(parents=True, exist_ok=True)

    now = datetime.now(timezone.utc)
    ca_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Antigravity Remote Local CA")])
    ca_cert = (
        x509.CertificateBuilder()
        .subject_name(ca_name)
        .issuer_name(ca_name)
        .public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=1825))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=False,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=True,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .sign(ca_key, hashes.SHA256())
    )

    srv_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    srv_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Antigravity Remote Companion")])
    lan_ips = get_lan_ipv4_addresses()
    san_entries: list[x509.GeneralName] = [
        x509.DNSName("localhost"),
        x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
    ]
    seen_ips = {"127.0.0.1"}
    for ip in lan_ips:
        if ip not in seen_ips:
            seen_ips.add(ip)
            san_entries.append(x509.IPAddress(ipaddress.ip_address(ip)))

    ts = _detect_tailscale()
    ts_sans: list[str] = []
    if ts:
        if ts.get("dns_name"):
            san_entries.append(x509.DNSName(str(ts["dns_name"])))
            ts_sans.append(str(ts["dns_name"]))
        for ip in ts.get("ips") or []:
            if ip not in seen_ips:
                try:
                    san_entries.append(x509.IPAddress(ipaddress.ip_address(ip)))
                    seen_ips.add(ip)
                    ts_sans.append(ip)
                except ValueError:
                    pass

    srv_cert = (
        x509.CertificateBuilder()
        .subject_name(srv_name)
        .issuer_name(ca_name)
        .public_key(srv_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=825))
        .add_extension(x509.SubjectAlternativeName(san_entries), critical=False)
        .sign(ca_key, hashes.SHA256())
    )

    (certs_dir / "ca.pem").write_bytes(ca_cert.public_bytes(serialization.Encoding.PEM))
    (certs_dir / "cert.pem").write_bytes(srv_cert.public_bytes(serialization.Encoding.PEM))
    (certs_dir / "key.pem").write_bytes(
        srv_key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )

    print(f"Generated LAN TLS certs in: {certs_dir}")
    print(f"SAN IPs: 127.0.0.1, {', '.join(lan_ips)}")
    print(f"Optional Android CA cert to install for green HTTPS: {certs_dir / 'ca.pem'}")


if __name__ == "__main__":
    main()
