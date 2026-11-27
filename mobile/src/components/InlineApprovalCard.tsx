import { useState } from 'react';
import { ApprovalItem } from '../lib/CompanionContext';
import { CheckCircleIcon, CheckIcon, CloseIcon, ShieldAlertIcon, XCircleIcon } from './Icons';

interface InlineApprovalCardProps {
  item: ApprovalItem;
  disabled: boolean;
  onDecision: (item: ApprovalItem, decision: 'approve' | 'reject') => Promise<void>;
}

function formatTime(iso?: string): string {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  return d.toTimeString().slice(0, 5);
}

export default function InlineApprovalCard({
  item,
  disabled,
  onDecision,
}: InlineApprovalCardProps) {
  const [busy, setBusy] = useState(false);

  const handleClick = async (decision: 'approve' | 'reject') => {
    if (busy || disabled) return;
    setBusy(true);
    try {
      await onDecision(item, decision);
    } finally {
      setBusy(false);
    }
  };

  if (item.status !== 'pending') {
    const isApproved = item.status === 'approved';
    const isRejected = item.status === 'rejected';
    const badgeClass = isApproved
      ? 'inline-approval-badge approved'
      : isRejected
      ? 'inline-approval-badge rejected'
      : 'inline-approval-badge neutral';

    const label = isApproved
      ? 'Accepted'
      : isRejected
      ? 'Rejected'
      : item.status === 'resolved_elsewhere'
      ? 'Resolved on laptop'
      : 'Expired';

    const ts = formatTime(item.created_at);

    return (
      <div className="inline-approval-wrap animate-slide-up">
        <div className={badgeClass}>
          <div className="inline-approval-badge-left">
            {isApproved ? (
              <CheckCircleIcon className="w-4 h-4 shrink-0" />
            ) : (
              <XCircleIcon className="w-4 h-4 shrink-0" />
            )}
            <span className="inline-approval-badge-title">{item.title}</span>
          </div>
          <span className="inline-approval-badge-meta">
            {label}
            {ts ? ` · ${ts}` : ''}
          </span>
        </div>
      </div>
    );
  }

  const codeBlocks = item.context?.code_blocks;
  const preview =
    (Array.isArray(codeBlocks) && codeBlocks.length > 0 ? codeBlocks.join('\n') : '') ||
    item.context?.full_text ||
    JSON.stringify(item.context, null, 2);

  return (
    <div className="inline-approval-wrap animate-slide-up">
      <div className="inline-approval-card">
        <div className="inline-approval-top">
          <span className="inline-approval-kind">
            <ShieldAlertIcon className="w-3.5 h-3.5" />
            <span>{item.action_type.replace(/_/g, ' ')}</span>
          </span>
          <span className="inline-approval-status">Awaiting approval</span>
        </div>

        <p className="inline-approval-title">{item.title}</p>

        <pre className="inline-approval-preview">{preview}</pre>

        <div className="inline-approval-actions">
          <button
            type="button"
            className="inline-btn reject"
            disabled={busy || disabled}
            onClick={() => void handleClick('reject')}
          >
            <CloseIcon className="w-3.5 h-3.5 text-rose" />
            <span>{item.context?.reject_label || 'Reject'}</span>
          </button>
          <button
            type="button"
            className="inline-btn accept"
            disabled={busy || disabled}
            onClick={() => void handleClick('approve')}
          >
            <CheckIcon className="w-3.5 h-3.5" />
            <span>{item.context?.approve_label || 'Accept'}</span>
          </button>
        </div>
      </div>
    </div>
  );
}
