import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import {
  clearDeviceAuth,
  generateDeviceKeypair,
  loadDeviceAuth,
  saveDeviceAuth,
  StoredDeviceAuth,
} from './crypto';
import { CompanionEvent, CompanionWsClient, ConnectionState } from './wsClient';

export interface SessionSummary {
  session_id: string;
  title: string;
  preview: string;
  workspace: string;
  status: string;
  step_count: number;
  last_modified_time: string;
}

export interface ChatMessage {
  id: string;
  role: 'user' | 'agent' | 'system';
  content: string;
  pending?: boolean;
  error?: string;
}

export interface ApprovalContext {
  full_text?: string;
  code_blocks?: string[];
  approve_label?: string;
  reject_label?: string;
  [key: string]: unknown;
}

export interface ApprovalItem {
  approval_id: string;
  session_id: string;
  action_type: string;
  title: string;
  context: ApprovalContext;
  status: string;
  created_at: string;
  expires_at: string;
  stale_decision?: boolean;
  reason?: string;
}

export interface IntegrationStatus {
  ide_connected: boolean;
  can_submit_prompt: boolean;
  bridge_mode: string;
  note: string;
}

export interface IdeModelOption {
  id: string;
  name: string;
  tag: string;
  supports_effort?: boolean;
  effort?: string;
  efforts?: string[];
}

export interface ActivityInfo {
  state: 'idle' | 'thinking' | 'tool_running' | 'waiting_approval';
  label: string;
}

export interface SlashCommandItem {
  name: string;
  description: string;
}

export interface SkillItem {
  name: string;
  description: string;
  command: string;
  source?: string;
}

export type ThemeMode = 'dark' | 'light';

export interface DiscoveryInfo {
  tunnel_mode: string;
  remote_available: boolean;
  remote_url: string | null;
  lan_url?: string;
  recommended_url?: string;
}

interface CompanionContextValue {
  auth: StoredDeviceAuth | null;
  connectionState: ConnectionState;
  lastEvent: CompanionEvent | null;
  lastError: string | null;
  integration: IntegrationStatus | null;
  sessions: SessionSummary[];
  sessionsLoading: boolean;
  activeSessionId: string | null;
  activeMessages: ChatMessage[];
  activeActivity: ActivityInfo;
  approvals: ApprovalItem[];
  pendingApprovalCount: number;
  models: IdeModelOption[];
  currentModel: string;
  commands: SlashCommandItem[];
  skills: SkillItem[];
  theme: ThemeMode;
  toggleTheme: () => void;
  pushSupported: boolean;
  pushEnabled: boolean;
  enablePushNotifications: () => Promise<void>;
  disablePushNotifications: () => Promise<void>;
  sendTestPush: () => Promise<void>;
  discoveryInfo: DiscoveryInfo | null;
  refreshDiscovery: () => Promise<void>;
  switchCompanionUrl: (nextUrl: string) => Promise<void>;
  pairWithChallenge: (params: {
    companionUrl: string;
    challengeId?: string;
    pairingSecret?: string;
    shortCode?: string;
    deviceName: string;
  }) => Promise<void>;
  refreshSessions: () => Promise<void>;
  refreshApprovals: () => Promise<void>;
  refreshModels: (includeMenu?: boolean) => Promise<void>;
  refreshCommands: () => Promise<void>;
  selectModel: (modelName: string, effort?: string) => Promise<string>;
  selectSession: (sessionId: string) => Promise<void>;
  cancelActiveSession: (sessionId: string) => Promise<boolean>;
  submitPrompt: (sessionId: string, text: string) => Promise<void>;
  respondToApproval: (
    approvalId: string,
    sessionId: string,
    decision: 'approve' | 'reject'
  ) => Promise<void>;
  sendSignedPing: () => Promise<number>;
  unpairLocally: () => Promise<void>;
}

const CompanionContext = createContext<CompanionContextValue | null>(null);

function urlBase64ToUint8Array(base64String: string): Uint8Array {
  const padding = '='.repeat((4 - (base64String.length % 4)) % 4);
  const base64 = (base64String + padding).replace(/-/g, '+').replace(/_/g, '/');
  const raw = window.atob(base64);
  const out = new Uint8Array(raw.length);
  for (let i = 0; i < raw.length; ++i) {
    out[i] = raw.charCodeAt(i);
  }
  return out;
}

