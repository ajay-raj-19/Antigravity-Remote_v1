import { FormEvent, KeyboardEvent, useEffect, useMemo, useRef, useState } from 'react';
import { ApprovalItem, IdeModelOption, useCompanion } from '../lib/CompanionContext';
import InlineApprovalCard from '../components/InlineApprovalCard';
import MarkdownBody from '../components/MarkdownBody';
import ModelSheet, { FALLBACK_MODELS } from '../components/ModelSheet';
import SessionDrawer from '../components/SessionDrawer';
import SkillsSheet from '../components/SkillsSheet';
import {
  AntigravityLogo,
  ArrowUpIcon,
  ChevronUpIcon,
  CpuIcon,
  PanelLeftIcon,
  SparklesIcon,
  SquareIcon,
} from '../components/Icons';

interface ChatPageProps {
  onOpenSettings: () => void;
}

export default function ChatPage({ onOpenSettings }: ChatPageProps) {
  const {
    auth,
    connectionState,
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
    refreshSessions,
    refreshModels,
    refreshCommands,
    selectModel,
    selectSession,
    submitPrompt,
    cancelActiveSession,
    respondToApproval,
  } = useCompanion();

  const [draft, setDraft] = useState('');
  const [sending, setSending] = useState(false);
  const [sendError, setSendError] = useState<string | null>(null);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [modelSheetOpen, setModelSheetOpen] = useState(false);
  const [skillsSheetOpen, setSkillsSheetOpen] = useState(false);
  const [switchingModel, setSwitchingModel] = useState(false);
  const [sessionApprovalIds, setSessionApprovalIds] = useState<Set<string>>(() => new Set());
  const [toast, setToast] = useState<string | null>(null);

  const endRef = useRef<HTMLDivElement | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const toastTimerRef = useRef<number | null>(null);

  const activeSession = useMemo(
    () => sessions.find((s) => s.session_id === activeSessionId) ?? null,
    [sessions, activeSessionId]
  );

  const activeModelName =
    currentModel || (models[0]?.name ?? FALLBACK_MODELS[0].name);

  // Slash-command & skill autocomplete when typing `/` without newlines
  const slashMatches = useMemo(() => {
    const trimmed = draft.trimStart();
    if (!trimmed.startsWith('/') || trimmed.includes('\n')) return [];
    const token = trimmed.slice(1).toLowerCase();
    // Hide autocomplete once user has added a space and text after a concrete non-/skill command
    if (trimmed.includes(' ') && !trimmed.toLowerCase().startsWith('/skill ')) return [];
    const skillQuery = trimmed.toLowerCase().startsWith('/skill ')
      ? trimmed.slice(7).trim().toLowerCase()
      : token;

    const cmdItems = !trimmed.toLowerCase().startsWith('/skill ')
      ? commands
          .filter(
            (c) =>
              c.name.slice(1).toLowerCase().includes(token) ||
              c.description.toLowerCase().includes(token)
          )
          .map((c) => ({ key: c.name, label: c.name, insert: `${c.name} `, desc: c.description }))
      : [];

    const skillItems = skills
      .filter(
        (s) =>
          s.name.toLowerCase().includes(skillQuery) ||
          s.description.toLowerCase().includes(skillQuery)
      )
      .slice(0, 6)
      .map((s) => ({
        key: `sk-${s.name}`,
        label: s.command,
        insert: `${s.command} `,
        desc: s.description || `Skill: ${s.name}`,
      }));

    return [...cmdItems, ...skillItems].slice(0, 8);
  }, [draft, commands, skills]);

  const handleInsertSlash = (text: string) => {
    setDraft(text);
    requestAnimationFrame(() => {
      textareaRef.current?.focus();
    });
  };

  const showToast = (msg: string) => {
    setToast(msg);
    if (toastTimerRef.current) window.clearTimeout(toastTimerRef.current);
    toastTimerRef.current = window.setTimeout(() => setToast(null), 2200);
  };

  useEffect(() => {
    if (activeSessionId && activeMessages.length === 0 && auth) {
      void selectSession(activeSessionId);
    }
  }, [activeSessionId, activeMessages.length, auth, selectSession]);

  // Track only approvals that were pending during this view (no stale DB history)
  useEffect(() => {
    const pendingIds = approvals
      .filter((a) => a.status === 'pending')
      .map((a) => a.approval_id);
    if (pendingIds.length === 0) return;
    setSessionApprovalIds((prev) => {
      let changed = false;
      const next = new Set(prev);
      for (const id of pendingIds) {
        if (!next.has(id)) {
          next.add(id);
          changed = true;
        }
      }
      return changed ? next : prev;
    });
  }, [approvals]);

  const streamApprovals = useMemo(() => {
    const relevant = approvals.filter(
      (a) => a.status === 'pending' || sessionApprovalIds.has(a.approval_id)
    );
    return [...relevant].reverse();
  }, [approvals, sessionApprovalIds]);

  const lastMsgLen = activeMessages[activeMessages.length - 1]?.content.length ?? 0;
  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [activeMessages.length, lastMsgLen, streamApprovals.length, activeActivity.state]);

  const isIdeGenerating =
    activeActivity.state === 'thinking' || activeActivity.state === 'tool_running';
  const showStopBtn = sending || (isIdeGenerating && !draft.trim());

  const handleTextareaChange = (val: string) => {
    setDraft(val);
    const ta = textareaRef.current;
    if (ta) {
      ta.style.height = 'auto';
      ta.style.height = `${Math.min(ta.scrollHeight, 128)}px`;
    }
  };

  const doSubmit = async () => {
    if (showStopBtn && activeSession) {
      setSending(false);
      const stopped = await cancelActiveSession(activeSession.session_id);
      showToast(stopped ? 'Cancellation requested' : 'Stopped waiting');
      return;
    }
    const text = draft.trim();
    if (!text || !activeSession) return;
    setSending(true);
    setSendError(null);
    try {
      setDraft('');
      if (textareaRef.current) textareaRef.current.style.height = 'auto';
      await submitPrompt(activeSession.session_id, text);
    } catch (err) {
      setSendError(String(err));
    } finally {
      setSending(false);
    }
  };

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    void doSubmit();
  };

  const handleKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      void doSubmit();
    }
  };

  const handleApprovalDecision = async (
    item: ApprovalItem,
    decision: 'approve' | 'reject'
  ) => {
    try {
      await respondToApproval(item.approval_id, item.session_id, decision);
      showToast(decision === 'approve' ? 'Action accepted' : 'Action rejected');
    } catch (err) {
      showToast(String(err));
    }
  };

  const handleSelectModel = async (model: IdeModelOption, effort?: string) => {
    setSwitchingModel(true);
    try {
      const updated = await selectModel(model.name, effort);
      showToast(`IDE switched to ${updated}`);
    } catch (err) {
      showToast(String(err));
    } finally {
      setSwitchingModel(false);
    }
  };

  const lanDotState =
    connectionState === 'connected'
      ? 'connected'
      : connectionState === 'connecting' || connectionState === 'reconnecting'
      ? 'reconnecting'
      : 'disconnected';

  const lanLabelMap: Record<typeof connectionState, string> = {
    unpaired: 'LAN: Unpaired',
    connecting: 'LAN: Connecting…',
    connected: 'LAN: Connected',
    reconnecting: 'LAN: Reconnecting…',
    revoked: 'LAN: Device Revoked',
    error: 'LAN: Disconnected',
  };

  const subtitleText = activeSession
    ? `${activeSession.status.toUpperCase()} · ${activeSession.step_count} steps`
    : auth
    ? lanLabelMap[connectionState]
    : 'Not paired';

  return (
    <div className="phone-shell">
      {/* Sticky Top App Bar */}
      <header className="top-app-bar">
        <div className="top-bar-left">
          <AntigravityLogo
            className="w-6 h-6"
            onClick={() => setDrawerOpen(true)}
          />

          <button
            type="button"
            className="icon-btn"
            aria-label="Open session history"
            onClick={() => setDrawerOpen(true)}
          >
            <PanelLeftIcon className="w-5 h-5" />
          </button>

          <div className="top-bar-titles">
            <h1 className="top-bar-session-title">
              {activeSession ? activeSession.title : 'Antigravity Remote'}
            </h1>
            <div className="top-bar-subtitle">{subtitleText}</div>
          </div>
        </div>

        <div className="top-bar-right">
          <button
            type="button"
            className="lan-dot-btn"
            title={lanLabelMap[connectionState]}
            aria-label={lanLabelMap[connectionState]}
            onClick={() => {
              if (!auth || connectionState === 'revoked') {
                onOpenSettings();
              } else {
                showToast(lanLabelMap[connectionState]);
              }
            }}
          >
            <span className={`lan-dot ${lanDotState}`} />
          </button>
        </div>
      </header>

      {/* Integration / Read-only warning banner if CDP is unavailable */}
      {auth && integration && !integration.can_submit_prompt && (
        <div className="cdp-warn-banner">
          <span>{integration.note}</span>
        </div>
      )}

      {/* Scrollable Chat Stream */}
      <main className="chat-stream">
        {!auth || connectionState === 'revoked' ? (
          <div className="empty-center-card">
            <div className="empty-icon-box">
              <SparklesIcon className="w-5 h-5 text-sky" />
            </div>
            <h2 className="empty-title">
              {connectionState === 'revoked' ? 'Device Revoked' : 'Pair Your Phone'}
            </h2>
            <p className="empty-desc">
              Connect to your Windows companion over LAN to view sessions, send prompts, and
              approve actions inline.
            </p>
            <button type="button" className="primary-action-btn" onClick={onOpenSettings}>
              Open Pairing &amp; Settings
            </button>
          </div>
        ) : !activeSession ? (
          <div className="empty-center-card">
            <div className="empty-icon-box">
              <SparklesIcon className="w-5 h-5 text-sky" />
            </div>
            <h2 className="empty-title">No Session Selected</h2>
            <p className="empty-desc">
              Open the session drawer from the top-left to pick an Antigravity conversation.
            </p>
            <button
              type="button"
              className="primary-action-btn"
              onClick={() => setDrawerOpen(true)}
            >
              Browse Sessions
            </button>
          </div>
        ) : (
          <>
            {activeMessages.length === 0 && streamApprovals.length === 0 ? (
              <div className="empty-center-card">
                <div className="empty-icon-box">
                  <SparklesIcon className="w-5 h-5 text-sky" />
                </div>
                <h2 className="empty-title">Ready on {activeModelName}</h2>
                <p className="empty-desc">
                  No transcript indexed yet. Send a prompt below to Antigravity IDE.
                </p>
              </div>
            ) : (
              activeMessages.map((m) =>
                m.role === 'user' ? (
                  <div key={m.id} className="chat-row-user animate-slide-up">
                    <div className="user-bubble">
                      <div className="user-bubble-text">{m.content}</div>
                      {m.pending && <div className="msg-flag">Sending…</div>}
                      {m.error && <div className="msg-flag err">{m.error}</div>}
                    </div>
                  </div>
                ) : (
                  <div key={m.id} className="chat-row-agent animate-slide-up">
                    <div className="agent-content">
                      <MarkdownBody
                        content={m.content}
                        onCopy={() => showToast('Copied to clipboard')}
                      />
                    </div>
                  </div>
                )
              )
            )}

            {/* Inline Approval Cards directly inside the chat stream */}
            {streamApprovals.map((item) => (
              <InlineApprovalCard
                key={item.approval_id}
                item={item}
                disabled={connectionState !== 'connected'}
                onDecision={handleApprovalDecision}
              />
            ))}

            {/* Live Activity Indicator */}
            {(activeActivity.state !== 'idle' || pendingApprovalCount > 0) && (
              <div className="activity-row animate-slide-up">
                <span
                  className={`activity-dot ${
                    pendingApprovalCount > 0 || activeActivity.state === 'waiting_approval'
                      ? 'waiting'
                      : 'active'
                  }`}
                />
                <span className="activity-text">
                  {pendingApprovalCount > 0
                    ? 'Waiting for your approval…'
                    : activeActivity.label || 'Working…'}
                </span>
              </div>
            )}
          </>
        )}

        <div ref={endRef} />
      </main>

      {/* Sticky Bottom Prompt Composer */}
      <footer className="composer-footer">
        {slashMatches.length > 0 && (
          <div className="slash-autocomplete" role="listbox" aria-label="Slash commands and skills">
            {slashMatches.map((item) => (
              <button
                key={item.key}
                type="button"
                className="slash-ac-item"
                onClick={() => handleInsertSlash(item.insert)}
              >
                <span className="slash-ac-name">{item.label}</span>
                <span className="slash-ac-desc">{item.desc}</span>
              </button>
            ))}
          </div>
        )}

        {sendError && <div className="composer-error">{sendError}</div>}

        <form onSubmit={handleSubmit} className="composer-box">
          <textarea
            ref={textareaRef}
            rows={1}
            className="composer-textarea"
            value={draft}
            onChange={(e) => handleTextareaChange(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder="Send prompt or /command to Antigravity IDE..."
            disabled={!auth || connectionState !== 'connected' || !activeSession}
          />
          <button
            type="submit"
            className={`composer-send-btn ${showStopBtn ? 'stop' : ''}`}
            aria-label={showStopBtn ? 'Stop generation' : 'Send prompt'}
            disabled={
              !showStopBtn &&
              (!auth || connectionState !== 'connected' || !activeSession || !draft.trim())
            }
          >
            {showStopBtn ? <SquareIcon className="w-3.5 h-3.5" /> : <ArrowUpIcon className="w-4 h-4" />}
          </button>
        </form>

        <div className="composer-meta-row">
          <button
            type="button"
            className="model-pill-btn"
            onClick={() => {
              void refreshModels(true);
              setModelSheetOpen(true);
            }}
          >
            <CpuIcon className="w-3 h-3 shrink-0" />
            <span className="model-pill-label">{activeModelName}</span>
            <ChevronUpIcon className="w-3 h-3 shrink-0" />
          </button>

          <span className={`pending-counter ${pendingApprovalCount > 0 ? 'has-pending' : ''}`}>
            {pendingApprovalCount === 1
              ? '1 pending action'
              : `${pendingApprovalCount} pending actions`}
          </span>
        </div>
      </footer>

      {/* Slide-Over Session History Drawer */}
      <SessionDrawer
        open={drawerOpen}
        sessions={sessions}
        activeSessionId={activeSessionId}
        loading={sessionsLoading}
        skillCount={skills.length}
        theme={theme}
        onClose={() => setDrawerOpen(false)}
        onSelectSession={(sid) => void selectSession(sid)}
        onNewSession={() => {
          void refreshSessions();
          showToast('Sessions refreshed');
        }}
        onOpenSkills={() => {
          void refreshCommands();
          setSkillsSheetOpen(true);
        }}
        onToggleTheme={toggleTheme}
        onOpenSettings={onOpenSettings}
      />

      {/* Skills & Commands Explorer Sheet */}
      <SkillsSheet
        open={skillsSheetOpen}
        commands={commands}
        skills={skills}
        onClose={() => setSkillsSheetOpen(false)}
        onInsertCommand={handleInsertSlash}
      />

      {/* Model Selector Bottom Sheet */}
      <ModelSheet
        open={modelSheetOpen}
        models={models}
        activeModelName={activeModelName}
        switching={switchingModel}
        onClose={() => setModelSheetOpen(false)}
        onSelectModel={(m, effort) => void handleSelectModel(m, effort)}
      />

      {/* Subtle Toast */}
      {toast && <div className="toast-pill">{toast}</div>}
    </div>
  );
}
