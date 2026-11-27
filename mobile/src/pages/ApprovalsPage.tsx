import { useState } from 'react';
import { Link } from 'react-router-dom';
import { ApprovalItem, useCompanion } from '../lib/CompanionContext';

export default function ApprovalsPage() {
  const {
    auth,
    connectionState,
    approvals,
    refreshApprovals,
    respondToApproval,
  } = useCompanion();

  const [busyId, setBusyId] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  if (!auth) {
    return (
      <section className="card">
        <h2>Pair Your Phone First</h2>
        <p className="muted">Connect to your companion in Settings to view and resolve approvals.</p>
        <div className="btn-row">
          <Link to="/settings" className="btn primary link-btn">
            Go to Pairing
          </Link>
        </div>
      </section>
    );
  }

  const pending = approvals.filter((a) => a.status === 'pending');
  const history = approvals.filter((a) => a.status !== 'pending');

  const handleDecision = async (item: ApprovalItem, decision: 'approve' | 'reject') => {
    setBusyId(item.approval_id);
    setActionError(null);
    try {
      await respondToApproval(item.approval_id, item.session_id, decision);
    } catch (err) {
      setActionError(String(err));
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="stack">
      <section className="card">
        <div className="row-between">
          <h2>Approval Centre ({pending.length} Pending)</h2>
          <button
            type="button"
            className="btn secondary"
            onClick={() => void refreshApprovals()}
            disabled={connectionState !== 'connected'}
          >
            Refresh
          </button>
        </div>
        <p className="muted">
          Full untruncated action context from Antigravity IDE. Decisions expire or cancel safely
          if already resolved on your laptop.
        </p>
      </section>

      {actionError && (
        <section className="card warn-card">
          <span className="msg-flag err">{actionError}</span>
        </section>
      )}

      {pending.length === 0 ? (
        <section className="card">
          <p className="muted">No pending approval requests right now.</p>
        </section>
      ) : (
        pending.map((item) => (
          <section key={item.approval_id} className="card approval-card">
            <div className="row-between">
              <span className="badge badge-waiting_approval">{item.action_type}</span>
              <span className="muted">{item.approval_id}</span>
            </div>
            <h3 className="approval-title">{item.title}</h3>
            <div className="muted">Session: <code>{item.session_id}</code></div>
            <div className="muted">Expires: {new Date(item.expires_at).toLocaleTimeString()}</div>

            <pre className="context-box">
              {item.context?.full_text || JSON.stringify(item.context, null, 2)}
            </pre>

            <div className="btn-row">
              <button
                type="button"
                className="btn approve-btn"
                disabled={busyId === item.approval_id || connectionState !== 'connected'}
                onClick={() => void handleDecision(item, 'approve')}
              >
                {item.context?.approve_label || 'Approve'}
              </button>
              <button
                type="button"
                className="btn danger"
                disabled={busyId === item.approval_id || connectionState !== 'connected'}
                onClick={() => void handleDecision(item, 'reject')}
              >
                {item.context?.reject_label || 'Reject'}
              </button>
            </div>
          </section>
        ))
      )}

      {history.length > 0 && (
        <section className="card">
          <h2>Recent Decisions</h2>
          <div className="stack">
            {history.map((item) => (
              <div key={item.approval_id} className="history-row">
                <div className="row-between">
                  <strong className="session-title">{item.title}</strong>
                  <span className={`badge badge-${item.status}`}>{item.status}</span>
                </div>
                {(item.stale_decision || item.reason) && (
                  <p className="muted warn-text">{item.reason || `Status: ${item.status}`}</p>
                )}
              </div>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
