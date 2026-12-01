from __future__ import annotations

import html
import io
import json
import qrcode
import qrcode.image.svg


def render_qr_svg(payload: dict) -> str:
    data = json.dumps(payload, separators=(",", ":"))
    img = qrcode.make(data, image_factory=qrcode.image.svg.SvgPathImage)
    buf = io.BytesIO()
    img.save(buf)
    return buf.getvalue().decode("utf-8")


def render_pairing_html(
    qr_payload: dict,
    short_code: str,
    expires_at: str,
    devices: list[dict],
) -> str:
    svg = render_qr_svg(qr_payload)
    safe_endpoint = html.escape(str(qr_payload["endpoint"]), quote=True)
    safe_short_code = html.escape(str(short_code), quote=True)
    safe_expires = html.escape(str(expires_at), quote=True)
    rows_html = ""
    for d in devices:
        safe_name = html.escape(str(d["name"]), quote=True)
        safe_id = html.escape(str(d["device_id"]), quote=True)
        safe_status = html.escape(
            f"Revoked ({d['revoked_at']})" if d.get("revoked_at") else "Active",
            quote=True,
        )
        btn = (
            ""
            if d.get("revoked_at")
            else f'<button class="revoke-btn" data-device-id="{safe_id}">Revoke</button>'
        )
        rows_html += (
            f"<tr><td>{safe_name}</td><td><code>{safe_id}</code></td>"
            f"<td>{int(d['last_client_seq'])}</td><td>{safe_status}</td><td>{btn}</td></tr>"
        )
    if not rows_html:
        rows_html = '<tr><td colspan="5">No devices paired yet.</td></tr>'

    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>Antigravity Remote — Pair Phone</title>
  <style>
    body {{ font-family: system-ui, sans-serif; background: #0b1120; color: #f8fafc; max-width: 720px; margin: 32px auto; padding: 0 16px; }}
    .card {{ background: #111827; border: 1px solid #1e293b; border-radius: 12px; padding: 20px; margin-bottom: 20px; }}
    .qr-box {{ background: #ffffff; padding: 16px; border-radius: 12px; display: inline-block; }}
    code {{ background: #1e293b; padding: 2px 6px; border-radius: 4px; }}
    .code-big {{ font-size: 2rem; letter-spacing: 0.25em; font-weight: 700; color: #38bdf8; }}
    table {{ width: 100%; border-collapse: collapse; margin-top: 12px; }}
    th, td {{ text-align: left; padding: 8px; border-bottom: 1px solid #1e293b; font-size: 0.9rem; }}
    button {{ background: #ef4444; color: #fff; border: none; padding: 6px 12px; border-radius: 6px; cursor: pointer; }}
    .refresh-btn {{ background: #0284c7; }}
  </style>
</head>
<body>
  <div class="card">
    <h1>Antigravity Remote — Device Pairing</h1>
    <p>Open the PWA on your Android phone (<code>{safe_endpoint}</code>) → <strong>Settings → Pair Device</strong> and scan this QR code or enter the short code:</p>
    <div class="qr-box">{svg}</div>
    <p>Short Code (expires {safe_expires}):</p>
    <div class="code-big">{safe_short_code}</div>
    <p><button class="refresh-btn" id="refresh-code-btn">Generate Fresh Code</button></p>
  </div>
  <div class="card">
    <h2>Paired Devices</h2>
    <table>
      <thead><tr><th>Name</th><th>Device ID</th><th>Last Seq</th><th>Status</th><th>Action</th></tr></thead>
      <tbody>{rows_html}</tbody>
    </table>
  </div>
  <script>
    document.getElementById('refresh-code-btn')?.addEventListener('click', () => location.reload());
    document.querySelectorAll('.revoke-btn').forEach((btn) => {{
      btn.addEventListener('click', async () => {{
        const id = btn.getAttribute('data-device-id');
        if (!id) return;
        await fetch('/api/devices/' + encodeURIComponent(id) + '/revoke', {{ method: 'POST' }});
        location.reload();
      }});
    }});
  </script>
</body>
</html>"""
