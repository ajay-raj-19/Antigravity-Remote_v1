import { FormEvent, useEffect, useRef, useState } from 'react';
import jsQR from 'jsqr';
import { useCompanion } from '../lib/CompanionContext';

interface QrPayload {
  v: number;
  endpoint: string;
  challenge_id: string;
  pairing_secret: string;
}

export default function SettingsPage() {
  const {
    auth,
    connectionState,
    lastEvent,
    lastError,
    theme,
    toggleTheme,
    pushSupported,
    pushEnabled,
    enablePushNotifications,
    disablePushNotifications,
    sendTestPush,
    discoveryInfo,
    switchCompanionUrl,
    pairWithChallenge,
    sendSignedPing,
    unpairLocally,
  } = useCompanion();

  const [companionUrl, setCompanionUrl] = useState(() => window.location.origin);
  const [shortCode, setShortCode] = useState('');
  const [deviceName, setDeviceName] = useState('Android Phone');
  const [endpointDraft, setEndpointDraft] = useState(() => auth?.companionUrl || window.location.origin);
  const [busy, setBusy] = useState(false);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [scanning, setScanning] = useState(false);

  const videoRef = useRef<HTMLVideoElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const streamRef = useRef<MediaStream | null>(null);

  const stopCamera = () => {
    setScanning(false);
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((t) => t.stop());
      streamRef.current = null;
    }
  };

  useEffect(() => {
    return () => stopCamera();
  }, []);

  const startQrScan = async () => {
    setStatusMsg(null);
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: 'environment' },
      });
      streamRef.current = stream;
      setScanning(true);

      requestAnimationFrame(() => {
        if (videoRef.current) {
          videoRef.current.srcObject = stream;
          void videoRef.current.play();
        }
      });

      const tick = () => {
        if (!streamRef.current || !videoRef.current || !canvasRef.current) return;
        const video = videoRef.current;
        if (video.readyState === video.HAVE_ENOUGH_DATA) {
          const canvas = canvasRef.current;
          canvas.width = video.videoWidth;
          canvas.height = video.videoHeight;
          const ctx = canvas.getContext('2d');
          if (ctx) {
            ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
            const img = ctx.getImageData(0, 0, canvas.width, canvas.height);
            const code = jsQR(img.data, img.width, img.height);
            if (code?.data) {
              try {
                const parsed = JSON.parse(code.data) as QrPayload;
                if (parsed.endpoint && parsed.challenge_id && parsed.pairing_secret) {
                  stopCamera();
                  setCompanionUrl(parsed.endpoint);
                  setBusy(true);
                  void pairWithChallenge({
                    companionUrl: parsed.endpoint,
                    challengeId: parsed.challenge_id,
                    pairingSecret: parsed.pairing_secret,
                    deviceName,
                  })
                    .then(() => setStatusMsg('Paired via QR code!'))
                    .catch((e) => setStatusMsg(String(e)))
                    .finally(() => setBusy(false));
                  return;
                }
              } catch {
                // Ignore non-Antigravity QR codes
              }
            }
          }
        }
        requestAnimationFrame(tick);
      };
      requestAnimationFrame(tick);
    } catch (err) {
      setStatusMsg(`Camera unavailable: ${String(err)}. Use the short code below.`);
      stopCamera();
    }
  };

  const handleManualPair = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setStatusMsg(null);
    try {
      await pairWithChallenge({
        companionUrl,
        shortCode,
        deviceName,
      });
      setShortCode('');
      setStatusMsg('Device paired and WebSocket connected!');
    } catch (err) {
      setStatusMsg(String(err));
    } finally {
      setBusy(false);
    }
  };

  const handlePing = async () => {
    setStatusMsg(null);
    try {
      const seq = await sendSignedPing();
      setStatusMsg(`Sent signed ping (seq=${seq})`);
    } catch (err) {
      setStatusMsg(String(err));
    }
  };

  return (
    <div className="stack">
      {!window.isSecureContext && (
        <section className="card warn-card">
          <h2>HTTPS Required for WebCrypto &amp; PWA</h2>
          <p className="muted">
            Current origin is not a secure context. Open the companion via <code>https://</code> on
            LAN (or <code>http://localhost</code>) so key generation works.
          </p>
        </section>
      )}

      {!auth || connectionState === 'revoked' ? (
        <section className="card">
          <h2>{connectionState === 'revoked' ? 'Device Revoked — Re-Pair' : 'Pair This Phone'}</h2>
          <p className="muted">
            On your laptop, open <code>http://localhost:8765/pair</code> (or <code>https://...</code>)
            to view the QR code and 6-character short code.
          </p>

          <div className="btn-row">
            {!scanning ? (
              <button type="button" className="btn primary" onClick={startQrScan} disabled={busy}>
                Scan Pairing QR
              </button>
            ) : (
              <button type="button" className="btn danger" onClick={stopCamera}>
                Stop Camera
              </button>
            )}
          </div>

          {scanning && (
            <div className="scanner-box">
              <video ref={videoRef} playsInline muted className="scanner-video" />
              <canvas ref={canvasRef} hidden />
            </div>
          )}

          <form onSubmit={handleManualPair} className="form-stack">
            <label className="field">
              <span>Companion URL</span>
              <input
                type="url"
                value={companionUrl}
                onChange={(e) => setCompanionUrl(e.target.value)}
                placeholder="https://192.168.1.42:8765"
                required
              />
            </label>
            <label className="field">
              <span>6-Character Short Code</span>
              <input
                type="text"
                value={shortCode}
                onChange={(e) => setShortCode(e.target.value.toUpperCase())}
                placeholder="ABC123"
                maxLength={12}
                required
              />
            </label>
            <label className="field">
              <span>Device Name</span>
              <input
                type="text"
                value={deviceName}
                onChange={(e) => setDeviceName(e.target.value)}
                required
              />
            </label>
            <button type="submit" className="btn primary" disabled={busy}>
              {busy ? 'Pairing…' : 'Pair with Short Code'}
            </button>
          </form>
        </section>
      ) : (
        <section className="card">
          <h2>Paired Device</h2>
          <dl className="meta-list">
            <div>
              <dt>Device ID</dt>
              <dd><code>{auth.deviceId}</code></dd>
            </div>
            <div>
              <dt>Companion</dt>
              <dd><code>{auth.companionUrl}</code></dd>
            </div>
            <div>
              <dt>State</dt>
              <dd>{connectionState}</dd>
            </div>
            <div>
              <dt>Last Client Seq</dt>
              <dd>{auth.lastSeq}</dd>
            </div>
          </dl>

          <div className="btn-row">
            <button
              type="button"
              className="btn primary"
              onClick={handlePing}
              disabled={connectionState !== 'connected'}
            >
              Send Signed Ping
            </button>
            <button type="button" className="btn danger" onClick={() => void unpairLocally()}>
              Unpair Locally
            </button>
          </div>
        </section>
      )}

      <section className="card">
        <div className="row-between">
          <div>
            <h2>Appearance</h2>
            <p className="muted">Current theme: {theme === 'dark' ? 'Dark' : 'Light'}</p>
          </div>
          <button type="button" className="btn secondary" onClick={toggleTheme}>
            Switch to {theme === 'dark' ? 'Light' : 'Dark'}
          </button>
        </div>
      </section>

      {auth && connectionState !== 'revoked' && (
        <section className="card">
          <h2>Background Push Notifications</h2>
          <p className="muted">
            Receive approval alerts even when your phone screen is locked or Chrome is in the
            background.
          </p>
          <div className="btn-row">
            {!pushEnabled ? (
              <button
                type="button"
                className="btn primary"
                disabled={!pushSupported || busy}
                onClick={() => {
                  setBusy(true);
                  setStatusMsg(null);
                  void enablePushNotifications()
                    .then(() => setStatusMsg('Push notifications enabled!'))
                    .catch((e) => setStatusMsg(String(e)))
                    .finally(() => setBusy(false));
                }}
              >
                Enable Push Alerts
              </button>
            ) : (
              <>
                <button
                  type="button"
                  className="btn secondary"
                  disabled={busy}
                  onClick={() => {
                    setStatusMsg(null);
                    void sendTestPush()
                      .then(() => setStatusMsg('Test push notification sent!'))
                      .catch((e) => setStatusMsg(String(e)));
                  }}
                >
                  Send Test Push
                </button>
                <button
                  type="button"
                  className="btn danger"
                  disabled={busy}
                  onClick={() => {
                    setBusy(true);
                    void disablePushNotifications()
                      .then(() => setStatusMsg('Push notifications disabled.'))
                      .finally(() => setBusy(false));
                  }}
                >
                  Disable
                </button>
              </>
            )}
          </div>
          {!pushSupported && (
            <p className="muted">
              Push requires HTTPS and an installed/supported browser with Service Worker support.
            </p>
          )}
        </section>
      )}

      {auth && connectionState !== 'revoked' && (
        <section className="card">
          <h2>Off-LAN / Remote Tunnel</h2>
          <p className="muted">
            Tunnel mode:{' '}
            <code>{discoveryInfo?.tunnel_mode || 'lan_only'}</code>
          </p>
          {discoveryInfo?.remote_url && (
            <p className="muted">
              Detected remote URL: <code>{discoveryInfo.remote_url}</code>
            </p>
          )}
          <div className="form-stack">
            <label className="field">
              <span>Active Companion Endpoint (LAN or Tunnel URL)</span>
              <input
                type="url"
                value={endpointDraft}
                onChange={(e) => setEndpointDraft(e.target.value)}
                placeholder="https://your-tunnel.trycloudflare.com"
              />
            </label>
            <div className="btn-row">
              <button
                type="button"
                className="btn secondary"
                onClick={() => {
                  void switchCompanionUrl(endpointDraft).then(() =>
                    setStatusMsg(`Switched endpoint to ${endpointDraft}`)
                  );
                }}
              >
                Switch Endpoint
              </button>
              {discoveryInfo?.remote_url && (
                <button
                  type="button"
                  className="btn primary"
                  onClick={() => {
                    const url = discoveryInfo.remote_url!;
                    setEndpointDraft(url);
                    void switchCompanionUrl(url).then(() =>
                      setStatusMsg(`Switched to Remote URL: ${url}`)
                    );
                  }}
                >
                  Use Remote URL
                </button>
              )}
              {discoveryInfo?.lan_url && (
                <button
                  type="button"
                  className="btn secondary"
                  onClick={() => {
                    const url = discoveryInfo.lan_url!;
                    setEndpointDraft(url);
                    void switchCompanionUrl(url).then(() =>
                      setStatusMsg(`Switched to LAN URL: ${url}`)
                    );
                  }}
                >
                  Use LAN URL
                </button>
              )}
            </div>
          </div>
        </section>
      )}

      {(statusMsg || lastError) && (
        <section className="card">
          <strong>Status:</strong>{' '}
          <span className="muted">{statusMsg || lastError}</span>
        </section>
      )}

      {lastEvent && (
        <section className="card">
          <h2>Latest Companion Event</h2>
          <pre className="code-block">{JSON.stringify(lastEvent, null, 2)}</pre>
        </section>
      )}
    </div>
  );
}
