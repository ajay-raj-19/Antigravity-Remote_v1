import { saveDeviceAuth, signOutboundEnvelope, StoredDeviceAuth } from './crypto';

export type ConnectionState =
  | 'unpaired'
  | 'connecting'
  | 'connected'
  | 'reconnecting'
  | 'revoked'
  | 'error';

export interface CompanionEvent {
  type: string;
  seq: number;
  timestamp: string;
  device_id: string;
  payload: Record<string, unknown>;
}

type Listener = (state: ConnectionState, event?: CompanionEvent, error?: string) => void;

export class CompanionWsClient {
  private auth: StoredDeviceAuth | null = null;
  private ws: WebSocket | null = null;
  private state: ConnectionState = 'unpaired';
  private retryAttempt = 0;
  private reconnectTimer: number | null = null;
  private heartbeatTimer: number | null = null;
  private manuallyStopped = false;
  private lastServerSeq = 0;
  private listeners = new Set<Listener>();

  subscribe(fn: Listener): () => void {
    this.listeners.add(fn);
    fn(this.state);
    return () => this.listeners.delete(fn);
  }

  private emit(state: ConnectionState, event?: CompanionEvent, error?: string) {
    this.state = state;
    this.listeners.forEach((fn) => fn(state, event, error));
  }

  connect(auth: StoredDeviceAuth) {
    this.auth = auth;
    this.manuallyStopped = false;
    this.retryAttempt = 0;
    this.openSocket();
  }

  disconnect() {
    this.manuallyStopped = true;
    this.stopHeartbeat();
    if (this.reconnectTimer !== null) {
      window.clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    if (this.ws) {
      this.ws.close(1000, 'Client disconnected');
      this.ws = null;
    }
    this.emit(this.auth ? 'reconnecting' : 'unpaired');
  }

  resetUnpaired() {
    this.auth = null;
    this.disconnect();
    this.emit('unpaired');
  }

  private toWsUrl(httpUrl: string, deviceId: string, token: string): string {
    const trimmed = httpUrl.replace(/\/+$/, '');
    const wsBase = trimmed.replace(/^http:/i, 'ws:').replace(/^https:/i, 'wss:');
    const params = new URLSearchParams({
      device_id: deviceId,
      token,
      since_seq: String(this.lastServerSeq),
    });
    return `${wsBase}/ws?${params.toString()}`;
  }

  private startHeartbeat() {
    this.stopHeartbeat();
    this.heartbeatTimer = window.setInterval(() => {
      if (this.ws && this.ws.readyState === WebSocket.OPEN) {
        try {
          this.ws.send(JSON.stringify({ type: 'ping' }));
        } catch {
          // Ignore send failure; onclose handles reconnect
        }
      }
    }, 20000);
  }

  private stopHeartbeat() {
    if (this.heartbeatTimer !== null) {
      window.clearInterval(this.heartbeatTimer);
      this.heartbeatTimer = null;
    }
  }

  private openSocket() {
    if (!this.auth || this.manuallyStopped) return;
    if (this.ws) {
      this.ws.close();
      this.ws = null;
    }

    this.emit(this.retryAttempt === 0 ? 'connecting' : 'reconnecting');
    const url = this.toWsUrl(this.auth.companionUrl, this.auth.deviceId, this.auth.deviceToken);
    const ws = new WebSocket(url);
    this.ws = ws;

    ws.onopen = () => {
      this.retryAttempt = 0;
      this.startHeartbeat();
      this.emit('connected');
    };

    ws.onmessage = (ev) => {
      try {
        const parsed = JSON.parse(String(ev.data)) as CompanionEvent;
        if (parsed.type === 'pong') return;
        if (parsed.type !== 'connection_status' && typeof parsed.seq === 'number' && parsed.seq > this.lastServerSeq) {
          this.lastServerSeq = parsed.seq;
        }
        this.emit('connected', parsed);
      } catch {
        // Ignore malformed server frame
      }
    };

    ws.onclose = (ev) => {
      this.stopHeartbeat();
      this.ws = null;
      if (this.manuallyStopped) return;
      if (ev.code === 4003) {
        this.emit('revoked', undefined, ev.reason || 'Device pairing revoked');
        return;
      }
      this.scheduleReconnect();
    };

    ws.onerror = () => {
      // onclose handles reconnect backoff
    };
  }

  private scheduleReconnect() {
    if (this.manuallyStopped || !this.auth) return;
    const baseMs = Math.min(30000, 1000 * Math.pow(2, this.retryAttempt));
    const jitterMs = Math.floor(Math.random() * 500);
    this.retryAttempt = Math.min(this.retryAttempt + 1, 6);
    this.emit('reconnecting');
    this.reconnectTimer = window.setTimeout(() => {
      this.openSocket();
    }, baseMs + jitterMs);
  }

  async sendSigned(type: string, payload: Record<string, unknown>): Promise<number> {
    if (!this.auth || !this.ws || this.ws.readyState !== WebSocket.OPEN) {
      throw new Error('WebSocket is not connected.');
    }
    const nextSeq = this.auth.lastSeq + 1;
    const timestamp = new Date().toISOString();
    const envelope = {
      type,
      seq: nextSeq,
      timestamp,
      device_id: this.auth.deviceId,
      payload,
    };
    const sig = await signOutboundEnvelope(this.auth.privateKey, envelope);
    this.auth = { ...this.auth, lastSeq: nextSeq };
    await saveDeviceAuth(this.auth);
    this.ws.send(JSON.stringify({ ...envelope, sig }));
    return nextSeq;
  }
}
