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
  private sendQueue: Promise<unknown> = Promise.resolve();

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
      const prev = this.ws;
      prev.onopen = prev.onmessage = prev.onerror = prev.onclose = null;
      prev.close(1000, 'Client disconnected');
      this.ws = null;
    }
    this.emit(this.auth ? 'reconnecting' : 'unpaired');
  }

  resetUnpaired() {
    this.auth = null;
    this.disconnect();
    this.emit('unpaired');
  }

  private toWsUrl(httpUrl: string): string {
    const trimmed = httpUrl.replace(/\/+$/, '');
    const wsBase = trimmed.replace(/^http:/i, 'ws:').replace(/^https:/i, 'wss:');
    return `${wsBase}/ws`;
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
      const prev = this.ws;
      prev.onopen = prev.onmessage = prev.onerror = prev.onclose = null;
      prev.close();
      this.ws = null;
    }

    const currentAuth = this.auth;
    this.emit(this.retryAttempt === 0 ? 'connecting' : 'reconnecting');
    const url = this.toWsUrl(currentAuth.companionUrl);
    const ws = new WebSocket(url);
    this.ws = ws;

    ws.onopen = () => {
      if (this.ws !== ws) return;
      ws.send(
        JSON.stringify({
          type: 'auth',
          device_id: currentAuth.deviceId,
          token: currentAuth.deviceToken,
          since_seq: this.lastServerSeq,
        })
      );
      this.retryAttempt = 0;
      this.startHeartbeat();
      this.emit('connected');
    };

    ws.onmessage = (ev) => {
      if (this.ws !== ws) return;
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
      if (this.ws !== ws) return;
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

  sendSigned(type: string, payload: Record<string, unknown>): Promise<number> {
    const task = this.sendQueue.then(async () => {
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
      // Reserve sequence synchronously before async signing/IDB persistence
      const updatedAuth = { ...this.auth, lastSeq: nextSeq };
      this.auth = updatedAuth;
      const sig = await signOutboundEnvelope(updatedAuth.privateKey, envelope);
      await saveDeviceAuth(updatedAuth);
      this.ws.send(JSON.stringify({ ...envelope, sig }));
      return nextSeq;
    });
    this.sendQueue = task.catch(() => undefined);
    return task;
  }
}
