import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useCompanion } from '../lib/CompanionContext';

function basename(pathStr: string): string {
  if (!pathStr) return 'No workspace';
  const normalized = pathStr.replace(/\\/g, '/').replace(/\/+$/, '');
  const parts = normalized.split('/');
  return parts[parts.length - 1] || pathStr;
}

export default function SessionsPage() {
  const {
    auth,
    connectionState,
    integration,
    sessions,
    sessionsLoading,
    activeSessionId,
    refreshSessions,
    selectSession,
  } = useCompanion();
  const [query, setQuery] = useState('');
  const navigate = useNavigate();

  if (!auth) {
    return (
      <section className="card">
        <h2>Pair Your Phone First</h2>
        <p className="muted">
          Connect to your Windows Antigravity Remote companion to view real IDE sessions.
        </p>
        <div className="btn-row">
          <Link to="/settings" className="btn primary link-btn">
            Go to Pairing
          </Link>
        </div>
      </section>
    );
  }

  const filtered = sessions.filter((s) => {
    const q = query.trim().toLowerCase();
    if (!q) return true;
    return (
      s.title.toLowerCase().includes(q) ||
      s.workspace.toLowerCase().includes(q) ||
      s.session_id.toLowerCase().includes(q)
    );
  });

  const handleOpen = async (sessionId: string) => {
    await selectSession(sessionId);
    navigate('/chat');
  };

  return (
    <div className="stack">
      <section className="card">
        <div className="row-between">
          <h2>Antigravity Sessions</h2>
          <button
            type="button"
            className="btn secondary"
            onClick={() => void refreshSessions()}
            disabled={sessionsLoading || connectionState !== 'connected'}
          >
            {sessionsLoading ? 'Refreshing…' : 'Refresh'}
          </button>
        </div>

        {integration && (
          <p className="muted bridge-note">
            Bridge: <code>{integration.bridge_mode}</code> — {integration.note}
          </p>
        )}

        <input
          type="search"
          className="search-input"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Filter by title or workspace…"
        />
      </section>

      {filtered.length === 0 ? (
        <section className="card">
          <p className="muted">
            {sessionsLoading ? 'Loading sessions…' : 'No matching Antigravity sessions found.'}
          </p>
        </section>
      ) : (
        <div className="stack">
          {filtered.map((s) => (
            <button
              key={s.session_id}
              type="button"
              className={`session-item ${s.session_id === activeSessionId ? 'selected' : ''}`}
              onClick={() => void handleOpen(s.session_id)}
            >
              <div className="row-between">
                <strong className="session-title">{s.title}</strong>
                <span className={`badge badge-${s.status}`}>{s.status}</span>
              </div>
              <div className="session-meta">
                <span>{basename(s.workspace)}</span>
                <span>{s.step_count} steps</span>
              </div>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
