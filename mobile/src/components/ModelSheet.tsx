import { useEffect, useState } from 'react';
import { IdeModelOption } from '../lib/CompanionContext';
import { CheckIcon, CloseIcon } from './Icons';

export const FALLBACK_MODELS: IdeModelOption[] = [
  {
    id: 'Gemini 4 Hydrogen',
    name: 'Gemini 4 Hydrogen',
    tag: 'New',
    supports_effort: true,
    effort: 'Medium',
    efforts: ['Low', 'Medium', 'High', 'Extra High'],
  },
  {
    id: 'Gemini 3.8 Flash',
    name: 'Gemini 3.8 Flash',
    tag: 'Fast',
    supports_effort: true,
    effort: 'Medium',
    efforts: ['Low', 'Medium', 'High', 'Extra High'],
  },
  { id: 'Claude Sonnet 4.6 (Thinking)', name: 'Claude Sonnet 4.6 (Thinking)', tag: 'Code & Edits' },
  { id: 'Claude Opus 4.6 (Thinking)', name: 'Claude Opus 4.6 (Thinking)', tag: 'Deep Reasoning' },
];

const EFFORT_LEVELS = ['Low', 'Medium', 'High', 'Extra High'] as const;

interface ModelSheetProps {
  open: boolean;
  models: IdeModelOption[];
  activeModelName: string;
  switching?: boolean;
  onClose: () => void;
  onSelectModel: (model: IdeModelOption, effort?: string) => void;
}

function parseActiveEffort(activeModelName: string): string {
  const lower = activeModelName.toLowerCase();
  for (const lvl of ['extra high', 'high', 'medium', 'low']) {
    if (lower.endsWith(` ${lvl}`)) {
      return lvl === 'extra high' ? 'Extra High' : lvl[0].toUpperCase() + lvl.slice(1);
    }
  }
  return 'Medium';
}

export default function ModelSheet({
  open,
  models,
  activeModelName,
  switching = false,
  onClose,
  onSelectModel,
}: ModelSheetProps) {
  const list = models.length > 0 ? models : FALLBACK_MODELS;
  const [selectedEffort, setSelectedEffort] = useState<string>(() =>
    parseActiveEffort(activeModelName)
  );

  useEffect(() => {
    if (open) {
      setSelectedEffort(parseActiveEffort(activeModelName));
    }
  }, [open, activeModelName]);

  if (!open) return null;

  const activeLower = activeModelName.toLowerCase();
  const activeModelObj = list.find(
    (m) =>
      activeLower === m.name.toLowerCase() ||
      activeLower.startsWith(`${m.name.toLowerCase()} `)
  );

  return (
    <>
      <div className="sheet-backdrop" onClick={onClose} aria-hidden="true" />
      <div
        className="model-sheet open"
        role="dialog"
        aria-label="Select Agent Model"
      >
        <div className="sheet-handle" />
        <div className="sheet-header">
          <span className="sheet-title">Select Model &amp; Effort</span>
          <button type="button" className="icon-btn" aria-label="Close" onClick={onClose}>
            <CloseIcon className="w-4 h-4" />
          </button>
        </div>

        <div className="effort-section">
          <div className="effort-label">Thinking Effort</div>
          <div className="effort-grid">
            {EFFORT_LEVELS.map((lvl) => {
              const active = selectedEffort.toLowerCase() === lvl.toLowerCase();
              return (
                <button
                  key={lvl}
                  type="button"
                  disabled={switching}
                  className={`effort-chip ${active ? 'active' : ''}`}
                  onClick={() => {
                    setSelectedEffort(lvl);
                    if (activeModelObj?.supports_effort) {
                      onSelectModel(activeModelObj, lvl);
                      onClose();
                    }
                  }}
                >
                  {lvl}
                </button>
              );
            })}
          </div>
        </div>

        <div className="sheet-options">
          {list.map((m) => {
            const selected =
              activeLower === m.name.toLowerCase() ||
              activeLower.startsWith(`${m.name.toLowerCase()} `);
            return (
              <button
                key={m.id}
                type="button"
                disabled={switching}
                className={`model-option-btn ${selected ? 'selected' : ''}`}
                onClick={() => {
                  onSelectModel(m, m.supports_effort ? selectedEffort : undefined);
                  onClose();
                }}
              >
                <div>
                  <div className="model-option-name">
                    {m.name}
                    {m.supports_effort && m.effort ? ` · ${m.effort}` : ''}
                  </div>
                  {m.tag && <div className="model-option-tag">{m.tag}</div>}
                </div>
                {selected && <CheckIcon className="w-4 h-4 text-sky" />}
              </button>
            );
          })}
        </div>
      </div>
    </>
  );
}