function mergeMessagesPreservingOptimistic(
  prev: ChatMessage[],
  incoming: ChatMessage[]
): ChatMessage[] {
  const incomingUserTexts = incoming
    .filter((m) => m.role === 'user')
    .map((m) => m.content.trim());
  const keptOptimistic = prev.filter((m) => {
    if (!m.id.startsWith('msg_') || m.role !== 'user') return false;
    const text = m.content.trim();
    return !incomingUserTexts.some((inc) => inc === text || inc.includes(text));
  });
  return [...incoming, ...keptOptimistic];
}

export function CompanionProvider({ children }: { children: React.ReactNode }) {
  const clientRef = useRef<CompanionWsClient | null>(null);
  if (!clientRef.current) {
    clientRef.current = new CompanionWsClient();
  }

  const [auth, setAuth] = useState<StoredDeviceAuth | null>(null);
  const [connectionState, setConnectionState] = useState<ConnectionState>('unpaired');
  const [lastEvent, setLastEvent] = useState<CompanionEvent | null>(null);
  const [lastError, setLastError] = useState<string | null>(null);
  const [integration, setIntegration] = useState<IntegrationStatus | null>(null);
  const [sessions, setSessions] = useState<SessionSummary[]>([]);
  const [sessionsLoading, setSessionsLoading] = useState(false);
  const [activeSessionId, setActiveSessionId] = useState<string | null>(null);
  const [activeMessages, setActiveMessages] = useState<ChatMessage[]>([]);
  const [activeActivity, setActiveActivity] = useState<ActivityInfo>({ state: 'idle', label: '' });
  const [approvals, setApprovals] = useState<ApprovalItem[]>([]);
  const [models, setModels] = useState<IdeModelOption[]>([]);
  const [currentModel, setCurrentModel] = useState<string>('');
  const [commands, setCommands] = useState<SlashCommandItem[]>([]);
  const [skills, setSkills] = useState<SkillItem[]>([]);
  const [theme, setTheme] = useState<ThemeMode>(() => {
    try {
      return localStorage.getItem('ag_remote_theme') === 'light' ? 'light' : 'dark';
    } catch {
      return 'dark';
    }
  });
  const [pushEnabled, setPushEnabled] = useState(false);
  const [discoveryInfo, setDiscoveryInfo] = useState<DiscoveryInfo | null>(null);

  const pushSupported =
    typeof window !== 'undefined' &&
    'serviceWorker' in navigator &&
    'PushManager' in window &&
    'Notification' in window;

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    document.documentElement.classList.toggle('dark', theme === 'dark');
    try {
      localStorage.setItem('ag_remote_theme', theme);
    } catch {
      // Ignore storage errors
    }
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) {
      meta.setAttribute('content', theme === 'dark' ? '#090b0e' : '#f4f6f9');
    }
  }, [theme]);

  const toggleTheme = useCallback(() => {
    setTheme((prev) => (prev === 'dark' ? 'light' : 'dark'));
  }, []);

  const authRef = useRef<StoredDeviceAuth | null>(null);
  authRef.current = auth;
  const activeSessionRef = useRef<string | null>(null);
  activeSessionRef.current = activeSessionId;

  const authedFetch = useCallback(async (path: string, authObj: StoredDeviceAuth) => {
    const res = await fetch(`${authObj.companionUrl}${path}`, {
      headers: {
        'X-Device-Id': authObj.deviceId,
        'X-Device-Token': authObj.deviceToken,
      },
    });
    if (!res.ok) {
      throw new Error(`HTTP ${res.status}`);
    }
    return res.json();
  }, []);

  const refreshSessions = useCallback(async () => {
    const currentAuth = authRef.current;
    if (!currentAuth) return;
    setSessionsLoading(true);
    try {
      const data = (await authedFetch('/api/sessions', currentAuth)) as {
        sessions: SessionSummary[];
        integration: IntegrationStatus;
      };
      setSessions(data.sessions || []);
      setIntegration(data.integration || null);
      if (!activeSessionRef.current && data.sessions?.length) {
        setActiveSessionId(data.sessions[0].session_id);
      }
    } catch (err) {
      setLastError(String(err));
    } finally {
      setSessionsLoading(false);
    }
  }, [authedFetch]);

  const refreshApprovals = useCallback(async () => {
    const currentAuth = authRef.current;
    if (!currentAuth) return;
    try {
      const data = (await authedFetch('/api/approvals', currentAuth)) as {
        approvals: ApprovalItem[];
      };
      setApprovals(data.approvals || []);
    } catch (err) {
      setLastError(String(err));
    }
  }, [authedFetch]);

  const refreshModels = useCallback(async (includeMenu = false) => {
    const currentAuth = authRef.current;
    if (!currentAuth) return;
    try {
      const data = (await authedFetch(`/api/models?menu=${includeMenu ? '1' : '0'}`, currentAuth)) as {
        current?: string;
        models?: IdeModelOption[];
      };
      if (data.current) setCurrentModel(data.current);
      if (Array.isArray(data.models) && data.models.length > 0) {
        setModels(data.models);
      }
    } catch {
      // Keep fallback models if IDE is offline
    }
  }, [authedFetch]);

  const refreshCommands = useCallback(async () => {
    const currentAuth = authRef.current;
    if (!currentAuth) return;
    try {
      const data = (await authedFetch('/api/commands', currentAuth)) as {
        commands?: SlashCommandItem[];
        skills?: SkillItem[];
      };
      if (Array.isArray(data.commands)) setCommands(data.commands);
      if (Array.isArray(data.skills)) setSkills(data.skills);
    } catch {
      // Ignore if endpoint is unavailable
    }
  }, [authedFetch]);

  const refreshDiscovery = useCallback(async () => {
    const base = authRef.current?.companionUrl || window.location.origin;
    try {
      const res = await fetch(`${base}/api/discovery`);
      if (res.ok) {
        setDiscoveryInfo((await res.json()) as DiscoveryInfo);
      }
    } catch {
      // Ignore discovery failures
    }
  }, []);

  const switchCompanionUrl = useCallback(async (nextUrl: string) => {
    const cleaned = nextUrl.trim().replace(/\/+$/, '');
    if (!cleaned || !authRef.current) return;
    const updated: StoredDeviceAuth = {
      ...authRef.current,
      companionUrl: cleaned,
    };
    await saveDeviceAuth(updated);
    setAuth(updated);
    setLastError(null);
    clientRef.current!.connect(updated);
  }, []);

  const selectModel = useCallback(async (modelName: string, effort?: string): Promise<string> => {
    const currentAuth = authRef.current;
    if (!currentAuth) throw new Error('Not paired');
    const res = await fetch(`${currentAuth.companionUrl}/api/models/select`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-Device-Id': currentAuth.deviceId,
        'X-Device-Token': currentAuth.deviceToken,
      },
      body: JSON.stringify({ model: modelName, effort: effort || undefined }),
    });
    if (!res.ok) {
      const errBody = (await res.json().catch(() => ({}))) as { detail?: string };
      throw new Error(errBody.detail || `Failed to switch model (${res.status})`);
    }
    const data = (await res.json()) as { current?: string };
    const updated = data.current || (effort ? `${modelName} ${effort}` : modelName);
    setCurrentModel(updated);
    return updated;
  }, []);

  const selectSession = useCallback(
    async (sessionId: string) => {
      const sameSession = activeSessionRef.current === sessionId;
      setActiveSessionId(sessionId);
      const currentAuth = authRef.current;
      if (!currentAuth) return;
      try {
        const data = (await authedFetch(`/api/sessions/${encodeURIComponent(sessionId)}`, currentAuth)) as {
          session: SessionSummary & {
            messages?: ChatMessage[];
            activity_state?: ActivityInfo['state'];
            activity_label?: string;
          };
          integration: IntegrationStatus;
        };
        if (data.integration) setIntegration(data.integration);
        const incoming = data.session.messages || [];
        setActiveMessages((prev) =>
          sameSession ? mergeMessagesPreservingOptimistic(prev, incoming) : incoming
        );
        setActiveActivity({
          state: data.session.activity_state || 'idle',
          label: data.session.activity_label || '',
        });
      } catch (err) {
        setLastError(String(err));
      }
    },
    [authedFetch]
  );

  const cancelActiveSession = useCallback(async (sessionId: string): Promise<boolean> => {
    const currentAuth = authRef.current;
    if (!currentAuth) return false;
    const res = await fetch(
      `${currentAuth.companionUrl}/api/sessions/${encodeURIComponent(sessionId)}/cancel`,
      {
        method: 'POST',
        headers: {
          'X-Device-Id': currentAuth.deviceId,
          'X-Device-Token': currentAuth.deviceToken,
        },
      }
    );
    if (!res.ok) return false;
    const data = (await res.json()) as { ok?: boolean };
    if (data.ok) {
      setActiveActivity({ state: 'idle', label: '' });
    }
    return Boolean(data.ok);
  }, []);

  useEffect(() => {
    const client = clientRef.current!;
    const unsub = client.subscribe((state, event, err) => {
      setConnectionState(state);
      if (err) setLastError(err);
      else if (state === 'connected') setLastError(null);

      if (!event) return;
      setLastEvent(event);

      if (event.type === 'connection_status') {
        const p = event.payload as Record<string, unknown>;
        if (typeof p.ide_connected === 'boolean') {
          setIntegration({
            ide_connected: Boolean(p.ide_connected),
            can_submit_prompt: Boolean(p.can_submit_prompt),
            bridge_mode: String(p.bridge_mode || 'unknown'),
            note: String(p.note || p.message || ''),
          });
        }
      }

      if (event.type === 'approval_request') {
        const p = event.payload as unknown as ApprovalItem;
        if (p?.approval_id) {
          setApprovals((prev) => {
            const idx = prev.findIndex((a) => a.approval_id === p.approval_id);
            if (idx === -1) return [p, ...prev];
            const copy = [...prev];
            copy[idx] = { ...copy[idx], ...p };
            return copy;
          });
        }
      }

      if (event.type === 'session_update') {
        const p = event.payload as Record<string, unknown>;
        const sid = String(p.session_id || '');
        const ack = p.prompt_ack as
          | { client_msg_id?: string; accepted?: boolean; reason?: string }
          | undefined;

        if (ack?.client_msg_id) {
          setActiveMessages((prev) =>
            prev.map((m) =>
              m.id === ack.client_msg_id
                ? {
                    ...m,
                    pending: false,
                    error: ack.accepted ? undefined : ack.reason || 'Rejected by companion',
                  }
                : m
            )
          );
        } else if (sid) {
          setSessions((prev) => {
            const idx = prev.findIndex((s) => s.session_id === sid);
            const updated: SessionSummary = {
              session_id: sid,
              title: String(p.title || prev[idx]?.title || 'Session'),
              preview: prev[idx]?.preview || '',
              workspace: String(p.workspace ?? prev[idx]?.workspace ?? ''),
              status: String(p.status || prev[idx]?.status || 'unknown'),
              step_count: Number(p.step_count ?? prev[idx]?.step_count ?? 0),
              last_modified_time: String(
                p.last_modified_time || prev[idx]?.last_modified_time || ''
              ),
            };
            if (idx === -1) return [updated, ...prev];
            const copy = [...prev];
            copy[idx] = updated;
            return copy;
          });

          if (sid === activeSessionRef.current) {
            if (typeof p.activity_state === 'string') {
              setActiveActivity({
                state: p.activity_state as ActivityInfo['state'],
                label: String(p.activity_label || ''),
              });
            }
            if (Array.isArray(p.messages) && p.messages.length > 0) {
              const incoming = p.messages as ChatMessage[];
              setActiveMessages((prev) => mergeMessagesPreservingOptimistic(prev, incoming));
            } else if (authRef.current) {
              void authedFetch(`/api/sessions/${encodeURIComponent(sid)}`, authRef.current)
                .then((d: { session?: { messages?: ChatMessage[] } }) => {
                  if (d.session?.messages) {
                    setActiveMessages((prev) =>
                      mergeMessagesPreservingOptimistic(prev, d.session!.messages!)
                    );
                  }
                })
                .catch(() => {});
            }
          }
        }
      }
    });

    loadDeviceAuth()
      .then((stored) => {
        if (stored) {
          setAuth(stored);
          client.connect(stored);
        }
      })
      .catch((err) => setLastError(String(err)));

    return () => {
      unsub();
      client.disconnect();
    };
  }, [authedFetch]);

  const deviceId = auth?.deviceId ?? null;
  useEffect(() => {
    if (connectionState === 'connected' && deviceId) {
      void refreshSessions();
      void refreshApprovals();
      void refreshModels(false);
      void refreshCommands();
      void refreshDiscovery();
    }
  }, [connectionState, deviceId, refreshSessions, refreshApprovals, refreshModels, refreshCommands, refreshDiscovery]);

  useEffect(() => {
    if (!pushSupported) return;
    void navigator.serviceWorker.ready
      .then((reg) => reg.pushManager.getSubscription())
      .then((sub) => setPushEnabled(Boolean(sub)))
      .catch(() => {});

    const onSwMessage = (ev: MessageEvent) => {
      const msg = ev.data as { type?: string; session_id?: string } | undefined;
      if (msg?.type === 'focus_approval') {
        void refreshApprovals();
        if (msg.session_id) {
          void selectSession(msg.session_id);
        }
      }
    };
    navigator.serviceWorker.addEventListener('message', onSwMessage);
    return () => navigator.serviceWorker.removeEventListener('message', onSwMessage);
  }, [pushSupported, refreshApprovals, selectSession]);

  const enablePushNotifications = useCallback(async () => {
    if (!pushSupported) {
      throw new Error('Web Push is not supported in this browser or non-HTTPS context.');
    }
    const currentAuth = authRef.current;
    if (!currentAuth) throw new Error('Pair your phone first.');

    const perm = await Notification.requestPermission();
    if (perm !== 'granted') {
      throw new Error('Notification permission denied.');
    }

    const keyData = (await authedFetch('/api/push/vapid-public-key', currentAuth)) as {
      public_key: string;
    };
    const reg = await navigator.serviceWorker.ready;
    const existing = await reg.pushManager.getSubscription();
    const sub =
      existing ||
      (await reg.pushManager.subscribe({
        userVisibleOnly: true,
        applicationServerKey: urlBase64ToUint8Array(keyData.public_key) as BufferSource,
      }));

    const res = await fetch(`${currentAuth.companionUrl}/api/push/subscribe`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-Device-Id': currentAuth.deviceId,
        'X-Device-Token': currentAuth.deviceToken,
      },
      body: JSON.stringify({ subscription: sub.toJSON() }),
    });
    if (!res.ok) {
      throw new Error(`Push registration failed (${res.status})`);
    }
    setPushEnabled(true);
  }, [authedFetch, pushSupported]);

  const disablePushNotifications = useCallback(async () => {
    if (pushSupported) {
      const reg = await navigator.serviceWorker.ready;
      const sub = await reg.pushManager.getSubscription();
      if (sub) await sub.unsubscribe();
    }
    const currentAuth = authRef.current;
    if (currentAuth) {
      await fetch(`${currentAuth.companionUrl}/api/push/subscribe`, {
        method: 'DELETE',
        headers: {
          'X-Device-Id': currentAuth.deviceId,
          'X-Device-Token': currentAuth.deviceToken,
        },
      }).catch(() => {});
    }
    setPushEnabled(false);
  }, [pushSupported]);

  const sendTestPush = useCallback(async () => {
    const currentAuth = authRef.current;
    if (!currentAuth) throw new Error('Not paired');
    const res = await fetch(`${currentAuth.companionUrl}/api/push/test`, {
      method: 'POST',
      headers: {
        'X-Device-Id': currentAuth.deviceId,
        'X-Device-Token': currentAuth.deviceToken,
      },
    });
    if (!res.ok) {
      const body = (await res.json().catch(() => ({}))) as { detail?: string };
      throw new Error(body.detail || `Test push failed (${res.status})`);
    }
  }, []);

  const pairWithChallenge: CompanionContextValue['pairWithChallenge'] = async ({
    companionUrl,
    challengeId,
    pairingSecret,
    shortCode,
    deviceName,
  }) => {
    const baseUrl = companionUrl.replace(/\/+$/, '');
    const { privateKey, publicKeySpkiB64 } = await generateDeviceKeypair();
    const res = await fetch(`${baseUrl}/api/pair/complete`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        challenge_id: challengeId,
        pairing_secret: pairingSecret,
        short_code: shortCode,
        device_name: deviceName,
        public_key: publicKeySpkiB64,
      }),
    });

    if (!res.ok) {
      const errBody = (await res.json().catch(() => ({}))) as { detail?: string };
      throw new Error(errBody.detail || `Pairing failed (${res.status})`);
    }

    const data = (await res.json()) as {
      device_id: string;
      device_token: string;
    };

    const nextAuth: StoredDeviceAuth = {
      deviceId: data.device_id,
      deviceToken: data.device_token,
      companionUrl: baseUrl,
      publicKeySpkiB64,
      privateKey,
      lastSeq: 0,
    };

    await saveDeviceAuth(nextAuth);
    setAuth(nextAuth);
    setLastError(null);
    clientRef.current!.connect(nextAuth);
  };

  const submitPrompt = async (sessionId: string, text: string) => {
    const cleaned = text.trim();
    if (!cleaned) return;
    const clientMsgId = `msg_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`;
    setActiveMessages((prev) => [
      ...prev,
      { id: clientMsgId, role: 'user', content: cleaned, pending: true },
    ]);
    try {
      await clientRef.current!.sendSigned('prompt_submit', {
        client_msg_id: clientMsgId,
        session_id: sessionId,
        text: cleaned,
      });
      const refreshed = await loadDeviceAuth();
      if (refreshed) setAuth(refreshed);
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err || 'Send failed');
      setActiveMessages((prev) =>
        prev.map((m) => (m.id === clientMsgId ? { ...m, pending: false, error: msg } : m))
      );
      throw err;
    }
  };

  const respondToApproval = async (
    approvalId: string,
    sessionId: string,
    decision: 'approve' | 'reject'
  ) => {
    await clientRef.current!.sendSigned('approval_response', {
      approval_id: approvalId,
      session_id: sessionId,
      decision,
    });
    const refreshed = await loadDeviceAuth();
    if (refreshed) setAuth(refreshed);
  };

  const sendSignedPing = async () => {
    const seq = await clientRef.current!.sendSigned('connection_status', {
      ping: true,
    });
    const refreshed = await loadDeviceAuth();
    if (refreshed) setAuth(refreshed);
    return seq;
  };

  const unpairLocally = async () => {
    await clearDeviceAuth();
    setAuth(null);
    setSessions([]);
    setActiveSessionId(null);
    setActiveMessages([]);
    setApprovals([]);
    setIntegration(null);
    setLastEvent(null);
    setLastError(null);
    clientRef.current!.resetUnpaired();
  };

  const pendingApprovalCount = approvals.filter((a) => a.status === 'pending').length;

  return (
    <CompanionContext.Provider
      value={{
        auth,
        connectionState,
        lastEvent,
        lastError,
        integration,
        sessions,
        sessionsLoading,
        activeSessionId,
        activeMessages,
        activeActivity,
        approvals,
        pendingApprovalCount,
        models,
        currentModel,
        commands,
        skills,
        theme,
        toggleTheme,
        pushSupported,
        pushEnabled,
        enablePushNotifications,
        disablePushNotifications,
        sendTestPush,
        discoveryInfo,
        refreshDiscovery,
        switchCompanionUrl,
        pairWithChallenge,
        refreshSessions,
        refreshApprovals,
        refreshModels,
        refreshCommands,
        selectModel,
        selectSession,
        cancelActiveSession,
        submitPrompt,
        respondToApproval,
        sendSignedPing,
        unpairLocally,
      }}
    >
      {children}
    </CompanionContext.Provider>
  );
}

export function useCompanion(): CompanionContextValue {
  const ctx = useContext(CompanionContext);
  if (!ctx) throw new Error('useCompanion must be used inside CompanionProvider');
  return ctx;
}
