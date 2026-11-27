import { useMemo, useState } from 'react';
import { SessionSummary } from '../lib/CompanionContext';
import {
  AntigravityLogo,
  CloseIcon,
  MessageSquareIcon,
  MoonIcon,
  PlusIcon,
  SearchIcon,
  SettingsIcon,
  SparklesIcon,
  SunIcon,
} from './Icons';

interface SessionDrawerProps {
  open: boolean;
  sessions: SessionSummary[];
  activeSessionId: string | null;
  loading: boolean;
  skillCount: number;
  theme: 'dark' | 'light';
  onClose: () => void;
  onSelectSession: (sessionId: string) => void;
  onNewSession: () => void;
  onOpenSkills: () => void;
  onToggleTheme: () => void;
  onOpenSettings: () => void;
}

function getDateGroup(isoOrRaw: string): 'Today' | 'Yesterday' | 'Earlier' {
  if (!isoOrRaw) return 'Earlier';
  const d = new Date(isoOrRaw);
  if (Number.isNaN(d.getTime())) return 'Earlier';
  const now = new Date();
  const startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const startOfYesterday = startOfToday - 86_400_000;
  const ts = d.getTime();
  if (ts >= startOfToday) return 'Today';
  if (ts >= startOfYesterday) return 'Yesterday';
  return 'Earlier';
}

function formatShortDate(isoOrRaw: string): string {
  if (!isoOrRaw) return '';
  const d = new Date(isoOrRaw);
  if (Number.isNaN(d.getTime())) return '';
  const group = getDateGroup(isoOrRaw);
  if (group === 'Today') return d.toTimeString().slice(0, 5);
  if (group === 'Yesterday') return 'Yesterday';
  return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
}

export default function SessionDrawer({
  open,
  sessions,
  activeSessionId,
  loading,
  skillCount,
  theme,
  onClose,
  onSelectSession,
  onNewSession,
  onOpenSkills,
  onToggleTheme,
  onOpenSettings,
}: SessionDrawerProps) {
  const [query, setQuery] = useState('');

  const grouped = useMemo(() => {
    const q = query.trim().toLowerCase();
    const filtered = sessions.filter(
      (s) =>
        s.title.toLowerCase().includes(q) ||
        s.workspace.toLowerCase().includes(q) ||
        s.preview.toLowerCase().includes(q)
    );
    const groups: Record<'Today' | 'Yesterday' | 'Earlier', SessionSummary[]> = {
      Today: [],
      Yesterday: [],
      Earlier: [],
    };
    for (const s of filtered) {
      groups[getDateGroup(s.last_modified_time)].push(s);
    }
    return groups;
  }, [sessions, query]);

  const hasAny =
    grouped.Today.length > 0 || grouped.Yesterday.length > 0 || grouped.Earlier.length > 0;

  return (
    <>
      {open && <div className="drawer-backdrop" onClick={onClose} aria-hidden="true" />}
      <aside
        className={`history-drawer ${open ? 'open' : ''}`}
        aria-label="Session History"
        aria-hidden={!open}
      >
        <div className="drawer-header">
          <div className="drawer-title-wrap">
            <AntigravityLogo className="w-5 h-5" />
            <span className="drawer-title">Session History</span>
          </div>
          <button
            type="button"
            className="icon-btn"
            aria-label="Close history"
            onClick={onClose}
          >
            <CloseIcon className="w-4 h-4" />
          </button>
        </div>

        <div className="drawer-controls">
          <button
            type="button"
            className="new-session-btn"
            onClick={() => {
              onNewSession();
              onClose();
            }}
          >
            <PlusIcon className="w-4 h-4" />
            <span>{loading ? 'Syncing Sessions…' : 'New / Sync Session'}</span>
          </button>

          <div className="drawer-search-wrap">
            <SearchIcon className="w-3.5 h-3.5 drawer-search-icon" />
            <input
              type="text"
              className="drawer-search-input"
              placeholder="Search past sessions..."
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          </div>
        </div>

        <div className="drawer-list">
          {!hasAny ? (
            <p className="drawer-empty">No matching sessions</p>
          ) : (
            (['Today', 'Yesterday', 'Earlier'] as const).map((groupName) => {
              const items = grouped[groupName];
              if (items.length === 0) return null;
              return (
                <div key={groupName}>
                  <div className="drawer-group-label">{groupName}</div>
                  {items.map((sess) => {
                    const active = sess.session_id === activeSessionId;
                    return (
                      <button
                        key={sess.session_id}
                        type="button"
                        className={`drawer-session-btn ${active ? 'active' : ''}`}
                        onClick={() => {
                          onSelectSession(sess.session_id);
                          onClose();
                        }}
                      >
                        <div className="drawer-session-left">
                          <MessageSquareIcon
                            className={`w-3.5 h-3.5 shrink-0 ${active ? 'text-sky' : 'text-dim'}`}
                          />
                          <span className="drawer-session-title">{sess.title}</span>
                        </div>
                        <span className="drawer-session-time">
                          {formatShortDate(sess.last_modified_time)}
                        </span>
                      </button>
                    );
                  })}
                </div>
              );
            })
          )}
        </div>

        <div className="drawer-footer">
          <button
            type="button"
            className="drawer-settings-btn"
            onClick={() => {
              onClose();
              onOpenSkills();
            }}
          >
            <SparklesIcon className="w-4 h-4 text-sky" />
            <span>Skills &amp; Commands ({skillCount})</span>
          </button>
          <button
            type="button"
            className="drawer-settings-btn"
            onClick={onToggleTheme}
          >
            {theme === 'dark' ? (
              <SunIcon className="w-4 h-4 text-sky" />
            ) : (
              <MoonIcon className="w-4 h-4 text-sky" />
            )}
            <span>{theme === 'dark' ? 'Switch to Light Theme' : 'Switch to Dark Theme'}</span>
          </button>
          <button
            type="button"
            className="drawer-settings-btn"
            onClick={() => {
              onClose();
              onOpenSettings();
            }}
          >
            <SettingsIcon className="w-4 h-4" />
            <span>Pairing &amp; Settings</span>
          </button>
        </div>
      </aside>
    </>
  );
}
